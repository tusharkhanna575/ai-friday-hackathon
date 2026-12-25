import logging
import re
from typing import Dict, List, Tuple
from datetime import date, timedelta
import calendar

import pandas as pd
from fastapi import APIRouter, File, Query, UploadFile, HTTPException

from backend.api.schemas import (
    BulkCreateRequest,
    BulkCreateResponse,
    CalendarEvent,
    ChatRequest,
    ChatResponse,
    EquipmentListResponse,
    EquipmentProfile,
    EquipmentProfilesResponse,
    MachineResponse,
    PriorityEnum,
    RecommendationItem,
    RecommendationRequest,
    RecommendationResponse,
    ScheduleResponse,
    SchedulerEventsResponse,
    SchedulerState,
    SchedulerStatePatchRequest,
    SchedulerStatePatchResponse,
    StatusEnum,
    UpdateEventRequest,
    UploadResponse,
)
from backend.services.guardrails import DISCLAIMER, check_query, mentioned_equipment
from backend.services.knowledge import Passage
from backend.services.ml_model import predict_failure
from backend.services.rag import MaintenanceRAG
from backend.services.scheduler import generate_schedule

router = APIRouter()


def _seed_events() -> Dict[Tuple[int, int], List[dict]]:
    return {
        (2026, 3): [
            {
                "id": "evt_1001",
                "day": 4,
                "equipment": "Compressor-03",
                "status": "safe",
                "emoji": "✓",
                "time": "08:30",
                "durationMins": 90,
                "fresh": False,
            },
            {
                "id": "evt_1002",
                "day": 12,
                "equipment": "Pump-02",
                "status": "critical",
                "emoji": "⚠️",
                "time": "09:30",
                "durationMins": 150,
                "fresh": False,
            },
        ]
    }


EQUIPMENT_ITEMS = [
    "Lathe-01",
    "Pump-02",
    "Conveyor-04",
    "Compressor-03",
    "RobotArm-07",
]

EQUIPMENT_PROFILES = {
    "Lathe-01": {
        "status": "UPCOMING",
        "statusClass": "upcoming",
        "usage": [45, 62, 58, 74, 79, 67, 71],
        "healthMix": {"healthy": 64, "warning": 25, "critical": 11},
        "history": [
            "02 Mar - Coolant line inspection",
            "11 Mar - Bearing lubrication",
            "21 Mar - Alignment calibration",
        ],
        "probability": "Failure probability climbing to 41% over 5 days.",
    },
    "Pump-02": {
        "status": "CRITICAL",
        "statusClass": "critical",
        "usage": [62, 70, 76, 88, 90, 83, 95],
        "healthMix": {"healthy": 45, "warning": 33, "critical": 22},
        "history": [
            "26 Feb - Seal replacement",
            "10 Mar - Pressure valve check",
            "19 Mar - Flow correction",
        ],
        "probability": "Failure probability at 68% with anomaly spikes in pressure waveform.",
    },
    "Conveyor-04": {
        "status": "UPCOMING",
        "statusClass": "upcoming",
        "usage": [31, 35, 40, 38, 44, 48, 42],
        "healthMix": {"healthy": 79, "warning": 16, "critical": 5},
        "history": [
            "03 Mar - Belt tension adjustment",
            "13 Mar - Motor vibration check",
            "20 Mar - Sensor cleaning",
        ],
        "probability": "Failure probability stable at 18% with low variance.",
    },
    "Compressor-03": {
        "status": "SAFE",
        "statusClass": "safe",
        "usage": [52, 50, 57, 61, 59, 63, 60],
        "healthMix": {"healthy": 72, "warning": 20, "critical": 8},
        "history": [
            "01 Mar - Filter replacement",
            "09 Mar - Pressure calibration",
            "18 Mar - Leak audit",
        ],
        "probability": "Failure probability at 24% with normal operating envelope.",
    },
    "RobotArm-07": {
        "status": "CRITICAL",
        "statusClass": "critical",
        "usage": [58, 61, 64, 69, 71, 68, 73],
        "healthMix": {"healthy": 61, "warning": 28, "critical": 11},
        "history": [
            "28 Feb - Joint backlash correction",
            "12 Mar - Servo tuning",
            "22 Mar - End-effector alignment",
        ],
        "probability": "Failure probability rising to 39% due to joint torque drift.",
    },
}

SCHEDULER_STATE = {
    "currentView": "month",
    "year": 2026,
    "monthIndex": 2,
    "weekStartDay": 23,
}

EVENTS_STORE = _seed_events()
NEXT_EVENT_ID = 2001

# -------------------------------

# Initialize RAG lazily so API startup does not fail if model downloads or credentials are missing.

# -------------------------------

rag = None


def get_rag() -> MaintenanceRAG:
    global rag
    if rag is None:
        rag = MaintenanceRAG.from_env()
    return rag


def _equipment_passage(name: str) -> Passage:
    profile = EQUIPMENT_PROFILES[name]
    return Passage(
        f"{name} status: {profile['status']}. {profile['probability']} "
        f"Recent work: {'; '.join(profile['history'])}.",
        f"Equipment profile: {name}",
    )


def _equipment_context(query: str, selected: List[str]) -> Tuple[List[Passage], bool]:
    """Status passages for the machines involved, and whether the query asks about them."""
    named = mentioned_equipment(query, EQUIPMENT_PROFILES)
    if named:
        return [_equipment_passage(n) for n in named], True
    if re.search(r"\b(which|what|any)\s+(machines?|equipment)\b", query.lower()):
        return [_equipment_passage(n) for n in EQUIPMENT_PROFILES], True
    return [_equipment_passage(n) for n in selected if n in EQUIPMENT_PROFILES], False

# -------------------------------

# 1. CHAT ENDPOINT

# -------------------------------

@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    try:
        canned = check_query(req.query)
        if canned:
            return ChatResponse(query=req.query, response=canned)

        equipment, is_evidence = _equipment_context(req.query, req.selectedEquipment)
        answer = get_rag().query(req.query, equipment, is_evidence)
        final_response = answer.text + DISCLAIMER if answer.grounded else answer.text

        month = req.month if req.month and 1 <= req.month <= 12 else (SCHEDULER_STATE["monthIndex"] + 1)
        year = req.year if req.year and req.year >= 2000 else SCHEDULER_STATE["year"]
        week_start_day = req.weekStartDay if req.weekStartDay and req.weekStartDay >= 1 else SCHEDULER_STATE["weekStartDay"]
        recommendations = []
        if _should_generate_recommendations(req.query):
            recommendations = _build_recommendations(
                prompt=req.query,
                selected_equipment=req.selectedEquipment,
                year=year,
                month=month,
                week_start_day=week_start_day,
            )

        return ChatResponse(
            query=req.query,
            response=final_response,
            recommendations=[item.model_dump() for item in recommendations],
            sources=answer.sources,
        )

    except Exception:
        logging.exception("Chat request failed")
        return ChatResponse(
            query=req.query,
            response="Something went wrong while answering. Please try again.",
        )


def _priority_to_event_fields(priority: PriorityEnum):
    if priority == PriorityEnum.HIGH:
        return StatusEnum.critical, "⚠️", 150
    if priority == PriorityEnum.MEDIUM:
        return StatusEnum.upcoming, "🔧", 90
    return StatusEnum.safe, "✓", 60


def _select_priority(equipment: str, index: int) -> PriorityEnum:
    status_class = EQUIPMENT_PROFILES.get(equipment, {}).get("statusClass", "safe")
    if status_class == "critical":
        return PriorityEnum.HIGH
    if status_class == "upcoming":
        return PriorityEnum.MEDIUM
    return [PriorityEnum.MEDIUM, PriorityEnum.LOW, PriorityEnum.HIGH][index % 3]


def _extract_weekday(prompt: str):
    weekday_map = {
        "monday": 0,
        "tuesday": 1,
        "wednesday": 2,
        "thursday": 3,
        "friday": 4,
        "saturday": 5,
        "sunday": 6,
    }
    for name, idx in weekday_map.items():
        if name in prompt:
            return name, idx
    return None, None


def _compute_start_day(year: int, month: int, week_start_day: int, prompt: str) -> int:
    days_in_month = calendar.monthrange(year, month)[1]
    safe_start_day = min(max(week_start_day, 1), days_in_month)
    weekday_name, weekday_idx = _extract_weekday(prompt)

    if weekday_name is None:
        return safe_start_day

    start_date = date(year, month, safe_start_day)
    days_until_target = (weekday_idx - start_date.weekday()) % 7
    if days_until_target == 0 and "next" in prompt:
        days_until_target = 7

    target_date = start_date + timedelta(days=days_until_target)
    if target_date.month != month:
        return days_in_month
    return target_date.day


def _get_future_month_date() -> Tuple[int, int, int]:
    """Get the date one month in the future.
    
    Returns:
        Tuple of (year, month, day) for one month from today
    """
    today = date.today()
    
    # Calculate next month
    if today.month == 12:
        next_year = today.year + 1
        next_month = 1
    else:
        next_year = today.year
        next_month = today.month + 1
    
    # Handle day overflow (e.g., Jan 31 + 1 month = Feb 28/29)
    days_in_next_month = calendar.monthrange(next_year, next_month)[1]
    next_day = min(today.day, days_in_next_month)
    
    return next_year, next_month, next_day


def _priority_from_context(equipment: str, prompt: str, index: int) -> PriorityEnum:
    status_class = EQUIPMENT_PROFILES.get(equipment, {}).get("statusClass", "safe")

    if status_class == "critical":
        base_priority = PriorityEnum.HIGH
    elif status_class == "upcoming":
        base_priority = PriorityEnum.MEDIUM
    else:
        base_priority = PriorityEnum.LOW

    urgent_terms = ["urgent", "critical", "asap", "immediately", "high priority"]
    if any(term in prompt for term in urgent_terms) and index == 0:
        return PriorityEnum.HIGH

    return base_priority


def _time_from_priority(priority: PriorityEnum, index: int) -> str:
    base_hour = {
        PriorityEnum.HIGH: 10,
        PriorityEnum.MEDIUM: 14,
        PriorityEnum.LOW: 16,
    }[priority]

    hour = min(base_hour + index, 20)
    return f"{hour:02d}:00"


def _build_recommendations(
    prompt: str,
    selected_equipment: List[str],
    year: int,
    month: int,
    week_start_day: int,
) -> List[RecommendationItem]:
    equipment_list = selected_equipment or EQUIPMENT_ITEMS[:3]
    normalized_prompt = (prompt or "").lower()
    
    # Get the future month date (one month from today)
    future_year, future_month, future_day = _get_future_month_date()
    days_in_future_month = calendar.monthrange(future_year, future_month)[1]
    
    # Use future day as base, capped to days in month
    base_day = min(future_day, days_in_future_month)
    
    recommendations: List[RecommendationItem] = []
    for idx, equipment in enumerate(equipment_list):
        day = min(max(base_day + idx, 1), days_in_future_month)
        priority = _priority_from_context(equipment, normalized_prompt, idx)
        recommendations.append(
            RecommendationItem(
                equipment=equipment,
                day=day,
                time=_time_from_priority(priority, idx),
                priority=priority,
            )
        )

    return recommendations


def _should_generate_recommendations(prompt: str) -> bool:
    text = (prompt or "").lower()
    schedule_terms = ["schedule", "plan", "maintenance", "maintain", "slot", "reschedule"]
    return any(term in text for term in schedule_terms)


@router.get("/api/v1/scheduler/events", response_model=SchedulerEventsResponse)
@router.get("/api/mvp/scheduler/events", response_model=SchedulerEventsResponse)
def get_scheduler_events(
    year: int = Query(..., ge=2000, le=3000),
    month: int = Query(..., ge=1, le=12),
):
    events = EVENTS_STORE.get((year, month), [])
    return SchedulerEventsResponse(year=year, month=month, events=[CalendarEvent(**e) for e in events])


@router.post("/api/v1/scheduler/recommendations", response_model=RecommendationResponse)
@router.post("/api/mvp/scheduler/recommendations", response_model=RecommendationResponse)
@router.post("/recommendations", response_model=RecommendationResponse)
def get_recommendations(req: RecommendationRequest):
    recommendations = _build_recommendations(
        prompt=req.prompt,
        selected_equipment=req.selectedEquipment,
        year=req.year,
        month=req.month,
        week_start_day=req.weekStartDay,
    )

    return RecommendationResponse(
        summary="Recommended schedule generated.",
        recommendations=recommendations,
    )


@router.post("/api/v1/scheduler/events/bulk", response_model=BulkCreateResponse)
@router.post("/api/mvp/scheduler/events/bulk", response_model=BulkCreateResponse)
def bulk_create_events(req: BulkCreateRequest):
    global NEXT_EVENT_ID

    # Validate that all events are scheduled for future dates
    today = date.today()
    event_date = date(req.year, req.month, 1)
    
    for item in req.items:
        # Create the event date
        try:
            scheduled_date = date(req.year, req.month, item.day)
        except ValueError:
            # Invalid day for month
            raise HTTPException(status_code=400, detail=f"Invalid date: {req.year}-{req.month}-{item.day}")
        
        # Check if date is in the past
        if scheduled_date < today:
            raise HTTPException(status_code=400, detail=f"Cannot schedule events on past dates. {scheduled_date.strftime('%B %d, %Y')} has already passed.")
    
    key = (req.year, req.month)
    existing = EVENTS_STORE.get(key, [])
    created = []

    for item in req.items:
        status, emoji, duration_mins = _priority_to_event_fields(item.priority)
        event = {
            "id": f"evt_{NEXT_EVENT_ID}",
            "day": item.day,
            "equipment": item.equipment,
            "status": status,
            "emoji": emoji,
            "time": item.time,
            "durationMins": duration_mins,
            "fresh": True,
        }
        NEXT_EVENT_ID += 1
        existing.append(event)
        created.append(CalendarEvent(**event))

    EVENTS_STORE[key] = existing
    return BulkCreateResponse(created=created)


@router.put("/api/v1/scheduler/events/{event_id}", response_model=CalendarEvent)
@router.put("/api/mvp/scheduler/events/{event_id}", response_model=CalendarEvent)
def update_event(event_id: str, req: UpdateEventRequest, year: int = Query(...), month: int = Query(...)):
    """Update an existing maintenance event."""
    # Validate that event is scheduled for a future date
    today = date.today()
    try:
        scheduled_date = date(year, month, req.day)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid date: {year}-{month}-{req.day}")
    
    if scheduled_date < today:
        raise HTTPException(status_code=400, detail=f"Cannot schedule events on past dates. {scheduled_date.strftime('%B %d, %Y')} has already passed.")
    
    key = (year, month)
    events = EVENTS_STORE.get(key, [])
    
    for i, event in enumerate(events):
        if event["id"] == event_id:
            # Update event fields
            event["day"] = req.day
            event["time"] = req.time
            event["durationMins"] = req.durationMins
            if req.equipment:
                event["equipment"] = req.equipment
            
            EVENTS_STORE[key] = events
            return CalendarEvent(**event)
    
    # Event not found
    raise HTTPException(status_code=404, detail=f"Event {event_id} not found")


@router.get("/api/v1/equipment/profiles", response_model=EquipmentProfilesResponse)
@router.get("/api/mvp/equipment/profiles", response_model=EquipmentProfilesResponse)
def get_equipment_profiles():
    profiles = {
        name: EquipmentProfile(**profile)
        for name, profile in EQUIPMENT_PROFILES.items()
    }
    return EquipmentProfilesResponse(profiles=profiles)


@router.get("/api/v1/equipment/list", response_model=EquipmentListResponse)
@router.get("/api/mvp/equipment/list", response_model=EquipmentListResponse)
def get_equipment_list():
    return EquipmentListResponse(equipment=EQUIPMENT_ITEMS)


@router.get("/api/v1/scheduler/state", response_model=SchedulerState)
@router.get("/api/mvp/scheduler/state", response_model=SchedulerState)
def get_scheduler_state():
    return SchedulerState(**SCHEDULER_STATE)


@router.patch("/api/v1/scheduler/state", response_model=SchedulerStatePatchResponse)
@router.patch("/api/mvp/scheduler/state", response_model=SchedulerStatePatchResponse)
def patch_scheduler_state(req: SchedulerStatePatchRequest):
    SCHEDULER_STATE.update(req.model_dump())
    return SchedulerStatePatchResponse(ok=True)

# -------------------------------

# 2. SCHEDULER ENDPOINT

# -------------------------------

@router.get("/schedule", response_model=ScheduleResponse)
def schedule():
    try:
        df = pd.read_csv("backend/data/logs.csv")

        # ML prediction
        df["failure_prob"] = predict_failure(df)

        # Scheduling logic
        schedule_df = generate_schedule(df)

        return ScheduleResponse(
            schedule=schedule_df.to_dict(orient="records")
        )

    except Exception as e:
        return {"schedule": [{"error": str(e)}]}

# -------------------------------

# 3. UPLOAD DATA

# -------------------------------

@router.post("/upload", response_model=UploadResponse)
async def upload(file: UploadFile = File(...)):
    try:
        file_path = f"backend/data/{file.filename}"

        with open(file_path, "wb") as f:
            content = await file.read()
            f.write(content)

        return UploadResponse(
            message="File uploaded successfully",
            file_path=file_path
        )

    except Exception as e:
        return {"message": "Upload failed", "file_path": str(e)}

# -------------------------------

# 4. MACHINE DETAILS

# -------------------------------

@router.get("/machine/{machine_id}", response_model=MachineResponse)
def get_machine(machine_id: int):
    try:
        df = pd.read_csv("backend/data/logs.csv")

        machine_data = df[df["machine_id"] == machine_id]

        if machine_data.empty:
            return {"machine_id": machine_id, "data": {"error": "Not found"}}

        latest = machine_data.iloc[-1].to_dict()

        return MachineResponse(
            machine_id=machine_id,
            data=latest
        )

    except Exception as e:
        return {"machine_id": machine_id, "data": {"error": str(e)}}


import calendar
import logging
import re
import threading
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile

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
from backend.api.security import limit_chat, require_api_key
from backend.services.equipment import EQUIPMENT_ITEMS, EQUIPMENT_PROFILES
from backend.services.guardrails import DISCLAIMER, SAFETY_NOTE, UNCHECKED_NOTE, check_query, mentioned_equipment
from backend.services.knowledge import Passage
from backend.services.logs import load_logs, load_sample, save_logs
from backend.services.ml_model import predict_failure
from backend.services.rag import MaintenanceRAG
from backend.services.scheduler import generate_schedule
from backend.services.storage import Storage

router = APIRouter(dependencies=[Depends(require_api_key)])


def get_storage(request: Request) -> Storage:
    return request.app.state.storage


# --- RAG ---

rag: MaintenanceRAG | None = None  # pylint: disable=invalid-name
_rag_lock = threading.Lock()


def get_rag() -> MaintenanceRAG:
    """Shared pipeline, built once. A failed build is retried on the next call."""
    global rag
    with _rag_lock:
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


def _equipment_context(query: str, selected: list[str]) -> tuple[list[Passage], bool]:
    """Status passages for the machines involved, and whether the query asks about them."""
    named = mentioned_equipment(query, EQUIPMENT_PROFILES)
    if named:
        return [_equipment_passage(n) for n in named], True
    if re.search(r"\b(which|what|any)\s+(machines?|equipment)\b", query.lower()):
        return [_equipment_passage(n) for n in EQUIPMENT_PROFILES], True
    return [_equipment_passage(n) for n in selected if n in EQUIPMENT_PROFILES], False


def _slot_passage(slot: RecommendationItem) -> Passage:
    day = date(slot.year, slot.month, slot.day)
    return Passage(
        f"Calendar suggestion: {slot.equipment} on {day:%A %Y-%m-%d} at {slot.time}, {slot.priority.value} priority.",
        "Calendar suggestion",
    )


# --- Chat ---

@router.post("/chat", response_model=ChatResponse, dependencies=[Depends(limit_chat)])
def chat(req: ChatRequest):
    # Rules first, so a hazard gets its reply even if the knowledge base is down.
    canned = check_query(req.query)
    if canned:
        return ChatResponse(query=req.query, response=canned)

    context, is_evidence = _equipment_context(req.query, req.selectedEquipment)
    try:
        assistant = get_rag()
        screening = assistant.screen(req.query)
        if screening.reply:
            return ChatResponse(query=req.query, response=screening.reply)

        # The LLM's choice of skill decides; without one, fall back to keywords.
        wants_slot = screening.skill == "schedule" if screening.skill else _should_generate_recommendations(req.query)
        slots = _build_recommendations(req.query, req.selectedEquipment) if wants_slot else []
        context = [_slot_passage(slot) for slot in slots] + context
        answer = assistant.query(req.query, context, is_evidence or bool(slots), screening.skill)
    except Exception:
        logging.exception("Knowledge base unavailable")
        raise HTTPException(
            status_code=503, detail="The assistant is unavailable right now. Please try again."
        ) from None

    response = answer.text + (DISCLAIMER if answer.grounded else f"\n\n{SAFETY_NOTE}")
    if not screening.checked:
        response = f"{UNCHECKED_NOTE}\n\n{response}"
    return ChatResponse(query=req.query, response=response, recommendations=slots, sources=answer.sources)


# --- Recommendations ---

def _priority_to_event_fields(priority: PriorityEnum):
    if priority == PriorityEnum.HIGH:
        return StatusEnum.critical, "⚠️", 150
    if priority == PriorityEnum.MEDIUM:
        return StatusEnum.upcoming, "🔧", 90
    return StatusEnum.safe, "✓", 60


def _get_future_month_date() -> tuple[int, int, int]:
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


def _target_date(prompt: str) -> date:
    """The day the user asked for, otherwise one month from today."""
    today = date.today()
    if re.search(r"\btomorrow\b", prompt):
        return today + timedelta(days=1)
    for index, name in enumerate(calendar.day_name):
        if re.search(rf"\b{name.lower()}\b", prompt):
            return today + timedelta(days=(index - today.weekday()) % 7 or 7)
    return date(*_get_future_month_date())


def _build_recommendations(prompt: str, selected_equipment: list[str]) -> list[RecommendationItem]:
    prompt = (prompt or "").lower()
    equipment = mentioned_equipment(prompt, EQUIPMENT_ITEMS) or selected_equipment or EQUIPMENT_ITEMS[:3]
    target = _target_date(prompt)
    items = []
    for index, name in enumerate(equipment):
        priority = _priority_from_context(name, prompt, index)
        items.append(RecommendationItem(
            equipment=name,
            year=target.year,
            month=target.month,
            day=target.day,
            time=_time_from_priority(priority, index),
            priority=priority,
        ))
    return items


def _should_generate_recommendations(prompt: str) -> bool:
    text = (prompt or "").lower()
    return any(term in text for term in ("schedule", "plan", "maintenance", "maintain", "slot"))


@router.post("/api/v1/scheduler/recommendations", response_model=RecommendationResponse)
@router.post("/api/mvp/scheduler/recommendations", response_model=RecommendationResponse)
@router.post("/recommendations", response_model=RecommendationResponse)
def get_recommendations(req: RecommendationRequest):
    return RecommendationResponse(
        summary="Recommended schedule generated.",
        recommendations=_build_recommendations(req.prompt, req.selectedEquipment),
    )


# --- Calendar ---

def _require_future_date(year: int, month: int, day: int) -> None:
    try:
        scheduled = date(year, month, day)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid date: {year}-{month}-{day}") from None
    if scheduled < date.today():
        raise HTTPException(
            status_code=400,
            detail=f"Cannot schedule events on past dates. {scheduled:%B %d, %Y} has already passed.",
        )


@router.get("/api/v1/scheduler/events", response_model=SchedulerEventsResponse)
@router.get("/api/mvp/scheduler/events", response_model=SchedulerEventsResponse)
def get_scheduler_events(
    year: int = Query(..., ge=2000, le=3000),
    month: int = Query(..., ge=1, le=12),
    storage: Storage = Depends(get_storage),
):
    return SchedulerEventsResponse(year=year, month=month, events=storage.events(year, month))


@router.post("/api/v1/scheduler/events/bulk", response_model=BulkCreateResponse)
@router.post("/api/mvp/scheduler/events/bulk", response_model=BulkCreateResponse)
def bulk_create_events(req: BulkCreateRequest, storage: Storage = Depends(get_storage)):
    events = []
    for item in req.items:
        _require_future_date(req.year, req.month, item.day)
        status, emoji, duration = _priority_to_event_fields(item.priority)
        events.append({"day": item.day, "equipment": item.equipment, "status": status.value,
                       "emoji": emoji, "time": item.time, "durationMins": duration})
    return BulkCreateResponse(created=storage.add_events(req.year, req.month, events))


@router.put("/api/v1/scheduler/events/{event_id}", response_model=CalendarEvent)
@router.put("/api/mvp/scheduler/events/{event_id}", response_model=CalendarEvent)
def update_event(
    event_id: str,
    req: UpdateEventRequest,
    year: int = Query(...),
    month: int = Query(...),
    storage: Storage = Depends(get_storage),
):
    _require_future_date(year, month, req.day)
    event = storage.update_event(event_id, year, month, req.day, req.time, req.durationMins, req.equipment)
    if event is None:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found")
    return event


@router.get("/api/v1/scheduler/state", response_model=SchedulerState)
@router.get("/api/mvp/scheduler/state", response_model=SchedulerState)
def get_scheduler_state(storage: Storage = Depends(get_storage)):
    today = date.today()
    return storage.get_state("scheduler") or {
        "currentView": "month", "year": today.year, "monthIndex": today.month - 1, "weekStartDay": today.day,
    }


@router.patch("/api/v1/scheduler/state", response_model=SchedulerStatePatchResponse)
@router.patch("/api/mvp/scheduler/state", response_model=SchedulerStatePatchResponse)
def patch_scheduler_state(req: SchedulerStatePatchRequest, storage: Storage = Depends(get_storage)):
    storage.set_state("scheduler", req.model_dump(mode="json"))
    return SchedulerStatePatchResponse(ok=True)


# --- Equipment ---

@router.get("/api/v1/equipment/profiles", response_model=EquipmentProfilesResponse)
@router.get("/api/mvp/equipment/profiles", response_model=EquipmentProfilesResponse)
def get_equipment_profiles():
    return EquipmentProfilesResponse(
        profiles={name: EquipmentProfile(**profile) for name, profile in EQUIPMENT_PROFILES.items()}
    )


@router.get("/api/v1/equipment/list", response_model=EquipmentListResponse)
@router.get("/api/mvp/equipment/list", response_model=EquipmentListResponse)
def get_equipment_list():
    return EquipmentListResponse(equipment=EQUIPMENT_ITEMS)


# --- Failure prediction ---

@router.get("/schedule", response_model=ScheduleResponse)
def schedule(request: Request, limit: int = Query(20, ge=1, le=200)):
    logs = load_logs(request.app.state.settings.data_dir)
    logs["failure_prob"] = predict_failure(logs, training_data=load_sample())
    return ScheduleResponse(schedule=generate_schedule(logs, limit))


@router.post("/upload", response_model=UploadResponse)
def upload(request: Request, file: UploadFile = File(...)):
    """Replace the machine logs used by /schedule and /machine. CSV only."""
    settings = request.app.state.settings
    content = file.file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="File is too large")
    try:
        rows = save_logs(settings.data_dir, content)
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    return UploadResponse(message=f"Loaded {rows} rows", file_path="logs.csv")


@router.get("/machine/{machine_id}", response_model=MachineResponse)
def get_machine(request: Request, machine_id: int):
    logs = load_logs(request.app.state.settings.data_dir)
    rows = logs[logs["machine_id"] == machine_id]
    if rows.empty:
        raise HTTPException(status_code=404, detail=f"Machine {machine_id} not found")
    latest = rows.astype(object).where(rows.notna(), None).iloc[-1]
    return MachineResponse(machine_id=machine_id, data=latest.to_dict())

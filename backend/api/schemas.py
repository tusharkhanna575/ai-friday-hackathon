from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, Field


EquipmentName = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,59}$")]
TimeOfDay = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class StatusEnum(str, Enum):
    safe = "safe"
    upcoming = "upcoming"
    critical = "critical"


class PriorityEnum(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ViewEnum(str, Enum):
    month = "month"
    week = "week"


class ChatRequest(BaseModel):
    query: str = Field(..., max_length=1000, examples=["Which machines need urgent maintenance?"])
    selectedEquipment: list[EquipmentName] = Field(default_factory=list, max_length=50)
    year: int | None = None
    month: int | None = None
    weekStartDay: int | None = None


class RecommendationItem(BaseModel):
    equipment: EquipmentName
    year: int | None = None
    month: int | None = None
    day: int
    time: TimeOfDay
    priority: PriorityEnum


class ChatResponse(BaseModel):
    query: str
    response: str
    recommendations: list[RecommendationItem] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class ScheduleResponse(BaseModel):
    schedule: list[dict[str, Any]]


class UploadResponse(BaseModel):
    message: str
    file_path: str


class MachineResponse(BaseModel):
    machine_id: int
    data: dict[str, Any]


class CalendarEvent(BaseModel):
    id: str
    day: int
    equipment: str
    status: StatusEnum
    emoji: str
    time: str
    durationMins: int
    fresh: bool = False


class UpdateEventRequest(BaseModel):
    id: str
    day: int
    time: TimeOfDay
    durationMins: int = Field(..., ge=15, le=1440)
    equipment: EquipmentName | None = None


class SchedulerEventsResponse(BaseModel):
    year: int
    month: int
    events: list[CalendarEvent]


class RecommendationRequest(BaseModel):
    prompt: str = Field(..., max_length=1000)
    selectedEquipment: list[EquipmentName] = Field(default_factory=list, max_length=50)
    year: int
    month: int
    weekStartDay: int


class RecommendationResponse(BaseModel):
    summary: str
    recommendations: list[RecommendationItem]


class BulkCreateRequest(BaseModel):
    year: int
    month: int
    items: list[RecommendationItem] = Field(..., min_length=1, max_length=100)


class BulkCreateResponse(BaseModel):
    created: list[CalendarEvent]


class EquipmentProfile(BaseModel):
    status: str
    statusClass: StatusEnum
    usage: list[int]
    healthMix: dict[str, int]
    history: list[str]
    probability: str


class EquipmentProfilesResponse(BaseModel):
    profiles: dict[str, EquipmentProfile]


class EquipmentListResponse(BaseModel):
    equipment: list[str]


class SchedulerState(BaseModel):
    currentView: ViewEnum
    year: int
    monthIndex: int
    weekStartDay: int


class SchedulerStatePatchRequest(BaseModel):
    currentView: ViewEnum
    year: int
    monthIndex: int
    weekStartDay: int


class SchedulerStatePatchResponse(BaseModel):
    ok: bool

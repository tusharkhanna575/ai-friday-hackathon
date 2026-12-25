from enum import Enum
from typing import Annotated, Any, Dict, List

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
	selectedEquipment: List[EquipmentName] = Field(default_factory=list, max_length=50)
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
	recommendations: List[RecommendationItem] = Field(default_factory=list)
	sources: List[str] = Field(default_factory=list)


class ScheduleResponse(BaseModel):
	schedule: List[Dict[str, Any]]


class UploadResponse(BaseModel):
	message: str
	file_path: str


class MachineResponse(BaseModel):
	machine_id: int
	data: Dict[str, Any]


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
	events: List[CalendarEvent]


class RecommendationRequest(BaseModel):
	prompt: str = Field(..., max_length=1000)
	selectedEquipment: List[EquipmentName] = Field(default_factory=list, max_length=50)
	year: int
	month: int
	weekStartDay: int


class RecommendationResponse(BaseModel):
	summary: str
	recommendations: List[RecommendationItem]


class BulkCreateRequest(BaseModel):
	year: int
	month: int
	items: List[RecommendationItem] = Field(..., min_length=1, max_length=100)


class BulkCreateResponse(BaseModel):
	created: List[CalendarEvent]


class EquipmentProfile(BaseModel):
	status: str
	statusClass: StatusEnum
	usage: List[int]
	healthMix: Dict[str, int]
	history: List[str]
	probability: str


class EquipmentProfilesResponse(BaseModel):
	profiles: Dict[str, EquipmentProfile]


class EquipmentListResponse(BaseModel):
	equipment: List[str]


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

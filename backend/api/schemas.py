from enum import Enum
from typing import Any, Dict, List

from pydantic import BaseModel, Field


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
	query: str = Field(..., example="Which machines need urgent maintenance?")
	selectedEquipment: List[str] = Field(default_factory=list)
	year: int | None = None
	month: int | None = None
	weekStartDay: int | None = None


class ChatRecommendationItem(BaseModel):
	equipment: str
	day: int
	time: str
	priority: PriorityEnum


class ChatResponse(BaseModel):
	query: str
	response: str
	recommendations: List[ChatRecommendationItem] = Field(default_factory=list)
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
	time: str
	durationMins: int
	equipment: str = None


class SchedulerEventsResponse(BaseModel):
	year: int
	month: int
	events: List[CalendarEvent]


class RecommendationRequest(BaseModel):
	prompt: str
	selectedEquipment: List[str] = Field(default_factory=list)
	year: int
	month: int
	weekStartDay: int


class RecommendationItem(BaseModel):
	equipment: str
	day: int
	time: str
	priority: PriorityEnum


class RecommendationResponse(BaseModel):
	summary: str
	recommendations: List[RecommendationItem]


class BulkCreateRequest(BaseModel):
	year: int
	month: int
	items: List[RecommendationItem]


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


class ErrorResponse(BaseModel):
	error: str

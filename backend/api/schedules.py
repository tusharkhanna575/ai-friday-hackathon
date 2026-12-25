import re
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, field_validator

from backend.api.routes import get_storage
from backend.api.security import require_api_key
from backend.services.storage import Storage


router = APIRouter(tags=["schedules"], dependencies=[Depends(require_api_key)])

_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _is_valid_hhmm(value: str) -> bool:
    return bool(_TIME_PATTERN.match(value))


class ScheduleCreateRequest(BaseModel):
    week_number: int
    month_number: int
    day_number: int
    time: str

    @field_validator("week_number")
    @classmethod
    def validate_week_number(cls, value: int) -> int:
        if not 1 <= value <= 53:
            raise ValueError("week_number must be between 1 and 53")
        return value

    @field_validator("month_number")
    @classmethod
    def validate_month_number(cls, value: int) -> int:
        if not 1 <= value <= 12:
            raise ValueError("month_number must be between 1 and 12")
        return value

    @field_validator("day_number")
    @classmethod
    def validate_day_number(cls, value: int) -> int:
        if not 1 <= value <= 31:
            raise ValueError("day_number must be between 1 and 31")
        return value

    @field_validator("time")
    @classmethod
    def validate_time(cls, value: str) -> str:
        if not _is_valid_hhmm(value):
            raise ValueError("time must be in HH:MM 24-hour format")
        return value


class ScheduleItem(BaseModel):
    id: int
    week_number: int
    month_number: int
    day_number: int
    time: str


class DeleteScheduleResponse(BaseModel):
    message: str
    deleted_id: int


@router.get("/schedules", response_model=List[ScheduleItem])
def get_schedules(storage: Storage = Depends(get_storage)):
    return storage.schedules()


@router.post("/schedules", response_model=ScheduleItem, status_code=status.HTTP_201_CREATED)
def create_schedule(payload: ScheduleCreateRequest, storage: Storage = Depends(get_storage)):
    return storage.add_schedule(payload.week_number, payload.month_number, payload.day_number, payload.time)


@router.delete("/schedules/{schedule_id}", response_model=DeleteScheduleResponse)
def delete_schedule(schedule_id: int, storage: Storage = Depends(get_storage)):
    if not storage.delete_schedule(schedule_id):
        raise HTTPException(status_code=404, detail=f"Schedule with id {schedule_id} not found")
    return DeleteScheduleResponse(message="Schedule deleted successfully", deleted_id=schedule_id)

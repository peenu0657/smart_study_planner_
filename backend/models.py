"""Shared data models for the Smart Study Planner."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

TopicStatus = Literal["pending", "in_progress", "done"]
SessionStatus = Literal["planned", "done", "skipped"]

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def new_id() -> str:
    return uuid4().hex[:10]


class Topic(BaseModel):
    id: str = Field(default_factory=new_id)
    name: str
    difficulty: int = Field(2, ge=1, le=3)          # 1 easy, 2 medium, 3 hard
    status: TopicStatus = "pending"
    est_hours: Optional[float] = Field(None, gt=0, le=100)
    done_hours: float = Field(0, ge=0)               # progress from completed sessions


class Subject(BaseModel):
    id: str = Field(default_factory=new_id)
    name: str
    exam_date: date
    priority: int = Field(3, ge=1, le=5)             # 5 = most important
    color: Optional[str] = None
    topics: list[Topic] = Field(default_factory=list)
    revision_done_hours: float = Field(0, ge=0)


class Availability(BaseModel):
    # Hours available per weekday, Monday first.
    weekday_hours: list[float] = Field(default_factory=lambda: [3, 3, 3, 3, 3, 5, 5])
    # Date-specific overrides, e.g. {"2027-01-03": 0}
    overrides: dict[str, float] = Field(default_factory=dict)

    @field_validator("weekday_hours")
    @classmethod
    def _seven_days(cls, v: list[float]) -> list[float]:
        if len(v) != 7:
            raise ValueError("weekday_hours must have 7 values (Mon..Sun)")
        if any(h < 0 or h > 16 for h in v):
            raise ValueError("hours per day must be between 0 and 16")
        return v

    def hours_on(self, d: date) -> float:
        key = d.isoformat()
        if key in self.overrides:
            return max(0.0, float(self.overrides[key]))
        return float(self.weekday_hours[d.weekday()])


class Profile(BaseModel):
    student_name: str = "Student"
    course: Optional[str] = None
    start_date: date
    availability: Availability = Field(default_factory=Availability)
    start_time: str = "17:00"                        # HH:MM preferred daily start
    session_hours: float = Field(1.5, ge=0.5, le=4)
    subjects: list[Subject] = Field(default_factory=list)

    @field_validator("start_time")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        try:
            h, m = v.split(":")
            assert 0 <= int(h) < 24 and 0 <= int(m) < 60
        except Exception as exc:  # noqa: BLE001
            raise ValueError("start_time must be HH:MM") from exc
        return f"{int(h):02d}:{int(m):02d}"


class Session(BaseModel):
    id: str
    date: date
    subject_id: str
    subject_name: str
    topic_id: Optional[str] = None                   # None for revision blocks
    topic_name: str
    kind: Literal["study", "revision"] = "study"
    hours: float
    start: str = ""
    end: str = ""
    status: SessionStatus = "planned"


class DayPlan(BaseModel):
    date: date
    weekday: str
    capacity: float
    total_hours: float
    sessions: list[Session] = Field(default_factory=list)
    exams: list[str] = Field(default_factory=list)   # subject names with an exam this day


class SubjectStat(BaseModel):
    subject_id: str
    name: str
    color: Optional[str] = None
    exam_date: date
    priority: int
    needed_hours: float          # remaining study + revision hours at plan time
    planned_hours: float
    completed_hours: float       # done_hours across topics + revision
    total_hours: float           # full workload incl. what is already done
    shortfall: float
    days_left: int
    dropped_topics: list[str] = Field(default_factory=list)


class Plan(BaseModel):
    generated_at: datetime = Field(default_factory=datetime.now)
    start_date: date
    end_date: date
    days: list[DayPlan] = Field(default_factory=list)
    subject_stats: list[SubjectStat] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    total_planned_hours: float = 0


class State(BaseModel):
    profile: Optional[Profile] = None
    plan: Optional[Plan] = None

from __future__ import annotations
from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator


class Source(str, Enum):
    instagram = "instagram"
    website = "website"


class Status(str, Enum):
    NEW = "New"
    QUALIFYING = "Qualifying"
    SCORED = "Scored"
    FOLLOW_UP_SENT = "Follow-up Sent"
    HANDED_OVER = "Handed Over"
    CLOSED = "Closed"
    OPTED_OUT = "Opted-out"


class NormalizedLead(BaseModel):
    """Single schema every source is normalised into (Step 1: Capture)."""
    source: Source
    external_id: str = ""
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    handle: Optional[str] = None
    company: Optional[str] = None
    message: str = Field(default="", max_length=2000)
    received_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Extraction(BaseModel):
    """Schema-validated LLM output for Step 2 (Qualify). All fields optional:
    the model must return null rather than guess."""
    need: Optional[str] = None
    budget: Optional[str] = None
    timeline: Optional[str] = None
    decision_maker: Optional[bool] = None
    company: Optional[str] = None
    location: Optional[str] = None

    @field_validator("need", "budget", "timeline", "company", "location", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v


class ScoreResult(BaseModel):
    """Schema-validated LLM output for Step 4 (Score)."""
    label: Literal["Hot", "Warm", "Cold"]
    reason: str = Field(min_length=3, max_length=400)
    confidence: float = Field(ge=0.0, le=1.0)
    signals: list[str] = Field(default_factory=list, max_length=12)

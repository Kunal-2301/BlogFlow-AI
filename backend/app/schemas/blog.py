from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Style = Literal["professional", "conversational", "technical", "educational", "analytical", "news", "beginner", "thought_leadership"]
Depth = Literal["quick", "standard", "deep"]
Freshness = Literal["24h", "7d", "30d", "3m", "12m", "all"]
Length = Literal["short", "standard", "detailed", "comprehensive", "custom"]
LENGTH_WORDS = {"short": 650, "standard": 1250, "detailed": 2000, "comprehensive": 3250}
Domain = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=253, pattern=r"^[a-z0-9.-]+\.[a-z]{2,}$")]


class BlogCreate(BaseModel):
    topic: str = Field(min_length=5, max_length=1000)
    audience: str = Field(default="general readers", min_length=2, max_length=200)
    style: Style = "professional"
    depth: Depth = "standard"
    freshness: Freshness = "30d"
    length: Length = "standard"
    word_count: int | None = Field(default=None, ge=300, le=6000, description="Required when length=custom")
    language: str = Field(default="en", min_length=2, max_length=16)
    instructions: str = Field(default="", max_length=4000)
    preferred_domains: list[Domain] = Field(default_factory=list, max_length=20)
    blocked_domains: list[Domain] = Field(default_factory=list, max_length=50)
    auto_approve_plan: bool = False
    auto_approve_outline: bool = False


class BlogUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    topic: str | None = Field(default=None, min_length=5, max_length=1000)
    audience: str | None = Field(default=None, max_length=200)
    style: Style | None = None
    instructions: str | None = Field(default=None, max_length=4000)
    category: str | None = Field(default=None, max_length=80)


class TopicOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    topic: str
    audience: str
    style: str
    depth: str
    freshness: str
    length_target: str
    word_count_target: int
    language: str
    instructions: str
    preferred_domains: list
    blocked_domains: list
    auto_approve_plan: bool
    auto_approve_outline: bool


class BlogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    status: str
    workflow_stage: str
    category: str | None
    created_at: datetime
    updated_at: datetime
    topic: TopicOut | None = None


class Page(BaseModel):
    items: list
    total: int
    page: int
    page_size: int

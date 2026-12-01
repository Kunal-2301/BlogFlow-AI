"""Structured outputs for every agent (Pydantic v2)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Confidence = Literal["high", "medium", "low", "unusable"]
FindingKind = Literal["fact", "attributed_claim", "analysis", "uncertain", "conflict", "gap", "trend"]
ClaimStatus = Literal["verified", "partially_supported", "conflicting", "unverified", "rejected"]


class PlannedQuery(BaseModel):
    query: str = Field(max_length=300)
    kind: Literal["web", "news", "papers"] = "web"
    purpose: str = ""


class ResearchPlanOut(BaseModel):
    topic: str
    category: str
    objective: str
    target_audience: str
    research_questions: list[str] = Field(min_length=2, max_length=14)
    subtopics: list[str] = Field(min_length=2, max_length=14)
    search_queries: list[PlannedQuery] = Field(min_length=2, max_length=30)
    source_preferences: list[str] = []
    freshness_notes: str = ""
    expected_structure: list[str] = []


class SourceAssessmentItem(BaseModel):
    source_key: str
    confidence: Confidence
    relevance: Literal["high", "medium", "low"]
    source_type: Literal["primary", "secondary", "unknown"]
    conflicts_of_interest: str | None = None
    rationale: str


class SourceAssessmentOut(BaseModel):
    assessments: list[SourceAssessmentItem]


class FindingItem(BaseModel):
    kind: FindingKind
    statement: str
    theme: str = ""
    source_keys: list[str] = []
    excerpt: str = Field(default="", description="Short verbatim excerpt (<=200 chars) from the cited source supporting the statement")


class SynthesisOut(BaseModel):
    findings: list[FindingItem]


class ClaimCheck(BaseModel):
    finding_index: int
    claim: str
    status: ClaimStatus
    source_keys: list[str] = []
    contradicting_source_keys: list[str] = []
    evidence_quote: str = Field(default="", description="Verbatim text copied from a cited source that supports the claim")
    notes: str = ""
    resolution: Literal["use", "qualify", "remove"] = "use"


class VerificationOut(BaseModel):
    claims: list[ClaimCheck]
    followup_queries: list[PlannedQuery] = []


class OutlineSectionItem(BaseModel):
    heading: str
    level: Literal[2, 3] = 2
    key_points: list[str] = []
    finding_indexes: list[int] = []
    source_keys: list[str] = []
    wants_table: bool = False


class OutlineOut(BaseModel):
    title: str
    alternative_titles: list[str] = Field(default_factory=list, max_length=6)
    search_intent: str
    angle: str
    introduction_plan: str
    conclusion_plan: str
    sections: list[OutlineSectionItem] = Field(min_length=2)


class FaqItem(BaseModel):
    question: str
    answer: str


class ArticleOut(BaseModel):
    title: str
    body_markdown: str = Field(description="Markdown, no H1. Cite with [S1] style markers only.")
    summary: str
    faq: list[FaqItem] = []
    social_description: str = ""


class EditorialIssue(BaseModel):
    severity: Literal["blocker", "major", "minor"]
    category: Literal["accuracy", "citation", "unsupported_claim", "readability", "grammar", "structure",
                      "repetition", "tone", "outdated", "generic", "filler", "missing_context", "originality"]
    description: str
    suggestion: str
    location: str = ""


class EditorialOut(BaseModel):
    verdict: Literal["pass", "needs_revision"]
    assessment: str
    issues: list[EditorialIssue] = []
    claims_to_verify: list[str] = []
    missing_context: list[str] = []
    recommended_improvements: list[str] = []


class SeoOut(BaseModel):
    seo_title: str
    meta_description: str
    slug: str
    primary_keyword: str
    secondary_keywords: list[str] = []
    related_keywords: list[str] = []
    tags: list[str] = []
    category: str
    internal_link_suggestions: list[str] = Field(default=[], description="Suggested internal topics/pages to link; no fabricated URLs")
    external_link_suggestions: list[str] = Field(default=[], description="source_keys only")
    og_title: str
    og_description: str
    image_alt: str


class ImagePromptOut(BaseModel):
    concept: str
    prompt: str
    alt_text: str

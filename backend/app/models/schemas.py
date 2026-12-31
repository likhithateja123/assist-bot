from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


ProviderType = Literal["gemini", "openrouter", "openai", "anthropic", "openai_compatible"]
SourceType = Literal["website", "document", "golden_qa", "sitemap", "rss"]
CrawlFrequency = Literal["manual", "daily", "weekly"]
GapStatus = Literal["open", "promoted", "dismissed"]


# ---------------------------------------------------------------------------
# Platforms (Multi-Tenant Workspaces)
# ---------------------------------------------------------------------------
class PlatformCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    slug: Optional[str] = Field(None, min_length=2, max_length=80)
    allowed_origins: list[str] = Field(default_factory=list)
    bot_name: str = Field(default="OmniAgent", min_length=1, max_length=60)
    welcome_message: str = Field(default="Hi! How can I help you today?", max_length=500)
    primary_color: str = Field(default="#2563EB", pattern=r"^#[0-9a-fA-F]{6}$")
    avatar_url: Optional[str] = None
    system_persona: str = Field(
        default="You are a helpful, accurate, and concise assistant for this platform.",
        max_length=4000,
    )
    fallback_message: str = Field(
        default="I don't have enough verified information from this platform to answer that. Would you like to contact support?",
        max_length=1000,
    )
    similarity_threshold: float = Field(default=0.35, ge=0.0, le=1.0)


class PlatformUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    allowed_origins: Optional[list[str]] = None
    bot_name: Optional[str] = Field(None, min_length=1, max_length=60)
    welcome_message: Optional[str] = Field(None, max_length=500)
    primary_color: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    avatar_url: Optional[str] = None
    system_persona: Optional[str] = Field(None, max_length=4000)
    fallback_message: Optional[str] = Field(None, max_length=1000)
    similarity_threshold: Optional[float] = Field(None, ge=0.0, le=1.0)
    is_active: Optional[bool] = None


class PlatformResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    widget_key: str
    allowed_origins: list[str]
    bot_name: str
    welcome_message: str
    primary_color: str
    avatar_url: Optional[str]
    system_persona: str
    fallback_message: str
    similarity_threshold: float
    is_active: bool
    embed_snippet: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class WidgetPublicConfig(BaseModel):
    widget_key: str
    platform_name: str
    bot_name: str
    welcome_message: str
    primary_color: str
    avatar_url: Optional[str]
    fallback_message: str


# ---------------------------------------------------------------------------
# BYOK Provider Keys
# ---------------------------------------------------------------------------
class ProviderKeyUpsert(BaseModel):
    provider: ProviderType
    api_key: Optional[str] = Field(None, min_length=6)
    base_url: Optional[str] = None
    default_model: Optional[str] = None
    embedding_model: Optional[str] = None
    is_primary: bool = False
    is_fallback: bool = False
    is_active: bool = True

    @field_validator("base_url")
    @classmethod
    def clean_base_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip().rstrip("/")
        return v or None


class ProviderKeyResponse(BaseModel):
    id: UUID
    platform_id: UUID
    provider: ProviderType
    key_hint: str
    base_url: Optional[str]
    default_model: Optional[str]
    embedding_model: Optional[str]
    is_primary: bool
    is_fallback: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Knowledge Sources, Golden Q&A, Training Jobs
# ---------------------------------------------------------------------------
class WebsiteSourceCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    url: str = Field(..., min_length=4, max_length=2000)
    crawl_frequency: CrawlFrequency = "manual"
    max_pages: int = Field(default=25, ge=1, le=500)
    use_playwright: Optional[bool] = None
    trigger_crawl: bool = True


class KnowledgeSourceResponse(BaseModel):
    id: UUID
    platform_id: UUID
    source_type: SourceType
    title: str
    source_uri: Optional[str]
    crawl_frequency: CrawlFrequency
    max_pages: int
    content_hash: Optional[str]
    chunk_count: int
    status: str
    last_error: Optional[str]
    last_synced_at: Optional[datetime]
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class GoldenQACreate(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    answer: str = Field(..., min_length=2, max_length=8000)
    source_url: Optional[str] = None
    priority: int = Field(default=20, ge=1, le=100)


class GoldenQAUpdate(BaseModel):
    question: Optional[str] = Field(None, min_length=3, max_length=2000)
    answer: Optional[str] = Field(None, min_length=2, max_length=8000)
    source_url: Optional[str] = None
    priority: Optional[int] = Field(None, ge=1, le=100)
    is_active: Optional[bool] = None


class GoldenQAResponse(BaseModel):
    id: UUID
    platform_id: UUID
    source_id: Optional[UUID]
    question: str
    answer: str
    source_url: Optional[str]
    priority: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class TrainingJobResponse(BaseModel):
    id: UUID
    platform_id: UUID
    source_id: Optional[UUID]
    job_type: str
    status: str
    pages_processed: int
    pages_skipped: int
    chunks_created: int
    error_log: Optional[str]
    metadata: dict[str, Any] = Field(default_factory=dict)
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    created_at: datetime


# ---------------------------------------------------------------------------
# Chat & Citations
# ---------------------------------------------------------------------------
class Citation(BaseModel):
    url: Optional[str] = None
    title: str
    section_heading: Optional[str] = None
    source_type: str
    score: float
    snippet: Optional[str] = None


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    conversation_id: Optional[UUID] = None
    visitor_id: Optional[str] = Field(None, max_length=120)
    platform_key: Optional[str] = None


class ChatResponse(BaseModel):
    conversation_id: UUID
    message_id: UUID
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    confidence_score: float
    is_fallback: bool
    provider_used: Optional[str] = None
    model_used: Optional[str] = None
    latency_ms: int


# ---------------------------------------------------------------------------
# Self-Learning: Feedback & Knowledge Gaps
# ---------------------------------------------------------------------------
class FeedbackCreate(BaseModel):
    rating: Literal[-1, 1]
    correction_note: Optional[str] = Field(None, max_length=2000)


class FeedbackResponse(BaseModel):
    id: UUID
    platform_id: UUID
    message_id: UUID
    rating: int
    correction_note: Optional[str]
    created_at: datetime


class KnowledgeGapResponse(BaseModel):
    id: UUID
    platform_id: UUID
    message_id: Optional[UUID]
    query_text: str
    reason: str
    top_score: Optional[float]
    suggested_answer: Optional[str]
    final_answer: Optional[str]
    status: GapStatus
    promoted_qa_id: Optional[UUID]
    created_at: datetime
    updated_at: datetime


class KnowledgeGapPromote(BaseModel):
    question: Optional[str] = None
    answer: str = Field(..., min_length=2, max_length=8000)
    source_url: Optional[str] = None
    priority: int = Field(default=30, ge=1, le=100)


class PlatformAnalytics(BaseModel):
    total_conversations: int
    total_messages: int
    total_documents: int
    total_golden_qa: int
    open_knowledge_gaps: int
    positive_feedback: int
    negative_feedback: int
    fallback_rate: float

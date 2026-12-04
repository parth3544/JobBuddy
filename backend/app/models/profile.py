import uuid
from datetime import datetime

from sqlalchemy import String, DateTime, Text, ForeignKey, JSON, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class UserProfile(Base):
    """Structured profile data extracted from resume + user-provided info."""
    __tablename__ = "user_profiles"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=True)
    phone: Mapped[str] = mapped_column(String(50), nullable=True)
    location: Mapped[str] = mapped_column(String(255), nullable=True)
    linkedin_url: Mapped[str] = mapped_column(String(500), nullable=True)
    github_url: Mapped[str] = mapped_column(String(500), nullable=True)
    # Raw resume text after PDF extraction
    resume_text: Mapped[str] = mapped_column(Text, nullable=True)
    # Structured data parsed from resume: {work_history, education, skills, ...}
    structured_data: Mapped[dict] = mapped_column(JSON, nullable=True)
    # Resume selection mode on apply: "auto_select" (rank saved resumes) | "fixed" (default only)
    resume_mode: Mapped[str] = mapped_column(String(20), default="auto_select", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="profile")
    qa_pairs: Mapped[list["QAPair"]] = relationship(back_populates="profile", cascade="all, delete-orphan")
    saved_resumes: Mapped[list["SavedResume"]] = relationship(
        back_populates="profile", cascade="all, delete-orphan", order_by="SavedResume.created_at"
    )


class SavedResume(Base):
    """Named, role-targeted resume stored for a user (e.g. 'Python Developer')."""
    __tablename__ = "saved_resumes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_profiles.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    target_role: Mapped[str] = mapped_column(String(120), nullable=True)
    resume_text: Mapped[str] = mapped_column(Text, nullable=False)
    structured_data: Mapped[dict] = mapped_column(JSON, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    profile: Mapped["UserProfile"] = relationship(back_populates="saved_resumes")


class QAPair(Base):
    """Manual question-answer pairs the user provides for common application questions."""
    __tablename__ = "qa_pairs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_profiles.id"))
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    # "auto" = AI-generated, needs user review; "manual" = user-entered, trusted
    category: Mapped[str] = mapped_column(String(100), nullable=True)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    profile: Mapped["UserProfile"] = relationship(back_populates="qa_pairs")


class LLMSettings(Base):
    """Stores the user's LLM provider and encrypted API key."""
    __tablename__ = "llm_settings"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)  # "anthropic" | "openai"
    # API key is encrypted at rest using Fernet symmetric encryption
    encrypted_api_key: Mapped[str] = mapped_column(Text, nullable=False)
    # Optional list of encrypted API keys for rotation (used when a key hits quota)
    encrypted_api_keys: Mapped[list | None] = mapped_column(JSON, default=list, nullable=True)
    model_name: Mapped[str] = mapped_column(String(100), nullable=True)
    # Optional SerpAPI key for Google Jobs (BYOK — encrypted at rest)
    encrypted_serpapi_key: Mapped[str] = mapped_column(Text, nullable=True)
    # Optional LinkedIn session cookie (li_at) — allows scraping profile posts while authenticated
    encrypted_linkedin_cookie: Mapped[str] = mapped_column(Text, nullable=True)
    # Optional Telegram bot token + chat ID for job match / application notifications
    encrypted_telegram_bot_token: Mapped[str] = mapped_column(Text, nullable=True)
    telegram_chat_id: Mapped[str] = mapped_column(String(100), nullable=True)
    # Optional AccioJobs JWT session token — extracted from browser by Chrome extension
    encrypted_acciojobs_token: Mapped[str] = mapped_column(Text, nullable=True)
    # Optional Wellfound session — either Cookie string or Bearer token from DevTools
    encrypted_wellfound_token: Mapped[str] = mapped_column(Text, nullable=True)
    # Optional Gmail OAuth token JSON (access_token, refresh_token, expires_at) — gmail.compose only
    encrypted_gmail_token: Mapped[str] = mapped_column(Text, nullable=True)
    gmail_email: Mapped[str] = mapped_column(String(255), nullable=True)

    user: Mapped["User"] = relationship(back_populates="llm_settings")

import uuid
from datetime import datetime

from sqlalchemy import String, DateTime, Text, ForeignKey, JSON, Float, UniqueConstraint, Index, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Application(Base):
    """A single job application attempt."""
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_url", name="uq_applications_user_job"),
        # Same index as migration l2a3b4c5d6e7 (fresh databases are built with create_all).
        Index("ix_applications_user_created", "user_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    job_url: Mapped[str] = mapped_column(Text, nullable=False)
    queued_job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("queued_jobs.id", ondelete="SET NULL"), nullable=True)
    job_title: Mapped[str] = mapped_column(String(255), nullable=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=True)
    platform: Mapped[str] = mapped_column(String(50), nullable=False)  # "linkedin" | "google_forms" | etc.

    # Status lifecycle: "pending" → "filling" → "review" → "submitted" | "failed" | "skipped"
    status: Mapped[str] = mapped_column(String(50), default="pending")

    # The AI-generated answers for each form field, keyed by field label
    ai_answers: Mapped[dict] = mapped_column(JSON, nullable=True)
    # Average confidence score across all answers (0.0 – 1.0)
    avg_confidence: Mapped[float] = mapped_column(Float, nullable=True)

    error_message: Mapped[str] = mapped_column(Text, nullable=True)
    applied_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="applications")

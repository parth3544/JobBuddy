import uuid
from datetime import datetime

from sqlalchemy import String, DateTime, Boolean, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Subscription tier: "free" | "pro"
    tier: Mapped[str] = mapped_column(String(20), default="free")
    daily_apply_count: Mapped[int] = mapped_column(Integer, default=0)
    last_apply_reset: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    profile: Mapped["UserProfile"] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")
    applications: Mapped[list["Application"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    llm_settings: Mapped["LLMSettings"] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")
    search_config: Mapped["JobSearchConfig"] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")
    queued_jobs: Mapped[list["QueuedJob"]] = relationship(back_populates="user", cascade="all, delete-orphan")

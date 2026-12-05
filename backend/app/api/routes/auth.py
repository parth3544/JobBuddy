from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_db
from app.limiter import ip_only_key, limiter
from app.models.user import User
from app.models.profile import UserProfile, LLMSettings
from app.models.job_search import JobSearchConfig
from app.services.auth import hash_password, verify_password, create_access_token

router = APIRouter()


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    location: str | None = Field(default=None, max_length=255)
    linkedin_url: str | None = Field(default=None, max_length=500)
    target_role: str | None = Field(default=None, max_length=255)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("3/minute;10/hour", key_func=ip_only_key)
async def register(request: Request, body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(User).where(User.email == body.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(email=body.email, hashed_password=hash_password(body.password))
    db.add(user)
    await db.flush()  # get user.id before commit

    clean_name = (body.full_name or "").strip() or None
    clean_phone = (body.phone or "").strip() or None
    clean_loc = (body.location or "").strip() or None
    clean_linkedin = (body.linkedin_url or "").strip() or None
    clean_role = (body.target_role or "").strip() or None

    db.add(
        UserProfile(
            user_id=user.id,
            full_name=clean_name,
            phone=clean_phone,
            location=clean_loc,
            linkedin_url=clean_linkedin,
        )
    )
    if clean_role or clean_loc:
        db.add(
            JobSearchConfig(
                user_id=user.id,
                keywords=[clean_role] if clean_role else [],
                location=clean_loc,
                enabled=False,
                auto_pilot_enabled=False,
                platforms=["linkedin"],
            )
        )
    await db.commit()

    return TokenResponse(access_token=create_access_token(str(user.id)))


@router.post("/login", response_model=TokenResponse)
@limiter.limit("5/minute;20/hour", key_func=ip_only_key)
async def login(request: Request, body: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()
    if not user or not verify_password(body.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    return TokenResponse(access_token=create_access_token(str(user.id)))

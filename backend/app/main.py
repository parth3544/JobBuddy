from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text

from app.config import settings
from app.log_redaction import install as install_log_redaction

install_log_redaction()  # never print API keys from request URLs
from app.database import engine
from app.limiter import check_global_ip_rate_limit, limiter, real_client_ip
from app.services.client_guard import check_api_client_allowed
from app.api.routes import auth, profile, apply, jobs, history, chat, extension, ats, gmail, telegram
from app.api.routes import settings as settings_routes

# Schema migrations are managed by Alembic.
# Run: alembic upgrade head   (done automatically in docker-compose entrypoint)
# Never use create_all() — it cannot add columns to existing tables.


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_production_secrets()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
    redirect_slashes=False,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


_BOT_PROBE_PREFIXES = (
    "/wp-login",
    "/wp-admin",
    "/wp-content",
    "/xmlrpc.php",
    "/.env",
    "/.git",
    "/phpmyadmin",
)


@app.middleware("http")
async def bot_and_flood_protection(request: Request, call_next):
    path = request.url.path.lower()
    if any(path.startswith(p) for p in _BOT_PROBE_PREFIXES):
        return JSONResponse(status_code=404, content={"detail": "Not found"})

    block_reason = check_api_client_allowed(path, request.method, dict(request.headers))
    if block_reason:
        return JSONResponse(status_code=403, content={"detail": block_reason})

    if request.method != "OPTIONS" and path != "/health":
        ip = real_client_ip(request)
        if not check_global_ip_rate_limit(ip, limit=120, window_sec=60):
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "60"},
                content={"detail": "Too many requests from this IP. Please slow down."},
            )
    return await call_next(request)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


# JSON job lists compress ~5-10x; phones on mobile data feel this most.
app.add_middleware(GZipMiddleware, minimum_size=1024)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_origin_regex=settings.get_cors_origin_regex(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(profile.router, prefix="/profile", tags=["profile"])
app.include_router(apply.router, prefix="/apply", tags=["apply"])
app.include_router(jobs.router, prefix="/jobs", tags=["jobs"])
app.include_router(history.router, prefix="/history", tags=["history"])
app.include_router(settings_routes.router, prefix="/settings", tags=["settings"])
app.include_router(chat.router, prefix="/chat", tags=["chat"])
app.include_router(extension.router, prefix="/extension", tags=["extension"])
app.include_router(ats.router, prefix="/ats", tags=["ats"])
app.include_router(gmail.router, prefix="/gmail", tags=["gmail"])
app.include_router(telegram.router, prefix="/telegram", tags=["telegram"])


@app.get("/health")
async def health():
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "service": settings.app_name, "db": "unreachable"},
        )
    return {"status": "ok", "service": settings.app_name, "db": "ok"}

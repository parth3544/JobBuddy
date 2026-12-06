import re

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # App
    app_name: str = "Job Applier API"
    debug: bool = False

    # Database
    database_url: str = "postgresql+asyncpg://postgres:postgres@db:5432/jobapplier"

    # Redis
    redis_url: str = "redis://redis:6379/0"

    # ChromaDB
    chroma_host: str = "chromadb"
    chroma_port: int = 8000

    # Auth
    secret_key: str = "change-me-in-production-use-openssl-rand-hex-32"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24 * 7  # 7 days

    # Encryption key for storing user API keys at rest
    encryption_key: str = "change-me-32-bytes-base64-encoded="

    # Optional server-side Gemini API keys (never exposed to frontend).
    # GEMINI_API_KEYS supports comma-separated keys for automatic 429 rotation;
    # GEMINI_API_KEY is preserved for single-key backward compatibility.
    gemini_api_key: str = ""
    gemini_api_keys: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Optional Google OAuth credentials for Gmail Drafts (gmail.compose scope only)
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/gmail/callback"
    frontend_url: str = "http://localhost:3000"

    def get_gemini_api_keys(self) -> list[str]:
        """Return deduplicated server-side Gemini API keys for round-robin / quota rotation."""
        keys: list[str] = []
        seen: set[str] = set()
        for raw in [*self.gemini_api_keys.split(","), self.gemini_api_key]:
            k = raw.strip()
            if k and k not in seen:
                seen.add(k)
                keys.append(k)
        return keys

    # Comma-separated list of allowed frontend origins (plus chrome-extension://*)
    cors_origins: str = "http://localhost:3000"
    # Block Postman, curl, and other non-browser API clients on private/auth routes
    block_api_clients: bool = True

    def get_cors_origins(self) -> list[str]:
        # Starlette matches allow_origins EXACTLY, so a "chrome-extension://*"
        # entry never matched anything. Extension origins go through
        # get_cors_origin_regex() instead.
        return [
            o.strip()
            for o in self.cors_origins.split(",")
            if o.strip() and not o.strip().startswith("chrome-extension://")
        ]

    # Optional comma-separated Chrome extension IDs to allow. Empty = allow any
    # extension origin (the API still requires a valid JWT on every private route).
    cors_extension_ids: str = ""

    def get_cors_origin_regex(self) -> str:
        ids = [i.strip() for i in self.cors_extension_ids.split(",") if i.strip()]
        if ids:
            return r"^chrome-extension://(" + "|".join(re.escape(i) for i in ids) + r")$"
        return r"^chrome-extension://[a-p]{32}$"

    def validate_production_secrets(self) -> None:
        """Fail fast on startup if production runs with placeholder secrets."""
        if self.debug:
            return
        insecure_markers = ("change-me", "replace-with", "dev-secret", "dev-encryption")
        if len(self.secret_key) < 16 or any(m in self.secret_key for m in insecure_markers):
            raise RuntimeError(
                "Refusing to start in production (DEBUG=false) with an insecure SECRET_KEY."
            )
        if len(self.encryption_key) < 16 or any(m in self.encryption_key for m in insecure_markers):
            raise RuntimeError(
                "Refusing to start in production (DEBUG=false) with an insecure ENCRYPTION_KEY."
            )

    class Config:
        env_file = ".env"


settings = Settings()
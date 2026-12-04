"""
API key encryption at rest using Fernet symmetric encryption.

WHY ENCRYPT API KEYS?
If the database is ever leaked, raw API keys would be immediately usable by
attackers. Fernet encryption means a leaked DB row is useless without the
ENCRYPTION_KEY env var. This is defence-in-depth — not perfect, but much
better than storing keys in plaintext.

WHY DERIVE THE FERNET KEY WITH SHA-256?
Fernet requires exactly 32 bytes of URL-safe base64 input. Deriving via
SHA-256 lets users set any string as ENCRYPTION_KEY without needing to
generate a proper 44-char base64 string. In production, generate a proper
key with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""
import base64
import hashlib

from cryptography.fernet import Fernet

from app.config import settings


def _get_fernet() -> Fernet:
    raw = hashlib.sha256(settings.encryption_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt(plain: str) -> str:
    return _get_fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    return _get_fernet().decrypt(token.encode()).decode()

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


def _get_user_fernet(user_id: object) -> Fernet:
    raw = hashlib.sha256(f"{settings.encryption_key}:user:{user_id}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(raw))


_USER_BOUND_PREFIX = "u1:"


def encrypt(plain: str) -> str:
    return _get_fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    return _get_fernet().decrypt(token.encode()).decode()


def encrypt_for_user(plain: str, user_id: object) -> str:
    """Encrypt a secret bound cryptographically to a specific user_id."""
    if not user_id:
        raise ValueError("user_id is required for user-bound encryption")
    ct = _get_user_fernet(user_id).encrypt(plain.encode()).decode()
    return f"{_USER_BOUND_PREFIX}{ct}"


def decrypt_for_user(token: str, user_id: object) -> str:
    """
    Decrypt a secret for a specific user_id.
    User-bound ('u1:...') ciphertexts fail with InvalidToken if decrypted for any other user.
    Legacy ciphertexts without the prefix fall back to the global key.
    """
    if token.startswith(_USER_BOUND_PREFIX):
        if not user_id:
            raise ValueError("user_id is required to decrypt user-bound secret")
        return _get_user_fernet(user_id).decrypt(token[len(_USER_BOUND_PREFIX):].encode()).decode()
    return decrypt(token)

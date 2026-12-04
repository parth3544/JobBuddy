"""
Auth helpers — password hashing and JWT token creation/verification.

WHY BCRYPT DIRECTLY (no passlib)?
passlib 1.7.4 has a bug where its bcrypt backend test uses a string >72 bytes,
which bcrypt>=4.0 rejects with a ValueError. Using bcrypt directly avoids the
wrapper and stays compatible with chromadb's bcrypt>=4.0.1 requirement.

WHY BCRYPT?
bcrypt is an adaptive hashing algorithm — it has a "cost" parameter (rounds)
that makes it intentionally slow. Even if the database leaks, brute-forcing
bcrypt hashes is computationally expensive. SHA-256 or MD5 are NOT suitable
for passwords.

WHY JWT?
JWTs are stateless — the server doesn't need a session table to validate a
token. The token carries the user ID and expiry, signed with the secret key.
Trade-off: you can't "revoke" a JWT before expiry. For this app that's fine.
"""
from datetime import datetime, timedelta

import bcrypt
from jose import JWTError, jwt

from app.config import settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def create_access_token(subject: str) -> str:
    expire = datetime.utcnow() + timedelta(minutes=settings.access_token_expire_minutes)
    return jwt.encode({"sub": subject, "exp": expire}, settings.secret_key, algorithm=settings.algorithm)


def decode_token(token: str) -> str | None:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        return payload.get("sub")
    except JWTError:
        return None

"""Authentication, password hashing, HMAC session tokens, and secret masking helpers."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Optional
import aiosqlite
from fastapi import HTTPException, Request, status

from database import get_db, now_iso

MASK_PREFIX = "••••"


def mask_secret(value: Optional[str]) -> str:
    """Masks sensitive strings while preserving the last 4 characters for UX verification."""
    raw = (value or "").strip()
    if not raw:
        return ""
    if len(raw) <= 4:
        return MASK_PREFIX
    return f"{MASK_PREFIX}{raw[-4:]}"


def resolve_secret_update(submitted: Optional[str], existing: Optional[str]) -> str:
    """Preserves existing stored secret if submitted value is None or an unchanged mask."""
    if submitted is None:
        return existing or ""
    cleaned = submitted.strip()
    if cleaned.startswith(MASK_PREFIX):
        return existing or ""
    return cleaned


def hash_password(password: str, salt: Optional[str] = None) -> tuple[str, str]:
    """Hashes a password using scrypt with a random 16-byte hex salt."""
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt_hex.encode("utf-8"), n=16384, r=8, p=1)
    return dk.hex(), salt_hex


def verify_password(password: str, stored_hash: str, salt_hex: str) -> bool:
    """Verifies a plaintext password against a stored scrypt hash in constant time."""
    if not stored_hash or not salt_hex:
        return False
    computed, _ = hash_password(password, salt=salt_hex)
    return hmac.compare_digest(computed, stored_hash)


async def ensure_auth_bootstrap() -> None:
    """Ensures auth_config has a token secret and applies UPTIME_ADMIN_PASSWORD if set."""
    env_password = os.environ.get("UPTIME_ADMIN_PASSWORD", "").strip()
    env_secret = os.environ.get("UPTIME_AUTH_SECRET", "").strip()

    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM auth_config WHERE id = 1")
        row = await c.fetchone()
        if not row:
            return
        token_secret = env_secret or row["token_secret"] or secrets.token_hex(32)
        if env_password and not row["password_hash"]:
            pw_hash, pw_salt = hash_password(env_password)
            await db.execute(
                """
                UPDATE auth_config
                SET password_hash = ?, password_salt = ?, token_secret = ?, updated_at = ?
                WHERE id = 1
                """,
                (pw_hash, pw_salt, token_secret, now_iso()),
            )
        elif token_secret != row["token_secret"]:
            await db.execute(
                "UPDATE auth_config SET token_secret = ?, updated_at = ? WHERE id = 1",
                (token_secret, now_iso()),
            )
        await db.commit()


async def get_auth_config() -> dict[str, Any]:
    """Returns auth_config row from SQLite."""
    async with get_db() as db:
        db.row_factory = aiosqlite.Row
        c = await db.execute("SELECT * FROM auth_config WHERE id = 1")
        row = await c.fetchone()
        if not row:
            return {"username": "admin", "password_hash": "", "password_salt": "", "token_secret": ""}
        return dict(row)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def create_access_token(username: str, secret: str, ttl_seconds: int = 7 * 86400) -> str:
    """Issues a signed HMAC-SHA256 bearer token."""
    payload = {"sub": username, "exp": int(time.time()) + ttl_seconds}
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_access_token(token: str, secret: str) -> Optional[dict[str, Any]]:
    """Validates an HMAC-SHA256 bearer token and checks expiration."""
    if not token or "." not in token or not secret:
        return None
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def extract_token_from_request(request: Request) -> Optional[str]:
    """Reads bearer token from Authorization header or uptime_token cookie."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    cookie_token = request.cookies.get("uptime_token")
    if cookie_token:
        return cookie_token.strip()
    return None


async def require_admin_if_enabled(request: Request) -> None:
    """FastAPI dependency enforcing admin auth whenever an admin password is configured."""
    cfg = await get_auth_config()
    if not cfg.get("password_hash"):
        return

    token = extract_token_from_request(request)
    payload = verify_access_token(token or "", cfg.get("token_secret") or "")
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

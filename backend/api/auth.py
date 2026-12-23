from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request, status

COOKIE_NAME = "ge_session"
TOKEN_TTL_SECONDS = 12 * 3600
PBKDF2_ITERATIONS = 310_000
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]", "testclient", "testserver"})
ALLOWED_CLIENTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True)
class AuthIdentity:
    username: str
    role: str
    authenticated: bool


def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_raw, salt_hex, digest_hex = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_raw)
        if iterations < 100_000 or iterations > 2_000_000:
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iterations)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def generate_secret_key() -> str:
    return secrets.token_urlsafe(48)


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def issue_token(username: str, secret_key: str, *, now: int | None = None, ttl: int = TOKEN_TTL_SECONDS) -> str:
    issued = int(time.time()) if now is None else now
    payload = json.dumps(
        {"sub": username, "iat": issued, "exp": issued + ttl, "role": "operator"},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    body = _b64encode(payload)
    signature = _b64encode(
        hmac.new(secret_key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    )
    return f"{body}.{signature}"


def verify_token(token: str, secret_key: str, *, now: int | None = None) -> AuthIdentity | None:
    try:
        body, signature = token.split(".", 1)
        expected = _b64encode(
            hmac.new(secret_key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(signature, expected):
            return None
        payload = json.loads(_b64decode(body))
        if payload.get("role") != "operator":
            return None
        exp = int(payload["exp"])
        current = int(time.time()) if now is None else now
        if exp <= current:
            return None
        return AuthIdentity(username=str(payload["sub"]), role="operator", authenticated=True)
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def auth_configured(settings) -> bool:
    username = getattr(settings.dashboard, "username", None)
    password_hash = getattr(settings.dashboard, "password_hash", None)
    secret_key = getattr(settings.dashboard, "secret_key", None)
    return bool(
        username
        and password_hash is not None
        and str(password_hash.get_secret_value() if hasattr(password_hash, "get_secret_value") else password_hash).strip()
        and secret_key is not None
        and str(secret_key.get_secret_value() if hasattr(secret_key, "get_secret_value") else secret_key).strip()
    )


def _secret_value(value) -> str:
    if value is None:
        return ""
    return str(value.get_secret_value() if hasattr(value, "get_secret_value") else value)


def check_local_origin(request: Request) -> None:
    host = (request.headers.get("host") or "").split(":")[0].strip().lower()
    if host and host not in ALLOWED_HOSTS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Remote or unrecognised Host header is not permitted.",
        )
    client = request.client.host if request.client else ""
    if client and client.lower() not in ALLOWED_CLIENTS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Remote access is not permitted. Bind this dashboard to loopback only.",
        )


def authenticate_request(request: Request, settings, *, require_operator: bool) -> AuthIdentity:
    check_local_origin(request)
    if not auth_configured(settings):
        if require_operator:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Dashboard authentication is not configured; operator actions are disabled.",
            )
        return AuthIdentity(username="", role="viewer", authenticated=False)

    secret = _secret_value(settings.dashboard.secret_key)
    token = request.cookies.get(COOKIE_NAME, "")
    if not token:
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            token = header[7:].strip()
    identity = verify_token(token, secret) if token else None
    if identity is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    if require_operator and identity.role != "operator":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operator role required.",
        )
    return identity


def validate_credentials(settings, username: str, password: str) -> bool:
    if not auth_configured(settings):
        return False
    expected_user = _secret_value(settings.dashboard.username)
    expected_hash = _secret_value(settings.dashboard.password_hash)
    return hmac.compare_digest(username, expected_user) and verify_password(password, expected_hash)


def enforce_origin_for_request(request: Request) -> None:
    if request.url.path.startswith("/api/"):
        check_local_origin(request)

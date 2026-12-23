from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from connection.market_data import MarketDataError
from connection.mt5_connector import MT5ConnectionError
from monitoring.emergency_stop import EmergencyStopStore
from storage.database import configure_database, session_factory
from backend.services.dashboard_service import (
    activate_emergency_stop,
    dashboard_snapshot,
    execute_approved_order,
    resolve_approval,
    sync_history,
)
from backend.api.auth import (
    COOKIE_NAME,
    MUTATING_METHODS,
    TOKEN_TTL_SECONDS,
    authenticate_request,
    auth_configured,
    check_local_origin,
    issue_token,
    validate_credentials,
)
from execution.reconciliation import reconcile_executions

settings = load_settings()
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_database(settings)
    yield


app = FastAPI(
    title="GoldenEye Dashboard API",
    version="1.0.0",
    description="Loopback-only trading dashboard API with PBKDF2 session authentication.",
    lifespan=lifespan,
)

_FAILED_LOGINS: dict[str, tuple[int, float]] = {}


@app.middleware("http")
async def local_and_auth_middleware(request: Request, call_next):
    import time

    try:
        check_local_origin(request)
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        path = request.url.path
        if path in {"/api/health", "/api/auth/login", "/api/auth/logout", "/api/auth/status"}:
            pass
        elif request.method in MUTATING_METHODS:
            authenticate_request(request, settings, require_operator=True)
        elif auth_configured(settings):
            authenticate_request(request, settings, require_operator=False)
    except HTTPException as error:
        return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
    return await call_next(request)


class LoginRequest(BaseModel):
    username: str
    password: str


def _is_login_throttled(client: str) -> bool:
    import time

    count, window_start = _FAILED_LOGINS.get(client, (0, 0.0))
    now = time.monotonic()
    if now - window_start > 60:
        count, window_start = 0, now
    return count >= 5


def _record_failure(client: str) -> None:
    import time

    count, window_start = _FAILED_LOGINS.get(client, (0, 0.0))
    now = time.monotonic()
    if now - window_start > 60:
        count, window_start = 0, now
    _FAILED_LOGINS[client] = (count + 1, window_start)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/auth/status")
def auth_status(request: Request) -> dict[str, bool]:
    configured = auth_configured(settings)
    authenticated = False
    if configured:
        try:
            identity = authenticate_request(request, settings, require_operator=False)
            authenticated = identity.authenticated
        except HTTPException:
            authenticated = False
    return {"configured": configured, "authenticated": authenticated}


@app.post("/api/auth/login")
def auth_login(payload: LoginRequest, request: Request) -> Response:
    client = request.client.host if request.client else "unknown"
    if not auth_configured(settings):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dashboard authentication is not configured.",
        )
    if _is_login_throttled(client):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Retry in one minute.",
        )
    if not validate_credentials(settings, payload.username, payload.password):
        _record_failure(client)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )
    _FAILED_LOGINS.pop(client, None)
    secret = settings.dashboard.secret_key.get_secret_value()
    token = issue_token(settings.dashboard.username, secret)
    response = JSONResponse(content={"authenticated": True, "role": "operator"})
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        samesite="strict",
        secure=False,
        max_age=TOKEN_TTL_SECONDS,
        path="/",
    )
    return response


@app.post("/api/auth/logout")
def auth_logout() -> Response:
    response = JSONResponse(content={"authenticated": False})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@app.get("/api/dashboard")
def get_dashboard() -> dict[str, Any]:
    try:
        return dashboard_snapshot(settings)
    except (MT5ConnectionError, MarketDataError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to read verified MT5 data. Confirm a demo terminal is running and retry.",
        ) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to read local trading data. Check the database and retry.",
        ) from error


@app.post("/api/history/sync")
def post_history_sync() -> dict[str, int]:
    try:
        return sync_history(settings)
    except MT5ConnectionError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to read MT5 trade history. Confirm a demo terminal is running and retry.",
        ) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to save imported history. Check the local database and retry.",
        ) from error


@app.post("/api/executions/reconcile")
def post_reconcile() -> dict[str, Any]:
    try:
        report = reconcile_executions(settings, halt_on_unreconciled=True)
    except (MT5ConnectionError, MarketDataError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MT5 unavailable; reconciliation could not be verified.",
        ) from error
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Execution journal unavailable; reconciliation could not be verified.",
        ) from error
    return {
        "pending_dispatches": report.pending_dispatches,
        "reconciled_protected": report.reconciled_protected,
        "reconciled_unprotected": report.reconciled_unprotected,
        "reconciled_closed": report.reconciled_closed,
        "unreconciled_blocked": report.unreconciled_blocked,
        "unprotected_positions": list(report.unprotected_positions),
        "emergency_stop_activated": report.emergency_stop_activated,
        "alerts": list(report.alerts),
    }


@app.post("/api/emergency-stop")
def post_emergency_stop() -> dict[str, Any]:
    try:
        return activate_emergency_stop(settings, "Dashboard emergency shutdown activated")
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to persist the emergency shutdown. Use the CLI and check the database.",
        ) from error


@app.get("/api/emergency-stop")
def get_emergency_stop() -> dict[str, Any]:
    try:
        state = EmergencyStopStore(session_factory()).state()
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to read emergency-stop state. Check the local database.",
        ) from error
    return {
        "active": state.active,
        "reason": state.reason,
        "updated_at": state.updated_at,
    }


@app.post("/api/approvals/{approval_key}/approve")
def post_approve(approval_key: str) -> dict[str, Any]:
    try:
        resolution = resolve_approval(settings, approval_key, "approved")
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.") from error
    except SQLAlchemyError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Unable to save approval decision.") from error
    if settings.effective_mode.value == "HUMAN_APPROVED_DEMO":
        try:
            outcome = execute_approved_order(settings, approval_key)
            return {**resolution, "execution": outcome}
        except (MT5ConnectionError, MarketDataError) as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Approval saved, but MT5 data was unavailable to execute. No order was sent.",
            ) from error
        except PermissionError as error:
            return {**resolution, "execution": {"sent": False, "reasons": [str(error)]}}
        except SQLAlchemyError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Approval saved, but execution state could not be verified. No order was sent.",
            ) from error
    return resolution


@app.post("/api/approvals/{approval_key}/reject")
def post_reject(approval_key: str) -> dict[str, Any]:
    try:
        return resolve_approval(settings, approval_key, "rejected")
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.") from error
    except SQLAlchemyError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Unable to save approval decision.") from error


if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")


@app.get("/")
def serve_index() -> Response:
    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bundled UI not found. Run 'npm run build' in frontend or use the Vite dev server.",
        )
    return FileResponse(index)

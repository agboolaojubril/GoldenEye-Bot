from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError

from config.settings import load_settings
from connection.market_data import MarketDataError
from connection.mt5_connector import MT5ConnectionError
from monitoring.emergency_stop import EmergencyStopStore
from storage.database import configure_database, session_factory
from backend.services.dashboard_service import (
    activate_emergency_stop,
    dashboard_snapshot,
    sync_history,
)

settings = load_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_database(settings)
    yield


app = FastAPI(
    title="GoldenEye Dashboard API",
    version="1.0.0",
    description="Local, read-only trading dashboard data API with an emergency-stop control.",
    lifespan=lifespan,
)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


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

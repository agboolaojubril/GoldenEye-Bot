from __future__ import annotations

import time
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from storage.database import session_scope
from storage.models import EmergencyStopRow


@dataclass(frozen=True)
class EmergencyStopState:
    active: bool
    reason: str
    updated_at: int


class EmergencyStopStore:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def state(self) -> EmergencyStopState:
        with session_scope(self.factory) as session:
            row = session.get(EmergencyStopRow, "global")
        if row is None:
            return EmergencyStopState(active=False, reason="", updated_at=0)
        return EmergencyStopState(
            active=row.active, reason=row.reason, updated_at=row.updated_at
        )

    def is_active(self) -> bool:
        return self.state().active

    def activate(self, reason: str) -> EmergencyStopState:
        normalized = reason.strip()
        if not normalized:
            raise ValueError("Emergency-stop reason must not be empty")
        with session_scope(self.factory) as session:
            row = session.get(EmergencyStopRow, "global")
            if row is None:
                row = EmergencyStopRow(
                    name="global", active=True, reason=normalized, updated_at=int(time.time())
                )
                session.add(row)
            elif not row.active:
                row.active = True
                row.reason = normalized
                row.updated_at = int(time.time())
            elif normalized not in row.reason.split("; "):
                row.reason = f"{row.reason}; {normalized}"
                row.updated_at = int(time.time())
        return self.state()

    def clear(self) -> EmergencyStopState:
        with session_scope(self.factory) as session:
            row = session.get(EmergencyStopRow, "global")
            if row is None:
                row = EmergencyStopRow(
                    name="global", active=False, reason="manually_cleared",
                    updated_at=int(time.time()),
                )
                session.add(row)
            else:
                row.active = False
                row.reason = "manually_cleared"
                row.updated_at = int(time.time())
        return self.state()

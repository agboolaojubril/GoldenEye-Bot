from __future__ import annotations

from dataclasses import dataclass

from config.logging_config import get_logger
from config.settings import Settings
from connection.account_manager import AccountManager
from connection.market_data import MarketData
from connection.market_data_engine import MarketDataEngine
from connection.mt5_connector import MT5ConnectionError, MT5Connector
from execution.position_manager import PositionManager
from storage.database import configure_database, database_health, session_factory
from monitoring.emergency_stop import EmergencyStopState, EmergencyStopStore

logger = get_logger(__name__)


@dataclass(frozen=True)
class HealthCheck:
    name: str
    healthy: bool
    message: str
    safety_critical: bool = True


@dataclass(frozen=True)
class MonitorReport:
    checks: tuple[HealthCheck, ...]
    emergency_stop: EmergencyStopState

    @property
    def healthy(self) -> bool:
        return all(check.healthy for check in self.checks)


def run_monitor_once(settings: Settings, *, reset_stop: bool = False) -> MonitorReport:
    configure_database(settings)
    factory = session_factory()
    stop_store = EmergencyStopStore(factory)
    checks: list[HealthCheck] = []

    db_healthy = database_health(factory)
    checks.append(
        HealthCheck(
            name="database",
            healthy=db_healthy,
            message="database reachable" if db_healthy else "database health query failed",
        )
    )
    if not db_healthy:
        logger.critical("Database unavailable; monitoring cannot persist emergency-stop state")
        return MonitorReport(
            checks=tuple(checks),
            emergency_stop=EmergencyStopState(
                active=True, reason="database_unavailable_state_unpersisted", updated_at=0
            ),
        )

    if db_healthy:
        try:
            with MT5Connector(settings.mt5) as connector:
                account = AccountManager(connector).snapshot()
                checks.append(
                    HealthCheck(
                        name="account",
                        healthy=account.is_demo and account.trade_allowed,
                        message=(
                            f"mode={account.mode_label} trade_allowed={account.trade_allowed}"
                        ),
                    )
                )

                data_engine = MarketDataEngine(
                    connector,
                    MarketData(connector),
                    holidays=settings.broker_holiday_dates,
                    break_hours=settings.daily_break_hours,
                    early_close_dates=settings.early_close_day_dates,
                )
                for timeframe in ("D1", "H4", "H1", "M15", "M5"):
                    report = data_engine.health(settings.mt5.symbol, timeframe)
                    checks.append(
                        HealthCheck(
                            name=f"market_data_{timeframe}",
                            healthy=report.reliable,
                            message=(
                                f"candles={report.candle_count} stale={report.stale} "
                                f"missing={report.missing_candle_count}"
                            ),
                        )
                    )

                positions = PositionManager(connector).positions()
                unprotected = tuple(
                    position
                    for position in positions
                    if not position.has_stop_loss or not position.has_take_profit
                )
                checks.append(
                    HealthCheck(
                        name="position_protection",
                        healthy=not unprotected,
                        message=(
                            f"open={len(positions)} unprotected={len(unprotected)}"
                        ),
                    )
                )
        except MT5ConnectionError as error:
            checks.append(
                HealthCheck(name="mt5_connection", healthy=False, message=str(error))
            )
    else:
        checks.append(
            HealthCheck(
                name="mt5_connection",
                healthy=False,
                message="not checked because database health failed",
            )
        )

    critical_failures = tuple(
        check for check in checks if check.safety_critical and not check.healthy
    )
    if critical_failures:
        reason = "; ".join(f"{check.name}: {check.message}" for check in critical_failures)
        stop_store.activate(reason)
    elif reset_stop and not critical_failures:
        stop_store.clear()

    state = stop_store.state()
    for check in checks:
        log = logger.info if check.healthy else logger.error
        log("Health %s: %s (%s)", check.name, "OK" if check.healthy else "ALERT", check.message)
    logger.info(
        "Emergency stop active=%s reason=%s",
        state.active,
        state.reason or "-",
    )
    return MonitorReport(checks=tuple(checks), emergency_stop=state)

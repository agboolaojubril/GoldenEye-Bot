from __future__ import annotations

import time
from typing import Any

import MetaTrader5 as mt5

from config.logging_config import get_logger
from config.settings import MT5Settings

logger = get_logger(__name__)


class MT5ConnectionError(RuntimeError):
    pass


class LiveAccountBlockedError(MT5ConnectionError):
    pass


class MT5Connector:
    def __init__(
        self,
        settings: MT5Settings | None = None,
        *,
        allow_real_account: bool = False,
    ) -> None:
        self.settings = settings or MT5Settings()
        self._allow_real_account = allow_real_account
        self.server_time_offset_seconds: float = 0.0

    @staticmethod
    def last_error() -> str:
        code, message = mt5.last_error()
        return f"{code}: {message}"

    @property
    def connected(self) -> bool:
        try:
            return mt5.terminal_info() is not None
        except Exception:
            return False

    def require_connection(self) -> None:
        if not self.connected:
            raise MT5ConnectionError("MT5 terminal is not connected")

    def connect(self) -> None:
        if self.connected:
            self.verify_account()
            self.refresh_server_time_offset()
            return

        arguments: dict[str, Any] = {"path": self.settings.path, "timeout": 60}
        credentials = self._credential_arguments()
        if credentials is not None:
            arguments.update(credentials)

        if not mt5.initialize(**arguments):
            raise MT5ConnectionError(f"mt5.initialize failed ({self.last_error()})")

        try:
            self.verify_account()
        except Exception:
            mt5.shutdown()
            raise

        self.refresh_server_time_offset()
        logger.info("MT5 connected to server=%s", self._server_name())

    def refresh_server_time_offset(self) -> None:
        tick = mt5.symbol_info_tick(self.settings.symbol)
        if tick is None:
            logger.warning("Cannot calibrate broker clock; tick freshness checks are disabled")
            return
        self.server_time_offset_seconds = float(tick.time) - time.time()
        logger.info(
            "Broker clock offset: %+.0f seconds relative to this PC",
            self.server_time_offset_seconds,
        )

    def disconnect(self) -> None:
        if self.connected:
            mt5.shutdown()
            logger.info("MT5 connection closed")

    def verify_account(self) -> None:
        account = self._wait_for_account()
        if account is None:
            raise MT5ConnectionError(f"Account information unavailable ({self.last_error()})")
        if account.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO and not self._allow_real_account:
            raise LiveAccountBlockedError(
                f"Account {account.login} on {account.server} is not a demo account; "
                "trading is blocked"
            )
        if not account.trade_allowed:
            raise MT5ConnectionError("Broker reports trading is not allowed on this account")
        logger.info("Verified demo account login=%s server=%s", account.login, account.server)

    def account_raw(self) -> Any:
        self.require_connection()
        account = mt5.account_info()
        if account is None:
            raise MT5ConnectionError(f"Account information unavailable ({self.last_error()})")
        return account

    def terminal_raw(self) -> Any:
        self.require_connection()
        terminal = mt5.terminal_info()
        if terminal is None:
            raise MT5ConnectionError(f"Terminal information unavailable ({self.last_error()})")
        return terminal

    def _wait_for_account(self, attempts: int = 5, delay: float = 0.2) -> Any:
        for _ in range(attempts):
            account = mt5.account_info()
            if account is not None:
                return account
            time.sleep(delay)
        return None

    def _server_name(self) -> str:
        account = mt5.account_info()
        return account.server if account is not None else "unknown"

    def _credential_arguments(self) -> dict[str, Any] | None:
        login = self.settings.login
        password = self.settings.password
        server = self.settings.server
        supplied = (login is not None, password is not None, bool(server))
        if not any(supplied):
            return None
        if not all(supplied):
            raise MT5ConnectionError(
                "MT5_LOGIN, MT5_PASSWORD and MT5_SERVER must be supplied together or omitted together"
            )
        return {
            "login": login,
            "password": password.get_secret_value(),
            "server": server,
        }

    def __enter__(self) -> MT5Connector:
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.disconnect()

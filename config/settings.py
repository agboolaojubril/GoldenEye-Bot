from __future__ import annotations

from datetime import date
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class TradingMode(str, Enum):
    ANALYSIS_ONLY = "ANALYSIS_ONLY"
    HUMAN_APPROVED_DEMO = "HUMAN_APPROVED_DEMO"
    DEMO_AUTONOMOUS = "DEMO_AUTONOMOUS"
    LIVE_AUTONOMOUS = "LIVE_AUTONOMOUS"


class CoreSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GOLDEN_EYE_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    environment: str = "development"
    log_level: str = "INFO"
    trading_mode: TradingMode = TradingMode.ANALYSIS_ONLY
    db_url: str = "sqlite:///data/golden_eye.db"
    timezone: str = "UTC"
    broker_holidays: str = "2025-12-25,2026-01-01,2026-04-03,2026-12-25,2027-01-01"
    daily_break_server_hours: str = "23,0"
    early_close_dates: str = "2026-05-25,2026-06-19,2026-07-03,2026-09-07,2026-11-26,2026-11-27"

    demo_authorized: bool = False
    live_authorized: bool = False
    live_validation_passed: bool = False
    live_forward_demo_passed: bool = False
    live_recovery_tests_passed: bool = False
    live_risk_confirmed: bool = False
    live_broker_execution_verified: bool = False


class MT5Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MT5_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    path: str = r"C:\Program Files\MetaTrader 5\terminal64.exe"
    login: int | None = None
    password: SecretStr | None = None
    server: str | None = None
    symbol: str = "XAUUSD"


class DashboardSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DASHBOARD_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    username: str | None = None
    password_hash: SecretStr | None = None
    secret_key: SecretStr | None = None


class AISettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AI_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    provider: str = "none"
    api_key: SecretStr | None = None
    base_url: str = "https://api.openai.com/v1/chat/completions"
    model: str = "gpt-4o-mini"
    timeout_seconds: float = 10.0


class NewsSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GOLDEN_EYE_NEWS_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    provider: str = "none"
    file_path: str | None = None
    max_staleness_seconds: int = 3600


class Settings(BaseModel):
    core: CoreSettings = Field(default_factory=CoreSettings)
    mt5: MT5Settings = Field(default_factory=MT5Settings)
    dashboard: DashboardSettings = Field(default_factory=DashboardSettings)
    ai: AISettings = Field(default_factory=AISettings)
    news: NewsSettings = Field(default_factory=NewsSettings)

    @property
    def mode_blockers(self) -> tuple[str, ...]:
        requested = self.core.trading_mode
        if requested is TradingMode.ANALYSIS_ONLY:
            return ()
        if requested in {TradingMode.HUMAN_APPROVED_DEMO, TradingMode.DEMO_AUTONOMOUS}:
            return () if self.core.demo_authorized else ("DEMO_AUTHORIZED=false",)
        blockers = [
            name
            for name, passed in (
                ("LIVE_AUTHORIZED", self.core.live_authorized),
                ("VALIDATION_PASSED", self.core.live_validation_passed),
                ("FORWARD_DEMO_PASSED", self.core.live_forward_demo_passed),
                ("RECOVERY_TESTS_PASSED", self.core.live_recovery_tests_passed),
                ("RISK_CONFIRMED", self.core.live_risk_confirmed),
                ("BROKER_EXECUTION_VERIFIED", self.core.live_broker_execution_verified),
            )
            if not passed
        ]
        if self.core.environment != "production":
            blockers.insert(0, "ENVIRONMENT!=production")
        return tuple(blockers)

    @property
    def effective_mode(self) -> TradingMode:
        if self.mode_blockers:
            return TradingMode.ANALYSIS_ONLY
        return self.core.trading_mode

    @property
    def orders_permitted(self) -> bool:
        return self.effective_mode is not TradingMode.ANALYSIS_ONLY

    @property
    def broker_holiday_dates(self) -> frozenset[date]:
        return parse_holidays(self.core.broker_holidays)

    @property
    def daily_break_hours(self) -> frozenset[int]:
        return frozenset(int(item) for item in self.core.daily_break_server_hours.split(",") if item.strip())

    @property
    def early_close_day_dates(self) -> frozenset[date]:
        return parse_holidays(self.core.early_close_dates)

    @property
    def database_path(self) -> Path:
        prefix = "sqlite:///"
        if self.core.db_url.startswith(prefix):
            return PROJECT_ROOT / self.core.db_url.removeprefix(prefix)
        raise ValueError("Only SQLite URLs are supported in Stage 1")


def parse_holidays(raw: str) -> frozenset[date]:
    return frozenset(date.fromisoformat(item) for item in raw.split(",") if item.strip())


def load_settings() -> Settings:
    return Settings()

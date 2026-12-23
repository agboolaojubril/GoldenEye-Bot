from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

if getattr(sys, "frozen", False):
    _ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    _ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from config.logging_config import configure_logging, get_logger
from config.settings import PROJECT_ROOT, Settings, TradingMode, load_settings

logger = get_logger("golden_eye.desktop")


def app_root() -> Path:
    frozen = getattr(sys, "frozen", False)
    if frozen:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return PROJECT_ROOT


def user_data_dir() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        directory = base / "GoldenEye"
        directory.mkdir(parents=True, exist_ok=True)
        return directory
    return PROJECT_ROOT


EMPTY_CREDENTIAL_KEYS = (
    "MT5_LOGIN=",
    "MT5_PASSWORD=",
    "DASHBOARD_PASSWORD_HASH=",
    "DASHBOARD_SECRET_KEY=",
    "AI_API_KEY=",
)


def sanitize_env_text(text: str) -> str:
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if any(stripped.startswith(key) and stripped == key for key in EMPTY_CREDENTIAL_KEYS):
            lines.append(f"# {stripped}  # set locally only, or leave commented")
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


def startup_validation(
    settings: Settings, *, root: Path | None = None, config_dir: Path | None = None
) -> dict[str, object]:
    root = root or app_root()
    config_dir = config_dir or root
    env_file = config_dir / ".env"
    created_env = False
    example = root / ".env.example"
    if not env_file.is_file() and example.is_file():
        env_file.write_text(sanitize_env_text(example.read_text(encoding="utf-8")), encoding="utf-8")
        created_env = True
        logger.info("Created local .env from .env.example; no credentials were added")

    if settings.effective_mode is TradingMode.LIVE_AUTONOMOUS:
        raise RuntimeError("Live autonomous mode is never permitted in the desktop launcher")
    if settings.orders_permitted and not settings.core.demo_authorized:
        raise RuntimeError("Demo authorization is required for any order-permitting mode")

    from backend.api.auth import auth_configured
    from backend.services.dashboard_service import _news_decision

    news = _news_decision(settings, int(time.time()))
    return {
        "root": str(root),
        "config_dir": str(config_dir),
        "env_created": created_env,
        "requested_mode": settings.core.trading_mode.value,
        "effective_mode": settings.effective_mode.value,
        "orders_permitted": settings.orders_permitted,
        "mode_blockers": list(settings.mode_blockers),
        "news_allow_new_entries": news.allow_new_entries,
        "news_reasons": list(news.reasons),
        "dashboard_auth_configured": auth_configured(settings),
        "bundled_ui": (root / "frontend" / "dist" / "index.html").is_file(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GOLDEN EYE local desktop launcher")
    parser.add_argument("--port", type=int, default=int(os.getenv("GOLDEN_EYE_DESKTOP_PORT", "8000")))
    parser.add_argument("--no-browser", action="store_true", help="Do not open the local browser")
    parser.add_argument("--validate-only", action="store_true", help="Run startup validation and exit")
    args = parser.parse_args(argv)

    if args.port < 1024 or args.port > 65535:
        logger.error("Desktop port must be between 1024 and 65535")
        return 1
    root = app_root()
    config_dir = user_data_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    os.chdir(config_dir)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    if getattr(sys, "frozen", False):
        db_path = (config_dir / "data" / "golden_eye.db").as_posix().lstrip("/")
        os.environ.setdefault("GOLDEN_EYE_DB_URL", f"sqlite:///{db_path}")

    settings = load_settings()
    configure_logging(settings.core.log_level)
    report = startup_validation(settings, root=root, config_dir=config_dir)
    logger.info("Startup validation: %s", report)
    if args.validate_only:
        return 0

    import uvicorn

    url = f"http://127.0.0.1:{args.port}"
    logger.info("Starting loopback dashboard at %s (Ctrl+C to stop)", url)
    if not args.no_browser:
        import threading
        import webbrowser

        def _open() -> None:
            time.sleep(1.5)
            webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()
    uvicorn.run("backend.api.app:app", host="127.0.0.1", port=args.port, log_level=settings.core.log_level.lower())
    return 0


if __name__ == "__main__":
    sys.exit(main())

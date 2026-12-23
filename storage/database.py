from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from config.settings import Settings, load_settings
from storage.models import Base

_ENGINE: Engine | None = None
_SESSION_FACTORY: sessionmaker[Session] | None = None


def build_engine(db_url: str) -> Engine:
    options: dict = {"echo": False, "future": True}
    if db_url.startswith("sqlite"):
        path = db_url.split("sqlite:///", 1)[-1].split("?", 1)[0]
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        options["connect_args"] = {"check_same_thread": False}
    return create_engine(db_url, **options)


def configure_database(settings: Settings | None = None) -> Engine:
    global _ENGINE, _SESSION_FACTORY
    active = settings or load_settings()
    _ENGINE = build_engine(active.core.db_url)
    _SESSION_FACTORY = sessionmaker(bind=_ENGINE, expire_on_commit=False)
    Base.metadata.create_all(_ENGINE)
    return _ENGINE


def create_test_session_factory(db_url: str) -> sessionmaker[Session]:
    engine = build_engine(db_url)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def session_factory() -> sessionmaker[Session]:
    if _SESSION_FACTORY is None:
        configure_database()
    if _SESSION_FACTORY is None:
        raise RuntimeError("Database session factory could not be configured")
    return _SESSION_FACTORY


@contextmanager
def session_scope(factory: sessionmaker[Session] | None = None) -> Iterator[Session]:
    active = factory or session_factory()
    session = active()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def database_health(factory: sessionmaker[Session] | None = None) -> bool:
    active = factory or session_factory()
    try:
        with active() as session:
            session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False

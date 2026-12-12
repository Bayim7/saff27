import os
from collections.abc import Generator
from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine


def _resolve_database_url() -> str:
    raw_url = os.getenv("DATABASE_URL", "").strip()
    if not raw_url:
        return "sqlite:///./saff27.db"
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql+psycopg2://", 1)
    if raw_url.startswith("postgresql://"):
        return raw_url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return raw_url


DATABASE_URL = _resolve_database_url()

_is_sqlite = DATABASE_URL.startswith("sqlite")
_connect_args = {"check_same_thread": False} if _is_sqlite else {}

engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args=_connect_args,
    pool_pre_ping=not _is_sqlite,
)


def _run_safe_migrations() -> None:
    """Apply idempotent column migrations on existing databases before queries run."""
    with engine.begin() as conn:
        if _is_sqlite:
            columns = {
                row[1]
                for row in conn.execute(text("PRAGMA table_info(jamaahslot)")).fetchall()
            }
            if "audience" not in columns:
                conn.execute(
                    text(
                        "ALTER TABLE jamaahslot ADD COLUMN audience VARCHAR NOT NULL DEFAULT 'all'"
                    )
                )
        else:
            conn.execute(
                text(
                    "ALTER TABLE jamaahslot ADD COLUMN IF NOT EXISTS audience VARCHAR NOT NULL DEFAULT 'all'"
                )
            )


def create_db_and_tables() -> None:
    SQLModel.metadata.create_all(engine)
    _run_safe_migrations()


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session

"""Integration test for PostgreSQL connectivity via SQLAlchemy."""

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text
from sqlalchemy.exc import OperationalError

# POSTGRES_HOST / _PORT / _USER / _DB / _PASSWORD may come from qualix/.env (never committed).
load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)


def _build_database_url() -> URL:
    """Build a Postgres URL from environment variables with sensible defaults.

    URL.create quotes the password, so characters such as @ : / # are safe.
    """
    return URL.create(
        "postgresql+psycopg",
        username=os.getenv("POSTGRES_USER", "qualix"),
        password=os.getenv("POSTGRES_PASSWORD", "qualix"),
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=os.getenv("POSTGRES_DB", "qualix"),
        query={"connect_timeout": "10"},
    )


@pytest.mark.integration
def test_postgres_connection_roundtrip():
    """Ensure the Postgres service accepts connections and basic queries."""
    engine = create_engine(_build_database_url(), pool_pre_ping=True, pool_size=1)
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1"))
            assert result.scalar_one() == 1
    except OperationalError as exc:  # pragma: no cover - exercised in integration runs
        pytest.fail(f"Failed to connect to Postgres: {exc}")
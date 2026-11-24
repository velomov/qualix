"""Integration test for PostgreSQL connectivity via SQLAlchemy."""

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text
from sqlalchemy.exc import OperationalError

# POSTGRES_HOST / _PORT / _USER / _DB / _PASSWORD may come from dev/.env (never committed).
load_dotenv(Path(__file__).resolve().parents[3] / "dev" / ".env", override=False)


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


@pytest.fixture(scope="module")
def postgres_url():
    """The test server's URL; the tests are skipped when it is unreachable (docker compose up)."""
    try:
        import psycopg  # noqa: F401  (driver presence check)
    except ImportError:
        pytest.skip("psycopg is not installed (pip install qualix[postgresql])")
    url = _build_database_url()
    engine = create_engine(url, pool_pre_ping=True, pool_size=1)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable: {str(exc).splitlines()[0]}")
    finally:
        engine.dispose()
    return url


@pytest.mark.external
def test_postgres_connection_roundtrip(postgres_url):
    """The Postgres service accepts connections and basic queries."""
    engine = create_engine(postgres_url, pool_pre_ping=True, pool_size=1)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar_one() == 1


@pytest.mark.external
def test_report_store_on_postgres(postgres_url, tmp_path):
    """The SQL history works on PostgreSQL: schema, views and the generic metrics table."""
    import uuid

    from qualix.reports.store import SqlReportStore

    project = f"pytest-{uuid.uuid4().hex[:8]}"
    store = SqlReportStore(postgres_url, str(tmp_path))
    event = {
        "event_id": str(uuid.uuid4()),
        "timestamp": "2026-01-02T03:04:05.000000Z",
        "project": project,
        "component": "c",
        "module": "m",
        "report_type": "unit_test",
        "tool": "junit",
        "schema_version": "1.1",
        "data": {"tests": {"total": 2, "passed": 1, "failed": 1, "skipped": 0, "error": 0}},
    }
    store.append(event)
    assert store.load(project) == [event]
    with store.engine.connect() as conn:
        value = conn.execute(
            text(
                "SELECT value FROM report_metrics_flat WHERE project = :p AND name = 'tests.failed'"
            ),
            {"p": project},
        ).scalar_one()
    assert value == 1

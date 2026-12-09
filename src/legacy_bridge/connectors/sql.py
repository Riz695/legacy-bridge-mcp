"""SQL connector for the ORION ERP (SQLite locally, Postgres in Docker / production).

The connector never trusts the layer above it. Every query runs:

* in a **read-only** session (SQLite ``mode=ro`` URI; Postgres
  ``SET TRANSACTION READ ONLY``), so even a guard bypass cannot write;
* under a **statement timeout** (SQLite progress handler; Postgres
  ``statement_timeout``), so a runaway query cannot hurt the legacy box.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, OperationalError, SQLAlchemyError

from legacy_bridge.protocol.registry import ToolError


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, dt.date | dt.datetime):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    return value


class SqlConnector:
    def __init__(self, url: str, *, timeout_s: float = 5.0) -> None:
        self.url = url
        self.timeout_s = timeout_s
        parsed = make_url(url)
        self.dialect = "postgres" if parsed.get_backend_name().startswith("postgres") else "sqlite"

        if self.dialect == "sqlite":
            path = parsed.database
            if not path:
                raise ValueError("SQLite URL needs a file path")

            def connect() -> sqlite3.Connection:
                # mode=ro: the SQLite library itself rejects every write.
                return sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)

            self.engine = create_engine("sqlite://", creator=connect)
        else:
            self.engine = create_engine(url, pool_pre_ping=True)

            @event.listens_for(self.engine, "begin")
            def _read_only(conn: Any) -> None:  # pragma: no cover - exercised with Postgres
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                conn.exec_driver_sql(f"SET LOCAL statement_timeout = {int(self.timeout_s * 1000)}")

    def close(self) -> None:
        self.engine.dispose()

    def run(self, sql: str, params: dict[str, Any] | None = None) -> QueryResult:
        try:
            with self.engine.connect() as conn:
                if self.dialect == "sqlite":
                    raw = conn.connection.driver_connection
                    deadline = time.monotonic() + self.timeout_s
                    # Returning non-zero aborts the running statement.
                    raw.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
                try:
                    result = conn.execute(text(sql), params or {})
                    columns = list(result.keys())
                    rows = [[_jsonable(v) for v in row] for row in result.fetchall()]
                finally:
                    if self.dialect == "sqlite":
                        raw.set_progress_handler(None, 0)
                    conn.rollback()
        except (OperationalError, DBAPIError) as exc:
            raise ToolError(self._explain(exc)) from exc
        except SQLAlchemyError as exc:
            raise ToolError(f"Database error: {exc}") from exc
        return QueryResult(columns, rows)

    def _explain(self, exc: DBAPIError) -> str:
        message = str(exc.orig) if exc.orig is not None else str(exc)
        lowered = message.lower()
        if (
            "interrupted" in lowered
            or "statement timeout" in lowered
            or "canceling statement" in lowered
        ):
            return f"Query timed out after {self.timeout_s:g}s and was cancelled."
        if "readonly" in lowered or "read-only" in lowered or "read only" in lowered:
            return "Rejected by the database: this connection is read-only."
        return f"Database error: {message.splitlines()[0]}"

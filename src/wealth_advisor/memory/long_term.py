"""Long-term memory: what earlier runs found and what reviewers decided."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import NamedTuple, Protocol

from pydantic import ValidationError

from wealth_advisor.errors import MemoryStoreError
from wealth_advisor.models import AdvisoryReport, CRMProfile, Decision

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, client_id TEXT NOT NULL, created_at TEXT NOT NULL,
    status TEXT NOT NULL, summary TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS findings (
    run_id TEXT NOT NULL REFERENCES runs, finding_id TEXT NOT NULL, title TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    run_id TEXT NOT NULL REFERENCES runs, recommendation_id TEXT NOT NULL,
    decision TEXT NOT NULL, note TEXT
);
CREATE TABLE IF NOT EXISTS crm_cache (
    client_id TEXT PRIMARY KEY, profile TEXT NOT NULL, fetched_at TEXT NOT NULL
);
"""


class CachedProfile(NamedTuple):
    profile: CRMProfile
    fetched_on: date


class PastDecision(NamedTuple):
    decision: Decision
    decided_on: date
    note: str | None


class PastRun(NamedTuple):
    run_id: str
    created_at: str
    status: str
    summary: str


class LongTermMemory(Protocol):
    """All methods raise `MemoryStoreError` on failure."""

    def save_profile(self, profile: CRMProfile) -> None: ...
    def cached_profile(self, client_id: str) -> CachedProfile | None: ...
    def save_report(self, report: AdvisoryReport) -> None: ...
    def first_seen(self, client_id: str) -> dict[str, date]: ...
    def past_decisions(self, client_id: str) -> dict[str, PastDecision]: ...
    def history(self, client_id: str, limit: int = 10) -> list[PastRun]: ...


class SQLiteMemory:
    """Opens a connection per operation, so a missing or broken file fails only that call."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self._path)
            connection.executescript(_SCHEMA)
            with connection:
                yield connection
        except (sqlite3.Error, OSError) as exc:
            raise MemoryStoreError(f"Long-term memory unavailable: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

    def save_profile(self, profile: CRMProfile) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO crm_cache VALUES (?, ?, ?)",
                (profile.client_id, profile.model_dump_json(), datetime.now(UTC).isoformat()),
            )

    def cached_profile(self, client_id: str) -> CachedProfile | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT profile, fetched_at FROM crm_cache WHERE client_id = ?", (client_id,)
            ).fetchone()
        if row is None:
            return None
        try:
            return CachedProfile(CRMProfile.model_validate_json(row[0]), _day(row[1]))
        except (ValidationError, ValueError) as exc:
            raise MemoryStoreError("Cached CRM profile is unreadable") from exc

    def save_report(self, report: AdvisoryReport) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
                (
                    report.run_id,
                    report.client_id,
                    report.generated_at.isoformat(),
                    report.status.value,
                    report.summary,
                ),
            )
            db.executemany(
                "INSERT INTO findings VALUES (?, ?, ?)",
                [(report.run_id, f.id, f.title) for f in report.findings],
            )
            human = (Decision.APPROVED, Decision.EDITED, Decision.REJECTED)
            db.executemany(
                "INSERT INTO decisions VALUES (?, ?, ?, ?)",
                [
                    (report.run_id, r.id, r.decision.value, r.reviewer_note)
                    for r in report.recommendations
                    if r.decision in human
                ],
            )

    def first_seen(self, client_id: str) -> dict[str, date]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT finding_id, MIN(created_at) FROM findings JOIN runs USING (run_id) "
                "WHERE client_id = ? GROUP BY finding_id",
                (client_id,),
            ).fetchall()
        return {finding_id: _day(created) for finding_id, created in rows}

    def past_decisions(self, client_id: str) -> dict[str, PastDecision]:
        """Return the latest human decision for each recommendation."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT recommendation_id, decision, created_at, note "
                "FROM decisions JOIN runs USING (run_id) WHERE client_id = ? ORDER BY created_at",
                (client_id,),
            ).fetchall()
        return {r[0]: PastDecision(Decision(r[1]), _day(r[2]), r[3]) for r in rows}

    def history(self, client_id: str, limit: int = 10) -> list[PastRun]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT run_id, created_at, status, summary FROM runs "
                "WHERE client_id = ? ORDER BY created_at DESC LIMIT ?",
                (client_id, limit),
            ).fetchall()
        return [PastRun(*row) for row in rows]


def _day(timestamp: str) -> date:
    return datetime.fromisoformat(timestamp).date()

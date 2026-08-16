"""SQLite persistence.

The store is what makes this a daily tool rather than a one-shot script: it
remembers which postings existed on the previous run so each morning's output can
lead with what is actually new, and it holds triage state (status, dismissals)
that a re-poll must never clobber.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .models import (
    GRAD_RANK,
    SPONSORSHIP_RANK,
    TIER_RANK,
    AppStatus,
    Evidence,
    Posting,
    Region,
)

log = logging.getLogger("atspoll.store")

SCHEMA_VERSION = 5

# Columns refreshed from the API on every poll. User triage columns are absent
# here on purpose so an upsert cannot overwrite them.
_REFRESHED = (
    "title", "location", "url", "posted_at", "description_text",
    "early_career_tag", "sponsorship_verdict", "grad_window", "stated_yoe",
    "matched_evidence", "clearance_gated", "grad_window_text", "department",
    "posted_at_field", "company_name", "region", "yoe_conflict",
    "recruiter", "hiring_manager",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    stats TEXT
);

CREATE TABLE IF NOT EXISTS postings (
    key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    company TEXT NOT NULL,
    company_name TEXT,
    job_id TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT,
    url TEXT,
    posted_at TEXT NOT NULL,
    description_text TEXT,
    early_career_tag TEXT,
    sponsorship_verdict TEXT,
    grad_window TEXT,
    stated_yoe INTEGER,
    yoe_conflict INTEGER DEFAULT 0,
    matched_evidence TEXT,
    clearance_gated INTEGER DEFAULT 0,
    grad_window_text TEXT,
    department TEXT,
    posted_at_field TEXT,
    region TEXT,
    recruiter TEXT,
    hiring_manager TEXT,
    contacts_checked_at TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    first_seen_run INTEGER NOT NULL,
    last_seen_run INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'not_applied',
    applied_at TEXT,
    dismissed INTEGER NOT NULL DEFAULT 0,
    dismissed_at TEXT,
    notes TEXT
);

CREATE INDEX IF NOT EXISTS idx_postings_posted_at ON postings(posted_at DESC);
CREATE INDEX IF NOT EXISTS idx_postings_verdict ON postings(sponsorship_verdict);
CREATE INDEX IF NOT EXISTS idx_postings_tier ON postings(early_career_tag);
CREATE INDEX IF NOT EXISTS idx_postings_company ON postings(company);
CREATE INDEX IF NOT EXISTS idx_postings_first_seen_run ON postings(first_seen_run);

CREATE TABLE IF NOT EXISTS unresolved (
    run_id INTEGER NOT NULL,
    source TEXT NOT NULL,
    slug TEXT NOT NULL,
    error TEXT,
    PRIMARY KEY (run_id, source, slug)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_cutoff(hours: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(
        timespec="seconds")


def _rank_case(column: str, ranks: dict[str, int]) -> str:
    whens = " ".join(f"WHEN '{k}' THEN {v}" for k, v in ranks.items())
    return f"CASE {column} {whens} ELSE 99 END"


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(_SCHEMA)
        self._migrate()
        self.conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )

    def _migrate(self) -> None:
        cols = {row[1] for row in self.conn.execute("PRAGMA table_info(postings)")}
        if "region" not in cols:
            self.conn.execute("ALTER TABLE postings ADD COLUMN region TEXT")
        if "yoe_conflict" not in cols:
            self.conn.execute(
                "ALTER TABLE postings ADD COLUMN yoe_conflict INTEGER DEFAULT 0")
        if "recruiter" not in cols:
            self.conn.execute("ALTER TABLE postings ADD COLUMN recruiter TEXT")
        if "hiring_manager" not in cols:
            self.conn.execute(
                "ALTER TABLE postings ADD COLUMN hiring_manager TEXT")
        if "contacts_checked_at" not in cols:
            self.conn.execute(
                "ALTER TABLE postings ADD COLUMN contacts_checked_at TEXT")
        self.conn.execute(
            "UPDATE postings SET region = 'UNKNOWN' WHERE region IS NULL OR region = ''"
        )
        self.conn.execute(
            "UPDATE postings SET yoe_conflict = 0 WHERE yoe_conflict IS NULL"
        )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- runs ------------------------------------------------------------

    def start_run(self) -> int:
        cur = self.conn.execute("INSERT INTO runs(started_at) VALUES(?)", (_now(),))
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, stats: dict[str, Any]) -> None:
        self.conn.execute(
            "UPDATE runs SET finished_at = ?, stats = ? WHERE id = ?",
            (_now(), json.dumps(stats, default=str), run_id),
        )

    def latest_run_id(self) -> int | None:
        row = self.conn.execute(
            "SELECT id FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return int(row["id"]) if row else None

    def last_run(self) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()

    # -- writes ----------------------------------------------------------

    def upsert_postings(self, run_id: int, postings: Iterable[Posting]) -> list[str]:
        """Insert or refresh postings. Returns the keys first seen in this run."""
        new_keys: list[str] = []
        now = _now()
        self.conn.execute("BEGIN")
        for posting in postings:
            values = {
                "key": posting.key,
                "source": posting.source,
                "company": posting.company,
                "company_name": posting.company_name,
                "job_id": posting.job_id,
                "title": posting.title,
                "location": posting.location,
                "url": posting.url,
                "posted_at": posting.posted_at.astimezone(timezone.utc).isoformat(),
                "description_text": posting.description_text,
                "early_career_tag": str(posting.early_career_tag),
                "sponsorship_verdict": str(posting.sponsorship_verdict),
                "grad_window": str(posting.grad_window),
                "stated_yoe": posting.stated_yoe,
                "yoe_conflict": int(bool(posting.yoe_conflict)),
                "matched_evidence": json.dumps(
                    [e.as_dict() for e in posting.matched_evidence]),
                "clearance_gated": int(posting.clearance_gated),
                "grad_window_text": posting.grad_window_text,
                "department": posting.department,
                "posted_at_field": posting.posted_at_field,
                "region": posting.region,
                "recruiter": posting.recruiter,
                "hiring_manager": posting.hiring_manager,
                "first_seen_at": now,
                "last_seen_at": now,
                "first_seen_run": run_id,
                "last_seen_run": run_id,
            }
            columns = ", ".join(values)
            placeholders = ", ".join(f":{c}" for c in values)
            # first_seen_* and the triage columns are deliberately absent from the
            # update list: a posting seen again is not new again, and a re-poll
            # must not reset a status I set by hand.
            updates = ", ".join(
                f"{c} = COALESCE(excluded.{c}, postings.{c})"
                if c in ("recruiter", "hiring_manager")
                else f"{c} = excluded.{c}"
                for c in _REFRESHED
            )
            existed = self.conn.execute(
                "SELECT 1 FROM postings WHERE key = ?", (posting.key,)
            ).fetchone()
            self.conn.execute(
                f"INSERT INTO postings ({columns}) VALUES ({placeholders}) "
                f"ON CONFLICT(key) DO UPDATE SET {updates}, "
                "last_seen_at = excluded.last_seen_at, "
                "last_seen_run = excluded.last_seen_run",
                values,
            )
            if not existed:
                new_keys.append(posting.key)
        self.conn.execute("COMMIT")
        return new_keys

    def record_unresolved(self, run_id: int, source: str, slug: str,
                          error: str | None) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO unresolved(run_id, source, slug, error) "
            "VALUES(?, ?, ?, ?)",
            (run_id, source, slug, error),
        )

    def unresolved_for_run(self, run_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM unresolved WHERE run_id = ? ORDER BY source, slug", (run_id,)
        ).fetchall()

    def set_status(self, key: str, status: str) -> None:
        applied_at = _now() if status == AppStatus.APPLIED else None
        if applied_at:
            self.conn.execute(
                "UPDATE postings SET status = ?, "
                "applied_at = COALESCE(applied_at, ?) WHERE key = ?",
                (status, applied_at, key),
            )
        else:
            self.conn.execute(
                "UPDATE postings SET status = ? WHERE key = ?", (status, key))

    def set_dismissed(self, key: str, dismissed: bool = True) -> None:
        self.conn.execute(
            "UPDATE postings SET dismissed = ?, dismissed_at = ? WHERE key = ?",
            (int(dismissed), _now() if dismissed else None, key),
        )

    def set_contacts(self, key: str, recruiter: str | None = None,
                     hiring_manager: str | None = None, *,
                     checked: bool = True) -> None:
        """Fill names without wiping a value we already have."""
        self.conn.execute(
            "UPDATE postings SET recruiter = COALESCE(?, recruiter), "
            "hiring_manager = COALESCE(?, hiring_manager), "
            "contacts_checked_at = CASE WHEN ? THEN ? ELSE contacts_checked_at END "
            "WHERE key = ?",
            (recruiter, hiring_manager, int(checked),
             _now() if checked else None, key),
        )

    # -- reads -----------------------------------------------------------

    def query(
        self,
        *,
        days: int | None = 14,
        verdicts: Sequence[str] | None = None,
        tiers: Sequence[str] | None = None,
        companies: Sequence[str] | None = None,
        sources: Sequence[str] | None = None,
        grad_windows: Sequence[str] | None = None,
        statuses: Sequence[str] | None = None,
        regions: Sequence[str] | None = None,
        search: str | None = None,
        include_dismissed: bool = False,
        only_new: bool = False,
        live_only: bool = True,
        sort: str = "default",
        limit: int | None = None,
        new_window_hours: int = 24,
    ) -> list[sqlite3.Row]:
        latest = self.latest_run_id() or 0
        new_cutoff = _new_cutoff(new_window_hours)
        where = ["1 = 1"]
        params: list[Any] = []

        if days is not None:
            cutoff = datetime.now(timezone.utc) - timedelta(days=days)
            where.append("posted_at >= ?")
            params.append(cutoff.isoformat())
        for column, values in (("sponsorship_verdict", verdicts),
                               ("early_career_tag", tiers),
                               ("company", companies),
                               ("source", sources),
                               ("grad_window", grad_windows),
                               ("status", statuses),
                               ("region", regions if regions is not None else (
                                   str(Region.US), str(Region.UNKNOWN)))):
            if values:
                where.append(f"{column} IN ({', '.join('?' for _ in values)})")
                params.extend(values)
        if search:
            where.append("(LOWER(title) LIKE ? OR LOWER(company) LIKE ? "
                         "OR LOWER(location) LIKE ?)")
            needle = f"%{search.lower()}%"
            params.extend([needle, needle, needle])
        if not include_dismissed:
            where.append("dismissed = 0")
        if only_new:
            where.append("first_seen_at >= ?")
            params.append(new_cutoff)
        if live_only and latest:
            where.append("last_seen_run = ?")
            params.append(latest)

        orders = {
            "default": (
                "posted_at DESC, "
                f"{_rank_case('sponsorship_verdict', SPONSORSHIP_RANK)} ASC, "
                f"{_rank_case('early_career_tag', TIER_RANK)} ASC"
            ),
            "newest": "posted_at DESC",
            "oldest": "posted_at ASC",
            "tier": (f"{_rank_case('early_career_tag', TIER_RANK)} ASC, "
                     "posted_at DESC"),
            "company": "company ASC, posted_at DESC",
            "grad": (f"{_rank_case('grad_window', GRAD_RANK)} ASC, posted_at DESC"),
            "applied": (
                "CASE WHEN applied_at IS NULL THEN 1 ELSE 0 END, "
                "applied_at DESC, posted_at DESC"
            ),
        }
        order = orders.get(sort, orders["default"])
        # YOE conflicts and OUTSIDE the graduation window sink, never drop.
        # Recency sits above sponsorship: a SILENT posted this morning outranks
        # a YES from last week. Funnel position is the scarcer resource.
        if sort in ("default", "newest"):
            order = (
                "yoe_conflict ASC, "
                f"{_rank_case('grad_window', GRAD_RANK)} ASC, {order}"
            )

        sql = (
            f"SELECT *, (first_seen_at >= ?) AS is_new, "
            f"(last_seen_run = {latest}) AS is_live "
            f"FROM postings WHERE {' AND '.join(where)} ORDER BY {order}"
        )
        params.insert(0, new_cutoff)
        if limit:
            sql += f" LIMIT {int(limit)}"
        return self.conn.execute(sql, params).fetchall()

    def get(self, key: str, new_window_hours: int = 24) -> sqlite3.Row | None:
        latest = self.latest_run_id() or 0
        return self.conn.execute(
            f"SELECT *, (first_seen_at >= ?) AS is_new, "
            f"(last_seen_run = {latest}) AS is_live FROM postings WHERE key = ?",
            (_new_cutoff(new_window_hours), key),
        ).fetchone()

    def companies_seen(self) -> list[str]:
        return [r["company"] for r in self.conn.execute(
            "SELECT DISTINCT company FROM postings ORDER BY company")]

    def summary(self, days: int = 7, new_window_hours: int = 24) -> dict[str, Any]:
        latest = self.latest_run_id() or 0
        live = ("last_seen_run = ? AND dismissed = 0", (latest,))
        total = self.conn.execute(
            f"SELECT COUNT(*) AS n FROM postings WHERE {live[0]}", live[1]
        ).fetchone()["n"]
        new = self.conn.execute(
            f"SELECT COUNT(*) AS n FROM postings WHERE {live[0]} AND first_seen_run = ?",
            (*live[1], latest),
        ).fetchone()["n"]
        new_in_window = self.conn.execute(
            f"SELECT COUNT(*) AS n FROM postings WHERE {live[0]} AND first_seen_at >= ?",
            (*live[1], _new_cutoff(new_window_hours)),
        ).fetchone()["n"]
        by_verdict = {
            r["sponsorship_verdict"]: r["n"]
            for r in self.conn.execute(
                f"SELECT sponsorship_verdict, COUNT(*) AS n FROM postings "
                f"WHERE {live[0]} GROUP BY sponsorship_verdict", live[1])
        }
        by_tier = {
            r["early_career_tag"]: r["n"]
            for r in self.conn.execute(
                f"SELECT early_career_tag, COUNT(*) AS n FROM postings "
                f"WHERE {live[0]} GROUP BY early_career_tag", live[1])
        }
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        applied = self.conn.execute(
            "SELECT COUNT(*) AS n FROM postings WHERE applied_at >= ?", (since,)
        ).fetchone()["n"]
        today = datetime.now(timezone.utc).date().isoformat()
        new_today = self.conn.execute(
            f"SELECT COUNT(*) AS n FROM postings WHERE {live[0]} AND first_seen_at >= ?",
            (*live[1], f"{today}T00:00:00"),
        ).fetchone()["n"]
        last = self.last_run()
        by_status = {
            r["status"]: r["n"]
            for r in self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM postings GROUP BY status")
        }
        tracked = sum(n for s, n in by_status.items() if s != str(AppStatus.NOT_APPLIED))
        return {
            "total_live": total,
            "new_since_last_run": new,
            "new_in_window": new_in_window,
            "new_window_hours": new_window_hours,
            "new_today": new_today,
            "by_verdict": by_verdict,
            "by_tier": by_tier,
            "by_status": by_status,
            "tracked": tracked,
            "applied_last_days": applied,
            "applied_window_days": days,
            "last_run_at": last["finished_at"] if last else None,
            "last_run_id": latest,
        }


def row_to_posting(row: sqlite3.Row | dict) -> Posting:
    data = dict(row)
    evidence = []
    try:
        evidence = [Evidence.from_dict(e)
                    for e in json.loads(data.get("matched_evidence") or "[]")]
    except ValueError:
        pass
    return Posting(
        company=data["company"],
        source=data["source"],
        job_id=data["job_id"],
        title=data["title"],
        location=data.get("location") or "",
        url=data.get("url") or "",
        posted_at=datetime.fromisoformat(data["posted_at"]),
        company_name=data.get("company_name"),
        description_text=data.get("description_text") or "",
        early_career_tag=data.get("early_career_tag") or "UNCLASSIFIED",
        sponsorship_verdict=data.get("sponsorship_verdict") or "SILENT",
        grad_window=data.get("grad_window") or "NONE_STATED",
        stated_yoe=data.get("stated_yoe"),
        yoe_conflict=bool(data.get("yoe_conflict")),
        matched_evidence=evidence,
        clearance_gated=bool(data.get("clearance_gated")),
        region=data.get("region") or "UNKNOWN",
        grad_window_text=data.get("grad_window_text"),
        department=data.get("department"),
        posted_at_field=data.get("posted_at_field"),
        recruiter=data.get("recruiter"),
        hiring_manager=data.get("hiring_manager"),
    )

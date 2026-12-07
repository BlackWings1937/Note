"""SQLite state store for deduplication, metadata caching, and run audit logs."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import FilingItem, ProcessedFiling


class StateStore:
    """Manages SQLite persistence for filings, company ID caches, and runs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS filings (
                    uid TEXT PRIMARY KEY,
                    market TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    company_name TEXT NOT NULL,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    publish_time TEXT NOT NULL,
                    publish_date TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    local_path TEXT,
                    file_sha256 TEXT,
                    file_size_bytes INTEGER,
                    page_count INTEGER,
                    status TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    extra_json TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_filings_ticker_date
                    ON filings (market, ticker, publish_date);

                CREATE TABLE IF NOT EXISTS company_meta (
                    cache_key TEXT PRIMARY KEY,
                    resolved_id TEXT NOT NULL,
                    raw_name TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    mode TEXT NOT NULL,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    total_scanned INTEGER NOT NULL DEFAULT 0,
                    skipped_existing INTEGER NOT NULL DEFAULT 0,
                    newly_added INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    summary_path TEXT
                );
                """
            )

    def get_existing_statuses(self, uids: list[str]) -> dict[str, str]:
        """Return mapping of uid -> status for UIDs already present in the database."""
        if not uids:
            return {}
        result: dict[str, str] = {}
        with self._connect() as conn:
            # Chunk queries to stay well within SQLite's parameter limit.
            for idx in range(0, len(uids), 500):
                chunk = uids[idx : idx + 500]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT uid, status FROM filings WHERE uid IN ({placeholders})",
                    chunk,
                ).fetchall()
                for row in rows:
                    result[str(row["uid"])] = str(row["status"])
        return result

    def should_skip(self, uid: str, existing_statuses: dict[str, str], download_files: bool) -> bool:
        """Determine whether a filing should be skipped based on stored status."""
        status = existing_statuses.get(uid)
        if status is None or status == "failed":
            return False
        if status == "downloaded":
            return True
        if status == "metadata_only":
            return not download_files
        return True

    def upsert_filing(
        self,
        processed: ProcessedFiling,
        status: str,
        run_id: str,
        now_iso: str,
        workspace_root: Path,
    ) -> None:
        """Insert or update a filing record."""
        item: FilingItem = processed.item
        rel_local_path: str | None = None
        if processed.local_path is not None:
            try:
                rel_local_path = str(processed.local_path.resolve().relative_to(workspace_root.resolve()))
            except ValueError:
                rel_local_path = str(processed.local_path)

        extra_json = json.dumps(item.extra, ensure_ascii=False) if item.extra else None

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO filings (
                    uid, market, ticker, company_name, title, category, priority,
                    publish_time, publish_date, source_url, local_path, file_sha256,
                    file_size_bytes, page_count, status, first_seen_at, updated_at,
                    run_id, extra_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(uid) DO UPDATE SET
                    title = excluded.title,
                    category = excluded.category,
                    priority = excluded.priority,
                    local_path = COALESCE(excluded.local_path, filings.local_path),
                    file_sha256 = COALESCE(excluded.file_sha256, filings.file_sha256),
                    file_size_bytes = COALESCE(excluded.file_size_bytes, filings.file_size_bytes),
                    page_count = COALESCE(excluded.page_count, filings.page_count),
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    run_id = excluded.run_id,
                    extra_json = COALESCE(excluded.extra_json, filings.extra_json)
                """,
                (
                    item.uid,
                    item.market,
                    item.ticker,
                    item.company_name,
                    item.title,
                    item.category,
                    item.priority,
                    item.publish_time,
                    item.publish_date,
                    item.source_url,
                    rel_local_path,
                    processed.file_sha256,
                    processed.file_size_bytes,
                    processed.page_count,
                    status,
                    now_iso,
                    now_iso,
                    run_id,
                    extra_json,
                ),
            )

    def get_cached_meta(self, cache_key: str) -> str | None:
        """Fetch cached resolved company ID (stockId or CIK)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT resolved_id FROM company_meta WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            return str(row["resolved_id"]) if row else None

    def set_cached_meta(self, cache_key: str, resolved_id: str, raw_name: str, now_iso: str) -> None:
        """Persist resolved company ID to cache."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO company_meta (cache_key, resolved_id, raw_name, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    resolved_id = excluded.resolved_id,
                    raw_name = excluded.raw_name,
                    updated_at = excluded.updated_at
                """,
                (cache_key, resolved_id, raw_name, now_iso),
            )

    def record_run_start(
        self,
        run_id: str,
        mode: str,
        start_date: str,
        end_date: str,
        started_at: str,
    ) -> None:
        """Create initial run audit record."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (run_id, mode, start_date, end_date, started_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, mode, start_date, end_date, started_at),
            )

    def record_run_finish(
        self,
        run_id: str,
        finished_at: str,
        total_scanned: int,
        skipped_existing: int,
        newly_added: int,
        failed_count: int,
        summary_path: Path | str | None,
        workspace_root: Path,
    ) -> None:
        """Update run audit record with final counts."""
        rel_summary: str | None = None
        if isinstance(summary_path, Path):
            try:
                rel_summary = str(summary_path.resolve().relative_to(workspace_root.resolve()))
            except ValueError:
                rel_summary = str(summary_path)
        elif summary_path:
            rel_summary = str(summary_path)

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE runs
                SET finished_at = ?,
                    total_scanned = ?,
                    skipped_existing = ?,
                    newly_added = ?,
                    failed_count = ?,
                    summary_path = ?
                WHERE run_id = ?
                """,
                (
                    finished_at,
                    total_scanned,
                    skipped_existing,
                    newly_added,
                    failed_count,
                    rel_summary,
                    run_id,
                ),
            )

    def get_status_summary(self) -> dict[str, Any]:
        """Return aggregate statistics for the status CLI command."""
        with self._connect() as conn:
            total_row = conn.execute("SELECT COUNT(*) AS cnt FROM filings").fetchone()
            by_company = conn.execute(
                """
                SELECT market, ticker, company_name, status, COUNT(*) AS cnt,
                       MAX(publish_date) AS latest_date
                FROM filings
                GROUP BY market, ticker, company_name, status
                ORDER BY market, ticker
                """
            ).fetchall()
            recent_runs = conn.execute(
                """
                SELECT run_id, mode, start_date, end_date, started_at,
                       total_scanned, skipped_existing, newly_added, failed_count, summary_path
                FROM runs
                ORDER BY started_at DESC
                LIMIT 10
                """
            ).fetchall()

        return {
            "total_filings": int(total_row["cnt"]) if total_row else 0,
            "by_company": [dict(r) for r in by_company],
            "recent_runs": [dict(r) for r in recent_runs],
        }


def current_timestamp_iso(tz: Any = None) -> str:
    """Return formatted ISO timestamp."""
    return datetime.now(tz).isoformat(timespec="seconds")

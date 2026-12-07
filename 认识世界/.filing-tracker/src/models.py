"""Core data models for the filing tracker."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class FilingItem:
    """Normalized representation of a single public announcement or filing."""

    uid: str
    market: str  # "HKEX" | "SEC"
    ticker: str
    company_name: str
    folder: str
    title: str
    category: str
    publish_time: str  # "YYYY-MM-DD HH:MM" or "YYYY-MM-DD"
    publish_date: str  # "YYYY-MM-DD"
    source_url: str
    file_ext: str  # "pdf" | "htm" | "html"
    priority: str = "P1"  # "P0" | "P1" | "P2"
    classification_reason: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ProcessedFiling:
    """A filing item enriched with local download and metadata extraction results."""

    item: FilingItem
    local_path: Path | None = None
    file_sha256: str | None = None
    file_size_bytes: int | None = None
    page_count: int | None = None
    toc_preview: list[tuple[int, str, int]] = field(default_factory=list)
    text_preview: str | None = None
    download_error: str | None = None


@dataclass(slots=True)
class CompanyFetchReport:
    """Per-company execution statistics for a single run."""

    company_name: str
    ticker: str
    market: str
    folder: str
    scanned: int = 0
    skipped_existing: int = 0
    newly_added: list[ProcessedFiling] = field(default_factory=list)
    failed_downloads: list[ProcessedFiling] = field(default_factory=list)
    error: str | None = None

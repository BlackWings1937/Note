"""Configuration loading and validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(slots=True)
class Settings:
    """Global tracker settings."""

    summary_dir: str = "公告摘要"
    raw_subdir: str = "原始报表"
    gov_raw_subdir: str = "原始附件"
    daily_lookback_days: int = 3
    skip_summary_when_empty: bool = True
    download_files: bool = True
    sec_user_agent: str = "NoteFilingTracker/1.0 (774851951@qq.com)"
    timezone: str = "Asia/Shanghai"
    request_timeout_seconds: int = 30
    gov_request_interval_seconds: float = 1.0
    summary_split_gov: bool = True


@dataclass(slots=True)
class CompanyConfig:
    """Target listed company configuration."""

    name: str
    folder: str
    market: str  # "HKEX" | "SEC"
    ticker: str
    enabled: bool = True
    cik: str | None = None
    stock_id: str | None = None
    forms: list[str] = field(default_factory=list)
    exhibit_8k_items: list[str] = field(default_factory=list)
    exhibit_types: list[str] = field(default_factory=list)
    collapse_categories: list[str] = field(default_factory=list)


@dataclass(slots=True)
class GovSourceConfig:
    """Target government department announcement/data source configuration."""

    name: str
    source_type: str  # "GOV_STATS" | "GOV_MOF" | "GOV_NHSA"
    ticker: str
    folder: str
    url: str
    enabled: bool = True
    include_keywords: list[str] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    max_pages: int = 20


@dataclass(slots=True)
class AppConfig:
    """Top-level configuration including resolved workspace paths."""

    workspace_root: Path
    tracker_root: Path
    settings: Settings
    companies: list[CompanyConfig]
    gov_sources: list[GovSourceConfig] = field(default_factory=list)

    @property
    def summary_dir_path(self) -> Path:
        return self.workspace_root / self.settings.summary_dir

    @property
    def state_db_path(self) -> Path:
        return self.tracker_root / "state.db"

    @property
    def logs_dir_path(self) -> Path:
        return self.tracker_root / "logs"

    def company_raw_dir(self, company: CompanyConfig) -> Path:
        return self.workspace_root / company.folder / self.settings.raw_subdir

    def gov_article_dir(self, source: GovSourceConfig) -> Path:
        return self.workspace_root / source.folder

    def gov_raw_dir(self, source: GovSourceConfig) -> Path:
        return self.workspace_root / source.folder / self.settings.gov_raw_subdir


def load_config(config_path: Path) -> AppConfig:
    """Load and validate config.yaml from disk."""
    resolved_config = config_path.resolve()
    tracker_root = resolved_config.parent
    workspace_root = tracker_root.parent

    with resolved_config.open("r", encoding="utf-8") as fh:
        raw: dict[str, Any] = yaml.safe_load(fh) or {}

    raw_settings = raw.get("settings") or {}
    settings = Settings(
        summary_dir=str(raw_settings.get("summary_dir", "公告摘要")),
        raw_subdir=str(raw_settings.get("raw_subdir", "原始报表")),
        gov_raw_subdir=str(raw_settings.get("gov_raw_subdir", "原始附件")),
        daily_lookback_days=int(raw_settings.get("daily_lookback_days", 3)),
        skip_summary_when_empty=bool(raw_settings.get("skip_summary_when_empty", True)),
        download_files=bool(raw_settings.get("download_files", True)),
        sec_user_agent=str(raw_settings.get("sec_user_agent", "NoteFilingTracker/1.0 (774851951@qq.com)")),
        timezone=str(raw_settings.get("timezone", "Asia/Shanghai")),
        request_timeout_seconds=int(raw_settings.get("request_timeout_seconds", 30)),
        gov_request_interval_seconds=float(raw_settings.get("gov_request_interval_seconds", 1.0)),
        summary_split_gov=bool(raw_settings.get("summary_split_gov", True)),
    )

    companies: list[CompanyConfig] = []
    for entry in raw.get("companies") or []:
        market = str(entry["market"]).strip().upper()
        if market not in {"HKEX", "SEC"}:
            raise ValueError(f"Unsupported market '{market}' for company '{entry.get('name')}'. Expected HKEX or SEC.")
        ticker = str(entry["ticker"]).strip()
        if market == "HKEX" and ticker.isdigit():
            ticker = ticker.zfill(5)
        elif market == "SEC":
            ticker = ticker.upper()

        companies.append(
            CompanyConfig(
                name=str(entry["name"]).strip(),
                folder=str(entry["folder"]).strip(),
                market=market,
                ticker=ticker,
                enabled=bool(entry.get("enabled", True)),
                cik=str(entry["cik"]).zfill(10) if entry.get("cik") else None,
                stock_id=str(entry["stock_id"]) if entry.get("stock_id") else None,
                forms=[str(f).strip().upper() for f in (entry.get("forms") or [])],
                exhibit_8k_items=[str(i).strip() for i in (entry.get("exhibit_8k_items") or []) if str(i).strip()],
                exhibit_types=[str(t).strip().upper() for t in (entry.get("exhibit_types") or []) if str(t).strip()],
                collapse_categories=[str(c).strip() for c in (entry.get("collapse_categories") or [])],
            )
        )

    gov_sources: list[GovSourceConfig] = []
    for entry in raw.get("gov_sources") or []:
        source_type = str(entry["source_type"]).strip().upper()
        if source_type not in {"GOV_STATS", "GOV_MOF", "GOV_NHSA"}:
            raise ValueError(
                f"Unsupported gov source_type '{source_type}' for '{entry.get('name')}'. "
                "Expected GOV_STATS, GOV_MOF, or GOV_NHSA."
            )
        gov_sources.append(
            GovSourceConfig(
                name=str(entry["name"]).strip(),
                source_type=source_type,
                ticker=str(entry["ticker"]).strip().upper(),
                folder=str(entry["folder"]).strip(),
                url=str(entry["url"]).strip(),
                enabled=bool(entry.get("enabled", True)),
                include_keywords=[str(k).strip() for k in (entry.get("include_keywords") or []) if str(k).strip()],
                exclude_keywords=[str(k).strip() for k in (entry.get("exclude_keywords") or []) if str(k).strip()],
                max_pages=int(entry.get("max_pages", 20)),
            )
        )

    return AppConfig(
        workspace_root=workspace_root,
        tracker_root=tracker_root,
        settings=settings,
        companies=companies,
        gov_sources=gov_sources,
    )

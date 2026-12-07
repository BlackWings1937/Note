"""CLI entrypoint for daily scheduled checks, backfill, and status reporting."""

from __future__ import annotations

import argparse
import sys
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .classifier import classify_filing, classify_gov_filing
from .config import AppConfig, CompanyConfig, GovSourceConfig, load_config
from .downloader import FilingDownloader
from .fetchers.base import BaseFetcher
from .fetchers.gov import GovPortalFetcher
from .fetchers.hkex import HKEXFetcher
from .fetchers.sec import SECFetcher
from .gov_processor import GovDocumentProcessor
from .models import CompanyFetchReport, ProcessedFiling
from .state import StateStore, current_timestamp_iso
from .summarizer import SummaryWriter


def _parse_date(value: str) -> date:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid date '{value}', expected YYYY-MM-DD.") from exc


def _filter_companies(companies: list[CompanyConfig], selector: str | None) -> list[CompanyConfig]:
    enabled = [c for c in companies if c.enabled]
    if not selector:
        return enabled
    wanted = {token.strip().upper() for token in selector.split(",") if token.strip()}
    matched: list[CompanyConfig] = []
    for c in enabled:
        candidates = {c.ticker.upper(), c.ticker.lstrip("0").upper(), c.name.upper(), c.folder.upper()}
        if candidates & wanted:
            matched.append(c)
    return matched


def _filter_gov_sources(sources: list[GovSourceConfig], selector: str | None) -> list[GovSourceConfig]:
    enabled = [s for s in sources if s.enabled]
    if not selector:
        return enabled
    wanted = {token.strip().upper() for token in selector.split(",") if token.strip()}
    matched: list[GovSourceConfig] = []
    for s in enabled:
        candidates = {s.ticker.upper(), s.source_type.upper(), s.name.upper(), s.folder.upper()}
        if candidates & wanted:
            matched.append(s)
    return matched


def _execute_targets(
    targets: list[Any],
    fetch_fn: Any,
    classify_fn: Any,
    process_fn: Any,
    state: StateStore,
    config: AppConfig,
    run_id: str,
    tz: ZoneInfo,
    start_date: date,
    end_date: date,
    dry_run: bool,
) -> tuple[list[CompanyFetchReport], bool]:
    reports: list[CompanyFetchReport] = []
    has_error = False

    for target in targets:
        market = getattr(target, "market", getattr(target, "source_type", ""))
        report = CompanyFetchReport(
            company_name=target.name,
            ticker=target.ticker,
            market=market,
            folder=target.folder,
        )
        print(f"[{market}:{target.ticker}] Checking {target.name} ({start_date} ~ {end_date})...")
        try:
            items = fetch_fn(target, start_date, end_date)
            report.scanned = len(items)

            uids = [it.uid for it in items]
            existing_statuses = state.get_existing_statuses(uids)

            for item in items:
                if state.should_skip(item.uid, existing_statuses, config.settings.download_files):
                    report.skipped_existing += 1
                    continue

                classify_fn(item, target)

                if dry_run:
                    report.newly_added.append(ProcessedFiling(item=item))
                    continue

                processed = process_fn(item, target)
                now_iso = current_timestamp_iso(tz)
                if processed.download_error:
                    state.upsert_filing(
                        processed=processed,
                        status="failed",
                        run_id=run_id,
                        now_iso=now_iso,
                        workspace_root=config.workspace_root,
                    )
                    report.failed_downloads.append(processed)
                else:
                    status = "downloaded" if config.settings.download_files else "metadata_only"
                    state.upsert_filing(
                        processed=processed,
                        status=status,
                        run_id=run_id,
                        now_iso=now_iso,
                        workspace_root=config.workspace_root,
                    )
                    report.newly_added.append(processed)

            print(
                f"  -> scanned={report.scanned}, skipped={report.skipped_existing}, "
                f"new={len(report.newly_added)}, failed={len(report.failed_downloads)}"
            )
        except Exception as exc:  # noqa: BLE001
            report.error = str(exc)
            has_error = True
            print(f"  -> ERROR: {exc}", file=sys.stderr)

        reports.append(report)

    return reports, has_error


def run_pipeline(
    config: AppConfig,
    mode: str,
    start_date: date,
    end_date: date,
    scope: str = "all",
    company_selector: str | None = None,
    dry_run: bool = False,
) -> int:
    """Execute fetch -> deduplicate -> classify -> download -> summarize pipeline."""
    tz = ZoneInfo(config.settings.timezone)
    now_dt = datetime.now(tz)
    run_date = now_dt.strftime("%Y-%m-%d")
    run_time = now_dt.strftime("%H:%M:%S")
    run_id = f"{now_dt.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

    companies = _filter_companies(config.companies, company_selector) if scope in {"all", "companies"} else []
    gov_sources = _filter_gov_sources(config.gov_sources, company_selector) if scope in {"all", "gov"} else []

    if not companies and not gov_sources:
        print("No enabled targets matched.", file=sys.stderr)
        return 1

    state = StateStore(config.state_db_path)
    summarizer = SummaryWriter(config)

    if not dry_run:
        state.record_run_start(
            run_id=run_id,
            mode=f"{mode}:{scope}" if scope != "all" else mode,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            started_at=current_timestamp_iso(tz),
        )

    company_reports: list[CompanyFetchReport] = []
    gov_reports: list[CompanyFetchReport] = []
    has_error = False

    if companies:
        downloader = FilingDownloader(config)
        fetchers: dict[str, BaseFetcher] = {
            "HKEX": HKEXFetcher(config.settings, state),
            "SEC": SECFetcher(config.settings, state),
        }
        company_reports, comp_err = _execute_targets(
            targets=companies,
            fetch_fn=lambda c, s, e: fetchers[c.market].fetch(c, s, e),
            classify_fn=classify_filing,
            process_fn=downloader.process,
            state=state,
            config=config,
            run_id=run_id,
            tz=tz,
            start_date=start_date,
            end_date=end_date,
            dry_run=dry_run,
        )
        has_error = has_error or comp_err

    if gov_sources:
        gov_fetcher = GovPortalFetcher(config.settings, state)
        gov_processor = GovDocumentProcessor(config)
        gov_reports, gov_err = _execute_targets(
            targets=gov_sources,
            fetch_fn=gov_fetcher.fetch,
            classify_fn=classify_gov_filing,
            process_fn=gov_processor.process,
            state=state,
            config=config,
            run_id=run_id,
            tz=tz,
            start_date=start_date,
            end_date=end_date,
            dry_run=dry_run,
        )
        has_error = has_error or gov_err

    all_reports = company_reports + gov_reports
    total_scanned = sum(r.scanned for r in all_reports)
    total_skipped = sum(r.skipped_existing for r in all_reports)
    total_new = sum(len(r.newly_added) for r in all_reports)
    total_failed = sum(len(r.failed_downloads) for r in all_reports)

    if dry_run:
        print(
            f"[DRY-RUN] Total scanned={total_scanned}, skipped={total_skipped}, "
            f"would_add={total_new}."
        )
        return 1 if has_error else 0

    written_paths: list[Path] = []
    if config.settings.summary_split_gov:
        if company_reports:
            p_comp = summarizer.write(
                mode=mode,
                run_date=run_date,
                run_time=run_time,
                start_date=start_date.isoformat(),
                end_date=end_date.isoformat(),
                reports=company_reports,
                summary_kind="companies",
            )
            if p_comp is not None:
                written_paths.append(p_comp)
        if gov_reports:
            p_gov = summarizer.write(
                mode=mode,
                run_date=run_date,
                run_time=run_time,
                start_date=start_date.isoformat(),
                end_date=end_date.isoformat(),
                reports=gov_reports,
                summary_kind="gov",
            )
            if p_gov is not None:
                written_paths.append(p_gov)
    else:
        p_all = summarizer.write(
            mode=mode,
            run_date=run_date,
            run_time=run_time,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            reports=all_reports,
            summary_kind="companies",
        )
        if p_all is not None:
            written_paths.append(p_all)

    rel_paths: list[str] = []
    for wp in written_paths:
        try:
            rel_paths.append(str(wp.resolve().relative_to(config.workspace_root.resolve())))
        except ValueError:
            rel_paths.append(str(wp))

    state.record_run_finish(
        run_id=run_id,
        finished_at=current_timestamp_iso(tz),
        total_scanned=total_scanned,
        skipped_existing=total_skipped,
        newly_added=total_new,
        failed_count=total_failed,
        summary_path="; ".join(rel_paths) if rel_paths else None,
        workspace_root=config.workspace_root,
    )

    if written_paths:
        for wp in written_paths:
            print(f"Summary written to: {wp}")
    else:
        print("No new filings found; summary creation skipped as configured.")

    return 1 if (has_error or total_failed > 0) else 0


def show_status(config: AppConfig) -> int:
    """Print state database statistics and recent run logs."""
    state = StateStore(config.state_db_path)
    stats = state.get_status_summary()
    print(f"Database: {config.state_db_path}")
    print(f"Total tracked filings: {stats['total_filings']}")
    print("\nBy source/company:")
    if not stats["by_company"]:
        print("  (empty)")
    for row in stats["by_company"]:
        print(
            f"  - {row['company_name']} ({row['market']}:{row['ticker']}) "
            f"[{row['status']}]: {row['cnt']} 条 (最新: {row['latest_date']})"
        )

    print("\nRecent runs:")
    if not stats["recent_runs"]:
        print("  (none)")
    for run in stats["recent_runs"]:
        print(
            f"  - {run['started_at']} | {run['mode']} | {run['start_date']}~{run['end_date']} | "
            f"scanned={run['total_scanned']} skipped={run['skipped_existing']} "
            f"new={run['newly_added']} failed={run['failed_count']}"
            + (f" | {run['summary_path']}" if run["summary_path"] else "")
        )
    return 0


def build_parser(default_config: Path) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Listed company & government filing tracker")
    parser.add_argument(
        "--config",
        type=Path,
        default=default_config,
        help="Path to config.yaml",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_daily = sub.add_parser("daily", help="Daily incremental check with lookback window")
    p_daily.add_argument("--lookback-days", type=int, default=None, help="Override daily_lookback_days")
    p_daily.add_argument(
        "--scope",
        choices=["all", "companies", "gov"],
        default="all",
        help="Target scope: all, companies, or gov",
    )
    p_daily.add_argument(
        "--companies",
        "--targets",
        dest="companies",
        type=str,
        default=None,
        help="Comma-separated tickers, source codes, or names",
    )
    p_daily.add_argument("--dry-run", action="store_true", help="Check and print counts without writing")

    p_backfill = sub.add_parser("backfill", help="Fetch filings for a historical date range")
    p_backfill.add_argument("--start-date", type=_parse_date, required=True, help="Start date (YYYY-MM-DD)")
    p_backfill.add_argument("--end-date", type=_parse_date, required=True, help="End date (YYYY-MM-DD)")
    p_backfill.add_argument(
        "--scope",
        choices=["all", "companies", "gov"],
        default="all",
        help="Target scope: all, companies, or gov",
    )
    p_backfill.add_argument(
        "--companies",
        "--targets",
        dest="companies",
        type=str,
        default=None,
        help="Comma-separated tickers, source codes, or names",
    )
    p_backfill.add_argument("--dry-run", action="store_true", help="Check and print counts without writing")

    sub.add_parser("status", help="Show tracked filings and recent run history")
    return parser


def main(argv: list[str] | None = None) -> int:
    default_config = Path(__file__).resolve().parent.parent / "config.yaml"
    parser = build_parser(default_config)
    args = parser.parse_args(argv)

    config = load_config(args.config)
    tz = ZoneInfo(config.settings.timezone)
    today = datetime.now(tz).date()

    if args.command == "status":
        return show_status(config)

    if args.command == "daily":
        lookback = (
            args.lookback_days
            if args.lookback_days is not None
            else config.settings.daily_lookback_days
        )
        start_date = today - timedelta(days=max(0, lookback))
        end_date = today
        return run_pipeline(
            config=config,
            mode="daily",
            start_date=start_date,
            end_date=end_date,
            scope=args.scope,
            company_selector=args.companies,
            dry_run=args.dry_run,
        )

    if args.command == "backfill":
        if args.start_date > args.end_date:
            parser.error("--start-date must be <= --end-date")
        return run_pipeline(
            config=config,
            mode="backfill",
            start_date=args.start_date,
            end_date=args.end_date,
            scope=args.scope,
            company_selector=args.companies,
            dry_run=args.dry_run,
        )

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

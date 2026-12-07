"""Batch-rename lowercase '.pdf' files to uppercase '.PDF' safely on Windows NTFS.

Also optionally syncs local_path in state.db and [本地文件] links in 公告摘要/*.md.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
from pathlib import Path


def rename_pdfs_to_uppercase(root_dir: Path, dry_run: bool = False) -> tuple[int, int]:
    """Recursively rename files ending with '.pdf' (not '.PDF') under root_dir.

    Returns (found_count, renamed_count).
    """
    found = 0
    renamed = 0

    for path in root_dir.rglob("*"):
        if not path.is_file():
            continue
        # Skip virtual environments or git internals.
        if any(part in {".venv", ".git", "__pycache__"} for part in path.parts):
            continue
        if path.suffix.lower() != ".pdf" or path.suffix == ".PDF":
            continue

        found += 1
        target = path.with_suffix(".PDF")
        print(f"[RENAME] {path} -> {target.name}")
        if dry_run:
            continue

        # Windows NTFS is case-insensitive, so rename via an intermediate temp name.
        tmp_path = path.with_name(f"{path.stem}.__tmp_pdf_rename__")
        path.rename(tmp_path)
        tmp_path.rename(target)
        renamed += 1

    return found, renamed


def sync_tracker_records(workspace_root: Path, dry_run: bool = False) -> tuple[int, int]:
    """Update local_path in state.db and local PDF links in summary markdown files."""
    db_path = workspace_root / ".filing-tracker" / "state.db"
    db_updated = 0
    if db_path.exists():
        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT uid, local_path FROM filings WHERE local_path LIKE '%.pdf'"
            ).fetchall()
            for uid, local_path in rows:
                if local_path and local_path.endswith(".pdf"):
                    db_updated += 1
                    if not dry_run:
                        conn.execute(
                            "UPDATE filings SET local_path = ? WHERE uid = ?",
                            (local_path[:-4] + ".PDF", uid),
                        )
            if not dry_run and db_updated:
                conn.commit()
        finally:
            conn.close()

    md_updated = 0
    summary_dir = workspace_root / "公告摘要"
    if summary_dir.exists():
        for md_file in summary_dir.glob("*.md"):
            content = md_file.read_text(encoding="utf-8")
            updated = re.sub(r"(\[本地文件\]\([^)]+)\.pdf\)", r"\1.PDF)", content)
            if updated != content:
                md_updated += 1
                if not dry_run:
                    md_file.write_text(updated, encoding="utf-8")

    return db_updated, md_updated


def main() -> int:
    default_workspace = Path(__file__).resolve().parent.parent.parent
    parser = argparse.ArgumentParser(
        description="Rename lowercase '.pdf' files to uppercase '.PDF' recursively."
    )
    parser.add_argument(
        "target_dir",
        nargs="?",
        type=Path,
        default=default_workspace,
        help="Root directory to scan (defaults to workspace root)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview files to rename without modifying disk or database",
    )
    parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Only rename files on disk; do not update state.db or summary markdowns",
    )
    args = parser.parse_args()

    target_dir = args.target_dir.resolve()
    if not target_dir.exists():
        raise SystemExit(f"Target directory does not exist: {target_dir}")

    found, renamed = rename_pdfs_to_uppercase(target_dir, dry_run=args.dry_run)
    db_updated, md_updated = (0, 0)
    if not args.no_sync:
        db_updated, md_updated = sync_tracker_records(default_workspace, dry_run=args.dry_run)

    mode_tag = "[DRY-RUN] " if args.dry_run else ""
    print(
        f"{mode_tag}Done. found={found}, renamed={renamed}, "
        f"db_updated={db_updated}, summary_md_updated={md_updated}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

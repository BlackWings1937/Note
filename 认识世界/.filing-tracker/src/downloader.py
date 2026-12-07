"""File downloader and local metadata/TOC extractor (without LLM)."""

from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path

import pymupdf
from bs4 import BeautifulSoup

from .config import AppConfig, CompanyConfig
from .fetchers.base import build_retry_session
from .models import FilingItem, ProcessedFiling

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_WHITESPACE = re.compile(r"\s+")


def sanitize_filename(name: str, max_len: int = 70) -> str:
    """Clean a title into a safe Windows filename component."""
    cleaned = _INVALID_FILENAME_CHARS.sub(" ", name)
    cleaned = _MULTI_WHITESPACE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "untitled"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned


def short_uid_hash(uid: str) -> str:
    """Return a stable 6-char hex digest of the filing UID."""
    return hashlib.sha1(uid.encode("utf-8")).hexdigest()[:6]


def ensure_uppercase_pdf_suffix(path: Path) -> Path:
    """Ensure a PDF file on disk uses an uppercase '.PDF' extension (even on Windows NTFS)."""
    if path.suffix.lower() != ".pdf":
        return path
    target = path.with_suffix(".PDF")
    if not path.exists():
        return target
    # Resolve actual on-disk casing via parent directory listing.
    actual_names = {p.name.lower(): p.name for p in path.parent.iterdir()}
    actual_name = actual_names.get(path.name.lower())
    if actual_name and actual_name != target.name:
        actual_path = path.parent / actual_name
        tmp_path = path.parent / f"{actual_path.stem}.__rename_tmp__"
        actual_path.rename(tmp_path)
        tmp_path.rename(target)
    return target


class FilingDownloader:
    """Downloads filing documents and extracts PDF/HTML metadata locally."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.hkex_session = build_retry_session(
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                "Referer": "https://www1.hkexnews.hk/search/titlesearch.xhtml?lang=zh",
            }
        )
        self.sec_session = build_retry_session(
            headers={
                "User-Agent": config.settings.sec_user_agent,
                "Accept-Encoding": "gzip, deflate",
            }
        )
        self._last_sec_request_ts = 0.0

    def _throttle_sec(self) -> None:
        elapsed = time.monotonic() - self._last_sec_request_ts
        if elapsed < 0.22:
            time.sleep(0.22 - elapsed)
        self._last_sec_request_ts = time.monotonic()

    def process(self, item: FilingItem, company: CompanyConfig) -> ProcessedFiling:
        """Download (if enabled) and extract local metadata for a single filing."""
        result = ProcessedFiling(item=item)
        if not self.config.settings.download_files:
            return result

        target_dir = self.config.company_raw_dir(company)
        target_dir.mkdir(parents=True, exist_ok=True)

        safe_title = sanitize_filename(item.title)
        uid_suffix = short_uid_hash(item.uid)
        raw_ext = item.file_ext.lstrip(".") or "pdf"
        ext = "PDF" if raw_ext.lower() == "pdf" else raw_ext
        filename = f"{item.publish_date}_{safe_title}_{uid_suffix}.{ext}"
        target_path = target_dir / filename

        try:
            if not target_path.exists():
                self._download_to_path(item, target_path)
            if ext == "PDF":
                target_path = ensure_uppercase_pdf_suffix(target_path)

            raw_bytes = target_path.read_bytes()
            result.local_path = target_path
            result.file_size_bytes = len(raw_bytes)
            result.file_sha256 = hashlib.sha256(raw_bytes).hexdigest()

            if ext.lower() == "pdf":
                self._extract_pdf_info(target_path, result)
            elif ext.lower() in {"htm", "html"}:
                self._extract_html_info(raw_bytes, result)
        except Exception as exc:  # noqa: BLE001
            result.download_error = str(exc)
            if target_path.exists() and target_path.stat().st_size == 0:
                target_path.unlink(missing_ok=True)

        return result

    def _download_to_path(self, item: FilingItem, target_path: Path) -> None:
        timeout = self.config.settings.request_timeout_seconds
        if item.market == "SEC":
            self._throttle_sec()
            resp = self.sec_session.get(item.source_url, timeout=timeout, stream=True)
        else:
            resp = self.hkex_session.get(item.source_url, timeout=timeout, stream=True)

        resp.raise_for_status()
        tmp_path = target_path.with_suffix(f"{target_path.suffix}.part")
        try:
            with tmp_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        fh.write(chunk)
            tmp_path.replace(target_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    @staticmethod
    def _extract_pdf_info(pdf_path: Path, result: ProcessedFiling) -> None:
        with pymupdf.open(pdf_path) as doc:
            result.page_count = doc.page_count
            toc = doc.get_toc(simple=True) or []
            # Keep up to 12 top-level / second-level bookmarks for concise preview.
            filtered_toc = [
                (int(level), str(title).strip(), int(page))
                for level, title, page in toc
                if int(level) <= 2 and str(title).strip()
            ][:12]
            result.toc_preview = filtered_toc

            if not filtered_toc and doc.page_count > 0:
                first_page_text = doc.load_page(0).get_text("text") or ""
                cleaned = _MULTI_WHITESPACE.sub(" ", first_page_text).strip()
                if cleaned:
                    result.text_preview = cleaned[:240]

    @staticmethod
    def _extract_html_info(raw_bytes: bytes, result: ProcessedFiling) -> None:
        text_decoded = raw_bytes.decode("utf-8", errors="replace")
        soup = BeautifulSoup(text_decoded, "html.parser")
        for tag in soup(["script", "style", "ix:header", "ix:hidden"]):
            tag.decompose()
        plain = _MULTI_WHITESPACE.sub(" ", soup.get_text(" ", strip=True)).strip()
        if plain:
            result.text_preview = plain[:280]

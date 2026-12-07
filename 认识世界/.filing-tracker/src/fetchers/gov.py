"""Government portal announcement/data fetchers (NBS, MOF, NHSA)."""

from __future__ import annotations

import re
import time
from datetime import date
from urllib.parse import urljoin

import urllib3
from bs4 import BeautifulSoup

from ..config import GovSourceConfig, Settings
from ..models import FilingItem
from ..state import StateStore
from .base import build_retry_session

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

_DATE_RE = re.compile(r"(20\d{2})([-/.])(\d{1,2})\2(\d{1,2})|(20\d{2})年(\d{1,2})月(\d{1,2})日")
_NHSA_RECORD_RE = re.compile(r"<record><!\[CDATA\[(.*?)\]\]></record>", re.DOTALL)


def _normalize_date(text: str) -> str | None:
    match = _DATE_RE.search(text)
    if not match:
        return None
    if match.group(1):
        year, month, day = int(match.group(1)), int(match.group(3)), int(match.group(4))
    else:
        year, month, day = int(match.group(5)), int(match.group(6)), int(match.group(7))
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _matches_keywords(title: str, include_kws: list[str], exclude_kws: list[str]) -> bool:
    if exclude_kws and any(kw in title for kw in exclude_kws):
        return False
    if include_kws and not any(kw in title for kw in include_kws):
        return False
    return True


def _decode_response(resp) -> str:
    enc = resp.apparent_encoding or resp.encoding or "utf-8"
    if enc.lower() in {"iso-8859-1", "ascii"}:
        enc = "utf-8"
    return resp.content.decode(enc, errors="replace")


class GovPortalFetcher:
    """Fetches announcements/reports from supported Chinese government portals."""

    def __init__(self, settings: Settings, state: StateStore) -> None:
        self.settings = settings
        self.state = state
        self.session = build_retry_session(
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
            }
        )
        self._last_request_ts = 0.0

    def _get_html(self, url: str) -> tuple[int, str]:
        elapsed = time.monotonic() - self._last_request_ts
        interval = max(0.2, self.settings.gov_request_interval_seconds)
        if elapsed < interval:
            time.sleep(interval - elapsed)
        self._last_request_ts = time.monotonic()

        resp = self.session.get(
            url,
            timeout=self.settings.request_timeout_seconds,
            verify=False,
        )
        if resp.status_code == 404:
            return 404, ""
        resp.raise_for_status()
        return resp.status_code, _decode_response(resp)

    @staticmethod
    def _page_url(base_url: str, page_index: int, source_type: str) -> str:
        if page_index == 0:
            return base_url
        normalized = base_url if base_url.endswith("/") else f"{base_url}/"
        ext = "html" if source_type == "GOV_STATS" else "htm"
        return urljoin(normalized, f"index_{page_index}.{ext}")

    @staticmethod
    def _parse_standard_list(html_text: str, page_url: str) -> list[tuple[str, str, str]]:
        """Parse list items of (title, publish_date, detail_url) from STATS/MOF HTML."""
        soup = BeautifulSoup(html_text, "html.parser")
        entries: list[tuple[str, str, str]] = []
        seen_urls: set[str] = set()

        for li in soup.find_all("li"):
            span = li.find("span")
            pub_date = _normalize_date(span.get_text(" ", strip=True)) if span else None
            if not pub_date:
                pub_date = _normalize_date(li.get_text(" ", strip=True))
            if not pub_date:
                continue

            # Prefer anchor with a title attribute (STATS renders dual responsive anchors).
            anchors = li.find_all("a", href=True)
            if not anchors:
                continue
            anchor = next((a for a in anchors if a.get("title")), anchors[0])
            href = str(anchor.get("href") or "").strip()
            if not href or href.startswith("#") or href.lower().startswith("javascript:"):
                continue

            detail_url = urljoin(page_url, href)
            if detail_url in seen_urls:
                continue
            seen_urls.add(detail_url)

            title = str(anchor.get("title") or anchor.get_text(" ", strip=True)).strip()
            title = re.sub(r"\s+", " ", title)
            if not title:
                continue
            entries.append((title, pub_date, detail_url))

        return entries

    @staticmethod
    def _parse_nhsa_records(html_text: str, page_url: str) -> list[tuple[str, str, str]]:
        """Parse XML CDATA records embedded in NHSA jpage column HTML."""
        entries: list[tuple[str, str, str]] = []
        seen_urls: set[str] = set()
        for match in _NHSA_RECORD_RE.finditer(html_text):
            fragment = match.group(1)
            soup = BeautifulSoup(fragment, "html.parser")
            anchor = soup.find("a", href=True)
            if not anchor:
                continue
            span = soup.find("span")
            pub_date = _normalize_date(span.get_text(" ", strip=True)) if span else None
            if not pub_date:
                pub_date = _normalize_date(soup.get_text(" ", strip=True))
            if not pub_date:
                continue
            detail_url = urljoin(page_url, str(anchor["href"]).strip())
            if detail_url in seen_urls:
                continue
            seen_urls.add(detail_url)
            title = str(anchor.get("title") or anchor.get_text(" ", strip=True)).strip()
            title = re.sub(r"\s+", " ", title)
            if title:
                entries.append((title, pub_date, detail_url))
        return entries

    def fetch(
        self,
        source: GovSourceConfig,
        start_date: date,
        end_date: date,
    ) -> list[FilingItem]:
        """Fetch matching government announcements within [start_date, end_date]."""
        start_str = start_date.isoformat()
        end_str = end_date.isoformat()

        items_by_uid: dict[str, FilingItem] = {}
        prev_page_urls: tuple[str, ...] | None = None

        max_pages = 1 if source.source_type == "GOV_NHSA" else max(1, source.max_pages)

        for page_idx in range(max_pages):
            page_url = self._page_url(source.url, page_idx, source.source_type)
            status_code, html_text = self._get_html(page_url)
            if status_code == 404 or not html_text:
                break

            if source.source_type == "GOV_NHSA":
                entries = self._parse_nhsa_records(html_text, page_url)
            else:
                entries = self._parse_standard_list(html_text, page_url)

            if not entries:
                break

            curr_urls = tuple(u for _, _, u in entries)
            if prev_page_urls is not None and curr_urls == prev_page_urls:
                # Some static columns redirect missing index_N pages back to index.
                break
            prev_page_urls = curr_urls

            page_dates: list[str] = []
            for title, pub_date, detail_url in entries:
                page_dates.append(pub_date)
                if not (start_str <= pub_date <= end_str):
                    continue
                if not _matches_keywords(title, source.include_keywords, source.exclude_keywords):
                    continue

                from pathlib import Path
                from urllib.parse import urlparse

                raw_suffix = Path(urlparse(detail_url).path).suffix.lstrip(".").lower()
                file_ext = "PDF" if raw_suffix == "pdf" else "md"

                uid = f"{source.source_type}:{detail_url}"
                items_by_uid[uid] = FilingItem(
                    uid=uid,
                    market=source.source_type,
                    ticker=source.ticker,
                    company_name=source.name,
                    folder=source.folder,
                    title=title,
                    category=source.name,
                    publish_time=pub_date,
                    publish_date=pub_date,
                    source_url=detail_url,
                    file_ext=file_ext,
                    extra={
                        "source_url": source.url,
                        "source_type": source.source_type,
                    },
                )

            if page_dates and min(page_dates) < start_str:
                # Early stop once the page reaches older than start_date.
                break

        items = list(items_by_uid.values())
        items.sort(key=lambda x: x.publish_time, reverse=True)
        return items

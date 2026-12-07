"""HKEXnews (港交所披露易) announcement fetcher."""

from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse

from ..config import CompanyConfig, Settings
from ..models import FilingItem
from ..state import StateStore, current_timestamp_iso
from .base import BaseFetcher, build_retry_session

_JSONP_RE = re.compile(r"^[^(]*\((.*)\)\s*;?\s*$", re.DOTALL)


def _parse_hkex_datetime(raw_dt: str) -> tuple[str, str]:
    """Parse 'DD/MM/YYYY HH:MM' or 'DD/MM/YYYY' into (publish_time, publish_date)."""
    cleaned = raw_dt.strip()
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
        try:
            dt = datetime.strptime(cleaned, fmt)
            if fmt == "%d/%m/%Y":
                return dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m-%d")
            return dt.strftime("%Y-%m-%d %H:%M"), dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return cleaned, cleaned[:10]


class HKEXFetcher(BaseFetcher):
    """Fetches company announcements and financial reports from HKEXnews."""

    BASE_URL = "https://www1.hkexnews.hk"
    PREFIX_URL = f"{BASE_URL}/search/prefix.do"
    ACTIVE_STOCK_URL = f"{BASE_URL}/ncms/script/eds/activestock_sehk_c.json"
    SEARCH_URL = f"{BASE_URL}/search/titleSearchServlet.do"

    def __init__(self, settings: Settings, state: StateStore) -> None:
        super().__init__(settings, state)
        self.session = build_retry_session(
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                "Referer": f"{self.BASE_URL}/search/titlesearch.xhtml?lang=zh",
            }
        )

    def _resolve_stock_id(self, company: CompanyConfig) -> str:
        if company.stock_id:
            return company.stock_id

        cache_key = f"HKEX:{company.ticker}"
        cached = self.state.get_cached_meta(cache_key)
        if cached:
            return cached

        timeout = self.settings.request_timeout_seconds
        resp = self.session.get(
            self.PREFIX_URL,
            params={
                "callback": "callback",
                "lang": "ZH",
                "type": "A",
                "name": company.ticker,
                "market": "SEHK",
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        match = _JSONP_RE.match(resp.text.strip())
        if match:
            payload = json.loads(match.group(1))
            for info in payload.get("stockInfo") or []:
                if str(info.get("code", "")).zfill(5) == company.ticker:
                    stock_id = str(info["stockId"])
                    raw_name = str(info.get("name") or company.name)
                    self.state.set_cached_meta(cache_key, stock_id, raw_name, current_timestamp_iso())
                    return stock_id

        # Fallback to full active stock JSON
        resp2 = self.session.get(self.ACTIVE_STOCK_URL, timeout=timeout)
        resp2.raise_for_status()
        for entry in resp2.json():
            if str(entry.get("c", "")).zfill(5) == company.ticker:
                stock_id = str(entry["s"])
                raw_name = str(entry.get("n") or company.name)
                self.state.set_cached_meta(cache_key, stock_id, raw_name, current_timestamp_iso())
                return stock_id

        raise RuntimeError(f"Could not resolve HKEX stockId for ticker '{company.ticker}'.")

    def _query_window(
        self,
        stock_id: str,
        win_start: date,
        win_end: date,
        row_range: int = 200,
    ) -> list[dict]:
        """Query a date window; recursively splits if HKEX indicates truncated rows."""
        resp = self.session.get(
            self.SEARCH_URL,
            params={
                "sortDir": "0",
                "sortByOptions": "DateTime",
                "category": "0",
                "market": "SEHK",
                "stockId": stock_id,
                "documentType": "-1",
                "fromDate": win_start.strftime("%Y%m%d"),
                "toDate": win_end.strftime("%Y%m%d"),
                "title": "",
                "searchType": "0",
                "t1code": "-2",
                "t2Gcode": "-2",
                "t2code": "-2",
                "rowRange": str(row_range),
                "lang": "zh",
            },
            timeout=self.settings.request_timeout_seconds,
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get("hasNextRow"):
            if win_start < win_end:
                mid = win_start + timedelta(days=(win_end - win_start).days // 2)
                left = self._query_window(stock_id, win_start, mid, row_range=row_range)
                right = self._query_window(stock_id, mid + timedelta(days=1), win_end, row_range=row_range)
                return right + left
            if row_range < 1000:
                return self._query_window(stock_id, win_start, win_end, row_range=1000)

        raw_result = data.get("result")
        if not raw_result:
            return []
        if isinstance(raw_result, str):
            return json.loads(raw_result)
        if isinstance(raw_result, list):
            return raw_result
        return []

    def fetch(
        self,
        company: CompanyConfig,
        start_date: date,
        end_date: date,
    ) -> list[FilingItem]:
        stock_id = self._resolve_stock_id(company)

        raw_rows: list[dict] = []
        cursor = start_date
        while cursor <= end_date:
            chunk_end = min(cursor + timedelta(days=29), end_date)
            raw_rows.extend(self._query_window(stock_id, cursor, chunk_end))
            cursor = chunk_end + timedelta(days=1)

        items_by_uid: dict[str, FilingItem] = {}
        for row in raw_rows:
            file_link = str(row.get("FILE_LINK") or "").strip()
            if not file_link:
                continue

            news_id = str(row.get("NEWS_ID") or "").strip()
            title = html.unescape(str(row.get("TITLE") or "")).strip()
            raw_cat = html.unescape(str(row.get("LONG_TEXT") or row.get("SHORT_TEXT") or "")).strip()
            raw_cat = re.sub(r"<[^>]+>", " ", raw_cat).strip()

            publish_time, publish_date = _parse_hkex_datetime(str(row.get("DATE_TIME") or ""))
            if not (start_date.isoformat() <= publish_date <= end_date.isoformat()):
                continue

            source_url = urljoin(self.BASE_URL, file_link)
            path_ext = Path(urlparse(file_link).path).suffix.lstrip(".").lower()
            file_type = str(row.get("FILE_TYPE") or "").strip().lower()
            file_ext = path_ext or file_type or "pdf"

            uid = f"HKEX:{company.ticker}:{file_link}"
            items_by_uid[uid] = FilingItem(
                uid=uid,
                market="HKEX",
                ticker=company.ticker,
                company_name=company.name,
                folder=company.folder,
                title=title or "未命名公告",
                category=raw_cat or "港股公告",
                publish_time=publish_time,
                publish_date=publish_date,
                source_url=source_url,
                file_ext=file_ext,
                extra={
                    "news_id": news_id,
                    "stock_id": stock_id,
                    "raw_category": raw_cat,
                    "file_info": str(row.get("FILE_INFO") or "").strip(),
                },
            )

        items = list(items_by_uid.values())
        items.sort(key=lambda x: x.publish_time, reverse=True)
        return items

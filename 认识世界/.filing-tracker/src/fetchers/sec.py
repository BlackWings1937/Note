"""SEC EDGAR announcement and filing fetcher."""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from ..config import CompanyConfig, Settings
from ..models import FilingItem
from ..state import StateStore, current_timestamp_iso
from .base import BaseFetcher, build_retry_session


class SECFetcher(BaseFetcher):
    """Fetches company filings from official SEC EDGAR submissions JSON APIs."""

    TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
    SUBMISSIONS_BASE = "https://data.sec.gov/submissions"
    ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"

    def __init__(self, settings: Settings, state: StateStore) -> None:
        super().__init__(settings, state)
        self.session = build_retry_session(
            headers={
                "User-Agent": settings.sec_user_agent,
                "Accept-Encoding": "gzip, deflate",
            }
        )
        self._last_request_ts = 0.0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request_ts
        if elapsed < 0.22:
            time.sleep(0.22 - elapsed)
        self._last_request_ts = time.monotonic()

    def _get_json(self, url: str) -> Any:
        self._throttle()
        resp = self.session.get(url, timeout=self.settings.request_timeout_seconds)
        resp.raise_for_status()
        return resp.json()

    def _get_text(self, url: str) -> str:
        self._throttle()
        resp = self.session.get(url, timeout=self.settings.request_timeout_seconds)
        resp.raise_for_status()
        return resp.text

    def _resolve_cik(self, company: CompanyConfig) -> str:
        if company.cik:
            return company.cik.zfill(10)

        cache_key = f"SEC:{company.ticker}"
        cached = self.state.get_cached_meta(cache_key)
        if cached:
            return cached.zfill(10)

        tickers_data = self._get_json(self.TICKERS_URL)
        for entry in tickers_data.values():
            if str(entry.get("ticker", "")).upper() == company.ticker:
                cik10 = str(entry["cik_str"]).zfill(10)
                raw_name = str(entry.get("title") or company.name)
                self.state.set_cached_meta(cache_key, cik10, raw_name, current_timestamp_iso())
                return cik10

        raise RuntimeError(f"Could not resolve SEC CIK for ticker '{company.ticker}'.")

    @staticmethod
    def _form_matches(form: str, allowed_forms: list[str]) -> bool:
        if not allowed_forms:
            return True
        upper = form.upper()
        base = upper.split("/")[0]
        return upper in allowed_forms or base in allowed_forms

    @staticmethod
    def _exhibit_type_matches(exhibit_type: str, allowed_prefixes: list[str]) -> bool:
        if not exhibit_type:
            return False
        prefixes = allowed_prefixes or ["EX-99"]
        upper = exhibit_type.upper()
        return any(upper == p or upper.startswith(f"{p}.") or upper.startswith(f"{p}-") for p in prefixes)

    @classmethod
    def _parse_index_exhibits(
        cls,
        index_html: str,
        allowed_prefixes: list[str],
        primary_doc: str,
    ) -> list[tuple[str, str, str]]:
        """Parse (exhibit_type, doc_name, description) tuples from an EDGAR -index.htm page."""
        soup = BeautifulSoup(index_html, "html.parser")
        exhibits: list[tuple[str, str, str]] = []
        seen_docs: set[str] = set()
        primary_lower = primary_doc.lower()

        for table in soup.find_all("table"):
            headers = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
            if not headers or "document" not in headers or "type" not in headers:
                continue
            doc_idx = headers.index("document")
            type_idx = headers.index("type")
            desc_idx = headers.index("description") if "description" in headers else -1

            for tr in table.find_all("tr"):
                cells = tr.find_all("td")
                if len(cells) <= max(doc_idx, type_idx):
                    continue
                ex_type = cells[type_idx].get_text(" ", strip=True)
                if not cls._exhibit_type_matches(ex_type, allowed_prefixes):
                    continue

                doc_cell = cells[doc_idx]
                link = doc_cell.find("a", href=True)
                raw_ref = link["href"] if link else doc_cell.get_text(" ", strip=True)
                doc_name = raw_ref.split("?")[0].rstrip("/").split("/")[-1].strip()
                if not doc_name or doc_name.lower() == primary_lower:
                    continue

                ext = Path(doc_name).suffix.lower()
                if ext not in {".htm", ".html", ".pdf", ".txt"}:
                    continue
                if doc_name.lower() in seen_docs:
                    continue
                seen_docs.add(doc_name.lower())

                desc = cells[desc_idx].get_text(" ", strip=True) if 0 <= desc_idx < len(cells) else ""
                exhibits.append((ex_type, doc_name, desc))

        return exhibits

    def _fetch_exhibits_for_8k(
        self,
        company: CompanyConfig,
        cik10: str,
        cik_num: str,
        acc_num: str,
        acc_no_dash: str,
        form: str,
        items_str: str,
        report_date: str,
        publish_time: str,
        filing_date: str,
        acc_dt: str,
        primary_doc: str,
    ) -> list[FilingItem]:
        index_url = f"{self.ARCHIVES_BASE}/{cik_num}/{acc_no_dash}/{acc_num}-index.htm"
        index_html = self._get_text(index_url)
        exhibits = self._parse_index_exhibits(index_html, company.exhibit_types, primary_doc)

        items: list[FilingItem] = []
        for ex_type, doc_name, ex_desc in exhibits:
            doc_url = f"{self.ARCHIVES_BASE}/{cik_num}/{acc_no_dash}/{doc_name}"
            file_ext = Path(doc_name).suffix.lstrip(".").lower() or "htm"
            title_parts = [f"Form {form} {ex_type}"]
            if ex_desc and ex_desc.upper() != ex_type.upper():
                title_parts.append(ex_desc)
            else:
                title_parts.append(doc_name)
            if report_date:
                title_parts.append(f"报告期 {report_date}")

            items.append(
                FilingItem(
                    uid=f"SEC:{cik10}:{acc_num}:{doc_name}",
                    market="SEC",
                    ticker=company.ticker,
                    company_name=company.name,
                    folder=company.folder,
                    title=" - ".join(title_parts),
                    category=form,
                    publish_time=publish_time,
                    publish_date=filing_date,
                    source_url=doc_url,
                    file_ext=file_ext,
                    extra={
                        "cik": cik10,
                        "accession_number": str(acc_num),
                        "form": form,
                        "items": items_str,
                        "report_date": report_date,
                        "acceptance_datetime": acc_dt,
                        "primary_document": primary_doc,
                        "exhibit_type": ex_type,
                        "exhibit_document": doc_name,
                        "exhibit_description": ex_desc,
                    },
                )
            )
        return items

    def _extract_from_block(
        self,
        block: dict[str, list[Any]],
        company: CompanyConfig,
        cik10: str,
        start_str: str,
        end_str: str,
    ) -> list[FilingItem]:
        acc_list = block.get("accessionNumber") or []
        filing_dates = block.get("filingDate") or []
        report_dates = block.get("reportDate") or []
        acc_datetimes = block.get("acceptanceDateTime") or []
        forms = block.get("form") or []
        items_list = block.get("items") or []
        primary_docs = block.get("primaryDocument") or []
        primary_descs = block.get("primaryDocDescription") or []

        cik_num = str(int(cik10))
        results: list[FilingItem] = []

        for idx, acc_num in enumerate(acc_list):
            filing_date = str(filing_dates[idx] if idx < len(filing_dates) else "").strip()
            if not filing_date or not (start_str <= filing_date <= end_str):
                continue

            form = str(forms[idx] if idx < len(forms) else "").strip()
            if not self._form_matches(form, company.forms):
                continue

            primary_doc = str(primary_docs[idx] if idx < len(primary_docs) else "").strip()
            if not primary_doc:
                continue

            report_date = str(report_dates[idx] if idx < len(report_dates) else "").strip()
            acc_dt = str(acc_datetimes[idx] if idx < len(acc_datetimes) else "").strip()
            items_val = items_list[idx] if idx < len(items_list) else ""
            if isinstance(items_val, list):
                items_str = ",".join(str(x) for x in items_val)
            else:
                items_str = str(items_val or "").strip()

            desc = str(primary_descs[idx] if idx < len(primary_descs) else "").strip()
            acc_no_dash = str(acc_num).replace("-", "")
            source_url = f"{self.ARCHIVES_BASE}/{cik_num}/{acc_no_dash}/{primary_doc}"
            file_ext = Path(primary_doc).suffix.lstrip(".").lower() or "htm"

            title_parts = [f"Form {form}"]
            if desc and desc.upper() != form.upper():
                title_parts.append(desc)
            if report_date:
                title_parts.append(f"报告期 {report_date}")
            title = " - ".join(title_parts)

            if len(acc_dt) >= 16 and "T" in acc_dt:
                publish_time = f"{filing_date} {acc_dt[11:16]} UTC"
            else:
                publish_time = filing_date

            uid = f"SEC:{cik10}:{acc_num}"
            results.append(
                FilingItem(
                    uid=uid,
                    market="SEC",
                    ticker=company.ticker,
                    company_name=company.name,
                    folder=company.folder,
                    title=title,
                    category=form,
                    publish_time=publish_time,
                    publish_date=filing_date,
                    source_url=source_url,
                    file_ext=file_ext,
                    extra={
                        "cik": cik10,
                        "accession_number": str(acc_num),
                        "form": form,
                        "items": items_str,
                        "report_date": report_date,
                        "acceptance_datetime": acc_dt,
                        "primary_document": primary_doc,
                    },
                )
            )

            base_form = form.upper().split("/")[0]
            if base_form == "8-K" and company.exhibit_8k_items:
                item_codes = {c.strip() for c in items_str.split(",") if c.strip()}
                if item_codes & set(company.exhibit_8k_items):
                    results.extend(
                        self._fetch_exhibits_for_8k(
                            company=company,
                            cik10=cik10,
                            cik_num=cik_num,
                            acc_num=str(acc_num),
                            acc_no_dash=acc_no_dash,
                            form=form,
                            items_str=items_str,
                            report_date=report_date,
                            publish_time=publish_time,
                            filing_date=filing_date,
                            acc_dt=acc_dt,
                            primary_doc=primary_doc,
                        )
                    )

        return results

    def fetch(
        self,
        company: CompanyConfig,
        start_date: date,
        end_date: date,
    ) -> list[FilingItem]:
        cik10 = self._resolve_cik(company)
        start_str = start_date.isoformat()
        end_str = end_date.isoformat()

        submissions = self._get_json(f"{self.SUBMISSIONS_BASE}/CIK{cik10}.json")
        filings_root = submissions.get("filings") or {}
        recent_block = filings_root.get("recent") or {}

        items_by_uid: dict[str, FilingItem] = {}
        for item in self._extract_from_block(recent_block, company, cik10, start_str, end_str):
            items_by_uid[item.uid] = item

        # Check whether older paginated archive JSONs could overlap [start_str, end_str].
        recent_dates = [d for d in (recent_block.get("filingDate") or []) if d]
        oldest_recent = min(recent_dates) if recent_dates else None

        if oldest_recent is None or start_str <= oldest_recent:
            for archive_meta in filings_root.get("files") or []:
                arch_name = archive_meta.get("name")
                if not arch_name:
                    continue
                arch_start = str(archive_meta.get("filingFrom") or archive_meta.get("fcStart") or "")
                arch_end = str(archive_meta.get("filingTo") or archive_meta.get("fcEnd") or "")
                if arch_start and arch_end:
                    if arch_end < start_str or arch_start > end_str:
                        continue
                arch_data = self._get_json(f"{self.SUBMISSIONS_BASE}/{arch_name}")
                block = arch_data.get("recent", arch_data) if isinstance(arch_data, dict) else {}
                for item in self._extract_from_block(block, company, cik10, start_str, end_str):
                    items_by_uid[item.uid] = item

        items = list(items_by_uid.values())
        items.sort(key=lambda x: x.publish_time, reverse=True)
        return items

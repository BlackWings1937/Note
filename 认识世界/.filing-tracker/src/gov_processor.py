"""Detail page extractor (HTML -> Markdown), attachment downloader, and highlight extractor for gov sources."""

from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import pymupdf
import urllib3
from bs4 import BeautifulSoup, NavigableString, Tag

from .config import AppConfig, GovSourceConfig
from .downloader import ensure_uppercase_pdf_suffix, sanitize_filename, short_uid_hash
from .fetchers.base import build_retry_session
from .models import FilingItem, ProcessedFiling

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

_MULTI_WS = re.compile(r"\s+")
_HIGHLIGHT_RE = re.compile(r"(亿元|万亿元|同比增长|比上年|下降|增长\s*\d|补贴|补助|减税|免征|限额|结余)")
_ATTACHMENT_EXTS = {".pdf", ".xls", ".xlsx", ".doc", ".docx", ".csv", ".zip"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
_UI_NOISE_PREFIXES = ("视力保护色", "字号：", "【打印】", "打印本页", "关闭窗口", "Aa 字体", "字体：", "分享到：")
_UI_NOISE_SUBSTRINGS = ("访问次数：", "字号：[", "分享到微信朋友圈", "【打印此页】", "【关闭窗口】")
_TIMESTAMP_PIPE_RE = re.compile(r"^\d{4}/\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2}\s*\|?$")
_BLOCK_CHILD_TAGS = ("p", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "div", "section", "article", "blockquote", "center")

_CONTENT_SELECTORS: dict[str, tuple[str, ...]] = {
    "GOV_STATS": (".detail-text-content .txt-content", ".txt-content", ".detail-text-content", ".detail-content", ".TRS_Editor", "article", "#content"),
    "GOV_MOF": (".TRS_Editor", ".my_doccontent", ".box_content", "article"),
    "GOV_NHSA": (".atricle", ".TRS_Editor", "article", ".mainbody"),
}
_ATTACHMENT_CONTAINER_SELECTORS: tuple[str, ...] = (
    ".detail-text-xgfj",
    ".my_conboxzw",
    ".conbottom",
    ".box_content",
    ".xgfj",
)


def _clean_text(text: str) -> str:
    return _MULTI_WS.sub(" ", text.replace("\xa0", " ")).strip()


def _is_ui_noise(text: str) -> bool:
    if not text:
        return True
    if text.startswith(_UI_NOISE_PREFIXES):
        return True
    if any(sub in text for sub in _UI_NOISE_SUBSTRINGS):
        return True
    if _TIMESTAMP_PIPE_RE.match(text):
        return True
    return False


def _table_to_markdown(table: Tag) -> list[str]:
    """Convert an HTML <table> into clean GitHub-Flavored Markdown table lines."""
    rows: list[list[str]] = []
    for tr in table.find_all("tr"):
        cells: list[str] = []
        for cell in tr.find_all(["th", "td"]):
            cell_txt = _clean_text(cell.get_text(" ", strip=True)).replace("|", "\\|")
            colspan = 1
            try:
                colspan = max(1, int(cell.get("colspan") or 1))
            except (TypeError, ValueError):
                colspan = 1
            cells.append(cell_txt)
            if colspan > 1:
                cells.extend([""] * (colspan - 1))
        if any(cells):
            rows.append(cells)

    if not rows:
        return []

    max_cols = max(len(r) for r in rows)
    normalized = [r + [""] * (max_cols - len(r)) for r in rows]

    lines = [
        "| " + " | ".join(normalized[0]) + " |",
        "| " + " | ".join("---" for _ in range(max_cols)) + " |",
    ]
    for row in normalized[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return lines


def html_fragment_to_markdown(container: Tag) -> str:
    """Convert a government article HTML container to readable Markdown."""
    # Remove noise blocks and hidden responsive duplicates inside the article container.
    for noise in container(["script", "style", "iframe", "noscript"]):
        noise.decompose()
    for dup_sel in (".mobile-content", ".pchide", ".detail-title"):
        for dup in container.select(dup_sel):
            dup.decompose()

    blocks: list[str] = []

    def walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                continue
            if not isinstance(child, Tag):
                continue

            name = child.name.lower()
            if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                if child.find(_BLOCK_CHILD_TAGS):
                    walk(child)
                    continue
                txt = _clean_text(child.get_text(" ", strip=True))
                if not _is_ui_noise(txt):
                    level = min(6, max(2, int(name[1]) + 1))
                    blocks.append(f"{'#' * level} {txt}")
            elif name == "table":
                md_table = _table_to_markdown(child)
                if md_table:
                    blocks.append("\n".join(md_table))
            elif name in {"ul", "ol"}:
                list_lines: list[str] = []
                for idx, li in enumerate(child.find_all("li", recursive=False), start=1):
                    txt = _clean_text(li.get_text(" ", strip=True))
                    if txt and not _is_ui_noise(txt):
                        prefix = f"{idx}." if name == "ol" else "-"
                        list_lines.append(f"{prefix} {txt}")
                if list_lines:
                    blocks.append("\n".join(list_lines))
            elif name in {"p", "div", "section", "article", "center", "blockquote", "span", "font"}:
                if child.find(_BLOCK_CHILD_TAGS):
                    walk(child)
                elif name in {"p", "div", "section", "article", "center", "blockquote"}:
                    txt = _clean_text(child.get_text(" ", strip=True))
                    if not _is_ui_noise(txt):
                        blocks.append(txt)

    walk(container)

    if not blocks:
        # Fallback to plain paragraph splitting
        for line in container.get_text("\n", strip=True).splitlines():
            cleaned = _clean_text(line)
            if not _is_ui_noise(cleaned):
                blocks.append(cleaned)

    return "\n\n".join(blocks).strip()


def extract_highlights(markdown_body: str, limit: int = 4) -> str | None:
    """Extract key numeric/policy sentences from markdown body as a short preview."""
    candidates: list[str] = []
    for raw_line in markdown_body.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("|"):
            continue
        # Split into sentences by Chinese period.
        for sent in re.split(r"(?<=。)", line):
            s = sent.strip()
            if len(s) < 12:
                continue
            if _HIGHLIGHT_RE.search(s):
                candidates.append(s)
                if len(candidates) >= limit:
                    return " ".join(candidates)[:360]
    if candidates:
        return " ".join(candidates)[:360]
    # Fallback to first meaningful paragraph
    for raw_line in markdown_body.splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#") and not line.startswith("|"):
            return line[:260]
    return None


class GovDocumentProcessor:
    """Downloads government detail pages, converts to Markdown, and fetches attachments."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.session = build_retry_session(
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "zh-CN,zh;q=0.9",
            }
        )
        self._last_request_ts = 0.0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request_ts
        interval = max(0.2, self.config.settings.gov_request_interval_seconds)
        if elapsed < interval:
            time.sleep(interval - elapsed)
        self._last_request_ts = time.monotonic()

    def _download_attachment(self, url: str, target_dir: Path, link_text: str) -> Path | None:
        parsed_path = Path(urlparse(url).path)
        raw_ext = parsed_path.suffix.lstrip(".")
        if not raw_ext:
            return None
        ext = "PDF" if raw_ext.lower() == "pdf" else raw_ext.lower()
        base_name = sanitize_filename(link_text or parsed_path.stem, max_len=60)
        uid_hash = short_uid_hash(url)
        target_path = target_dir / f"{base_name}_{uid_hash}.{ext}"

        target_dir.mkdir(parents=True, exist_ok=True)
        if not target_path.exists():
            self._throttle()
            resp = self.session.get(
                url,
                timeout=self.config.settings.request_timeout_seconds,
                stream=True,
                verify=False,
            )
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

        if ext == "PDF":
            target_path = ensure_uppercase_pdf_suffix(target_path)
        return target_path

    def process(self, item: FilingItem, source: GovSourceConfig) -> ProcessedFiling:
        """Fetch detail HTML, convert body to Markdown, download attachments, and save."""
        result = ProcessedFiling(item=item)
        if not self.config.settings.download_files:
            return result

        article_dir = self.config.gov_article_dir(source)
        article_dir.mkdir(parents=True, exist_ok=True)

        safe_title = sanitize_filename(item.title)
        uid_suffix = short_uid_hash(item.uid)
        raw_dir = self.config.gov_raw_dir(source)
        url_ext = Path(urlparse(item.source_url).path).suffix.lower()

        try:
            if url_ext in _ATTACHMENT_EXTS:
                att_path = self._download_attachment(item.source_url, raw_dir, f"{item.publish_date}_{safe_title}")
                if att_path is not None:
                    raw_bytes = att_path.read_bytes()
                    result.local_path = att_path
                    result.file_size_bytes = len(raw_bytes)
                    result.file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
                    if att_path.suffix.upper() == ".PDF":
                        with pymupdf.open(att_path) as doc:
                            result.page_count = doc.page_count
                            toc = doc.get_toc(simple=True) or []
                            result.toc_preview = [
                                (int(lvl), str(t).strip(), int(pg))
                                for lvl, t, pg in toc
                                if int(lvl) <= 2 and str(t).strip()
                            ][:12]
                            if not result.toc_preview and doc.page_count > 0:
                                first_txt = _clean_text(doc.load_page(0).get_text("text") or "")
                                if first_txt:
                                    result.text_preview = first_txt[:240]
                return result

            md_path = article_dir / f"{item.publish_date}_{safe_title}_{uid_suffix}.md"
            self._throttle()
            resp = self.session.get(
                item.source_url,
                timeout=self.config.settings.request_timeout_seconds,
                verify=False,
            )
            resp.raise_for_status()
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "application/pdf" in content_type or resp.content[:5] == b"%PDF-":
                raw_dir.mkdir(parents=True, exist_ok=True)
                pdf_path = raw_dir / f"{item.publish_date}_{safe_title}_{uid_suffix}.PDF"
                pdf_path.write_bytes(resp.content)
                pdf_path = ensure_uppercase_pdf_suffix(pdf_path)
                result.local_path = pdf_path
                result.file_size_bytes = len(resp.content)
                result.file_sha256 = hashlib.sha256(resp.content).hexdigest()
                with pymupdf.open(pdf_path) as doc:
                    result.page_count = doc.page_count
                return result

            enc = resp.apparent_encoding or resp.encoding or "utf-8"
            if enc.lower() in {"iso-8859-1", "ascii"}:
                enc = "utf-8"
            html_text = resp.content.decode(enc, errors="replace")

            soup = BeautifulSoup(html_text, "html.parser")
            container: Tag | None = None
            for selector in _CONTENT_SELECTORS.get(source.source_type, (".TRS_Editor", "article")):
                container = soup.select_one(selector)
                if container is not None:
                    break
            if container is None:
                container = soup.body or soup

            # Collect attachments inside the article area and common portal attachment blocks.
            attachment_links: list[tuple[str, str]] = []
            seen_att_urls: set[str] = set()
            search_scopes: list[Tag] = [container]
            for att_sel in _ATTACHMENT_CONTAINER_SELECTORS:
                for matched in soup.select(att_sel):
                    if matched not in search_scopes:
                        search_scopes.append(matched)

            for scope in search_scopes:
                for anchor in scope.find_all("a", href=True):
                    href = str(anchor["href"]).strip()
                    abs_url = urljoin(item.source_url, href)
                    ext_lower = Path(urlparse(abs_url).path).suffix.lower()
                    if ext_lower in _ATTACHMENT_EXTS and abs_url not in seen_att_urls:
                        seen_att_urls.add(abs_url)
                        att_name = _clean_text(anchor.get_text(" ", strip=True)) or Path(urlparse(abs_url).path).stem
                        attachment_links.append((att_name, abs_url))

            saved_attachments: list[tuple[str, Path, str]] = []
            saved_images: list[tuple[str, Path]] = []
            seen_img_urls: set[str] = set()
            for img in container.find_all("img", src=True):
                if img.find_parent(class_=lambda c: c and any(k in c for k in ("mobile-content", "pchide"))):
                    continue
                src = str(img["src"]).strip()
                if not src or src.startswith("data:"):
                    continue
                abs_img_url = urljoin(item.source_url, src)
                if abs_img_url in seen_img_urls:
                    continue
                img_ext = Path(urlparse(abs_img_url).path).suffix.lower()
                if img_ext not in _IMAGE_EXTS:
                    continue
                if any(skip in abs_img_url.lower() for skip in ("icon", "logo", "print", "share", "close")):
                    continue
                seen_img_urls.add(abs_img_url)
                try:
                    img_alt = _clean_text(str(img.get("alt") or "")) or f"正文图表_{len(saved_images) + 1}"
                    img_path = self._download_attachment(abs_img_url, raw_dir, img_alt)
                    if img_path is not None:
                        saved_images.append((img_alt, img_path))
                except Exception:  # noqa: BLE001
                    continue

            for att_name, att_url in attachment_links:
                try:
                    att_path = self._download_attachment(att_url, raw_dir, att_name)
                    if att_path is not None:
                        saved_attachments.append((att_name, att_path, att_url))
                        if att_path.suffix.upper() == ".PDF" and result.page_count is None:
                            with pymupdf.open(att_path) as doc:
                                result.page_count = doc.page_count
                except Exception:  # noqa: BLE001
                    # Do not fail the whole article if an auxiliary attachment fails.
                    continue

            md_body = html_fragment_to_markdown(container)
            result.text_preview = extract_highlights(md_body)

            doc_lines = [
                f"# {item.title}",
                "",
                f"- **发布机构 / 栏目**：{source.name}",
                f"- **发布日期**：`{item.publish_date}`",
                f"- **分类**：`{item.category}`",
                f"- **官方原文**：[{item.source_url}]({item.source_url})",
                "",
                "---",
                "",
                md_body or "（正文为空，请查看官方原文或附件）",
            ]

            if saved_images:
                doc_lines.extend(["", "---", "", "## 正文图表", ""])
                for img_alt, img_path in saved_images:
                    rel_img = f"{self.config.settings.gov_raw_subdir}/{img_path.name}"
                    doc_lines.append(f"![{img_alt}]({rel_img})")

            if saved_attachments:
                doc_lines.extend(["", "---", "", "## 原始附件", ""])
                for att_name, att_path, att_url in saved_attachments:
                    rel_att = f"{self.config.settings.gov_raw_subdir}/{att_path.name}"
                    doc_lines.append(f"- [{att_name}]({rel_att})（[官方链接]({att_url})）")

            full_md = "\n".join(doc_lines).rstrip() + "\n"
            md_path.write_text(full_md, encoding="utf-8")

            raw_bytes = md_path.read_bytes()
            result.local_path = md_path
            result.file_size_bytes = len(raw_bytes)
            result.file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        except Exception as exc:  # noqa: BLE001
            result.download_error = str(exc)

        return result

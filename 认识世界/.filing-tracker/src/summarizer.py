"""Markdown summary generator (supports appending multiple batches on the same day)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import quote

from .classifier import format_sec_8k_items
from .config import AppConfig
from .models import CompanyFetchReport, ProcessedFiling

_BATCH_HEADER_RE = re.compile(r"^##\s+批次\s+(\d+)\b", re.MULTILINE)


def _format_size(size_bytes: int | None) -> str:
    if size_bytes is None:
        return "-"
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def _escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _relative_md_link(from_dir: Path, target_file: Path) -> str:
    rel = os.path.relpath(target_file.resolve(), from_dir.resolve()).replace("\\", "/")
    return quote(rel, safe="/:._-")


class SummaryWriter:
    """Generates or appends daily/backfill announcement summary Markdown files."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def write(
        self,
        mode: str,
        run_date: str,
        run_time: str,
        start_date: str,
        end_date: str,
        reports: list[CompanyFetchReport],
        summary_kind: str = "companies",
    ) -> Path | None:
        """Write or append a run batch to the day's summary file.

        Returns the written file path, or None if skipped due to zero updates.
        """
        total_scanned = sum(r.scanned for r in reports)
        total_skipped = sum(r.skipped_existing for r in reports)
        total_new = sum(len(r.newly_added) for r in reports)
        total_failed = sum(len(r.failed_downloads) for r in reports)
        company_errors = [r for r in reports if r.error]

        if (
            self.config.settings.skip_summary_when_empty
            and total_new == 0
            and total_failed == 0
            and not company_errors
        ):
            return None

        summary_dir = self.config.summary_dir_path
        summary_dir.mkdir(parents=True, exist_ok=True)

        if summary_kind == "gov":
            if mode == "backfill":
                s_compact = start_date.replace("-", "")
                e_compact = end_date.replace("-", "")
                filename = f"{run_date}_政府宏观与财政区间摘要_{s_compact}-{e_compact}.md"
                doc_title = f"# {run_date} 政府宏观与财政区间摘要（{start_date} ~ {end_date}）"
            else:
                filename = f"{run_date}_政府宏观与财政摘要.md"
                doc_title = f"# {run_date} 政府宏观与财政摘要"
        else:
            if mode == "backfill":
                s_compact = start_date.replace("-", "")
                e_compact = end_date.replace("-", "")
                filename = f"{run_date}_历史区间公告摘要_{s_compact}-{e_compact}.md"
                doc_title = f"# {run_date} 历史区间公告摘要（{start_date} ~ {end_date}）"
            else:
                filename = f"{run_date}_每日公告更新摘要.md"
                doc_title = f"# {run_date} 每日公告更新摘要"

        summary_path = summary_dir / filename

        existing_content = ""
        batch_num = 1
        if summary_path.exists():
            existing_content = summary_path.read_text(encoding="utf-8")
            matches = [int(m.group(1)) for m in _BATCH_HEADER_RE.finditer(existing_content)]
            batch_num = (max(matches) + 1) if matches else 2

        batch_md = self._render_batch(
            batch_num=batch_num,
            mode=mode,
            run_date=run_date,
            run_time=run_time,
            start_date=start_date,
            end_date=end_date,
            reports=reports,
            summary_dir=summary_dir,
            total_scanned=total_scanned,
            total_skipped=total_skipped,
            total_new=total_new,
            total_failed=total_failed,
            summary_kind=summary_kind,
        )

        if existing_content.strip():
            combined = existing_content.rstrip() + "\n\n---\n\n" + batch_md
        else:
            combined = f"{doc_title}\n\n{batch_md}"

        summary_path.write_text(combined, encoding="utf-8")
        return summary_path

    def _render_batch(
        self,
        batch_num: int,
        mode: str,
        run_date: str,
        run_time: str,
        start_date: str,
        end_date: str,
        reports: list[CompanyFetchReport],
        summary_dir: Path,
        total_scanned: int,
        total_skipped: int,
        total_new: int,
        total_failed: int,
        summary_kind: str = "companies",
    ) -> str:
        target_unit = "个政府栏目" if summary_kind == "gov" else "家公司"
        entity_col = "机构 / 栏目" if summary_kind == "gov" else "公司"
        lines: list[str] = [
            f"## 批次 {batch_num}（{run_date} {run_time}）",
            "",
            f"- **运行模式**：`{mode}`（检查区间：`{start_date}` ~ `{end_date}`）",
            (
                f"- **扫描统计**：检查 `{len(reports)}` {target_unit}，命中 `{total_scanned}` 条，"
                f"去重跳过 `{total_skipped}` 条，**本次新增 `{total_new}` 条**"
                + (f"，下载失败 `{total_failed}` 条" if total_failed else "")
            ),
            "",
        ]

        # Collect P0 items vs P1/P2 items across companies
        p0_by_company: list[tuple[CompanyFetchReport, list[ProcessedFiling]]] = []
        other_items: list[tuple[CompanyFetchReport, ProcessedFiling]] = []

        for report in reports:
            p0 = [pf for pf in report.newly_added if pf.item.priority == "P0"]
            others = [pf for pf in report.newly_added if pf.item.priority != "P0"]
            if p0:
                p0_by_company.append((report, p0))
            for pf in others:
                other_items.append((report, pf))

        if p0_by_company:
            lines.append("### 重点公告（P0）")
            lines.append("")
            for report, p0_list in p0_by_company:
                lines.append(f"#### {report.company_name}（{report.ticker} · {report.market}）")
                lines.append("")
                lines.append("| 发布时间 | 分类 | 公告标题 / 申报内容 | 页数 / 大小 | 原文链接 | 本地归档 |")
                lines.append("| --- | --- | --- | --- | --- | --- |")
                for pf in p0_list:
                    lines.append(self._format_table_row(pf, summary_dir))
                lines.append("")

                # Add optional TOC or snippet previews for P0 items
                for pf in p0_list:
                    preview_block = self._render_preview_details(pf)
                    if preview_block:
                        lines.extend(preview_block)
                        lines.append("")

        if other_items:
            lines.append("### 常规及高频公告（P1 / P2）")
            lines.append("")
            lines.append(f"<details>")
            lines.append(f"<summary>展开查看 {len(other_items)} 条常规 / 低噪公告</summary>")
            lines.append("")
            lines.append(f"| {entity_col} | 发布时间 | 分类 | 公告标题 | 页数 / 大小 | 原文链接 | 本地归档 |")
            lines.append("| --- | --- | --- | --- | --- | --- | --- |")
            for report, pf in other_items:
                item = pf.item
                title_display = self._build_title_display(pf)
                size_info = self._format_size_pages(pf)
                src_link = f"[原文]({item.source_url})"
                local_link = self._format_local_link(pf, summary_dir)
                lines.append(
                    f"| {_escape_md_cell(report.company_name)} (`{report.ticker}`) "
                    f"| `{item.publish_time}` "
                    f"| `{_escape_md_cell(item.category)}` "
                    f"| {_escape_md_cell(title_display)} "
                    f"| {size_info} "
                    f"| {src_link} "
                    f"| {local_link} |"
                )
            lines.append("")
            lines.append("</details>")
            lines.append("")

        # Errors section if any
        failed_companies = [r for r in reports if r.error]
        failed_files = [(r, pf) for r in reports for pf in r.failed_downloads]
        if failed_companies or failed_files:
            lines.append("### 异常与待重试项")
            lines.append("")
            for r in failed_companies:
                lines.append(f"- **接口异常**：{r.company_name}（`{r.ticker}`）：`{r.error}`")
            for r, pf in failed_files:
                lines.append(
                    f"- **下载失败**：{r.company_name}（`{r.ticker}`）— `{pf.item.title}`：`{pf.download_error}`"
                )
            lines.append("")

        return "\n".join(lines).rstrip() + "\n"

    def _build_title_display(self, pf: ProcessedFiling) -> str:
        item = pf.item
        title = item.title
        if item.market == "SEC" and item.extra.get("items"):
            items_label = format_sec_8k_items(str(item.extra["items"]))
            if items_label:
                title = f"{title}（{items_label}）"
        return title

    def _format_size_pages(self, pf: ProcessedFiling) -> str:
        parts: list[str] = []
        if pf.page_count is not None:
            parts.append(f"{pf.page_count} 页")
        if pf.file_size_bytes is not None:
            parts.append(_format_size(pf.file_size_bytes))
        return " / ".join(parts) if parts else "-"

    def _format_local_link(self, pf: ProcessedFiling, summary_dir: Path) -> str:
        if pf.local_path is not None:
            rel = _relative_md_link(summary_dir, pf.local_path)
            return f"[本地文件]({rel})"
        if pf.download_error:
            return "下载失败"
        return "-"

    def _format_table_row(self, pf: ProcessedFiling, summary_dir: Path) -> str:
        item = pf.item
        title_display = self._build_title_display(pf)
        size_info = self._format_size_pages(pf)
        src_link = f"[原文]({item.source_url})"
        local_link = self._format_local_link(pf, summary_dir)
        return (
            f"| `{item.publish_time}` "
            f"| `{_escape_md_cell(item.category)}` "
            f"| {_escape_md_cell(title_display)} "
            f"| {size_info} "
            f"| {src_link} "
            f"| {local_link} |"
        )

    @staticmethod
    def _render_preview_details(pf: ProcessedFiling) -> list[str]:
        if pf.toc_preview:
            block = [
                "<details>",
                f"<summary>目录大纲：{ _escape_md_cell(pf.item.title) }</summary>",
                "",
            ]
            for level, title, page in pf.toc_preview:
                indent = "  " * max(0, level - 1)
                block.append(f"{indent}- {title}（第 {page} 页）")
            block.append("</details>")
            return block

        if pf.text_preview:
            return [
                "<details>",
                f"<summary>首部文本摘录：{ _escape_md_cell(pf.item.title) }</summary>",
                "",
                f"> {pf.text_preview}",
                "",
                "</details>",
            ]

        return []

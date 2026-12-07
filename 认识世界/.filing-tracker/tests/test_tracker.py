"""Unit tests for classifier, deduplication state, HKEX/SEC parsing, and summary appending."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

from src.classifier import classify_filing, classify_gov_filing
from src.config import AppConfig, CompanyConfig, GovSourceConfig, Settings, load_config
from src.downloader import ensure_uppercase_pdf_suffix
from src.fetchers.gov import GovPortalFetcher
from src.fetchers.hkex import _parse_hkex_datetime
from src.fetchers.sec import SECFetcher
from src.gov_processor import GovDocumentProcessor, extract_highlights, html_fragment_to_markdown
from src.models import CompanyFetchReport, FilingItem, ProcessedFiling
from src.state import StateStore
from src.summarizer import SummaryWriter


class TestFilingTracker(unittest.TestCase):
    def test_hkex_datetime_parsing(self) -> None:
        self.assertEqual(_parse_hkex_datetime("18/11/2026 16:30"), ("2026-11-18 16:30", "2026-11-18"))
        self.assertEqual(_parse_hkex_datetime("05/11/2026"), ("2026-11-05", "2026-11-05"))

    def test_classifier_hkex_traditional_and_simplified(self) -> None:
        company = CompanyConfig(name="腾讯控股", folder="腾讯", market="HKEX", ticker="00700")

        earnings = FilingItem(
            uid="HKEX:00700:/a.pdf",
            market="HKEX",
            ticker="00700",
            company_name="腾讯控股",
            folder="腾讯",
            title="截至二零二六年九月三十日止三個月及九個月業績公佈",
            category="公告及通告",
            publish_time="2026-11-18 16:30",
            publish_date="2026-11-18",
            source_url="https://example.com/a.pdf",
            file_ext="pdf",
        )
        classify_filing(earnings, company)
        self.assertEqual(earnings.priority, "P0")

        repurchase = FilingItem(
            uid="HKEX:00700:/b.pdf",
            market="HKEX",
            ticker="00700",
            company_name="腾讯控股",
            folder="腾讯",
            title="翌日披露報表 - 已發行股份變動及股份購回",
            category="翌日披露報表",
            publish_time="2026-10-15 17:29",
            publish_date="2026-10-15",
            source_url="https://example.com/b.pdf",
            file_ext="pdf",
        )
        classify_filing(repurchase, company)
        self.assertEqual(repurchase.priority, "P2")

    def test_classifier_sec_forms_and_8k_items(self) -> None:
        company = CompanyConfig(name="谷歌", folder="谷歌", market="SEC", ticker="GOOGL")

        item_10q = FilingItem(
            uid="SEC:0001652044:1",
            market="SEC",
            ticker="GOOGL",
            company_name="谷歌",
            folder="谷歌",
            title="Form 10-Q - 报告期 2026-09-30",
            category="10-Q",
            publish_time="2026-10-30",
            publish_date="2026-10-30",
            source_url="https://www.sec.gov/1.htm",
            file_ext="htm",
            extra={"form": "10-Q", "items": ""},
        )
        classify_filing(item_10q, company)
        self.assertEqual(item_10q.priority, "P0")

        item_8k = FilingItem(
            uid="SEC:0001652044:2",
            market="SEC",
            ticker="GOOGL",
            company_name="谷歌",
            folder="谷歌",
            title="Form 8-K",
            category="8-K",
            publish_time="2026-10-29",
            publish_date="2026-10-29",
            source_url="https://www.sec.gov/2.htm",
            file_ext="htm",
            extra={"form": "8-K", "items": "2.02,9.01"},
        )
        classify_filing(item_8k, company)
        self.assertEqual(item_8k.priority, "P0")

    def test_state_dedup_and_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = StateStore(root / "state.db")
            item = FilingItem(
                uid="HKEX:00700:/x.pdf",
                market="HKEX",
                ticker="00700",
                company_name="腾讯控股",
                folder="腾讯",
                title="业绩公告",
                category="P0-业绩/财报",
                publish_time="2026-11-18 16:30",
                publish_date="2026-11-18",
                source_url="https://example.com/x.pdf",
                file_ext="pdf",
                priority="P0",
            )
            pf = ProcessedFiling(item=item, download_error="timeout")
            state.upsert_filing(pf, "failed", "run1", "2026-11-29T01:00:00", root)

            # Failed status must NOT be skipped so it retries
            statuses = state.get_existing_statuses([item.uid])
            self.assertFalse(state.should_skip(item.uid, statuses, download_files=True))

            # Downloaded status MUST be skipped
            pf_ok = ProcessedFiling(item=item, local_path=root / "腾讯/原始报表/x.pdf", file_size_bytes=123)
            state.upsert_filing(pf_ok, "downloaded", "run2", "2026-11-29T01:01:00", root)
            statuses2 = state.get_existing_statuses([item.uid])
            self.assertTrue(state.should_skip(item.uid, statuses2, download_files=True))

    def test_summary_skip_empty_and_same_day_append(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tracker_root = root / ".filing-tracker"
            cfg = AppConfig(
                workspace_root=root,
                tracker_root=tracker_root,
                settings=Settings(skip_summary_when_empty=True),
                companies=[],
            )
            writer = SummaryWriter(cfg)

            empty_report = CompanyFetchReport(company_name="腾讯控股", ticker="00700", market="HKEX", folder="腾讯", scanned=5, skipped_existing=5)
            out_empty = writer.write("daily", "2026-11-29", "08:30:00", "2026-11-26", "2026-11-29", [empty_report])
            self.assertIsNone(out_empty)

            raw_dir = root / "腾讯" / "原始报表"
            raw_dir.mkdir(parents=True)
            pdf_file = raw_dir / "2026-11-18_test.pdf"
            pdf_file.write_bytes(b"pdf")

            item1 = FilingItem(
                uid="HKEX:00700:/1.pdf",
                market="HKEX",
                ticker="00700",
                company_name="腾讯控股",
                folder="腾讯",
                title="季度业绩公告",
                category="P0-业绩/财报",
                publish_time="2026-11-18 16:30",
                publish_date="2026-11-18",
                source_url="https://example.com/1.pdf",
                file_ext="pdf",
                priority="P0",
            )
            rep1 = CompanyFetchReport(
                company_name="腾讯控股",
                ticker="00700",
                market="HKEX",
                folder="腾讯",
                scanned=1,
                newly_added=[ProcessedFiling(item=item1, local_path=pdf_file, file_size_bytes=1024, page_count=10)],
            )
            p1 = writer.write("daily", "2026-11-29", "08:30:00", "2026-11-26", "2026-11-29", [rep1])
            self.assertIsNotNone(p1)
            self.assertEqual(p1.name, "2026-11-29_每日公告更新摘要.md")

            # Second run on same day appends Batch 2 into the same file
            p2 = writer.write("daily", "2026-11-29", "12:00:00", "2026-11-26", "2026-11-29", [rep1])
            self.assertEqual(p1, p2)
            content = p2.read_text(encoding="utf-8")
            self.assertIn("## 批次 1（2026-11-29 08:30:00）", content)
            self.assertIn("## 批次 2（2026-11-29 12:00:00）", content)

    def test_ensure_uppercase_pdf_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lower_pdf = root / "2026-11-18_report_abc123.pdf"
            lower_pdf.write_bytes(b"%PDF-1.4\n")
            fixed = ensure_uppercase_pdf_suffix(lower_pdf)
            self.assertEqual(fixed.name, "2026-11-18_report_abc123.PDF")
            actual_names = [p.name for p in root.iterdir()]
            self.assertEqual(actual_names, ["2026-11-18_report_abc123.PDF"])

    def test_gov_parsers_and_html_to_markdown(self) -> None:
        html_list = """
        <ul>
          <li>
            <a class="fl pc_1600" href="./202611/t20261127_1.html" title="2026年1—10月份全国规模以上工业企业利润增长16.0%">2026年1—10月份...</a>
            <a class="fl pchide" href="./202611/t20261127_1.html" title="2026年1—10月份全国规模以上工业企业利润增长16.0%">2026年1—10月份...</a>
            <span>2026-11-27</span>
          </li>
        </ul>
        """
        entries = GovPortalFetcher._parse_standard_list(html_list, "https://www.stats.gov.cn/sj/zxfb/")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0][1], "2026-11-27")
        self.assertEqual(entries[0][2], "https://www.stats.gov.cn/sj/zxfb/202611/t20261127_1.html")

        nhsa_xml = """
        <script type="text/xml"><datastore><recordset>
        <record><![CDATA[ <li><a href="/art/2026/11/24/art_7_23509.html" title="2026年1-10月基本医疗保险统筹基金和生育保险主要指标">2026年1-10月基本医疗保险统筹基金和生育保险主要指标</a><span>2026-11-24</span></li> ]]></record>
        </recordset></datastore></script>
        """
        nhsa_entries = GovPortalFetcher._parse_nhsa_records(nhsa_xml, "https://www.nhsa.gov.cn/col/col7/")
        self.assertEqual(len(nhsa_entries), 1)
        self.assertEqual(nhsa_entries[0][1], "2026-11-24")

        detail_html = """
        <div class="detail-content">
          <div class="detail-title"><h3>2026/11/16 10:00 |</h3><h3>Aa 字体： 小 中 大 | 分享到：</h3></div>
          <div class="detail-text-content mhide">
            <div class="txt-content">
              <p><div class="trs_editor_view">
                <p>第一段：2026年1—10月份，全国一般公共预算收入186000亿元，同比增长3.2%。</p>
                <p>第二段：工业生产平稳增长。</p>
                <table>
                  <tr><th>项目</th><th>金额（亿元）</th></tr>
                  <tr><td>一般公共预算支出</td><td>225000</td></tr>
                </table>
              </div></p>
            </div>
          </div>
          <div class="mobile-content pchide">
            <p>第一段：2026年1—10月份，全国一般公共预算收入186000亿元，同比增长3.2%。</p>
          </div>
        </div>
        """
        soup = BeautifulSoup(detail_html, "html.parser")
        md = html_fragment_to_markdown(soup.select_one(".detail-content"))
        self.assertEqual(md.count("第一段："), 1)
        self.assertIn("第一段：2026年1—10月份", md)
        self.assertIn("第二段：工业生产平稳增长。", md)
        self.assertNotIn("Aa 字体", md)
        self.assertIn("| 项目 | 金额（亿元） |", md)
        self.assertIn("| 一般公共预算支出 | 225000 |", md)
        hl = extract_highlights(md)
        self.assertIsNotNone(hl)
        self.assertIn("186000亿元", hl)

    def test_gov_summary_split_filename(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = AppConfig(
                workspace_root=root,
                tracker_root=root / ".filing-tracker",
                settings=Settings(skip_summary_when_empty=True, summary_split_gov=True),
                companies=[],
            )
            writer = SummaryWriter(cfg)
            src = GovSourceConfig(
                name="财政部-财政与债务数据",
                source_type="GOV_MOF",
                ticker="MOF_GKS",
                folder="宏观与财政/财政部",
                url="https://gks.mof.gov.cn/tongjishuju/",
            )
            item = FilingItem(
                uid="GOV_MOF:https://gks.mof.gov.cn/1.htm",
                market="GOV_MOF",
                ticker="MOF_GKS",
                company_name=src.name,
                folder=src.folder,
                title="2026年1-10月财政收支情况",
                category="财政部",
                publish_time="2026-11-20",
                publish_date="2026-11-20",
                source_url="https://gks.mof.gov.cn/1.htm",
                file_ext="md",
            )
            classify_gov_filing(item, src)
            self.assertEqual(item.priority, "P0")

            other_item = FilingItem(
                uid="GOV_MOF:https://zhs.mof.gov.cn/2.htm",
                market="GOV_MOF",
                ticker="MOF_DATA",
                company_name="财政部-综合财政数据",
                folder=src.folder,
                title="2026年10月份全国彩票销售情况",
                category="P1-财政部-综合财政数据",
                publish_time="2026-11-23",
                publish_date="2026-11-23",
                source_url="https://zhs.mof.gov.cn/2.htm",
                file_ext="md",
                priority="P1",
            )

            rep = CompanyFetchReport(
                company_name=src.name,
                ticker=src.ticker,
                market=src.source_type,
                folder=src.folder,
                scanned=2,
                newly_added=[
                    ProcessedFiling(item=item, file_size_bytes=512),
                    ProcessedFiling(item=other_item, file_size_bytes=256),
                ],
            )
            p_daily = writer.write("daily", "2026-11-29", "08:30:00", "2026-11-26", "2026-11-29", [rep], summary_kind="gov")
            self.assertIsNotNone(p_daily)
            self.assertEqual(p_daily.name, "2026-11-29_政府宏观与财政摘要.md")
            summary_txt = p_daily.read_text(encoding="utf-8")
            self.assertIn("个政府栏目", summary_txt)
            self.assertIn("| 机构 / 栏目 |", summary_txt)

    def test_gov_mof_attachment_outside_trs_editor(self) -> None:
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = AppConfig(
                workspace_root=root,
                tracker_root=root / ".filing-tracker",
                settings=Settings(gov_request_interval_seconds=0.0),
                companies=[],
            )
            src = GovSourceConfig(
                name="财政部-税政司政策",
                source_type="GOV_MOF",
                ticker="MOF_SZS",
                folder="宏观与财政/财政部",
                url="https://szs.mof.gov.cn/zhengcefabu/",
            )
            item = FilingItem(
                uid="GOV_MOF:https://szs.mof.gov.cn/zhengcefabu/202610/t20261012_1.htm",
                market="GOV_MOF",
                ticker="MOF_SZS",
                company_name=src.name,
                folder=src.folder,
                title="关于调整部分产品出口退税政策的公告",
                category="P0-税收减免政策",
                publish_time="2026-10-12",
                publish_date="2026-10-12",
                source_url="https://szs.mof.gov.cn/zhengcefabu/202610/t20261012_1.htm",
                file_ext="md",
                priority="P0",
            )
            html_page = """
            <html><body><div class="box_content">
              <div class="my_conboxzw">
                <div class="my_doccontent"><div class="TRS_Editor"><p>现调整部分产品出口退税率。</p></div></div>
                <div>附件下载：<a href="./P020261012.pdf">附件1产品清单.pdf</a></div>
              </div>
            </div></body></html>
            """.encode("utf-8")

            proc = GovDocumentProcessor(cfg)

            def fake_get(url: str, **kwargs):  # noqa: ANN001, ANN202
                resp = MagicMock()
                resp.raise_for_status = MagicMock()
                if url.endswith(".htm"):
                    resp.headers = {"Content-Type": "text/html; charset=utf-8"}
                    resp.content = html_page
                    resp.apparent_encoding = "utf-8"
                    resp.encoding = "utf-8"
                else:
                    resp.headers = {"Content-Type": "application/pdf"}
                    resp.content = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
                    resp.iter_content = lambda chunk_size=65536: [resp.content]
                return resp

            proc.session.get = fake_get  # type: ignore[method-assign]
            res = proc.process(item, src)
            self.assertIsNone(res.download_error)
            self.assertIsNotNone(res.local_path)
            md_txt = res.local_path.read_text(encoding="utf-8")
            self.assertIn("现调整部分产品出口退税率。", md_txt)
            self.assertIn("## 原始附件", md_txt)
            self.assertIn("附件1产品清单", md_txt)
            att_files = list((root / "宏观与财政" / "财政部" / "原始附件").iterdir())
            self.assertEqual(len(att_files), 1)
            self.assertTrue(att_files[0].name.endswith(".PDF"))

    def test_sec_8k_exhibit_config_and_index_parsing(self) -> None:
        config_path = Path(__file__).resolve().parent.parent / "config.yaml"
        cfg = load_config(config_path)
        nvda = next((c for c in cfg.companies if c.ticker == "NVDA"), None)
        self.assertIsNotNone(nvda)
        assert nvda is not None
        self.assertEqual(nvda.exhibit_8k_items, ["2.02"])
        self.assertEqual(nvda.exhibit_types, ["EX-99"])

        index_html = """
        <html><body>
          <table class="tableFile" summary="Document Format Files">
            <tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>
            <tr><td>1</td><td>8-K</td><td><a href="/ix?doc=/Archives/edgar/data/1045810/000104581026000088/nvda-20261117.htm">nvda-20261117.htm</a></td><td>8-K</td><td>26921</td></tr>
            <tr><td>2</td><td>EXHIBIT 99.1</td><td><a href="/Archives/edgar/data/1045810/000104581026000088/q3fy27pr.htm">q3fy27pr.htm</a></td><td>EX-99.1</td><td>45000</td></tr>
            <tr><td>3</td><td>EXHIBIT 99.2</td><td><a href="/Archives/edgar/data/1045810/000104581026000088/q3fy27cfocommentary.htm">q3fy27cfocommentary.htm</a></td><td>EX-99.2</td><td>32000</td></tr>
            <tr><td>4</td><td>EXHIBIT 99.3</td><td><a href="/Archives/edgar/data/1045810/000104581026000088/supplementalfinancialinfor.htm">supplementalfinancialinfor.htm</a></td><td>EX-99.3</td><td>28000</td></tr>
            <tr><td>5</td><td>XBRL SCHEMA</td><td><a href="/Archives/edgar/data/1045810/000104581026000088/nvda-20261117.xsd">nvda-20261117.xsd</a></td><td>EX-101.SCH</td><td>12000</td></tr>
          </table>
        </body></html>
        """
        exhibits = SECFetcher._parse_index_exhibits(index_html, nvda.exhibit_types, "nvda-20261117.htm")
        self.assertEqual(
            exhibits,
            [
                ("EX-99.1", "q3fy27pr.htm", "EXHIBIT 99.1"),
                ("EX-99.2", "q3fy27cfocommentary.htm", "EXHIBIT 99.2"),
                ("EX-99.3", "supplementalfinancialinfor.htm", "EXHIBIT 99.3"),
            ],
        )


if __name__ == "__main__":
    unittest.main()

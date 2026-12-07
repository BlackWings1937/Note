"""Rule-based announcement classifier and noise filter (no LLM)."""

from __future__ import annotations

from .config import CompanyConfig, GovSourceConfig
from .models import FilingItem

# Both Simplified and Traditional Chinese keywords are included because HKEXnews
# returns Traditional Chinese headlines on lang=zh.
_HKEX_P0_KEYWORDS = (
    "業績",
    "业绩",
    "中期報告",
    "中期报告",
    "年度報告",
    "年度报告",
    "年報",
    "年报",
    "中報",
    "中报",
    "季報",
    "季报",
    "季度",
    "盈利警告",
    "盈利預告",
    "盈利预告",
    "盈利喜訊",
    "盈利喜讯",
    "盈喜",
    "盈警",
    "內幕消息",
    "内幕消息",
    "須予披露的交易",
    "须予披露的交易",
    "主要交易",
    "非常重大",
    "關連交易",
    "关连交易",
    "股息",
    "派息",
    "分拆",
    "私有化",
    "供股",
    "配售",
)

_HKEX_P2_KEYWORDS = (
    "翌日披露報表",
    "翌日披露报表",
    "月報表",
    "月报表",
    "海外監管公告",
    "海外监管公告",
)

_HKEX_P1_KEYWORDS = (
    "通函",
    "股東大會",
    "股东大会",
    "投票表決",
    "投票表决",
    "董事",
    "授權代表",
    "授权代表",
    "購股權",
    "购股权",
    "股份獎勵",
    "股份奖励",
    "購回",
    "购回",
)

_SEC_P0_FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A"}

_SEC_8K_HIGH_PRIORITY_ITEMS = {
    "1.01",
    "1.02",
    "2.01",
    "2.02",
    "2.06",
    "4.02",
    "5.01",
    "8.01",
}

_SEC_8K_ITEM_LABELS = {
    "1.01": "重大协议签署",
    "1.02": "重大协议终止",
    "2.01": "重大资产收购/处置",
    "2.02": "经营业绩与财务状况",
    "2.03": "直接财务义务",
    "2.06": "重大减值",
    "3.02": "未注册股权证券发行",
    "4.02": "财务报表重述",
    "5.01": "控制权变更",
    "5.02": "董事或高管变动",
    "5.03": "章程修订",
    "5.07": "股东投票结果",
    "7.01": "FD法规披露",
    "8.01": "其他重要事项",
    "9.01": "财务报表及附件",
}

_SEC_6K_P0_KEYWORDS = ("earnings", "results", "quarter", "quarterly", "annual", "financial", "dividend")


def format_sec_8k_items(items_raw: str) -> str:
    """Convert SEC 8-K item codes (e.g. '2.02,9.01') into readable labels."""
    codes = [c.strip() for c in items_raw.split(",") if c.strip()]
    if not codes:
        return ""
    labels = [f"{code}({_SEC_8K_ITEM_LABELS.get(code, '事项')})" for code in codes]
    return "、".join(labels)


def classify_filing(item: FilingItem, company: CompanyConfig) -> FilingItem:
    """Assign priority (P0/P1/P2) and normalized category based on deterministic rules."""
    if item.market == "HKEX":
        title = item.title
        if any(kw in title for kw in _HKEX_P2_KEYWORDS):
            item.priority = "P2"
            if "翌日披露" in title:
                item.category = "P2-翌日披露报表"
            elif "月報表" in title or "月报表" in title:
                item.category = "P2-证券变动月报表"
            else:
                item.category = "P2-常规披露"
            item.classification_reason = "匹配港股高频常规披露规则"
        elif any(kw in title for kw in _HKEX_P0_KEYWORDS):
            item.priority = "P0"
            if any(k in title for k in ("業績", "业绩", "年報", "年报", "中報", "中报", "季報", "季报", "季度", "報告", "报告")):
                item.category = "P0-业绩/财报"
            elif any(k in title for k in ("盈利", "盈喜", "盈警", "內幕消息", "内幕消息")):
                item.category = "P0-盈利与内幕消息"
            else:
                item.category = "P0-重大事项/分红"
            item.classification_reason = "匹配港股重点财报/重大事项关键词"
        elif any(kw in title for kw in _HKEX_P1_KEYWORDS):
            item.priority = "P1"
            item.category = "P1-公司治理与股本"
            item.classification_reason = "匹配港股治理与股本规则"
        else:
            item.priority = "P1"
            item.category = "P1-其他公告"
            item.classification_reason = "默认港股一般公告"
        return item

    # SEC rules
    form = str(item.extra.get("form") or item.category or "").upper()
    items_raw = str(item.extra.get("items") or "")
    item_codes = {c.strip() for c in items_raw.split(",") if c.strip()}

    if form in _SEC_P0_FORMS:
        item.priority = "P0"
        item.category = f"P0-定期财报({form})"
        item.classification_reason = f"核心定期报告 {form}"
    elif form in {"8-K", "8-K/A"}:
        if item_codes & _SEC_8K_HIGH_PRIORITY_ITEMS:
            item.priority = "P0"
            item.category = f"P0-重大事件({form})"
            item.classification_reason = f"8-K 包含关键条款: {format_sec_8k_items(items_raw)}"
        else:
            item.priority = "P1"
            item.category = f"P1-临时公告({form})"
            item.classification_reason = f"8-K 条款: {format_sec_8k_items(items_raw) or '常规'}"
    elif form in {"6-K", "6-K/A"}:
        title_lower = item.title.lower()
        if any(kw in title_lower for kw in _SEC_6K_P0_KEYWORDS):
            item.priority = "P0"
            item.category = "P0-外资发行人业绩(6-K)"
            item.classification_reason = "6-K 命中业绩/分红关键词"
        else:
            item.priority = "P1"
            item.category = "P1-外资发行人公告(6-K)"
            item.classification_reason = "6-K 常规公告"
    elif form in {"4", "4/A", "3", "5"}:
        item.priority = "P2"
        item.category = f"P2-内部人交易(Form {form})"
        item.classification_reason = "内部人持股变动申报"
    else:
        item.priority = "P1"
        item.category = f"P1-SEC申报({form})"
        item.classification_reason = f"SEC Form {form}"

    if company.collapse_categories and item.category in company.collapse_categories:
        item.priority = "P2"

    return item


_GOV_P0_KEYWORDS = (
    "国民经济运行",
    "GDP",
    "国内生产总值",
    "居民消费价格",
    "CPI",
    "工业生产者",
    "PPI",
    "社会消费品零售",
    "工业企业利润",
    "工业增加值",
    "固定资产投资",
    "财政收支",
    "中央政府收支",
    "收支及融资",
    "债务余额",
    "预算",
    "统计公报",
    "补贴",
    "补助",
    "转移支付",
    "地方政府债",
    "专项债",
    "债务限额",
    "基本医疗保险",
    "医疗保障",
    "社会保险",
    "减税",
    "免征",
    "税收",
    "以旧换新",
    "国债",
)


def classify_gov_filing(item: FilingItem, source: GovSourceConfig) -> FilingItem:
    """Assign priority and normalized category for government portal items."""
    title = item.title
    if any(kw in title for kw in _GOV_P0_KEYWORDS):
        item.priority = "P0"
        if source.source_type == "GOV_STATS":
            item.category = "P0-宏观统计数据"
        elif source.source_type == "GOV_NHSA":
            item.category = "P0-医保社保统计"
        elif any(k in title for k in ("补贴", "补助", "育儿", "以旧换新", "贴息", "专项资金")):
            item.category = "P0-财政补贴/专项资金"
        elif any(k in title for k in ("减税", "免征", "税收", "税")):
            item.category = "P0-税收减免政策"
        elif any(k in title for k in ("地方政府债", "专项债", "债务限额", "国债")):
            item.category = "P0-地方债与国债"
        else:
            item.category = "P0-财政收支与预算"
        item.classification_reason = "匹配政府重点宏观/财政/社保关键词"
    else:
        item.priority = "P1"
        item.category = f"P1-{source.name}"
        item.classification_reason = "政府常规数据/政策"
    return item

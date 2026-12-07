"""Bilingual first-hand breaking-news wire adapters and catalyst classifier.

Provides deterministic, Point-in-Time (`published_at_utc <= now`) adapters for:
- Optional local/enterprise Bloomberg bridge (`QD_BLOOMBERG_BRIDGE_URL`, e.g.
  a licensed local BLPAPI Desktop API or B-PIPE gateway; never redistributes
  Bloomberg Terminal data to public cloud CI).
- Optional Jin10 7x24 flash wire (`QD_JIN10_FLASH_URL`, Asia/Shanghai -> UTC).
- Existing Yahoo Finance search/news payloads and SEC EDGAR NT 10-K/10-Q late
  filing notices.

Classifies entity-isolated instantaneous catalysts into:
- `BEARISH_CRITICAL`: delayed earnings / NT 10-K/Q, criminal charges, executive
  ouster, export ban, guidance cut -> hard `EVENT_BLACKOUT` veto.
- `BEARISH_MODERATE`: poor congressional testimony, regulatory/antitrust inquiry
  -> halts when tape is negative/below VWAP, otherwise attaches caution flag.
- `BULLISH_CATALYST`: CEO reinstatement/return, DOJ/SEC clearance/dropped probe,
  guidance raise, major approval/contract -> emits structured metadata without
  ever overriding stale quotes or `BEARISH_CRITICAL` halts.

No orders, brokerage connections, or trading actions exist here.
"""
from __future__ import annotations

from datetime import datetime, timezone
import html
import json
import math
import os
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .quote_validity import utc_time

CST = ZoneInfo("Asia/Shanghai")
BLOOMBERG_BRIDGE_ENV = "QD_BLOOMBERG_BRIDGE_URL"
JIN10_FLASH_ENV = "QD_JIN10_FLASH_URL"

BEARISH_CRITICAL_HOURS = 48.0
BEARISH_MODERATE_HOURS = 24.0
BULLISH_CATALYST_HOURS = 24.0

BILINGUAL_SYMBOL_ALIASES: dict[str, tuple[str, ...]] = {
    "NVDA": ("nvidia", "jensen huang", "colette kress", "英伟达", "黄仁勋", "辉达"),
    "TSM": ("tsmc", "taiwan semiconductor", "台积电", "魏哲家"),
    "MSFT": ("microsoft", "satya nadella", "微软", "纳德拉"),
    "AMD": ("advanced micro devices", "lisa su", "超威", "苏姿丰"),
    "AVGO": ("broadcom", "hock tan", "博通", "陈福阳"),
    "MU": ("micron", "美光"),
    "INTC": ("intel", "英特尔"),
    "GOOG": ("alphabet", "google", "谷歌", "字母表"),
    "META": ("meta platforms", "mark zuckerberg", "扎克伯格"),
    "AAPL": ("apple", "tim cook", "苹果", "库克"),
    "AMZN": ("amazon", "andy jassy", "亚马逊"),
    "ASML": ("asml", "阿斯麦"),
    "SMCI": ("super micro", "supermicro", "超微电脑"),
    "ORCL": ("oracle", "甲骨文"),
    "MSTR": ("microstrategy", "strategy inc", "michael saylor", "微策略"),
    "DELL": ("dell technologies", "michael dell", "戴尔"),
    "QCOM": ("qualcomm", "高通"),
    "ARM": ("arm holdings", "安谋"),
    "AMAT": ("applied materials", "应用材料"),
    "LRCX": ("lam research", "泛林"),
    "KLAC": ("kla", "kla-tencor", "科磊"),
    "ANET": ("arista", "阿里斯塔"),
    "MRVL": ("marvell", "迈威尔"),
    "HPE": ("hewlett packard enterprise", "慧与"),
    "WDC": ("western digital", "西部数据"),
    "STX": ("seagate", "希捷"),
}

_HTML_TAG_RE = re.compile(r"<[^>]+>")

# --- Bullish catalysts (checked BEFORE generic governance/DOJ bearish patterns) ---
_BULLISH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "GOVERNANCE_REINSTATEMENT",
        re.compile(
            r"(?:复职\s*(?:ceo|首席执行官)?|重任\s*(?:ceo|首席执行官)|回归担任\s*(?:ceo|首席执行官)|留任\s*(?:ceo|首席执行官)"
            r"|\b(?:reinstated|returns?|returning|stays?\s+on)\s+(?:as\s+)?(?:ceo|chief\s+executive)\b"
            r"|\bceo\s+(?:reinstated|reinstatement|returns?\s+to\s+role)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "LEGAL_CLEARED",
        re.compile(
            r"(?:(?:司法部|检方|法院|美司法部|监管|sec|doj).{0,24}(?:无罪|不予起诉|撤销调查|结束调查|终止调查|未发现违法|免于起诉)"
            r"|(?:认定|裁定|认为).{0,16}无罪"
            r"|\b(?:doj|sec|prosecutors?|court|jury)\b[^.;]{0,36}\b(?:clears?|cleared|drops?|dropped|closes?|closed|ends?)\b"
            r"[^.;]{0,36}\b(?:probe|investigation|inquiry|charges?|case|wrongdoing)\b"
            r"|\b(?:no\s+criminal\s+charges|cleared\s+of\s+wrongdoing|not\s+guilty|acquitted)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "GUIDANCE_RAISE_OR_APPROVAL",
        re.compile(
            r"(?:上调.{0,10}(?:业绩)?指引|获批出口|出口许可获批|签下.{0,12}(?:重大|大额)订单"
            r"|\b(?:raises?|hikes?|lifts?)\s+(?:full-year\s+|q[1-4]\s+)?(?:guidance|outlook|forecast)\b"
            r"|\b(?:export\s+license\s+approved|major\s+contract\s+win)\b)",
            re.IGNORECASE,
        ),
    ),
)

# --- Bearish critical catalysts (unconditional hard EVENT_BLACKOUT) ---
_BEARISH_CRITICAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "EARNINGS_DELAYED",
        re.compile(
            r"(?:(?:推迟|延迟|延期).{0,14}(?:发布|披露|公布)?(?:财报|季报|年报|业绩|10-[kq])"
            r"|财报.{0,10}(?:推迟|延迟|延期)"
            r"|\b(?:delays?|delayed|postpones?|postponed|defers?)\s+(?:quarterly\s+|annual\s+)?(?:earnings|results|10-[kq]|filing|report)\b"
            r"|\b(?:form\s+nt\s+10-[kq]|nt\s+10-[kq]|late\s+filing\s+notice)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "LEGAL_INDICTMENT_OR_CHARGES",
        re.compile(
            r"(?:(?:司法部|sec|doj|检方).{0,18}(?:起诉|指控|刑事调查|传票|立案调查)"
            r"|\b(?:indicted|indictment|criminal\s+charges|sec\s+charges|doj\s+sues|accounting\s+fraud)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "GOVERNANCE_OUSTER",
        re.compile(
            r"(?:(?:ceo|cfo|首席执行官|首席财务官|董事长|审计师).{0,14}(?:辞职|离职|卸任|被免职|被解雇|退任)"
            r"|\b(?:ceo|cfo|chief\s+executive|chief\s+financial|auditor)\b[^.;]{0,36}\b(?:resigns?|resigned|steps?\s+down|stepped\s+down|ousted|fired)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "GUIDANCE_CUT_OR_EXPORT_BAN",
        re.compile(
            r"(?:下调.{0,10}(?:业绩)?指引|撤回.{0,8}指引|遭遇.{0,10}出口禁令|被列入.{0,10}实体清单"
            r"|\b(?:cuts?|slashes|withdraws?)\s+(?:full-year\s+|q[1-4]\s+)?(?:guidance|outlook)\b"
            r"|\b(?:export\s+ban|entity\s+list)\b)",
            re.IGNORECASE,
        ),
    ),
)

# --- Bearish moderate catalysts (halt when tape confirms weakness, else caution flag) ---
_BEARISH_MODERATE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "POLITICAL_HEARING_NEGATIVE",
        re.compile(
            r"(?:国会.{0,14}(?:表现不佳|遭质询|严厉质询|受挫|炮轰|传唤|施压)|听证会.{0,14}(?:表现不佳|遭质询|受挫|炮轰)"
            r"|\b(?:poor\s+congressional\s+testimony|grilled\s+by\s+lawmakers|congressional\s+subpoena)\b"
            r"|\b(?:congress|senate|house)\s+hearing\b[^.;]{0,40}\b(?:stumbles?|clashes?|criticism|scrutiny|pressure|backlash)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "REGULATORY_SCRUTINY",
        re.compile(
            r"(?:反垄断调查|反垄断审查|监管问询|监管施压"
            r"|\b(?:antitrust\s+(?:probe|inquiry|investigation)|regulatory\s+scrutiny)\b)",
            re.IGNORECASE,
        ),
    ),
)


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _clean_text(text) -> str:
    if not isinstance(text, str):
        return ""
    stripped = _HTML_TAG_RE.sub(" ", html.unescape(text))
    return re.sub(r"\s+", " ", stripped).strip()


def _parse_timestamp_utc(value, *, default_tz=timezone.utc) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=default_tz).astimezone(timezone.utc)
    if _finite(value):
        ts = float(value)
        if ts > 1e12:  # epoch milliseconds
            ts /= 1000.0
        return datetime.fromtimestamp(ts, timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    parsed = utc_time(raw)
    if parsed is not None:
        return parsed
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=default_tz).astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def _normalize_wire_item(
    *,
    source: str,
    headline: str,
    published_utc: datetime | None,
    now: datetime,
    summary: str = "",
    url: str = "",
    raw_symbols=None,
) -> dict | None:
    clean_headline = _clean_text(headline)
    if not clean_headline or published_utc is None:
        return None
    if published_utc > now:
        # Strict Point-in-Time invariant: never admit future-dated wire events.
        return None
    age_h = (now - published_utc).total_seconds() / 3600.0
    syms = []
    for s in raw_symbols or ():
        if isinstance(s, str) and s.strip():
            token = s.strip().upper().split()[0]  # handles Bloomberg "NVDA US Equity" -> "NVDA"
            syms.append(token)
    return {
        "source": source,
        "headline": clean_headline,
        "summary": _clean_text(summary),
        "published_at_utc": published_utc.isoformat(),
        "age_hours": round(age_h, 4),
        "url": str(url or ""),
        "raw_symbols": syms,
    }


def parse_bloomberg_wire_payload(payload, now: datetime) -> list[dict]:
    """Normalize events from a local/enterprise Bloomberg BLPAPI or B-PIPE JSON bridge."""
    rows = payload if isinstance(payload, list) else (
        payload.get("events") or payload.get("items") or payload.get("news") or []
        if isinstance(payload, dict) else []
    )
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        headline = row.get("headline") or row.get("STORY_HEADLINE") or row.get("title") or ""
        summary = row.get("summary") or row.get("STORY_BODY") or ""
        ts = _parse_timestamp_utc(row.get("published_at_utc") or row.get("TIMESTAMP") or row.get("time"))
        tickers = row.get("tickers") or row.get("SECURITIES") or row.get("symbols") or []
        if isinstance(tickers, str):
            tickers = [tickers]
        item = _normalize_wire_item(
            source="bloomberg_wire",
            headline=headline,
            summary=summary,
            published_utc=ts,
            now=now,
            url=row.get("url") or row.get("SUID") or "",
            raw_symbols=tickers,
        )
        if item is not None:
            out.append(item)
    return out


def parse_jin10_flash_payload(payload, now: datetime) -> list[dict]:
    """Normalize Jin10 (金十数据) 7x24 flash JSON items (CST UTC+8 -> UTC)."""
    rows = payload if isinstance(payload, list) else (
        payload.get("data") or payload.get("items") or []
        if isinstance(payload, dict) else []
    )
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        inner = row.get("data") if isinstance(row.get("data"), dict) else row
        content = inner.get("content") or inner.get("title") or row.get("content") or row.get("title") or ""
        ts = _parse_timestamp_utc(row.get("time") or row.get("published_at_utc"), default_tz=CST)
        item = _normalize_wire_item(
            source="jin10_flash",
            headline=content,
            published_utc=ts,
            now=now,
            url=row.get("url") or inner.get("source_link") or "",
            raw_symbols=row.get("symbols") or [],
        )
        if item is not None:
            out.append(item)
    return out


def parse_yahoo_news_payload(news_payload, now: datetime) -> list[dict]:
    """Normalize `us_watch._news` output into the unified wire item schema."""
    items = (news_payload.get("items") if isinstance(news_payload, dict) else None) or []
    out = []
    for row in items:
        if not isinstance(row, dict):
            continue
        ts = _parse_timestamp_utc(row.get("published_at_utc"))
        if ts is None and _finite(row.get("age_hours")) and row["age_hours"] >= 0:
            ts = datetime.fromtimestamp(now.timestamp() - float(row["age_hours"]) * 3600.0, timezone.utc)
        item = _normalize_wire_item(
            source=str(row.get("publisher") or "yahoo_news"),
            headline=row.get("title") or "",
            published_utc=ts,
            now=now,
            url=row.get("link") or "",
        )
        if item is not None:
            out.append(item)
    return out


def _safe_json_get(url: str, *, allow_localhost: bool = False, timeout: int = 6):
    parsed = urlsplit(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http":
        if not (allow_localhost and host in {"127.0.0.1", "localhost"}):
            raise ValueError("Only HTTPS URLs (or localhost for local Bloomberg bridge) are allowed")
    elif parsed.scheme != "https":
        raise ValueError("Only HTTPS URLs are allowed")
    req = Request(url, method="GET", headers={"Accept": "application/json", "User-Agent": "QuantDetective/1.0"})
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read(4 * 1024 * 1024)
    return json.loads(raw.decode("utf-8"))


def fetch_configured_wires(now: datetime, *, wire_fetcher=None) -> list[dict]:
    """Optionally fetch enabled first-hand wires (Bloomberg bridge / Jin10 flash)."""
    items: list[dict] = []
    bbg_url = (os.getenv(BLOOMBERG_BRIDGE_ENV) or "").strip()
    if bbg_url:
        try:
            payload = wire_fetcher(bbg_url, "bloomberg") if wire_fetcher else _safe_json_get(bbg_url, allow_localhost=True)
            items.extend(parse_bloomberg_wire_payload(payload, now))
        except Exception:
            pass
    jin10_url = (os.getenv(JIN10_FLASH_ENV) or "").strip()
    if jin10_url:
        try:
            payload = wire_fetcher(jin10_url, "jin10") if wire_fetcher else _safe_json_get(jin10_url, allow_localhost=False)
            items.extend(parse_jin10_flash_payload(payload, now))
        except Exception:
            pass
    return items


def mentions_symbol(text: str, symbol: str, raw_symbols=None) -> bool:
    """Entity-isolated matching supporting English tickers/aliases and Chinese company/CEO names."""
    sym = symbol.upper().strip()
    if raw_symbols and any(str(s).upper().strip() == sym for s in raw_symbols):
        return True
    if not text:
        return False
    if re.search(rf"(?<![A-Za-z0-9]){re.escape(sym)}(?![A-Za-z0-9])", text, re.IGNORECASE):
        return True
    for alias in BILINGUAL_SYMBOL_ALIASES.get(sym, ()):
        if any("\u4e00" <= ch <= "\u9fff" for ch in alias):
            if alias in text:
                return True
        elif re.search(rf"\b{re.escape(alias)}\b", text, re.IGNORECASE):
            return True
    return False


def classify_catalysts(symbol: str, wire_items: list[dict], *, now: datetime, intra: dict | None = None) -> dict:
    """Classify entity-isolated breaking-news catalysts with fail-closed conflict resolution."""
    sym = symbol.upper().strip()
    bearish_critical: list[dict] = []
    bearish_moderate: list[dict] = []
    bullish: list[dict] = []
    seen: set[tuple[str, str, str]] = set()

    for raw in wire_items or ():
        if not isinstance(raw, dict):
            continue
        headline = _clean_text(raw.get("headline") or raw.get("title") or "")
        summary = _clean_text(raw.get("summary") or "")
        text = f"{headline} {summary}".strip()
        if not text:
            continue
        age_h = raw.get("age_hours")
        if not _finite(age_h):
            pub = _parse_timestamp_utc(raw.get("published_at_utc"))
            if pub is None or pub > now:
                continue
            age_h = (now - pub).total_seconds() / 3600.0
        if age_h < 0:
            continue
        if not mentions_symbol(text, sym, raw.get("raw_symbols")):
            continue

        matched_bullish = False
        if age_h <= BULLISH_CATALYST_HOURS:
            for category, pattern in _BULLISH_PATTERNS:
                if pattern.search(text):
                    key = ("BULLISH", category, headline[:64].lower())
                    if key not in seen:
                        seen.add(key)
                        bullish.append({
                            "polarity": "BULLISH",
                            "severity": "POSITIVE",
                            "category": category,
                            "source": raw.get("source") or "wire",
                            "headline": headline[:180],
                            "age_hours": round(float(age_h), 2),
                        })
                    matched_bullish = True
                    break

        if age_h <= BEARISH_CRITICAL_HOURS:
            for category, pattern in _BEARISH_CRITICAL_PATTERNS:
                # Avoid false bearish hit when a bullish reinstatement/clearance explicitly fired on the same clause
                if matched_bullish and category in {"GOVERNANCE_OUSTER", "LEGAL_INDICTMENT_OR_CHARGES"}:
                    continue
                if pattern.search(text):
                    key = ("BEARISH_CRITICAL", category, headline[:64].lower())
                    if key not in seen:
                        seen.add(key)
                        bearish_critical.append({
                            "polarity": "BEARISH",
                            "severity": "CRITICAL",
                            "category": category,
                            "source": raw.get("source") or "wire",
                            "headline": headline[:180],
                            "age_hours": round(float(age_h), 2),
                        })
                    break

        if age_h <= BEARISH_MODERATE_HOURS:
            for category, pattern in _BEARISH_MODERATE_PATTERNS:
                if matched_bullish and category == "REGULATORY_SCRUTINY":
                    continue
                if pattern.search(text):
                    key = ("BEARISH_MODERATE", category, headline[:64].lower())
                    if key not in seen:
                        seen.add(key)
                        bearish_moderate.append({
                            "polarity": "BEARISH",
                            "severity": "MODERATE",
                            "category": category,
                            "source": raw.get("source") or "wire",
                            "headline": headline[:180],
                            "age_hours": round(float(age_h), 2),
                        })
                    break

    chg = intra.get("change_pct") if isinstance(intra, dict) else None
    vwap_atr = intra.get("price_vs_vwap_atr") if isinstance(intra, dict) else None
    tape_weak = (_finite(chg) and chg < 0) or (_finite(vwap_atr) and vwap_atr < 0)
    tape_strong = (_finite(chg) and chg > 0) and (not _finite(vwap_atr) or vwap_atr >= 0)

    triggers: list[str] = []
    flags: list[str] = []
    for hit in bearish_critical:
        triggers.append(f"{hit['source']} {hit['category']} ({hit['age_hours']:.1f}h ago)")
    if bearish_moderate:
        if tape_weak:
            for hit in bearish_moderate:
                triggers.append(f"{hit['source']} {hit['category']} with weak tape ({hit['age_hours']:.1f}h ago)")
        else:
            flags.append("CATALYST_BEARISH_WATCH")

    # Fail-closed polarity resolution: BEARISH_CRITICAL always overrides bullish headlines.
    if bearish_critical:
        net_polarity = "BEARISH_CRITICAL"
    elif bearish_moderate and tape_weak:
        net_polarity = "BEARISH_CONFIRMED"
    elif bullish and not bearish_moderate:
        net_polarity = "BULLISH_CONFIRMED" if tape_strong else "BULLISH_UNCONFIRMED"
        flags.append("CATALYST_BULLISH_CONFIRMED" if tape_strong else "CATALYST_BULLISH_UNCONFIRMED")
    elif bearish_moderate and bullish:
        net_polarity = "MIXED_CONFLICT"
        flags.append("CATALYST_MIXED_CONFLICT")
    elif bearish_moderate:
        net_polarity = "BEARISH_WATCH"
    else:
        net_polarity = "NEUTRAL"

    all_hits = bearish_critical + bearish_moderate + bullish
    return {
        "polarity": net_polarity,
        "halted": bool(triggers),
        "triggers": list(dict.fromkeys(triggers)),
        "flags": list(dict.fromkeys(flags)),
        "categories": list(dict.fromkeys(h["category"] for h in all_hits)),
        "events": all_hits[:5],
    }

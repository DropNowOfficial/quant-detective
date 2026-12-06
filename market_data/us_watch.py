"""Headless U.S. equity watcher.

This module intentionally separates *market leadership detection* from *entry
eligibility*. A stock can be a leader and still be too extended to buy. The
watcher is designed to run without the browser UI, including from GitHub
Actions or a self-hosted runner.

Public Yahoo chart/search data and optional read-only SEC EDGAR submissions /
scheduled earnings dates are used only as observation inputs. No orders,
account access, or trading actions exist here.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from statistics import fmean, median
import json
import math
import os
from pathlib import Path
import re
import time
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from . import catalyst_engine
from .transport import fetch
from .quote_validity import (confirmation_evidence, quote_evidence, session_name, utc_time,
                             refresh_intraday, refresh_market_context, previous_session_date)

ET = ZoneInfo("America/New_York")
DEFAULT_SYMBOLS = (
    "NVDA","TSM","MSFT","AMD","AVGO","MU","INTC","SNDK","MRVL","GLW",
    "GOOG","META","ARM","ASML","AMAT","LRCX","KLAC","ANET","VRT","ORCL",
    "CRCL","MSTR","AMZN","DELL","AAPL","SMCI","CRDO","ALAB","COHR","LITE",
    "AAOI","QCOM","MPWR","MCHP","NXPI","ETN","VST","CEG","HPE","WDC","STX",
)
OUTPUT_ENV = "QD_WATCH_OUTPUT"
SEC_USER_AGENT_ENV = "QD_SEC_USER_AGENT"
EARNINGS_CALENDAR_ENV = "QD_EARNINGS_CALENDAR_PATH"
SIGNAL_LEDGER_ENV = "QD_SIGNAL_LEDGER_PATH"

NQ_HARD_GATE_PCT = -1.5
COHORT_MIN_SAMPLES = 8
COHORT_BEARISH_RATIO_GATE = 0.65
COHORT_MEDIAN_PCT_GATE = -1.2
MAX_RED_ARMED_DAY_PCT = -2.0
MIN_ARMED_VWAP_ATR = -0.10
MIN_ARMED_RVOL = 0.6
ACCOUNT_RISK_BUDGET_PCT = 0.5
MAX_SINGLE_NAME_WEIGHT_PCT = 10.0
MIN_OVERHEAD_REWARD_RISK = 1.2

SEC_CIKS = {
    "NVDA": "0001045810", "TSM": "0001046179", "MSFT": "0000789019", "AMD": "0000002488",
    "AVGO": "0001730168", "MU": "0000723125", "INTC": "0000050863", "SNDK": "0001997749",
    "MRVL": "0001835632", "GLW": "0000024741", "GOOG": "0001652044", "META": "0001326801",
    "ARM": "0001973239", "ASML": "0000937966", "AMAT": "0000006951", "LRCX": "0000707549",
    "KLAC": "0000319201", "ANET": "0001596532", "VRT": "0001674101", "ORCL": "0001341439",
    "MSTR": "0001050446", "AMZN": "0001018724", "DELL": "0001571996", "AAPL": "0000320193",
    "SMCI": "0001375365", "CRDO": "0001807794", "ALAB": "0001736297", "COHR": "0000820318",
    "LITE": "0001633978", "AAOI": "0001158114", "QCOM": "0000804328", "MPWR": "0001280452",
    "MCHP": "0000827054", "NXPI": "0001413447", "ETN": "0001551182", "VST": "0001692819",
    "CEG": "0001868275", "HPE": "0001645590", "WDC": "0000106040", "STX": "0001137789",
}
SYMBOL_ALIASES = {
    "NVDA": ("nvidia", "jensen huang", "colette kress"),
    "TSM": ("tsmc", "taiwan semiconductor"),
    "MSFT": ("microsoft",),
    "AMD": ("advanced micro devices",),
    "AVGO": ("broadcom",),
    "MU": ("micron",),
    "INTC": ("intel",),
    "SNDK": ("sandisk",),
    "MRVL": ("marvell",),
    "GLW": ("corning",),
    "GOOG": ("alphabet", "google"),
    "META": ("meta platforms", "mark zuckerberg"),
    "ARM": ("arm holdings",),
    "ASML": ("asml",),
    "AMAT": ("applied materials",),
    "LRCX": ("lam research",),
    "KLAC": ("kla", "kla-tencor"),
    "ANET": ("arista",),
    "VRT": ("vertiv",),
    "ORCL": ("oracle",),
    "CRCL": ("circle internet",),
    "MSTR": ("microstrategy", "strategy inc", "michael saylor"),
    "AMZN": ("amazon",),
    "DELL": ("dell technologies", "michael dell"),
    "AAPL": ("apple",),
    "SMCI": ("super micro", "supermicro"),
    "CRDO": ("credo",),
    "ALAB": ("astera",),
    "COHR": ("coherent corp", "coherent inc"),
    "LITE": ("lumentum",),
    "AAOI": ("applied optoelectronics",),
    "QCOM": ("qualcomm",),
    "MPWR": ("monolithic power",),
    "MCHP": ("microchip",),
    "NXPI": ("nxp",),
    "ETN": ("eaton",),
    "VST": ("vistra",),
    "CEG": ("constellation energy",),
    "HPE": ("hewlett packard enterprise",),
    "WDC": ("western digital",),
    "STX": ("seagate",),
}

# Hard 8-K items warranting unconditional 72h blackout:
# 1.02 Material agreement termination, 1.03 Bankruptcy, 2.06 Material impairment,
# 3.01 Delisting, 4.01 Auditor change/resignation, 4.02 Non-reliance/restatement.
SEC_8K_HARD_BLACKSWAN_ITEMS = frozenset({"1.02", "1.03", "2.06", "3.01", "4.01", "4.02"})
SEC_8K_GOVERNANCE_ITEM = "5.02"
SEC_8K_EARNINGS_ITEMS = frozenset({"2.02"})
SEC_BLACKSWAN_HOURS = 72.0
SEC_EARNINGS_HOURS = 24.0
NEWS_BLACKSWAN_HOURS = 48.0
NEWS_EARNINGS_HOURS = 18.0

_GOVERNANCE_SHOCK_RE = re.compile(
    r"\b(?:"
    r"(?:ceo|cfo|cao|chief\s+executive|chief\s+financial|chief\s+accounting|president|chairman|auditor)\b"
    r"[^.;]{0,48}\b(?:resign\w*|steps?\s+down|stepped\s+down|oust\w*|fired|terminat\w*|depart\w*|exit\w*)"
    r"|(?:resign\w*|steps?\s+down|stepped\s+down|depart\w*|exit\w*|oust\w*|forced\s+out|terminat\w*)\b"
    r"[^.;]{0,48}\b(?:ceo|cfo|cao|chief\s+executive|chief\s+financial|chief\s+accounting|president|chairman|auditor)"
    r"|interim\s+(?:ceo|cfo)|ceo\s+transition"
    r"|sec\s+(?:probe|investigation|charges|subpoena)|doj\s+(?:probe|investigation|subpoena|charges)"
    r"|accounting\s+restatement|non-reliance|delist\w*\s+notice|chapter\s+11"
    r"|export\s+(?:control\w*|ban\w*|curb\w*|restrict\w*)|(?:cuts?|slashes|withdraws?)\s+(?:full-year\s+|q[1-4]\s+)?(?:guidance|outlook)"
    r")\b",
    re.IGNORECASE,
)
_IMMINENT_EARNINGS_RE = re.compile(
    r"\b(?:"
    r"(?:reports?|reporting|to\s+report|ahead\s+of|awaits?|braces?\s+for)\b[^.;]{0,44}\b"
    r"(?:q[1-4]\s+)?earnings\b[^.;]{0,36}\b"
    r"(?:today|tonight|after\s+the\s+bell|before\s+the\s+bell|after\s+hours|"
    r"this\s+afternoon|this\s+morning|post-market|pre-market)"
    r"|(?:today|tonight|this\s+afternoon|this\s+morning)\b[^.;]{0,28}\b(?:q[1-4]\s+)?earnings"
    r"|(?:q[1-4]\s+)?earnings\s+(?:after\s+the\s+bell|before\s+the\s+bell|tonight|today|"
    r"this\s+afternoon|this\s+morning|due\s+today)"
    r")\b",
    re.IGNORECASE,
)

_DAILY_CACHE = {}
_NEWS_CACHE = {}
_SEC_CACHE = {}
_VOLUME_PROFILE_CACHE = {}


def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _pct(a, b):
    return (a / b - 1.0) * 100.0 if _finite(a) and _finite(b) and b != 0 else None


def _usable_proxy_change(proxy):
    if not isinstance(proxy, dict) or not proxy.get("ok"):
        return None
    qv = proxy.get("quote_validity")
    if isinstance(qv, dict) and qv.get("eligible") is False:
        return None
    value = proxy.get("change_pct")
    return value if _finite(value) else None


def _yahoo_url(symbol, *, range_value, interval, include_prepost):
    path = "/v8/finance/chart/" + quote(symbol.replace(".", "-"), safe="")
    query = urlencode({
        "range": range_value,
        "interval": interval,
        "includePrePost": "true" if include_prepost else "false",
        "events": "div,splits",
    })
    return "https://query1.finance.yahoo.com" + path + "?" + query


def _news_url(symbol):
    return "https://query1.finance.yahoo.com/v1/finance/search?" + urlencode({
        "q": symbol,
        "quotesCount": 0,
        "newsCount": 6,
        "enableFuzzyQuery": "false",
    })


def _sec_submissions_url(cik):
    digits = str(cik).strip().zfill(10)
    if not re.fullmatch(r"[0-9]{10}", digits):
        raise ValueError("Invalid SEC CIK")
    return f"https://data.sec.gov/submissions/CIK{digits}.json"


def _default_sec_fetcher(url):
    """Read-only SEC EDGAR submissions fetch when QD_SEC_USER_AGENT is configured."""
    user_agent = (os.getenv(SEC_USER_AGENT_ENV) or "").strip()
    if not user_agent:
        return None
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname != "data.sec.gov"
            or parsed.port not in {None, 443}
            or not re.fullmatch(r"/submissions/CIK[0-9]{10}\.json", parsed.path)
            or parsed.query or parsed.fragment or parsed.username or parsed.password):
        raise ValueError("Only read-only SEC EDGAR submissions JSON endpoints are allowed")
    request = Request(url, method="GET", headers={
        "User-Agent": user_agent[:160],
        "Accept": "application/json",
    })
    requested_at = datetime.now(timezone.utc).isoformat()
    with urlopen(request, timeout=8) as response:
        raw = response.read(8 * 1024 * 1024)
        status = getattr(response, "status", 200)
    if status != 200:
        raise ValueError(f"SEC EDGAR HTTP {status}")
    return {
        "data": json.loads(raw.decode("utf-8")),
        "receipt": {
            "requested_at_utc": requested_at,
            "received_at_utc": datetime.now(timezone.utc).isoformat(),
        },
    }


def _parse_sec_acceptance(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    parsed = utc_time(text)
    if parsed is not None:
        return parsed
    if re.fullmatch(r"[0-9]{14}", text):
        try:
            # SEC submissions compact acceptanceDateTime is Eastern local time.
            naive = datetime.strptime(text, "%Y%m%d%H%M%S")
            return naive.replace(tzinfo=ET).astimezone(timezone.utc)
        except ValueError:
            return None
    return None


def _sec_8k_events(symbol, now, *, sec_fetcher=None):
    cik = SEC_CIKS.get(symbol.upper())
    if not cik:
        return {"ok": False, "skipped": True, "triggers": [], "routine_502": []}
    active_fetcher = sec_fetcher or (_default_sec_fetcher if os.getenv(SEC_USER_AGENT_ENV) else None)
    if active_fetcher is None:
        return {"ok": False, "skipped": True, "triggers": [], "routine_502": []}
    cache_key = (symbol.upper(), active_fetcher)
    cached = _SEC_CACHE.get(cache_key)
    if cached and 0 <= (now.timestamp() - cached[0]) < 900:
        return cached[1]
    try:
        wrapped = active_fetcher(_sec_submissions_url(cik))
        if wrapped is None:
            return {"ok": False, "skipped": True, "triggers": [], "routine_502": []}
        data = wrapped.get("data") if isinstance(wrapped, dict) else {}
        recent = ((data.get("filings") or {}).get("recent") or {}) if isinstance(data, dict) else {}
        forms = recent.get("form") if isinstance(recent.get("form"), list) else []
        accepted = recent.get("acceptanceDateTime") if isinstance(recent.get("acceptanceDateTime"), list) else []
        items_col = recent.get("items") if isinstance(recent.get("items"), list) else []
        descs_col = recent.get("primaryDocDescription") if isinstance(recent.get("primaryDocDescription"), list) else []
        triggers = []
        routine_502 = []
        limit = min(len(forms), len(accepted), 25)
        for idx in range(limit):
            form = str(forms[idx] or "").upper().strip()
            if form not in {"8-K", "8-K/A", "NT 10-K", "NT 10-Q", "NT 10-K/A", "NT 10-Q/A"}:
                continue
            accepted_utc = _parse_sec_acceptance(accepted[idx])
            if accepted_utc is None or accepted_utc > now:
                # Never admit future-dated or ambiguous timestamps (Time Machine rule).
                continue
            age_h = (now - accepted_utc).total_seconds() / 3600.0
            if form.startswith("NT 10-") and 0.0 <= age_h <= SEC_BLACKSWAN_HOURS:
                triggers.append(f"SEC {form} delayed filing ({age_h:.1f}h ago)")
                continue
            raw_items = items_col[idx] if idx < len(items_col) else []
            if isinstance(raw_items, str):
                item_codes = {tok.strip() for tok in re.findall(r"[0-9]+\.[0-9]+", raw_items)}
            elif isinstance(raw_items, list):
                item_codes = {str(tok).strip() for tok in raw_items if str(tok).strip()}
            else:
                item_codes = set()
            desc = str(descs_col[idx] or "") if idx < len(descs_col) else ""

            hard_hits = sorted(item_codes & SEC_8K_HARD_BLACKSWAN_ITEMS)
            if hard_hits and 0.0 <= age_h <= SEC_BLACKSWAN_HOURS:
                triggers.append(f"SEC {form} Item {','.join(hard_hits)} ({age_h:.1f}h ago)")

            if SEC_8K_GOVERNANCE_ITEM in item_codes and 0.0 <= age_h <= SEC_BLACKSWAN_HOURS:
                if desc and _GOVERNANCE_SHOCK_RE.search(desc):
                    triggers.append(f"SEC {form} Item 5.02 executive shock ({age_h:.1f}h ago)")
                else:
                    routine_502.append({"form": form, "age_hours": round(age_h, 2)})

            earn_hits = sorted(item_codes & SEC_8K_EARNINGS_ITEMS)
            if earn_hits and 0.0 <= age_h <= SEC_EARNINGS_HOURS:
                triggers.append(f"SEC {form} Item {','.join(earn_hits)} earnings window ({age_h:.1f}h ago)")
        result = {"ok": True, "triggers": triggers, "routine_502": routine_502}
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}", "triggers": [], "routine_502": []}
    _SEC_CACHE[cache_key] = (now.timestamp(), result)
    return result


def _load_earnings_calendar(calendar=None):
    if isinstance(calendar, dict):
        return calendar
    path = (os.getenv(EARNINGS_CALENDAR_ENV) or "").strip()
    if not path:
        return {}
    try:
        loaded = json.loads(Path(path).read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _headline_mentions_symbol(title, symbol):
    if not isinstance(title, str) or not title:
        return False
    upper_symbol = symbol.upper()
    if re.search(rf"\b{re.escape(upper_symbol)}\b", title):
        return True
    if upper_symbol == "META" and re.search(r"\bMeta\b", title):
        return True
    for alias in SYMBOL_ALIASES.get(upper_symbol, ()):
        if re.search(rf"\b{re.escape(alias)}\b", title, re.IGNORECASE):
            return True
    return False


def _downside_volatility_shock(daily, intra):
    """Detect high-RVOL institutional liquidation footprints (tariffs/bans/cuts) without headlines."""
    atr5 = daily.get("atr5")
    prior = daily.get("prior_close")
    cur = intra.get("current_price")
    rth_high = intra.get("rth_high")
    rth_open = intra.get("rth_open")
    rth_vwap = intra.get("rth_vwap_approx")
    rvol = intra.get("same_time_rvol")
    if not (_finite(atr5) and atr5 > 0 and _finite(cur) and _finite(rvol)):
        return None
    if _finite(rth_high) and rvol >= 1.4 and (cur - rth_high) / atr5 <= -1.00:
        return f"intraday waterfall distribution ({(cur - rth_high) / atr5:.2f} ATR from high on RVOL {rvol:.2f})"
    if _finite(prior) and rvol >= 1.5 and (cur - prior) / atr5 <= -0.80:
        return f"abnormal downside shock ({(cur - prior) / atr5:.2f} ATR on RVOL {rvol:.2f})"
    if (_finite(rth_open) and _finite(prior) and _finite(rth_vwap)
            and rvol >= 1.4 and (rth_open - prior) / atr5 <= -0.60 and cur < rth_vwap):
        return f"gap-down below VWAP ({(rth_open - prior) / atr5:.2f} ATR open gap on RVOL {rvol:.2f})"
    return None


def _event_risk(symbol, *, now, daily=None, intra=None, news_payload=None, sec_payload=None, earnings_calendar=None, wire_items=None):
    """Evaluate point-in-time black-swan governance, earnings, and abnormal downside shock gates."""
    triggers = []
    flags = []
    if isinstance(sec_payload, dict):
        triggers.extend(t for t in (sec_payload.get("triggers") or []) if isinstance(t, str) and t)

    entries = (earnings_calendar or {}).get(symbol.upper()) or []
    if isinstance(entries, (str, int, float)):
        entries = [entries]
    today_et = now.astimezone(ET).date()
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, str):
            continue
        stamp = utc_time(entry)
        if stamp is not None:
            delta_h = abs((now - stamp).total_seconds()) / 3600.0
            if delta_h <= 24.0:
                triggers.append(f"scheduled earnings blackout ({entry})")
                break
        elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", entry.strip()):
            try:
                target_day = datetime.fromisoformat(entry.strip()).date()
                if abs((today_et - target_day).days) <= 1:
                    triggers.append(f"scheduled earnings blackout ({entry.strip()})")
                    break
            except ValueError:
                continue

    news_shock_hit = False
    items = (news_payload.get("items") if isinstance(news_payload, dict) else None) or []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "")
        age_h = item.get("age_hours")
        if not _finite(age_h) or age_h < 0 or not _headline_mentions_symbol(title, symbol):
            continue
        if age_h <= NEWS_BLACKSWAN_HOURS and _GOVERNANCE_SHOCK_RE.search(title):
            triggers.append(f"news governance/policy shock ({age_h:.1f}h ago)")
            news_shock_hit = True
            break
        if age_h <= NEWS_EARNINGS_HOURS and _IMMINENT_EARNINGS_RE.search(title):
            triggers.append(f"imminent earnings window ({age_h:.1f}h ago)")
            break

    # De-noise SEC Item 5.02: routine board/compensation filings only escalate to
    # EVENT_BLACKOUT when corroborated by C-suite shock news or adverse market stress.
    routine_502 = (sec_payload.get("routine_502") if isinstance(sec_payload, dict) else None) or []
    if routine_502:
        age_h = routine_502[0].get("age_hours", 0.0)
        form = routine_502[0].get("form", "8-K")
        chg = intra.get("change_pct") if isinstance(intra, dict) else None
        rvol = intra.get("same_time_rvol") if isinstance(intra, dict) else None
        vwap_atr = intra.get("price_vs_vwap_atr") if isinstance(intra, dict) else None
        adverse_tape = (
            (_finite(chg) and chg <= -1.0)
            or (_finite(vwap_atr) and vwap_atr <= -0.20)
            or (_finite(rvol) and rvol >= 1.6 and _finite(chg) and chg < 0)
        )
        if news_shock_hit or adverse_tape:
            triggers.append(f"SEC {form} Item 5.02 with adverse reaction ({age_h:.1f}h ago)")
        else:
            flags.append("8K_502_ROUTINE_CHECK")

    if isinstance(daily, dict) and isinstance(intra, dict):
        shock = _downside_volatility_shock(daily, intra)
        if shock:
            triggers.append(shock)

    combined_wire = list(wire_items or ()) + catalyst_engine.parse_yahoo_news_payload(news_payload, now)
    catalyst = catalyst_engine.classify_catalysts(symbol, combined_wire, now=now, intra=intra)
    if catalyst["halted"]:
        triggers.extend(catalyst["triggers"])
    if catalyst["flags"]:
        flags.extend(catalyst["flags"])

    deduped = list(dict.fromkeys(triggers))
    deduped_flags = list(dict.fromkeys(flags))
    return {"halted": bool(deduped), "triggers": deduped, "flags": deduped_flags, "catalyst": catalyst}


def _cohort_breadth(rows):
    """Cross-sectional breadth across scanned watchlist symbols (zero extra network calls)."""
    ok_rows = [
        r for r in rows
        if r.get("status") == "OK"
        and isinstance(r.get("intraday"), dict)
        and _finite(r["intraday"].get("change_pct"))
    ]
    changes = [r["intraday"]["change_pct"] for r in ok_rows]
    vwap_rows = [
        r for r in ok_rows
        if _finite(r["intraday"].get("current_price")) and _finite(r["intraday"].get("rth_vwap_approx"))
    ]
    bearish_count = sum(
        1 for r in vwap_rows
        if r["intraday"]["current_price"] < r["intraday"]["rth_vwap_approx"]
        and r["intraday"]["change_pct"] < 0
    )
    bearish_ratio = (bearish_count / len(vwap_rows)) if vwap_rows else None
    med_pct = median(changes) if changes else None
    gated = False
    reasons = []
    if len(vwap_rows) >= COHORT_MIN_SAMPLES and _finite(bearish_ratio) and bearish_ratio >= COHORT_BEARISH_RATIO_GATE:
        gated = True
        reasons.append(f"cohort bearish ratio {bearish_ratio:.0%} >= {COHORT_BEARISH_RATIO_GATE:.0%}")
    if len(changes) >= COHORT_MIN_SAMPLES and _finite(med_pct) and med_pct <= COHORT_MEDIAN_PCT_GATE:
        gated = True
        reasons.append(f"cohort median {med_pct:.2f}% <= {COHORT_MEDIAN_PCT_GATE:.2f}%")
    return {
        "sample_size": len(changes),
        "rth_vwap_sample_size": len(vwap_rows),
        "cohort_bearish_ratio": round(bearish_ratio, 4) if _finite(bearish_ratio) else None,
        "cohort_median_pct": round(med_pct, 4) if _finite(med_pct) else None,
        "gated": gated,
        "reasons": reasons,
    }


def _chart(fetcher, symbol, *, range_value, interval, include_prepost, require_us_equity=True):
    wrapped = fetcher(_yahoo_url(symbol, range_value=range_value, interval=interval,
                                 include_prepost=include_prepost), kind="json")
    data, receipt = wrapped["data"], wrapped["receipt"]
    chart = data.get("chart", {}) if isinstance(data, dict) else {}
    if chart.get("error"):
        raise ValueError("Yahoo chart application error: " + str(chart["error"]))
    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise ValueError("Yahoo chart result missing")
    item = results[0]
    meta = item.get("meta", {})
    expected = symbol.replace(".", "-").upper()
    if str(meta.get("symbol", "")).upper() != expected:
        raise ValueError("Yahoo returned a different symbol")
    if require_us_equity:
        if meta.get("instrumentType") not in {"EQUITY", "ETF"}:
            raise ValueError("Yahoo asset is not an equity/ETF")
        if meta.get("exchangeTimezoneName") != "America/New_York" or meta.get("currency") != "USD":
            raise ValueError("Yahoo market identity does not match U.S. USD equity")
    times = item.get("timestamp") or []
    quote_rows = ((item.get("indicators") or {}).get("quote") or [])
    if not quote_rows or not isinstance(quote_rows[0], dict):
        raise ValueError("Yahoo OHLCV missing")
    q = quote_rows[0]
    fields = [q.get(k) for k in ("open", "high", "low", "close", "volume")]
    if any(not isinstance(v, list) or len(v) != len(times) for v in fields):
        raise ValueError("Yahoo OHLCV length mismatch")
    rows = []
    for i, t in enumerate(times):
        values = [v[i] for v in fields]
        try:
            o, h, l, c, volume = [float(x) for x in values]
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(x) for x in (o, h, l, c, volume)) or volume < 0:
            continue
        if not l <= min(o, c) <= max(o, c) <= h:
            continue
        rows.append({"t": int(t), "open": o, "high": h, "low": l, "close": c, "volume": volume})
    if not rows:
        raise ValueError("Yahoo returned no valid bars")
    return rows, meta, receipt


def _chart_tail_evidence(wrapped):
    """Bounded numeric-only diagnostics, never a raw response or receipt dump."""
    if not isinstance(wrapped, dict):
        return None
    data, receipt = wrapped.get("data"), wrapped.get("receipt")
    chart = data.get("chart") if isinstance(data, dict) else None
    results = chart.get("result") if isinstance(chart, dict) else None
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return None
    item = results[0]
    meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
    granularity = meta.get("dataGranularity")
    if not isinstance(granularity, str) or granularity not in {
            "1m", "2m", "5m", "15m", "30m", "60m", "90m", "1h", "1d", "5d", "1wk", "1mo", "3mo"}:
        granularity = None
    received = receipt.get("received_at_utc") if isinstance(receipt, dict) else None
    received = utc_time(received) if isinstance(received, str) and len(received) <= 64 else None
    times = item.get("timestamp")
    times = times if isinstance(times, list) else []
    indicators = item.get("indicators")
    quotes = indicators.get("quote") if isinstance(indicators, dict) else None
    q = quotes[0] if isinstance(quotes, list) and quotes and isinstance(quotes[0], dict) else {}
    names = ("open", "high", "low", "close", "volume")
    fields = [q.get(k) for k in names]
    shape_ok = all(isinstance(v, list) and len(v) == len(times) for v in fields)

    def number(value):
        # Do not copy arbitrary strings, nested values, huge integers or nonfinite JSON.
        if not isinstance(value, (int, float, str)) or isinstance(value, bool):
            return None
        if isinstance(value, str) and len(value) > 64:
            return None
        try:
            result = float(value)
            return result if math.isfinite(result) and abs(result) <= 1e100 else None
        except (TypeError, ValueError, OverflowError):
            return None

    tail = []
    for i in range(max(0, len(times) - 5), len(times)):
        raw = [v[i] if isinstance(v, list) and i < len(v) else None for v in fields]
        reason = None
        if not shape_ok:
            reason = "OHLCV_LENGTH_MISMATCH"
        else:
            try:
                o, h, l, c, volume = [float(x) for x in raw]
                if not all(math.isfinite(x) for x in (o, h, l, c, volume)) or volume < 0:
                    reason = "NONFINITE_OR_NEGATIVE_VOLUME"
                elif not l <= min(o, c) <= max(o, c) <= h:
                    reason = "INVALID_OHLC_ORDER"
            except (TypeError, ValueError, OverflowError):
                reason = "NONNUMERIC_OHLCV"
        if reason is None:
            try:
                int(times[i])
            except (TypeError, ValueError, OverflowError):
                reason = "INVALID_TIMESTAMP"
        tail.append({"timestamp": number(times[i]), **dict(zip(names, map(number, raw))),
                     "discard_reason": reason})
    return {"schema": 1, "data_granularity": granularity,
            "http_received_at_utc": received.isoformat() if received else None, "tail": tail}


def _scan_symbol_with_evidence(symbol, fetcher, now, qqq_change=None, clock=None, nq_change=None):
    """Keep only the latest bounded chart tail until final scan eligibility is known."""
    evidence = None

    def capture(*args, **kwargs):
        nonlocal evidence
        evidence = None  # A failed later request must not borrow an older chart tail.
        wrapped = fetcher(*args, **kwargs)
        evidence = _chart_tail_evidence(wrapped)
        return wrapped

    try:
        row = _scan_symbol(symbol, capture, now, qqq_change, clock, nq_change=nq_change)
    except Exception as exc:
        row = {"symbol": symbol, "status": "ERROR", "error": f"{type(exc).__name__}: {str(exc)[:240]}"}
    if evidence is not None:
        row["_quote_tail"] = evidence
    return row


def _market_proxy(fetcher, symbol, now, clock=None):
    try:
        rows, meta, receipt = _chart(fetcher, symbol, range_value="5d", interval="5m",
                                     include_prepost=True, require_us_equity=False)
        last = max(rows, key=lambda row: row["t"])
        now = clock() if clock else now
        prior = next((float(meta[k]) for k in ("regularMarketPreviousClose", "chartPreviousClose", "previousClose")
                      if _finite(meta.get(k))), None)
        return {
            "ok": True,
            "quote_validity": quote_evidence(last["t"], receipt.get("received_at_utc"), now, equity=(symbol == "QQQ")),
            "symbol": symbol,
            "instrument_type": meta.get("instrumentType"),
            "price": last["close"],
            "change_pct": _pct(last["close"], prior),
            "prior_reference": prior,
            "last_bar_utc": datetime.fromtimestamp(last["t"], timezone.utc).isoformat(),
            "known_at": receipt.get("received_at_utc"),
            "role": "OVERNIGHT_REGIME_PROXY",
        }
    except Exception as exc:
        return {"ok": False, "symbol": symbol, "role": "OVERNIGHT_REGIME_PROXY",
                "error": f"{type(exc).__name__}: {str(exc)[:200]}"}


def _market_context(fetcher, now, clock=None):
    symbols = ("NQ=F", "ES=F", "QQQ")
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="qd-regime") as pool:
        futures = {pool.submit(_market_proxy, fetcher, symbol, now, clock): symbol for symbol in symbols}
        return {symbol: future.result() for future, symbol in ((f, futures[f]) for f in as_completed(futures))}


def _news(fetcher, symbol, now):
    cached = _NEWS_CACHE.get(symbol)
    if cached and 0 <= (now.timestamp() - cached[0]) < 900:
        return cached[1]
    try:
        wrapped = fetcher(_news_url(symbol), kind="json")
        data, receipt = wrapped["data"], wrapped["receipt"]
        items = data.get("news", []) if isinstance(data, dict) else []
        out = []
        for item in items[:6]:
            if not isinstance(item, dict) or not item.get("title"):
                continue
            stamp = item.get("providerPublishTime")
            age_h = (now.timestamp() - float(stamp)) / 3600 if _finite(stamp) else None
            out.append({
                "title": str(item["title"])[:240],
                "publisher": item.get("publisher"),
                "published_at_utc": datetime.fromtimestamp(float(stamp), timezone.utc).isoformat() if _finite(stamp) else None,
                "age_hours": round(age_h, 2) if _finite(age_h) else None,
                "link": item.get("link"),
            })
        result = {"ok": True, "known_at": receipt.get("received_at_utc"), "items": out,
                  "fresh_36h_count": sum(_finite(x["age_hours"]) and 0 <= x["age_hours"] <= 36 for x in out)}
        _NEWS_CACHE[symbol] = (now.timestamp(), result)
        return result
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "items": [], "fresh_36h_count": 0}
        _NEWS_CACHE[symbol] = (now.timestamp(), result)
        return result


def _completed_daily(rows, now):
    today = now.astimezone(ET).date()
    completed = []
    for r in rows:
        d = datetime.fromtimestamp(r["t"], ET).date()
        if d < today:
            completed.append(r)
    return completed


def _daily_metrics(rows, now):
    rows = _completed_daily(rows, now)
    if len(rows) < 22:
        raise ValueError(f"need >=22 completed daily bars, got {len(rows)}")
    closes = [r["close"] for r in rows]
    ma5s = [fmean(closes[-5-i:len(closes)-i]) for i in (0, 1, 2)]
    ma10 = fmean(closes[-10:])
    prev_ma10 = fmean(closes[-11:-1])
    ma20 = fmean(closes[-20:])
    prev_ma20 = fmean(closes[-21:-1])
    trs = []
    for p, r in zip(rows[-6:-1], rows[-5:]):
        trs.append(max(r["high"]-r["low"], abs(r["high"]-p["close"]), abs(r["low"]-p["close"])))
    atr5 = fmean(trs)
    if atr5 <= 0:
        raise ValueError("ATR5 <= 0")
    return {
        "previous_session_date": datetime.fromtimestamp(rows[-1]["t"], ET).date().isoformat(),
        "prior_close": rows[-1]["close"],
        "high_20d": max(r["high"] for r in rows[-20:]),
        "ma5": ma5s[0],
        "ma5_slope_1d": ma5s[0] - ma5s[1],
        "ma5_3point_slope": (ma5s[0] - ma5s[2]) / 2.0,
        "ma10": ma10,
        "ma10_direction": "UP" if ma10 > prev_ma10 else "DOWN" if ma10 < prev_ma10 else "FLAT",
        "ma20": ma20,
        "ma20_direction": "UP" if ma20 > prev_ma20 else "DOWN" if ma20 < prev_ma20 else "FLAT",
        "atr5": atr5,
        "atr_pct": atr5 / rows[-1]["close"] * 100,
    }


def _session_name(stamp):
    return session_name(stamp)


def _today_intraday(rows, now, received_at=None):
    today = now.astimezone(ET).date()
    receipt = utc_time(received_at)
    out = []
    for r in sorted(rows, key=lambda r: r["t"]):
        d = datetime.fromtimestamp(r["t"], ET)
        if d.date() != today:
            continue
        x = dict(r)
        x["session"] = _session_name(r["t"])
        x["completed"] = bool(receipt and receipt.timestamp() >= r["t"] + 300)
        out.append(x)
    return out


def _vwap_path(rows):
    total_v = 0.0
    total_pv = 0.0
    out = []
    for r in rows:
        if not r.get("completed") or r["volume"] <= 0:
            continue
        typical = (r["high"] + r["low"] + r["close"]) / 3.0
        total_v += r["volume"]
        total_pv += typical * r["volume"]
        out.append((r, total_pv / total_v))
    return out


def _same_time_rvol(current_rows, history_rows, now):
    completed = [r for r in current_rows if r.get("session") == "RTH" and r.get("completed")]
    if not completed:
        return None, 0
    target_local = datetime.fromtimestamp(completed[-1]["t"], ET)
    target_minute = target_local.hour * 60 + target_local.minute
    current_cumulative = sum(r["volume"] for r in completed)
    today = now.astimezone(ET).date()
    by_date = {}
    for r in history_rows:
        local = datetime.fromtimestamp(r["t"], ET)
        minute = local.hour * 60 + local.minute
        if local.date() >= today or _session_name(r["t"]) != "RTH" or minute > target_minute:
            continue
        by_date[local.date()] = by_date.get(local.date(), 0.0) + r["volume"]
    samples = [by_date[d] for d in sorted(by_date)[-20:] if by_date[d] > 0]
    if not samples:
        return None, 0
    baseline = median(samples)
    return (current_cumulative / baseline if baseline > 0 else None), len(samples)


def _risk_anchors(current, daily, rth_low=None):
    """Compute structural invalidation stop, stop distance %, and volatility-scaled max weight."""
    ma5 = daily.get("ma5")
    atr5 = daily.get("atr5")
    if not (_finite(current) and current > 0 and _finite(ma5) and _finite(atr5) and atr5 > 0):
        return {"invalidation_level": None, "stop_distance_pct": None, "max_weight_pct": None}
    structural_stop = ma5 - 0.45 * atr5
    candidates = [structural_stop]
    if _finite(rth_low) and rth_low < current:
        candidates.append(rth_low)
    invalidation = min(min(candidates), current * 0.995)
    if invalidation <= 0:
        return {"invalidation_level": None, "stop_distance_pct": None, "max_weight_pct": None}
    stop_dist_pct = (current - invalidation) / current * 100.0
    max_weight = min(MAX_SINGLE_NAME_WEIGHT_PCT, (ACCOUNT_RISK_BUDGET_PCT / stop_dist_pct) * 100.0)
    return {
        "invalidation_level": round(invalidation, 4),
        "stop_distance_pct": round(stop_dist_pct, 4),
        "max_weight_pct": round(max_weight, 2),
    }


def _intraday_metrics(rows, daily, now, history_rows=None, received_at=None):
    today = _today_intraday(rows, now, received_at)
    if not today:
        raise ValueError("no bars for current ET date")
    last = max(today, key=lambda r: r["t"])
    pre = [r for r in today if r["session"] == "PRE"]
    rth = [r for r in today if r["session"] == "RTH"]
    post = [r for r in today if r["session"] == "POST"]
    completed_rth = [r for r in rth if r["completed"]]
    vpath = _vwap_path(rth)
    current_vwap = vpath[-1][1] if vpath else None
    two_above = False
    confirmation = confirmation_evidence(completed_rth, received_at, now, price_session=last["session"])
    if len(vpath) >= 2 and [p[0]["t"] for p in vpath[-2:]] == [r["t"] for r in completed_rth[-2:]]:
        (a, av), (b, bv) = vpath[-2], vpath[-1]
        two_above = a["close"] > av and a["close"] > daily["ma5"] and b["close"] > bv and b["close"] > daily["ma5"]
    current = last["close"]
    prior = daily["prior_close"]
    pre_last = pre[-1]["close"] if pre else None
    rth_open = rth[0]["open"] if rth else None
    rth_high = max(r["high"] for r in rth) if rth else None
    rth_low = min(r["low"] for r in rth) if rth else None
    same_time_rvol, rvol_samples = _same_time_rvol(today, history_rows or [], now)
    anchors = _risk_anchors(current, daily, rth_low=rth_low)
    result = {
        "quote_validity": quote_evidence(last["t"], received_at, now, daily_date=daily.get("previous_session_date"), require_daily=True),
        "confirmation_validity": confirmation,
        "current_price": current,
        "current_session": last["session"],
        "current_bar_time_utc": datetime.fromtimestamp(last["t"], timezone.utc).isoformat(),
        "change_pct": _pct(current, prior),
        "premarket_last": pre_last,
        "premarket_change_pct": _pct(pre_last, prior),
        "rth_open": rth_open,
        "open_gap_pct": _pct(rth_open, prior),
        "rth_vwap_approx": current_vwap,
        "price_vs_vwap_pct": _pct(current, current_vwap),
        "price_vs_vwap_atr": ((current - current_vwap) / daily["atr5"] if _finite(current_vwap) else None),
        "two_completed_5m_above_vwap_and_ma5": two_above,
        "rth_completed_bars": len(completed_rth),
        "premarket_bars": len(pre),
        "postmarket_bars": len(post),
        "d5_atr": (current - daily["ma5"]) / daily["atr5"],
        "same_time_rvol": same_time_rvol,
        "same_time_rvol_samples": rvol_samples,
        "move_from_rth_open_pct": _pct(current, rth_open) if rth else None,
        "rth_high": rth_high,
        "rth_low": rth_low,
        **anchors,
    }
    return result


def classify(daily, intra, qqq_change=None, *, nq_change=None, event_risk=None, cohort_breadth=None):
    if not (intra.get("quote_validity") or {}).get("eligible"):
        return {"state": "DATA_INVALID", "reason": "; ".join((intra.get("quote_validity") or {}).get("rejection_reasons") or ["MISSING_QUOTE_VALIDITY"]),
                "leader_detected": False, "leader_reasons": [], "daily_trend_gate": None,
                "standard_entry_geometry": None, "observation_geometry": None,
                "relative_change_vs_qqq_pp": None}
    trend_ok = daily["ma5_slope_1d"] > 0 and daily["ma5_3point_slope"] >= 0
    d5 = intra["d5_atr"]
    chg = intra.get("change_pct")
    pre = intra.get("premarket_change_pct")
    gap = intra.get("open_gap_pct")
    from_open = intra.get("move_from_rth_open_pct")
    vwap_pct = intra.get("price_vs_vwap_pct")
    vwap_atr = intra.get("price_vs_vwap_atr")
    cur_price = intra.get("current_price")
    rth_vwap = intra.get("rth_vwap_approx")
    rth_open = intra.get("rth_open")
    rth_high = intra.get("rth_high")
    atr5 = daily.get("atr5")
    if not _finite(vwap_atr) and _finite(cur_price) and _finite(rth_vwap) and _finite(atr5) and atr5 > 0:
        vwap_atr = (cur_price - rth_vwap) / atr5

    effective_nq = nq_change if _finite(nq_change) else intra.get("regime_nq_change_pct")
    nq_crash_gate = _finite(effective_nq) and effective_nq <= NQ_HARD_GATE_PCT

    effective_breadth = cohort_breadth if isinstance(cohort_breadth, dict) else intra.get("regime_cohort_breadth")
    breadth_gated = bool(isinstance(effective_breadth, dict) and effective_breadth.get("gated"))
    breadth_reasons = (effective_breadth.get("reasons") if breadth_gated else None) or []
    regime_crash_gate = nq_crash_gate or breadth_gated

    effective_risk = event_risk if isinstance(event_risk, dict) else intra.get("event_risk")
    risk_triggers = list((effective_risk.get("triggers") if isinstance(effective_risk, dict) and effective_risk.get("halted") else None) or [])
    shock = _downside_volatility_shock(daily, intra)
    if shock and shock not in risk_triggers:
        risk_triggers.append(shock)

    leader_reasons = []
    rs_qqq = chg - qqq_change if _finite(chg) and _finite(qqq_change) else None
    if _finite(chg) and chg >= 1.0:
        leader_reasons.append(f"day +{chg:.2f}%")
    if _finite(rs_qqq) and rs_qqq >= 0.5:
        leader_reasons.append(f"vs QQQ +{rs_qqq:.2f}pp")
    if _finite(pre) and pre >= 0.8:
        leader_reasons.append(f"premarket +{pre:.2f}%")
    if _finite(gap) and gap >= 0.8:
        leader_reasons.append(f"open gap +{gap:.2f}%")
    if _finite(from_open) and from_open >= 1.0:
        leader_reasons.append(f"RTH from open +{from_open:.2f}%")
    leader = bool(leader_reasons)

    standard_geometry = -0.10 <= d5 <= 0.20
    observation_geometry = -0.35 <= d5 <= 0.40
    rvol = intra.get("same_time_rvol")

    # VWAP & anti-falling-knife gate: RTH requires holding near/above VWAP and
    # active RVOL; extended hours without RTH VWAP require non-negative change.
    if _finite(vwap_atr):
        vwap_ok = vwap_atr >= MIN_ARMED_VWAP_ATR and (not (_finite(chg) and chg < 0) or vwap_atr >= 0.0)
    else:
        vwap_ok = not (_finite(chg) and chg < 0)
    not_plunging = not (_finite(chg) and chg <= MAX_RED_ARMED_DAY_PCT)
    rvol_ok = (not _finite(rvol)) or rvol >= MIN_ARMED_RVOL

    # Overhead resistance payoff check: if intermediate structure (declining MA20
    # or 20d high) sits directly above current price with < 1.2R room, block
    # low-payoff bear-rally bounces into overhead trapped supply.
    invalidation = intra.get("invalidation_level")
    if not _finite(invalidation) and _finite(cur_price):
        invalidation = _risk_anchors(cur_price, daily, rth_low=intra.get("rth_low")).get("invalidation_level")
    overhead_ok = True
    if _finite(cur_price) and _finite(invalidation) and cur_price > invalidation:
        risk_1r = cur_price - invalidation
        ma20 = daily.get("ma20")
        high_20d = daily.get("high_20d")
        if daily.get("ma20_direction") == "DOWN":
            if _finite(ma20) and ma20 > cur_price and (ma20 - cur_price) < MIN_OVERHEAD_REWARD_RISK * risk_1r:
                overhead_ok = False
            elif _finite(high_20d) and high_20d > cur_price and (high_20d - cur_price) < MIN_OVERHEAD_REWARD_RISK * risk_1r:
                overhead_ok = False

    confirmed = (trend_ok and standard_geometry
                 and (intra.get("confirmation_validity") or {}).get("eligible", False)
                 and intra.get("two_completed_5m_above_vwap_and_ma5", False)
                 and _finite(rvol) and rvol >= 0.8
                 and not_plunging
                 and overhead_ok)
    armed = trend_ok and observation_geometry and vwap_ok and not_plunging and rvol_ok and overhead_ok
    vwap_broken = (
        (_finite(vwap_atr) and vwap_atr < MIN_ARMED_VWAP_ATR)
        or (not _finite(vwap_atr) and _finite(vwap_pct) and vwap_pct <= -0.5)
    )
    faded = leader and (
        (_finite(chg) and chg < 0)
        or (_finite(from_open) and from_open <= -1.0)
        or vwap_broken
    )

    resilient_counter_trend = (
        _finite(chg) and chg >= 1.0
        and ((not _finite(rvol)) or rvol >= 1.2)
        and (not (_finite(cur_price) and _finite(rth_open)) or cur_price > rth_open)
        and (not (_finite(cur_price) and _finite(rth_vwap)) or cur_price > rth_vwap)
        and (not (_finite(cur_price) and _finite(rth_high) and _finite(atr5) and atr5 > 0)
             or (rth_high - cur_price) / atr5 < 0.30)
    )

    regime_parts = []
    if nq_crash_gate:
        regime_parts.append(f"NQ=F {effective_nq:.2f}% <= {NQ_HARD_GATE_PCT:.2f}%")
    if breadth_gated:
        regime_parts.extend(breadth_reasons[:2])
    regime_desc = "; ".join(regime_parts) or "adverse market regime"

    would_signal_without_blackout = confirmed or armed or leader or (bool(shock) and trend_ok and observation_geometry)

    if risk_triggers and would_signal_without_blackout:
        state = "EVENT_BLACKOUT"
        reason = "black-swan / shock gate halted signal: " + "; ".join(risk_triggers[:2])
    elif regime_crash_gate and (confirmed or armed):
        state = "REGIME_GATED"
        reason = f"{regime_desc} hard regime gate blocks long entry"
    elif confirmed:
        state = "ENTRY_CONFIRMED"
        reason = "daily trend + MA5/ATR geometry + two completed 5m closes above session VWAP/MA5 + same-time RVOL >= 0.8"
    elif armed:
        state = "ENTRY_ARMED"
        reason = "daily trend and MA5/ATR geometry valid with VWAP/intraday support holding; full 5m/RVOL confirmation incomplete"
    elif trend_ok and observation_geometry and not overhead_ok:
        state = "WATCH"
        reason = "overhead MA20/20d resistance < 1.2R above current price"
    elif faded:
        state = "LEADER_FADED"
        reason = "premarket/gap/early leader signal existed, but intraday price broke below VWAP or reversed"
    elif regime_crash_gate and leader and not resilient_counter_trend:
        state = "REGIME_GATED"
        reason = f"{regime_desc} regime gate suppressed weak relative leader"
    elif leader and d5 > 0.35:
        state = "LEADER_HOT_NO_CHASE"
        reason = "strong move detected, but price is too extended above completed-day MA5"
    elif leader:
        state = "LEADER_WATCH"
        reason = "strong move detected; entry gate is not yet satisfied"
    elif d5 > 0.35:
        state = "EXTENDED"
        reason = "price > +0.35 ATR above completed-day MA5"
    else:
        state = "WATCH"
        reason = "no material leader or entry transition"

    return {
        "state": state,
        "reason": reason,
        "leader_detected": leader,
        "leader_reasons": leader_reasons,
        "daily_trend_gate": trend_ok,
        "standard_entry_geometry": standard_geometry,
        "observation_geometry": observation_geometry,
        "relative_change_vs_qqq_pp": rs_qqq,
    }


def _scan_symbol(symbol, fetcher, now, qqq_change=None, clock=None, nq_change=None):
    cache_key = (symbol, now.astimezone(ET).date().isoformat())
    cached = _DAILY_CACHE.get(cache_key)
    expected_daily = previous_session_date(now)
    if cached is not None and cached[0].get("previous_session_date") != expected_daily:
        _DAILY_CACHE.pop(cache_key, None)
        cached = None
    if cached is None:
        daily_rows, _, daily_receipt = _chart(fetcher, symbol, range_value="3mo", interval="1d", include_prepost=False)
        daily = _daily_metrics(daily_rows, now)
        cached = (daily, daily_receipt.get("received_at_utc"))
        if daily["previous_session_date"] == expected_daily:
            _DAILY_CACHE[cache_key] = cached
    daily, daily_known_at = cached
    volume_cached = _VOLUME_PROFILE_CACHE.get(cache_key)
    if volume_cached is None:
        volume_rows, _, volume_receipt = _chart(fetcher, symbol, range_value="1mo", interval="5m", include_prepost=False)
        volume_cached = (volume_rows, volume_receipt.get("received_at_utc"))
        _VOLUME_PROFILE_CACHE[cache_key] = volume_cached
    volume_rows, volume_known_at = volume_cached
    intraday_rows, _, intra_receipt = _chart(fetcher, symbol, range_value="5d", interval="5m", include_prepost=True)
    now = clock() if clock else now
    intra = _intraday_metrics(intraday_rows, daily, now, history_rows=volume_rows,
                              received_at=intra_receipt.get("received_at_utc"))
    if _finite(nq_change):
        intra["regime_nq_change_pct"] = nq_change
    state = classify(daily, intra, qqq_change=qqq_change, nq_change=nq_change)
    previous = datetime.fromisoformat(daily["previous_session_date"]).date()
    current = now.astimezone(ET).date()
    calendar_gap = (current - previous).days
    return {
        "symbol": symbol,
        "status": "OK" if intra["quote_validity"]["eligible"] else "INVALID_DATA",
        "source": "Yahoo Finance public chart",
        "known_at": intra_receipt.get("received_at_utc"),
        "daily_known_at": daily_known_at,
        "volume_profile_known_at": volume_known_at,
        "calendar_days_since_previous_session": calendar_gap,
        "monday_weekend_context": current.weekday() == 0 and calendar_gap >= 3,
        "daily": daily,
        "intraday": intra,
        **state,
    }


def _scan_health(report, symbols):
    """Distinguish no usable coverage from partial coverage, without hiding either."""
    if report.get("scan_status") in {"SKIPPED", "SESSION_ENDED"} or report.get("ending_session"):
        return report
    requested = set(symbols)
    usable = {r.get("symbol") for r in report.get("rows", []) if r.get("status") == "OK"} & requested
    report["incomplete_symbols"] = sorted(requested - usable)
    report["scan_status"] = ("UNAVAILABLE" if not usable else
                             "INCOMPLETE" if report["incomplete_symbols"] else "COMPLETE")
    return report


def _acquisition_failed(value):
    if isinstance(value, dict):
        if value.get("status") == "INVALID_DATA":
            return True
        return any((key in {"error", "errors"} and bool(item)
                    and item != "RuntimeError: SESSION_ENDED_DURING_SCAN")
                   or _acquisition_failed(item) for key, item in value.items())
    if isinstance(value, list):
        return any(_acquisition_failed(item) for item in value)
    return False


def _end_session(report, now):
    """Retain evidence while suppressing alerts; genuine failures remain failures."""
    ending_session = session_name(now.timestamp())
    if (report.get("runtime_session") in {"PRE", "RTH", "POST"}
            and ending_session not in {"PRE", "RTH", "POST"}):
        real_failure = _acquisition_failed(report)
        status = report.get("scan_status")
        if real_failure:
            status = status if status in {"INCOMPLETE", "UNAVAILABLE"} else "INCOMPLETE"
        else:
            status = "SESSION_ENDED"
        report.update(scan_status=status, ending_session=ending_session, real_acquisition_failure=real_failure,
                      skip_reason="SESSION_ENDED_DURING_SCAN", alerts=[],
                      generated_at_utc=now.isoformat(), generated_at_et=now.astimezone(ET).isoformat())
    return report


def _session_fetcher(fetcher, clock):
    def guarded(*args, **kwargs):
        if session_name(clock().timestamp()) not in {"PRE", "RTH", "POST"}:
            raise RuntimeError("SESSION_ENDED_DURING_SCAN")
        return fetcher(*args, **kwargs)
    return guarded


def _append_signal_ledger(report, ledger_path=None):
    """Append ISSUED and BLOCKED_COUNTERFACTUAL entries to JSONL for 30-day forward audit."""
    target = ledger_path or (os.getenv(SIGNAL_LEDGER_ENV) or "").strip()
    if not target or report.get("scan_status") in {"SKIPPED", "SESSION_ENDED"}:
        return
    mkt = report.get("market_context") or {}
    nq_pct = _usable_proxy_change(mkt.get("NQ=F"))
    qqq_proxy = mkt.get("QQQ") or {}
    qqq_price = qqq_proxy.get("price") if qqq_proxy.get("ok") and _finite(qqq_proxy.get("price")) else None
    qqq_pct = qqq_proxy.get("change_pct") if qqq_proxy.get("ok") and _finite(qqq_proxy.get("change_pct")) else None
    cohort_med = (report.get("cohort_breadth") or {}).get("cohort_median_pct")
    ts_utc = report.get("generated_at_utc")
    lines = []
    for row in report.get("rows", []):
        if row.get("status") != "OK" or not isinstance(row.get("intraday"), dict):
            continue
        state = row.get("state")
        baseline_would_arm = bool(row.get("daily_trend_gate") and row.get("observation_geometry"))
        if state in {"ENTRY_CONFIRMED", "ENTRY_ARMED"}:
            ledger_group = "ISSUED"
        elif baseline_would_arm or state in {"EVENT_BLACKOUT", "REGIME_GATED", "LEADER_FADED"}:
            ledger_group = "BLOCKED_COUNTERFACTUAL"
        else:
            continue
        intra = row["intraday"]
        daily = row.get("daily") or {}
        record = {
            "generated_at_utc": ts_utc,
            "symbol": row["symbol"],
            "ledger_group": ledger_group,
            "state": state,
            "reason": row.get("reason"),
            "current_price": intra.get("current_price"),
            "invalidation_level": intra.get("invalidation_level"),
            "stop_distance_pct": intra.get("stop_distance_pct"),
            "max_weight_pct": intra.get("max_weight_pct"),
            "atr5": daily.get("atr5"),
            "change_pct": intra.get("change_pct"),
            "same_time_rvol": intra.get("same_time_rvol"),
            "cohort_median_pct": cohort_med,
            "nq_change_pct": nq_pct,
            "qqq_price": qqq_price,
            "qqq_change_pct": qqq_pct,
            "catalyst_polarity": (intra.get("catalyst") or {}).get("polarity"),
            "catalyst_categories": (intra.get("catalyst") or {}).get("categories", []),
        }
        lines.append(json.dumps(record, ensure_ascii=False, allow_nan=False))
    if lines:
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")


def scan_once(symbols=DEFAULT_SYMBOLS, fetcher=fetch, now=None, workers=8, clock=None,
              *, sec_fetcher=None, earnings_calendar=None, ledger_path=None,
              wire_items=None, wire_fetcher=None):
    clock = clock or ((lambda: now) if now is not None else (lambda: datetime.now(timezone.utc)))
    now = clock()
    scan_started_at = now.isoformat()
    symbols = tuple(dict.fromkeys(s.upper() for s in symbols))
    runtime_session = session_name(now.timestamp())
    report = {
        "scan_started_at_utc": scan_started_at,
        "generated_at_utc": now.isoformat(),
        "generated_at_et": now.astimezone(ET).isoformat(),
        "runtime_session": runtime_session,
        "mode": "PUBLIC_HEADLESS_OBSERVATION",
        "trading_enabled": False,
        "sources": [],
        "market_context": {},
        "cohort_breadth": {},
        "symbols_requested": list(symbols),
        "rows": [],
        "alerts": [],
    }
    # Shared XNYS calendar owns trading dates, DST, and early-close boundaries.
    if runtime_session not in {"PRE", "RTH", "POST"}:
        report.update(scan_status="SKIPPED", incomplete_symbols=[],
                      skip_reason="NON_TRADING_DAY" if runtime_session == "CLOSED" else "OUTSIDE_SESSION_HOURS")
        return report
    # Queued or delayed requests can cross the boundary. Guard each actual call.
    fetcher = _session_fetcher(fetcher, clock)
    market_context = refresh_market_context(_market_context(fetcher, now, clock), clock())
    qqq_proxy = market_context.get("QQQ") or {}
    qqq_change = qqq_proxy.get("change_pct") if qqq_proxy.get("ok") else None
    nq_change = _usable_proxy_change(market_context.get("NQ=F"))
    rows = []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 12)), thread_name_prefix="qd-us-watch") as pool:
        futures = {pool.submit(_scan_symbol_with_evidence, s, fetcher, now, qqq_change, clock, nq_change): s for s in symbols}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                rows.append(future.result())
            except Exception as exc:
                rows.append({"symbol": symbol, "status": "ERROR", "error": f"{type(exc).__name__}: {str(exc)[:240]}"})

    alert_states = {"ENTRY_CONFIRMED", "ENTRY_ARMED", "LEADER_HOT_NO_CHASE", "LEADER_WATCH"}
    interesting = [r["symbol"] for r in rows if r.get("state") in alert_states]
    news = {}
    sec_events = {}
    if interesting:
        with ThreadPoolExecutor(max_workers=min(6, len(interesting)), thread_name_prefix="qd-news") as pool:
            nf = {pool.submit(_news, fetcher, s, now): s for s in interesting}
            sf = {pool.submit(_sec_8k_events, s, now, sec_fetcher=sec_fetcher): s for s in interesting}
            for f in as_completed(nf):
                news[nf[f]] = f.result()
            for f in as_completed(sf):
                sec_events[sf[f]] = f.result()
    calendar_map = _load_earnings_calendar(earnings_calendar)
    active_wire_items = list(wire_items) if wire_items is not None else catalyst_engine.fetch_configured_wires(now, wire_fetcher=wire_fetcher)
    for row in rows:
        sym = row["symbol"]
        if sym in news:
            row["news"] = news[sym]
        if sym in sec_events and not sec_events[sym].get("skipped"):
            row["sec_8k"] = sec_events[sym]

    # News/SEC network work can consume the receipt budget. Recheck the same
    # source snapshots at use time without promoting previously unfinished bars.
    now = clock()
    market_context = refresh_market_context(market_context, now)
    qqq_proxy = market_context.get("QQQ") or {}
    qqq_change = qqq_proxy.get("change_pct") if qqq_proxy.get("ok") else None
    nq_change = _usable_proxy_change(market_context.get("NQ=F"))

    for row in rows:
        if "intraday" not in row:
            continue
        row["intraday"] = refresh_intraday(row["intraday"], now)
        row["status"] = "OK" if row["intraday"]["quote_validity"]["eligible"] else "INVALID_DATA"

    cohort_breadth = _cohort_breadth(rows)

    for row in rows:
        if "intraday" not in row:
            continue
        sym = row["symbol"]
        refreshed = row["intraday"]
        if _finite(nq_change):
            refreshed["regime_nq_change_pct"] = nq_change
        else:
            refreshed.pop("regime_nq_change_pct", None)
        if cohort_breadth["gated"]:
            refreshed["regime_cohort_breadth"] = cohort_breadth
        else:
            refreshed.pop("regime_cohort_breadth", None)
        risk = _event_risk(
            sym,
            now=now,
            daily=row["daily"],
            intra=refreshed,
            news_payload=row.get("news"),
            sec_payload=sec_events.get(sym),
            earnings_calendar=calendar_map,
            wire_items=active_wire_items,
        )
        if (risk.get("catalyst") or {}).get("polarity", "NEUTRAL") != "NEUTRAL":
            refreshed["catalyst"] = risk["catalyst"]
        else:
            refreshed.pop("catalyst", None)
        if risk["halted"]:
            refreshed["event_risk"] = risk
        else:
            refreshed.pop("event_risk", None)
        if risk.get("flags"):
            refreshed["risk_flags"] = list(risk["flags"])
        else:
            refreshed.pop("risk_flags", None)
        row.update(classify(
            row["daily"],
            refreshed,
            qqq_change=qqq_change,
            nq_change=nq_change,
            event_risk=risk,
            cohort_breadth=cohort_breadth,
        ))

    state_rank = {
        "ENTRY_CONFIRMED": 0, "ENTRY_ARMED": 1, "LEADER_HOT_NO_CHASE": 2, "LEADER_WATCH": 3,
        "LEADER_FADED": 4, "EVENT_BLACKOUT": 5, "REGIME_GATED": 6, "EXTENDED": 7, "WATCH": 8,
    }
    rows.sort(key=lambda r: (
        state_rank.get(r.get("state"), 9),
        -(r.get("intraday", {}).get("change_pct") or -999),
        r["symbol"],
    ))

    for row in rows:
        evidence = row.pop("_quote_tail", None)
        if row.get("status") in {"ERROR", "INVALID_DATA"} and evidence is not None:
            row["quote_failure_evidence"] = evidence

    et_date = now.astimezone(ET).date().isoformat()
    alerts = []
    for r in rows:
        if session_name(now.timestamp()) not in {"PRE", "RTH", "POST"} or r.get("state") not in alert_states:
            continue
        alerts.append({
            "event_key": f"{et_date}|{r['symbol']}|{r['state']}",
            "symbol": r["symbol"],
            "quote_validity": r["intraday"]["quote_validity"],
            "confirmation_validity": r["intraday"]["confirmation_validity"],
            "classification_inputs": {"daily": r["daily"], "intraday": r["intraday"]},
            "state": r["state"],
            "reason": r["reason"],
            "leader_reasons": r.get("leader_reasons", []),
            "current_price": r["intraday"]["current_price"],
            "invalidation_level": r["intraday"].get("invalidation_level"),
            "stop_distance_pct": r["intraday"].get("stop_distance_pct"),
            "max_weight_pct": r["intraday"].get("max_weight_pct"),
            "change_pct": r["intraday"]["change_pct"],
            "premarket_change_pct": r["intraday"]["premarket_change_pct"],
            "open_gap_pct": r["intraday"]["open_gap_pct"],
            "d5_atr": r["intraday"]["d5_atr"],
            "rth_vwap_approx": r["intraday"]["rth_vwap_approx"],
            "same_time_rvol": r["intraday"]["same_time_rvol"],
            "same_time_rvol_samples": r["intraday"]["same_time_rvol_samples"],
            "relative_change_vs_qqq_pp": r.get("relative_change_vs_qqq_pp"),
            "market_context": market_context,
            "catalyst": r["intraday"].get("catalyst"),
            "news": (r.get("news") or {}).get("items", [])[:3],
        })
    sources = ["Yahoo Finance public chart", "Yahoo Finance public search/news"]
    if sec_fetcher is not None or os.getenv(SEC_USER_AGENT_ENV):
        sources.append("SEC EDGAR public submissions")
    report.update({
        "generated_at_utc": now.isoformat(),
        "generated_at_et": now.astimezone(ET).isoformat(),
        "sources": sources,
        "market_context": market_context,
        "cohort_breadth": cohort_breadth,
        "rows": rows,
        "alerts": alerts,
    })
    final_report = _end_session(_scan_health(report, symbols), now)
    _append_signal_ledger(final_report, ledger_path=ledger_path)
    return final_report


def _write(report, output=None):
    target = output or os.getenv(OUTPUT_ENV)
    if target:
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def run(*, symbols=DEFAULT_SYMBOLS, poll_seconds=60, duration_minutes=0, github_alerts=False,
        once=False, output=None, fetcher=fetch, clock=None):
    if isinstance(poll_seconds, bool) or not 15 <= int(poll_seconds) <= 3600:
        raise ValueError("poll_seconds must be 15..3600")
    if duration_minutes < 0 or duration_minutes > 360:
        raise ValueError("duration_minutes must be 0..360")
    symbols = tuple(dict.fromkeys(s.upper() for s in symbols))
    started = time.monotonic()
    while True:
        report = _scan_health(scan_once(symbols=symbols, fetcher=fetcher, clock=clock), symbols)
        _write(report, output)
        compact = {
            "generated_at_et": report.get("generated_at_et"),
            "scan_status": report.get("scan_status"),
            "runtime_session": report.get("runtime_session"),
            "skip_reason": report.get("skip_reason"),
            "alerts": [
                {"symbol": a.get("symbol"), "state": a.get("state"), "change_pct": a.get("change_pct"),
                  "d5_atr": a.get("d5_atr"), "invalidation_level": a.get("invalidation_level")}
                for a in report.get("alerts", [])
            ],
            "errors": [
                {"symbol": r.get("symbol"), "error": r.get("error")}
                for r in report.get("rows", []) if r.get("status") == "ERROR"
            ],
        }
        print(json.dumps(compact, ensure_ascii=False, allow_nan=False), flush=True)
        if github_alerts and report["scan_status"] not in {"SKIPPED", "SESSION_ENDED"} and not report.get("ending_session"):
            from .github_alerts import publish
            try:
                # Writing/logging can cross the boundary after acquisition.
                _end_session(report, clock() if clock else datetime.now(timezone.utc))
                if not report.get("ending_session"):
                    publish(report, **({"clock": clock} if clock else {}))
            finally:
                # Keep publication-time rejection evidence even on partial failure.
                _write(report, output)
        if once:
            # Preserve partial observations and publication before failing the
            # hosted workflow. Process completion alone is not scan health.
            if report["scan_status"] not in {"COMPLETE", "SKIPPED", "SESSION_ENDED"}:
                detail = ", ".join(report["incomplete_symbols"]) or "no requested symbols"
                raise RuntimeError(f"one-shot scan incomplete: {detail}")
            return report
        if duration_minutes and time.monotonic() - started >= duration_minutes * 60:
            return report
        time.sleep(int(poll_seconds))

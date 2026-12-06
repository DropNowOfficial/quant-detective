"""Lightweight SEC EDGAR Form 8-K poller & market-wide real-time Atom stream monitor.

Key guarantees:
- Pure Python standard library (`urllib.request`, `html.parser`, `xml.etree.ElementTree`),
  requiring zero extra packages under `uv sync --frozen`.
- Strict SEC Fair-Access compliance: validates User-Agent (`QD_SEC_USER_AGENT` or
  `SEC_USER_AGENT` containing contact email), enforces HTTPS allowlist (`www.sec.gov`,
  `data.sec.gov`), and caps outbound request rate below 10 req/s.
- Time-Machine strict causal ordering: rejects any filing whose `acceptance_utc > now`.
- Supports both per-ticker submissions polling (`SecEdgar8KPoller`) and single-endpoint
  market-wide real-time `getcurrent` Atom streaming filtered to a watchlist
  (`SecEdgar8KAtomMonitor`), feeding high-risk excerpts into `GeminiEventGate`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import gzip
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Callable, Iterable, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET_XML
from zoneinfo import ZoneInfo

from market_data.llm_event_gate import (
    EventGateDecision,
    GeminiEventGate,
    HIGH_RISK_8K_ITEMS,
)

ET = ZoneInfo("America/New_York")

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_ARCHIVE_DOC_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{doc}"
SEC_ARCHIVE_INDEX_JSON_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/index.json"
SEC_ATOM_CURRENT_8K_URL = (
    "https://www.sec.gov/cgi-bin/browse-edgar"
    "?action=getcurrent&CIK=&type=8-K&company=&dateb=&owner=include&start=0&count={count}&output=atom"
)

SEC_ALLOWED_HOSTS = frozenset({"www.sec.gov", "data.sec.gov"})
CRITICAL_FALLBACK_ITEMS = frozenset({"1.02", "1.03", "2.06", "3.01", "4.01", "4.02", "5.02"})

ATOM_NS = "{http://www.w3.org/2005/Atom}"

ITEM_CODE_RE = re.compile(r"\bItem\s+([1-9]\.\d{2})\b", re.IGNORECASE)
BARE_ITEM_CODE_RE = re.compile(r"\b([1-9]\.\d{2})\b")
ACCESSION_RE = re.compile(r"\b(\d{10}-\d{2}-\d{6})\b")
TITLE_FORM_CIK_RE = re.compile(
    r"^\s*(8-K(?:/A)?)\s*-\s*(.+?)\s*\((\d{1,10})\)",
    re.IGNORECASE,
)
WHITESPACE_RE = re.compile(r"\s+")

HttpGetFn = Callable[[str, dict[str, str], float], str]


@dataclass(frozen=True)
class Filing8K:
    ticker: str
    cik: str
    accession_number: str
    form: str
    filing_date: str
    acceptance_utc: Optional[datetime]
    item_codes: frozenset[str]
    primary_document: str
    url: str
    excerpt: str


@dataclass(frozen=True)
class AtomEntry8K:
    form: str
    company_name: str
    cik: str
    accession_number: str
    updated_utc: Optional[datetime]
    index_url: str
    summary_items: frozenset[str]
    summary_text: str


class _SecHtmlTextExtractor(HTMLParser):
    """Zero-dependency SEC HTML/iXBRL cleaner stripping scripts, styles, and hidden XBRL headers."""

    SKIP_TAGS = frozenset({"script", "style", "ix:header", "ix:hidden", "head"})
    BLOCK_TAGS = frozenset({"p", "div", "tr", "br", "li", "h1", "h2", "h3", "h4"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        del attrs
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and t in self.BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self._chunks.append(data)

    def get_text(self) -> str:
        return WHITESPACE_RE.sub(" ", " ".join(self._chunks)).strip()


def clean_sec_html(html_text: str) -> str:
    parser = _SecHtmlTextExtractor()
    parser.feed(html_text or "")
    parser.close()
    return parser.get_text()


def extract_smart_excerpt(
    clean_text: str,
    item_codes: Iterable[str],
    *,
    max_chars: int = 6000,
) -> str:
    """Skip 8-K boilerplate cover pages and slice starting near the first high-risk Item heading."""
    code_set = set(item_codes)
    target_items = sorted(code_set & HIGH_RISK_8K_ITEMS)
    start_idx = 0

    if target_items:
        pattern = re.compile(
            r"\bItem\s+(?:" + "|".join(re.escape(c) for c in target_items) + r")\b",
            re.IGNORECASE,
        )
        m = pattern.search(clean_text)
        if m:
            start_idx = max(0, m.start() - 120)
    else:
        m = ITEM_CODE_RE.search(clean_text)
        if m:
            start_idx = max(0, m.start() - 120)

    return clean_text[start_idx : start_idx + max_chars].strip()


def validate_sec_url(url: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in SEC_ALLOWED_HOSTS
        or parsed.port not in {None, 443}
        or parsed.username
        or parsed.password
    ):
        raise ValueError(f"Disallowed non-SEC endpoint: {url!r}")


def parse_sec_timestamp(value: str, fallback_date: str = "") -> Optional[datetime]:
    """Parse SEC ISO-8601, compact 14-digit ET (YYYYMMDDHHMMSS), or YYYY-MM-DD timestamps to UTC."""
    text = (value or "").strip()
    if text:
        iso_candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            parsed = datetime.fromisoformat(iso_candidate)
            return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
        if re.fullmatch(r"[0-9]{14}", text):
            try:
                naive = datetime.strptime(text, "%Y%m%d%H%M%S")
                return naive.replace(tzinfo=ET).astimezone(timezone.utc)
            except ValueError:
                pass
    fdate = (fallback_date or "").strip()
    if fdate:
        try:
            return datetime.strptime(fdate, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _default_urllib_get(url: str, headers: dict[str, str], timeout_sec: float) -> str:
    validate_sec_url(url)
    req = Request(url, method="GET", headers=headers)
    with urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read(8 * 1024 * 1024)
        encoding = str(resp.headers.get("Content-Encoding") or "").lower()
    if "gzip" in encoding:
        raw = gzip.decompress(raw)
    return raw.decode("utf-8", errors="replace")


def _select_primary_8k_document(index_json: dict) -> Optional[str]:
    """Choose the primary Form 8-K HTML document from SEC EDGAR `index.json` directory listing."""
    items = ((index_json.get("directory") or {}).get("item")) or []
    html_candidates: list[str] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        low = name.lower()
        if not (low.endswith(".htm") or low.endswith(".html")):
            continue
        if "index" in low or "filingsummary" in low or re.fullmatch(r"r\d+\.htm", low):
            continue
        html_candidates.append(name)

    if not html_candidates:
        return None

    # Prefer files explicitly naming 8k/8-k and avoid exhibit attachments (`ex99`, `ex-99`, `exhibit`).
    non_exhibits = [
        name for name in html_candidates
        if not re.search(r"(?:^|[-_])ex(?:hibit)?[-_]?\d", name.lower())
    ]
    pool = non_exhibits or html_candidates
    for name in pool:
        if "8k" in name.lower() or "8-k" in name.lower():
            return name
    return pool[0]


class SecEdgar8KPoller:
    """SEC EDGAR Form 8-K per-ticker poller with Fair-Access rate limiting and CIK caching."""

    def __init__(
        self,
        *,
        user_agent: Optional[str] = None,
        lookback_hours: float = 48.0,
        min_interval_sec: float = 0.15,
        timeout_sec: float = 6.0,
        ticker_cache_path: str | Path = ".cache/sec_company_tickers.json",
        ticker_cache_ttl_hours: float = 24.0,
        static_cik_map: Optional[dict[str, str]] = None,
        http_get: Optional[HttpGetFn] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock: Optional[Callable[[], datetime]] = None,
    ) -> None:
        ua = (
            user_agent
            or os.getenv("QD_SEC_USER_AGENT")
            or os.getenv("SEC_USER_AGENT")
            or ""
        ).strip()
        if not ua or "@" not in ua:
            raise ValueError(
                "SEC User-Agent must include an app name and contact email "
                "(e.g. 'QuantDetective you@example.com'); set QD_SEC_USER_AGENT or SEC_USER_AGENT."
            )

        self.user_agent = ua[:160]
        self.lookback_hours = float(lookback_hours)
        self.min_interval_sec = max(float(min_interval_sec), 0.11)  # Enforce < 10 req/s SEC limit
        self.timeout_sec = float(timeout_sec)
        self.ticker_cache_path = Path(ticker_cache_path)
        self.ticker_cache_ttl = timedelta(hours=float(ticker_cache_ttl_hours))
        self.sleep_fn = sleep_fn
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._http_get = http_get or _default_urllib_get

        self._headers = {
            "User-Agent": self.user_agent,
            "Accept-Encoding": "gzip",
            "Accept": "application/json, application/atom+xml, text/html, */*",
        }
        self._lock = threading.Lock()
        self._last_req_ts = 0.0
        self._seen_accessions: set[str] = set()
        self._ticker_to_cik: dict[str, str] = {}
        self._cik_to_ticker: dict[str, str] = {}

        if static_cik_map:
            for tk, cik in static_cik_map.items():
                norm_tk = str(tk).upper().strip()
                norm_cik = f"{int(str(cik).strip()):010d}"
                self._ticker_to_cik[norm_tk] = norm_cik
                self._cik_to_ticker.setdefault(norm_cik, norm_tk)

    def _now(self, now: Optional[datetime] = None) -> datetime:
        dt = now if now is not None else self._clock()
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    def fetch_text(self, url: str) -> str:
        validate_sec_url(url)
        with self._lock:
            now_mono = time.monotonic()
            if self._last_req_ts > 0.0:
                elapsed = now_mono - self._last_req_ts
                if elapsed < self.min_interval_sec:
                    self.sleep_fn(self.min_interval_sec - elapsed)
            text = self._http_get(url, dict(self._headers), self.timeout_sec)
            self._last_req_ts = time.monotonic()
            return text

    def _ensure_ticker_map(self, *, now: Optional[datetime] = None) -> None:
        if self._ticker_to_cik and len(self._ticker_to_cik) > 100:
            return
        utc_now = self._now(now)
        data: Optional[dict] = None

        if self.ticker_cache_path.exists():
            mtime = datetime.fromtimestamp(self.ticker_cache_path.stat().st_mtime, tz=timezone.utc)
            if utc_now - mtime < self.ticker_cache_ttl:
                try:
                    data = json.loads(self.ticker_cache_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    data = None

        if data is None:
            raw = self.fetch_text(SEC_TICKERS_URL)
            data = json.loads(raw)
            self.ticker_cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.ticker_cache_path.write_text(json.dumps(data), encoding="utf-8")

        if isinstance(data, dict):
            for entry in data.values():
                if not isinstance(entry, dict):
                    continue
                tk = str(entry.get("ticker") or "").upper().strip()
                cik_val = entry.get("cik_str")
                if tk and cik_val is not None:
                    cik_str = f"{int(cik_val):010d}"
                    self._ticker_to_cik[tk] = cik_str
                    self._cik_to_ticker.setdefault(cik_str, tk)

    def resolve_cik(self, ticker: str, *, now: Optional[datetime] = None) -> Optional[str]:
        norm = ticker.upper().strip()
        dash_norm = norm.replace(".", "-")
        if norm in self._ticker_to_cik:
            return self._ticker_to_cik[norm]
        if dash_norm in self._ticker_to_cik:
            return self._ticker_to_cik[dash_norm]
        self._ensure_ticker_map(now=now)
        return self._ticker_to_cik.get(dash_norm) or self._ticker_to_cik.get(norm)

    def resolve_ticker(self, cik: str, *, now: Optional[datetime] = None) -> Optional[str]:
        norm_cik = f"{int(str(cik).strip()):010d}"
        if norm_cik in self._cik_to_ticker:
            return self._cik_to_ticker[norm_cik]
        self._ensure_ticker_map(now=now)
        return self._cik_to_ticker.get(norm_cik)

    def resolve_primary_document(self, cik: str, accession_number: str) -> Optional[str]:
        acc_nodash = accession_number.replace("-", "")
        url = SEC_ARCHIVE_INDEX_JSON_URL.format(cik_int=int(cik), acc_nodash=acc_nodash)
        try:
            payload = json.loads(self.fetch_text(url))
        except (HTTPError, URLError, OSError, ValueError):
            return None
        return _select_primary_8k_document(payload)

    def download_filing_8k(
        self,
        *,
        ticker: str,
        cik: str,
        accession_number: str,
        form: str,
        filing_date: str,
        acceptance_utc: Optional[datetime],
        primary_document: str,
        initial_items: Optional[set[str]] = None,
        max_chars: int = 6000,
    ) -> Optional[Filing8K]:
        doc_url = SEC_ARCHIVE_DOC_URL.format(
            cik_int=int(cik),
            acc_nodash=accession_number.replace("-", ""),
            doc=primary_document,
        )
        try:
            html_text = self.fetch_text(doc_url)
        except (HTTPError, URLError, TimeoutError, OSError):
            return None

        clean_text = clean_sec_html(html_text)
        item_codes = set(initial_items or ())
        if not item_codes:
            item_codes = set(ITEM_CODE_RE.findall(clean_text))

        if item_codes and not (item_codes & HIGH_RISK_8K_ITEMS):
            return None

        excerpt = extract_smart_excerpt(clean_text, item_codes, max_chars=max_chars)
        return Filing8K(
            ticker=ticker.upper(),
            cik=f"{int(cik):010d}",
            accession_number=accession_number,
            form=form,
            filing_date=filing_date,
            acceptance_utc=acceptance_utc,
            item_codes=frozenset(item_codes),
            primary_document=primary_document,
            url=doc_url,
            excerpt=excerpt,
        )

    def fetch_recent_high_risk_8k(
        self,
        ticker: str,
        *,
        only_unseen: bool = True,
        max_filings: int = 3,
        now: Optional[datetime] = None,
    ) -> list[Filing8K]:
        """Fetch point-in-time high-risk 8-K/8-K/A filings for one ticker within lookback_hours."""
        utc_now = self._now(now)
        cik = self.resolve_cik(ticker, now=utc_now)
        if not cik:
            return []

        sub_json = json.loads(self.fetch_text(SEC_SUBMISSIONS_URL.format(cik=cik)))
        recent = ((sub_json.get("filings") or {}).get("recent")) or {}

        forms = recent.get("form") or []
        acc_nos = recent.get("accessionNumber") or []
        filing_dates = recent.get("filingDate") or []
        acc_times = recent.get("acceptanceDateTime") or []
        items_list = recent.get("items") or []
        primary_docs = recent.get("primaryDocument") or []

        cutoff = utc_now - timedelta(hours=self.lookback_hours)
        results: list[Filing8K] = []

        for idx, raw_form in enumerate(forms):
            form = str(raw_form or "").upper().strip()
            if form not in ("8-K", "8-K/A"):
                continue

            acc_no = str(acc_nos[idx]) if idx < len(acc_nos) else ""
            if not acc_no or (only_unseen and acc_no in self._seen_accessions):
                continue

            f_date = str(filing_dates[idx]) if idx < len(filing_dates) else ""
            a_time_raw = str(acc_times[idx]) if idx < len(acc_times) else ""
            a_time = parse_sec_timestamp(a_time_raw, fallback_date=f_date)

            # Time-Machine invariant: never admit future-dated filings.
            if a_time is None or a_time > utc_now:
                continue
            if a_time < cutoff:
                break

            raw_items = items_list[idx] if idx < len(items_list) else []
            if isinstance(raw_items, str):
                item_codes = set(BARE_ITEM_CODE_RE.findall(raw_items))
            elif isinstance(raw_items, list):
                item_codes = {str(x).strip() for x in raw_items if str(x).strip()}
            else:
                item_codes = set()

            # Zero-download skip if metadata confirms no high-risk items.
            if item_codes and not (item_codes & HIGH_RISK_8K_ITEMS):
                self._seen_accessions.add(acc_no)
                continue

            primary_doc = str(primary_docs[idx]) if idx < len(primary_docs) else ""
            if not primary_doc:
                continue

            filing = self.download_filing_8k(
                ticker=ticker,
                cik=cik,
                accession_number=acc_no,
                form=form,
                filing_date=f_date,
                acceptance_utc=a_time,
                primary_document=primary_doc,
                initial_items=item_codes,
            )
            if filing is not None:
                self._seen_accessions.add(acc_no)
                results.append(filing)
                if len(results) >= max_filings:
                    break

        return results

    def check_and_evaluate(
        self,
        ticker: str,
        gate: GeminiEventGate,
        *,
        only_unseen: bool = True,
        now: Optional[datetime] = None,
    ) -> list[tuple[Filing8K, Optional[EventGateDecision]]]:
        """Fetch recent high-risk 8-Ks for `ticker` and evaluate them via `GeminiEventGate`."""
        utc_now = self._now(now)
        filings = self.fetch_recent_high_risk_8k(ticker, only_unseen=only_unseen, now=utc_now)
        evaluated: list[tuple[Filing8K, Optional[EventGateDecision]]] = []

        for filing in filings:
            items_label = ", ".join(sorted(filing.item_codes)) or "Unknown"
            title = f"SEC {filing.form} ({filing.filing_date}) Items: {items_label}"
            decision = gate.evaluate(
                ticker=filing.ticker,
                title=title,
                body=filing.excerpt,
                source_id=filing.accession_number,
                item_codes=filing.item_codes or None,
                now=utc_now,
            )
            evaluated.append((filing, decision))

        return evaluated


def parse_edgar_8k_atom_feed(
    xml_text: str,
    *,
    now: Optional[datetime] = None,
) -> list[AtomEntry8K]:
    """Parse SEC EDGAR `getcurrent` 8-K Atom XML into normalized `AtomEntry8K` entries."""
    utc_now = (
        (now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc))
        if now is not None
        else None
    )
    root = ET_XML.fromstring(xml_text)
    entries: list[AtomEntry8K] = []

    for elem in root.findall(f"{ATOM_NS}entry"):
        title = (elem.findtext(f"{ATOM_NS}title") or "").strip()
        m = TITLE_FORM_CIK_RE.match(title)
        if not m:
            continue
        form = m.group(1).upper()
        company_name = m.group(2).strip()
        cik = f"{int(m.group(3)):010d}"

        entry_id = (elem.findtext(f"{ATOM_NS}id") or "").strip()
        link_el = elem.find(f"{ATOM_NS}link")
        index_url = str(link_el.attrib.get("href") or "").strip() if link_el is not None else ""

        acc_match = ACCESSION_RE.search(entry_id) or ACCESSION_RE.search(index_url)
        if not acc_match:
            continue
        accession_number = acc_match.group(1)

        updated_raw = (elem.findtext(f"{ATOM_NS}updated") or "").strip()
        updated_utc = parse_sec_timestamp(updated_raw)
        if utc_now is not None and updated_utc is not None and updated_utc > utc_now:
            # Time-Machine invariant: reject future-dated entries.
            continue

        summary_raw = (elem.findtext(f"{ATOM_NS}summary") or "").strip()
        summary_clean = clean_sec_html(summary_raw)
        summary_items = frozenset(ITEM_CODE_RE.findall(summary_clean))

        entries.append(
            AtomEntry8K(
                form=form,
                company_name=company_name,
                cik=cik,
                accession_number=accession_number,
                updated_utc=updated_utc,
                index_url=index_url,
                summary_items=summary_items,
                summary_text=summary_clean,
            )
        )

    return entries


class SecEdgar8KAtomMonitor:
    """Market-wide real-time SEC EDGAR 8-K Atom stream listener filtered to a watchlist."""

    def __init__(
        self,
        poller: SecEdgar8KPoller,
        *,
        watchlist_tickers: Optional[Iterable[str]] = None,
        watchlist_ciks: Optional[dict[str, str]] = None,
        feed_count: int = 40,
        max_age_hours: float = 24.0,
    ) -> None:
        self.poller = poller
        self.feed_count = max(10, min(int(feed_count), 100))
        self.max_age_hours = float(max_age_hours)
        self._seen_accessions: set[str] = set()
        self._watchlist_cik_to_ticker: Optional[dict[str, str]] = None

        if watchlist_ciks is not None or watchlist_tickers is not None:
            resolved: dict[str, str] = {}
            for tk, cik in (watchlist_ciks or {}).items():
                resolved[f"{int(str(cik).strip()):010d}"] = str(tk).upper().strip()
            for tk in (watchlist_tickers or ()):
                norm_tk = str(tk).upper().strip()
                cik = poller.resolve_cik(norm_tk)
                if cik:
                    resolved[cik] = norm_tk
            self._watchlist_cik_to_ticker = resolved

    def poll_once(
        self,
        *,
        now: Optional[datetime] = None,
        gate: Optional[GeminiEventGate] = None,
    ) -> list[tuple[Filing8K, Optional[EventGateDecision]]]:
        """Run one Atom feed pull and return newly matched watchlist high-risk 8-Ks."""
        utc_now = self.poller._now(now)
        cutoff = utc_now - timedelta(hours=self.max_age_hours)

        feed_url = SEC_ATOM_CURRENT_8K_URL.format(count=self.feed_count)
        xml_text = self.poller.fetch_text(feed_url)
        entries = parse_edgar_8k_atom_feed(xml_text, now=utc_now)

        matches: list[tuple[Filing8K, Optional[EventGateDecision]]] = []
        for entry in entries:
            if entry.accession_number in self._seen_accessions:
                continue

            if entry.updated_utc is not None and entry.updated_utc < cutoff:
                continue

            if self._watchlist_cik_to_ticker is not None:
                ticker = self._watchlist_cik_to_ticker.get(entry.cik)
                if not ticker:
                    continue
            else:
                ticker = self.poller.resolve_ticker(entry.cik, now=utc_now) or f"CIK{int(entry.cik)}"

            # Pre-filter routine 8-Ks directly from Atom summary without hitting archive endpoints.
            if entry.summary_items and not (entry.summary_items & HIGH_RISK_8K_ITEMS):
                self._seen_accessions.add(entry.accession_number)
                continue

            primary_doc = self.poller.resolve_primary_document(entry.cik, entry.accession_number)
            if not primary_doc:
                continue

            filing_date = (
                entry.updated_utc.astimezone(ET).date().isoformat()
                if entry.updated_utc is not None
                else utc_now.astimezone(ET).date().isoformat()
            )
            filing = self.poller.download_filing_8k(
                ticker=ticker,
                cik=entry.cik,
                accession_number=entry.accession_number,
                form=entry.form,
                filing_date=filing_date,
                acceptance_utc=entry.updated_utc,
                primary_document=primary_doc,
                initial_items=set(entry.summary_items),
            )
            self._seen_accessions.add(entry.accession_number)
            if filing is None:
                continue

            decision: Optional[EventGateDecision] = None
            if gate is not None:
                items_label = ", ".join(sorted(filing.item_codes)) or "Unknown"
                title = f"SEC {filing.form} ({filing.filing_date}) Items: {items_label}"
                decision = gate.evaluate(
                    ticker=filing.ticker,
                    title=title,
                    body=filing.excerpt,
                    source_id=filing.accession_number,
                    item_codes=filing.item_codes or None,
                    now=utc_now,
                )
            matches.append((filing, decision))

        return matches

    def watch_loop(
        self,
        *,
        poll_interval_sec: float = 10.0,
        max_iterations: Optional[int] = None,
        gate: Optional[GeminiEventGate] = None,
        on_match: Optional[Callable[[Filing8K, Optional[EventGateDecision]], None]] = None,
        stop_event: Optional[threading.Event] = None,
    ) -> list[tuple[Filing8K, Optional[EventGateDecision]]]:
        """Continuously poll the market-wide 8-K Atom stream until stopped or max_iterations reached."""
        interval = max(1.0, float(poll_interval_sec))
        collected: list[tuple[Filing8K, Optional[EventGateDecision]]] = []
        iteration = 0

        while True:
            if stop_event is not None and stop_event.is_set():
                break
            batch = self.poll_once(gate=gate)
            for filing, decision in batch:
                collected.append((filing, decision))
                if on_match is not None:
                    on_match(filing, decision)

            iteration += 1
            if max_iterations is not None and iteration >= max_iterations:
                break
            if stop_event is not None and stop_event.is_set():
                break
            self.poller.sleep_fn(interval)

        return collected


def evaluate_ticker_8k_black_swan(
    ticker: str,
    *,
    poller: SecEdgar8KPoller,
    gate: GeminiEventGate,
    now: Optional[datetime] = None,
    only_unseen: bool = False,
) -> dict:
    """Adapter returning a `us_watch._event_risk` compatible dict for direct `classify()` gating."""
    triggers: list[str] = []
    flags: list[str] = []
    decisions: list[dict] = []

    try:
        pairs = poller.check_and_evaluate(ticker, gate, only_unseen=only_unseen, now=now)
    except Exception as exc:
        return {
            "halted": False,
            "triggers": [],
            "flags": [f"SEC_POLL_SKIPPED:{type(exc).__name__}"],
            "decisions": [],
        }

    for filing, decision in pairs:
        if decision is None:
            critical = sorted(filing.item_codes & CRITICAL_FALLBACK_ITEMS)
            if critical:
                triggers.append(
                    f"SEC_FALLBACK_BLOCK({filing.accession_number}): "
                    f"{filing.form} Item {','.join(critical)}"
                )
            else:
                flags.append(f"LLM_FALLBACK_UNDECIDED:{filing.accession_number}")
            continue

        decisions.append({
            "accession_number": filing.accession_number,
            "items": sorted(filing.item_codes),
            **decision.to_dict(),
        })
        if decision.hard_block or decision.severity >= 4:
            triggers.append(
                f"LLM_8K_BLOCK({filing.accession_number}): "
                f"[{decision.event_type}|sev={decision.severity}] {decision.reason}"
            )
        elif not decision.quote_verified and not decision.skipped_low_risk:
            flags.append(f"LLM_QUOTE_UNVERIFIED:{filing.accession_number}")

    return {
        "halted": bool(triggers),
        "triggers": list(dict.fromkeys(triggers)),
        "flags": list(dict.fromkeys(flags)),
        "decisions": decisions,
    }

"""Low-cost Gemini API black-swan event gate with SQLite deduplication & daily cost ledger.

Design principles (aligned with Quant Detective constitutional invariants):
- Pure Python standard library by default (runs cleanly under `uv sync --frozen`
  with zero extra third-party dependencies; optional `google-genai` client supported).
- Discrete structured fact extraction at `temperature=0.0` with verbatim quote
  verification (`quote_verified`) rather than unconstrained sentiment scoring.
- Cross-restart SQLite deduplication cache (`event_cache`) and ET trading-day
  token cost ledger (`api_usage_ledger`) with a hard daily USD budget cutoff.
- Fail-safe degradation: timeouts, malformed responses, missing keys, or budget
  exhaustion return `None` so deterministic `us_watch` rules always remain active.
"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any, Callable, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

# Only high-risk Form 8-K item codes warrant outbound LLM inspection.
HIGH_RISK_8K_ITEMS = frozenset({
    "1.01",  # Entry into a Material Definitive Agreement
    "1.02",  # Termination of a Material Definitive Agreement
    "1.03",  # Bankruptcy or Receivership
    "2.02",  # Results of Operations and Financial Condition (Earnings)
    "2.04",  # Triggering Events That Accelerate or Increase a Direct Financial Obligation
    "2.05",  # Costs Associated with Exit or Disposal Activities
    "2.06",  # Material Impairments
    "3.01",  # Notice of Delisting or Failure to Satisfy a Continued Listing Rule
    "4.01",  # Changes in Registrant's Certifying Accountant
    "4.02",  # Non-Reliance on Previously Issued Financial Statements
    "5.02",  # Departure/Election of Directors or Principal Officers
})

ALLOWED_EVENT_TYPES = frozenset({
    "exec_departure",
    "earnings_miss_or_cut",
    "dilution_offering",
    "regulatory_or_fraud",
    "macro_black_swan",
    "neutral_or_positive",
})

MODEL_PRICING_PER_1M_USD: dict[str, dict[str, float]] = {
    "gemini-2.5-flash-lite": {"input": 0.10, "cached_input": 0.01, "output": 0.40},
    "gemini-3.5-flash-lite": {"input": 0.30, "cached_input": 0.03, "output": 2.50},
    "gemini-3.8-flash": {"input": 0.75, "cached_input": 0.075, "output": 3.75},
    "gemini-4-hydrogen": {"input": 1.50, "cached_input": 0.075, "output": 7.50},
    "gemini-4-neon": {"input": 3.00, "cached_input": 0.15, "output": 15.00},
    "gemini-4-carbon": {"input": 4.00, "cached_input": 0.20, "output": 20.00},
}
FALLBACK_PRICING_PER_1M_USD: dict[str, float] = {
    "input": 1.50,
    "cached_input": 0.075,
    "output": 7.50,
}

DEFAULT_MODEL = "gemini-4-hydrogen"
DEFAULT_DB_PATH = ".cache/llm_event_gate.sqlite3"
DEFAULT_DAILY_BUDGET_USD = 1.50
DEFAULT_CACHE_TTL_HOURS = 168.0  # 7 days
GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{2,80}$")
_WS_RE = re.compile(r"\s+")

EVENT_DECISION_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "hard_block": {"type": "BOOLEAN"},
        "event_type": {
            "type": "STRING",
            "enum": sorted(ALLOWED_EVENT_TYPES),
        },
        "severity": {"type": "INTEGER"},
        "confidence": {"type": "NUMBER"},
        "reason": {"type": "STRING"},
        "evidence_quote": {"type": "STRING"},
    },
    "required": [
        "hard_block",
        "event_type",
        "severity",
        "confidence",
        "reason",
        "evidence_quote",
    ],
}

# Transport signature: (prompt, model, response_schema, timeout_sec) -> (raw_json_text, usage_metadata_dict)
TransportFn = Callable[[str, str, dict[str, Any], float], tuple[str, dict[str, Any]]]


def _utc_now(now: Optional[datetime] = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    return now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _et_date_str(now: Optional[datetime] = None) -> str:
    return _utc_now(now).astimezone(ET).date().isoformat()


def _normalize_ws(text: str) -> str:
    return _WS_RE.sub(" ", text or "").strip().lower()


def verify_quote_in_source(quote: str, source_text: str) -> bool:
    """Verify the extracted evidence quote appears verbatim (whitespace-normalized) in source text."""
    norm_quote = _normalize_ws(quote)
    if len(norm_quote) < 6:
        return False
    return norm_quote in _normalize_ws(source_text)


def calculate_token_cost_usd(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cached_input_tokens: int = 0,
    pricing_override: Optional[dict[str, dict[str, float]]] = None,
) -> float:
    """Compute exact USD cost from Gemini usage metadata.

    In Gemini's `usageMetadata`, `promptTokenCount` includes `cachedContentTokenCount`,
    so uncached input tokens are `max(0, input_tokens - cached_input_tokens)`.
    """
    rates = None
    if pricing_override and model in pricing_override:
        rates = pricing_override[model]
    elif model in MODEL_PRICING_PER_1M_USD:
        rates = MODEL_PRICING_PER_1M_USD[model]
    else:
        rates = FALLBACK_PRICING_PER_1M_USD

    total_in = max(0, int(input_tokens))
    cached_in = min(total_in, max(0, int(cached_input_tokens)))
    uncached_in = max(0, total_in - cached_in)
    out_tok = max(0, int(output_tokens))

    in_rate = float(rates.get("input", FALLBACK_PRICING_PER_1M_USD["input"]))
    cached_rate = float(rates.get("cached_input", in_rate * 0.1))
    out_rate = float(rates.get("output", FALLBACK_PRICING_PER_1M_USD["output"]))

    cost = (
        uncached_in * in_rate
        + cached_in * cached_rate
        + out_tok * out_rate
    ) / 1_000_000.0
    return round(cost, 8)


@dataclass(frozen=True)
class EventGateDecision:
    hard_block: bool
    event_type: str
    severity: int
    confidence: float
    reason: str
    evidence_quote: str = ""
    quote_verified: bool = False
    from_cache: bool = False
    skipped_low_risk: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "hard_block": self.hard_block,
            "event_type": self.event_type,
            "severity": self.severity,
            "confidence": self.confidence,
            "reason": self.reason,
            "evidence_quote": self.evidence_quote,
            "quote_verified": self.quote_verified,
            "from_cache": self.from_cache,
            "skipped_low_risk": self.skipped_low_risk,
        }

    @classmethod
    def from_payload(
        cls,
        payload: dict[str, Any],
        *,
        source_text: Optional[str] = None,
        from_cache: bool = False,
        skipped_low_risk: bool = False,
    ) -> "EventGateDecision":
        if not isinstance(payload, dict):
            raise ValueError("LLM decision payload must be a JSON object")

        hard_block = payload.get("hard_block")
        if not isinstance(hard_block, bool):
            raise ValueError("hard_block must be boolean")

        event_type = str(payload.get("event_type") or "").strip()
        if event_type not in ALLOWED_EVENT_TYPES:
            raise ValueError(f"Unsupported event_type: {event_type!r}")

        severity_raw = payload.get("severity")
        if isinstance(severity_raw, bool) or not isinstance(severity_raw, int) or not (0 <= severity_raw <= 5):
            raise ValueError(f"severity must be integer in [0, 5], got {severity_raw!r}")

        conf_raw = payload.get("confidence")
        if isinstance(conf_raw, bool) or not isinstance(conf_raw, (int, float)) or not math.isfinite(conf_raw):
            raise ValueError(f"confidence must be finite float, got {conf_raw!r}")
        confidence = float(conf_raw)
        if not (0.0 <= confidence <= 1.0):
            raise ValueError(f"confidence out of [0.0, 1.0]: {confidence}")

        reason = str(payload.get("reason") or "").strip()[:160]
        if not reason:
            raise ValueError("reason must be non-empty")

        evidence_quote = str(payload.get("evidence_quote") or "").strip()[:240]
        if source_text is not None:
            quote_verified = verify_quote_in_source(evidence_quote, source_text)
        else:
            quote_verified = bool(payload.get("quote_verified", False))

        return cls(
            hard_block=hard_block,
            event_type=event_type,
            severity=severity_raw,
            confidence=round(confidence, 4),
            reason=reason,
            evidence_quote=evidence_quote,
            quote_verified=quote_verified,
            from_cache=from_cache,
            skipped_low_risk=skipped_low_risk,
        )


class EventGateStore:
    """Thread-safe SQLite store for cross-restart deduplication cache and daily API cost ledger."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.is_memory = str(db_path) == ":memory:"
        self.db_path = ":memory:" if self.is_memory else Path(db_path)
        self._lock = threading.Lock()
        self._mem_conn: Optional[sqlite3.Connection] = None

        if self.is_memory:
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            assert isinstance(self.db_path, Path)
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._init_schema()

    @contextlib.contextmanager
    def _connection(self):
        if self.is_memory:
            if self._mem_conn is None:
                raise RuntimeError("EventGateStore memory connection is closed")
            yield self._mem_conn
            self._mem_conn.commit()
        else:
            conn = sqlite3.connect(str(self.db_path), timeout=5.0)
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                yield conn
                conn.commit()
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS event_cache (
                    fingerprint TEXT PRIMARY KEY,
                    ticker TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    model TEXT NOT NULL,
                    decision_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    expires_at_utc TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS api_usage_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    usage_date_et TEXT NOT NULL,
                    ts_utc TEXT NOT NULL,
                    ticker TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL,
                    cached_input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    cost_usd REAL NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    status TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_api_usage_date_et ON api_usage_ledger(usage_date_et)"
            )

    def get_cached_decision(
        self,
        fingerprint: str,
        *,
        now: Optional[datetime] = None,
    ) -> Optional[EventGateDecision]:
        utc_now = _utc_now(now)
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT decision_json, expires_at_utc FROM event_cache WHERE fingerprint = ?",
                (fingerprint,),
            ).fetchone()
            if row is None:
                return None
            decision_json, expires_at_raw = row
            try:
                expires_at = datetime.fromisoformat(expires_at_raw)
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
            except ValueError:
                expires_at = None

            if expires_at is not None and utc_now >= expires_at:
                conn.execute("DELETE FROM event_cache WHERE fingerprint = ?", (fingerprint,))
                return None

        try:
            data = json.loads(decision_json)
            return EventGateDecision.from_payload(data, from_cache=True)
        except (ValueError, TypeError):
            return None

    def put_cached_decision(
        self,
        *,
        fingerprint: str,
        ticker: str,
        source_id: str,
        model: str,
        decision: EventGateDecision,
        ttl_hours: float,
        now: Optional[datetime] = None,
    ) -> None:
        utc_now = _utc_now(now)
        expires_at = utc_now + timedelta(hours=max(0.0, float(ttl_hours)))
        payload = decision.to_dict()
        payload["from_cache"] = False
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                INSERT INTO event_cache (
                    fingerprint, ticker, source_id, model, decision_json, created_at_utc, expires_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    model = excluded.model,
                    decision_json = excluded.decision_json,
                    created_at_utc = excluded.created_at_utc,
                    expires_at_utc = excluded.expires_at_utc
                """,
                (
                    fingerprint,
                    ticker.upper(),
                    source_id,
                    model,
                    json.dumps(payload, ensure_ascii=False, allow_nan=False),
                    utc_now.isoformat(),
                    expires_at.isoformat(),
                ),
            )

    def record_usage(
        self,
        *,
        usage_date_et: str,
        ts_utc: str,
        ticker: str,
        source_id: str,
        fingerprint: str,
        model: str,
        input_tokens: int,
        cached_input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        latency_ms: int,
        status: str,
    ) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                """
                INSERT INTO api_usage_ledger (
                    usage_date_et, ts_utc, ticker, source_id, fingerprint, model,
                    input_tokens, cached_input_tokens, output_tokens, cost_usd, latency_ms, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    usage_date_et,
                    ts_utc,
                    ticker.upper(),
                    source_id,
                    fingerprint,
                    model,
                    max(0, int(input_tokens)),
                    max(0, int(cached_input_tokens)),
                    max(0, int(output_tokens)),
                    float(cost_usd),
                    max(0, int(latency_ms)),
                    status,
                ),
            )

    def get_daily_usage(self, date_et: str) -> dict[str, Any]:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_rows,
                    SUM(CASE WHEN status = 'OK' THEN 1 ELSE 0 END) AS ok_calls,
                    SUM(CASE WHEN status = 'BUDGET_EXCEEDED' THEN 1 ELSE 0 END) AS budget_blocks,
                    SUM(CASE WHEN status = 'ERROR' THEN 1 ELSE 0 END) AS errors,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens,
                    COALESCE(SUM(cached_input_tokens), 0) AS cached_input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens,
                    COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd
                FROM api_usage_ledger
                WHERE usage_date_et = ?
                """,
                (date_et,),
            ).fetchone()

        return {
            "date_et": date_et,
            "total_records": int(row[0] or 0),
            "ok_calls": int(row[1] or 0),
            "budget_blocks": int(row[2] or 0),
            "errors": int(row[3] or 0),
            "input_tokens": int(row[4] or 0),
            "cached_input_tokens": int(row[5] or 0),
            "output_tokens": int(row[6] or 0),
            "total_cost_usd": round(float(row[7] or 0.0), 8),
        }

    def close(self) -> None:
        with self._lock:
            if self._mem_conn is not None:
                self._mem_conn.close()
                self._mem_conn = None

    def __enter__(self) -> "EventGateStore":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class GeminiEventGate:
    """Structured Gemini API event risk gate with SQLite dedup cache & daily budget cutoff."""

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        timeout_ms: int = 4000,
        api_key: Optional[str] = None,
        db_path: Optional[str | Path] = None,
        daily_budget_usd: Optional[float] = None,
        cache_ttl_hours: float = DEFAULT_CACHE_TTL_HOURS,
        pricing_override: Optional[dict[str, dict[str, float]]] = None,
        transport: Optional[TransportFn] = None,
        genai_client: Any = None,
    ) -> None:
        if not _MODEL_NAME_RE.fullmatch(model):
            raise ValueError(f"Invalid Gemini model name: {model!r}")
        self.model = model
        self.timeout_sec = max(0.5, float(timeout_ms) / 1000.0)
        self.cache_ttl_hours = float(cache_ttl_hours)
        self.pricing_override = pricing_override
        self._api_key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip() or None
        self._transport = transport
        self._genai_client = genai_client

        if daily_budget_usd is not None:
            self.daily_budget_usd = float(daily_budget_usd)
        else:
            env_budget = (os.getenv("QD_LLM_DAILY_BUDGET_USD") or "").strip()
            try:
                self.daily_budget_usd = float(env_budget) if env_budget else DEFAULT_DAILY_BUDGET_USD
            except ValueError:
                self.daily_budget_usd = DEFAULT_DAILY_BUDGET_USD

        resolved_db = db_path if db_path is not None else (os.getenv("QD_LLM_GATE_DB_PATH") or DEFAULT_DB_PATH)
        self.store = EventGateStore(resolved_db)

    @staticmethod
    def fingerprint(ticker: str, source_id: str, body: str) -> str:
        raw = f"{ticker.upper().strip()}|{source_id.strip()}|{body[:500]}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _call_rest_api(
        self,
        prompt: str,
        model: str,
        schema: dict[str, Any],
        timeout_sec: float,
    ) -> tuple[str, dict[str, Any]]:
        if not self._api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured")
        url = f"{GEMINI_API_BASE_URL}/{model}:generateContent"
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }
        req = Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key,
            },
        )
        with urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read(2 * 1024 * 1024)
        parsed = json.loads(raw.decode("utf-8"))
        candidates = parsed.get("candidates") or []
        if not candidates:
            raise ValueError("Gemini API returned no candidates")
        parts = ((candidates[0].get("content") or {}).get("parts")) or []
        text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
        if not text:
            raise ValueError("Gemini API returned empty content text")
        usage = parsed.get("usageMetadata") if isinstance(parsed.get("usageMetadata"), dict) else {}
        return text, usage

    def _call_genai_sdk(
        self,
        prompt: str,
        model: str,
        schema: dict[str, Any],
        timeout_sec: float,
    ) -> tuple[str, dict[str, Any]]:
        del timeout_sec
        resp = self._genai_client.models.generate_content(
            model=model,
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": schema,
                "temperature": 0.0,
            },
        )
        text = str(getattr(resp, "text", "") or "").strip()
        if not text:
            raise ValueError("google-genai client returned empty text")
        meta = getattr(resp, "usage_metadata", None)
        usage = {
            "promptTokenCount": int(getattr(meta, "prompt_token_count", 0) or 0),
            "cachedContentTokenCount": int(getattr(meta, "cached_content_token_count", 0) or 0),
            "candidatesTokenCount": int(getattr(meta, "candidates_token_count", 0) or 0),
            "thoughtsTokenCount": int(getattr(meta, "thoughts_token_count", 0) or 0),
        }
        return text, usage

    def _invoke_model(self, prompt: str) -> tuple[str, dict[str, Any]]:
        if self._transport is not None:
            return self._transport(prompt, self.model, EVENT_DECISION_RESPONSE_SCHEMA, self.timeout_sec)
        if self._genai_client is not None:
            return self._call_genai_sdk(prompt, self.model, EVENT_DECISION_RESPONSE_SCHEMA, self.timeout_sec)
        return self._call_rest_api(prompt, self.model, EVENT_DECISION_RESPONSE_SCHEMA, self.timeout_sec)

    def _has_outbound_channel(self) -> bool:
        return self._transport is not None or self._genai_client is not None or bool(self._api_key)

    def get_daily_usage(
        self,
        *,
        date_et: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> dict[str, Any]:
        target_day = date_et or _et_date_str(now)
        summary = self.store.get_daily_usage(target_day)
        spent = summary["total_cost_usd"]
        remaining = max(0.0, round(self.daily_budget_usd - spent, 8))
        summary["budget_usd"] = round(self.daily_budget_usd, 8)
        summary["remaining_usd"] = remaining
        summary["budget_exceeded"] = self.daily_budget_usd <= 0.0 or spent >= self.daily_budget_usd
        return summary

    def evaluate(
        self,
        ticker: str,
        title: str,
        body: str,
        *,
        source_id: str = "",
        item_codes: Optional[set[str] | frozenset[str]] = None,
        now: Optional[datetime] = None,
    ) -> Optional[EventGateDecision]:
        """Evaluate an 8-K or news item with local pre-filtering, SQLite cache, and daily budget cap."""
        if item_codes is not None and not (set(item_codes) & HIGH_RISK_8K_ITEMS):
            return EventGateDecision(
                hard_block=False,
                event_type="neutral_or_positive",
                severity=0,
                confidence=1.0,
                reason="非高危 8-K 条目，本地规则跳过",
                evidence_quote="",
                quote_verified=False,
                from_cache=False,
                skipped_low_risk=True,
            )

        utc_now = _utc_now(now)
        date_et = _et_date_str(utc_now)
        effective_source_id = (source_id or title).strip()
        fp = self.fingerprint(ticker, effective_source_id, body)

        # 1. Cross-restart SQLite cache hit works at $0 even if daily budget is exhausted.
        cached = self.store.get_cached_decision(fp, now=utc_now)
        if cached is not None:
            return cached

        if not self._has_outbound_channel():
            return None

        # 2. Hard daily USD budget cutoff before any outbound call.
        usage_today = self.get_daily_usage(date_et=date_et)
        if usage_today["budget_exceeded"]:
            self.store.record_usage(
                usage_date_et=date_et,
                ts_utc=utc_now.isoformat(),
                ticker=ticker,
                source_id=effective_source_id,
                fingerprint=fp,
                model=self.model,
                input_tokens=0,
                cached_input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                latency_ms=0,
                status="BUDGET_EXCEEDED",
            )
            return None

        snippet = (body or "").strip()[:6000]
        source_window = f"{title}\n{snippet}"
        prompt = (
            f"You are a strict U.S. equities short-term risk gate officer evaluating {ticker.upper()}.\n"
            "Extract discrete downside risk facts only (no speculative price forecasts).\n"
            "Set hard_block=true for sudden CEO/CFO/auditor departure, accounting non-reliance/restatement, "
            "dilutive offering/convertible notes, SEC/DOJ investigation, guidance cut, delisting notice, "
            "major customer loss, or severe export-control/tariff shock.\n"
            "Copy one verbatim short phrase (6-240 chars) from the source text into evidence_quote.\n"
            f"Title: {title}\n"
            f"Excerpt:\n{snippet}"
        )

        t0 = time.monotonic()
        try:
            raw_json, usage_meta = self._invoke_model(prompt)
            latency_ms = int((time.monotonic() - t0) * 1000)

            in_tok = int(usage_meta.get("promptTokenCount", 0) or 0)
            cached_tok = int(usage_meta.get("cachedContentTokenCount", 0) or 0)
            out_tok = int(usage_meta.get("candidatesTokenCount", 0) or 0) + int(
                usage_meta.get("thoughtsTokenCount", 0) or 0
            )
            cost_usd = calculate_token_cost_usd(
                self.model,
                input_tokens=in_tok,
                cached_input_tokens=cached_tok,
                output_tokens=out_tok,
                pricing_override=self.pricing_override,
            )

            parsed = json.loads(raw_json)
            decision = EventGateDecision.from_payload(
                parsed,
                source_text=source_window,
                from_cache=False,
            )

            self.store.record_usage(
                usage_date_et=date_et,
                ts_utc=utc_now.isoformat(),
                ticker=ticker,
                source_id=effective_source_id,
                fingerprint=fp,
                model=self.model,
                input_tokens=in_tok,
                cached_input_tokens=cached_tok,
                output_tokens=out_tok,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
                status="OK",
            )
            if self.cache_ttl_hours > 0:
                self.store.put_cached_decision(
                    fingerprint=fp,
                    ticker=ticker,
                    source_id=effective_source_id,
                    model=self.model,
                    decision=decision,
                    ttl_hours=self.cache_ttl_hours,
                    now=utc_now,
                )
            return decision
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, TypeError, KeyError, RuntimeError):
            latency_ms = int((time.monotonic() - t0) * 1000)
            self.store.record_usage(
                usage_date_et=date_et,
                ts_utc=utc_now.isoformat(),
                ticker=ticker,
                source_id=effective_source_id,
                fingerprint=fp,
                model=self.model,
                input_tokens=0,
                cached_input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                latency_ms=latency_ms,
                status="ERROR",
            )
            return None

    def close(self) -> None:
        self.store.close()

    def __enter__(self) -> "GeminiEventGate":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

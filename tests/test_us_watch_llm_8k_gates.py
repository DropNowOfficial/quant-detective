"""Offline regression tests for GeminiEventGate, SecEdgar8KPoller, and SecEdgar8KAtomMonitor.

Covers:
1. Low-risk 8-K pre-filtering ($0 zero-call skip) vs. high-risk evaluation.
2. SQLite cross-restart persistent deduplication cache, TTL expiration, and zero ResourceWarnings.
3. Exact Gemini token cost accounting, ET daily ledger isolation, and daily USD budget hard-stop.
4. Verbatim quote verification (`quote_verified`) against LLM hallucinations.
5. SEC EDGAR User-Agent enforcement, host allowlist, CIK caching, metadata pre-filtering,
   iXBRL cleaning + smart Item excerpting, and Time-Machine anti-leakage rejection.
6. Market-wide real-time 8-K Atom stream listener (watchlist filtering, summary pre-filter,
   index.json primary doc resolution, dedup across ticks, bounded `watch_loop`).
7. Fail-safe timeout fallback and end-to-end integration with `market_data.us_watch.classify`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
import warnings

from market_data import us_watch
from market_data.llm_event_gate import (
    DEFAULT_MODEL,
    EventGateDecision,
    GeminiEventGate,
    calculate_token_cost_usd,
)
from market_data.sec_edgar_8k import (
    SEC_TICKERS_URL,
    SecEdgar8KAtomMonitor,
    SecEdgar8KPoller,
    clean_sec_html,
    evaluate_ticker_8k_black_swan,
    extract_smart_excerpt,
    parse_edgar_8k_atom_feed,
)


def _sample_daily():
    return {
        "previous_session_date": "2026-11-16",
        "prior_close": 100.0,
        "high_20d": 104.0,
        "ma5": 100.0,
        "ma5_slope_1d": 0.6,
        "ma5_3point_slope": 0.4,
        "ma10": 98.0,
        "ma10_direction": "UP",
        "ma20": 96.0,
        "ma20_direction": "UP",
        "atr5": 2.0,
        "atr_pct": 2.0,
    }


def _sample_intra():
    return {
        "quote_validity": {"eligible": True, "rejection_reasons": []},
        "confirmation_validity": {"eligible": True, "rejection_reasons": []},
        "current_price": 100.2,
        "current_session": "RTH",
        "change_pct": 0.8,
        "premarket_change_pct": None,
        "open_gap_pct": 0.4,
        "move_from_rth_open_pct": 0.4,
        "rth_open": 99.8,
        "rth_high": 100.35,
        "rth_low": 99.6,
        "rth_vwap_approx": 100.0,
        "price_vs_vwap_pct": 0.2,
        "price_vs_vwap_atr": 0.10,
        "two_completed_5m_above_vwap_and_ma5": True,
        "d5_atr": 0.10,
        "same_time_rvol": 1.25,
        "same_time_rvol_samples": 20,
        "invalidation_level": 99.1,
        "stop_distance_pct": 1.0978,
        "max_weight_pct": 10.0,
    }


class LlmEventGateTest(unittest.TestCase):
    def test_low_risk_item_prefilter_skips_llm_at_zero_cost(self):
        calls = []

        def fake_transport(prompt, model, schema, timeout_sec):
            calls.append(prompt)
            raise AssertionError("Transport must not be called for low-risk items")

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "gate.sqlite3"
            with GeminiEventGate(db_path=db, transport=fake_transport) as gate:
                self.assertEqual(gate.model, "gemini-4-hydrogen")
                self.assertEqual(DEFAULT_MODEL, "gemini-4-hydrogen")
                decision = gate.evaluate(
                    "NVDA",
                    "Routine 8-K",
                    "Item 7.01 Regulation FD investor presentation slides.",
                    source_id="0001045810-26-000010",
                    item_codes={"7.01", "9.01"},
                )
                self.assertIsNotNone(decision)
                assert decision is not None
                self.assertFalse(decision.hard_block)
                self.assertTrue(decision.skipped_low_risk)
                self.assertEqual(decision.severity, 0)
                self.assertEqual(len(calls), 0)
                self.assertEqual(gate.get_daily_usage()["total_cost_usd"], 0.0)

    def test_sqlite_cross_restart_dedup_cache_ttl_and_zero_resource_warnings(self):
        now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)
        call_count = {"n": 0}

        def fake_transport(prompt, model, schema, timeout_sec):
            call_count["n"] += 1
            payload = {
                "hard_block": True,
                "event_type": "exec_departure",
                "severity": 5,
                "confidence": 0.96,
                "reason": "CFO resigned effective immediately due to accounting review",
                "evidence_quote": "Chief Financial Officer resigned effective immediately",
            }
            usage = {
                "promptTokenCount": 2000,
                "cachedContentTokenCount": 500,
                "candidatesTokenCount": 120,
            }
            return json.dumps(payload), usage

        body = (
            "Item 5.02 Departure of Directors or Certain Officers. "
            "On December 6, 2026, the Chief Financial Officer resigned effective immediately."
        )

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "gate.sqlite3"
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ResourceWarning)

                # First process writes to SQLite
                with GeminiEventGate(
                    model="gemini-3.5-flash-lite",
                    db_path=db,
                    cache_ttl_hours=24.0,
                    transport=fake_transport,
                ) as gate1:
                    d1 = gate1.evaluate(
                        "SMCI",
                        "SEC 8-K Item 5.02",
                        body,
                        source_id="0001375365-26-000111",
                        item_codes={"5.02"},
                        now=now,
                    )
                    self.assertIsNotNone(d1)
                    assert d1 is not None
                    self.assertTrue(d1.hard_block)
                    self.assertTrue(d1.quote_verified)
                    self.assertFalse(d1.from_cache)

                # Simulated process restart: fresh gate instance pointed at same SQLite file
                with GeminiEventGate(
                    model="gemini-3.5-flash-lite",
                    db_path=db,
                    cache_ttl_hours=24.0,
                    transport=fake_transport,
                ) as gate2:
                    d2 = gate2.evaluate(
                        "SMCI",
                        "SEC 8-K Item 5.02",
                        body,
                        source_id="0001375365-26-000111",
                        item_codes={"5.02"},
                        now=now + timedelta(hours=2),
                    )
                    self.assertIsNotNone(d2)
                    assert d2 is not None
                    self.assertTrue(d2.from_cache)
                    self.assertTrue(d2.hard_block)
                    self.assertTrue(d2.quote_verified)
                    self.assertEqual(call_count["n"], 1)

                    # After TTL expires (> 24h), must re-invoke transport
                    d3 = gate2.evaluate(
                        "SMCI",
                        "SEC 8-K Item 5.02",
                        body,
                        source_id="0001375365-26-000111",
                        item_codes={"5.02"},
                        now=now + timedelta(hours=25),
                    )
                    self.assertIsNotNone(d3)
                    assert d3 is not None
                    self.assertFalse(d3.from_cache)
                    self.assertEqual(call_count["n"], 2)

                resource_warnings = [w for w in caught if issubclass(w.category, ResourceWarning)]
                self.assertEqual(resource_warnings, [])

    def test_daily_token_cost_ledger_and_hard_budget_cutoff(self):
        # Verify exact pricing formula with cached tokens:
        # 1500 uncached @ $0.30/1M = $0.00045; 500 cached @ $0.03/1M = $0.000015; 200 out @ $2.50/1M = $0.00050
        expected_cost = round(0.00045 + 0.000015 + 0.00050, 8)
        self.assertAlmostEqual(
            calculate_token_cost_usd(
                "gemini-3.5-flash-lite",
                input_tokens=2000,
                cached_input_tokens=500,
                output_tokens=200,
            ),
            expected_cost,
            places=8,
        )
        # Verify Gemini 4 pricing entries (Hydrogen, Neon, Carbon)
        self.assertAlmostEqual(
            calculate_token_cost_usd(
                "gemini-4-hydrogen",
                input_tokens=2000,
                cached_input_tokens=500,
                output_tokens=200,
            ),
            round(0.00225 + 0.0000375 + 0.0015, 8),
            places=8,
        )
        self.assertAlmostEqual(
            calculate_token_cost_usd(
                "gemini-4-neon",
                input_tokens=1_000_000,
                cached_input_tokens=0,
                output_tokens=1_000_000,
            ),
            18.0,
            places=8,
        )
        self.assertAlmostEqual(
            calculate_token_cost_usd(
                "gemini-4-carbon",
                input_tokens=1_000_000,
                cached_input_tokens=0,
                output_tokens=1_000_000,
            ),
            24.0,
            places=8,
        )

        day1 = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
        day2 = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
        calls = {"n": 0}

        def fake_transport(prompt, model, schema, timeout_sec):
            calls["n"] += 1
            payload = {
                "hard_block": False,
                "event_type": "neutral_or_positive",
                "severity": 1,
                "confidence": 0.85,
                "reason": "Routine compensation update",
                "evidence_quote": "not actually in filing text",
            }
            usage = {
                "promptTokenCount": 2000,
                "cachedContentTokenCount": 500,
                "candidatesTokenCount": 150,
                "thoughtsTokenCount": 50,
            }
            return json.dumps(payload), usage

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "budget.sqlite3"
            # Tight daily budget allows exactly 1 call ($0.000965 > $0.0009 cap after 1st call)
            with GeminiEventGate(
                model="gemini-3.5-flash-lite",
                db_path=db,
                daily_budget_usd=0.0009,
                transport=fake_transport,
            ) as gate:
                d1 = gate.evaluate(
                    "AVGO",
                    "8-K 5.02",
                    "Item 5.02 Annual RSU grant approved by board.",
                    source_id="acc-1",
                    item_codes={"5.02"},
                    now=day1,
                )
                self.assertIsNotNone(d1)
                assert d1 is not None
                # Hallucinated quote must be flagged as unverified
                self.assertFalse(d1.quote_verified)
                self.assertEqual(calls["n"], 1)

                usage_day1 = gate.get_daily_usage(now=day1)
                self.assertTrue(usage_day1["budget_exceeded"])
                self.assertAlmostEqual(usage_day1["total_cost_usd"], expected_cost, places=8)

                # New uncached filing on same ET day is blocked by hard budget cap (returns None)
                d2 = gate.evaluate(
                    "AMD",
                    "8-K 5.02",
                    "Item 5.02 New board member appointed.",
                    source_id="acc-2",
                    item_codes={"5.02"},
                    now=day1 + timedelta(minutes=5),
                )
                self.assertIsNone(d2)
                self.assertEqual(calls["n"], 1)
                self.assertEqual(gate.get_daily_usage(now=day1)["budget_blocks"], 1)

                # Cached first filing still succeeds even while daily budget is exhausted!
                d1_cached = gate.evaluate(
                    "AVGO",
                    "8-K 5.02",
                    "Item 5.02 Annual RSU grant approved by board.",
                    source_id="acc-1",
                    item_codes={"5.02"},
                    now=day1 + timedelta(minutes=10),
                )
                self.assertIsNotNone(d1_cached)
                assert d1_cached is not None
                self.assertTrue(d1_cached.from_cache)

                # Next ET trading day resets budget automatically
                d3 = gate.evaluate(
                    "AMD",
                    "8-K 5.02",
                    "Item 5.02 New board member appointed.",
                    source_id="acc-2",
                    item_codes={"5.02"},
                    now=day2,
                )
                self.assertIsNotNone(d3)
                self.assertEqual(calls["n"], 2)


class SecEdgar8KAndAtomMonitorTest(unittest.TestCase):
    def test_user_agent_validation_and_host_allowlist(self):
        with self.assertRaises(ValueError):
            SecEdgar8KPoller(user_agent="NoEmailUserAgent")

        with tempfile.TemporaryDirectory() as tmp:
            poller = SecEdgar8KPoller(
                user_agent="QuantDetective dev@example.com",
                ticker_cache_path=Path(tmp) / "tickers.json",
                http_get=lambda url, headers, timeout: "{}",
                sleep_fn=lambda _: None,
            )
            with self.assertRaises(ValueError):
                poller.fetch_text("https://evil.example.com/submissions/CIK0001045810.json")

    def test_ixbrl_cleaning_smart_excerpt_and_time_machine_filtering(self):
        boilerplate = "UNITED STATES SECURITIES AND EXCHANGE COMMISSION COVER PAGE " * 150
        raw_html = (
            "<html><head><style>.x{color:red}</style></head><body>"
            "<ix:header><ix:hidden>HIDDEN_XBRL_NOISE_999999</ix:hidden></ix:header>"
            f"<p>{boilerplate}</p>"
            "<div>Item 5.02 Departure of Directors or Certain Officers. "
            "Effective immediately, the Chief Financial Officer stepped down pending internal review.</div>"
            "</body></html>"
        )
        cleaned = clean_sec_html(raw_html)
        self.assertNotIn("HIDDEN_XBRL_NOISE_999999", cleaned)
        self.assertNotIn("color:red", cleaned)

        excerpt = extract_smart_excerpt(cleaned, {"5.02"}, max_chars=400)
        self.assertIn("Item 5.02", excerpt)
        self.assertIn("Chief Financial Officer stepped down", excerpt)
        self.assertLessEqual(len(excerpt), 400)

        now = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)
        requested_urls: list[str] = []

        tickers_payload = json.dumps({"0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"}})
        submissions_payload = json.dumps({
            "filings": {
                "recent": {
                    "form": ["8-K", "8-K", "8-K"],
                    "accessionNumber": [
                        "0001045810-26-000999",  # Future filing -> must be rejected
                        "0001045810-26-000888",  # Routine Item 8.01 -> must skip download
                        "0001045810-26-000777",  # High-risk Item 5.02 -> must download
                    ],
                    "filingDate": ["2026-12-07", "2026-12-06", "2026-12-06"],
                    "acceptanceDateTime": [
                        "2026-12-07T18:00:00.000Z",
                        "2026-12-06T14:00:00.000Z",
                        "2026-12-06T13:30:00.000Z",
                    ],
                    "items": [["4.02"], ["8.01", "9.01"], ["5.02"]],
                    "primaryDocument": ["future.htm", "routine.htm", "nvda-8k.htm"],
                }
            }
        })

        def fake_http_get(url, headers, timeout):
            self.assertIn("@", headers["User-Agent"])
            requested_urls.append(url)
            if url == SEC_TICKERS_URL:
                return tickers_payload
            if url.endswith("CIK0001045810.json"):
                return submissions_payload
            if url.endswith("nvda-8k.htm"):
                return raw_html
            raise AssertionError(f"Unexpected URL downloaded: {url}")

        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "tickers.json"
            poller = SecEdgar8KPoller(
                user_agent="QuantDetective dev@example.com",
                lookback_hours=24.0,
                ticker_cache_path=cache_file,
                http_get=fake_http_get,
                sleep_fn=lambda _: None,
            )
            filings = poller.fetch_recent_high_risk_8k("NVDA", now=now)
            self.assertEqual(len(filings), 1)
            self.assertEqual(filings[0].accession_number, "0001045810-26-000777")
            self.assertIn("5.02", filings[0].item_codes)
            self.assertFalse(any(u.endswith("routine.htm") or u.endswith("future.htm") for u in requested_urls))

            # Second poller reuses on-disk CIK cache without hitting company_tickers.json
            poller2 = SecEdgar8KPoller(
                user_agent="QuantDetective dev@example.com",
                ticker_cache_path=cache_file,
                http_get=lambda url, h, t: (_ for _ in ()).throw(AssertionError("Should hit disk CIK cache")),
                sleep_fn=lambda _: None,
            )
            self.assertEqual(poller2.resolve_cik("NVDA", now=now), "0001045810")

    def test_market_wide_atom_monitor_watchlist_filtering_and_watch_loop(self):
        now = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)
        atom_xml = """<?xml version="1.0" encoding="ISO-8859-1"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <title>Latest Filings - Mon, 06 Dec 2026</title>
          <entry>
            <title>8-K - RANDOM CORP (0009999999) (Filer)</title>
            <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/9999999/000999999926000001/0009999999-26-000001-index.htm"/>
            <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-12-06 &lt;b&gt;AccNo:&lt;/b&gt; 0009999999-26-000001 &lt;br&gt;Item 4.02: Non-Reliance</summary>
            <updated>2026-12-06T10:50:00-05:00</updated>
            <id>urn:tag:sec.gov,2008:accession-number=0009999999-26-000001</id>
          </entry>
          <entry>
            <title>8-K - NVIDIA CORP (0001045810) (Filer)</title>
            <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1045810/000104581026000011/0001045810-26-000011-index.htm"/>
            <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-12-06 &lt;br&gt;Item 7.01: Regulation FD Disclosure</summary>
            <updated>2026-12-06T10:55:00-05:00</updated>
            <id>urn:tag:sec.gov,2008:accession-number=0001045810-26-000011</id>
          </entry>
          <entry>
            <title>8-K - SUPER MICRO COMPUTER, INC. (0001375365) (Filer)</title>
            <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1375365/000137536526000222/0001375365-26-000222-index.htm"/>
            <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-12-06 &lt;br&gt;Item 4.01: Changes in Registrant's Certifying Accountant</summary>
            <updated>2026-12-06T10:58:00-05:00</updated>
            <id>urn:tag:sec.gov,2008:accession-number=0001375365-26-000222</id>
          </entry>
          <entry>
            <title>8-K - SUPER MICRO COMPUTER, INC. (0001375365) (Filer)</title>
            <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1375365/000137536526000333/0001375365-26-000333-index.htm"/>
            <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-12-07 &lt;br&gt;Item 4.02: Future Filing Leak</summary>
            <updated>2026-12-07T10:58:00-05:00</updated>
            <id>urn:tag:sec.gov,2008:accession-number=0001375365-26-000333</id>
          </entry>
        </feed>
        """

        parsed_entries = parse_edgar_8k_atom_feed(atom_xml, now=now)
        # Future-dated 0001375365-26-000333 must be excluded
        self.assertEqual(len(parsed_entries), 3)

        index_json = json.dumps({
            "directory": {
                "item": [
                    {"name": "0001375365-26-000222-index.htm"},
                    {"name": "ex99-1.htm"},
                    {"name": "smci-20261206-8k.htm"},
                ]
            }
        })
        smci_html = (
            "<html><body><p>Item 4.01 Changes in Registrant's Certifying Accountant. "
            "Ernst &amp; Young LLP resigned as independent registered public accounting firm.</p></body></html>"
        )
        urls_hit: list[str] = []

        def fake_http_get(url, headers, timeout):
            urls_hit.append(url)
            if "action=getcurrent" in url:
                return atom_xml
            if url.endswith("/index.json"):
                return index_json
            if url.endswith("/smci-20261206-8k.htm"):
                return smci_html
            raise AssertionError(f"Unexpected URL: {url}")

        def fake_llm(prompt, model, schema, timeout_sec):
            return (
                json.dumps({
                    "hard_block": True,
                    "event_type": "regulatory_or_fraud",
                    "severity": 5,
                    "confidence": 0.99,
                    "reason": "Independent auditor resigned",
                    "evidence_quote": "resigned as independent registered public accounting firm",
                }),
                {"promptTokenCount": 500, "cachedContentTokenCount": 0, "candidatesTokenCount": 60},
            )

        with tempfile.TemporaryDirectory() as tmp:
            poller = SecEdgar8KPoller(
                user_agent="QuantDetective dev@example.com",
                ticker_cache_path=Path(tmp) / "tickers.json",
                static_cik_map={"NVDA": "0001045810", "SMCI": "0001375365"},
                http_get=fake_http_get,
                sleep_fn=lambda _: None,
                clock=lambda: now,
            )
            monitor = SecEdgar8KAtomMonitor(
                poller,
                watchlist_tickers=["NVDA", "SMCI"],
                feed_count=40,
                max_age_hours=24.0,
            )
            seen_callbacks: list[str] = []
            with GeminiEventGate(db_path=Path(tmp) / "atom.sqlite3", transport=fake_llm) as gate:
                matches = monitor.watch_loop(
                    poll_interval_sec=10.0,
                    max_iterations=2,
                    gate=gate,
                    on_match=lambda f, d: seen_callbacks.append(f.accession_number),
                )

            # Only SMCI Item 4.01 matched; non-watchlist RANDOM CORP & NVDA routine 7.01 never downloaded
            self.assertEqual(len(matches), 1)
            self.assertEqual(seen_callbacks, ["0001375365-26-000222"])
            filing, decision = matches[0]
            self.assertEqual(filing.ticker, "SMCI")
            self.assertIsNotNone(decision)
            assert decision is not None
            self.assertTrue(decision.hard_block)
            self.assertTrue(decision.quote_verified)
            # Second watch_loop tick deduplicated the accession without re-downloading archive
            self.assertEqual(sum(1 for u in urls_hit if u.endswith("smci-20261206-8k.htm")), 1)

    def test_timeout_deterministic_fallback_and_us_watch_classify_integration(self):
        now = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)
        sub_json = json.dumps({
            "filings": {
                "recent": {
                    "form": ["8-K"],
                    "accessionNumber": ["0001375365-26-000555"],
                    "filingDate": ["2026-12-06"],
                    "acceptanceDateTime": ["2026-12-06T14:30:00.000Z"],
                    "items": [["4.02"]],
                    "primaryDocument": ["restatement-8k.htm"],
                }
            }
        })
        doc_html = (
            "<html><body><p>Item 4.02 Non-Reliance on Previously Issued Financial Statements. "
            "Audit committee concluded prior financial statements should no longer be relied upon.</p></body></html>"
        )

        def fake_http_get(url, headers, timeout):
            if url.endswith("CIK0001375365.json"):
                return sub_json
            if url.endswith("restatement-8k.htm"):
                return doc_html
            raise AssertionError(f"Unexpected URL: {url}")

        def timeout_transport(prompt, model, schema, timeout_sec):
            raise TimeoutError("Gemini API timed out")

        with tempfile.TemporaryDirectory() as tmp:
            poller = SecEdgar8KPoller(
                user_agent="QuantDetective dev@example.com",
                ticker_cache_path=Path(tmp) / "tickers.json",
                static_cik_map={"SMCI": us_watch.SEC_CIKS["SMCI"]},
                http_get=fake_http_get,
                sleep_fn=lambda _: None,
                clock=lambda: now,
            )
            with GeminiEventGate(db_path=Path(tmp) / "fallback.sqlite3", transport=timeout_transport) as gate:
                event_risk = evaluate_ticker_8k_black_swan("SMCI", poller=poller, gate=gate, now=now)
                self.assertTrue(event_risk["halted"])
                self.assertTrue(any("SEC_FALLBACK_BLOCK" in t and "4.02" in t for t in event_risk["triggers"]))
                self.assertEqual(gate.get_daily_usage(now=now)["errors"], 1)

                # Feed directly into us_watch.classify(): ENTRY_CONFIRMED must downgrade to EVENT_BLACKOUT
                baseline = us_watch.classify(_sample_daily(), _sample_intra(), qqq_change=0.2)
                self.assertEqual(baseline["state"], "ENTRY_CONFIRMED")

                gated = us_watch.classify(
                    _sample_daily(),
                    _sample_intra(),
                    qqq_change=0.2,
                    event_risk=event_risk,
                )
                self.assertEqual(gated["state"], "EVENT_BLACKOUT")
                self.assertIn("SEC_FALLBACK_BLOCK", gated["reason"])


if __name__ == "__main__":
    unittest.main()

"""Regression tests for market_data.us_watch risk gates and anti-self-delusion controls.

Covers:
1. SEC 8-K black-swan tiering (4.01/4.02/1.02/1.03/3.01 hard blackout, Item 2.02 24h earnings
   window, Item 5.02 routine-filing de-noising vs. executive/adverse-tape blackout, and
   Time-Machine anti-leakage rejection of future timestamps).
2. Objective price-volume downside volatility shock circuit breaker (catching unmodeled
   tariff, export-control, or order-cut selloffs when news regexes miss).
3. Session VWAP support confirmation, extended-hours safety, and LEADER_FADED restoration.
4. Dual-layer regime gate: NQ=F <= -1.5% crash gate + cross-sectional watchlist cohort breadth
   collapse gate, plus strict counter-trend resilience checks.
5. Structural invalidation stop (`invalidation_level`), volatility-scaled position cap
   (`max_weight_pct`), declining-MA20 overhead reward-to-risk filter, and JSONL counterfactual
   signal audit ledger (`signal_ledger.jsonl`).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from market_data import us_watch
from market_data.quote_validity import refresh_intraday

ET = ZoneInfo("America/New_York")
ALLOWED_ALERT_STATES = frozenset({
    "ENTRY_ARMED",
    "ENTRY_CONFIRMED",
    "LEADER_WATCH",
    "LEADER_HOT_NO_CHASE",
})


def _daily(
    *,
    ma5=100.0,
    atr5=2.0,
    prior_close=100.0,
    high_20d=104.0,
    ma20=96.0,
    ma20_direction="UP",
    slope_1d=0.6,
    slope_3p=0.4,
):
    return {
        "previous_session_date": "2026-11-16",
        "prior_close": prior_close,
        "high_20d": high_20d,
        "ma5": ma5,
        "ma5_slope_1d": slope_1d,
        "ma5_3point_slope": slope_3p,
        "ma10": 98.0,
        "ma10_direction": "UP",
        "ma20": ma20,
        "ma20_direction": ma20_direction,
        "atr5": atr5,
        "atr_pct": atr5 / prior_close * 100.0,
    }


def _intra(**overrides):
    base = {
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
        "two_completed_5m_above_vwap_and_ma5": False,
        "d5_atr": 0.10,
        "same_time_rvol": 1.1,
        "same_time_rvol_samples": 20,
        "invalidation_level": 99.1,
        "stop_distance_pct": 1.0978,
        "max_weight_pct": 10.0,
    }
    base.update(overrides)
    return base


class UsWatchRiskGatesTest(unittest.TestCase):
    def setUp(self):
        us_watch._DAILY_CACHE.clear()
        us_watch._NEWS_CACHE.clear()
        us_watch._SEC_CACHE.clear()
        us_watch._VOLUME_PROFILE_CACHE.clear()

    def test_upstream_confirmed_missing_rvol_and_green_extended_hours_compatibility(self):
        daily = _daily()
        confirmed = _intra(two_completed_5m_above_vwap_and_ma5=True, same_time_rvol=1.25)
        self.assertEqual(us_watch.classify(daily, confirmed, qqq_change=0.1)["state"], "ENTRY_CONFIRMED")

        missing_rvol = _intra(
            two_completed_5m_above_vwap_and_ma5=True,
            same_time_rvol=None,
            change_pct=1.0,
            d5_atr=0.05,
        )
        self.assertEqual(us_watch.classify(daily, missing_rvol, qqq_change=0.1)["state"], "ENTRY_ARMED")

        for session in ("PRE", "POST"):
            green_ext = _intra(
                current_session=session,
                current_price=101.0,
                change_pct=1.0,
                rth_open=None,
                rth_high=None,
                rth_low=None,
                rth_vwap_approx=None,
                price_vs_vwap_pct=None,
                price_vs_vwap_atr=None,
                same_time_rvol=None,
                confirmation_validity={"eligible": False, "rejection_reasons": ["NOT_RTH"]},
                d5_atr=0.20,
            )
            self.assertEqual(
                us_watch.classify(_daily(ma5=100.5, atr5=2.5), green_ext, qqq_change=0.2)["state"],
                "ENTRY_ARMED",
            )

    def test_vwap_and_anti_falling_knife_gates_block_red_premarket_and_weak_rth(self):
        # Issue #110: red premarket drift without RTH VWAP must not arm long entry
        meta_pre = _intra(
            current_session="PRE",
            current_price=600.4,
            change_pct=-1.57,
            premarket_change_pct=-1.57,
            rth_open=None,
            rth_high=None,
            rth_low=None,
            rth_vwap_approx=None,
            price_vs_vwap_pct=None,
            price_vs_vwap_atr=None,
            same_time_rvol=None,
            confirmation_validity={"eligible": False, "rejection_reasons": ["NOT_RTH"]},
            d5_atr=-0.13,
        )
        self.assertEqual(
            us_watch.classify(_daily(ma5=602.0, atr5=12.0, prior_close=610.0), meta_pre, qqq_change=-0.4)["state"],
            "WATCH",
        )

        # Issue #96: RTH below VWAP + >2% drop (HPE) and dead RVOL < 0.6 (STX)
        hpe_daily = _daily(ma5=48.10, atr5=2.20, prior_close=50.16)
        hpe = _intra(
            current_price=47.43,
            change_pct=-5.44,
            rth_open=48.80,
            rth_high=48.90,
            rth_low=47.30,
            rth_vwap_approx=48.04,
            price_vs_vwap_pct=us_watch._pct(47.43, 48.04),
            price_vs_vwap_atr=(47.43 - 48.04) / 2.20,
            d5_atr=(47.43 - 48.10) / 2.20,
            same_time_rvol=0.95,
        )
        self.assertEqual(us_watch.classify(hpe_daily, hpe, qqq_change=-0.8)["state"], "WATCH")

        low_rvol = _intra(same_time_rvol=0.51, change_pct=0.3, d5_atr=0.12)
        self.assertEqual(us_watch.classify(_daily(), low_rvol, qqq_change=0.0)["state"], "WATCH")

    def test_leader_faded_catches_intraday_reversal_while_preserving_tight_vwap_flag(self):
        # Issue #99: AAOI open gap +6.57% -> reversed to -2.39% below VWAP
        aaoi_daily = _daily(ma5=42.0, atr5=3.2, prior_close=45.16)
        aaoi = _intra(
            current_price=44.08,
            change_pct=-2.39,
            open_gap_pct=6.57,
            move_from_rth_open_pct=-8.41,
            rth_open=48.13,
            rth_high=48.20,
            rth_low=43.90,
            rth_vwap_approx=45.42,
            price_vs_vwap_pct=us_watch._pct(44.08, 45.42),
            price_vs_vwap_atr=(44.08 - 45.42) / 3.2,
            d5_atr=(44.08 - 42.0) / 3.2,
            same_time_rvol=1.1,
        )
        res = us_watch.classify(aaoi_daily, aaoi, qqq_change=-3.03)
        self.assertEqual(res["state"], "LEADER_FADED")
        self.assertNotIn(res["state"], ALLOWED_ALERT_STATES)

        # True strong leader consolidating at -0.04 ATR near VWAP remains LEADER_HOT_NO_CHASE
        bull_flag = _intra(
            current_price=102.0,
            change_pct=3.5,
            open_gap_pct=3.2,
            move_from_rth_open_pct=0.3,
            rth_open=101.7,
            rth_high=102.3,
            rth_low=101.5,
            rth_vwap_approx=102.08,
            price_vs_vwap_pct=us_watch._pct(102.0, 102.08),
            price_vs_vwap_atr=(102.0 - 102.08) / 2.0,
            d5_atr=1.0,
            same_time_rvol=1.9,
        )
        self.assertEqual(us_watch.classify(_daily(), bull_flag, qqq_change=0.5)["state"], "LEADER_HOT_NO_CHASE")

    def test_sec_8k_hard_items_401_102_vs_routine_502_denoising_and_time_machine(self):
        now = datetime(2026, 11, 13, 15, 0, tzinfo=timezone.utc)

        # Item 4.01 (auditor resignation) & Item 1.02 (contract termination) hard-halt unconditionally
        def mock_sec_401(url):
            return {
                "data": {
                    "filings": {
                        "recent": {
                            "form": ["8-K", "8-K"],
                            "acceptanceDateTime": [
                                "2026-11-12T21:15:00.000Z",
                                "2026-11-14T21:15:00.000Z",  # future filing -> ignored
                            ],
                            "items": [["4.01"], ["1.03"]],
                            "primaryDocDescription": ["FORM 8-K", "FUTURE"],
                        }
                    }
                }
            }

        sec_401 = us_watch._sec_8k_events("SMCI", now, sec_fetcher=mock_sec_401)
        self.assertEqual(len(sec_401["triggers"]), 1)
        self.assertIn("Item 4.01", sec_401["triggers"][0])

        # Routine Item 5.02 (board committee / RSU plan) on a calm green day does NOT trigger blackout
        def mock_routine_502(url):
            return {
                "data": {
                    "filings": {
                        "recent": {
                            "form": ["8-K"],
                            "acceptanceDateTime": ["2026-11-12T21:30:00.000Z"],
                            "items": [["5.02", "9.01"]],
                            "primaryDocDescription": ["COMPENSATORY ARRANGEMENTS"],
                        }
                    }
                }
            }

        sec_routine = us_watch._sec_8k_events("AVGO", now, sec_fetcher=mock_routine_502)
        self.assertEqual(sec_routine["triggers"], [])
        self.assertEqual(len(sec_routine["routine_502"]), 1)

        calm_risk = us_watch._event_risk(
            "AVGO",
            now=now,
            daily=_daily(),
            intra=_intra(change_pct=0.6, same_time_rvol=0.95, price_vs_vwap_atr=0.12),
            sec_payload=sec_routine,
        )
        self.assertFalse(calm_risk["halted"])
        self.assertIn("8K_502_ROUTINE_CHECK", calm_risk["flags"])

        # Same Item 5.02 paired with adverse market reaction OR CEO shock headline halts immediately
        adverse_risk = us_watch._event_risk(
            "NVDA",
            now=now,
            daily=_daily(),
            intra=_intra(change_pct=-1.51, same_time_rvol=2.4, price_vs_vwap_atr=-0.30),
            sec_payload=sec_routine,
        )
        self.assertTrue(adverse_risk["halted"])
        self.assertTrue(any("Item 5.02" in t for t in adverse_risk["triggers"]))

    def test_objective_downside_volatility_shock_catches_unmodeled_tariff_or_order_cut(self):
        # Zero matching news headlines, but high-RVOL -1.1 ATR intraday waterfall distribution
        daily = _daily(ma5=100.0, atr5=3.0, prior_close=103.0)
        tariff_dump = _intra(
            current_price=99.8,
            change_pct=us_watch._pct(99.8, 103.0),
            rth_open=103.2,
            rth_high=103.4,
            rth_low=99.6,
            rth_vwap_approx=101.5,
            price_vs_vwap_pct=us_watch._pct(99.8, 101.5),
            price_vs_vwap_atr=(99.8 - 101.5) / 3.0,
            d5_atr=(99.8 - 100.0) / 3.0,  # Inside MA5 geometry (-0.07 ATR), a classic falling-knife trap!
            same_time_rvol=2.3,
        )
        res = us_watch.classify(daily, tariff_dump, qqq_change=-0.3)
        self.assertEqual(res["state"], "EVENT_BLACKOUT")
        self.assertIn("waterfall", res["reason"])

    def test_nq_crash_and_cohort_breadth_gates_plus_strict_resilient_leader_filter(self):
        daily = _daily()
        armed_candidate = _intra(
            current_price=100.3,
            change_pct=0.4,
            d5_atr=0.15,
            same_time_rvol=1.3,
            two_completed_5m_above_vwap_and_ma5=True,
        )
        # 1) NQ=F <= -1.5% blocks entry
        self.assertEqual(
            us_watch.classify(daily, armed_candidate, qqq_change=-2.0, nq_change=-1.8)["state"],
            "REGIME_GATED",
        )

        # 2) NQ=F only -0.4% (megacap masking), but cohort breadth collapsed (70% bearish below VWAP)
        collapsed_breadth = {
            "sample_size": 20,
            "rth_vwap_sample_size": 20,
            "cohort_bearish_ratio": 0.70,
            "cohort_median_pct": -1.45,
            "gated": True,
            "reasons": ["cohort bearish ratio 70% >= 65%"],
        }
        self.assertEqual(
            us_watch.classify(
                daily,
                armed_candidate,
                qqq_change=-0.4,
                nq_change=-0.4,
                cohort_breadth=collapsed_breadth,
            )["state"],
            "REGIME_GATED",
        )

        # 3) Dead-cat leader (+1.2% from prior close due to gap, but below RTH open & faded 0.45 ATR off high) -> suppressed
        dead_cat_leader = _intra(
            current_price=101.2,
            change_pct=1.2,
            open_gap_pct=2.1,
            move_from_rth_open_pct=-0.88,
            rth_open=102.1,
            rth_high=102.2,
            rth_low=101.0,
            rth_vwap_approx=101.1,
            price_vs_vwap_atr=0.05,
            d5_atr=0.60,
            same_time_rvol=1.5,
        )
        self.assertEqual(
            us_watch.classify(daily, dead_cat_leader, qqq_change=-2.0, nq_change=-1.8)["state"],
            "REGIME_GATED",
        )

        # 4) True resilient leader above open, above VWAP, and within 0.30 ATR of session high -> preserved
        true_leader = _intra(
            current_price=102.4,
            change_pct=2.4,
            open_gap_pct=1.1,
            move_from_rth_open_pct=1.28,
            rth_open=101.1,
            rth_high=102.7,
            rth_low=101.0,
            rth_vwap_approx=101.8,
            price_vs_vwap_atr=0.30,
            d5_atr=1.20,
            same_time_rvol=1.9,
        )
        self.assertEqual(
            us_watch.classify(daily, true_leader, qqq_change=-2.0, nq_change=-1.8)["state"],
            "LEADER_HOT_NO_CHASE",
        )

    def test_invalidation_anchors_overhead_ma20_reward_risk_and_counterfactual_ledger(self):
        # Declining MA20 sitting just +0.8 points above current=100.2 while risk is 1.1 points (< 1.2R)
        bear_rally_daily = _daily(ma5=100.0, atr5=2.0, ma20=101.0, ma20_direction="DOWN")
        bear_rally_intra = _intra(current_price=100.2, invalidation_level=99.1, d5_atr=0.10)
        blocked = us_watch.classify(bear_rally_daily, bear_rally_intra, qqq_change=0.2)
        self.assertEqual(blocked["state"], "WATCH")
        self.assertIn("1.2R", blocked["reason"])

        # Wide-volatility name (6.25% stop distance) gets position-capped at 8.0% (< 10% ceiling)
        anchors = us_watch._risk_anchors(100.0, _daily(ma5=98.0, atr5=10.0), rth_low=93.75)
        self.assertEqual(anchors["invalidation_level"], 93.5)
        self.assertAlmostEqual(anchors["stop_distance_pct"], 6.5, places=3)
        self.assertLess(anchors["max_weight_pct"], 8.0)

        # End-to-end scan_once verifying entity-isolated news, scheduled earnings, publication parity, and JSONL ledger
        now = datetime(2026, 11, 17, 15, 10, tzinfo=timezone.utc)

        def make_chart(symbol, *, interval, range_value):
            is_proxy = symbol in {"NQ=F", "ES=F", "QQQ"}
            inst = "FUTURE" if "=" in symbol else ("ETF" if symbol == "QQQ" else "EQUITY")
            base_day = datetime(2026, 10, 1, 16, 0, tzinfo=ET)
            daily_ts, daily_o, daily_h, daily_l, daily_c, daily_v = [], [], [], [], [], []
            price = 98.0
            d = base_day
            while d.date() < now.astimezone(ET).date():
                if d.weekday() < 5:
                    price += 0.1
                    daily_ts.append(int(d.timestamp()))
                    daily_o.append(price - 0.5)
                    daily_h.append(price + 1.0)
                    daily_l.append(price - 1.0)
                    daily_c.append(price)
                    daily_v.append(1_000_000.0)
                d += timedelta(days=1)
            prior_close = daily_c[-1]

            if interval == "1d":
                ts, opens, highs, lows, closes, vols = daily_ts, daily_o, daily_h, daily_l, daily_c, daily_v
            elif range_value == "1mo":
                ts, opens, highs, lows, closes, vols = [], [], [], [], [], []
                for back in range(1, 8):
                    day = now.astimezone(ET).date() - timedelta(days=back)
                    if day.weekday() >= 5:
                        continue
                    for m in (0, 5, 10, 15, 20, 25, 30, 35):
                        bar_dt = datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET) + timedelta(minutes=m)
                        ts.append(int(bar_dt.timestamp()))
                        opens.append(100.0)
                        highs.append(100.5)
                        lows.append(99.5)
                        closes.append(100.2)
                        vols.append(100_000.0)
            else:
                ts, opens, highs, lows, closes, vols = [], [], [], [], [], []
                for i, m in enumerate((0, 5, 10, 15, 20, 25, 30, 35)):
                    bar_dt = datetime(2026, 11, 17, 9, 30, tzinfo=ET) + timedelta(minutes=m)
                    c = prior_close * 1.002 if is_proxy else (prior_close + 0.02 + i * 0.02)
                    ts.append(int(bar_dt.timestamp()))
                    opens.append(c - 0.05)
                    highs.append(c + 0.10)
                    lows.append(c - 0.10)
                    closes.append(c)
                    vols.append(160_000.0)
            return {
                "data": {
                    "chart": {
                        "result": [{
                            "meta": {
                                "symbol": symbol,
                                "instrumentType": inst,
                                "exchangeTimezoneName": "America/New_York",
                                "currency": "USD",
                                "regularMarketPreviousClose": prior_close,
                                "dataGranularity": interval,
                            },
                            "timestamp": ts,
                            "indicators": {"quote": [{
                                "open": opens, "high": highs, "low": lows, "close": closes, "volume": vols,
                            }]},
                        }],
                        "error": None,
                    }
                },
                "receipt": {"received_at_utc": (now - timedelta(seconds=5)).isoformat()},
            }

        def mock_fetcher(url, *, kind="json"):
            parts = urlsplit(url)
            qs = parse_qs(parts.query)
            if parts.path.startswith("/v8/finance/chart/"):
                sym = parts.path.rsplit("/", 1)[-1]
                return make_chart(sym, interval=qs["interval"][0], range_value=qs["range"][0])
            if parts.path == "/v1/finance/search":
                return {
                    "data": {
                        "news": [
                            {
                                "title": "NVIDIA Announces CEO Transition as Jensen Huang Steps Down",
                                "publisher": "Reuters",
                                "providerPublishTime": (now - timedelta(hours=12)).timestamp(),
                                "link": "https://example.com/nvda-ceo",
                            },
                            {
                                "title": "Market strategy ahead of earnings today; TinyCorp CEO resigns",
                                "publisher": "MarketWatch",
                                "providerPublishTime": (now - timedelta(hours=2)).timestamp(),
                                "link": "https://example.com/roundup",
                            },
                        ]
                    },
                    "receipt": {"received_at_utc": (now - timedelta(seconds=3)).isoformat()},
                }
            raise AssertionError(f"Unexpected URL: {url}")

        with tempfile.TemporaryDirectory() as tmpdir:
            ledger_file = f"{tmpdir}/signal_ledger.jsonl"
            report = us_watch.scan_once(
                symbols=("NVDA", "AAPL", "MSFT", "MSTR"),
                fetcher=mock_fetcher,
                now=now,
                earnings_calendar={"MSFT": ["2026-11-18"]},
                ledger_path=ledger_file,
            )
            with open(ledger_file, encoding="utf-8") as fh:
                ledger_rows = [json.loads(line) for line in fh if line.strip()]

        by_sym = {r["symbol"]: r for r in report["rows"]}
        self.assertEqual(by_sym["NVDA"]["state"], "EVENT_BLACKOUT")
        self.assertEqual(by_sym["MSFT"]["state"], "EVENT_BLACKOUT")
        self.assertEqual(by_sym["AAPL"]["state"], "ENTRY_CONFIRMED")
        self.assertEqual(by_sym["MSTR"]["state"], "ENTRY_CONFIRMED")

        # Ledger must record both ISSUED (AAPL, MSTR) and BLOCKED_COUNTERFACTUAL (NVDA, MSFT)
        ledger_groups = {r["symbol"]: r["ledger_group"] for r in ledger_rows}
        self.assertEqual(
            ledger_groups,
            {
                "AAPL": "ISSUED",
                "MSTR": "ISSUED",
                "NVDA": "BLOCKED_COUNTERFACTUAL",
                "MSFT": "BLOCKED_COUNTERFACTUAL",
            },
        )
        for alert in report["alerts"]:
            self.assertIn(alert["state"], ALLOWED_ALERT_STATES)
            self.assertIsNotNone(alert["invalidation_level"])
            qqq = report["market_context"]["QQQ"]
            rechecked = us_watch.classify(
                alert["classification_inputs"]["daily"],
                refresh_intraday(alert["classification_inputs"]["intraday"], now),
                qqq_change=qqq["change_pct"] if qqq.get("ok") else None,
            )
            self.assertEqual(rechecked["state"], alert["state"])


if __name__ == "__main__":
    unittest.main()

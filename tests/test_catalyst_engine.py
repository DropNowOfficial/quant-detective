"""Unit tests for market_data.catalyst_engine and us_watch breaking-news integration."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import unittest

from market_data import catalyst_engine, us_watch


def _daily():
    return {
        "previous_session_date": "2026-11-16",
        "prior_close": 100.0,
        "high_20d": 105.0,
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


def _intra(**overrides):
    base = {
        "quote_validity": {"eligible": True, "rejection_reasons": []},
        "confirmation_validity": {"eligible": True, "rejection_reasons": []},
        "current_price": 100.3,
        "current_session": "RTH",
        "change_pct": 1.2,
        "premarket_change_pct": None,
        "open_gap_pct": 0.5,
        "move_from_rth_open_pct": 0.7,
        "rth_open": 99.6,
        "rth_high": 100.4,
        "rth_low": 99.5,
        "rth_vwap_approx": 100.0,
        "price_vs_vwap_pct": 0.3,
        "price_vs_vwap_atr": 0.15,
        "two_completed_5m_above_vwap_and_ma5": True,
        "d5_atr": 0.15,
        "same_time_rvol": 1.4,
        "same_time_rvol_samples": 20,
        "invalidation_level": 99.1,
        "stop_distance_pct": 1.1964,
        "max_weight_pct": 10.0,
    }
    base.update(overrides)
    return base


class CatalystEngineTest(unittest.TestCase):
    def test_bloomberg_and_jin10_adapters_timezone_and_no_lookahead(self):
        now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)  # 23:00 Asia/Shanghai
        bbg = catalyst_engine.parse_bloomberg_wire_payload(
            {
                "events": [
                    {
                        "STORY_HEADLINE": "DOJ clears Jensen Huang, closes NVIDIA probe with no charges",
                        "TIMESTAMP": "2026-12-06T14:40:00Z",
                        "SECURITIES": ["NVDA US Equity"],
                    },
                    {
                        "STORY_HEADLINE": "Future leaked story must be rejected",
                        "TIMESTAMP": "2026-12-06T16:00:00Z",
                        "SECURITIES": ["NVDA US Equity"],
                    },
                ]
            },
            now,
        )
        self.assertEqual(len(bbg), 1)
        self.assertEqual(bbg[0]["source"], "bloomberg_wire")
        self.assertEqual(bbg[0]["raw_symbols"], ["NVDA"])

        jin10 = catalyst_engine.parse_jin10_flash_payload(
            {
                "data": [
                    {
                        "time": "2026-12-06 22:30:00",  # 14:30 UTC (30 min ago)
                        "data": {"content": "<b>【金十快讯】</b>黄仁勋复职CEO，英伟达盘前拉升"},
                    },
                    {
                        "time": "2026-12-06 23:30:00",  # 15:30 UTC (future -> dropped)
                        "data": {"content": "未来时间戳快讯必须丢弃"},
                    },
                ]
            },
            now,
        )
        self.assertEqual(len(jin10), 1)
        self.assertEqual(jin10[0]["source"], "jin10_flash")
        self.assertNotIn("<b>", jin10[0]["headline"])
        self.assertAlmostEqual(jin10[0]["age_hours"], 0.5, places=2)

    def test_bullish_catalysts_ceo_reinstatement_and_doj_clearance(self):
        now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)
        wires = catalyst_engine.parse_jin10_flash_payload(
            [
                {
                    "time": "2026-12-06 22:45:00",
                    "content": "黄仁勋复职CEO，司法部认为黄仁勋目前无罪并结束对英伟达调查",
                }
            ],
            now,
        )
        res = catalyst_engine.classify_catalysts("NVDA", wires, now=now, intra=_intra(change_pct=2.1, price_vs_vwap_atr=0.25))
        self.assertFalse(res["halted"])
        self.assertEqual(res["polarity"], "BULLISH_CONFIRMED")
        self.assertIn("CATALYST_BULLISH_CONFIRMED", res["flags"])
        self.assertIn("GOVERNANCE_REINSTATEMENT", res["categories"])

        # Confirm us_watch._event_risk does NOT halt bullish reinstatement/DOJ clearance
        risk = us_watch._event_risk("NVDA", now=now, daily=_daily(), intra=_intra(), wire_items=wires)
        self.assertFalse(risk["halted"])
        self.assertEqual(risk["catalyst"]["polarity"], "BULLISH_CONFIRMED")
        self.assertEqual(us_watch.classify(_daily(), _intra(), qqq_change=0.2, event_risk=risk)["state"], "ENTRY_CONFIRMED")

    def test_bearish_delayed_earnings_congressional_hearing_and_fail_closed_conflict(self):
        now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)

        # 1) Delayed earnings ("因复杂原因推迟财报") -> hard EVENT_BLACKOUT even if DOJ cleared CEO
        mixed_wires = catalyst_engine.parse_jin10_flash_payload(
            [
                {"time": "2026-12-06 22:00:00", "content": "司法部认为黄仁勋目前无罪"},
                {"time": "2026-12-06 22:30:00", "content": "英伟达因复杂原因推迟财报发布"},
            ],
            now,
        )
        risk_delay = us_watch._event_risk("NVDA", now=now, daily=_daily(), intra=_intra(), wire_items=mixed_wires)
        self.assertTrue(risk_delay["halted"])
        self.assertEqual(risk_delay["catalyst"]["polarity"], "BEARISH_CRITICAL")
        self.assertEqual(us_watch.classify(_daily(), _intra(), qqq_change=0.2, event_risk=risk_delay)["state"], "EVENT_BLACKOUT")

        # 2) Poor congressional testimony ("国会表现不佳") -> halts on weak tape, caution flag on strong tape
        hearing_wires = catalyst_engine.parse_jin10_flash_payload(
            [{"time": "2026-12-06 22:40:00", "content": "英伟达高管在国会表现不佳遭严厉质询"}],
            now,
        )
        weak_risk = us_watch._event_risk(
            "NVDA", now=now, daily=_daily(), intra=_intra(change_pct=-0.8, price_vs_vwap_atr=-0.15), wire_items=hearing_wires
        )
        self.assertTrue(weak_risk["halted"])
        self.assertEqual(weak_risk["catalyst"]["polarity"], "BEARISH_CONFIRMED")

        strong_risk = us_watch._event_risk(
            "NVDA", now=now, daily=_daily(), intra=_intra(change_pct=1.4, price_vs_vwap_atr=0.20), wire_items=hearing_wires
        )
        self.assertFalse(strong_risk["halted"])
        self.assertEqual(strong_risk["catalyst"]["polarity"], "BEARISH_WATCH")
        self.assertIn("CATALYST_BEARISH_WATCH", strong_risk["flags"])

        # 3) Entity isolation: Apple delayed earnings must NOT halt NVDA
        aapl_delay = catalyst_engine.parse_jin10_flash_payload(
            [{"time": "2026-12-06 22:30:00", "content": "苹果因复杂原因推迟财报发布"}],
            now,
        )
        nvda_clean = catalyst_engine.classify_catalysts("NVDA", aapl_delay, now=now, intra=_intra())
        self.assertEqual(nvda_clean["polarity"], "NEUTRAL")
        self.assertFalse(nvda_clean["halted"])

    def test_sec_nt_10k_late_filing_triggers_hard_blackout(self):
        now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)
        us_watch._SEC_CACHE.clear()

        def mock_nt_sec(url):
            return {
                "data": {
                    "filings": {
                        "recent": {
                            "form": ["NT 10-K"],
                            "acceptanceDateTime": ["2026-12-05T21:10:00.000Z"],
                            "items": [[]],
                            "primaryDocDescription": ["NOTIFICATION OF LATE FILING"],
                        }
                    }
                }
            }

        sec_nt = us_watch._sec_8k_events("SMCI", now, sec_fetcher=mock_nt_sec)
        self.assertEqual(len(sec_nt["triggers"]), 1)
        self.assertIn("NT 10-K", sec_nt["triggers"][0])


if __name__ == "__main__":
    unittest.main()

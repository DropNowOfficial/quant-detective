"""Unit tests for market_data.signal_audit forward counterfactual & veto gates."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import tempfile
import unittest

from market_data import signal_audit


def _bars_from_prices(start_utc: datetime, ohlc_tuples: list[tuple[float, float, float, float]]) -> list[dict]:
    out = []
    for idx, (o, h, l, c) in enumerate(ohlc_tuples):
        ts = (start_utc + timedelta(days=idx + 1)).isoformat()
        out.append({"t": ts, "open": o, "high": h, "low": l, "close": c})
    return out


class SignalAuditTest(unittest.TestCase):
    def test_next_bar_open_fill_gap_stop_slippage_and_no_lookahead(self):
        t0 = datetime(2026, 11, 17, 15, 0, tzinfo=timezone.utc)
        rec = {
            "generated_at_utc": t0.isoformat(),
            "symbol": "NVDA",
            "ledger_group": "ISSUED",
            "state": "ENTRY_CONFIRMED",
            "current_price": 100.0,
            "invalidation_level": 97.0,
            "atr5": 2.0,
        }
        # Include an earlier bar BEFORE t0 to prove look-back/same-bar is ignored,
        # and gap open at 96.0 (< 97.0 invalidation) on bar 2 to verify realistic gap-through fill!
        bars = [
            {"t": (t0 - timedelta(hours=1)).isoformat(), "open": 50.0, "high": 51.0, "low": 49.0, "close": 50.5},
            {"t": (t0 + timedelta(days=1)).isoformat(), "open": 100.5, "high": 101.0, "low": 98.0, "close": 98.5},
            {"t": (t0 + timedelta(days=2)).isoformat(), "open": 96.0, "high": 97.5, "low": 95.5, "close": 97.0},
            {"t": (t0 + timedelta(days=3)).isoformat(), "open": 97.0, "high": 105.0, "low": 97.0, "close": 104.0},
        ]
        outcome = signal_audit.evaluate_signal_outcome(rec, bars, horizon_bars=3, round_trip_bps=15.0)
        self.assertIsNotNone(outcome)
        self.assertEqual(outcome["entry_price"], 100.5)
        self.assertTrue(outcome["stopped_out"])
        self.assertEqual(outcome["exit_price"], 96.0)  # realistic gap-down open, NOT idealized 97.0
        self.assertEqual(outcome["bars_held"], 2)

    def test_audit_ledger_promotes_positive_alpha_and_positive_gate_value(self):
        t0 = datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc)
        records = []
        bars_map = {}
        bench = _bars_from_prices(t0, [(100, 101, 99.5, 100.2)] * 10)

        for i in range(6):
            sym = f"WIN{i}"
            records.append({
                "generated_at_utc": t0.isoformat(),
                "symbol": sym,
                "ledger_group": "ISSUED",
                "state": "ENTRY_CONFIRMED",
                "invalidation_level": 97.5,
                "atr5": 2.0,
            })
            bars_map[sym] = _bars_from_prices(
                t0,
                [(100.0, 101.5, 99.5, 101.0), (101.0, 103.5, 100.8, 103.2), (103.2, 105.0, 103.0, 104.8)],
            )

        for i in range(2):
            sym = f"LOSS{i}"
            records.append({
                "generated_at_utc": t0.isoformat(),
                "symbol": sym,
                "ledger_group": "ISSUED",
                "state": "ENTRY_ARMED",
                "invalidation_level": 98.5,
                "atr5": 2.0,
            })
            bars_map[sym] = _bars_from_prices(
                t0,
                [(100.0, 100.4, 98.2, 98.6), (98.6, 99.0, 97.5, 98.0), (98.0, 98.5, 97.0, 97.5)],
            )

        for i in range(4):
            sym = f"BLK{i}"
            records.append({
                "generated_at_utc": t0.isoformat(),
                "symbol": sym,
                "ledger_group": "BLOCKED_COUNTERFACTUAL",
                "state": "EVENT_BLACKOUT",
                "invalidation_level": 98.0,
                "atr5": 2.0,
            })
            bars_map[sym] = _bars_from_prices(
                t0,
                [(100.0, 100.2, 95.0, 95.5), (95.5, 96.0, 93.0, 93.5), (93.5, 94.5, 92.0, 92.8)],
            )

        report = signal_audit.audit_ledger(
            records,
            bars_map,
            benchmark_bars=bench,
            horizon_bars=3,
            round_trip_bps=15.0,
            min_issued_samples=8,
        )
        self.assertEqual(report["verdict"], "PROMOTE_QSL3")
        self.assertEqual(report["veto_reasons"], [])
        self.assertGreater(report["metrics"]["mean_issued_net_excess_pct"], 1.5)
        self.assertGreater(report["metrics"]["gate_value_add_pct"], 5.0)
        self.assertGreaterEqual(report["metrics"]["payoff_ratio"], 1.2)
        self.assertEqual(report["metrics"]["event_blackout_shock_hit_rate"], 1.0)

    def test_audit_ledger_vetoes_self_congratulatory_negative_gate_or_low_payoff(self):
        t0 = datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc)
        records = []
        bars_map = {}
        bench = _bars_from_prices(t0, [(100.0, 102.0, 99.8, 101.8)] * 5)

        # Issued signals underperform benchmark AND underperform blocked counterfactuals!
        for i in range(5):
            sym = f"ISS{i}"
            records.append({
                "generated_at_utc": t0.isoformat(),
                "symbol": sym,
                "ledger_group": "ISSUED",
                "state": "ENTRY_ARMED",
                "invalidation_level": 95.0,
                "atr5": 2.0,
            })
            bars_map[sym] = _bars_from_prices(
                t0,
                [(100.0, 100.5, 96.2, 99.2), (99.2, 99.8, 96.0, 99.5), (99.5, 100.1, 96.5, 99.8)],
            )

        for i in range(5):
            sym = f"BLK{i}"
            records.append({
                "generated_at_utc": t0.isoformat(),
                "symbol": sym,
                "ledger_group": "BLOCKED_COUNTERFACTUAL",
                "state": "REGIME_GATED",
                "invalidation_level": 97.0,
                "atr5": 2.0,
            })
            bars_map[sym] = _bars_from_prices(
                t0,
                [(100.0, 103.0, 99.8, 102.5), (102.5, 105.0, 102.0, 104.5), (104.5, 106.0, 104.0, 105.5)],
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            ledger_file = f"{tmpdir}/ledger.jsonl"
            with open(ledger_file, "w", encoding="utf-8") as fh:
                for r in records:
                    fh.write(json.dumps(r) + "\n")
                # Duplicate same-day record must be deduplicated by load_ledger
                fh.write(json.dumps(records[0]) + "\n")
            loaded = signal_audit.load_ledger(ledger_file)
            self.assertEqual(len(loaded), 10)

            vetoed = signal_audit.audit_ledger(
                loaded,
                bars_map,
                benchmark_bars=bench,
                horizon_bars=3,
                round_trip_bps=15.0,
                min_issued_samples=5,
            )
            self.assertEqual(vetoed["verdict"], "VETO_REBUILD")
            self.assertGreaterEqual(len(vetoed["veto_reasons"]), 2)


if __name__ == "__main__":
    unittest.main()

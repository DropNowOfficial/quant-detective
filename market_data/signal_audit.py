"""Forward counterfactual and readiness-gate audit for `signal_ledger.jsonl`.

Implements deterministic post-scan evaluation (`PREDICT -> LOCK -> REVEAL -> SCORE`)
for `market_data.us_watch` ledger records using pure Python standard library.
No orders, brokerage connections, or trading actions exist here; all metrics are
read-only research and falsification diagnostics.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from statistics import fmean
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

DEFAULT_ROUND_TRIP_BPS = 15.0
DEFAULT_HORIZON_BARS = 5
DEFAULT_BLACKOUT_CHECK_BARS = 3
DEFAULT_MIN_ISSUED_SAMPLES = 20
MIN_PAYOFF_RATIO = 1.20
MAX_SEVERE_MAE_BREACH_RATE = 0.15
SEVERE_MAE_ATR_MULTIPLE = 1.50


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _parse_utc(value) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return datetime.fromtimestamp(float(value), timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _normalize_bars(raw_bars) -> list[dict]:
    """Return sorted valid OHLC bars with UTC epoch timestamp `t`."""
    normalized = []
    for item in raw_bars or ():
        if not isinstance(item, dict):
            continue
        ts_raw = item.get("t", item.get("timestamp", item.get("date")))
        dt = _parse_utc(ts_raw)
        if dt is None and isinstance(ts_raw, str) and len(ts_raw.strip()) == 10:
            try:
                day = datetime.fromisoformat(ts_raw.strip())
                dt = datetime(day.year, day.month, day.day, 16, 0, tzinfo=ET).astimezone(timezone.utc)
            except ValueError:
                dt = None
        if dt is None:
            continue
        try:
            o = float(item["open"])
            h = float(item["high"])
            l = float(item["low"])
            c = float(item["close"])
        except (KeyError, TypeError, ValueError):
            continue
        if not all(math.isfinite(x) and x > 0 for x in (o, h, l, c)):
            continue
        if not l <= min(o, c) <= max(o, c) <= h:
            continue
        normalized.append({"t": dt.timestamp(), "open": o, "high": h, "low": l, "close": c})
    normalized.sort(key=lambda r: r["t"])
    return normalized


def load_ledger(path: str | Path, *, deduplicate_daily: bool = True) -> list[dict]:
    """Load `signal_ledger.jsonl` records, optionally keeping first daily event per symbol/group/state."""
    ledger_path = Path(path)
    if not ledger_path.exists():
        return []
    records = []
    seen = set()
    for raw_line in ledger_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            continue
        dt = _parse_utc(item.get("generated_at_utc"))
        symbol = str(item.get("symbol") or "").upper().strip()
        group = str(item.get("ledger_group") or "").upper().strip()
        state = str(item.get("state") or "").upper().strip()
        if dt is None or not symbol or group not in {"ISSUED", "BLOCKED_COUNTERFACTUAL"}:
            continue
        if deduplicate_daily:
            key = (dt.astimezone(ET).date().isoformat(), symbol, group, state)
            if key in seen:
                continue
            seen.add(key)
        normalized = dict(item)
        normalized["symbol"] = symbol
        normalized["ledger_group"] = group
        normalized["state"] = state
        normalized["_ts"] = dt.timestamp()
        records.append(normalized)
    records.sort(key=lambda r: (r["_ts"], r["symbol"], r["ledger_group"]))
    return records


def evaluate_signal_outcome(record: dict, bars: list[dict], benchmark_bars: list[dict] | None = None, *,
                            horizon_bars: int = DEFAULT_HORIZON_BARS, round_trip_bps: float = DEFAULT_ROUND_TRIP_BPS,
                            use_invalidation_stop: bool = True) -> dict | None:
    """Score one locked signal strictly on bars occurring AFTER `generated_at_utc`.

    Fills entry at the NEXT bar's open (`forward[0]["open"]`) to prevent same-bar
    close look-ahead, applies `invalidation_level` stop-out (including gap-down open
    slippage), and subtracts `round_trip_bps` round-trip transaction friction.
    """
    if horizon_bars < 1 or round_trip_bps < 0:
        raise ValueError("horizon_bars must be >= 1 and round_trip_bps >= 0")
    signal_ts = record.get("_ts")
    if not _finite(signal_ts):
        dt = _parse_utc(record.get("generated_at_utc"))
        if dt is None:
            return None
        signal_ts = dt.timestamp()

    norm_bars = _normalize_bars(bars)
    forward = [b for b in norm_bars if b["t"] > signal_ts]
    if len(forward) < horizon_bars:
        return None
    window = forward[:horizon_bars]
    entry_price = window[0]["open"]
    if entry_price <= 0:
        return None

    invalidation = record.get("invalidation_level")
    atr5 = record.get("atr5")
    stopped_out = False
    exit_price = window[-1]["close"]
    exit_index = len(window) - 1

    if use_invalidation_stop and _finite(invalidation) and invalidation > 0:
        for idx, bar in enumerate(window):
            if bar["open"] <= invalidation:
                exit_price = bar["open"]
                exit_index = idx
                stopped_out = True
                break
            if bar["low"] <= invalidation:
                exit_price = float(invalidation)
                exit_index = idx
                stopped_out = True
                break

    evaluated_slice = window[: exit_index + 1]
    min_low = min(b["low"] for b in evaluated_slice)
    full_window_min_low = min(b["low"] for b in window)
    early_min_low = min(b["low"] for b in window[: min(len(window), DEFAULT_BLACKOUT_CHECK_BARS)])

    friction_pct = float(round_trip_bps) / 100.0
    gross_return_pct = (exit_price / entry_price - 1.0) * 100.0
    net_return_pct = gross_return_pct - friction_pct

    valid_atr = _finite(atr5) and atr5 > 0
    mae_atr = max(0.0, (entry_price - min_low) / atr5) if valid_atr else None
    unstopped_full_mae_atr = max(0.0, (entry_price - full_window_min_low) / atr5) if valid_atr else None
    ref_price = record.get("current_price")
    shock_anchor = max(entry_price, float(ref_price)) if _finite(ref_price) and ref_price > 0 else entry_price
    early_drawdown_atr = max(0.0, (shock_anchor - early_min_low) / atr5) if valid_atr else None

    benchmark_net_pct = None
    if benchmark_bars:
        norm_bench = _normalize_bars(benchmark_bars)
        bench_forward = [b for b in norm_bench if b["t"] >= window[0]["t"]]
        if len(bench_forward) > exit_index:
            b_entry = bench_forward[0]["open"]
            b_exit = bench_forward[exit_index]["close"]
            if b_entry > 0:
                benchmark_net_pct = (b_exit / b_entry - 1.0) * 100.0

    net_excess_pct = (net_return_pct - benchmark_net_pct) if _finite(benchmark_net_pct) else None

    return {
        "symbol": record.get("symbol"),
        "ledger_group": record.get("ledger_group"),
        "state": record.get("state"),
        "entry_price": round(entry_price, 4),
        "exit_price": round(exit_price, 4),
        "bars_held": exit_index + 1,
        "stopped_out": stopped_out,
        "gross_return_pct": round(gross_return_pct, 4),
        "net_return_pct": round(net_return_pct, 4),
        "benchmark_return_pct": round(benchmark_net_pct, 4) if _finite(benchmark_net_pct) else None,
        "net_excess_pct": round(net_excess_pct, 4) if _finite(net_excess_pct) else None,
        "mae_atr": round(mae_atr, 4) if _finite(mae_atr) else None,
        "unstopped_full_mae_atr": round(unstopped_full_mae_atr, 4) if _finite(unstopped_full_mae_atr) else None,
        "early_3bar_drawdown_atr": round(early_drawdown_atr, 4) if _finite(early_drawdown_atr) else None,
    }


def audit_ledger(records: list[dict], price_series_by_symbol: dict[str, list[dict]],
                 benchmark_bars: list[dict] | None = None, *, horizon_bars: int = DEFAULT_HORIZON_BARS,
                 round_trip_bps: float = DEFAULT_ROUND_TRIP_BPS,
                 min_issued_samples: int = DEFAULT_MIN_ISSUED_SAMPLES) -> dict:
    """Evaluate the 3 QSL-3 veto gates across ISSUED and BLOCKED_COUNTERFACTUAL cohorts."""
    issued_outcomes = []
    blocked_outcomes = []
    unscored_count = 0

    for rec in records:
        sym = str(rec.get("symbol") or "").upper()
        bars = (price_series_by_symbol or {}).get(sym)
        if not bars:
            unscored_count += 1
            continue
        is_issued = rec.get("ledger_group") == "ISSUED"
        # Counterfactual blocked group is scored over the full horizon without stop
        # to measure the raw trajectory that the risk gates avoided (or missed).
        outcome = evaluate_signal_outcome(rec, bars, benchmark_bars=benchmark_bars, horizon_bars=horizon_bars,
                                          round_trip_bps=round_trip_bps, use_invalidation_stop=is_issued)
        if outcome is None:
            unscored_count += 1
            continue
        if is_issued:
            issued_outcomes.append(outcome)
        else:
            blocked_outcomes.append(outcome)

    issued_net = [o["net_return_pct"] for o in issued_outcomes]
    issued_excess = [o["net_excess_pct"] for o in issued_outcomes if _finite(o.get("net_excess_pct"))]
    blocked_net = [o["net_return_pct"] for o in blocked_outcomes]

    mean_issued_net = fmean(issued_net) if issued_net else None
    mean_issued_excess = fmean(issued_excess) if issued_excess else None
    mean_blocked_net = fmean(blocked_net) if blocked_net else None
    gate_value_add = (mean_issued_net - mean_blocked_net) if (_finite(mean_issued_net) and _finite(mean_blocked_net)) else None

    wins = [x for x in issued_net if x > 0]
    losses = [abs(x) for x in issued_net if x < 0]
    if wins and losses:
        payoff_ratio = fmean(wins) / fmean(losses)
    elif wins and not losses:
        payoff_ratio = float("inf")
    else:
        payoff_ratio = 0.0 if issued_net else None

    mae_samples = [o for o in issued_outcomes if _finite(o.get("mae_atr"))]
    severe_mae_breaches = [
        o for o in mae_samples
        if o["mae_atr"] > SEVERE_MAE_ATR_MULTIPLE and not o["stopped_out"]
    ]
    severe_mae_rate = (len(severe_mae_breaches) / len(mae_samples)) if mae_samples else 0.0

    blackout_rows = [o for o in blocked_outcomes if o.get("state") == "EVENT_BLACKOUT"]
    blackout_hits = [
        o for o in blackout_rows
        if (_finite(o.get("early_3bar_drawdown_atr")) and o["early_3bar_drawdown_atr"] >= 1.0)
        or o["net_return_pct"] < 0
    ]
    blackout_hit_rate = (len(blackout_hits) / len(blackout_rows)) if blackout_rows else None

    veto_reasons = []
    if len(issued_outcomes) < min_issued_samples:
        verdict = "HOLD_INSUFFICIENT_SAMPLE"
    else:
        alpha_metric = mean_issued_excess if _finite(mean_issued_excess) else mean_issued_net
        if not (_finite(alpha_metric) and alpha_metric > 0.0):
            veto_reasons.append(f"NET_ALPHA_NONPOSITIVE ({alpha_metric:.3f}% <= 0)")
        if _finite(gate_value_add) and gate_value_add <= 0.0:
            veto_reasons.append(
                f"NEGATIVE_GATE_VALUE_ADD (issued {mean_issued_net:.3f}% <= blocked {mean_blocked_net:.3f}%)"
            )
        if len(blackout_rows) >= 5 and _finite(blackout_hit_rate) and blackout_hit_rate < 0.30:
            veto_reasons.append(
                f"EVENT_BLACKOUT_FALSE_POSITIVE_EXCESS (true shock rate {blackout_hit_rate:.0%} < 30%)"
            )
        if payoff_ratio is not None and payoff_ratio < MIN_PAYOFF_RATIO:
            veto_reasons.append(f"PAYOFF_RATIO_BELOW_FLOOR ({payoff_ratio:.2f} < {MIN_PAYOFF_RATIO:.2f})")
        if severe_mae_rate > MAX_SEVERE_MAE_BREACH_RATE:
            veto_reasons.append(
                f"UNSTOPPED_MAE_TAIL_BREACH ({severe_mae_rate:.0%} > {MAX_SEVERE_MAE_BREACH_RATE:.0%})"
            )
        verdict = "VETO_REBUILD" if veto_reasons else "PROMOTE_QSL3"

    finite_payoff = round(payoff_ratio, 4) if _finite(payoff_ratio) else ("INF_NO_LOSSES" if payoff_ratio == float("inf") else None)

    return {
        "schema": 1,
        "verdict": verdict,
        "veto_reasons": veto_reasons,
        "horizon_bars": horizon_bars,
        "round_trip_bps": round_trip_bps,
        "counts": {
            "issued_scored": len(issued_outcomes),
            "blocked_scored": len(blocked_outcomes),
            "unscored_pending": unscored_count,
            "min_issued_required": min_issued_samples,
        },
        "metrics": {
            "mean_issued_net_return_pct": round(mean_issued_net, 4) if _finite(mean_issued_net) else None,
            "mean_issued_net_excess_pct": round(mean_issued_excess, 4) if _finite(mean_issued_excess) else None,
            "mean_blocked_net_return_pct": round(mean_blocked_net, 4) if _finite(mean_blocked_net) else None,
            "gate_value_add_pct": round(gate_value_add, 4) if _finite(gate_value_add) else None,
            "win_rate": round(len(wins) / len(issued_net), 4) if issued_net else None,
            "payoff_ratio": finite_payoff,
            "severe_unstopped_mae_rate": round(severe_mae_rate, 4),
            "event_blackout_shock_hit_rate": round(blackout_hit_rate, 4) if _finite(blackout_hit_rate) else None,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit signal_ledger.jsonl against forward OHLC bars.")
    parser.add_argument("--ledger", required=True, help="Path to signal_ledger.jsonl")
    parser.add_argument("--bars-json", required=True, help="Path to JSON mapping symbol -> list of OHLC bars")
    parser.add_argument("--benchmark-symbol", default="SOXX", help="Benchmark key in bars JSON (default: SOXX)")
    parser.add_argument("--horizon-bars", type=int, default=DEFAULT_HORIZON_BARS)
    parser.add_argument("--round-trip-bps", type=float, default=DEFAULT_ROUND_TRIP_BPS)
    parser.add_argument("--min-samples", type=int, default=DEFAULT_MIN_ISSUED_SAMPLES)
    args = parser.parse_args(argv)

    records = load_ledger(args.ledger)
    bars_map = json.loads(Path(args.bars_json).read_text(encoding="utf-8"))
    bench = bars_map.get(args.benchmark_symbol) if isinstance(bars_map, dict) else None
    summary = audit_ledger(records, bars_map if isinstance(bars_map, dict) else {}, benchmark_bars=bench,
                           horizon_bars=args.horizon_bars, round_trip_bps=args.round_trip_bps,
                           min_issued_samples=args.min_samples)
    print(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False))
    return 1 if summary["verdict"] == "VETO_REBUILD" else 0


if __name__ == "__main__":
    raise SystemExit(main())

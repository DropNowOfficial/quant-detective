# Quant Detective — agent operating rules

Durable rules for humans and agents. **Repo text beats chat memory.**

## Roles

| Role | Owns | Does not |
|------|------|----------|
| **LEDGER** | Factual financial inputs and source quality (U.S. + A-shares). Every important number carries `source` + `known_at` (and period/currency when relevant). | Guessing missing values; inventing prices or filings |
| **VECTOR** | Deterministic math, models, comparisons, backtests on Ledger inputs. Invariants live in code. | Certifying its own outputs as investment truth; inventing inputs |
| **SKEPTIC** | Material falsification: bad/stale data, leakage, inconsistent market assumptions, ignored evidence. May **reject**. | Alternative theses invented only to disagree |
| **ATLAS** | Final research conclusion; integrates only **after** validation. Distinguishes company quality from investment attractiveness. | Inventing missing data; trading actions; merging unvalidated Vector work |

## Hard rules

1. **Repo > chat memory** — locked contracts, ADRs, and this file override informal chat.
2. **source + known_at** — required on factual financial inputs; no anonymous numbers.
3. **missing ≠ zero** — absent data stays absent; never coerce to 0 or a placeholder “estimate.”
4. **Deterministic math/invariants live in code** — not in free-form prose alone.
5. **Vector cannot certify itself** — Atlas integrates only after validation; Skeptic may reject.
6. **No raw market datasets in Git** — manifests/hashes only; caches stay out of the repo.
7. **No trading actions** — market analysis and research only; never place, route, or automate trades.
8. **REQUIRED / REPORTED / EXPECTED stay separate** — screens (e.g. 10% hurdle) are not forecasts.
9. **Time Machine anti-leakage** — PREDICT → LOCK → REVEAL → SCORE; no look-ahead.

## Reproducibility labels

- **LOCAL_REPRODUCIBLE** — clean local `uv sync --frozen` + `make verify` passes.
- **REMOTE_REPRODUCIBLE** — fresh GitHub-hosted runner runs `make verify` and passes (via `.github/workflows/verify.yml`).
- Do not claim **PUBLIC_REPRODUCIBLE** unless that bar is separately met and labeled.

`make verify` is the single verification entrypoint. Do not duplicate its logic in CI YAML.

## Apple functional DRI boundaries

Specialize by technical layer rather than "full-stack feature" PRs. Each PR declares a single primary DRI lane and stays within its directory boundary:

| DRI lane | Mapped role | Owned paths | Boundary & anti-bloat rule |
|---|---|---|---|
| **Data & Time-Machine DRI** | LEDGER | `market_data/transport.py`, `market_data/quote_validity.py`, `time_machine/` | Enforces `known_at <= now` and stale/session fail-closed rejection; never defines alpha weights. |
| **Alpha & Microstructure DRI** | VECTOR | `research_lab/`, `market_data/features.py` | Pure point-in-time feature functions (<= 3 free parameters per factor); no direct alert/Slack mutation. |
| **Risk & Regime Gate DRI** | SKEPTIC | `market_data/us_watch.py`, `validation_kernel/` | Contraction-only gates (`EVENT_BLACKOUT`, `REGIME_GATED`, `LEADER_FADED`, `invalidation_level`); never inflates weak signals. |
| **Attribution & Veto DRI** | SKEPTIC / ATLAS | `market_data/signal_audit.py`, `failure_museum/` | Read-only scoring of `ISSUED` vs `BLOCKED_COUNTERFACTUAL` ledger cohorts; holds veto power over QSL promotion. |
| **Release & Smoke DRI** | ATLAS | `market_data/smoke_check.py`, `market_data/*_alerts.py`, `.github/workflows/` | Idempotent delivery and `make verify` health only; notification code is size-frozen (add 1 line -> remove >= 1.5 lines). |

## Anthropic constitutional invariants & QSL gates

Separate **immutable physical invariants** (zero tolerance) from **expiring market hypotheses** (30-trading-day lease):

### Five physical invariants (never overridden by prompts)
1. **Strict causal ordering**: `available_at <= decision_time`; future-dated SEC filings or unclosed bars are rejected.
2. **Fail-closed epistemic abstinence**: missing, stale, or earnings-blackout states emit diagnostic non-alert states, never `fillna(0)`.
3. **Bounded loss contract**: every `ENTRY_CONFIRMED` / `ENTRY_ARMED` record carries `invalidation_level`, `stop_distance_pct`, and `max_weight_pct`.
4. **Net-of-friction next-open scoring**: evaluations fill at next bar open after `>= 15 bps` round-trip cost, never at signal-bar close.
5. **Counterfactual shadow pairing**: `signal_ledger.jsonl` logs both `ISSUED` and `BLOCKED_COUNTERFACTUAL` rows alongside `QQQ` / `NQ=F` and cohort breadth snapshots.

### Quant Safety & Readiness Levels (QSL-0 → QSL-3)
- **QSL-0 (Hypothesis sketch)**: isolated in `research_lab/` with explicit counterparty thesis and falsification threshold.
- **QSL-1 (PIT replay)**: passes `make verify`, Time Machine fixture, >= 15 bps friction, and parameter-neighborhood stability.
- **QSL-2 (30-session shadow ledger)**: appends `signal_ledger.jsonl` in headless watch without expanding live risk scope.
- **QSL-3 (Validated readiness)**: requires `python -m market_data.signal_audit` returning `PROMOTE_QSL3` (`net_excess > 0`, `gate_value_add > 0`, `payoff_ratio >= 1.20`, unstopped `> 1.5 ATR` MAE rate `<= 15%`). Any breach triggers automatic rollback (`VETO_REBUILD`).

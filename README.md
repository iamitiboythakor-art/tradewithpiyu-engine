# Strategy Lab — Auto-Engine (MULTI-STRATEGY, MGC1! 1H)

A multi-strategy auto-engine for Payal: it watches gold price data and
runs her registered strategies to detect setups, then writes the
signals out as JSON so a website can show them — one engine, many
strategies. When ANY registered strategy's setup forms, its signal is
written out (the notification layer reads these files).

> **PAPER TRADING ONLY. This engine NEVER places trades, NEVER uses real
> money, and needs NO paid API or credentials.** It only *detects*
> setups. Any trade is placed by hand, in Paper Trading, after reading
> the signal.

## The strategy registry — how strategies are added

`engine.py` has a `STRATEGIES` list at the top. **Adding a strategy is
one dict entry — no engine rewrite.** Each entry is:

| Field | What it means |
|---|---|
| `id` | Short stable key (`chain4-best`). Used in signal JSON + log dedupe. |
| `name` | Display name for the website banner / cards. |
| `pine` | Pine source file this mirrors (in `~/workspace/`). |
| `entry_filter` | `"both"` (OB or FVG — v13 family) \| `"fvg"` (FVG only) \| `"ob"` (OB only). The **only** logic switch between strategies. |
| `rr` | That strategy's own TP = rr × risk. |
| `tp_ladder` | RR levels carried on the signal for display / partial exits. |
| `zone_tol_mult`, `atr_mult` | Zone tolerance × ATR, ATR stop multiplier. |
| `use_bias`, `use_volume` | 4H EMA bias filter, volume filter (both OFF unless a backtest says otherwise). |
| `status` | `"live"` = proven, in the banner. `"candidate"` = promising but unproven — signals go to `signals_fvg.json` / `signals_all.json` ONLY, never the banner, until forward validation passes. |
| `backtest` | TradingView backtest summary, for display only. The engine never tunes to match it. |

### Worked example — adding strategy #3

Say a new strategy is proven (backtested PF > best, DD < 10%): Chain 5
v1, an OB-only entry at RR 3.0. Add this one entry to `STRATEGIES` in
`engine.py` — nothing else changes:

```python
{
    "id": "chain5-ob",
    "name": "Chain 5 v1 — OB-only entry, RR 3.0",
    "pine": "gc1-smc-chain5-v1.pine",
    "entry_filter": "ob",
    "rr": 3.0,
    "tp_ladder": [3.0],
    "zone_tol_mult": 0.5,
    "atr_mult": 2.0,
    "use_bias": True,
    "use_volume": False,
    "status": "live",          # or "candidate" until forward-tested
    "backtest": {
        "source": "TradingView MGC1! 1H, Jan 27-Nov 28 2026",
        "trades": 19, "win_rate_pct": 52.63,
        "net_profit_usd": 19000.00, "profit_factor": 2.90,
        "max_dd_pct": 6.10,
    },
},
```

Next run, `engine.py` runs it on the same data, prints its diagnostics,
adds its latest signal to `signals_all.json`, and logs its signals
tagged `chain5-ob`. If its status is `"live"` and it is the first live
entry, it does NOT replace the banner — the banner always shows the
first `"live"` strategy in the list (`LIVE_STRATEGY_ID`); re-order the
list or change that line to promote a new best.

### Why the v13 family is ONE registry entry, not five

The RR ladder (v13 RR 2.5, Chain 4 v2 RR 3.0, v3 RR 3.5, v4 RR 4.0,
v5 RR 5.0) is the SAME entries with different TPs — running all five
as separate strategies would spam 5 notifications for one setup. So
the family runs once, as `chain4-best` at the current best RR (5.0),
and carries the other levels as a **TP ladder** on the same signal:
TP at 2.5R, 3R, 3.5R, 4R, 5R. One setup, one notification, five exits.

## Strategies registered now

| # | id | Strategy | Status | Backtest (TradingView) |
|---|---|---|---|---|
| 1 | `chain4-best` | Chain 4 v5 — v13 family, RR 5.0 (Sweep → BOS → OB/FVG, 4H EMA bias, ATR 2.0 SL, ~1% risk) | **LIVE** — the banner signal | 17 trades, 47.06%, +$31,803.35, PF 4.072, DD 5.82% |
| 2 | `chain3-fvg` | Chain 3 v2 — FVG-only entry, RR 2.5 (same chain, OB ignored) | **CANDIDATE** — only 6 Pine trades; needs December forward validation before going live | 6 trades, 66.67%, +$7,763.56, PF 4.897, DD 1.27% |

## What it does

1. Downloads 1H candles for Micro Gold (`MGC=F`, COMEX) from Yahoo's
   free chart API (no API key) and caches them in `data/`.
2. Rebuilds the 4H EMA 50/200 bias from the 1H closes (NY-local 4h bins).
3. Runs EVERY registered strategy bar-by-bar on the same data —
   confirmed pivots (5/5) → liquidity sweep → BOS within 15 bars →
   entry on retracement into the zone (per `entry_filter`) within 15
   bars, zone tolerance 0.5× ATR, 4H EMA bias ON, volume OFF, session
   OFF, SL = ATR(14)×2.0, TP = RR× risk, ~1% risk, 2–3 MGC contracts.
4. Prints every signal with its TP ladder, simulates the trade exits
   (SL/TP on bar high/low) for validation only, and writes:
   - `signals.json` — the **latest** signal of the LIVE best strategy
     (`chain4-best`), single-object format — **the website banner reads
     this, and the format is unchanged from the old v13 engine** (all
     old keys present, plus `strategyId`, `strategyName`,
     `strategyStatus`, `rr`, `tpLadder`, `backtest`).
   - `signals_all.json` — **NEW**: array with the latest signal of
     EVERY registered strategy (live + candidate), each tagged with
     strategy id, name and status — so the website can later show one
     banner/card per strategy.
   - `signals_fvg.json` — latest `chain3-fvg` (candidate) signal only,
     unchanged shape. Never the banner.
   - `signal_log.jsonl` — every signal ever found, one JSON object per
     line, tagged with its strategy id (re-runs do not duplicate:
     deduped on strategy + signal time + direction).
   - `signal_log_fvg.jsonl` — FVG candidate log only.

## How to run

```bash
cd ~/workspace/strategy-lab
python3 engine.py              # uses the cached candles
python3 engine.py --refresh    # re-download candles from Yahoo
python3 engine.py --symbol GC=F --refresh   # full-size Gold instead
python3 engine.py --start 2026-06-01 --end 2026-11-29 --refresh
```

Needs only Python 3 + `pandas` + `requests` (both already installed in
the system Python). The `venv/` folder in this directory was only used
to test `yfinance` — the engine itself does **not** use yfinance (see
below) and does not need the venv.

## Data source — what it is and what it isn't

| Item | Detail |
|---|---|
| Source | Yahoo Finance chart API v8 (`query2.finance.yahoo.com`), free, no key |
| Symbol | `MGC=F` — Micro Gold futures, COMEX (same underlying as MGC1!) |
| Delay | **~15 minutes** (Yahoo's public futures feed is delayed; it is not real-time) |
| Coverage | 1H bars, Jan 2 – Nov 27 2026 (5,193 bars after dropping nulls) |
| Why Yahoo | `yfinance` (the usual wrapper) timed out from this machine, but the raw chart API answers fine over plain HTTPS — so the engine calls the API directly with `requests`. Stooq was tried too, but it demands a JavaScript browser check and cannot be fetched with curl. |
| Fallback not needed | XAUUSD spot was the planned fallback, but `MGC=F` worked, so the engine runs on real Micro Gold futures data. |

**Why "delayed is fine":** the live strategy trades the 1H timeframe
and fires ~2 setups a month. A 15-minute data delay does not change a
1H setup.

## Schedule — and what changes for intraday

The GitHub Actions schedule (3×/day: 09:00, 15:00, 21:00 IST) is fine
for 1H strategies — a setup lives for hours, and the next scheduled
run catches it. **Intraday strategies (15m/5m) will need a faster
schedule later** (e.g. every 15 minutes while their session window is
open) — the registry already supports them (same `entry_filter` /
`rr` fields), but the GitHub workflow's cron must be tightened when
the first intraday strategy goes live, and the 15-minute Yahoo delay
must be accounted for in its backtest (delayed fills).

## Validation — engine vs the TradingView backtests

### chain4-best (RR 5.0) — fresh Yahoo download, 5,193 bars

| Metric | Engine (Python) | Chain 4 v5 backtest (Pine) |
|---|---|---|
| Sweeps (L/S) | 492 (257/235) | 460 (241/219) |
| BOS / Armed | 39 / 39 | 40 / 40 |
| Entries | **17** | **17** |
| Closed trades / wins | 17 / 6 (35.29%) | 17 / 8 (47.06%) |
| Net PnL | +$18,834.80 | +$31,803.35 |
| Profit factor | 2.73 | 4.072 |
| Max drawdown | 5.46% | 5.82% |

**Strongest single check:** the engine's latest signal is
**SHORT 3816.5 | SL 3850.3 | TP 3647.3 (5R) | Qty 3 | Risk $1,015**
(Nov 18, 2026), with TP ladder 2.5R 3731.9 / 3R 3715.0 / 3.5R 3698.0 /
4R 3681.1 / 5R 3647.3 — the entry/SL match the old v13 engine's latest
signal exactly (SHORT 3816.5 | SL 3850.3 | TP 3731.9 at 2.5R), and the
2.5R ladder rung reproduces the old TP to the cent. The logic is the
same; the data vendor is the only difference.

The Python engine reproduces the RR-ladder *effect* even though its
absolute numbers run below Pine's: at RR 2.5 it gave PF 2.04 / net
+$10,264.73, at RR 5.0 PF 2.73 / net +$18,834.80 — PF and net rise
with RR in Python just as in Pine (2.488 → 4.072, +$15,644 →
+$31,803). One entry differs from the old run (17 vs 18): the Oct 29
SHORT never fires because the Oct 22 trade's 5R target keeps it open
longer and the position gate blocks the next setup — the same reason
Pine v5 has 17 trades vs v13's 20.

### chain3-fvg (FVG-only) — exact reproduction of the old standalone run

| Metric | Engine (Python) | Chain 3 v2 backtest (Pine) |
|---|---|---|
| Entries | **5** | **6** |
| Closed trades / wins | 5 / 2 (40.00%) | 6 / 4 (66.67%) |
| Net PnL | +$2,726.50 | +$7,763.56 |
| Profit factor | 1.99 | 4.897 |
| Max drawdown | 1.80% | 1.27% |

All 5 signals are identical to the old `engine_fvg.py` run (Apr 19
SHORT 4774.7, May 10 SHORT 4700.2, Aug 7 LONG 4356.4, Oct 2 SHORT
4156.3, Oct 7 SHORT 4168.6). Directionally consistent (selective,
positive, tiny DD) but weaker than Pine — Pine's PF 4.897 was partly
small-sample + vendor luck. Still a candidate, NOT live.

### Refactor equivalence proof

The refactored runner was checked against the old single-strategy
engine by re-running the v13 config (RR 2.5, entry "both") through
`run_strategy`: **18 entries, identical signal times, entries, SLs and
TPs, PF 2.04, net +$10,264.73, win rate 44.44% — byte-identical to
the old engine's output.** The refactor changed no logic, only the
plumbing around it. The old file is kept as `engine_v13_single.py`.

**Why the counts are close but not identical (reported honestly, not
tuned away):**
- Different data vendor: Yahoo `MGC=F` (front-month) vs TradingView's
  `MGC1!` continuous contract — OHLC differs slightly bar to bar, and
  the OB/FVG zone is a narrow band, so the number of bars dipping into
  it is the most sensitive count. Entries and PF are in the same
  ballpark.
- Entry is taken at the signal bar's CLOSE (like the v13 LIVE
  indicator's label); TradingView fills strategy orders at the NEXT
  bar's open.
- Risk is a fixed $1,000/trade (1% of $100,000); the backtest sized
  off a moving equity.
- Simulated exits use bar high/low with no commission/slippage; if SL
  and TP are both hit in one bar, the SL is counted (conservative).
- 4H bars are aligned to 00/04/08/12/16/20 America/New_York.
- The engine found a bug in its own first version while validating:
  pandas `resample("4h")` on a tz-aware index anchors bins in UTC, so
  after the March DST change the 4H bias silently went missing for
  ~87% of bars (only 3 entries). It now groups by the NY-local
  `floor("4h")` — the fix is documented in `build_4h_bias()`.

## Files

| File | What it is |
|---|---|
| `engine.py` | The multi-strategy engine. Reads nothing but price data; writes only JSON/CSV. |
| `engine_v13_single.py` | Backup of the old single-strategy (v13, RR 2.5) engine, before the registry refactor. |
| `engine_fvg.py` | Old standalone FVG-only runner — **superseded by the registry** (its logic now lives in `engine.py` as `chain3-fvg`); kept for reference. Its old log id `chain3v2` is aliased to `chain3-fvg` in `engine.py` so history is never double-logged. |
| `signals.json` | Latest LIVE signal — the website's LIVE SIGNAL banner reads this (single-object format, unchanged). |
| `signals_all.json` | Latest signal of EVERY registered strategy (array). |
| `signals_fvg.json` | Latest candidate (FVG) signal only. |
| `signal_log.jsonl` | Append-only history of every signal, tagged by strategy. |
| `signal_log_fvg.jsonl` | Append-only history of FVG candidate signals. |
| `data/MGC_F_1h.csv` | Cached 1H candles (re-download with `--refresh`). |
| `README.md` | This file. |
| `venv/` | Leftover test venv for yfinance — not needed by the engine. |

## Status of the latest signals

- **chain4-best (LIVE):** SHORT 3816.5, Nov 18 — marked `"historical"`
  (fired 9 days before the last available bar, Nov 27), so it is **not**
  a fresh trade to take. `"fresh"` means the signal fired within 5 days
  of the latest bar. A new run with `--refresh` picks up the newest bars.
- **chain3-fvg (CANDIDATE):** SHORT 4168.6, Oct 7 — also `"historical"`.
  It stays out of the banner until its December forward validation
  passes (re-run mid-December once December bars exist).

## What this is NOT (yet)

- Not connected to any website — the website reads `signals.json` (and
  later `signals_all.json` for per-strategy cards).
- Not real-time — 15-minute delayed Yahoo data, run on demand / 3× day
  on GitHub Actions.
- Not a trading bot — it cannot and will not place orders.
- Not yet multi-strategy on GitHub — the GitHub repo still runs the old
  single-strategy engine; this refactor is local-only until validated
  and pushed separately.

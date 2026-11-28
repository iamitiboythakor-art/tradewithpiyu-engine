# Strategy Lab — Auto-Engine PROTOTYPE (v13, MGC1! 1H)

A first prototype of Payal's auto-engine: it watches gold price data and
runs her best strategy (v13) to detect setups, then writes the signals
out as JSON so a website can show them.

> **PAPER TRADING ONLY. This engine NEVER places trades, NEVER uses real
> money, and needs NO paid API or credentials.** It only *detects*
> setups. Any trade is placed by hand, in Paper Trading, after reading
> the signal.

## What it does

1. Downloads 1H candles for Micro Gold (`MGC=F`, COMEX) from Yahoo's
   free chart API (no API key) and caches them in `data/`.
2. Rebuilds the 4H EMA 50/200 bias from the 1H closes.
3. Runs the v13 logic bar-by-bar — confirmed pivots (5/5) → liquidity
   sweep → BOS within 15 bars → entry on retracement into the Order
   Block (3 bars before BOS) or FVG within 15 bars, zone tolerance
   0.5× ATR, 4H EMA bias ON, volume OFF, session OFF, SL = ATR(14)×2.0,
   TP = 2.5× risk, ~1% risk, 2–3 MGC contracts.
4. Prints every signal, simulates the trade exits (SL/TP on bar high/low)
   for validation only, and writes:
   - `signals.json` — the **latest** signal (what the website banner reads)
   - `signal_log.jsonl` — every signal ever found, one JSON object per
     line (re-runs do not duplicate: deduped on signal time + direction)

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

**Why "delayed is fine":** v13 trades the 1H timeframe and fires
~2 setups a month. A 15-minute data delay does not change a 1H setup.

## Validation — engine vs the TradingView v13 backtest

Reference (TradingView, MGC1! 1H, Jan 27–Nov 28 2026): 20 entries,
55% win rate, +$15,643.74, PF 2.488, DD 5.57%, sweeps 460, BOS 40.

Engine run (Yahoo MGC=F 1H, Jan 2–Nov 27 2026, simulated exits, no
commission/slippage):

| Metric | Engine | v13 backtest |
|---|---|---|
| Sweeps (L/S) | 492 (257/235) | 460 (241/219) |
| BOS / Armed | 39 / 39 | 40 / 40 |
| In-zone bars | 152 | 315 |
| Blocked by bias | 134 | 269 |
| Entries | **18** | **20** |
| Closed trades / wins | 18 / 8 (44.44%) | 20 / 11 (55.00%) |
| Net PnL | +$10,264.73 | +$15,643.74 |
| Profit factor | 2.04 | 2.488 |
| Max drawdown | 4.83% | 5.57% |

**Strongest single check:** the engine's latest signal is
**SHORT 3816.5 | SL 3850.3 | TP 3731.9 | Qty 3 | Risk $1,015**
(Nov 18, 2026) — the v13 LIVE indicator on TradingView shows the same
last signal: **SHORT 3816.8 | SL 3850.7 | TP 3732.0 | Qty 3 |
Risk $1,017.66**. Same direction, same size, prices within $0.40.
The logic is the same; the data vendor is the only difference.

**Why the counts are close but not identical (reported honestly, not
tuned away):**
- Different data vendor: Yahoo `MGC=F` (front-month) vs TradingView's
  `MGC1!` continuous contract — OHLC differs slightly bar to bar, and
  the OB/FVG zone is a narrow band, so the number of bars dipping into
  it (152 vs 315) is the most sensitive count. Entries (18 vs 20) and
  PF (2.04 vs 2.49) are in the same ballpark.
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
| `engine.py` | The engine. Reads nothing but price data; writes only JSON/CSV. |
| `signals.json` | Latest signal — the website's LIVE SIGNAL banner reads this. |
| `signal_log.jsonl` | Append-only history of every signal found. |
| `data/MGC_F_1h.csv` | Cached 1H candles (re-download with `--refresh`). |
| `README.md` | This file. |
| `venv/` | Leftover test venv for yfinance — not needed by the engine. |

## Status of the latest signal

The latest signal (SHORT 3816.5, Nov 18) is marked `"historical"` —
it fired 9 days before the last available bar (Nov 27), so it is **not**
a fresh trade to take. `"fresh"` means the signal fired within 5 days
of the latest bar. A new run with `--refresh` picks up the newest bars.

## What this is NOT (yet)

- Not connected to any website — the website will read `signals.json`.
- Not real-time — 15-minute delayed Yahoo data, run on demand.
- Not a trading bot — it cannot and will not place orders.
- Next steps (Phase 2): run it on a schedule (cron), point the
  website banner at `signals.json`, and later swap in a real-time feed
  (TradingView subscription / broker API) when going live.

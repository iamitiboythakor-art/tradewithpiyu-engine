# tradewithpiyu — SMC v13 Engine (GitHub Actions, free)

This repo runs Payal's SMC v13 strategy engine in the background, for free,
using GitHub Actions. It never places trades and never uses real money.

## What it does

Every run (3x a day: 09:00, 15:00, 21:00 IST, plus manual runs from the
Actions tab) it:

1. Downloads free delayed 1H candles for Micro Gold futures (`MGC=F`,
   Yahoo Finance chart API, ~15 min delayed).
2. Runs the v13 strategy logic from `engine.py` (liquidity sweep → BOS →
   Order Block / FVG entry, 4H EMA bias, ATR 2.0 SL, RR 2.5, ~1% risk).
3. Writes the latest signal to `signals.json` and appends every signal to
   `signal_log.jsonl`, then commits both back to this repo.

The tradewithpiyu website reads `signals.json` from this repo and shows the
latest signal in its LIVE SIGNAL banner.

## Setup (one time, ~5 minutes)

1. Create a free GitHub account (if you don't have one) at github.com.
2. Create a new repository (public is fine and free; private also works
   within the free Actions minutes — this engine uses ~90 minutes/month,
   the free allowance is 2,000).
3. Upload all files from this folder into the repo (including `.github/`).
4. Go to the repo's **Actions** tab → click **"SMC v13 Engine"** →
   **Run workflow** to test it once. Check that `signals.json` updates.
5. That's it — the schedule takes over from there. No server, no cost.

## Files

- `engine.py` — the strategy engine (Python, pandas + requests only).
- `signals.json` — the latest signal (what the website banner shows).
- `signal_log.jsonl` — every signal the engine has found, one per line.
- `data/MGC_F_1h.csv` — cached candles (refreshed each run).
- `ENGINE_README.md` — full engine documentation and validation notes.
- `.github/workflows/run-engine.yml` — the schedule.

## Notes

- Data is delayed ~15 minutes. On the 1H timeframe with ~2 setups a month,
  that delay does not matter for paper trading.
- The engine's numbers are close to, but not identical to, the TradingView
  v13 backtest (different data vendor: Yahoo front-month vs TradingView
  continuous contract). See `ENGINE_README.md` for the honest comparison.
- Before going live with real money, Payal will take a TradingView
  subscription for real-time data + alerts and connect it with the engine.

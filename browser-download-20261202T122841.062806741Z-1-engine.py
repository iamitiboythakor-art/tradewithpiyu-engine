#!/usr/bin/env python3
"""
Strategy Lab — Auto-Engine (MULTI-STRATEGY, MGC1! 1H)
=====================================================
Watches gold price data (FREE, delayed Yahoo Finance feed) and runs
Payal's registered strategies in Python to detect setups. It writes
each detected signal to signals.json (latest, live best), signals_all.json
(latest per strategy) and signal_log.jsonl (append-only history).

*** PAPER TRADING ONLY. THIS SCRIPT NEVER PLACES TRADES, NEVER USES
    REAL MONEY, AND NEEDS NO PAID API OR CREDENTIALS. ***
It only *detects* setups. Payal places any trade herself, by hand,
in Paper Trading, after reading the signal.

Why multi-strategy (Payal's decision, 2026-11-28)
--------------------------------------------------
ONE engine must hold MORE THAN 5 best profitable strategies; whenever
ANY strategy's setup forms, it notifies. New proven strategies are
added to the STRATEGY REGISTRY below — one dict entry, no engine
rewrite (see README.md for a worked example).

HONEST CONSTRAINT, designed around, not hidden: right now there is
only ONE proven strategy family — the v13 chain. RR 2.5/3.0/3.5/4.0/5.0
(v13, Chain 4 v2–v5) are the SAME entries with different TPs, NOT 5
separate strategies. Running all 5 as separate strategies would spam
5 notifications for one setup. So the family runs ONCE, at the current
best RR (5.0, Chain 4 v5), and carries the other RR levels as a TP
LADDER on the same signal (TP at 2.5R, 3R, 3.5R, 4R, 5R).

Logic mirror
------------
Mirrors the Pine files exactly (same inputs):
  pivots ta.pivothigh/low 5/5 (confirmed 5 bars late) -> last confirmed
  pivot high/low; sweep = wick takes out last confirmed pivot and close
  comes back inside; BOS = close breaks the FROZEN pivot level within
  15 bars of the sweep (close-cross); OB = 3 bars before the BOS bar;
  FVG only when a real gap exists; entry on retracement into OB *or*
  FVG (or FVG-only, per strategy) within 15 bars of BOS, zone tolerance
  0.5x ATR; 4H EMA 50/200 bias ON; volume OFF; session OFF; ATR(14) x 2.0
  SL; TP = RR x risk (per strategy); risk 1% of $100,000 ($1,000);
  qty = max(1, round(1000 / (slDist * $10))) MGC contracts.

Known approximations vs TradingView (see README.md for the full list):
  * Data is Yahoo MGC=F (COMEX Micro Gold front-month), not
    TradingView's MGC1! continuous contract — bars can differ slightly.
  * Yahoo data is delayed ~15 min (futures) and has gaps (null bars).
  * Entry is taken at the signal bar's CLOSE (like the v13 LIVE
    indicator's label); TradingView fills strategy orders at the
    NEXT bar's open.
  * Position exits are simulated on bar high/low; if SL and TP are both
    hit in one bar the loss (SL) is counted (conservative).
  * 4H bars are aligned to 00/04/08/12/16/20 America/New_York.
  * ta.ema is seeded with the SMA of the first N values (Pine behaviour);
    ta.atr uses Wilder's RMA seeded the same way.

Usage
-----
  python3 engine.py [--symbol MGC=F] [--refresh] [--start YYYY-MM-DD]
                    [--end YYYY-MM-DD]
  Data is cached in data/<symbol>_1h.csv; use --refresh to re-download.
"""
import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

# --------------------------------------------------------------------------
# Shared inputs (the v13 family base — DO NOT change; backtested values)
# --------------------------------------------------------------------------
PIVOT_LEN = 5
MAX_AFTER_SWEEP = 15
MAX_AFTER_BOS = 15
ATR_LEN = 14
RISK_PCT = 1.0
ACCT_SIZE = 100_000.0          # fixed account size for sizing (v13 used equity)
POINT_VALUE = 10.0             # $10 per $1 move per MGC contract
EMA_FAST_LEN = 50              # 4H EMA fast
EMA_SLOW_LEN = 200             # 4H EMA slow

BASE = Path(__file__).resolve().parent
DATA_DIR = BASE / "data"
SIGNALS_JSON = BASE / "signals.json"          # banner: LIVE best, single object
SIGNALS_ALL_JSON = BASE / "signals_all.json"  # latest signal per strategy
SIGNALS_FVG_JSON = BASE / "signals_fvg.json"  # candidate file (unchanged)
SIGNAL_LOG = BASE / "signal_log.jsonl"        # all strategies, tagged
SIGNAL_LOG_FVG = BASE / "signal_log_fvg.jsonl"

YAHOO_URL = "https://query2.finance.yahoo.com/v8/finance/chart/{symbol}"
# Yahoo's public futures feed is delayed; 15 min is the documented delay.
DATA_DELAY_MINUTES = 15


# --------------------------------------------------------------------------
# STRATEGY REGISTRY — adding a strategy = ONE dict entry here. Nothing
# else in this file needs to change. See README.md for a worked example.
#
# Fields:
#   id            short, stable key — used in signal JSON + log dedupe.
#   name          display name (website banner / cards).
#   pine          Pine source file this mirrors (in ~/workspace/).
#   entry_filter  "both" (OB or FVG — v13 family) | "fvg" (FVG only) |
#                 "ob" (OB only). This is the ONLY logic switch.
#   rr            strategy TP = rr x risk (its own backtested RR).
#   tp_ladder     RR levels carried on the signal for display/partial
#                 exits. For the v13 family this is the whole RR ladder
#                 (2.5/3.0/3.5/4.0/5.0) — one setup, one notification,
#                 five TP levels — NOT five strategies.
#   zone_tol_mult zone tolerance x ATR (0.5 in v13).
#   atr_mult      ATR stop multiplier (2.0 in v13).
#   use_bias      4H EMA 50/200 bias filter on/off.
#   use_volume    volume filter on/off (OFF in every strategy so far;
#                 v8 proved it hurts — keep OFF unless a new backtest
#                 says otherwise).
#   status        "live" = proven, in the banner + notifications.
#                 "candidate" = promising but UNPROVEN — its signals go
#                 to signals_fvg.json / signals_all.json ONLY, never
#                 into signals.json (the banner), until its forward
#                 validation passes.
#   backtest      TradingView backtest summary, for display only. The
#                 engine never tunes to match it.
# --------------------------------------------------------------------------
STRATEGIES = [
    {
        "id": "chain4-best",
        "name": "Chain 4 v5 — v13 family, RR 5.0",
        "pine": "gc1-smc-chain4-v5.pine",
        "entry_filter": "both",
        "rr": 5.0,
        "tp_ladder": [2.5, 3.0, 3.5, 4.0, 5.0],
        "zone_tol_mult": 0.5,
        "atr_mult": 2.0,
        "use_bias": True,
        "use_volume": False,
        "status": "live",
        "backtest": {
            "source": "TradingView MGC1! 1H, Jan 27-Nov 28 2026",
            "trades": 17, "win_rate_pct": 47.06,
            "net_profit_usd": 31803.35, "profit_factor": 4.072,
            "max_dd_pct": 5.82,
        },
    },
    {
        "id": "chain3-fvg",
        "name": "Chain 3 v2 — FVG-only entry",
        "pine": "gc1-smc-chain3-v2.pine",
        "entry_filter": "fvg",
        "rr": 2.5,
        "tp_ladder": [2.5],
        "zone_tol_mult": 0.5,
        "atr_mult": 2.0,
        "use_bias": True,
        "use_volume": False,
        "status": "candidate",
        "backtest": {
            "source": "TradingView MGC1! 1H, Jan 27-Nov 28 2026",
            "trades": 6, "win_rate_pct": 66.67,
            "net_profit_usd": 7763.56, "profit_factor": 4.897,
            "max_dd_pct": 1.27,
            "note": "Only 6 trades — needs December forward validation "
                    "before going live.",
        },
    },
]

# The banner (signals.json) always shows the first LIVE strategy.
LIVE_STRATEGY_ID = next(s["id"] for s in STRATEGIES if s["status"] == "live")

# Old log files used different ids for the same strategies before the
# registry existed ("v13" for the RR-2.5 family run, "chain3v2" for the
# FVG-only run). Dedupe normalises old ids through this map so history
# is never re-logged under a new name. "v13" is deliberately NOT aliased
# to "chain4-best": RR 2.5 vs RR 5.0 are different TPs, so their log
# entries are genuinely different signals.
ID_ALIASES = {"chain3v2": "chain3-fvg"}


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------
def fetch_yahoo_1h(symbol: str, start: str, end: str) -> pd.DataFrame:
    """Fetch 1H candles from Yahoo's free chart API (no key needed)."""
    period1 = int(time.mktime(time.strptime(start, "%Y-%m-%d")))
    period2 = int(time.mktime(time.strptime(end, "%Y-%m-%d")))
    params = {"period1": period1, "period2": period2,
              "interval": "1h", "includePrePost": "false"}
    r = requests.get(YAHOO_URL.format(symbol=symbol), params=params,
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status()
    payload = r.json()
    result = (payload.get("chart") or {}).get("result")
    if not result:
        err = (payload.get("chart") or {}).get("error") or {}
        raise RuntimeError(f"Yahoo returned no data for {symbol}: {err}")
    res = result[0]
    ts = res.get("timestamp") or []
    quote = (res.get("indicators") or {}).get("quote", [{}])[0]
    df = pd.DataFrame({
        "time": pd.to_datetime(ts, unit="s", utc=True),
        "open": quote.get("open"),
        "high": quote.get("high"),
        "low": quote.get("low"),
        "close": quote.get("close"),
        "volume": quote.get("volume"),
    })
    df = df.dropna(subset=["close"]).sort_values("time")
    df = df.drop_duplicates(subset=["time"]).reset_index(drop=True)
    return df


def load_data(symbol: str, start: str, end: str, refresh: bool) -> pd.DataFrame:
    """Load 1H candles from cache, or download them from Yahoo."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cache = DATA_DIR / f"{symbol.replace('=', '_')}_1h.csv"
    if cache.exists() and not refresh:
        df = pd.read_csv(cache, parse_dates=["time"])
        df["time"] = pd.to_datetime(df["time"], utc=True)
        print(f"[data] loaded {len(df)} cached 1H bars from {cache}")
        return df
    print(f"[data] downloading {symbol} 1H candles from Yahoo "
          f"({start} .. {end}) ...")
    df = fetch_yahoo_1h(symbol, start, end)
    df.to_csv(cache, index=False)
    print(f"[data] downloaded {len(df)} bars, cached to {cache}")
    return df


# --------------------------------------------------------------------------
# Indicators (Pine-faithful: ta.ema / ta.atr seeded with SMA, Wilder RMA)
# --------------------------------------------------------------------------
def ema_sma_seeded(values, length):
    """Pine ta.ema: first value is the SMA of the first `length` closes."""
    out = [None] * len(values)
    if len(values) < length:
        return out
    seed = sum(values[:length]) / length
    out[length - 1] = seed
    alpha = 2.0 / (length + 1)
    prev = seed
    for i in range(length, len(values)):
        prev = alpha * values[i] + (1.0 - alpha) * prev
        out[i] = prev
    return out


def atr_rma(high, low, close, length=14):
    """Pine ta.atr: Wilder's RMA of true range, seeded with SMA."""
    n = len(close)
    tr = [high[0] - low[0]]
    for i in range(1, n):
        tr.append(max(high[i] - low[i],
                      abs(high[i] - close[i - 1]),
                      abs(low[i] - close[i - 1])))
    out = [None] * n
    if n < length:
        return out
    seed = sum(tr[:length]) / length
    out[length - 1] = seed
    prev = seed
    for i in range(length, n):
        prev = (prev * (length - 1) + tr[i]) / length
        out[i] = prev
    return out


def sma(values, length):
    out = [None] * len(values)
    if len(values) < length:
        return out
    window = sum(values[:length])
    out[length - 1] = window / length
    for i in range(length, len(values)):
        window += values[i] - values[i - length]
        out[i] = window / length
    return out


def pivot_confirmed(values, left=5, right=5, is_high=True):
    """ta.pivothigh/low: bar i is a pivot if it beats `left` bars before
    it (strictly) and `right` bars after it (>=, so equal highs don't
    double-count). Returns {confirmation_bar_index: pivot_value} — the
    pivot is only *known* `right` bars after it forms, like in Pine."""
    conf = {}
    n = len(values)
    for i in range(left, n - right):
        if is_high:
            if values[i] > max(values[i - left:i]) and \
               values[i] >= max(values[i + 1:i + right + 1]):
                conf[i + right] = values[i]
        else:
            if values[i] < min(values[i - left:i]) and \
               values[i] <= min(values[i + 1:i + right + 1]):
                conf[i + right] = values[i]
    return conf


def pine_round(x):
    """Pine math.round: halves round away from zero (Python round() is
    banker's rounding, so do it by hand for positive values)."""
    return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))

# --------------------------------------------------------------------------
# Strategy runner — one function for every registry entry. The ONLY logic
# switch between strategies is cfg["entry_filter"] ("both" | "fvg" |
# "ob") plus cfg["rr"] / cfg["zone_tol_mult"] / cfg["atr_mult"] /
# cfg["use_bias"] / cfg["use_volume"]. Mirrors the Pine files bar by bar.
# --------------------------------------------------------------------------
def run_strategy(df, ema_fast_4h, ema_slow_4h, cfg):
    """Run one registry strategy over 1H bars. Returns (signals, trades, diag)."""
    rr_mult = cfg["rr"]
    zone_tol_mult = cfg["zone_tol_mult"]
    atr_mult = cfg["atr_mult"]
    use_bias = cfg["use_bias"]
    use_volume = cfg["use_volume"]
    entry_filter = cfg["entry_filter"]

    highs = df["high"].tolist()
    lows = df["low"].tolist()
    closes = df["close"].tolist()
    vols = [0.0 if v is None or (isinstance(v, float) and math.isnan(v))
            else float(v) for v in df["volume"].tolist()]
    times = df["time"].tolist()
    n = len(df)

    atr = atr_rma(highs, lows, closes, ATR_LEN)
    sma_vol = sma(vols, 20)
    ph_conf = pivot_confirmed(highs, PIVOT_LEN, PIVOT_LEN, is_high=True)
    pl_conf = pivot_confirmed(lows, PIVOT_LEN, PIVOT_LEN, is_high=False)

    # --- state (mirrors the Pine `var`s) ---
    last_ph = None
    last_pl = None
    sweep_dir = 0          # 1 = swept low (long idea), -1 = swept high
    sweep_bar = None
    bos_level_long = None
    bos_level_short = None
    armed_long = False
    armed_short = False
    bos_bar = None
    ob_top_l = ob_bot_l = ob_top_s = ob_bot_s = None
    fvg_top_l = fvg_bot_l = fvg_top_s = fvg_bot_s = None

    diag = {"sweeps_l": 0, "sweeps_s": 0, "bos": 0, "armed": 0,
            "zone_bars": 0, "bias_blocked": 0, "vol_blocked": 0,
            "ob_only": 0, "entries": 0}
    signals = []
    trades = []
    position = None  # mirrors strategy.position_size != 0

    for i in range(n):
        # 1. Confirmed pivots (updated first, exactly like Pine).
        if i in ph_conf:
            last_ph = ph_conf[i]
        if i in pl_conf:
            last_pl = pl_conf[i]

        atr_val = atr[i]
        if atr_val is None:
            continue
        zone_tol = atr_val * zone_tol_mult

        # 2. Sweep vs the last CONFIRMED pivot (wick out, close back in).
        sweep_low = (last_pl is not None and lows[i] < last_pl
                     and closes[i] > last_pl)
        sweep_high = (last_ph is not None and highs[i] > last_ph
                      and closes[i] < last_ph)
        if sweep_low:
            diag["sweeps_l"] += 1
            sweep_dir, sweep_bar = 1, i
            bos_level_long, bos_level_short = last_ph, None
        if sweep_high:
            diag["sweeps_s"] += 1
            sweep_dir, sweep_bar = -1, i
            bos_level_short, bos_level_long = last_pl, None

        # 3. Expire a stale sweep.
        if sweep_bar is not None and i - sweep_bar > MAX_AFTER_SWEEP:
            sweep_dir = 0

        # 4. BOS: close breaks the FROZEN pivot level within 15 bars.
        bos_long = (sweep_dir == 1 and bos_level_long is not None
                    and sweep_bar is not None
                    and i - sweep_bar <= MAX_AFTER_SWEEP
                    and closes[i] > bos_level_long
                    and i > 0 and closes[i - 1] <= bos_level_long)
        bos_short = (sweep_dir == -1 and bos_level_short is not None
                     and sweep_bar is not None
                     and i - sweep_bar <= MAX_AFTER_SWEEP
                     and closes[i] < bos_level_short
                     and i > 0 and closes[i - 1] >= bos_level_short)
        if bos_long or bos_short:
            diag["bos"] += 1
        if bos_long:
            armed_long, armed_short = True, False
            bos_bar = i
            diag["armed"] += 1
            ob_top_l = max(highs[i - 3:i])   # 3 bars BEFORE the BOS bar
            ob_bot_l = min(lows[i - 3:i])
            if lows[i] > highs[i - 2]:       # real bullish FVG only
                fvg_top_l, fvg_bot_l = lows[i], highs[i - 2]
            else:
                fvg_top_l = fvg_bot_l = None
            sweep_dir = 0
        if bos_short:
            armed_short, armed_long = True, False
            bos_bar = i
            diag["armed"] += 1
            ob_top_s = max(highs[i - 3:i])
            ob_bot_s = min(lows[i - 3:i])
            if highs[i] < lows[i - 2]:       # real bearish FVG only
                fvg_top_s, fvg_bot_s = lows[i - 2], highs[i]
            else:
                fvg_top_s = fvg_bot_s = None
            sweep_dir = 0

        # 5. Expire a stale BOS setup.
        if armed_long and bos_bar is not None and i - bos_bar > MAX_AFTER_BOS:
            armed_long = False
        if armed_short and bos_bar is not None and i - bos_bar > MAX_AFTER_BOS:
            armed_short = False

        # 6. Entry zone: retracement into OB/FVG — the ONE logic switch.
        in_ob_long = (ob_top_l is not None and lows[i] <= ob_top_l + zone_tol
                      and closes[i] > ob_bot_l - zone_tol)
        in_fvg_long = (fvg_top_l is not None and lows[i] <= fvg_top_l + zone_tol
                       and closes[i] > fvg_bot_l - zone_tol)
        in_ob_short = (ob_top_s is not None and highs[i] >= ob_bot_s - zone_tol
                       and closes[i] < ob_top_s + zone_tol)
        in_fvg_short = (fvg_top_s is not None
                        and highs[i] >= fvg_bot_s - zone_tol
                        and closes[i] < fvg_top_s + zone_tol)
        if entry_filter == "fvg":        # Chain 3 v2: FVG ONLY, OB ignored
            in_zone_long = in_fvg_long
            in_zone_short = in_fvg_short
        elif entry_filter == "ob":       # OB ONLY, FVG ignored
            in_zone_long = in_ob_long
            in_zone_short = in_ob_short
        else:                            # "both": v13 family
            in_zone_long = in_ob_long or in_fvg_long
            in_zone_short = in_ob_short or in_fvg_short

        # 4H bias for this 1H bar (None until 200 4H closes exist).
        bias_long = bias_short = None
        if ema_fast_4h[i] is not None and ema_slow_4h[i] is not None:
            bias_long = ema_fast_4h[i] > ema_slow_4h[i]
            bias_short = ema_fast_4h[i] < ema_slow_4h[i]
        bias_ok_long = (not use_bias) or bool(bias_long)
        bias_ok_short = (not use_bias) or bool(bias_short)

        # 7. Diagnostics (same counters as the Pine table).
        zone_long = armed_long and in_zone_long
        zone_short = armed_short and in_zone_short
        if zone_long or zone_short:
            diag["zone_bars"] += 1
        if zone_long and not bias_ok_long:
            diag["bias_blocked"] += 1
        if zone_short and not bias_ok_short:
            diag["bias_blocked"] += 1
        vol_ok_raw = (sma_vol[i] is not None and vols[i] > sma_vol[i] * 1.0)
        vol_ok = (not use_volume) or vol_ok_raw
        if zone_long and bias_ok_long and not vol_ok_raw:
            diag["vol_blocked"] += 1
        if zone_short and bias_ok_short and not vol_ok_raw:
            diag["vol_blocked"] += 1
        if armed_long and in_ob_long and not in_fvg_long:
            diag["ob_only"] += 1
        if armed_short and in_ob_short and not in_fvg_short:
            diag["ob_only"] += 1

        # 8. Exit the open position first (SL/TP on bar high/low, only on
        #    bars after the entry bar — the Pine `bar_index > entryBar`
        #    guard). If both hit in one bar, the SL is counted (conservative).
        #    The simulated exit uses the strategy's OWN RR tp; the
        #    tp_ladder is display-only.
        if position is not None and i > position["entry_bar"]:
            if position["direction"] == "LONG":
                hit_sl = lows[i] <= position["sl"]
                hit_tp = highs[i] >= position["tp"]
            else:
                hit_sl = highs[i] >= position["sl"]
                hit_tp = lows[i] <= position["tp"]
            if hit_sl or hit_tp:
                won = hit_tp and not hit_sl
                pnl = ((position["tp"] if won else position["sl"])
                       - position["entry"]) * position["qty"] * POINT_VALUE
                if position["direction"] == "SHORT":
                    pnl = -pnl
                trades.append({**position,
                               "exit_bar": i, "exit_time": times[i].isoformat(),
                               "won": won, "pnl_usd": round(pnl, 2)})
                position = None

        # 9. Signal: armed + bias + in-zone, and flat (position_size == 0).
        long_sig = armed_long and bias_ok_long and in_zone_long \
            and vol_ok and position is None
        short_sig = armed_short and bias_ok_short and in_zone_short \
            and vol_ok and position is None
        if long_sig or short_sig:
            diag["entries"] += 1
            direction = "LONG" if long_sig else "SHORT"
            entry = closes[i]
            sl_dist = atr_val * atr_mult
            sl = entry - sl_dist if long_sig else entry + sl_dist
            tp = entry + sl_dist * rr_mult if long_sig \
                else entry - sl_dist * rr_mult
            qty_raw = (ACCT_SIZE * RISK_PCT / 100.0) / (sl_dist * POINT_VALUE)
            qty = max(1, pine_round(qty_raw))
            risk_usd = qty * sl_dist * POINT_VALUE
            # TP ladder: same entry/SL, TP at each ladder RR level.
            tp_ladder = [
                {"rr": r,
                 "tp": round(entry + sl_dist * r, 1) if long_sig
                       else round(entry - sl_dist * r, 1)}
                for r in cfg["tp_ladder"]
            ]
            sig = {
                "strategy": cfg["id"],          # legacy key (old: "v13")
                "strategyId": cfg["id"],
                "strategyName": cfg["name"],
                "strategyStatus": cfg["status"],
                "rr": rr_mult,
                "direction": direction,
                "entry": round(entry, 1),
                "sl": round(sl, 1),
                "tp": round(tp, 1),
                "tpLadder": tp_ladder,
                "qty": qty,
                "riskUsd": round(risk_usd, 2),
                "atr": round(atr_val, 2),
                "signalTime": times[i].isoformat(),
                "signalBar": i,
                "backtest": dict(cfg["backtest"]),
            }
            signals.append(sig)
            position = {"direction": direction, "entry": entry,
                        "sl": sl, "tp": tp, "qty": qty,
                        "entry_bar": i, "entry_time": times[i].isoformat(),
                        "risk_usd": round(risk_usd, 2)}
            if long_sig:
                armed_long = False
            else:
                armed_short = False

    return signals, trades, diag


def build_4h_bias(df):
    """4H EMA 50/200 mapped onto each 1H bar.

    Pine: request.security(syminfo.tickerid, "240", ta.ema(close, N),
    lookahead=barmerge.lookahead_on). On historical bars that means the
    1H bar uses its containing 4H bar's FINAL EMA value, so we build 4H
    bars (00/04/08/12/16/20 America/New_York — TradingView aligns the
    240 timeframe to the exchange timezone), compute the EMAs on 4H
    closes, and map each 1H bar to its 4H bin's EMA.
    (Live bars repaint until their 4H bar closes — same as Pine.)

    NOTE: pandas resample("4h") on a tz-aware index anchors bins in UTC,
    so after a DST change its bins no longer line up with NY-local
    00/04/08... boundaries. We therefore group by the NY-local
    floor("4h") instead — that is the fix for the first version of this
    function, which silently left ~87% of bars with no bias."""
    ny_time = df["time"].dt.tz_convert("America/New_York")
    bins = ny_time.dt.floor("4h")
    bars4h = df.assign(_bin=bins).groupby("_bin", sort=True)["close"].last()
    ema_fast = ema_sma_seeded(bars4h.tolist(), EMA_FAST_LEN)
    ema_slow = ema_sma_seeded(bars4h.tolist(), EMA_SLOW_LEN)
    mapping = {t: (f, s) for t, f, s in zip(bars4h.index, ema_fast, ema_slow)}
    fast = [mapping.get(b, (None, None))[0] for b in bins]
    slow = [mapping.get(b, (None, None))[1] for b in bins]
    return fast, slow


# --------------------------------------------------------------------------
# Validation stats (simulated trades — no commission/slippage)
# --------------------------------------------------------------------------
def simulate_stats(trades):
    closed = list(trades)
    wins = [t for t in closed if t["won"]]
    gross_win = sum(t["pnl_usd"] for t in wins)
    gross_loss = -sum(t["pnl_usd"] for t in closed if not t["won"])
    net = gross_win - gross_loss
    pf = (gross_win / gross_loss) if gross_loss > 0 else float("inf")
    win_rate = (len(wins) / len(closed) * 100.0) if closed else 0.0
    equity = [100000.0]
    for t in closed:
        equity.append(equity[-1] + t["pnl_usd"])
    peak, max_dd = equity[0], 0.0
    for e in equity:
        peak = max(peak, e)
        max_dd = max(max_dd, (peak - e) / peak * 100.0)
    return {"closed": len(closed), "wins": len(wins), "win_rate": win_rate,
            "net": net, "gross_win": gross_win, "gross_loss": gross_loss,
            "pf": pf, "max_dd": max_dd}


def position_open(trades, signals):
    """True if the last signal has no matching closed trade yet."""
    if not signals:
        return False
    last = signals[-1]
    return not any(t["entry_time"] == last["signalTime"] for t in trades)


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------
def append_to_log(signals, symbol, log_path):
    """Append genuinely new signals to a .jsonl log. Dedupe is scoped to
    (strategyId, signalTime, direction) so re-runs don't duplicate
    history AND different strategies may log the same bar. Old log
    entries (pre-registry, key "strategy": "v13") are read through the
    same key, so the old v13 history is never re-logged."""
    seen = set()
    if log_path.exists():
        for line in log_path.read_text().splitlines():
            try:
                old = json.loads(line)
                old_id = old.get("strategyId") or old.get("strategy")
                seen.add((ID_ALIASES.get(old_id, old_id),
                          old["signalTime"], old["direction"]))
            except (json.JSONDecodeError, KeyError):
                continue
    new = 0
    with log_path.open("a") as fh:
        for sig in signals:
            key = (sig["strategyId"], sig["signalTime"], sig["direction"])
            if key in seen:
                continue
            fh.write(json.dumps({**sig, "symbol": symbol,
                                 "timeframe": "1H"}, sort_keys=True) + "\n")
            seen.add(key)
            new += 1
    return new


def enrich_latest(sig, symbol, last_bar_time):
    """Add banner fields to a strategy's latest signal (status, source,
    last bar, generation time). Keeps every old signals.json key."""
    latest = dict(sig)
    sig_time = pd.Timestamp(latest["signalTime"])
    age_days = (last_bar_time - sig_time).total_seconds() / 86400.0
    latest["status"] = "fresh" if age_days <= 5 else "historical"
    latest["symbol"] = symbol
    latest["timeframe"] = "1H"
    latest["source"] = "Yahoo Finance chart API (free, delayed)"
    latest["dataDelayMinutes"] = DATA_DELAY_MINUTES
    latest["lastBarTime"] = last_bar_time.isoformat()
    latest["generatedAt"] = datetime.now(timezone.utc).isoformat()
    return latest


def print_strategy_report(cfg, signals, trades, diag):
    """Diagnostics + simulated trades for one strategy (mirror of the
    Pine table, with that strategy's own backtest as reference)."""
    ref = cfg["backtest"]
    stats = simulate_stats(trades)
    pf = stats["pf"]
    print(f"\n========== {cfg['name']} ({cfg['id']}) — "
          f"status: {cfg['status']} =====")
    print(f"Sweeps (L/S): {diag['sweeps_l'] + diag['sweeps_s']} "
          f"({diag['sweeps_l']} / {diag['sweeps_s']})   "
          f"[Pine ref: {ref.get('sweeps', 'n/a')}]")
    print(f"BOS total:    {diag['bos']}")
    print(f"Armed:        {diag['armed']}")
    print(f"In-zone bars: {diag['zone_bars']}")
    print(f"Blocked bias: {diag['bias_blocked']}")
    print(f"Blocked vol:  {diag['vol_blocked']} (info only, filter OFF)")
    print(f"OB-only bars: {diag['ob_only']}")
    print(f"Entries:      {diag['entries']}   "
          f"[Pine ref: {ref['trades']}]")
    print("---------- simulated trades (no commission/slippage) ----------")
    print(f"Closed trades: {stats['closed']}  |  Wins: {stats['wins']}  |  "
          f"Win rate: {stats['win_rate']:.2f}%   "
          f"[Pine ref: {ref['trades']} / {ref['win_rate_pct']:.2f}%]")
    print(f"Net PnL: ${stats['net']:,.2f}  |  "
          f"Gross win ${stats['gross_win']:,.2f}  |  "
          f"Gross loss ${stats['gross_loss']:,.2f}")
    print(f"Profit factor: {pf if pf != float('inf') else 'inf'}   "
          f"[Pine ref: {ref['profit_factor']}]")
    print(f"Max drawdown: {stats['max_dd']:.2f}%   "
          f"[Pine ref: {ref['max_dd_pct']}%]")
    print(f"Open position at end: "
          f"{signals[-1]['direction'] if position_open(trades, signals) and signals else 'none'}")
    print("---------- signals ----------")
    for sig in signals:
        ladder = " | ".join(f"{t['rr']}R:{t['tp']}" for t in sig["tpLadder"])
        print(f"{sig['signalTime']}  {sig['direction']:5s}  entry "
              f"{sig['entry']}  SL {sig['sl']}  TP {sig['tp']}  "
              f"qty {sig['qty']}  risk ${sig['riskUsd']:.0f}  "
              f"ladder [{ladder}]")


def main():
    ap = argparse.ArgumentParser(description="Strategy Lab auto-engine "
                                 "— multi-strategy on MGC1! 1H (paper only)")
    ap.add_argument("--symbol", default="MGC=F",
                    help="Yahoo symbol (default MGC=F, Micro Gold COMEX)")
    ap.add_argument("--start", default="2026-01-01")
    ap.add_argument("--end", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    ap.add_argument("--refresh", action="store_true",
                    help="re-download data instead of using the cache")
    args = ap.parse_args()

    df = load_data(args.symbol, args.start, args.end, args.refresh)
    if df.empty:
        print("[error] no data — aborting")
        sys.exit(1)
    print(f"[data] {args.symbol} 1H: {len(df)} bars, "
          f"{df['time'].iloc[0]} .. {df['time'].iloc[-1]} (UTC)")

    ema_fast_4h, ema_slow_4h = build_4h_bias(df)
    last_bar_time = df["time"].iloc[-1]

    # --- run every registered strategy on the SAME data ---
    latest_by_id = {}
    all_signals = []
    for cfg in STRATEGIES:
        signals, trades, diag = run_strategy(df, ema_fast_4h, ema_slow_4h, cfg)
        print_strategy_report(cfg, signals, trades, diag)
        all_signals.extend(signals)
        if signals:
            latest_by_id[cfg["id"]] = enrich_latest(
                signals[-1], args.symbol, last_bar_time)

    if not latest_by_id:
        print("\n[output] no signals found in any strategy — nothing written")
        sys.exit(0)

    # --- signals.json: SINGLE object, LIVE best strategy only (banner) ---
    # Backward-compatible: same single-object format as the old v13
    # engine, every old key present, plus strategyId / tpLadder / backtest.
    live_latest = latest_by_id.get(LIVE_STRATEGY_ID)
    if live_latest is not None:
        SIGNALS_JSON.write_text(json.dumps(live_latest, indent=2,
                                           sort_keys=True))
        print(f"\n[output] signals.json <- {LIVE_STRATEGY_ID} "
              f"({live_latest['status']}, {live_latest['direction']} "
              f"{live_latest['entry']}) — banner format unchanged")

    # --- signals_all.json: latest signal of EVERY strategy (live + candidate) ---
    all_latest = [latest_by_id[cfg["id"]] for cfg in STRATEGIES
                  if cfg["id"] in latest_by_id]
    SIGNALS_ALL_JSON.write_text(json.dumps(all_latest, indent=2,
                                           sort_keys=True))
    print(f"[output] signals_all.json <- {len(all_latest)} strategies: "
          + ", ".join(f"{s['strategyId']} ({s['strategyStatus']}, "
                      f"{s['direction']} {s['entry']})" for s in all_latest))

    # --- signals_fvg.json: candidate file, unchanged shape (FVG only) ---
    fvg_latest = latest_by_id.get("chain3-fvg")
    if fvg_latest is not None:
        SIGNALS_FVG_JSON.write_text(json.dumps(fvg_latest, indent=2,
                                               sort_keys=True))
        print(f"[output] signals_fvg.json <- chain3-fvg "
              f"({fvg_latest['status']}, {fvg_latest['direction']} "
              f"{fvg_latest['entry']}) — candidate only, never the banner")

    # --- logs: main log (all strategies, tagged) + FVG log (candidate) ---
    added = append_to_log(all_signals, args.symbol, SIGNAL_LOG)
    print(f"[output] signal_log.jsonl: +{added} new, "
          f"{len(all_signals)} signals in this run")
    fvg_signals = [s for s in all_signals if s["strategyId"] == "chain3-fvg"]
    added_fvg = append_to_log(fvg_signals, args.symbol, SIGNAL_LOG_FVG)
    print(f"[output] signal_log_fvg.jsonl: +{added_fvg} new, "
          f"{len(fvg_signals)} FVG signals in this run")
    print("\nDone. This engine NEVER trades — signals are for paper "
          "trading only.")


if __name__ == "__main__":
    main()

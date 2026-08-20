"""
STANDALONE backtest — "Top-10 24h gainers" special-long strategy.
=================================================================
Idea under test: whenever a coin CROSSES INTO the top-10 24h gainers list, open a
SPECIAL LONG on it, bypassing every entry gate. Exits are IDENTICAL to the live
special trades (bot.py):
    - auto leverage 5-7x picked from the coin's recent hourly volatility
    - hard floor  = -20% of margin
    - ladder stop (ratchets up on peak): +25%->break-even, +50%->+25%, +75%->+50%
    - full take-profit at +100% of margin
    - max hold 72h backstop
Fees: 0.05% taker per side, charged on notional (scaled by leverage).

This file DOES NOT import or modify any bot logic. It only reuses the public,
read-only market-data helpers in data.py. Run it directly:

    python backtest_gainers.py                 # 15m, 60 days (defaults)
    python backtest_gainers.py --days 30       # override window
    python backtest_gainers.py --top 10 --minvol 50e6

Caveats baked into the output (read them before trusting the numbers):
  1. SURVIVORSHIP BIAS — klines exist only for CURRENTLY listed perps. Coins that
     pumped into the top-10 and were later delisted are simply absent. A gainers
     strategy targets exactly that population, so results skew optimistic/incomplete.
  2. The gainers list is RECONSTRUCTED from klines (close[t]/close[t-24h]-1), ranked
     within the liquid (>= --minvol) crypto-perp universe. Not byte-identical to what
     Binance's UI showed live.
  3. INTRABAR FILL AMBIGUITY — on 15m bars we can't see the 1s path. When a bar
     touches both a stop and the TP, we default to STOP-FIRST (conservative). The
     report also runs a TP-FIRST pass so you can see the spread.
"""
import os
import sys
import json
import time
import argparse

import numpy as np
import pandas as pd
import requests

import data as mdata   # read-only public-data helpers (no keys, no bot logic)

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, ".bt_cache")
FUT_HOSTS = ["https://fapi.binance.com"]
SPOT_HOSTS = ["https://data-api.binance.vision", "https://api.binance.com"]

# ---- special-trade parameters (loaded from risk_rules.json so we match live) ----
def load_params_raw():
    return json.load(open(os.path.join(HERE, "risk_rules.json")))


def load_params():
    r = load_params_raw()
    return {
        "lev_min":   int(r.get("special_leverage_min", 5)),
        "lev_max":   int(r.get("special_leverage_max", 7)),
        "vol_calm":  float(r.get("special_vol_calm_pct", 1.0)),
        "vol_wild":  float(r.get("special_vol_wild_pct", 3.0)),
        "hard_margin":   float(r.get("special_stop_margin_pct", 20.0)),
        "target_margin": float(r.get("special_target_margin_pct", 100.0)),
        "ladder":    r.get("special_stop_ladder", [[25, 0], [50, 25], [75, 50]]),
        "max_hold_h": float(r.get("special_runner_max_hold_hours", 72)),
        "min_vol":   float(r.get("special_min_volume", 50_000_000)),
        "trade_pct": float(r.get("trade_pct_of_capital", 0.10)),
        "slots":     int(r.get("special_slots", 3)),
        "oi_pct":    float(r.get("oi_gate_pct", 2.0)),
    }

FEE = 0.0005   # taker fee per side (Binance futures market order)


# ----------------------------- data fetching --------------------------------
def _klines_page(symbol, interval, start_ms, end_ms, limit=1500):
    """One page of klines. Futures first (matches the trading universe), spot fallback."""
    p = {"symbol": symbol, "interval": interval, "startTime": start_ms,
         "endTime": end_ms, "limit": limit}
    for hosts, path, lim in ((FUT_HOSTS, "/fapi/v1/klines", 1500),
                             (SPOT_HOSTS, "/api/v3/klines", 1000)):
        try:
            pp = dict(p); pp["limit"] = min(limit, lim)
            r = requests.get(hosts[0] + path, params=pp, timeout=20)
            if r.status_code == 200:
                return r.json()
        except Exception:
            continue
        # try the spot mirror host too
        if hosts is SPOT_HOSTS:
            try:
                r = requests.get(SPOT_HOSTS[1] + path, params=pp, timeout=20)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                pass
    return []


def fetch_klines(symbol, interval, start_ms, end_ms):
    """Full history [start, end] with disk cache. Returns df[time_ms, open,high,low,close,volume]."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache = os.path.join(CACHE_DIR, f"{symbol}_{interval}_{start_ms}_{end_ms}.parquet")
    if os.path.exists(cache):
        try:
            return pd.read_parquet(cache)
        except Exception:
            pass
    rows, cur = [], start_ms
    step_ms = _interval_ms(interval)
    while cur < end_ms:
        page = _klines_page(symbol, interval, cur, end_ms)
        if not page:
            break
        rows.extend(page)
        last_open = page[-1][0]
        nxt = last_open + step_ms
        if nxt <= cur:            # no progress -> stop
            break
        cur = nxt
        if len(page) < 1000:      # last (short) page
            break
        time.sleep(0.12)          # be polite to the public endpoint
    if not rows:
        return pd.DataFrame(columns=["t", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows).iloc[:, :6]
    df.columns = ["t", "open", "high", "low", "close", "volume"]
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = df[c].astype(float)
    df["t"] = df["t"].astype("int64")
    df = df.drop_duplicates("t").sort_values("t").reset_index(drop=True)
    df = df[(df["t"] >= start_ms) & (df["t"] <= end_ms)].reset_index(drop=True)
    try:
        df.to_parquet(cache)
    except Exception:
        pass
    return df


def _interval_ms(interval):
    n = int(interval[:-1]); u = interval[-1]
    return n * {"m": 60_000, "h": 3_600_000, "d": 86_400_000}[u]


def fetch_oi(symbol, interval, start_ms, end_ms):
    """Open-interest history (futures only). Returns Series {timestamp_ms: sumOpenInterest}.
    Binance retains only ~5 days of OI history, and 5m granularity only ~1.7 days — so for a multi-day
    window we use 15m snapshots. Empty Series if unavailable (caller then FAILS CLOSED)."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache = os.path.join(CACHE_DIR, f"OI_{symbol}_{interval}_{start_ms}_{end_ms}.parquet")
    if os.path.exists(cache):
        try:
            df = pd.read_parquet(cache)
            return pd.Series(df["oi"].values, index=df["ts"].values)
        except Exception:
            pass
    rows, cur = [], start_ms
    step = _interval_ms(interval)
    while cur < end_ms:
        try:
            r = requests.get(FUT_HOSTS[0] + "/futures/data/openInterestHist",
                             params={"symbol": symbol, "period": interval, "limit": 500,
                                     "startTime": cur, "endTime": end_ms}, timeout=20)
            d = r.json()
        except Exception:
            break
        if not isinstance(d, list) or not d:
            break
        rows.extend(d)
        nxt = d[-1]["timestamp"] + step
        if nxt <= cur or len(d) < 500:
            break
        cur = nxt
        time.sleep(0.12)
    if not rows:
        return pd.Series(dtype=float)
    df = pd.DataFrame(rows)
    ts = df["timestamp"].astype("int64").values
    oi = df["sumOpenInterest"].astype(float).values
    s = pd.Series(oi, index=ts)
    s = s[~s.index.duplicated()].sort_index()
    try:
        pd.DataFrame({"ts": s.index.values, "oi": s.values}).to_parquet(cache)
    except Exception:
        pass
    return s


def oi_rising_at(s, t_det, bar_ms, lb_bars, pct):
    """Mirror client.oi_rising: True if OI rose >= pct% over the last lb_bars*bar_ms. Returns
    None when the data is unavailable at either end -> caller FAILS CLOSED (no confirmation, no trade)."""
    if s is None or len(s) == 0:
        return None
    now = s.get(t_det)
    then = s.get(t_det - lb_bars * bar_ms)
    if now is None or then is None or then <= 0 or pd.isna(now) or pd.isna(then):
        return None
    return (now / then - 1) * 100 >= pct


# ----------------------------- leverage (mirrors bot.py) --------------------
def pick_leverage(hourly_closes, P):
    """bot.py:_special_leverage — hourly-return std over last 24h; calm->max, wild->min."""
    if len(hourly_closes) < 6:
        return P["lev_min"]
    rets = pd.Series(hourly_closes).pct_change().dropna().tail(24)
    vol = float(rets.std() * 100) if len(rets) else 0.0
    lo, hi, calm, wild = P["lev_min"], P["lev_max"], P["vol_calm"], P["vol_wild"]
    if vol <= calm:
        return hi
    if vol >= wild:
        return lo
    frac = (vol - calm) / (wild - calm)
    return int(round(hi - frac * (hi - lo)))


# ----------------------------- exit simulation ------------------------------
def ladder_stop_margin(peak, P):
    s = -P["hard_margin"]
    for trig, sl in P["ladder"]:
        if peak >= trig:
            s = sl
    return s


def simulate_exit(sym_df, i0, lev, P, bars_max, optimistic=False):
    """Replay one special LONG from bar i0 (entry at that bar's OPEN). LONG only.
    Returns (exit_idx, gross_margin_ret_pct, reason). Fees handled by caller."""
    entry = float(sym_df["open"].iloc[i0])
    if entry <= 0:
        return i0, 0.0, "bad-entry"
    tgt = P["target_margin"]
    hard = P["hard_margin"]
    peak = 0.0
    stop_m = -hard                       # current stop in margin terms (rung 0 = -20%)
    end = min(i0 + bars_max, len(sym_df) - 1)
    for i in range(i0, end + 1):
        hi = float(sym_df["high"].iloc[i])
        lo = float(sym_df["low"].iloc[i])
        m_low = (lo / entry - 1) * 100 * lev      # worst margin this bar (long)
        m_high = (hi / entry - 1) * 100 * lev     # best margin this bar
        hit_stop = m_low <= stop_m
        hit_tp = m_high >= tgt
        if hit_stop and hit_tp:
            # both touched in one bar -> assumption decides the fill
            if optimistic:
                return i, tgt, "TP(ambig)"
            return i, stop_m, ("stop-BE" if stop_m == 0 else
                               (f"stop+{stop_m:.0f}" if stop_m > 0 else "stop-floor")) + "(ambig)"
        if hit_stop:
            return i, stop_m, ("stop-BE" if stop_m == 0 else
                               (f"stop+{stop_m:.0f}" if stop_m > 0 else "stop-floor"))
        # update peak from the high, then re-ratchet the stop
        peak = max(peak, m_high)
        if hit_tp:
            return i, tgt, "TP+100"
        stop_m = ladder_stop_margin(peak, P)
    # ran out of bars / max-hold -> close at last close
    px = float(sym_df["close"].iloc[end])
    return end, (px / entry - 1) * 100 * lev, "timeout"


# ----------------------------- main backtest --------------------------------
def run(interval="15m", days=60, top_n=10, min_vol=None, universe_cap=0, use_oi=False):
    P = load_params()
    if min_vol is not None:
        P["min_vol"] = min_vol
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - days * 86_400_000
    bar_ms = _interval_ms(interval)
    bars_24h = int(86_400_000 / bar_ms)                 # 96 for 15m
    bars_max = int(P["max_hold_h"] * 3_600_000 / bar_ms)  # 288 for 72h @15m

    print(f"== Top-{top_n} gainers special-long backtest ==")
    print(f"   interval {interval} | {days}d | liquid universe >= {P['min_vol']/1e6:.0f}M 24h vol"
          f" | lev {P['lev_min']}-{P['lev_max']}x | fee {FEE*100:.3f}%/side\n")

    # 1) universe = currently-listed liquid crypto perps (SURVIVORSHIP CAVEAT applies)
    universe = mdata.tradeable_universe(min_quote_volume=P["min_vol"])
    if not universe:
        print("!! tradeable_universe() returned nothing (futures endpoint geo-blocked?).")
        print("   Run this from the same location the bot trades from. Aborting.")
        return
    if universe_cap:
        universe = universe[:universe_cap]
    print(f"   universe: {len(universe)} coins. Fetching {interval} klines for {days}d ...")

    # 2) fetch klines for every coin, build the close/high/low panels on a shared grid
    closes, highs, lows, opens = {}, {}, {}, {}
    got = 0
    for k, sym in enumerate(universe, 1):
        df = fetch_klines(sym, interval, start_ms, end_ms)
        if len(df) < bars_24h + 5:
            continue
        df = df.set_index("t")
        closes[sym] = df["close"]; highs[sym] = df["high"]
        lows[sym] = df["low"];     opens[sym] = df["open"]
        got += 1
        if k % 25 == 0:
            print(f"     ... {k}/{len(universe)} fetched")
    print(f"   usable coins with full history: {got}\n")
    if got < 5:
        print("!! too few coins with data — aborting.")
        return

    close_panel = pd.DataFrame(closes).sort_index()
    grid = close_panel.index

    # optional: open-interest panel for the OI-rising gate (only ~5 days of history exists)
    oi_map = {}
    lb_bars = max(1, round(45 / (bar_ms / 60_000)))     # 45-min lookback -> 3 bars at 15m
    if use_oi:
        print(f"   fetching open-interest history ({interval}) for the OI-rising gate ...")
        oi_hit = 0
        for sym in closes:
            s = fetch_oi(sym, interval, start_ms, end_ms)
            if len(s):
                oi_map[sym] = s.reindex(grid, method="nearest", tolerance=bar_ms // 2)
                oi_hit += 1
        print(f"   coins with usable OI history: {oi_hit}/{len(closes)} "
              f"(rest FAIL-CLOSED -> no trade)\n")

    # 3) reconstruct the gainers ranking: 24h % change per coin, per bar
    pct24 = close_panel / close_panel.shift(bars_24h) - 1.0
    # rank each row: 1 = biggest gainer. NaN (no data / negative-only rows still rank).
    ranks = pct24.rank(axis=1, ascending=False, method="first")
    in_top = (ranks <= top_n) & pct24.notna()
    entered = in_top & ~in_top.shift(1, fill_value=False)   # crossing INTO the list

    # 4) collect entry events (enter at NEXT bar's open to avoid look-ahead)
    events = []   # (entry_time, symbol)
    idx_pos = {t: p for p, t in enumerate(grid)}
    for sym in entered.columns:
        col = entered[sym]
        for t in grid[col.values]:
            p = idx_pos[t]
            if p + 1 >= len(grid):
                continue
            events.append((grid[p + 1], sym))
    events.sort()
    print(f"   entry signals (crossings into top-{top_n}): {len(events)}\n")
    if not events:
        print("   no signals — nothing to simulate.")
        return

    # 5) simulate each trade independently, both stop-first and tp-first
    def simulate_all(optimistic):
        trades = []
        for entry_t, sym in events:
            sdf = pd.DataFrame({"open": opens[sym], "high": highs[sym],
                                "low": lows[sym], "close": closes[sym]}).dropna()
            if entry_t not in sdf.index:
                continue
            i0 = sdf.index.get_loc(entry_t)
            if isinstance(i0, slice) or i0 + 2 >= len(sdf):
                continue
            # leverage from hourly vol at entry (resample own 15m closes to 1h)
            hist = sdf["close"].iloc[:i0 + 1]
            hourly = hist.iloc[::4].tail(48).values
            lev = pick_leverage(hourly, P)
            exit_i, gross, reason = simulate_exit(sdf, i0, lev, P, bars_max, optimistic)
            net = gross - 0.1 * lev            # fees: 2 * FEE * lev, as % of margin
            hold_bars = exit_i - i0
            # OI-rising gate, evaluated at the DETECTION bar (one bar before entry) — fail-closed
            oi_ok = True
            if use_oi:
                t_det = int(entry_t) - bar_ms
                oi_ok = oi_rising_at(oi_map.get(sym), t_det, bar_ms, lb_bars, P.get("oi_pct", 2.0)) is True
            trades.append({
                "symbol": sym, "entry_time": pd.to_datetime(entry_t, unit="ms"),
                "lev": lev, "gross_margin_pct": round(gross, 1),
                "net_margin_pct": round(net, 1), "reason": reason,
                "hold_hours": round(hold_bars * bar_ms / 3_600_000, 1),
                "oi_ok": bool(oi_ok),
            })
        return pd.DataFrame(trades)

    tr_stop = simulate_all(optimistic=False)
    tr_tp = simulate_all(optimistic=True)

    _report("STOP-FIRST (conservative)", tr_stop, P, top_n)
    _report("TP-FIRST (optimistic)", tr_tp, P, top_n)

    # 6) portfolio sim (3 concurrent special slots, 10% margin each, compounding) — stop-first
    _portfolio(tr_stop, P)

    # 7) the requested variant: 1 SLOT + the testable entry filters (OI gate omitted — no history).
    #    First a no-filter 1-slot baseline to isolate the effect of the slot change vs the filters.
    exclude_bases = {e.upper() for e in load_params_raw().get("exclude_symbols", [])}
    _portfolio_seq(tr_stop, P, use_filters=False, exclude_bases=exclude_bases,
                   label="1 SLOT, NO FILTERS (isolates the slot change)")
    _portfolio_seq(tr_stop, P, use_filters=True, exclude_bases=exclude_bases,
                   label="1 SLOT + TESTABLE FILTERS (exclude-list, ban, cooldown, TP-lock; OI gate NOT applied)")
    if use_oi:
        passed = int(tr_stop["oi_ok"].sum()) if not tr_stop.empty else 0
        print(f"   [OI gate] of {len(tr_stop)} raw signals, {passed} pass OI-rising >= "
              f"{P.get('oi_pct', 2.0):.0f}% in 45m (rest fail-closed / not rising)\n")
        _portfolio_seq(tr_stop, P, use_filters=True, exclude_bases=exclude_bases, require_oi=True,
                       label="1 SLOT + FILTERS + OI-RISING GATE (the full live-special entry set)")

    out = os.path.join(HERE, "backtest_gainers_trades.csv")
    tr_stop.to_csv(out, index=False)
    print(f"\n   per-trade detail (stop-first) saved -> {out}")
    print("\n   REMINDER: survivorship bias (delisted pumpers absent) makes these "
          "numbers optimistic-leaning. The true spread of the strategy is bounded by "
          "the STOP-FIRST vs TP-FIRST rows above.")


def _report(title, tr, P, top_n):
    print(f"----- {title} -----")
    if tr.empty:
        print("   (no trades)\n"); return
    n = len(tr)
    win = (tr["net_margin_pct"] > 0).mean() * 100
    avg = tr["net_margin_pct"].mean()
    med = tr["net_margin_pct"].median()
    tp = (tr["reason"].str.startswith("TP")).mean() * 100
    floor = (tr["reason"].str.contains("floor")).mean() * 100
    be = (tr["reason"].str.contains("BE")).mean() * 100
    ladder = (tr["reason"].str.startswith("stop+")).mean() * 100
    tout = (tr["reason"] == "timeout").mean() * 100
    print(f"   trades {n} | win% {win:4.1f} | avg net/margin {avg:+.1f}% | median {med:+.1f}%")
    print(f"   avg leverage {tr['lev'].mean():.1f}x | avg hold {tr['hold_hours'].mean():.1f}h")
    print(f"   exits: TP {tp:.0f}% | ladder-stop {ladder:.0f}% | break-even {be:.0f}%"
          f" | -20%floor {floor:.0f}% | timeout {tout:.0f}%\n")


def _portfolio(tr, P, start_cap=1000.0):
    """Chronological 3-slot portfolio, 10% margin/trade, compounding. Stop-first trades."""
    if tr.empty:
        return
    print("----- PORTFOLIO (3 special slots, 10% margin/trade, compounding, stop-first) -----")
    # we need per-trade end time; approximate exit_time = entry + hold
    ev = tr.copy()
    ev["exit_time"] = ev["entry_time"] + pd.to_timedelta(ev["hold_hours"], unit="h")
    ev = ev.sort_values("entry_time").reset_index(drop=True)
    cap = start_cap
    slots_free_at = []      # list of exit-times currently occupying a slot
    taken = skipped = 0
    for _, row in ev.iterrows():
        now = row["entry_time"]
        slots_free_at = [x for x in slots_free_at if x > now]
        if len(slots_free_at) >= P["slots"]:
            skipped += 1
            continue
        margin = cap * P["trade_pct"]
        cap += margin * (row["net_margin_pct"] / 100.0)
        slots_free_at.append(row["exit_time"])
        taken += 1
    mult = cap / start_cap
    print(f"   took {taken} / skipped {skipped} (slots full) | start ${start_cap:.0f} -> "
          f"end ${cap:.0f}  ({(mult-1)*100:+.1f}%)\n")


def _bt_excluded(symbol, exclude_bases):
    """Mirror bot.py:_excluded — match the base ticker, ignoring USDT suffix and 1000/1000000 prefix."""
    up = symbol.upper()
    base = up[:-4] if up.endswith("USDT") else up
    for pre in ("1000000", "1000"):
        if base.startswith(pre) and len(base) > len(pre):
            base = base[len(pre):]
            break
    return base in exclude_bases


def _portfolio_seq(tr, P, use_filters, exclude_bases, require_oi=False, start_cap=1000.0, label=""):
    """SINGLE-slot sequential portfolio with the TESTABLE special entry filters applied statefully
    (exclude-list, 2-losses/24h ban, 30m/6h-post-win cooldown, 24h +100%-TP lockout). Compounds 10%
    margin/trade. The OI-rising gate is DELIBERATELY NOT here — Binance serves only ~5 days of OI
    history, so it cannot be evaluated over this window (would need forward/paper testing)."""
    if tr.empty:
        return
    print(f"----- {label} -----")
    ev = tr.copy()
    ev["exit_time"] = ev["entry_time"] + pd.to_timedelta(ev["hold_hours"], unit="h")
    ev["won"] = ev["net_margin_pct"] > 0
    ev["tp"] = ev["reason"].astype(str).str.startswith("TP")
    ev = ev.sort_values("entry_time").reset_index(drop=True)

    cap = start_cap
    busy_until = None; pending = None; pend_margin = 0.0
    last_close = {}; loss_times = {}; tp_lock = {}
    taken = skip_slot = skip_filt = 0
    kept = []

    def settle(p, margin):
        nonlocal cap
        cap += margin * (p["net_margin_pct"] / 100.0)
        sym = p["symbol"]
        last_close[sym] = (p["exit_time"], bool(p["won"]))
        if p["net_margin_pct"] < 0:
            loss_times.setdefault(sym, []).append(p["exit_time"])
        if p["tp"]:
            tp_lock[sym] = p["exit_time"]

    for _, row in ev.iterrows():
        now = row["entry_time"]
        if pending is not None and busy_until <= now:      # current trade has closed -> settle
            settle(pending, pend_margin); pending = None; busy_until = None
        if pending is not None:                             # slot still busy
            skip_slot += 1; continue
        sym = row["symbol"]
        if require_oi and not bool(row.get("oi_ok", False)):   # OI gate (fail-closed) — skip
            skip_filt += 1; continue
        if use_filters:
            if _bt_excluded(sym, exclude_bases):
                skip_filt += 1; continue
            lt = [x for x in loss_times.get(sym, []) if (now - x) <= pd.Timedelta(hours=24)]
            loss_times[sym] = lt
            if len(lt) >= 2:                                # 2 losses in 24h -> banned
                skip_filt += 1; continue
            lc = last_close.get(sym)
            if lc:
                closed_at, won = lc
                cd = pd.Timedelta(minutes=30)
                if won:
                    cd = max(cd, pd.Timedelta(hours=6))     # don't re-chase a winner's reversal
                if (now - closed_at) < cd:
                    skip_filt += 1; continue
            tl = tp_lock.get(sym)
            if tl is not None and (now - tl) < pd.Timedelta(hours=24):
                skip_filt += 1; continue
        pend_margin = cap * P["trade_pct"]                  # open the trade (10% of current capital)
        pending = row; busy_until = row["exit_time"]; taken += 1; kept.append(row)
    if pending is not None:                                 # settle the final open trade
        settle(pending, pend_margin)

    kdf = pd.DataFrame(kept)
    if not kdf.empty:
        win = (kdf["net_margin_pct"] > 0).mean() * 100
        tp = kdf["reason"].astype(str).str.startswith("TP").mean() * 100
        floor = kdf["reason"].astype(str).str.contains("floor").mean() * 100
        print(f"   took {taken} | skipped: slot-busy {skip_slot}, filtered-out {skip_filt}")
        print(f"   of taken: win% {win:.1f} | TP {tp:.0f}% | -20%floor {floor:.0f}%")
    print(f"   start ${start_cap:.0f} -> end ${cap:.0f}  ({(cap/start_cap-1)*100:+.1f}%)\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--minvol", type=float, default=None, help="e.g. 50e6")
    ap.add_argument("--cap", type=int, default=0, help="cap universe size (debug)")
    ap.add_argument("--oi", action="store_true", help="apply the OI-rising gate (only ~5d of data exists)")
    a = ap.parse_args()
    run(interval=a.interval, days=a.days, top_n=a.top, min_vol=a.minvol,
        universe_cap=a.cap, use_oi=a.oi)

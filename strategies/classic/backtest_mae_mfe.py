"""
STANDALONE study - where SHOULD the stop and target be for the top-10-gainers long?
===================================================================================
The live special rules demand a 1:5 payoff in price terms (stop -20% of margin, target
+100% of margin -> at 6x that is a 3.3% dip vs a 16.7% rise). Measured result: 50-59% of
trades hit the stop, only 5-8% reach the target. This script asks whether ANY stop/target
pair makes this entry work, using the paths the trades actually took.

Outputs
  1. MFE  - how far trades ever ran IN OUR FAVOUR (are big targets even reachable?)
  2. MAE  - how far they dipped AGAINST us first (is the stop inside the noise?)
  3. PATH - P(reach +X before hitting -20%)  <- the honest version of "reachable"
  4. GIVE-BACK - what happened to trades that DID reach +25% margin (the round-trip bucket)
  5. GRID - first-touch simulation over a stop x target grid: hit rates + expectancy
  6. ATR  - what the current stop is worth in volatility units

Everything is first-touch on 15m bars; when one bar spans both levels the STOP is assumed
to fill first (conservative). Fees 0.05%/side scaled by leverage. Bot code untouched.

    python backtest_mae_mfe.py --days 6 --minvol 5e6
"""
import time
import argparse

import numpy as np
import pandas as pd

import backtest_gainers as bg
import data as mdata

STOPS = [10, 15, 20, 30, 40, 50]              # candidate stop, % of margin
TARGETS = [25, 40, 50, 75, 100, 150]          # candidate target, % of margin
MFE_LEVELS = [10, 25, 40, 50, 75, 100, 150, 200]
MAE_LEVELS = [5, 10, 15, 20, 30, 40]


def collect(interval="15m", days=6, top_n=10, min_vol=5e6, cap=0):
    """Every gainer-crossing signal + the forward price path it experienced."""
    P = bg.load_params()
    bar_ms = bg._interval_ms(interval)
    end_ms = (int(time.time() * 1000) // bar_ms) * bar_ms
    start_ms = end_ms - days * 86_400_000
    bars_24h = int(86_400_000 / bar_ms)
    bars_max = int(P["max_hold_h"] * 3_600_000 / bar_ms)

    universe = mdata.tradeable_universe(min_quote_volume=min_vol)
    if cap:
        universe = universe[:cap]
    print(f"   universe {len(universe)} coins | loading {interval} klines {days}d (cached) ...")
    closes, highs, lows, opens = {}, {}, {}, {}
    for sym in universe:
        df = bg.fetch_klines(sym, interval, start_ms, end_ms)
        if len(df) < bars_24h + 5:
            continue
        df = df.set_index("t")
        closes[sym] = df["close"]; highs[sym] = df["high"]
        lows[sym] = df["low"];     opens[sym] = df["open"]
    print(f"   usable coins {len(closes)}")

    panel = pd.DataFrame(closes).sort_index()
    grid = panel.index
    pct24 = panel / panel.shift(bars_24h) - 1.0
    ranks = pct24.rank(axis=1, ascending=False, method="first")
    in_top = (ranks <= top_n) & pct24.notna()
    entered = in_top & ~in_top.shift(1, fill_value=False)
    idx_pos = {t: p for p, t in enumerate(grid)}

    recs = []
    for sym in entered.columns:
        sdf = pd.DataFrame({"open": opens[sym], "high": highs[sym],
                            "low": lows[sym], "close": closes[sym]}).dropna()
        tr_range = pd.concat([                                    # true range for ATR
            sdf["high"] - sdf["low"],
            (sdf["high"] - sdf["close"].shift()).abs(),
            (sdf["low"] - sdf["close"].shift()).abs()], axis=1).max(axis=1)
        atr = tr_range.rolling(14).mean()
        for t_det in grid[entered[sym].values]:
            p = idx_pos[t_det]
            if p + 1 >= len(grid):
                continue
            entry_t = grid[p + 1]
            if entry_t not in sdf.index:
                continue
            i0 = sdf.index.get_loc(entry_t)
            if isinstance(i0, slice) or i0 + 2 >= len(sdf):
                continue
            entry = float(sdf["open"].iloc[i0])
            if entry <= 0:
                continue
            lev = bg.pick_leverage(sdf["close"].iloc[:i0 + 1].iloc[::4].tail(48).values, P)
            end = min(i0 + bars_max, len(sdf) - 1)
            hi = sdf["high"].iloc[i0:end + 1].values
            lo = sdf["low"].iloc[i0:end + 1].values
            cl = sdf["close"].iloc[i0:end + 1].values
            a = float(atr.iloc[i0]) if not pd.isna(atr.iloc[i0]) else np.nan
            recs.append({
                "symbol": sym, "entry_time": pd.to_datetime(entry_t, unit="ms"), "lev": lev,
                "hi_m": (hi / entry - 1) * 100 * lev,      # margin % path, favourable side
                "lo_m": (lo / entry - 1) * 100 * lev,      # margin % path, adverse side
                "cl_m": (cl / entry - 1) * 100 * lev,
                "atr_pct": (a / entry * 100) if a == a else np.nan,   # ATR as % of entry price
                "pump24": float(pct24[sym].iloc[p] * 100),
            })
    print(f"   signals {len(recs)}\n")
    return recs, P


def first_touch(r, stop, target):
    """First-touch outcome for one path. Stop wins ties (conservative). Returns net margin %."""
    hit_s = np.flatnonzero(r["lo_m"] <= -stop)
    hit_t = np.flatnonzero(r["hi_m"] >= target)
    i_s = hit_s[0] if hit_s.size else np.inf
    i_t = hit_t[0] if hit_t.size else np.inf
    if i_s == np.inf and i_t == np.inf:
        return float(r["cl_m"][-1]), "timeout"
    if i_s <= i_t:
        return float(-stop), "stop"
    return float(target), "tp"


def report(recs, P):
    n = len(recs)
    fee = lambda r: 0.1 * r["lev"]          # 2 x 0.05% taker, scaled by leverage, as % of margin
    mfe = np.array([r["hi_m"].max() for r in recs])
    mae = np.array([r["lo_m"].min() for r in recs])

    print("=" * 92)
    print(f"1) MFE - how far trades EVER ran in our favour   (n={n})")
    print("=" * 92)
    print(f"   median peak {np.median(mfe):+.1f}% margin | mean {mfe.mean():+.1f}%")
    for L in MFE_LEVELS:
        print(f"   reached +{L:>3}% margin at some point : {(mfe >= L).mean()*100:5.1f}%")

    print("\n" + "=" * 92)
    print("2) MAE - how far they dipped AGAINST us")
    print("=" * 92)
    print(f"   median worst dip {np.median(mae):+.1f}% margin")
    for L in MAE_LEVELS:
        print(f"   dipped to -{L:>3}% margin at some point : {(mae <= -L).mean()*100:5.1f}%")

    print("\n" + "=" * 92)
    print("3) PATH - P(reach +X BEFORE hitting the current -20% stop)")
    print("=" * 92)
    print("   (the honest version: a peak that happens AFTER the stop fills is unreachable)")
    for L in MFE_LEVELS:
        got = 0
        for r in recs:
            hs = np.flatnonzero(r["lo_m"] <= -20)
            ht = np.flatnonzero(r["hi_m"] >= L)
            i_s = hs[0] if hs.size else np.inf
            i_t = ht[0] if ht.size else np.inf
            if i_t < i_s:
                got += 1
        print(f"   +{L:>3}% margin before -20% stop : {got/n*100:5.1f}%   ({got} trades)")

    print("\n" + "=" * 92)
    print("4) GIVE-BACK - what happens to trades that DO reach +25% margin")
    print("=" * 92)
    reached = []
    for r in recs:
        hs = np.flatnonzero(r["lo_m"] <= -20)
        ht = np.flatnonzero(r["hi_m"] >= 25)
        i_s = hs[0] if hs.size else np.inf
        i_t = ht[0] if ht.size else np.inf
        if i_t < i_s:
            reached.append((r, int(i_t)))
    print(f"   trades reaching +25% margin (before the stop): {len(reached)} of {n} "
          f"({len(reached)/n*100:.1f}%)")
    if reached:
        peaks = np.array([r["hi_m"][i:].max() for r, i in reached])
        for L in [40, 50, 75, 100, 150]:
            print(f"     ...of those, went on to +{L:>3}% : {(peaks >= L).mean()*100:5.1f}%")
        # what the CURRENT ladder would have banked on these
        cur = []
        for r, i in reached:
            v, _ = first_touch(r, 20, 100)
            cur.append(v - fee(r))
        cur = np.array(cur)
        print(f"     current rules bank on this bucket: mean {cur.mean():+.1f}% | "
              f"median {np.median(cur):+.1f}% | wins {(cur > 0).mean()*100:.0f}%")
        print(f"     a flat partial TP at +25% would have locked {25 - np.mean([fee(r) for r,_ in reached]):+.1f}% "
              f"on ALL {len(reached)} of them")

    print("\n" + "=" * 92)
    print("5) GRID - first-touch stop x target (net of fees, % of margin per trade)")
    print("=" * 92)
    print("   Each cell: mean net | TP-hit% / SL-hit%")
    hdr = "   stop \\ tgt |" + "".join(f"{t:>20}" for t in TARGETS)
    print(hdr); print("   " + "-" * (len(hdr) - 3))
    best = []
    for s in STOPS:
        cells = []
        for t in TARGETS:
            vals, tags = [], []
            for r in recs:
                v, tag = first_touch(r, s, t)
                vals.append(v - fee(r)); tags.append(tag)
            vals = np.array(vals); tags = np.array(tags)
            m = vals.mean()
            cells.append(f"{m:+6.1f} | {(tags=='tp').mean()*100:2.0f}/{(tags=='stop').mean()*100:2.0f}%")
            best.append((m, s, t, (tags == 'tp').mean()*100, (tags == 'stop').mean()*100,
                         (vals > 0).mean()*100))
        print(f"   {s:>10}% |" + "".join(f"{c:>20}" for c in cells))
    print(f"\n   CURRENT SETTING = stop 20 / target 100")
    cur = [x for x in best if x[1] == 20 and x[2] == 100][0]
    print(f"     mean {cur[0]:+.1f}% | TP {cur[3]:.0f}% | SL {cur[4]:.0f}% | win {cur[5]:.0f}%")
    best.sort(reverse=True)
    print("   BEST 5 CELLS:")
    for m, s, t, tp, sl, w in best[:5]:
        print(f"     stop {s:>2}% / target {t:>3}% -> mean {m:+6.1f}% | TP {tp:2.0f}% | "
              f"SL {sl:2.0f}% | win {w:2.0f}%")

    print("\n" + "=" * 92)
    print("6) ATR - is the current stop inside the noise?")
    print("=" * 92)
    at = np.array([r["atr_pct"] for r in recs if r["atr_pct"] == r["atr_pct"]])
    lv = np.array([r["lev"] for r in recs if r["atr_pct"] == r["atr_pct"]])
    stop_price = 20.0 / lv                      # current stop in PRICE %
    mult = stop_price / at
    print(f"   median 15m ATR at entry      : {np.median(at):.2f}% of price")
    print(f"   current stop in price terms  : {np.median(stop_price):.2f}%  (20% margin / leverage)")
    print(f"   => current stop = {np.median(mult):.2f} x ATR(15m)")
    print(f"   trades whose stop is under 1.0 x ATR : {(mult < 1).mean()*100:.0f}%")
    print(f"   trades whose stop is under 1.5 x ATR : {(mult < 1.5).mean()*100:.0f}%")
    print("   (a stop under ~1.5x ATR is inside normal bar-to-bar noise)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--days", type=int, default=6)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--minvol", type=float, default=5e6)
    ap.add_argument("--cap", type=int, default=0)
    a = ap.parse_args()
    print(f"\nMAE/MFE STUDY - top-{a.top} gainers long | {a.days}d | "
          f"{'ALL coins' if a.minvol == 0 else f'>={a.minvol/1e6:.0f}M vol'}\n")
    recs, P = collect(a.interval, a.days, a.top, a.minvol, a.cap)
    if not recs:
        raise SystemExit("no signals")
    report(recs, P)
    print("\nCAVEATS: 6 days / one regime | survivorship bias | stop-first on ambiguous bars |"
          " slippage not modelled. Grid results are IN-SAMPLE - picking the best cell is"
          " curve-fitting unless it holds up out-of-sample.")

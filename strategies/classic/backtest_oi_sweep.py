"""
STANDALONE diagnostic - does an OI-confirmation filter improve the top-10-gainers long?
=======================================================================================
Background: the live OI gate ("OI rose >= 2% in the last 45m") passes ~0 of ~500 gainer
signals. Diagnosis showed the OI surge is DISPLACED IN TIME from the price crossing, not
absent (trailing-45m OI at the crossing was mostly negative, while nearby windows hit
+3%..+24%). So this script tests backward-looking "has fresh money shown up RECENTLY?"
features instead of "is it arriving this instant?".

THIS IS A DIAGNOSTIC SWEEP, NOT A FITTED STRATEGY. It reports every cell of the grid so
you can see whether a result is a real separation or one lucky cell out of 60.

Features, all computed ONLY from bars at/before the detection bar (no look-ahead):
  A. rollmax  - max 45m OI change over any window inside the last L hours  (recommended)
  B. cum      - OI[t] / OI[t-L] - 1                     (sustained net build-up)
  C. level    - OI[t] / median(OI over prior 24h) - 1   (carrying unusual OI)

Judged by CONDITIONAL EDGE over ALL signals (not compounded P&L on ~30 one-slot trades,
which is noise-dominated): do OI-PASS signals outcome-beat OI-FAIL signals? Reported with
n, win%, median, mean, -20%-floor rate, TP rate per bucket, plus a bootstrap CI on the
mean difference (returns are fat-tailed, so the mean alone is untrustworthy).

    python backtest_oi_sweep.py --days 6 --minvol 0
    python backtest_oi_sweep.py --days 6 --minvol 5e6

Bot code is NOT imported or modified. Uses only read-only public market data.
"""
import os
import time
import argparse

import numpy as np
import pandas as pd

import backtest_gainers as bg   # standalone harness primitives (no bot logic)
import data as mdata            # read-only public data helpers

RNG = np.random.default_rng(0)

LOOKBACKS_H = [1, 2, 4, 6]
THRESHOLDS = [1.0, 2.0, 3.0, 5.0, 10.0]
MIN_BUCKET = 50          # below this, a cell is too thin to believe
SPIKE_BARS_45M = 3       # 45 minutes at 15m sampling


# --------------------------------------------------------------------------
def build_signals(interval="15m", days=6, top_n=10, min_vol=0.0, universe_cap=0):
    """Gainer-crossing signals + their simulated special-long outcome + OI features."""
    P = bg.load_params()
    bar_ms = bg._interval_ms(interval)
    # quantize the window to a bar boundary so the on-disk cache actually hits across runs
    end_ms = (int(time.time() * 1000) // bar_ms) * bar_ms
    start_ms = end_ms - days * 86_400_000
    bars_24h = int(86_400_000 / bar_ms)
    bars_max = int(P["max_hold_h"] * 3_600_000 / bar_ms)

    universe = mdata.tradeable_universe(min_quote_volume=min_vol)
    if not universe:
        raise SystemExit("!! tradeable_universe() empty (futures endpoint geo-blocked?)")
    if universe_cap:
        universe = universe[:universe_cap]
    print(f"   universe: {len(universe)} coins (minvol {min_vol/1e6:.0f}M) - fetching {interval} klines {days}d ...")

    closes, highs, lows, opens = {}, {}, {}, {}
    for k, sym in enumerate(universe, 1):
        df = bg.fetch_klines(sym, interval, start_ms, end_ms)
        if len(df) < bars_24h + 5:
            continue
        df = df.set_index("t")
        closes[sym] = df["close"]; highs[sym] = df["high"]
        lows[sym] = df["low"];     opens[sym] = df["open"]
        if k % 100 == 0:
            print(f"     ... {k}/{len(universe)}")
    print(f"   usable coins: {len(closes)}")
    if len(closes) < 5:
        raise SystemExit("!! too few coins with data")

    close_panel = pd.DataFrame(closes).sort_index()
    grid = close_panel.index
    pct24 = close_panel / close_panel.shift(bars_24h) - 1.0
    ranks = pct24.rank(axis=1, ascending=False, method="first")
    in_top = (ranks <= top_n) & pct24.notna()
    entered = in_top & ~in_top.shift(1, fill_value=False)

    # OI features per symbol, computed on the shared grid, BACKWARD-LOOKING ONLY
    print(f"   fetching OI history ({interval}) + building features ...")
    feats = {}
    oi_hit = 0
    for sym in closes:
        s = bg.fetch_oi(sym, interval, start_ms, end_ms)
        if len(s) == 0:
            continue
        oig = s.reindex(grid, method="nearest", tolerance=bar_ms // 2)
        r45 = oig / oig.shift(SPIKE_BARS_45M) - 1.0        # 45m OI change series
        f = {}
        for L in LOOKBACKS_H:
            w = int(L * 3_600_000 / bar_ms)                 # bars in L hours
            f[("rollmax", L)] = r45.rolling(w, min_periods=2).max() * 100
            f[("cum", L)] = (oig / oig.shift(w) - 1.0) * 100
        f[("level", 24)] = (oig / oig.rolling(bars_24h, min_periods=8).median() - 1.0) * 100
        feats[sym] = f
        oi_hit += 1
    print(f"   coins with OI history: {oi_hit}/{len(closes)}\n")

    idx_pos = {t: p for p, t in enumerate(grid)}
    rows = []
    for sym in entered.columns:
        col = entered[sym]
        sdf = pd.DataFrame({"open": opens[sym], "high": highs[sym],
                            "low": lows[sym], "close": closes[sym]}).dropna()
        fs = feats.get(sym)
        for t_det in grid[col.values]:
            p = idx_pos[t_det]
            if p + 1 >= len(grid):
                continue
            entry_t = grid[p + 1]                      # enter next bar's open (no look-ahead)
            if entry_t not in sdf.index:
                continue
            i0 = sdf.index.get_loc(entry_t)
            if isinstance(i0, slice) or i0 + 2 >= len(sdf):
                continue
            hourly = sdf["close"].iloc[:i0 + 1].iloc[::4].tail(48).values
            lev = bg.pick_leverage(hourly, P)
            _, gross, reason = bg.simulate_exit(sdf, i0, lev, P, bars_max, optimistic=False)
            rec = {"symbol": sym, "entry_time": pd.to_datetime(entry_t, unit="ms"),
                   "lev": lev, "net": gross - 0.1 * lev, "reason": reason}
            if fs is not None:                          # feature values AT THE DETECTION BAR
                for key, series in fs.items():
                    v = series.get(int(t_det))
                    rec[f"{key[0]}_{key[1]}"] = float(v) if v is not None and not pd.isna(v) else np.nan
            rows.append(rec)
    tr = pd.DataFrame(rows)
    print(f"   signals: {len(tr)}\n")
    return tr


# --------------------------------------------------------------------------
def _bucket_stats(x):
    if len(x) == 0:
        return dict(n=0, win=np.nan, med=np.nan, mean=np.nan, floor=np.nan, tp=np.nan)
    return dict(
        n=len(x),
        win=float((x["net"] > 0).mean() * 100),
        med=float(x["net"].median()),
        mean=float(x["net"].mean()),
        floor=float(x["reason"].astype(str).str.contains("floor").mean() * 100),
        tp=float(x["reason"].astype(str).str.startswith("TP").mean() * 100),
    )


def _boot_ci(a, b, n_boot=2000):
    """Bootstrap 95% CI on mean(a) - mean(b). Returns (lo, hi) or (nan, nan)."""
    if len(a) < 5 or len(b) < 5:
        return (np.nan, np.nan)
    av, bv = a["net"].values, b["net"].values
    diffs = np.empty(n_boot)
    for i in range(n_boot):
        diffs[i] = (RNG.choice(av, len(av), replace=True).mean()
                    - RNG.choice(bv, len(bv), replace=True).mean())
    return (float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5)))


def sweep(tr, label):
    print("=" * 100)
    print(f"CONDITIONAL-EDGE SWEEP - {label}")
    print("=" * 100)
    base = _bucket_stats(tr)
    print(f"BASELINE (all signals): n={base['n']}  win {base['win']:.1f}%  "
          f"median {base['med']:+.1f}%  mean {base['mean']:+.1f}%  "
          f"floor {base['floor']:.0f}%  TP {base['tp']:.0f}%\n")

    cols = [("rollmax", L) for L in LOOKBACKS_H] + [("cum", L) for L in LOOKBACKS_H] + [("level", 24)]
    hdr = (f"{'feature':>14} {'thr':>6} | {'nPass':>5} {'win':>5} {'med':>7} {'mean':>7} "
           f"{'floor':>6} {'TP':>4} | {'nFail':>5} {'mean':>7} {'floor':>6} | "
           f"{'dmean':>7} {'95% CI':>18}  verdict")
    print(hdr); print("-" * len(hdr))

    strong = []
    for feat, L in cols:
        c = f"{feat}_{L}"
        if c not in tr.columns:
            continue
        sub = tr[tr[c].notna()]
        if sub.empty:
            continue
        for thr in THRESHOLDS:
            ps = sub[sub[c] >= thr]; fs = sub[sub[c] < thr]
            a, b = _bucket_stats(ps), _bucket_stats(fs)
            if a["n"] == 0:
                print(f"{c:>14} {thr:>5.0f}% | {0:>5} {'-':>5} {'-':>7} {'-':>7} {'-':>6} {'-':>4} |"
                      f" {b['n']:>5} {b['mean']:>+6.1f}% {b['floor']:>5.0f}% |"
                      f" {'-':>7} {'-':>18}  no signals pass")
                continue
            lo, hi = _boot_ci(ps, fs)
            d = a["mean"] - b["mean"]
            thin = a["n"] < MIN_BUCKET or b["n"] < MIN_BUCKET
            sig = (not np.isnan(lo)) and lo > 0
            verdict = "THIN" if thin else ("SEPARATION" if sig else "no")
            if sig and not thin:
                strong.append((c, thr, a["n"], d, lo, hi, a, b))
            ci = f"[{lo:+.1f},{hi:+.1f}]" if not np.isnan(lo) else "-"
            print(f"{c:>14} {thr:>5.0f}% | {a['n']:>5} {a['win']:>4.1f}% {a['med']:>+6.1f}% "
                  f"{a['mean']:>+6.1f}% {a['floor']:>5.0f}% {a['tp']:>3.0f}% | "
                  f"{b['n']:>5} {b['mean']:>+6.1f}% {b['floor']:>5.0f}% | "
                  f"{d:>+6.1f}% {ci:>18}  {verdict}")
        print()

    n_cells = sum(1 for f, L in cols if f"{f}_{L}" in tr.columns) * len(THRESHOLDS)
    print("-" * 100)
    print(f"SUMMARY - {len(strong)} of {n_cells} cells show a positive separation with both "
          f"buckets >= {MIN_BUCKET}.")
    print(f"  Multiple-comparison note: at a 5% false-positive rate, ~{n_cells*0.05:.0f} cells "
          f"would look 'significant' by CHANCE ALONE.")
    if strong:
        print("  Cells passing the bar (treat as HYPOTHESES to forward-test, not as proof):")
        for c, thr, n, d, lo, hi, a, b in sorted(strong, key=lambda z: -z[3]):
            print(f"    {c} >= {thr:.0f}%  n={n}  dmean {d:+.1f}%  CI[{lo:+.1f},{hi:+.1f}]  "
                  f"floor {a['floor']:.0f}% vs {b['floor']:.0f}%  TP {a['tp']:.0f}% vs {b['tp']:.0f}%")
    else:
        print("  No cell clears the bar -> no evidence any OI-confirmation variant rescues this entry.")
    print()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--days", type=int, default=6)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--minvol", type=float, default=0.0)
    ap.add_argument("--cap", type=int, default=0)
    a = ap.parse_args()
    tag = f"{'ALL coins' if a.minvol == 0 else f'>={a.minvol/1e6:.0f}M vol'}, top-{a.top}, {a.days}d, {a.interval}"
    tr = build_signals(a.interval, a.days, a.top, a.minvol, a.cap)
    if tr.empty:
        raise SystemExit("no signals")
    out = os.path.join(bg.HERE, f"oi_sweep_signals_{int(a.minvol/1e6)}M.csv")
    tr.to_csv(out, index=False)
    sweep(tr, tag)
    print(f"per-signal detail -> {out}")
    print("\nCAVEATS: ~5 days of OI history only (one market regime) | survivorship bias "
          "(delisted pumpers absent) | thin-coin slippage not modelled | this is a DIAGNOSTIC "
          "SWEEP - any hit needs forward/paper testing before it means anything.")

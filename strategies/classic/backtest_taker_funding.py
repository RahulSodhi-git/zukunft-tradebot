"""
STANDALONE test - taker-buy pressure & funding-rate filters, with a PARTIAL TP.
==============================================================================
Unlike everything OI-related (5-30 days of history), both filters here have deep history,
so this runs over 60 DAYS instead of 6:
  * taker-buy volume  - already inside every kline (fields 9/10, which data.py discards)
  * funding rate      - /fapi/v1/fundingRate, ~166 days available

Exit model = the live special ladder, PLUS an optional partial take-profit:
    stop -20% margin | peak +25% -> SELL 50% and move stop to break-even
    peak +50% -> stop +25% | peak +75% -> stop +50% | +100% -> close the rest
Baseline for comparison = the same ladder with NO partial.

Filters tested at the detection bar (backward-looking only):
  taker_1h / taker_4h - share of volume that was AGGRESSIVE BUYING over that window
  funding             - last published funding rate (high positive = crowded longs)

Judged by conditional edge (PASS vs FAIL buckets) AND a day-blocked bootstrap, because
coins pump together and the naive per-trade test overstates significance.

    python backtest_taker_funding.py --days 60 --minvol 5e6

Bot code is NOT imported or modified.
"""
import os
import time
import argparse

import numpy as np
import pandas as pd
import requests

import backtest_gainers as bg
import data as mdata

RNG = np.random.default_rng(0)
FUT = "https://fapi.binance.com"
SPOT = ["https://data-api.binance.vision", "https://api.binance.com"]

TAKER_THRESHOLDS = [0.50, 0.52, 0.55, 0.58, 0.60]     # min share of volume that is taker-BUY
FUNDING_MAX = [0.100, 0.050, 0.030, 0.010, 0.000]     # max funding % allowed (crowding cap)
PARTIAL_AT = 25.0                                      # first ladder rung, % of margin
PARTIAL_FRAC = 0.50                                    # sell half there


# ---------------------------------------------------------------- data
def fetch_klines_ext(symbol, interval, start_ms, end_ms):
    """Klines INCLUDING taker-buy volume (col 9). Cached separately from bg.fetch_klines."""
    os.makedirs(bg.CACHE_DIR, exist_ok=True)
    cache = os.path.join(bg.CACHE_DIR, f"EXT_{symbol}_{interval}_{start_ms}_{end_ms}.parquet")
    if os.path.exists(cache):
        try:
            return pd.read_parquet(cache)
        except Exception:
            pass
    step = bg._interval_ms(interval)
    rows, cur = [], start_ms
    while cur < end_ms:
        page = None
        for host, path, lim in ((FUT, "/fapi/v1/klines", 1500),
                                (SPOT[0], "/api/v3/klines", 1000)):
            try:
                r = requests.get(host + path, params={"symbol": symbol, "interval": interval,
                                                      "startTime": cur, "endTime": end_ms,
                                                      "limit": lim}, timeout=20)
                if r.status_code == 200:
                    page = r.json(); break
            except Exception:
                continue
        if not page:
            break
        rows.extend(page)
        nxt = page[-1][0] + step
        if nxt <= cur:
            break
        cur = nxt
        if len(page) < 500:
            break
        time.sleep(0.1)
    if not rows:
        return pd.DataFrame(columns=["t", "open", "high", "low", "close", "volume", "tb"])
    df = pd.DataFrame(rows)
    out = pd.DataFrame({
        "t": df[0].astype("int64"),
        "open": df[1].astype(float), "high": df[2].astype(float),
        "low": df[3].astype(float), "close": df[4].astype(float),
        "volume": df[5].astype(float),
        "tb": df[9].astype(float),          # taker buy BASE asset volume
    })
    out = out.drop_duplicates("t").sort_values("t").reset_index(drop=True)
    out = out[(out["t"] >= start_ms) & (out["t"] <= end_ms)].reset_index(drop=True)
    try:
        out.to_parquet(cache)
    except Exception:
        pass
    return out


def fetch_funding(symbol, start_ms, end_ms):
    """Funding-rate history (8h). Returns Series {fundingTime_ms: rate_pct}."""
    os.makedirs(bg.CACHE_DIR, exist_ok=True)
    cache = os.path.join(bg.CACHE_DIR, f"FUND_{symbol}_{start_ms}_{end_ms}.parquet")
    if os.path.exists(cache):
        try:
            d = pd.read_parquet(cache)
            return pd.Series(d["r"].values, index=d["t"].values)
        except Exception:
            pass
    rows, cur = [], start_ms
    while cur < end_ms:
        try:
            r = requests.get(FUT + "/fapi/v1/fundingRate",
                             params={"symbol": symbol, "startTime": cur,
                                     "endTime": end_ms, "limit": 1000}, timeout=20)
            d = r.json()
        except Exception:
            break
        if not isinstance(d, list) or not d:
            break
        rows.extend(d)
        nxt = int(d[-1]["fundingTime"]) + 1
        if nxt <= cur or len(d) < 1000:
            break
        cur = nxt
        time.sleep(0.1)
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series([float(x["fundingRate"]) * 100 for x in rows],
                  index=[int(x["fundingTime"]) for x in rows])
    s = s[~s.index.duplicated()].sort_index()
    try:
        pd.DataFrame({"t": s.index.values, "r": s.values}).to_parquet(cache)
    except Exception:
        pass
    return s


# ---------------------------------------------------------------- exit model
def simulate(hi_m, lo_m, cl_m, ladder, hard, target, partial):
    """Live special ladder, optionally with a 50% partial TP at the first rung.
    Stop wins ties within a bar (conservative). Returns (net_margin_pct, tag)."""
    peak, stop_m = 0.0, -hard
    banked, remaining = 0.0, 1.0
    for i in range(len(hi_m)):
        if lo_m[i] <= stop_m:                                   # stop first (conservative)
            tag = "stop-floor" if stop_m <= -hard else ("stop-BE" if stop_m == 0 else "stop-ladder")
            return banked + remaining * stop_m, (tag + "-part" if remaining < 1.0 else tag)
        peak = max(peak, hi_m[i])
        if partial and remaining == 1.0 and hi_m[i] >= PARTIAL_AT:
            banked += PARTIAL_FRAC * PARTIAL_AT                  # bank half at the first rung
            remaining -= PARTIAL_FRAC
        if hi_m[i] >= target:
            return banked + remaining * target, "TP"
        s = -hard
        for trig, sl in ladder:
            if peak >= trig:
                s = sl
        stop_m = max(stop_m, s)                                  # ratchet only up
    return banked + remaining * cl_m[-1], "timeout"


# ---------------------------------------------------------------- build
def build(interval="15m", days=60, top_n=10, min_vol=5e6, cap=0):
    P = bg.load_params()
    bar_ms = bg._interval_ms(interval)
    end_ms = (int(time.time() * 1000) // bar_ms) * bar_ms
    start_ms = end_ms - days * 86_400_000
    bars_24h = int(86_400_000 / bar_ms)
    bars_max = int(P["max_hold_h"] * 3_600_000 / bar_ms)
    ladder = P["ladder"]; hard = P["hard_margin"]; target = P["target_margin"]

    universe = mdata.tradeable_universe(min_quote_volume=min_vol)
    if cap:
        universe = universe[:cap]
    print(f"   universe {len(universe)} coins | {interval} klines + funding, {days}d ...")
    K = {}
    for i, sym in enumerate(universe, 1):
        df = fetch_klines_ext(sym, interval, start_ms, end_ms)
        if len(df) < bars_24h + 20:
            continue
        K[sym] = df.set_index("t")
        if i % 25 == 0:
            print(f"     ... {i}/{len(universe)}")
    print(f"   usable coins {len(K)}")
    if len(K) < 5:
        raise SystemExit("too few coins")

    panel = pd.DataFrame({s: d["close"] for s, d in K.items()}).sort_index()
    grid = panel.index
    pct24 = panel / panel.shift(bars_24h) - 1.0
    ranks = pct24.rank(axis=1, ascending=False, method="first")
    in_top = (ranks <= top_n) & pct24.notna()
    entered = in_top & ~in_top.shift(1, fill_value=False)
    idx_pos = {t: p for p, t in enumerate(grid)}

    print("   fetching funding history ...")
    F = {}
    for sym in K:
        s = fetch_funding(sym, start_ms, end_ms)
        if len(s):
            F[sym] = s.reindex(grid, method="ffill")     # last published rate at each bar
    print(f"   coins with funding {len(F)}/{len(K)}\n")

    b1h = int(3_600_000 / bar_ms); b4h = 4 * b1h
    recs = []
    for sym in entered.columns:
        d = K[sym]
        tb, vol = d["tb"], d["volume"]
        tk1 = tb.rolling(b1h).sum() / vol.rolling(b1h).sum()
        tk4 = tb.rolling(b4h).sum() / vol.rolling(b4h).sum()
        f = F.get(sym)
        hi_all, lo_all, cl_all, op_all = d["high"], d["low"], d["close"], d["open"]
        for t_det in grid[entered[sym].values]:
            p = idx_pos[t_det]
            if p + 1 >= len(grid):
                continue
            entry_t = grid[p + 1]
            if entry_t not in d.index:
                continue
            i0 = d.index.get_loc(entry_t)
            if isinstance(i0, slice) or i0 + 2 >= len(d):
                continue
            entry = float(op_all.iloc[i0])
            if entry <= 0:
                continue
            lev = bg.pick_leverage(cl_all.iloc[:i0 + 1].iloc[::4].tail(48).values, P)
            end = min(i0 + bars_max, len(d) - 1)
            hi_m = (hi_all.iloc[i0:end + 1].values / entry - 1) * 100 * lev
            lo_m = (lo_all.iloc[i0:end + 1].values / entry - 1) * 100 * lev
            cl_m = (cl_all.iloc[i0:end + 1].values / entry - 1) * 100 * lev
            fee = 0.1 * lev
            base_v, base_t = simulate(hi_m, lo_m, cl_m, ladder, hard, target, partial=False)
            part_v, part_t = simulate(hi_m, lo_m, cl_m, ladder, hard, target, partial=True)
            recs.append({
                "symbol": sym, "entry_time": pd.to_datetime(entry_t, unit="ms"), "lev": lev,
                "base": base_v - fee, "base_tag": base_t,
                "part": part_v - fee, "part_tag": part_t,
                "taker_1h": float(tk1.iloc[i0 - 1]) if i0 >= 1 and not pd.isna(tk1.iloc[i0 - 1]) else np.nan,
                "taker_4h": float(tk4.iloc[i0 - 1]) if i0 >= 1 and not pd.isna(tk4.iloc[i0 - 1]) else np.nan,
                "funding": float(f.iloc[p]) if f is not None and not pd.isna(f.iloc[p]) else np.nan,
                "pump24": float(pct24[sym].iloc[p] * 100),
            })
    tr = pd.DataFrame(recs)
    print(f"   signals {len(tr)}\n")
    return tr


# ---------------------------------------------------------------- reporting
def stats(x, col):
    if len(x) == 0:
        return None
    return dict(n=len(x), win=(x[col] > 0).mean()*100, med=x[col].median(), mean=x[col].mean(),
                tp=x[f"{col}_tag"].str.startswith("TP").mean()*100,
                floor=x[f"{col}_tag"].str.contains("floor").mean()*100)


def day_block(tr, mask, col):
    """Per-day PASS-minus-FAIL gap, bootstrapped over days (corrects for coins pumping together)."""
    t = tr.copy(); t["day"] = t["entry_time"].dt.date
    gaps = []
    for _, g in t.groupby("day"):
        p, f = g[mask.loc[g.index]][col], g[~mask.loc[g.index]][col]
        if len(p) >= 3 and len(f) >= 3:
            gaps.append(p.mean() - f.mean())
    if len(gaps) < 8:
        return None
    d = np.array(gaps)
    bs = np.array([RNG.choice(d, len(d), replace=True).mean() for _ in range(4000)])
    lo, hi = np.percentile(bs, [2.5, 97.5])
    return dict(days=len(d), mean=d.mean(), lo=lo, hi=hi, pos=int((d > 0).sum()))


def report(tr):
    print("=" * 104)
    print("A) DOES THE PARTIAL TP HELP?  (all signals, no filter)")
    print("=" * 104)
    b, p = stats(tr, "base"), stats(tr, "part")
    print(f"   ladder as-is    : n={b['n']}  win {b['win']:5.1f}%  median {b['med']:+7.1f}%  "
          f"mean {b['mean']:+6.1f}%  TP {b['tp']:.0f}%  floor {b['floor']:.0f}%")
    print(f"   + 50% TP at +25%: n={p['n']}  win {p['win']:5.1f}%  median {p['med']:+7.1f}%  "
          f"mean {p['mean']:+6.1f}%  TP {p['tp']:.0f}%  floor {p['floor']:.0f}%")
    d = tr["part"] - tr["base"]
    t2 = tr.copy(); t2["day"] = t2["entry_time"].dt.date
    dd = t2.groupby("day").apply(lambda g: (g["part"] - g["base"]).mean(), include_groups=False).values
    bs = np.array([RNG.choice(dd, len(dd), replace=True).mean() for _ in range(4000)])
    print(f"   per-trade diff  : mean {d.mean():+.2f}%  median {d.median():+.2f}%")
    print(f"   day-blocked diff: {dd.mean():+.2f}%/day over {len(dd)} days, "
          f"CI [{np.percentile(bs,2.5):+.2f},{np.percentile(bs,97.5):+.2f}], "
          f"{int((dd>0).sum())}/{len(dd)} days positive\n")

    col = "part"      # filters evaluated WITH the partial TP on
    for name, feat, thrs, direction in [
            ("TAKER-BUY SHARE 1h", "taker_1h", TAKER_THRESHOLDS, ">="),
            ("TAKER-BUY SHARE 4h", "taker_4h", TAKER_THRESHOLDS, ">="),
            ("FUNDING RATE (cap)", "funding", FUNDING_MAX, "<=")]:
        print("=" * 104)
        print(f"{name}   (exit = ladder + 50% partial at +25%)")
        print("=" * 104)
        sub = tr[tr[feat].notna()]
        if sub.empty:
            print("   no data\n"); continue
        base = stats(sub, col)
        print(f"   baseline all: n={base['n']}  win {base['win']:.1f}%  mean {base['mean']:+.1f}%  "
              f"TP {base['tp']:.0f}%  floor {base['floor']:.0f}%")
        print(f"   {'thr':>7} | {'nPass':>5} {'win':>6} {'mean':>7} {'TP':>4} {'floor':>6} | "
              f"{'nFail':>5} {'mean':>7} {'TP':>4} {'floor':>6} | {'dmean':>7} | day-blocked")
        print("   " + "-" * 99)
        for thr in thrs:
            mask = (sub[feat] >= thr) if direction == ">=" else (sub[feat] <= thr)
            a, f = stats(sub[mask], col), stats(sub[~mask], col)
            if not a or not f or a["n"] < 20 or f["n"] < 20:
                print(f"   {thr:>7.3f} | too thin ({a['n'] if a else 0} pass)")
                continue
            db = day_block(sub, mask, col)
            dbs = (f"{db['mean']:+.1f}%/d CI[{db['lo']:+.1f},{db['hi']:+.1f}] {db['pos']}/{db['days']}d"
                   if db else "n/a")
            print(f"   {thr:>7.3f} | {a['n']:>5} {a['win']:>5.1f}% {a['mean']:>+6.1f}% {a['tp']:>3.0f}% "
                  f"{a['floor']:>5.0f}% | {f['n']:>5} {f['mean']:>+6.1f}% {f['tp']:>3.0f}% {f['floor']:>5.0f}% | "
                  f"{a['mean']-f['mean']:>+6.1f}% | {dbs}")
        print()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--minvol", type=float, default=5e6)
    ap.add_argument("--cap", type=int, default=0)
    a = ap.parse_args()
    print(f"\nTAKER-BUY + FUNDING FILTERS | top-{a.top} | {a.days}d | >={a.minvol/1e6:.0f}M vol | "
          f"partial {PARTIAL_FRAC*100:.0f}% at +{PARTIAL_AT:.0f}% margin\n")
    tr = build(a.interval, a.days, a.top, a.minvol, a.cap)
    if tr.empty:
        raise SystemExit("no signals")
    tr.to_csv(os.path.join(bg.HERE, "taker_funding_signals.csv"), index=False)
    report(tr)
    print("CAVEATS: survivorship bias (delisted pumpers absent) | stop-first on ambiguous bars |"
          " slippage not modelled | funding COST while holding not modelled (small: ~0.06% of"
          " margin per 8h at 6x) | 15 threshold cells tested - expect ~1 false positive by chance.")

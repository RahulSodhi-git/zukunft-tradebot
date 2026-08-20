"""
STANDALONE - all filters combined on the top-10-gainers long.
=============================================================
Entry : the bar a coin CROSSES INTO the top-10 24h gainers (no other entry gate)
Exit  : live special ladder + 50% partial TP at +25% margin, remainder to +100%
Filters stacked:
    OI      cum_4  - open interest up >= X% over the last 4h   (1h OI sampling)
    TAKER   taker_1h - share of volume that was aggressive BUYING over the last hour
    FUNDING - tested BOTH directions, because the 60-day run found the sign was
              OPPOSITE to theory (high funding traded BETTER, not worse)

WINDOW = 20 days. This is capped by OI history (1h sampling reaches ~20d; 15m only ~5d).
The taker/funding-only test ran 60 days; adding OI costs two thirds of the sample.

HONESTY MACHINERY BUILT IN (these filters were all chosen by looking at this same data,
which is textbook overfitting risk):
  * a FUNNEL showing how many signals survive each stacked filter
  * a FIRST-HALF / SECOND-HALF split - a real edge should appear in both
  * day-blocked bootstrap - coins pump together, per-trade stats overstate significance
  * every config reported, not just the best

    python backtest_combined.py --days 20 --minvol 5e6

Bot code is NOT imported or modified.
"""
import os
import time
import argparse

import numpy as np
import pandas as pd

import backtest_gainers as bg
import backtest_taker_funding as btf
import data as mdata

RNG = np.random.default_rng(0)


def build(interval="15m", days=20, top_n=10, min_vol=5e6, cap=0, oi_period="1h"):
    P = bg.load_params()
    bar_ms = bg._interval_ms(interval)
    end_ms = (int(time.time() * 1000) // bar_ms) * bar_ms
    start_ms = end_ms - days * 86_400_000
    bars_24h = int(86_400_000 / bar_ms)
    bars_max = int(P["max_hold_h"] * 3_600_000 / bar_ms)
    ladder, hard, target = P["ladder"], P["hard_margin"], P["target_margin"]

    universe = mdata.tradeable_universe(min_quote_volume=min_vol)
    if cap:
        universe = universe[:cap]
    print(f"   universe {len(universe)} coins | klines+OI+funding, {days}d ...")
    K = {}
    for i, sym in enumerate(universe, 1):
        d = btf.fetch_klines_ext(sym, interval, start_ms, end_ms)
        if len(d) < bars_24h + 20:
            continue
        K[sym] = d.set_index("t")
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

    print("   fetching 1h OI (20d reach) + funding ...")
    OI, FU = {}, {}
    for sym in K:
        s = bg.fetch_oi(sym, oi_period, start_ms, end_ms)   # 1h -> ~20d, 4h -> ~30d of history
        if len(s) >= 8:
            shift_n = max(1, int(4 * 3_600_000 / bg._interval_ms(oi_period)))   # 4h in OI bars
            cum4 = (s / s.shift(shift_n) - 1.0) * 100       # OI change over the last 4 hours
            OI[sym] = cum4.reindex(grid, method="ffill")
        f = btf.fetch_funding(sym, start_ms, end_ms)
        if len(f):
            FU[sym] = f.reindex(grid, method="ffill")
    print(f"   coins with OI {len(OI)}/{len(K)} | funding {len(FU)}/{len(K)}\n")

    b1h = int(3_600_000 / bar_ms)
    recs = []
    for sym in entered.columns:
        d = K[sym]
        tk1 = d["tb"].rolling(b1h).sum() / d["volume"].rolling(b1h).sum()
        oi, fu = OI.get(sym), FU.get(sym)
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
            entry = float(d["open"].iloc[i0])
            if entry <= 0:
                continue
            lev = bg.pick_leverage(d["close"].iloc[:i0 + 1].iloc[::4].tail(48).values, P)
            end = min(i0 + bars_max, len(d) - 1)
            hi_m = (d["high"].iloc[i0:end + 1].values / entry - 1) * 100 * lev
            lo_m = (d["low"].iloc[i0:end + 1].values / entry - 1) * 100 * lev
            cl_m = (d["close"].iloc[i0:end + 1].values / entry - 1) * 100 * lev
            v, tag = btf.simulate(hi_m, lo_m, cl_m, ladder, hard, target, partial=True)
            recs.append({
                "symbol": sym, "entry_time": pd.to_datetime(entry_t, unit="ms"), "lev": lev,
                "net": v - 0.1 * lev, "tag": tag,
                "oi_cum4": float(oi.iloc[p]) if oi is not None and not pd.isna(oi.iloc[p]) else np.nan,
                "taker_1h": float(tk1.iloc[i0 - 1]) if i0 >= 1 and not pd.isna(tk1.iloc[i0 - 1]) else np.nan,
                "funding": float(fu.iloc[p]) if fu is not None and not pd.isna(fu.iloc[p]) else np.nan,
            })
    tr = pd.DataFrame(recs)
    print(f"   signals {len(tr)}\n")
    return tr


def st(x):
    if len(x) == 0:
        return None
    return dict(n=len(x), win=(x["net"] > 0).mean()*100, med=x["net"].median(),
                mean=x["net"].mean(), tp=x["tag"].str.startswith("TP").mean()*100,
                floor=x["tag"].str.contains("floor").mean()*100)


def day_block(tr, mask):
    t = tr.copy(); t["day"] = t["entry_time"].dt.date
    g = []
    for _, grp in t.groupby("day"):
        m = mask.loc[grp.index]
        a, b = grp[m]["net"], grp[~m]["net"]
        if len(a) >= 2 and len(b) >= 2:
            g.append(a.mean() - b.mean())
    if len(g) < 6:
        return None
    d = np.array(g)
    bs = np.array([RNG.choice(d, len(d), replace=True).mean() for _ in range(4000)])
    return dict(days=len(d), mean=d.mean(), lo=np.percentile(bs, 2.5),
                hi=np.percentile(bs, 97.5), pos=int((d > 0).sum()))


def report(tr, oi_thr, tk_thr, fu_cap, fu_min):
    ok = tr[tr[["oi_cum4", "taker_1h", "funding"]].notna().all(axis=1)].copy()
    print("=" * 104)
    print(f"FUNNEL - how many signals survive each filter   (signals with all 3 features: {len(ok)})")
    print("=" * 104)
    m_oi = ok["oi_cum4"] >= oi_thr
    m_tk = ok["taker_1h"] >= tk_thr
    m_fc = ok["funding"] <= fu_cap
    m_fm = ok["funding"] >= fu_min
    for lbl, m in [(f"OI cum4 >= {oi_thr}%", m_oi), (f"taker_1h >= {tk_thr}", m_tk),
                   (f"funding <= {fu_cap}%", m_fc), (f"funding >= {fu_min}%", m_fm),
                   ("OI + taker", m_oi & m_tk),
                   ("OI + taker + funding<=cap", m_oi & m_tk & m_fc),
                   ("OI + taker + funding>=min", m_oi & m_tk & m_fm)]:
        print(f"   {lbl:<28} -> {int(m.sum()):>5} of {len(ok)}  ({m.mean()*100:5.1f}%)")

    print("\n" + "=" * 104)
    print("RESULTS - every config (exit = ladder + 50% partial at +25%)")
    print("=" * 104)
    print(f"   {'config':<30} {'n':>5} {'win':>6} {'med':>7} {'mean':>7} {'TP':>4} {'floor':>6} | day-blocked vs rest")
    print("   " + "-" * 99)
    configs = [
        ("BASELINE (no filter)", pd.Series(True, index=ok.index)),
        (f"OI >= {oi_thr}%", m_oi),
        (f"taker >= {tk_thr}", m_tk),
        (f"funding <= {fu_cap}%", m_fc),
        (f"funding >= {fu_min}%", m_fm),
        ("OI + taker", m_oi & m_tk),
        ("OI + funding<=cap", m_oi & m_fc),
        ("taker + funding<=cap", m_tk & m_fc),
        ("OI + taker + fund<=cap", m_oi & m_tk & m_fc),
        ("OI + taker + fund>=min", m_oi & m_tk & m_fm),
    ]
    rows = []
    for lbl, m in configs:
        s = st(ok[m])
        if not s:
            print(f"   {lbl:<30} (no trades)"); continue
        if lbl.startswith("BASELINE"):
            dbs = "-"
        else:
            db = day_block(ok, m)
            dbs = (f"{db['mean']:+.1f}%/d CI[{db['lo']:+.1f},{db['hi']:+.1f}] {db['pos']}/{db['days']}d"
                   if db else "n/a (too few days)")
        flag = "  <-- THIN" if s["n"] < 50 else ""
        print(f"   {lbl:<30} {s['n']:>5} {s['win']:>5.1f}% {s['med']:>+6.1f}% {s['mean']:>+6.1f}% "
              f"{s['tp']:>3.0f}% {s['floor']:>5.0f}% | {dbs}{flag}")
        rows.append((lbl, m, s))

    print("\n" + "=" * 104)
    print("OUT-OF-SAMPLE CHECK - first half vs second half of the window")
    print("=" * 104)
    print("   A real edge shows up in BOTH halves. One-half-only = almost certainly overfit.")
    mid = ok["entry_time"].min() + (ok["entry_time"].max() - ok["entry_time"].min()) / 2
    h1, h2 = ok["entry_time"] < mid, ok["entry_time"] >= mid
    print(f"   {'config':<30} {'H1 n':>5} {'H1 mean':>9} {'H2 n':>6} {'H2 mean':>9}   consistent?")
    print("   " + "-" * 99)
    for lbl, m, _ in rows:
        a, b = st(ok[m & h1]), st(ok[m & h2])
        if not a or not b:
            print(f"   {lbl:<30} insufficient"); continue
        good = "YES" if (a["mean"] > 0 and b["mean"] > 0) else ("no" if (a["mean"] <= 0 and b["mean"] <= 0)
                                                               else "ONE HALF ONLY")
        print(f"   {lbl:<30} {a['n']:>5} {a['mean']:>+8.1f}% {b['n']:>6} {b['mean']:>+8.1f}%   {good}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--days", type=int, default=20)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--minvol", type=float, default=5e6)
    ap.add_argument("--cap", type=int, default=0)
    ap.add_argument("--oi", type=float, default=2.0)
    ap.add_argument("--taker", type=float, default=0.55)
    ap.add_argument("--fundcap", type=float, default=0.05)
    ap.add_argument("--fundmin", type=float, default=0.01)
    ap.add_argument("--oiperiod", default="1h", help="1h reaches ~20d, 4h reaches ~30d")
    a = ap.parse_args()
    print(f"\nCOMBINED FILTERS | top-{a.top} | {a.days}d | >={a.minvol/1e6:.0f}M vol | "
          f"partial 50% at +25%, rest to +100%\n")
    tr = build(a.interval, a.days, a.top, a.minvol, a.cap, a.oiperiod)
    if tr.empty:
        raise SystemExit("no signals")
    tr.to_csv(os.path.join(bg.HERE, "combined_signals.csv"), index=False)
    report(tr, a.oi, a.taker, a.fundcap, a.fundmin)
    print("\nCAVEATS: 20d window (OI-limited) | ALL these filters were picked by looking at this"
          " same data -> overfitting risk is HIGH | survivorship bias | stop-first on ambiguous"
          " bars | slippage not modelled. Trust the half-split column more than the headline mean.")

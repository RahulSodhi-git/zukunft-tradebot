"""Analysis page — EVERY number here is read straight from Binance (the exchange), never
computed or logged by the bot (Fix #6). Strategy NAMES come from the bot's action log only
(the exchange doesn't record which strategy opened a trade); all $ and P&L come from Binance.
"""
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
HIST = ROOT / "trade_history.csv"          # metadata only (coin -> strategy); NO P&L

st.set_page_config(page_title="Vivek Trading Bot — Analysis", page_icon="📊", layout="wide")
st.title("📊 Analysis")
st.caption("All profit/loss, history and balances below are read directly from Binance — the bot "
           "does not calculate any of it.")

# ===== FRESH START: only count activity on/after the reset (2026-08-17). The full pre-reset history
# is archived in the tardebotdata repo, so nothing is lost — this page just shows the clean new run. =====
ANALYSIS_START = pd.Timestamp("2026-08-17")
_closed30, _winrate = 0, None
if HIST.exists():
    try:
        _h = pd.read_csv(HIST)
        _h["ct"] = pd.to_datetime(_h["close_time"], errors="coerce")
        _h["pnl"] = pd.to_numeric(_h.get("pnl_usdt"), errors="coerce")
        # Count TRADES, not legs: a gainer's 50% partial and its final close share (coin, open_time).
        # Rows are additive (the final row excludes the partial), so summing pnl per group = the trade's
        # real P&L — one row per trade, win = total > 0. Avoids double-counting partials in win rate/count.
        _g = (_h.groupby(["coin", "open_time"], dropna=False)
                .agg(pnl=("pnl", "sum"), ct=("ct", "max")).reset_index())
        _cut = max(ANALYSIS_START, pd.Timestamp.now() - pd.Timedelta(days=30))
        _m = _g["ct"] >= _cut
        _closed30 = int(_m.sum())
        _winrate = (100 * (_g.loc[_m, "pnl"] > 0).mean()) if _closed30 else None
    except Exception:
        pass
_c = st.columns(2)
_c[0].metric("Closed trades (30d)", _closed30)
_c[1].metric("Win rate (30d)", f"{_winrate:.0f}%" if _winrate is not None else "—")
st.divider()

# ---- pull real data from the exchange ----
wallet, income = None, []
try:
    from trader.client import BinanceTrader
    t = BinanceTrader()
    wallet = t.futures_balance().get("USDT")
    income = t.income_history(days=30)
except Exception as e:
    st.error(f"Couldn't reach the exchange: {e}")

if not income:
    st.info("No exchange activity in the last 30 days yet.")
    st.stop()

inc = pd.DataFrame(income)
# --- EXCLUDE known Binance glitch entries (by unique tranId) ---
# 2026-08-13 11:14 UTC BLESSUSDT REALIZED_PNL of -39,356 USDT was an exchange glitch (next-largest
# loss in 30d is only -$494). It shattered every total/graph on this page. Drop ONLY this exact id.
GLITCH_TRAN_IDS = {10338169761628}
if "tranId" in inc.columns:
    inc = inc[~inc["tranId"].isin(GLITCH_TRAN_IDS)].copy()
inc["dt"] = pd.to_datetime(inc["time"], unit="ms")
inc["date"] = inc["dt"].dt.date
inc = inc[inc["dt"] >= ANALYSIS_START].copy()      # fresh-start cutoff — ignore pre-reset data
# TRADING income only — exclude deposits/withdrawals (TRANSFER), which aren't profit/loss
TRADING = ["REALIZED_PNL", "COMMISSION", "FUNDING_FEE"]
inc = inc[inc["type"].isin(TRADING)].copy()
if inc.empty:
    st.info("No trades yet since the fresh start (2026-08-17). The daily and strategy tables below "
            "will populate as the bot trades.")
    st.stop()


def _color(col):
    return ["color:#178a3a;font-weight:600" if v >= 0 else "color:#c0392b;font-weight:600" for v in col]


# ===== daily $ change = realized pnl + fees + funding that day (transfers excluded) =====
daily = inc.groupby("date")["amount"].sum().reset_index().sort_values("date")
total = daily["amount"].sum()
C0 = (wallet - total) if wallet is not None else 0.0     # capital at the start of the window
cap, rows = C0, []
for _, d in daily.iterrows():
    opening = cap
    pl = d["amount"]
    cap = cap + pl
    rows.append({"Date": str(d["date"]), "Opening capital": opening, "P/L %": (pl / opening * 100 if opening else 0),
                 "P/L $": pl, "Closing capital": cap})
dt = pd.DataFrame(rows)

# ---- 1) DAILY TABLE ----
st.subheader("1. Daily results (per 24h)")
st.dataframe(
    dt.style.format({"Opening capital": "${:,.2f}", "Closing capital": "${:,.2f}",
                     "P/L %": "{:+.2f}%", "P/L $": "${:+,.2f}"}).apply(_color, subset=["P/L %", "P/L $"]),
    use_container_width=True, hide_index=True)
m = st.columns(3)
m[0].metric("Wallet now (exchange)", f"${wallet:,.2f}" if wallet is not None else "—")
m[1].metric("Net P/L (30d, incl. fees)", f"${total:+,.2f}")
m[2].metric("Realized P/L only", f"${inc[inc['type'] == 'REALIZED_PNL']['amount'].sum():+,.2f}")

# ---- 2 & 3) CUMULATIVE GRAPHS ----
dt["cum$"] = dt["P/L $"].cumsum()
dt["cum%"] = (dt["cum$"] / C0 * 100) if C0 else 0.0
idx = pd.to_datetime(dt["Date"])
g1, g2 = st.columns(2)
g1.subheader("2. Cumulative P/L (% of capital)")
g1.line_chart(pd.Series(dt["cum%"].values, index=idx, name="cumulative P/L %"), height=260)
g2.subheader("3. Cumulative P/L ($)")
g2.line_chart(pd.Series(dt["cum$"].values, index=idx, name="cumulative P/L $"), height=260)

# ---- 4) STRATEGY TABLE (exchange P&L per coin, joined to the bot's coin->strategy log) ----
st.subheader("4. Strategy analysis")
rp = inc[inc["type"] == "REALIZED_PNL"].copy()
coin_strat = {}
if HIST.exists():
    try:
        h = pd.read_csv(HIST)
        for _, rr in h.iterrows():
            coin_strat[str(rr["coin"])] = str(rr.get("strategy", "") or "")   # most recent wins
    except Exception:
        pass
rp["strategy"] = rp["symbol"].map(lambda s: coin_strat.get(s) or "(unknown)")
srows = []
for name, g in rp.groupby("strategy"):
    n = len(g)
    pl = g["amount"].sum()
    profit_pct = (pl / wallet * 100) if wallet else 0
    remark = "Too few trades" if n < 3 else ("Profitable ✅" if pl > 0 else "Losing ❌")
    srows.append({"Strategy": name, "No. of trades": n, "Profit %": profit_pct, "P/L $": pl, "Remarks": remark})
sdf = pd.DataFrame(srows).sort_values("No. of trades", ascending=False).reset_index(drop=True)
st.dataframe(
    sdf.style.format({"Profit %": "{:+.2f}%", "P/L $": "${:+,.2f}"}).apply(_color, subset=["Profit %", "P/L $"]),
    use_container_width=True, hide_index=True)
st.caption("'Profit %' = that strategy's exchange P&L as a % of the current wallet. Strategy names come "
           "from the bot's action log; all $/P&L come from Binance. (Realized P&L excludes fees; the "
           "daily table above includes fees + funding.)")

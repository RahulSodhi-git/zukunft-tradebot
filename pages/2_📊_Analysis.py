"""Analysis page — performance in $ and % of total capital, plus a strategy breakdown.
Reads the completed trades from trade_history.csv and the live futures wallet balance.

Model: each trade uses `trade_pct_of_capital` (10%) of the account as margin, and pnl_%
is the return on that margin (leverage already baked in). So a trade moves TOTAL capital by
  pnl_% * trade_pct_of_capital   (e.g. a +5% trade on 10% sizing = +0.5% of total capital).
The account curve is anchored so it ends at the CURRENT wallet balance.
"""
import json
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
HIST = ROOT / "trade_history.csv"

st.set_page_config(page_title="Vivek Trading Bot — Analysis", page_icon="📊", layout="wide")
st.title("📊 Analysis")

# ---- position sizing (fraction of capital per trade) ----
try:
    POS_FRAC = float(json.load(open(ROOT / "risk_rules.json")).get("trade_pct_of_capital", 0.10))
except Exception:
    POS_FRAC = 0.10

# ---- live total capital (futures wallet balance) ----
wallet = None
try:
    from trader.client import BinanceTrader
    wallet = BinanceTrader().futures_balance().get("USDT")
except Exception:
    pass

# ---- load completed trades ----
hist = None
if HIST.exists():
    try:
        hist = pd.read_csv(HIST)
        hist["pnl"] = pd.to_numeric(hist["pnl_%"], errors="coerce")
        hist["ct"] = pd.to_datetime(hist["close_time"], errors="coerce")
        hist = hist.dropna(subset=["pnl", "ct"]).sort_values("ct").reset_index(drop=True)
    except Exception:
        hist = None

if hist is None or hist.empty:
    st.info("No completed trades yet. This page fills in once the bot closes its first trades.")
    st.stop()

# ---- reconstruct the account curve (ends at the current wallet balance) ----
hist["frac"] = hist["pnl"] / 100.0 * POS_FRAC          # this trade's change to TOTAL capital
factor = float((1 + hist["frac"]).prod())              # overall compounding factor
capital_now = wallet if wallet else 1000.0
C0 = capital_now / factor if factor else capital_now   # starting capital so the curve ends at wallet

cap = C0
rows = []
for _, r in hist.iterrows():
    opening = cap
    cap = cap * (1 + r["frac"])
    rows.append({"date": r["ct"].date(), "open": opening, "close": cap,
                 "pl_usd": cap - opening, "frac": r["frac"]})
tr = pd.DataFrame(rows)

# ================= 1) DAILY (24h) RESULTS TABLE =================
st.subheader("1. Daily results (per 24h)")
daily = []
for d, g in tr.groupby("date"):
    opening = g["open"].iloc[0]
    closing = g["close"].iloc[-1]
    daily.append({
        "Date": str(d),
        "Opening capital": f"${opening:,.2f}",
        "Profit/Loss %": (closing / opening - 1) * 100,
        "Profit/Loss $": closing - opening,
        "Closing capital": f"${closing:,.2f}",
    })
daily_df = pd.DataFrame(daily)


def _sign(col):
    return ["color:#178a3a;font-weight:600" if v >= 0 else "color:#c0392b;font-weight:600" for v in col]


st.dataframe(
    daily_df.style
    .format({"Profit/Loss %": "{:+.2f}%", "Profit/Loss $": "${:+,.2f}"})
    .apply(_sign, subset=["Profit/Loss %", "Profit/Loss $"]),
    use_container_width=True, hide_index=True)

c = st.columns(3)
c[0].metric("Total capital now", f"${capital_now:,.2f}")
c[1].metric("Total P/L", f"${capital_now - C0:+,.2f}")
c[2].metric("Total P/L %", f"{(capital_now / C0 - 1) * 100:+.2f}%")

# ================= 2 & 3) CUMULATIVE P/L GRAPHS =================
tr["cum_pct"] = (tr["close"] / C0 - 1) * 100          # cumulative % of total capital
tr["cum_usd"] = tr["close"] - C0                       # cumulative $ vs starting capital
curve = tr.set_index("close").assign(t=tr["date"].astype(str))
# index the graphs by trade sequence-in-time (datetime from close order)
gidx = pd.to_datetime(hist["ct"]).reset_index(drop=True)

g1, g2 = st.columns(2)
g1.subheader("2. Cumulative P/L (% of capital)")
g1.line_chart(pd.Series(tr["cum_pct"].values, index=gidx, name="cumulative P/L %"), height=260)
g2.subheader("3. Cumulative P/L ($)")
g2.line_chart(pd.Series(tr["cum_usd"].values, index=gidx, name="cumulative P/L $"), height=260)

# ================= 4) STRATEGY ANALYSIS TABLE =================
st.subheader("4. Strategy analysis")
srows = []
for name, g in hist.groupby("strategy"):
    n = len(g)
    net = g["pnl"].sum()
    win = (g["pnl"] > 0).mean() * 100
    if n < 5:
        remark = "Too few trades to judge"
    elif net > 0 and win >= 55:
        remark = "Strong — profitable & high win rate ✅"
    elif net > 0:
        remark = "Profitable"
    elif net < 0 and win < 45:
        remark = "Losing — weak win rate ❌"
    else:
        remark = "Net negative — watch ⚠️"
    srows.append({"Strategy": str(name), "No. of trades": n,
                  "Profit %": net, "Win %": round(win), "Remarks": remark})
strat_df = pd.DataFrame(srows).sort_values("No. of trades", ascending=False).reset_index(drop=True)

st.dataframe(
    strat_df.style
    .format({"Profit %": "{:+.1f}%", "Win %": "{:.0f}%"})
    .apply(lambda col: ["color:#178a3a;font-weight:600" if v >= 0 else "color:#c0392b;font-weight:600"
                        for v in col], subset=["Profit %"]),
    use_container_width=True, hide_index=True)

st.caption(f"Model: each trade = {POS_FRAC*100:.0f}% of capital as margin; pnl_% is the return on that "
           f"margin (leverage included). $ figures anchored to the live wallet (${capital_now:,.0f}). "
           "'Profit %' is the strategy's total summed trade return.")

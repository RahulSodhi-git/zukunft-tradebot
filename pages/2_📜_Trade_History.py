"""Trade History — every completed trade with full details + a cumulative profit chart."""
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
HIST = ROOT / "trade_history.csv"

st.set_page_config(page_title="Trade History", page_icon="📜", layout="wide")
st.title("📜 Trade History")
st.caption("Every trade the bot opened and closed — coin, side, strategy, entry/exit, expected vs actual, P/L. "
           "Recorded at open and close (not minute-by-minute).")

if not HIST.exists():
    st.info("No closed trades yet. Once the bot opens **and closes** a trade, it appears here.")
    st.stop()

df = pd.read_csv(HIST)
if df.empty:
    st.info("No closed trades yet.")
    st.stop()

# ---- summary ----
wins = int((df["pnl_%"] > 0).sum())
total = len(df)
m = st.columns(5)
m[0].metric("Total trades", total)
m[1].metric("Winners", f"{wins} ({wins/total*100:.0f}%)")
m[2].metric("Total P/L", f"{df['pnl_%'].sum():+.1f}%")
m[3].metric("Avg / trade", f"{df['pnl_%'].mean():+.2f}%")
m[4].metric("Best / Worst", f"{df['pnl_%'].max():+.1f}% / {df['pnl_%'].min():+.1f}%")

# ---- cumulative P/L chart ----
st.subheader("📈 Cumulative P/L over time (each closed trade)")
st.line_chart(df["pnl_%"].cumsum().rename("cumulative P/L %"), height=260)

# ---- expected (backtest) vs actual ----
st.subheader("🎯 Backtest expectation vs actual result")
byname = df[df["type"] == "strategy"].groupby("strategy").agg(
    trades=("pnl_%", "size"), avg_actual=("pnl_%", "mean"),
    backtest_expected=("expected_return_%", "mean")).round(2).sort_values("avg_actual", ascending=False)
if not byname.empty:
    st.dataframe(byname, use_container_width=True)
    st.caption("`backtest_expected` = what the backtest promised · `avg_actual` = what actually happened per trade.")

# ---- full table ----
st.subheader("All closed trades (newest first)")


def color_pnl(col):
    return [f"color: {'#178a3a' if v > 0 else '#c0392b'}; font-weight:600" for v in col]


st.dataframe(
    df[::-1].style.apply(color_pnl, subset=["pnl_%", "price_move_%"]),
    use_container_width=True, hide_index=True)

st.download_button("⬇ Download full history (CSV)", df.to_csv(index=False),
                   "trade_history.csv", "text/csv")

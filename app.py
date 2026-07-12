"""Crypto Strategy Analyzer — backtest long/short + leverage strategies, ranked by profit chance."""
import numpy as np
import pandas as pd
import streamlit as st

from data import get_ohlcv, get_symbols
from strategies import STRATEGIES
from backtest import run

st.set_page_config(page_title="Crypto Strategy Analyzer", page_icon="📊", layout="wide")

st.title("📊 Crypto Strategy Analyzer")
st.caption("Backtest long/short + leverage strategies on real Binance data — see which gives the best profit chance.")


@st.cache_data(ttl=3600)
def load_coins():
    try:
        return get_symbols()  # every *USDT pair on Binance
    except Exception:
        return ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "LINKUSDT"]


coins = load_coins()

# ---- Controls ----
c1, c2, c3, c4 = st.columns(4)
symbol = c1.selectbox("Coin", coins, index=coins.index("BTCUSDT") if "BTCUSDT" in coins else 0)
# All timeframes Binance offers, shortest -> longest
TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w", "1M"]
interval = c2.selectbox("Timeframe", TIMEFRAMES, index=TIMEFRAMES.index("1d"))
limit = c3.slider("History (candles)", 100, 1000, 500, step=100)
leverage = c4.select_slider("Leverage", options=[1, 2, 3, 5, 10, 20], value=1)

DIR = {1: "🟢 Long", -1: "🔴 Short", 0: "⚪ Flat"}

if st.button("▶ Run Backtest", type="primary"):
    try:
        with st.spinner("Fetching data and testing strategies…"):
            df = get_ohlcv(symbol, interval, limit)
            months = max((df["time"].iloc[-1] - df["time"].iloc[0]).days / 30, 0.1)
            rows, equities = [], {}
            for name, fn in STRATEGIES.items():
                pos = np.asarray(fn(df), float)
                res = run(df, pos, leverage=leverage)
                equities[name] = res["equity"].values
                n = res["trades"]
                reliable = "✅ Good" if n >= 20 else ("🟡 OK" if n >= 10 else "🔴 Too few")
                rows.append({
                    "Strategy": name,
                    "Now": DIR[int(pos[-1])],
                    "Trades": n,
                    "Trades/Month": round(n / months, 1),
                    "Reliable?": reliable,
                    "Profit Chance": res["win_rate"],
                    "Total Return %": res["return_pct"],
                    "Max Drawdown %": res["max_dd"],
                    "Liq?": "⚠️" if res["liquidated"] else "",
                })
        table = pd.DataFrame(rows).sort_values("Total Return %", ascending=False).reset_index(drop=True)

        # ---- Backtest period ----
        start, end = df["time"].iloc[0], df["time"].iloc[-1]
        days = (end - start).days
        span = f"{days} days (~{days/30:.1f} months, {days/365:.1f} years)"
        st.info(f"📅 **Backtest period:** {start:%d %b %Y} → {end:%d %b %Y}  ·  {span}  ·  {len(df)} candles")

        # ---- Price ----
        st.subheader(f"{symbol} · {interval} price")
        st.line_chart(df.set_index("time")["close"], height=220)

        # ---- Equity curves ----
        st.subheader(f"Growth of $1 per strategy  ·  {leverage}x leverage")
        st.line_chart(pd.DataFrame(equities, index=df["time"]), height=260)

        # ---- Winner ----
        best = table.iloc[0]
        st.subheader("🏆 Best strategy (by return)")
        m1, m2, m3, m4, m5, m6 = st.columns(6)
        m1.metric("Strategy", best["Strategy"])
        m2.metric("Signal Now", best["Now"])
        m3.metric("Trades", f"{best['Trades']}", help="More trades = more reliable result. Under 10 is not trustworthy.")
        m4.metric("Profit Chance", f"{best['Profit Chance']:.0f}%")
        m5.metric("Total Return", f"{best['Total Return %']:.1f}%")
        m6.metric("Max Drawdown", f"{best['Max Drawdown %']:.1f}%")
        if best["Trades"] < 10:
            st.warning(f"⚠️ The top strategy only made **{best['Trades']} trades** — too few to trust. "
                       "A high return from 1-2 trades is likely luck, not a real edge. Prefer strategies with 20+ trades.")

        # ---- Full ranking ----
        st.subheader("All strategies ranked")

        def color_pnl(col):  # green for profit, red for loss (no matplotlib needed)
            return [f"color: {'#178a3a' if v > 0 else '#c0392b'}; font-weight: 600" for v in col]

        st.dataframe(
            table.style.format({
                "Profit Chance": "{:.0f}%",
                "Total Return %": "{:.1f}%",
                "Max Drawdown %": "{:.1f}%",
            }).apply(color_pnl, subset=["Total Return %"]),
            use_container_width=True, hide_index=True,
        )

        if leverage > 1:
            st.warning(f"⚠️ At {leverage}x leverage, a ~{100/leverage:.0f}% adverse move wipes the position. "
                       "Rows marked ⚠️ hit liquidation in the backtest.")
        st.info("Backtest = past performance, not a future guarantee. This tool only analyzes; it does not place trades.")
    except Exception as e:
        st.error(f"Could not run: {e}")
else:
    st.write("Pick a coin, timeframe, leverage — then press **Run Backtest**.")

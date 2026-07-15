"""Auto Bot page — suggests the best coins (net of fees) and runs the multi-coin
auto-trading bot. Runs LOCALLY (needs keys). Testnet by default."""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

st.set_page_config(page_title="Auto Bot", page_icon="🤖", layout="wide")
st.title("🤖 Auto Trading Bot")

PID_FILE, LOG_FILE = ROOT / "bot.pid", ROOT / "bot.log"
DIR = {1: "🟢 Long", -1: "🔴 Short", 0: "⚪ Flat"}


# ---------------- simple instructions ----------------
with st.expander("ℹ️ How this works — what YOU choose vs what's AUTOMATIC", expanded=False):
    st.markdown("""
**You choose (only 3 things):**
- 💰 Initial capital
- 🪙 How many coins to trade at once
- 🔒 Your trading PIN

**The bot does everything else automatically — all from backtesting:**
- Picks the **best coins** to trade right now
- Picks the **best timeframe**
- Picks the **best strategy** (profit shown *after* Binance fees)
- Picks **safe leverage** (max 5x)
- Sets **take-profit / stop-loss**
- **Opens, manages, and closes** trades on its own
- Never double-trades a coin that's already open — when one closes, it opens the next best free coin

**Steps:** enter PIN → set capital → **Scan** → **Start Bot** → watch. **Stop** anytime.
""")


# ---------------- password gate ----------------
PIN = os.getenv("BOT_UI_PIN", "")
can_trade = True
if PIN:
    entered = st.sidebar.text_input("🔒 Trading PIN", type="password")
    can_trade = entered == PIN
    if can_trade:
        st.sidebar.success("Trading unlocked")
    else:
        st.sidebar.info("Enter PIN to enable trading (view-only for now)")
else:
    st.sidebar.warning("No BOT_UI_PIN in .env — set one before using ngrok!")


# ---------------- inputs ----------------
c1, c2 = st.columns(2)
capital = c1.number_input("💰 Initial capital (USDT)", 100, 1_000_000, 1000, step=100)
max_coins = c2.slider("🪙 Max coins to trade at once", 1, 10, 5)
trade_size = round(capital * 0.10, 2)
st.info(f"Each trade = **10% of capital = {trade_size} USDT** (fail-safe max). "
        f"Up to {max_coins} coins → at most {max_coins*10}% deployed. "
        f"**Leverage auto-picked** from backtesting (max 5x).")


# ---------------- scan & suggest ----------------
@st.cache_data(ttl=300, show_spinner=False)
def scan():
    from autobot import scan_and_rank
    return scan_and_rank()


if st.button("🔍 Scan & suggest best coins to trade", type="primary"):
    with st.spinner("Backtesting ALL active coins across timeframes (net of fees)… this can take 1–3 min"):
        st.session_state["ranked"] = scan()

ranked = st.session_state.get("ranked")
if ranked:                                   # drop coins already being traded from the recommendations
    try:
        active = set(json.load(open(ROOT / "bot_state.json")))
    except Exception:
        active = set()
    ranked = [x for x in ranked if x["symbol"] not in active]

if ranked:
    st.subheader("🏆 Best coins to trade right now (ranked, excluding active trades)")
    d = pd.DataFrame(ranked)
    show = d.assign(Signal=d["signal"].map(DIR)).rename(columns={
        "symbol": "Coin", "timeframe": "TF", "strategy": "Strategy", "leverage": "Lev",
        "confirmations": "Agree", "net": "Net %", "fees": "Fees %", "trades": "Trades",
        "win": "Win %", "dd": "Max DD %", "score": "Score"})
    show["Lev"] = show["Lev"].astype(str) + "x"
    show["Vol"] = [("🔥 " if f else "") + f"{v}x" for f, v in zip(d.get("volume_flag", False),
                                                                  d.get("vol_spike", 0))]
    show = show[["Coin", "TF", "Strategy", "Signal", "Agree", "Vol", "Lev", "Net %", "Fees %",
                 "Trades", "Win %", "Max DD %", "Score"]]

    top = show.iloc[0]
    m = st.columns(7)
    m[0].metric("Top coin", top["Coin"])
    m[1].metric("Timeframe", top["TF"])
    m[2].metric("Signal", top["Signal"])
    m[3].metric("Leverage", top["Lev"])
    m[4].metric("Net return", f"{top['Net %']}%")
    m[5].metric("Trades", f"{top['Trades']}")
    m[6].metric("Win rate", f"{top['Win %']}%")

    st.dataframe(
        show.head(max_coins * 2).style.apply(
            lambda col: [f"color: {'#178a3a' if v > 0 else '#c0392b'}; font-weight:600" for v in col],
            subset=["Net %"]),
        use_container_width=True, hide_index=True)
    st.caption("Net % is AFTER Binance fees (~0.05%/side). The bot trades the top coins that aren't already open.")

    from autobot import equity_for
    best = ranked[0]
    dd, rr = equity_for(best["symbol"], best["timeframe"], best["strategy"], leverage=best["leverage"])
    g1, g2 = st.columns(2)
    g1.subheader(f"{best['symbol']} · {best['timeframe']} price")
    g1.line_chart(dd.set_index("time")["close"], height=240)
    g2.subheader("Equity of best strategy (net of fees)")
    g2.line_chart(pd.Series(rr["equity"].values, index=dd["time"], name="equity"), height=240)


# ---------------- controls ----------------
st.divider()
st.subheader("⚙️ Run the bot")


def running_pid():
    """Return the pid string if the bot process is alive — works on Windows AND Linux."""
    if not PID_FILE.exists():
        return None
    pid = PID_FILE.read_text().strip()
    try:
        n = int(pid)
    except ValueError:
        return None
    if os.name == "nt":                       # Windows (your PC)
        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {n}"], capture_output=True, text=True).stdout
            return pid if str(n) in out else None
        except Exception:
            return pid
    try:                                      # Linux/Mac (Oracle server)
        os.kill(n, 0)
        return pid
    except OSError:
        return None


def stop_pid(pid):
    n = int(pid)
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/PID", str(n)], capture_output=True)
    else:
        try:
            os.kill(n, signal.SIGTERM)
        except Exception:
            pass


pid = running_pid()
b1, b2 = st.columns(2)
if can_trade and not pid and b1.button("▶ Start Auto Bot", type="primary"):
    with open(LOG_FILE, "a") as f:
        p = subprocess.Popen([sys.executable, "bot.py", "auto", str(capital), str(max_coins)],
                             cwd=str(ROOT), stdout=f, stderr=f)
    PID_FILE.write_text(str(p.pid))
    st.rerun()
if pid and b2.button("⏹ Stop Auto Bot"):
    stop_pid(pid)
    PID_FILE.unlink(missing_ok=True)
    st.rerun()
if not can_trade:
    st.caption("🔒 Enter the trading PIN in the sidebar to enable Start/Stop.")


# ---------------- live status (auto-refresh every 60s) ----------------
@st.fragment(run_every=60)
def live_status():
    running = running_pid()
    if running:
        st.success(f"🟢 Bot RUNNING (pid {running})")
    else:
        st.info("⚪ Bot stopped")
    try:
        from trader.client import BinanceTrader
        t = BinanceTrader()
        st.write(f"**Mode:** {'TESTNET (fake money)' if t.testnet else 'LIVE (real money)'}")
        pos = t.futures_positions()
        st.write("**Open positions:**")
        st.dataframe(pd.DataFrame(pos) if pos else pd.DataFrame([{"info": "no open trades"}]),
                     use_container_width=True, hide_index=True)
    except Exception as e:
        st.caption(f"(positions unavailable — check keys in .env: {e})")
    if LOG_FILE.exists():
        st.write("**Bot log (latest):**")
        st.code("".join(LOG_FILE.read_text(errors="ignore").splitlines(keepends=True)[-25:]) or "(log empty)")
    st.caption("↻ Auto-refreshes every 60 seconds")


live_status()

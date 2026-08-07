"""Data Collector — a READ-ONLY monitor for the OI + liquidation recorder (vivek-recorder service).
It only reads the recorder's files; it never trades and is fully separate from the bot's logic.
We collect ~1 week, then backtest the OI (#1) and liquidation (#3) special-entry ideas on it."""
import json
import time
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OI_CSV, LIQ_CSV, STATUS = DATA / "oi_history.csv", DATA / "liq_events.csv", DATA / "recorder_status.json"
TARGET_DAYS = 7

st.set_page_config(page_title="Vivek — Data Collector", page_icon="📈", layout="wide")
st.title("📈 Data Collector")
st.caption("Collecting Open-Interest + liquidation data to backtest the OI (#1) and liquidation (#3) "
           "special-entry ideas. This page only READS the recorder's files — it does not affect trading.")


def tail_lines(path, kb=600):
    """Read just the last ~kb of a growing CSV (fast even when the file is huge)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - kb * 1024))
            chunk = f.read().decode("utf-8", "ignore")
        return chunk.splitlines()
    except Exception:
        return []


def tail_df(path, cols, kb=600):
    lines = tail_lines(path, kb)
    rows = [ln.split(",") for ln in lines if ln and not ln.startswith("ts,")]
    rows = [r for r in rows if len(r) == len(cols)]
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows, columns=cols)
    for c in cols:
        if c not in ("symbol", "side"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["ts"])


# ---- status ----
status = {}
if STATUS.exists():
    try:
        status = json.load(open(STATUS))
    except Exception:
        pass

alive = False
if STATUS.exists():
    alive = (time.time() - STATUS.stat().st_mtime) < 180        # heartbeat within 3 min

ws = status.get("ws", "unknown")
dot = "#178a3a" if alive else "#c0392b"
st.markdown(
    f'<div style="display:flex;align-items:center;gap:.6rem;margin:.3rem 0 1rem">'
    f'<span style="width:9px;height:9px;border-radius:50%;background:{dot};display:inline-block"></span>'
    f'<b>{"Recorder running" if alive else "Recorder not updating"}</b>'
    f'<span style="color:#667085">· liquidation stream: {ws}</span></div>', unsafe_allow_html=True)

started = status.get("started")
elapsed_d = None
if started:
    try:
        from datetime import datetime, timezone
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)   # naive UTC, matches `started`
        elapsed_d = (now_naive - pd.to_datetime(started)).total_seconds() / 86400
    except Exception:
        elapsed_d = None

m = st.columns(4)
m[0].metric("Coins tracked", status.get("coins", "—"))
m[1].metric("OI samples", f"{status.get('oi_samples', 0):,}")
m[2].metric("Liquidations logged", f"{status.get('liq_events', 0):,}")
m[3].metric("Collecting for", f"{elapsed_d:.1f} d" if elapsed_d is not None else "—")

if elapsed_d is not None:
    st.progress(min(1.0, elapsed_d / TARGET_DAYS),
                text=f"{elapsed_d:.1f} / {TARGET_DAYS} days toward the backtest sample")
st.caption(f"Started (UTC): {started or '—'} · last OI poll: {status.get('last_oi', '—')} · "
           f"last liquidation: {status.get('last_liq', '—')}")

st.divider()

# ---- liquidations (last hour, from the file tail) ----
st.subheader("💥 Recent liquidations")
liq = tail_df(LIQ_CSV, ["ts", "symbol", "side", "price", "qty", "usd"], kb=800)
if liq.empty:
    st.info("No liquidations logged yet (or the recorder just started).")
else:
    liq["dt"] = pd.to_datetime(liq["ts"], unit="ms")
    cutoff = liq["ts"].max() - 3600_000
    last_h = liq[liq["ts"] >= cutoff]
    # BUY-side = a SHORT was liquidated (bullish squeeze); SELL = a LONG liquidated (bearish flush)
    g = last_h.assign(kind=last_h["side"].map({"BUY": "short-liqs (↑ squeeze)", "SELL": "long-liqs (↓ flush)"}))
    lead = (g.groupby(["symbol", "kind"])["usd"].sum().reset_index()
            .sort_values("usd", ascending=False).head(15))
    c1, c2 = st.columns(2)
    c1.markdown("**Biggest liquidation clusters — last 1h ($)**")
    c1.dataframe(lead.style.format({"usd": "${:,.0f}"}), use_container_width=True, hide_index=True)
    recent = liq.sort_values("ts", ascending=False).head(15)[["dt", "symbol", "side", "price", "usd"]]
    c2.markdown("**Most recent individual liquidations**")
    c2.dataframe(recent.style.format({"price": "{:.6g}", "usd": "${:,.0f}"}),
                 use_container_width=True, hide_index=True)

st.divider()

# ---- OI freshness (from the file tail) ----
st.subheader("📊 Open-Interest sampling")
oi = tail_df(OI_CSV, ["ts", "symbol", "open_interest"], kb=400)
if oi.empty:
    st.info("No OI samples yet.")
else:
    oi["dt"] = pd.to_datetime(oi["ts"], unit="ms")
    latest = oi.sort_values("ts").groupby("symbol").tail(1)
    st.caption(f"Latest tail covers {oi['symbol'].nunique()} coins; newest sample "
               f"{oi['dt'].max()} UTC. Full history in data/oi_history.csv for the backtest.")
    st.dataframe(latest.sort_values("open_interest", ascending=False)
                 .head(12)[["symbol", "open_interest", "dt"]],
                 use_container_width=True, hide_index=True)

st.caption("↻ Refresh the page to update. Backtest runs once ~7 days of data are collected.")

"""Isolated OI + liquidation DATA RECORDER.

Runs as its OWN service (vivek-recorder) and touches NOTHING in the trading bot — no shared code,
no state, no API keys (public Binance endpoints only). It just writes two CSVs that we'll backtest
after ~1 week to settle the OI (#1) and liquidation (#3) special-entry ideas.

  data/oi_history.csv   ts,symbol,open_interest        (polled every ~60s for the liquid alt universe)
  data/liq_events.csv   ts,symbol,side,price,qty,usd   (every liquidation on those coins, live websocket)
  data/recorder_status.json                            (heartbeat for the dashboard page)
"""
import asyncio
import json
import os
import threading
import time
from datetime import datetime, timezone

import requests
import websockets

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)
OI_CSV = os.path.join(DATA, "oi_history.csv")
LIQ_CSV = os.path.join(DATA, "liq_events.csv")
STATUS = os.path.join(DATA, "recorder_status.json")

FAPI = "https://fapi.binance.com"
WS_URL = "wss://fstream.binance.com/ws/!forceOrder@arr"
EXCLUDE = {"BTC", "ETH", "BNB", "SOL", "XRP", "BCH", "LTC", "ADA", "TRX", "DOGE", "TON", "DOT"}

UNIV = set()                                   # shared: coins we care about (updated hourly)
state = {"started": None, "oi_samples": 0, "liq_events": 0, "coins": 0,
         "last_oi": None, "last_liq": None, "ws": "starting"}
_lock = threading.Lock()


def now_ms():
    return int(time.time() * 1000)


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def append(path, line):
    with open(path, "a") as f:
        f.write(line + "\n")


def write_status():
    try:
        json.dump(state, open(STATUS, "w"))
    except Exception:
        pass


def ensure_headers():
    if not os.path.exists(OI_CSV):
        append(OI_CSV, "ts,symbol,open_interest")
    if not os.path.exists(LIQ_CSV):
        append(LIQ_CSV, "ts,symbol,side,price,qty,usd")


def universe():
    """Liquid (>=50M 24h vol) USDT alt perps, majors excluded — the same set specials trade."""
    try:
        t = requests.get(FAPI + "/fapi/v1/ticker/24hr", timeout=20).json()
        liq = sorted([x for x in t if x["symbol"].endswith("USDT") and float(x["quoteVolume"]) >= 50e6],
                     key=lambda x: -float(x["quoteVolume"]))
        return [x["symbol"] for x in liq if x["symbol"][:-4] not in EXCLUDE][:70]
    except Exception:
        return []


def oi_loop():
    """Poll open interest for every universe coin ~every 60s. ~70 light requests/min — trivial load."""
    global UNIV
    last_univ = 0.0
    while True:
        t0 = time.time()
        if time.time() - last_univ > 3600:                 # refresh the coin list hourly
            syms = universe()
            if syms:
                UNIV = set(syms)
                with _lock:
                    state["coins"] = len(syms)
            last_univ = time.time()
        n = 0
        for s in sorted(UNIV):
            try:
                r = requests.get(FAPI + "/fapi/v1/openInterest", params={"symbol": s}, timeout=10).json()
                oi = float(r.get("openInterest", 0) or 0)
                if oi > 0:
                    append(OI_CSV, f"{now_ms()},{s},{oi}")
                    n += 1
            except Exception:
                pass
            time.sleep(0.05)                                # gentle pacing (<20 req/s)
        with _lock:
            state["oi_samples"] += n
            state["last_oi"] = utc()
        write_status()
        time.sleep(max(5, 60 - (time.time() - t0)))         # keep ~60s cadence


async def liq_loop():
    """Consume the all-market liquidation stream; keep only universe coins. Auto-reconnects forever."""
    while True:
        try:
            async with websockets.connect(WS_URL, ping_interval=180, ping_timeout=60,
                                           max_queue=None) as ws:
                with _lock:
                    state["ws"] = "connected"
                write_status()
                async for msg in ws:
                    try:
                        data = json.loads(msg)
                        events = data if isinstance(data, list) else [data]
                        for ev in events:
                            o = ev.get("o", {})
                            sym = o.get("s", "")
                            if sym not in UNIV:
                                continue
                            side = o.get("S", "")            # BUY = a SHORT was liquidated (bullish)
                            price = float(o.get("ap") or o.get("p") or 0)
                            qty = float(o.get("q") or 0)
                            usd = price * qty
                            append(LIQ_CSV, f"{o.get('T', now_ms())},{sym},{side},{price},{qty},{usd:.2f}")
                            with _lock:
                                state["liq_events"] += 1
                                state["last_liq"] = utc()
                            if state["liq_events"] % 25 == 0:
                                write_status()
                    except Exception:
                        continue
        except Exception:
            with _lock:
                state["ws"] = "reconnecting"
            write_status()
            await asyncio.sleep(5)


def main():
    ensure_headers()
    UNIV.update(universe())
    with _lock:
        state["started"] = utc()
        state["coins"] = len(UNIV)
    write_status()
    print(f"{utc()} recorder up | {len(UNIV)} coins | OI->{OI_CSV} | LIQ->{LIQ_CSV}", flush=True)
    threading.Thread(target=oi_loop, daemon=True).start()
    asyncio.run(liq_loop())


if __name__ == "__main__":
    main()

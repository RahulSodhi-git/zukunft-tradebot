"""Isolated OI + liquidation DATA RECORDER (v2).

Runs as its OWN service (vivek-recorder), touches NOTHING in the trading bot. Collects:
  data/oi_history.csv   ts,symbol,open_interest        (Binance REST, every ~60s — works everywhere)
  data/liq_buckets.csv  ts,symbol,long_usd,short_usd   (Coinalyze REST, 5-min buckets — polled every 5m)
  data/recorder_status.json                            (heartbeat for the dashboard page)

Binance's own futures liquidation WEBSOCKET is geo-blocked to this region (spot WS works, futures WS
delivers nothing), so we source real liquidation data from Coinalyze's REST API instead. Needs a free
COINALYZE_KEY in .env. No trading, no bot keys used for this.
"""
import json
import os
import threading
import time
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(ROOT, ".env"))
COINALYZE_KEY = os.getenv("COINALYZE_KEY", "")
DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)
OI_CSV = os.path.join(DATA, "oi_history.csv")
LIQ_CSV = os.path.join(DATA, "liq_buckets.csv")
STATUS = os.path.join(DATA, "recorder_status.json")

FAPI = "https://fapi.binance.com"
CB = "https://api.coinalyze.net/v1"
EXCLUDE = {"BTC", "ETH", "BNB", "SOL", "XRP", "BCH", "LTC", "ADA", "TRX", "DOGE", "TON", "DOT"}
MIN_VOL = 5e6           # $5M 24h floor — low enough to catch movers when they spike into tradeable range
MAX_COINS = 200         # track the top-N crypto-perps by volume (bounds OI-cycle time + Coinalyze load)
LIQ_CAP = 75            # Coinalyze liquidations: only the top-N by volume (the free tier can't do all 200)

UNIV = set()            # Binance symbols we track (OI, from Binance — cheap, all of them)
UNIV_RANKED = []        # same coins but VOLUME-ORDERED, so liq can take the top-N (Coinalyze free-tier safe)
CZMAP = {}              # Binance symbol -> Coinalyze symbol
LAST_TS = {}            # Coinalyze symbol -> last liq bucket ts written (dedupe)
state = {"started": None, "oi_samples": 0, "liq_buckets": 0, "coins": 0,
         "last_oi": None, "last_liq": None, "coinalyze": "starting"}
_lock = threading.Lock()
sess = requests.Session()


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
        append(LIQ_CSV, "ts,symbol,long_usd,short_usd")


def universe():
    """Top crypto-perps by 24h volume, matching the bot's tradeable set (contractType PERPETUAL,
    underlyingType COIN/PREMARKET, USDT, TRADING) so the recorder tracks the SAME coins the bot can
    actually trade — including the lower-volume movers the specials/normals pick, not just the top-70
    blue-chips. Refreshed periodically, so a coin spiking into range gets picked up while it's active."""
    try:
        info = sess.get(FAPI + "/fapi/v1/exchangeInfo", timeout=20).json()
        crypto = {s["symbol"] for s in info.get("symbols", [])
                  if s.get("contractType") == "PERPETUAL"
                  and s.get("underlyingType") in ("COIN", "PREMARKET")
                  and s.get("quoteAsset") == "USDT" and s.get("status") == "TRADING"}
        t = sess.get(FAPI + "/fapi/v1/ticker/24hr", timeout=20).json()
        ranked = sorted(((x["symbol"], float(x["quoteVolume"])) for x in t
                         if x["symbol"] in crypto and float(x["quoteVolume"]) >= MIN_VOL
                         and x["symbol"][:-4] not in EXCLUDE), key=lambda kv: -kv[1])
        return [s for s, _ in ranked[:MAX_COINS]]
    except Exception:
        return []


def build_czmap(binance_syms):
    """Map each Binance symbol to its Coinalyze symbol (e.g. UNIUSDT -> UNIUSDT_PERP.A)."""
    try:
        mk = sess.get(CB + "/future-markets", params={"api_key": COINALYZE_KEY}, timeout=30).json()
        onex = {m["symbol_on_exchange"]: m["symbol"] for m in mk
                if m.get("exchange") == "A" and m.get("is_perpetual")
                and m.get("quote_asset") == "USDT" and m.get("has_buy_sell_data")}
        return {b: onex[b] for b in binance_syms if b in onex}
    except Exception:
        return {}


def seed_last_ts():
    """On start, read existing liq buckets so we don't re-write duplicates."""
    if not os.path.exists(LIQ_CSV):
        return
    try:
        with open(LIQ_CSV) as f:
            next(f, None)
            for ln in f:
                p = ln.strip().split(",")
                if len(p) == 4:
                    ts, sym = int(p[0]), p[1]
                    LAST_TS[sym] = max(LAST_TS.get(sym, 0), ts)
    except Exception:
        pass


def oi_loop():
    """Poll Binance open interest for every universe coin ~every 60s (light REST — trivial load)."""
    global UNIV, CZMAP
    last_univ = 0.0
    while True:
        t0 = time.time()
        if time.time() - last_univ > 1800:                     # refresh universe every 30 min
            syms = universe()
            if syms:
                UNIV = set(syms)
                UNIV_RANKED[:] = syms                           # volume-ordered, for the liq top-N cap
                CZMAP = build_czmap(syms) or CZMAP
                with _lock:
                    state["coins"] = len(syms)
            last_univ = time.time()
        n = 0
        for s in sorted(UNIV):
            try:
                r = sess.get(FAPI + "/fapi/v1/openInterest", params={"symbol": s}, timeout=10).json()
                oi = float(r.get("openInterest", 0) or 0)
                if oi > 0:
                    append(OI_CSV, f"{now_ms()},{s},{oi}")
                    n += 1
            except Exception:
                pass
            time.sleep(0.03)                                   # ~200 coins still fit inside the 60s cycle
        with _lock:
            state["oi_samples"] += n
            state["last_oi"] = utc()
        write_status()
        time.sleep(max(5, 60 - (time.time() - t0)))


def liq_loop():
    """Poll Coinalyze liquidation-history (5-min buckets) for the universe every 5 min; append only
    NEW buckets. Builds our own deep history that outlives Coinalyze's rolling-window deletion."""
    if not COINALYZE_KEY:
        with _lock:
            state["coinalyze"] = "no COINALYZE_KEY in .env"
        write_status()
        return
    seed_last_ts()
    while True:
        # only the top-N by volume -> the Coinalyze FREE tier can't handle all 200 (it errors, which
        # used to crash this loop). OI still covers every coin; liquidations track the most-liquid set.
        base = UNIV_RANKED[:LIQ_CAP] or sorted(UNIV)
        czs = [CZMAP[b] for b in base if b in CZMAP]
        rev = {v: k for k, v in CZMAP.items()}
        got, ok, err = 0, False, None
        for i in range(0, len(czs), 15):                       # batch symbols per request
            batch = czs[i:i + 15]
            try:
                d = sess.get(CB + "/liquidation-history",
                             params={"api_key": COINALYZE_KEY, "symbols": ",".join(batch),
                                     "interval": "5min", "from": int(time.time()) - 7200,
                                     "to": int(time.time()), "convert_to_usd": "true"}, timeout=30).json()
            except Exception as e:
                d, err = None, f"{type(e).__name__}: {str(e)[:80]}"
            if not isinstance(d, list):                        # error response (dict/str/rate-limit) -> skip
                if d is not None:
                    err = str(d)[:140]                         # capture the reason instead of crashing
                time.sleep(1)
                continue
            ok = True
            for row in d:
                if not isinstance(row, dict):                  # be defensive about odd rows too
                    continue
                cz = row.get("symbol", "")
                binsym = rev.get(cz, cz)
                for h in row.get("history", []):
                    ts = int(h["t"])
                    if ts <= LAST_TS.get(cz, 0):
                        continue
                    append(LIQ_CSV, f"{ts},{binsym},{h.get('l', 0):.2f},{h.get('s', 0):.2f}")
                    LAST_TS[cz] = ts
                    got += 1
            time.sleep(1)
        with _lock:
            state["liq_buckets"] += got
            state["coinalyze"] = "ok" if ok else (f"error: {err}" if err else "error")
            if got:
                state["last_liq"] = utc()
        write_status()
        time.sleep(300)                                         # every 5 minutes


def main():
    ensure_headers()
    _syms = universe()
    UNIV.update(_syms)
    UNIV_RANKED[:] = _syms                                      # volume-ordered for the liq top-N
    CZMAP.update(build_czmap(list(UNIV)))
    with _lock:
        state["started"] = utc()
        state["coins"] = len(UNIV)
    write_status()
    print(f"{utc()} recorder v2 up | {len(UNIV)} coins | {len(CZMAP)} on Coinalyze | "
          f"key={'set' if COINALYZE_KEY else 'MISSING'}", flush=True)
    threading.Thread(target=oi_loop, daemon=True).start()
    liq_loop()


if __name__ == "__main__":
    main()

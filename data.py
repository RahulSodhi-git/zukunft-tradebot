"""Fetch public Binance market data (no API key needed) — spot + USD-M futures.

Spot uses data-api.binance.vision (works from US/cloud). Futures uses fapi
(needed for futures-only coins like LABUSDT). Futures is geo-blocked from US
cloud hosts, so those coins load only when the app runs from a non-US location.
"""
import requests
import pandas as pd

SPOT_HOSTS = ["https://data-api.binance.vision", "https://api.binance.com"]
FUT_HOSTS = ["https://fapi.binance.com"]


def _get(hosts, path, params):
    last = None
    for h in hosts:
        try:
            r = requests.get(h + path, params=params, timeout=15)
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code} from {h}"
        except Exception as e:
            last = str(e)
    raise RuntimeError(last or "request failed")


def _to_df(data):
    cols = ["open_time", "open", "high", "low", "close", "volume",
            "close_time", "qav", "trades", "tbav", "tqav", "ignore"]
    df = pd.DataFrame(data, columns=cols)
    df["time"] = pd.to_datetime(df["open_time"], unit="ms")
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = df[c].astype(float)
    return df[["time", "open", "high", "low", "close", "volume"]]


def get_ohlcv(symbol="BTCUSDT", interval="1d", limit=500, closed_only=False):
    symbol = symbol.upper()
    p = {"symbol": symbol, "interval": interval, "limit": limit}
    try:                                    # spot first (cloud-safe)
        df = _to_df(_get(SPOT_HOSTS, "/api/v3/klines", p))
    except Exception:                       # fall back to futures (futures-only coins)
        df = _to_df(_get(FUT_HOSTS, "/fapi/v1/klines", p))
    if closed_only and len(df) > 1:         # drop the still-forming last candle
        df = df.iloc[:-1].reset_index(drop=True)
    return df


def get_symbols(quote="USDT"):
    """All actively trading spot + futures perpetual pairs for a quote asset."""
    out = set()
    try:
        info = _get(SPOT_HOSTS, "/api/v3/exchangeInfo", {})
        out |= {s["symbol"] for s in info["symbols"]
                if s.get("status") == "TRADING" and s.get("quoteAsset") == quote}
    except Exception:
        pass
    try:                                    # futures (skipped silently if geo-blocked)
        finfo = _get(FUT_HOSTS, "/fapi/v1/exchangeInfo", {})
        out |= {s["symbol"] for s in finfo["symbols"]
                if s.get("status") == "TRADING" and s.get("quoteAsset") == quote
                and s.get("contractType") == "PERPETUAL"}
    except Exception:
        pass
    return sorted(out) or ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]

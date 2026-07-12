"""Fetch public Binance market data (no API key needed).

Uses data-api.binance.vision first — the public market-data host that is NOT
geo-blocked, so it works from US-based cloud servers (e.g. Streamlit Cloud).
"""
import requests
import pandas as pd

HOSTS = [
    "https://data-api.binance.vision",  # public data host — works from cloud/US
    "https://api.binance.com",
    "https://api1.binance.com",
]


def _get(path, params):
    last = None
    for host in HOSTS:
        try:
            r = requests.get(host + path, params=params, timeout=15)
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code} from {host}"
        except Exception as e:
            last = str(e)
    raise RuntimeError(f"All Binance endpoints failed ({last})")


def get_ohlcv(symbol="BTCUSDT", interval="1d", limit=500):
    data = _get("/api/v3/klines",
                {"symbol": symbol.upper(), "interval": interval, "limit": limit})
    cols = ["open_time", "open", "high", "low", "close", "volume",
            "close_time", "qav", "trades", "tbav", "tqav", "ignore"]
    df = pd.DataFrame(data, columns=cols)
    df["time"] = pd.to_datetime(df["open_time"], unit="ms")
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = df[c].astype(float)
    return df[["time", "open", "high", "low", "close", "volume"]]


def get_symbols(quote="USDT"):
    """All actively trading spot pairs for a quote asset (e.g. every *USDT coin)."""
    info = _get("/api/v3/exchangeInfo", {})
    syms = [s["symbol"] for s in info["symbols"]
            if s.get("status") == "TRADING" and s.get("quoteAsset") == quote]
    return sorted(syms)

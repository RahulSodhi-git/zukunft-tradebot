"""Fetch public OHLCV candles from Binance (no API key needed)."""
import requests
import pandas as pd

URL = "https://api.binance.com/api/v3/klines"


def get_ohlcv(symbol="BTCUSDT", interval="1d", limit=500):
    params = {"symbol": symbol.upper(), "interval": interval, "limit": limit}
    r = requests.get(URL, params=params, timeout=15)
    r.raise_for_status()
    cols = ["open_time", "open", "high", "low", "close", "volume",
            "close_time", "qav", "trades", "tbav", "tqav", "ignore"]
    df = pd.DataFrame(r.json(), columns=cols)
    df["time"] = pd.to_datetime(df["open_time"], unit="ms")
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = df[c].astype(float)
    return df[["time", "open", "high", "low", "close", "volume"]]

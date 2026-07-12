"""Technical indicators built from OHLCV data (no external TA library needed)."""
import numpy as np
import pandas as pd


def ema(s, span):
    return s.ewm(span=span, adjust=False).mean()


def rsi(s, period=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    dn = -d.clip(upper=0).ewm(alpha=1 / period, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def macd(s, fast=12, slow=26, signal=9):
    line = ema(s, fast) - ema(s, slow)
    return line, ema(line, signal)


def atr(df, period=14):
    h, l, c = df["high"], df["low"], df["close"]
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False).mean()


def supertrend(df, period=10, factor=3):
    """Return trend direction: +1 (up) or -1 (down)."""
    hl2 = (df["high"] + df["low"]) / 2
    a = atr(df, period)
    upper = (hl2 + factor * a).values
    lower = (hl2 - factor * a).values
    close = df["close"].values
    n = len(df)
    fu, fl, dir_ = upper.copy(), lower.copy(), np.ones(n)
    for i in range(1, n):
        fu[i] = upper[i] if (upper[i] < fu[i - 1] or close[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = lower[i] if (lower[i] > fl[i - 1] or close[i - 1] < fl[i - 1]) else fl[i - 1]
        if close[i] > fu[i - 1]:
            dir_[i] = 1
        elif close[i] < fl[i - 1]:
            dir_[i] = -1
        else:
            dir_[i] = dir_[i - 1]
    return pd.Series(dir_, index=df.index)


def adx(df, period=14):
    """Trend strength (0-100). >25 = strong trend, <20 = ranging."""
    h, l, c = df["high"], df["low"], df["close"]
    up, dn = h.diff(), -l.diff()
    plus = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    minus = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr_ = tr.ewm(alpha=1 / period, adjust=False).mean()
    p_di = 100 * plus.ewm(alpha=1 / period, adjust=False).mean() / atr_
    m_di = 100 * minus.ewm(alpha=1 / period, adjust=False).mean() / atr_
    dx = 100 * (p_di - m_di).abs() / (p_di + m_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / period, adjust=False).mean()


def donchian(df, period=20):
    upper = df["high"].rolling(period).max().shift(1)
    lower = df["low"].rolling(period).min().shift(1)
    return upper, lower

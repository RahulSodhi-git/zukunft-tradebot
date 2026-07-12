"""Trading strategies. Each returns a position array: +1 = long, -1 = short, 0 = flat.
All strategies can go BOTH ways (long & short) so they fit a futures/leverage agent.
"""
import numpy as np
import pandas as pd

from indicators import ema, rsi, macd, supertrend, adx, donchian


def _hold(sig, index):
    """Turn a sparse signal of {1, -1, nan} into a continuous held position."""
    return pd.Series(sig, index=index).ffill().fillna(0).values


# ---------------- Classic (now long + short) ----------------
def ema_crossover(df, fast=20, slow=50):
    return np.where(ema(df["close"], fast) > ema(df["close"], slow), 1, -1)


def rsi_meanrev(df, low=30, high=70):
    r = rsi(df["close"])
    sig = np.where(r < low, 1, np.where(r > high, -1, np.nan))
    return _hold(sig, df.index)


def macd_strategy(df):
    line, sig = macd(df["close"])
    return np.where(line > sig, 1, -1)


def bollinger_meanrev(df, period=20, k=2):
    ma = df["close"].rolling(period).mean()
    sd = df["close"].rolling(period).std()
    sig = np.where(df["close"] < ma - k * sd, 1,
                   np.where(df["close"] > ma + k * sd, -1, np.nan))
    return _hold(sig, df.index)


# ---------------- Advanced (research-backed, 2025-2026) ----------------
def supertrend_strategy(df, period=10, factor=3):
    """Supertrend trend-follow — top BTC tool on 4H (ATR 10, Factor 3)."""
    return supertrend(df, period, factor).values


def supertrend_fusion(df):
    """Two Supertrends must agree — filters whipsaws on volatile alts."""
    a, b = supertrend(df, 10, 3), supertrend(df, 20, 5)
    return np.where((a == 1) & (b == 1), 1, np.where((a == -1) & (b == -1), -1, 0))


def donchian_adx(df, period=20, adx_min=20):
    """Turtle breakout + ADX trend filter (~63% win in trending regimes)."""
    up, lo = donchian(df, period)
    ax = adx(df)
    sig = np.where((df["close"] > up) & (ax > adx_min), 1,
                   np.where((df["close"] < lo) & (ax > adx_min), -1, np.nan))
    pos = _hold(sig, df.index)
    return np.where(ax.values < adx_min, 0, pos)  # stay flat when market is ranging


def regime_adaptive(df, adx_min=25):
    """Trend-follow (Supertrend) when ADX>25, else mean-revert (RSI)."""
    ax = adx(df).values
    trend = supertrend(df, 10, 3).values
    r = rsi(df["close"])
    mr = _hold(np.where(r < 40, 1, np.where(r > 60, -1, np.nan)), df.index)
    return np.where(ax >= adx_min, trend, mr)


def supertrend_rsi_volume(df):
    """Popular 3-layer stack: trend (Supertrend) + momentum (RSI) + volume confirm."""
    st = supertrend(df, 10, 3).values
    r = rsi(df["close"]).values
    vol_ok = df["volume"].values > df["volume"].rolling(20).mean().values
    sig = np.where((st == 1) & (r > 50) & vol_ok, 1,
                   np.where((st == -1) & (r < 50) & vol_ok, -1, np.nan))
    return _hold(sig, df.index)


def momentum_roc(df, period=14):
    """Rate-of-change momentum: long if rising, short if falling."""
    roc = df["close"].pct_change(period)
    return np.where(roc > 0, 1, np.where(roc < 0, -1, 0))


def buy_hold(df):
    return np.ones(len(df))


STRATEGIES = {
    "Supertrend (10,3)": supertrend_strategy,
    "Supertrend Fusion": supertrend_fusion,
    "Donchian + ADX Breakout": donchian_adx,
    "Regime-Adaptive (ADX)": regime_adaptive,
    "Supertrend + RSI + Volume": supertrend_rsi_volume,
    "Momentum (ROC-14)": momentum_roc,
    "EMA Crossover (20/50)": ema_crossover,
    "MACD (12/26/9)": macd_strategy,
    "RSI Mean-Reversion": rsi_meanrev,
    "Bollinger Mean-Reversion": bollinger_meanrev,
    "Buy & Hold": buy_hold,
}

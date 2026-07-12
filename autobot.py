"""Auto coin-picker: scan many coins across timeframes, backtest all strategies
(NET of fees), and rank which coin+timeframe+strategy is best to trade right now."""
import numpy as np

from data import get_ohlcv
from strategies import STRATEGIES
from backtest import run

# Curated liquid universe (Option A) — fast to scan, sensible to trade.
UNIVERSE = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT",
            "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT", "DOTUSDT", "TRXUSDT",
            "ATOMUSDT", "NEARUSDT", "APTUSDT", "ARBUSDT", "OPUSDT", "SUIUSDT",
            "INJUSDT", "TIAUSDT"]
TIMEFRAMES = ("1h", "2h", "4h", "1d")


def _score(net, trades, win):
    """Reward net profit + reliability (more trades) + win rate."""
    reliability = 0.5 + 0.5 * min(trades / 40, 1.0)
    return net * reliability * (win / 100 + 0.5)


def best_for(symbol, timeframes=TIMEFRAMES, min_trades=20, fee=0.0005):
    """Best (timeframe, strategy) for one coin. Returns a dict or None."""
    best = None
    for tf in timeframes:
        try:
            df = get_ohlcv(symbol, tf, 500, closed_only=True)
        except Exception:
            continue
        for name, (fn, level) in STRATEGIES.items():
            if name == "Buy & Hold":
                continue
            r = run(df, np.asarray(fn(df), float), fee=fee)
            if r["trades"] >= min_trades and r["return_pct"] > 0:
                sc = _score(r["return_pct"], r["trades"], r["win_rate"])
                if best is None or sc > best["score"]:
                    best = {"symbol": symbol, "timeframe": tf, "strategy": name,
                            "signal": int(np.asarray(fn(df), float)[-1]),
                            "net": round(r["return_pct"], 1), "gross": round(r["gross_return_pct"], 1),
                            "fees": r["fees_pct"], "trades": r["trades"],
                            "win": round(r["win_rate"]), "dd": round(r["max_dd"], 1),
                            "score": round(sc, 1)}
    return best


def scan_and_rank(coins=None, timeframes=TIMEFRAMES, min_trades=20, fee=0.0005):
    """Scan the universe → ranked list (best coin to trade first)."""
    coins = coins or UNIVERSE
    out = [b for b in (best_for(c, timeframes, min_trades, fee) for c in coins) if b]
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


def equity_for(symbol, timeframe, strategy_name, leverage=1, fee=0.0005):
    """Recompute price + equity curve for one pick (for charts)."""
    df = get_ohlcv(symbol, timeframe, 500, closed_only=True)
    fn = STRATEGIES[strategy_name][0]
    r = run(df, np.asarray(fn(df), float), leverage=leverage, fee=fee)
    return df, r

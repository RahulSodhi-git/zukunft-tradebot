"""Auto coin-picker: scan many coins across timeframes, backtest all strategies
(NET of fees), and rank which coin+timeframe+strategy is best to trade right now.
Network fetches run in parallel (the slow part), so a full scan takes ~15-30s."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from data import get_ohlcv
from strategies import STRATEGIES
from backtest import run
from signals import auto_leverage

# Curated liquid universe (Option A) — fast to scan, sensible to trade.
UNIVERSE = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT",
            "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT", "DOTUSDT", "TRXUSDT",
            "ATOMUSDT", "NEARUSDT", "APTUSDT", "ARBUSDT", "OPUSDT", "SUIUSDT",
            "INJUSDT", "TIAUSDT"]
TIMEFRAMES = ("4h", "1d")   # swing timeframes — fewer fetches, less noise
CANDLES = 400

# Coins that are ALWAYS high-volume — a "spike" on these means nothing, so never flag them.
SPIKE_EXCLUDE = {"BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"}


def _score(net, trades, win):
    """Reward net profit + reliability (more trades) + win rate."""
    return net * (0.5 + 0.5 * min(trades / 40, 1.0)) * (win / 100 + 0.5)


def _fetch(task):
    sym, tf = task
    try:
        return sym, tf, get_ohlcv(sym, tf, CANDLES, closed_only=True)
    except Exception:
        return sym, tf, None


def scan_and_rank(coins=None, timeframes=TIMEFRAMES, min_trades=20, fee=0.0005,
                  max_leverage=5, coin_limit=120, max_return=300,
                  spike_ratio=3.0, spike_boost=1.5, spike_exclude=None):
    """Scan ALL liquid coins (dynamic, ranked by volume) → ranked best coins to trade.
    coin_limit caps how many of the most-liquid coins to scan (0 = every liquid coin).
    Each pick includes 'confirmations' = how many strategies agree on the direction."""
    if coins is None:
        from data import tradeable_universe
        coins = tradeable_universe(limit=coin_limit) or list(UNIVERSE)   # dynamic, no fixed list
    coins = list(coins)
    spike_exclude = set(spike_exclude) if spike_exclude is not None else SPIKE_EXCLUDE

    tasks = [(c, tf) for c in coins for tf in timeframes]
    data = {}
    with ThreadPoolExecutor(max_workers=24) as ex:      # parallel network fetches
        for sym, tf, df in ex.map(_fetch, tasks):
            if df is not None and len(df) > 50:
                data[(sym, tf)] = df

    results = []
    for c in coins:
        best = None
        for tf in timeframes:
            df = data.get((c, tf))
            if df is None:
                continue
            sigs, tf_best = {}, None
            for name, (fn, level) in STRATEGIES.items():
                if name == "Buy & Hold":
                    continue
                pos = np.asarray(fn(df), float)
                sigs[name] = int(pos[-1])
                r = run(df, pos, fee=fee)
                if r["trades"] >= min_trades and 0 < r["return_pct"] <= max_return:   # skip overfit
                    sc = _score(r["return_pct"], r["trades"], r["win_rate"])
                    if tf_best is None or sc > tf_best["score"]:
                        tf_best = {"symbol": c, "timeframe": tf, "strategy": name,
                                   "signal": int(pos[-1]), "net": round(r["return_pct"], 1),
                                   "gross": round(r["gross_return_pct"], 1), "fees": r["fees_pct"],
                                   "trades": r["trades"], "win": round(r["win_rate"]),
                                   "dd": round(r["max_dd"], 1), "score": round(sc, 1)}
            if tf_best:
                tf_best["confirmations"] = sum(1 for v in sigs.values() if v == tf_best["signal"])
                if best is None or tf_best["score"] > best["score"]:
                    best = tf_best
        if best:
            dfb = data[(best["symbol"], best["timeframe"])]
            fnb = STRATEGIES[best["strategy"]][0]
            best["leverage"] = auto_leverage(dfb, np.asarray(fnb(dfb), float),
                                             {"max_leverage": max_leverage})
            # volume spike: latest candle volume vs the recent average (free — df already loaded)
            vols = dfb["volume"].values
            base = vols[-21:-1].mean() if len(vols) > 21 else (vols[:-1].mean() if len(vols) > 1 else 0)
            best["vol_spike"] = round(vols[-1] / base, 1) if base > 0 else 0
            best["volume_flag"] = bool(best["vol_spike"] >= spike_ratio and c not in spike_exclude)
            if best["volume_flag"]:
                best["score"] = round(best["score"] * spike_boost, 1)   # prioritise spiking coins
            results.append(best)
    results.sort(key=lambda x: x["score"], reverse=True)
    return results


def equity_for(symbol, timeframe, strategy_name, leverage=1, fee=0.0005):
    """Recompute price + equity curve for one pick (for charts), at its auto leverage."""
    df = get_ohlcv(symbol, timeframe, CANDLES, closed_only=True)
    fn = STRATEGIES[strategy_name][0]
    return df, run(df, np.asarray(fn(df), float), leverage=leverage, fee=fee)

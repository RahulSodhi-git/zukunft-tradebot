"""The bot's brain: pick the best reliable strategy, read its live signal, and
auto-size take-profit / stop-loss from volatility (capped by fail-safe limits)."""
import numpy as np

from strategies import STRATEGIES
from backtest import run
from indicators import atr


def pick_best_strategy(df, min_trades=20):
    """Backtest all strategies; return the best one that is BOTH reliable and profitable.
    Returns (name, fn, return_pct, trades, win_rate) or None if nothing qualifies."""
    best = None
    for name, (fn, level) in STRATEGIES.items():
        if name == "Buy & Hold":
            continue
        r = run(df, np.asarray(fn(df), float))
        if r["trades"] >= min_trades and r["return_pct"] > 0:
            if best is None or r["return_pct"] > best[2]:
                best = (name, fn, r["return_pct"], r["trades"], r["win_rate"])
    return best


def latest_signal(fn, df):
    """+1 = go long, -1 = go short, 0 = stay flat (the strategy's newest reading)."""
    return int(np.asarray(fn(df), float)[-1])


def auto_leverage(df, positions, rules):
    """Pick the HIGHEST leverage (up to max_leverage) that stayed safe in the backtest —
    no liquidation and drawdown not worse than -40%. Volatile coins get less, calm coins more."""
    cap = rules.get("max_leverage", 5)
    lev = 1
    for cand in (1, 2, 3, 5):
        if cand > cap:
            break
        r = run(df, positions, leverage=cand)
        if not r["liquidated"] and r["max_dd"] > -40:
            lev = cand          # keep the highest that survived safely
    return lev


def auto_tp_sl(df, side, entry_price, rules):
    """Take-profit / stop-loss prices sized from ATR volatility, capped by fail-safes.
    Always returns a real stop-loss. side: +1 long / -1 short."""
    atr_pct = float(atr(df, 14).iloc[-1]) / entry_price * 100
    sl_pct = min(1.5 * atr_pct, rules["failsafe_max_stop_loss_pct"])   # fail-safe cap
    tp_pct = min(3.0 * atr_pct, rules["failsafe_max_take_profit_pct"])  # 2:1 reward:risk
    sl_pct, tp_pct = max(sl_pct, 0.3), max(tp_pct, 0.6)                 # never zero
    if side > 0:  # long
        tp, sl = entry_price * (1 + tp_pct / 100), entry_price * (1 - sl_pct / 100)
    else:         # short
        tp, sl = entry_price * (1 - tp_pct / 100), entry_price * (1 + sl_pct / 100)
    return tp, sl, round(tp_pct, 2), round(sl_pct, 2)

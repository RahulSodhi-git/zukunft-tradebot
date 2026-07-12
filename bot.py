"""Hands-off auto-trading bot (TESTNET).

You run it once:   python bot.py BTCUSDT 50
Then it loops forever:
  - backtest all strategies -> pick the best RELIABLE + PROFITABLE one
  - when that strategy signals Long/Short -> open the trade with your USDT
  - auto-set take-profit / stop-loss (capped by fail-safes) as REAL exchange orders
  - close on take-profit, stop-loss, or a strategy flip
Stop it anytime with Ctrl+C.
"""
import json
import os
import sys
import time

from data import get_ohlcv
from strategies import STRATEGIES
from signals import pick_best_strategy, latest_signal, auto_tp_sl
from trader.client import BinanceTrader
from trader import guards

STATE_FILE = "bot_state.json"
TIMEFRAME = "1h"
HISTORY = 500


def rules():
    with open("risk_rules.json") as f:
        return json.load(f)


def load_state():
    return json.load(open(STATE_FILE)) if os.path.exists(STATE_FILE) else {}


def save_state(s):
    json.dump(s, open(STATE_FILE, "w"), indent=2)


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def step(t, symbol, usdt, r, state, timeframe=TIMEFRAME):
    """One decision cycle: manage the open trade, or look for a new one."""
    leverage = r.get("default_leverage", 2)
    min_trades = r.get("min_trades_for_strategy", 20)

    df = get_ohlcv(symbol, timeframe, HISTORY, closed_only=True)  # fresh data, completed candles only
    price = t.futures_price(symbol)
    pos = state.get(symbol)

    # If the exchange already closed us (TP/SL hit while we slept), clear state.
    live = {p["symbol"] for p in t.futures_positions()}
    if pos and symbol not in live:
        log(f"{symbol}: position already closed on exchange (TP/SL hit). Resetting.")
        t.cancel_open_orders(symbol)
        state.pop(symbol, None)
        save_state(state)
        pos = None

    if pos:  # ---- manage the open trade ----
        side = pos["side"]
        fn = STRATEGIES[pos["strategy"]][0]
        flipped = latest_signal(fn, df) != side and latest_signal(fn, df) != 0
        hit_tp = price >= pos["tp"] if side > 0 else price <= pos["tp"]
        hit_sl = price <= pos["sl"] if side > 0 else price >= pos["sl"]
        reason = "take-profit" if hit_tp else ("stop-loss" if hit_sl else ("signal-flip" if flipped else None))
        if reason:
            t.close_futures(symbol)
            t.cancel_open_orders(symbol)
            state.pop(symbol, None)
            save_state(state)
            log(f"CLOSE {symbol} @ {price:.4f}  ({reason})")
        else:
            tag = "LONG" if side > 0 else "SHORT"
            log(f"HOLD {symbol} {tag} @ {price:.4f} | TP {pos['tp']:.4f} SL {pos['sl']:.4f} | via {pos['strategy']}")

    else:  # ---- flat: look for a new trade ----
        best = pick_best_strategy(df, min_trades)
        if not best:
            log(f"{symbol}: no reliable+profitable strategy right now → staying flat")
        else:
            name, fn, ret, ntr, win = best
            sig = latest_signal(fn, df)
            if sig == 0:
                log(f"{symbol}: best = {name} (+{ret:.0f}%, {ntr} trades) but signal Flat → wait")
            else:
                guards.check_order(symbol, usdt, leverage)
                tp, sl, tpp, slp = auto_tp_sl(df, sig, price, r)
                t.futures_market_order(symbol, "BUY" if sig > 0 else "SELL", usdt, leverage)
                stops = t.place_stops(symbol, sig, tp, sl)
                state[symbol] = {"side": sig, "entry": price, "tp": tp, "sl": sl, "strategy": name}
                save_state(state)
                log(f"OPEN {symbol} {'LONG' if sig > 0 else 'SHORT'} {usdt}USDT {leverage}x "
                    f"via {name} (+{ret:.0f}%, {ntr} trades) | entry {price:.4f} "
                    f"TP {tp:.4f}(+{tpp}%) SL {sl:.4f}(-{slp}%) | stops: {stops}")


def run_bot(symbol, usdt, timeframe=TIMEFRAME):
    symbol = symbol.upper()
    t = BinanceTrader()
    interval = rules().get("check_interval_seconds", 300)
    leverage = rules().get("default_leverage", 2)

    guards.check_order(symbol, usdt, leverage)  # fail fast if the request itself is unsafe
    log(f"BOT START | {symbol} | {usdt} USDT | {leverage}x | {timeframe} | "
        f"{'TESTNET (fake money)' if t.testnet else 'LIVE (REAL money)'} | check every {interval}s")
    state = load_state()

    while True:
        try:
            step(t, symbol, usdt, rules(), state, timeframe)
        except guards.RiskError as e:
            log(f"BLOCKED by safety rule: {e}")
        except Exception as e:
            log(f"error (will retry): {e}")
        time.sleep(interval)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage:  python bot.py <SYMBOL> <USDT> [TIMEFRAME]\nExample: python bot.py ETHUSDT 50 4h")
        sys.exit(1)
    tf = sys.argv[3] if len(sys.argv) > 3 else TIMEFRAME
    try:
        run_bot(sys.argv[1], float(sys.argv[2]), tf)
    except KeyboardInterrupt:
        print("\nBot stopped by user. Open positions (if any) remain — close them in Claude Desktop or the testnet site.")

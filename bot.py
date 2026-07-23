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

import numpy as np

from data import get_ohlcv
from indicators import adx, atr
from strategies import STRATEGIES
from signals import pick_best_strategy, latest_signal, auto_tp_sl, auto_leverage, higher_tf_trend

_HIGHER_TF = {"1m": "15m", "3m": "1h", "5m": "1h", "15m": "4h", "30m": "4h", "1h": "4h",
              "2h": "1d", "4h": "1d", "6h": "1d", "8h": "1d", "12h": "1d", "1d": "1w", "3d": "1w", "1w": "1M"}
from trader.client import BinanceTrader
from trader import guards

STATE_FILE = "bot_state.json"
TIMEFRAME = "1h"
HISTORY = 500
LOSS_STREAK = {}   # coin -> consecutive losing trades (for the "stop after N losses" rule)
LAST_CLOSE = {}    # coin -> (epoch_closed, timeframe) for the re-entry cooldown
RECENT_OPENS = []  # timestamps of recent opens (spreads new trades out over time)


def _can_open_now(r):
    """Limit NEW trades per time window so the bot doesn't fire them all at once."""
    window = r.get("open_batch_window_min", 30) * 60
    now = time.time()
    RECENT_OPENS[:] = [ts for ts in RECENT_OPENS if now - ts < window]   # keep only recent
    return len(RECENT_OPENS) < r.get("max_trades_per_batch", 3)

_TF_MIN = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "2h": 120,
           "4h": 240, "6h": 360, "8h": 480, "12h": 720, "1d": 1440, "3d": 4320, "1w": 10080}


def _on_cooldown(symbol, r):
    """True if the coin was closed too recently (cooldown scaled to its timeframe)."""
    info = LAST_CLOSE.get(symbol)
    if not info:
        return False
    closed_at, tf = info
    cooldown_min = max(r.get("reentry_cooldown_min", 30),
                       _TF_MIN.get(tf, 240) * r.get("reentry_cooldown_factor", 1.0))
    return (time.time() - closed_at) < cooldown_min * 60


def rules():
    with open("risk_rules.json") as f:
        return json.load(f)


def load_state():
    return json.load(open(STATE_FILE)) if os.path.exists(STATE_FILE) else {}


def save_state(s):
    json.dump(s, open(STATE_FILE, "w"), indent=2)


def save_recommendations(picks):
    """Save the latest scan so the dashboard can show live suggestions (no button)."""
    try:
        keep = ("symbol", "timeframe", "strategy", "signal", "net", "confirmations",
                "leverage", "vol_spike", "volume_flag", "win", "trades", "trend")
        rows = [{k: p.get(k) for k in keep} for p in picks[:12]]
        json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "picks": rows},
                  open("recommendations.json", "w"))
    except Exception:
        pass


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:                     # Windows cp1252 console can't print some chars
        print(line.encode("ascii", "replace").decode("ascii"), flush=True)


ACTIVITY_FILE = "activity.log"


def note(msg):
    """Plain-English diary of what the bot did, one simple sentence per line.
    Written to activity.log so a human can read exactly what happened and why."""
    try:
        with open(ACTIVITY_FILE, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}\n")
    except Exception:
        pass


def _coin(sym):
    """BTCUSDT -> BTC (nicer to read in the diary)."""
    return sym[:-4] if sym.endswith("USDT") else sym


def _record_close(pos, symbol, exit_price, reason):
    """Write a full row to trade_history.csv when a trade closes."""
    try:
        from history import record
        entry, side, lev = pos["entry"], pos["side"], pos.get("leverage", 1)
        move = (exit_price / entry - 1) * 100 * side
        pnl = round(move * lev, 2)
        LOSS_STREAK[symbol] = (LOSS_STREAK.get(symbol, 0) + 1) if pnl < 0 else 0   # win resets
        LAST_CLOSE[symbol] = (time.time(), pos.get("timeframe", "4h"))             # start re-entry cooldown
        why = {"trailing-stop": "the trailing stop locked in the move",
               "signal-flip": "the strategy changed its mind and now says the opposite",
               "closed on exchange": "the position disappeared from the exchange "
                                     "(stop-loss filled, or it was closed by hand)"}.get(reason, reason)
        outcome = "PROFIT" if pnl >= 0 else "LOSS"
        note(f"Closed {_coin(symbol)} ({'long' if side > 0 else 'short'}) at {exit_price:.6g} - "
             f"{outcome} of {pnl:+.2f}%. Reason: {why}.")
        record({
            "open_time": pos.get("open_time", ""),
            "close_time": time.strftime("%Y-%m-%d %H:%M"),
            "coin": symbol, "side": "LONG" if side > 0 else "SHORT",
            "type": "news" if pos.get("news") else "strategy",
            "strategy": pos.get("strategy", "news"),
            "timeframe": pos.get("timeframe", ""),
            "leverage": lev, "confirmations": pos.get("confirmations", ""),
            "expected_return_%": pos.get("expected_return", ""),
            "entry": round(entry, 6), "exit": round(exit_price, 6),
            "price_move_%": round(move, 2), "pnl_%": pnl,
            "exit_reason": reason,
        })
    except Exception as e:
        log(f"history record failed ({symbol}): {e}")


def _trail_level(pos, price, r):
    """Update the peak and work out where the trailing stop currently sits.
    Shared by the fast 1s watcher AND the slow loop so they can never disagree.
    Returns (stop_price, armed, peak)."""
    side, entry = pos["side"], pos["entry"]
    peak = pos.get("peak", entry)
    peak = max(peak, price) if side > 0 else min(peak, price)   # best price reached so far
    pos["peak"] = peak
    peak_profit = (peak / entry - 1) * 100 * side
    stop = pos["sl"]                                            # below activation: hard SL only
    armed = peak_profit >= r.get("trail_activation_pct", 2.0)
    if armed:                                                   # trailing kicks in after +act% profit
        trail = (r.get("trail_pct_tight", 1.2) if peak_profit >= r.get("trail_tighten_at_pct", 5.0)
                 else r.get("trail_pct_normal", 2.0))           # tighten once deep in profit
        stop = (max(pos["sl"], peak * (1 - trail / 100)) if side > 0
                else min(pos["sl"], peak * (1 + trail / 100)))
    return stop, armed, peak


def watch_positions(t, r, state):
    """FAST loop (runs every second): live prices + trailing maths only.
    No downloads, no backtests. One API call covers every open trade.
    This is what closes a winner the moment it turns, instead of ~2.5 min later."""
    if not state:
        return
    try:
        prices = t.futures_prices_all()          # ONE request for all symbols
    except Exception:
        return                                   # network blip: the slow loop still covers us
    for sym in list(state.keys()):
        pos, price = state.get(sym), prices.get(sym)
        if not pos or not price:
            continue
        try:
            old_peak = pos.get("peak", pos["entry"])
            stop, armed, peak = _trail_level(pos, price, r)
            side = pos["side"]
            # only the TRAILING exit here - the 20% hard stop is a real order on the exchange
            if armed and (price <= stop if side > 0 else price >= stop):
                _record_close(pos, sym, price, "trailing-stop")
                t.close_futures(sym)
                t.cancel_open_orders(sym)
                state.pop(sym, None)
                save_state(state)
                log(f"CLOSE {sym} @ {price:.6g}  (trailing-stop, 1s watch)")
            elif peak != old_peak:
                save_state(state)                # remember the new high water mark
        except Exception as e:
            log(f"fast watch {sym}: {e}")


def step(t, symbol, usdt, r, state, timeframe=TIMEFRAME):
    """One decision cycle: manage the open trade, or look for a new one."""
    min_trades = r.get("min_trades_for_strategy", 20)

    df = get_ohlcv(symbol, timeframe, HISTORY, closed_only=True)  # fresh data, completed candles only
    price = t.futures_price(symbol)
    pos = state.get(symbol)

    # If the exchange already closed us (TP/SL hit while we slept), clear state.
    live = {p["symbol"] for p in t.futures_positions()}
    if pos and symbol not in live:
        log(f"{symbol}: position already closed on exchange (TP/SL hit). Resetting.")
        _record_close(pos, symbol, price, "closed on exchange")
        t.cancel_open_orders(symbol)
        state.pop(symbol, None)
        save_state(state)
        pos = None

    if pos:  # ---- manage the open trade (TRAILING stop) ----
        side = pos["side"]
        if not pos.get("stop_placed", True):          # earlier stop-order failed -> keep retrying
            if "placed" in str(t.place_stops(symbol, side, None, pos["sl"])):
                pos["stop_placed"] = True
                save_state(state)
                log(f"{symbol}: re-placed the missing stop-loss on the exchange")
        strat = pos.get("strategy")
        if strat and strat in STRATEGIES:
            cur = latest_signal(STRATEGIES[strat][0], df)
            flipped = cur != side and cur != 0
        else:
            flipped = False               # news trade: no strategy -> exit only on trailing stop
        old_peak = pos.get("peak", pos["entry"])
        stop, armed, peak = _trail_level(pos, price, r)         # same maths as the fast watcher
        hit = price <= stop if side > 0 else price >= stop

        if peak != old_peak:
            save_state(state)
        reason = "trailing-stop" if hit else ("signal-flip" if flipped else None)
        if reason:
            _record_close(pos, symbol, price, reason)
            t.close_futures(symbol)
            t.cancel_open_orders(symbol)
            state.pop(symbol, None)
            save_state(state)
            log(f"CLOSE {symbol} @ {price:.4f}  ({reason})")
        else:
            tag = "LONG" if side > 0 else "SHORT"
            pl = (price / pos["entry"] - 1) * 100 * side
            log(f"HOLD {symbol} {tag} @ {price:.4f} | {'trailing' if armed else 'SL-only'} stop {stop:.4f} "
                f"| peak {peak:.4f} | P/L {pl:+.1f}% | {pos.get('strategy', 'news')}")

    else:  # ---- flat: look for a new trade ----
        if LOSS_STREAK.get(symbol, 0) >= r.get("max_losses_per_coin", 2):
            log(f"{symbol}: blocked - {LOSS_STREAK[symbol]} losses in a row, not trading it again")
            note(f"Skipped {_coin(symbol)} - it already lost {LOSS_STREAK[symbol]} times in a row.")
            return
        if _on_cooldown(symbol, r):
            log(f"{symbol}: re-entry cooldown active (recently closed) -> skip")
            return
        # CHOP FILTER: trend strength must be high enough, else strategies whipsaw (signal flips)
        min_adx = r.get("min_adx", 0)
        if min_adx:
            try:
                cur_adx = float(adx(df).iloc[-1])
            except Exception:
                cur_adx = None                       # can't measure -> don't block the trade
            if cur_adx is not None and cur_adx < min_adx:
                log(f"{symbol}: choppy market (ADX {cur_adx:.0f} < {min_adx}) -> skip")
                note(f"Skipped {_coin(symbol)} - the market is choppy, not trending "
                     f"(trend strength {cur_adx:.0f}, needs {min_adx}).")
                return
        # VOLATILITY GATE: skip hyper-volatile coins — that's where the -20% blowups cluster
        max_atr = r.get("max_atr_pct", 0)
        if max_atr:
            try:
                cur_atr = float(atr(df, 14).iloc[-1]) / price * 100
            except Exception:
                cur_atr = None                       # can't measure -> don't block the trade
            if cur_atr is not None and cur_atr > max_atr:
                log(f"{symbol}: too volatile (ATR {cur_atr:.1f}% > {max_atr}%) -> skip")
                note(f"Skipped {_coin(symbol)} - too volatile/risky "
                     f"(price swings ~{cur_atr:.1f}% per candle, limit {max_atr}%).")
                return
        best = pick_best_strategy(df, min_trades, r.get("max_backtest_return_pct", 300))
        if not best:
            log(f"{symbol}: no reliable+profitable strategy right now -> staying flat")
        else:
            name, fn, ret, ntr = best["name"], best["fn"], best["ret"], best["trades"]
            conf, need = best["confirmations"], r.get("min_confirmations", 3)
            parr = np.asarray(fn(df), float)
            sig = int(parr[-1])
            if sig == 0:
                log(f"{symbol}: best = {name} (+{ret:.0f}%, {ntr} trades) but signal Flat -> wait")
            elif conf < need:                          # require multi-strategy agreement
                log(f"{symbol}: {name} says {'LONG' if sig > 0 else 'SHORT'} but only {conf} "
                    f"strategies agree (need {need}) -> skip")
                note(f"Skipped {_coin(symbol)} - {name} wanted to go "
                     f"{'long' if sig > 0 else 'short'}, but only {conf} strategies agreed "
                     f"(needs at least {need}).")
            else:
                htf = _HIGHER_TF.get(timeframe, "1d")     # trend filter: trade only WITH the bigger trend
                try:
                    trend = higher_tf_trend(get_ohlcv(symbol, htf, 300, closed_only=True))
                except Exception:
                    trend = sig                            # can't fetch -> don't block
                if sig != trend:
                    log(f"{symbol}: {name} {'LONG' if sig > 0 else 'SHORT'} but {htf} trend is "
                        f"{'UP' if trend > 0 else 'DOWN'} -> skip (counter-trend)")
                    note(f"Skipped {_coin(symbol)} - {name} wanted to go "
                         f"{'long' if sig > 0 else 'short'}, but the bigger {htf} trend is "
                         f"{'up' if trend > 0 else 'down'}, so it would be fighting the trend.")
                    return
                leverage = auto_leverage(df, parr, r)  # auto, capped by max_leverage
                guards.check_order(symbol, usdt, leverage)
                _, sl, _, slp = auto_tp_sl(df, sig, price, r)
                t.futures_market_order(symbol, "BUY" if sig > 0 else "SELL", usdt, leverage)
                stops = t.place_stops(symbol, sig, None, sl)   # hard SL only; trailing runs in the loop
                state[symbol] = {"side": sig, "entry": price, "sl": sl, "peak": price,
                                 "trail_pct": slp, "strategy": name, "timeframe": timeframe,
                                 "leverage": leverage, "open_time": time.strftime("%Y-%m-%d %H:%M"),
                                 "expected_return": round(ret, 1), "confirmations": conf,
                                 "stop_placed": "placed" in str(stops)}
                save_state(state)
                log(f"OPEN {symbol} {'LONG' if sig > 0 else 'SHORT'} {usdt}USDT {leverage}x(auto) "
                    f"via {name} (+{ret:.0f}%, {ntr} trades, {conf} agree) | entry {price:.4f} "
                    f"SL {sl:.4f}(-{slp}%) | trailing {slp}% | stops: {stops}")
                note(f"Opened a {'LONG (betting up)' if sig > 0 else 'SHORT (betting down)'} trade on "
                     f"{_coin(symbol)} at {price:.6g} with {usdt} USDT. Chose the {name} strategy "
                     f"because it scored best in the backtest (+{ret:.0f}%), and {conf} strategies "
                     f"agreed on this direction. Safety stop-loss placed at {sl:.6g} ({slp}% away).")


def _open_news_trade(t, symbol, direction, usdt, r, state, headline):
    """Open a trade purely on a news signal (no strategy). Uses its own extra slot."""
    try:
        leverage = min(r.get("news_leverage", 2), r.get("max_leverage", 5))
        guards.check_order(symbol, usdt, leverage)
        price = t.futures_price(symbol)
        sl_pct = r.get("news_stop_loss_pct", 3.0)
        sl = price * (1 - sl_pct / 100) if direction > 0 else price * (1 + sl_pct / 100)
        t.futures_market_order(symbol, "BUY" if direction > 0 else "SELL", usdt, leverage)
        stops = t.place_stops(symbol, direction, None, sl)
        state[symbol] = {"side": direction, "entry": price, "sl": sl, "peak": price,
                         "trail_pct": sl_pct, "news": True, "headline": headline,
                         "leverage": leverage, "timeframe": "4h",
                         "open_time": time.strftime("%Y-%m-%d %H:%M"),
                         "stop_placed": "placed" in str(stops)}
        save_state(state)
        log(f"NEWS TRADE {symbol} {'LONG' if direction > 0 else 'SHORT'} {usdt}USDT {leverage}x | {headline}")
        note(f"Opened a NEWS trade: {'LONG' if direction > 0 else 'SHORT'} on {_coin(symbol)} at "
             f"{price:.6g}, triggered by the headline: \"{headline}\". Stop-loss at {sl:.6g}.")
        return True
    except guards.RiskError as e:
        log(f"news trade blocked ({symbol}): {e}")
    except Exception as e:
        log(f"news trade error ({symbol}): {e}")
    return False


def _do_news_trades(t, r, state, usdt, seen):
    """Check news; open news trades in their OWN extra slot(s), even if regular slots are full."""
    free = r.get("news_slots", 1) - sum(1 for v in state.values() if v.get("news"))
    if free <= 0:
        return
    try:
        from news import get_news_signals
        signals = get_news_signals(max_age_min=r.get("news_max_age_min", 30),
                                   min_sentiment=r.get("news_min_sentiment", 1))
    except Exception as e:
        log(f"news check failed: {e}")
        return
    if len(seen) > 1000:
        seen.clear()
    for ns in signals:
        if free <= 0:
            break
        if ns["id"] in seen:
            continue
        seen.add(ns["id"])
        if ns["symbol"] in state:            # already trading this coin
            continue
        if LOSS_STREAK.get(ns["symbol"], 0) >= r.get("max_losses_per_coin", 2):
            continue                         # blocked after repeated losses
        if _on_cooldown(ns["symbol"], r):
            continue                         # re-entry cooldown active
        if _open_news_trade(t, ns["symbol"], ns["direction"], usdt, r, state, ns["headline"]):
            free -= 1


def run_auto(capital, max_coins=None):
    """Fully automatic multi-coin mode: auto-pick best coins + timeframe, trade up to N at once,
    plus a separate extra slot for news-driven trades."""
    from autobot import scan_and_rank, UNIVERSE
    t = BinanceTrader()
    r = rules()
    interval = r.get("check_interval_seconds", 300)
    maxc = max_coins or r.get("max_concurrent_positions", 10)
    pct = r.get("trade_pct_of_capital", 0.10)
    try:
        wallet0 = t.futures_balance().get("USDT") or capital
    except Exception:
        wallet0 = capital
    log(f"AUTO BOT START | sizing {pct*100:.0f}% of futures wallet (~{wallet0:.0f} USDT now) "
        f"| ISOLATED margin | up to {maxc} coins (+{r.get('news_slots', 1)} news slot) | "
        f"{'TESTNET (fake money)' if t.testnet else 'LIVE (REAL money)'} | check every {interval}s")
    note(f"--- Bot started. Sizing each trade at {pct*100:.0f}% of the live futures wallet "
         f"(~{wallet0:.0f} USDT now), ISOLATED margin, up to {maxc} coins "
         f"on {'TESTNET (fake money)' if t.testnet else 'LIVE money'}. "
         f"Only trading when trend strength (ADX) is at least {r.get('min_adx', 0)} "
         f"and volatility (ATR) is at most {r.get('max_atr_pct', 0)}%. "
         f"Watching open trades every {r.get('watch_interval_seconds', 1)}s, "
         f"looking for new trades every {interval}s. ---")
    state = load_state()
    seen_news = set()

    while True:
        try:
            r = rules()
            coins = r.get("allowed_symbols") or None       # empty list -> dynamic all-coins scan
            # size each trade off the LIVE futures wallet balance (10% of it), so it tracks the
            # real account automatically: $1000 -> $100, $900 -> $90. Falls back to the launch
            # capital only if the balance can't be read.
            try:
                wallet = t.futures_balance().get("USDT") or capital
            except Exception:
                wallet = capital
            trade_usdt = round(min(wallet * r.get("trade_pct_of_capital", 0.10),
                                   r.get("max_usdt_per_trade", 500)), 2)
            # 1) manage every open position (regular + news) — isolate each coin
            for sym in list(state.keys()):
                try:
                    step(t, sym, trade_usdt, r, state, state[sym].get("timeframe", "4h"))
                except Exception as e:
                    log(f"manage {sym} skipped this cycle: {e}")
            # 2) fill REGULAR slots with best-ranked coins (news trades don't use these)
            regular = sum(1 for v in state.values() if not v.get("news"))
            slots = maxc - regular
            if slots > 0:
                log(f"Scanning for the best setups… ({slots} regular slot(s) free)")
                picks = scan_and_rank(coins, min_trades=r.get("min_trades_for_strategy", 20),
                                      coin_limit=r.get("scan_coin_limit", 120),
                                      max_return=r.get("max_backtest_return_pct", 300),
                                      spike_low=r.get("volume_spike_low", 1.5),
                                      spike_high=r.get("volume_spike_high", 2.0),
                                      spike_boost=r.get("volume_spike_boost", 1.5),
                                      spike_exclude=r.get("volume_spike_exclude"),
                                      min_adx=r.get("min_adx", 0),
                                      max_atr_pct=r.get("max_atr_pct", 0))
                save_recommendations(picks)          # publish live suggestions for the dashboard
                for pick in picks:
                    if slots <= 0:
                        break
                    if not _can_open_now(r):              # spread entries out over time
                        log(f"batch limit: {r.get('max_trades_per_batch', 3)} trades opened in the last "
                            f"{r.get('open_batch_window_min', 30)} min -> waiting for better entries")
                        break
                    if pick["symbol"] in state or pick["signal"] == 0:
                        continue
                    try:
                        step(t, pick["symbol"], trade_usdt, r, state, pick["timeframe"])
                    except Exception as e:
                        log(f"open {pick['symbol']} skipped: {e}")
                        continue
                    if pick["symbol"] in state:
                        slots -= 1
                        RECENT_OPENS.append(time.time())
            # 3) NEWS trades — separate extra slot, even when the 10 regular slots are full
            if r.get("news_enabled", True):
                _do_news_trades(t, r, state, trade_usdt, seen_news)
        except guards.RiskError as e:
            log(f"BLOCKED by safety rule: {e}")
        except Exception as e:
            log(f"auto error (will retry): {e}")
        # ---- FAST WATCH: until the next scan is due, check live prices every second ----
        fast = max(0.5, float(r.get("watch_interval_seconds", 1)))
        deadline = time.time() + interval
        while time.time() < deadline:
            t0 = time.time()
            try:
                watch_positions(t, r, state)
            except Exception as e:
                log(f"fast watch error: {e}")
            time.sleep(max(0.2, fast - (time.time() - t0)))   # keep the true cycle at ~fast seconds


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
        print("Usage:\n"
              "  python bot.py <SYMBOL> <USDT> [TIMEFRAME]   # one coin, e.g. python bot.py ETHUSDT 50 4h\n"
              "  python bot.py auto <CAPITAL> [MAX_COINS]     # fully automatic, e.g. python bot.py auto 1000 5")
        sys.exit(1)
    try:
        if sys.argv[1].lower() == "auto":
            run_auto(float(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else None)
        else:
            run_bot(sys.argv[1], float(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else TIMEFRAME)
    except KeyboardInterrupt:
        print("\nBot stopped by user. Open positions (if any) remain — close them in the UI or the testnet site.")

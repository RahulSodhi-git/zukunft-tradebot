"""Binance wrapper for spot + futures (testnet or live). One safe place that talks to Binance."""
import math
import time
from decimal import Decimal

import requests
from binance.client import Client

from . import settings


class BinanceTrader:
    def __init__(self, testnet=None):
        # testnet=None -> follow the ACTIVE account (dashboard toggle / .env default). Pass True/False to
        # force a specific account (the bot does this on a live switch). Keys are picked to match.
        self.testnet = settings.active_testnet() if testnet is None else bool(testnet)
        self.dry_run = settings.DRY_RUN
        sk, ss, fk, fs = settings.keys_for(self.testnet)
        if not sk and not fk:
            raise RuntimeError("No API keys found for the "
                               + ("DEMO/testnet" if self.testnet else "LIVE")
                               + " account. Fill in the matching keys in your .env file.")
        # Separate clients so spot & futures keys can differ (split testnets).
        self.spot = Client(sk, ss, testnet=self.testnet)
        self.fut = Client(fk, fs, testnet=self.testnet)
        self._sync_time()          # align to Binance clock -> avoids APIError(-1021) on drift

    def _sync_time(self):
        """Align each client's timestamp to Binance server time, so signed requests don't fail with
        APIError(-1021) 'Timestamp for this request is outside of the recvWindow' when the PC clock
        drifts. Uses the UNSIGNED server-time endpoints, so it works even while the clock is wrong."""
        for client, getter in ((self.spot, "get_server_time"), (self.fut, "futures_time")):
            try:
                server_ms = getattr(client, getter)()["serverTime"]
                client.timestamp_offset = server_ms - int(time.time() * 1000)
            except Exception:
                pass

    # ---------- READ ----------
    def get_price(self, symbol):
        return float(self.spot.get_symbol_ticker(symbol=symbol.upper())["price"])

    def spot_balances(self):
        acct = self.spot.get_account()
        return {b["asset"]: float(b["free"]) for b in acct["balances"] if float(b["free"]) > 0}

    def futures_balance(self):
        return {b["asset"]: float(b["balance"])
                for b in self.fut.futures_account_balance() if float(b["balance"]) > 0}

    def futures_positions(self):
        return [{"symbol": p["symbol"], "amount": float(p["positionAmt"]),
                 "entry": float(p["entryPrice"]), "pnl": float(p["unRealizedProfit"])}
                for p in self.fut.futures_position_information() if float(p["positionAmt"]) != 0]

    def tradable_symbols(self):
        """Symbols that exist and are TRADING on the exchange THIS client is connected to (testnet now,
        live later). Cached 1h. Used to skip candidates the current exchange can't trade — fixes the
        -1121 'Invalid symbol' errors on testnet, and auto-expands to the full catalogue on live (no
        code change: it just re-asks whichever exchange the client is pointed at)."""
        now = time.time()
        cache = getattr(self, "_tradable_cache", None)
        if cache and now - getattr(self, "_tradable_ts", 0) < 3600:
            return cache
        try:
            syms = {s["symbol"] for s in self.fut.futures_exchange_info()["symbols"]
                    if s.get("status") == "TRADING"}
        except Exception:
            return cache or set()                       # on error keep last-known; never block everything
        if syms:
            self._tradable_cache, self._tradable_ts = syms, now
        return syms or cache or set()

    # ---------- TRADE ----------
    def spot_market_order(self, symbol, side, usdt_amount):
        if self.dry_run:
            return {"dry_run": True, "would": f"SPOT {side} {usdt_amount} USDT of {symbol}"}
        return self.spot.create_order(symbol=symbol.upper(), side=side.upper(),
                                      type="MARKET", quoteOrderQty=usdt_amount)

    def _mkt_lot(self, symbol):
        """(stepSize, minQty, maxQty) as strings for MARKET orders on this symbol. MARKET orders must
        obey MARKET_LOT_SIZE (coarser than LOT_SIZE). Using quantityPrecision instead was the bug: it let
        through fractional / oversized quantities that Binance rejects (-4023 step, -4005 max)."""
        for s in self.fut.futures_exchange_info()["symbols"]:
            if s["symbol"] == symbol.upper():
                f = {ff["filterType"]: ff for ff in s["filters"]}
                lot = f.get("MARKET_LOT_SIZE") or f.get("LOT_SIZE") or {}
                return (lot.get("stepSize", "0.001"), lot.get("minQty", "0"), lot.get("maxQty", "9e18"))
        return ("0.001", "0", "9e18")

    def _fut_qty(self, symbol, usdt_amount, leverage):
        """Coins for a (margin x leverage) notional, made VALID for the exchange: capped at the symbol's
        max quantity and floored to its step size, so the order can't be rejected for size."""
        price = float(self.fut.futures_symbol_ticker(symbol=symbol.upper())["price"])
        step_s, min_s, max_s = self._mkt_lot(symbol)
        step, mn, mx = float(step_s), float(min_s), float(max_s)
        raw = min((usdt_amount * leverage) / price, mx)                 # never exceed the symbol max (-4005)
        qty = math.floor(raw / step + 1e-9) * step if step > 0 else raw  # align DOWN to the step size (-4023)
        decimals = max(0, -Decimal(step_s).normalize().as_tuple().exponent)
        qty = round(qty, decimals)
        return qty if qty >= mn else 0.0                               # below the symbol minimum -> skip

    def _set_isolated(self, symbol):
        """Force ISOLATED margin before opening, so a bad trade can only lose its OWN margin —
        never the whole wallet, as cross margin could. Harmless if already isolated (Binance -4046)."""
        try:
            self.fut.futures_change_margin_type(symbol=symbol.upper(), marginType="ISOLATED")
        except Exception:
            pass

    def futures_market_order(self, symbol, side, usdt_amount, leverage=1, split=True):
        """Open a MARKET position for a (usdt_amount margin x leverage) notional.

        Binance caps a SINGLE market order at the symbol's MARKET_LOT_SIZE maxQty. If the intended
        quantity exceeds that, the old code silently shrank the order (so a cheap coin got far less
        than the 10%-of-capital rule intended, while the bot still recorded the full size). With
        split=True we place the intended quantity in MULTIPLE market orders (each <= maxQty) so the
        FULL size is deployed. Returns a summary dict with the ACTUAL filled qty / notional / margin,
        so the caller records the REAL margin used (not the intended amount). split=False restores the
        old single-capped-order behaviour."""
        sym = symbol.upper()
        if self.dry_run:
            return {"dry_run": True,
                    "would": f"FUTURES {side} {usdt_amount} USDT of {sym} at {leverage}x"}
        self._set_isolated(sym)                          # isolated margin: one trade can't drain the wallet
        self.fut.futures_change_leverage(symbol=sym, leverage=leverage)
        price = float(self.fut.futures_symbol_ticker(symbol=sym)["price"])
        step_s, min_s, max_s = self._mkt_lot(sym)
        step, mn, mx = float(step_s), float(min_s), float(max_s)
        decimals = max(0, -Decimal(step_s).normalize().as_tuple().exponent)

        def _floor(q):
            return round(math.floor(q / step + 1e-9) * step, decimals) if step > 0 else round(q, decimals)

        total_qty = _floor((usdt_amount * leverage) / price)
        if total_qty < mn:
            raise ValueError(f"{sym}: computed quantity below the exchange minimum — skipped")
        per_order = _floor(mx)
        # build the chunk list (one order if it already fits, or split into <=maxQty pieces)
        if not split:
            chunks, remaining = [min(total_qty, per_order)], 0.0   # OLD behaviour: single order, capped at maxQty
        elif total_qty <= per_order:
            chunks, remaining = [total_qty], 0.0
        else:
            chunks, remaining = [], total_qty
            while remaining >= mn and len(chunks) < 50:   # 50-chunk backstop (never silently drop size)
                q = _floor(min(remaining, per_order))
                if q < mn:
                    break
                chunks.append(q)
                remaining = round(remaining - q, decimals)

        base_amt, _ = self._position_amt_entry(sym)       # baseline (one-per-coin guard -> normally 0)
        placed, last = 0, None
        for i, q in enumerate(chunks, 1):
            try:
                last = self.fut.futures_create_order(symbol=sym, side=side.upper(), type="MARKET", quantity=q)
                placed += 1
            except Exception as e:
                # NEVER trust the order response/exception for the fill: a -1007 'execution status
                # unknown' (or an async ack) can fill server-side anyway. The POSITION read below decides.
                print(f"{sym}: order chunk {i}/{len(chunks)} raised ({e}) — verifying via position", flush=True)
        if remaining >= mn:                               # hit the 50-chunk backstop: report, never hide it
            print(f"{sym}: WARNING order capped at 50 chunks — {remaining:g} qty not placed", flush=True)
        # SOURCE OF TRUTH = the resulting POSITION. Binance/testnet market orders report executedQty
        # async (the create response often shows '0'), so we READ the position — this is the fix for the
        # old 'no quantity filled' false-negative that opened untracked (orphaned) positions.
        amt, entry = base_amt, price
        for _ in range(12):                               # poll up to ~6s for the fill to settle
            time.sleep(0.5)
            a, e = self._position_amt_entry(sym)
            if abs(a - base_amt) > 0:
                amt, entry = a, (e or price)
                break
        filled_qty = abs(amt - base_amt)
        if filled_qty <= 0:                               # genuinely nothing filled -> real rejection
            raise ValueError(f"{sym}: no fill detected on the exchange after placing — treated as rejected")
        notional = filled_qty * entry
        return {"filled_qty": filled_qty, "notional": notional, "avg_price": entry,
                "margin": (notional / leverage if leverage else notional),
                "chunks": placed, "intended_qty": total_qty, "order": last}

    def close_futures(self, symbol):
        amt, _ = self._position_amt_entry(symbol)
        if amt == 0:
            return {"info": f"No open futures position for {symbol}."}
        if self.dry_run:
            return {"dry_run": True, "would": f"CLOSE {symbol} ({amt})"}
        side = "SELL" if amt > 0 else "BUY"
        return {"closed_qty": self._reduce_only(symbol, side, abs(amt))}   # chunked <=maxQty

    def partial_close(self, symbol, fraction):
        """Market-close a FRACTION (0<f<=1) of the open futures position (reduceOnly), split into
        <=maxQty chunks. Used by gainer/special to bank 50% while letting the rest run."""
        fraction = max(0.0, min(float(fraction), 1.0))
        amt, _ = self._position_amt_entry(symbol)
        if amt == 0:
            return {"info": f"No open futures position for {symbol}."}
        if self.dry_run:
            return {"dry_run": True, "would": f"CLOSE {fraction*100:.0f}% of {symbol} ({amt})"}
        side = "SELL" if amt > 0 else "BUY"
        qty = round(abs(amt) * fraction, self._qty_precision(symbol))
        if qty <= 0:
            return {"info": f"{symbol}: fraction too small to close a valid quantity."}
        return {"partial_closed_qty": self._reduce_only(symbol, side, qty)}   # chunked <=maxQty

    def _qty_precision(self, symbol):
        for s in self.fut.futures_exchange_info()["symbols"]:
            if s["symbol"] == symbol.upper():
                return s["quantityPrecision"]
        return 3

    def _percent_price_bounds(self, symbol):
        """(multiplierUp, multiplierDown) from the PERCENT_PRICE filter — the most aggressive
        LIMIT price the exchange will accept (used to force-close thin coins that reject markets)."""
        for s in self.fut.futures_exchange_info()["symbols"]:
            if s["symbol"] == symbol.upper():
                for f in s.get("filters", []):
                    if f.get("filterType") == "PERCENT_PRICE":
                        return float(f.get("multiplierUp", 1.05)), float(f.get("multiplierDown", 0.95))
        return 1.05, 0.95

    def is_flat(self, symbol):
        """True if there is NO open position for this symbol on the exchange (source of truth)."""
        try:
            return not any(float(p["positionAmt"]) != 0
                           for p in self.fut.futures_position_information(symbol=symbol.upper()))
        except Exception:
            return False

    def _position_amt_entry(self, symbol):
        """(positionAmt, entryPrice) straight from the exchange — the SOURCE OF TRUTH for fills.
        Returns (0.0, 0.0) if flat or unreachable. Market fills report async and a -1007 timeout can
        fill server-side, so this — not the create-order response — is what decides whether we filled."""
        try:
            for p in self.fut.futures_position_information(symbol=symbol.upper()):
                amt = float(p.get("positionAmt") or 0)
                if amt != 0:
                    return amt, float(p.get("entryPrice") or 0)
        except Exception:
            pass
        return 0.0, 0.0

    def _reduce_only(self, symbol, side, qty, price=None):
        """Submit reduceOnly close order(s) for `qty`, SPLIT into <=maxQty chunks (Binance caps a
        single order at MARKET_LOT_SIZE maxQty — the same cap that limits opens). MARKET when price is
        None, else LIMIT GTC. Raises on the first rejection (caller decides the fallback); returns the
        quantity it managed to submit."""
        sym = symbol.upper()
        step_s, min_s, max_s = self._mkt_lot(sym)
        step, mn, mx = float(step_s), float(min_s), float(max_s)
        dec = max(0, -Decimal(step_s).normalize().as_tuple().exponent)

        def _floor(q):
            return round(math.floor(q / step + 1e-9) * step, dec) if step > 0 else round(q, dec)

        per, remaining, submitted, guard = _floor(mx), _floor(qty), 0.0, 0
        while remaining >= mn and guard < 80:
            guard += 1
            q = _floor(min(remaining, per))
            if q < mn:
                break
            if price is None:
                self.fut.futures_create_order(symbol=sym, side=side, type="MARKET",
                                              quantity=q, reduceOnly=True)
            else:
                self.fut.futures_create_order(symbol=sym, side=side, type="LIMIT", timeInForce="GTC",
                                              quantity=q, price=price, reduceOnly=True)
            remaining = round(remaining - q, dec); submitted += q
        return submitted

    def force_close(self, symbol):
        """Close the WHOLE position and return True only if it's actually flat afterwards.
        Market reduceOnly first; if the exchange rejects it (thin-coin PERCENT_PRICE / -4131),
        retry with a reduce-only LIMIT at the aggressive edge of the allowed price band."""
        sym = symbol.upper()
        amt, _ = self._position_amt_entry(sym)
        if amt == 0:
            return True                                    # already flat
        if self.dry_run:
            return True
        side = "SELL" if amt > 0 else "BUY"
        try:
            self._reduce_only(sym, side, abs(amt))         # MARKET reduceOnly, chunked <=maxQty
        except Exception:                                  # thin coin rejected the market order(s)
            try:                                           # aggressive reduceOnly LIMIT for whatever remains
                a2, _ = self._position_amt_entry(sym)
                if a2 != 0:
                    s2 = "SELL" if a2 > 0 else "BUY"
                    mark = float(self.fut.futures_mark_price(symbol=sym)["markPrice"])
                    up, dn = self._percent_price_bounds(sym)
                    px = round(mark * (up if s2 == "BUY" else dn), self._price_precision(sym))
                    self._reduce_only(sym, s2, abs(a2), price=px)
            except Exception:
                pass
        time.sleep(1)
        return self.is_flat(sym)

    def _plain_market_close(self, symbol, side, qty):
        """PLAIN (NON-reduceOnly) market order(s) of exactly `qty`, chunked <=maxQty. RECOVERY ONLY:
        used to flatten a position when reduceOnly closes are being REJECTED (Binance TESTNET can
        reject a valid reduceOnly close outright — that is what left the desynced CAKE short stuck).
        `qty` must be read from the live position right before calling, so an exact-size opposite
        market flattens it without over/under-shooting."""
        sym = symbol.upper()
        step_s, min_s, max_s = self._mkt_lot(sym)
        step, mn, mx = float(step_s), float(min_s), float(max_s)
        dec = max(0, -Decimal(step_s).normalize().as_tuple().exponent)

        def _floor(q):
            return round(math.floor(q / step + 1e-9) * step, dec) if step > 0 else round(q, dec)

        per, remaining, submitted, guard = _floor(mx), _floor(qty), 0.0, 0
        while remaining >= mn and guard < 80:
            guard += 1
            q = _floor(min(remaining, per))
            if q < mn:
                break
            self.fut.futures_create_order(symbol=sym, side=side, type="MARKET", quantity=q)
            remaining = round(remaining - q, dec); submitted += q
        return submitted

    def reconcile_flatten(self, symbol):
        """Flatten whatever position is REALLY on the exchange for `symbol`; return (is_flat, note).
        Three escalating tiers: reduceOnly MARKET -> reduceOnly aggressive LIMIT -> PLAIN MARKET of the
        exact opposite size. The plain-market tier exists because testnet does not reliably honour
        reduceOnly (it can reject a valid reduceOnly close, which is exactly why the desynced position
        got stuck with zero orders ever reaching the book). Every exception is captured into the
        returned note — never silently swallowed like force_close — so the guard can log WHY."""
        sym = symbol.upper()
        notes = []
        amt, _ = self._position_amt_entry(sym)
        if amt == 0:
            return True, "already flat"
        if self.dry_run:
            return True, "dry_run"
        side = "SELL" if amt > 0 else "BUY"
        try:                                               # tier 1: reduceOnly MARKET
            self._reduce_only(sym, side, abs(amt))
        except Exception as e:
            notes.append(f"reduceOnly-market: {e}")
        time.sleep(1)
        if self.is_flat(sym):
            return True, "; ".join(notes) or "reduceOnly market"
        try:                                               # tier 2: reduceOnly aggressive LIMIT
            a2, _ = self._position_amt_entry(sym)
            if a2 != 0:
                s2 = "SELL" if a2 > 0 else "BUY"
                mark = float(self.fut.futures_mark_price(symbol=sym)["markPrice"])
                up, dn = self._percent_price_bounds(sym)
                px = round(mark * (up if s2 == "BUY" else dn), self._price_precision(sym))
                self._reduce_only(sym, s2, abs(a2), price=px)
        except Exception as e:
            notes.append(f"reduceOnly-limit: {e}")
        time.sleep(1)
        if self.is_flat(sym):
            return True, "; ".join(notes) or "reduceOnly limit"
        try:                                               # tier 3: PLAIN MARKET, exact size (testnet-safe)
            a3, _ = self._position_amt_entry(sym)
            if a3 != 0:
                s3 = "SELL" if a3 > 0 else "BUY"
                self._plain_market_close(sym, s3, abs(a3))
        except Exception as e:
            notes.append(f"plain-market: {e}")
        time.sleep(1)
        ok = self.is_flat(sym)
        return ok, ("; ".join(notes) or ("plain market" if ok else "still not flat"))

    # ---------- exchange-sourced history / P&L (the bot never computes these itself) ----------
    def income_history(self, days=30):
        """ALL futures income events straight from the EXCHANGE (realized pnl + commission +
        funding) — the real account changes. Returns [{type, symbol, amount, time}] oldest first."""
        cur = int((time.time() - days * 86400) * 1000)
        out = []
        try:
            for _ in range(15):                        # paginate (endpoint caps at 1000/call)
                batch = self.fut.futures_income_history(startTime=cur, limit=1000)
                if not batch:
                    break
                for x in batch:
                    out.append({"type": x.get("incomeType", ""), "symbol": x.get("symbol", ""),
                                "amount": float(x.get("income", 0) or 0), "time": int(x.get("time", 0)),
                                "tranId": int(x.get("tranId", 0) or 0)})   # unique id -> lets us drop glitch entries
                if len(batch) < 1000:
                    break
                cur = int(batch[-1]["time"]) + 1
        except Exception:
            pass
        return out

    def realized_pnl(self, symbol, start_ms):
        """The ACTUAL realized profit/loss (USDT) for ONE symbol since start_ms, straight from the
        exchange (sum of REALIZED_PNL income events). This is the true $ result of the trade — the
        bot never computes it itself. Returns None if the exchange can't be reached."""
        try:
            tot = 0.0
            batch = self.fut.futures_income_history(symbol=symbol.upper(), incomeType="REALIZED_PNL",
                                                    startTime=int(start_ms), limit=1000)
            for x in batch:
                tot += float(x.get("income", 0) or 0)
            return round(tot, 4)
        except Exception:
            return None

    def oi_rising(self, symbol, pct=2.0, lookback_min=45):
        """True if OPEN INTEREST rose >= pct% over the last lookback_min minutes — i.e. fresh money is
        entering behind the move (validated to sharply improve entry quality). Uses Binance's public
        5-min open-interest history. Retries ONCE to ride out a transient blip; returns None only if the
        data still can't be evaluated, so callers can FAIL-CLOSED (no OI confirmation -> no trade)."""
        need = max(2, lookback_min // 5 + 1)
        for attempt in range(2):                                   # 2 tries: original + one retry
            try:
                d = requests.get("https://fapi.binance.com/futures/data/openInterestHist",
                                 params={"symbol": symbol.upper(), "period": "5m", "limit": need + 1},
                                 timeout=10).json()
                if not isinstance(d, list) or len(d) < 2:
                    raise ValueError("no OI history")
                then_oi, now_oi = float(d[0]["sumOpenInterest"]), float(d[-1]["sumOpenInterest"])
                if then_oi <= 0:
                    raise ValueError("zero baseline OI")
                return (now_oi / then_oi - 1) * 100 >= pct
            except Exception:
                if attempt == 0:
                    time.sleep(1.0)                                # brief pause, then retry once
                    continue
                return None                                        # still failing -> caller fails closed

    # ---------- helpers for the auto-bot ----------
    def oi_change_pct(self, symbol, hours=4):
        """OPEN INTEREST change (%) over the last `hours`, sampled HOURLY. This is the GAINER
        strategy's gate — validated at 4h/+2%. It is deliberately separate from oi_rising() above
        (45m), which fires on ~0% of gainer signals because the OI surge PRECEDES the price
        ranking by hours. Returns None if it can't be evaluated, so callers FAIL CLOSED."""
        n = max(1, int(hours))
        for attempt in range(2):                                   # 2 tries: original + one retry
            try:
                d = requests.get("https://fapi.binance.com/futures/data/openInterestHist",
                                 params={"symbol": symbol.upper(), "period": "1h", "limit": n + 2},
                                 timeout=10).json()
                if not isinstance(d, list) or len(d) < n + 1:
                    raise ValueError("not enough OI history")
                then_oi = float(d[-(n + 1)]["sumOpenInterest"])
                now_oi = float(d[-1]["sumOpenInterest"])
                if then_oi <= 0:
                    raise ValueError("zero baseline OI")
                return (now_oi / then_oi - 1) * 100
            except Exception:
                if attempt == 0:
                    time.sleep(1.0)
                    continue
                return None                                        # caller fails closed

    def futures_price(self, symbol):
        sym = symbol.upper()
        t = self.fut.futures_symbol_ticker(symbol=sym)
        if isinstance(t, list):                                  # some responses come as a list
            t = next((x for x in t if x.get("symbol") == sym), t[0] if t else {})
        if isinstance(t, dict) and "price" in t:
            return float(t["price"])
        m = self.fut.futures_mark_price(symbol=sym)              # fallback: mark price
        if isinstance(m, list):
            m = m[0] if m else {}
        return float(m["markPrice"])

    def futures_prices_all(self):
        """EVERY futures price in ONE request -> {symbol: price}.
        Used by the fast 1-second watcher: 10 open trades still cost a single call."""
        t = self.fut.futures_symbol_ticker()
        out = {}
        for x in (t if isinstance(t, list) else [t]):
            try:
                out[x["symbol"]] = float(x["price"])
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def _price_precision(self, symbol):
        for s in self.fut.futures_exchange_info()["symbols"]:
            if s["symbol"] == symbol.upper():
                return s["pricePrecision"]
        return 2

    def place_stops(self, symbol, position_side, tp_price, sl_price):
        """Put a REAL stop-loss (+ optional take-profit) on the exchange (fires even if the
        bot is off). Pass tp_price=None to place ONLY the stop-loss (trailing-stop mode).
        position_side: +1 long / -1 short."""
        if self.dry_run:
            return {"dry_run": True}
        close_side = "SELL" if position_side > 0 else "BUY"
        prec = self._price_precision(symbol)
        orders = [("STOP_MARKET", sl_price)]
        if tp_price is not None:
            orders.append(("TAKE_PROFIT_MARKET", tp_price))
        out = {}
        for kind, price in orders:
            try:
                self.fut.futures_create_order(symbol=symbol.upper(), side=close_side, type=kind,
                                              stopPrice=round(price, prec), closePosition=True)
                out[kind] = "placed"
            except Exception as e:
                out[kind] = f"failed: {e}"
        return out

    def cancel_open_orders(self, symbol):
        try:
            self.fut.futures_cancel_all_open_orders(symbol=symbol.upper())
        except Exception:
            pass

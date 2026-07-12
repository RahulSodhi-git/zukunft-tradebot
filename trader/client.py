"""Binance wrapper for spot + futures (testnet or live). One safe place that talks to Binance."""
from binance.client import Client

from . import settings


class BinanceTrader:
    def __init__(self):
        if not settings.SPOT_KEY and not settings.FUT_KEY:
            raise RuntimeError("No API keys found. Fill in your .env file (copy from .env.example).")
        self.testnet = settings.USE_TESTNET
        self.dry_run = settings.DRY_RUN
        # Separate clients so spot & futures testnet keys can differ.
        self.spot = Client(settings.SPOT_KEY, settings.SPOT_SECRET, testnet=self.testnet)
        self.fut = Client(settings.FUT_KEY, settings.FUT_SECRET, testnet=self.testnet)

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

    # ---------- TRADE ----------
    def spot_market_order(self, symbol, side, usdt_amount):
        if self.dry_run:
            return {"dry_run": True, "would": f"SPOT {side} {usdt_amount} USDT of {symbol}"}
        return self.spot.create_order(symbol=symbol.upper(), side=side.upper(),
                                      type="MARKET", quoteOrderQty=usdt_amount)

    def _fut_qty(self, symbol, usdt_amount, leverage):
        price = float(self.fut.futures_symbol_ticker(symbol=symbol.upper())["price"])
        prec = 3
        for s in self.fut.futures_exchange_info()["symbols"]:
            if s["symbol"] == symbol.upper():
                prec = s["quantityPrecision"]
                break
        return round((usdt_amount * leverage) / price, prec)

    def futures_market_order(self, symbol, side, usdt_amount, leverage=1):
        """side = BUY (long) or SELL (short)."""
        if self.dry_run:
            return {"dry_run": True,
                    "would": f"FUTURES {side} {usdt_amount} USDT of {symbol} at {leverage}x"}
        self.fut.futures_change_leverage(symbol=symbol.upper(), leverage=leverage)
        qty = self._fut_qty(symbol, usdt_amount, leverage)
        return self.fut.futures_create_order(symbol=symbol.upper(), side=side.upper(),
                                             type="MARKET", quantity=qty)

    def close_futures(self, symbol):
        for p in self.fut.futures_position_information(symbol=symbol.upper()):
            amt = float(p["positionAmt"])
            if amt != 0:
                if self.dry_run:
                    return {"dry_run": True, "would": f"CLOSE {symbol} ({amt})"}
                side = "SELL" if amt > 0 else "BUY"
                return self.fut.futures_create_order(symbol=symbol.upper(), side=side,
                                                     type="MARKET", quantity=abs(amt), reduceOnly=True)
        return {"info": f"No open futures position for {symbol}."}

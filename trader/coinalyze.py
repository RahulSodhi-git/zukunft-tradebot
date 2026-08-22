"""
Cross-exchange OPEN-INTEREST gate (Coinalyze), with a strict fallback chain.

WHY: backtests showed cross-exchange OI (aggregated across venues) confirms "fresh money"
behind a move far better than Binance-local OI, for BOTH the gainer and special entries
(validated at a 4-hour lookback; 1h/45m lookbacks do NOT work). This module is the single
source of the OI reading used by those gates.

FALLBACK ORDER (STRICT — do not reorder):
    1) Coinalyze cross-exchange OI      (preferred)
    2) Binance OI  (trader.oi_change_pct)   (only if Coinalyze errors / has no market)
    3) None  ->  the caller FAILS CLOSED (no trade)

FREE-TIER FRIENDLY & SELF-CONTAINED (no dependency on recorder.py, which may be removed):
  * batches a cycle's candidate symbols into ONE request (prime())
  * caches the computed OI-change per coin per 15-minute bar (no repeat calls within a bar)
  * builds its own Binance->Coinalyze symbol map from /future-markets (cached 1h)
  * honours Retry-After on 429; its own requests.Session; reads COINALYZE_KEY from .env

Public API:
  prime(symbols, hours=4)          -> pre-warm the cache for a batch of candidates (1 request)
  oi_change(symbol, hours, trader) -> (pct_change: float|None, source: "coinalyze"|"binance"|"none")
"""
import os
import time
import requests

from . import settings  # noqa: F401  (importing loads .env so COINALYZE_KEY is available)

CB = "https://api.coinalyze.net/v1"
_SESS = requests.Session()
CACHE_MS = 15 * 60 * 1000          # cache OI per coin per 15-minute bar (the gainer cadence)
_SYMBATCH = 20                     # symbols per Coinalyze request (candidates are few; 1 req typical)

_MAP = {"m": {}, "ts": 0.0}        # Binance symbol -> Coinalyze symbol, cached 1h
_OI = {}                           # (binance_symbol, bar_start_ms) -> pct_change(float) | None(=CZ n/a)


def _key():
    return os.getenv("COINALYZE_KEY", "")


def _bar():
    return (int(time.time() * 1000) // CACHE_MS) * CACHE_MS


def _gc(bar):
    """Drop cache entries from previous bars (keeps the dict small; no unbounded growth)."""
    if _OI and next(iter(_OI))[1] != bar:
        for k in [k for k in _OI if k[1] != bar]:
            _OI.pop(k, None)


def _symmap(ttl=3600):
    """Authoritative Binance->Coinalyze map from /future-markets (exchange 'A' = Binance).
    e.g. UNIUSDT -> UNIUSDT_PERP.A. Cached ~1h. Empty on failure -> callers use Binance fallback."""
    now = time.time()
    if _MAP["m"] and now - _MAP["ts"] < ttl:
        return _MAP["m"]
    try:
        mk = _SESS.get(CB + "/future-markets", params={"api_key": _key()}, timeout=20).json()
        m = {x["symbol_on_exchange"]: x["symbol"] for x in mk
             if x.get("exchange") == "A" and x.get("is_perpetual")
             and x.get("quote_asset") == "USDT"}
        if m:                                   # only replace on a real result; keep last-known otherwise
            _MAP["m"], _MAP["ts"] = m, now
    except Exception:
        pass
    return _MAP["m"]


def _pct_change(hist, bars_back):
    """OI % change over `bars_back` 4h-bars, from a Coinalyze history list [{t,o,h,l,c}, ...]."""
    if not hist or len(hist) < bars_back + 1:
        return None
    try:
        now = float(hist[-1]["c"]); then = float(hist[-1 - bars_back]["c"])
    except (KeyError, ValueError, TypeError):
        return None
    return (now / then - 1) * 100 if then > 0 else None


def _fetch_hist(cz_syms, frm, to):
    """One Coinalyze 4h open-interest-history request for a batch; 429-aware (one retry)."""
    for attempt in range(2):
        try:
            r = _SESS.get(CB + "/open-interest-history",
                          params={"api_key": _key(), "symbols": ",".join(cz_syms),
                                  "interval": "4hour", "from": frm, "to": to}, timeout=20)
            if r.status_code == 429:
                if attempt == 0:
                    time.sleep(min(int(r.headers.get("Retry-After", "5")) + 1, 15))
                    continue
                return None
            j = r.json()
            return j if isinstance(j, list) else None
        except Exception:
            if attempt == 0:
                time.sleep(1.0)
                continue
            return None
    return None


def prime(symbols, hours=4):
    """Pre-warm the OI cache for a batch of candidate symbols in as few requests as possible.
    After this, oi_change() reads the cache instead of making per-symbol calls. Every requested
    symbol gets a cache entry for this bar (a float, or None = Coinalyze has no usable data ->
    the caller will fall back to Binance)."""
    bar = _bar(); _gc(bar)
    todo = [s for s in dict.fromkeys(symbols) if (s, bar) not in _OI]   # de-dup, skip already-cached
    if not todo:
        return
    m = _symmap()
    bars_back = max(1, round(float(hours) / 4))          # 4h lookback = 1 bar at 4h sampling
    cz2b, czlist = {}, []
    for b in todo:
        cz = m.get(b)
        if cz:
            cz2b[cz] = b; czlist.append(cz)
        else:
            _OI[(b, bar)] = None                         # not on Coinalyze -> mark; Binance fallback
    frm = int(time.time()) - (bars_back + 3) * 4 * 3600
    to = int(time.time())
    for i in range(0, len(czlist), _SYMBATCH):
        batch = czlist[i:i + _SYMBATCH]
        data = _fetch_hist(batch, frm, to)
        got = set()
        if isinstance(data, list):
            for d in data:
                b = cz2b.get(d.get("symbol"))
                if b is not None:
                    _OI[(b, bar)] = _pct_change(d.get("history") or [], bars_back)
                    got.add(b)
        for cz in batch:                                 # anything not returned -> mark None (fallback)
            b = cz2b[cz]
            if b not in got:
                _OI[(b, bar)] = None


def oi_change(symbol, hours=4, trader=None):
    """OI % change over the last `hours` hours. Returns (pct, source).
    Source priority: 'coinalyze' -> 'binance' -> 'none'. 'none' (pct=None) means BOTH failed
    and the caller must FAIL CLOSED (skip the trade)."""
    bar = _bar()
    if (symbol, bar) not in _OI:                         # not primed -> fetch just this one
        prime([symbol], hours)
    v = _OI.get((symbol, bar))
    if v is not None:
        return v, "coinalyze"
    if trader is not None:                               # 2) Binance fallback
        try:
            b = trader.oi_change_pct(symbol, hours)
            if b is not None:
                return b, "binance"
        except Exception:
            pass
    return None, "none"                                  # 3) fail-closed

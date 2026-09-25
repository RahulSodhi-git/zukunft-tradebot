"""Auto Bot — clean live dashboard: status, open positions, auto suggestions,
activity feed, performance. Suggestions auto-update from the bot's own scan (no button)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from ui_theme import dashboard_theme
from runtime_control import (CONTROL_FILE, MONITOR_FILE, entries_paused,
                             set_entries_paused, monitor_is_fresh)

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
PID, LOG, STATE, HIST, RECS, DIARY = (ROOT / f for f in
                                      ("bot.pid", "bot.log", "bot_state.json", "trade_history.csv",
                                       "recommendations.json", "activity.log"))
CLOSE_REQ = ROOT / "close_requests.json"     # ✕ button queue -> the bot force-closes these coins


def diagnose_exchange_error(err):
    """Tell WHOSE fault an exchange error is, so the dashboard can show an honest banner instead of
    always blaming the API keys. Returns (side, emoji, message)."""
    e = str(err).lower()
    key_markers = ["-2015", "-2014", "-1022", "invalid api-key", "api-key format", "signature for this"]
    binance_markers = ["502", "503", "504", "bad gateway", "service unavailable", "invalid json",
                       "<html", "-1003", "-1001", "-1000", "too many requests", "banned",
                       "read timed out", "connection", "max retries", "temporarily unavailable"]
    if any(m in e for m in key_markers):
        return ("keys", "🔴", "Your API key / permissions need attention — the bot can't authenticate.")
    if any(m in e for m in binance_markers):
        return ("binance", "🟠", "Binance is briefly unavailable (their servers — not your bot or keys). "
                                 "Retrying automatically; last-known values shown below.")
    return ("unknown", "⚪", "Couldn't reach the exchange right now — retrying automatically.")


def request_close(sym):
    """Queue a manual close for the bot to action within ~1s (the bot owns state, so it does the
    actual close — the dashboard just drops the symbol in the queue)."""
    try:
        cur = json.load(open(CLOSE_REQ)) if CLOSE_REQ.exists() else []
    except Exception:
        cur = []
    if sym not in cur:
        cur.append(sym)
    try:
        json.dump(cur, open(CLOSE_REQ, "w"))
        return True
    except Exception:
        return False

@st.cache_data(ttl=30, show_spinner=False)
def btc_ticker():
    """(pct, price) from Binance's FUTURES 24h ticker in ONE call: pct is the SAME rolling-24h % the
    bot gates on (priceChangePercent); price is the live BTCUSDT-perp last price. Cached 30s.
    Returns (None, None) if the exchange is briefly unavailable."""
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from data import _get, FUT_HOSTS
        tk = _get(FUT_HOSTS, "/fapi/v1/ticker/24hr", {"symbol": "BTCUSDT"})
        return float(tk.get("priceChangePercent")), float(tk.get("lastPrice"))
    except Exception:
        return None, None


st.set_page_config(page_title="Vivek Trading Bot", page_icon="🤖", layout="wide")
dashboard_theme()
try:                                            # live auto-refresh ~every 3s (non-blocking clean rerun)
    from streamlit_autorefresh import st_autorefresh
    st_autorefresh(interval=10000, key="dash_autorefresh")
except Exception:
    pass
st.markdown("""<style>
.scard{background:var(--dash-surface);border:1px solid var(--dash-border);border-radius:12px;padding:.7rem .9rem}
.scard .lbl{color:var(--dash-muted);font-size:12px}.scard .val{font-size:20px;font-weight:500;margin-top:.1rem}
.poscard{background:var(--dash-surface);border:1px solid var(--dash-border);border-radius:12px;padding:.7rem .9rem;margin-bottom:.5rem}
.badge{font-size:11px;padding:.1rem .45rem;border-radius:20px;font-weight:500}
.sub{color:var(--dash-muted);font-size:12px;margin-top:.2rem}
.track{position:relative;height:6px;background:var(--dash-border);border-radius:20px;margin-top:.5rem}
.eline{position:absolute;top:-3px;width:2px;height:12px;background:var(--dash-subtle)}
.dot{position:absolute;top:-3px;width:12px;height:12px;border-radius:50%;transform:translateX(-50%)}
.feed{background:var(--dash-surface);border:1px solid var(--dash-border);border-radius:12px;padding:.2rem .9rem}
.fitem{display:flex;gap:.55rem;align-items:baseline;padding:.35rem 0;border-bottom:1px solid var(--dash-border);font-size:14px}
.fitem:last-child{border-bottom:none}.ft{color:var(--dash-muted);font-size:12px;min-width:44px}
.h{font-size:16px;font-weight:500;margin:1.2rem 0 .5rem}
.hwrap{max-height:460px;overflow:auto;background:var(--dash-bg);border:1px solid var(--dash-border);border-radius:12px}
.htbl{width:100%;border-collapse:collapse;font-size:13px}
.htbl th{position:sticky;top:0;background:var(--dash-surface);text-align:left;color:var(--dash-muted);font-weight:500;
         font-size:11px;padding:.5rem .6rem;border-bottom:1px solid var(--dash-border);white-space:nowrap}
.htbl td{padding:.45rem .6rem;border-bottom:1px solid var(--dash-border);white-space:nowrap}
.htbl tr:last-child td{border-bottom:none}
.rsub{color:var(--dash-subtle);font-size:11px}
</style>""", unsafe_allow_html=True)

st.title("🤖 Vivek Trading Bot")

# ---------- process helpers (cross-platform) ----------
def running_pid():
    if not PID.exists():
        return None
    pid = PID.read_text().strip()
    try:
        n = int(pid)
    except ValueError:
        return None
    if os.name == "nt":
        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {n}"], capture_output=True, text=True).stdout
            return pid if str(n) in out else None
        except Exception:
            return pid
    try:
        os.kill(n, 0)
        return pid
    except OSError:
        return None


IS_SVC = os.name != "nt"   # on the VM the bot is the 'vivek-bot' systemd service; locally, a subprocess


def bot_is_running():
    """True if the bot is running. On the VM it's the 'vivek-bot' service (survives dashboard restarts
    and auto-restarts on crash); locally it falls back to the pid file."""
    if IS_SVC:
        try:
            out = subprocess.run(["systemctl", "is-active", "vivek-bot"],
                                 capture_output=True, text=True).stdout.strip()
            return out == "active"
        except Exception:
            pass
    return running_pid() is not None


# ---------- password gate ----------
PIN = os.getenv("BOT_UI_PIN", "")
can_trade = True
if PIN:
    entered = st.sidebar.text_input("🔒 Trading PIN", type="password")
    can_trade = entered == PIN
    if can_trade:
        st.sidebar.success("Trading unlocked")
    else:
        st.sidebar.info("Enter PIN to enable trading controls")
else:
    st.sidebar.warning("No BOT_UI_PIN in .env — set one before using ngrok!")

# ---------- controls (settings persist to a shared file so EVERY user sees the same values) ----------
SETTINGS = ROOT / "ui_settings.json"
try:                                        # 'open / max' display uses the REAL cap (always 10); no slider
    max_coins = int(json.load(open(ROOT / "risk_rules.json")).get("max_concurrent_positions", 10))
except Exception:
    max_coins = 10
c3, c4 = st.columns(2)
running = bot_is_running()
paused = entries_paused(ROOT / CONTROL_FILE)
if can_trade and not running and c3.button("▶ Start", type="primary", use_container_width=True):
    if IS_SVC:                              # start the auto-restart service (survives dashboard restarts)
        result = subprocess.run(["sudo", "systemctl", "start", "vivek-bot"], capture_output=True)
        if result.returncode:
            st.error("Exit monitor could not be started. Server attention required.")
            st.stop()
    else:                                  # local dev fallback (capital comes from live balance in-bot)
        with open(LOG, "a") as f:
            subprocess.Popen([sys.executable, "bot.py", "auto", "1000"],
                             cwd=str(ROOT), stdout=f, stderr=f)
    st.rerun()
if can_trade and c4.button("Resume Entries" if paused else "Pause Entries",
                          icon=":material/play_arrow:" if paused else ":material/pause:",
                          disabled=paused and not running, use_container_width=True):
    try:
        set_entries_paused(not paused, authorized=can_trade, path=ROOT / CONTROL_FILE)
    except OSError as exc:
        st.error(f"Entry control could not be saved: {exc}")
    else:
        st.rerun()

# ---------- manual: push ALL data to the tardebotdata GitHub repo, then refresh ----------
if can_trade and st.button("⬇️ Push all data to GitHub", use_container_width=True,
                           help="Export every trade + all data to the tardebotdata repo as JSONL, then refresh."):
    with st.spinner("Exporting & pushing to GitHub…"):
        try:
            res = subprocess.run([sys.executable, str(ROOT / "export_to_github.py")],
                                 cwd=str(ROOT), capture_output=True, text=True, timeout=300)
            _lines = (res.stdout or res.stderr).strip().splitlines()
            if res.returncode == 0:
                st.success("✅ " + (_lines[-1] if _lines else "Pushed to GitHub."))
            else:
                st.error("Push failed: " + (_lines[-1] if _lines else "unknown error"))
        except Exception as e:
            st.error(f"Push failed: {e}")
    time.sleep(1.5)
    st.rerun()


def esc(x):
    return str(x)


def fnum(v):
    try:
        v = float(v)
        return f"{v:.6g}"
    except Exception:
        return "—"


def _dur(secs):
    """Human-friendly duration a trade has been open, e.g. '3h 12m' or '2d 4h'."""
    try:
        secs = max(0, int(secs))
    except Exception:
        return "—"
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


# ---------- live dashboard (auto-refresh) ----------
@st.fragment(run_every=20)
def dashboard():
    run = bot_is_running()
    # ---- gather data ----
    positions, balance, testnet, err = [], None, True, None
    try:
        from trader.client import BinanceTrader
        t = BinanceTrader()
        testnet = t.testnet
        balance = t.futures_balance().get("USDT")
        positions = t.futures_positions()
    except Exception as e:
        err = str(e)
    state = {}
    if STATE.exists():
        try:
            state = json.load(open(STATE))
        except Exception:
            pass
    if state or positions:
        if not run:
            st.error("EXIT MONITOR STOPPED: open positions are not being watched. "
                     "Software ladders are inactive. Start the bot immediately.")
        elif not monitor_is_fresh(ROOT / MONITOR_FILE):
            st.error("EXIT MONITOR STALE: no completed check in the last 30 seconds. "
                     "Ladder protection cannot be confirmed; server attention required.")
    if entries_paused(ROOT / CONTROL_FILE):
        st.info("New entries paused. " + ("Exit monitor running." if run else "Exit monitor stopped."))
    for symbol, pos in state.items():
        pending = pos.get("close_intent")
        if pending:
            st.error(f"EXIT PENDING: {symbol}. New entries blocked. "
                     f"Tracked quantity: {pos.get('qty', 'unknown')}; "
                     f"exchange protection: {pos.get('protection_status', 'unknown')}; "
                     f"attempts: {pending.get('attempts', 0)}. "
                     f"{pending.get('last_error', pending.get('reason', ''))} "
                     + ("Manual attention required." if pending.get('manual_attention') else ""))
        if pos.get("tp_status") and not pos.get("tp_placed"):
            if pos["tp_status"] != "not configured":
                st.warning(f"{symbol}: native take-profit {pos['tp_status']}. "
                           "Profit target currently depends on the running exit monitor.")
    rules = {}
    try:
        rules = json.load(open(ROOT / "risk_rules.json"))
    except Exception:
        pass
    t_act = rules.get("trail_activation_pct", 2.0)          # trailing arms at +this%
    t_tighten = rules.get("trail_tighten_at_pct", 5.0)      # tightens past +this%
    t_norm = rules.get("trail_pct_normal", 2.0)
    t_tight = rules.get("trail_pct_tight", 1.2)
    # Fix #6: closed-trade P&L is read from the EXCHANGE (not a bot-computed CSV).
    realized = []
    try:
        realized = [x for x in t.income_history(days=30) if x["type"] == "REALIZED_PNL"]
    except Exception:
        realized = []

    # ---- resilience: keep the LAST-GOOD snapshot so a Binance blip never blanks the screen ----
    stale_ts = None
    if err is None and balance is not None:
        st.session_state["last_good"] = {"balance": balance, "positions": positions,
                                         "ts": time.strftime("%H:%M:%S")}
    elif err is not None and "last_good" in st.session_state:
        lg = st.session_state["last_good"]
        balance = lg["balance"] if balance is None else balance
        positions = positions or lg["positions"]
        stale_ts = lg["ts"]
    if err is not None:
        side, emoji, msg = diagnose_exchange_error(err)
        banner = st.warning if side != "keys" else st.error
        extra = f" (showing last-known data from {stale_ts})" if stale_ts else ""
        banner(f"{emoji} {msg}{extra}")

    # ---- capital allocation: SIDEBAR FORM (robust — holds its value + submit through auto-refresh) ----
    try:
        _capcfg = json.load(open(SETTINGS))
    except Exception:
        _capcfg = {}
    _cur_cap = float(_capcfg.get("trading_capital") or 0)
    _wal = float(balance) if balance is not None else None
    _active = f"${_cur_cap:,.0f} slice (compounding)" if _cur_cap >= 100 else "full wallet balance"
    st.sidebar.markdown("### 💰 Trading capital")
    st.sidebar.caption(f"Currently using: **{_active}**. 0 = full wallet; a set amount "
                       "(min $100, ≤ your wallet) trades only that slice and compounds.")
    st.session_state.setdefault("cap_amount", _cur_cap)         # init once; persists across refreshes
    with st.sidebar.form("cap_form", clear_on_submit=False):
        _new_cap = st.number_input("Amount to trade (USDT), 0 = full wallet", min_value=0.0,
                                   step=50.0, format="%.0f", key="cap_amount")
        _save = st.form_submit_button("💾 Save capital", use_container_width=True)
    if _save:
        if _new_cap and 0 < _new_cap < 100:
            st.sidebar.error("Minimum is $100 (or 0 for full wallet).")
        elif _new_cap and _wal is not None and _new_cap > _wal + 1e-6:
            st.sidebar.error(f"You entered ${_new_cap:,.0f}, but your Futures wallet holds ${_wal:,.2f} USDT. "
                             "The amount must already be in your wallet.")
        else:
            _capcfg["trading_capital"] = float(_new_cap) if _new_cap >= 100 else 0
            try:
                json.dump(_capcfg, open(SETTINGS, "w"))
                if _capcfg["trading_capital"]:
                    st.sidebar.success(f"Saved — the bot will trade with ${_capcfg['trading_capital']:,.0f} "
                                       "(compounding). Takes effect within ~2 min.")
                else:
                    st.sidebar.success("Saved — full wallet balance will be used as capital.")
            except Exception as e:
                st.sidebar.error(f"Save failed: {e}")

    # ---- Demo <-> Live account toggle (keys stay in .env; the bot switches once the book is FLAT) ----
    if can_trade:
        _live_now = (not testnet)                       # the account the bot is ACTUALLY trading
        _desired_live = bool(_capcfg.get("live_mode", _live_now))
        # are LIVE keys actually in .env? (checked here so a failed switch is obvious, not just in logs)
        try:
            from trader import settings as _S
            _live_keys_ok = bool(_S._LIVE_KEY and _S._LIVE_SECRET)
        except Exception:
            _live_keys_ok = True
        _sw_err = None                                  # the bot's last switch error (e.g. invalid keys)
        try:
            _sw_err = json.load(open(ROOT / "account_status.json")).get("switch_error")
        except Exception:
            pass
        st.sidebar.markdown("### 🧭 Trading account")
        st.sidebar.caption(f"Bot is trading: **{'🟢 LIVE (real money)' if _live_now else '🧪 Demo (testnet)'}**")
        st.sidebar.caption(f"Live keys in .env: {'✅ detected' if _live_keys_ok else '⚠️ NOT detected'}")
        if _desired_live and not _live_keys_ok:
            st.sidebar.error("⚠️ Live keys not detected in `.env` — a switch to Live will fail. Add "
                             "`BINANCE_API_KEY` / `BINANCE_API_SECRET` on the server first.")
        if _sw_err:
            st.sidebar.error(f"Last account switch failed: {_sw_err}")
        if _desired_live != _live_now:
            st.sidebar.warning(f"Switch to **{'LIVE' if _desired_live else 'Demo'}** is PENDING — it applies "
                               "once all open trades are closed.")
        with st.sidebar.form("acct_form", clear_on_submit=False):
            _sel = st.selectbox("Switch account to", ["Demo (testnet)", "Live (REAL money)"],
                                index=1 if _desired_live else 0)
            _ap = st.form_submit_button("Apply account", use_container_width=True)
        if _ap:
            _wl = _sel.startswith("Live")
            _capcfg["live_mode"] = _wl
            try:
                json.dump(_capcfg, open(SETTINGS, "w"))
                if _wl == _live_now:
                    st.sidebar.info(f"Already trading {'Live' if _wl else 'Demo'}.")
                else:
                    st.sidebar.warning(f"Set to **{'LIVE — REAL money!' if _wl else 'Demo'}**. The bot switches "
                                       "the moment the book is flat. Close open trades to switch now.")
            except Exception as e:
                st.sidebar.error(f"Save failed: {e}")

    meta = {}                                   # coin -> strategy (labels only, from the bot's action log)
    if HIST.exists():
        try:
            _h = pd.read_csv(HIST)
            for _, rr in _h.iterrows():
                meta[str(rr["coin"])] = str(rr.get("strategy", "") or "")
        except Exception:
            pass

    # ---- status bar ----
    dot = "var(--dash-positive)" if run else "var(--dash-subtle)"
    status = "Bot running" if run else "Bot stopped"
    mode = "testnet" if testnet else "LIVE"
    win = (f"{sum(1 for x in realized if x['amount'] > 0) / len(realized) * 100:.0f}%"
           if realized else "—")
    bal = f"${balance:,.0f}" if balance is not None else "—"
    st.markdown(
        f'<div style="display:flex;align-items:center;gap:.6rem;margin:.4rem 0 1rem">'
        f'<span style="width:9px;height:9px;border-radius:50%;background:{dot};display:inline-block"></span>'
        f'<span style="font-size:16px;font-weight:500">{status}</span>'
        f'<span class="badge" style="background:var(--dash-border);color:var(--dash-muted)">{mode}</span></div>',
        unsafe_allow_html=True)

    # ---- live BTC 24h the bot gates on (SAME value the trading loop reads) + live perp price ----
    _btc, _px = btc_ticker()
    if _btc is None:
        st.markdown('<div class="sub" style="margin:0 0 1rem">BTC 24h (bot gate): unavailable right now — '
                    'retrying automatically</div>', unsafe_allow_html=True)
    else:
        _c = "var(--dash-positive)" if _btc >= 0 else "var(--dash-negative)"
        _arrow = "▲" if _btc >= 0 else "▼"

        def _gate(on, thr):                       # ✓/✗ against the CURRENT BTC 24h, from live config
            if not on:
                return '<span style="color:var(--dash-subtle)">off</span>'
            ok = _btc >= thr
            return (f'<span style="color:{"var(--dash-positive)" if ok else "var(--dash-negative)"};font-weight:500">'
                    f'{"✓" if ok else "✗"} ≥{thr:g}%</span>')

        _g = _gate(rules.get("gainer_btc24_filter", False), float(rules.get("gainer_btc24_min_pct", 0)))
        _sp = _gate(rules.get("special_btc24_filter", False), float(rules.get("special_btc24_min_pct", 1)))
        _nm = _gate(True, float(rules.get("normal_strategy_btc24_min_pct", 0)))   # SAR / EMA Fast / TRIX
        _price_html = (f'<span style="font-size:15px;font-weight:600;color:var(--dash-text)">${_px:,.1f}</span>'
                       f'<span class="sub" style="margin:0">BTCUSDT-perp</span>') if _px else ''
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:.85rem;flex-wrap:wrap;background:var(--dash-surface);'
            f'border:1px solid var(--dash-border);border-left:4px solid {_c};border-radius:12px;'
            f'padding:.55rem .9rem;margin:0 0 1rem">'
            f'<span style="color:var(--dash-muted);font-size:12px">BTC 24h &middot; bot gate</span>'
            f'<span style="font-size:23px;font-weight:600;color:{_c};line-height:1">{_arrow} {_btc:+.2f}%</span>'
            f'{_price_html}'
            f'<span class="sub" style="margin:0">Gainer {_g} &nbsp;&middot;&nbsp; Special {_sp} '
            f'&nbsp;&middot;&nbsp; SAR/EMA/TRIX {_nm}</span></div>',
            unsafe_allow_html=True)

    s = st.columns(4)
    for col, lbl, val in zip(s, ["Balance", "Open trades", "Win rate (30d)", "Closed (30d)"],
                             [bal, f"{len(positions)} / {max_coins}", win, str(len(realized))]):
        col.markdown(f'<div class="scard"><div class="lbl">{lbl}</div><div class="val">{val}</div></div>',
                     unsafe_allow_html=True)

    # ---- open positions ----
    st.markdown('<div class="h">📌 Open positions</div>', unsafe_allow_html=True)
    if not positions:
        st.markdown('<div class="sub">No open trades right now.</div>', unsafe_allow_html=True)
    for p in positions:
        sym, amt, entry, upnl = p["symbol"], p["amount"], p["entry"], p["pnl"]
        side = 1 if amt > 0 else -1
        mark = entry + upnl / amt if amt else entry
        pl = (mark / entry - 1) * 100 * side if entry else 0
        stt = state.get(sym, {})
        sl = stt.get("sl", entry * (1 - 0.20 * side))
        strat = stt.get("strategy", "—")
        lev = stt.get("leverage", 1)
        # margin actually committed to this trade, and how long it's been open
        margin_used = stt.get("size") or (abs(amt * entry) / lev if lev else abs(amt * entry))
        _oe = stt.get("open_epoch")
        open_for = _dur(time.time() - float(_oe)) if _oe else "—"
        # ---- PEAK: normal trades track the price high-water mark; SPECIALS track it in MARGIN
        # (peak_margin). Using the stale price 'peak' for specials made the display follow price DOWN. ----
        peak_price = stt.get("peak", entry)
        peak_price = max(peak_price, mark) if side > 0 else min(peak_price, mark)
        # NORMAL trades now use the same MARGIN-based ladder as specials (normal_exit_mode='ladder'),
        # so their peak must be shown in margin % too — normals only store a PRICE peak.
        _norm_ladder = (not stt.get("special")) and rules.get("normal_exit_mode", "trail") == "ladder"
        if stt.get("special"):
            cur_margin = (mark / entry - 1) * 100 * side * lev if entry else 0
            pm = stt.get("peak_margin")
            peak_profit = max(pm if pm is not None else cur_margin, cur_margin)   # true high-water margin %
        elif _norm_ladder:
            peak_profit = (peak_price / entry - 1) * 100 * side * lev if entry else 0
        else:
            peak_profit = (peak_price / entry - 1) * 100 * side if entry else 0
        peak_lbl = (f'{peak_profit:+.1f}% margin' if (stt.get("special") or _norm_ladder)
                    else f'{peak_profit:+.1f}%')
        col = "var(--dash-positive)" if pl >= 0 else "var(--dash-negative)"
        # ---- middle field ----
        if stt.get("special") or _norm_ladder:
            if stt.get("special"):
                ladder = rules.get("special_stop_ladder", [[25, 0], [50, 25], [75, 50]])
                tgt_m = rules.get("special_target_margin_pct", 100)
                # PER-TYPE hard floor — gainer and special no longer share one value
                hard_m = (rules.get("gainer_stop_margin_pct", 20) if stt.get("gainer")
                          else rules.get("special_stop_margin_pct", 20))
                rung = int(stt.get("rung") or 0)
            else:                                                  # NORMAL in ladder mode
                ladder = rules.get("normal_stop_ladder", [[25, 0], [50, 25], [75, 50]])
                tgt_m = rules.get("normal_target_margin_pct", 100)
                hard_m = rules.get("stop_loss_pct", 20)
                # normals don't persist a 'rung', so derive it from the peak (margin %)
                rung = sum(1 for trig, _ in ladder if peak_profit >= trig)
            if rung <= 0:                                          # still on the hard-floor stop
                eff_sl = sl
                nxt = ladder[0][0] if ladder else 25
                mid = (f'🔒 stop -{hard_m:g}% margin &middot; ladders up at +{nxt:g}% '
                       f'&middot; full close +{tgt_m:g}% margin')
            else:                                                 # ladder engaged -> stop moved up
                cur_stop = ladder[rung - 1][1]                    # 0 = break-even, else +25/50/75
                eff_sl = entry if cur_stop == 0 else entry * (1 + (cur_stop / lev) / 100 * side)
                stop_lbl = 'break-even' if cur_stop == 0 else f'+{cur_stop:g}% margin'
                nxt = ladder[rung][0] if rung < len(ladder) else None
                nxt_txt = f' &middot; next rung +{nxt:g}%' if nxt else ''
                mid = (f'Software exit trigger at {stop_lbl}{nxt_txt} '
                       f'&middot; full close +{tgt_m:g}% margin')
            sl_txt = fnum(eff_sl)
        else:                                                     # legacy % trailing stop
            sl_txt = fnum(sl)
            if peak_profit >= t_act:                              # trailing ARMED -> open lock 🔓
                tpct = t_tight if peak_profit >= t_tighten else t_norm
                tstop = peak_price * (1 - tpct / 100) if side > 0 else peak_price * (1 + tpct / 100)
                locked = (tstop / entry - 1) * 100 * side         # profit locked in
                lcol = "var(--dash-positive)" if locked >= 0 else "var(--dash-negative)"
                mid = (f'🔓 trail {tpct:g}% @ {fnum(tstop)} &rarr; '
                       f'<span style="color:{lcol}">{locked:+.1f}% locked</span>')
            else:                                                 # NOT armed -> closed lock 🔒
                mid = f'🔒 trail off (arms +{t_act:g}%)'
        # ---- header tag by trade type ----
        if stt.get("gainer"):                       # top-10 gainers trade (own slots, own entry)
            _p = " · half banked" if stt.get("partial_done") else ""
            tag_html = ('<span class="sub" style="margin:0;color:#e8a33d">🚀 gainer'
                        f'{_p}</span>')
        elif stt.get("special"):
            tag_html = '<span class="sub" style="margin:0;color:#7c5cff">⚡ special</span>'
        elif stt.get("news"):
            tag_html = '<span class="sub" style="margin:0">📰 news</span>'
        else:
            tag_html = f'<span class="sub" style="margin:0">{strat}</span>'
        bcol = "var(--dash-positive)" if side > 0 else "var(--dash-negative)"
        bbg = "rgba(23,138,58,.12)" if side > 0 else "rgba(192,57,43,.12)"
        arrow, txt = ("▲", "long") if side > 0 else ("▼", "short")
        posp = max(0, min(100, (pl + 20) / 30 * 100))
        card_html = (
            f'<div class="poscard"><div style="display:flex;align-items:center;gap:.5rem">'
            f'<span class="badge" style="background:{bbg};color:{bcol}">{arrow} {txt}</span>'
            f'<span style="font-weight:500">{sym}</span>{tag_html}'
            f'<span style="margin-left:auto;text-align:right;line-height:1.2">'
            f'<span style="display:block;font-weight:500;color:{col};font-size:17px">{pl*lev:+.1f}%</span>'
            f'<span style="display:block;color:{col};font-size:13px">{upnl:+.2f} USDT</span>'
            f'<span class="sub" style="display:block;margin:0;font-size:11px">price {pl:+.1f}%</span></span></div>'
            f'<div class="sub">enter {fnum(entry)} &middot; now {fnum(mark)} &middot; stoploss {sl_txt} '
            f'&middot; {mid} &middot; peak {peak_lbl} &middot; lev {lev}x</div>'
            f'<div class="sub">margin ${margin_used:,.2f} &middot; open for {open_for}</div>'
            f'<div class="track"><div class="eline" style="left:66.7%"></div>'
            f'<div class="dot" style="left:{posp:.0f}%;background:{col}"></div></div></div>')
        ccol, xcol = st.columns([18, 1])
        ccol.markdown(card_html, unsafe_allow_html=True)
        # ✕ close button — only when trading is unlocked; queues the coin for the bot to close (~1s)
        if can_trade and xcol.button("✕", key=f"close_{sym}", help=f"Close {sym} now"):
            if request_close(sym):
                st.toast(f"Closing {sym}… the bot will shut it within a second.")
            st.rerun()

    # ---- auto suggestions ----
    st.markdown('<div class="h">🏆 Best coins right now <span class="sub">(auto — from the bot\'s live scan)</span></div>',
                unsafe_allow_html=True)
    rec_html = '<div class="sub">Waiting for the bot to scan… (updates once the bot is running).</div>'
    if RECS.exists():
        try:
            rd = json.load(open(RECS))
            picks = [p for p in rd.get("picks", []) if p.get("symbol") not in state][:8]
            if picks:
                rows = ""
                for p in picks:
                    sg = p.get("signal", 0)
                    sc = "var(--dash-positive)" if sg > 0 else "var(--dash-negative)"
                    sd = "long" if sg > 0 else "short"
                    fire = " 🔥" if p.get("volume_flag") else ""
                    rows += (f'<div class="fitem"><span style="font-weight:500;min-width:100px">{p.get("symbol")}</span>'
                             f'<span style="color:{sc};min-width:46px">{sd}</span>'
                             f'<span style="color:var(--dash-muted);flex:1">{p.get("strategy", "")}</span>'
                             f'<span style="min-width:70px">{p.get("confirmations", "?")} agree</span>'
                             f'<span style="color:var(--dash-muted);min-width:80px">net {p.get("net", "?")}%{fire}</span></div>')
                rec_html = f'<div class="feed">{rows}</div><div class="sub">updated {rd.get("time", "")}</div>'
            else:
                rec_html = '<div class="sub">All top picks are already open, or none pass the rules right now.</div>'
        except Exception:
            pass
    st.markdown(rec_html, unsafe_allow_html=True)

    # ---- activity feed ----
    st.markdown('<div class="h">📡 Live activity</div>', unsafe_allow_html=True)
    items = ""
    if LOG.exists():
        # drop the per-cycle HOLD status spam so real events (opens/closes/news) always show
        _ev = [ln for ln in LOG.read_text(errors="ignore").splitlines() if " HOLD " not in ln]
        for ln in reversed(_ev[-400:]):
            parts = ln.split(" ", 1)
            if len(parts) < 2:
                continue
            tm, msg = parts[0], parts[1]
            low = msg.lower()
            if msg.startswith("OPEN"):
                c, m = "var(--dash-positive)", "opened " + msg[5:].split(" | ")[0]
            elif msg.startswith("CLOSE"):
                c = "var(--dash-negative)" if "stop" in low else "var(--dash-positive)"
                m = "closed " + msg[6:]
            elif "news trade" in low:
                c, m = "var(--dash-positive)", msg
            elif "auto bot start" in low:
                c, m = "var(--dash-positive)", msg
            elif any(w in low for w in ("skip", "cooldown", "blocked", "batch limit")):
                c, m = "var(--dash-subtle)", msg.split(" | ")[0]
            else:
                continue
            items += (f'<div class="fitem"><span class="ft">{tm[:5]}</span>'
                      f'<span style="color:{c}">●</span><span>{m[:90]}</span></div>')
            if items.count("fitem") >= 12:
                break
    feed_body = items or "<div class='sub'>No activity yet.</div>"
    st.markdown(f'<div class="feed">{feed_body}</div>', unsafe_allow_html=True)

    # ---- plain-English diary ----
    st.markdown('<div class="h">📖 What the bot did <span class="sub">(plain English)</span></div>',
                unsafe_allow_html=True)
    if DIARY.exists():
        # only ACTUAL trades (opens & closes) — skips/cooldown/ladder chatter would clutter this view
        lines = []
        for ln in DIARY.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not ln.strip():
                continue
            _, _, what = ln.partition("  ")
            if what.startswith(("Opened", "Closed", "Force-closed")):
                lines.append(ln)
        rows = ""
        for ln in reversed(lines[-25:]):
            when, _, what = ln.partition("  ")
            c = "var(--dash-positive)" if "Opened" in what or "PROFIT" in what else (
                "var(--dash-negative)" if "LOSS" in what else "var(--dash-subtle)")
            rows += (f'<div class="fitem"><span class="ft">{when[11:16]}</span>'
                     f'<span style="color:{c}">●</span><span>{what}</span></div>')
        st.markdown(f'<div class="feed">{rows}</div>', unsafe_allow_html=True)
        st.caption("Full diary: activity.log on the server")
    else:
        st.markdown('<div class="sub">No diary yet - starts filling once the bot runs.</div>',
                    unsafe_allow_html=True)

    # ---- performance moved to the Analysis page ----
    st.markdown('<div class="h">📈 Performance</div>', unsafe_allow_html=True)
    st.markdown('<div class="sub">Full performance — daily results, cumulative P/L in $ and %, and the '
                'strategy breakdown, all read straight from the exchange — is on the <b>📊 Analysis</b> '
                'page in the sidebar.</div>', unsafe_allow_html=True)

    # ---- recent closed trades — ACTUAL exchange $ P&L + margin used + % on margin ----
    st.markdown('<div class="h">📒 Recent closed trades <span class="sub">(actual $ from the exchange)</span></div>',
                unsafe_allow_html=True)
    closed = []
    if HIST.exists():
        try:
            _hc = pd.read_csv(HIST)
            _hc = _hc[_hc["close_time"].astype(str).str.len() > 0].sort_values("close_time").tail(30)
            closed = list(_hc.iloc[::-1].to_dict("records"))
        except Exception:
            closed = []

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def _held(open_t, close_t):
        try:
            d = pd.to_datetime(close_t) - pd.to_datetime(open_t)
            mins = int(d.total_seconds() // 60)
            if mins < 0:
                return "—"
            return f"{mins}m" if mins < 60 else f"{mins // 60}h {mins % 60}m"
        except Exception:
            return "—"

    if closed:
        rows = ""
        for rr in closed:
            coin = str(rr.get("coin", "")).replace("USDT", "")
            typ = str(rr.get("type", "") or "")
            strat = str(rr.get("strategy", "") or "")
            tag = ("🚀 gainer" if typ.startswith("gainer") else
                   "⚡ special" if typ.startswith("special") else (strat or typ))
            when = str(rr.get("close_time", ""))
            side = str(rr.get("side", "") or "").upper()
            side_html = (f'<span style="color:var(--dash-positive);font-weight:600">▲ LONG</span>' if side == "LONG"
                         else f'<span style="color:var(--dash-negative);font-weight:600">▼ SHORT</span>' if side == "SHORT"
                         else "—")
            reason = str(rr.get("exit_reason", "") or "—")
            held = _held(rr.get("open_time", ""), rr.get("close_time", ""))
            margin, pnl, pct = _num(rr.get("margin_usdt")), _num(rr.get("pnl_usdt")), _num(rr.get("pnl_%"))
            margin_txt = f"${margin:,.0f}" if margin else "—"
            if pnl is None:
                pcol, usd = "var(--dash-muted)", "—"
            else:
                pcol = "var(--dash-positive)" if pnl >= 0 else "var(--dash-negative)"
                usd = f"+${pnl:.2f}" if pnl >= 0 else f"−${abs(pnl):.2f}"
            if pct is None:
                ccol, pct_txt = "var(--dash-muted)", "—"
            else:
                ccol = "var(--dash-positive)" if pct >= 0 else "var(--dash-negative)"
                pct_txt = f"{pct:+.1f}%"
            rows += (f'<tr><td class="rsub">{when}</td><td style="font-weight:500">{coin}</td>'
                     f'<td>{side_html}</td><td class="rsub">{tag}</td>'
                     f'<td class="rsub">{reason}</td><td class="rsub">{held}</td><td>{margin_txt}</td>'
                     f'<td style="color:{ccol};font-weight:500">{pct_txt}</td>'
                     f'<td style="color:{pcol};font-weight:500">{usd}</td></tr>')
        st.markdown('<div class="hwrap"><table class="htbl"><thead><tr>'
                    '<th>When</th><th>Coin</th><th>Side</th><th>Type</th><th>Close reason</th>'
                    '<th>Held for</th><th>Margin used</th><th>% on margin</th><th>P/L $ (exchange)</th>'
                    f'</tr></thead><tbody>{rows}</tbody></table></div>', unsafe_allow_html=True)
        st.caption("P/L $ is the ACTUAL realized profit/loss from Binance for that trade; % is on the margin "
                   "used (the trade size). Trades closed before this update may show — for the newer columns.")
    else:
        st.markdown('<div class="sub">No closed trades yet.</div>', unsafe_allow_html=True)

    if err:
        side, _, _ = diagnose_exchange_error(err)
        who = {"binance": "Binance's side (transient)", "keys": "API keys/permissions",
               "unknown": "a connection issue"}.get(side, "a connection issue")
        st.caption(f"(live account data unavailable — cause: {who}. Raw: {str(err)[:160]})")
    st.caption("↻ Auto-refreshes every 10 seconds")


if not can_trade and PIN:
    st.info("Enter your trading PIN in the sidebar to control the bot. Dashboard is view-only until then.")
dashboard()

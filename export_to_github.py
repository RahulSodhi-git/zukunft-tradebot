# -*- coding: utf-8 -*-
"""Manual data push -> the tardebotdata GitHub repo. Triggered by the 'Push all data to GitHub' button
on the Auto Bot page (or run by hand). NON-destructive: it only writes to GitHub, never clears Oracle.

Produces structured JSONL + raw archives:
  trades.jsonl     one rich record per trade (strategy, special/normal, side, pnl, exit_reason, day/session)
  income.jsonl     exchange-accurate P&L events (realized pnl + fees, with tranId)
  trade_history.csv, *_state jsons  copied raw (small)
  recorder_data/*.gz, *.log.gz      big/growing files copied COMPRESSED to keep the repo lean
Validates row-count parity (jsonl lines == csv rows) before pushing.
"""
import gzip
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
REPO = Path.home() / "data_export"
REPO_URL = "https://github.com/RahulSodhi-git/tardebotdata.git"


def sh(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd and str(cwd), capture_output=True, text=True)


def _clean(v):
    return None if (isinstance(v, float) and pd.isna(v)) else v


def build_trades_jsonl():
    """trade_history.csv -> trades.jsonl (rich, structured). Returns (n_csv_rows, n_jsonl_lines)."""
    hist = ROOT / "trade_history.csv"
    out = REPO / "trades.jsonl"
    if not hist.exists():
        out.write_text("", encoding="utf-8")
        return 0, 0
    df = pd.read_csv(hist)
    with open(out, "w", encoding="utf-8") as f:
        for _, r in df.iterrows():
            ct = pd.to_datetime(r.get("close_time"), errors="coerce")
            dow = ct.day_name()[:3] if pd.notna(ct) else None
            session = ("weekend" if ct.weekday() >= 5 else "weekday") if pd.notna(ct) else None
            rec = {
                "open_time": _clean(r.get("open_time")), "close_time": _clean(r.get("close_time")),
                "coin": _clean(r.get("coin")), "type": _clean(r.get("type")), "side": _clean(r.get("side")),
                "strategy": _clean(r.get("strategy")), "timeframe": _clean(r.get("timeframe")),
                "leverage": _clean(r.get("leverage")), "confirmations": _clean(r.get("confirmations")),
                "entry": _clean(r.get("entry")), "exit": _clean(r.get("exit")),
                "margin_usdt": _clean(r.get("margin_usdt")), "price_move_pct": _clean(r.get("price_move_%")),
                "pnl_pct": _clean(r.get("pnl_%")), "pnl_usdt": _clean(r.get("pnl_usdt")),
                "exit_reason": _clean(r.get("exit_reason")),
                "day_of_week": dow, "session": session,
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    lines = sum(1 for _ in open(out, encoding="utf-8"))
    return len(df), lines


def build_income_jsonl():
    """Binance income (45d) -> income.jsonl. Returns row count (0 if unreachable)."""
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        from trader.client import BinanceTrader
        t = BinanceTrader()
        cur = int((time.time() - 45 * 86400) * 1000)
        raw = []
        for _ in range(20):
            b = t.fut.futures_income_history(startTime=cur, limit=1000)
            if not b:
                break
            raw += b
            if len(b) < 1000:
                break
            cur = int(b[-1]["time"]) + 1
        with open(REPO / "income.jsonl", "w", encoding="utf-8") as f:
            for x in raw:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        return len(raw)
    except Exception as e:
        print("income export skipped:", e)
        return 0


def copy_archives():
    (REPO / "recorder_data").mkdir(exist_ok=True)
    for name in ("trade_history.csv", "bot_state.json", "recommendations.json", "special_tp_lock.json"):
        src = ROOT / name
        if src.exists():
            shutil.copy2(src, REPO / name)                      # small -> raw
    for name in ("activity.log", "bot.log"):                    # big text -> gzip
        src = ROOT / name
        if src.exists():
            with open(src, "rb") as fi, gzip.open(REPO / (name + ".gz"), "wb") as fo:
                shutil.copyfileobj(fi, fo)
    data = ROOT / "data"
    if data.exists():
        for p in data.glob("*.csv"):                            # big recorder csv -> gzip
            with open(p, "rb") as fi, gzip.open(REPO / "recorder_data" / (p.name + ".gz"), "wb") as fo:
                shutil.copyfileobj(fi, fo)
        for p in data.glob("*.json"):
            shutil.copy2(p, REPO / "recorder_data" / p.name)


def main():
    # 1) sync local clone to the remote (create if missing)
    if not (REPO / ".git").exists():
        r = sh(["git", "clone", REPO_URL, str(REPO)])
        if r.returncode != 0:
            print("clone failed:", r.stderr[-400:]); sys.exit(1)
    else:
        sh(["git", "fetch", "origin", "main"], cwd=REPO)
        sh(["git", "reset", "--hard", "origin/main"], cwd=REPO)
    sh(["git", "config", "user.name", "Rahul Sodhi"], cwd=REPO)
    sh(["git", "config", "user.email", "rsodhi211@gmail.com"], cwd=REPO)

    # 2) build structured + raw archives
    n_csv, n_jsonl = build_trades_jsonl()
    if n_csv != n_jsonl:
        print(f"ABORT: trades row mismatch (csv {n_csv} != jsonl {n_jsonl})"); sys.exit(1)
    n_income = build_income_jsonl()
    copy_archives()

    # 3) commit + push
    sh(["git", "add", "-A"], cwd=REPO)
    stamp = time.strftime("%Y-%m-%d %H:%M")
    c = sh(["git", "commit", "-m", f"Manual data push: {n_csv} trades, {n_income} income rows ({stamp})"], cwd=REPO)
    if "nothing to commit" in (c.stdout + c.stderr):
        print(f"No changes since last push. ({n_csv} trades in JSONL)"); return
    p = sh(["git", "push", "origin", "main"], cwd=REPO)
    if p.returncode != 0:
        print("PUSH FAILED:", (p.stderr or p.stdout)[-400:]); sys.exit(1)
    print(f"PUSHED to tardebotdata: {n_csv} trades -> trades.jsonl (row-parity OK), {n_income} income rows.")


if __name__ == "__main__":
    main()

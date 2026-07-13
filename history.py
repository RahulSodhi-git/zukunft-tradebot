"""Append a full record of every completed trade to trade_history.csv (for later analysis)."""
import csv
import os

HIST_FILE = os.path.join(os.path.dirname(__file__), "trade_history.csv")

COLUMNS = ["open_time", "close_time", "coin", "side", "type", "strategy", "timeframe",
           "leverage", "confirmations", "expected_return_%", "entry", "exit",
           "price_move_%", "pnl_%", "exit_reason"]


def record(row):
    exists = os.path.exists(HIST_FILE)
    with open(HIST_FILE, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        if not exists:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in COLUMNS})

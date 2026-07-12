# TradeBot — Half 1: Strategy Analyzer

A simple, clean web app that backtests trading strategies on real Binance data and
shows **which strategy gives the best profit chance (win rate %)**.

- ✅ Uses **public** market data only — **no API key, no trading, no risk**.
- ✅ Analysis only. (Half 2 = execution, built separately.)

## Setup (one time)

```powershell
cd C:\Users\rsodh\PycharmProjects\tradebot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Run

```powershell
streamlit run app.py
```

A browser tab opens. Pick a coin + timeframe, press **Run Backtest**, and read the results.

## What each file does

| File | Job |
|------|-----|
| `app.py` | The web UI + results page |
| `data.py` | Fetches candles from Binance public API |
| `strategies.py` | The strategies (EMA, RSI, MACD, Bollinger, Buy & Hold) |
| `backtest.py` | Runs each strategy on history, computes win rate / return / drawdown |

## Strategies included

- **EMA Crossover (20/50)** — trend following
- **RSI (30/70)** — buy oversold, sell overbought
- **MACD (12/26/9)** — momentum crossover
- **Bollinger Bands (20,2)** — mean reversion
- **Buy & Hold** — baseline to compare against

> ⚠️ Backtests show past performance only. Not financial advice.

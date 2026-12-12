# Vivek Tradebot — Complete Manual & Developer Guide

A hands-off crypto **futures** auto-trading bot for Binance (USD-M perpetuals). It runs 24/7,
scans the market, opens/manages/closes trades on its own, and shows everything on a live web
dashboard. This document explains **how it works, how it's built, and how to run & extend it.**

> **Money safety:** the bot is designed to run on **Binance TESTNET** (fake money) via a flag in
> `.env`. Flipping to live money is a one-line change — understand every section below first.

---

## 1. What the bot does (in one picture)

```
                 ┌─────────────────────────────────────────────┐
   Binance       │            THE BOT (bot.py, loop)           │      Binance
   market data   │                                             │      (your account)
  (prices, OI) ─▶│  every 120s:                                │──▶ places / closes orders
                 │   1. manage open positions (stops, ladders) │
                 │   2. look for SPECIAL trades (momentum)      │
                 │   3. look for NORMAL trades (strategies)     │
                 │  every 1s (between scans):                   │
                 │   watch open trades → enforce stops/targets  │
                 └─────────────────────────────────────────────┘
                        │                          ▲
                        ▼                          │
              bot_state.json / logs      Streamlit dashboard (you watch & control)
```

The bot runs **two kinds of trades at once**, from one pool of capital:

| Type | What triggers it | Slots | Leverage | Style |
|---|---|---|---|---|
| **Special** | A volume spike + momentum + rising open interest | 3 | 5–7× (auto) | Fast momentum bets |
| **Normal** | A technical strategy (EMA, MACD, Supertrend…) backtests well | 7 | 1–5× (auto) | Slower trend trades |

Total = **10 concurrent positions** (`max_concurrent_positions`). Specials are funded **first**.

---

## 2. Quick start (clone & run locally)

```bash
git clone https://github.com/RahulSodhi-git/tradebot.git
cd tradebot
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file (never commit it):
```
USE_TESTNET=true
DRY_RUN=false
BINANCE_API_KEY_FUT_TEST=your_testnet_key
BINANCE_API_SECRET_FUT_TEST=your_testnet_secret
COINALYZE_KEY=optional_for_liquidation_data
BOT_UI_PIN=1234                # protects the dashboard Start/Stop buttons
```

Run the pieces:
```bash
streamlit run app.py           # the dashboard (home + Auto Bot + Analysis + Data Collector pages)
python bot.py auto 1000        # the trading loop ("auto" mode, 1000 = capital hint; real base = wallet)
python recorder.py             # optional: background OI + liquidation data collector
```

On the dashboard's **🤖 Auto Bot** page, enter your PIN and press **▶ Start**.

---

## 3. Repository structure (file by file)

**Core trading**
| File | Role |
|---|---|
| `bot.py` | The brain. The main loop, special + normal trade logic, position management, stops, ladders, cooldowns. Start it with `python bot.py auto <capital>`. |
| `trader/client.py` | The only place that talks to Binance. Orders, sizing, leverage, positions, OI check, income history. |
| `trader/guards.py` | Pre-trade safety checks (max leverage, allowed symbols, optional per-trade $ cap). |
| `trader/settings.py` | Loads `.env` (keys + `USE_TESTNET` + `DRY_RUN`). |

**Strategy & analysis**
| File | Role |
|---|---|
| `autobot.py` | The **normal-trade scanner**: backtests every strategy across many coins/timeframes and ranks the best setups right now (`scan_and_rank`). |
| `strategies.py` | The strategy functions (EMA, MACD, Supertrend, RSI, Awesome Oscillator, Parabolic SAR, Momentum, TRIX, Williams %R, Price-vs-200-EMA…) in a `STRATEGIES` dict. |
| `indicators.py` | Technical indicators (ADX, etc.). |
| `signals.py` | Signal helpers, auto-leverage logic. |
| `backtest.py` | The backtest engine (`run`) used by the scanner and the home page. |
| `data.py` | Fetches market data (klines, open interest, 24h volumes) from Binance `fapi`. **Note: uses mainnet data even on testnet**, because testnet has no real liquidity. |
| `news.py` | News-sentiment signals (currently disabled). |

**Dashboard (Streamlit)**
| File | Role |
|---|---|
| `app.py` | Home page — backtest any strategy on real data. |
| `pages/1_🤖_Auto_Bot.py` | Live control panel — status, open positions, suggestions, activity feed, Start/Stop, capital setting, "Push all data to GitHub" button. |
| `pages/2_📊_Analysis.py` | Results — daily P&L, win rate, closed trades, per-strategy performance. **All money numbers come straight from Binance.** |
| `pages/3_📈_Data_Collector.py` | View the recorder's OI + liquidation data. |

**Data collection & config**
| File | Role |
|---|---|
| `recorder.py` | Background service: records open-interest history + liquidations for the top coins (for analysis). |
| `risk_rules.json` | **All settings/rules** live here (see §7). The bot re-reads it every loop — no restart needed to change a value. |
| `export_to_github.py` | Exports all trade data to the `tardebotdata` repo as JSONL (run by the dashboard button). |

**Runtime files (auto-created, git-ignored — never commit)**
`bot_state.json` (open positions) · `trade_history.csv` (closed trades) · `activity.log` / `bot.log`
(diary/logs) · `ui_settings.json` (dashboard settings incl. capital) · `recommendations.json`
(latest scan) · `special_tp_lock.json` (24h TP lockouts) · `data/` (recorder output).

---

## 4. How the bot thinks — the main loop

Everything happens inside `run_auto()` in `bot.py`. One cycle:

1. **Read rules** fresh from `risk_rules.json`.
2. **Compute capital** — your allocated slice (compounds) or the full wallet.
3. **Manage every open position** — call `step()` per coin (advance stops, ladders, trailing).
4. **Orphan sweep** — close any exchange position the bot isn't tracking.
5. **SPECIAL trades first** — `_do_special_trades()` fills up to 3 special slots.
6. **NORMAL trades next** — `scan_and_rank()` ranks setups; fill up to 7 normal slots (subject to a
   5-min rest after a close and a batch limit).
7. **Fast-watch loop** — until the next cycle (default 120s), check open positions **every 1 second**
   to enforce stops/targets even between scans.

**Key cadences** (`risk_rules.json`): new-trade scan every `check_interval_seconds` (120s); open-trade
watch every `watch_interval_seconds` (1s).

---

## 5. Trade types in detail

### 5.1 SPECIAL trades (momentum / volume-spike)

A coin must pass **every** gate below, in order:

1. **Candidate** — it's a top-25 mover with 24h volume ≥ `special_min_volume` ($50M) **and** its last
   closed **1-hour** candle shows a **volume spike ≥ `special_vol_spike` (2×)** vs the prior 5 candles.
   Direction = sign of the last ~3h momentum (up→LONG, down→SHORT).
2. **Liquidity** — live 24h volume ≥ $50M (thin coins slip on stops).
3. **Genuine crypto perp** — not a tokenized stock/metal/index.
4. **Not excluded** — not in `exclude_symbols` (majors, metals, stocks).
5. **Not banned** — fewer than `losses_before_ban` (2) losses in `loss_ban_hours` (24h).
6. **Not on cooldown** — 30 min normally; **6h after a winning close** (`reentry_after_win_hours`).
7. **Not TP-locked** — didn't book a +100% special TP in the last `special_tp_cooldown_hours` (24h).
8. **Tradable on this exchange** — the coin exists & is `TRADING` on the connected exchange.
9. **OI-rising gate** — open interest up ≥ `oi_gate_pct` (2%) over `oi_gate_lookback_min` (45 min).
   If OI data can't be fetched → **fail-closed** (skip, no trade).

If it passes: size = 10% of capital, auto **5–7×** leverage (calm coin → 7×, jumpy → 5×), a **−20% margin
hard stop**, **+100% margin take-profit**, and a **laddered trailing stop**:

```
peak +25% → stop moves to break-even
peak +50% → stop moves to +25%
peak +75% → stop moves to +50%
```
Max hold `special_runner_max_hold_hours` (72h).

### 5.2 NORMAL trades (strategy-based)

1. **Scan** — `scan_and_rank()` backtests all strategies across liquid coins on the **4h** timeframe
   (1d used only as a higher-timeframe trend filter), scores each by net profit × reliability × win rate,
   and returns the best-ranked coins.
2. **Gates** — trend strength `ADX ≥ min_adx` (30), at least `min_confirmations` (3) agreeing strategies,
   the coin is tradable on this exchange, not excluded, and **OI is rising** (same 2%/45min gate, since
   `normal_require_oi_rising: true`).
3. **Throttles** — at most `max_trades_per_batch` (3) new trades per `open_batch_window_min` (30 min);
   a `rest_after_close_min` (5 min) pause after any normal close; max `max_per_strategy` (2) open per strategy.
4. **Open** — size = 10% of capital, auto **1–5×** leverage, **−20% margin stop**, trailing stop with a
   break-even clamp.

---

## 6. Core mechanisms every developer must understand

### 6.1 The OI-rising gate — the bot's one proven edge
Before any entry, the bot checks that **open interest rose ≥2% in the last 45 min** — i.e. *new money is
entering* behind the move, not just short-covering. Extensive backtesting showed this is the **only** filter
that reliably separates winners from losers, so it applies to **both** special and normal trades and is
**fail-closed** (no OI data → no trade). In a flat market this correctly blocks almost everything.

### 6.2 Position sizing — dollars → valid quantity
`trader/client.py::_fut_qty` turns "10% margin × leverage" into a coin quantity, then makes it **valid for
the exchange**: capped at the symbol's **max quantity** and floored to its **step size**. (Skipping this was
a real bug — cheap coins were rejected with `-4005`/`-4023`.) It reads limits from the **connected** exchange,
so testnet and live both work correctly.

### 6.3 Tradable-symbols filter
`tradable_symbols()` asks the connected exchange for its `TRADING` symbol list and both trade paths skip
anything not on it. On **testnet** this drops coins that only exist on mainnet (fixing `-1121 Invalid symbol`);
switch to **live** and the same call returns the full catalogue — those coins become tradable automatically,
no code change.

### 6.4 Stops & the −20% floor
No trade may lose more than **20% of its margin**. This is enforced two ways: a **hard stop placed on the
exchange** (protects you if the bot is offline) **and** an **in-loop check every 1 second** (a backstop while
the bot is running). Specials add the profit ladder; normals add a trailing stop.

### 6.5 Capital allocation (compounding slice)
On the dashboard you can set a **Trading Capital** amount. The bot then trades **only that slice**, compounds
it with its own realised P&L, and leaves the rest of your wallet untouched. Leave it blank/below the minimum
to trade the **full wallet** (which also compounds). Every %-based rule (10%/trade, stops, slots) is unchanged
— only the *base* the percentages apply to changes.

### 6.6 Leverage
- Special: auto **5–7×** from the coin's recent volatility (`special_leverage_min/max`, calm→max, jumpy→min).
- Normal: auto **1–5×** (`normal_max_leverage`).
- Global ceiling: `max_leverage` (10).

---

## 7. Configuration reference (`risk_rules.json`)

The bot **re-reads this file every loop**, so most changes take effect within ~2 minutes with no restart.

**Global**
- `trading_enabled` — master on/off.
- `max_concurrent_positions` (10) = `regular_slots` (7) + `special_slots` (3).
- `trade_pct_of_capital` (0.10) — fraction of capital per trade.
- `max_leverage` (10), `normal_max_leverage` (5), `stop_loss_pct` (20) — the −20% margin floor.
- `max_usdt_per_trade` (0 = no cap) — optional hard $ ceiling per trade.
- `check_interval_seconds` (120), `watch_interval_seconds` (1).

**The OI gate** (the edge)
- `special_require_oi_rising` / `normal_require_oi_rising` (true), `oi_gate_pct` (2.0),
  `oi_gate_lookback_min` (45), `oi_fail_closed` (true).

**Normal trades**
- `min_adx` (30), `min_confirmations` (3), `max_per_strategy` (2),
  `rest_after_close_min` (5), `max_trades_per_batch` (3), `open_batch_window_min` (30),
  `scan_coin_limit` (0 = scan all liquid coins), `min_trades_for_strategy` (20).

**Special trades**
- `special_enabled` (true), `special_slots` (3), `special_leverage_min/max` (5 / 7),
  `special_vol_spike` (2.0), `special_scan_movers` (25), `special_min_volume` (50,000,000),
  `special_stop_margin_pct` (20), `special_target_margin_pct` (100),
  `special_stop_ladder` ([[25,0],[50,25],[75,50]]), `special_runner_max_hold_hours` (72),
  `special_tp_cooldown_hours` (24).

**Re-entry control**
- `losses_before_ban` (2), `loss_ban_hours` (24), `reentry_cooldown_min` (30),
  `reentry_after_win_hours` (6).

**Exclusions**
- `exclude_symbols` — majors (BTC/ETH/…), metals (XAU/PAXG/XAUT…), tokenized stocks (TSLA/NVDA/…).

> To revert to "pre-OI-gate" behaviour, set the `*_require_oi_rising` flags to false (see the `_note`
> fields in the file — they document how to reverse each major change).

---

## 8. The dashboard

- **🤖 Auto Bot** — running status, open positions (with live P&L, stop ladder, time open), the bot's latest
  scan suggestions, a plain-English activity feed, **Start/Stop** (PIN-protected), the **Trading Capital**
  setting, and a **"⬇️ Push all data to GitHub"** button (exports everything to the data repo).
- **📊 Analysis** — daily results, cumulative P&L, **30-day win rate & closed-trade count**, and per-strategy
  performance. Every dollar figure is read **directly from Binance** (the bot never self-reports P&L). Data is
  shown from a configurable fresh-start date so a reset gives a clean page.
- **📈 Data Collector** — the recorder's open-interest & liquidation history.

---

## 9. Data & analysis

- **`recorder.py`** continuously logs open-interest and liquidation data for the top coins into `data/`.
- **`export_to_github.py`** (the dashboard button) writes structured **JSONL** to the separate
  **`tardebotdata`** repo:
  - `trades.jsonl` — one rich record per closed trade (coin, type, side, strategy, leverage, entry/exit,
    pnl, exit reason, day-of-week, weekday/weekend).
  - `income.jsonl` — exchange-accurate P&L events (with `tranId`).
  - compressed snapshots of the OI/liquidation data and logs.
  - `archive_pre_reset/` holds frozen pre-reset history.
- This keeps a complete, versioned dataset on GitHub for offline analysis, separate from the bot.

---

## 10. Deployment / CI-CD pipeline

The production bot runs on an **Oracle Cloud VM** as three `systemd` services:
`vivek-bot` (trading), `tradebot` (dashboard :8501), `vivek-recorder` (data).

**Push → auto-deploy:** every push to `main` on GitHub triggers a **GitHub Actions** workflow
(`.github/workflows/deploy.yml`) that SSHes into the VM, pulls the commit, **compile-checks** it, and
restarts the services. A 1-minute `cron` job (`deploy_pull.sh`) is a backup that does the same.

**Safety in the pipeline:**
- If a commit has a Python syntax error, the compile-check **blocks the restart** — old code keeps running.
- The bot service uses `try-restart` — a deploy **never auto-starts a bot you deliberately stopped**.
- Runtime files (`.env`, positions, history, logs) are git-ignored, so deploys never touch your data or keys.

**Rule of thumb:** GitHub `main` is the single source of truth. **Edit → commit → push.** Don't hand-edit the
server — the next deploy resets it to match GitHub.

---

## 11. Safety features (summary)
- **−20% margin floor** on every trade (exchange stop + 1-second in-loop backstop).
- **Isolated margin** per position — one bad trade can't drain the wallet.
- **Fail-closed OI gate** — never trades without fresh-money confirmation.
- **Ban / cooldown / TP-lock** — stops re-chasing losers and exhausted climaxes.
- **Orphan sweep** — closes any exchange position the bot isn't tracking.
- **Testnet by default** (`USE_TESTNET=true`) and **`DRY_RUN`** mode for paper simulation.
- **PIN-protected** Start/Stop on the dashboard.

---

## 12. Known behaviors & gotchas (read before extending)
- **Data is mainnet, execution is testnet.** `data.py` reads market data from mainnet `fapi` (testnet has no
  real liquidity), but orders go to whatever `USE_TESTNET` selects. The `tradable_symbols()` filter bridges
  the two so you don't try to trade coins testnet doesn't list.
- **Few trades ≠ a bug.** In flat markets the OI gate correctly blocks almost everything. It is the dominant
  reason for low trade counts; the market, not the rules, drives activity.
- **`-1007` timeouts** from Binance mean "order sent, result unknown" — the orphan sweep cleans up any
  position that opened without being tracked. (A verify-after-timeout hardening is a good future improvement.)
- **Reconstruction backtests overstate edges.** Repeatedly, filters that looked good on synthetic backtests
  failed on the actual trades. Validate any new filter on **real** trades before trusting it.
- **Specials are high-variance by nature.** Winners and losers look identical at entry across volume, momentum,
  extension, and leverage — the OI gate is the only thing that shifts the odds.

---

## 13. Glossary
- **Special trade** — a fast momentum bet on a volume-spiking coin.
- **Normal trade** — a slower trade from a technical strategy that backtests well.
- **OI (open interest)** — total open futures contracts; *rising* OI = new money entering.
- **Margin** — the capital you put behind a leveraged trade. "−20% margin stop" = lose at most 20% of that.
- **Ladder** — moving the stop up in steps as profit grows, to lock in gains.
- **Slot** — one of the 10 concurrent-position openings (7 normal + 3 special).
- **Fail-closed** — when required data is missing, do nothing (the safe default).

---

*Built for Binance USD-M futures. Start on testnet, validate on real trades, and treat every "great"
backtest with suspicion until it proves itself live.*

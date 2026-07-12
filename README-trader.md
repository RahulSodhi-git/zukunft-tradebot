# TradeBot — Half 2: Binance Execution (Spot + Futures)

The AI agent's "hands" — connects to Binance and places real orders through an MCP server.
Half 1 decides *what* to trade; Half 2 *executes* it.

⚠️ **Trades real/fake money. Start on TESTNET. Never commit your `.env`.**

## Files
| File | Job |
|------|-----|
| `.env` | Your secret keys (you create this from `.env.example`) |
| `risk_rules.json` | Hard safety limits (max size, leverage, allowed coins) |
| `trader/client.py` | Talks to Binance (spot + futures) |
| `trader/guards.py` | Blocks unsafe orders in code |
| `mcp_server.py` | The tools the AI agent calls |
| `test_connection.py` | Checks your keys work |

## Setup
```powershell
cd C:\Users\rsodh\PycharmProjects\tradebot
.\.venv\Scripts\Activate.ps1
pip install -r requirements-trader.txt
copy .env.example .env       # then open .env and paste your keys
python test_connection.py    # should print your balance + "Connection OK"
```

## Testnet keys (fake money — start here)
- Futures testnet: https://testnet.binancefuture.com  → API Key
- Spot testnet: https://testnet.binance.vision → API Key
Put them in `.env`, keep `USE_TESTNET=true`.

## The AI agent's tools (in `mcp_server.py`)
- `get_price(symbol)` — read price
- `account_balance()` — read balances
- `list_positions()` — open futures positions + PnL
- `spot_trade(symbol, side, usdt_amount)` — spot BUY/SELL
- `open_futures(symbol, side, usdt_amount, leverage)` — long/short with leverage
- `close_futures(symbol)` — close a position

## Safety
- `USE_TESTNET=true` → fake money. `DRY_RUN=true` → orders only printed, not sent.
- `risk_rules.json` → max USDT/trade, max leverage, allowed coins, kill switch.
- Keys live only in `.env` (gitignored). Withdrawals must stay OFF on the key.

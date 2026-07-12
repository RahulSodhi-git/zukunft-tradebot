"""Load config from the .env file. Keys never live in code."""
import os
from pathlib import Path
from dotenv import load_dotenv

# Load tradebot/.env by absolute path, so it works no matter the launch directory
# (important when an MCP host like Claude Desktop starts this server).
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

USE_TESTNET = os.getenv("USE_TESTNET", "true").lower() == "true"
DRY_RUN = os.getenv("DRY_RUN", "false").lower() == "true"

# Live keys (one key = both spot + futures on real Binance)
_LIVE_KEY = os.getenv("BINANCE_API_KEY", "")
_LIVE_SECRET = os.getenv("BINANCE_API_SECRET", "")

# On testnet, spot & futures are separate systems with separate keys.
if USE_TESTNET:
    SPOT_KEY = os.getenv("BINANCE_API_KEY_SPOT_TEST", "")
    SPOT_SECRET = os.getenv("BINANCE_API_SECRET_SPOT_TEST", "")
    FUT_KEY = os.getenv("BINANCE_API_KEY_FUT_TEST", "")
    FUT_SECRET = os.getenv("BINANCE_API_SECRET_FUT_TEST", "")
else:
    SPOT_KEY = FUT_KEY = _LIVE_KEY
    SPOT_SECRET = FUT_SECRET = _LIVE_SECRET

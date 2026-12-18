

import json
import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pyotp
import requests
from SmartApi import SmartConnect


# ============================================================
# ANGEL ONE CREDENTIALS
# Set these as environment variables in your terminal.
# ============================================================

API_KEY = "AcurxbOr"
CLIENT_ID = "AAcl825463"
PIN = "1019"
TOTP_SECRET = "7VXYSWVGRYJRPPVKDHTSTK3XK4"

if not all([API_KEY, CLIENT_ID, PIN, TOTP_SECRET]):
    raise RuntimeError(
        "Set ANGEL_API_KEY, ANGEL_CLIENT_ID, "
        "ANGEL_PIN and ANGEL_TOTP_SECRET."
    )


# ============================================================
# SETTINGS
# ============================================================

EXCHANGE = "NSE"
INTERVAL = "FIVE_MINUTE"
OUTPUT_FILE = "Nifty_stocks.json"

CHUNK_DAYS = 30
REQUEST_DELAY = 60

RATE_LIMIT_WAIT = 300
MAX_RETRIES = 5

IST = ZoneInfo("Asia/Kolkata")

MASTER_URL = (
    "https://margincalculator.angelone.in/"
    "OpenAPI_File/files/OpenAPIScripMaster.json"
)


# ============================================================
# NIFTY 50 STOCKS
# Symbols must match Angel One's instrument master.
# ============================================================

NIFTY50 = [
    # "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT",
    # "AXISBANK", "BAJAJ-AUTO", "BAJFINANCE", "BAJAJFINSV",
    # "BHARTIARTL", "CIPLA",# "COALINDIA",  
    # "DRREDDY", "EICHERMOT", "ETERNAL", "GRASIM", 
    # "HCLTECH", "HDFCBANK", "HDFCLIFE", "HEROMOTOCO", 
    # "HINDALCO", "HINDUNILVR","ICICIBANK", "INDUSINDBK", "INFY", "ITC", "JIOFIN","JSWSTEEL", "KOTAKBANK", 
     "LT",  
    "M&M", "MARUTI",
    "NESTLEIND", "NTPC", "ONGC", "POWERGRID", "RELIANCE",
    "SBILIFE", "SBIN", "SHRIRAMFIN", "SUNPHARMA", "TATACONSUM",
    "TATASTEEL", "TCS", "TECHM", "TITAN", "TRENT",
    "ULTRACEMCO", "WIPRO", "TMPV"
]


# ============================================================
# DATE RANGE: LAST YEAR
# ============================================================

END_DATE = datetime.now(IST).replace(tzinfo=None)
START_DATE = END_DATE - timedelta(days=365)


# ============================================================
# DOWNLOAD INSTRUMENT MASTER
# ============================================================

def download_master():
    print("Downloading Angel One instrument master...")

    response = requests.get(MASTER_URL, timeout=60)
    response.raise_for_status()

    master = response.json()

    if not isinstance(master, list):
        raise RuntimeError("Invalid instrument master response.")

    print("Instrument records:", len(master))
    return master


def find_stock_tokens(master):
    tokens = {}

    for item in master:
        symbol = item.get("symbol", "")
        segment = item.get("exch_seg", "")
        instrument_type = item.get("instrumenttype", "")

        if (
            segment == "NSE"
            and symbol.endswith("-EQ")
            and instrument_type in ("", "AMXIDX")
        ):
            base_symbol = symbol[:-3]

            if base_symbol in NIFTY50:
                tokens[base_symbol] = {
                    "symbol": symbol,
                    "token": str(item["token"])
                }

    missing = sorted(set(NIFTY50) - set(tokens))

    if missing:
        print("WARNING: Tokens not found:", missing)

    return tokens


# ============================================================
# LOGIN
# ============================================================

print("=" * 70)
print("ANGEL ONE LOGIN")
print("=" * 70)

smart_api = SmartConnect(api_key=API_KEY)

totp = pyotp.TOTP(TOTP_SECRET).now()

login = smart_api.generateSession(
    CLIENT_ID,
    PIN,
    totp
)

if not login or login.get("status") is not True:
    raise RuntimeError(f"Angel One login failed: {login}")

print("Login successful!")


# ============================================================
# LOAD EXISTING OUTPUT
# Structure:
# {
#   "RELIANCE-EQ": [
#       {"time": "...", "open": ..., ...}
#   ]
# }
# ============================================================

if os.path.exists(OUTPUT_FILE):
    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            saved_data = json.load(f)

        if not isinstance(saved_data, dict):
            saved_data = {}

    except (json.JSONDecodeError, OSError):
        saved_data = {}
else:
    saved_data = {}


def save_data():
    temp_file = OUTPUT_FILE + ".tmp"

    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(saved_data, f, indent=4)

    os.replace(temp_file, OUTPUT_FILE)


# ============================================================
# DOWNLOAD ONE CHUNK
# ============================================================

def download_chunk(symbol_token, start, end):

    params = {
        "exchange": EXCHANGE,
        "symboltoken": symbol_token,
        "interval": INTERVAL,
        "fromdate": start.strftime("%Y-%m-%d %H:%M"),
        "todate": end.strftime("%Y-%m-%d %H:%M")
    }

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            print(
                f"Request {attempt}/{MAX_RETRIES}: "
                f"{params['fromdate']} to {params['todate']}"
            )

            response = smart_api.getCandleData(params)

            if response and response.get("status") is True:
                return response.get("data") or []

            message = str(
                (response or {}).get("message", "")
            ).lower()

            error_code = str(
                (response or {}).get("errorcode", "")
            )

            print("API response:", response)

            if (
                "rate" in message
                or "too many" in message
                or "exceed" in message
                or error_code == "AB1021"
            ):
                wait = RATE_LIMIT_WAIT * attempt
                print(f"Rate limit. Waiting {wait} seconds...")
                time.sleep(wait)
            else:
                time.sleep(20)

        except Exception as exc:
            print("Request error:", exc)

            text = str(exc).lower()

            if any(word in text for word in
                   ("rate", "too many", "exceed", "ab1021")):
                time.sleep(RATE_LIMIT_WAIT * attempt)
            else:
                time.sleep(20)

    # Stop this chunk instead of silently skipping missing data.
    return None


# ============================================================
# CONVERT ANGEL ONE CANDLES
# ============================================================

def convert_candle(candle):
    dt = datetime.fromisoformat(
        str(candle[0]).replace("Z", "+00:00")
    )

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    else:
        dt = dt.astimezone(IST)

    return {
        "time": dt.strftime("%d-%m-%Y %H:%M:%S"),
        "open": float(candle[1]),
        "high": float(candle[2]),
        "low": float(candle[3]),
        "close": float(candle[4]),
        "volume": float(candle[5])
    }


# ============================================================
# DOWNLOAD ALL 50 STOCKS SEQUENTIALLY
# ============================================================

try:
    master = download_master()
    stock_tokens = find_stock_tokens(master)

    total = len(stock_tokens)
    print(f"Stocks found: {total}/{len(NIFTY50)}")

    for stock_number, base_symbol in enumerate(NIFTY50, start=1):

        info = stock_tokens.get(base_symbol)

        if not info:
            print(f"Skipping {base_symbol}: token unavailable")
            continue

        symbol = info["symbol"]
        token = info["token"]

        print("\n" + "=" * 70)
        print(f"[{stock_number}/{len(NIFTY50)}] {symbol}")
        print("Token:", token)
        print("=" * 70)

        # Use timestamp as the key to prevent duplicates.
        candle_map = {}

        previous = saved_data.get(symbol, [])

        if isinstance(previous, list):
            for candle in previous:
                if "time" in candle:
                    candle_map[candle["time"]] = candle

        current_start = START_DATE
        stock_failed = False

        while current_start < END_DATE:

            current_end = min(
                current_start + timedelta(days=CHUNK_DAYS),
                END_DATE
            )

            candles = download_chunk(
                token,
                current_start,
                current_end
            )

            if candles is None:
                print(
                    f"Chunk failed for {symbol}. "
                    "Saving progress and moving to next stock."
                )
                stock_failed = True
                save_data()
                break

            for raw_candle in candles:
                try:
                    converted = convert_candle(raw_candle)
                    candle_map[converted["time"]] = converted
                except (IndexError, TypeError, ValueError) as exc:
                    print("Invalid candle:", exc)

            saved_data[symbol] = sorted(
                candle_map.values(),
                key=lambda item: datetime.strptime(
                    item["time"], "%d-%m-%Y %H:%M:%S"
                )
            )

            # Save after every chunk.
            save_data()

            print(
                f"{symbol}: {len(saved_data[symbol])} "
                "unique candles saved"
            )

            current_start = current_end

            if current_start < END_DATE:
                time.sleep(REQUEST_DELAY)

        if not stock_failed:
            print(f"Finished {symbol}")

        save_data()

        # Brief pause before the next stock.
        time.sleep(REQUEST_DELAY)

finally:
    try:
        smart_api.terminateSession(CLIENT_ID)
        print("Angel One session terminated.")
    except Exception as exc:
        print("Logout warning:", exc)

    print("\nDownload process ended.")
    print("Output file:", OUTPUT_FILE)

    for symbol, candles in saved_data.items():
        print(f"{symbol}: {len(candles)} candles")








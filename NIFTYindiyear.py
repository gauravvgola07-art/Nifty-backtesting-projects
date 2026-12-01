
import json
import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pyotp
from SmartApi import SmartConnect


# ============================================================
# ANGEL ONE LOGIN DETAILS
# ============================================================

API_KEY = "Acur****"
CLIENT_ID = "AAcl82****"
PIN = "****"
TOTP_SECRET = "7VXYSWVGRYJ*****DHTSTK3XK4"


# ============================================================
# SETTINGS
# ============================================================

EXCHANGE = "NSE"

# NIFTY 50 INDEX TOKEN
SYMBOL_TOKEN = "99926000"

# SYMBOL = "NIFTY"

INTERVAL = "FIVE_MINUTE"

OUTPUT_FILE = "NIFTY_5MIN_1YEAR.json"

# Angel One historical API:
# Keep each request comfortably below the maximum range.
CHUNK_DAYS = 7

# Wait between successful API calls.
# We intentionally use a conservative value.
REQUEST_DELAY = 300

# Wait after rate-limit error.
RATE_LIMIT_WAIT = 300

# Maximum retries for one request.
MAX_RETRIES = 5

# Timezone
IST = ZoneInfo("Asia/Kolkata")


# ============================================================
# DATE RANGE
# ============================================================

end_date = datetime.now(IST)

start_date = end_date - timedelta(days=365)


# ============================================================
# ANGEL ONE LOGIN
# ============================================================

print("=" * 70)
print("ANGEL ONE LOGIN")
print("=" * 70)

try:

    smart_api = SmartConnect(api_key=API_KEY)

    totp = pyotp.TOTP(TOTP_SECRET).now()

    login_data = smart_api.generateSession(
        CLIENT_ID,
        PIN,
        totp
    )

    if not login_data.get("status"):

        print("LOGIN FAILED")
        print(login_data)

        raise SystemExit

    print("Login successful!")

except Exception as e:

    print("Login error:")
    print(e)

    raise SystemExit


# ============================================================
# LOAD EXISTING DATA
# ============================================================

all_candles = []


if os.path.exists(OUTPUT_FILE):

    print()
    print("Existing file found.")
    print("Loading previous data...")

    try:

        with open(
            OUTPUT_FILE,
            "r",
            encoding="utf-8"
        ) as file:

            all_candles = json.load(file)

        print(
            "Existing candles:",
            len(all_candles)
        )

    except Exception as e:

        print(
            "Could not read existing file:",
            e
        )

        all_candles = []


# ============================================================
# EXISTING DATA DICTIONARY
# ============================================================

existing_data = {}

for candle in all_candles:

    if "time" in candle:

        existing_data[candle["time"]] = candle


# ============================================================
# DOWNLOAD FUNCTION
# ============================================================

def download_chunk(from_date, to_date):

    params = {

        "exchange": EXCHANGE,

        "symboltoken": SYMBOL_TOKEN,

        "interval": INTERVAL,

        "fromdate": from_date.strftime(
            "%Y-%m-%d %H:%M"
        ),

        "todate": to_date.strftime(
            "%Y-%m-%d %H:%M"
        )
    }


    for attempt in range(
        1,
        MAX_RETRIES + 1
    ):

        try:

            print()
            print("-" * 70)

            print(
                "API REQUEST",
                attempt,
                "/",
                MAX_RETRIES
            )

            print(
                "From:",
                params["fromdate"]
            )

            print(
                "To:",
                params["todate"]
            )

            response = smart_api.getCandleData(
                params
            )


            # ------------------------------------------------
            # CHECK RESPONSE
            # ------------------------------------------------

            if response is None:

                print(
                    "Empty response received."
                )

                time.sleep(
                    RATE_LIMIT_WAIT
                )

                continue


            if response.get("status") is not True:

                message = str(
                    response.get(
                        "message",
                        ""
                    )
                ).lower()

                error_code = str(
                    response.get(
                        "errorcode",
                        ""
                    )
                )

                print(
                    "API ERROR:",
                    response
                )


                # --------------------------------------------
                # RATE LIMIT ERROR
                # --------------------------------------------

                if (
                    "rate" in message
                    or
                    "too many" in message
                    or
                    "exceed" in message
                    or
                    error_code == "AB1021"
                ):

                    print()
                    print(
                        "RATE LIMIT ERROR DETECTED."
                    )

                    print(
                        "Waiting",
                        RATE_LIMIT_WAIT,
                        "seconds..."
                    )

                    time.sleep(
                        RATE_LIMIT_WAIT
                    )

                    continue


                # --------------------------------------------
                # OTHER API ERROR
                # --------------------------------------------

                print(
                    "Waiting 20 seconds..."
                )

                time.sleep(20)

                continue


            # ------------------------------------------------
            # GET DATA
            # ------------------------------------------------

            data = response.get(
                "data"
            )

            if not data:

                print(
                    "No candle data received."
                )

                return []


            print(
                "Candles received:",
                len(data)
            )


            return data


        except Exception as e:

            error_text = str(e).lower()

            print()
            print(
                "Exception:",
                e
            )


            # ------------------------------------------------
            # RATE LIMIT / TOO MANY REQUESTS
            # ------------------------------------------------

            if (
                "rate" in error_text
                or
                "too many" in error_text
                or
                "exceed" in error_text
                or
                "ab1021" in error_text
            ):

                print()
                print(
                    "Rate limit detected."
                )

                print(
                    "Waiting",
                    RATE_LIMIT_WAIT,
                    "seconds..."
                )

                time.sleep(
                    RATE_LIMIT_WAIT
                )

            else:

                print(
                    "Waiting 20 seconds..."
                )

                time.sleep(20)


    print()
    print(
        "FAILED AFTER",
        MAX_RETRIES,
        "ATTEMPTS"
    )

    return None


# ============================================================
# DOWNLOAD LOOP
# ============================================================

current_start = start_date

total_api_calls = 0
total_received = 0


print()
print("=" * 70)
print("STARTING NIFTY 5-MINUTE DOWNLOAD")
print("=" * 70)

print(
    "Start:",
    start_date.strftime(
        "%d-%m-%Y %H:%M"
    )
)

print(
    "End:",
    end_date.strftime(
        "%d-%m-%Y %H:%M"
    )
)

print(
    "Chunk:",
    CHUNK_DAYS,
    "days"
)

print(
    "Delay:",
    REQUEST_DELAY,
    "seconds"
)

print("=" * 70)


while current_start < end_date:

    current_end = min(
        current_start + timedelta(
            days=CHUNK_DAYS
        ),
        end_date
    )


    print()
    print()
    print("#" * 70)

    print(
        "DOWNLOADING:",
        current_start.strftime(
            "%d-%m-%Y %H:%M"
        ),
        "TO",
        current_end.strftime(
            "%d-%m-%Y %H:%M"
        )
    )

    print("#" * 70)


    candles = download_chunk(
        current_start,
        current_end
    )

    total_api_calls += 1


    # --------------------------------------------------------
    # REQUEST FAILED
    # --------------------------------------------------------

    if candles is None:

        print()
        print(
            "This chunk failed."
        )

        print(
            "Stopping program safely."
        )

        break


    # --------------------------------------------------------
    # PROCESS CANDLES
    # --------------------------------------------------------

    for candle in candles:

        try:

            # Angel One format:
            #
            # [
            #   timestamp,
            #   open,
            #   high,
            #   low,
            #   close,
            #   volume
            # ]

            candle_time = candle[0]

            open_price = candle[1]
            high_price = candle[2]
            low_price = candle[3]
            close_price = candle[4]
            volume = candle[5]


            # ------------------------------------------------
            # CONVERT TIMESTAMP
            # ------------------------------------------------

            dt = datetime.fromisoformat(
                candle_time.replace(
                    "Z",
                    "+00:00"
                )
            )


            if dt.tzinfo is None:

                dt = dt.replace(
                    tzinfo=IST
                )

            else:

                dt = dt.astimezone(
                    IST
                )


            time_string = dt.strftime(
                "%d-%m-%Y %H:%M:%S"
            )


            obj = {

                "time": time_string,

                "open": float(open_price),

                "high": float(high_price),

                "low": float(low_price),

                "close": float(close_price),

                "volume": float(volume)
            }


            existing_data[
                time_string
            ] = obj


            total_received += 1


        except Exception as e:

            print(
                "Candle processing error:",
                e
            )


    # --------------------------------------------------------
    # SAVE CHECKPOINT AFTER EVERY CHUNK
    # --------------------------------------------------------

    all_candles = list(
        existing_data.values()
    )


    all_candles.sort(
        key=lambda x:
        datetime.strptime(
            x["time"],
            "%d-%m-%Y %H:%M:%S"
        )
    )


    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            all_candles,
            file,
            indent=4
        )


    print()
    print(
        "Checkpoint saved."
    )

    print(
        "Total unique candles:",
        len(all_candles)
    )

    print(
        "API calls:",
        total_api_calls
    )


    # --------------------------------------------------------
    # MOVE TO NEXT CHUNK
    # --------------------------------------------------------

    current_start = current_end


    # --------------------------------------------------------
    # WAIT BEFORE NEXT REQUEST
    # --------------------------------------------------------

    if current_start < end_date:

        print()
        print(
            "Waiting",
            REQUEST_DELAY,
            "seconds before next API call..."
        )

        time.sleep(
            REQUEST_DELAY
        )


# ============================================================
# FINAL CLEANUP
# ============================================================

all_candles = list(
    existing_data.values()
)


all_candles.sort(
    key=lambda x:
    datetime.strptime(
        x["time"],
        "%d-%m-%Y %H:%M:%S"
    )
)


# ============================================================
# FINAL SAVE
# ============================================================

with open(
    OUTPUT_FILE,
    "w",
    encoding="utf-8"
) as file:

    json.dump(
        all_candles,
        file,
        indent=4
    )


# ============================================================
# LOGOUT
# ============================================================

try:

    smart_api.terminateSession(
        CLIENT_ID
    )

    print()
    print(
        "Angel One session terminated."
    )

except Exception as e:

    print(
        "Logout error:",
        e
    )


# ============================================================
# FINAL RESULT
# ============================================================

print()
print("=" * 70)

print(
    "DOWNLOAD COMPLETE!"
)

print("=" * 70)

print(
    "Symbol:",
    SYMBOL_TOKEN
)

print(
    "Interval:",
    INTERVAL
)

print(
    "Total candles:",
    len(all_candles)
)

print(
    "Total API calls:",
    total_api_calls
)

print(
    "File:",
    OUTPUT_FILE
)

print("=" * 70)

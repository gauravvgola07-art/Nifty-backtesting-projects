

# mport json
# import numpy as np
# import pandas as pd

# # ==========================================
# # SETTINGS
# # ==========================================

# FILE = "NIFTY_5MIN_1YEAR.json"
# OUTPUT_FILE = "nifty_ha_bollinger_trades.csv"

# TRADE_MODE = "INTRADAY"  # "INTRADAY" or "BTSTdfh=

# BB_PERIOD = 20
# BB_STD = 2

# # Stop-loss is the open of the last opposite-colour
# # Heikin Ashi candle.
# # Target is the opposite Bollinger Band.
# START_AFTER = 100


# # ==========================================
# # LOAD AND CLEAN DATA
# # ==========================================

# with open(FILE, "r") as f:
#     data = json.load(f)

# df = pd.DataFrame(data)

# df["time"] = pd.to_datetime(
#     df["time"], format="%d-%m-%Y %H:%M:%S"
# )

# df = df.sort_values("time").drop_duplicates(
#     subset="time", keep="last"
# ).reset_index(drop=True)

# for col in ["open", "high", "low", "close", "volume"]:
#     df[col] = pd.to_numeric(df[col], errors="coerce")

# df = df.dropna(
#     subset=["time", "open", "high", "low", "close"]
# ).reset_index(drop=True)

# if len(df) < START_AFTER + 2:
#     raise ValueError("Not enough candle data for this backtest.")

# if TRADE_MODE not in ("INTRADAY", "BTST"):
#     raise ValueError("TRADE_MODE must be INTRADAY or BTST.")


# # ==========================================
# # HEIKIN ASHI
# # ==========================================

# def make_ha(data):
#     ha = data[["open", "high", "low", "close"]].copy()

#     ha["HA_Close"] = (
#         data["open"] + data["high"]
#         + data["low"] + data["close"]
#     ) / 4

#     ha_open = np.full(len(data), np.nan)

#     if len(data):
#         ha_open[0] = (
#             data["open"].iloc[0] + data["close"].iloc[0]
#         ) / 2

#     for j in range(1, len(data)):
#         ha_open[j] = (
#             ha_open[j - 1] + ha["HA_Close"].iloc[j - 1]
#         ) / 2

#     ha["HA_Open"] = ha_open
#     ha["HA_High"] = pd.concat(
#         [data["high"], ha["HA_Open"], ha["HA_Close"]],
#         axis=1
#     ).max(axis=1)

#     ha["HA_Low"] = pd.concat(
#         [data["low"], ha["HA_Open"], ha["HA_Close"]],
#         axis=1
#     ).min(axis=1)

#     ha["HA_Green"] = ha["HA_Close"] > ha["HA_Open"]
#     ha["HA_Red"] = ha["HA_Close"] < ha["HA_Open"]

#     return ha


# ha = make_ha(df)

# for col in [
#     "HA_Open", "HA_Close", "HA_High", "HA_Low",
#     "HA_Green", "HA_Red"
# ]:
#     df[col] = ha[col]


# # ==========================================
# # BOLLINGER BANDS ON INDEX CLOSE
# # ==========================================

# df["BB_Middle"] = df["close"].rolling(BB_PERIOD).mean()

# df["BB_Std"] = df["close"].rolling(BB_PERIOD).std(ddof=0)

# df["BB_Upper"] = df["BB_Middle"] + BB_STD * df["BB_Std"]
# df["BB_Lower"] = df["BB_Middle"] - BB_STD * df["BB_Std"]


# # ==========================================
# # DAILY AND WEEKLY HEIKIN ASHI FILTERS
# # ==========================================
# # Aggregate actual OHLC first, then calculate HA.
# # Use the PREVIOUS completed daily and weekly candle.
# # This avoids using unfinished higher-timeframe candles.

# indexed = df.set_index("time").sort_index()

# daily = indexed.resample("1D").agg({
#     "open": "first",
#     "high": "max",
#     "low": "min",
#     "close": "last"
# }).dropna()

# weekly = indexed.resample("W-FRI").agg({
#     "open": "first",
#     "high": "max",
#     "low": "min",
#     "close": "last"
# }).dropna()

# daily_ha = make_ha(daily)
# weekly_ha = make_ha(weekly)

# daily["HA_Green"] = daily_ha["HA_Green"].values
# daily["HA_Red"] = daily_ha["HA_Red"].values

# weekly["HA_Green"] = weekly_ha["HA_Green"].values
# weekly["HA_Red"] = weekly_ha["HA_Red"].values

# # Map each intraday candle to the previous calendar day's HA.
# # Missing dates remain unavailable rather than being guessed.
# daily["date_key"] = daily.index.date
# daily["prev_daily_green"] = daily["HA_Green"].shift(1)
# daily["prev_daily_red"] = daily["HA_Red"].shift(1)

# daily_map = daily.set_index("date_key")

# df["date_key"] = df["time"].dt.date
# df["Daily_Green"] = df["date_key"].map(
#     daily_map["prev_daily_green"]
# )
# df["Daily_Red"] = df["date_key"].map(
#     daily_map["prev_daily_red"]
# )

# # Map the previous completed weekly HA candle.
# weekly["week_key"] = weekly.index.to_period("W-FRI")
# weekly["prev_weekly_green"] = weekly["HA_Green"].shift(1)
# weekly["prev_weekly_red"] = weekly["HA_Red"].shift(1)

# weekly_map = weekly.set_index("week_key")

# df["week_key"] = df["time"].dt.to_period("W-FRI")
# df["Weekly_Green"] = df["week_key"].map(
#     weekly_map["prev_weekly_green"]
# )
# df["Weekly_Red"] = df["week_key"].map(
#     weekly_map["prev_weekly_red"]
# )


# # ==========================================
# # BACKTEST
# # ==========================================

# trades = []
# position = None

# for i in range(START_AFTER, len(df) - 1):

#     candle = df.iloc[i]
#     next_candle = df.iloc[i + 1]

#     # ======================================
#     # MANAGE OPEN POSITION
#     # ======================================

#     if position is not None:

#         # Intraday trades cannot carry overnight.
#         if (
#     TRADE_MODE == "INTRADAY"
#     and candle["time"].date()
#     != pd.Timestamp(position["Entry Time"]).date()
# ):
#             # Exit at the previous available candle's close.
#             previous = df.iloc[i - 1]
#             exit_price = previous["close"]

#             trades.append({
#                 **position,
#                 "Exit Time": previous["time"],
#                 "Exit": exit_price,
#                 "Result": "DAY_END",
#                 "PnL": (
#                     exit_price - position["Entry"]
#                     if position["Side"] == "LONG"
#                     else position["Entry"] - exit_price
#                 )
#             })

#             position = None

#         else:
#             sl = position["SL"]
#             tp = position["TP"]

#             if position["Side"] == "LONG":
#                 sl_hit = candle["low"] <= sl
#                 tp_hit = candle["high"] >= tp
#             else:
#                 sl_hit = candle["high"] >= sl
#                 tp_hit = candle["low"] <= tp

#             if sl_hit or tp_hit:
#                 # Conservative if both are touched.
#                 if sl_hit:
#                     exit_price = sl
#                     result = "SL"
#                 else:
#                     exit_price = tp
#                     result = "TP"

#                 pnl = (
#                     exit_price - position["Entry"]
#                     if position["Side"] == "LONG"
#                     else position["Entry"] - exit_price
#                 )

#                 trades.append({
#                     **position,
#                     "Exit Time": candle["time"],
#                     "Exit": exit_price,
#                     "Result": result,
#                     "PnL": pnl
#                 })

#                 position = None

#             else:
#                 continue

#         # Do not open a new trade on the same iteration
#         # in which the existing position was closed.
#         continue

#     # ======================================
#     # HIGHER-TIMEFRAME FILTERS
#     # ======================================

#     if pd.isna(candle["Daily_Green"]) or pd.isna(
#         candle["Weekly_Green"]
#     ):
#         continue

#     bullish_filter = (
#         bool(candle["Weekly_Green"])
#         and bool(candle["Daily_Green"])
#     )

#     bearish_filter = (
#         bool(candle["Weekly_Red"])
#         and bool(candle["Daily_Red"])
#     )

#     if not bullish_filter and not bearish_filter:
#         continue

#     if pd.isna(candle["BB_Upper"]) or pd.isna(
#         candle["BB_Lower"]
#     ):
#         continue

#     # ======================================
#     # FIND LAST OPPOSITE-COLOUR HA CANDLE
#     # ======================================

#     previous_red = None
#     previous_green = None

#     for j in range(i - 1, -1, -1):
#         if previous_red is None and bool(df.iloc[j]["HA_Red"]):
#             previous_red = df.iloc[j]

#         if previous_green is None and bool(df.iloc[j]["HA_Green"]):
#             previous_green = df.iloc[j]

#         if previous_red is not None and previous_green is not None:
#             break

#     # ======================================
#     # BULLISH SIGNAL
#     # ======================================
#     # Weekly HA green + daily HA green.
#     # Candle touches lower BB and green HA close
#     # breaks above the last red HA candle's open.

#     bullish_signal = (
#         bullish_filter
#         and previous_red is not None
#         and candle["low"] <= candle["BB_Lower"]
#         and bool(candle["HA_Green"])
#         and candle["HA_Close"] > previous_red["HA_Open"]
#     )

#     # ======================================
#     # BEARISH SIGNAL
#     # ======================================
#     # Weekly HA red + daily HA red.
#     # Candle touches upper BB and red HA close
#     # breaks below the last green HA candle's open.

#     bearish_signal = (
#         bearish_filter
#         and previous_green is not None
#         and candle["high"] >= candle["BB_Upper"]
#         and bool(candle["HA_Red"])
#         and candle["HA_Close"] < previous_green["HA_Open"]
#     )

#     if not bullish_signal and not bearish_signal:
#         continue

#     entry = next_candle["open"]

#     # ======================================
#     # OPEN LONG INDEX-SIGNAL TRADE
#     # ======================================

#     if bullish_signal:

#         sl = previous_red["HA_Open"]
#         tp = candle["BB_Upper"]

#         if sl >= entry or tp <= entry:
#             continue

#         position = {
#             "Side": "LONG",
#             "Signal Type": "LOWER_BB_GREEN_BREAK",
#             "Signal Time": candle["time"],
#             "Entry Time": next_candle["time"],
#             "Entry": entry,
#             "SL": sl,
#             "TP": tp,
#             "Signal Open": candle["open"],
#             "Signal High": candle["high"],
#             "Signal Low": candle["low"],
#             "Signal Close": candle["close"],
#             "HA Open": candle["HA_Open"],
#             "HA Close": candle["HA_Close"],
#             "Previous Red HA Open": previous_red["HA_Open"],
#             "BB Lower": candle["BB_Lower"],
#             "BB Upper": candle["BB_Upper"],
#             "Trade Mode": TRADE_MODE
#         }

#     # ======================================
#     # OPEN SHORT INDEX-SIGNAL TRADE
#     # ======================================

#     elif bearish_signal:

#         sl = previous_green["HA_Open"]
#         tp = candle["BB_Lower"]

#         if sl <= entry or tp >= entry:
#             continue

#         position = {
#             "Side": "SHORT",
#             "Signal Type": "UPPER_BB_RED_BREAK",
#             "Signal Time": candle["time"],
#             "Entry Time": next_candle["time"],
#             "Entry": entry,
#             "SL": sl,
#             "TP": tp,
#             "Signal Open": candle["open"],
#             "Signal High": candle["high"],
#             "Signal Low": candle["low"],
#             "Signal Close": candle["close"],
#             "HA Open": candle["HA_Open"],
#             "HA Close": candle["HA_Close"],
#             "Previous Green HA Open": previous_green["HA_Open"],
#             "BB Lower": candle["BB_Lower"],
#             "BB Upper": candle["BB_Upper"],
#             "Trade Mode": TRADE_MODE
#         }


# # ==========================================
# # CLOSE ANY REMAINING OPEN POSITION
# # ==========================================

# if position is not None:
#     last = df.iloc[-1]

#     exit_price = last["close"]
#     pnl = (
#         exit_price - position["Entry"]
#         if position["Side"] == "LONG"
#         else position["Entry"] - exit_price
#     )

#     trades.append({
#         **position,
#         "Exit Time": last["time"],
#         "Exit": exit_price,
#         "Result": "DATA_END",
#         "PnL": pnl
#     })


# # ==========================================
# # RESULTS AND PERFORMANCE METRICS
# # ==========================================

# results = pd.DataFrame(trades)

# if results.empty:
#     print("No trades found. Check your data and strategy rules.")

# else:
#     results["Risk"] = abs(results["Entry"] - results["SL"])

#     results["R"] = np.where(
#         results["Risk"] > 0,
#         results["PnL"] / results["Risk"],
#         0
#     )

#     results["PnL %"] = results["PnL"] / results["E
# intry"] * 100

#     results["Equity"] = results["PnL"].cumsum()
#     results["Peak"] = results["Equity"].cummax()
#     results["Drawdown"] = results["Equity"] - results["Peak"]

#     wins = results[results["PnL"] > 0]
#     losses = results[results["PnL"] < 0]

#     gross_profit = wins["PnL"].sum()
#     gross_loss = abs(losses["PnL"].sum())

#     profit_factor = (
#         gross_profit / gross_loss
#         if gross_loss > 0
#         else np.inf
#     )

#     print("\n====================================")
#     print(" NIFTY HA + BOLLINGER BACKTEST")
#     print("====================================")
#     print("Trade mode       :", TRADE_MODE)
#     print("Total trades     :", len(results))
#     print("Winning trades   :", len(wins))
#     print("Losing trades    :", len(losses))
#     print("Win rate         :", round(len(wins) / len(results) * 100, 2), "%")
#     print("Gross profit     :", round(gross_profit, 2))
#     print("Gross loss       :", round(gross_loss, 2))
#     print("Net PnL          :", round(results["PnL"].sum(), 2))
#     print("Profit factor    :", round(profit_factor, 2))
#     print("Average R        :", round(results["R"].mean(), 3))
#     print("Total R          :", round(results["R"].sum(), 2))
#     print("Max drawdown     :", round(results["Drawdown"].min(), 2))
#     print("====================================")

#     results.to_csv(OUTPUT_FILE, index=False)
#     print("Trade log saved:", OUTPUT_FILE)
 



import json
import numpy as np
import pandas as pd

# =====================================================
# SETTINGS
# =====================================================

FILE = "NIFTY_15MIN_1YEAR.json"
OUTPUT_FILE = "heikin_ashi_bollinger_backtest.csv"

# Set to "INTRADAY" or "BTST"
TRADE_TYPE = "INTRADAY"

# Bollinger Bands
BB_PERIOD = 20
BB_STD = 2.0

# Risk/reward: risk 1, target 2.5
RR = 2.5

# Number of candles after a band touch during which
# the breakout setup remains valid.
SIGNAL_VALID_CANDLES = 12

# Assumed costs per completed trade in underlying points.
# This is only a placeholder; it is not option brokerage.
COST_POINTS = 0.0


# =====================================================
# LOAD JSON
# =====================================================

with open(FILE, "r") as f:
    data = json.load(f)

df = pd.DataFrame(data)

required = ["time", "open", "high", "low", "close"]

missing = [c for c in required if c not in df.columns]
if missing:
    raise ValueError(f"Missing required columns: {missing}")

df["time"] = pd.to_datetime(
    df["time"],
    format="%d-%m-%Y %H:%M:%S",
    errors="coerce"
)

for col in ["open", "high", "low", "close"]:
    df[col] = pd.to_numeric(df[col], errors="coerce")

if "volume" not in df.columns:
    df["volume"] = 0.0

df["volume"] = pd.to_numeric(df["volume"], errors="coerce")

df = (
    df.dropna(subset=["time", "open", "high", "low", "close"])
      .sort_values("time")
      .drop_duplicates(subset="time", keep="last")
      .reset_index(drop=True)
)

if df.empty:
    raise ValueError("No valid OHLC candles found in the JSON file.")

# Detect the source interval.
interval_minutes = (
    df["time"].diff().dropna().dt.total_seconds().median() / 60
)

print(f"Detected source interval: {interval_minutes:.1f} minutes")

# Convert data to 15-minute candles when needed.
# Appropriate for intraday data that does not cross sessions
# within an individual source candle.
if interval_minutes < 15:
    df = (
        df.set_index("time")
          .resample("15min", origin="start_day")
          .agg({
              "open": "first",
              "high": "max",
              "low": "min",
              "close": "last",
              "volume": "sum"
          })
          .dropna(subset=["open", "high", "low", "close"])
          .reset_index()
    )
elif interval_minutes > 15:
    raise ValueError(
        "Source data is coarser than 15 minutes. "
        "Load 15-minute or finer historical candles."
    )

df = df.sort_values("time").reset_index(drop=True)


# =====================================================
# HEIKIN ASHI
# =====================================================

def heikin_ashi(ohlc):
    ha = pd.DataFrame(index=ohlc.index)

    ha["close"] = (
        ohlc["open"] + ohlc["high"] +
        ohlc["low"] + ohlc["close"]
    ) / 4

    ha_open = np.zeros(len(ohlc))

    if len(ohlc):
        ha_open[0] = (
            ohlc["open"].iloc[0] + ohlc["close"].iloc[0]
        ) / 2

    for i in range(1, len(ohlc)):
        ha_open[i] = (
            ha_open[i - 1] + ha["close"].iloc[i - 1]
        ) / 2

    ha["open"] = ha_open

    ha["high"] = pd.concat(
        [ohlc["high"], ha["open"], ha["close"]], axis=1
    ).max(axis=1)

    ha["low"] = pd.concat(
        [ohlc["low"], ha["open"], ha["close"]], axis=1
    ).min(axis=1)

    return ha


# =====================================================
# WEEKLY AND DAILY FILTERS
# Use only the PREVIOUS COMPLETED higher-timeframe candle
# to avoid look-ahead bias.
# =====================================================

indexed = df.set_index("time")

def completed_period_filter(indexed_df, frequency, prefix):
    bars = indexed_df.resample(
        frequency,
        label="left",
        closed="left"
    ).agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last"
    }).dropna()

    ha = heikin_ashi(bars)

    color = pd.Series(
        np.where(
            ha["close"] > ha["open"], "GREEN",
            np.where(ha["close"] < ha["open"], "RED", "DOJI")
        ),
        index=bars.index
    )

    # Shift one full period so incomplete/current period
    # data cannot influence the trading decision.
    available = color.shift(1)

    # Map the last known completed-period color to each
    # 15-minute candle.
    mapped = available.reindex(
        available.index.union(indexed_df.index)
    ).sort_index().ffill()

    return mapped.reindex(indexed_df.index).rename(prefix)


df["weekly_color"] = completed_period_filter(
    indexed, "W-FRI", "weekly_color"
).to_numpy()

df["daily_color"] = completed_period_filter(
    indexed, "1D", "daily_color"
).to_numpy()


# =====================================================
# 15-MINUTE HEIKIN ASHI
# =====================================================

ha15 = heikin_ashi(df)

df["HA_open"] = ha15["open"]
df["HA_close"] = ha15["close"]

df["HA_color"] = np.where(
    df["HA_close"] > df["HA_open"], "GREEN",
    np.where(df["HA_close"] < df["HA_open"], "RED", "DOJI")
)


# =====================================================
# BOLLINGER BANDS
# =====================================================

df["BB_middle"] = df["close"].rolling(BB_PERIOD).mean()

df["BB_std"] = df["close"].rolling(BB_PERIOD).std(ddof=0)

df["BB_upper"] = df["BB_middle"] + BB_STD * df["BB_std"]

df["BB_lower"] = df["BB_middle"] - BB_STD * df["BB_std"]


# =====================================================
# TRADING SESSION
# NIFTY regular session: 09:15 to 15:30 IST.
# Intraday trades are closed at the final available
# candle of the session.
# =====================================================

df["session_date"] = df["time"].dt.date

df["next_time"] = df["time"].shift(-1)

df["last_session_bar"] = (
    df["session_date"] != df["session_date"].shift(-1)
)

# =====================================================
# BACKTEST
# =====================================================

trades = []
position = None

# Band touch arms a setup; breakout must happen within
# SIGNAL_VALID_CANDLES bars.
bull_touch_index = None
bear_touch_index = None

last_red_open = None
last_red_index = None

last_green_open = None
last_green_index = None

for i in range(BB_PERIOD, len(df) - 1):
    candle = df.iloc[i]
    next_candle = df.iloc[i + 1]

    same_session = (
        candle["session_date"] == next_candle["session_date"]
    )

    # ---------------------------------------------
    # MANAGE OPEN TRADE
    # ---------------------------------------------

    if position is not None:
        exit_price = None
        exit_reason = None

        # Do not carry an intraday trade into the next session.
        if (
            TRADE_TYPE == "INTRADAY"
            and position["entry_date"] != candle["session_date"]
        ):
            exit_price = candle["open"]
            exit_reason = "SESSION_EXIT"

        else:
            if position["side"] == "LONG":
                sl_hit = candle["low"] <= position["sl"]
                tp_hit = candle["high"] >= position["tp"]
            else:
                sl_hit = candle["high"] >= position["sl"]
                tp_hit = candle["low"] <= position["tp"]

            # If both levels are touched in one candle,
            # assume the stop-loss occurs first.
            if sl_hit:
                exit_price = position["sl"]
                exit_reason = "SL"
            elif tp_hit:
                exit_price = position["tp"]
                exit_reason = "TP"

            # Close at the final candle close for intraday mode.
            elif (
                TRADE_TYPE == "INTRADAY"
                and candle["last_session_bar"]
            ):
                exit_price = candle["close"]
                exit_reason = "SESSION_EXIT"

        if exit_price is not None:
            if position["side"] == "LONG":
                gross_pnl = exit_price - position["entry"]
            else:
                gross_pnl = position["entry"] - exit_price

            net_pnl = gross_pnl - COST_POINTS
            risk = abs(position["entry"] - position["sl"])

            trades.append({
                "Signal Time": position["signal_time"],
                "Entry Time": position["entry_time"],
                "Exit Time": candle["time"],
                "Trade Type": TRADE_TYPE,
                "Side": position["side"],
                "Option Signal": position["option_signal"],
                "Weekly HA": position["weekly_color"],
                "Daily HA": position["daily_color"],
                "Signal Open": position["signal_open"],
                "Signal High": position["signal_high"],
                "Signal Low": position["signal_low"],
                "Signal Close": position["signal_close"],
                "Entry": position["entry"],
                "Exit": exit_price,
                "SL": position["sl"],
                "TP": position["tp"],
                "Risk Points": risk,
                "Reward Points": abs(position["tp"] - position["entry"]),
                "Exit Reason": exit_reason,
                "Gross PnL Points": gross_pnl,
                "Net PnL Points": net_pnl,
                "PnL %": (
                    net_pnl / position["entry"] * 100
                    if position["entry"] else 0
                ),
                "R Multiple": (
                    net_pnl / risk if risk else 0
                )
            })

            position = None

        # Do not enter a new trade on a bar used to exit.
        continue

    # ---------------------------------------------
    # UPDATE LAST OPPOSITE-COLOR CANDLE
    # ---------------------------------------------

    if candle["HA_color"] == "RED":
        last_red_open = candle["HA_open"]
        last_red_index = i

    elif candle["HA_color"] == "GREEN":
        last_green_open = candle["HA_open"]
        last_green_index = i

    # ---------------------------------------------
    # EXPIRE OLD BAND-TOUCH SIGNALS
    # ---------------------------------------------

    if (
        bull_touch_index is not None
        and i - bull_touch_index > SIGNAL_VALID_CANDLES
    ):
        bull_touch_index = None

    if (
        bear_touch_index is not None
        and i - bear_touch_index > SIGNAL_VALID_CANDLES
    ):
        bear_touch_index = None

    # ---------------------------------------------
    # CHECK HIGHER-TIMEFRAME TREND
    # ---------------------------------------------

    weekly = candle["weekly_color"]
    daily = candle["daily_color"]

    if weekly == "GREEN" and daily == "GREEN":
        bullish_trend = True
    else:
        bullish_trend = False

    if weekly == "RED" and daily == "RED":
        bearish_trend = True
    else:
        bearish_trend = False

    # Clear setups if their higher-timeframe trend is invalid.
    if not bullish_trend:
        bull_touch_index = None

    if not bearish_trend:
        bear_touch_index = None

    # ---------------------------------------------
    # ARM SETUPS ON BAND TOUCH
    # ---------------------------------------------

    if bullish_trend and candle["low"] <= candle["BB_lower"]:
        bull_touch_index = i

    if bearish_trend and candle["high"] >= candle["BB_upper"]:
        bear_touch_index = i

    # ---------------------------------------------
    # ENTRY SIGNALS
    # ---------------------------------------------

    bullish_breakout = (
        bullish_trend
        and bull_touch_index is not None
        and candle["HA_color"] == "GREEN"
        and last_red_open is not None
        and last_red_index is not None
        and last_red_index < i
        and candle["close"] > last_red_open
        and candle["low"] < candle["close"]
    )

    bearish_breakout = (
        bearish_trend
        and bear_touch_index is not None
        and candle["HA_color"] == "RED"
        and last_green_open is not None
        and last_green_index is not None
        and last_green_index < i
        and candle["close"] < last_green_open
        and candle["high"] > candle["close"]
    )

    if not bullish_breakout and not bearish_breakout:
        continue

    # For intraday mode, don't open a position if the
    # next candle is in a different session.
    if TRADE_TYPE == "INTRADAY" and not same_session:
        continue

    entry = next_candle["open"]

    if bullish_breakout:
        side = "LONG"
        option_signal = "SELL PUT"
        sl = candle["low"]
        signal_type = "BULLISH_BREAKOUT"
        bull_touch_index = None

        if entry <= sl:
            continue

        risk = entry - sl
        tp = entry + RR * risk

    else:
        side = "SHORT"
        option_signal = "SELL CALL"
        sl = candle["high"]
        signal_type = "BEARISH_BREAKOUT"
        bear_touch_index = None

        if entry >= sl:
            continue

        risk = sl - entry
        tp = entry - RR * risk

    position = {
        "side": side,
        "option_signal": option_signal,
        "signal_type": signal_type,
        "signal_time": candle["time"],
        "entry_time": next_candle["time"],
        "entry_date": next_candle["time"].date(),
        "entry": entry,
        "sl": sl,
        "tp": tp,
        "weekly_color": weekly,
        "daily_color": daily,
        "signal_open": candle["open"],
        "signal_high": candle["high"],
        "signal_low": candle["low"],
        "signal_close": candle["close"]
    }

# =====================================================
# CLOSE ANY REMAINING TRADE AT LAST AVAILABLE CLOSE
# =====================================================

if position is not None:
    last = df.iloc[-1]

    if position["side"] == "LONG":
        gross_pnl = last["close"] - position["entry"]
    else:
        gross_pnl = position["entry"] - last["close"]

    net_pnl = gross_pnl - COST_POINTS
    risk = abs(position["entry"] - position["sl"])

    trades.append({
        "Signal Time": position["signal_time"],
        "Entry Time": position["entry_time"],
        "Exit Time": last["time"],
        "Trade Type": TRADE_TYPE,
        "Side": position["side"],
        "Option Signal": position["option_signal"],
        "Weekly HA": position["weekly_color"],
        "Daily HA": position["daily_color"],
        "Signal Open": position["signal_open"],
        "Signal High": position["signal_high"],
        "Signal Low": position["signal_low"],
        "Signal Close": position["signal_close"],
        "Entry": position["entry"],
        "Exit": last["close"],
        "SL": position["sl"],
        "TP": position["tp"],
        "Risk Points": risk,
        "Reward Points": abs(position["tp"] - position["entry"]),
        "Exit Reason": "DATA_END",
        "Gross PnL Points": gross_pnl,
        "Net PnL Points": net_pnl,
        "PnL %": (
            net_pnl / position["entry"] * 100
            if position["entry"] else 0
        ),
        "R Multiple": net_pnl / risk if risk else 0
    })


# =====================================================
# RESULTS AND STATISTICS
# =====================================================

results = pd.DataFrame(trades)

print("\n========================================")
print(" HEIKIN ASHI + BOLLINGER BACKTEST")
print("========================================")
print(f"Trade type: {TRADE_TYPE}")
print(f"Risk/reward: 1:{RR}")

if results.empty:
    print("No trades found for the selected conditions.")

else:
    results.to_csv(OUTPUT_FILE, index=False)

    wins = (results["Net PnL Points"] > 0).sum()
    losses = (results["Net PnL Points"] < 0).sum()
    total = len(results)

    gross_profit = results.loc[
        results["Net PnL Points"] > 0, "Net PnL Points"
    ].sum()

    gross_loss = abs(results.loc[
        results["Net PnL Points"] < 0, "Net PnL Points"
    ].sum())

    profit_factor = (
        gross_profit / gross_loss
        if gross_loss > 0
        else np.inf
    )

    results["Equity"] = results["Net PnL Points"].cumsum()
    results["Peak"] = results["Equity"].cummax()
    results["Drawdown"] = results["Equity"] - results["Peak"]

    max_drawdown = results["Drawdown"].min()

    print(f"Total trades       : {total}")
    print(f"Winners            : {wins}")
    print(f"Losers             : {losses}")
    print(f"Win rate           : {wins / total * 100:.2f}%")
    print(f"Net PnL (points)   : {results['Net PnL Points'].sum():.2f}")
    print(f"Gross profit       : {gross_profit:.2f}")
    print(f"Gross loss         : {gross_loss:.2f}")
    print(
        "Profit factor      : "
        f"{profit_factor:.2f}" if np.isfinite(profit_factor)
        else "Profit factor      : Infinity"
    )
    print(f"Total R            : {results['R Multiple'].sum():.2f}R")
    print(f"Average R          : {results['R Multiple'].mean():.3f}R")
    print(f"Max drawdown       : {max_drawdown:.2f} points")

    print("\nOption signal breakdown:")
    print(results["Option Signal"].value_counts().to_string())

    print(f"\nTrade log saved to: {OUTPUT_FILE}")
    print("Note: PnL is based on underlying index points, not option premiums.")
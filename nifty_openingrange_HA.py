

import json
from pathlib import Path
from datetime import time

import pandas as pd
import numpy as np


# ==================================================
# USER SETTINGS
# ==================================================

INPUT_FILE = "NIFTY_5MIN_1YEAR.json"

OUTPUT_TRADES = "nifty_opening_range_ha_trades.csv"
OUTPUT_SUMMARY = "nifty_opening_range_ha_summary.txt"

SQUARE_OFF_TIME = time(15, 20)

# One trade per day. Set None for unlimited trades.
MAX_TRADES_PER_DAY = 1

ALLOW_BULLISH = True
ALLOW_BEARISH = True


# ==================================================
# LOAD NIFTY JSON DATA
# ==================================================

def load_data():

    path = Path(INPUT_FILE)

    if not path.exists():
        raise FileNotFoundError(
            f"File not found: {path.resolve()}"
        )

    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    # Support wrapped JSON formats
    if isinstance(raw, dict):
        for key in ["data", "candles", "result"]:
            if key in raw and isinstance(raw[key], list):
                raw = raw[key]
                break

    rows = []

    for candle in raw:

        if isinstance(candle, dict):

            keys = {str(k).lower(): k for k in candle}

            def get_value(*names):
                for name in names:
                    if name.lower() in keys:
                        return candle[keys[name.lower()]]
                return None

            timestamp = get_value(
                "time", "timestamp", "date",
                "datetime", "exchange_timestamp"
            )

            o = get_value("open", "o")
            h = get_value("high", "h")
            l = get_value("low", "l")
            c = get_value("close", "c")
            v = get_value("volume", "vol", "v")

        elif isinstance(candle, (list, tuple)) and len(candle) >= 5:

            # Angel One SmartAPI format:
            # [timestamp, open, high, low, close, volume]

            timestamp = candle[0]
            o = candle[1]
            h = candle[2]
            l = candle[3]
            c = candle[4]
            v = candle[5] if len(candle) > 5 else 0

        else:
            continue

        rows.append({
            "timestamp": timestamp,
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": v
        })

    df = pd.DataFrame(rows)

    if df.empty:
        raise ValueError("No candle data found in JSON.")

    # Parse timestamps
    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        errors="coerce",
        dayfirst=True
    )

    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df.dropna(
        subset=["timestamp", "open", "high", "low", "close"],
        inplace=True
    )

    # Convert timezone-aware timestamps to IST
    if df["timestamp"].dt.tz is not None:
        df["timestamp"] = (
            df["timestamp"]
            .dt.tz_convert("Asia/Kolkata")
            .dt.tz_localize(None)
        )

    df.sort_values("timestamp", inplace=True)
    df.drop_duplicates("timestamp", inplace=True)
    df.reset_index(drop=True, inplace=True)

    df["date"] = df["timestamp"].dt.date

    # Validate OHLC
    valid = (
        (df["high"] >= df["low"]) &
        (df["high"] >= df[["open", "close"]].max(axis=1)) &
        (df["low"] <= df[["open", "close"]].min(axis=1))
    )

    df = df.loc[valid].reset_index(drop=True)

    return df


# ==================================================
# HEIKIN ASHI CALCULATION
# ==================================================

def calculate_heikin_ashi(df):

    df = df.copy()

    ha_close = (
        df["open"] +
        df["high"] +
        df["low"] +
        df["close"]
    ) / 4

    ha_open = np.zeros(len(df))

    if len(df) > 0:
        ha_open[0] = (
            df["open"].iloc[0] +
            df["close"].iloc[0]
        ) / 2

    for i in range(1, len(df)):

        ha_open[i] = (
            ha_open[i - 1] +
            ha_close.iloc[i - 1]
        ) / 2

    df["ha_open"] = ha_open
    df["ha_close"] = ha_close

    df["ha_high"] = pd.concat(
        [df["high"], df["ha_open"], df["ha_close"]],
        axis=1
    ).max(axis=1)

    df["ha_low"] = pd.concat(
        [df["low"], df["ha_open"], df["ha_close"]],
        axis=1
    ).min(axis=1)

    return df


# ==================================================
# BACKTEST
# ==================================================

def run_backtest(df):

    trades = []

    for day, day_df in df.groupby("date", sort=True):

        day_df = day_df.sort_values(
            "timestamp"
        ).reset_index(drop=True)

        if len(day_df) < 3:
            continue

        # ------------------------------------------
        # FIRST 5-MIN NORMAL CANDLE
        # ------------------------------------------

        opening_high = float(day_df.iloc[0]["high"])
        opening_low = float(day_df.iloc[0]["low"])

        # Running day levels
        running_high = float(day_df.iloc[0]["high"])
        running_low = float(day_df.iloc[0]["low"])

        position = None
        trades_today = 0

        # Start after opening candle
        for i in range(1, len(day_df)):

            row = day_df.iloc[i]

            current_time = row["timestamp"]
            current_close = float(row["close"])
            ha_close = float(row["ha_close"])

            # --------------------------------------
            # CHECK EXISTING POSITION
            # --------------------------------------

            if position is not None:

                exit_reason = None

                if position["side"] == "LONG":

                    # Bullish stop:
                    # HA close below prior running day low

                    if ha_close < running_low:

                        exit_reason = "HA_CLOSE_BELOW_DAY_LOW"

                elif position["side"] == "SHORT":

                    # Bearish stop:
                    # HA close above prior running day high

                    if ha_close > running_high:

                        exit_reason = "HA_CLOSE_ABOVE_DAY_HIGH"

                # Intraday square-off
                if (
                    exit_reason is None and
                    current_time.time() >= SQUARE_OFF_TIME
                ):

                    exit_reason = "INTRADAY_SQUARE_OFF"

                if exit_reason is not None:

                    exit_price = current_close

                    if position["side"] == "LONG":

                        pnl = (
                            exit_price -
                            position["entry_price"]
                        )

                    else:

                        pnl = (
                            position["entry_price"] -
                            exit_price
                        )

                    trades.append({

                        "date": str(day),

                        "side": position["side"],

                        "signal_time": position["signal_time"],

                        "entry_time": position["entry_time"],

                        "entry_price": position["entry_price"],

                        "exit_time": current_time,

                        "exit_price": exit_price,

                        "opening_high": opening_high,

                        "opening_low": opening_low,

                        "exit_reason": exit_reason,

                        "pnl_points": pnl

                    })

                    position = None

            # --------------------------------------
            # CHECK NEW ENTRY SIGNAL
            # --------------------------------------

            if position is None and i < len(day_df) - 1:

                allowed = (
                    MAX_TRADES_PER_DAY is None or
                    trades_today < MAX_TRADES_PER_DAY
                )

                if allowed and current_time.time() < SQUARE_OFF_TIME:

                    signal = None

                    # BULLISH SIGNAL
                    if (
                        ALLOW_BULLISH and
                        ha_close > opening_high
                    ):

                        signal = "LONG"

                    # BEARISH SIGNAL
                    elif (
                        ALLOW_BEARISH and
                        ha_close < opening_low
                    ):

                        signal = "SHORT"

                    if signal is not None:

                        next_candle = day_df.iloc[i + 1]

                        # Enter at NEXT candle open
                        if (
                            next_candle["timestamp"].time()
                            < SQUARE_OFF_TIME
                        ):

                            position = {

                                "side": signal,

                                "signal_time": current_time,

                                "entry_time": next_candle["timestamp"],

                                "entry_price": float(
                                    next_candle["open"]
                                )

                            }

                            trades_today += 1

            # Update running levels AFTER checking
            # current candle against previous levels.

            running_high = max(
                running_high,
                float(row["high"])
            )

            running_low = min(
                running_low,
                float(row["low"])
            )

        # ------------------------------------------
        # CLOSE OPEN POSITION AT DAY END
        # ------------------------------------------

        if position is not None:

            last = day_df.iloc[-1]

            exit_price = float(last["close"])

            if position["side"] == "LONG":

                pnl = (
                    exit_price -
                    position["entry_price"]
                )

            else:

                pnl = (
                    position["entry_price"] -
                    exit_price
                )

            trades.append({

                "date": str(day),

                "side": position["side"],

                "signal_time": position["signal_time"],

                "entry_time": position["entry_time"],

                "entry_price": position["entry_price"],

                "exit_time": last["timestamp"],

                "exit_price": exit_price,

                "opening_high": opening_high,

                "opening_low": opening_low,

                "exit_reason": "END_OF_DAY_DATA",

                "pnl_points": pnl

            })

    return pd.DataFrame(trades)


# ==================================================
# RESULTS AND PERFORMANCE
# ==================================================

def show_results(trades):

    if trades.empty:

        print("\nNo trades generated.")

        return

    trades = trades.sort_values(
        "entry_time"
    ).reset_index(drop=True)

    trades["cumulative_pnl"] = (
        trades["pnl_points"].cumsum()
    )

    trades["running_peak"] = (
        trades["cumulative_pnl"].cummax()
    )

    trades["drawdown"] = (
        trades["running_peak"] -
        trades["cumulative_pnl"]
    )

    total_trades = len(trades)

    wins = int(
        (trades["pnl_points"] > 0).sum()
    )

    losses = int(
        (trades["pnl_points"] < 0).sum()
    )

    win_rate = wins / total_trades * 100

    total_pnl = trades["pnl_points"].sum()

    average_pnl = trades["pnl_points"].mean()

    gross_profit = trades.loc[
        trades["pnl_points"] > 0,
        "pnl_points"
    ].sum()

    gross_loss = abs(
        trades.loc[
            trades["pnl_points"] < 0,
            "pnl_points"
        ].sum()
    )

    profit_factor = (
        gross_profit / gross_loss
        if gross_loss > 0 else float("inf")
    )

    max_drawdown = trades["drawdown"].max()

    # Save trade-by-trade report
    trades.to_csv(
        OUTPUT_TRADES,
        index=False
    )

    summary = f"""
========== NIFTY BACKTEST RESULTS ==========

Total Trades       : {total_trades}
Winning Trades     : {wins}
Losing Trades      : {losses}

Win Rate           : {win_rate:.2f}%

Total P&L          : {total_pnl:.2f} NIFTY points

Average P&L        : {average_pnl:.2f} points

Gross Profit       : {gross_profit:.2f} points
Gross Loss         : {gross_loss:.2f} points

Profit Factor      : {profit_factor:.2f}

Maximum Drawdown   : {max_drawdown:.2f} points

============================================

NOTE:
P&L is based on NIFTY underlying index movement.
It is NOT actual options premium P&L.

Brokerage, slippage and taxes are excluded.
"""

    print(summary)

    with open(
        OUTPUT_SUMMARY,
        "w",
        encoding="utf-8"
    ) as f:

        f.write(summary)

    print("Trade report saved:", OUTPUT_TRADES)
    print("Summary saved:", OUTPUT_SUMMARY)


# ==================================================
# MAIN
# ==================================================

def main():

    print("Loading NIFTY historical data...")

    df = load_data()

    print("Total candles:", len(df))

    print(
        "Data period:",
        df["timestamp"].min(),
        "to",
        df["timestamp"].max()
    )

    print("Calculating Heikin-Ashi candles...")

    df = calculate_heikin_ashi(df)

    print("Running backtest...")

    trades = run_backtest(df)

    show_results(trades)


if __name__ == "__main__":

    main()

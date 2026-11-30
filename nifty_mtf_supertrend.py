
import json
import pandas as pd
import numpy as np
from datetime import time

# ============================================================
# NIFTY MULTI-TIMEFRAME HEIKIN ASHI + SUPERTREND BACKTEST
# ============================================================

# ---------------- CONFIGURATION ----------------

INPUT_FILE = "/Users/apple/Documents/algo backtest/NIFTY_5MIN_1YEAR.json"

OUTPUT_TRADES = "nifty_mtf_supertrend_trades.csv"
OUTPUT_SIGNALS = "nifty_mtf_supertrend_signals.csv"
OUTPUT_DAILY = "nifty_mtf_supertrend_daily_pnl.csv"

SUPERTREND_PERIOD = 10
SUPERTREND_MULTIPLIER = 3.0

INITIAL_CAPITAL = 100000  # For reference only
POINT_VALUE = 1           # One NIFTY index point

MARKET_CLOSE = time(15, 30)

# No brokerage/slippage included in index-point results.


# ---------------- LOAD DATA ----------------

def load_data():

    with open(INPUT_FILE, "r") as f:
        raw = json.load(f)

    if isinstance(raw, dict):
        if "data" in raw:
            raw = raw["data"]
        elif "candles" in raw:
            raw = raw["candles"]
        else:
            raise ValueError("Could not find candle data in JSON.")

    df = pd.DataFrame(raw)

    # Handle different timestamp column names
    column_map = {
        c.lower(): c for c in df.columns
    }

    time_column = None

    for name in ["time", "timestamp", "datetime", "date"]:
        if name in column_map:
            time_column = column_map[name]
            break

    if time_column is None:
        raise ValueError("Timestamp column not found.")

    # Handle different OHLC column names
    rename = {}

    for required in ["open", "high", "low", "close"]:
        if required not in column_map:
            raise ValueError(f"Missing column: {required}")

        rename[column_map[required]] = required

    df = df.rename(columns=rename)

    # Parse both DD-MM-YYYY and YYYY-MM-DD formats
    df["datetime"] = pd.to_datetime(
        df[time_column].astype(str),
        format="mixed",
        dayfirst=True,
        errors="coerce"
    )

    # Fallback for timestamps that failed parsing
    missing = df["datetime"].isna()

    if missing.any():
        df.loc[missing, "datetime"] = pd.to_datetime(
            df.loc[missing, time_column].astype(str),
            format="mixed",
            dayfirst=False,
            errors="coerce"
        )

    df = df.dropna(
        subset=["datetime", "open", "high", "low", "close"]
    )

    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(
        subset=["open", "high", "low", "close"]
    )

    df = df.sort_values("datetime")

    df = df.drop_duplicates(
        subset=["datetime"],
        keep="last"
    )

    df = df.reset_index(drop=True)

    df = df[
        (df["datetime"].dt.time >= time(9, 15)) &
        (df["datetime"].dt.time <= MARKET_CLOSE)
    ].copy()

    if df.empty:
        raise ValueError("No valid market candles found.")

    df["trade_date"] = df["datetime"].dt.date

    print("\nData Loaded Successfully")
    print("Total candles:", len(df))
    print("First candle:", df["datetime"].iloc[0])
    print("Last candle:", df["datetime"].iloc[-1])

    return df


# ---------------- HEIKIN ASHI ----------------

def calculate_heikin_ashi(df):

    ha = pd.DataFrame(index=df.index)

    ha["ha_close"] = (
        df["open"] +
        df["high"] +
        df["low"] +
        df["close"]
    ) / 4

    ha_open = np.zeros(len(df))

    if len(df) == 0:
        return ha

    ha_open[0] = (
        df["open"].iloc[0] +
        df["close"].iloc[0]
    ) / 2

    for i in range(1, len(df)):

        ha_open[i] = (
            ha_open[i - 1] +
            ha["ha_close"].iloc[i - 1]
        ) / 2

    ha["ha_open"] = ha_open

    ha["color"] = np.where(
        ha["ha_close"] >= ha["ha_open"],
        "GREEN",
        "RED"
    )

    return ha


# ---------------- DAILY AND WEEKLY FILTERS ----------------

def calculate_mtf_filters(df):

    # Daily normal OHLC candles
    daily = (
        df.set_index("datetime")
        .resample("1D")
        .agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last"
        })
        .dropna()
    )

    daily_ha = calculate_heikin_ashi(daily)

    daily["ha_color"] = daily_ha["color"]

    # Previous completed daily candle
    daily["previous_daily_color"] = (
        daily["ha_color"].shift(1)
    )

    daily_filter = daily[
        "previous_daily_color"
    ].to_dict()

    # Weekly aggregation: Monday to Friday
    weekly = (
        df.set_index("datetime")
        .resample("W-FRI")
        .agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last"
        })
        .dropna()
    )

    weekly_ha = calculate_heikin_ashi(weekly)

    weekly["ha_color"] = weekly_ha["color"]

    # Previous completed weekly candle
    weekly["previous_weekly_color"] = (
        weekly["ha_color"].shift(1)
    )

    weekly_filter = weekly[
        "previous_weekly_color"
    ].to_dict()

    # Map previous daily and weekly colors to each 5m candle
    df["previous_daily_color"] = (
        df["trade_date"].map(daily_filter)
    )

    week_keys = (
        pd.to_datetime(df["datetime"])
        .dt.to_period("W-FRI")
    )

    weekly_filter_period = {
        period: color
        for period, color in zip(
            weekly.index.to_period("W-FRI"),
            weekly["previous_weekly_color"]
        )
    }

    df["previous_weekly_color"] = (
        week_keys.map(weekly_filter_period)
    )

    return df


# ---------------- SUPERTREND ----------------

def calculate_supertrend(df, period=10, multiplier=3.0):

    high = df["high"]
    low = df["low"]
    close = df["close"]

    previous_close = close.shift(1)

    tr = pd.concat([
        high - low,
        (high - previous_close).abs(),
        (low - previous_close).abs()
    ], axis=1).max(axis=1)

    # Wilder ATR
    atr = tr.ewm(
        alpha=1 / period,
        adjust=False,
        min_periods=period
    ).mean()

    hl2 = (high + low) / 2

    basic_upper = hl2 + multiplier * atr
    basic_lower = hl2 - multiplier * atr

    upper = basic_upper.to_numpy().copy()
    lower = basic_lower.to_numpy().copy()

    direction = np.zeros(len(df), dtype=int)
    supertrend = np.full(len(df), np.nan)

    for i in range(len(df)):

        if np.isnan(atr.iloc[i]):
            continue

        if i == 0 or np.isnan(atr.iloc[i - 1]):

            direction[i] = 1
            supertrend[i] = lower[i]
            continue

        # Final upper band
        if (
            basic_upper.iloc[i] < upper[i - 1]
            or close.iloc[i - 1] > upper[i - 1]
        ):
            upper[i] = basic_upper.iloc[i]
        else:
            upper[i] = upper[i - 1]

        # Final lower band
        if (
            basic_lower.iloc[i] > lower[i - 1]
            or close.iloc[i - 1] < lower[i - 1]
        ):
            lower[i] = basic_lower.iloc[i]
        else:
            lower[i] = lower[i - 1]

        previous_direction = direction[i - 1]

        # Trend change
        if (
            previous_direction == -1
            and close.iloc[i] > upper[i]
        ):
            direction[i] = 1

        elif (
            previous_direction == 1
            and close.iloc[i] < lower[i]
        ):
            direction[i] = -1

        else:
            direction[i] = previous_direction

        if direction[i] == 1:
            supertrend[i] = lower[i]
        else:
            supertrend[i] = upper[i]

    df["ATR"] = atr
    df["Supertrend"] = supertrend
    df["ST_Direction"] = direction

    # BUY signal = trend changes from SELL to BUY
    # SELL signal = trend changes from BUY to SELL

    previous_direction = df["ST_Direction"].shift(1)

    df["Signal"] = 0

    df.loc[
        (df["ST_Direction"] == 1) &
        (previous_direction == -1),
        "Signal"
    ] = 1

    df.loc[
        (df["ST_Direction"] == -1) &
        (previous_direction == 1),
        "Signal"
    ] = -1

    return df


# ---------------- BACKTEST ENGINE ----------------

def run_backtest(df):

    trades = []

    position = 0
    #  1 = BUY
    # -1 = SELL
    #  0 = No position

    entry_price = None
    entry_time = None
    entry_type = None

    for i in range(1, len(df)):

        current = df.iloc[i]
        previous = df.iloc[i - 1]

        current_date = current["trade_date"]
        previous_date = previous["trade_date"]

        # Do not carry signals across trading sessions
        if current_date != previous_date:
            continue

        signal = int(previous["Signal"])

        exit_reason = None

        # ---------------- EXIT LOGIC ----------------

        if position == 1 and signal == -1:

            exit_reason = "Opposite Supertrend SELL"

        elif position == -1 and signal == 1:

            exit_reason = "Opposite Supertrend BUY"

        if exit_reason is not None:

            exit_price = float(current["open"])

            if position == 1:
                points = exit_price - entry_price
            else:
                points = entry_price - exit_price

            trades.append({
                "Entry Time": entry_time,
                "Exit Time": current["datetime"],
                "Trade": entry_type,
                "Entry Price": entry_price,
                "Exit Price": exit_price,
                "Points": points * POINT_VALUE,
                "Exit Reason": exit_reason
            })

            position = 0
            entry_price = None
            entry_time = None
            entry_type = None

        # ---------------- ENTRY FILTER ----------------

        daily_color = previous["previous_daily_color"]
        weekly_color = previous["previous_weekly_color"]

        bullish_filter = (
            daily_color == "GREEN" and
            weekly_color == "GREEN"
        )

        bearish_filter = (
            daily_color == "RED" and
            weekly_color == "RED"
        )

        # ---------------- BUY ENTRY ----------------

        if position == 0 and signal == 1 and bullish_filter:

            position = 1
            entry_price = float(current["open"])
            entry_time = current["datetime"]
            entry_type = "BUY"

        # ---------------- SELL ENTRY ----------------

        elif position == 0 and signal == -1 and bearish_filter:

            position = -1
            entry_price = float(current["open"])
            entry_time = current["datetime"]
            entry_type = "SELL"

        # ---------------- INTRADAY SQUARE OFF ----------------

        is_last_candle = (
            i == len(df) - 1 or
            df.iloc[i + 1]["trade_date"] != current_date
        )

        if is_last_candle and position != 0:

            exit_price = float(current["close"])

            if position == 1:
                points = exit_price - entry_price
            else:
                points = entry_price - exit_price

            trades.append({
                "Entry Time": entry_time,
                "Exit Time": current["datetime"],
                "Trade": entry_type,
                "Entry Price": entry_price,
                "Exit Price": exit_price,
                "Points": points * POINT_VALUE,
                "Exit Reason": "Intraday Square Off"
            })

            position = 0
            entry_price = None
            entry_time = None
            entry_type = None

    return pd.DataFrame(trades)


# ---------------- PERFORMANCE REPORT ----------------

def calculate_metrics(trades):

    if trades.empty:

        print("\nNo trades generated.")
        return

    trades["Cumulative Points"] = trades["Points"].cumsum()

    trades["Peak"] = (
        trades["Cumulative Points"].cummax()
    )

    trades["Drawdown"] = (
        trades["Cumulative Points"] - trades["Peak"]
    )

    total_trades = len(trades)

    winning_trades = (
        trades["Points"] > 0
    ).sum()

    losing_trades = (
        trades["Points"] < 0
    ).sum()

    breakeven_trades = (
        trades["Points"] == 0
    ).sum()

    gross_profit = trades.loc[
        trades["Points"] > 0, "Points"
    ].sum()

    gross_loss = abs(
        trades.loc[
            trades["Points"] < 0, "Points"
        ].sum()
    )

    net_points = trades["Points"].sum()

    win_rate = (
        winning_trades / total_trades
    ) * 100

    average_profit = trades["Points"].mean()

    max_drawdown = abs(
        trades["Drawdown"].min()
    )

    profit_factor = (
        gross_profit / gross_loss
        if gross_loss > 0 else np.inf
    )

    # Daily P&L
    trades["Exit Date"] = pd.to_datetime(
        trades["Exit Time"]
    ).dt.date

    daily_pnl = (
        trades.groupby("Exit Date")["Points"]
        .sum()
        .reset_index()
    )

    daily_pnl.to_csv(
        OUTPUT_DAILY,
        index=False
    )

    # Save trades
    trades.to_csv(
        OUTPUT_TRADES,
        index=False
    )

    # ---------------- REPORT ----------------

    print("\n" + "=" * 55)
    print(" NIFTY MTF HEIKIN ASHI + SUPERTREND RESULTS")
    print("=" * 55)

    print(f"Total Trades       : {total_trades}")
    print(f"Winning Trades     : {winning_trades}")
    print(f"Losing Trades      : {losing_trades}")
    print(f"Breakeven Trades   : {breakeven_trades}")

    print("-" * 55)

    print(f"Win Rate           : {win_rate:.2f}%")
    print(f"Gross Profit       : {gross_profit:.2f} points")
    print(f"Gross Loss         : {gross_loss:.2f} points")
    print(f"Net Profit         : {net_points:.2f} points")
    print(f"Average Trade      : {average_profit:.2f} points")
    print(f"Profit Factor      : {profit_factor:.2f}")
    print(f"Maximum Drawdown   : {max_drawdown:.2f} points")

    print("-" * 55)

    print(f"BUY Trades         : {(trades['Trade'] == 'BUY').sum()}")
    print(f"SELL Trades        : {(trades['Trade'] == 'SELL').sum()}")

    print("=" * 55)

    print("\nFiles Generated:")
    print(OUTPUT_TRADES)
    print(OUTPUT_DAILY)


# ---------------- MAIN PROGRAM ----------------

def main():

    print("\nStarting NIFTY MTF Backtest...")

    df = load_data()

    print("\nCalculating Daily and Weekly Heikin Ashi...")

    df = calculate_mtf_filters(df)

    print("\nCalculating 5-minute Supertrend...")

    df = calculate_supertrend(
        df,
        period=SUPERTREND_PERIOD,
        multiplier=SUPERTREND_MULTIPLIER
    )

    print("\nRunning Backtest...")

    trades = run_backtest(df)

    df.to_csv(
        OUTPUT_SIGNALS,
        index=False
    )

    calculate_metrics(trades)

    print("\nBACKTEST COMPLETED SUCCESSFULLY!")


if __name__ == "__main__":
    main()




# nifty identify immediate previous week and day heikinashi candle color ex both color is green only bullish trade taken this is for trend identification

# execution - plot supertrend default supertrend 10,3 executee when supertrend givves buy signal exit when supertrend gives sell signal
# simplify measns take trade on supertrend buy only when weekly and daily are bullish and exit on supertrend sell signal supertrend plotted on 5 min all the candle are in heikin ahi and vice versa
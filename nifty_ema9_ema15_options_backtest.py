import json
from pathlib import Path

import pandas as pd


# ============================================================
# NIFTY EMA 9/15 OPTION-SELLING SIGNAL BACKTEST
# VERSION 1: UNDERLYING INDEX SIGNALS ONLY
# ============================================================

DATA_FILE = Path(
    "/Users/apple/Documents/algo backtest/NIFTY_5MIN_1YEAR.json"
)

OUTPUT_FILE = Path(
    "/Users/apple/Documents/algo backtest/nifty_ema9_ema15_backtest.csv"
)

SUMMARY_FILE = Path(
    "/Users/apple/Documents/algo backtest/nifty_ema9_ema15_summary.txt"
)

# Strategy settings
EMA_FAST = 9
EMA_SLOW = 15

EMA_SQUEEZE_PERCENT = 0.10

PIN_WICK_BODY_RATIO = 2.0
MARUBOZU_MAX_WICK_PERCENT = 10.0

RISK_REWARD = 2.0

ENTRY_START = "09:45"
ENTRY_END = "15:00"
MANDATORY_EXIT = "15:15"

MAX_CONSECUTIVE_DAILY_LOSSES = 2


# ============================================================
# LOAD DATA
# ============================================================

if not DATA_FILE.exists():
    raise FileNotFoundError(
        f"Data file not found: {DATA_FILE}"
    )

with open(DATA_FILE, "r") as file:
    raw_data = json.load(file)

df = pd.DataFrame(raw_data)

required_columns = [
    "time",
    "open",
    "high",
    "low",
    "close",
]

for column in required_columns:
    if column not in df.columns:
        raise ValueError(
            f"Required column missing: {column}"
        )

df["time"] = pd.to_datetime(
    df["time"],
    format="%d-%m-%Y %H:%M:%S",
    errors="raise",
)

for column in ["open", "high", "low", "close"]:
    df[column] = pd.to_numeric(
        df[column],
        errors="raise",
    )

df = df.sort_values("time").reset_index(drop=True)

if df["time"].duplicated().any():
    raise ValueError("Duplicate timestamps found.")

if df[["open", "high", "low", "close"]].isna().any().any():
    raise ValueError("Missing OHLC values found.")

if (
    (df["high"] < df["low"]).any()
    or (df["high"] < df[["open", "close"]].max(axis=1)).any()
    or (df["low"] > df[["open", "close"]].min(axis=1)).any()
):
    raise ValueError("Invalid OHLC candle detected.")


# SmartAPI-style timestamps are treated as candle start times.
# A candle timestamped 09:15 represents the 09:15-09:20 bar.

df["bar_close_time"] = df["time"] + pd.Timedelta(minutes=5)

df["date"] = df["time"].dt.strftime("%d-%m-%Y")
df["clock"] = df["bar_close_time"].dt.strftime("%H:%M")


# ============================================================
# 5-MINUTE EMA
# ============================================================

df["ema9_5m"] = df["close"].ewm(
    span=EMA_FAST,
    adjust=False,
).mean()

df["ema15_5m"] = df["close"].ewm(
    span=EMA_SLOW,
    adjust=False,
).mean()


# ============================================================
# PIN BAR AND MARUBOZU PATTERNS
# ============================================================

df["body"] = (df["close"] - df["open"]).abs()

df["candle_range"] = df["high"] - df["low"]

df["upper_wick"] = (
    df["high"] - df[["open", "close"]].max(axis=1)
)

df["lower_wick"] = (
    df[["open", "close"]].min(axis=1) - df["low"]
)

# Avoid division by zero on candles with no range.
df["valid_range"] = df["candle_range"] > 0

df["safe_body"] = df["body"].replace(0, 0.0000001)

# Bullish Pin Bar:
# Lower wick at least 2x the body and green candle.

bullish_pin = (
    df["valid_range"]
    & (df["close"] > df["open"])
    & (
        df["lower_wick"]
        >= PIN_WICK_BODY_RATIO * df["safe_body"]
    )
)

# Bearish Pin Bar:
# Upper wick at least 2x the body and red candle.

bearish_pin = (
    df["valid_range"]
    & (df["close"] < df["open"])
    & (
        df["upper_wick"]
        >= PIN_WICK_BODY_RATIO * df["safe_body"]
    )
)

# Marubozu:
# Both wicks must be <= 10% of the total candle range.

df["upper_wick_pct"] = (
    df["upper_wick"] / df["candle_range"] * 100
).where(df["valid_range"], 100)

df["lower_wick_pct"] = (
    df["lower_wick"] / df["candle_range"] * 100
).where(df["valid_range"], 100)

marubozu = (
    df["valid_range"]
    & (df["upper_wick_pct"] <= MARUBOZU_MAX_WICK_PERCENT)
    & (df["lower_wick_pct"] <= MARUBOZU_MAX_WICK_PERCENT)
)

bullish_marubozu = marubozu & (df["close"] > df["open"])
bearish_marubozu = marubozu & (df["close"] < df["open"])

df["bullish_pattern"] = bullish_pin | bullish_marubozu
df["bearish_pattern"] = bearish_pin | bearish_marubozu

df["pattern"] = ""

df.loc[bullish_pin, "pattern"] = "Bullish Pin Bar"
df.loc[bearish_pin, "pattern"] = "Bearish Pin Bar"

df.loc[
    bullish_marubozu,
    "pattern"
] = "Bullish Marubozu"

df.loc[
    bearish_marubozu,
    "pattern"
] = "Bearish Marubozu"


# ============================================================
# 15-MINUTE CANDLES
# ============================================================

# Assumption: input timestamps mark the START of each 5-minute bar.
# Group 09:15, 09:20 and 09:25 into the 15-minute candle
# that completes at 09:30.

indexed = df.set_index("time")

ohlc_15m = indexed.resample(
    "15min",
    label="right",
    closed="left",
).agg(
    open=("open", "first"),
    high=("high", "max"),
    low=("low", "min"),
    close=("close", "last"),
    candle_count=("close", "count"),
)

# Do not use incomplete 15-minute candles.

ohlc_15m = ohlc_15m[
    ohlc_15m["candle_count"] == 3
].copy()

ohlc_15m["ema9_15m"] = ohlc_15m["close"].ewm(
    span=EMA_FAST,
    adjust=False,
).mean()

ohlc_15m["ema15_15m"] = ohlc_15m["close"].ewm(
    span=EMA_SLOW,
    adjust=False,
).mean()

ohlc_15m["ema_gap_pct"] = (
    (ohlc_15m["ema9_15m"] - ohlc_15m["ema15_15m"]).abs()
    / ohlc_15m["ema15_15m"].abs()
    * 100
)

ohlc_15m["trend"] = "NEUTRAL"

ohlc_15m.loc[
    (ohlc_15m["ema9_15m"] > ohlc_15m["ema15_15m"])
    & (ohlc_15m["ema_gap_pct"] > EMA_SQUEEZE_PERCENT),
    "trend",
] = "BULLISH"

ohlc_15m.loc[
    (ohlc_15m["ema9_15m"] < ohlc_15m["ema15_15m"])
    & (ohlc_15m["ema_gap_pct"] > EMA_SQUEEZE_PERCENT),
    "trend",
] = "BEARISH"

trend_data = ohlc_15m[
    [
        "ema9_15m",
        "ema15_15m",
        "ema_gap_pct",
        "trend",
    ]
].reset_index()

trend_data = trend_data.rename(
    columns={"time": "trend_close_time"}
)

# Merge only the most recently completed 15-minute candle.
df = pd.merge_asof(
    df.sort_values("bar_close_time"),
    trend_data.sort_values("trend_close_time"),
    left_on="bar_close_time",
    right_on="trend_close_time",
    direction="backward",
)

df["trend"] = df["trend"].fillna("NEUTRAL")


# ============================================================
# ENTRY SIGNALS
# ============================================================

# A pullback occurs when the 5-minute candle range touches
# either EMA 9 or EMA 15.

df["ema_touch"] = (
    (
        (df["low"] <= df["ema9_5m"])
        & (df["high"] >= df["ema9_5m"])
    )
    |
    (
        (df["low"] <= df["ema15_5m"])
        & (df["high"] >= df["ema15_5m"])
    )
)

df["bullish_signal"] = (
    (df["trend"] == "BULLISH")
    & (df["ema9_5m"] > df["ema15_5m"])
    & df["ema_touch"]
    & df["bullish_pattern"]
)

df["bearish_signal"] = (
    (df["trend"] == "BEARISH")
    & (df["ema9_5m"] < df["ema15_5m"])
    & df["ema_touch"]
    & df["bearish_pattern"]
)


# ============================================================
# BACKTEST
# ============================================================

trades = []

i = 0
total_bars = len(df)

current_date = None
consecutive_losses = 0

while i < total_bars:

    row = df.iloc[i]
    trade_date = row["date"]

    # Reset consecutive-loss count at the start of each day.
    if trade_date != current_date:
        current_date = trade_date
        consecutive_losses = 0

    # Entry time filter.
    if not (ENTRY_START <= row["clock"] <= ENTRY_END):
        i += 1
        continue

    # Daily loss rule: no new trades after 2 consecutive losses.
    if consecutive_losses >= MAX_CONSECUTIVE_DAILY_LOSSES:
        i += 1
        continue

    # Need enough indicator history.
    if pd.isna(row["ema9_15m"]) or pd.isna(row["ema15_15m"]):
        i += 1
        continue

    if row["trend"] == "BULLISH" and row["bullish_signal"]:
        side = "SELL ATM PE"
        direction = "BULLISH"
        entry_price = float(row["close"])
        stop_price = float(row["low"])

        risk_points = entry_price - stop_price

        if risk_points <= 0:
            i += 1
            continue

        target_price = entry_price + RISK_REWARD * risk_points

    elif row["trend"] == "BEARISH" and row["bearish_signal"]:
        side = "SELL ATM CE"
        direction = "BEARISH"
        entry_price = float(row["close"])
        stop_price = float(row["high"])

        risk_points = stop_price - entry_price

        if risk_points <= 0:
            i += 1
            continue

        target_price = entry_price - RISK_REWARD * risk_points

    else:
        i += 1
        continue

    entry_time = row["bar_close_time"]

    exit_price = None
    exit_time = None
    exit_reason = None
    exit_index = None

    # Monitor only later candles.
    for j in range(i + 1, total_bars):
        future = df.iloc[j]

        # Never carry a position into the next trading day.
        if future["date"] != trade_date:
            break

        close_price = float(future["close"])
        close_time = future["bar_close_time"]

        if direction == "BULLISH":

            # Stop if the underlying closes below signal-candle low.
            if close_price < stop_price:
                exit_price = close_price
                exit_time = close_time
                exit_reason = "STOP_LOSS"
                exit_index = j
                break

            # Target if the underlying closes at/above target.
            if close_price >= target_price:
                exit_price = close_price
                exit_time = close_time
                exit_reason = "TARGET"
                exit_index = j
                break

        else:

            # Stop if the underlying closes above signal-candle high.
            if close_price > stop_price:
                exit_price = close_price
                exit_time = close_time
                exit_reason = "STOP_LOSS"
                exit_index = j
                break

            # Target if the underlying closes at/below target.
            if close_price <= target_price:
                exit_price = close_price
                exit_time = close_time
                exit_reason = "TARGET"
                exit_index = j
                break

        # Mandatory exit at 15:15 IST.
        if close_time.strftime("%H:%M") >= MANDATORY_EXIT:
            exit_price = close_price
            exit_time = close_time
            exit_reason = "TIME_EXIT"
            exit_index = j
            break

    # If the data ends before an exit can be found, do not
    # invent an exit price.
    if exit_price is None:
        i += 1
        continue

    if direction == "BULLISH":
        underlying_points = exit_price - entry_price
    else:
        underlying_points = entry_price - exit_price

    if underlying_points > 0:
        result = "WIN"
        consecutive_losses = 0
    elif underlying_points < 0:
        result = "LOSS"
        consecutive_losses += 1
    else:
        result = "BREAKEVEN"

    trades.append({
        "date": trade_date,
        "direction": direction,
        "option_signal": side,
        "pattern": row["pattern"],
        "entry_time": entry_time.strftime("%d-%m-%Y %H:%M:%S"),
        "entry_nifty_price": round(entry_price, 2),
        "stop_nifty_price": round(stop_price, 2),
        "target_nifty_price": round(target_price, 2),
        "exit_time": exit_time.strftime("%d-%m-%Y %H:%M:%S"),
        "exit_nifty_price": round(exit_price, 2),
        "exit_reason": exit_reason,
        "underlying_points": round(underlying_points, 2),
        "result": result,
        "consecutive_losses_today": consecutive_losses,
    })

    # One position at a time: resume after the exit candle.
    i = exit_index + 1


# ============================================================
# SAVE RESULTS
# ============================================================

results = pd.DataFrame(trades)

if not results.empty:
    results.to_csv(OUTPUT_FILE, index=False)

    total_trades = len(results)
    wins = int((results["result"] == "WIN").sum())
    losses = int((results["result"] == "LOSS").sum())
    breakeven = int((results["result"] == "BREAKEVEN").sum())

    win_rate = wins / total_trades * 100

    total_points = results["underlying_points"].sum()
    average_points = results["underlying_points"].mean()

    gross_profit_points = results.loc[
        results["underlying_points"] > 0,
        "underlying_points",
    ].sum()

    gross_loss_points = abs(
        results.loc[
            results["underlying_points"] < 0,
            "underlying_points",
        ].sum()
    )

    profit_factor = (
        gross_profit_points / gross_loss_points
        if gross_loss_points > 0
        else float("inf")
    )

    summary = [
        "NIFTY EMA 9/15 SIGNAL BACKTEST",
        "=" * 45,
        f"Data file: {DATA_FILE}",
        f"First candle: {df['time'].min()}",
        f"Last candle: {df['time'].max()}",
        f"Total input candles: {len(df)}",
        f"Completed trades: {total_trades}",
        f"Wins: {wins}",
        f"Losses: {losses}",
        f"Breakeven: {breakeven}",
        f"Win rate: {win_rate:.2f}%",
        f"Net underlying points: {total_points:.2f}",
        f"Average underlying points/trade: {average_points:.2f}",
        f"Underlying-point profit factor: {profit_factor:.2f}",
        "",
        "IMPORTANT:",
        "These are underlying NIFTY point results, NOT option P&L.",
        "No option premiums, brokerage, slippage or lot sizing",
        "are included. Exits use 5-minute closes, not 1-minute data.",
    ]

    summary_text = "\n".join(summary)

else:
    summary_text = (
        "No completed trades were generated.\n"
        "Check data coverage, indicator warm-up, signal rules, "
        "and session timestamps."
    )

with open(SUMMARY_FILE, "w") as file:
    file.write(summary_text)

print("\n" + "=" * 55)
print("NIFTY EMA 9/15 BACKTEST FINISHED")
print("=" * 55)
print(summary_text)

if not results.empty:
    print("\nFirst 10 trades:")
    print(results.head(10).to_string(index=False))

print(f"\nTrade CSV: {OUTPUT_FILE}")
print(f"Summary:   {SUMMARY_FILE}")
import json
import pandas as pd
import numpy as np

# =========================================================
# SETTINGS
# =========================================================

FILE = "NIFTY_5MIN_1YEAR.json"
OUTPUT_FILE = "Niftyema9_ema15_backtest.csv"

ATR_PERIOD = 14
MAX_RISK_POINTS = 50       # Maximum risk distance per trade in NIFTY points
RR = 2                      # Target is twice the stop-loss distance
INTRADAY_ONLY = True
SQUARE_OFF_TIME = '15:20'   # IST

# Pin-bar settings
PIN_WICK_BODY_RATIO = 2.0       # Long wick must be >= 2x candle body
PIN_OPPOSITE_WICK_RATIO = 1.0  # Opposite wick must be <= 1x candle body

# Marubozu settings
MARUBOZU_MIN_BODY_PERCENT = 0.80  # Body must be >= 80% of full candle range
MARUBOZU_MAX_TOTAL_WICK_PERCENT = 0.20

# Set True to require the candle to close in the direction of the trade.
# The pattern checks already enforce this; kept here for clarity.
REQUIRE_DIRECTIONAL_CLOSE = True


# =========================================================
# LOAD AND PREPARE DATA
# =========================================================

with open(FILE, "r") as f:
    data = json.load(f)

df = pd.DataFrame(data)

required_columns = ["time", "open", "high", "low", "close"]
missing = [col for col in required_columns if col not in df.columns]
if missing:
    raise ValueError(f"JSON is missing required columns: {missing}")

# Accept the timestamp format used by the original file, and fall back
# to general parsing if the format differs.
try:
    df["time"] = pd.to_datetime(
        df["time"], format="%d-%m-%Y %H:%M:%S", errors="raise"
    )
except (ValueError, TypeError):
    df["time"] = pd.to_datetime(df["time"], errors="coerce", dayfirst=True)

for column in ["open", "high", "low", "close"]:
    df[column] = pd.to_numeric(df[column], errors="coerce")

if "volume" not in df.columns:
    df["volume"] = 0
df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)

df = (
    df.dropna(subset=["time", "open", "high", "low", "close"])
      .sort_values("time")
      .drop_duplicates(subset=["time"], keep="last")
      .reset_index(drop=True)
)

if len(df) <= ATR_PERIOD + 1:
    raise ValueError("Not enough valid candles to calculate ATR and run the backtest.")


# =========================================================
# ATR 14
# =========================================================

previous_close = df["close"].shift(1)

tr1 = df["high"] - df["low"]
tr2 = (df["high"] - previous_close).abs()
tr3 = (df["low"] - previous_close).abs()

df["TR"] = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
df["ATR"] = df["TR"].rolling(ATR_PERIOD).mean()


# =========================================================
# CANDLE PATTERN DETECTION
# =========================================================

df["body"] = (df["close"] - df["open"]).abs()
df["candle_range"] = df["high"] - df["low"]
df["upper_wick"] = df["high"] - df[["open", "close"]].max(axis=1)
df["lower_wick"] = df[["open", "close"]].min(axis=1) - df["low"]

# Avoid division by zero on flat candles.
safe_body = df["body"].replace(0, np.nan)
safe_range = df["candle_range"].replace(0, np.nan)

bullish_candle = df["close"] > df["open"]
bearish_candle = df["close"] < df["open"]

# Bullish pin bar: bullish close, long lower wick, small upper wick.
df["Bullish_Pin_Bar"] = (
    bullish_candle
    & (df["lower_wick"] >= safe_body * PIN_WICK_BODY_RATIO)
    & (df["upper_wick"] <= safe_body * PIN_OPPOSITE_WICK_RATIO)
    & (df["candle_range"] > 0)
)

# Bearish pin bar: bearish close, long upper wick, small lower wick.
df["Bearish_Pin_Bar"] = (
    bearish_candle
    & (df["upper_wick"] >= safe_body * PIN_WICK_BODY_RATIO)
    & (df["lower_wick"] <= safe_body * PIN_OPPOSITE_WICK_RATIO)
    & (df["candle_range"] > 0)
)

# Marubozu: large real body with small combined wicks.
body_percent = df["body"] / safe_range
total_wick_percent = (df["upper_wick"] + df["lower_wick"]) / safe_range

marubozu = (
    (body_percent >= MARUBOZU_MIN_BODY_PERCENT)
    & (total_wick_percent <= MARUBOZU_MAX_TOTAL_WICK_PERCENT)
    & (df["candle_range"] > 0)
)

df["Bullish_Marubozu"] = bullish_candle & marubozu
df["Bearish_Marubozu"] = bearish_candle & marubozu

df["Bullish_Signal"] = df["Bullish_Pin_Bar"] | df["Bullish_Marubozu"]
df["Bearish_Signal"] = df["Bearish_Pin_Bar"] | df["Bearish_Marubozu"]


# =========================================================
# BACKTEST
# Signal is confirmed at candle close.
# Entry is at the NEXT candle's open.
# One position at a time.
# =========================================================

trades = []
position = None

for i in range(ATR_PERIOD, len(df) - 1):
    candle = df.iloc[i]
    candle_date = candle["time"].date()

    # -----------------------------------------------------
    # Manage an open position
    # -----------------------------------------------------
    if position is not None:
        high = candle["high"]
        low = candle["low"]
        entry = position["entry"]
        sl = position["sl"]
        tp = position["tp"]

        is_new_day = candle_date != position["entry_date"]
        is_square_off_time = candle["time"].strftime("%H:%M") >= SQUARE_OFF_TIME

        if position["side"] == "LONG":
            sl_hit = low <= sl
            tp_hit = high >= tp
            if sl_hit:
                exit_price, result = sl, "SL"
            elif tp_hit:
                exit_price, result = tp, "TP"
            elif INTRADAY_ONLY and (is_new_day or is_square_off_time):
                exit_price = float(candle["open"]) if is_new_day else float(candle["close"])
                result = "INTRADAY_SQUARE_OFF"
            else:
                continue
            pnl = exit_price - entry
        else:
            sl_hit = high >= sl
            tp_hit = low <= tp
            if sl_hit:
                exit_price, result = sl, "SL"
            elif tp_hit:
                exit_price, result = tp, "TP"
            elif INTRADAY_ONLY and (is_new_day or is_square_off_time):
                exit_price = float(candle["open"]) if is_new_day else float(candle["close"])
                result = "INTRADAY_SQUARE_OFF"
            else:
                continue
            pnl = entry - exit_price

        risk = abs(entry - sl)
        r_multiple = pnl / risk if risk else 0
        pnl_percent = (pnl / entry) * 100 if entry else 0

        trades.append({
            "Signal Time": position["signal_time"],
            "Signal Type": position["signal_type"],
            "Entry Time": position["entry_time"],
            "Exit Time": candle["time"],
            "Side": position["side"],
            "Signal Open": position["signal_open"],
            "Signal High": position["signal_high"],
            "Signal Low": position["signal_low"],
            "Signal Close": position["signal_close"],
            "Signal Volume": position["signal_volume"],
            "Entry Open": position["entry_open"],
            "Entry High": position["entry_high"],
            "Entry Low": position["entry_low"],
            "Entry Close": position["entry_close"],
            "Entry Volume": position["entry_volume"],
            "ATR": position["atr"],
            "Entry": entry,
            "Exit": exit_price,
            "SL": sl,
            "TP": tp,
            "Risk": risk,
            "Result": result,
            "PnL": pnl,
            "PnL %": pnl_percent,
            "R": r_multiple,
        })
        position = None
        continue

    # -----------------------------------------------------
    # Check for a new signal
    # -----------------------------------------------------
    atr = candle["ATR"]
    if pd.isna(atr) or atr <= 0:
        continue

    bullish_signal = bool(candle["Bullish_Signal"])
    bearish_signal = bool(candle["Bearish_Signal"])

    # Ignore ambiguous candles (should be rare) and candles
    # that do not match either pattern.
    if bullish_signal == bearish_signal:
        continue

    next_candle = df.iloc[i + 1]
    entry = float(next_candle["open"])
    risk_distance = float(MAX_RISK_POINTS)

    if bullish_signal:
        signal_type = (
            "BULLISH_PIN_BAR" if candle["Bullish_Pin_Bar"]
            else "BULLISH_MARUBOZU"
        )
        side = "LONG"
        sl = entry - risk_distance
        tp = entry + (risk_distance * RR)

    else:
        signal_type = (
            "BEARISH_PIN_BAR" if candle["Bearish_Pin_Bar"]
            else "BEARISH_MARUBOZU"
        )
        side = "SHORT"
        sl = entry + risk_distance
        tp = entry - (risk_distance * RR)

    position = {
        "side": side,
        "signal_type": signal_type,
        "signal_time": candle["time"],
        "entry_time": next_candle["time"],
        "entry_date": next_candle["time"].date(),
        "entry": entry,
        "sl": sl,
        "tp": tp,

        "signal_open": candle["open"],
        "signal_high": candle["high"],
        "signal_low": candle["low"],
        "signal_close": candle["close"],
        "signal_volume": candle["volume"],

        "entry_open": next_candle["open"],
        "entry_high": next_candle["high"],
        "entry_low": next_candle["low"],
        "entry_close": next_candle["close"],
        "entry_volume": next_candle["volume"],

        "atr": atr,
    }


# =========================================================
# CLOSE ANY OPEN TRADE AT THE LAST AVAILABLE CLOSE
# =========================================================

if position is not None:
    last_candle = df.iloc[-1]
    exit_price = float(last_candle["close"])
    entry = position["entry"]

    if position["side"] == "LONG":
        pnl = exit_price - entry
    else:
        pnl = entry - exit_price

    risk = abs(entry - position["sl"])
    r_multiple = pnl / risk if risk else 0
    pnl_percent = (pnl / entry) * 100 if entry else 0

    trades.append({
        "Signal Time": position["signal_time"],
        "Signal Type": position["signal_type"],
        "Entry Time": position["entry_time"],
        "Exit Time": last_candle["time"],
        "Side": position["side"],

        "Signal Open": position["signal_open"],
        "Signal High": position["signal_high"],
        "Signal Low": position["signal_low"],
        "Signal Close": position["signal_close"],
        "Signal Volume": position["signal_volume"],

        "Entry Open": position["entry_open"],
        "Entry High": position["entry_high"],
        "Entry Low": position["entry_low"],
        "Entry Close": position["entry_close"],
        "Entry Volume": position["entry_volume"],

        "ATR": position["atr"],
        "Entry": entry,
        "Exit": exit_price,
        "SL": position["sl"],
        "TP": position["tp"],
        "Risk": risk,
        "Result": "INTRADAY_SQUARE_OFF_AT_DATA_END",
        "PnL": pnl,
        "PnL %": pnl_percent,
        "R": r_multiple,
    })


# =========================================================
# RESULTS AND STATISTICS
# =========================================================

results = pd.DataFrame(trades)

print("\n======================================")
print(" PIN BAR + MARUBOZU INTRADAY BACKTEST")
print("======================================")
print(f"Data candles       : {len(df)}")
print(f"Date range         : {df['time'].iloc[0]} to {df['time'].iloc[-1]}")

if results.empty:
    print("No pin-bar or marubozu trades found.")
else:
    total_trades = len(results)
    wins = int((results["PnL"] > 0).sum())
    losses = int((results["PnL"] < 0).sum())
    breakeven = total_trades - wins - losses

    win_rate = wins / total_trades * 100
    loss_rate = losses / total_trades * 100

    gross_profit = results.loc[results["PnL"] > 0, "PnL"].sum()
    gross_loss = abs(results.loc[results["PnL"] < 0, "PnL"].sum())
    net_pnl = results["PnL"].sum()
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else np.inf

    results["Equity"] = results["PnL"].cumsum()
    results["Peak"] = results["Equity"].cummax()
    results["Drawdown"] = results["Equity"] - results["Peak"]
    max_drawdown = results["Drawdown"].min()

    long_trades = results[results["Side"] == "LONG"]
    short_trades = results[results["Side"] == "SHORT"]

    print("--------------------------------------")
    print(f"Total Trades       : {total_trades}")
    print(f"Winning Trades     : {wins}")
    print(f"Losing Trades      : {losses}")
    print(f"Breakeven Trades   : {breakeven}")
    print(f"Win Rate           : {win_rate:.2f}%")
    print(f"Loss Rate          : {loss_rate:.2f}%")
    print("--------------------------------------")
    print(f"Gross Profit       : {gross_profit:.2f}")
    print(f"Gross Loss         : {gross_loss:.2f}")
    print(f"Net PnL            : {net_pnl:.2f}")
    print(
        f"Profit Factor      : {profit_factor:.2f}"
        if np.isfinite(profit_factor)
        else "Profit Factor      : Infinity"
    )
    print(f"Max Drawdown       : {max_drawdown:.2f}")
    print("--------------------------------------")

    if not long_trades.empty:
        long_wins = int((long_trades["PnL"] > 0).sum())
        print(f"LONG Trades        : {len(long_trades)}")
        print(f"LONG Win Rate      : {long_wins / len(long_trades) * 100:.2f}%")
        print(f"LONG PnL           : {long_trades['PnL'].sum():.2f}")

    if not short_trades.empty:
        short_wins = int((short_trades["PnL"] > 0).sum())
        print(f"SHORT Trades       : {len(short_trades)}")
        print(f"SHORT Win Rate     : {short_wins / len(short_trades) * 100:.2f}%")
        print(f"SHORT PnL          : {short_trades['PnL'].sum():.2f}")

    print("--------------------------------------")
    print("Trades by signal:")
    print(results.groupby("Signal Type")["PnL"].agg(["count", "sum", "mean"]))
    results.to_csv(OUTPUT_FILE, index=False)
    print("--------------------------------------")
    print(f"Trade log saved    : {OUTPUT_FILE}")

print("======================================")

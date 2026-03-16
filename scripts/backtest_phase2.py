import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


@dataclass
class Trade:
    strategy: str
    timeframe: str
    config: str
    side: str
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry: float
    exit: float
    ret: float
    bars_held: int


def load_ohlc(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df.sort_values("timestamp").reset_index(drop=True)


def indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    c, h, l = out["close"], out["high"], out["low"]
    out["atr"] = (pd.concat([(h - l), (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1)).max(axis=1).rolling(14).mean()

    up = c.diff().clip(lower=0)
    down = (-c.diff()).clip(lower=0)
    rs = up.rolling(14).mean() / down.rolling(14).mean().replace(0, np.nan)
    out["rsi"] = 100 - (100 / (1 + rs))

    pdi = ((h.diff().clip(lower=0)).ewm(alpha=1 / 14, adjust=False).mean() / out["atr"]) * 100
    ndi = (((-l.diff()).clip(lower=0)).ewm(alpha=1 / 14, adjust=False).mean() / out["atr"]) * 100
    dx = ((pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan)) * 100
    out["adx"] = dx.ewm(alpha=1 / 14, adjust=False).mean()

    out["bb_mid"] = c.rolling(20).mean()
    out["bb_std"] = c.rolling(20).std()
    out["atr_pct"] = out["atr"] / c.replace(0, np.nan)
    out["atr_pct_med20"] = out["atr_pct"].rolling(20).median()
    return out


def in_session(ts: pd.Timestamp, start_hour: int, end_hour: int) -> bool:
    h = ts.hour
    if start_hour <= end_hour:
        return start_hour <= h < end_hour
    return h >= start_hour or h < end_hour


def passes_common_filters(row: pd.Series, params: dict) -> bool:
    ts = row["timestamp"]
    if not in_session(ts, int(params["session_start"]), int(params["session_end"])):
        return False
    if pd.isna(row["atr_pct"]) or pd.isna(row["atr_pct_med20"]) or row["atr_pct_med20"] <= 0:
        return False
    vol_ratio = float(row["atr_pct"] / row["atr_pct_med20"])
    return float(params["vol_min"]) <= vol_ratio <= float(params["vol_max"])


def ensure_ema_columns(df: pd.DataFrame, fast: int, slow: int) -> tuple[str, str]:
    fast_col = f"ema_{fast}"
    slow_col = f"ema_{slow}"
    if fast_col not in df.columns:
        df[fast_col] = df["close"].ewm(span=fast, adjust=False).mean()
    if slow_col not in df.columns:
        df[slow_col] = df["close"].ewm(span=slow, adjust=False).mean()
    return fast_col, slow_col


def calc_metrics(rets: np.ndarray) -> dict:
    if len(rets) == 0:
        return {"trades": 0, "pf": 0.0, "dd": 0.0, "win_rate": 0.0, "expectancy": 0.0}
    wins = rets[rets > 0].sum()
    losses = -rets[rets < 0].sum()
    pf = wins / losses if losses > 0 else np.inf
    equity = (1 + pd.Series(rets)).cumprod()
    dd = ((equity / equity.cummax()) - 1).min()
    return {
        "trades": int(len(rets)),
        "pf": float(pf if np.isfinite(pf) else 999.0),
        "dd": float(abs(dd) * 100),
        "win_rate": float((rets > 0).mean() * 100),
        "expectancy": float(rets.mean() * 100),
    }


def backtest_trend(df: pd.DataFrame, timeframe: str, config: str, params: dict) -> list[Trade]:
    fast_col, slow_col = ensure_ema_columns(df, params["ema_fast"], params["ema_slow"])
    trades = []
    i = 0
    while i < len(df) - 1:
        row = df.iloc[i]
        if pd.isna(row["adx"]) or pd.isna(row["atr"]) or row["adx"] < params["adx_min"]:
            i += 1
            continue
        if not passes_common_filters(row, params):
            i += 1
            continue
        side = None
        if row[fast_col] > row[slow_col] and row["close"] > row[fast_col]:
            side = "long"
        elif row[fast_col] < row[slow_col] and row["close"] < row[fast_col]:
            side = "short"
        if side is None:
            i += 1
            continue

        entry_i = i + 1
        if entry_i >= len(df):
            break
        entry = float(df.iloc[entry_i]["open"])
        atr = float(row["atr"])
        sl_dist = params["sl_atr"] * atr
        tp_dist = params["rr"] * sl_dist
        sl = entry - sl_dist if side == "long" else entry + sl_dist
        tp = entry + tp_dist if side == "long" else entry - tp_dist

        exit_i = entry_i
        exit_px = float(df.iloc[entry_i]["close"])
        for j in range(entry_i, min(entry_i + params["max_hold"], len(df))):
            hi, lo, cl = float(df.iloc[j]["high"]), float(df.iloc[j]["low"]), float(df.iloc[j]["close"])
            if side == "long":
                if lo <= sl:
                    exit_i, exit_px = j, sl
                    break
                if hi >= tp:
                    exit_i, exit_px = j, tp
                    break
            else:
                if hi >= sl:
                    exit_i, exit_px = j, sl
                    break
                if lo <= tp:
                    exit_i, exit_px = j, tp
                    break
            exit_i, exit_px = j, cl

        ret = (exit_px - entry) / entry if side == "long" else (entry - exit_px) / entry
        trades.append(
            Trade(
                strategy="trend",
                timeframe=timeframe,
                config=config,
                side=side,
                entry_time=df.iloc[entry_i]["timestamp"],
                exit_time=df.iloc[exit_i]["timestamp"],
                entry=entry,
                exit=exit_px,
                ret=ret,
                bars_held=exit_i - entry_i + 1,
            )
        )
        i = exit_i + 1
    return trades


def backtest_range(df: pd.DataFrame, timeframe: str, config: str, params: dict) -> list[Trade]:
    trades = []
    i = 20
    while i < len(df) - 1:
        row = df.iloc[i]
        if pd.isna(row["adx"]) or pd.isna(row["atr"]) or pd.isna(row["rsi"]) or pd.isna(row["bb_mid"]) or pd.isna(row["bb_std"]):
            i += 1
            continue
        if row["adx"] > params["adx_max"]:
            i += 1
            continue
        if not passes_common_filters(row, params):
            i += 1
            continue

        bb_up = row["bb_mid"] + params["bb_sigma"] * row["bb_std"]
        bb_low = row["bb_mid"] - params["bb_sigma"] * row["bb_std"]
        side = None
        if row["close"] <= bb_low and row["rsi"] <= params["rsi_low"]:
            side = "long"
        elif row["close"] >= bb_up and row["rsi"] >= params["rsi_high"]:
            side = "short"
        if side is None:
            i += 1
            continue

        entry_i = i + 1
        if entry_i >= len(df):
            break
        entry = float(df.iloc[entry_i]["open"])
        atr = float(row["atr"])
        sl_dist = params["sl_atr"] * atr
        sl = entry - sl_dist if side == "long" else entry + sl_dist
        tp = float(row["bb_mid"])

        exit_i = entry_i
        exit_px = float(df.iloc[entry_i]["close"])
        for j in range(entry_i, min(entry_i + params["max_hold"], len(df))):
            hi, lo, cl = float(df.iloc[j]["high"]), float(df.iloc[j]["low"]), float(df.iloc[j]["close"])
            if side == "long":
                if lo <= sl:
                    exit_i, exit_px = j, sl
                    break
                if hi >= tp:
                    exit_i, exit_px = j, tp
                    break
            else:
                if hi >= sl:
                    exit_i, exit_px = j, sl
                    break
                if lo <= tp:
                    exit_i, exit_px = j, tp
                    break
            exit_i, exit_px = j, cl

        ret = (exit_px - entry) / entry if side == "long" else (entry - exit_px) / entry
        trades.append(
            Trade(
                strategy="range",
                timeframe=timeframe,
                config=config,
                side=side,
                entry_time=df.iloc[entry_i]["timestamp"],
                exit_time=df.iloc[exit_i]["timestamp"],
                entry=entry,
                exit=exit_px,
                ret=ret,
                bars_held=exit_i - entry_i + 1,
            )
        )
        i = exit_i + 1
    return trades


def summarize(trades: list[Trade], with_config: bool = False) -> pd.DataFrame:
    if not trades:
        cols = ["strategy", "timeframe", "trades", "pf", "dd", "win_rate", "expectancy"]
        if with_config:
            cols.insert(2, "config")
        return pd.DataFrame([{c: ("n/a" if c in {"strategy", "timeframe", "config"} else 0) for c in cols}])

    df = pd.DataFrame([t.__dict__ for t in trades])
    group_keys = ["strategy", "timeframe"] + (["config"] if with_config else [])
    rows = []
    for keys, grp in df.groupby(group_keys):
        metrics = calc_metrics(grp["ret"].to_numpy())
        if with_config:
            strategy, timeframe, config = keys
            rows.append({"strategy": strategy, "timeframe": timeframe, "config": config, **metrics})
        else:
            strategy, timeframe = keys
            rows.append({"strategy": strategy, "timeframe": timeframe, **metrics})
    sort_cols = ["strategy", "timeframe"] + (["config"] if with_config else [])
    return pd.DataFrame(rows).sort_values(sort_cols).reset_index(drop=True)


def write_markdown(summary: pd.DataFrame, path: Path, title: str) -> None:
    lines = [
        f"# {title}",
        "",
        "| strategy | timeframe | trades | PF | MaxDD(%) | WinRate(%) | Expectancy(%) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for _, r in summary.iterrows():
        lines.append(
            f"| {r['strategy']} | {r['timeframe']} | {int(r['trades'])} | {r['pf']:.2f} | {r['dd']:.2f} | {r['win_rate']:.2f} | {r['expectancy']:.4f} |"
        )
    lines.append("")
    lines.append("採用基準: PF >= 1.5, DD <= 10, 勝率 >= 50, 期待値 > 0")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def choose_best(grid_df: pd.DataFrame) -> pd.DataFrame:
    min_trades_by_tf = {"15m": 20, "1h": 10}

    def select_group(g: pd.DataFrame) -> pd.Series:
        timeframe = str(g.iloc[0]["timeframe"])
        min_trades = min_trades_by_tf.get(timeframe, 1)
        eligible = g[g["trades"] >= min_trades]
        if eligible.empty:
            row = g.iloc[0].copy()
            row["config"] = "no_candidate"
            row["trades"] = 0
            row["pf"] = 0.0
            row["dd"] = 0.0
            row["win_rate"] = 0.0
            row["expectancy"] = 0.0
            row["score"] = np.nan
            return row

        passed = eligible[
            (eligible["pf"] >= 1.5) & (eligible["dd"] <= 10) & (eligible["win_rate"] >= 50) & (eligible["expectancy"] > 0)
        ]
        if not passed.empty:
            return passed.sort_values(["expectancy", "pf", "win_rate"], ascending=[False, False, False]).iloc[0]
        ranked = eligible.copy()
        ranked["score"] = (
            ranked["expectancy"] * 2.0
            + np.minimum(ranked["pf"], 3.0) * 10.0
            + ranked["win_rate"] * 0.2
            - ranked["dd"] * 0.5
        )
        return ranked.sort_values("score", ascending=False).iloc[0]

    rows = []
    for _, grp in grid_df.groupby(["strategy", "timeframe"]):
        rows.append(select_group(grp))
    return pd.DataFrame(rows).sort_values(["strategy", "timeframe"]).reset_index(drop=True)


def run_default(data_dir: Path, out_dir: Path) -> None:
    trend_default = {
        "ema_fast": 50,
        "ema_slow": 200,
        "adx_min": 25,
        "sl_atr": 1.5,
        "rr": 2.0,
        "max_hold": 16,
        "session_start": 12,
        "session_end": 20,
        "vol_min": 0.8,
        "vol_max": 1.6,
    }
    range_default = {
        "adx_max": 20,
        "rsi_low": 35,
        "rsi_high": 65,
        "bb_sigma": 2.0,
        "sl_atr": 0.8,
        "max_hold": 10,
        "session_start": 1,
        "session_end": 10,
        "vol_min": 0.7,
        "vol_max": 1.3,
    }
    all_trades = []
    for timeframe in ["15m", "1h"]:
        path = data_dir / f"xauusd_{timeframe}.csv"
        if not path.exists():
            continue
        df = indicators(load_ohlc(path))
        all_trades.extend(backtest_trend(df, timeframe, "default", trend_default))
        all_trades.extend(backtest_range(df, timeframe, "default", range_default))
    summary = summarize(all_trades)
    trades_df = pd.DataFrame([t.__dict__ for t in all_trades]) if all_trades else pd.DataFrame()
    summary.to_csv(out_dir / "backtest_summary_phase2.csv", index=False, encoding="utf-8-sig")
    trades_df.to_csv(out_dir / "backtest_trades_phase2.csv", index=False, encoding="utf-8-sig")
    write_markdown(summary, out_dir / "backtest_summary_phase2.md", "Backtest Summary (Phase 2)")


def run_optimize(data_dir: Path, out_dir: Path) -> None:
    trend_grid = []
    for ema_fast, ema_slow in [(34, 144), (50, 200)]:
        for adx_min in [22, 25, 28]:
            for sl_atr in [1.2, 1.5, 1.8]:
                for rr in [1.5, 2.0, 2.5]:
                    for max_hold in [12, 16, 20]:
                        for session_start, session_end in [(10, 18), (12, 20)]:
                            for vol_min, vol_max in [(0.7, 1.5), (0.8, 1.6)]:
                                trend_grid.append(
                                    {
                                        "ema_fast": ema_fast,
                                        "ema_slow": ema_slow,
                                        "adx_min": adx_min,
                                        "sl_atr": sl_atr,
                                        "rr": rr,
                                        "max_hold": max_hold,
                                        "session_start": session_start,
                                        "session_end": session_end,
                                        "vol_min": vol_min,
                                        "vol_max": vol_max,
                                    }
                                )
    range_grid = []
    for adx_max in [18, 20, 22]:
        for rsi_low, rsi_high in [(30, 70), (35, 65)]:
            for bb_sigma in [1.8, 2.0, 2.2]:
                for sl_atr in [0.6, 0.8, 1.0]:
                    for max_hold in [8, 10, 12]:
                        for session_start, session_end in [(0, 9), (1, 10)]:
                            for vol_min, vol_max in [(0.6, 1.2), (0.7, 1.3)]:
                                range_grid.append(
                                    {
                                        "adx_max": adx_max,
                                        "rsi_low": rsi_low,
                                        "rsi_high": rsi_high,
                                        "bb_sigma": bb_sigma,
                                        "sl_atr": sl_atr,
                                        "max_hold": max_hold,
                                        "session_start": session_start,
                                        "session_end": session_end,
                                        "vol_min": vol_min,
                                        "vol_max": vol_max,
                                    }
                                )

    grid_rows = []
    best_trades = []
    for timeframe in ["15m", "1h"]:
        path = data_dir / f"xauusd_{timeframe}.csv"
        if not path.exists():
            continue
        df = indicators(load_ohlc(path))

        for idx, params in enumerate(trend_grid):
            config = f"trend_{idx:03d}"
            trades = backtest_trend(df, timeframe, config, params)
            metrics = calc_metrics(np.array([t.ret for t in trades]))
            grid_rows.append({"strategy": "trend", "timeframe": timeframe, "config": config, **params, **metrics})

        for idx, params in enumerate(range_grid):
            config = f"range_{idx:03d}"
            trades = backtest_range(df, timeframe, config, params)
            metrics = calc_metrics(np.array([t.ret for t in trades]))
            grid_rows.append({"strategy": "range", "timeframe": timeframe, "config": config, **params, **metrics})

    grid_df = pd.DataFrame(grid_rows).sort_values(["strategy", "timeframe", "config"]).reset_index(drop=True)
    grid_df.to_csv(out_dir / "backtest_grid_search_phase2.csv", index=False, encoding="utf-8-sig")

    best_df = choose_best(grid_df)
    best_df.to_csv(out_dir / "best_params_phase2.csv", index=False, encoding="utf-8-sig")

    for _, row in best_df.iterrows():
        timeframe = row["timeframe"]
        strategy = row["strategy"]
        config = row["config"]
        if config == "no_candidate":
            continue
        path = data_dir / f"xauusd_{timeframe}.csv"
        if not path.exists():
            continue
        df = indicators(load_ohlc(path))
        if strategy == "trend":
            params = {
                "ema_fast": int(row["ema_fast"]),
                "ema_slow": int(row["ema_slow"]),
                "adx_min": float(row["adx_min"]),
                "sl_atr": float(row["sl_atr"]),
                "rr": float(row["rr"]),
                "max_hold": int(row["max_hold"]),
                "session_start": int(row["session_start"]),
                "session_end": int(row["session_end"]),
                "vol_min": float(row["vol_min"]),
                "vol_max": float(row["vol_max"]),
            }
            best_trades.extend(backtest_trend(df, timeframe, config, params))
        else:
            params = {
                "adx_max": float(row["adx_max"]),
                "rsi_low": float(row["rsi_low"]),
                "rsi_high": float(row["rsi_high"]),
                "bb_sigma": float(row["bb_sigma"]),
                "sl_atr": float(row["sl_atr"]),
                "max_hold": int(row["max_hold"]),
                "session_start": int(row["session_start"]),
                "session_end": int(row["session_end"]),
                "vol_min": float(row["vol_min"]),
                "vol_max": float(row["vol_max"]),
            }
            best_trades.extend(backtest_range(df, timeframe, config, params))

    best_summary = summarize(best_trades)
    best_trades_df = pd.DataFrame([t.__dict__ for t in best_trades]) if best_trades else pd.DataFrame()
    best_summary.to_csv(out_dir / "backtest_summary_phase2_best.csv", index=False, encoding="utf-8-sig")
    best_trades_df.to_csv(out_dir / "backtest_trades_phase2_best.csv", index=False, encoding="utf-8-sig")
    write_markdown(best_summary, out_dir / "backtest_summary_phase2_best.md", "Backtest Summary (Phase 2 Best Params)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="data/processed")
    parser.add_argument("--out-dir", default="reports")
    parser.add_argument("--optimize", action="store_true")
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.optimize:
        run_optimize(data_dir, out_dir)
        print(f"saved: {out_dir / 'backtest_grid_search_phase2.csv'}")
        print(f"saved: {out_dir / 'best_params_phase2.csv'}")
        print(f"saved: {out_dir / 'backtest_summary_phase2_best.csv'}")
        print(f"saved: {out_dir / 'backtest_trades_phase2_best.csv'}")
        print(f"saved: {out_dir / 'backtest_summary_phase2_best.md'}")
    else:
        run_default(data_dir, out_dir)
        print(f"saved: {out_dir / 'backtest_summary_phase2.csv'}")
        print(f"saved: {out_dir / 'backtest_trades_phase2.csv'}")
        print(f"saved: {out_dir / 'backtest_summary_phase2.md'}")


if __name__ == "__main__":
    main()

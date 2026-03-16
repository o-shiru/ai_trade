import argparse
from pathlib import Path

import pandas as pd

from backtest_phase2 import (
    backtest_trend,
    calc_metrics,
    indicators,
    load_ohlc,
    write_markdown,
)


def row_to_trend_params(row: pd.Series) -> dict:
    return {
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


def walkforward_for_trend(df: pd.DataFrame, timeframe: str, config: str, params: dict, is_ratio: float, oos_ratio: float):
    n = len(df)
    is_len = max(int(n * is_ratio), 200)
    oos_len = max(int(n * oos_ratio), 50 if timeframe == "15m" else 20)
    step = oos_len

    rows = []
    all_oos_trades = []
    fold = 1
    start = 0
    while start + is_len + oos_len <= n:
        is_df = df.iloc[start : start + is_len].reset_index(drop=True)
        oos_df = df.iloc[start + is_len : start + is_len + oos_len].reset_index(drop=True)

        is_trades = backtest_trend(is_df, timeframe, config, params)
        oos_trades = backtest_trend(oos_df, timeframe, config, params)
        all_oos_trades.extend(oos_trades)

        is_m = calc_metrics(pd.Series([t.ret for t in is_trades]).to_numpy())
        oos_m = calc_metrics(pd.Series([t.ret for t in oos_trades]).to_numpy())
        rows.append(
            {
                "strategy": "trend",
                "timeframe": timeframe,
                "config": config,
                "fold": fold,
                "is_start": str(is_df.iloc[0]["timestamp"]),
                "is_end": str(is_df.iloc[-1]["timestamp"]),
                "oos_start": str(oos_df.iloc[0]["timestamp"]),
                "oos_end": str(oos_df.iloc[-1]["timestamp"]),
                "is_trades": is_m["trades"],
                "is_pf": is_m["pf"],
                "is_dd": is_m["dd"],
                "is_win_rate": is_m["win_rate"],
                "is_expectancy": is_m["expectancy"],
                "oos_trades": oos_m["trades"],
                "oos_pf": oos_m["pf"],
                "oos_dd": oos_m["dd"],
                "oos_win_rate": oos_m["win_rate"],
                "oos_expectancy": oos_m["expectancy"],
            }
        )
        fold += 1
        start += step

    return pd.DataFrame(rows), all_oos_trades


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="data/processed")
    parser.add_argument("--reports-dir", default="reports")
    parser.add_argument("--params-file", default="reports/best_params_phase2.csv")
    parser.add_argument("--is-ratio", type=float, default=0.7)
    parser.add_argument("--oos-ratio", type=float, default=0.15)
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    reports_dir = Path(args.reports_dir)
    params_df = pd.read_csv(args.params_file)

    trend_rows = params_df[(params_df["strategy"] == "trend") & (params_df["config"] != "no_candidate")]
    if trend_rows.empty:
        print("No trend candidates found in params file.")
        return

    all_folds = []
    overall_rows = []
    for _, row in trend_rows.iterrows():
        timeframe = row["timeframe"]
        config = row["config"]
        data_path = data_dir / f"xauusd_{timeframe}.csv"
        if not data_path.exists():
            continue
        df = indicators(load_ohlc(data_path))
        params = row_to_trend_params(row)
        fold_df, oos_trades = walkforward_for_trend(df, timeframe, config, params, args.is_ratio, args.oos_ratio)
        if fold_df.empty:
            continue
        all_folds.append(fold_df)
        oos_metrics = calc_metrics(pd.Series([t.ret for t in oos_trades]).to_numpy())
        overall_rows.append(
            {
                "strategy": "trend",
                "timeframe": timeframe,
                "config": config,
                "folds": int(len(fold_df)),
                "oos_trades": oos_metrics["trades"],
                "oos_pf": oos_metrics["pf"],
                "oos_dd": oos_metrics["dd"],
                "oos_win_rate": oos_metrics["win_rate"],
                "oos_expectancy": oos_metrics["expectancy"],
            }
        )

    if not all_folds:
        print("No walkforward outputs were generated.")
        return

    folds_out = pd.concat(all_folds, ignore_index=True)
    overall_out = pd.DataFrame(overall_rows).sort_values(["timeframe"]).reset_index(drop=True)

    reports_dir.mkdir(parents=True, exist_ok=True)
    folds_out.to_csv(reports_dir / "walkforward_folds_phase2.csv", index=False, encoding="utf-8-sig")
    overall_out.to_csv(reports_dir / "walkforward_summary_phase2.csv", index=False, encoding="utf-8-sig")

    md_summary = overall_out.rename(
        columns={"oos_trades": "trades", "oos_pf": "pf", "oos_dd": "dd", "oos_win_rate": "win_rate", "oos_expectancy": "expectancy"}
    )[["strategy", "timeframe", "trades", "pf", "dd", "win_rate", "expectancy"]]
    write_markdown(md_summary, reports_dir / "walkforward_summary_phase2.md", "Walkforward Summary (Phase 2 / Trend)")

    print(f"saved: {reports_dir / 'walkforward_folds_phase2.csv'}")
    print(f"saved: {reports_dir / 'walkforward_summary_phase2.csv'}")
    print(f"saved: {reports_dir / 'walkforward_summary_phase2.md'}")


if __name__ == "__main__":
    main()

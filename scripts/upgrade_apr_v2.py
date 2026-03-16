import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from backtest_phase2 import calc_metrics, indicators, load_ohlc


@dataclass
class Trade:
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    side: str
    ret: float


def in_session(ts: pd.Timestamp, start_hour: int, end_hour: int) -> bool:
    h = ts.hour
    if start_hour <= end_hour:
        return start_hour <= h < end_hour
    return h >= start_hour or h < end_hour


def backtest_hybrid_1h(df: pd.DataFrame, p: dict) -> list[Trade]:
    work = df.copy()
    ef = f"ema_{p['ema_fast']}"
    es = f"ema_{p['ema_slow']}"
    if ef not in work.columns:
        work[ef] = work["close"].ewm(span=int(p["ema_fast"]), adjust=False).mean()
    if es not in work.columns:
        work[es] = work["close"].ewm(span=int(p["ema_slow"]), adjust=False).mean()

    trades: list[Trade] = []
    i = 20
    while i < len(work) - 1:
        row = work.iloc[i]
        if pd.isna(row["atr"]) or pd.isna(row["adx"]) or pd.isna(row["rsi"]) or pd.isna(row["bb_mid"]) or pd.isna(row["bb_std"]):
            i += 1
            continue
        if not in_session(row["timestamp"], int(p["session_start"]), int(p["session_end"])):
            i += 1
            continue
        if pd.isna(row["atr_pct"]) or pd.isna(row["atr_pct_med20"]) or row["atr_pct_med20"] <= 0:
            i += 1
            continue
        vol_ratio = float(row["atr_pct"] / row["atr_pct_med20"])
        if vol_ratio < p["vol_min"] or vol_ratio > p["vol_max"]:
            i += 1
            continue

        side = None
        mode = None
        adx = float(row["adx"])
        # Trend regime
        if adx >= p["adx_trend_min"]:
            if row[ef] > row[es] and row["close"] > row[ef]:
                side = "long"
                mode = "trend"
            elif row[ef] < row[es] and row["close"] < row[ef]:
                side = "short"
                mode = "trend"
        # Range regime
        elif adx <= p["adx_range_max"]:
            bb_up = float(row["bb_mid"] + p["bb_sigma"] * row["bb_std"])
            bb_lo = float(row["bb_mid"] - p["bb_sigma"] * row["bb_std"])
            if row["close"] <= bb_lo and row["rsi"] <= p["rsi_low"]:
                side = "long"
                mode = "range"
            elif row["close"] >= bb_up and row["rsi"] >= p["rsi_high"]:
                side = "short"
                mode = "range"
        if side is None:
            i += 1
            continue

        entry_i = i + 1
        if entry_i >= len(work):
            break
        entry = float(work.iloc[entry_i]["open"])
        atr = float(row["atr"])
        if mode == "trend":
            sl_dist = p["trend_sl_atr"] * atr
            tp_dist = p["trend_rr"] * sl_dist
            max_hold = int(p["trend_max_hold"])
            tp = entry + tp_dist if side == "long" else entry - tp_dist
        else:
            sl_dist = p["range_sl_atr"] * atr
            max_hold = int(p["range_max_hold"])
            tp = float(row["bb_mid"])

        sl = entry - sl_dist if side == "long" else entry + sl_dist
        exit_i = entry_i
        exit_px = float(work.iloc[entry_i]["close"])
        for j in range(entry_i, min(entry_i + max_hold, len(work))):
            hi, lo, cl = float(work.iloc[j]["high"]), float(work.iloc[j]["low"]), float(work.iloc[j]["close"])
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
        trades.append(Trade(entry_time=work.iloc[entry_i]["timestamp"], exit_time=work.iloc[exit_i]["timestamp"], side=side, ret=ret))
        i = exit_i + 1
    return trades


def walkforward_eval(df: pd.DataFrame, params: dict, is_ratio: float, oos_ratio: float) -> dict:
    n = len(df)
    is_len = max(int(n * is_ratio), 300)
    oos_len = max(int(n * oos_ratio), 80)
    start = 0
    folds = 0
    oos_rets = []
    oos_days = 0.0
    while start + is_len + oos_len <= n:
        oos_df = df.iloc[start + is_len : start + is_len + oos_len].reset_index(drop=True)
        tr = backtest_hybrid_1h(oos_df, params)
        oos_rets.extend([t.ret for t in tr])
        folds += 1
        if len(oos_df) >= 2:
            oos_days += (oos_df.iloc[-1]["timestamp"] - oos_df.iloc[0]["timestamp"]).total_seconds() / 86400.0
        start += oos_len
    m = calc_metrics(np.array(oos_rets))
    tpm = (m["trades"] / oos_days) * 30.0 if oos_days > 0 else 0.0
    return {"folds": folds, "oos_days": oos_days, "trades_per_month": tpm, **m}


def est_apr(expectancy_pct: float, trades_per_month: float, stake_frac: float, fee_rate: float) -> float:
    monthly = trades_per_month * (stake_frac * (expectancy_pct / 100.0 - fee_rate))
    return monthly * 12.0 * 100.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-file", default="data/processed/xauusd_1h.csv")
    parser.add_argument("--out-dir", default="reports")
    parser.add_argument("--stake-frac", type=float, default=0.30)
    parser.add_argument("--fee-rate-roundtrip", type=float, default=0.00006)
    parser.add_argument("--is-ratio", type=float, default=0.7)
    parser.add_argument("--oos-ratio", type=float, default=0.15)
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    df = indicators(load_ohlc(Path(args.data_file)))

    grid_rows = []
    idx = 0
    for ema_fast, ema_slow in [(21, 89), (34, 144)]:
        for adx_trend_min in [22, 24]:
            for adx_range_max in [16, 18]:
                for trend_sl_atr in [1.5, 1.8]:
                    for trend_rr in [2.0, 2.5]:
                        for trend_max_hold in [8, 12]:
                            for range_sl_atr in [0.8, 1.0]:
                                for range_max_hold in [8]:
                                    for bb_sigma in [1.8, 2.0]:
                                        for rsi_low, rsi_high in [(35, 65)]:
                                            for session_start, session_end in [(10, 18), (11, 19)]:
                                                for vol_min, vol_max in [(0.7, 1.6), (0.8, 1.8)]:
                                                    params = {
                                                        "ema_fast": ema_fast,
                                                        "ema_slow": ema_slow,
                                                        "adx_trend_min": adx_trend_min,
                                                        "adx_range_max": adx_range_max,
                                                        "trend_sl_atr": trend_sl_atr,
                                                        "trend_rr": trend_rr,
                                                        "trend_max_hold": trend_max_hold,
                                                        "range_sl_atr": range_sl_atr,
                                                        "range_max_hold": range_max_hold,
                                                        "bb_sigma": bb_sigma,
                                                        "rsi_low": rsi_low,
                                                        "rsi_high": rsi_high,
                                                        "session_start": session_start,
                                                        "session_end": session_end,
                                                        "vol_min": vol_min,
                                                        "vol_max": vol_max,
                                                    }
                                                    wf = walkforward_eval(df, params, args.is_ratio, args.oos_ratio)
                                                    apr = est_apr(wf["expectancy"], wf["trades_per_month"], args.stake_frac, args.fee_rate_roundtrip)
                                                    grid_rows.append({"config": f"hyb_{idx:05d}", **params, **wf, "est_apr_pct": apr})
                                                    idx += 1

    grid = pd.DataFrame(grid_rows)
    filtered = grid[(grid["trades"] >= 20) & (grid["dd"] <= 10)].copy()
    filtered = filtered.sort_values(["est_apr_pct", "expectancy", "pf"], ascending=[False, False, False]).reset_index(drop=True)
    grid.to_csv(out_dir / "apr_upgrade_v2_grid.csv", index=False, encoding="utf-8-sig")
    filtered.head(30).to_csv(out_dir / "apr_upgrade_v2_top30.csv", index=False, encoding="utf-8-sig")

    if filtered.empty:
        print("No eligible candidates found.")
        return

    top = filtered.iloc[0]
    md_lines = [
        "# APR Upgrade v2 (Hybrid 1h)",
        "",
        "## Best Candidate",
        f"- config: `{top['config']}`",
        f"- est_apr_pct (stake {args.stake_frac*100:.0f}%): `{top['est_apr_pct']:.2f}%`",
        f"- trades/month: `{top['trades_per_month']:.2f}`",
        f"- OOS PF: `{top['pf']:.2f}`",
        f"- OOS DD: `{top['dd']:.2f}%`",
        f"- OOS win_rate: `{top['win_rate']:.2f}%`",
        f"- OOS expectancy: `{top['expectancy']:.4f}%`",
        "",
        "## Parameters",
    ]
    for k in [
        "ema_fast",
        "ema_slow",
        "adx_trend_min",
        "adx_range_max",
        "trend_sl_atr",
        "trend_rr",
        "trend_max_hold",
        "range_sl_atr",
        "range_max_hold",
        "bb_sigma",
        "rsi_low",
        "rsi_high",
        "session_start",
        "session_end",
        "vol_min",
        "vol_max",
    ]:
        md_lines.append(f"- {k}: `{top[k]}`")
    md_lines.append("")
    md_lines.append("## Files")
    md_lines.append("- `reports/apr_upgrade_v2_grid.csv`")
    md_lines.append("- `reports/apr_upgrade_v2_top30.csv`")
    (out_dir / "apr_upgrade_v2.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"saved: {out_dir / 'apr_upgrade_v2_grid.csv'}")
    print(f"saved: {out_dir / 'apr_upgrade_v2_top30.csv'}")
    print(f"saved: {out_dir / 'apr_upgrade_v2.md'}")
    print(filtered.head(5)[["config", "est_apr_pct", "trades_per_month", "pf", "dd", "win_rate", "expectancy"]].to_string(index=False))


if __name__ == "__main__":
    main()

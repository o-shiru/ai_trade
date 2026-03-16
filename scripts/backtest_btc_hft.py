import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


@dataclass
class Trade:
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    mode: str
    side: str
    ret_gross: float
    ret_net: float


def load_df(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df.sort_values("timestamp").reset_index(drop=True)


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    c, h, l = out["close"], out["high"], out["low"]
    out["ema_fast"] = c.ewm(span=21, adjust=False).mean()
    out["ema_slow"] = c.ewm(span=89, adjust=False).mean()
    out["atr"] = (pd.concat([(h - l), (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1)).max(axis=1).rolling(14).mean()
    out["atr_pct"] = out["atr"] / c.replace(0, np.nan)
    out["atr_pct_med20"] = out["atr_pct"].rolling(20).median()

    up = c.diff().clip(lower=0)
    down = (-c.diff()).clip(lower=0)
    rs = up.rolling(14).mean() / down.rolling(14).mean().replace(0, np.nan)
    out["rsi"] = 100 - (100 / (1 + rs))

    pdi = ((h.diff().clip(lower=0)).ewm(alpha=1 / 14, adjust=False).mean() / out["atr"]) * 100
    ndi = (((-l.diff()).clip(lower=0)).ewm(alpha=1 / 14, adjust=False).mean() / out["atr"]) * 100
    dx = ((pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan)) * 100
    out["adx"] = dx.ewm(alpha=1 / 14, adjust=False).mean()

    out["bb_mid"] = c.rolling(20).mean()
    bb_std = c.rolling(20).std()
    out["bb_up"] = out["bb_mid"] + 2.0 * bb_std
    out["bb_lo"] = out["bb_mid"] - 2.0 * bb_std
    return out


def in_session(ts: pd.Timestamp, start_hour: int, end_hour: int) -> bool:
    h = ts.hour
    if start_hour <= end_hour:
        return start_hour <= h < end_hour
    return h >= start_hour or h < end_hour


def run_strategy(df: pd.DataFrame, p: dict, fee_roundtrip: float) -> list[Trade]:
    trades: list[Trade] = []
    i = 20
    while i < len(df) - 1:
        row = df.iloc[i]
        if pd.isna(row["adx"]) or pd.isna(row["rsi"]) or pd.isna(row["atr"]) or pd.isna(row["bb_mid"]) or pd.isna(row["atr_pct_med20"]):
            i += 1
            continue
        if not in_session(row["timestamp"], int(p["session_start"]), int(p["session_end"])):
            i += 1
            continue
        vr = float(row["atr_pct"] / row["atr_pct_med20"]) if row["atr_pct_med20"] > 0 else np.nan
        if np.isnan(vr) or vr < p["vol_min"] or vr > p["vol_max"]:
            i += 1
            continue

        side = None
        mode = None
        if row["adx"] >= p["adx_trend_min"]:
            if row["close"] > row["ema_fast"] > row["ema_slow"]:
                side, mode = "long", "trend"
            elif row["close"] < row["ema_fast"] < row["ema_slow"]:
                side, mode = "short", "trend"
        elif row["adx"] <= p["adx_range_max"]:
            if row["close"] <= row["bb_lo"] and row["rsi"] <= p["rsi_low"]:
                side, mode = "long", "range"
            elif row["close"] >= row["bb_up"] and row["rsi"] >= p["rsi_high"]:
                side, mode = "short", "range"
        if side is None:
            i += 1
            continue

        entry_i = i + 1
        if entry_i >= len(df):
            break
        entry = float(df.iloc[entry_i]["open"])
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
        exit_px = float(df.iloc[entry_i]["close"])
        for j in range(entry_i, min(entry_i + max_hold, len(df))):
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

        gross = (exit_px - entry) / entry if side == "long" else (entry - exit_px) / entry
        net = gross - fee_roundtrip
        trades.append(
            Trade(
                entry_time=df.iloc[entry_i]["timestamp"],
                exit_time=df.iloc[exit_i]["timestamp"],
                mode=mode,
                side=side,
                ret_gross=float(gross),
                ret_net=float(net),
            )
        )
        i = exit_i + 1
    return trades


def metrics(rets: np.ndarray) -> dict:
    if len(rets) == 0:
        return {"trades": 0, "pf": 0.0, "dd": 0.0, "win_rate": 0.0, "expectancy": 0.0}
    wins = rets[rets > 0].sum()
    losses = -rets[rets < 0].sum()
    pf = wins / losses if losses > 0 else np.inf
    eq = (1 + pd.Series(rets)).cumprod()
    dd = ((eq / eq.cummax()) - 1).min()
    return {
        "trades": int(len(rets)),
        "pf": float(pf if np.isfinite(pf) else 999.0),
        "dd": float(abs(dd) * 100),
        "win_rate": float((rets > 0).mean() * 100),
        "expectancy": float(rets.mean() * 100),
    }


def walkforward(df: pd.DataFrame, p: dict, fee_roundtrip: float, is_ratio: float, oos_ratio: float) -> dict:
    n = len(df)
    is_len = max(int(n * is_ratio), 1000)
    oos_len = max(int(n * oos_ratio), 350)
    start = 0
    folds = 0
    oos_rets = []
    oos_days = 0.0
    while start + is_len + oos_len <= n:
        oos = df.iloc[start + is_len : start + is_len + oos_len].reset_index(drop=True)
        tr = run_strategy(oos, p, fee_roundtrip)
        oos_rets.extend([t.ret_net for t in tr])
        if len(oos) >= 2:
            oos_days += (oos.iloc[-1]["timestamp"] - oos.iloc[0]["timestamp"]).total_seconds() / 86400.0
        folds += 1
        start += oos_len
    m = metrics(np.array(oos_rets))
    tpm = (m["trades"] / oos_days) * 30 if oos_days > 0 else 0.0
    return {"folds": folds, "oos_days": oos_days, "trades_per_month": tpm, **m}


def est_apr(trades_per_month: float, expectancy_pct: float, stake_frac: float) -> float:
    return trades_per_month * stake_frac * (expectancy_pct / 100.0) * 12.0 * 100.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-file", default="data/processed/btc_usdt_15m.csv")
    parser.add_argument("--out-dir", default="reports")
    parser.add_argument("--fee-roundtrip", type=float, default=0.001)  # taker 0.05% one-way
    parser.add_argument("--stake-frac", type=float, default=0.30)
    parser.add_argument("--is-ratio", type=float, default=0.7)
    parser.add_argument("--oos-ratio", type=float, default=0.15)
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    df = add_indicators(load_df(Path(args.data_file)))

    rows = []
    idx = 0
    for adx_trend_min in [28, 32]:
        for adx_range_max in [10]:
            for trend_sl_atr in [1.0, 1.2]:
                for trend_rr in [3.0, 3.5]:
                    for trend_max_hold in [12, 16]:
                        for range_sl_atr in [0.8]:
                            for range_max_hold in [6]:
                                for bb_sigma in [1.8]:
                                    for rsi_low, rsi_high in [(35, 65)]:
                                        for session_start, session_end in [(8, 16), (16, 24)]:
                                            for vol_min, vol_max in [(0.9, 2.0), (1.0, 2.2)]:
                                                p = {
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
                                                wf = walkforward(
                                                    df, p, fee_roundtrip=args.fee_roundtrip, is_ratio=args.is_ratio, oos_ratio=args.oos_ratio
                                                )
                                                apr = est_apr(wf["trades_per_month"], wf["expectancy"], args.stake_frac)
                                                rows.append({"config": f"btc_hft_{idx:05d}", **p, **wf, "est_apr_pct": apr})
                                                idx += 1

    grid = pd.DataFrame(rows)
    eligible = grid[(grid["trades"] >= 40) & (grid["dd"] <= 18)].copy()
    eligible = eligible.sort_values(["est_apr_pct", "expectancy", "pf"], ascending=[False, False, False]).reset_index(drop=True)
    grid.to_csv(out_dir / "btc_hft_grid.csv", index=False, encoding="utf-8-sig")
    eligible.head(50).to_csv(out_dir / "btc_hft_top50.csv", index=False, encoding="utf-8-sig")

    if eligible.empty:
        print("No eligible candidates found.")
        return

    top = eligible.iloc[0]
    md = [
        "# BTC HFT Strategy Result",
        "",
        "## Best Candidate",
        f"- config: `{top['config']}`",
        f"- est_apr_pct (stake {args.stake_frac*100:.0f}%): `{top['est_apr_pct']:.2f}%`",
        f"- trades/month: `{top['trades_per_month']:.2f}`",
        f"- OOS PF: `{top['pf']:.2f}`",
        f"- OOS DD: `{top['dd']:.2f}%`",
        f"- OOS win_rate: `{top['win_rate']:.2f}%`",
        f"- OOS expectancy (after roundtrip fee 0.10%): `{top['expectancy']:.4f}%`",
        "",
        "## Parameters",
    ]
    for k in [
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
        md.append(f"- {k}: `{top[k]}`")
    md.append("")
    md.append("## Notes")
    md.append("- Fee assumption: taker one-way 0.05% (roundtrip 0.10%) included in expectancy.")
    md.append("- Dataset: BTC-USDT 15m on BingX.")
    (out_dir / "btc_hft_result.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    print(f"saved: {out_dir / 'btc_hft_grid.csv'}")
    print(f"saved: {out_dir / 'btc_hft_top50.csv'}")
    print(f"saved: {out_dir / 'btc_hft_result.md'}")
    print(eligible.head(5)[["config", "est_apr_pct", "trades_per_month", "pf", "dd", "win_rate", "expectancy"]].to_string(index=False))


if __name__ == "__main__":
    main()

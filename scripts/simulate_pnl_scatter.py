import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from backtest_phase2 import indicators, load_ohlc
from walkforward_phase2 import row_to_trend_params, walkforward_for_trend


def load_oos_trade_returns(params_file: Path, data_file: Path, is_ratio: float, oos_ratio: float) -> tuple[np.ndarray, float]:
    params_df = pd.read_csv(params_file)
    row = params_df[(params_df["strategy"] == "trend") & (params_df["timeframe"] == "1h") & (params_df["config"] == "trend_097")]
    if row.empty:
        raise ValueError("trend_097 not found in params file")
    row = row.iloc[0]
    params = row_to_trend_params(row)

    df = indicators(load_ohlc(data_file))
    folds_df, oos_trades = walkforward_for_trend(df, "1h", "trend_097", params, is_ratio, oos_ratio)
    if len(oos_trades) == 0:
        raise ValueError("No OOS trades found")

    rets = np.array([t.ret for t in oos_trades], dtype=float)
    days = 0.0
    for _, r in folds_df.iterrows():
        a = pd.to_datetime(r["oos_start"], utc=True)
        b = pd.to_datetime(r["oos_end"], utc=True)
        days += (b - a).total_seconds() / 86400.0
    trades_per_month = (len(rets) / days) * 30.0 if days > 0 else 0.0
    return rets, trades_per_month


def simulate_paths(
    trade_rets: np.ndarray,
    trades_per_month: float,
    years: int,
    n_sims: int,
    initial_capital: float,
    stake_frac: float,
    fee_rate_roundtrip: float,
    seed: int,
) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    months = years * 12
    equity = np.full((n_sims, months + 1), initial_capital, dtype=float)

    for i in range(n_sims):
        cap = initial_capital
        for m in range(1, months + 1):
            n_trades = rng.poisson(trades_per_month)
            if n_trades > 0:
                sampled = rng.choice(trade_rets, size=n_trades, replace=True)
                for r in sampled:
                    cap += cap * stake_frac * (r - fee_rate_roundtrip)
                    if cap <= 0:
                        cap = 0.0
                        break
            equity[i, m] = cap
    pnl = equity[:, -1] - initial_capital
    return equity, pnl


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--params-file", default="reports/best_params_phase2.csv")
    parser.add_argument("--data-file", default="data/processed/xauusd_1h.csv")
    parser.add_argument("--out-dir", default="reports")
    parser.add_argument("--years", type=int, default=3)
    parser.add_argument("--n-sims", type=int, default=5000)
    parser.add_argument("--initial-capital", type=float, default=1000.0)
    parser.add_argument("--stake-frac", type=float, default=0.30)
    parser.add_argument("--fee-rate-roundtrip", type=float, default=0.00006)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--is-ratio", type=float, default=0.7)
    parser.add_argument("--oos-ratio", type=float, default=0.15)
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    trade_rets, tpm = load_oos_trade_returns(
        Path(args.params_file), Path(args.data_file), args.is_ratio, args.oos_ratio
    )
    equity, pnl = simulate_paths(
        trade_rets=trade_rets,
        trades_per_month=tpm,
        years=args.years,
        n_sims=args.n_sims,
        initial_capital=args.initial_capital,
        stake_frac=args.stake_frac,
        fee_rate_roundtrip=args.fee_rate_roundtrip,
        seed=args.seed,
    )

    months = args.years * 12
    # Downsample points for readability
    rng = np.random.default_rng(args.seed + 1)
    sampled_ids = rng.choice(np.arange(args.n_sims), size=min(500, args.n_sims), replace=False)
    x = np.tile(np.arange(0, months + 1), len(sampled_ids))
    y = equity[sampled_ids, :].reshape(-1)

    plt.figure(figsize=(11, 6))
    plt.scatter(x, y, s=4, alpha=0.18, color="#1f77b4", edgecolors="none")
    med = np.median(equity, axis=0)
    p10 = np.percentile(equity, 10, axis=0)
    p90 = np.percentile(equity, 90, axis=0)
    plt.plot(np.arange(months + 1), med, color="#d62728", linewidth=2, label="Median")
    plt.plot(np.arange(months + 1), p10, color="#2ca02c", linewidth=1.5, linestyle="--", label="P10 / P90")
    plt.plot(np.arange(months + 1), p90, color="#2ca02c", linewidth=1.5, linestyle="--")
    plt.title("trend_097 (1h) Monte Carlo: 3-Year Equity Scatter (Stake 30%)")
    plt.xlabel("Month")
    plt.ylabel("Equity (USD)")
    plt.legend()
    plt.grid(alpha=0.2)
    plt.tight_layout()

    fig_path = out_dir / "trend_097_equity_scatter_3y_30pct.png"
    plt.savefig(fig_path, dpi=150)
    plt.close()

    summary = {
        "years": args.years,
        "n_sims": args.n_sims,
        "initial_capital": args.initial_capital,
        "stake_frac": args.stake_frac,
        "fee_rate_roundtrip": args.fee_rate_roundtrip,
        "trades_per_month_est": tpm,
        "trade_samples_oos": len(trade_rets),
        "final_equity_p10": float(np.percentile(equity[:, -1], 10)),
        "final_equity_p50": float(np.percentile(equity[:, -1], 50)),
        "final_equity_p90": float(np.percentile(equity[:, -1], 90)),
        "final_pnl_p10": float(np.percentile(pnl, 10)),
        "final_pnl_p50": float(np.percentile(pnl, 50)),
        "final_pnl_p90": float(np.percentile(pnl, 90)),
        "prob_profit": float((pnl > 0).mean()),
        "prob_drawdown_20pct_or_more": float(((equity.min(axis=1) / args.initial_capital) <= 0.8).mean()),
    }

    pd.DataFrame([summary]).to_csv(out_dir / "trend_097_mc_summary_3y_30pct.csv", index=False, encoding="utf-8-sig")
    print(f"saved: {fig_path}")
    print(f"saved: {out_dir / 'trend_097_mc_summary_3y_30pct.csv'}")
    print(summary)


if __name__ == "__main__":
    main()

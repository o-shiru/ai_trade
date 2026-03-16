import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from backtest_btc_hft import add_indicators as add_indicators_btc
from backtest_btc_hft import load_df as load_btc_df
from backtest_btc_hft import run_strategy as run_btc_strategy
from backtest_phase2 import indicators as add_indicators_xau
from backtest_phase2 import load_ohlc as load_xau_df
from upgrade_apr_v2 import backtest_hybrid_1h


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def simulate_equity(
    rets: np.ndarray,
    trades_per_month: float,
    years: int,
    n_sims: int,
    initial_capital: float,
    stake_frac: float,
    seed: int,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    months = years * 12
    eq = np.full((n_sims, months + 1), initial_capital, dtype=float)
    for i in range(n_sims):
        cap = initial_capital
        for m in range(1, months + 1):
            n_trades = rng.poisson(trades_per_month)
            if n_trades > 0:
                sampled = rng.choice(rets, size=n_trades, replace=True)
                for r in sampled:
                    cap += cap * stake_frac * r
                    if cap <= 0:
                        cap = 0.0
                        break
            eq[i, m] = cap
    return eq


def plot_scatter(equity: np.ndarray, title: str, out_path: Path, seed: int) -> None:
    months = equity.shape[1] - 1
    rng = np.random.default_rng(seed)
    sample_ids = rng.choice(np.arange(equity.shape[0]), size=min(500, equity.shape[0]), replace=False)
    x = np.tile(np.arange(0, months + 1), len(sample_ids))
    y = equity[sample_ids, :].reshape(-1)

    plt.figure(figsize=(11, 6))
    plt.scatter(x, y, s=4, alpha=0.18, color="#1f77b4", edgecolors="none")
    med = np.median(equity, axis=0)
    p10 = np.percentile(equity, 10, axis=0)
    p90 = np.percentile(equity, 90, axis=0)
    plt.plot(np.arange(months + 1), med, color="#d62728", linewidth=2, label="Median")
    plt.plot(np.arange(months + 1), p10, color="#2ca02c", linewidth=1.5, linestyle="--", label="P10 / P90")
    plt.plot(np.arange(months + 1), p90, color="#2ca02c", linewidth=1.5, linestyle="--")
    plt.title(title)
    plt.xlabel("Month")
    plt.ylabel("Equity (USD)")
    plt.legend()
    plt.grid(alpha=0.2)
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.close()


def summarize_equity(equity: np.ndarray, initial_capital: float) -> dict:
    final_eq = equity[:, -1]
    pnl = final_eq - initial_capital
    min_ratio = equity.min(axis=1) / initial_capital
    return {
        "final_equity_p10": float(np.percentile(final_eq, 10)),
        "final_equity_p50": float(np.percentile(final_eq, 50)),
        "final_equity_p90": float(np.percentile(final_eq, 90)),
        "final_pnl_p10": float(np.percentile(pnl, 10)),
        "final_pnl_p50": float(np.percentile(pnl, 50)),
        "final_pnl_p90": float(np.percentile(pnl, 90)),
        "prob_profit": float((pnl > 0).mean()),
        "prob_drawdown_20pct_or_more": float((min_ratio <= 0.8).mean()),
    }


def collect_btc_oos_returns(
    data_file: Path,
    params: dict,
    fee_roundtrip: float,
    is_ratio: float,
    oos_ratio: float,
) -> tuple[np.ndarray, float]:
    df = add_indicators_btc(load_btc_df(data_file))
    n = len(df)
    is_len = max(int(n * is_ratio), 1000)
    oos_len = max(int(n * oos_ratio), 350)
    start = 0
    rets = []
    oos_days = 0.0
    while start + is_len + oos_len <= n:
        oos = df.iloc[start + is_len : start + is_len + oos_len].reset_index(drop=True)
        tr = run_btc_strategy(oos, params, fee_roundtrip=fee_roundtrip)
        rets.extend([t.ret_net for t in tr])
        if len(oos) >= 2:
            oos_days += (oos.iloc[-1]["timestamp"] - oos.iloc[0]["timestamp"]).total_seconds() / 86400.0
        start += oos_len
    rets = np.array(rets, dtype=float)
    tpm = (len(rets) / oos_days) * 30.0 if oos_days > 0 else 0.0
    return rets, tpm


def collect_xau_oos_returns(
    data_file: Path,
    params: dict,
    fee_roundtrip: float,
    is_ratio: float,
    oos_ratio: float,
) -> tuple[np.ndarray, float]:
    df = add_indicators_xau(load_xau_df(data_file))
    n = len(df)
    is_len = max(int(n * is_ratio), 300)
    oos_len = max(int(n * oos_ratio), 80)
    start = 0
    rets = []
    oos_days = 0.0
    while start + is_len + oos_len <= n:
        oos = df.iloc[start + is_len : start + is_len + oos_len].reset_index(drop=True)
        tr = backtest_hybrid_1h(oos, params)
        rets.extend([t.ret - fee_roundtrip for t in tr])  # fee adjusted net return
        if len(oos) >= 2:
            oos_days += (oos.iloc[-1]["timestamp"] - oos.iloc[0]["timestamp"]).total_seconds() / 86400.0
        start += oos_len
    rets = np.array(rets, dtype=float)
    tpm = (len(rets) / oos_days) * 30.0 if oos_days > 0 else 0.0
    return rets, tpm


def simulate_portfolio(
    btc_rets: np.ndarray,
    btc_tpm: float,
    btc_stake: float,
    xau_rets: np.ndarray,
    xau_tpm: float,
    xau_stake: float,
    years: int,
    n_sims: int,
    initial_capital: float,
    seed: int,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    months = years * 12
    eq = np.full((n_sims, months + 1), initial_capital, dtype=float)
    for i in range(n_sims):
        cap = initial_capital
        for m in range(1, months + 1):
            n_btc = rng.poisson(btc_tpm)
            n_xau = rng.poisson(xau_tpm)
            sampled = []
            if n_btc > 0:
                sampled.extend([(btc_stake, r) for r in rng.choice(btc_rets, size=n_btc, replace=True)])
            if n_xau > 0:
                sampled.extend([(xau_stake, r) for r in rng.choice(xau_rets, size=n_xau, replace=True)])
            rng.shuffle(sampled)
            for stake, r in sampled:
                cap += cap * stake * r
                if cap <= 0:
                    cap = 0.0
                    break
            eq[i, m] = cap
    return eq


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--years", type=int, default=3)
    parser.add_argument("--n-sims", type=int, default=5000)
    parser.add_argument("--initial-capital", type=float, default=1000.0)
    parser.add_argument("--is-ratio", type=float, default=0.7)
    parser.add_argument("--oos-ratio", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", default="reports")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    btc_active = load_json(Path("configs/active_strategy_btc_hft.json"))
    xau_active = load_json(Path("configs/active_strategy.json"))

    btc_rets, btc_tpm = collect_btc_oos_returns(
        data_file=Path("data/processed/btc_usdt_15m.csv"),
        params=btc_active["parameters"],
        fee_roundtrip=float(btc_active["fee"]["roundtrip"]),
        is_ratio=args.is_ratio,
        oos_ratio=args.oos_ratio,
    )
    if len(btc_rets) == 0:
        raise ValueError("No BTC OOS trades found for simulation")

    btc_eq = simulate_equity(
        rets=btc_rets,
        trades_per_month=btc_tpm,
        years=args.years,
        n_sims=args.n_sims,
        initial_capital=args.initial_capital,
        stake_frac=float(btc_active["position_sizing"]["stake_fraction_default"]),
        seed=args.seed,
    )
    btc_fig = out_dir / "btc_hft_equity_scatter_3y_30pct.png"
    plot_scatter(btc_eq, "BTC HFT (btc_hft_00034) 3-Year Equity Scatter (Stake 30%)", btc_fig, args.seed + 1)
    btc_summary = {
        "strategy": "btc_hft_00034",
        "years": args.years,
        "n_sims": args.n_sims,
        "initial_capital": args.initial_capital,
        "stake_frac": float(btc_active["position_sizing"]["stake_fraction_default"]),
        "trades_per_month_est": btc_tpm,
        "trade_samples_oos": int(len(btc_rets)),
        **summarize_equity(btc_eq, args.initial_capital),
    }
    pd.DataFrame([btc_summary]).to_csv(out_dir / "btc_hft_mc_summary_3y_30pct.csv", index=False, encoding="utf-8-sig")

    xau_params = xau_active["parameters"]
    xau_fee = float(xau_active["position_sizing"]["fee_rate_roundtrip"])
    xau_rets, xau_tpm = collect_xau_oos_returns(
        data_file=Path("data/processed/xauusd_1h.csv"),
        params=xau_params,
        fee_roundtrip=xau_fee,
        is_ratio=args.is_ratio,
        oos_ratio=args.oos_ratio,
    )
    if len(xau_rets) == 0:
        raise ValueError("No XAU OOS trades found for portfolio simulation")

    port_eq = simulate_portfolio(
        btc_rets=btc_rets,
        btc_tpm=btc_tpm,
        btc_stake=float(btc_active["position_sizing"]["stake_fraction_default"]),
        xau_rets=xau_rets,
        xau_tpm=xau_tpm,
        xau_stake=float(xau_active["position_sizing"]["stake_fraction_default"]),
        years=args.years,
        n_sims=args.n_sims,
        initial_capital=args.initial_capital,
        seed=args.seed + 7,
    )
    port_fig = out_dir / "portfolio_xau_btc_equity_scatter_3y.png"
    plot_scatter(port_eq, "Portfolio (XAU hyb_00215 + BTC btc_hft_00034) 3-Year Equity Scatter", port_fig, args.seed + 9)
    port_summary = {
        "portfolio": "xau_hyb_00215_plus_btc_hft_00034",
        "years": args.years,
        "n_sims": args.n_sims,
        "initial_capital": args.initial_capital,
        "btc_stake_frac": float(btc_active["position_sizing"]["stake_fraction_default"]),
        "xau_stake_frac": float(xau_active["position_sizing"]["stake_fraction_default"]),
        "btc_trades_per_month_est": btc_tpm,
        "xau_trades_per_month_est": xau_tpm,
        "btc_trade_samples_oos": int(len(btc_rets)),
        "xau_trade_samples_oos": int(len(xau_rets)),
        **summarize_equity(port_eq, args.initial_capital),
    }
    pd.DataFrame([port_summary]).to_csv(out_dir / "portfolio_xau_btc_mc_summary_3y.csv", index=False, encoding="utf-8-sig")

    print(f"saved: {btc_fig}")
    print(f"saved: {out_dir / 'btc_hft_mc_summary_3y_30pct.csv'}")
    print(f"saved: {port_fig}")
    print(f"saved: {out_dir / 'portfolio_xau_btc_mc_summary_3y.csv'}")
    print("btc_summary:", btc_summary)
    print("portfolio_summary:", port_summary)


if __name__ == "__main__":
    main()

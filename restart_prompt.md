# 再開用プロンプト（最新版）

このファイルを読んだら、以下の方針で**即時に作業再開**してください。

## 1. 現在の到達点（完了済み）
- 文字コード/改行ルールを整備
  - `.gitattributes` 追加（`md/txt/yaml/toml=LF`, `csv=CRLF`）
  - Markdownは UTF-8(BOMなし) + LF を前提
- Phase 2 の基盤と検証スクリプトを整備
  - `scripts/backtest_phase2.py`
  - `scripts/walkforward_phase2.py`
  - `reports/backtest_*`, `reports/walkforward_*`
- XAUUSD で APR向上版ロジック（v2）を確立
  - 採用戦略: `hyb_00215`（1h）
  - 設定: `configs/active_strategy.json`
  - 仕様: `reports/hyb_00215_rulebook.md`
- BTCUSDT 15m 高頻度ロジックを新規確立
  - 採用戦略: `btc_hft_00034`
  - 設定: `configs/active_strategy_btc_hft.json`
  - 仕様: `strategies/spec_btc_hft_00034.md`
  - 結果: `reports/btc_hft_result.md`
- 3年モンテカルロ散布図を作成済み
  - XAU: `reports/trend_097_equity_scatter_3y_30pct.png`
  - BTC: `reports/btc_hft_equity_scatter_3y_30pct.png`
  - ポートフォリオ: `reports/portfolio_xau_btc_equity_scatter_3y.png`

## 2. 運用中の主戦略（現時点）
- XAU側
  - `strategy_id`: `hyb_00215`
  - `timeframe`: `1h`
  - `est_apr_pct_at_30pct_stake`: 約 `21.05%`
- BTC側
  - `strategy_id`: `btc_hft_00034`
  - `timeframe`: `15m`
  - `fee`: taker片道 `0.05%`（往復 `0.10%`）
  - `est_apr_pct_at_30pct_stake`: 約 `15.21%`

## 3. 再開直後に行うこと（順番固定）
1. `configs/active_strategy.json` と `configs/active_strategy_btc_hft.json` を読み、採用戦略を確認
2. `reports/hyb_00215_rulebook.md` と `strategies/spec_btc_hft_00034.md` を読み、実装ルールを再確認
3. `reports/portfolio_xau_btc_mc_summary_3y.csv` を確認し、ポートフォリオ前提の期待値と下振れ幅を確認
4. 必要なら最適化を再実行（XAU/BTCどちらか片方ずつ）
5. 実運用に向けて、執行コードが `configs/active_strategy*.json` を読むよう接続

## 4. 実行コマンド（必要時）
```bash
# XAU再検証
python scripts/walkforward_phase2.py
python scripts/upgrade_apr_v2.py --stake-frac 0.30 --fee-rate-roundtrip 0.00006

# BTC再検証（手数料込み）
python scripts/backtest_btc_hft.py --fee-roundtrip 0.001 --stake-frac 0.30

# 3年シミュレーション（BTC単体＋XAU/BTCポートフォリオ）
python scripts/simulate_btc_and_portfolio.py --years 3 --n-sims 5000 --initial-capital 1000
```

## 5. 重要条件
- 以後の検証は必ず手数料込みで評価すること
  - XAU: 往復 `0.006%`
  - BTC: 往復 `0.10%`
- 高頻度側（BTC）は勝率より期待値とPF/DDバランスを優先する
- 新規ロジック追加時は、必ず `configs/active_strategy_*.json` とルールブックを同時更新する

## 6. 再開時の最初の発話ルール
- 最初に「XAU/BTCの採用戦略設定確認から再開する」と宣言し、すぐ作業に入ること
- 提案だけで止まらず、必要なファイル更新・検証実行まで進めること

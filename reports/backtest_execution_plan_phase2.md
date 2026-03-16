# Backtest Execution Plan (Phase 2)

## 1. 対象戦略
- `strategies/spec_trend_xauusd.md`
- `strategies/spec_range_xauusd.md`

## 2. 目的
- Phase 2で作成した2戦略を同一条件で比較し、Phase 3へ進める候補を選定する。
- 最低採用基準: `PF >= 1.5`, `DD <= 10%`, `勝率 >= 50%`, `期待値 > 0`。

## 3. データと前処理
- 入力データ:
  - `data/processed/xauusd_15m.csv`
  - `data/processed/xauusd_1h.csv`
- 前提:
  - タイムゾーンはUTCで統一
  - 欠損・重複は `scripts/prepare_ohlc.py` 済みデータを使用
- 期間:
  - 直近1か月（テンプレート方針に準拠）

## 4. 検証プロトコル
- Step 1: 単純バックテスト
  - 15m/1h それぞれで trend・range を実行
  - 取引コスト（スプレッド/手数料）を固定値で反映
- Step 2: パラメータ比較
  - Trend: ADX閾値・EMA期間候補
  - Range: BBσ・RSI閾値候補
  - 過剰最適化防止のため候補数を限定（各2-3パターン）
- Step 3: ウォークフォワード
  - IS:OOS = 3週:1週
  - OOS成績が採用基準を満たすか確認

## 5. 評価指標
- 必須KPI:
  - Profit Factor (PF)
  - Max Drawdown (DD)
  - Win Rate
  - Expectancy
- 補助KPI:
  - 取引回数
  - 平均保有時間
  - 時間帯別損益偏り

## 6. 出力物
- サマリーレポート: `reports/backtest_summary_phase2.md`（次工程で作成）
- 詳細ログ: `reports/backtest_logs/`（次工程で作成）
- 採用判断メモ: `reports/selection_note_phase2.md`（次工程で作成）

## 7. 実行順序
1. 15mで trend/range を同条件で実行
2. 1hで trend/range を同条件で実行
3. 各戦略の上位パラメータでウォークフォワード
4. 採用基準に照らして候補を1-2本へ絞る

## 8. 判定ルール
- 採用:
  - 必須KPIをすべて満たし、OOSで崩れない
- 保留:
  - PFまたは期待値は満たすが、DDか勝率が不足
- 却下:
  - DD超過、またはOOSで一貫して負期待値

## 9. リスクと対策
- リスク: 直近1か月データのみで汎化不足
- 対策: Phase 3で期間拡張と相場局面分割を必須化

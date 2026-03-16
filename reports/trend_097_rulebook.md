# trend_097 ルールブック（実装準拠）

## 1. 戦略概要
- 戦略ID: `trend_097`
- 対象: XAUUSD（取得元は `NCCOGOLD2USD-USDT` 優先）
- 時間足: `1h`
- ロジック種別: トレンドフォロー（EMA + ADX）

## 2. 使用パラメータ
- `ema_fast`: 34
- `ema_slow`: 144
- `adx_min`: 22
- `sl_atr`: 1.8
- `rr`: 2.5
- `max_hold`: 12（バー）
- `session_start`: 10（UTC）
- `session_end`: 18（UTC）
- `vol_min`: 0.8
- `vol_max`: 1.6

## 3. エントリー条件
- 共通フィルター
  - 時間帯が `UTC 10:00-18:00` に入っている
  - `ATR% / ATR%の20本中央値` が `0.8以上 1.6以下`
  - `ADX(14) >= 22`
- Long
  - `EMA34 > EMA144`
  - `close > EMA34`
- Short
  - `EMA34 < EMA144`
  - `close < EMA34`
- 約定価格
  - シグナル次足の `open`

## 4. 利確・損切り
- 損切り幅
  - `SL distance = ATR(14) × 1.8`
- 利確幅
  - `TP distance = SL distance × 2.5`
- 価格位置
  - Long: `SL = entry - SL distance`, `TP = entry + TP distance`
  - Short: `SL = entry + SL distance`, `TP = entry - TP distance`

## 5. 手仕舞いルール
- バーごとに `SL/TP` 到達判定
- `max_hold = 12` 本を超えたら、その時点の `close` でクローズ

## 6. 最新OOS実績（参考）
- PF: `2.1507`
- MaxDD: `2.1944%`
- 勝率: `61.11%`
- 期待値: `0.3457%/trade`
- OOSトレード数: `18`

## 7. 参照元
- パラメータ: `reports/best_params_phase2.csv`
- 実装: `scripts/backtest_phase2.py` の `backtest_trend` と `passes_common_filters`

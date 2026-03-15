# Phase 1 Runbook

## 1. Rawデータ配置
- 取得方針: `BingX API` を優先し、履歴期間が不足する場合は `Yahoo Finance` を使用
- 価格データCSVを `data/raw/` に配置
- 推奨ファイル名:
  - `xauusd_15m_raw.csv`
  - `xauusd_1h_raw.csv`

## 1.1 自動取得（推奨）
```bash
# 必要なら設定（公開OHLCのみなら未設定でも動作する場合あり）
export BINGX_API_KEY=xxxx

python3 scripts/fetch_ohlc.py --config configs/project_config.json
```

- 取得結果レポート: `data/raw/fetch_report.json`
- 各時間足の出力:
  - `data/raw/xauusd_15m_raw.csv`
  - `data/raw/xauusd_1h_raw.csv`

## 2. OHLC整形
```bash
python3 scripts/prepare_ohlc.py \
  --input data/raw/xauusd_15m_raw.csv \
  --output data/processed/xauusd_15m.csv \
  --timezone UTC

python3 scripts/prepare_ohlc.py \
  --input data/raw/xauusd_1h_raw.csv \
  --output data/processed/xauusd_1h.csv \
  --timezone UTC
```

## 3. 整形後チェック
- `timestamp` が昇順
- 欠損・重複が除去されている
- `high >= max(open, close)` と `low <= min(open, close)` を満たす

## 4. 次フェーズ入力
- `data/processed/*.csv` を戦略生成・バックテストに使用

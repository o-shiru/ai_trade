# 再開用プロンプト

このファイルを読み込んだら、以下の方針で**即時に作業再開**してください。

## 1. 現在の進捗（完了済み）
- Phase 1の基盤作成済み
  - `scripts/fetch_ohlc.py`（BingX優先・不足時Yahooフォールバック）
  - `scripts/prepare_ohlc.py`（OHLC整形）
  - `scripts/merge_events.py`（イベント特徴量結合）
- データ取得・整形済み
  - `data/raw/xauusd_15m_raw.csv`
  - `data/raw/xauusd_1h_raw.csv`
  - `data/processed/xauusd_15m.csv`
  - `data/processed/xauusd_1h.csv`
- 計画・手順ドキュメントあり
  - `execution_plan.md`
  - `docs/runbook_phase1.md`
- GitHubへpush済み
  - `origin: git@github.com:o-shiru/ai_trade.git`
  - `branch: main`

## 2. 再開直後に行うこと（順番固定）
1. `execution_plan.md` を読み、方針を再確認
2. `data/processed/*.csv` の存在確認
3. Phase 2（戦略設計）を開始
   - `strategies/spec_template.md` を使って
   - トレンド用1本、レンジ用1本の戦略仕様を新規作成
4. 戦略仕様に対応するバックテスト実行計画を `reports/` 配下に作成

## 3. 実行コマンド（必要時）
```bash
cd /Users/takasumikatayama/crypto/Bot/ai_trade
source .venv/bin/activate
python scripts/fetch_ohlc.py --config configs/project_config.json
python scripts/prepare_ohlc.py --input data/raw/xauusd_15m_raw.csv --output data/processed/xauusd_15m.csv --timezone UTC
python scripts/prepare_ohlc.py --input data/raw/xauusd_1h_raw.csv --output data/processed/xauusd_1h.csv --timezone UTC
```

## 4. 重要条件
- 検証ルール承認・実運用判断は進めながら段階的に決定
- 意思決定テンプレートは暫定扱い
- 不足情報があれば都度ユーザーに質問して確定

## 5. 再開時の最初の発話ルール
- 最初に「Phase 2の戦略仕様作成から再開する」と宣言し、すぐ実装に入ること
- 提案だけで止まらず、実ファイルを作成・更新すること

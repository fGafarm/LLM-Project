# archive/ — 役目を終えたファイル (実行しない)

2026-12-05 の全ファイル棚卸しで「今は使っていない」と判定したファイルの置き場です。
消さずに残しているのは、過去の判断の記録として参照できるようにするためです (git の履歴にも残っています)。

## ルール

- **ここのスクリプトは実行しないこと。** 移動したのでパスの前提が変わっています。また、多くは Windows のパス (C:/ E:/) や当時のデータ構造が前提です。
- 再び使うときは、元の場所に戻し、パスを直し、ドライランで確かめてから使う。
- 移動前に、残るファイル (コード・ワークフロー・設定・文書) からの参照が無いことを全件検索で確認しました。
- 公開リポなので、Windows のユーザー名を含むパスは `<user>` に置き換えています。

## 中身

| フォルダ | 中身 | 補足 |
|---|---|---|
| `windows/` | Windows 専用の .bat / .ps1 (日次・週次タスク、SSD バックアップ・復元、自動診断、Ollama 起動) | Mac 版は [`../ops/`](../ops/README.md) (2026-12-05 作成): weekly_audit.sh・backup_to_ssd.sh・restore_from_ssd.sh・ops_auto_diag.sh。Ollama 起動と米国バッチの bat は Mac 版なし |
| `porta_llm_report/` | LLM 業績レポート (PORTA) の旧版 v9・v10・v10_1・v4 (run_integrated)、版ごとのテスト・バッチ、分析レポート (`docs/`)、出力 (`data/`) | 最新版 `Run_integrated_v10_2.py` と `run_nikkei225_batch.py` は financial_analysis_system/ に残してある (休止中) |
| `raptor_experiment/` | RAPTOR (PDF 階層要約) と「XBRL vs PDF 数値クロス検証」の実験一式。`analyzer/integrated_analyzer.py` + `pipeline_numeric/` が検証層の原型 | `README_old_design.md` は初期構想の設計書 (現行構成とは別物)。`main.py` は import エラーで動かない |
| `nikkei225_validation/` | 日経225 の XBRL 抽出・検算の実験 | `test_zero_tolerance.py`・`fix_validation_errors.py` は本番 store に直接書き込むので**絶対に実行しない** |
| `migrations_2026/` | store に一度だけ適用した修復 (migrate_*・patch_*・fix_shareholder_*・scan_all_tags) と、その分析出力 (`data/`) | **`migrate_operating_income.py` は再実行禁止** (2026-07-13 に消した値が戻る)。patch 系は半期の raw_tags を年度ファイルに当てるバグあり |
| `hidden_assets_oneoff/` | 含み資産 v2 を作ったときの単発ツール (A29・取引価格のダウンロード、マージ、検証) | `merge_transaction_prices.py` は冪等でないので再実行禁止 (件数が二重に加算される) |
| `debug_oneoff/` | 単発の調査スクリプト (2020年タグ確認、極洋・ソニーの確認、四半期一括抽出、Ticker 一覧) | 四半期報告書は 2024 年に廃止済み |
| `tweets/` | 含み資産ツイートの生成 v1〜v3 と下書き | X 運用は別ツール (x_auto_poster) に移行済み |
| `prototypes/` | 試作: Raptor・XBRL_LLM・industry_analysis (半導体 PoC)・Google Sheets 駆動の旧 EDINET DL・米国 LLM 補完 | industry_analysis の分析文には投資判断的な表現と事実誤りがあるので、公開物に流用しない |
| `root_oneoff/` | ルートにあった単発スクリプト・デバッグ出力・UI 確認用スクショ | |

サイト側 (kinmyakucode) の archive は `StockFlow/archive/` にあります (別リポ)。

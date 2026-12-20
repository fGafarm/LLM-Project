# financial_analysis_system/ — XBRL 抽出・検算・含み資産

有報・半期・決算短信の XBRL を読み、正本データ `xbrl_store/` に書き込む処理群です。
全体の流れは [../ARCHITECTURE.md](../ARCHITECTURE.md) を見てください。

> **ファイルを動かすときの注意**: `daily_update.py` は `sys.path` にこのフォルダを足して
> `extract_setsubi`・`calculate_hidden_assets`・`tanshin_xbrl_extractor` を import しています。
> 稼働中のファイルをサブフォルダへ移すと日次処理が壊れます。

## 稼働中 (毎朝の自動更新で動く)

| ファイル | 役割 | 呼び出し元 |
|---|---|---|
| `xbrl_batch_extractor.py` | 有報・半期の XBRL ZIP → `xbrl_store/{code}_{社名}/{年}.json`・`{年}_Q2.json`・`*_raw_tags.json`。**抽出の本体** | daily_update.py Step 2b |
| `xbrl_validator.py` | 抽出直後の三表検算・自動修正・タグ学習 (`xbrl_store/learned_tags.json`) | xbrl_batch_extractor.py |
| `tanshin_xbrl_extractor.py` | TDnet 決算短信 (Summary iXBRL) → xbrl_store | daily_update.py Step T2 |
| `extract_setsubi.py` | 有報「主要な設備の状況」→ `fixed_assets_store/.../{年}_facilities.json` | daily_update.py Step 3 |
| `calculate_hidden_assets.py` | 含み資産の推計 (設備の簿価 × 地価DB) | daily_update.py Step 4 |

手で再抽出するとき (年を指定して強制再抽出):

```bash
.venv/bin/python financial_analysis_system/xbrl_batch_extractor.py \
  --scan-folder pdf_xbrl --years 2026
# 出力先の既定は正史 financial_analysis_system/xbrl_store (2026-12-05 修正。旧版は ./xbrl_store に書いた)
```

パスはすべて「リポ相対の既定 + 環境変数で上書き」です (PROJECT_ROOT・PDF_ROOT・XBRL_STORE・FIXED_ASSETS_ROOT・LAND_PRICE_DB・SPLIT_PDF_ROOT・COMPANY_DATA_DIR)。
手動ツールの追加ライブラリは `../requirements-tools.txt`。

## 手動ツール

| ファイル | 役割 | 状態・注意 |
|---|---|---|
| `audit_yuho_coverage.py` | 有報の全量カバレッジ監査 (手元の全 ZIP vs store、年単位) | Mac で動く (`ops/weekly_audit.sh --local` からも)。現在 FAIL 452件 (訂正有報の年度振り分けの疑い) |
| `detect_interim_contamination.py` | 半期の値が年度ファイルに混入した企業を検出・改名 | 既定の store は正史 (2026-12-05 修正)。**`--apply` なしでも** `interim_contamination_report.json` (git 管理・generate_all_companies が読む) を書き換える |
| `verify_50_quality.py` | company_data (役員・大株主・沿革) の品質検査 | Mac で動く |
| `a29_zoning.py` | 用途地域 (A29) の検索インデックス。calculate_hidden_assets の全量再計算が使う | Mac で動作確認済み (98,440 ポリゴン)。pyshp・shapely が必要 (requirements-tools.txt)。無いと用途地域の補正がエラーなしで外れる |
| `batch_extract_facilities.py` | 全上場企業の設備を一括抽出 (年1回) | Mac 対応済み |
| `build_land_price_db.py` | 地価DB を作る (年1回) | Mac 対応済み。入力ファイル名と年度 (L01-24・L02-23) が固定 |
| `extract_all_statements.py` | 財務三表の原本構造 → `{年}_statements.json` | Mac 対応済み。日次に入っておらず FY2026 は未生成 |
| `extract_company_data.py` | 分割 PDF から役員・大株主・従業員・沿革を抽出 → `company_data/` | Mac で動作確認済み (2026-12-06)。入力 `pdf_split/` は 2015〜2025年・3,862社 (2026-01 時点の分割。12月決算の2025年分などは無い)。pdfplumber が必要。Mac の pdfplumber (0.11) では旧出力と比べて大株主の名前の途中の空白が消え、自己株式の行が2行に割れることがある |
| `extract_employee_xbrl.py` | 有報の原本 ZIP (XBRL) から「従業員の状況」(提出会社の従業員数・平均年齢・勤続年数・平均年間給与) → `employee_xbrl/{期末の年}.json` | 手動 (2026-12-20 作成。毎朝の更新には未組込)。`--years 2015 … 2026` で全部取り直しても約20秒。年収・年齢・勤続の項目があるのは 2019年以降。反映は `StockFlow/scripts/apply_employee_xbrl.py`。**サイトの年収・従業員数はこちらが正** (company_data の従業員欄は PDF 読み取りで、勤続の月の切り捨て・桁の誤り・約860社の欠けがあった) |
| `extract_rental_real_estate.py` | 賃貸等不動産の注記 → `{年}_rental_real_estate.json` | Mac 対応済み |
| `geocode_facilities.py` | 設備住所のジオコーディング → `land_price_data/geocode_cache.json` | Mac 対応済み |
| `patch_comprehensive_tags.py` | raw_tags から B/S 内訳・CF 明細・株主構成など134項目を後付け | Mac 対応済み。再抽出のたびに134項目が消えるので、抽出本体への統合が必要 |
| `migrate_revenue_tags.py` | revenue 欠損行を raw_tags から補完 | Mac 対応済み。保険業の売上定義が決まったら再利用する予定 |

## 休止中 (LLM レポート生成)

| ファイル | 役割 | 状態 |
|---|---|---|
| `Run_integrated_v10_2.py` | LLM 業績レポート (PORTA) 生成の最新版。出力 `porta102_*.json` が、サイトの企業ページにあるレポート文 (約1,000社) の元 | Ollama 前提。パスはリポ相対化済み。入力の分割 PDF と `Report本番用/` は 2026-12-06 に取込済みだが、Ollama は Mac に未導入。再開するかは未決定 |
| `run_nikkei225_batch.py` | 日経225社分を一括生成 (上を呼ぶ) | 同上 |
| `nikkei225_codes.txt`・`xbrl_tags_cache.json` | 上の2本が使うデータ | 同上 |

旧版 (v9・v10・v10_1) とテスト・検証スクリプトは `../archive/porta_llm_report/` に移しました。

## データファイル

| ファイル | 中身 | 使う処理 |
|---|---|---|
| `xbrl_store/` | **正本の財務データ** (git 管理外・約87GB)。構造は ARCHITECTURE.md §3 | ほぼ全部 |
| `learned_xbrl_tags.json` | 学習済みのタグ辞書 | xbrl_validator.py |
| `standard_taxonomy_labels.json` | 標準タクソノミーのラベル | extract_all_statements.py |
| `interim_contamination_report.json` | 半期混入の検出結果 (ブロックリスト) | StockFlow/scripts/generate_all_companies.py |
| `company_data/` | 役員・大株主など (git 管理外) | StockFlow/scripts/integrate_company_data.py |
| `employee_xbrl/` | 従業員の状況 (XBRL 由来・年ごとに 1 ファイル・git 管理外。原本 ZIP からいつでも作り直せる) | StockFlow/scripts/apply_employee_xbrl.py |
| `_dup_quarantine_*/` | 重複・誤年度で隔離したファイル (git 管理外・元に戻せるよう保管) | なし |

> `xbrl_store/` の直下には、企業フォルダ以外に `learned_tags.json`・`tag_learning_report.json`・
> `nikkei225_validation_report.json`・`validation_issue_analysis.json` があります (旧検証の出力を含む)。

# us_financial_analysis/ — 米国企業 (SEC) の取得・変換

米国企業 (S&P500 から選んだ 447社をサイトに掲載) の財務を SEC から取り込みます。**すべて手動実行**で、日次の自動更新には入っていません。
全体の流れは [../ARCHITECTURE.md](../ARCHITECTURE.md)。

| ファイル | 役割 | 状態・注意 |
|---|---|---|
| `config.py` | 共通設定 (SEC の User-Agent・データ置き場) | 連絡先メールは `backend/.env` の `SEC_CONTACT_EMAIL`、生データの置き場は `EDGAR_DATA_DIR` (既定 `edgar_data/`・git 管理外) |
| `sp500_tickers.py` | S&P500 銘柄リスト `sp500.txt` を作る | 手動ツール |
| `companyfacts_to_xbrl_store.py` | SEC companyfacts → `us_xbrl_store/` | 手動ツール。TARGET_YEARS が 2025 まで |
| `us_tag_mapping.py` | US-GAAP タグ → 内部項目名の対応表 | 上から import |
| `edgar_10k_downloader.py` | 10-K 原本のダウンロード | 手動ツール。保存先は `edgar_data/` |
| `section_splitter.py` | 10-K を Item ごとに分割するライブラリ | us_analyzer から import |
| `us_analyzer.py` | 10-K の LLM レポート生成 (Ollama) | 休止中。数値検算がスタブで confidence が水増しされる |
| `sp500.txt`・`top50.txt` | 銘柄リスト | 上のスクリプトが読む |
| `us_xbrl_store/` | 米国の財務データ (git 管理外) | StockFlow/scripts/generate_us_tw_companies.py が読む |

取込漏れの監査はルートの `us_yuho_audit.py` (手動)。
サイト用 JSON にするのは `StockFlow/scripts/generate_us_tw_companies.py`。

**SEC の生データは `edgar_data/` にあります** (2026-12-06 に外付け SSD の旧 E:/PDF/US Company から取込。
companyfacts 19,293社・company_tickers.json・10-K 原本 503社、計 19GB)。ただし **中身は 2026-03-07 時点**。
米国企業を新しい決算で更新するときは、SEC から取り直してから `companyfacts_to_xbrl_store.py` を実行します:
`company_tickers.json` (https://www.sec.gov/files/company_tickers.json) と companyfacts 一式
(https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip を展開した `CIK##########.json`) を
`edgar_data/` と `edgar_data/companyfacts/` に上書きで置く。
SEC へのアクセスには User-Agent に連絡先が必要なので、`backend/.env` の `SEC_CONTACT_EMAIL` を設定しておくこと。

旧 LLM 補完ツール (`llm_patch_extractor.py`) と Windows 用 bat は `../archive/` に移しました。

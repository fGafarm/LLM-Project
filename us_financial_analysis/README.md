# us_financial_analysis/ — 米国企業 (SEC) の取得・変換

米国企業 (S&P500 から選んだ 447社をサイトに掲載) の財務を SEC から取り込みます。**すべて手動実行**で、日次の自動更新には入っていません。
全体の流れは [../ARCHITECTURE.md](../ARCHITECTURE.md)。

| ファイル | 役割 | 状態・注意 |
|---|---|---|
| `config.py` | 共通設定 (SEC の User-Agent・データ置き場) | 連絡先メールは `backend/.env` の `SEC_CONTACT_EMAIL`、生データの置き場は `EDGAR_DATA_DIR` (既定 `edgar_data/`・git 管理外) |
| `sp500_tickers.py` | S&P500 銘柄リスト `sp500.txt` を作る | 手動ツール |
| `fetch_companyfacts.py` | SEC から companyfacts (会社ごとの全数値) を取り直す → `edgar_data/companyfacts/` | 手動。`--no-contact` で連絡先なしの UA (data.sec.gov はこれで通る)。2026-12-13 追加 |
| `companyfacts_to_xbrl_store.py` | SEC companyfacts → `us_xbrl_store/` (年次 `{年}.json` + 四半期累計 `{年}_Q{n}.json`) | 手動。2026-12-14 改修: 取れる全年 (2009〜)・10-Q の四半期・期末日と提出日。年度は「期末の年」(日本の〇年〇月期と同じ) |
| `us_tag_mapping.py` | US-GAAP タグ → 内部項目名の対応表 | 上から import |
| `edgar_10k_downloader.py` | 10-K 原本のダウンロード | 手動ツール。保存先は `edgar_data/` |
| `section_splitter.py` | 10-K を Item ごとに分割するライブラリ | us_analyzer から import |
| `us_analyzer.py` | 10-K の LLM レポート生成 (Ollama) | 休止中。数値検算がスタブで confidence が水増しされる |
| `sp500.txt`・`top50.txt` | 銘柄リスト | 上のスクリプトが読む |
| `us_xbrl_store/` | 米国の財務データ (git 管理外) | StockFlow/scripts/generate_us_tw_companies.py が読む |

取込漏れの監査はルートの `us_yuho_audit.py` (手動)。
サイト用 JSON にするのは `StockFlow/scripts/generate_us_tw_companies.py`。

**SEC の生データは `edgar_data/` にあります** (2026-12-06 に外付け SSD の旧 E:/PDF/US Company から取込。
companyfacts 19,293社・company_tickers.json・10-K 原本 503社、計 19GB)。ただし 中身は 2026-03-07 時点だったが、**2026-12-13・14 にサイト掲載の447社分を取り直した** (下の更新手順)。
米国企業を新しい決算で更新するときは、SEC から取り直してから `companyfacts_to_xbrl_store.py` を実行します:
`company_tickers.json` (https://www.sec.gov/files/company_tickers.json) と companyfacts 一式
(https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip を展開した `CIK##########.json`) を
`edgar_data/` と `edgar_data/companyfacts/` に上書きで置く。
SEC へのアクセスには User-Agent に連絡先が必要なので、`backend/.env` の `SEC_CONTACT_EMAIL` を設定しておくこと。

## 米国企業の更新手順 (2026-12-14)

```bash
cd us_financial_analysis
../.venv/bin/python fetch_companyfacts.py --no-contact --tickers-file <銘柄一覧> --summary ../logs/us_refresh_YYYYMMDD/fetch_summary.json
../.venv/bin/python companyfacts_to_xbrl_store.py --tickers-file <銘柄一覧> --report ../logs/us_refresh_YYYYMMDD/convert_report.json
cd ../StockFlow
PROJECT_ROOT=.. ../.venv/bin/python scripts/generate_us_tw_companies.py --market US --tickers-file <銘柄一覧>
(cd frontend && ../../.venv/bin/python scripts/generate_metrics_summary.py)
PROJECT_ROOT=.. ../.venv/bin/python scripts/generate_us_sector_medians.py
```

`<銘柄一覧>` は 1行1銘柄。サイトに載っている会社だけを更新するなら index.json の英字ティッカーを書き出したもの
(2026-12-14 時点はサイト 513社 = S&P 500 + BDC 10社 + 追加11社。Berkshire 等は `BRK-B`・`BF-B` と書く)。

- **新しい会社を足した時は generate_us_tw_companies.py を2回** (1回目は業種が空。業種表 us_ticker_sectors.json は
  generate_us_sector_medians.py が作るので、その後にもう一度)
- generate_us_sector_medians.py は、業種コード (SIC) の控え `StockFlow/scripts/cache/us_sic_cache.json` に無い会社を
  SEC に問い合わせる (その時 backend/.env の連絡先を名乗りに入れる)。連絡先を送りたくない時は、先に
  data.sec.gov/submissions の `sic` から控えを埋めておく
- 会社のフォルダを入れ替える時は `*_llm_patch.json` (10-K 本文から補った項目。5社) を引き継ぐ

変換の決まり (companyfacts_to_xbrl_store.py の冒頭に詳しく):
- **SEC の年度ラベル (fy) は使わない**。誤記が多い (PPL は 2022〜24 年の 10-K が全部 fy=2021、Kroger は2本が同じ fy)。
  書類ごとの期末から年度を決め、期末日が合う値だけを採る
- 四半期は期首からの累計 (日本と同じ)。何四半期目かは「次の年度末まで あと何か月か」で決める (決算期を変えた年も取り違えない)。
  次の年度末がまだ無い最新の四半期だけ「前年度末からの月数」(合併直後の会社は累計期間がずれるため長さでは決めない)
- 書類の期末は、その書類の貸借対照表の日付までに終わる期間から選ぶ (決算日後の配当決議などの期間を期末と取り違えない: TEL・BX)
- 売上は契約収益 (RevenueFromContractWithCustomer) が基本。契約外の収益 (賃料・保険料・営業上の受取利息) を報告している会社か、
  総収益 Revenues が2倍以上の会社だけ Revenues を採る (Republic Services 等は Revenues に相殺前のグロスを入れているため無条件にはしない)
- 10-K に通年の値が無く第4四半期だけある項目は「Q3累計 + Q4」で補い、`_q4_derived_fields` に記録 (L3Harris FY2025)
- 1社に複数の銘柄 (GOOGL/GOOG、WFC と優先株) があるので、company_tickers.json は ticker で引く

**SEC の companyfacts に入っていない書類がある** (2026-12-14 確認: 2023年以降の 10-Q・10-K 67件・45社。
電力会社・REIT など複数の会社が1本で出す書類と、Citigroup・Exxon 等)。その期は書類そのものの XBRL から補う:

```bash
cd us_financial_analysis
../.venv/bin/python fetch_missing_filings.py --dry-run          # 欠けの一覧だけ (ネットに出ない。提出書類の一覧が1日以内なら)
../.venv/bin/python fetch_missing_filings.py --summary ../logs/us_refresh_YYYYMMDD/missing_filings.json   # 本人が実行
../.venv/bin/python filing_facts.py                             # 保存した書類 → edgar_data/filing_facts/ (ネットに出ない)
../.venv/bin/python companyfacts_to_xbrl_store.py --tickers-file <銘柄一覧>   # filing_facts を自動で合流
```

- www.sec.gov は名乗り (User-Agent) に連絡先メールが要る (無いと 403「Undeclared Automated Tool」)。
  fetch_missing_filings.py は backend/.env の SEC_CONTACT_EMAIL を送るので**本人が実行する**。無い時は動かない
- 読むのは次元の無い値 (会社全体) だけ。子会社と1本で出す書類の子会社の数字は除かれる
- companyfacts に後から入った書類は companyfacts の方を使う (二重にしない)
- 2020〜22年の BDC の書類は XBRL 自体が無い (BDC が財務諸表を XBRL で出すようになったのは 2022年ごろから)

| ファイル | 役割 |
|---|---|
| `fetch_missing_filings.py` | companyfacts に無い 10-K・10-Q を見つけ、書類の XBRL インスタンスを `edgar_data/filings/` に保存 (本人が実行) |
| `filing_facts.py` | 保存した XBRL → companyfacts と同じ形の値 `edgar_data/filing_facts/CIK*.json` |

旧 LLM 補完ツール (`llm_patch_extractor.py`) と Windows 用 bat は `../archive/` に移しました。

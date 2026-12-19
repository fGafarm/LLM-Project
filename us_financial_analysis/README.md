# us_financial_analysis/ — 米国企業 (SEC) の取得・変換

米国企業の財務を SEC から取り込みます。**2026-12-17 から掲載対象は米国の上場企業すべて** (`us_universe.py` が決める。それまでは S&P 500 + BDC 等の 513社)。**すべて手動実行**で、日次の自動更新には入っていません。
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

## 米国の上場企業すべてを取る手順 (2026-12-17〜)

```bash
cd us_financial_analysis
# 0. SEC の銘柄一覧を新しくする (www.sec.gov なので連絡先つきの名乗りが要る: backend/.env の SEC_CONTACT_EMAIL)
#    company_tickers.json と company_tickers_exchange.json を edgar_data/ に置く (古いものは edgar_data/_lists_日付/ へ)
../.venv/bin/python fetch_submissions.py --summary ../logs/us_all_YYYYMMDD/submissions_summary.json      # 上場 約6,000社の登録情報 (data.sec.gov・連絡先なし)
../.venv/bin/python us_universe.py                                                                      # 載せる会社を決める → us_universe.txt と edgar_data/us_universe.json
../.venv/bin/python fetch_companyfacts.py --no-contact --tickers-file us_universe.txt --summary ../logs/us_all_YYYYMMDD/fetch_summary.json
../.venv/bin/python companyfacts_to_xbrl_store.py --tickers-file us_universe.txt --out us_xbrl_store_new --report ../logs/us_all_YYYYMMDD/convert_report.json
#    → 確認後に us_xbrl_store を edgar_data/_replaced_us_xbrl_store_日付/ へ退避して入れ替える (*_llm_patch.json は引き継ぐ)
../.venv/bin/python fetch_latest_10k.py --summary ../logs/us_all_YYYYMMDD/latest_10k_summary.json    # 最新の 10-K 本文と子会社の別紙 (www.sec.gov・連絡先つき)
../.venv/bin/python us_company_text.py                                                                  # 従業員数・子会社・浮動株時価・発行済株式数 → edgar_data/us_company_text.json (ネットに出ない)
../.venv/bin/python verify_report_text.py                                                               # 旧 LLM 分析の事業内容・リスクの数字を 10-K 本文と決算値で確かめる → edgar_data/us_report_text_check.json
cd ../StockFlow
PROJECT_ROOT=.. ../.venv/bin/python scripts/generate_us_tw_companies.py --market US --tickers-file ../us_financial_analysis/us_universe.txt
(cd frontend && ../../.venv/bin/python scripts/generate_metrics_summary.py)
PROJECT_ROOT=.. ../.venv/bin/python scripts/generate_us_sector_medians.py   # 業種の控えは us_universe.py が埋めるので SEC に問い合わせない
#    → 新しい会社があれば generate_us_tw_companies.py と generate_metrics_summary.py をもう一度 (業種が入る)
```

| ファイル | 役割 |
|---|---|
| `fetch_submissions.py` | 上場企業の submissions (社名・旧社名・上場市場・業種 SIC・本社・決算日・提出者区分・提出書類の一覧) → `edgar_data/submissions/` |
| `us_universe.py` | 載せる会社 = NYSE・Nasdaq・Cboe・テキサス証取に上場し、2025年以降に 10-K・10-Q を出している会社。外国企業 (年次書類が 20-F・40-F)・SPAC (SIC 6770 か、社名が「… Acquisition Corp」等。買収したい業種の SIC で登録する SPAC がある)・商品や暗号資産の信託 (SIC 6221) は除き、理由を us_universe.json に残す。掲載中の会社は銘柄コードを変えない |
| `us_company_text.py` | 10-K 本文から従業員数 (主語が会社自身で日付か Human Capital の節にある文だけ・原文つき)、別紙 21 から子会社 (社名・設立地)、companyfacts の表紙から浮動株時価・発行済株式数。読めない会社は出さない |
| `fetch_latest_10k.py` | us_universe.json の最新 10-K 本文 → `edgar_data/10-K/{ticker}_{社名}/{年}_10K.txt`、子会社一覧の別紙 21 → `{年}_EX21.txt` |
| `verify_report_text.py` | 旧 LLM 分析 (`output/{ticker}_FY{年}.json`) の事業内容・リスクに出てくる金額と割合を確かめる。その年度の 10-K 本文に無い数字・別の年度の決算値と一致する金額を「確かめられない数字」として書き出す (2026-12-18: 481個中176個) |
| `ja_translation/` | 旧 LLM 分析の文を日本語にする道具。`extract.py` (訳す項目を `output/_ja_work/in/` へ)・`GUIDE.md` (翻訳ルール)・`check.py` (数字・件数・英文の残りの機械検査)・`normalize.py` ("200 million" → 2億)・`apply.py` (検査を通った訳だけ `output/ja/` へ) |

- 取得系は全部 `fetch_companyfacts.LIMITER` で全スレッド合計 毎秒約8件まで (SEC の上限は 10)。`--workers` で並列数
- サイト側: `StockFlow/scripts/generate_us_tw_companies.py --market US --tickers-file ../us_financial_analysis/us_universe.txt`。
  us_universe.json の登録情報を企業ページの「会社の基本情報」に出す (業種の日本語名は `StockFlow/scripts/us_sic_ja.json`)
- `--us-analysis overview` (既定): 2026-03 の旧 LLM 分析は数字が別の年度 (503社中486社) なので、数字の欄 (要点・増減要因・見通し・全文) を出さない。
  事業内容・リスクは1文ずつ検査し、次の文を落とす: XBRL を出典にした文 / 「記載が無い」「N/A」と言うだけの文 / 利益率・ROE・前年比などの指標に数字が付いた文 /
  出典 (10-K) の無い金額や業績の話 / `verify_report_text.py` が確かめられなかった数字を含む文。残りが短すぎる会社は事業内容を出さない。
  `--us-analysis full` は旧分析をそのまま出す (年度のずれた数字が混ざるので本番には使わない)
- 日本語訳: サイトは `output/ja/{ticker}_FY{年}.json` があればそちらを読む。訳す手順は
  `python ja_translation/extract.py` → `GUIDE.md` に沿って `output/_ja_work/out/` に訳を書く → `python ja_translation/normalize.py` → `python ja_translation/apply.py`。
  訳文は数字の表記を変えない決まり (check.py が全件検査) なので、英語の原文で確かめた数字の結果がそのまま使える。
  2026-12-18 時点: 501社が日本語 (228社は全項目、272社は事業内容とリスクのみ)。ティッカーが変わった会社 (EQR→VMRK 等) の旧分析は引き継がない
- 持株会社化で CIK が変わった会社 (XOM 等) は us_universe.json の predecessorCiks の companyfacts を合流する (社名が同じ時だけ)
- 全社を載せるとサイトのファイル数が Cloudflare Pages の上限 (2万) を超えるので、/data は R2 から配っている (2026-12-19〜。OPS.md §1)
- **2026-12-19 に 3,929社を公開**。出す時に決めたこと (どれも StockFlow 側のスクリプト):
  - 指標ランキング・スクリーニングの集計 (`metrics_summary.json`) に入れる米国企業は S&P500 + 主要 BDC だけ (`{ticker}.json` の `inRankings` の印)。
    小型株を混ぜると ROE 64万% のような極端な比率で上位が埋まる。米国の業種中央値は `{ticker}.json` から全社で作る
  - 比率の検算: 純資産がゼロ以下の ROE・D/E、売上がマイナスの年の利益率、貸借が矛盾する年 (純資産 > 総資産) の比率は出さない
  - 毎朝の `generate_all_companies.py` は米国・台湾の `index.json` の行を作り直さず前のものを残す (紹介文と us/tw の印を保つ)。
    それでも毎朝の作り直しと同じ結果になるよう、米国の生成は一覧を ticker 順に書き、ファイルの無い会社を一覧から外す
  - Windows で作れないファイル名になるティッカー (CON) は載せない (kinmyakucode の .gitignore が `CON.json` を外している)
  - 生成のたびに全ファイルの `generatedAt` が変わる (中身が同じでも 3,929 ファイルが差分になる)

旧 LLM 補完ツール (`llm_patch_extractor.py`) と Windows 用 bat は `../archive/` に移しました。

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
- 銀行で総収益 (Revenues・RevenuesNetOfInterestExpense) を出していない会社は、売上を 純金利収入 + 非金利収入 にそろえる
  (JPM の Revenues と同じ組み立て。2026-12-21)。当てるのは、売上が非金利収入以下 (= 手数料収入だけ) の年と、受取利息の総額
  (InterestAndDividendIncomeOperating) を売上にしていた年。293社 (Fifth Third は年度によって両者が入れ替わっていた)。
  非金利収入はマイナスの年も含める (Truist 2024 は有価証券の売却損で -8億ドル。合計がプラスの時だけ)。
  `_revenue_check` に元の値を残す。セグメントの表は合計が新しい売上と合わなくなった 56社で出なくなった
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

## 企業ページの追加項目 (2026-12-19〜): セグメント・事業内容とリスク・株主還元ほか

どれも「**まだ無い分だけ**」動く。次に回すのは、新しい 10-K が出た会社・新しく載った会社が出た時。

```bash
cd us_financial_analysis
# (1) 数値の追加項目: us_tag_mapping.py の項目 (株式報酬・1株配当・希薄化後株式数・実効税率・法人税の支払・リース) は
#     companyfacts_to_xbrl_store.py がふだんの変換で store に入れる (上の「全社を取る手順」のまま)
../.venv/bin/python us_exec_pay.py                       # 役員報酬 (委任状の Pay versus Performance の表) → edgar_data/us_exec_pay.json
# (2) セグメント別の売上: 最新の 10-K の XBRL 一式を取り (取得済みの書類は飛ばす)、内訳を読む
../.venv/bin/python fetch_filing_xbrl.py --workers 8 --summary ../logs/us_enrich_YYYYMMDD/filing_xbrl_summary.json
../.venv/bin/python filing_segments.py --report ../logs/us_enrich_YYYYMMDD/filing_segments_report.json   # 読んだ書類は飛ばす (--redo で全部)
# (3) 事業内容・リスク (日本語): 10-K の Item 1 / 1A を抜き出す → Claude のサブエージェントが書く → 機械検査 → 保存
../.venv/bin/python ja_10k/extract.py --report ../logs/us_enrich_YYYYMMDD/ja10k_extract.json   # まだ無い会社だけ output/_ja10k_work/in/ に出る
#     output/_ja10k_work/todo.txt の id を 25 社ずつ batches/{名前}.txt (空白区切り) に分け、1 バッチ = 1 エージェントに ja_10k/AGENT.md を渡す
../.venv/bin/python ja_10k/check.py --all --apply --quiet --report ../logs/us_enrich_YYYYMMDD/ja10k_check.json   # 通ったものだけ output/ja10k/ へ
cd ../StockFlow && PROJECT_ROOT=.. ../.venv/bin/python scripts/generate_us_tw_companies.py --market US --tickers-file ../us_financial_analysis/us_universe.txt
```

| ファイル | 役割 |
|---|---|
| `fetch_filing_xbrl.py` | 最新の 10-K (10-KT) の XBRL 一式 (インスタンス・ラベル・定義。linkbase が .xsd に入っている会社は .xsd) → `edgar_data/filing_xbrl/CIK…/{accession}/*.xml.gz` + `meta.json`。同じ accession は取り直さない |
| `filing_segments.py` | 軸つきの売上 (事業セグメント・地域・製品サービス) を読み、**合計が同じ書類の連結の売上と 0.5% 以内で合う内訳だけ** → `edgar_data/filing_segments/{ticker}.json` (期末日ごと。新しい書類が同じ期を上書き)。親子の重複は定義 linkbase で外し、消去・全社は ConsolidationItemsAxis から拾う。営業利益は「セグメント合計 + 全社 = 連結」が合う時だけ付ける |
| `us_exec_pay.py` | companyfacts の ecd (DEF 14A の報酬と業績の比較表) から CEO・主要役員の報酬と株主リターン。いちばん新しい委任状の表だけを使う |
| `ja_10k/` | `sections.py` (Item 1 / 1A の切り出し。頭の将来見通しの注意書きは飛ばす)・`extract.py` (作業ファイル。提出後に社名が変わった会社は SEC の社名履歴から提出時の社名を付ける)・`GUIDE.md` (書き方の規則)・`AGENT.md` (エージェントへの指示)・`check.py` (検査と保存) |

- サイト側は `StockFlow/scripts/us_enrich.py` が読む (generate_us_tw_companies.py から呼ばれる)。セグメントは、内訳の合計が**サイトの売上と 1% 以内**で合う年だけ出す
  (契約収益だけの内訳を総収益の内訳として出さない)。消去が内訳の半分を超えるもの・売上がマイナスの行は内訳に並べない
- `check.py` が落とすもの: 金額・割合、抜き出しに無い数字、抜き出しに無いアルファベットの語 (固有名詞の作り話)、資料への言及、投資判断の言葉、です・ます、英文の残り、
  社名が変わった会社で今の社名を主語にした文。抜き出しが事業の説明になっていない会社 (目次だけ・合併手続きだけ) は書かない
- 追加項目の表 (株主還元・株式報酬・のれん・税) の歯止め: 支払額は正の数にそろえる / 希薄化後の EPS × 株式数が純利益と合う年だけ EPS と株式数を出す /
  1株配当は 配当 ÷ 株式数 と桁が合う時だけ / 法人税の支払はマイナスと売上超えを出さない (会社側の桁・符号の付け間違いが小型株に多い)
- `companyfacts_to_xbrl_store.py` の直し (2026-12-19): 翌年の 10-K の比較数字から補う年度で、52/53週決算の期末日が実行のたびに変わっていた → 値の数が多い期末を採る。
  補助の項目 (`us_tag_mapping.SUPPLEMENT_FIELDS`) だけの期は作らない
- 2026-12-19 の結果 (3,929社): 追加項目の表 3,922社 / セグメント 2,595社 (事業 1,315・地域 1,394・製品 1,620) / 事業内容 3,860社 / リスク 3,739社 / 役員報酬 1,981社。
  セグメントが出ない会社: 売上が無い (創薬など) 約410社・単一セグメントで内訳が無い 約480社・内訳はあるが連結と合わない 約430社 (保険の保険料・小売の部門別など、別の項目で開示している会社)

### CF の明細 (2026-12-19〜): 企業ページの「三表のつながり」と財務三表の CF 表に使う

借入・返済・自社株買い・増資・有価証券・運転資本など CF 計算書の中身を `us_tag_mapping.CF_TAGS` に足してある (store に入る)。
サイト側は `StockFlow/scripts/us_enrich.py` の `cf_details()` が、**支出はマイナス・収入はプラス** (日本の CF と同じ向き) にそろえて出す。

項目を足す時の決まり:

- **前からある項目の列 (`ALL_TAGS`) に別名を足さない。別名は `FALLBACK_TAGS` に置く。** 変換は「その期の書類にある値」を
  「後の書類の比較数字」より先に採るので、同じ列に入れると、その期の書類にある別名 (内訳の一部が多い) が本来の項目を押しのける
  (Antero Resources 2013 Q3 の設備投資 18.5億ドル → 322万ドルになった)。`FALLBACK_TAGS` は本来の項目が無い・0 の期だけ、プラスの値だけを採る
- **借りては返す回転型の借入 (融資枠・FHLB・短期借入の総額) は、借りた額と返した額を別の項目で持ち、サイト側で純額にする。**
  「借入」「返済」の列に混ぜると片側だけ拾って、もう片側が「その他」に落ちる (Southside Bancshares: 返済 42.8億ドルだけが出た)
- **同じ項目名が注記の内訳 (期中の総額) にも使われることがある。** 前受収益の増減は、貸借対照表の残高の動きと合う期だけ出す
  (News Corp 2026: 残高 約6億ドルに対して 32.8億ドル。入れると営業CF の説明が崩れた)
- 足した項目は「入れると CF の説明が進むか」を全社で測る (その行を抜いた時より「その他」が小さくなる会社の割合)。
  半分を大きく下回る項目は、その CF 区分の項目ではない。2026-12-19 に外したもの: `RepaymentsOfRelatedPartyDebt` (29%)・
  `PaymentsToAcquireHeldToMaturitySecurities` (53%)・`PaymentsToDevelopRealEstateAssets` (宅地開発の会社では営業CF 側)
- 設備投資 (`capex`) は本来の項目を使わない会社 (NVIDIA・Amazon など) のために予備の項目を持つ。総資産を超える値は採らない
- 作り直した store は、本番データを作った時の store と突き合わせて「前からある項目の値が 1 つも変わっていない」ことを見てから入れ替える

2026-12-19 の結果 (3,919社・最新年度): 説明できない「その他」の割合 (中央値) は 財務CF 1.00 → 0.08・投資CF 0.91 → 0.04・営業CF 0.72 → 0.20
(日本は 0.08・0.13・0.15)。現金の検算の一致は 71% → 97%。残りは 1 つあたり全体の 3% に満たない細かい項目 (会社独自の項目名を含む)

旧 LLM 補完ツール (`llm_patch_extractor.py`) と Windows 用 bat は `../archive/` に移しました。

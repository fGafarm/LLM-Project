# ARCHITECTURE.md — 金脈コード 全体の関係図

> 2026-12-05 作成 (Mac 移行・ファイル整理の直後)。
> - ファイル1本ずつの役割は、各フォルダの `README.md` と、各 `.py` 冒頭の **【役割】【呼び出し元】【状態】** を見てください。
> - 図は GitHub ではそのまま表示されます。VS Code で見るときは、拡張機能「Markdown Preview Mermaid Support」(bierner.markdown-mermaid) を入れてからプレビュー (⌘⇧V) を開いてください。

---

## 0. ひとことで

**EDINET・TDnet から決算データを毎朝取ってきて、検算してから、サイト kinmyakucode.com 用の JSON に変換して公開する仕組み**です。

- **LLM-Project** (このリポ・public) … データを作る側。Python のパイプライン一式。
- **kinmyakucode** (`StockFlow/` に別リポとして置く・private) … サイト本体。Next.js + Cloudflare Pages。
- 毎朝の自動更新は **GitHub Actions** が行い、入力データは **Cloudflare R2** に置いた snapshot (圧縮ファイル1個) で受け渡します。Mac は不要です。

> **現状 (2026-12-05)**: cron は再開済みですが、Actions の Secrets 7種が未登録で R2 にも初回 snapshot が無いため、06:00 の run は失敗します (サイトは巻き戻りません)。
> 本番サイトのデータは 2026-07-13 のままです。手順は [DAILY_UPDATE_CLOUD_SETUP.md](DAILY_UPDATE_CLOUD_SETUP.md)、毎朝の確認は `health_check.py` ([OPS.md](OPS.md) §2)。

---

## 1. 全体図 (リポジトリ・クラウド・データの流れ)

```mermaid
flowchart LR
  subgraph SRC["外部のデータ源"]
    EDINET["EDINET API<br/>有報・半期の XBRL"]
    TDNET["TDnet<br/>決算短信"]
    SEC["SEC EDGAR<br/>米国 (手動)"]
    TWSE["TWSE / MOPS<br/>台湾 (休止中)"]
    MLIT["国土数値情報など<br/>地価・用途地域 (年1回)"]
  end

  subgraph GHA["GitHub Actions: LLM-Project / 毎朝 06:00 JST"]
    WF["daily-update.yml"]
    DU["daily_update.py<br/>(日次パイプライン)"]
    GATE["品質ゲート 3種<br/>配当性向・推奨表現・LLM謝罪文"]
    AUD["yuho_audit.py<br/>取込漏れ監査"]
  end

  subgraph R2["Cloudflare R2: kinmyaku-data"]
    SNAP[("snapshot: pipeline-inputs<br/>xbrl_store (raw_tags 除く)<br/>+ fixed_assets_store + 地価DB<br/>約1.3GB・14世代")]
    ARC[("ZIP 原本・raw_tags<br/>の個別アーカイブ")]
  end

  subgraph MAC["Mac ローカル (正本の全量・手動作業)"]
    STORE[("xbrl_store 全量<br/>約87GB (raw_tags 込み)")]
    PDF[("pdf_xbrl/ ZIP 原本<br/>約72GB")]
    TOOLS["手動ツール<br/>含み資産・米国・台湾・監査"]
  end

  subgraph KC["kinmyakucode リポ (StockFlow/)"]
    DATA[("frontend/public/data/<br/>企業 JSON・index・metrics_summary")]
    NEXT["Next.js 14<br/>static export"]
    FN["Pages Functions<br/>/api/board・/api/v1"]
  end

  subgraph CF["Cloudflare Pages: kinmyakucode.com"]
    SITE["公開サイト"]
    D1[("D1: kinmyaku-board<br/>掲示板")]
  end

  WF --> DU
  EDINET --> DU
  TDNET --> DU
  SNAP -- "① 展開して入力に使う" --> DU
  DU -- "② サイト用 JSON を生成" --> DATA
  DU --> GATE
  GATE -- "③ 合格時のみ snapshot 更新" --> SNAP
  DU -- "新しい ZIP・raw_tags" --> ARC
  GATE -- "④ bot が commit + push" --> DATA
  GATE --> AUD
  DATA --> NEXT -- "push で自動ビルド・デプロイ" --> SITE
  FN --> D1
  SITE --- FN
  MAC -. "初回・長期停止からの回収時に<br/>snapshot-upload" .-> SNAP
  SEC -.-> TOOLS
  TWSE -.-> TOOLS
  MLIT -.-> TOOLS
  TOOLS -.-> STORE
```

**読み方**
- 実線 = 毎朝の自動処理、点線 = 人が手で回す処理。
- ③ と ④ は品質ゲートに合格した run だけが行います。落ちた run は R2 にもサイトにも何も書きません。
- R2 の snapshot は「前回の 99% 未満のファイル数なら上書きを拒否」するので、データが消える方向の巻き戻りは止まります。
- **raw_tags (全タグの原本) は Mac にしか全量がありません。** CI は raw_tags を使わないので snapshot から外しています。raw_tags が必要なのは、archive にある修復ツールだけです。

---

## 2. 日次パイプライン (daily_update.py の中身)

```mermaid
flowchart TD
  subgraph LOOP["日付ごとに繰り返す (--days N 日分)"]
    S1["Step 1  EDINET 書類一覧を取得<br/>有報・半期 (訂正を含む)"]
    S2["Step 2  ZIP をダウンロード<br/>pdf_xbrl/{会計年度}/有報 or 半期/"]
    S2b["Step 2b  XBRL → xbrl_store<br/>xbrl_batch_extractor.py<br/>(xbrl_validator.py が検算)"]
    S3["Step 3  設備の状況を抽出<br/>extract_setsubi.py → fixed_assets_store"]
    S4["Step 4  含み資産を推計<br/>calculate_hidden_assets.py"]
    S5["Step 5  含み資産を企業 JSON へ<br/>integrate_hidden_assets.py"]
    ST["Step T  TDnet 決算短信を取得<br/>pdf_xbrl/短信/"]
    ST2["Step T2  短信 XBRL → xbrl_store<br/>tanshin_xbrl_extractor.py"]
    S1 --> S2 --> S2b --> S3 --> S4 --> S5 --> ST --> ST2
  end
  S1 -. "⚠ 対象0件の日は次の日付へ飛ぶ<br/>(短信 Step T/T2 も取らない = 既知の不具合)" .-> SKIP(("次の日付"))
  ST2 --> S5b["Step 5b  全社の JSON を再生成 (StockFlow 側のスクリプト)<br/>generate_all_companies.py → integrate_hidden_assets.py<br/>→ generate_metrics_summary.py"]
  S5b --> S6["Step 6  metrics_summary.json を再生成"]
  S6 --> S7{"Step 7  commit + push<br/>Mac 実行時のみ<br/>(CI と --no-push では行わない)"}
  S7 --> S8["Step 8  tanshin_audit.py (短信の取込漏れ)<br/>Step 8b  yuho_audit.py (有報・半期の取込漏れ)"]
```

CI (daily-update.yml) では daily_update.py の後に次の順で動きます。

1. **品質ゲート**: `validate_payout.py` / `scan_forbidden.py` / `scan_report_quality.py`、それと `public/` のファイル数が 15,000 未満か (Cloudflare Pages の上限 20,000 対策)
2. **R2 へ保存**: `r2_sync.py snapshot-upload` (+ 新しい ZIP・raw_tags を `upload-changed`)
3. **kinmyakucode へ push**: `public/data/` だけを bot が commit → Cloudflare Pages が自動デプロイ
4. **IndexNow 通知**: `StockFlow/scripts/indexnow_submit.py`
5. **取込漏れ監査**: `yuho_audit.py --days 2 --strict` (漏れがあれば run を赤にする。公開は止めない)

### 半期の年度の決め方 (間違えやすいので明記)
- 半期報告書の会計年度末は **「期首 (periodStart) + 1年 − 1日」** で決めます。EDINET 一覧の periodEnd は版によって「半期末」と「年度末」が揺れるので使いません。
- 保存先は `{会計年度末の年}_Q2.json` です。例: トヨタの 2026年4〜9月の半期は `2027_Q2.json`。
- 変則決算の会社で periodEnd を使うと `{年}_Q2.json` を上書きしてしまうので、期首から決める方法以外は使わないこと。

---

## 3. データの置き場所

| データ | 中身 | Mac | R2 | git | 作る処理 | 読む処理 |
|---|---|---|---|---|---|---|
| `financial_analysis_system/xbrl_store/` | 企業ごとのフォルダ `{証券コード}_{社名}/`。下の表を参照 | 全量 (約87GB) | snapshot (raw_tags 除く)、raw_tags は個別 | × | xbrl_batch_extractor, tanshin_xbrl_extractor | generate_all_companies, 監査各種 |
| `pdf_xbrl/` | EDINET・TDnet の ZIP 原本。`{年}/有報`・`{年}/半期`・`短信/` | 全量 (約72GB) | 個別アーカイブ (CI で取った分) | × | daily_update Step 2 / T | xbrl_batch_extractor, 監査 |
| `fixed_assets_store/` | `{年}_facilities.json` (設備)、`{年}_hidden_assets.json` (含み資産)、`{年}_rental_real_estate.json` | 全量 | snapshot | × | extract_setsubi, calculate_hidden_assets | integrate_hidden_assets |
| `land_price_data/` | 地価DB `land_price_by_city.json` (snapshot 対象)、kNN 用 `land_price_points.json`、`geocode_cache.json`、A29・L01・L02 原本 | 全量 (1.3GB) | by_city のみ | × | build_land_price_db ほか (年1回) | calculate_hidden_assets |
| `financial_analysis_system/company_data/` | 役員・大株主・従業員・沿革 (`{code}_{年}_data.json`) | 全量 | × | × | extract_company_data (手動) | integrate_company_data (手動) |
| `us_financial_analysis/us_xbrl_store/` | 米国企業 (サイト掲載は 447社) | 全量 | × | × | companyfacts_to_xbrl_store (手動) | generate_us_tw_companies (手動) |
| `tw_financial_analysis/tw_xbrl_store/`・`raw_mops/` | 台湾 (休止中) | 全量 | × | × | twse_data_fetcher (手動) | 同上 |
| `StockFlow/frontend/public/data/` | サイトが読む JSON。`{ticker}.json`・`index.json`・`metrics_summary.json`・`sector_medians.json`・`reports/` | 作業コピー | × | **kinmyakucode** | generate_all_companies ほか | Next.js のページ |
| `StockFlow/scripts/industry_mapping.json` | 全上場銘柄の業種・日経225フラグ | ○ | × | kinmyakucode | update_industry_mapping (手動) | daily_update, 監査, generate_all_companies |
| `backend/.env`・`backend/keys/` | **秘密情報** (EDINET・不動産情報ライブラリの API キーなど) | ○ | × | × (gitignore) | 手書き | daily_update, yuho_audit (CI は GitHub Secrets) |
| `logs/` | 実行ログ・監査結果・棚卸しレポート | ○ | × | × | 各処理 | 人・health_check |
| D1 `kinmyaku-board` | 掲示板のスレッドと投稿 | × | × | × (スキーマは `StockFlow/docs/`) | Pages Functions | Pages Functions |

### xbrl_store の1社フォルダの中身

| ファイル | 中身 |
|---|---|
| `{年}.json` | 年度の財務 (有報、または有報より先に出た短信)。サイトの年度データの元 |
| `{年}_Q2.json` | 半期。**年 = 会計年度末の年** |
| `{年}_Q1.json`・`{年}_Q3.json` | 旧四半期報告書 (2024年に制度廃止。新規なし) |
| `{年}_statements.json` | 財務三表の原本構造 (extract_all_statements.py が作る。日次では作られない) |
| `{年}_raw_tags.json` | XBRL の全タグ原本 (巨大。snapshot には入れない) |
| `summary.json` | 年度一覧などの要約 |

> 社名の表記ゆれでフォルダが二重になっている会社があります (例: `7203_トヨタ自動車` と `7203_トヨタ自動車株式会社`)。**探すときは必ず証券コードで探す**こと。

---

## 4. サイト側 (kinmyakucode) の構成

```mermaid
flowchart LR
  GEN["生成スクリプト<br/>StockFlow/scripts/<br/>frontend/scripts/"] --> JSON[("public/data/*.json")]
  JSON --> BUILD["next build<br/>(ビルド時に読む: 企業一覧・業種など)"]
  JSON --> CSR["ブラウザで fetch<br/>(企業ページ本体・ランキング表など)"]
  BUILD --> OUT["out/ 静的 HTML"]
  OUT --> PAGES["Cloudflare Pages"]
  CSR --> PAGES
  FUNC["functions/<br/>api/board・api/v1・en/es の振り分け"] --> PAGES
  FUNC --> D1[("D1 掲示板")]
```

詳しくは kinmyakucode 側の `StockFlow/README.md` と `StockFlow/frontend/README.md` を見てください。

---

## 5. 手で回す作業 (いつ・何を)

| タイミング | 作業 | スクリプト | 備考 |
|---|---|---|---|
| 初回・長期停止の後 | Mac で追い付き実行 → snapshot を R2 へ | `daily_update.py --days N --no-push` → `r2_sync.py snapshot-upload` | DAILY_UPDATE_CLOUD_SETUP.md |
| 毎朝 | 自動更新が動いたか・本番データの鮮度 | `health_check.py` | OPS.md §2 の表で対処 |
| 週1回 | 健康診断 + 品質ゲート + ログ整理 | `ops/weekly_audit.sh` | launchd 登録は任意 (ops/README.md) |
| 月1回・大きな修復の前後 | git 管理外データ・鍵・Claude メモリを外付け SSD へ | `ops/backup_to_ssd.sh` | raw_tags の控えはここだけ。SSD は暗号化推奨 |
| 月1回・復旧の後 | 有報の全量カバレッジ監査 | `financial_analysis_system/audit_yuho_coverage.py` (`ops/weekly_audit.sh --local`) | 現在 STALE 449件 (訂正有報の年度振り分けの疑い) |
| 新規上場が増えたら | 業種マップ更新 | `StockFlow/scripts/update_industry_mapping.py` | JPX の data_j.xls と xlrd (requirements-tools.txt) が必要 |
| 年1回 | 地価DB・設備の全量・用途地域 | `build_land_price_db.py`・`batch_extract_facilities.py` | Mac 対応済み。用途地域には pyshp・shapely (requirements-tools.txt) |
| 不定期 | 役員・大株主などの会社情報 | `extract_company_data.py` → `integrate_company_data.py` | 入力の分割 PDF (`pdf_split/`、2015〜2025年の有報・3,862社・189GB) は 2026-12-06 に SSD から取込済み。分割は 2026-01 時点で止まっており (分割ツール `PDF_Getter/` は Windows 版のまま)、それ以降の有報と新規上場企業の分は増えない |
| 不定期 | 米国企業の更新 | `companyfacts_to_xbrl_store.py` → `generate_us_tw_companies.py` | 先に SEC の生データを `us_financial_analysis/edgar_data/` へ (us_financial_analysis/README.md) |
| 休止中 | LLM レポート文の生成 | `Run_integrated_v10_2.py`・`run_nikkei225_batch.py` | 再開するかは未決定。入力 (分割 PDF・`Report本番用/`) は 2026-12-06 に取込済みだが、Ollama は Mac に未導入 |

---

## 6. 既知の問題 (2026-12-05 の全ファイル棚卸しより)

詳細は `logs/inventory_2026-12-05/report_A〜F.md` (ローカルのみ・git 管理外)。主なもの:

1. **短信の取りこぼし**: EDINET の対象が0件の日は daily_update.py が短信 (Step T/T2) まで飛ばす。
2. **AdSense のスクリプトが CSP でブロックされている**: `StockFlow/frontend/public/_headers`。
3. **2026年度の134項目と `{年}_statements.json` が未生成**: 作る処理 (patch_comprehensive_tags.py・extract_all_statements.py) が日次に入っていない (Mac では動くようにした)。
4. **含み資産の表示が 2024年度で固定**: integrate_hidden_assets.py と daily_update.py が 2024 年版を優先して読む。
5. **en/es の辞書が二重管理でずれている**: `src/dictionaries` と `public/locales` (企業別掲示板を公開する前に同期が必要)。

> 2026-12-05 の Mac 対応で解消したもの: Windows パスのままだった手動ツール (全部リポ相対 + 環境変数に)、`rotate_logs.py` が periodStart を消す問題、`us_financial_analysis/config.py` の連絡先メールの直書き (コードからは外したが、公開リポの git 履歴には残っている)、Windows 前提の `health_check.py` (Actions を見る版に書き直し)。
> 最新の未解決一覧は [OPS.md](OPS.md) §9。

---

## 7. 整理のルール (今後ファイルを増やすとき)

- **新しいスクリプトの冒頭 docstring には、必ず【役割】【呼び出し元】【状態】の3行を書く**。そのうえで、そのフォルダの README.md の表に1行足す。
- 役目を終えたスクリプトは消さずに `archive/` の該当カテゴリへ移す (理由は [archive/README.md](archive/README.md))。
- 作業記録・計画書は `docs/history/`・`docs/plans/` に置く。リポのルートには、日常的に使うものだけを置く。
- 新しい取込経路を作るときは、同時に「取ってくるべき件数 vs 実際に取れた件数」の監査を作る (無い経路は気づかないうちに止まる)。

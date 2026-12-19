# OPS.md — kinmyakucode 運用ルールブック (Mac + GitHub Actions 版)

> 2026-12-05 改訂 (Mac 移行後の全面書き直し)。Windows 時代の版は [docs/history/OPS_windows_2026-07.md](docs/history/OPS_windows_2026-07.md)。
> 全体の関係図は [ARCHITECTURE.md](ARCHITECTURE.md)、毎日の自動更新の設定は [DAILY_UPDATE_CLOUD_SETUP.md](DAILY_UPDATE_CLOUD_SETUP.md)。
> 事故の教訓の原典: `StockFlow/POSTMORTEM_2026-07-05.md` + `docs/history/RECOVERY_2026-07-06.md`
> **迷ったらまず `.venv/bin/python health_check.py`**。

---

## 0. 覚えておくこと (1分)

- **毎日の更新は GitHub Actions が正**。06:05 JST に Mac の launchd が `daily-update.yml` を起動し (ops/trigger_daily_update.sh)、入力データは Cloudflare R2 の snapshot で受け渡す。Mac が切れている日は GitHub の時刻指定 (06:17・10:43 JST、混雑時は数時間遅れる) が予備で走る。どちらも今日すでに成功していれば何もしない。
- Actions が動かすのは **origin/main のコード**。手元で直しても push するまで毎朝の更新には入らない。
- 本番サイトに出るのは **kinmyakucode (StockFlow) の main に push されたもの**。bot が毎朝 `frontend/public/data/` を push する。
- **Mac の役割**: raw_tags (XBRL の全タグ原本) の正本を持つ / 長期停止からの追い付き実行 / 年1回などの手動ツール / SSD バックアップ。
- **正史 store** = `financial_analysis_system/xbrl_store`。**配当性向は %値で格納 (×100 厳禁)**。同じ証券コードのフォルダが複数あるのが普通 (有報抽出は EDINET 名「株式会社〇〇」、短信抽出は TDnet 名「〇〇」で作る。3,921社中3,251社。社名変更の新旧も) → **読む側は必ず証券コード単位で全フォルダを束ねる**。1フォルダずつ処理して上書きすると、後のフォルダが勝って四半期が消えたり年度の数字がずれる (2026-12-11 発覚・generate_all_companies で修正)。
- 半期の会計年度は **期首 + 1年 - 1日** で決める (periodEnd は版で揺れる)。保存先は `{年度末の年}_Q2.json`。

## 1. 毎日の自動更新 (GitHub Actions)

| | 中身 |
|---|---|
| 発火 | 主: Mac の launchd `com.kinmyaku.trigger-daily` (06:05、未成功なら 09:30・13:00 に再試行) / 予備: cron 06:17・10:43 JST (gate ジョブが今日の成功を見て skip) / 手動 (`gh workflow run daily-update.yml -R fGafarm/LLM-Project -f days=N`)。GitHub の cron は 2026-12 に 5〜14時間遅れた |
| 日付 | job は `TZ=Asia/Tokyo`。`--days 2` = 日本時間の昨日と一昨日 (2026-12-12 までは UTC で数えていて前日の提出が1日遅れで載っていた) |
| コード | LLM-Project の origin/main |
| 入力 | R2 `snapshots/pipeline-inputs/latest.tar.gz` (raw_tags を除いた store 一式) |
| 出力 | kinmyakucode へ public/data を bot commit + push → Cloudflare Pages が自動デプロイ / R2 の snapshot を更新 (成功時のみ・巻き戻りガード付き) |
| サイトのデータ | 2026-12-19 から `/data/*` はデプロイに含めず、R2 の写し (`site-data/`) を Pages の Functions が配る (Pages の 20,000 ファイル上限対策)。git の public/data が正本。kinmyakucode の `sync-site-data` ワークフローが push のたびに写しを揃える (kinmyakucode 側にも R2 の Secrets 4種が要る) |
| 監査 | 品質ゲート3種 (落ちたら push しない) → push 後に yuho_audit (取込漏れがあれば run を赤に) |
| 確認 | `health_check.py` の ACTIONS・SITE、または `gh run list -R fGafarm/LLM-Project -L 5` |

- 前提: Actions の Secrets 7種と、Mac からの初回 snapshot-upload (DAILY_UPDATE_CLOUD_SETUP.md 手順3・4)。
- **public リポは 60日間動きが無いと GitHub が cron を止める**。health_check が `state` を見て知らせる (`gh workflow enable daily-update.yml`)。
- 長期停止からの回収は Mac で `daily_update.py --days N --no-push` → 中身確認 → push → snapshot-upload の順 (DAILY_UPDATE_CLOUD_SETUP.md)。**TDnet (短信) は約1か月分しか遡れない**。

## 2. 朝の確認 (1分)

```bash
cd ~/dev/kinmyaku
.venv/bin/python health_check.py           # 標準 (Actions・本番データ・git・秘密情報) 約5秒
.venv/bin/python health_check.py --local   # 手元で daily_update を回したときは、手元の store・ログも
```

| 結果 | 対処 |
|---|---|
| ALL GREEN | 何もしない |
| ACTIONS 直近 run 失敗 | 失敗ステップと原因の候補が表示される。`gh run view <id> -R fGafarm/LLM-Project --log-failed` で確認 |
| ACTIONS Secrets 未登録 | DAILY_UPDATE_CLOUD_SETUP.md 手順3 (`gh secret set`。値はチャットに貼らない) |
| ACTIONS cron が動いていない | `gh workflow view daily-update.yml -R fGafarm/LLM-Project` で有効か確認 → `gh workflow enable` |
| SITE が古い | ACTIONS が成功していれば提出が無かっただけ (連休)。失敗していれば ACTIONS の対処 |
| SITE 本番の /data が origin/main と違う | R2 の写しが古い (git は新しいのにサイトに出ていない)。StockFlow/ で `gh run list -w sync-site-data.yml -L 5` → 失敗なら `gh run view <id> --log-failed`、動いていなければ `gh workflow run sync-site-data.yml` (違うものだけ送り、最後に全件照合する) |
| GIT root ahead>0 | 手元の修正が毎朝の更新に入っていない → §4 の push 手順 |
| GIT StockFlow behind>0 | bot の毎朝の更新。作業前に `git -C StockFlow pull --rebase` |
| GIT public/data に手元の変更 | 手元で daily_update を回した結果なら中身を確認して push、不要なら `git -C StockFlow checkout -- frontend/public/data` |
| HYGIENE CRIT | 秘密情報が git に入りかけている。**push 前に必ず止める** (§6) |
| MOUNT CRIT (--local) | `pdf_xbrl` か store が無い → `ops/restore_from_ssd.sh` (ops/README.md) |
| AUDITS FAIL (--local) | `yuho_audit.py --days 7` で named 一覧 → §5 |

週1回は `ops/weekly_audit.sh` (健康診断 + 品質ゲート + ログ整理)。launchd への登録は任意 (ops/README.md)。

## 3. 監査・品質ゲート一覧 (何がどこを守るか)

| ツール | 突合対象 | 実行 | 失敗時 |
|---|---|---|---|
| `yuho_audit.py` | EDINET 提出一覧 vs ZIP vs store (有報・半期) | daily_update Step 8b + Actions の最終ステップ + 手動 | named 一覧 → 再抽出 (§5) |
| `tanshin_audit.py` | TDnet 短信 vs store | daily_update Step 8 | 同上 |
| `financial_analysis_system/audit_yuho_coverage.py` | 全 ZIP vs store 全量 (年単位) | 月1回・復旧の後 (`weekly_audit.sh --local`) | 強制再抽出 |
| `validate_payout.py` | 配当性向の単位事故 (×100) | Actions (push 前ブロック)・`health_check --gates` | push されない |
| `scan_forbidden.py` | 投資推奨表現 (金商法) | 同上 | 同上 |
| `scan_report_quality.py` | LLM 謝罪文・パーサ崩れ | 同上 | 同上 |
| `audit_meta.py` | canonical・メタ・i18n 露出 (要 build) | build 後 `npm run check:all` | 直るまで AdSense 再申請しない |
| `detect_interim_contamination.py` | 半期 → 年度ファイルへの混入 | 抽出ロジックを変えた後 | S0 T4 参照 |
| `health_check.py` | 上の全部の死活 + Actions + 秘密情報 | 毎朝 | §2 の表 |

**新しい取込経路を作るときは、必ず同時に expected-vs-actual 監査を作る** (監査の無い経路は気づかないうちに止まる)。

**--skip-existing の意味**: 「ファイルがあるか」ではなく **docID の比較**。同じ docID を抽出済み → skip / 壊れた JSON・短信由来 → 再抽出 / 新しい docID (訂正版) → 再抽出 / 古い ZIP が新しい store を上書きしない (ダウングレード防止)。半期 ZIP の判定対象は `{年}_Q2.json`。

## 4. push 手順 (チェックリスト)

**LLM-Project (public) — Actions の挙動が変わる:**
1. `git diff origin/main..main --stat` で差分を確認。**メールアドレス・個人のパス・API キーが入っていないか** (public リポ)
2. daily_update.py を触ったとき: `.venv/bin/python daily_update.py --days 2 --no-push` を1回 → ログ確認
3. push → 翌朝 `health_check.py` で ACTIONS が成功か確認

**kinmyakucode (StockFlow) — そのまま本番サイトに出る:**
1. `git -C StockFlow pull --rebase` (bot の毎朝の commit を取り込む)
2. `.venv/bin/python health_check.py --gates` (payout・forbidden・report_quality)
3. データを大きく変えたとき: 分布の端を目視 (ランキング1位・最下位、売上 YoY ±50% 超の社数)
4. ファイル数: `find StockFlow/frontend/public -type f | wc -l` → **15,000 未満** (Cloudflare Pages は1デプロイ 20,000 ファイルまで。ビルド後の out/ で数える)
5. commit → push → 5分後に本番3ページを目視 (トップ / 変更した企業 / ランキング)
6. **「done」と書く前に実物を見る**

## 5. リカバリ手順: 取込が止まっていたとき (POSTMORTEM §3)

順序どおりに。**飛ばさない**:
1. **場所の確認**: `health_check.py --local` → `pdf_xbrl` と store があるか (無ければ `ops/restore_from_ssd.sh`)
2. **ZIP の有無**: `.venv/bin/python yuho_audit.py --days 30` → NO_ZIP (ダウンロード漏れ) と MISSING (抽出漏れ) を分ける
   (NO_ZIP は「ZIP も store も無い」時だけ。store に当該書類が入っていれば ZIP が手元に無くても OK と数える — Actions の runner は前日までの ZIP を持たないため。2026-12-14 修正)
3. **ダウンロード漏れ**: `.venv/bin/python daily_update.py --date YYYY-MM-DD --no-push` を該当日ごとに
4. **抽出漏れ**: 壊れた残骸が疑われる年は **強制再抽出 (--skip-existing を外す)**:
   `.venv/bin/python financial_analysis_system/xbrl_batch_extractor.py --scan-folder pdf_xbrl --years <年>`
   (出力先の既定は正史 store。2026-12 に修正済み。旧版は `--output` を忘れるとレガシー store に書いた = †G 事故)
5. **全量検算**: `.venv/bin/python financial_analysis_system/audit_yuho_coverage.py --years 2025,2026`
6. **再生成**: `StockFlow/scripts/generate_all_companies.py` → `integrate_hidden_assets.py` → `StockFlow/frontend/scripts/generate_metrics_summary.py`
7. **ゲート**: `health_check.py --gates` が全部 PASS
8. **分布の端を目視** → commit + push → 本番確認 → **snapshot-upload で R2 も更新** (しないと翌朝の Actions が古い store から作り直す)

## 6. 秘密情報のルール

- 置き場所は2つだけ: `backend/.env` (EDINET_API_KEY・Fudousan_API_KEY・SEC_CONTACT_EMAIL など) / `backend/keys/` (Google のサービスアカウント)。どちらも丸ごと gitignore 済み。
- Actions は GitHub Secrets (7種)。登録は `gh secret set` で、**値をチャット・ログ・コードに書かない**。
- `credentials.json` は全階層で gitignore 済み。**新しい鍵ファイルは追加前に `git check-ignore <path>` で確認**。
- LLM-Project は **public**。メールアドレス・個人のパス (`/Users/<名前>`・Windows のユーザー名)・API キーを書かない。
- SSD バックアップには鍵も入る → SSD は APFS (暗号化) を推奨。

## 7. ファイル衛生のルール

- **新しいスクリプトの冒頭には【役割】【呼び出し元】【状態】の3行を書き**、そのフォルダの README.md の表に1行足す。
- パスは「リポ相対の既定 + 環境変数で上書き」(PROJECT_ROOT・PDF_ROOT・XBRL_STORE・FIXED_ASSETS_ROOT・LAND_PRICE_DB・STOCKFLOW_ROOT・SPLIT_PDF_ROOT・COMPANY_DATA_DIR・EDGAR_DATA_DIR)。**絶対パスを書かない**。
- 単発の調査スクリプト (check_・analyze_・debug_・compare_) は役目が済んだら `archive/` の該当カテゴリへ (archive/README.md)。
- 出力系 (`output_v*`・`company_data/`・`*.log` など) は gitignore 済み。git status に出たら .gitignore に追記。
- **ログの保持**: `rotate_logs.py --apply` (weekly_audit.sh に組込済み)。daily_update 60日・recovery 系 90日を超えたら gzip で `logs/archive/` へ (削除はしない)。EDINET キャッシュは yuho_audit と同じ最小形式 (periodStart を含む)。
- 手動ツール用の追加ライブラリは `requirements-tools.txt` (用途地域の pyshp・shapely、JPX の xlrd など)。

## 8. Claude Code・自動化

- **スキル** (`/daily-ops`・`/recover-pipeline`・`/pre-push`・`/adsense-recheck`・`/article-draft`・`/x-daily`・`/tanshin-tweet`) は 2026-12-06 に Mac 版へ移植済み。置き場は `.claude/` (git 管理外・SSD バックアップの対象)。一覧は `.claude/skills/README.md`。
- `ops/ops_auto_diag.sh` — 異常時だけ `claude -p` (読み取り専用) で診断を `logs/ops_advice.md` に保存。launchd 登録は費用が発生するのでユーザー判断 (ops/README.md)。claude CLI が PATH に必要。
- **push・削除・再抽出・launchd 登録・外部投稿を伴う操作は自動化しない** (人間の承認を残す)。
- **X 運用ツール** は `StockFlow/x_auto_poster/` (kinmyakucode 側で gitignore・SSD バックアップの対象)。2026-12-06 に SSD の Windows コピーから取込み、
  短信 PDF の置き場 (`ir_tanshin/`、環境変数 IR_TANSHIN_DIR) と Chrome の起動 (`start_chrome_debug.sh`、専用プロファイル ~/chrome_debug_profile) を Mac 化した。
  **Mac での初回は x.com へのログインが必要**。運用ルールは `/x-daily` と Claude メモリ (`feedback_x_scheduling_live_post_bug.md` ほか)。
  キューに 7月の過去行5件が残っている (画像パスが Windows のまま。x_preflight が FAIL にする → `--archive-stale` で退避するかはユーザー判断)。

## 9. 未解決事項 (2026-12-05)

**毎日の自動更新の再開 (最優先・ユーザー作業)**
- [x] Actions の Secrets 7種 → 2026-12-11 登録済み (R2 バケットは `kinmyaku-data2`)
- [x] 初回 snapshot-upload → 2026-12-11 済み (137,688 files・圧縮 186MB)。同日の手動 run 48800244761 が全ステップ成功、CI の再生成結果は手元と一致 (No frontend changes)
- [ ] 手元の yuho_audit が FAIL (2026-12-05: 欠落4件・STALE 2件)。upload 前に解消する
- [x] 本番サイトのデータ → 2026-12-11 に追い付き分 3,702 files を push・公開済み
- [x] **公開中のサイトに数字の誤り (2026-12-11 発覚)**: 204社で年度の数字が隣の年度の値 (多くは 2025年度に 2026年度の値)、54社に隣の年度を丸写しした架空の年度行。原因は generate_all_companies.py が同じ証券コードのフォルダを1つずつ処理し、年度ファイルの無い年を前後の年度で埋めていたこと。修正・公開済み (2026-12-11。証券コード単位で束ねる・前後年度での上書き廃止・丸写し行は LLM 文が無く売上が隣と一致するものだけ削除・store に無い四半期は既存行を残す)
- [x] 追い付き後の手元で 139社の四半期が縮む → 上と同じ原因。修正後は公開版より減る会社 0 (7442 は store 未回収のため公開版の行を保持)

**データ**
- [x] 短信の取りこぼし: EDINET 対象が0件の日に daily_update.py が短信 (Step T/T2) まで飛ばしていた → 2026-12-11 修正 (0件の日も Step T へ進む)。12/1〜10 を Mac で取り戻し
- [x] 過去の半期ファイルの年度ずれ → 2026-12-12 整理 (全年度で 1,740 件: 年度ずれ 494・半期を Q1/Q3/年度として保存 1,246)。正しいデータの無い 1,075 期間は `StockFlow/scripts/retracted_periods.json` で公開行を削除。記録は logs/data_fixes_20261212/ (git 管理外)
- [x] 9444 の 2026年度売上 3.4億円 → 決算期変更の8日間の変則決算の有報が12か月の年度ファイルを上書きしていた。2026-12-12 修正 (178億円)
- [x] 215A タイミー中間期・9262・8253 → 2026-12-12 修正 (短信の予想レンジ誤読 32件・連結初年度の P/L 空欄 9件・投資信託の報告書 (fundCode) の混入)
- [x] KPI カード・業績推移が store を直しても古いまま (enrich_existing_report が作り直していなかった) → 2026-12-12 修正
- [x] 半期整理で 2027_Q1 が空になった 136 社 → 2026-12-13 に各社 IR の短信 PDF から 93 社回復 (4〜6月決算。四半期末の一致・前年比の再計算・store の中間期/年度との比率で検算)。記録は logs/q1_recovery_nonmarch_20261212/ (git 管理外)
- [ ] 上の残り 43 社 (IR サイトの URL が手元に無い 17・PDF が見つからない 24・前年同期の数字が無く検算できない 2: 3236・3446)
- [x] 変則決算 (決算期変更の短い期) の有報が12か月分の年度ファイルを上書きしないガード → 2026-12-13 実装 (xbrl_batch_extractor: 年フォルダの ZIP は事業年度末の年がラベルと同じものだけ候補・12か月を先に保存・短い期は irregular_{年}_{期末}.json に別保存)。既存の同型 61 件 (多くは3月→12月決算への変更年) を12か月の数字に作り直し
- [ ] 4735・9565 の 2026年度: 訂正有報の DEI の期間が短い期と重なり不自然 → 現状 (短い期) のまま。要確認
- [x] 短信の四半期の取り違え (第1四半期短信に載る「第2四半期累計の予想」context で Q2 と判定・第3四半期短信に混ざる第1四半期の実績 context で Q1 と判定) → 2026-12-13 修正 (tanshin_xbrl_extractor: 予想 context を除外し、ファイル名の期間末と一致する四半期を採る)。手元の短信 6,468 件で旧/新を比べ、変わる 74 件はすべてファイル名どおり・数値の変化 0。store の誤ラベル 28 件を退避し正しい四半期へ (+3421 付け替え)
- [x] **3421 稲葉製作所の 2027_Q2.json が 12-13 朝の CI で復活** → 12-13 に退避・再生成・R2・push (StockFlow f8d67ee36)。再発防止の短信修正も root fa6f122 で反映 (12-11 の短信を旧コードが再処理し、第1四半期を Q2 として保存)。retracted_periods は「store に無い期間」しか消さないので効かない。直すには store の誤ファイル退避 + 再生成 + StockFlow push + R2 snapshot。再発防止は上の短信の修正の root push
- [x] 決算更新日 (2026-12-13 実装・StockFlow f8d67ee36 / root fa6f122 / R2 済み・`logs/disclosure_dates_20261213/`): 短信の発表日と EDINET 書類の提出日 (`filing_date`) の新しい方を index.json に `disclosedAt`/`disclosedDoc` として出し、トップの企業一覧で並べ替え。**filing_date は過去分を手元で書き足しただけ** → R2 snapshot に上げないと CI の再生成で日付が古く戻る。今後の書類に付けるには xbrl_batch_extractor の root push が必要
- [ ] 赤字かつ債務超過で ROE がプラス表示になる行 95 行 / 銀行・保険の表に経常利益と同じ値が「営業利益」として残る
- [ ] CI 内の yuho_audit (daily_update の Step 8b) が「ZIPなし」を毎回出す: pdf_xbrl は snapshot に入らないため、当日以外の ZIP が CI に無い。単独ステップ (--days 2 --strict) は PASS。ノイズで本物の警告が埋もれないよう要整理
- [ ] 2026年8月〜10月中旬の短信 (主に3月決算の第1四半期) は TDnet から消えて未回収。各社 IR から取るかは要判断
- [ ] 有報の全量カバレッジで STALE 449件 (訂正有報の年度振り分けの疑い)
- [x] 134項目 (B/S 内訳・CF 明細) の欠落 → 2026-12-19 解消。2026年3月期の年次ほぼ全社・四半期のほぼ全期間で空だった。抽出本体が毎回入れる (`raw_tag_fields.py`)。過去分は書き足し済み (約140万値)。同日、日本基準の投資CF が全年度で取れていなかった件 (タグ名の取り違え) も修正・書き足し (54,917 ファイル)。記録 `logs/statement_links_20261219/`
- [ ] `{年}_statements.json` (extract_all_statements) は 2026年度が未生成のまま。日次に入っていない
- [x] **別の年度の訂正有報が年度ファイルに入っていた: 487 社×年** (2026-12-19 修復。隣の年だけでなく 2〜6年前の訂正も入っていた。例: カルビー 2018 = 2017 の数字、神戸物産 2026 = 2020 の数字)。440 件は正しい年度の有報から抽出し直し、47 件は正しい有報が手元に無いので年度ファイルを外した (公開側は `StockFlow/scripts/retracted_periods.json`)。抽出側は「事業年度末の年がフォルダの年と違う有報は年次に使わない」(find_xbrl_zips)。記録・退避 `logs/year_copy_fix_20261219/` (plan2.csv・before/)。**年度が欠けたままの会社**: 2389 の 2025・4331 と 6489 の 2026・4169 の 2024・6619 の 2023 (本物の有報が未取得 → §5)
- [ ] **四半期報告書が年次として入っている年度: 2,638 社×年** (うち 2015 年が 2,465 社。その年の有報が手元に無く、第3四半期などの累計が {年}.json になっている = 9か月の数字が1年分として出る)。一覧 `logs/year_copy_fix_20261219/wrong_year_all.csv`。find_xbrl_zips の「有報が無ければ四半期」が原因。外すと約2,500社のページから 2015 年が消えるので未着手
- [ ] 134項目を足した期の派生指標 (`*_calc`・信用ストレス系) は計算し直していない (一括で再計算すると既存の interest_coverage_ratio_calc が約45%のファイルで変わるため見送り)
- [ ] 含み資産の表示が 2024年度で固定 (integrate_hidden_assets.py・daily_update.py が 2024 年版を優先)
- [ ] 過去年度の「単体のみ」全欠損 約499社 (例: 2130 2025年度)。現コードで対象年度を再抽出すれば回収できる
- [ ] 建設業などの業界別 revenue タグ欠落 (1950 日本電設工業)。FALLBACK_TAGS に NetSalesOfCompletedConstructionContracts 系の追加を検討
- [ ] 誤ラベルの `訂正有報` ZIP (実体は半期) が `pdf_xbrl/2026/有報/` に残る (5942・9872)。無害化済みだが `半期/` への移動が望ましい
- [ ] **要方針決定**: 保険業の「売上」定義 ((a) 全社経常収益で統一 / (b) IFRS17 組のみ保険収益)
- [ ] レポート文と store の売上の乖離 232行 (report_reconcile.py)。LLM レポートを再開するかの判断待ち

**サイト**
- [ ] AdSense のスクリプトが CSP でブロックされている (`StockFlow/frontend/public/_headers`)
- [ ] ビルド後の out/ が 19,078 ファイル (Cloudflare Pages の上限 20,000 に近い)
- [ ] `public/sitemap.xml` は sitemap 0〜7 を列挙しているが、`sitemap.ts` が作るのは 0〜4 (5〜7 は 404 の疑い)
- [ ] en/es の辞書の二重管理のずれ (`src/dictionaries` と `public/locales`)。企業別掲示板を公開する前に同期と、privacy/terms への投稿条項が必要
- [ ] **日本企業の 2025年レポート18件が台湾企業で上書きされている** (6861 キーエンス→睿生光電、6902 デンソー→GOGOLOOK、6645 オムロン、6753 シャープ、1802 大林組 など)。`public/data/reports/{code}_{year}.json` を日本と台湾 (generate_us_tw_companies.py) で共用しているため。2026-03-16 の台湾追加から。台湾側のファイル名を分ける修正が必要
- [ ] `/salary` (年収比較) は本番で空表示のまま、2026-07-20 から検索エンジンの登録対象。generate_salary_data.py で作れる (入力は Mac にある) が未実行
- [ ] R2 の旧 2026.json 617件の削除 / Search Console 再クロール / AdSense 再申請 (S0 T9)

**自動更新の設計**
- [ ] CI (Actions) が毎日更新した store を Mac へ取り込む手順が無い。Mac から snapshot-upload すると CI の更新を古い版で巻き戻せる (REFUSED はファイル数の減少しか見ない)。「書き手は CI だけ。Mac で直すときは先に snapshot-download で最新を取り込む」を決めてから運用を始める
- [ ] 半期報告書から作った `{年}_Q2.json` 7,119件 (2024〜2027年) は quarter 欄が無い。サイト生成はファイル名で分けるので影響なし。欄で判定するツールは半期を通期と取り違える (X の indicator_card は 2026-12-06 に修正)

**X 運用**
- [ ] X の自動化ルールは「サイトをスクリプトで操作する自動化」を禁止 (永久凍結もありうる)。今の予約ツール (Playwright で x.com を操作) はこれに当たる。続けるか、手で予約するか、公式 API (従量課金) に作り替えるかの判断が必要 (.claude/skills/x-daily)

**Mac 環境**
- [x] 米国の SEC 生データ (`us_financial_analysis/edgar_data/`) は 2026-12-06 に SSD から取込済み。ただし中身は 2026-03-07 時点 → 米国企業を更新するときは SEC から取り直す
- [x] LLM レポート (`financial_analysis_system/Report本番用/`、3,631社・15,017件) を 2026-12-06 に SSD から取込済み
- [x] 分割 PDF (`pdf_split/`・旧 E:/PDF/本番用PDF分割、2015〜2025年・3,862社・約217万ファイル) を 2026-12-06 に SSD から取込済み。extract_company_data.py は Mac で動作確認済み。分割は 2026-01 時点で止まっている (分割ツール `PDF_Getter/` は Windows 版のまま)
- [x] X 投稿ツール (`StockFlow/x_auto_poster/`)・`PDF_Getter/`・Claude のスキル (`.claude/`) も 2026-12-06 に取込済み。**この Mac の手元が正本** (2026-12-06 夜に SSD を全件・中身まで突合。下の 7442 だけが例外)
- [ ] **7442 中山福の過去データが Mac に無い** (xbrl_store 約60件・pdf_xbrl 2015〜2026年 75件・fixed_assets_store 3件・pdf_split と Report本番用のフォルダ)。社名の「福」が互換漢字 (U+FA1B) で、macOS の NTFS ドライバはこの名前を一覧に出しても開けない。**rsync (macOS 標準の openrsync) はエラーを出さずに飛ばして終了コード 0** を返したため取込で抜けた。サイトの 7442.json は Windows 時代の12年分を持つが、Mac や CI で全件再生成すると縮む。取り出しは root で生デバイスを読むしかない。手順: ① `python3.12 -m venv /tmp/ntfsvenv && /tmp/ntfsvenv/bin/pip install dissect.ntfs` ② `diskutil list` で SSD の番号を確かめ、`sudo /tmp/ntfsvenv/bin/python -I _windows_archive/ssd_audit_2026-12-06/scripts/recover_7442.py /dev/rdisk<N>s2 <作業用フォルダ>` (SSD は読むだけ) ③ `.venv/bin/python -I _windows_archive/ssd_audit_2026-12-06/scripts/place_7442.py <作業用フォルダ>` で検証し、問題なければ `--apply` で置き場へコピー (上書きしない)
- [x] 旧 Windows のリポ直下にあった `xbrl_store/` (正史とは別のレガシー置き場・3,737社・11.7GB) は SSD に置いてきた。CWD 依存のバグで書かれた古い版で、正史に無いデータは0件、値は 7/12 修正前の営業利益 (経常利益の混入) のまま。**戻さない**
- [x] SSD にしか無かった旧 Windows の置き土産 (X 用チャート画像 2.6万件・LLM レポートの旧版出力・Windows 最後の日次ログ・Mac 用に書き換える前のスキルと X ツール・Windows の Claude 会話記録・X 用動画・上場廃止企業の初期ダウンロードなど 33,521件・2.7GB) を 2026-12-06 に `_windows_archive/` へ集めた (git 管理外・バックアップ対象・運用では使わない。中身は `_windows_archive/README.md`、突合結果も同じ場所)。**7442 を取り出せば、kinmyaku の分で旧 SSD にしか無いものは無くなる** (上の旧 `xbrl_store/` とビルド生成物を除く)
- 教訓: NTFS から Mac へのコピーは、終了コードではなく「コピー元の一覧の件数」と「コピー先の件数」を突き合わせて確かめる。読めない名前は一覧に出るので、一覧と stat の件数差で見つかる
- [ ] SSD バックアップの初回 (ops/backup_to_ssd.sh)。raw_tags の控えは今この Mac にしかない。**旧 Windows の SSD (NTFS) は Mac から書き込めない**ので、APFS (暗号化) の SSD が別に要る
- [ ] Mac のフォルダ名は約4割が NFD (濁点が別の文字。xbrl_store 2,763社・pdf_xbrl 約12万件など)。Mac (APFS) では同じ名前として扱われ問題ないが、Linux の CI と R2 では別名になる。r2_sync.py は 2026-12-06 から NFC に揃えて上げる。フォルダ名から社名を取るツールを新しく書くときは `unicodedata.normalize("NFC", ...)` を通す

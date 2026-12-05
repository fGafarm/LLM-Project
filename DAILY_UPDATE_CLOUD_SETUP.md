# PC不要の毎日自動更新 (GitHub Actions + Cloudflare R2) — セットアップ手順

> 2026-12-05 改訂 (Mac移行・snapshot方式)。旧版 (Windows / ファイル単位同期) は git 履歴参照。

## 構成

```
[GitHub Actions cron 06:00 JST]  (.github/workflows/daily-update.yml)
  ├─ checkout LLM-Project + kinmyakucode
  ├─ R2 snapshots/pipeline-inputs/latest.tar.gz を展開   ← raw_tags 除外の入力一式 (~1.3GB)
  │     manifest のファイル数と展開数を検算 (破損検知)
  ├─ daily_update.py --days 2   (EDINET有報/半期 + TDnet短信 → store → frontend JSON 再生成)
  ├─ 品質ゲート (配当性向単位 / 推奨表現 / LLM謝罪文 / public 15,000 ファイル上限)
  ├─ R2 へ snapshot 更新 (前回比 99% 未満のファイル数なら拒否 = 巻き戻り防止, 14世代保持)
  │     + 新規 raw_tags / ZIP 原本を個別ファイルでアーカイブ
  ├─ kinmyakucode へ public/data を bot commit + push → Cloudflare Pages 自動デプロイ
  └─ yuho_audit (EDINET提出一覧 vs ZIP vs store) — 取込漏れがあれば run を赤に
```

### なぜ snapshot 方式か
`financial_analysis_system/xbrl_store` は raw_tags 込みで **約87GB / 20万ファイル**。
日次処理が読むのは core JSON + statements (**約1.2GB**) だけで、raw_tags は
オフラインの修復ツール (migrate_*.py 等) の原料。ランナーのディスク (~14GB) と
R2 無料枠 (10GB) に収めるため、raw_tags を除いた tar.gz 1個を往復させる。
**raw_tags の正本は Mac ローカル (+ SSD バックアップ)**。CI で新たに作られた raw_tags は R2 に個別アーカイブされる。

## ユーザー作業 (約20分・初回のみ)

### 1. Cloudflare R2
- ダッシュボード → R2 → バケット `kinmyaku-data` を作成 (既にあれば流用)
- R2 → Manage R2 API Tokens → Create API token: **Object Read & Write**、対象バケットを限定、TTLなし
- 控える: Access Key ID / Secret Access Key / Account ID (32文字)

### 2. GitHub トークン (kinmyakucode への push 用)
- 推奨: Fine-grained token → Repository access: `fGafarm/kinmyakucode` のみ → Permissions: **Contents: Read and write**
- 有効期限を付けた場合はカレンダーに更新日を入れる (切れると checkout で即失敗する)

### 3. Secrets 登録 (Mac のターミナルで。値はチャットに貼らない)
```bash
cd ~/dev/kinmyaku
R=fGafarm/LLM-Project
gh secret set R2_ACCOUNT_ID        -R $R      # 対話入力で貼り付け
gh secret set R2_ACCESS_KEY_ID     -R $R
gh secret set R2_SECRET_ACCESS_KEY -R $R
gh secret set R2_BUCKET            -R $R --body kinmyaku-data
gh secret set KINMYAKU_PUSH_TOKEN  -R $R
# backend/.env から転記 (画面に値を出さない)
gh secret set EDINET_API_KEY   -R $R --body "$(grep '^EDINET_API_KEY=' backend/.env | cut -d= -f2-)"
gh secret set FUDOUSAN_API_KEY -R $R --body "$(grep '^Fudousan_API_KEY=' backend/.env | cut -d= -f2-)"
gh secret list -R $R   # 7件あること
```

### 4. 初回 snapshot を Mac から R2 へ (1回だけ・数分)
```bash
cd ~/dev/kinmyaku
export R2_ACCOUNT_ID=... R2_ACCESS_KEY_ID=... R2_SECRET_ACCESS_KEY=... R2_BUCKET=kinmyaku-data
.venv/bin/python r2_sync.py snapshot-upload pipeline-inputs \
  financial_analysis_system/xbrl_store fixed_assets_store land_price_data/land_price_by_city.json \
  --exclude '*_raw_tags.json'
```
**必ず Mac 側の追い付き実行 (下記) を終えてから**上げる。古い store を上げると以後の CI がそこから再生成する。

### 5. 動作テスト
- GitHub → LLM-Project → Actions → Daily Stock Data Update → Run workflow (days=2)
- 成功したら翌朝 06:00 から自動。`gh run list -R fGafarm/LLM-Project -L 5` で確認

## 長期停止からの回収 (今回のようなケース)
Mac でローカル実行 → 中身確認 → push → snapshot-upload の順:
```bash
.venv/bin/python daily_update.py --days <停止日数> --no-push   # --no-push: commit/push しない
# 確認: logs/daily_update_*.log 末尾の yuho_audit が欠落0か / StockFlow の git diff の中身
```
- **TDnet (決算短信) は約1か月分しか遡れない**。それより古い短信は回収不可 (有報・半期は EDINET から10年遡れる)
- 数日程度の停止なら Actions の手動実行で `days` を増やせば足りる

## ロールバック
```bash
python r2_sync.py snapshot-download pipeline-inputs --date YYYY-MM-DD   # history から復元
```
サイト側は kinmyakucode の該当 bot commit を revert。

## トラブルシューティング
- **Checkout kinmyakucode で失敗 (数秒で赤)**: KINMYAKU_PUSH_TOKEN 未登録/期限切れ (2026-07 の連続失敗の原因)
- **Download で "manifest が R2 にありません"**: 手順4 未実施
- **Upload で REFUSED**: ファイル数が前回比99%未満 = 巻き戻りの疑い。原因を調べ、意図的なら手元から `--force`
- **public files ガードで失敗**: Cloudflare Pages の 20,000 ファイル上限対策 (public/data の R2 移行) が必要

## コスト
R2: snapshot ~0.3GB × 15世代 + ZIP/raw_tags アーカイブで当面 10GB 無料枠内 (超過しても $0.015/GB・月)。
Actions: LLM-Project は public リポのため無料。

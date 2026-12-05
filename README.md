# LLM-Project — 金脈コード (kinmyakucode.com) のデータ生成リポジトリ

日本の上場企業の決算データ (EDINET の有報・半期、TDnet の決算短信) を毎朝取得して検算し、
サイト [kinmyakucode.com](https://kinmyakucode.com) 用の JSON に変換するパイプラインです。

- **全体の関係図 → [ARCHITECTURE.md](ARCHITECTURE.md)** (最初にここを読む)
- 毎朝の自動更新 (GitHub Actions + Cloudflare R2) の設定 → [DAILY_UPDATE_CLOUD_SETUP.md](DAILY_UPDATE_CLOUD_SETUP.md)
- 運用ルールブック (毎朝の確認・push 手順・復旧手順・未解決事項) → [OPS.md](OPS.md)

サイト本体は別リポ **kinmyakucode** (private) で、このリポの `StockFlow/` に clone して使います (このリポの git には入りません)。

---

## フォルダの地図

| パス | 役割 | git |
|---|---|---|
| `daily_update.py` | **日次パイプラインの本体** (EDINET・TDnet → store → サイト用 JSON → 監査) | ○ |
| `yuho_audit.py` / `tanshin_audit.py` | 取込漏れ監査 (有報・半期 / 決算短信)。日次で自動実行 | ○ |
| `r2_sync.py` | Cloudflare R2 との入出力 (snapshot の往復) | ○ |
| `health_check.py` | 健康診断 (Actions の成否・本番データの鮮度・git・秘密情報。`--local` で手元も)。毎朝これ1つ | ○ |
| `rotate_logs.py` / `report_reconcile.py` | ログ整理 / 表示と store の売上突合 (手動) | ○ |
| `us_yuho_audit.py` / `tw_audit.py` | 米国・台湾の取込漏れ監査 (手動) | ○ |
| `requirements-daily.txt` / `requirements-tools.txt` | CI (日次) で入れる Python パッケージ / 手動ツール用の追加分 | ○ |
| `.github/workflows/daily-update.yml` | 毎朝 06:00 JST の自動更新 | ○ |
| [`ops/`](ops/README.md) | Mac の運用スクリプト (SSD バックアップ・復元、週次監査、自動診断、launchd テンプレート) | ○ |
| [`financial_analysis_system/`](financial_analysis_system/README.md) | XBRL 抽出・検算・含み資産などの処理群と、正本データ `xbrl_store/` | コードのみ ○ |
| [`us_financial_analysis/`](us_financial_analysis/README.md) | 米国企業 (SEC) の取得・変換 (手動) | コードのみ ○ |
| [`tw_financial_analysis/`](tw_financial_analysis/README.md) | 台湾企業 (TWSE) の取得 (休止中) | コードのみ ○ |
| `StockFlow/` | サイト本体 (別リポ kinmyakucode) | × (別リポ) |
| `pdf_xbrl/` | EDINET・TDnet の ZIP 原本 (約72GB) | × |
| `fixed_assets_store/` | 設備・含み資産のデータ | × |
| `land_price_data/` | 地価DB・用途地域などの原本 | × |
| `pdf_split/` | 有報 PDF を章ごとに分割したもの (2015〜2025年・3,862社・189GB)。会社情報の抽出が読む | × |
| `PDF_Getter/` | 有報 PDF の取得・章分割ツール (Windows 版のまま。Mac では未調整) | × |
| `backend/` | **秘密情報だけを置く場所** (`.env`・`keys/`)。中身は絶対にコミットしない | × |
| `logs/` | 実行ログ・監査結果・棚卸しレポート | × |
| [`docs/`](docs/) | 作業記録 (`history/`) と計画書 (`plans/`) | ○ |
| [`archive/`](archive/README.md) | 役目を終えた旧版・単発・Windows 専用のファイル (実行しない) | ○ |

## 各ファイルの役割の調べ方

1. 各 `.py` の冒頭に **【役割】【呼び出し元】【状態】** があります。VS Code ならファイルを開くかホバーで見えます。
2. フォルダごとの一覧は、そのフォルダの `README.md` にあります。
3. 「状態」の意味:
   - **稼働中** … 毎朝の自動更新 (CI) で動いている
   - **手動ツール** … 必要なときに人が実行する
   - **入力待ち** … コードは Mac で動くが、入力データが Mac に無い (2026-12-06 に分割 PDF・SEC の生データ・LLM レポートを SSD から取り込んだので、今は該当なし)
   - **休止中 / 停止中** … 今は動かしていない (再開するかは未決定のものを含む)

## よく使うコマンド (Mac)

```bash
cd ~/dev/kinmyaku
.venv/bin/python health_check.py                       # 朝の確認 (Actions・本番データ・git・秘密情報)
.venv/bin/python daily_update.py --days 2 --no-push   # 手元で日次処理 (commit/push しない)
.venv/bin/python yuho_audit.py --days 7               # 有報・半期の取込漏れを確認
gh run list -R fGafarm/LLM-Project -L 5                # 自動更新の結果を確認
ops/backup_to_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup   # git 管理外データの控え
```

Python の環境: `python3 -m venv .venv && .venv/bin/pip install -r requirements-daily.txt -r requirements-tools.txt`

## 秘密情報のルール

- 置き場所は `backend/.env` と `backend/keys/` だけ (どちらも丸ごと gitignore 済み)。CI は GitHub Secrets を使う。
- このリポは **public** です。メールアドレス・個人のパス・API キーをコードやログに書かないこと。

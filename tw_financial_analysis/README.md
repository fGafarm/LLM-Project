# tw_financial_analysis/ — 台湾企業 (TWSE) の取得 【休止中】

台湾企業 (約1,080社) の財務を TWSE OpenAPI と MOPS から取得します。
**サイトの台湾企業ページは生成されていません** (データだけが index.json に残り、リンク切れの原因になっています)。
復活させるか撤去するかは未決定です。

| ファイル | 役割 | 状態・注意 |
|---|---|---|
| `twse_data_fetcher.py` | TWSE/MOPS から財務を取得 → `tw_xbrl_store/`、原本 HTML を `raw_mops/` に保存 | 民国年は日付から自動 (2026-12-14〜)。`--quarters` で第1〜第3四半期 (期首からの累計、直近6年) を `{年}_Q{n}.json` に。`--from-raw` で保存済み HTML から読み直し |
| `tw_xbrl_store/` | 台湾の財務データ (git 管理外) | StockFlow/scripts/generate_us_tw_companies.py が読む |
| `raw_mops/` | MOPS の原本 HTML (git 管理外・再解析用に保全) | なし |

取込漏れの監査はルートの `tw_audit.py` (手動)。業種は `StockFlow/scripts/fetch_tw_sectors.py`。

## 2026-12-14 の取り直し

- 第1〜第3四半期 2021〜2026年 (MOPS 彙總報表。1,088社・18,538ファイル)。原本は `raw_mops/`、記録は `logs/tw_refresh_20261214/`
- 以前は OpenAPI の最新四半期を `{年}.json` (例: 2026.json = 2026年Q1) に保存していた → `{年}_Q{n}.json` に改め、旧ファイルは `tw_xbrl_store_backup_20261214_q1_named_as_year/` へ
- 金融業 (銀行・金控・証券・保険) の項目名を読み替えに追加。年度ファイルの空き (純利益など、各年23社) は保存済みの第4四半期の表から埋めた (既存の値は書き換えない。埋めた項目は `filled_from_mops_q4`)
- MOPS の表は第2四半期だけ社数が多い (第1・第3四半期に載らない会社がある)。読み取り漏れではなく元の表の中身
- 取り直し前の store は `tw_xbrl_store_backup_20261214/`


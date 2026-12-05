# tw_financial_analysis/ — 台湾企業 (TWSE) の取得 【休止中】

台湾企業 (約1,080社) の財務を TWSE OpenAPI と MOPS から取得します。
**サイトの台湾企業ページは生成されていません** (データだけが index.json に残り、リンク切れの原因になっています)。
復活させるか撤去するかは未決定です。

| ファイル | 役割 | 状態・注意 |
|---|---|---|
| `twse_data_fetcher.py` | TWSE/MOPS から財務を取得 → `tw_xbrl_store/`、原本 HTML を `raw_mops/` に保存 | 休止中。`current_roc = 114` (民国年) を毎年手で更新する必要あり |
| `tw_xbrl_store/` | 台湾の財務データ (git 管理外) | StockFlow/scripts/generate_us_tw_companies.py が読む |
| `raw_mops/` | MOPS の原本 HTML (git 管理外・再解析用に保全) | なし |

取込漏れの監査はルートの `tw_audit.py` (手動)。業種は `StockFlow/scripts/fetch_tw_sectors.py`。

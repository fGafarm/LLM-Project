# ops/ — Mac での運用スクリプト (バックアップ・週次監査・自動診断)

毎日の自動更新は GitHub Actions (`.github/workflows/daily-update.yml`) が担当し、Mac は不要です。
ここにあるのは、Mac 側で**任意に**使う運用の補助です。Windows 時代の版は `../archive/windows/` にあります。

| ファイル | 役割 | 実行 | 旧 Windows 版 |
|---|---|---|---|
| `backup_to_ssd.sh` | git 管理外のデータ (xbrl_store・pdf_xbrl・含み資産・台湾/米国の store など)、`backend/.env`・`backend/keys`、ログ・`_windows_archive/`、Claude メモリと会話ログを外付け SSD へ。追記型 (削除は同期しない) | 手動。SSD を挿したとき (月1回 + 大きな修復の前後) | `backup_to_ssd.ps1` |
| `restore_from_ssd.sh` | 上の逆。新しい Mac の準備・データ破損からの復旧。既定では手元の方が新しいファイルを上書きしない | 手動 | `restore_from_ssd.ps1` |
| `weekly_audit.sh` | health_check (Actions・本番データ・git) + 品質ゲート + ログ整理。`--local` で手元の store の全量監査も | 手動、または launchd (日曜 09:00) | `weekly_audit.bat` |
| `ops_auto_diag.sh` | health_check が異常のときだけ `claude -p` (読み取り専用) を起動し、診断を `logs/ops_advice.md` に保存 | launchd (毎日 07:30) に登録した場合のみ。**費用が発生する** | `ops_auto_diag.ps1` |
| `trigger_daily_update.sh` | 毎朝の更新 (Actions) を Mac の gh で起動する。今日 (日本時間) すでに成功・実行中なら何もしない。`--dry-run` で判定だけ | launchd (06:05・09:30・13:00)。**2026-12-14 登録済み** (12-12〜14 はここに「登録済み」と書きながら実は未登録だった。`launchctl list | grep kinmyaku` で確かめる) | — |
| `save_tdnet_slides.sh` | TDnet の決算説明資料の PDF を、消える前 (約 1 か月) にこの Mac に保存する。持っている物は取り直さず、Mac を切っていた日の分も 33 日前までならまとめて取る。置き場は `output/biz_explainer/tdnet_slides/` (git・R2 の対象外) | launchd (08:10・20:10)。`com.kinmyaku.tdnet-slides` を登録した場合のみ。費用なし | — |
| `launchd/*.plist` | 上のスクリプトを定期実行する launchd のテンプレート (`__PROJ__` を置き換えて使う) | 登録は任意 (trigger-daily は登録済み) | タスク スケジューラ |

## バックアップ (外付け SSD)

```bash
ops/backup_to_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup --dry-run   # 何がコピーされるか確認
ops/backup_to_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup             # 実行 (ログは SSD の _logs/)
```

- **SSD は「APFS (暗号化)」でフォーマットしたものを推奨**。API キー (`backend/.env`・`backend/keys`) も入るため。暗号化されていないと警告が出ます。
- 保存先が `/Volumes/<名前>` にマウントされた別ディスクでなければ止まります (SSD を挿し忘れて内蔵ディスクに約 90GB 書き込む事故の防止)。
- xbrl_store は raw_tags 込みで約 87GB / 20万ファイル。初回は時間がかかり、2回目以降は差分だけです。
- **raw_tags の正本はこの Mac と SSD だけ**です (R2 の snapshot には raw_tags を入れていない)。修復ツール (migrate_*・patch_*) の原料なので、SSD への控えを切らさないこと。

復元:

```bash
ops/restore_from_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup --dry-run
ops/restore_from_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup              # 手元の方が新しいファイルは残す
ops/restore_from_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup --overwrite  # バックアップで全部上書き
```

## 週次監査

```bash
ops/weekly_audit.sh            # 結果は logs/weekly_audit_YYYYMMDD.log。終了コード 0=OK / 1=WARN / 2=CRIT
ops/weekly_audit.sh --local    # 手元で daily_update を回している時期だけ (Actions だけの時期は手元の store が古く誤報になる)
```

## launchd への登録 (任意・ユーザーが実行)

launchd への登録はこの Mac に常駐する設定の変更なので、必要になったときに手で行います。
Mac がスリープ中だった場合は、起きたときに実行されます。

```bash
cd ~/dev/kinmyaku
JOB=com.kinmyaku.weekly-audit        # 自動診断なら com.kinmyaku.ops-diag (claude CLI が PATH に必要・費用あり) / 毎朝の起動なら com.kinmyaku.trigger-daily
sed "s#__PROJ__#$(pwd)#g" ops/launchd/$JOB.plist > ~/Library/LaunchAgents/$JOB.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/$JOB.plist
launchctl list | grep kinmyaku                       # 登録の確認 (health_check の SCHEDULE にも出る)
launchctl kickstart gui/$(id -u)/$JOB                # 今すぐ1回動かす

# やめるとき
launchctl bootout gui/$(id -u)/$JOB && rm ~/Library/LaunchAgents/$JOB.plist
```

- plist は PATH に `/opt/homebrew/bin` を足してあります (launchd の PATH は最小で、`gh` が見えないため)。
- **push・削除・再抽出など状態を変える操作は自動化しません** (人間の承認を残す)。ここにあるのは監査と診断、それに毎朝の更新の「開始ボタン」だけです (trigger-daily。更新の中身は Actions が元々毎朝やっているもので、GitHub の時刻指定が数時間遅れるため開始だけ Mac から押す)。

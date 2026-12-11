#!/bin/bash
# ============================================================
# 【役割】git 管理外のデータ・秘密情報・Claude メモリを外付け SSD へバックアップ (Mac 版)
# 【呼び出し元】手動 (SSD を挿したとき。月1回 + 大きな修復の前後を推奨)
# 【状態】稼働。旧 Windows 版は archive/windows/backup_to_ssd.ps1。一覧: ops/README.md
#
# 使い方 (どこから実行してもよい):
#   ops/backup_to_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup
#   BACKUP_ROOT=/Volumes/<SSD名>/LLM-Project-Backup ops/backup_to_ssd.sh
#   ops/backup_to_ssd.sh <保存先> --dry-run     # 何がコピーされるかだけ表示
#
# 設計:
#   - rsync -a (追記型・削除同期なし = 旧 robocopy /E と同じ)。手元でファイルが消えても
#     (パイプラインの無音停止・誤削除) バックアップ側には残る。--delete は付けない。
#   - 保存先は「/Volumes/<名前> にマウントされた別ディスク」でないと拒否する。SSD を挿し忘れたまま
#     /Volumes/<名前> を作ると内蔵ディスクに 90GB 書き込んでしまうため。
#   - backend/.env・backend/keys (API キー) も入る。SSD は暗号化 (APFS 暗号化) を推奨。
#     暗号化されていなければ警告を出す (止めはしない)。
#   - xbrl_store は raw_tags 込みで約 87GB / 20万ファイル。初回は時間がかかる (2回目以降は差分のみ)。
#     raw_tags の正本はこの Mac だけ (R2 の snapshot には入っていない) なので、ここが唯一の控え。
# 終了コード: 0=成功 / 1=一部失敗 / 2=保存先の問題
# ============================================================
set -u -o pipefail

PROJ="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${BACKUP_ROOT:-}"
DRY=""
for a in "$@"; do
  case "$a" in
    --dry-run|-n) DRY="-n" ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) DEST="$a" ;;
  esac
done

if [ -z "$DEST" ]; then
  echo "保存先を指定してください: ops/backup_to_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup" >&2
  exit 2
fi
case "$DEST" in
  /Volumes/*/*|/Volumes/*) ;;
  *) echo "保存先は /Volumes/<SSD名>/... にしてください (指定: $DEST)" >&2; exit 2 ;;
esac
VOL="/Volumes/$(echo "$DEST" | cut -d/ -f3)"
if [ ! -d "$VOL" ]; then
  echo "SSD が見つかりません: $VOL (挿さっていますか? Finder のサイドバーに出ている名前を使う)" >&2
  exit 2
fi
if [ "$(stat -f %d "$VOL")" = "$(stat -f %d /)" ]; then
  echo "$VOL は内蔵ディスク上のただのフォルダです (SSD がマウントされていない)。中止します" >&2
  exit 2
fi
if [ ! -w "$VOL" ]; then
  echo "$VOL には書き込めません (macOS は NTFS の SSD を読み取り専用でしか扱えない。旧 Windows の SSD がこれ)。" >&2
  echo "      バックアップ先には APFS (暗号化) か exFAT の SSD を使ってください" >&2
  exit 2
fi
if ! diskutil info "$VOL" 2>/dev/null | grep -qE "(FileVault|Encrypted): +Yes"; then
  echo "注意: $VOL は暗号化されていません。API キー (backend/.env・backend/keys) も入ります。" >&2
  echo "      ディスクユーティリティで「APFS (暗号化)」にフォーマットした SSD を推奨します。" >&2
fi

# git 管理外の保存対象 (プロジェクトルートからの相対パス)。無いものは飛ばす
DIRS=(
  "backend/keys"                              # API キー JSON
  "financial_analysis_system/xbrl_store"      # 正史 store (raw_tags の正本はここだけ)
  "financial_analysis_system/company_data"    # 役員・大株主など (extract_company_data の出力)
  "fixed_assets_store"                        # 設備・含み資産
  "land_price_data"                           # 地価 DB・用途地域 A29・ジオコードキャッシュ
  "pdf_xbrl"                                  # EDINET/TDnet の ZIP・PDF 原本
  "pdf_split"                                 # 有報 PDF の章分割 (あれば)
  "tw_financial_analysis/tw_xbrl_store"
  "tw_financial_analysis/raw_mops"            # 台湾 MOPS 生データ (再取得コスト大)
  "us_financial_analysis/us_xbrl_store"
  "us_financial_analysis/edgar_data"          # SEC の companyfacts・10-K 原本 (あれば)
  "financial_analysis_system/Report本番用"    # LLM レポート (企業ページのレポート文の元。作り直すには Ollama で長時間)
  "StockFlow/x_auto_poster"                   # X 投稿ツール一式と短信 PDF (ir_tanshin/)。git 管理外で他に控えが無い
  "PDF_Getter"                                # 有報 PDF の章分割など (git 管理外)
  ".claude"                                   # このプロジェクトのスキル (/daily-ops など。git 管理外)
  "logs"                                      # 日次更新・監査のログ (Windows 時代の分も含む。git 管理外)
  "_windows_archive"                          # 旧 Windows の置き土産 (旧 SSD を手放すための保管庫。README あり)
)
FILES=(
  "backend/.env"                              # EDINET_API_KEY・Fudousan_API_KEY・SEC_CONTACT_EMAIL など
)
# Claude Code の永続メモリ (~/.claude/projects/<プロジェクトパスの記号を - にしたもの>/memory)
SLUG="$(echo "$PROJ" | sed 's/[^A-Za-z0-9]/-/g')"
MEM="$HOME/.claude/projects/$SLUG/memory"

STAMP="$(date +%Y%m%d_%H%M%S)"
mkdir -p "$DEST/_logs"
LOG="$DEST/_logs/backup_${STAMP}${DRY:+_dryrun}.log"
START=$(date +%s)
FAILED=()

echo "バックアップ: $PROJ -> $DEST ${DRY:+(dry-run)}" | tee -a "$LOG"
for d in "${DIRS[@]}"; do
  if [ ! -d "$PROJ/$d" ]; then
    echo "SKIP (手元に無い): $d" | tee -a "$LOG"
    continue
  fi
  echo ">> $d" | tee -a "$LOG"
  [ -z "$DRY" ] && mkdir -p "$DEST/$d"
  if ! rsync -a $DRY --stats --exclude ".DS_Store" "$PROJ/$d/" "$DEST/$d/" >>"$LOG" 2>&1; then
    FAILED+=("$d")
    echo "   失敗 (詳細はログ)" | tee -a "$LOG"
  fi
done
for f in "${FILES[@]}"; do
  if [ -f "$PROJ/$f" ]; then
    [ -z "$DRY" ] && mkdir -p "$DEST/$(dirname "$f")"
    rsync -a $DRY "$PROJ/$f" "$DEST/$f" >>"$LOG" 2>&1 || FAILED+=("$f")
    echo ">> $f" | tee -a "$LOG"
  fi
done
if [ -d "$MEM" ]; then
  echo ">> Claude メモリ ($MEM)" | tee -a "$LOG"
  [ -z "$DRY" ] && mkdir -p "$DEST/_claude_memory"
  rsync -a $DRY "$MEM/" "$DEST/_claude_memory/" >>"$LOG" 2>&1 || FAILED+=("_claude_memory")
else
  echo "SKIP (Claude メモリが無い): $MEM" | tee -a "$LOG"
fi
# Claude Code の会話ログ (同じフォルダの <セッションID>.jsonl と、その下のサブエージェント記録)。
# Mac 側は ~/.claude/settings.json の cleanupPeriodDays (3650日) で自動削除を止めている。
# ここは追記型なので、Mac 側で消えてもバックアップには残る。
SESS="$HOME/.claude/projects/$SLUG"
if [ -d "$SESS" ]; then
  echo ">> Claude 会話ログ ($SESS、memory を除く)" | tee -a "$LOG"
  [ -z "$DRY" ] && mkdir -p "$DEST/_claude_sessions"
  rsync -a $DRY --exclude "memory/" --exclude ".DS_Store" "$SESS/" "$DEST/_claude_sessions/" >>"$LOG" 2>&1 || FAILED+=("_claude_sessions")
fi

MINS=$(( ($(date +%s) - START) / 60 ))
if [ ${#FAILED[@]} -gt 0 ]; then
  echo "*** 失敗あり (${MINS}分): ${FAILED[*]} — 詳細: $LOG" | tee -a "$LOG"
  exit 1
fi
echo "OK (${MINS}分) — ログ: $LOG" | tee -a "$LOG"
exit 0

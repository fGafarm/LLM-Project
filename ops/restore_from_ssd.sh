#!/bin/bash
# ============================================================
# 【役割】外付け SSD のバックアップから git 管理外のデータ・秘密情報・Claude メモリを戻す (Mac 版)
# 【呼び出し元】手動 (新しい Mac の準備・データ破損からの復旧)
# 【状態】稼働。旧 Windows 版は archive/windows/restore_from_ssd.ps1。一覧: ops/README.md
#
# 前提: 先にリポジトリを clone しておく
#   git clone https://github.com/fGafarm/LLM-Project.git ~/dev/kinmyaku
#   cd ~/dev/kinmyaku && git clone https://github.com/fGafarm/kinmyakucode.git StockFlow
#
# 使い方:
#   ops/restore_from_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup --dry-run   # まず何が戻るかを確認
#   ops/restore_from_ssd.sh /Volumes/<SSD名>/LLM-Project-Backup             # 戻す
#   ops/restore_from_ssd.sh <バックアップ> --overwrite                       # 手元の方が新しいファイルも上書き
#
# 既定では「手元の方が新しいファイルは上書きしない」(rsync --update)。手元で更新した store を
# 古いバックアップで巻き戻さないため。新しい Mac への全量復元ならどちらでも同じ結果になる。
# 逆向き (Mac → SSD) は ops/backup_to_ssd.sh。
# 終了コード: 0=成功 / 1=一部失敗 / 2=バックアップが見つからない
# ============================================================
set -u -o pipefail

PROJ="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${BACKUP_ROOT:-}"
DRY=""
UPDATE="--update"
for a in "$@"; do
  case "$a" in
    --dry-run|-n) DRY="-n" ;;
    --overwrite) UPDATE="" ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) SRC="$a" ;;
  esac
done

if [ -z "$SRC" ] || [ ! -d "$SRC" ]; then
  echo "バックアップが見つかりません: ${SRC:-(未指定)} (SSD は挿さっていますか? 例: /Volumes/<SSD名>/LLM-Project-Backup)" >&2
  exit 2
fi
if [ ! -d "$SRC/financial_analysis_system/xbrl_store" ] && [ ! -f "$SRC/backend/.env" ]; then
  echo "これはバックアップのフォルダではないようです (xbrl_store も backend/.env も無い): $SRC" >&2
  exit 2
fi

DIRS=(
  "backend/keys"
  "financial_analysis_system/xbrl_store"
  "financial_analysis_system/company_data"
  "fixed_assets_store"
  "land_price_data"
  "pdf_xbrl"
  "pdf_split"
  "tw_financial_analysis/tw_xbrl_store"
  "tw_financial_analysis/raw_mops"
  "us_financial_analysis/us_xbrl_store"
  "us_financial_analysis/edgar_data"
  "financial_analysis_system/Report本番用"
  "StockFlow/x_auto_poster"
  "PDF_Getter"
  ".claude"
  "logs"
  "_windows_archive"
)
FILES=(
  "backend/.env"
)
SLUG="$(echo "$PROJ" | sed 's/[^A-Za-z0-9]/-/g')"
MEM="$HOME/.claude/projects/$SLUG/memory"

START=$(date +%s)
FAILED=()
echo "復元: $SRC -> $PROJ ${DRY:+(dry-run)} ${UPDATE:+(手元の方が新しいファイルは残す)}"
for d in "${DIRS[@]}"; do
  if [ ! -d "$SRC/$d" ]; then
    echo "SKIP (バックアップに無い): $d"
    continue
  fi
  echo ">> $d"
  [ -z "$DRY" ] && mkdir -p "$PROJ/$d"
  rsync -a $UPDATE $DRY --exclude ".DS_Store" "$SRC/$d/" "$PROJ/$d/" || FAILED+=("$d")
done
for f in "${FILES[@]}"; do
  if [ -f "$SRC/$f" ]; then
    [ -z "$DRY" ] && mkdir -p "$PROJ/$(dirname "$f")"
    echo ">> $f"
    rsync -a $UPDATE $DRY "$SRC/$f" "$PROJ/$f" || FAILED+=("$f")
    [ -z "$DRY" ] && chmod 600 "$PROJ/$f"
  fi
done
# Claude メモリ: この Mac のプロジェクトパスから保存先を組み立てる (Mac ごとにパスが違ってよい)
if [ -d "$SRC/_claude_memory" ]; then
  echo ">> Claude メモリ -> $MEM"
  [ -z "$DRY" ] && mkdir -p "$MEM"
  rsync -a $UPDATE $DRY "$SRC/_claude_memory/" "$MEM/" || FAILED+=("_claude_memory")
fi
# Claude 会話ログ: 同じく、この Mac のプロジェクトパスの下へ (claude --resume で開ける)
if [ -d "$SRC/_claude_sessions" ]; then
  SESS="$HOME/.claude/projects/$SLUG"
  echo ">> Claude 会話ログ -> $SESS"
  [ -z "$DRY" ] && mkdir -p "$SESS"
  rsync -a $UPDATE $DRY "$SRC/_claude_sessions/" "$SESS/" || FAILED+=("_claude_sessions")
fi

MINS=$(( ($(date +%s) - START) / 60 ))
if [ ${#FAILED[@]} -gt 0 ]; then
  echo "*** 失敗あり (${MINS}分): ${FAILED[*]}"
  exit 1
fi
echo "OK (${MINS}分)。次: python3 -m venv .venv && .venv/bin/pip install -r requirements-daily.txt -r requirements-tools.txt / cd StockFlow/frontend && npm ci / python health_check.py --local"
exit 0

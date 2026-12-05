#!/bin/bash
# ============================================================
# 【役割】週次の監査 (健康診断 + 品質ゲート + ログ整理。--local で手元の store の全量監査も)
# 【呼び出し元】手動 / launchd (ops/launchd/com.kinmyaku.weekly-audit.plist を登録した場合。日曜 09:00)
# 【状態】稼働 (登録は任意)。旧 Windows 版は archive/windows/weekly_audit.bat。一覧: ops/README.md
#
# 使い方:
#   ops/weekly_audit.sh            # health_check (Actions・本番データ・git) + 品質ゲート + ログ整理
#   ops/weekly_audit.sh --local    # + 手元の store の監査 (yuho_audit 14日・有報の全量カバレッジ)
#
# --local は「手元で daily_update を回している時期」だけ意味がある。毎日の更新が Actions だけの時期は
# 手元の store が古いので、欠落・STALE が大量に出る (誤報)。
# 出力: logs/weekly_audit_YYYYMMDD.log  終了コード: 0=全OK / 1=WARN・一部失敗 / 2=CRIT
# ============================================================
set -u -o pipefail

PROJ="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJ" || exit 2
PY="$PROJ/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"
LOCAL=0
[ "${1:-}" = "--local" ] && LOCAL=1

mkdir -p logs
LOG="logs/weekly_audit_$(date +%Y%m%d).log"
WORST=0
note() { # 終了コードを 0/1/2 に丸めて最悪値を更新
  local rc=$1
  [ "$rc" -gt 2 ] && rc=1
  [ "$rc" -gt "$WORST" ] && WORST=$rc
  return 0
}

{
  echo "===== WEEKLY AUDIT $(date '+%Y-%m-%d %H:%M') (local=$LOCAL) ====="
  if [ $LOCAL -eq 1 ]; then
    "$PY" health_check.py --local --gates; note $?
    echo; echo "----- yuho_audit --days 14 (手元の store) -----"
    "$PY" yuho_audit.py --days 14; note $?
    Y=$(date +%Y)
    echo; echo "----- audit_yuho_coverage (全量 $((Y-1)),$Y) -----"
    "$PY" financial_analysis_system/audit_yuho_coverage.py --years "$((Y-1)),$Y"; note $?
  else
    "$PY" health_check.py --gates; note $?
  fi
  echo; echo "----- rotate_logs (古いログを logs/archive/ へ gzip) -----"
  "$PY" rotate_logs.py --apply; note $?
  echo "===== DONE $(date '+%H:%M') worst=$WORST ====="
} >>"$LOG" 2>&1

echo "weekly_audit: worst=$WORST — $PROJ/$LOG"
exit $WORST

#!/bin/bash
# ============================================================
# 【役割】異常があるときだけ Claude を起動する2段構えの自動診断
# 【呼び出し元】launchd (ops/launchd/com.kinmyaku.ops-diag.plist を登録した場合。毎日 07:30) / 手動
# 【状態】未登録 (登録は課金を伴うのでユーザー判断)。旧 Windows 版は archive/windows/ops_auto_diag.ps1。一覧: ops/README.md
#
# 動作:
#   1. health_check.py --json → logs/health_last.json
#   2. 全部 OK なら何もしないで終了 (Claude を起動しない = 費用ゼロ)
#   3. WARN/CRIT があるときだけ `claude -p` を読み取り専用ツール (Read・Glob・Grep) で起動し、
#      診断と対処案を logs/ops_advice.md に書く (Claude の出力をこのスクリプトが保存する)。
#      push・削除・再抽出などの状態を変える操作は Claude にさせない (提案だけ)。
#      (旧 Windows 版は Claude 自身に書かせようとしていたが、書込みツールを許可していないので
#       ops_advice.md は作られていなかった)
# 前提: claude CLI が PATH にあること (VS Code 拡張の内蔵版とは別。無ければ ops_advice.md にその旨を書く)
# 終了コード: health_check の終了コード (0/1/2)
# ============================================================
set -u -o pipefail

PROJ="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJ" || exit 2
PY="$PROJ/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"
mkdir -p logs

"$PY" health_check.py --json > logs/health_last.json 2>>logs/ops_auto_diag.log
CODE=$?
echo "health_check exit=$CODE at $(date '+%Y-%m-%d %H:%M')" >> logs/ops_auto_diag.log
[ $CODE -eq 0 ] && exit 0

CLAUDE="$(command -v claude || true)"
if [ -z "$CLAUDE" ]; then
  {
    echo "# ops_advice $(date '+%Y-%m-%d %H:%M')"
    echo
    echo "health_check が exit $CODE を返しましたが、claude CLI が見つからないため自動診断はしていません。"
    echo "logs/health_last.json を見るか、\`python health_check.py\` を実行してください。"
  } > logs/ops_advice.md
  exit $CODE
fi

PROMPT="health_check.py が exit $CODE を返した。logs/health_last.json を読み、OPS.md の §2 の対応表と
ARCHITECTURE.md・DAILY_UPDATE_CLOUD_SETUP.md を参照して、各 CRIT/WARN について
「何が起きているか・考えられる原因・確認コマンド・対処案」を日本語の Markdown で出力せよ。
出力はそのまま logs/ops_advice.md に保存される。git commit/push・ファイル削除・再抽出・
launchd 登録など状態を変える操作は実行しないこと (提案のみ)。秘密情報 (backend/.env の値) は読まない・書かない。"

{
  echo "# ops_advice $(date '+%Y-%m-%d %H:%M') (health_check exit=$CODE)"
  echo
  "$CLAUDE" -p "$PROMPT" --allowedTools "Read,Glob,Grep" 2>>logs/ops_auto_diag.log
} > logs/ops_advice.md
exit $CODE

#!/bin/bash
# 毎朝の更新 (daily-update.yml) を Mac から起動する。
#
# なぜ: GitHub の時刻指定 (schedule) は混雑時に後回しにされ、2026-12 は 5〜14 時間遅れた。
#       Mac の gh (ログイン済み) で「開始ボタン」を押せば時刻どおりに走る。新しい鍵は要らない。
# 安全: 今日 (日本時間) すでに成功・実行中・待機中の run があれば何もしない (二重実行しない)。
#       Mac が切れていた日は、GitHub 側の schedule (予備) が遅れて走る。
#       launchd から 06:05 / 09:30 / 13:00 に呼ぶ (ops/launchd/com.kinmyaku.trigger-daily.plist)。
#       スリープ中だった時刻の分は、起きたときに1回だけ実行される。
#
# 使い方: ops/trigger_daily_update.sh            # 必要なら起動
#         ops/trigger_daily_update.sh --dry-run  # 判定だけ
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

REPO="fGafarm/LLM-Project"
WF="daily-update.yml"
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

ts() { TZ=Asia/Tokyo date "+%Y-%m-%d %H:%M:%S JST"; }

# 今日 0:00 (日本時間) を UTC の ISO 形式に
TODAY_JST=$(TZ=Asia/Tokyo date +%Y-%m-%d)
EPOCH=$(TZ=Asia/Tokyo date -j -f "%Y-%m-%d %H:%M:%S" "$TODAY_JST 00:00:00" +%s)
SINCE=$(date -u -r "$EPOCH" +%Y-%m-%dT%H:%M:%SZ)

if ! RUNS=$(gh api "repos/$REPO/actions/workflows/$WF/runs?created=%3E%3D$SINCE&per_page=50" \
      --jq '[.workflow_runs[] | select(.conclusion == "success" or .status == "in_progress" or .status == "queued" or .status == "waiting" or .status == "pending")] | length' 2>&1); then
  echo "$(ts) ERROR: GitHub に問い合わせできない (ネット未接続 or gh 未ログイン): $RUNS"
  exit 1
fi

if [ "$RUNS" -gt 0 ]; then
  echo "$(ts) skip: 今日の run は成功済み or 実行中 ($RUNS 件)"
  exit 0
fi

if [ "$DRY" = 1 ]; then
  echo "$(ts) dry-run: 今日の成功 run なし → 起動が必要"
  exit 0
fi

gh workflow run "$WF" -R "$REPO"
echo "$(ts) started: $WF を起動した"

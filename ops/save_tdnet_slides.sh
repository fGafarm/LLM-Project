#!/bin/bash
# TDnet (適時開示) に出た決算説明資料の PDF を、消える前にこの Mac に保存する。
#
# なぜ: TDnet の閲覧サービスは約 1 か月で消える。過去分を後から取る無料の手段が無いので、毎日ためておく。
#       事業の説明 (biz_explainer) の材料にする。
# 動き: 前回たどれた日から今日までの一覧を見て、まだ持っていない PDF だけ取る (biz_explainer/tdnet_slides.py --since-last)。
#       Mac を切っていた日の分も、33 日前までなら次に動いたときにまとめて取る。
#       launchd から 08:10 / 20:10 に呼ぶ (ops/launchd/com.kinmyaku.tdnet-slides.plist)。スリープ中の分は起きたときに 1 回。
# 置き場: output/biz_explainer/tdnet_slides/{証券コード}/ と index.jsonl (git・R2 の対象外。この Mac にしか無い)。
# 費用: かからない (TDnet への読み取りだけ。PDF は 1 本ずつ 0.5 秒あける)。
#
# 使い方: ops/save_tdnet_slides.sh
set -uo pipefail
cd "$(dirname "$0")/.."
ts() { TZ=Asia/Tokyo date "+%Y-%m-%d %H:%M:%S JST"; }
echo "$(ts) start"
.venv/bin/python biz_explainer/tdnet_slides.py --since-last
rc=$?
echo "$(ts) end (exit $rc)"
exit $rc

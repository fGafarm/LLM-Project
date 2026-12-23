#!/usr/bin/env python3
"""
【役割】TDnet (適時開示) に出た「決算説明資料」「事業計画及び成長可能性に関する説明資料」の PDF を手元に残す。
        TDnet は約 1 か月で消えるので、消える前に取っておく。事業の説明 (biz_explainer) の材料にする
【呼び出し元】ops/save_tdnet_slides.sh (Mac の launchd から毎日。登録は ops/README.md)。手でも回せる
【状態】2026-12-23 新規・12-24 に毎日の保存用の --since-last を追加。置き場は output/biz_explainer/tdnet_slides/
        (git・R2 の対象外 = この Mac にしか無い)。一度取ったものは取り直さない
        サーバーへの負荷: 一覧は 1 日 1〜数ページ、PDF は 1 本ずつ 0.5 秒あける

使い方:
  .venv/bin/python biz_explainer/tdnet_slides.py --since-last  # 毎日回すならこれ (前回から今日まで。Mac を切っていた日の分も 33 日前まで戻って取る)
  .venv/bin/python biz_explainer/tdnet_slides.py --days 33     # 過去 33 日分
"""
import argparse
import datetime
import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack as P  # noqa: E402

BASE = "https://www.release.tdnet.info/inbs"
DEST = P.WORK / "tdnet_slides"
WANT = re.compile(r"決算説明|説明会資料|決算補足|補足説明資料|決算.*プレゼンテーション|事業計画及び成長可能性|決算概要|決算ハイライト")
SKIP = re.compile(r"動画|スクリプトのオンライン|開催|のご案内|質疑応答|書き起こし|の一部訂正|お知らせ$")
UA = {"User-Agent": "Mozilla/5.0 (compatible; slides-archiver)"}
STAMP = "last_run.txt"   # 最後に一覧を全部たどれた日 (--since-last が、そこから今日までを取り直す)


RESPONDED = False   # 相手のサーバーから 1 回でも返事があったか (開示の無い日は 404 が返る。それも「届いた」に数える)


def get(url: str, timeout=30) -> bytes | None:
    global RESPONDED
    try:
        raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()
        RESPONDED = True
        return raw
    except urllib.error.HTTPError:
        RESPONDED = True
        return None
    except Exception:  # noqa: BLE001
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--list-only", action="store_true")
    ap.add_argument("--since-last", action="store_true", help="前回たどれた日から今日まで (最大 33 日)")
    args = ap.parse_args()
    DEST.mkdir(parents=True, exist_ok=True)
    if args.since_last:
        try:
            last = datetime.date.fromisoformat((DEST / STAMP).read_text().strip())
            args.days = max(2, min(33, (datetime.date.today() - last).days + 2))
        except (OSError, ValueError):
            args.days = 33
    idx_p = DEST / "index.jsonl"
    have = {json.loads(l)["file"] for l in idx_p.read_text(encoding="utf-8").splitlines()} if idx_p.exists() else set()
    today = datetime.date.today()
    n_new = n_seen = n_fail = 0
    reached = False   # 今日の一覧に 1 回でも届いたか (ネットが切れている日に「取れた」と記録しないため)
    for back in range(args.days):
        d = (today - datetime.timedelta(days=back)).strftime("%Y%m%d")
        page = 1
        while page <= 40:
            raw = get(f"{BASE}/I_list_{page:03d}_{d}.html", 15)
            reached = reached or RESPONDED
            if not raw or len(raw) < 2000:
                break
            h = raw.decode("utf-8", errors="replace")
            for row in re.findall(r"<tr>(.*?)</tr>", h, re.S):
                tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
                if len(tds) < 4:
                    continue
                cell = [unicodedata.normalize("NFKC", html.unescape(re.sub(r"<[^>]+>", "", x))).strip() for x in tds]
                title = re.sub(r"\s+", " ", cell[3])
                m = re.search(r'href="([^"]+\.pdf)"', tds[3])
                if not m or not WANT.search(title) or SKIP.search(title):
                    continue
                code = cell[1][:4]
                fname = m.group(1)
                n_seen += 1
                if fname in have:
                    continue
                rec = {"date": d, "time": cell[0], "code": code, "name": cell[2], "title": title, "file": fname}
                if not args.list_only:
                    pdf = get(f"{BASE}/{fname}", 60)
                    time.sleep(0.5)
                    if not pdf or pdf[:5] != b"%PDF-":
                        n_fail += 1
                        continue
                    (DEST / code).mkdir(exist_ok=True)
                    (DEST / code / f"{d}_{fname}").write_bytes(pdf)
                    rec["bytes"] = len(pdf)
                    with idx_p.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    have.add(fname)
                n_new += 1
            page += 1
            time.sleep(0.3)
    print(f"{today} 過去 {args.days} 日: 一覧にあった説明資料 {n_seen} 件・新しく取った {n_new} 件・取れなかった {n_fail} 件 → {DEST}")
    if not reached:
        print("TDnet の一覧に届かなかった (ネット未接続か、相手が止まっている)。次回、同じ日から取り直す")
        return 1
    if not args.list_only and not n_fail:
        (DEST / STAMP).write_text(today.isoformat())
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
【役割】tdnet_slides.py が保存した説明資料の PDF を文字にして、会社ごとに slides/{code}.txt にまとめる (pack.py が束に足す)。
        1 社につき、いちばん新しい「事業計画及び成長可能性に関する説明資料」と、いちばん新しい決算説明資料の 2 本まで
【呼び出し元】手動 (tdnet_slides.py の後)
【状態】2026-12-23 新規。IR サイトから取った分 (fetch_slides.py) が既にある会社は上書きしない
"""
import collections
import json
import re
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pdfplumber

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack as P  # noqa: E402

SRC = P.WORK / "tdnet_slides"
DEST = P.WORK / "slides"
CAP = 14000   # 1 本あたりの字数の上限


def read(path: str) -> tuple[str, int]:
    out = []
    try:
        with pdfplumber.open(path) as doc:
            n = len(doc.pages)
            for i, pg in enumerate(doc.pages[:70]):
                try:
                    t = unicodedata.normalize("NFKC", pg.extract_text() or "").strip()
                except Exception:  # noqa: BLE001
                    t = ""
                if t:
                    out.append(f"--- p.{i + 1} ---\n{t}")
    except Exception:  # noqa: BLE001
        return "", 0
    return "\n".join(out), n


def job(args):
    code, docs = args
    parts, meta = [], []
    for d in docs:
        text, n = read(str(SRC / code / f"{d['date']}_{d['file']}"))
        if len(re.sub(r"\s", "", text)) < 1500:    # 画像だけのスライド
            continue
        cut = len(text) > CAP
        parts.append(f"=== 「{d['title']}」 ({d['date'][:4]}-{d['date'][4:6]}-{d['date'][6:]} に TDnet で公表・全 {n} ページ"
                     + ("・長いので先頭だけ" if cut else "") + ") ===\n" + text[:CAP])
        meta.append({"title": d["title"], "date": d["date"], "file": d["file"], "pages": n, "chars": len(text)})
    if not parts:
        return code, 0
    (DEST / f"{code}.txt").write_text("\n\n".join(parts), encoding="utf-8")
    (DEST / f"{code}.json").write_text(json.dumps({"code": code, "source": "tdnet", "docs": meta}, ensure_ascii=False, indent=1), encoding="utf-8")
    return code, len(parts)


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    by = collections.defaultdict(list)
    for line in (SRC / "index.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        by[r["code"]].append(r)
    todo = []
    for code, rows in by.items():
        if (DEST / f"{code}.json").exists() and json.loads((DEST / f"{code}.json").read_text(encoding="utf-8")).get("source") != "tdnet":
            continue   # IR サイトから取った分がある
        rows.sort(key=lambda r: (r["date"], r["time"]), reverse=True)
        growth = next((r for r in rows if "成長可能性" in r["title"]), None)
        results = next((r for r in rows if "成長可能性" not in r["title"] and not re.search(r"補足|データ", r["title"])), None) \
            or next((r for r in rows if "成長可能性" not in r["title"]), None)
        docs = [d for d in (growth, results) if d]
        if docs:
            todo.append((code, docs))
    n = 0
    with ProcessPoolExecutor(6) as ex:
        for code, k in ex.map(job, todo, chunksize=4):
            n += bool(k)
    print(f"{len(todo)} 社のうち {n} 社を文字にした → {DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

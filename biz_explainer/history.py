#!/usr/bin/env python3
"""
【役割】過去の有報 (手元にある全年度) から、事業セグメントごとの売上・利益の推移を作る。
        output/biz_explainer/history/{code}.json = [{fy, periodEnd, docId, revenueMatch, profitMatch, profitBasis, items: [{name, revenue, profit}]}]
        合計が連結の売上と合わなかった年度は入れない (事業名は年度でそろえない。会社が変えた名前のまま)
【呼び出し元】手動。企業ページのセグメントの推移グラフの元 (表示側の segmentHistory)
【状態】2026-12-23 新規。読むだけ (pdf_xbrl/{年}/有報/*.zip)。同じ決算期の有報が複数ある時は新しい提出を使う (訂正は使わない)
"""
import collections
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack as P  # noqa: E402

DEST = P.WORK / "history"


def all_zips() -> dict[str, list[str]]:
    out = collections.defaultdict(dict)
    for y in sorted(os.listdir(P.PDF)):
        d = P.PDF / y / "有報"
        if not re.fullmatch(r"20\d\d", y) or not d.is_dir():
            continue
        for f in os.listdir(d):
            m = re.match(r"([0-9A-Z]{4})_.*_(\d{8})_有報_(\w+)\.zip$", f)
            if not m or "訂正" in f:
                continue
            code, period, doc = m.groups()
            prev = out[code].get(period)
            if not prev or doc > prev[0]:
                out[code][period] = (doc, str(d / f))
    return {c: [v[1] for _, v in sorted(ps.items())] for c, ps in out.items()}


def one(args):
    code, zips = args
    rows = []
    for z in zips:
        try:
            p = P.parse(z)
        except Exception:  # noqa: BLE001
            continue
        base = p["cons"] if any(t in p["cons"] for t in ("NetSales", "RevenueIFRS", "OperatingIncome", "OrdinaryIncome", "Assets", "AssetsIFRS")) \
            else {**p["cons"], **p["solo"]}
        cons = {}
        for key, tags in P.CONS_TAGS.items():
            t, v = P.pick(base, tags)
            if t:
                cons[key] = {"tag": t, **v}
        s = P.build_segments(p, cons)
        if s.get("nSeg", 0) < 2 or not s.get("revenueMatch") or not p.get("periodEnd"):
            continue
        rk = s["revKey"]
        items = []
        for r in s["rows"]:
            if r["role"] not in ("seg", "other") or rk not in r:
                continue
            e = {"name": r["name"], "revenue": r[rk]["cur"]}
            if s.get("profitMatch") and "profit" in r:
                e["profit"] = r["profit"]["cur"]
            items.append(e)
        rows.append({"fy": int(p["periodEnd"][:4]), "periodEnd": p["periodEnd"], "docId": Path(z).stem.rsplit("_", 1)[-1],
                     "sizeName": s.get("labels", {}).get(rk) or P.SEG_LABEL[rk], "profitBasis": s.get("profitBasis") if s.get("profitMatch") else None,
                     "items": items})
    if rows or (DEST / f"{code}.json").exists():   # 作り直して 0 年度になった会社は、前の版を残さず空にする
        (DEST / f"{code}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return code, len(zips), len(rows)


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    zips = all_zips()
    todo = sorted((c, z) for c, z in zips.items() if not sys.argv[1:] or c in sys.argv[1:])
    n_zip = n_year = n_co = 0
    hist = collections.Counter()
    with ProcessPoolExecutor(8) as ex:
        for code, nz, ny in ex.map(one, todo, chunksize=8):
            n_zip += nz
            n_year += ny
            n_co += bool(ny)
            hist[min(ny, 12)] += 1
    print(f"{len(todo)} 社・有報 {n_zip} 本 → 推移が作れた {n_co} 社・{n_year} 年度分")
    print("年度の数ごとの社数:", sorted(hist.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

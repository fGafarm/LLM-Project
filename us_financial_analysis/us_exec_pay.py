"""
【役割】委任状 (DEF 14A) の「報酬と業績の比較表」の数値を companyfacts から拾う → edgar_data/us_exec_pay.json
【呼び出し元】手動 (fetch_companyfacts.py の後)。サイトの生成 (StockFlow/scripts/generate_us_tw_companies.py) がこの出力を読む
【状態】2026-12-19 新規。一覧: us_financial_analysis/README.md

2022年12月以降の委任状は Pay versus Performance の表を XBRL (名前空間 ecd) で付ける。companyfacts にそのまま入っている。
- CEO (PEO) の報酬総額 PeoTotalCompAmt・実際に支払われた報酬 PeoActuallyPaidCompAmt
- CEO 以外の主要役員 (NEO) の平均 NonPeoNeoAvgTotalCompAmt・NonPeoNeoAvgCompActuallyPaidAmt
- 株主総利回り TotalShareholderRtnAmt (表の最初の年度の前日に 100ドルを投資した時の、各年度末の価値)
**いちばん新しい委任状 1 通の表だけを使う** (株主総利回りは委任状ごとに起点が違うので、別の委任状の年と混ぜない)。
年度の途中で CEO が交代した会社は CEO ごとに分けて書くので companyfacts (軸なしの数値だけ) に入らない → その会社の CEO の欄は出ない。

Usage:
    python us_exec_pay.py
"""
import json
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402

UNIVERSE = config.EDGAR_DATA_DIR / "us_universe.json"
OUT = config.EDGAR_DATA_DIR / "us_exec_pay.json"
FIELDS = {"PeoTotalCompAmt": "peoTotal", "PeoActuallyPaidCompAmt": "peoPaid", "NonPeoNeoAvgTotalCompAmt": "neoAvgTotal",
          "NonPeoNeoAvgCompActuallyPaidAmt": "neoAvgPaid", "TotalShareholderRtnAmt": "tsr",
          "PeerGroupTotalShareholderRtnAmt": "peerTsr"}


def one(rec: dict) -> tuple[str, dict | None]:
    p = config.EDGAR_DATA_DIR / "companyfacts" / f"CIK{int(rec['cik']):010d}.json"
    if not p.exists():
        return rec["ticker"], None
    try:
        ecd = json.loads(p.read_text(encoding="utf-8")).get("facts", {}).get("ecd") or {}
    except Exception:  # noqa: BLE001
        return rec["ticker"], None
    rows = []
    for tag, key in FIELDS.items():
        for x in (ecd.get(tag) or {}).get("units", {}).get("USD", []):
            if x.get("val") is not None and x.get("end") and x.get("start") and (x.get("form") or "").startswith(("DEF 14A", "DEFA14A", "PRE 14A", "DEFM14A", "DEFR14A")):
                rows.append((x.get("filed") or "", x.get("accn") or "", x["end"], key, x["val"]))
    if not rows:
        return rec["ticker"], None
    filed, accn = max((r[0], r[1]) for r in rows)
    years: dict[str, dict] = {}
    for f, a, end, key, val in rows:
        if a == accn:
            years.setdefault(end, {})[key] = val
    # 報酬の欄が 1 つも無い年 (株主総利回りだけ) は落とす
    years = {e: y for e, y in years.items() if any(k in y for k in ("peoTotal", "neoAvgTotal"))}
    if not years:
        return rec["ticker"], None
    return rec["ticker"], {"filed": filed, "accession": accn, "years": dict(sorted(years.items()))}


def main() -> int:
    recs = json.loads(UNIVERSE.read_text(encoding="utf-8"))["included"]
    with Pool(8) as pool:
        res = dict(r for r in pool.imap_unordered(one, recs, chunksize=16) if r[1])
    OUT.write_text(json.dumps(dict(sorted(res.items())), ensure_ascii=False, indent=1), encoding="utf-8")
    n_peo = sum(1 for v in res.values() if any("peoTotal" in y for y in v["years"].values()))
    print(f"{len(res)} 社 (CEO の報酬あり {n_peo}) / 対象 {len(recs)} 社 → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

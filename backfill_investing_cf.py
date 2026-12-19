#!/usr/bin/env python3
"""日本基準の投資CF (investing_cf) を、store の生タグから書き足す。

経緯 (2026-12-19): xbrl_batch_extractor の対応表が jppfs_cor:NetCashProvidedByUsedInInvestingActivities を
探していたが、日本基準のタグ名は ...InvestmentActivities。日本基準の会社は全年度で投資CF が取れていなかった。
抽出側は直したので、これは過去分の穴埋め。値は同じ書類から取った {period}_raw_tags.json にある。

書き足す条件 (全部満たすものだけ):
  - {period}.json の data に investing_cf が無い
  - 生タグに NetCashProvidedByUsedInInvestmentActivities がある
  - 生タグの営業CF が同じ文脈 (context) で、その値が store の operating_cf と一致する
    (= 抽出側が採った文脈と同じ文脈の投資CF であることの確認。前期・単体の取り違えを防ぐ)
  - 文脈が Prior で始まらない

使い方:
  python backfill_investing_cf.py            # 数えるだけ
  python backfill_investing_cf.py --apply    # 書き込む (変更は logs に全件残す)
"""
import argparse, csv, glob, json, os, sys, collections

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "financial_analysis_system", "xbrl_store")
INV = "NetCashProvidedByUsedInInvestmentActivities"
OPE = "NetCashProvidedByUsedInOperatingActivities"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--log", default="logs/statement_links_20261219/backfill_investing_cf.csv")
    args = ap.parse_args()
    c = collections.Counter()
    rows = []
    for raw_path in sorted(glob.glob(os.path.join(STORE, "*", "20*_raw_tags.json"))):
        main_path = raw_path.replace("_raw_tags.json", ".json")
        c["raw_tags files"] += 1
        try:
            with open(main_path, encoding="utf-8") as f:
                doc = json.load(f)
            data = doc.get("data")
            if not isinstance(data, dict):
                c["skip: no data"] += 1
                continue
            if data.get("investing_cf") is not None:
                c["skip: already has investing_cf"] += 1
                continue
            with open(raw_path, encoding="utf-8") as f:
                raw = json.load(f)
            tags = raw.get("tags") or {}
            # 生タグは R2 の snapshot に入らないので、CI が抽出し直した期は手元の生タグの方が古い書類のことがある
            if doc.get("source_file") != raw.get("source_file"):
                c["skip: raw tags from another document"] += 1
                continue
        except (OSError, json.JSONDecodeError):
            c["skip: unreadable"] += 1
            continue
        inv, ope = tags.get(INV), tags.get(OPE)
        if not isinstance(inv, dict) or not isinstance(inv.get("value"), (int, float)):
            c["skip: no raw investing tag"] += 1
            continue
        ctx = str(inv.get("context") or "")
        if ctx.startswith("Prior"):
            c["skip: prior context"] += 1
            continue
        if not isinstance(ope, dict) or ope.get("context") != ctx:
            c["skip: operating context differs"] += 1
            continue
        if data.get("operating_cf") is None or data["operating_cf"] != ope.get("value"):
            c["skip: operating value differs from store"] += 1
            continue
        c["fill"] += 1
        add_fcf = data.get("fcf_calc") is None
        rows.append([os.path.relpath(main_path, STORE), ctx, inv["value"], data["operating_cf"], int(add_fcf)])
        if args.apply:
            data["investing_cf"] = float(inv["value"])
            if add_fcf:
                data["fcf_calc"] = data["operating_cf"] + data["investing_cf"]
            tmp = main_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False, indent=2)
            os.replace(tmp, main_path)
    for k, v in sorted(c.items()):
        print(f"{k}: {v}")
    os.makedirs(os.path.dirname(args.log), exist_ok=True)
    log = args.log if args.apply else args.log.replace(".csv", "_dryrun.csv")
    with open(log, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["file", "context", "investing_cf", "operating_cf", "fcf_calc_added"])
        w.writerows(rows)
    print(("書き込み済み" if args.apply else "数えただけ (書き込みなし)"), "→", log)


if __name__ == "__main__":
    sys.exit(main())

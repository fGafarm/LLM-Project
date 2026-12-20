#!/usr/bin/env python3
"""
【役割】有報の原本 ZIP (XBRL) から「従業員の状況」(提出会社の従業員数・平均年齢・平均勤続年数・平均年間給与) を取る
【呼び出し元】手動 (2026-12-20 作成。毎朝の更新には未組込)
【状態】手動ツール。出力は employee_xbrl/{期末の年}.json (git 管理外)。企業 JSON への反映は
        StockFlow/scripts/apply_employee_xbrl.py。一覧: financial_analysis_system/README.md

なぜ別の道具か:
  サイトの年収・従業員数は company_data/ (分割 PDF を正規表現で読んだもの・2026-01 で停止) が元で、
  約 860社が欠け、残りも 1年古かった。有報の XBRL には同じ数字が項目として入っている
  (jpcrp_cor の …InformationAboutReportingCompanyInformationAboutEmployees)。PDF を読むより正確で、単位の取り違えが無い。
  xbrl_store の生タグは 1 項目 1 値 (連結) なので、提出会社 (NonConsolidatedMember) の値は入っていない。

決まり:
  - 期末は XBRL の CurrentYearInstant の日付から取る (フォルダ名・ファイル名は使わない。別の年度の訂正有報が混ざるため)
  - 提出会社の値は contextRef が CurrentYearInstant_NonConsolidatedMember ちょうどのものだけ
    (セグメント別などの追加メンバーが付いた文脈は使わない)
  - 同じ会社・同じ期末に複数の書類があれば、項目ごとに提出日の新しい書類の値を使う (訂正有報が一部だけ直す場合に備える)
  - 平均年間給与が 100万円未満・5,000万円超は「桁の誤りの疑い」として出さない (suspect に残す)

使い方:
  .venv/bin/python financial_analysis_system/extract_employee_xbrl.py --years 2024 2025 2026
  .venv/bin/python financial_analysis_system/extract_employee_xbrl.py --zips path/to/a.zip path/to/b.zip --out-dir /tmp/x
"""
import argparse
import json
import os
import re
import sys
import unicodedata
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(os.environ.get("PROJECT_ROOT") or Path(__file__).resolve().parent.parent)
ZIP_BASE = Path(os.environ.get("PDF_XBRL_ROOT") or (ROOT / "pdf_xbrl"))
OUT_DIR = Path(os.environ.get("EMPLOYEE_XBRL_DIR") or (Path(__file__).resolve().parent / "employee_xbrl"))

SUFFIX = "InformationAboutReportingCompanyInformationAboutEmployees"
TAGS = {
    "NumberOfEmployees": "employees",
    "AverageNumberOfTemporaryWorkers": "temp",
    f"AverageAgeYears{SUFFIX}": "age_y",
    f"AverageAgeMonths{SUFFIX}": "age_m",
    f"AverageLengthOfServiceYears{SUFFIX}": "tenure_y",
    f"AverageLengthOfServiceMonths{SUFFIX}": "tenure_m",
    f"AverageAnnualSalary{SUFFIX}": "salary",
}
RE_FACT = re.compile(
    rb"<jpcrp_cor:(" + "|".join(TAGS).encode() + rb")\s([^>]*?)(/>|>([^<]*)</jpcrp_cor:)", re.S)
RE_CTXREF = re.compile(rb'contextRef="([^"]+)"')
RE_CONTEXT = re.compile(rb'<xbrli:context id="(CurrentYearInstant|CurrentYearDuration)">(.*?)</xbrli:context>', re.S)
RE_DATE = re.compile(rb"<xbrli:(?:instant|endDate)>(\d{4}-\d{2}-\d{2})<")
RE_DEI = re.compile(rb"<jpdei_cor:(SecurityCodeDEI|FilerNameInJapaneseDEI|TypeOfCurrentPeriodDEI|AmendmentFlagDEI|"
                    rb"CurrentPeriodEndDateDEI)\s[^>]*?>([^<]*)</")
RE_MEMBER = re.compile(r"_(\d{4}-\d{2}-\d{2})_(\d{2})_(\d{4}-\d{2}-\d{2})\.xbrl$")
RE_ZIPNAME = re.compile(r"^([0-9][0-9A-Z]{3})_(.*)_([0-9]{8}|unknown)_(有報|訂正有報)_(S[0-9A-Z]{7})\.zip$")

PARENT = "CurrentYearInstant_NonConsolidatedMember"
PARENT_DUR = "CurrentYearDuration_NonConsolidatedMember"
SALARY_MIN, SALARY_MAX = 1_000_000, 50_000_000


def _num(raw: bytes):
    try:
        return float(raw.decode().strip().replace(",", ""))
    except Exception:
        return None


def parse_zip(path: str) -> dict | None:
    """ZIP 1 本 → 1 行。有報でない・XBRL が無い・従業員の項目が 1 つも無いときは理由つきの行を返す"""
    name = unicodedata.normalize("NFC", os.path.basename(path))
    m = RE_ZIPNAME.match(name)
    row = {"source_file": name, "code": m.group(1) if m else None, "doc_kind": m.group(4) if m else None,
           "doc_id": m.group(5) if m else None}
    try:
        with zipfile.ZipFile(path) as z:
            members = [n for n in z.namelist() if n.startswith("XBRL/PublicDoc/") and n.endswith(".xbrl")]
            if not members:
                return {**row, "skip": "XBRL なし"}
            member = members[0]
            body = z.read(member)
    except Exception as e:  # 壊れた ZIP
        return {**row, "skip": f"読めない: {type(e).__name__}"}

    mm = RE_MEMBER.search(member)
    row["submitted"] = mm.group(3) if mm else None
    row["seq"] = mm.group(2) if mm else None
    dei = {k.decode(): v.decode().strip() for k, v in RE_DEI.findall(body)}
    row["name"] = dei.get("FilerNameInJapaneseDEI")
    sec = dei.get("SecurityCodeDEI") or ""
    row["dei_code"] = sec[:4] if sec else None
    row["period_type"] = dei.get("TypeOfCurrentPeriodDEI")
    for cid, inner in RE_CONTEXT.findall(body):
        d = RE_DATE.search(inner)
        if d and cid == b"CurrentYearInstant":
            row["period_end"] = d.group(1).decode()
    if not row.get("period_end"):
        row["period_end"] = dei.get("CurrentPeriodEndDateDEI") or None
    if not row.get("period_end"):
        return {**row, "skip": "期末が取れない"}

    vals, others = {}, Counter()
    for tag, attrs, _close, text in RE_FACT.findall(body):
        c = RE_CTXREF.search(attrs)
        if not c or b'xsi:nil="true"' in attrs or text is None:
            continue
        ctx, key, v = c.group(1).decode(), TAGS[tag.decode()], _num(text)
        if v is None:
            continue
        if ctx in (PARENT, PARENT_DUR):
            vals.setdefault(key, v)
        elif ctx in ("CurrentYearInstant", "CurrentYearDuration") and key in ("employees", "temp"):
            vals.setdefault("cons_" + key, v)
        elif ctx.startswith("CurrentYear"):
            others[f"{key}@{ctx}"] += 1
    if not vals:
        return {**row, "skip": "従業員の項目なし"}

    def ym(y, mo):
        if y is None:
            return None
        return round(y + (mo or 0) / 12, 1)

    out = {
        "employee_count": int(vals["employees"]) if vals.get("employees") is not None else None,
        "temp_employee_count": int(vals["temp"]) if vals.get("temp") is not None else None,
        "consolidated_employee_count": int(vals["cons_employees"]) if vals.get("cons_employees") is not None else None,
        "avg_age": ym(vals.get("age_y"), vals.get("age_m")),
        "avg_tenure_years": ym(vals.get("tenure_y"), vals.get("tenure_m")),
        "avg_annual_salary": int(vals["salary"]) if vals.get("salary") is not None else None,
    }
    if others:
        row["other_contexts"] = dict(others.most_common(4))
    return {**row, **out}


FIELDS = ("employee_count", "temp_employee_count", "consolidated_employee_count",
          "avg_age", "avg_tenure_years", "avg_annual_salary")


def merge_rows(rows: list[dict]) -> tuple[dict, list[dict]]:
    """同じ会社・同じ期末の書類をまとめる。項目ごとに提出日の新しい書類の値を採る。
    戻り値: ({期末の年: {コード: 行}}, 出さなかった年収の一覧)"""
    groups = defaultdict(list)
    for r in rows:
        if r.get("skip") or not r.get("code"):
            continue
        groups[(r["code"], r["period_end"])].append(r)
    by_year, suspect = defaultdict(dict), []
    for (code, period_end), docs in groups.items():
        docs.sort(key=lambda r: (r.get("submitted") or "", r.get("seq") or "", r.get("doc_id") or ""), reverse=True)
        rec = {"code": code, "name": docs[0].get("name"), "period_end": period_end, "sources": {}}
        for f in FIELDS:
            for d in docs:
                if d.get(f) is not None:
                    rec[f] = d[f]
                    rec["sources"][f] = d["doc_id"]
                    break
            else:
                rec[f] = None
        # 項目ごとの出どころが全部同じなら 1 つにたたむ
        srcs = set(rec["sources"].values())
        rec["doc_id"] = docs[0]["doc_id"] if len(srcs) != 1 else srcs.pop()
        rec["submitted"] = docs[0].get("submitted")
        if len(set(rec["sources"].values())) <= 1:
            rec.pop("sources")
        sal = rec.get("avg_annual_salary")
        if sal is not None and not (SALARY_MIN <= sal <= SALARY_MAX):
            suspect.append({"code": code, "name": rec["name"], "period_end": period_end,
                            "avg_annual_salary": sal, "doc_id": rec["doc_id"]})
            rec["avg_annual_salary"] = None
            rec["avg_annual_salary_suspect"] = sal  # 反映側が前後の年と突き合わせて、桁だけの誤りなら直して使う
        year = int(period_end[:4])
        # 同じ年に期末が 2 つ (決算期変更): 遅い期末を採る
        prev = by_year[year].get(code)
        if prev is None or prev["period_end"] < period_end:
            by_year[year][code] = rec
    return by_year, suspect


def collect_zips(years: list[int]) -> list[str]:
    out = []
    for y in years:
        d = ZIP_BASE / str(y) / "有報"
        if d.is_dir():
            out += [str(p) for p in sorted(d.iterdir()) if p.name.endswith(".zip")]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*", type=int, default=[], help="pdf_xbrl/{年}/有報 を読む")
    ap.add_argument("--zips", nargs="*", default=[], help="ZIP を直接指定")
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    zips = collect_zips(a.years) + list(a.zips)
    if not zips:
        sys.exit("ZIP が 1 本も無い (--years か --zips を指定)")
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        rows = list(ex.map(parse_zip, zips, chunksize=32))
    skips = Counter(r["skip"] for r in rows if r.get("skip"))
    by_year, suspect = merge_rows(rows)
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for year, recs in sorted(by_year.items()):
        p = out_dir / f"{year}.json"
        merged = {}
        if p.exists():  # 追加分だけ取ったときに、前に取った会社を消さない
            merged = json.loads(p.read_text(encoding="utf-8")).get("companies", {})
        for code, rec in recs.items():
            old = merged.get(code)
            if old is None or (old.get("period_end"), old.get("submitted") or "") <= (rec["period_end"], rec.get("submitted") or ""):
                merged[code] = rec
        p.write_text(json.dumps({"fiscal_year": year, "count": len(merged), "companies": dict(sorted(merged.items()))},
                                ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "_suspect.json").write_text(json.dumps(suspect, ensure_ascii=False, indent=1), encoding="utf-8")
    mismatch = [r for r in rows if not r.get("skip") and r.get("dei_code") and r.get("code") and r["dei_code"] != r["code"]]
    print(f"ZIP {len(zips)} 本 / 取れた書類 {sum(1 for r in rows if not r.get('skip'))} / 取れなかった {dict(skips)}")
    for year, recs in sorted(by_year.items()):
        n = len(recs)
        c = {f: sum(1 for r in recs.values() if r.get(f) is not None) for f in FIELDS}
        print(f"  {year}: {n}社 / 従業員数 {c['employee_count']} / 年齢 {c['avg_age']} / 勤続 {c['avg_tenure_years']} / 年収 {c['avg_annual_salary']}")
    print(f"桁の誤りの疑いで出さない年収 {len(suspect)} 件 / ファイル名と書類の証券コードが違う {len(mismatch)} 件")
    for r in mismatch[:10]:
        print("   コード違い:", r["source_file"], "→ 書類は", r["dei_code"])
    oc = Counter()
    for r in rows:
        for k, v in (r.get("other_contexts") or {}).items():
            oc[k.split("@")[0] + "@" + re.sub(r"[A-Z][A-Za-z0-9]*Member", "…Member", k.split("@")[1])] += 1
    if oc:
        print("使わなかった文脈 (上位):", oc.most_common(6))


if __name__ == "__main__":
    main()

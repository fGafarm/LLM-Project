"""
【役割】サイトに載せる米国企業の一覧を決める → us_universe.txt (1行1銘柄) と edgar_data/us_universe.json (会社ごとの基本情報)
【呼び出し元】手動 (fetch_submissions.py の後、fetch_companyfacts.py の前)
【状態】2026-12-17 新規 (それまでは S&P 500 + BDC 等の 513社だけ)。一覧: us_financial_analysis/README.md

載せる会社 = 次を全部満たす会社 (1 CIK = 1社):
  1. NYSE・Nasdaq・Cboe・テキサス証券取引所に上場 (company_tickers_exchange.json。店頭 OTC は除く)
  2. 米国の決算書 (10-K・10-KT・10-Q) を最近出している (--since 以降)。最新の年次書類が 20-F・40-F の会社は外国企業として除く
  3. SPAC (SIC 6770 = 買収目的会社・事業なし) と、商品・暗号資産を持つだけの信託 (ETF 型。SIC 6221 等) は除く

銘柄コード: サイトに既に載っている会社はその銘柄コードのまま (URL を変えない)。新しい会社は SEC の一覧で
その会社の最初の銘柄 (普通株)。除いた会社は理由つきで us_universe.json の excluded に残す。

Usage:
    python us_universe.py                       # us_universe.txt と edgar_data/us_universe.json を書く
    python us_universe.py --since 2025-01-01 --dry-run
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402

HERE = Path(__file__).resolve().parent
EXCHANGE_FILE = config.EDGAR_DATA_DIR / "company_tickers_exchange.json"
SUBMISSIONS_DIR = config.EDGAR_DATA_DIR / "submissions"
SITE_INDEX = HERE.parent / "StockFlow" / "frontend" / "public" / "data" / "index.json"
OUT_TXT = HERE / "us_universe.txt"
OUT_JSON = config.EDGAR_DATA_DIR / "us_universe.json"
# StockFlow の業種表 (generate_us_sector_medians.py) が読む SIC の控え。ここで埋めておくと SEC へ連絡先を送らずに済む
SIC_CACHE = HERE.parent / "StockFlow" / "scripts" / "cache" / "us_sic_cache.json"

LISTED = ("NYSE", "Nasdaq", "CBOE", "TXSE")
US_FORMS = ("10-K", "10-KT", "10-Q", "10-K/A", "10-Q/A")
ANNUAL_FORMS = ("10-K", "10-KT", "20-F", "40-F")
SPAC_SIC = {"6770"}
# SPAC は買収したい業種の SIC で登録していることがある (2026-12-19: 6770 以外の 17 社がすり抜けていた)。社名でも見る
SPAC_NAME = re.compile(r"\bAcquisition\s+(Corp|Co\b|Company|Inc|Holdings|Limited|Ltd)|\bSPAC\b|Blank Check", re.I)
# 商品・暗号資産を持つだけの信託 (金・銀・ビットコイン等の ETF 型)。事業会社の決算書ではない
TRUST_SIC = {"6221"}


_SUFFIX = {"corp", "corporation", "inc", "incorporated", "holdings", "holding", "co", "company", "ltd", "limited",
           "plc", "group", "nv", "lp", "llc", "sa", "ag", "the", "trust", "partners"}


def _compact(name: str) -> str:
    name = re.sub(r"/[A-Za-z]{2,3}/?", " ", name or "").lower()
    words = [w for w in re.findall(r"[a-z0-9]+", name) if w not in _SUFFIX]
    return "".join(words)


def same_company(a: str, b: str) -> bool:
    """社名が同じ会社か (持株会社化で CIK が変わった時の判定)。
    ExxonMobil: EXXON MOBIL CORP ↔ ExxonMobil Holdings Corp は同じ。EchoStar ↔ Strive、Gold Resource ↔ Goldgroup Mining は別"""
    x, y = _compact(a), _compact(b)
    if len(x) < 4 or len(y) < 4:
        return False
    return x == y or x.startswith(y) or y.startswith(x)


def predecessor_map() -> dict[int, list[int]]:
    """前に取った銘柄一覧 (edgar_data/_lists_*/company_tickers.json) と今の一覧で、同じ銘柄の CIK が変わり、
    社名が同じ会社 → {新しい CIK: [前の CIK, ...]}"""
    cur = json.loads(config.COMPANY_TICKERS_FILE.read_text(encoding="utf-8"))
    now = {str(v["ticker"]).upper(): (int(v["cik_str"]), v.get("title", "")) for v in cur.values()}
    out: dict[int, list[int]] = defaultdict(list)
    for old_file in sorted(config.EDGAR_DATA_DIR.glob("_lists_*/company_tickers.json")):
        old = json.loads(old_file.read_text(encoding="utf-8"))
        for v in old.values():
            t = str(v["ticker"]).upper()
            if t in now and now[t][0] != int(v["cik_str"]) and same_company(now[t][1], v.get("title", "")):
                if int(v["cik_str"]) not in out[now[t][0]]:
                    out[now[t][0]].append(int(v["cik_str"]))
    return out


def site_us_tickers() -> set[str]:
    if not SITE_INDEX.exists():
        return set()
    idx = json.loads(SITE_INDEX.read_text(encoding="utf-8"))
    return {c["ticker"] for c in idx["companies"]
            if c["ticker"][:1].isalpha() and not c["ticker"].startswith("TW-")}


def norm(t: str) -> str:
    return t.upper().replace(".", "-")


def profile(sub: dict) -> dict:
    """submissions から、サイトの会社情報に使える項目だけを残す"""
    addr = (sub.get("addresses") or {}).get("business") or {}
    r = sub["filings"]["recent"]
    latest = {}
    for i, form in enumerate(r["form"]):
        base = form.replace("/A", "")
        if base in ANNUAL_FORMS + ("10-Q",) and form == base and base not in latest:
            latest[base] = {"filed": r["filingDate"][i], "period": r["reportDate"][i],
                            "accession": r["accessionNumber"][i], "doc": r["primaryDocument"][i]}
    return {
        "name": sub.get("name"),
        "sic": sub.get("sic") or "",
        "sicDescription": sub.get("sicDescription") or "",
        "exchanges": sub.get("exchanges") or [],
        "tickers": sub.get("tickers") or [],
        "category": sub.get("category") or "",
        "fiscalYearEnd": sub.get("fiscalYearEnd") or "",
        "stateOfIncorporation": sub.get("stateOfIncorporation") or "",
        "city": addr.get("city") or "",
        "state": addr.get("stateOrCountry") or "",
        "stateDescription": addr.get("stateOrCountryDescription") or "",
        "website": sub.get("website") or "",
        "investorWebsite": sub.get("investorWebsite") or "",
        "formerNames": [{"name": f.get("name"), "from": (f.get("from") or "")[:10], "to": (f.get("to") or "")[:10]}
                        for f in (sub.get("formerNames") or [])],
        "entityType": sub.get("entityType") or "",
        "latestFilings": latest,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="サイトに載せる米国企業の一覧を決める")
    ap.add_argument("--since", default="2025-01-01", help="この日以降に 10-K・10-Q を出している会社だけ (既定 2025-01-01)")
    ap.add_argument("--dry-run", action="store_true", help="件数だけ出して書かない")
    args = ap.parse_args()

    ex = json.loads(EXCHANGE_FILE.read_text(encoding="utf-8"))
    f = ex["fields"]
    tickers_by_cik: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for row in ex["data"]:
        cik, t, e = int(row[f.index("cik")]), str(row[f.index("ticker")]).upper(), row[f.index("exchange")]
        tickers_by_cik[cik].append((t, e))
    listed = {cik for cik, ts in tickers_by_cik.items() if any(e in LISTED for _, e in ts)}

    preds = predecessor_map()
    on_site = site_us_tickers()
    on_site_norm = {norm(t): t for t in on_site}
    # 掲載中の銘柄コード → CIK (今の一覧に無いコードは前に取った一覧で引く: 銘柄コードを変えた会社 BK→BNY 等)
    site_cik: dict[str, int] = {}
    for cik, ts in tickers_by_cik.items():
        for t, _ in ts:
            if norm(t) in on_site_norm:
                site_cik.setdefault(on_site_norm[norm(t)], cik)
    for old_file in sorted(config.EDGAR_DATA_DIR.glob("_lists_*/company_tickers.json"), reverse=True):
        for v in json.loads(old_file.read_text(encoding="utf-8")).values():
            t = norm(str(v["ticker"]))
            if t in on_site_norm:
                site_cik.setdefault(on_site_norm[t], int(v["cik_str"]))
    site_by_cik: dict[int, list[str]] = defaultdict(list)
    for t, c in site_cik.items():
        site_by_cik[c].append(t)

    included, excluded = [], []
    renamed: dict[str, str] = {}   # 掲載中の旧コード → 新コード (同じ会社)
    reasons = Counter()
    for cik in sorted(listed):
        ts = tickers_by_cik[cik]
        current = [t for t, e in ts if e in LISTED]
        cur_norm = {norm(t) for t, _ in ts}
        site_now = [t for t in site_by_cik.get(cik, []) if norm(t) in cur_norm]       # 今も使われているコード
        site_old = [t for t in site_by_cik.get(cik, []) if norm(t) not in cur_norm]   # もう使われていないコード
        # 掲載中のコードが今も有効ならそれを使う (URL を変えない)。GOOGL と GOOG のように2つ載っていれば、
        # 一覧で先に出る方を本体、残りを別名 (aliases) として同じ中身で残す
        site_now.sort(key=lambda t: [norm(x) for x, _ in ts].index(norm(t)))
        ticker = site_now[0] if site_now else current[0]
        rec = {"cik": cik, "ticker": ticker, "onSite": bool(site_now or site_old)}
        if site_now[1:]:
            rec["aliases"] = site_now[1:]
        if site_old:
            rec["formerSiteTickers"] = site_old
            for t in site_old:
                renamed[t] = ticker
        if preds.get(cik):
            rec["predecessorCiks"] = preds[cik]
        p = SUBMISSIONS_DIR / f"CIK{cik:010d}.json"
        if not p.exists():
            rec["reason"] = "submissions を取れていない"
        else:
            sub = json.loads(p.read_text(encoding="utf-8"))
            rec.update(profile(sub))
            r = sub["filings"]["recent"]
            us_recent = [d for fm, d in zip(r["form"], r["filingDate"]) if fm in US_FORMS and d >= args.since]
            # 持株会社化したばかりの会社は、新しい CIK の 10-K・10-Q がまだ無い (前身の CIK が出していた)
            for pc in rec.get("predecessorCiks", []):
                pp = SUBMISSIONS_DIR / f"CIK{pc:010d}.json"
                if pp.exists():
                    pr = json.loads(pp.read_text(encoding="utf-8"))["filings"]["recent"]
                    us_recent += [d for fm, d in zip(pr["form"], pr["filingDate"]) if fm in US_FORMS and d >= args.since]
            annual = [fm for fm in r["form"] if fm in ANNUAL_FORMS]
            if annual and annual[0] in ("20-F", "40-F"):
                rec["reason"] = f"外国企業 (年次書類が {annual[0]})"
            elif not us_recent:
                rec["reason"] = f"{args.since} 以降の 10-K・10-Q が無い"
            elif rec["sic"] in SPAC_SIC or SPAC_NAME.search(rec.get("name") or ""):
                rec["reason"] = "SPAC (買収目的会社)"
            elif rec["sic"] in TRUST_SIC:
                rec["reason"] = "商品・暗号資産の信託 (ETF 型)"
        if rec.get("reason"):
            reasons[rec["reason"].split(" (")[0] if "以降" not in rec["reason"] else rec["reason"]] += 1
            if rec["onSite"]:
                reasons["  うちサイト掲載中"] += 1
            excluded.append(rec)
        else:
            included.append(rec)

    print(f"前身の CIK を合流する会社 {sum(1 for r in included if r.get('predecessorCiks'))}: "
          f"{[r['ticker'] for r in included if r.get('predecessorCiks')]}")
    print(f"上場 {len(listed)} 社 → 載せる {len(included)} 社 (うち掲載中 {sum(r['onSite'] for r in included)}) / 除く {len(excluded)} 社")
    for k, v in reasons.most_common():
        print(f"  {k}: {v}")
    covered = {r["ticker"] for r in included} | {a for r in included for a in r.get("aliases", [])} | set(renamed)
    missing_site = sorted(on_site - covered)
    print(f"銘柄コードが変わった掲載中の会社 {len(renamed)}: {renamed}")
    print(f"別名 (同じ会社の2つ目の株式) {sum(len(r.get('aliases', [])) for r in included)}: "
          f"{[(r['ticker'], r['aliases']) for r in included if r.get('aliases')]}")
    print(f"サイト掲載中で一覧に入らない会社 (上場廃止・買収など) {len(missing_site)}: {missing_site}")
    if args.dry_run:
        return 0
    # 別名は同じ中身で別のコードのページを作るので、一覧 (変換・生成の対象) にはコードとして並べる
    alias_recs = [{**r, "ticker": a, "aliasOf": r["ticker"]} for r in included for a in r.get("aliases", [])]
    OUT_TXT.write_text("\n".join(sorted([r["ticker"] for r in included] + [r["ticker"] for r in alias_recs])) + "\n",
                       encoding="utf-8")
    OUT_JSON.write_text(json.dumps({"since": args.since, "included": included + alias_recs, "excluded": excluded,
                                    "renamedSiteTickers": renamed, "siteNotIncluded": missing_site},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {OUT_TXT} / {OUT_JSON}")
    if SIC_CACHE.exists():
        cache = json.loads(SIC_CACHE.read_text(encoding="utf-8"))
        n = 0
        for r in included:
            sic = r.get("sic") or ""
            ent = {"sic": int(sic) if sic.isdigit() else None, "sicDescription": r.get("sicDescription") or ""}
            if cache.get(str(r["cik"])) != ent:
                cache[str(r["cik"])] = ent
                n += 1
        SIC_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"→ {SIC_CACHE} ({n} 社を追加・更新)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

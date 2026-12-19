"""
【役割】掲載企業それぞれの最新の 10-K 本文と子会社一覧 (別紙 21) を取る → edgar_data/10-K/{ticker}_{社名}/
【呼び出し元】手動 (us_universe.py の後)。事業内容・従業員数・子会社の材料
【状態】2026-12-17 新規。一覧: us_financial_analysis/README.md

- どの書類を取るかは edgar_data/us_universe.json の latestFilings["10-K"] (submissions の最新の 10-K)
- 保存の形は edgar_10k_downloader.py と同じ: {年}_10K.txt (本文のテキスト) と {年}_10K_meta.json。年 = 期末日の年
  加えて {年}_EX21.txt と原本 {年}_EX21.htm (子会社一覧の別紙。無い会社もある。表のセルは原本でしか分からない)
- 既に同じ書類 (accessionNumber) を取ってあれば取らない
- www.sec.gov は User-Agent に連絡先が要る (config.SEC_USER_AGENT = backend/.env の SEC_CONTACT_EMAIL)。
  2026-12-14 にユーザーが SEC への連絡先の送信を許可済み。上限 10 req/s は fetch_companyfacts.LIMITER が全スレッド合計で守る

Usage:
    python fetch_latest_10k.py --summary ../logs/us_all_YYYYMMDD/latest_10k_summary.json
    python fetch_latest_10k.py --tickers AAPL,MSFT
"""
import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
from edgar_10k_downloader import HTMLTextExtractor, sanitize_name  # noqa: E402
from fetch_companyfacts import fetch  # noqa: E402

UNIVERSE = config.EDGAR_DATA_DIR / "us_universe.json"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data"


def html_to_text(raw: bytes, name: str) -> str:
    enc = "utf-8"
    m = re.search(rb'charset[="\s]+([A-Za-z0-9\-]+)', raw[:2000])
    if m and m.group(1).decode("ascii", "ignore").lower() in ("windows-1252", "iso-8859-1", "latin1", "ascii"):
        enc = m.group(1).decode("ascii").lower()
    s = raw.decode(enc, errors="replace")
    if not name.lower().endswith((".htm", ".html")):
        return s
    ex = HTMLTextExtractor()
    ex.feed(s)
    return ex.get_text()


def find_company_dir(ticker: str, name: str) -> Path:
    """既存のフォルダ (社名の表記ゆれ) があればそれを使う"""
    for d in config.FILING_DIR.glob(f"{ticker}_*"):
        if d.is_dir() and d.name.split("_", 1)[0] == ticker:
            return d
    return config.FILING_DIR / f"{ticker}_{sanitize_name(name)}"


def one(rec: dict) -> dict:
    t, cik = rec["ticker"], rec["cik"]
    k = (rec.get("latestFilings") or {}).get("10-K") or (rec.get("latestFilings") or {}).get("10-KT")
    if not k or not k.get("doc"):
        return {"ticker": t, "status": "no_10k"}
    fy = int((k.get("period") or k["filed"])[:4])
    d = find_company_dir(t, rec.get("name") or t)
    meta_p = d / f"{fy}_10K_meta.json"
    if meta_p.exists():
        try:
            if json.loads(meta_p.read_text(encoding="utf-8")).get("accessionNumber") == k["accession"]:
                return {"ticker": t, "status": "have", "year": fy}
        except Exception:  # noqa: BLE001
            pass
    acc = k["accession"].replace("-", "")
    try:
        text = html_to_text(fetch(f"{ARCHIVES}/{cik}/{acc}/{k['doc']}", config.SEC_USER_AGENT), k["doc"])
        ex21_text, ex21_name, ex21_raw = None, None, None
        try:
            idx = json.loads(fetch(f"{ARCHIVES}/{cik}/{acc}/index.json", config.SEC_USER_AGENT))
            for it in idx.get("directory", {}).get("item", []):
                n = it.get("name", "")
                if re.search(r"ex[-_]?21", n, re.I) and n.lower().endswith((".htm", ".html", ".txt")):
                    ex21_name = n
                    ex21_raw = fetch(f"{ARCHIVES}/{cik}/{acc}/{n}", config.SEC_USER_AGENT)
                    ex21_text = html_to_text(ex21_raw, n)
                    break
        except Exception:  # noqa: BLE001  別紙が取れなくても本文は残す
            pass
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{fy}_10K.txt").write_text(text, encoding="utf-8")
        if ex21_text:
            (d / f"{fy}_EX21.txt").write_text(ex21_text, encoding="utf-8")
            # 表の区切り (セル) はテキストにすると消えるので、子会社の読み取り用に原本も残す
            (d / f"{fy}_EX21{Path(ex21_name).suffix.lower()}").write_bytes(ex21_raw)
        meta = {"ticker": t, "cik": cik, "companyName": rec.get("name"), "fiscalYear": fy,
                "filingDate": k["filed"], "reportDate": k.get("period", ""), "form": "10-K",
                "accessionNumber": k["accession"], "primaryDocument": k["doc"], "textLength": len(text),
                "ex21Document": ex21_name}
        meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ticker": t, "status": "ok", "year": fy, "chars": len(text), "ex21": bool(ex21_text)}
    except Exception as e:  # noqa: BLE001
        return {"ticker": t, "status": "failed", "error": f"{type(e).__name__}: {e}"}


def main() -> int:
    ap = argparse.ArgumentParser(description="掲載企業の最新 10-K 本文と別紙 21 を取る")
    ap.add_argument("--tickers", help="カンマ区切り (既定: us_universe.json の全社)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--summary")
    args = ap.parse_args()
    if "@" not in config.SEC_USER_AGENT:
        print("backend/.env に SEC_CONTACT_EMAIL が無い (www.sec.gov は連絡先の無い User-Agent を拒否する)")
        return 2
    recs = json.loads(UNIVERSE.read_text(encoding="utf-8"))["included"]
    if args.tickers:
        want = {t.strip().upper() for t in args.tickers.split(",")}
        recs = [r for r in recs if r["ticker"] in want]
    res = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        for i, r in enumerate(ex.map(one, recs), 1):
            res.append(r)
            if i % 200 == 0:
                c = {}
                for x in res:
                    c[x["status"]] = c.get(x["status"], 0) + 1
                print(f"  {i}/{len(recs)} {c}", flush=True)
    c = {}
    for x in res:
        c[x["status"]] = c.get(x["status"], 0) + 1
    print(f"done: {len(recs)} 社 → {c}")
    if args.summary:
        Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
        Path(args.summary).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

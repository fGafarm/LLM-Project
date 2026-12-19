"""
【役割】掲載企業それぞれの最新の 10-K の XBRL 一式 (数値・ラベル・軸の親子) を取る → edgar_data/filing_xbrl/CIK##########/{accession}/
【呼び出し元】手動 (us_universe.py の後)。セグメント別・地域別の売上の材料 (filing_segments.py が読む)
【状態】2026-12-19 新規。一覧: us_financial_analysis/README.md

companyfacts には「軸つき」の数値 (セグメント別・地域別・製品別) が入っていない。書類ごとの XBRL にだけある。
- どの書類を取るかは edgar_data/us_universe.json の latestFilings["10-K"] (無ければ 10-KT)
- 取るのは 3 つ: 数値 (*_htm.xml)・ラベル (*_lab.xml)・軸の親子 (*_def.xml)。ラベルや親子が別ファイルで無い書類はスキーマ (.xsd) に
  埋め込まれているので、それを取る。gzip で保存する (原本を残し、読み方を変えたら取り直さずに読み直す)
- 既に同じ書類 (accession) を取ってあれば取らない → 2回目からは新しく出た 10-K の分だけ取りに行く
- www.sec.gov は User-Agent に連絡先が要る (config.SEC_USER_AGENT)。上限 10 req/s は fetch_companyfacts.LIMITER が全スレッド合計で守る

Usage:
    python fetch_filing_xbrl.py --summary ../logs/us_enrich_YYYYMMDD/filing_xbrl_summary.json
    python fetch_filing_xbrl.py --tickers AAPL,MSFT
"""
import argparse
import datetime
import gzip
import json
import re
import sys
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
from fetch_companyfacts import fetch  # noqa: E402
from fetch_missing_filings import pick_instance  # noqa: E402

UNIVERSE = config.EDGAR_DATA_DIR / "us_universe.json"
OUT_DIR = config.EDGAR_DATA_DIR / "filing_xbrl"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data"


def filing_dir(cik: int, accession: str) -> Path:
    return OUT_DIR / f"CIK{int(cik):010d}" / accession


def latest_annual(rec: dict) -> dict | None:
    lf = rec.get("latestFilings") or {}
    cands = [dict(lf[k], form=k) for k in ("10-K", "10-KT") if lf.get(k) and lf[k].get("accession")]
    return max(cands, key=lambda k: k.get("filed", "")) if cands else None


def one(rec: dict) -> dict:
    t, cik = rec["ticker"], rec["cik"]
    k = latest_annual(rec)
    if not k:
        return {"ticker": t, "status": "no_10k"}
    d = filing_dir(cik, k["accession"])
    meta_p = d / "meta.json"
    if meta_p.exists():
        try:
            m = json.loads(meta_p.read_text(encoding="utf-8"))
            if m.get("status") in ("ok", "no_xbrl"):
                return {"ticker": t, "status": "have" if m["status"] == "ok" else "have_no_xbrl"}
        except Exception:  # noqa: BLE001  壊れた meta は取り直す
            pass
    acc = k["accession"].replace("-", "")
    base = f"{ARCHIVES}/{cik}/{acc}"
    try:
        items = json.loads(fetch(f"{base}/index.json", config.SEC_USER_AGENT)).get("directory", {}).get("item", [])
        names = [it.get("name", "") for it in items]
        inst = pick_instance(items)
        meta = {"ticker": t, "cik": cik, "accession": k["accession"], "form": k["form"], "filed": k.get("filed"),
                "period": k.get("period"), "primary": k.get("doc"), "fetched": datetime.date.today().isoformat()}
        d.mkdir(parents=True, exist_ok=True)
        if not inst:
            # XBRL の無い書類 (古い・小さい会社)。次回また探しに行かないよう印だけ残す
            meta["status"] = "no_xbrl"
            meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
            return {"ticker": t, "status": "no_xbrl"}
        files = {"instance": inst}
        for kind in ("lab", "def"):
            c = [n for n in names if re.search(rf"_{kind}\.xml$", n)]
            if c:
                files[kind] = c[0]
        if "lab" not in files or "def" not in files:
            # ラベルと軸の親子を別ファイルにせず、スキーマ (.xsd) に埋め込んで出す会社がある (Microsoft など)
            c = [n for n in names if n.endswith(".xsd")]
            if len(c) == 1:
                files["xsd"] = c[0]
        sizes = {}
        for kind, n in files.items():
            raw = fetch(f"{base}/{n}", config.SEC_USER_AGENT)
            (d / f"{kind}.xml.gz").write_bytes(gzip.compress(raw, 6))
            sizes[kind] = len(raw)
        meta.update(status="ok", files=files, bytes=sizes)
        # meta は最後に書く (途中で落ちたら次回やり直す)
        meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"ticker": t, "status": "ok", "bytes": sum(sizes.values()), "lab": "lab" in files, "def": "def" in files, "xsd": "xsd" in files}
    except urllib.error.HTTPError as e:
        return {"ticker": t, "status": "failed", "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"ticker": t, "status": "failed", "error": f"{type(e).__name__}: {e}"}


def main() -> int:
    ap = argparse.ArgumentParser(description="掲載企業の最新 10-K の XBRL 一式を取る")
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
    res, c = [], {}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        for i, r in enumerate(ex.map(one, recs), 1):
            res.append(r)
            c[r["status"]] = c.get(r["status"], 0) + 1
            if i % 200 == 0:
                print(f"  {i}/{len(recs)} {c}", flush=True)
    print(f"done: {len(recs)} 社 → {c}")
    if args.summary:
        Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
        Path(args.summary).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

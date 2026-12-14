"""
【役割】SEC の companyfacts に入っていない決算書類 (10-K・10-Q) を、書類そのもの (XBRL) から取る
【呼び出し元】手動。**本人が実行する** (www.sec.gov は名乗りに連絡先メールが要り、backend/.env の SEC_CONTACT_EMAIL を送る)
【状態】2026-12-14 新設。取った書類は filing_facts.py が companyfacts と同じ形に直し、companyfacts_to_xbrl_store.py が合流させる。
        一覧: us_financial_analysis/README.md

companyfacts (data.sec.gov/api/xbrl/companyfacts) は SEC が全書類をまとめたものだが、入っていない書類がある
(2026-12-14 確認: 2026年分 61件・33社。電力会社・REIT など複数の会社が1本で出す書類、Citigroup・Exxon 等)。
提出書類の一覧 (data.sec.gov/submissions) と突き合わせて欠けを見つけ、書類のフォルダから XBRL のインスタンス
(*_htm.xml。インライン XBRL から SEC が書き出したもの) を保存する。

保存先: edgar_data/filings/CIK{cik:010d}/{accn}/{インスタンス}.xml + meta.json (git 管理外)

Usage:
    cd us_financial_analysis
    ../.venv/bin/python fetch_missing_filings.py                       # サイトの米国企業すべて
    ../.venv/bin/python fetch_missing_filings.py --tickers C,DUK       # 指定銘柄だけ
    ../.venv/bin/python fetch_missing_filings.py --dry-run             # 欠けの一覧だけ (書類は取らない)
"""

import argparse
import json
import re
import sys
import time
import urllib.error
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
from fetch_companyfacts import fetch, load_cik_map  # noqa: E402

PERIODIC = ("10-K", "10-Q", "10-KT", "10-K/A", "10-Q/A")
SUBMISSIONS_DIR = config.EDGAR_DATA_DIR / "submissions"
FILINGS_DIR = config.EDGAR_DATA_DIR / "filings"
SITE_INDEX = config.PROJECT_ROOT.parent / "StockFlow" / "frontend" / "public" / "data" / "index.json"


def site_us_tickers() -> list[str]:
    """サイトに載っている米国企業 (英字のティッカー)"""
    data = json.loads(SITE_INDEX.read_text(encoding="utf-8"))
    return sorted(c["ticker"] for c in data["companies"] if re.fullmatch(r"[A-Z][A-Z.\-]*", c["ticker"]))


def companyfacts_accns(cik: int) -> set[str]:
    p = config.COMPANYFACTS_DIR / f"CIK{cik:010d}.json"
    if not p.exists():
        return set()
    facts = json.loads(p.read_text(encoding="utf-8")).get("facts", {})
    return {e.get("accn") for ns in facts.values() for tag in ns.values()
            for arr in tag.get("units", {}).values() for e in arr}


def submissions(cik: int, ua: str) -> dict:
    """提出書類の一覧。1日以内に取ったものがあれば使う"""
    SUBMISSIONS_DIR.mkdir(parents=True, exist_ok=True)
    p = SUBMISSIONS_DIR / f"CIK{cik:010d}.json"
    if not p.exists() or time.time() - p.stat().st_mtime > 86400:
        p.write_bytes(fetch(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ua))
        time.sleep(config.SEC_RATE_LIMIT)
    return json.loads(p.read_text(encoding="utf-8"))


def missing_filings(cik: int, sub: dict, since: str) -> list[dict]:
    r = sub["filings"]["recent"]
    have = companyfacts_accns(cik)
    out = []
    for i, form in enumerate(r["form"]):
        if form in PERIODIC and r["filingDate"][i] >= since and r["isXBRL"][i] and r["accessionNumber"][i] not in have:
            out.append({"accn": r["accessionNumber"][i], "form": form, "filed": r["filingDate"][i],
                        "report": r["reportDate"][i], "primary": r["primaryDocument"][i]})
    return out


def pick_instance(items: list[dict]) -> str | None:
    """書類フォルダの中の XBRL インスタンス。インライン XBRL なら SEC が書き出した *_htm.xml、
    古い形式なら スキーマ・リンクベース・FilingSummary 以外の .xml"""
    names = [it["name"] for it in items]
    for n in names:
        if n.endswith("_htm.xml"):
            return n
    cands = [n for n in names if n.endswith(".xml") and n != "FilingSummary.xml"
             and not re.search(r"_(cal|def|lab|pre)\.xml$", n)]
    return cands[0] if len(cands) == 1 else None


def main() -> int:
    ap = argparse.ArgumentParser(description="companyfacts に無い 10-K・10-Q を書類の XBRL から取る")
    ap.add_argument("--tickers", help="カンマ区切り (既定: サイトの米国企業すべて)")
    ap.add_argument("--since", default="2023-01-01", help="この日以降の提出だけ (既定 2023-01-01。それ以前の BDC は XBRL 自体が無い)")
    ap.add_argument("--dry-run", action="store_true", help="欠けの一覧だけ出して書類は取らない")
    ap.add_argument("--summary", help="結果の JSON の書き出し先")
    args = ap.parse_args()

    if not config.SEC_EMAIL:
        print("backend/.env に SEC_CONTACT_EMAIL がありません。www.sec.gov は連絡先の無い名乗りを 403 で断るため止めます。")
        return 1
    ua = config.SEC_USER_AGENT
    cik_map = load_cik_map()
    tickers = [t.strip().upper() for t in args.tickers.split(",")] if args.tickers else site_us_tickers()

    todo, seen = [], set()
    for t in tickers:
        cik = cik_map.get(t)
        if not cik or cik in seen:
            continue
        seen.add(cik)
        for f in missing_filings(cik, submissions(cik, ua), args.since):
            todo.append({"ticker": t, "cik": cik, **f})
    print(f"companyfacts に無い書類: {len(todo)} 件 ({len({x['cik'] for x in todo})} 社)")
    for x in todo:
        print(f"  {x['ticker']:6} {x['form']:6} 期末 {x['report']} 提出 {x['filed']} {x['accn']}")
    if args.dry_run:
        return 0

    ok = skipped = failed = 0
    results = []
    for x in todo:
        d = FILINGS_DIR / f"CIK{x['cik']:010d}" / x["accn"]
        if (d / "meta.json").exists():
            skipped += 1
            results.append({**x, "status": "already"})
            continue
        base = f"https://www.sec.gov/Archives/edgar/data/{x['cik']}/{x['accn'].replace('-', '')}"
        try:
            items = json.loads(fetch(f"{base}/index.json", ua))["directory"]["item"]
            time.sleep(config.SEC_RATE_LIMIT)
            name = pick_instance(items)
            if not name:
                raise ValueError("XBRL インスタンスが見つからない: " + ", ".join(i["name"] for i in items if i["name"].endswith(".xml")))
            body = fetch(f"{base}/{name}", ua)
            time.sleep(config.SEC_RATE_LIMIT)
            d.mkdir(parents=True, exist_ok=True)
            (d / name).write_bytes(body)
            (d / "meta.json").write_text(json.dumps({**x, "instance": name, "fetched": date.today().isoformat()},
                                                    ensure_ascii=False, indent=1), encoding="utf-8")
            ok += 1
            results.append({**x, "status": "ok", "instance": name, "bytes": len(body)})
            print(f"  ok   {x['ticker']:6} {x['form']:6} {x['report']} {name} ({len(body):,} bytes)")
        except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as e:
            failed += 1
            results.append({**x, "status": "failed", "error": repr(e)[:300]})
            print(f"  FAIL {x['ticker']:6} {x['form']:6} {x['report']} {e!r}"[:200])
    print(f"done: 取得 {ok} / 取得済み {skipped} / 失敗 {failed} → {FILINGS_DIR}")
    if args.summary:
        Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
        Path(args.summary).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

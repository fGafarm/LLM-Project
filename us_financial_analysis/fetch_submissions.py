"""
【役割】SEC の submissions (会社の基本情報と提出書類の一覧) を会社ごとに取る → edgar_data/submissions/CIK##########.json
【呼び出し元】手動 (米国の掲載企業を決める us_universe.py の前)
【状態】2026-12-17 新規。一覧: us_financial_analysis/README.md

submissions に入っているもの: 社名・旧社名・ティッカー・上場市場・業種 (SIC)・決算月・本社/登記の州・
提出者区分 (Large accelerated filer 等)・直近の提出書類の一覧 (10-K / 10-Q / 20-F の別と提出日)。

- 対象: --ciks-from (company_tickers_exchange.json) のうち --exchanges の市場に上場している会社。または --ciks
- data.sec.gov は連絡先なしの User-Agent で通る (fetch_companyfacts.py と同じ)。上限 10 req/s → config.SEC_RATE_LIMIT
- --max-age-days 以内に取ったファイルは取り直さない (途中で止まってもやり直せる)

Usage:
    python fetch_submissions.py --summary ../logs/us_all_YYYYMMDD/submissions_summary.json
    python fetch_submissions.py --ciks 320193,789019
"""
import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
from fetch_companyfacts import GENERIC_UA, fetch  # noqa: E402

SUBMISSIONS_DIR = config.EDGAR_DATA_DIR / "submissions"
EXCHANGE_FILE = config.EDGAR_DATA_DIR / "company_tickers_exchange.json"
LISTED = ["NYSE", "Nasdaq", "CBOE", "TXSE"]


def listed_ciks(exchanges: list[str]) -> list[int]:
    d = json.loads(EXCHANGE_FILE.read_text(encoding="utf-8"))
    i_cik, i_ex = d["fields"].index("cik"), d["fields"].index("exchange")
    return sorted({int(r[i_cik]) for r in d["data"] if r[i_ex] in exchanges})


def main() -> int:
    ap = argparse.ArgumentParser(description="SEC submissions を会社ごとに取る")
    ap.add_argument("--ciks", help="カンマ区切りの CIK (指定時は上場一覧を使わない)")
    ap.add_argument("--exchanges", default=",".join(LISTED), help="対象の市場 (既定: NYSE,Nasdaq,CBOE,TXSE)")
    ap.add_argument("--max-age-days", type=float, default=3, help="これより新しいファイルは取り直さない")
    ap.add_argument("--summary", help="結果の JSON の書き出し先")
    ap.add_argument("--workers", type=int, default=4, help="同時に取る数 (速さの上限は SEC_RATE_LIMIT のまま)")
    args = ap.parse_args()

    ciks = ([int(c) for c in args.ciks.split(",") if c.strip()] if args.ciks
            else listed_ciks([e.strip() for e in args.exchanges.split(",") if e.strip()]))
    SUBMISSIONS_DIR.mkdir(parents=True, exist_ok=True)
    now = time.time()
    todo, skipped, failed = [], 0, []
    for cik in ciks:
        out = SUBMISSIONS_DIR / f"CIK{cik:010d}.json"
        if out.exists() and now - out.stat().st_mtime < args.max_age_days * 86400:
            skipped += 1
        else:
            todo.append(cik)

    def one(cik):
        out = SUBMISSIONS_DIR / f"CIK{cik:010d}.json"
        try:
            body = fetch(f"{config.SEC_BASE_URL}/submissions/CIK{cik:010d}.json", GENERIC_UA)
            json.loads(body)
            tmp = out.with_suffix(f".json.{threading.get_ident()}.tmp")
            tmp.write_bytes(body)
            tmp.replace(out)
            return None
        except Exception as e:  # noqa: BLE001  1社の失敗で止めない
            return {"cik": cik, "error": f"{type(e).__name__}: {e}"}

    ok = 0
    # 間隔は fetch() の中の LIMITER が全スレッド合計で守る
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        for i, err in enumerate(ex.map(one, todo), 1):
            if err:
                failed.append(err)
            else:
                ok += 1
            if i % 200 == 0:
                print(f"  {i}/{len(todo)} ok={ok} failed={len(failed)} (skipped={skipped})", flush=True)
    print(f"done: {len(ciks)} 社 → ok={ok} skipped={skipped} failed={len(failed)}")
    if args.summary:
        Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
        Path(args.summary).write_text(json.dumps({"ciks": len(ciks), "ok": ok, "skipped": skipped, "failed": failed},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())

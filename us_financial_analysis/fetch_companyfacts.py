"""
【役割】SEC の companyfacts (XBRL の全数値) を会社ごとに取り直す → edgar_data/companyfacts/CIK##########.json
【呼び出し元】手動 (米国データの最新化)。将来は定期更新から呼ぶ
【状態】2026-12-13 新規。一覧: us_financial_analysis/README.md

一括 ZIP (companyfacts.zip, 1GB 超) を使わず、data.sec.gov の会社別 API を叩く。
- 対象: --tickers-file (既定 sp500.txt) の銘柄。ticker → CIK は edgar_data/company_tickers.json
- User-Agent は config.SEC_USER_AGENT。--no-contact で連絡先なしの UA を使う (data.sec.gov はこれで通ることを確認済み)
- SEC の上限は 10 req/s。config.SEC_RATE_LIMIT の間隔で叩く
- 結果の一覧 (取れた・取れない・最新の提出日) を --summary に JSON で書く

Usage:
    python fetch_companyfacts.py --no-contact --summary ../logs/us_refresh/fetch_summary.json
    python fetch_companyfacts.py --tickers AAPL,MSFT
"""
import argparse
import gzip
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402

GENERIC_UA = "StockFlow Research (contact via kinmyakucode.com)"


class RateLimiter:
    """全スレッドの合計で interval 秒に1回まで。並列で取っても SEC の上限 (10 req/s) を超えない"""

    def __init__(self, interval: float):
        self.interval, self.lock, self.next = interval, threading.Lock(), 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + self.interval
        if t > now:
            time.sleep(t - now)


LIMITER = RateLimiter(config.SEC_RATE_LIMIT)


def load_cik_map() -> dict[str, int]:
    data = json.loads(config.COMPANY_TICKERS_FILE.read_text(encoding="utf-8"))
    m = {}
    for v in data.values():
        t = str(v.get("ticker", "")).upper()
        if t:
            m[t] = int(v["cik_str"])
            m[t.replace("-", ".")] = int(v["cik_str"])
            m[t.replace(".", "-")] = int(v["cik_str"])
    return m


def fetch(url: str, ua: str, tries: int = 4) -> bytes:
    last = None
    for i in range(tries):
        LIMITER.wait()
        req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                return body
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 404:
                raise
            time.sleep(2 * (i + 1))
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            time.sleep(2 * (i + 1))
    raise last  # type: ignore[misc]


def latest_filed(facts: dict) -> str:
    m = ""
    for tax in facts.get("facts", {}).values():
        for c in tax.values():
            for u in c.get("units", {}).values():
                for x in u:
                    f = x.get("filed", "")
                    if f > m:
                        m = f
    return m


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers-file", help="1行1銘柄 (--tickers も --ciks も無ければ sp500.txt)")
    ap.add_argument("--tickers", help="カンマ区切り (指定時は tickers-file を使わない)")
    ap.add_argument("--ciks", help="カンマ区切りの CIK も取る (持株会社化した会社の前身など、今の銘柄一覧に無い CIK)")
    ap.add_argument("--no-contact", action="store_true", help="連絡先なしの User-Agent を使う")
    ap.add_argument("--summary", help="結果一覧の JSON の書き出し先")
    ap.add_argument("--workers", type=int, default=4, help="同時に取る数 (速さの上限は SEC_RATE_LIMIT のまま)")
    args = ap.parse_args()

    tickers = ([t.strip().upper() for t in args.tickers.split(",") if t.strip()] if args.tickers
               else [l.strip().upper() for l in Path(args.tickers_file).read_text().splitlines() if l.strip()]
               if args.tickers_file else [])
    if not tickers and not args.ciks:
        tickers = [l.strip().upper() for l in (Path(__file__).resolve().parent / "sp500.txt").read_text().splitlines() if l.strip()]
    ua = GENERIC_UA if args.no_contact else config.SEC_USER_AGENT
    cik_map = load_cik_map()
    config.COMPANYFACTS_DIR.mkdir(parents=True, exist_ok=True)

    ok, failed, no_cik = [], [], []
    jobs = []
    for t in tickers:
        cik = cik_map.get(t)
        if cik:
            jobs.append((t, cik))
        else:
            no_cik.append(t)
    for c in (args.ciks or "").split(","):
        if c.strip():
            jobs.append((f"CIK{int(c)}", int(c)))

    def one(job):
        t, cik = job
        url = f"{config.SEC_BASE_URL}/api/xbrl/companyfacts/CIK{cik:010d}.json"
        try:
            body = fetch(url, ua)
            facts = json.loads(body)
            out = config.COMPANYFACTS_DIR / f"CIK{cik:010d}.json"
            tmp = out.with_suffix(f".json.{threading.get_ident()}.tmp")
            tmp.write_bytes(body)
            tmp.replace(out)
            return True, {"ticker": t, "cik": cik, "latest_filed": latest_filed(facts), "bytes": len(body)}
        except Exception as e:  # noqa: BLE001
            return False, {"ticker": t, "cik": cik, "error": f"{type(e).__name__}: {e}"}

    # 間隔は fetch() の中の LIMITER が全スレッド合計で守る
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        for i, (good, rec) in enumerate(ex.map(one, jobs), 1):
            (ok if good else failed).append(rec)
            if i % 100 == 0:
                print(f"  {i}/{len(jobs)} ok={len(ok)} failed={len(failed)} no_cik={len(no_cik)}", flush=True)

    print(f"done: ok={len(ok)} failed={len(failed)} no_cik={len(no_cik)}")
    if failed:
        print("failed:", [f["ticker"] for f in failed])
    if no_cik:
        print("no_cik:", no_cik)
    if args.summary:
        Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
        Path(args.summary).write_text(json.dumps({"ok": ok, "failed": failed, "no_cik": no_cik},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())

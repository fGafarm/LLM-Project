#!/usr/bin/env python3
"""
【役割】各社の IR ページから、有報と同じ年度の「決算説明資料」(通期の決算説明会のスライド) の PDF を探して取り、文字にする。
        見つかった会社は output/biz_explainer/slides/{code}.pdf・{code}.txt・{code}.json (取得元の URL) を置く。
        pack.py は {code}.txt があれば、束に「決算説明資料」の節として足す
【呼び出し元】手動。会社の URL は、手元の決算短信 PDF の表紙の「URL」欄から取る (q1_recovery と同じやり方)
【状態】2026-12-23 新規。静的な HTML だけを読む (JavaScript で一覧を出すサイトは取れない)。
        2026-12-24: 相手の robots.txt を読み、機械の取得を断っている所からは取らない (IR の配信基盤 eir-parts.net・xj-storage.jp は全面お断り)。
        ブラウザのふりをするのをやめ、機械だと名乗る。そのぶん取れる会社は減る
        サーバーへの負荷: 1 社ずつ別サイト・ページ間 0.6 秒・1 社 最大 40 ページ

使い方:
  .venv/bin/python biz_explainer/fetch_slides.py 7203 6902 4661
"""
from __future__ import annotations

import argparse
import heapq
import json
import re
import sys
import time
import unicodedata
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlparse

import pdfplumber
import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack as P  # noqa: E402

SLIDES = P.WORK / "slides"
AGENT = "slides-archiver"   # 機械であることを隠さない。robots.txt もこの名前で読む
UA = {"User-Agent": f"Mozilla/5.0 (compatible; {AGENT})", "Accept-Language": "ja,en;q=0.5"}
_ROBOTS: dict[str, object] = {}


def allowed(s, url: str) -> bool:
    """相手の robots.txt が、この URL を機械で取ることを許しているか。
    robots.txt が無い (404) サイトは制限なし。robots.txt 自体を拒まれた (401/403)・読めなかったサイトは取らない"""
    pu = urlparse(url)
    key = f"{pu.scheme}://{pu.netloc}"
    if key not in _ROBOTS:
        rp: object = urllib.robotparser.RobotFileParser()
        try:
            r = s.get(key + "/robots.txt", timeout=10)
            if r.status_code == 200:
                rp.parse(r.text.splitlines())
            elif r.status_code in (401, 403):
                rp = False
            else:
                rp.parse([])
        except Exception:  # noqa: BLE001
            rp = False
        _ROBOTS[key] = rp
    rp = _ROBOTS[key]
    return bool(rp) and rp.can_fetch(AGENT, url)
NAV = [(re.compile(r"決算説明|説明会|プレゼンテーション|presentation|briefing|決算資料|決算情報|決算発表|IRライブラリ|ir_?library|irlib|library|ライブラリ|資料室|"
                   r"ir/document|ir/docs|results|kessan|event|イベント", re.I), 10),
       (re.compile(r"(^|/)ir(/|$|\.|_|-)|investor|投資家|株主|IR情報|IR", re.I), 6),
       (re.compile(r"financ|財務|業績|2026|2025|archive|アーカイブ|バックナンバー|過去", re.I), 3)]
BAD = re.compile(r"recruit|採用|career|product|製品|商品|english|/en/|/en$|_en\.|csr|sustainab|サステナ|contact|問い合わせ|privacy|map|access|faq|shop|"
                 r"store|blog|movie|youtube|facebook|twitter|instagram|linkedin|javascript:|mailto:|tel:", re.I)
VENDORS = ("eir-parts.net", "xj-storage.jp", "irpocket.com", "magicalir", "pronexus", "irstreet", "ir-site")
WANT = re.compile(r"決算説明|説明会資料|説明資料|プレゼンテーション|presentation|決算概要|決算の概要|決算補足|補足説明|補足資料|業績説明|決算ハイライト", re.I)
QUARTER = re.compile(r"第\s*[1-3１-３一二三]\s*四\s*半\s*期|[1-3１-３]\s*Q|Q\s*[1-3１-３]|中間|上期|上半期|(?<!四)半期", re.I)
EXCL = re.compile(r"英文|English|短信|招集|株主総会|有価証券|統合報告|質疑|Q&A|QA|書き起こし|スクリプト|音声|動画|ファクト|データブック|訂正", re.I)


def nk(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


def company_urls() -> dict[str, str]:
    """証券コード → 会社の URL (決算短信 PDF の表紙から。キャッシュする)"""
    cache = P.WORK / "urls.json"
    urls = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    return urls


def find_url(code: str) -> str | None:
    urls = company_urls()
    if code in urls:
        return urls[code]
    url = None
    for y in ("2026", "2027", "2025"):
        d = P.PDF / "短信" / y
        if not d.is_dir():
            continue
        for p in sorted(d.glob(f"{code}_*/*.pdf"), reverse=True)[:4]:
            try:
                with pdfplumber.open(p) as doc:
                    txt = nk(doc.pages[0].extract_text() or "")
            except Exception:  # noqa: BLE001
                continue
            m = re.search(r"URL\s*[:：]?\s*(https?://\S+|www\.\S+)", txt)
            if m:
                url = m.group(1).rstrip("）)")
                break
        if url:
            break
    urls[code] = url
    (P.WORK / "urls.json").write_text(json.dumps(urls, ensure_ascii=False, indent=0), encoding="utf-8")
    return url


def fy_markers(period_end: str) -> re.Pattern:
    """有報と同じ年度を指す書き方 (2026年3月期 / 2025年度 / FY2025 / 26/3 期 など)"""
    y, m = int(period_end[:4]), int(period_end[5:7])
    fy_start = y if m == 12 else y - 1
    reiwa = y - 2018
    pats = [rf"{y}\s*年\s*0?{m}\s*月\s*期", rf"{y}\s*[./]\s*0?{m}\s*期?", rf"{str(y)[2:]}\s*[./]\s*0?{m}\s*期", rf"{fy_start}\s*年度", rf"FY\s*{fy_start}",
            rf"FY\s*{y}", rf"FY\s*{str(fy_start)[2:]}(?!\d)", rf"FY\s*{str(y)[2:]}(?!\d)", rf"令和\s*{reiwa}\s*年\s*0?{m}\s*月\s*期", rf"{y}年{m}月期"]
    return re.compile("|".join(pats), re.I)


def nav_score(href: str, txt: str) -> int:
    if BAD.search(href) or BAD.search(txt):
        return -99
    sc = 0
    for rx, w in NAV:
        if rx.search(href) or rx.search(txt):
            sc = max(sc, w)
    return sc


def read_pdf(path: Path, max_pages=60) -> tuple[list[str], int]:
    pages = []
    with pdfplumber.open(path) as doc:
        n = len(doc.pages)
        for pg in doc.pages[:max_pages]:
            try:
                pages.append(nk(pg.extract_text() or ""))
            except Exception:  # noqa: BLE001
                pages.append("")
    return pages, n


def verify(pages: list[str], n: int, fy: re.Pattern) -> str | None:
    """通期の決算説明資料か。違う時は理由を返す"""
    head = " ".join(pages[:3])
    body = " ".join(pages)
    if n < 6:
        return f"ページが少ない ({n})"
    if len(re.sub(r"\s", "", body)) < 2500:
        return "文字がほとんど取れない (画像のスライド)"
    title = pages[0][:400] if pages else ""
    if not re.search(r"決算|業績|Financial Results", title + (pages[1][:200] if len(pages) > 1 else "")):
        return "表紙に「決算」が無い (決算の説明資料ではない)"
    if re.search(r"Investors?\s*Day|IR\s*Day|見学会|事業説明会|個人投資家|中期経営計画|経営方針説明|統合報告|株主総会", title):
        return "決算以外の説明会の資料"
    if not fy.search(" ".join(pages[:2])):
        return "年度が合わない"
    if QUARTER.search(head[:400]) and not re.search(r"通期|期末|本決算|年度決算|第\s*4\s*四半期|4Q", head[:400]):
        return "四半期の資料"
    if re.search(r"決算短信", head[:200]):
        return "決算短信"
    return None


def crawl(code: str, period_end: str) -> dict:
    url0 = find_url(code)
    rec = {"code": code, "url": url0}
    if not url0:
        return {**rec, "err": "会社の URL が分からない"}
    start = url0 if url0.startswith("http") else "https://" + url0
    pu = urlparse(start)
    host = pu.netloc.replace("www.", "")
    base = f"{pu.scheme}://{pu.netloc}"
    fy = fy_markers(period_end)
    y, m = int(period_end[:4]), int(period_end[5:7])
    s = requests.Session()
    s.headers.update(UA)
    heap, seen, tried, cands = [], set(), set(), []
    blocked: set[str] = set()   # robots.txt で機械の取得を断っているホスト (取っていない)
    seeds = [start] + [base + p for p in ("/ir/", "/ir/library/", "/ir/library/presentation/", "/ir/library/results/", "/ir/event/", "/ja/ir/",
                                           "/jp/ir/", "/ir/index.html", "/ir/library/briefing/", "/ir/data/")]
    for i, u in enumerate(seeds):
        heapq.heappush(heap, (-(20 if i == 0 else 8), i, u, 0))
    pages_n, t0, n = 0, time.time(), 100
    SLIDES.mkdir(parents=True, exist_ok=True)
    why = []
    while heap and pages_n < 40 and time.time() - t0 < 150:
        negsc, _, url, depth = heapq.heappop(heap)
        if url in seen:
            continue
        seen.add(url)
        if url.lower().split("?")[0].endswith((".pdf", ".zip", ".xlsx", ".jpg", ".png", ".mp4")):
            continue
        if not allowed(s, url):
            blocked.add(urlparse(url).netloc)
            continue
        try:
            r = s.get(url, timeout=15)
        except Exception:  # noqa: BLE001
            continue
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            continue
        if r.encoding in (None, "ISO-8859-1"):
            r.encoding = r.apparent_encoding
        pages_n += 1
        soup = BeautifulSoup(r.text, "html.parser")
        if pages_n == 1 and host not in urlparse(r.url).netloc:
            host = urlparse(r.url).netloc.replace("www.", "")
        title = nk(soup.title.get_text() if soup.title else "")
        page_is_pres = bool(WANT.search(r.url + title))
        for a in soup.find_all("a", href=True):
            href = urljoin(r.url, a["href"].strip()).split("#")[0]
            txt = nk(" ".join(a.get_text(" ").split()))[:200]
            low = href.lower().split("?")[0]
            if low.endswith(".pdf"):
                par = a.find_parent(["li", "tr", "dd", "dl", "div", "p"])
                ctx = nk(" ".join(par.get_text(" ").split()))[:300] if par else ""
                hd = a.find_previous(["h1", "h2", "h3", "h4", "h5", "th", "caption", "dt", "summary"])
                head = nk(" ".join(hd.get_text(" ").split()))[:120] if hd else ""
                near = f"{txt} {ctx}"
                blob = f"{near} {head} {href}"
                if not (WANT.search(near) or page_is_pres or re.search(r"presen|setsumei|briefing|kessan", href, re.I)):
                    continue
                if EXCL.search(txt):
                    continue
                sc = 1 + 4 * bool(WANT.search(txt)) + 4 * bool(fy.search(blob)) + 2 * bool(re.search(r"通期|期末|本決算|4Q|第\s*4\s*四半期", near))
                sc += 1 * bool(re.search(rf"{y}|{str(y)[2:]}0?{m}", href)) - 5 * bool(QUARTER.search(txt)) - 3 * bool(re.search(r"補足|データ", txt))
                if href not in tried and all(c[1] != href for c in cands):
                    cands.append((sc, href, txt, r.url))
                continue
            net = urlparse(href).netloc.replace("www.", "")
            if not (net.endswith(host) or any(v in net for v in VENDORS)) or href in seen:
                continue
            sc = nav_score(href, txt)
            if sc > 0 and depth < 4:
                n += 1
                heapq.heappush(heap, (-(sc - depth), n, href, depth + 1))
        cands.sort(key=lambda c: -c[0])
        while cands and cands[0][0] >= 5 and len(tried) < 10:
            sc, href, txt, page = cands.pop(0)
            if href in tried:
                continue
            tried.add(href)
            if not allowed(s, href):
                blocked.add(urlparse(href).netloc)
                continue
            try:
                pr = s.get(href, timeout=40)
            except Exception:  # noqa: BLE001
                continue
            if pr.content[:5] != b"%PDF-" or len(pr.content) > 40_000_000:
                continue
            tmp = SLIDES / f"{code}.tmp.pdf"
            tmp.write_bytes(pr.content)
            try:
                pages, npg = read_pdf(tmp)
            except Exception:  # noqa: BLE001
                tmp.unlink(missing_ok=True)
                continue
            bad = verify(pages, npg, fy)
            if bad:
                why.append(f"{txt[:30]}: {bad}")
                tmp.unlink(missing_ok=True)
                continue
            tmp.replace(SLIDES / f"{code}.pdf")
            body = "\n".join(f"--- p.{i + 1} ---\n{t}" for i, t in enumerate(pages) if t.strip())
            (SLIDES / f"{code}.txt").write_text(body, encoding="utf-8")
            rec.update({"found": {"href": href, "text": txt, "page": page, "pages": npg, "chars": len(body)}, "fetched": time.strftime("%Y-%m-%d")})
            (SLIDES / f"{code}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
            return {**rec, "pagesCrawled": pages_n, "secs": round(time.time() - t0), "blocked": sorted(blocked)}
        time.sleep(0.6)
    return {**rec, "pagesCrawled": pages_n, "secs": round(time.time() - t0), "tried": len(tried), "rejected": why[:5], "blocked": sorted(blocked)}


def main() -> int:
    ap = argparse.ArgumentParser(description="IR ページから通期の決算説明資料を探して取る")
    ap.add_argument("codes", nargs="+")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    todo = []
    for c in args.codes:
        p = P.IN / f"{c}.json"
        if not p.exists():
            print(f"{c}: 束が無い (先に pack.py)")
            continue
        if (SLIDES / f"{c}.txt").exists():
            print(f"{c}: 取得済み")
            continue
        todo.append((c, json.loads(p.read_text(encoding='utf-8'))["periodEnd"]))
    for c, _ in todo:   # URL 探し (PDF を読む) は順番に
        find_url(c)
    ok = 0
    with ThreadPoolExecutor(args.workers) as ex:
        for rec in ex.map(lambda t: crawl(*t), todo):
            f = rec.get("found")
            ok += bool(f)
            print(json.dumps({k: rec.get(k) for k in ("code", "url", "pagesCrawled", "secs", "tried", "rejected", "err")} | ({"found": f["href"], "pages": f["pages"], "chars": f["chars"], "text": f["text"][:40]} if f else {}), ensure_ascii=False))
    print(f"--- 見つかった {ok} / {len(todo)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

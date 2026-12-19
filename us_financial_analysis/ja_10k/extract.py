"""
【役割】最新の 10-K から「事業」「リスク要因」の章の先頭を抜き出し、日本語のまとめを書く作業用ファイルにする → output/_ja10k_work/in/
【呼び出し元】手動 (fetch_latest_10k.py の後)。書くのは Claude のサブエージェント (規則は ja_10k/GUIDE.md)、検査は ja_10k/check.py
【状態】2026-12-19 新規。一覧: us_financial_analysis/README.md

- 対象は edgar_data/us_universe.json の掲載企業。id = {ticker}_FY{10-K の期末の年}
- **まだ無い分だけ**: output/ja10k/{id}.json が同じ書類 (accessionNumber) で既にあれば出さない。
  新しい 10-K が出た会社・新しく載った会社だけが次の作業に回る
- in/{id}.json = 機械 (check.py) が読む。in/{id}.txt = 人・エージェントが読む (1行を短く折ってある)

Usage:
    python ja_10k/extract.py                 # まだ無い会社すべて
    python ja_10k/extract.py --tickers AAPL,MSFT --redo
"""
import argparse
import json
import re
import sys
import textwrap
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from _paths import BUSINESS_CHARS, OUT, RISK_CHARS, WORK  # noqa: E402
from sections import drop_forward_looking, split_business_risk  # noqa: E402

UNIVERSE = config.EDGAR_DATA_DIR / "us_universe.json"
SUBMISSIONS = config.EDGAR_DATA_DIR / "submissions"
_NAME_NOISE = re.compile(r"\b(the|inc|incorporated|corp|corporation|co|company|ltd|limited|plc|llc|lp|nv|sa|holdings|holding|group)\b\.?")


def name_key(s: str) -> str:
    """社名の比べ方 (大文字小文字・記号・Inc/Corp・末尾の州コード /DE/ のちがいは同じ社名とみなす)"""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[/\\]\s*[a-z]{2,3}\s*[/\\]?\s*$", "", s)
    return re.sub(r"[^a-z0-9]", "", _NAME_NOISE.sub(" ", s))


def name_at_filing(cik: int, filing_date: str) -> tuple[str | None, str | None]:
    """→ (10-K を出した時の社名, 現在の社名)。SEC の社名の履歴 (submissions の formerNames) から決める。
    提出の後に社名が変わった会社 (社名変更・SPAC との合併・逆さ合併) は、10-K の中身が今の社名と合わない
    (Agility Robotics の最新の 10-K は合併前の Churchill Capital Corp XI が出したもの。2026-12-19: 116 社)。
    変わっていなければ (None, 現在の社名)"""
    p = SUBMISSIONS / f"CIK{int(cik):010d}.json"
    if not p.exists() or not filing_date:
        return None, None
    j = json.loads(p.read_text(encoding="utf-8"))
    cur = j.get("name") or ""
    former = [(str(f.get("from") or "")[:10], str(f.get("to") or "")[:10], f.get("name") or "") for f in j.get("formerNames") or []]
    at = next((n for f0, t0, n in former if f0 and f0 <= filing_date and (not t0 or filing_date < t0)), None)
    if at is None:   # 期間のすき間: 提出日より後に終わった旧社名のうち最も早く終わったもの
        later = sorted((t0, n) for f0, t0, n in former if t0 and filing_date < t0)
        at = later[0][1] if later else None
    if at and name_key(at) != name_key(cur):
        return at, cur
    return None, cur
# 「該当なし」だけの章 (信託・小規模会社)。リスクの章がこれなら材料なしとして扱う
_NOT_APPLICABLE = re.compile(r"^\W*(?:not\s+(?:applicable|required)|none\b|n/a\b|omitted|smaller reporting compan(?:y|ies) (?:are|is) not required"
                             r"|(?:as|we are) a smaller reporting company[^.]{0,120}not required|the (?:company|registrant) is not required)", re.I)


def clean(s: str) -> str:
    s = s.replace("\xa0", " ").replace("​", "")
    s = re.sub(r"[ \t]*\n[ \t]*", "\n", s)
    s = re.sub(r"\n\d{1,3}\n", "\n", s)             # ページ番号だけの行
    s = re.sub(r"\n(?:Table of Contents|Index)\n", "\n", s, flags=re.I)
    s = re.sub(r"\n{2,}", "\n", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def head(s: str, n: int) -> str:
    """先頭 n 文字。文の終わりで切る"""
    if len(s) <= n:
        return s
    cut = s[:n]
    m = max(cut.rfind(". "), cut.rfind(".\n"))
    return cut[:m + 1] if m > n * 0.6 else cut


def risk_excerpt(risk: str, n: int) -> str:
    """リスクの章は長い (数万〜20万字) ので、先頭だけだと最初の2〜3件に偏る。
    各リスクの見出し (1文の短い行 + その後ろに長い説明の段落) を章の全体から拾って並べる。
    見出しが拾えない書式 (行が途中で折られている等) は先頭 n 文字"""
    lines = [l.strip() for l in risk.split("\n") if l.strip()]
    heads = []
    for i, l in enumerate(lines[:-1]):
        if l[0] in "•●-–·*" or not l[0].isupper():
            continue
        if 40 <= len(l) <= 350 and l.endswith(".") and len(lines[i + 1]) >= 250:
            heads.append("- " + l)
        elif 8 <= len(l) <= 70 and not l.endswith(".") and re.search(r"\bRisks?\b", l) and "|" not in l:
            heads.append(f"[{l}]")
    if sum(1 for h in heads if h.startswith("- ")) < 8:
        return head(risk, n)
    intro = head(risk, 700)
    body = "\n".join(heads)
    return (intro + "\n(以下は章全体から拾った各リスクの見出し)\n" + body)[:n]


def latest_10k(ticker: str) -> tuple[dict, Path] | None:
    for d in config.FILING_DIR.glob(f"{ticker}_*"):
        if d.is_dir() and d.name.split("_", 1)[0] == ticker:
            metas = sorted(d.glob("*_10K_meta.json"))
            if metas:
                m = json.loads(metas[-1].read_text(encoding="utf-8"))
                p = d / f"{m['fiscalYear']}_10K.txt"
                if p.exists():
                    return m, p
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="10-K の事業・リスクの章を作業用ファイルに抜き出す")
    ap.add_argument("--tickers", help="カンマ区切り (既定: 掲載企業すべて)")
    ap.add_argument("--redo", action="store_true", help="既にまとめがあっても出し直す")
    ap.add_argument("--report", help="結果 (出した・既にある・章が無い) を JSON で書く")
    args = ap.parse_args()
    recs = json.loads(UNIVERSE.read_text(encoding="utf-8"))["included"]
    if args.tickers:
        want = {t.strip().upper() for t in args.tickers.split(",")}
        recs = [r for r in recs if r["ticker"] in want]
    (WORK / "in").mkdir(parents=True, exist_ok=True)
    (WORK / "out").mkdir(parents=True, exist_ok=True)
    res = {"todo": [], "have": [], "no_10k": [], "no_business": [], "renamed": []}
    for r in recs:
        t = r["ticker"]
        hit = latest_10k(t)
        if not hit:
            res["no_10k"].append(t)
            continue
        meta, path = hit
        cid = f"{t}_FY{meta['fiscalYear']}"
        filed_as, current = name_at_filing(meta.get("cik") or r.get("cik"), meta.get("filingDate") or "")
        current = current if filed_as else None   # 社名が変わっていない会社は None
        done = OUT / f"{cid}.json"
        if done.exists() and not args.redo:
            try:
                old = json.loads(done.read_text(encoding="utf-8"))
                if old.get("accession") == meta.get("accessionNumber") and old.get("currentName") == current:
                    res["have"].append(cid)
                    continue
            except Exception:  # noqa: BLE001  壊れていたら作り直す
                pass
        sec = split_business_risk(path.read_text(encoding="utf-8", errors="replace"))
        biz = drop_forward_looking(clean(sec["business"] or ""))
        if len(biz) < 1500 or _NOT_APPLICABLE.search(biz[:200]):
            res["no_business"].append(cid)
            continue
        risk = clean(sec["risk"] or "")
        if len(risk) < 600 or _NOT_APPLICABLE.search(risk[:300]) or (
                len(risk) < 1500 and re.search(r"not\s+(?:a\s+)?(?:required|applicable)", risk, re.I)):
            risk = ""   # 「小規模会社は記載不要」だけの章 (Optical Cable は 690 字)
        # 社名が提出後に変わった会社は、10-K を出した時の社名で書く (currentName に今の社名)
        item = {"id": cid, "ticker": t, "companyName": filed_as or meta.get("companyName") or r.get("name"),
                "industry": r.get("sicDescription") or "", "fiscalYear": meta["fiscalYear"],
                "periodEnd": meta.get("reportDate"), "accession": meta.get("accessionNumber"),
                "business": head(biz, BUSINESS_CHARS), "riskFactors": risk_excerpt(risk, RISK_CHARS) if risk else None}
        if filed_as:
            item["currentName"] = current
        (WORK / "in" / f"{cid}.json").write_text(json.dumps(item, ensure_ascii=False, indent=1), encoding="utf-8")
        wrap = lambda s: "\n".join(textwrap.fill(p, 180) for p in s.split("\n"))  # noqa: E731
        (WORK / "in" / f"{cid}.txt").write_text(
            f"ID: {cid}\nCOMPANY: {item['companyName']}\nINDUSTRY (SIC): {item['industry']}\n"
            + (f"NOTE: この 10-K は「{filed_as}」の名前で提出された。その後、社名が「{current}」に変わっている。"
               f"文中の会社名は 10-K の名前 ({filed_as}) を使い、今の社名は書かない (2つの名前の関係を推測して書かない)。\n" if filed_as else "")
            + "\n"
            f"=== BUSINESS (10-K Item 1 の先頭) ===\n{wrap(item['business'])}\n\n"
            f"=== RISK FACTORS (10-K Item 1A の先頭) ===\n{wrap(item['riskFactors']) if item['riskFactors'] else 'NONE'}\n",
            encoding="utf-8")
        res["todo"].append(cid)
        if filed_as:
            res["renamed"].append(cid)
    print({k: len(v) for k, v in res.items()})
    (WORK / "todo.txt").write_text("\n".join(res["todo"]) + "\n", encoding="utf-8")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

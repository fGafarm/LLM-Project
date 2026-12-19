"""旧 LLM 分析 (output/{ticker}_FY{year}.json) の事業内容・リスクに出てくる数字を機械で確かめる。

背景: 2026-03 の分析は、年度を取り違えた store の数字を渡して作られていた (503社中486社)。
数字の分析の欄はサイトから外したが、事業内容・リスクの文にも金額や割合が混ざる。
そこで「その年度の 10-K の本文に実際に書いてある数字か」「別の年度の決算値ではないか」を確かめ、
確かめられなかった数字を edgar_data/us_report_text_check.json に書く。
サイトの生成 (StockFlow/scripts/generate_us_tw_companies.py) は、その数字を含む文を出さない。

確かめ方:
  金額 ($6.5B 等)  … 10-K の本文に、桁 (ドル・千ドル・百万ドル・billion) を変えて丸めが合う数字があること。
                     さらに、今の store でその年度の決算値に合わず、別の年度の決算値に合うものは落とす。
  割合 (47% 等)    … 10-K の本文に同じ「47%」「47 percent」があること。
  10-K の本文が手元に無い会社は、数字をすべて「確かめられない」とする。

訳文 (output/ja/) は数字の表記を変えない決まりなので、英語の原文で確かめた結果がそのまま使える。

usage: verify_report_text.py [--tickers AAPL,MSFT]
"""
import argparse
import bisect
import json
import re
from pathlib import Path

US_DIR = Path(__file__).resolve().parent
SRC = US_DIR / "output"
TENK = US_DIR / "edgar_data" / "10-K"
STORE = US_DIR / "us_xbrl_store"
OUT = US_DIR / "edgar_data" / "us_report_text_check.json"

NUMTOK = re.compile(r"\d[\d,]*(?:\.\d+)?")
MONEY = re.compile(r"\$\s?-?(\d[\d,]*(?:\.\d+)?)\s?(bn|billion|million|thousand|trillion|B|M|K|T)?(?![A-Za-z])", re.I)
PCT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s?(?:%|percent)", re.I)
SCALE = {"b": 1e9, "bn": 1e9, "billion": 1e9, "m": 1e6, "million": 1e6, "k": 1e3, "thousand": 1e3,
         "t": 1e12, "trillion": 1e12, "": 1.0}


def company_dir(base: Path, ticker: str) -> Path | None:
    for pat in (f"{ticker}_*", f"{ticker.replace('.', '-')}_*"):
        hit = sorted(base.glob(pat))
        if hit:
            return hit[0]
    return None


def text_numbers(text: str) -> list[float]:
    vals = set()
    for m in NUMTOK.finditer(text):
        try:
            vals.add(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return sorted(vals)


def has_between(vals: list[float], lo: float, hi: float) -> bool:
    i = bisect.bisect_left(vals, lo)
    return i < len(vals) and vals[i] <= hi


def money_range(num: str, unit: str | None) -> tuple[float, float]:
    """'$6.5B' → 6.45e9〜6.55e9 (書かれた桁の丸めの幅)"""
    v = float(num.replace(",", ""))
    dec = len(num.split(".")[1]) if "." in num else 0
    half = 0.5 * 10 ** (-dec)
    sc = SCALE[(unit or "").lower()]
    return (v - half) * sc, (v + half) * sc


def store_values(ticker: str) -> dict[int, list[float]]:
    """今の store の年次の値 (年度 → 絶対値の並び)。100万ドル未満と、比率・株数などの小さい値は使わない"""
    d = company_dir(STORE, ticker)
    out: dict[int, list[float]] = {}
    if not d:
        return out
    for p in d.glob("*.json"):
        if not p.stem.isdigit():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        data = raw.get("data", raw)
        out[int(p.stem)] = sorted({abs(float(v)) for k, v in data.items()
                                   if isinstance(v, (int, float)) and not isinstance(v, bool)
                                   and not k.startswith("_") and abs(v) >= 1e6})
    return out


def check_one(path: Path) -> dict | None:
    ticker, year = path.stem.rsplit("_FY", 1)
    year = int(year)
    rep = (json.loads(path.read_text(encoding="utf-8")).get("report") or {})
    parts = [rep.get("businessOverview") or ""] + [r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
                                                   for r in (rep.get("risks") or [])]
    body = "\n".join(p for p in parts if p)
    if not body:
        return None
    cdir = company_dir(TENK, ticker)
    tpath = cdir / f"{year}_10K.txt" if cdir else None
    text = tpath.read_text(encoding="utf-8", errors="ignore") if tpath and tpath.exists() else None
    vals = text_numbers(text) if text else []
    squeezed = re.sub(r"\s+", "", text.lower()) if text else ""
    store = store_values(ticker)
    bad_money, bad_pct, why = set(), set(), {}
    n_money = n_pct = 0
    for m in MONEY.finditer(body):
        n_money += 1
        num = m.group(1).replace(",", "")
        lo, hi = money_range(m.group(1), m.group(2))
        in_text = bool(text) and any(has_between(vals, lo / s - 1e-9, hi / s + 1e-9) for s in (1, 1e3, 1e6, 1e9))
        this_year = has_between(store.get(year, []), lo, hi)
        other_year = [y for y, v in store.items() if y != year and has_between(v, lo, hi)]
        if not in_text:
            bad_money.add(num)
            why[m.group(0)] = "10-K の本文に無い"
        elif other_year and not this_year:
            bad_money.add(num)
            why[m.group(0)] = f"{year}年度でなく {min(other_year)}年度などの決算値と一致"
    for m in PCT.finditer(body):
        n_pct += 1
        num = m.group(1).replace(",", "")
        if not (text and (f"{num}%" in squeezed or f"{num}percent" in squeezed)):
            bad_pct.add(num)
            why[m.group(0)] = "10-K の本文に無い"
    return {"has10K": text is not None, "money": n_money, "pct": n_pct,
            "badMoney": sorted(bad_money), "badPct": sorted(bad_pct), "why": why}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", default="")
    args = ap.parse_args()
    only = {t.strip().upper() for t in args.tickers.split(",") if t.strip()}
    result = json.loads(OUT.read_text(encoding="utf-8")) if (only and OUT.exists()) else {}
    n = no_text = tokens = bad = 0
    for p in sorted(SRC.glob("*_FY*.json")):
        if only and p.stem.rsplit("_FY", 1)[0] not in only:
            continue
        r = check_one(p)
        if r is None:
            continue
        result[p.stem] = r
        n += 1
        no_text += not r["has10K"]
        tokens += r["money"] + r["pct"]
        bad += len(r["badMoney"]) + len(r["badPct"])
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{n} 社を確認 / 10-K の本文が無い {no_text} 社 / 数字 {tokens} 個のうち確かめられない {bad} 個 → {OUT}")


if __name__ == "__main__":
    main()

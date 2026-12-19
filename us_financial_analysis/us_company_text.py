"""
【役割】最新の 10-K 本文から従業員数、別紙 21 から子会社一覧、companyfacts の表紙情報 (浮動株時価・発行済株式数) を読む
        → edgar_data/us_company_text.json
【呼び出し元】手動 (fetch_latest_10k.py の後)。StockFlow/scripts/generate_us_tw_companies.py が読む
【状態】2026-12-17 新規。一覧: us_financial_analysis/README.md

従業員数: 「As of 〈日付〉, we had approximately 166,000 employees」型の文だけを採る。
  - 主語は we / the Company 等 / その会社の社名 だけ (子会社や事業部の人数を拾わない: Apollo の Athene、Brown & Brown の Retail 部門)
  - 「As of 〈日付〉」か Human Capital の節の中にある文だけ (本文の途中の別の数字を拾わない)
  - 原文の一文を一緒に残し、サイトにも出す (読み違いを読者が確かめられるように)
  取れない会社は出さない (推測で埋めない)。
子会社: 別紙 21 (Subsidiaries of the Registrant) の「社名 + 設立地」。読み方は parse_ex21 の説明。

Usage:
    python us_company_text.py                 # 全社 → edgar_data/us_company_text.json
    python us_company_text.py --tickers AAPL --show
"""
import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402

UNIVERSE = config.EDGAR_DATA_DIR / "us_universe.json"
OUT = config.EDGAR_DATA_DIR / "us_company_text.json"

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}
NUM = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?\s*(?:million|thousand)|\d{2,7})"
APPROX = r"(approximately|about|around|roughly|nearly|almost|over|more than|in excess of)?"
VERB = (r"(?:had|has|have|employed|employs|employ|had a (?:total )?workforce of|has a (?:total )?workforce of|"
        r"(?:is|was) a (?:global |total )?workforce of|"
        r"had a (?:total )?headcount of|workforce (?:consisted|was comprised) of|total headcount was|headcount was)")
KIND = (r"(?:full[- ]time(?: and part[- ]time)?\s+|total\s+|global\s+|full[- ]time equivalent\s+|"
        r"regular\s+|permanent\s+)?(employees|associates|team members|people|colleagues|teammates|workers)")
DATE = r"((?:As of|At) (?:the end of (?:our )?fiscal (?:year )?\d{4}|[A-Z][a-z]+ \d{1,2},? \d{4}),?\s+)"
BAD_SUBJ = re.compile(r"segment|subsidiar|division|business|unit|operations|facility|plant|joint venture", re.I)


def _subject(name: str) -> str:
    first = re.split(r"[\s,]+", (name or "").strip())[0]
    first = re.escape(first) if len(first) >= 3 and first.lower() not in ("the", "first", "american", "united") else None
    alts = [r"[Ww]e", r"[Oo]ur [Cc]ompany", r"[Tt]he [Cc]ompany", r"[Tt]he [Cc]orporation", r"[Tt]he [Gg]roup",
            r"[Tt]he [Bb]ank", r"[Tt]he [Ff]irm", r"[Tt]he [Pp]artnership", r"[Tt]he [Tt]rust", r"[Tt]he [Rr]egistrant"]
    if first:
        alts.append(first + r"[A-Za-z]*(?:\s+[A-Z][A-Za-z.&]*){0,2}")
    return "(?:" + "|".join(alts) + ")"


def _to_int(s: str) -> int | None:
    s = s.lower().replace(",", "").strip()
    m = re.match(r"([\d.]+)\s*(million|thousand)?", s)
    if not m:
        return None
    v = float(m.group(1)) * {"million": 1e6, "thousand": 1e3}.get(m.group(2) or "", 1)
    return int(round(v))


def _date_ja(s: str | None) -> str | None:
    if not s:
        return None
    m = re.search(r"([A-Z][a-z]+) (\d{1,2}),? (\d{4})", s)
    if m and m.group(1).lower() in MONTHS:
        return f"{m.group(3)}年{MONTHS[m.group(1).lower()]}月{int(m.group(2))}日"
    m = re.search(r"fiscal (?:year )?(\d{4})", s)
    return f"{m.group(1)}年度末" if m else None


# 数字のあとが「in 〈部署・地域〉」なら一部の人数 (Zoetis「1,600 employees in our global R&D operations」・
# GE Vernova「1,800 employees in Quality ... roles」・「19,000 employees in the U.S.」)。「in 36 countries」は全体なので残す
_PART_AFTER = re.compile(r"^\s*(?:in|at|within|outside|located|based|dedicated|engaged|working|who work|focused|devoted|across our [a-z]+ (?:segment|business))\b", re.I)
_WHOLE_AFTER = re.compile(r"^\s*(?:in|across) (?:over |more than |approximately |about )?\d+ (?:countries|nations|states|locations|offices)", re.I)


def extract_employees(text: str, name: str) -> dict | None:
    """候補の文 (主語が会社自身・日付つきか Human Capital の節) のうち最も大きい人数を採る。
    全体の人数は部署・地域別の人数より必ず大きいので、一部の人数を拾っても全体があれば全体が勝つ"""
    t = re.sub(r"\s+", " ", text)[:600000]
    subj = _subject(name)
    pat = re.compile(DATE + "?" + r"(" + subj + r")(?:,? (?:together with|and|including) (?:its|our) (?:consolidated )?subsidiaries,?)?\s+"
                     + VERB + r"\s+(?:a total of\s+)?" + APPROX + r"\s*" + NUM + r"\s+" + KIND)
    low = t.lower()
    hc = [m.start() for m in re.finditer(r"human capital", low)]
    cands = []
    for m in pat.finditer(t):
        if BAD_SUBJ.search(m.group(2)):
            continue
        after = t[m.end():m.end() + 60]
        if _PART_AFTER.match(after) and not _WHOLE_AFTER.match(after):
            continue
        # 「people」は employ と組む時だけ (「we have 10 million people ...」の利用者数などを拾わない)
        if m.group(5).lower() == "people" and "employ" not in m.group(0).lower():
            continue
        v = _to_int(m.group(4))
        if not v or v < 3 or v > 3_000_000:
            continue
        in_hc = any(0 <= m.start() - h <= 12000 for h in hc)
        if not (m.group(1) or in_hc):
            continue
        cands.append((v, m))
    if not cands:
        return None
    v, m = max(cands, key=lambda x: x[0])
    q = (m.group(3) or "").lower()
    approx = "約" if q in ("approximately", "about", "around", "roughly", "nearly", "almost") else (
        "超" if q in ("over", "more than", "in excess of") else None)
    out = {"count": v, "sentence": m.group(0).strip()[:220]}
    if approx:
        out["approx"] = approx
    d = _date_ja(m.group(1))
    if d:
        out["asOf"] = d
    return out


def cover_facts(ciks: list[int]) -> dict:
    """companyfacts の dei (10-K・10-Q の表紙) から最新の浮動株時価と発行済株式数。
    浮動株時価 = 第2四半期末時点の、役員・大株主以外が持つ株の時価 (10-K の表紙に書く義務がある)。株価が無いので会社の大きさの目安。
    株式の種類が複数ある会社 (GOOGL/GOOG 等) は種類別の値が companyfacts に入らない (次元つきの値は除かれる) ので出ないことがある"""
    out = {}
    for key, tag in (("publicFloat", "EntityPublicFloat"), ("sharesOutstanding", "EntityCommonStockSharesOutstanding")):
        best = None
        for cik in ciks:
            p = config.COMPANYFACTS_DIR / f"CIK{cik:010d}.json"
            if not p.exists():
                continue
            facts = json.loads(p.read_text(encoding="utf-8")).get("facts", {}).get("dei", {})
            for unit_vals in (facts.get(tag, {}).get("units") or {}).values():
                for x in unit_vals:
                    if x.get("val") is None or not x.get("end"):
                        continue
                    k = (x["end"], x.get("filed", ""))
                    if best is None or k > best[0]:
                        best = (k, x)
        if best and best[1]["val"] > 0:
            x = best[1]
            out[key] = {"value": x["val"], "asOf": x["end"], "form": x.get("form", ""), "filed": x.get("filed", "")}
    return out


_US_STATES = ["Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware",
              "District of Columbia", "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas",
              "Kentucky", "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi",
              "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey", "New Mexico", "New York",
              "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island",
              "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia", "Washington",
              "West Virginia", "Wisconsin", "Wyoming", "Puerto Rico"]
_COUNTRIES = ["Argentina", "Australia", "Austria", "Bahamas", "Barbados", "Belgium", "Bermuda", "Brazil",
              "British Virgin Islands", "Bulgaria", "Canada", "Cayman Islands", "Chile", "China", "Colombia",
              "Costa Rica", "Croatia", "Cyprus", "Czech Republic", "Denmark", "Egypt", "England", "England and Wales",
              "Estonia", "Finland", "France", "Germany", "Gibraltar", "Greece", "Guernsey", "Hong Kong", "Hungary",
              "India", "Indonesia", "Ireland", "Isle of Man", "Israel", "Italy", "Japan", "Jersey", "Kenya", "Korea",
              "Latvia", "Lithuania", "Luxembourg", "Macau", "Malaysia", "Malta", "Marshall Islands", "Mauritius",
              "Mexico", "Morocco", "Netherlands", "New Zealand", "Nigeria", "Norway", "Pakistan", "Panama", "Peru",
              "Philippines", "Poland", "Portugal", "Qatar", "Romania", "Russia", "Saudi Arabia", "Scotland",
              "Serbia", "Singapore", "Slovakia", "Slovenia", "South Africa", "South Korea", "Spain", "Sweden",
              "Switzerland", "Taiwan", "Thailand", "Turkey", "United Arab Emirates", "UAE", "United Kingdom", "U.K.",
              "UK", "Ukraine", "Uruguay", "Vietnam", "Wales", "Northern Ireland"]
_PLACE_RE = re.compile(r"(?:,\s*|\s{2,}|\s+[-–—]\s+|\.{3,}\s*|\s+)\(?(" + "|".join(
    re.escape(x) for x in sorted(_US_STATES + _COUNTRIES, key=len, reverse=True)) + r")\)?\s*$")
_HEADER = re.compile(r"^(name|names?|subsidiar(y|ies)|entity|legal name|legal entity|company|jurisdiction|state|country|"
                     r"percent|ownership|exhibit|list of|as of|incorporation|organization|place of|domicile|"
                     r"significant subsidiaries|the following)\b", re.I)
_PLACE_ANY = re.compile(r"\b(" + "|".join(re.escape(x) for x in sorted(_US_STATES + _COUNTRIES + [
    "USA", "U.S.A.", "United States", "U.S.", "Bermuda", "Curacao", "Channel Islands", "Ontario", "Quebec",
    "British Columbia", "Alberta", "Nova Scotia", "Labuan"], key=len, reverse=True)) + r")\b")
_ZW = re.compile("[\u200b\u200c\u200d\u2060\ufeff\xa0]")


def _pick_location(cells: list[str]) -> str:
    """社名の後ろのセルから設立地を選ぶ。州名・国名を含むセルを優先し、無ければ文字だけの短いセル。
    納税者番号 (87-1304253)・設立日 (11/18/1967)・持分 (100%) は設立地ではない"""
    for c in cells:
        if _PLACE_ANY.search(c):
            return c
    for c in cells:
        if re.search(r"[A-Za-z]", c) and not re.search(r"\d", c) and len(c) <= 40 and not _HEADER.match(c):
            return c
    return ""


class _Cells(HTMLParser):
    """表の行 → セルの文字列のリスト。表の外の段落も1行1セルで残す (表を使わない別紙のため)"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.cur, self.cell, self.in_td = [], None, [], False

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "tr":
            self.cur = []
        elif t in ("td", "th"):
            self.in_td, self.cell = True, []
        elif t in ("p", "div", "br", "li") and self.cur is None:
            self._flush_para()

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("td", "th") and self.cur is not None:
            self.cur.append(" ".join("".join(self.cell).split()))
            self.in_td = False
        elif t == "tr" and self.cur is not None:
            if any(self.cur):
                self.rows.append(("tr", [c for c in self.cur]))
            self.cur = None
        elif t in ("p", "div", "li") and self.cur is None:
            self._flush_para()

    def _flush_para(self):
        txt = " ".join("".join(self.cell).split()) if not self.in_td else ""
        if txt:
            self.rows.append(("p", [txt]))
        if not self.in_td:
            self.cell = []

    def handle_data(self, data):
        self.cell.append(data)


def parse_ex21(raw: str) -> list[dict]:
    """別紙 21 (子会社一覧) → [{name, location}]。
    表なら 1行 = 1社 (最初の空でないセルが社名、次の空でないセルが設立地)。表でなければ 1段落 = 1社で、
    末尾の州名・国名 (「, Delaware」「(Cayman Islands)」等) を設立地として切り出す。見出し・注記の行は捨てる"""
    if "<" in raw[:2000]:
        cp = _Cells()
        try:
            cp.feed(raw)
            cp._flush_para()
        except Exception:  # noqa: BLE001
            return []
        rows = cp.rows
    else:
        rows = [("p", [ln.strip()]) for ln in raw.splitlines() if ln.strip()]
    out, seen = [], set()
    n_tr = sum(1 for k, _ in rows if k == "tr")
    # 「1.Acme LLC」のように番号と社名がくっついた一覧か (行の4割以上が 数字+ピリオド で始まる時だけ番号とみなす)
    firsts = [c[0].strip() for _, c in rows if c and c[0].strip()]
    numbered = bool(firsts) and sum(1 for x in firsts if re.match(r"\d{1,3}\.\S", x)) >= 0.4 * len(firsts)
    for kind, cells in rows:
        if n_tr >= 3 and kind == "p":
            continue  # 表で書かれた別紙の段落は見出し・注記
        cells = [_ZW.sub(" ", c).strip() for c in cells]
        cells = [c for c in cells if c and c not in ("%", "$")]
        if not cells:
            continue
        name, loc = cells[0], _pick_location(cells[1:])
        if kind == "p" or not loc:
            m = _PLACE_RE.search(name)
            if m:
                loc = m.group(1)
                name = name[:m.start()].rstrip(" ,.-–—(")
        # 箇条書きの番号・記号だけ落とす (「1. 」「(2) 」「• 」)。「4-D Information Management」の 4-D は社名の一部
        name = re.sub(r"^(?:\(?\d{1,3}[.)]\s+|\(?[ivxlcdm]{1,7}[.)]\s*|[•*·▪]\s*|[-–—]\s+)", "", name).strip(" ,;:*")
        if numbered:
            name = re.sub(r"^\d{1,3}\.(?=\S)", "", name)
        # 「Acme LLC, a Delaware limited liability company ...」「Acme Ltd (organized under the laws of Japan)」→ 社名と設立地に分ける
        name = re.sub(r"^[a-z]\.(?=[A-Z])", "", name)   # 「a.Murphy ...」の a. は箇条書きの記号
        m = re.search(r",?\s+\(?(?:an?\s+[A-Za-z][A-Za-z. ]{2,40}?\s+(?:limited|corporation|company|partnership|llc|trust|bank)"
                      r"|(?:organized|incorporated|formed|existing)\s+(?:under|in)\b)", name)
        if m:
            tail = name[m.start():]
            name = name[:m.start()].strip(" ,;(")
            if not loc:
                pm = _PLACE_ANY.search(tail)
                loc = pm.group(1) if pm else ""
        if re.fullmatch(r"[\d.,%\s]+", loc or ""):
            loc = ""
        if len(name) < 3 or len(name) > 90 or len(name.split()) > 12 or _HEADER.match(name) or name.endswith(":"):
            continue
        if re.search(r"(?i)\bfollowing\b|wholly[- ]owns|\bsee (?:company|note)\b|\bowned by\b", name):
            continue  # 説明の文
        if loc.strip().lower() == name.strip().lower():
            loc = ""
        if len(re.findall(r"\b(?:LLC|L\.L\.C\.|Inc\.?|Ltd\.?|Corp\.?|GmbH|B\.V\.)(?=\s|,|$)", name)) >= 3:
            continue  # 複数の会社が1行につながっている (表の読み違い)
        if not re.search(r"[A-Za-z]", name) or re.search(r"(?i)subsidiaries of|registrant|\bpage\b|jurisdiction", name):
            continue
        if re.search(r"(?i)jurisdiction|incorporat|organiz", loc) and not _PLACE_ANY.search(loc):
            continue  # 見出しの行 (「Jurisdiction of Incorporation」等)
        if kind == "p" and not loc and not re.search(r"(?i)\b(inc|llc|l\.l\.c|ltd|limited|corp|corporation|co\.|company|"
                                                    r"lp|l\.p\.|plc|gmbh|s\.a\.|b\.v\.|n\.v\.|ag|pte|pty|trust|bank|holdings?)\b", name):
            continue  # 段落で設立地も会社の形も無いものは本文の文章
        key = (name.lower(), loc.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({"name": name, "location": loc})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="10-K 本文から従業員数、別紙 21 から子会社を読む")
    ap.add_argument("--tickers", help="カンマ区切り (既定: us_universe.json の全社)")
    ap.add_argument("--show", action="store_true", help="結果を表示するだけで書かない")
    args = ap.parse_args()
    recs = json.loads(UNIVERSE.read_text(encoding="utf-8"))["included"]
    if args.tickers:
        want = {t.strip().upper() for t in args.tickers.split(",")}
        recs = [r for r in recs if r["ticker"] in want]
    out, n_emp, n_sub = {}, 0, 0
    for r in recs:
        t = r["ticker"]
        rec = cover_facts([r["cik"]] + list(r.get("predecessorCiks", [])))
        dirs = [d for d in config.FILING_DIR.glob(f"{t}_*") if d.is_dir() and d.name.split("_", 1)[0] == t]
        if not dirs:
            if rec:
                out[t] = rec
            continue
        metas = sorted(dirs[0].glob("*_10K_meta.json"))
        if not metas:
            if rec:
                out[t] = rec
            continue
        meta = json.loads(metas[-1].read_text(encoding="utf-8"))
        fy = meta.get("fiscalYear")
        rec.update({"fiscalYear": fy, "accession": meta.get("accessionNumber")})
        body = dirs[0] / f"{fy}_10K.txt"
        if body.exists():
            emp = extract_employees(body.read_text(encoding="utf-8", errors="replace"), r.get("name") or meta.get("companyName") or "")
            if emp:
                emp["fiscalYear"] = fy
                rec["employees"] = emp
                n_emp += 1
        ex21 = next((dirs[0] / f"{fy}_EX21{suf}" for suf in (".htm", ".html", ".txt") if (dirs[0] / f"{fy}_EX21{suf}").exists()), None)
        if ex21:
            subs = parse_ex21(ex21.read_text(encoding="utf-8", errors="replace"))
            # 表の先頭に親会社 (提出会社自身) を書く別紙がある (AAR CORP.)
            own = re.sub(r"[^a-z0-9]", "", (r.get("name") or "").lower())
            subs = [x for x in subs if re.sub(r"[^a-z0-9]", "", x["name"].lower()) != own]
            # 検算: 設立地 (州・国) が読めた行が8割に満たない別紙は、表をきれいに読めていない → その会社の子会社は出さない
            located = sum(1 for x in subs if _PLACE_ANY.search(x["location"] or ""))
            rec["subsidiariesParsed"] = {"rows": len(subs), "withPlace": located}
            if not subs or located < 0.8 * len(subs):
                subs = []
            if subs:
                rec["subsidiaries"] = subs
                n_sub += 1
        out[t] = rec
        if args.show:
            print(t, json.dumps(rec, ensure_ascii=False)[:300])
    print(f"{len(recs)} 社 → 10-K あり {len(out)}・従業員数 {n_emp}・子会社 {n_sub}")
    if not args.show:
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=0), encoding="utf-8")
        print(f"→ {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

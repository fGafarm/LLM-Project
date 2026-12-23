#!/usr/bin/env python3
"""
【役割】検査を通った説明 (final/{code}.json) を、サイトの会社 JSON に足す形 (business) に直して書き出す。
        site/{code}.json = 会社 JSON の "business" キーに入れる中身 / site_quotes/{code}.json = 根拠の引用 (押した時だけ読む別ファイル)
【呼び出し元】手動 (check.py --all --apply の後)。まだ StockFlow のデータには入れていない (置き場は output/biz_explainer/)
【状態】2026-12-23 新規。形は表示側 (UI のセッション) と相談して決めたもの:
        - 数字は全部「数」(金額は円の整数、% は数)。当期/前期は revenue / revenuePrior の平たい形
        - 無い項目はキーごと出さない (null・空文字・空配列を入れない)
        - 引用 (quote) は会社 JSON に入れず、別ファイルに。会社 JSON には出どころの節の名前 (src) だけ
"""
from __future__ import annotations

import json
import re
import unicodedata
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check as C  # noqa: E402
import pack as P  # noqa: E402

FINAL = P.WORK / "final"
SITE = P.WORK / "site"
QUOTES = P.WORK / "site_quotes"
SRC_SHORT = {"事業の内容": "事業の内容", "経営方針、経営環境及び対処すべき課題等": "経営方針", "経営者による財政状態、経営成績及びキャッシュ・フローの状況の分析": "経営者による分析",
             "セグメント情報 (注記)": "セグメント情報", "収益の分解 (注記)": "収益の分解", "重要な契約等": "重要な契約", "研究開発活動": "研究開発活動",
             "設備投資等の概要": "設備投資の概要", "事業等のリスク": "事業等のリスク", "売上原価明細書 (提出会社の単体)": "売上原価明細書", "関係会社の状況": "関係会社の状況"}


def clean(o):
    """null・空文字・空配列・空の入れ物を落とす"""
    if isinstance(o, dict):
        d = {k: clean(v) for k, v in o.items()}
        return {k: v for k, v in d.items() if v not in (None, "", [], {})}
    if isinstance(o, list):
        return [x for x in (clean(v) for v in o) if x not in (None, "", [], {})]
    if isinstance(o, float) and o.is_integer() and abs(o) >= 1000:   # 金額は円の整数 (1169289000000.0 と出さない)
        return int(o)
    return o


def size_kind(name: str | None) -> str:
    """セグメントの大きさの物差し (呼び名は会社・年度で少しずつ違うので、種類にまとめる)"""
    n = name or ""
    if "総利益" in n or "粗利" in n:
        return "gross"
    if "外部" in n:
        return "ext"
    if "含む" in n:
        return "total"
    return n


class Quotes:
    """引用を別ファイルに集め、会社 JSON には出どころの節の名前だけ返す"""

    def __init__(self, pack: dict):
        self.sections = [(SRC_SHORT.get(t["title"], "決算説明資料" if t["title"].startswith("決算説明資料") else t["title"]), C.flat(t["text"]))
                         for t in pack["texts"]]
        self.items: dict[str, list[str]] = {}

    def src(self, key: str, quote) -> str | None:
        qs = [q for q in ([quote] if isinstance(quote, str) else quote or []) if q]
        if not qs:
            return None
        self.items[key] = qs
        names = []
        for q in qs:
            f = C.flat(q)
            n = next((name for name, body in self.sections if f in body), None)
            if n and n not in names:
                names.append(n)
        return "・".join(names) or None


def block(o: dict, key: str, q: Quotes) -> dict:
    out = {}
    if o.get("products"):
        out["products"] = o["products"]
    for k in ("customers", "position"):
        if o.get(k):
            e = {"text": o[k]["text"]}
            if o[k].get("basis") == "peers":
                e["src"] = "同じ業種の売上の順位"
            else:
                e["src"] = q.src(f"{key}.{k}", o[k].get("quote"))
            out[k] = e
    if o.get("strengths"):
        out["strengths"] = [{"text": s["text"], "src": q.src(f"{key}.strengths[{i}]", s.get("quote"))} for i, s in enumerate(o["strengths"])]
    return out


def driver(d: dict) -> dict:
    """「2,753万人」→ amount 27530000・unit 人 (表示用の文字 value も残す。台・人などは「万」のままのほうが読みやすいため)"""
    e = {"label": d["label"], "value": d["value"]}
    ps = C.phrases(d["value"])
    if len(ps) == 1:
        ph = ps[0]
        unit = re.match(r"\s*([^\s、。()（）\d]{1,6})", ph["suffix"] or "")
        e["amount"] = int(ph["value"]) if ph["value"] == int(ph["value"]) else ph["value"]
        if unit:
            e["unit"] = unit.group(1)
    if d.get("note"):
        e["note"] = d["note"]
    return e


# 地域の呼び名 → 世界のどこか (表示側の地図のマス 10 個)。会社ごとに切り方が違うので、言葉から機械で当てる
# JP 日本 / CN 中国 / EA 韓国・台湾など / SEA 東南アジア / IN インド・南アジア / OCE オセアニア / MEA 中東・アフリカ / EU 欧州 / NA 北米 / LATAM 中南米
_ALL_AREAS = ["JP", "CN", "EA", "SEA", "IN", "OCE", "MEA", "EU", "NA", "LATAM"]
_AREA_PATS = [   # 上から順に当て、当たった言葉は消してから次へ (「東南アジア」を「アジア」に二重に当てない)
    (r"海外|日本以外|日本を除く(全|地域)", [a for a in _ALL_AREAS if a != "JP"]),
    (r"EMEA|欧州・?中東・?アフリカ|欧阿中東", ["EU", "MEA"]),
    (r"アジア・?パシフィック|アジア太平洋|アジア・?オセアニア|アジア・?大洋州|APAC", ["CN", "EA", "SEA", "IN", "OCE"]),
    (r"米州|米大陸|北中米|南北アメリカ|アメリカス|アメリカズ|Americas", ["NA", "LATAM"]),
    (r"欧米|米欧", ["EU", "NA"]),
    (r"東南アジア|ASEAN|アセアン|タイ|インドネシア|ベトナム|シンガポール|マレーシア|フィリピン", ["SEA"]),
    (r"南アジア|南西アジア|インド", ["IN"]),
    (r"東アジア", ["CN", "EA"]),
    (r"グレーターチャイナ|中華圏|中国|香港", ["CN"]),
    (r"韓国|台湾", ["EA"]),
    (r"オセアニア|大洋州|豪州|オーストラリア|ニュージーランド", ["OCE"]),
    (r"中近東|中東|アフリカ", ["MEA"]),
    (r"中南米|南米|ラテンアメリカ|ブラジル", ["LATAM"]),
    (r"北米|米国|アメリカ|カナダ|メキシコ|USA|U\.S\.", ["NA"]),
    (r"欧州|ヨーロッパ|英国|ドイツ|フランス|イタリア|オランダ|スイス|ロシア|EU|Europe", ["EU"]),
    (r"アジア|Asia", ["CN", "EA", "SEA", "IN"]),
    (r"日本|国内|Japan", ["JP"]),
]


def areas_of(label: str) -> list[str]:
    """地域の呼び名が指す範囲。分からない呼び名・「その他」・消去は []"""
    t = unicodedata.normalize("NFKC", label or "")
    excl: list[str] = []
    m = re.search(r"[((]([^))]*)(を除く|除く|以外)[^))]*[))]", t)   # 「アジア (日本・中国を除く)」→ 除く分は範囲から引く
    if m:
        excl = _scan(m.group(1))
        t = t[:m.start()] + t[m.end():]
    else:
        m = re.match(r"(.+?)(を除く|以外の)(.+)", t)   # 「日本を除くアジア」
        if m:
            excl, t = _scan(m.group(1)), m.group(3)
    return [a for a in _scan(t) if a not in excl]


def _scan(t: str) -> list[str]:
    out: list[str] = []
    for pat, ar in _AREA_PATS:
        if re.search(pat, t):
            t = re.sub(pat, " ", t)
            out += [a for a in ar if a not in out]
    return [a for a in _ALL_AREAS if a in out]


def breakdown_kind(basis: str) -> str:
    """内訳の切り口: region (地域) / customer (顧客) / product (製品・事業) / type (収益の種類・売り方) / other"""
    b = unicodedata.normalize("NFKC", basis or "")
    if re.search(r"地域|所在地|仕向|国別|国内・海外|国内と海外|エリア", b):
        return "region"
    if re.search(r"顧客|得意先|相手先|販売先|取引先", b):
        return "customer"
    if re.search(r"製品|商品|サービス|品目|事業|部門|ブランド|機種|用途|分野", b):
        return "product"
    if re.search(r"種類|収入|収益|チャネル|販路|契約", b):
        return "type"
    return "other"


def to_site(f: dict, pack: dict) -> tuple[dict, dict]:
    q = Quotes(pack)
    s = pack["segments"]
    multi = s.get("nSeg", 0) >= 2
    rk = s.get("revKey")
    t = f.get("total", {})
    res = {
        "fy": f["fy"], "periodEnd": f["periodEnd"], "docId": f["docId"], "written": f["written"], "source": "有価証券報告書" + ("・決算説明資料" if "決算説明資料" in f.get("source", "") else ""),
        "headline": f["headline"], "summary": f["summary"],
        "points": f.get("points") or [x.strip() for x in re.findall(r"[^。]+。", f["summary"]) if x.strip()],   # 要点 3〜4 本 (書き手が書く)
        "revenueName": f["revenueName"],
        "revenue": t.get("revenue", {}).get("cur"), "revenuePrior": t.get("revenue", {}).get("pri"),
        "operatingIncome": t.get("operatingIncome", {}).get("cur"), "operatingIncomePrior": t.get("operatingIncome", {}).get("pri"),
        "ordinaryIncome": t.get("ordinaryIncome", {}).get("cur"), "ordinaryIncomePrior": t.get("ordinaryIncome", {}).get("pri"),
        "netIncome": t.get("netIncome", {}).get("cur"), "netIncomePrior": t.get("netIncome", {}).get("pri"),
    }
    names = [x["name"] for x in f["segments"]]
    regional = sum(bool(re.fullmatch(r"(日本|国内|海外|北米|米州|米国|欧州|アジア|中国|その他|アジア・オセアニア|東南アジア|オセアニア|中南米|南米|アメリカ|ヨーロッパ)(事業)?", n)) for n in names)
    res["segmentBasis"] = f.get("segmentBasis") or ("商品の柱" if not multi else "地域別" if regional >= max(2, len(names) - 1) else "事業別")
    if multi and f.get("reconciled", {}).get("revenue"):
        res["segmentRevenueName"] = f.get("segmentRevenueName")
        res["segmentProfitName"] = f.get("segmentProfitName")
        notes = []
        if rk == "gross":
            notes.append("この会社は事業ごとの売上を出していないため、大きさは売上総利益 (粗利) で比べている。")
        elif any("revenueTotal" in x for x in f["segments"]):
            notes.append("売上は外部の顧客への売上。利益率は、事業どうしの取引を含む売上で割った値。")
        if f["reconciled"]["revenue"] == "segmentTotal" or f["reconciled"].get("profit") == "segmentTotal":
            notes.append("事業ごとの数字は会社の管理上の数字で、損益計算書の数字とは別。")
        notes.append("売上の割合は、連結の売上に対する割合。" if f.get("shareBase") == "consolidated" else "売上の割合は、事業の合計に対する割合 (連結の売上とは別の物差し)。")
        if f.get("profitShareBase"):
            notes.append("利益の割合は、連結の利益に対する割合。" if f["profitShareBase"] == "consolidated" else "利益の割合は、事業の利益の合計 (全社費用などの調整の前) に対する割合。")
        res["segmentProfitShareBase"] = f.get("profitShareBase")
        notes.append("事業ごとの金額は有価証券報告書の XBRL から取り、合計が" + ("会社の出している事業の合計" if f["reconciled"]["revenue"] == "segmentTotal" else "連結の数字")
                     + "と合うことを確かめてある。")
        res["segmentShareBase"] = f.get("shareBase")
        res["segmentsNote"] = "".join(notes)
    segs = []
    for x in f["segments"]:
        e = {k: x[k] for k in ("name", "revenue", "revenuePrior", "revenueShare", "revenueTotal", "revenueTotalPrior", "profit", "profitPrior",
                               "margin", "profitShare", "assets", "depreciation", "capex", "assetIncrease", "rnd", "employees") if x.get(k) is not None}
        if x.get("business"):
            e["description"] = x["business"]
        e.update(block(x, f"segments[{x['name']}]", q))
        if x.get("numbers"):
            e["numbers"] = x["numbers"]
            src = q.src(f"segments[{x['name']}].numbers", x.get("numbersQuotes"))
            if src:
                e["numbersSrc"] = src
        if x.get("extras"):
            e["extras"] = x["extras"]
        if res.get("segmentBasis") == "地域別":   # セグメントが地域の会社 (デンソーなど) は、地図に載せる範囲を付ける
            e["areas"] = x["areas"] if isinstance(x.get("areas"), list) else areas_of(x["name"])
        segs.append(e)
    res["segments"] = segs
    if f.get("company"):
        res["company"] = block(f["company"], "company", q)
    if f.get("drivers"):
        res["drivers"] = [driver(d) for d in f["drivers"]]
    if f.get("structure"):
        res["structure"] = {"text": f["structure"]["text"], "src": q.src("structure", f["structure"].get("quotes"))}
    bds = []
    for i, b in enumerate(f.get("breakdowns") or []):
        u = {"百万円": 10**6, "千円": 10**3, "円": 1, "億円": 10**8}[b["unit"]]
        tot = sum(it["amount"] for it in b["items"])
        items = []
        for it in b["items"]:
            e = {"label": it["label"], "amount": int(round(it["amount"] * u)), "share": round(it["amount"] / tot * 100, 1) if tot else None}
            if it.get("amountPrior") is not None:
                e["amountPrior"] = int(round(it["amountPrior"] * u))
            if it.get("note"):
                e["note"] = it["note"]
            items.append(e)
        kind = breakdown_kind(b["basis"])
        if kind == "region":
            for e, it in zip(items, b["items"]):   # 書き手が有報の定義から書いた areas があればそれを使う (会社独自の区分)
                e["areas"] = it["areas"] if isinstance(it.get("areas"), list) else areas_of(e["label"])
        bd = {"basis": b["basis"], "kind": kind, "items": items, "note": "金額は有価証券報告書の表のまま。合計が連結の売上と合うことを確かめてある。"}
        if b.get("lead"):
            bd["lead"] = True
        bds.append(bd)
    if bds:
        res["breakdowns"] = bds
    lk = pack.get("links") or {}
    links = {}
    if lk.get("customers"):
        links["customers"] = [{"ticker": x.get("ticker"), "name": x["name"], "amount": x["amount"], "share": x["share"], "segment": x.get("segment")} for x in lk["customers"]]
    if lk.get("sellers"):
        links["sellers"] = [{"ticker": x["seller"], "name": x["sellerName"], "amount": x["amount"], "share": x["share"], "fy": int(x["periodEnd"][:4]), "periodEnd": x["periodEnd"]}
                            for x in lk["sellers"]]
        links["sellersNote"] = "各社の有価証券報告書の「主要な顧客」の表から集めた。文章で書いている会社は入っていない。割合は、その会社の売上に占める割合。"
    if links:
        res["links"] = links
    pe = pack.get("peers")
    if pe:
        res["peers"] = {"basis": f"{pe['sector']} {pe['count']}社", "rank": pe["rank"], "count": pe["count"],
                        "rows": [{"rank": r["rank"], "ticker": r["ticker"], "name": r["name"], "fy": r.get("year"), "revenue": r["revenue"],
                                  "operatingIncome": r.get("operatingIncome"), **({"self": True} if r["ticker"] == pack["code"] else {})} for r in pe["rows"]],
                        "note": "各社の最新の通期の数字。売上の大きい順。"}
    hp = P.WORK / "history" / f"{pack['code']}.json"
    if multi and hp.exists():   # 過去の有報から作ったセグメントの推移 (history.py)。事業名は年度でそろえていない
        hist = json.loads(hp.read_text(encoding="utf-8"))
        # 年度で物差しが変わる会社がある (三菱商事: 2019 は収益、今は売上総利益)。最新の年度と同じ物差しで続いている年度だけを出す
        last = hist[-1] if hist else {}
        run = []
        for h in reversed(hist):
            if size_kind(h.get("sizeName")) != size_kind(last.get("sizeName")) or h.get("profitBasis") != last.get("profitBasis"):
                break
            run.append(h)
        run.reverse()
        if len(run) >= 2:
            res["segmentHistory"] = [{"fy": h["fy"], "periodEnd": h["periodEnd"], "items": h["items"]} for h in run]
            res["segmentHistoryNote"] = f"大きさは{last.get('sizeName')}、利益は{f.get('segmentProfitName') or last.get('profitBasis') or 'セグメント利益'}。各年度の有価証券報告書の数字で、事業の区分が変わった年は名前がつながらない。"
    return clean(res), {"code": pack["code"], "docId": pack["docId"], "quotes": q.items}


def main() -> int:
    SITE.mkdir(parents=True, exist_ok=True)
    QUOTES.mkdir(parents=True, exist_ok=True)
    codes = sys.argv[1:] or sorted(p.stem for p in FINAL.glob("*.json"))
    n = 0
    sizes = []
    for code in codes:
        fp = FINAL / f"{code}.json"
        if not fp.exists():
            print(f"{code}: final が無い")
            continue
        f = json.loads(fp.read_text(encoding="utf-8"))
        pack = json.loads((P.IN / f"{code}.json").read_text(encoding="utf-8"))
        site, quotes = to_site(f, pack)
        body = json.dumps(site, ensure_ascii=False, separators=(",", ":"))
        (SITE / f"{code}.json").write_text(body, encoding="utf-8")
        (QUOTES / f"{code}.json").write_text(json.dumps(quotes, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        sizes.append(len(body.encode("utf-8")))
        n += 1
    if sizes:
        print(f"{n} 社 → {SITE} (1 社 平均 {sum(sizes) / len(sizes) / 1024:.1f} KB・最大 {max(sizes) / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

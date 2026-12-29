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
def peer_name(ticker: str, name: str) -> str:
    f = P.filed_name(ticker)
    return P.short_name(f) if f and P.short_name(f) != P.short_name(name) else name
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
    (r"(?<![東南西])アジア・?パシフィック|(?<![東南西])アジア太平洋|(?<![東南西])アジア・?オセアニア|(?<![東南西])アジア・?大洋州|APAC", ["CN", "SEA", "EA", "IN", "OCE"]),   # 「東南アジア・オセアニア」は東南アジアとオセアニアだけ
    (r"北・?中・?南米|北・南米|中北南米|北南米|米州|米大陸|南北アメリカ|アメリカス|アメリカズ|Americas", ["NA", "LATAM"]),   # 中黒入りの「北・中南米」(ミマキエンジニアリングのセグメント名。2026-12-25)
    (r"欧米|米欧", ["EU", "NA"]),
    (r"東南アジア|ASEAN|アセアン|タイ|インドネシア|ベトナム|シンガポール|マレーシア|フィリピン|カンボジア|ラオス|ミャンマー|ブルネイ", ["SEA"]),
    (r"南アジア|南西アジア|インド", ["IN"]),
    (r"東アジア", ["CN", "EA"]),
    (r"グレーターチャイナ|中華圏|中華人民共和国|中国|香港", ["CN"]),   # 「中華人民共和国」は「中国」の字を含まない (セイコーエプソン)
    (r"韓国|台湾", ["EA"]),
    (r"オセアニア|大洋州|豪州|オーストラリア|ニュージーランド|マーシャル諸島", ["OCE"]),   # 「マーシャル」だけだと「コマーシャル」に当たる (三菱地所)
    (r"中近東|中東|アフリカ|アラブ首長国連邦|サウジアラビア|ドバイ|UAE|リベリア", ["MEA"]),   # 中東の国の名前の行 (霞ヶ関キャピタルのアラブ首長国連邦。2026-12-24)。リベリアは船の売り先の国 (名村造船所・内海造船。2026-12-26)
    (r"中南米|南米|ラテンアメリカ|ブラジル|パナマ", ["LATAM"]),
    (r"北中米|北米|米国|アメリカ|カナダ|メキシコ|USA|U\.S\.", ["NA"]),   # 「北中米」は南米を含まないので、中南米のマスは塗らない (メキシコと同じ扱い)
    (r"欧州|ヨーロッパ|英国|イギリス|ドイツ|フランス|イタリア|オランダ|スイス|オーストリア|チェコ|アイルランド|EU|Europe", ["EU"]),   # 「ロシア/CIS」は 10 マスのどれでもないので当てない (欧州に当てると「欧州およびカナダ」のマスを奪う。武田)
    (r"アジア|Asia", ["CN", "SEA", "EA", "IN"]),   # 中国が別の行で抜けた時は東南アジアのマスが先頭になる (数字は先頭のマスに出る。韓国・台湾のマスに出ると、韓国・台湾だけの数字に読める。2026-12-25)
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
    base = _scan(t)
    kept = [a for a in base if a not in excl]
    # 引くと何も残らない時は、除いた国と同じマスに残りの国がいる (「北米 (米国除く)」のカナダ・メキシコ)。
    # 空にすると地図から金額が消えるので、マスはそのまま (マツダ 6,610億円・三菱製鋼。2026-12-24)
    return kept if kept or not base else base


def _scan(t: str) -> list[str]:
    """呼び名に出てくる順に並べる (「欧州・中近東」→ EU, MEA)。表示側は、何マスかにまたがる区分の数字を先頭のマスに書く"""
    hits: list[tuple[int, list[str]]] = []
    for pat, ar in _AREA_PATS:
        for m in re.finditer(pat, t):
            hits.append((m.start(), ar))
        t = re.sub(pat, lambda m: " " * len(m.group(0)), t)   # 当たった言葉は同じ長さの空白にして、位置をずらさない
    out: list[str] = []
    for _, ar in sorted(hits, key=lambda h: h[0]):
        out += [a for a in ar if a not in out]
    return out


def carve_areas(entries: list[dict], written: list[bool]) -> None:
    """同じ表に「アジア」と「中国」が別の行で並ぶ時、広い方 (アジア) から狭い方 (中国) の範囲を引く。
    引かないと、地図の同じマスを 2 つの行が取り合う。書き手が有報の定義から書いた範囲 (written) は変えない"""
    orig = [set(e.get("areas") or []) for e in entries]
    for i, e in enumerate(entries):
        if written[i] or not orig[i]:
            continue
        inner = set().union(*[o for j, o in enumerate(orig) if j != i and o and o < orig[i]] or [set()])
        if inner:
            e["areas"] = [a for a in e["areas"] if a not in inner]


def short_profit_name(name: str | None) -> str | None:
    """事業ごとの利益の呼び名を、棒や表の見出しに出せる短さにする (決まりはここ 1 か所)。
    有報の表の見出し「セグメント利益又はセグメント損失（コア営業利益）」→ 括弧の中の会社の呼び名「コア営業利益」、
    「セグメント利益又は損失（△）」→「セグメント損益」、「事業利益（△は損失）」→「事業利益」。当てはまらない名前はそのまま"""
    if not name:
        return name
    t = unicodedata.normalize("NFKC", name).strip()
    t = re.sub(r"\((?:△|△は損失|△損失|又は損失|または損失|損失)\)", "", t).strip()   # 符号の断り書きは名前ではない
    loss = lambda x: re.sub(r"^(.+?)(?:又は|または)(?:.*?)損失$", r"\1", x).strip()   # 「事業利益又は事業損失」→「事業利益」
    m = re.fullmatch(r"(セグメント(?:利益|損益)(?:(?:又は|または)(?:セグメント)?損失)?)\s*\((.+)\)", t)
    if m:
        return loss(m.group(2))
    if re.fullmatch(r"セグメント利益(?:又は|または)(?:セグメント)?損失", t):
        return "セグメント損益"
    if t != unicodedata.normalize("NFKC", name).strip():   # 断り書きだけ外した
        return loss(t)
    return name


def region_name(name: str) -> bool:
    """事業の名前が地域の呼び名だけで出来ているか (「日本・東アジア」「アジアパシフィック」「欧州事業」)。
    「国内食料品製造・販売」のように、地域の言葉が事業の名前に付いているだけの物は違う"""
    t = unicodedata.normalize("NFKC", name or "")
    u = t
    for pat, _ in _AREA_PATS:
        u = re.sub(pat, " ", u)
    return u != t and not re.sub(r"その他|事業|地域|及び|[・、,/\s()と]", "", u)


def regional_basis(names: list[str]) -> bool:
    """セグメントが地域で切ってある会社か (デンソー、アサヒ GHD など)。地図に載せるかどうかを決める。
    「その他」は数えない。地域でない事業が 1 つ混じるのは、地域が 3 つ以上ある時だけ認める (丸亀製麺・国内その他・海外事業 は事業別)"""
    simple = sum(bool(re.fullmatch(r"(日本|国内|海外|北米|米州|米国|欧州|アジア|中国|その他|アジア・オセアニア|東南アジア|オセアニア|中南米|南米|アメリカ|ヨーロッパ)(事業)?", n)) for n in names)
    if simple >= max(2, len(names) - 1):
        return True
    rest = [n for n in names if not re.fullmatch(r"その他(事業|地域)?", unicodedata.normalize("NFKC", n or ""))]
    reg = sum(region_name(n) for n in rest)
    return reg >= 2 and (len(rest) == reg or (len(rest) - reg == 1 and reg >= 3))


def breakdown_kind(basis: str) -> str:
    """内訳の切り口: region (地域) / customer (顧客) / product (製品・事業) / type (収益の種類・売り方) / other"""
    b = unicodedata.normalize("NFKC", basis or "")
    if re.search(r"地域|所在地|仕向|国別|国内・海外|国内と海外|(?<!ビジネス)エリア", b):   # 「ビジネスエリア別」(武田) は製品の領域
        return "region"
    if re.search(r"顧客|得意先|相手先|販売先|取引先", b):
        return "customer"
    if re.search(r"製品|商品|サービス|品目|事業|部門|ブランド|機種|用途|分野|領域|ビジネスエリア", b):
        return "product"
    if re.search(r"種類|収入|収益|チャネル|販路|契約", b):
        return "type"
    return "other"


HISTORY_DROPPED: list[str] = []   # 推移の最新年度がいまの事業の表と合わず、推移を出さなかった会社


def period_months(pack: dict) -> int | None:
    """当期が 12 か月でない (決算期の変更などの変則決算) 時に、その月数を返す。12 か月の時は None。
    変則決算の会社は、前期 (ふつう 12 か月) と当期を並べると期間の違う数字の比べになる (ヤーマン 8 か月・タイミー 6 か月・燦HD 17 か月)。
    画面の「前期比」に出さないよう、前期の数字を書き出さない。2026-12-29"""
    from datetime import date
    try:
        days = (date.fromisoformat(pack["periodEnd"]) - date.fromisoformat(pack["periodStart"])).days + 1
    except (KeyError, TypeError, ValueError):
        return None
    return None if 350 <= days <= 380 else max(1, round(days / 30.44))


_ODD_MONTHS = re.compile(r"([0-9０-９]{1,2}(?:[.．][0-9０-９])?)\s*(?:ヶ|か|カ|ケ|ヵ|箇)月")
_PRIOR_WORD = re.compile(r"前(?:連結)?(?:会計|事業)年度|前期|前年")


def prior_period_months(pack: dict) -> int | float | None:
    """前期だけが変則決算 (決算期の変更で 7 か月など) の時に、その月数を返す。当期は 12 か月なので period_months では分からない。
    有報の「経営者による分析」の 1 文に「変則決算」(または「◯ヶ月決算」) と前期を指す言葉があり、子会社の話でない時だけ拾う。
    多摩川 HD 7 か月・ツルハ 9.5 か月・ダイフク 9 か月・岡野バルブ 10 か月・PCI 6 か月・TENTIAL 7 か月など。
    明治 HD の「一部連結子会社の決算期変更による15カ月」は会社の前期が 12 か月なので拾わない。2026-12-30"""
    for t in pack.get("texts") or []:
        if not isinstance(t, dict) or "経営者" not in (t.get("title") or ""):
            continue
        for sent in re.split(r"。", t.get("text") or ""):
            if "子会社" in sent or not _PRIOR_WORD.search(sent):
                continue
            if "変則決算" not in sent and not re.search(r"(?:ヶ|か|カ|ケ|ヵ|箇)月決算", sent):
                continue
            m = _ODD_MONTHS.search(sent)
            if m:
                n = float(m.group(1).translate(str.maketrans("０１２３４５６７８９．", "0123456789.")))
                if n != 12:
                    return int(n) if n == int(n) else n
    return None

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
    odd = period_months(pack)
    podd = None if odd else prior_period_months(pack)
    if odd:
        res["periodMonths"] = odd
    if odd or podd:
        for k in ("revenuePrior", "operatingIncomePrior", "ordinaryIncomePrior", "netIncomePrior"):
            res.pop(k, None)
    names = [x["name"] for x in f["segments"]]
    res["segmentBasis"] = f.get("segmentBasis") or ("商品の柱" if not multi else "地域別" if regional_basis(names) else "事業別")
    if multi and f.get("reconciled", {}).get("revenue"):
        res["segmentRevenueName"] = f.get("segmentRevenueName")
        res["segmentProfitName"] = short_profit_name(f.get("segmentProfitName"))
        notes = []
        if rk == "gross":
            notes.append("この会社は事業ごとの売上を出していないため、大きさは売上総利益 (粗利) で比べている。")
        elif any("revenueTotal" in x for x in f["segments"]):
            notes.append("売上は外部の顧客への売上。利益率は、事業どうしの取引を含む売上で割った値。")
        if f["reconciled"]["revenue"] == "segmentTotal" or f["reconciled"].get("profit") == "segmentTotal":
            notes.append("事業ごとの数字は会社の管理上の数字で、損益計算書の数字とは別。")
        # 「非継続事業への振替」の行がある会社 (THK) は、事業ごとの数字が非継続事業の分を含み、連結の数字はその分を除いた物 (2026-12-24)
        disc = any(r.get("role") == "adj" and str(r.get("name", "")).startswith("非継続事業") for r in s.get("rows", []))
        if disc:
            notes.append("事業ごとの数字は非継続事業 (やめる・譲る事業) の分を含む。連結の数字はその分を除いた物なので、事業の合計は連結の売上より大きい。")
        notes.append("売上の割合は、連結の売上に対する割合。" if f.get("shareBase") == "consolidated" else "売上の割合は、事業の合計に対する割合 (連結の売上とは別の物差し)。")
        if f.get("profitShareBase"):
            notes.append("利益の割合は、連結の利益に対する割合。" if f["profitShareBase"] == "consolidated" else "利益の割合は、事業の利益の合計 (全社費用などの調整の前) に対する割合。")
        if f.get("profitShareNoOther"):
            notes.append("「その他」の利益は、子会社からの配当など調整額で消えるものが大半なので、割合を出していない。")
        res["segmentProfitShareBase"] = f.get("profitShareBase")
        notes.append("事業ごとの金額は有価証券報告書の" + ("注記の表から読み取り" if s.get("source") == "text" else " XBRL から取り") + "、合計が"
                     + ("会社の出している事業の合計" if f["reconciled"]["revenue"] == "segmentTotal" else "連結の数字")
                     + "と合うことを確かめてある。")
        if disc:   # 事業の合計は連結より大きいので「合計が連結と合う」とは言えない。非継続事業の分の調整を足して合う
            notes[-1] = notes[-1].replace("、合計が連結の数字と合うことを確かめてある。", "、非継続事業の分などの調整を足すと連結の数字と合うことを確かめてある。")
        res["segmentShareBase"] = f.get("shareBase")
        res["segmentsNote"] = "".join(notes)
    segs = []
    other_names = {r["name"] for r in s.get("rows", []) if r.get("role") == "other"}   # 有報が「その他」(報告セグメントに入らない事業) として出している行
    for x in f["segments"]:
        if x["name"] in other_names and all(x.get(k) is None for k in ("revenue", "revenueTotal", "profit")) and not x.get("business") and not x.get("numbers"):
            continue   # 有報の「その他」の行に従業員数や設備投資しか無い時 (エプソンなど 7 社) は、画面で空の行になるだけなので出さない。2026-12-24
        e = {k: x[k] for k in ("name", "revenue", "revenuePrior", "revenueShare", "revenueTotal", "revenueTotalPrior", "profit", "profitPrior",
                               "margin", "profitShare", "assets", "depreciation", "capex", "assetIncrease", "rnd", "employees") if x.get(k) is not None}
        if odd or podd:
            for k in ("revenuePrior", "revenueTotalPrior", "profitPrior"):
                e.pop(k, None)
        if f.get("profitShareNoOther") and x.get("profit") is not None and x.get("profitShare") is None:
            e.pop("margin", None)   # 「その他」の利益が配当など調整額で消える物の時は、利益率も出さない (コムシス HD の 68.7% など)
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
        if x["name"] in other_names:   # 表示側が名前に頼らず「その他」を最後に並べられるように (「その他及び全社」など)
            e["other"] = True
        if res.get("segmentBasis") == "地域別":   # セグメントが地域の会社 (デンソーなど) は、地図に載せる範囲を付ける
            e["areas"] = x["areas"] if isinstance(x.get("areas"), list) else areas_of(x["name"])
        segs.append(e)
    if res.get("segmentBasis") == "地域別":
        carve_areas(segs, [isinstance(x.get("areas"), list) for x in f["segments"]])
    res["segments"] = segs
    tot_share = sum(x.get("revenueShare") or 0 for x in segs)
    if res.get("segmentShareBase") == "consolidated" and tot_share > 100.3:
        # 調整額 (セグメント間の取引の消去など) がマイナスの会社は、事業の割合を足すと 100% を超える (イオン 100.5%。2026-12-24)
        res["segmentsNote"] += "調整額 (セグメント間の取引の消去など) がマイナスなので、事業の割合を足すと 100% を少し超える。"
    if odd:
        res["segmentsNote"] = res.get("segmentsNote", "") + f"当期は{odd}か月の決算なので、前期との増減は出していない。"
    if podd:
        res["segmentsNote"] = res.get("segmentsNote", "") + f"前期は{podd}か月の決算なので、前期との増減は出していない。"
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
            if it.get("amountPrior") is not None and not (odd or podd):
                e["amountPrior"] = int(round(it["amountPrior"] * u))
            if it.get("note"):
                e["note"] = it["note"]
            if it.get("remainder"):
                e["remainder"] = True   # 金額は機械が 連結の売上 − ほかの項目 で入れた (有報の表には無い行)
            items.append(e)
        kind = breakdown_kind(b["basis"])
        if kind == "region":
            for e, it in zip(items, b["items"]):   # 書き手が有報の定義から書いた areas があればそれを使う (会社独自の区分)
                e["areas"] = it["areas"] if isinstance(it.get("areas"), list) else areas_of(e["label"])
            carve_areas(items, [isinstance(it.get("areas"), list) for it in b["items"]])
        bd = {"basis": b["basis"], "kind": kind, "items": items, "note": "金額は有価証券報告書の表のまま。合計が連結の売上と合うことを確かめてある。"}
        neg = sum(it["amount"] for it in b["items"] if it["amount"] < 0)
        if tot and -neg / tot >= 0.005:   # セグメント間の消去などマイナスの行が大きい内訳は、ほかの行の割合を足すと 100% を超える (三井金属 117.7%)
            bd["note"] += "マイナスの行 (セグメント間の売上の消去など) があるので、ほかの行の割合は足すと 100% を超える (割合は連結の売上に対する大きさ)。"
        if b.get("lead"):
            bd["lead"] = True
        bds.append(bd)
    if bds:
        res["breakdowns"] = bds
    lk = pack.get("links") or {}
    links = {}
    # 主な相手先が個人の氏名で出ている会社は、相手先の一覧を出さない (ＦＰＧ。金額と割合は書き手が名前なしで本文に書く)。
    # 見直しで分かった時は out に omitCustomerLinks (理由) を書く。2026-12-25
    if lk.get("customers") and not f.get("omitCustomerLinks"):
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
                        "rows": [{"rank": r["rank"], "ticker": r["ticker"], "name": peer_name(r["ticker"], r["name"]), "fy": r.get("year"), "revenue": r["revenue"],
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
        # 推移の最新年度が、いまの事業の表と同じ物か (事業の名前と合計)。食い違う時は推移ごと出さない
        # (道具の版が違う・有報を取り違えた、など。三菱UFJ で最大の 2 事業が抜けていたのを表示側が見つけた)
        cur = {x["name"]: x.get("revenue") for x in f["segments"] if x.get("revenue") is not None}
        last_items = {i["name"]: i.get("revenue") for i in last.get("items", [])}
        tot_c, tot_h = sum(cur.values()), sum(v or 0 for v in last_items.values())
        if run and (last.get("periodEnd") != pack["periodEnd"] or set(cur) != set(last_items) or not tot_c or abs(tot_h / tot_c - 1) > 0.02):
            HISTORY_DROPPED.append(pack["code"])
            run = []
        if len(run) >= 2:
            res["segmentHistory"] = [{"fy": h["fy"], "periodEnd": h["periodEnd"], "items": h["items"]} for h in run]
            res["segmentHistoryNote"] = f"大きさは{last.get('sizeName')}、利益は{short_profit_name(f.get('segmentProfitName')) or last.get('profitBasis') or 'セグメント利益'}。各年度の有価証券報告書の数字で、事業の区分が変わった年は名前がつながらない。"
    return clean(res), {"code": pack["code"], "docId": pack["docId"], "quotes": q.items}


def spaced_names(site: dict, code: str) -> dict[str, str]:
    """XBRL の事業の名前は空白が抜けることがある (カネカ「QualityofLifeSolutionsUnit」)。
    束の本文に空白入りの同じ綴りが 1 通りだけある時は、表示の名前をそちらにする (事業の表と推移の名前だけ)。"""
    names = [s["name"] for s in site.get("segments", []) if re.fullmatch(r"[A-Za-z]+", s.get("name") or "")]
    # 英字の後ろに「事業」などの和文が付く名前 (ウシオ「IndustrialProcess事業」) は、
    # 英字の小文字→大文字の境目 (Industrial|Process) にだけ空白を許す (2026-12-24。どこにでも許すと「F M 事業等」になる)
    camel = [s["name"] for s in site.get("segments", []) if re.fullmatch(r"[A-Za-z]*[a-z][A-Z][A-Za-z]*[^\x00-\x7f]+", s.get("name") or "")]
    if not names and not camel:
        return {}
    txt = (P.IN / f"{code}.txt").read_text(encoding="utf-8")
    out = {}
    for n in names:
        found = {m.group(0) for m in re.finditer(r" ?".join(map(re.escape, n)), txt) if " " in m.group(0)}
        if len(found) == 1:
            out[n] = found.pop()
    for n in camel:
        pat = re.sub(r"(?<=[a-z])(?=[A-Z])", "\x00", n)
        pat = r" ?".join(re.escape(part) for part in pat.split("\x00"))
        found = {m.group(0) for m in re.finditer(pat, txt) if " " in m.group(0)}
        if len(found) == 1:
            out[n] = found.pop()
    for s in site.get("segments", []):
        s["name"] = out.get(s["name"], s["name"])
    for h in site.get("segmentHistory", []):
        for i in h.get("items", []):
            i["name"] = out.get(i["name"], i["name"])
    return out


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
        spaced_names(site, code)
        body = json.dumps(site, ensure_ascii=False, separators=(",", ":"))
        (SITE / f"{code}.json").write_text(body, encoding="utf-8")
        (QUOTES / f"{code}.json").write_text(json.dumps(quotes, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        sizes.append(len(body.encode("utf-8")))
        n += 1
    if sizes:
        print(f"{n} 社 → {SITE} (1 社 平均 {sum(sizes) / len(sizes) / 1024:.1f} KB・最大 {max(sizes) / 1024:.1f} KB)")
    if HISTORY_DROPPED:
        print(f"事業ごとの推移を出さなかった会社 (最新年度がいまの事業の表と合わない): {' '.join(HISTORY_DROPPED)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

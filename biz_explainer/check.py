#!/usr/bin/env python3
"""
【役割】書いた説明 (out/{code}.json) を、材料の束 (in/{code}.json) と機械で突き合わせる。
        --apply で、通ったものだけを final/{code}.json に保存する (表の数字は束から入れる。書いた人の数字は使わない)
【呼び出し元】書く人 (Claude のサブエージェント。自分の担当分) と手動 (--apply)。決まりは biz_explainer/GUIDE.md
【状態】2026-12-23 新規

検査すること (1 つでも外れたら FAIL = 出さない):
- 形・長さ。複数セグメントの会社は、数字の表の事業を全部書いているか
- 文中の数字: 数字の表にある / 有報の本文にある (単位の換算と切り捨て・四捨五入は認める) / calcs に式があり、計算し直して合う
- 強み・業界の位置・顧客・しくみ: 引用 (quote) が有報の本文にそのままある
- 固有名詞: 文中のアルファベット語・カタカナ語・上場会社名が、その会社の有報に出てくる
- 内訳 (breakdown): 金額が本文にあり、合計が連結の売上と合う
- 書き方: です・ます、資料への言及、投資判断の言葉が無い

Usage:
    .venv/bin/python biz_explainer/check.py 7203 6902      # 検査だけ
    .venv/bin/python biz_explainer/check.py --all --apply  # out/ を全部検査し、通ったものを final/ に
"""
from __future__ import annotations

import argparse
import bisect
import datetime
import json
import math
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack as P  # noqa: E402

OUT = P.WORK / "out"
FINAL = P.WORK / "final"

UNIT = {"兆": 10**12, "億": 10**8, "百万": 10**6, "万": 10**4, "千": 10**3, "": 1}
NUMPART = r"\d[\d,]*(?:\.\d+)?"
PHRASE = re.compile(rf"(約|およそ|ほぼ)?({NUMPART})(兆|億|百万|万|千)?((?:{NUMPART}(?:兆|億|百万|万|千)?)*)")
SUBPART = re.compile(rf"({NUMPART})(兆|億|百万|万|千)?")
KATA = re.compile(r"[ァ-ヶー]{3,}")
ALPHA = re.compile(r"[A-Za-z][A-Za-z0-9&\-]*[A-Za-z0-9]|[A-Za-z]")
META = re.compile(r"有価証券報告書|有報|本報告書|決算短信|記載され|記載があ|記載がな|記載はな|開示され|開示してい|によれば|によると(?!ころ|し|する|され|み)|抜き出し|数字の表|提供された"
                  r"|不明|情報がな|言及")
JUDGE = re.compile(r"有望|魅力的|割安|割高|買い時|売り時|仕込み時|買い推奨|売り推奨|今が買い|視点で買い|おすすめ|強気|弱気|投資すべき|どちらが投資先|狙い目|中長期的?の?勝者|有力候補|避けるべき|買いのチャンス|売り逃げ|全力買い|期待できる|期待される|見込まれる|と予想(?!して)|だろう|でしょう(?!ゆ)|思われる|と考えられる|可能性が高い")
POLITE = re.compile(r"(?:です|ます|でした|ました|ません)(?:。|が、|ので|$)")
WARI = re.compile(r"\d\s*割")
ALLOW_ALPHA = {w.lower() for w in """
AI IT IoT SaaS PaaS IaaS API OS PC EC CRM ERP DX ID EV HEV PHEV BEV FCEV LED LCD OLED GPS RFID TV DVD CD AR VR XR ML GPU CPU SSD HDD
EU UK US USA ASEAN GDP ESG REIT ETF IPO M&A R&D OEM ODM EMS CMO CDMO CRO LNG LPG CO2 B2B B2C BtoB BtoC BtoG CtoC D2C DtoC ATM POS
5G 4G LTE WiFi Wi-Fi CEO CFO IFRS FX SNS Web EPS ROE ROA ROIC KPI ARR MRR ARPU LTV BPO SI SIer SE FA NC CAD CAM IC LSI MaaS FC PB NB
kg km kW MW GW kWh MWh GWh t m mm cm nm No vs
""".split()}

_VOCAB = None
_NAMES = None


AREAS = ("JP", "CN", "EA", "SEA", "IN", "OCE", "MEA", "EU", "NA", "LATAM")   # 地図のマス (export.py の areas_of と同じ)


def vocab() -> dict:
    global _VOCAB
    if _VOCAB is None:
        p = P.WORK / "vocab.json"
        _VOCAB = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"kata": {}, "alpha": {}}
    return _VOCAB


def listed_names() -> list[tuple[str, str]]:
    """サイトに載っている会社の呼び名 (3 字以上)。有報に出てこない会社名を書いていないかを見るのに使う"""
    global _NAMES
    if _NAMES is None:
        seen = {}
        for t, r in P.site_table().items():
            n = re.sub(r"(ホールディングス|グループ本社|グループ|HD)$", "", P.short_name(r["name"]))
            if len(n) >= 3 and (vocab()["kata"].get(n) or 0) < 150:
                seen.setdefault(n, t)
        _NAMES = sorted(seen.items(), key=lambda x: -len(x[0]))
    return _NAMES


_BRANDS = None


def brand_heads() -> set[str]:
    """上場会社名の頭のカタカナ (トヨタ自動車 → トヨタ)。有報に出てこないのに書いていたら固有名詞の持ち込み"""
    global _BRANDS
    if _BRANDS is None:
        _BRANDS = set()
        for r in P.site_table().values():
            m = re.match(r"[ァ-ヶー]{3,}", P.short_name(r["name"]))
            if m and (vocab()["kata"].get(m.group(0)) or 0) < 300:
                _BRANDS.add(m.group(0))
    return _BRANDS


def nk(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


def flat(s: str) -> str:
    """引用の照合用: 空白・表の区切り・記号のゆれを取る"""
    s = nk(s)
    s = re.sub(r"[\s|]", "", s)
    s = re.sub(r"(?<=[ァ-ヶー])[―—–‐−\-]", "ー", s)   # カタカナの後ろの横棒は長音 (有報は「マイクロスコ―プ」とダッシュで書くことがある)
    return s.translate(str.maketrans({"〜": "~", "～": "~", "−": "-", "―": "-", "ー": "ー", "‐": "-", "–": "-", "—": "-", "，": ",", "．": "."}))


def parse_phrase(m: re.Match) -> dict | None:
    approx = bool(m.group(1))
    parts = [(m.group(2), m.group(3) or "")]
    rest = m.group(4) or ""
    used = len(m.group(0)) - len(rest)
    for sm in SUBPART.finditer(rest):
        u = sm.group(2) or ""
        if UNIT[u] >= UNIT[parts[-1][1]] or not parts[-1][1]:   # 単位は大きい順 (兆 → 億 → 万 → 千 → なし)
            break
        parts.append((sm.group(1), u))
        used += len(sm.group(0))
    value = 0.0
    for n, u in parts:
        value += float(n.replace(",", "")) * UNIT[u]
    if not math.isfinite(value) or value > 1e30:   # 図の文字化けなどで数百桁の数字の列が来た時は数字として扱わない
        return None
    last_n, last_u = parts[-1]
    dec = len(last_n.split(".")[1]) if "." in last_n else 0
    prec = UNIT[last_u] * 10 ** (-dec)
    if approx and not dec:
        z = len(last_n.replace(",", "")) - len(last_n.replace(",", "").rstrip("0"))
        if z and float(last_n.replace(",", "")) != 0:
            prec = UNIT[last_u] * 10 ** z
    sig = len(str(int(round(value / prec))).lstrip("0")) if value else 1
    text = m.group(0)[:used]
    precs = [(prec, sig)]
    if not dec and value:
        digits = str(int(round(value / prec)))
        for z in range(1, len(digits) - len(digits.rstrip("0")) + 1):
            if len(digits) - z >= 3:
                precs.append((prec * 10 ** z, len(digits) - z))
    return {"text": text, "value": value, "prec": prec, "sig": sig, "precs": precs, "approx": approx, "end": m.start() + used,
            "plain": len(parts) == 1 and not parts[0][1], "parts": len(parts)}


_KANJI_AMT = re.compile(r"(?<![\d,.])(?:(\d)千)?(?:(\d)百)?(?:(\d)十)?(\d)?(?=[万億兆])")


def kanji_digits(s: str) -> str:
    """「9千6百万円」「3億2千万円」のように、千・百・十を漢字で書いた金額を数字に直す (信越化学などの有報の書き方)。
    「25百万円」「1,234百万円」(百万を単位に使う書き方) は、前に数字があるので当たらない"""
    def rep(m: re.Match) -> str:
        if not (m.group(1) or m.group(2) or m.group(3)):
            return m.group(0)
        n = int(m.group(1) or 0) * 1000 + int(m.group(2) or 0) * 100 + int(m.group(3) or 0) * 10 + int(m.group(4) or 0)
        return f"{n:,}"
    return _KANJI_AMT.sub(rep, s)


def phrases(s: str) -> list[dict]:
    out = []
    pos = 0
    s = kanji_digits(nk(s))
    while True:
        m = PHRASE.search(s, pos)
        if not m:
            break
        ph = parse_phrase(m)
        if ph is None:
            pos = m.end()
            continue
        ph["suffix"] = s[ph["end"]:ph["end"] + 4]
        ph["prefix"] = s[max(0, m.start() - 3):m.start()]
        out.append(ph)
        pos = max(ph["end"], m.start() + 1)
    return out


class Source:
    def __init__(self, pack: dict):
        self.pack = pack
        self.facts = nk(P.facts_text(pack))
        body = "\n".join(t["text"] for t in pack["texts"])
        self.body = nk(body)
        # 並びの表の会社の、いちばん新しい有報の社名 (社名を変えた会社を新しい名前で書けるように。束は古い社名を持つことがある)
        peer_names = [P.filed_name(r["ticker"]) or "" for r in ((pack.get("peers") or {}).get("rows") or [])]
        self.all = self.facts + "\n" + self.body + "\n" + nk(pack["name"]) + "\n" + nk(" ".join(peer_names))
        self.flat = flat(self.all)
        self.flat_body = flat(body)
        self.lower = self.all.lower()
        self.words = {w.lower() for w in ALPHA.findall(self.all)}
        self.compact = re.sub(r"[^a-z0-9]", "", self.lower)
        raw = {float(x.replace(",", "")) for x in re.findall(NUMPART, self.all)}
        phs = phrases(self.all)
        vals = {ph["value"] for ph in phs}
        # 「5,532億3百万円」「632億87百万円」のように単位を混ぜて細かく書いた金額 (内訳の amount を百万円で書けるように。2737)
        self.mixed = {ph["value"] for ph in phs if ph["parts"] >= 2}
        self.fact_vals = {(round(ph["value"], 6)) for ph in phrases(self.facts)}
        self.raw = sorted(raw)
        self.vals = sorted(vals | raw)
        end = pack.get("periodEnd") or "2026-03-31"
        y = int(end[:4])
        self.years = {y - 2, y - 1, y, y + 1}

    def has_value(self, v: float, prec: float, sig: int, percent: bool) -> bool:
        """その数字が材料にあるか。3 桁以上の数字は単位の換算 (千・百万など) と切り捨て・四捨五入を認める。
        1〜2 桁の数字 (5兆円、30% など) は偶然の一致が起きやすいので、同じ値がそのまま書いてある時だけ認める"""
        if round(v, 6) in self.fact_vals:
            return True
        if sig <= 2:
            scales = (1,) if percent else (1, 10**3, 10**6)
        else:
            scales = (1,) if percent else (1, 10**3, 10**4, 10**6, 10**8, 10**12)
        for u in scales:
            arr = self.raw if u != 1 else self.vals
            lo, hi = (v - prec / 2) / u, (v + prec) / u
            i = bisect.bisect_left(arr, lo - 1e-9)
            while i < len(arr) and arr[i] < hi + 1e-9:
                x = arr[i] * u
                if sig <= 2:
                    if abs(x - v) <= 1e-9 * max(1.0, abs(v)) and (u == 1 or arr[i] >= 100):
                        return True
                else:
                    q = x / prec
                    if abs(math.floor(q + 1e-9) * prec - v) < prec * 1e-6 or abs(half_up(q) * prec - v) < prec * 1e-6:
                        return True
                i += 1
        return False


def half_up(q: float) -> int:
    """四捨五入 (.5 は切り上げ)。Python の round は偶数に丸めるので、107,450百万円 が 1,074億円になる。
    ページの表とグラフは 1,075億円と出すので、文もそちらに合わせる"""
    return math.floor(q + 0.5 + 1e-9)


def trunc_only(src: Source, v: float, prec: float) -> float | None:
    """金額 v が、より細かい元の数字の「切り捨て」でしか合わない時、四捨五入した値を返す (合っていれば None)。
    数字の表とグラフは四捨五入なので、文だけ切り捨てだと同じページの中で 1 ずれて見える"""
    best = None
    # 本文の「142億63百万円」のように単位つきで細かく書いた数字 (raw には 142 と 63 に分かれて入る) も、四捨五入の元として見る (7951)
    i = bisect.bisect_left(src.vals, v - prec / 2 - 1e-9)
    while i < len(src.vals) and src.vals[i] < v + prec + 1e-9:
        x = src.vals[i]
        i += 1
        if abs(x / prec - round(x / prec)) > 1e-9:
            if abs(half_up(x / prec) * prec - v) < prec * 1e-6:
                return None
            if abs(math.floor(x / prec + 1e-9) * prec - v) < prec * 1e-6:
                best = half_up(x / prec) * prec
    for u in (1, 10**3, 10**6):
        lo, hi = (v - prec / 2) / u, (v + prec) / u
        i = bisect.bisect_left(src.raw, lo - 1e-9)
        while i < len(src.raw) and src.raw[i] < hi + 1e-9:
            x = src.raw[i] * u
            i += 1
            if u != 1 and src.raw[i - 1] >= 1000 and abs(x - v) < prec * 1e-6:
                return None   # 細かい単位の表の数字がちょうど同じ額 (32,200百万円 = 322億円)。切り捨てではない (近くの別の数字 32,268 に引きずられない)
            if abs(x / prec - round(x / prec)) < 1e-9 or (u != 1 and src.raw[i - 1] < 100):
                continue   # 同じ粗さの数字 (本文の「3兆9,633億円」そのもの) は元の数字ではない
            if abs(half_up(x / prec) * prec - v) < prec * 1e-6:
                return None   # 四捨五入で合う元の数字がある
            if abs(math.floor(x / prec + 1e-9) * prec - v) < prec * 1e-6:
                best = half_up(x / prec) * prec
    return best


YEN_UNIT = {"千円": 10**3, "百万円": 10**6, "万円": 10**4, "億円": 10**8, "兆円": 10**12, "円": 1}
UNIT_AFTER = re.compile(r"(?<![\d.,])(\d[\d,]*(?:\.\d+)?)[ 　]*(千円|百万円|万円|億円|兆円|円)?")


def unit_index(src: Source) -> dict[float, set]:
    """材料の数字 → その直後に書いてある円の単位 (書いていなければ None)。表の欄の数字は単位が見出しにあるので None になる"""
    if getattr(src, "_units", None) is None:
        idx: dict[float, set] = {}
        for m in UNIT_AFTER.finditer(src.all):
            if src.all[max(0, m.start() - 1):m.start()] in ("億", "兆"):   # 「7億3,888万円」の 3,888 は組の一部
                continue
            try:
                x = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            idx.setdefault(x, set()).add(YEN_UNIT.get(m.group(2)) if m.group(2) else None)
        src._units = idx
        src._pv = sorted({ph["value"] for ph in phrases(src.all)} | src.fact_vals)
    return src._units


def unit_slip(src: Source, v: float, precs) -> str | None:
    """金額 v が、材料に単位つきで書いてある数字を「別の単位」で読んだ時だけ合う時、その材料の書き方を返す。
    例: 材料「解約返戻金73,888千円」を 7億3,888万円 と書いた (10 倍)。12-30 の試験で検査をすり抜けた型。
    丸め方 (precs) のどれか 1 つでも、単位の合う数字か単位の分からない数字 (表の欄) で合えば、読み違いとは言えないので None"""
    idx = unit_index(src)
    slip = None
    for prec in sorted({pr for pr, _ in precs}):
        i = bisect.bisect_left(src._pv, v - prec - 1e-9)
        if i < len(src._pv) and src._pv[i] <= v + prec + 1e-9:
            return None   # 単位つきで読んだ値そのものが材料にある
        for u in (1, 10**3, 10**4, 10**6, 10**8, 10**12):
            lo, hi = (v - prec / 2) / u, (v + prec) / u
            j = bisect.bisect_left(src.raw, lo - 1e-9)
            while j < len(src.raw) and src.raw[j] < hi + 1e-9:
                x = src.raw[j]
                j += 1
                q = x * u / prec
                if not (abs(math.floor(q + 1e-9) * prec - v) < prec * 1e-6 or abs(half_up(q) * prec - v) < prec * 1e-6):
                    continue
                us = idx.get(x, {None})
                if None in us or u in us:
                    return None
                w = min(us)
                slip = f"{x:,.0f}{[k for k, s in YEN_UNIT.items() if s == w][0]} = {P.fmt_yen(x * w)}"
    return slip


REL_CATS = {"親会社": "上", "その他の関係会社": "上", "連結子会社": "下", "子会社": "下", "非連結子会社": "下",
            "持分法適用関連会社": "下", "持分法適用会社": "下", "持分法適用非連結子会社": "下", "持分法適用子会社": "下",
            "関連会社": "下", "持分法適用の関連会社": "下", "関連会社等": "下"}
REL_WORD = r"(親会社|子会社|持分法適用(?:関連)?会社|関連会社|その他の関係会社)"


def related_companies(pack: dict) -> dict[str, tuple[str, str]]:
    """「関係会社の状況」の表から、会社名 → (区分, 上/下)。上 = 会社を持つ側 (親会社・その他の関係会社)、下 = 会社が持つ側"""
    out: dict[str, tuple[str, str]] = {}
    for t in pack.get("texts") or []:
        if t.get("title") != "関係会社の状況":
            continue
        cat = None
        for line in t["text"].splitlines():
            m = re.fullmatch(r"\s*[（(]([^）)]{2,20})[）)]\s*", line)
            if m:
                c = re.sub(r"\s+", "", m.group(1))
                cat = c if c in REL_CATS else None
                continue
            if not cat or "|" not in line:
                continue
            name = re.sub(r"[（(]注[^）)]*[）)]|※\d*|\*\d*", "", line.split("|")[0])
            name = re.sub(r"株式会社|（株）|\(株\)|有限会社|合同会社|\s+", "", nk(name)).strip()
            if len(name) >= 2:
                out[name] = (cat, REL_CATS[cat])
    return out


def check_relations(name: str, text: str, rel: dict, fails: list[str]) -> None:
    """会社どうしの関係の向き。親会社・その他の関係会社 (会社を持つ側) を、会社の子会社・持分法適用会社のように書いていないか。
    例: 5029「会社はパソナグループを持分法適用会社としている」(表ではパソナグループは「その他の関係会社」= 会社がパソナグループの持分法適用会社)"""
    t = re.sub(r"株式会社|（株）|\(株\)", "", nk(text))
    for co, (cat, side) in rel.items():
        if co not in t:
            continue
        e = re.escape(co)
        pats = [rf"{e}\s*[（(]\s*{REL_WORD}\s*[）)、,・]", rf"{e}を[^。、をが]{{0,15}}?{REL_WORD}(?:と|に)",
                rf"{e}は(?:会社|グループ|当社)?の?{REL_WORD}(?:で|だ|。|に該当|となって|である)"]
        for p in pats:
            for m in re.finditer(p, t):
                said = m.group(1)
                said_side = "上" if said in ("親会社", "その他の関係会社") else "下"
                if said_side != side:
                    fails.append(f"{name}: 「{m.group(0)[:40]}」— 関係の向きが逆。関係会社の状況の表では {co} は「{cat}」")


def standalone_values(pack: dict) -> list[tuple[float, str]]:
    """「関係会社の状況」の「主要な損益情報等」(子会社 1 社だけの決算の数字) → (円の値, 材料の書き方)。
    同じ数字が材料のほかの所 (セグメントの表など) にもある時は、連結の数字でもあり得るので外す"""
    vals: list[tuple[float, str]] = []
    others = nk("\n".join(t["text"] for t in pack.get("texts") or [] if t.get("title") != "関係会社の状況")) + nk(P.facts_text(pack))
    for t in pack.get("texts") or []:
        if t.get("title") != "関係会社の状況":
            continue
        for blk in re.findall(r"主要な損益情報等?(.{0,400})", nk(t["text"]), re.S):
            unit = None
            for m in re.finditer(r"(?<![\d.,])(\d[\d,]{3,})[ 　]*(千円|百万円)?", blk):
                if m.group(2):
                    unit = YEN_UNIT[m.group(2)]
                if unit and m.group(1) not in others:
                    vals.append((float(m.group(1).replace(",", "")) * unit, f"{m.group(1)}{'千円' if unit == 10**3 else '百万円'}"))
    return vals


def check_standalone(name: str, text: str, sv: list[tuple[float, str]], fails: list[str]) -> None:
    """子会社 1 社だけの決算の数字に、「連結会社相互間の内部売上高を除く」を付けて連結の中の数字のように書いていないか。
    例: 7804「イデイ社の売上高 (連結会社相互間の内部売上高を除く) は…577,993千円」(主要な損益情報等の子会社単体の数字。
    「内部売上高を除く」は連結売上高の 10% を超えるかを測る時の断りで、この数字の中身の説明ではない)。
    子会社の数字だと断って書くこと自体は正しいので止めない (公開済み 3,175 社で確かめた)"""
    units = [nk(text)] if name.startswith("drivers") else re.findall(r"[^。]+。?", nk(text))
    for sent in units:
        if "単体" in sent or not re.search(r"内部売上(高)?を除", sent):
            continue
        if re.search(r"内部売上(高)?を除い?た額とは限らない", sent):
            continue   # 正しい断り (4461・7607)
        if re.search(r"10[%％]|１０[%％]|1割|一割", sent):
            continue   # 「内部売上高を除く売上が連結の売上の 10% を超える (同社の売上高は…)」は正しい書き方 (1414 など)
        for ph in phrases(sent):
            if not ph["suffix"].startswith("円") or ph["sig"] < 3:
                continue
            for v, raw in sv:
                if abs(ph["value"] - v) <= ph["prec"] and abs(ph["value"] - v) <= abs(v) * 0.01:
                    fails.append(f"{name}: 「{ph['text']}円」は子会社 1 社だけの決算の数字 (関係会社の状況の主要な損益情報 {raw}) なのに、"
                                 "「内部売上高を除く」を付けて連結の中の数字のように書いている。「◯◯単体の売上高」と書き、その断りは外す")
                    break


def share_targets(src: Source) -> dict[str, set]:
    """材料で「◯◯」が53.0% のように、名前を付けて書いてある割合 → その名前。名前の付いた割合を書く時は、その名前も書く"""
    if getattr(src, "_shares", None) is None:
        d: dict[str, set] = {}
        for m in re.finditer(r"「([^」]{2,25})」(?:が|は|の(?:売上比率|割合|構成比)は?)\s*(\d{1,2}\.\d)[%％]", src.all):
            if not re.search(r"率$|利益|増加|伸び", m.group(1)):   # 「売上高営業利益率」などの指標名は言い換えてよい (公開済みで確かめた)
                d.setdefault(m.group(2), set()).add(m.group(1))
        src._shares = d
    return src._shares


def check_share_names(out: dict, src: Source, fails: list[str]) -> None:
    """割合の数字を書いた項目 (drivers・breakdowns の 1 項目、または 1 文) に、材料でその割合に付いている名前が無ければ落とす。
    例: 556A「主力商品の売上比率 53.0%」(材料では「デンタルふりかけ」1 商品の 53.0%)"""
    sh = share_targets(src)
    if not sh:
        return

    def units(o, path):
        if isinstance(o, dict):
            if any(isinstance(v, str) for v in o.values()) and path.startswith(("drivers", "breakdowns", "segments")):
                yield path, " ".join(str(v) for v in o.values() if isinstance(v, (str, int, float)))
            for k, v in o.items():
                if not isinstance(v, str):
                    yield from units(v, f"{path}.{k}" if path else k)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                if isinstance(v, str):
                    for s in re.findall(r"[^。]+。?", v):
                        yield f"{path}[{i}]", s
                else:
                    yield from units(v, f"{path}[{i}]")
        elif isinstance(o, str):
            for s in re.findall(r"[^。]+。?", o):
                yield path, s

    for k in ("headline", "summary", "points", "drivers", "breakdowns", "segments", "company", "structure"):
        if k not in out:
            continue
        for where, t in units(out[k], k):
            tn = nk(t)
            for pct in set(re.findall(r"(?<![\d.])(\d{1,2}\.\d)[%％]", tn)):
                names = sh.get(pct)
                if names and len(names) == 1 and not any(n in tn for n in names):
                    fails.append(f"{where}: {pct}% は材料では「{next(iter(names))}」の割合。何の割合かが分かるよう、その名前を書く")


def eval_formula(formula: str, src: Source) -> tuple[float | None, list[str]]:
    """「45兆2,019億円 ÷ 959万5千台」のような式を計算し直す。数字は全部、材料にある数字でなければならない"""
    f = nk(formula)
    errs = []
    expr = ""
    pos = 0
    for m in PHRASE.finditer(f):
        ph = parse_phrase(m)
        if m.start() < pos:
            continue
        if ph is None:
            return None, errs + [f"式の中の数字が大きすぎる ({formula})"]
        gap = f[pos:m.start()]
        expr += re.sub(r"[^+\-*/()×÷−]", "", gap)
        suffix = f[ph["end"]:ph["end"] + 2]
        percent = suffix[:1] in ("%", "％")
        const = ph["plain"] and ph["value"] in (100, 1000, 10**4, 10**6, 10**8, 12, 365, 2, 4) and not percent
        if not const and not (ph["value"] <= 12 and ph["plain"] and ph["value"] == int(ph["value"])) \
                and not src.has_value(ph["value"], ph["prec"], ph["sig"], percent):
            errs.append(f"式の中の数字 {ph['text']} が材料に無い")
        expr += repr(ph["value"] / 100 if percent else ph["value"])
        pos = ph["end"]
    expr += re.sub(r"[^+\-*/()×÷−]", "", f[pos:])
    expr = expr.replace("×", "*").replace("÷", "/").replace("−", "-")
    if not re.fullmatch(r"[0-9.e+\-*/() ]+", expr):
        return None, errs + [f"式が読めない ({formula})"]
    try:
        return float(eval(expr, {"__builtins__": {}}, {})), errs   # noqa: S307  数字と四則演算だけに絞ってある
    except Exception:  # noqa: BLE001
        return None, errs + [f"式が計算できない ({formula})"]


def check_numbers(name: str, text: str, src: Source, calc_vals: list[dict], fails: list[str], warns: list[str] | None = None) -> None:
    if WARI.search(nk(text)):
        fails.append(f"{name}: 「◯割」は使わない (% で書く)")
    for ph in phrases(text):
        suf, v = ph["suffix"], ph["value"]
        percent = suf[:1] in ("%", "％") or suf.startswith("ポイント") or suf.startswith("pt")
        if any(abs(c["value"] - v) <= 1e-9 * max(1.0, abs(v)) and c["percent"] == (suf[:1] in ("%", "％")) for c in calc_vals):
            continue
        if ph["plain"] and v == int(v):
            if suf.startswith("年") and 1900 <= v <= 2100 and (int(v) in src.years or str(int(v)) + "年" in src.all):
                continue
            if v <= 12 and not percent and not suf.startswith("倍"):
                continue   # 3つの事業、5地域、12月 など
            if re.match(r"[A-Za-z]", suf) or re.search(r"[A-Za-z\-]$", ph["prefix"]):
                continue   # 5G、Switch 2、B777 など (固有名詞の検査で見る)
        if suf.startswith("倍"):   # 「2倍」は 1 桁の数字なので、どこかに 2 があれば通ってしまう。本文に同じ形であるか、calcs の式が要る
            if re.search(r"(?<![\d.,])" + re.escape(nk(ph["text"]).lstrip("約およそほぼ")) + "倍", src.all):
                continue
            fails.append(f"{name}: 「{ph['text']}倍」が材料に無い (自分で割って出した倍率は calcs に式を書く)")
            continue
        if any(src.has_value(v, pr, sg, percent) for pr, sg in ph["precs"]):
            if not percent and ph["sig"] >= 3 and suf.startswith("円"):
                slip = unit_slip(src, v, ph["precs"])
                if slip:
                    fails.append(f"{name}: 「{ph['text']}円」は材料の {slip} を別の単位で読んでいる疑い (単位を確かめる)")
                    continue
            if warns is not None and not percent and ph["sig"] >= 3 and suf.startswith("円") and ph["prec"] >= 10**4:
                r = trunc_only(src, v, ph["prec"])
                # 有報の本文に同じ形 (「258億円」) でそのまま書いてある数字は、切り捨てではない (別の数字 25,851 とたまたま頭がそろっただけ)
                if r is not None and P.fmt_yen(r) != ph["text"] + "円" and flat(nk(ph["text"]).lstrip("約およそほぼ") + "円") not in src.flat:
                    warns.append(f"{name}: 「{ph['text']}円」は切り捨て。四捨五入だと {P.fmt_yen(r)} (数字の表・グラフは四捨五入なので、そろえる)")
            continue
        fails.append(f"{name}: 材料に無い数字 「{ph['prefix'][-2:]}{ph['text']}{suf[:2]}」 (数字の表か本文の数字を使う。自分で計算したら calcs に式を書く)")


def row_values(pack: dict) -> dict[str, set]:
    """数字の表の事業ごとの行にある値 (事業名 → 値の集合)。別の事業の数字を書いていないかを見るのに使う"""
    out: dict[str, set] = _Rows()
    names = [r["name"] for r in pack["segments"].get("rows", []) if r["role"] in ("seg", "other")]
    for line in P.facts_text(pack).split("\n"):
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and cells[0] in names:
            out[cells[0]] = {round(ph["value"], 6) for c in cells[1:] for ph in phrases(c)}
    # その事業の前期の金額は「自分の数字」(表には前期比しか無い。パナソニックのスマートライフの前期の利益 416億円が、
    # 「その他」の行の 416億円と同じ値で落ちた)。ほかの事業の数字かどうかを見る側 (out) には足さない (たまたま同じ値が増えるだけ)。2026-12-24
    for r in pack["segments"].get("rows", []):
        if r["name"] in out:
            for k in ("revExt", "revInter", "revTotal", "profit", "dep", "assetAdd"):
                v = (r.get(k) or {}).get("pri")
                if isinstance(v, (int, float)):
                    out.prior.setdefault(r["name"], set()).update(round(ph["value"], 6) for ph in phrases(P.fmt_yen(abs(v))))
    return out


class _Rows(dict):
    """事業名 → 今期の表の値の集合。prior は 事業名 → その事業の前期の金額"""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.prior: dict[str, set] = {}


def check_cross(seg_name: str, tag: str, text: str, rows: dict[str, set], src: Source, fails: list[str], calc_vals: list[dict] | None = None) -> None:
    """この事業の文に、数字の表の「別の事業の行」にしか無い数字が出てきたら、同じ文にその事業の名前が要る"""
    mine = rows.get(seg_name)
    if mine is None:
        return
    body_vals = set()
    for sent in re.split(r"(?<=。)", nk(text)):
        for ph in phrases(sent):
            v = round(ph["value"], 6)
            if ph["plain"] and v <= 12 or v in mine or v in getattr(rows, "prior", {}).get(seg_name, ()):
                continue
            if any(abs(c["value"] - ph["value"]) < 1e-9 for c in calc_vals or []):   # calcs に式がある数字
                continue
            owners = [n for n, vs in rows.items() if n != seg_name and v in vs]
            if not owners or len(owners) == len(rows) - 1:
                continue
            if any(nk(n) in sent for n in owners):
                continue
            if not body_vals:
                body_vals = {round(x["value"], 6) for x in phrases(src.body)}
            if v in body_vals:     # 本文にも同じ値がある (別の意味の数字かもしれない) → 機械では決められない
                continue
            fails.append(f"{tag}: 「{ph['text']}{ph['suffix'][:1]}」は数字の表では {owners[0]} の数字 (この事業の数字ではない。比べるなら同じ文に事業名を書く)")


def kata_ok(w: str, src: Source) -> bool:
    v = vocab()["kata"]
    def known(x: str) -> bool:
        return x in src.all or x.rstrip("ー") in src.all or (x + "ー") in src.all or (v.get(x) or 0) >= 40
    if known(w):
        return True
    for i in range(2, len(w) - 1):   # 2 つの語のつなぎ (テーマパーク + ビジネス)
        if known(w[:i]) and known(w[i:]) and len(w[i:]) >= 2:
            return True
    return False


def check_words(name: str, text: str, src: Source, fails: list[str]) -> None:
    t = nk(text)
    bad = []
    for w in ALPHA.findall(t):
        k = w.lower()
        if len(k) < 2 or k in src.words or k in ALLOW_ALPHA or (vocab()["alpha"].get(k) or 0) >= 300:
            continue
        if len(k) >= 4 and re.sub(r"[^a-z0-9]", "", k) in src.compact:
            continue
        bad.append(w)
    if bad:
        fails.append(f"{name}: 有報に無いアルファベットの語 {sorted(set(bad))}")
    badk = [w for w in KATA.findall(t) if not kata_ok(w, src) or (w in brand_heads() and w not in src.all)]
    if badk:
        fails.append(f"{name}: 有報に無いカタカナの語 {sorted(set(badk))} (有報の言葉に合わせるか、一般の言葉に言い換える)")
    for n, tick in listed_names():
        if n in t and n not in src.all:
            if re.fullmatch(r"[ァ-ヶー]+", n) and not re.search(rf"(?<![ァ-ヶー]){re.escape(n)}(?![ァ-ヶー])", t):
                continue
            # 漢字で始まる短い呼び名が、前の漢字とつながった別の言葉の一部でしか出てこない時は会社名ではない
            # (「競争力の源」の中の「力の源」(3561)。2026-12-24)
            if len(n) <= 4 and re.match(r"[一-龥]", n) and not re.search(rf"(?<![一-龥]){re.escape(n)}", t):
                continue
            fails.append(f"{name}: 有報に出てこない上場会社名 「{n}」 ({tick})")
            break


def check_style(name: str, text: str, fails: list[str], end_mark=True) -> None:
    if end_mark and not text.rstrip().endswith("。"):
        fails.append(f"{name}: 文末が「。」でない")
    for pat, label in ((META, "資料についての言及"), (JUDGE, "投資判断・予測・推測の言葉"), (POLITE, "です・ます")):
        m = pat.search(text)
        if m:
            fails.append(f"{name}: {label} ({m.group(0)})")


# 日本語の文字コード (JIS X 0213・cp932) に無い漢字は中国語の簡体字など。「并」は日本語の文ではまず使わない (2026-12-31)
CN_EXTRA = set("并")


def check_hanzi(name: str, text: str, src: Source, fails: list[str]) -> None:
    bad = []
    for ch in dict.fromkeys(text):
        if not ("\u3400" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" or "\U00020000" <= ch <= "\U0003134f"):
            continue
        if ch in src.flat:
            continue
        if ch in CN_EXTRA:
            bad.append(ch)
            continue
        for enc in ("euc_jis_2004", "cp932"):
            try:
                ch.encode(enc)
                break
            except UnicodeEncodeError:
                pass
        else:
            bad.append(ch)
    if bad:
        fails.append(f"{name}: 日本語に無い漢字 (簡体字など) {''.join(bad)}")


def check_quote(name: str, quote, src: Source, fails: list[str]) -> None:
    if not isinstance(quote, str) or not (10 <= len(quote) <= 200):
        fails.append(f"{name}: quote が無いか、長さが 10〜200字でない")
        return
    q = flat(quote)
    if q not in src.flat_body:
        fails.append(f"{name}: quote が有報の本文にそのままの形で無い 「{quote[:40]}…」")


CAUSE = re.compile(r"ため|により|によって|ことで|影響|背景|要因|理由|寄与|貢献|響い|押し上げ|押し下げ|補っ|吸収|などで"
                   r"|(?:増加|減少|高騰|下落|上昇|円安|円高|値上げ|値下げ|拡大|縮小|好調|不振|低迷|回復|伸長|改定|稼働|効果)で")


def check_block(tag: str, s: dict, src: "Source", pack: dict, fails: list[str], texts: list, need_text: bool) -> None:
    """products・customers・position・strengths (事業ごと、または会社全体) を見る"""
    prods = s.get("products") or []
    if not isinstance(prods, list) or len(prods) > 8 or not all(isinstance(x, str) and 1 <= len(x) <= 30 for x in prods):
        fails.append(f"{tag}.products: 0〜8 件、各 30字以内の文字列")
    else:
        nf = [x for x in prods if flat(x) not in src.flat]
        if nf:
            fails.append(f"{tag}.products: 有報に無い言葉 {nf} (有報の書き方のまま書く)")
    for key, lo, hi in (("customers", 15, 200), ("position", 25, 220)):
        o = s.get(key)
        if o is None:
            continue
        if not isinstance(o, dict) or not length(f"{tag}.{key}.text", o.get("text"), lo, hi, fails):
            fails.append(f"{tag}.{key}: {{text, quote}} の形")
            continue
        texts.append((f"{tag}.{key}", o["text"]))
        if key == "position" and o.get("basis") == "peers":
            if not pack.get("peers"):
                fails.append(f"{tag}.position: 業種の並びが材料に無いのに basis=peers")
            elif tag != "company" and pack["segments"].get("nSeg", 0) >= 2:
                fails.append(f"{tag}.position: 事業が複数ある会社で、会社全体の順位 (basis=peers) を事業の欄に書かない (company.position に書く)")
        else:
            check_quote(f"{tag}.{key}", o.get("quote"), src, fails)
    st = s.get("strengths") or []
    if not isinstance(st, list) or len(st) > 3:
        fails.append(f"{tag}.strengths: 0〜3 件")
        st = []
    for j, o in enumerate(st):
        if not isinstance(o, dict) or not length(f"{tag}.strengths[{j}].text", o.get("text"), 20, 160, fails):
            fails.append(f"{tag}.strengths[{j}]: {{text, quote}} の形")
            continue
        texts.append((f"{tag}.strengths[{j}]", o["text"]))
        check_quote(f"{tag}.strengths[{j}]", o.get("quote"), src, fails)


def length(name: str, s, lo: int, hi: int, fails: list[str]) -> bool:
    if not isinstance(s, str) or not s.strip():
        fails.append(f"{name}: 無い")
        return False
    if not (lo <= len(s) <= hi):
        fails.append(f"{name}: {len(s)}字 ({lo}〜{hi}字)")
    return True


def check_one(code: str) -> tuple[list[str], list[str], dict | None]:
    fails: list[str] = []
    warns: list[str] = []
    in_p, out_p = P.IN / f"{code}.json", OUT / f"{code}.json"
    if not in_p.exists():
        return [f"in/{code}.json が無い"], warns, None
    if not out_p.exists():
        return [f"out/{code}.json が無い"], warns, None
    pack = json.loads(in_p.read_text(encoding="utf-8"))
    try:
        out = json.loads(out_p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return [f"JSON として読めない: {e}"], warns, None
    if str(out.get("code")) != code:
        fails.append(f"code が違う ({out.get('code')!r})")
    src = Source(pack)

    # --- calcs (自分で計算した数字) ---
    calc_vals = []
    for i, c in enumerate(out.get("calcs") or []):
        if not isinstance(c, dict) or not isinstance(c.get("text"), str) or not isinstance(c.get("formula"), str):
            fails.append(f"calcs[{i}]: text と formula が要る")
            continue
        ps = phrases(c["text"])
        if len(ps) != 1:
            fails.append(f"calcs[{i}]: text は数字 1 つ (例 「約471万円」)")
            continue
        ph = ps[0]
        percent = ph["suffix"][:1] in ("%", "％")
        r, errs = eval_formula(c["formula"], src)
        fails += [f"calcs[{i}]: {e}" for e in errs]
        if r is None:
            continue
        want = ph["value"] / 100 if percent and abs(r) < 20 and "100" not in c["formula"].replace(",", "")[-8:] else ph["value"]
        tol = max(ph["prec"] / (100 if want != ph["value"] else 1), abs(r) * (0.015 if ph["approx"] else 0.006))
        if abs(abs(r) - want) > tol:
            fails.append(f"calcs[{i}]: 計算し直すと {r:,.4g} で、「{c['text']}」と合わない")
        calc_vals.append({"value": ph["value"], "percent": percent, "text": c["text"]})

    texts: list[tuple[str, str]] = []   # (場所, 文) — 数字・固有名詞・書き方を見る
    if length("headline", out.get("headline"), 12, 48, fails):
        texts.append(("headline", out["headline"]))
        if pack["name"].replace("株式会社", "").strip() in out["headline"]:
            warns.append("headline に社名が入っている")
    if length("summary", out.get("summary"), 110, 320, fails):
        texts.append(("summary", out["summary"]))
    # 要点: 見出しの次に読む短い文。summary の事実を言い直すだけ (新しい数字は足さない)
    pts = out.get("points")
    if not isinstance(pts, list) or not 3 <= len(pts) <= 4:
        fails.append("points: 要点を 3〜4 本 (何を誰に売るか・どこで稼ぐか・今期どうだったか)")
    else:
        base_nums = set(re.findall(r"\d[\d,.]*", nk(str(out.get("headline", "")) + " " + str(out.get("summary", "")))))
        for i, pt in enumerate(pts):
            if length(f"points[{i}]", pt, 15, 80, fails):
                texts.append((f"points[{i}]", pt))
                extra = [x for x in re.findall(r"\d[\d,.]*", nk(pt)) if x not in base_nums]
                if extra:
                    warns.append(f"points[{i}]: summary に無い数字 ({'、'.join(extra)})")
    rows = row_values(pack)
    # 会社全体の欄 (事業ごとに分けられない時に使う)
    co = out.get("company")
    if co is not None:
        if not isinstance(co, dict):
            fails.append("company: {products, position, strengths} の形")
            co = {}
        check_block("company", co, src, pack, fails, texts, need_text=False)
    segs = out.get("segments")
    if not isinstance(segs, list) or not segs:
        return fails + ["segments (リスト) が無い"], warns, None
    table = [r for r in pack["segments"].get("rows", []) if r["role"] in ("seg", "other") and pack["segments"].get("revKey") in r]
    need = [r["name"] for r in table if r["role"] == "seg"]
    if len(need) > 8:   # 事業が多い会社は、売上の大きい 8 つまででよい
        rk = pack["segments"]["revKey"]
        need = [r["name"] for r in sorted((r for r in table if r["role"] == "seg"), key=lambda r: -abs(r[rk]["cur"]))[:8]]
    names = [s.get("name") for s in segs if isinstance(s, dict)]
    if len(need) >= 2:
        miss = [n for n in need if n not in names]
        if miss:
            fails.append(f"segments: 数字の表の事業が抜けている {miss} (name は表の事業名と同じ字にする)")
        # 売上の欄が「—」でも利益などがある報告セグメント (東京海上のソリューション・その他事業) は書いてよい (2026-12-24)
        extra = [n for n in names if n not in [r["name"] for r in pack["segments"].get("rows", []) if r["role"] in ("seg", "other")]]
        if extra:
            fails.append(f"segments: 数字の表に無い事業名 {extra}")
    elif not (1 <= len(segs) <= 5):
        fails.append(f"segments: {len(segs)} 件 (セグメントが 1 つの会社は、商品・サービスの柱ごとに 1〜5 件)")
    if len(set(names)) != len(names):
        fails.append("segments: 同じ name が 2 回ある")
    for sg in segs:   # セグメントが地域の会社で、有報がその区分を定義している時だけ書く (地図のマス)
        if isinstance(sg, dict) and "areas" in sg and not (isinstance(sg["areas"], list) and sg["areas"] and all(x in AREAS for x in sg["areas"])):
            fails.append(f"segments[{sg.get('name')}]: areas は {'/'.join(AREAS)} の配列")
    for i, s in enumerate(segs):
        if not isinstance(s, dict) or not isinstance(s.get("name"), str):
            fails.append(f"segments[{i}]: 形が違う")
            continue
        tag = f"segments[{s['name']}]"
        if len(need) < 2 and flat(s["name"]) not in src.flat and len(segs) > 1:
            warns.append(f"{tag}: name が有報に無い言葉")
        if length(f"{tag}.business", s.get("business"), 50, 260, fails):
            texts.append((f"{tag}.business", s["business"]))
        if length(f"{tag}.numbers", s.get("numbers"), 40, 300, fails):
            texts.append((f"{tag}.numbers", s["numbers"]))
        qs = s.get("numbersQuotes")
        if isinstance(s.get("numbers"), str) and CAUSE.search(s["numbers"]):
            if not isinstance(qs, list) or not (1 <= len(qs) <= 3):
                fails.append(f"{tag}.numbersQuotes: numbers に増減の理由を書いたら、その根拠の一節を 1〜3 件")
                qs = None
        # 理由の言葉が無くても、書いた引用は必ず有報と照らす (「低迷した」は CAUSE に当たらず、簡体字入りの引用が通っていた。2026-12-31)
        if isinstance(qs, list):
            if len(qs) > 3:
                fails.append(f"{tag}.numbersQuotes: 1〜3 件")
            for j, q in enumerate(qs):
                check_quote(f"{tag}.numbersQuotes[{j}]", q, src, fails)
        elif qs is not None and "numbersQuotes" in s:
            fails.append(f"{tag}.numbersQuotes: 配列で書く")
        check_block(tag, s, src, pack, fails, texts, need_text=True)
        for key in ("business", "numbers"):
            if isinstance(s.get(key), str):
                check_cross(s["name"], f"{tag}.{key}", s[key], rows, src, fails, calc_vals)
        for key in ("customers", "position"):
            if isinstance(s.get(key), dict) and isinstance(s[key].get("text"), str):
                check_cross(s["name"], f"{tag}.{key}", s[key]["text"], rows, src, fails, calc_vals)
    if not any(isinstance(x, dict) and (x.get("strengths") or x.get("position")) for x in segs + [out.get("company") or {}]):
        warns.append("強み・業界の位置がどこにも無い")
    drivers = out.get("drivers") or []
    if not isinstance(drivers, list) or len(drivers) > 5:
        fails.append("drivers: 0〜5 件")
        drivers = []
    for i, d in enumerate(drivers):
        if not isinstance(d, dict) or not all(isinstance(d.get(k), str) and d.get(k) for k in ("label", "value")):
            fails.append(f"drivers[{i}]: label と value (文字列) が要る")
            continue
        if len(d["label"]) > 24 or len(d["value"]) > 24 or len(d.get("note") or "") > 120:
            fails.append(f"drivers[{i}]: label・value は 24字以内、note は 120字以内")
        if not phrases(d["value"]):
            fails.append(f"drivers[{i}].value: 数字が入っていない")
        texts.append((f"drivers[{i}]", f"{d['label']} {d['value']} {d.get('note') or ''}"))
    stc = out.get("structure")
    if stc is not None:
        if not isinstance(stc, dict) or not length("structure.text", stc.get("text"), 80, 420, fails):
            fails.append("structure: {text, quotes} の形")
        else:
            texts.append(("structure", stc["text"]))
            if re.search(r"当社(への売上|を主な顧客)", stc["text"]):   # 説明している会社そのものを「当社」と書いている (読み手には誰のことか分からない)
                warns.append("structure: 「当社への売上」「当社を主な顧客」は、会社の名前か「この会社」で書く (「当社」は親会社 1 社を指す時だけ)")
            qs = stc.get("quotes") or []
            if not isinstance(qs, list) or not (1 <= len(qs) <= 6):
                fails.append("structure.quotes: 1〜6 件")
            else:
                for j, q in enumerate(qs):
                    check_quote(f"structure.quotes[{j}]", q, src, fails)
    bds = out.get("breakdowns")
    if bds is None and out.get("breakdown") is not None:
        bds = [out["breakdown"]]
    if bds is not None and (not isinstance(bds, list) or not (1 <= len(bds) <= 3)):
        fails.append("breakdowns: 1〜3 個のリスト")
        bds = []
    for bi, bd in enumerate(bds or []):
        bn = f"breakdowns[{bi}]"
        ok = isinstance(bd, dict) and isinstance(bd.get("basis"), str) and isinstance(bd.get("items"), list) and bd.get("unit") in ("百万円", "千円", "円", "億円")
        if not ok or not (2 <= len(bd["items"]) <= 12):
            fails.append(f"{bn}: {{basis, unit (百万円/千円/円/億円), items: 2〜12 件}} の形")
            continue
        u = {"百万円": 10**6, "千円": 10**3, "円": 1, "億円": 10**8}[bd["unit"]]
        raw = set(src.raw) | {v / u for v in src.mixed if (v / u).is_integer()}
        tot = 0.0
        tot_pri, n_pri = 0.0, 0
        rem = [it for it in bd["items"] if isinstance(it, dict) and it.get("remainder")]
        if rem:   # 「それ以外」: 金額は機械が 連結の売上 − ほかの項目 で入れる (書き手は amount を書かない)
            c_rev = pack["cons"].get("revenue", {})
            others = [it for it in bd["items"] if isinstance(it, dict) and not it.get("remainder")]
            if len(rem) != 1 or not c_rev.get("cur") or not all(isinstance(it.get("amount"), (int, float)) for it in others):
                fails.append(f"{bn}: remainder は 1 項目だけ (ほかの項目には amount が要る)")
                continue
            rem[0]["amount"] = round(c_rev["cur"] / u - sum(it["amount"] for it in others), 3)
            if rem[0]["amount"] <= 0:
                fails.append(f"{bn}: ほかの項目の合計が連結の売上を超えている")
                continue
            if all(isinstance(it.get("amountPrior"), (int, float)) for it in others) and c_rev.get("pri"):
                rem[0]["amountPrior"] = round(c_rev["pri"] / u - sum(it["amountPrior"] for it in others), 3)
            else:
                rem[0].pop("amountPrior", None)
        for j, it in enumerate(bd["items"]):
            if not isinstance(it, dict) or not isinstance(it.get("label"), str) or not isinstance(it.get("amount"), (int, float)):
                fails.append(f"{bn}.items[{j}]: label と amount (数) が要る")
                continue
            so = it.get("sumOf")
            # 消去・調整の行をいくつか足して 1 行にする時は、sumOf にマイナスの数字を書ける (表の △70 は 70 として本文にある。6724)
            in_raw = lambda x, _neg=bool(re.search(r"調整|消去", it["label"])): float(x) in raw or (x < 0 and _neg and float(-x) in raw)
            if so:
                if not isinstance(so, list) or not all(isinstance(x, (int, float)) and in_raw(x) for x in so) or abs(sum(so) - it["amount"]) > 0.5:
                    fails.append(f"{bn}.items[{j}]: sumOf の数字が本文に無いか、合計が amount と違う")
            elif it.get("remainder"):
                pass
            elif float(it["amount"]) not in raw and not (it["amount"] < 0 and re.search(r"調整|消去", it["label"]) and float(-it["amount"]) in raw):
                fails.append(f"{bn}.items[{j}]: 金額 {it['amount']:,} が有報の本文に無い (いくつかを足した項目は sumOf に元の数字を書く)")
            if flat(it["label"]) not in src.flat and not it["label"].startswith("その他"):
                warns.append(f"{bn}.items[{j}]: label 「{it['label']}」が有報に無い言葉")
            texts.append((f"{bn}.items[{j}].label", it["label"] + "。"))
            tot += it["amount"] * u
            if "areas" in it and not (isinstance(it["areas"], list) and all(x in AREAS for x in it["areas"])):
                fails.append(f"{bn}.items[{j}]: areas は {'/'.join(AREAS)} の配列")
            if "amountPrior" in it:   # 前期の金額 (表に前期の列がある時)。入れるなら全部の項目に
                ap, sop = it["amountPrior"], it.get("sumOfPrior")
                if not isinstance(ap, (int, float)):
                    fails.append(f"{bn}.items[{j}]: amountPrior は数")
                elif sop:
                    if not isinstance(sop, list) or not all(isinstance(x, (int, float)) and in_raw(x) for x in sop) or abs(sum(sop) - ap) > 0.5:
                        fails.append(f"{bn}.items[{j}]: sumOfPrior の数字が本文に無いか、合計が amountPrior と違う")
                    else:
                        tot_pri += ap * u
                elif it.get("remainder") or ap == 0:
                    # 0 は、今期に加わった項目で前期の欄が「－」の時 (ANA の NCA収入)。0 を誤って入れても、前期の合計が
                    # 前期の連結の売上と合うかの検査 (下) で落ちる (2026-12-24)
                    tot_pri += ap * u
                elif float(ap) not in raw and not (ap < 0 and re.search(r"調整|消去", it["label"]) and float(-ap) in raw):
                    fails.append(f"{bn}.items[{j}]: 前期の金額 {ap:,} が有報の本文に無い (足した項目は sumOfPrior に元の数字を書く)")
                else:
                    tot_pri += ap * u
                n_pri += 1
        rev = pack["cons"].get("revenue", {}).get("cur")
        if rev and not P.close(tot, rev, 0.002):   # 1% だと小さい項目 (その他・調整) を抜いても通ってしまう
            fails.append(f"{bn}: 合計 {P.fmt_yen(tot)} が連結の売上 {P.fmt_yen(rev)} と合わない (全部の項目を入れる)")
        if n_pri:
            rev_pri = pack["cons"].get("revenue", {}).get("pri")
            if n_pri != len(bd["items"]):
                fails.append(f"{bn}: amountPrior は全部の項目に入れるか、全部やめる ({n_pri}/{len(bd['items'])} 件にだけある)")
            elif rev_pri and not P.close(tot_pri, rev_pri, 0.002):
                fails.append(f"{bn}: 前期の合計 {P.fmt_yen(tot_pri)} が前期の連結の売上 {P.fmt_yen(rev_pri)} と合わない (合わない時は amountPrior を全部やめる)")
        if len(bd["basis"]) > 20:
            fails.append(f"{bn}.basis: 20字以内 (例 「製品別」「顧客別」「地域別」)")
    rel = related_companies(pack)
    sv = standalone_values(pack)
    for name, t in texts:
        if rel:
            check_relations(name, t, rel, fails)
        if sv:
            check_standalone(name, t, sv, fails)
    check_share_names(out, src, fails)
    for name, t in texts:
        check_numbers(name, t, src, calc_vals, fails, warns)
        check_words(name, t, src, fails)
        check_hanzi(name, t, src, fails)
        if not name.startswith(("drivers", "breakdown")):
            check_style(name, t, fails, end_mark=name != "headline")
    for name, t in texts:   # 取引のつながりの表は全部ではない (表で書いている会社だけ) → 社数を言い切らない
        for sent in re.findall(r"[^。]+", nk(t)):
            if re.search(r"主な顧客(に|として)挙げ", sent) and re.search(r"\d+社", sent) and "少なくとも" not in sent:
                fails.append(f"{name}: 「{sent.strip()[:40]}…」— 主な顧客に挙げている会社の表は全部ではないので「少なくとも◯社」と書く")
    alltext = nk(" ".join(t for _, t in texts))
    for c in calc_vals:
        if nk(c["text"]).lstrip("約") not in alltext:
            warns.append(f"calcs の「{c['text']}」が文中に出てこない")
    if fails:
        return fails, warns, None
    return fails, warns, final_shape(pack, out)


def final_shape(pack: dict, out: dict) -> dict:
    """保存する形。表の数字は束 (XBRL) から入れる"""
    s = pack["segments"]
    rk = s.get("revKey")
    rows = {r["name"]: r for r in s.get("rows", []) if r["role"] in ("seg", "other")}
    tot, base_kind = P.share_base(pack) if rows else (None, None)
    ptot, pbase_kind = P.profit_base(pack)
    segs = []
    written = {x["name"]: x for x in out["segments"]}
    order = list(written)
    if s.get("nSeg", 0) >= 2:
        order = [n for n in rows if n in written] + [n for n in rows if n not in written and rows[n]["role"] == "other"]
    for n in order:
        w = written.get(n, {})
        e = {"name": n}
        r = rows.get(n) if s.get("nSeg", 0) >= 2 else None
        if r and s.get("revenueMatch"):
            g = lambda k, per="cur": r.get(k, {}).get(per)  # noqa: E731
            num = {"revenue": g(rk), "revenuePrior": g(rk, "pri"), "revenueTotal": g("revTotal") if rk != "revTotal" else None,
                   "revenueShare": round(g(rk) / tot * 100, 1) if tot and g(rk) is not None else None}
            if s.get("profitMatch"):
                base = g("revTotal") or g(rk)
                num.update({"profit": g("profit"), "profitPrior": g("profit", "pri"),
                            # 売上がごく小さい「その他」は利益率が -600% などになる → ±100% を超えたら出さない
                            "margin": (lambda m: m if abs(m) <= 100 else None)(round(g("profit") / base * 100, 1)) if base and g("profit") is not None and rk != "gross" else None,
                            "profitShare": round(g("profit") / ptot * 100, 1) if ptot and g("profit") is not None
                            and not (pbase_kind == "consolidated_ex_other" and r["role"] == "other") else None})
            num.update({"revenueTotalPrior": g("revTotal", "pri") if rk != "revTotal" else None, "assets": g("assets"), "depreciation": abs(g("dep")) if g("dep") is not None else None,   # 減価償却費をマイナスで出す会社がある (日立建機は事業で符号が違う)
                        
                        # 会社が XBRL で「設備投資等の概要」の事業別に付けた数字が、事業の設備投資の全額でない会社がある
                        # (愛三工業は主力製品の分だけ)。見直しで分かった時は out に omitSegmentCapex (理由) を書き、事業の設備投資を出さない。2026-12-24
                        "capex": None if out.get("omitSegmentCapex") else g("capex"), "assetIncrease": g("assetAdd"), "rnd": g("rnd"), "employees": g("employees")})
            e.update({k: v for k, v in num.items() if v is not None})
        for k in ("business", "products", "customers", "position", "strengths", "numbers", "numbersQuotes", "areas"):
            if w.get(k):
                e[k] = w[k]
        segs.append(e)
    c = pack["cons"]
    res = {
        "code": pack["code"], "name": pack["name"], "fy": int(pack["periodEnd"][:4]), "periodEnd": pack["periodEnd"],
        "docId": pack["docId"], "written": datetime.date.today().isoformat(),
        "source": "有価証券報告書 (事業の内容・経営方針・経営者による分析・セグメント情報・収益の分解)"
                  # 束に決算説明資料が入っていても、説明に 1 つも使っていない会社がある (アキレスは有報より後の期の資料で、中身も読み取れない)。
                  # 見直しで確かめた時は out に slidesUnused (理由) を書き、出典に資料の名前を出さない。2026-12-25
                  + ("・決算説明資料" if any("slides" in (t.get("tags") or []) for t in pack["texts"]) and not out.get("slidesUnused") else ""),
        "headline": out["headline"].strip(), "summary": out["summary"].strip(),
        "revenueName": pack["revenueName"],
        "segmentRevenueName": s.get("labels", {}).get(rk) or (P.SEG_LABEL.get(rk) if rk else None),
        # 事業ごとの利益の呼び名。表の合計の行と合わせた会社 (管理上の数字) は、会社の呼び名 (営業純益など) を使う
        "segmentProfitName": ((s.get("labels", {}).get("profit") or "セグメント利益") if s.get("profitMatch") == "segmentTotal" else s.get("profitBasis"))
        if s.get("profitMatch") else None,
        "reconciled": {"revenue": s.get("revenueMatch"), "profit": s.get("profitMatch")} if s.get("nSeg", 0) >= 2 else None,
        "profitShareBase": ("consolidated" if pbase_kind == "consolidated_ex_other" else pbase_kind) if s.get("nSeg", 0) >= 2 and s.get("profitMatch") else None,
        "profitShareNoOther": True if pbase_kind == "consolidated_ex_other" else None,
        "shareBase": base_kind if s.get("nSeg", 0) >= 2 and s.get("revenueMatch") else None,   # 売上の割合の分母: consolidated = 連結の売上 / segments = 事業の合計
        "total": {k: {"cur": c[k]["cur"], "pri": c[k].get("pri")} for k in ("revenue", "operatingIncome", "ordinaryIncome", "netIncome") if k in c},
        "segments": segs,
    }
    for k in ("points", "company", "drivers", "structure", "breakdowns", "calcs"):
        if out.get(k):
            res[k] = out[k]
    if out.get("breakdown") and not out.get("breakdowns"):
        res["breakdowns"] = [out["breakdown"]]
    if pack.get("peers"):
        res["peers"] = pack["peers"]
    if out.get("omitCustomerLinks"):   # 主な相手先が個人の氏名の会社は、相手先の一覧を出さない (export.py が見る)。2026-12-25
        res["omitCustomerLinks"] = True
    return {k: v for k, v in res.items() if v is not None}


def main() -> int:
    ap = argparse.ArgumentParser(description="書いた説明を材料と突き合わせる")
    ap.add_argument("codes", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--apply", action="store_true", help="通ったものを final/ に保存する")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--report")
    args = ap.parse_args()
    codes = sorted(p.stem for p in OUT.glob("*.json")) if args.all else args.codes
    if not codes:
        print("証券コードを指定する (または --all)")
        return 2
    if args.apply:
        FINAL.mkdir(parents=True, exist_ok=True)
    n_pass = n_fail = 0
    rep = {}
    for code in codes:
        fails, warns, saved = check_one(code)
        rep[code] = {"fails": fails, "warns": warns}
        if fails:
            n_fail += 1
            print(f"FAIL {code}")
            for f in fails:
                print(f"   - {f}")
            for w in warns:
                print(f"   ・WARN {w}")
        else:
            n_pass += 1
            if not args.quiet or warns:
                print(f"PASS {code}" + (f"  (WARN: {'; '.join(warns)})" if warns else ""))
            if args.apply:
                (FINAL / f"{code}.json").write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"--- PASS {n_pass} / FAIL {n_fail} (全 {len(codes)})")
    if args.report:
        Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())

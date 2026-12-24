#!/usr/bin/env python3
"""注記の表 (文章) から、事業ごとの売上・利益を読む。

米国基準の会社 (コマツ・キヤノン・富士フイルム・オムロン・野村・オリックス) やリコーは、セグメントの表に
XBRL の軸つきの数字が無く、数字は「連結財務諸表注記」の文章の中の表にしかない。
ここでは、その表を「見出しの列 = 事業の名前」「行 = 売上・利益」の形として読み、pack.parse() の結果に
足し込む。読んだ数字は pack.build_segments の照合 (事業の合計 = 表の合計の列 = 連結の数字) を通る。
合わなければ pack.build 側で捨てる (= 数字なしのまま)。

会社ごとの読み方 (どの節の、どの行か) は segtext_hints.json に書く。足す時は、有報の表を自分の目で見て行の名前を写す。
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

HINTS_FILE = Path(__file__).resolve().parent / "segtext_hints.json"
TAGS = {"rev": "TextSegmentRevenueExternal", "revInter": "TextSegmentRevenueIntersegment", "revTotal": "TextSegmentRevenueTotal",
        "profit": "TextSegmentProfit"}
KEYS = {"rev": "revExt", "revInter": "revInter", "revTotal": "revTotal", "profit": "profit"}
_hints = None


def hints() -> dict:
    global _hints
    if _hints is None:
        _hints = json.loads(HINTS_FILE.read_text(encoding="utf-8")) if HINTS_FILE.exists() else {}
    return _hints


def norm(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


def num(s: str):
    s = unicodedata.normalize("NFKC", s).strip().replace(",", "")
    m = re.fullmatch(r"([△▲\-−])?\s*(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    v = float(m.group(2))
    return -v if m.group(1) else v


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.split(" | ")]


def period_of(line: str, start_year: int, end_year: int, max_term: int | None) -> str | None:
    """行が「どの期の表か」を言っていれば cur / pri を返す"""
    t = unicodedata.normalize("NFKC", line)
    if "当連結会計年度" in t and "前連結会計年度" not in t:
        return "cur"
    if "前連結会計年度" in t and "当連結会計年度" not in t:
        return "pri"
    m = re.search(r"至\s*(20\d\d)年|(20\d\d)年\s*\d+月期", t)   # 日付が書いてあれば、それで決める (「第89期（自 … 至 2026年3月31日）」)
    if m and len(re.findall(r"20\d\d年\s*\d+月期", t)) <= 1 and len(re.findall(r"至\s*20\d\d年", t)) <= 1:
        y = int(m.group(1) or m.group(2))
        return "cur" if y == end_year else "pri" if y == end_year - 1 else None
    m = re.search(r"第(\d+)期", t)
    if m and max_term and not re.search(r"第\d+期.*第\d+期", t):
        n = int(m.group(1))
        return "cur" if n == max_term else "pri" if n == max_term - 1 else None
    m = re.fullmatch(r"\s*(20\d\d)年度[\s|()（）百万円単位:：]*", t)
    if m:
        y = int(m.group(1))
        return "cur" if y == start_year else "pri" if y == start_year - 1 else None
    return None


def _role(cell: str, hint: dict) -> str:
    n = norm(cell)
    for role in ("other", "adj", "total", "cons", "skip"):
        if n in [norm(x) for x in hint.get(role, [])]:
            return role
    if re.fullmatch(r"(計|合計|小計|報告セグメント計)", n):
        return "total"
    if re.fullmatch(r"連結(合計|計)?", n):
        return "cons"
    if re.search(r"消去|調整|全社", n):
        return "adj"
    if re.fullmatch(r"その他", n):
        return "other"
    return "seg"


def read_cols(lines: list[str], hint: dict, sy: int, ey: int) -> dict:
    """見出しの列が事業の名前の表。返り値: {(役割, 列の名前): {項目: {cur/pri: 値}}}"""
    terms = [int(x) for x in re.findall(r"第(\d+)期", unicodedata.normalize("NFKC", "\n".join(lines)))]
    max_term = max(terms) if terms else None
    want = {norm(v): k for k, v in hint["rows"].items()}          # 行の名前 → rev / revInter / profit
    known = {norm(x) for x in hint.get("names", {})} | {norm(x) for k in ("other", "adj", "total", "cons") for x in hint.get(k, [])}
    out: dict = {}
    head = None
    per = None
    for i, line in enumerate(lines):
        p = period_of(line, sy, ey, max_term)
        if p:
            per = p
        cs = cells(line)
        if len(cs) >= 3 and not cs[0]:
            hs = [c for c in cs[1:] if c]
            if hs and all(re.fullmatch(r"[（(]?(百万円|千円|億円)[）)]?", norm(h)) for h in hs):
                continue                                         # 単位だけの行 (オリックス)
            if sum(1 for h in hs if norm(h) in known or _role(h, hint) != "seg") >= 2 or (known and sum(1 for h in hs if norm(h) in known) >= 1 and len(hs) >= 2):
                head = hs
            else:
                head = None
            continue
        if not head or not cs or norm(cs[0]) not in want or per is None:
            continue
        vals = [c for c in cs[1:] if c]
        if len(vals) != len(head):
            continue
        item = want[norm(cs[0])]
        for h, v in zip(head, vals):
            role = _role(h, hint)
            if role == "skip":
                continue
            x = num(v)
            if x is None:
                continue
            out.setdefault((role, norm(h)), {}).setdefault(item, {}).setdefault(per, x)
    return out


def read_rows(lines: list[str], hint: dict, sy: int, ey: int) -> dict:
    """行が事業の名前で、列が前期・当期の表 (富士フイルム)。事業の行のあとに「売上高 計」のような合計の行が来る"""
    want = {norm(v): k for k, v in hint["rows"].items()}          # 合計の行の名前 → rev / profit
    adj = {norm(v): k for k, v in hint.get("adjRows", {}).items()}
    cons = {norm(v): k for k, v in hint.get("consRows", {}).items()}
    out: dict = {}
    cols = None
    block: list[tuple[str, list]] = []
    for line in lines:
        cs = cells(line)
        if len(cs) < 2:
            block = []
            continue
        hs = [c for c in cs[1:] if c]
        ps = [period_of(h, sy, ey, None) for h in hs]
        if hs and all(ps):
            cols = ps
            if cs[0]:
                block = []
            continue
        if not cols:
            continue
        vals = [num(c) for c in cs[1:] if c]
        if len(vals) != len(cols) or any(v is None for v in vals):
            block = []
            continue
        key = norm(cs[0])
        if key in want:
            item = want[key]
            if block and all(abs(sum(b[1][j] for b in block) - vals[j]) < 0.5 for j in range(len(cols))):
                for name, vs in block:
                    for j, per in enumerate(cols):
                        out.setdefault((_role(name, hint), norm(name)), {}).setdefault(item, {}).setdefault(per, vs[j])
                for j, per in enumerate(cols):
                    out.setdefault(("total", "計"), {}).setdefault(item, {}).setdefault(per, vals[j])
            block = []
        elif key in adj or key in cons:
            role, item = ("adj", adj[key]) if key in adj else ("cons", cons[key])
            for j, per in enumerate(cols):
                out.setdefault((role, key), {}).setdefault(item, {}).setdefault(per, vals[j])
            block = []
        elif re.search(r"計$", key):
            block = []
        else:
            block.append((cs[0], vals))
    return out


def inject(p: dict, code: str, html2text) -> dict | None:
    """pack.parse() の結果 p に、表から読んだ数字を足す。足したら {"chosen": {...}, "block": タグ名} を返す"""
    hint = hints().get(code)
    if not hint:
        return None
    raw = p["texts"].get(hint["block"])
    if not raw or not p.get("periodEnd"):
        return None
    lines = html2text(raw).splitlines()
    if hint.get("after"):
        i = next((k for k, l in enumerate(lines) if re.search(hint["after"], l)), None)
        if i is None:
            return None
        lines = lines[i:]
    if hint.get("until"):
        j = next((k for k, l in enumerate(lines) if k > 0 and re.search(hint["until"], l)), None)
        if j is not None:
            lines = lines[:j]
    sy, ey = int((p.get("periodStart") or p["periodEnd"])[:4]), int(p["periodEnd"][:4])
    got = (read_rows if hint.get("layout") == "rows" else read_cols)(lines, hint, sy, ey)
    segs = [k for k in got if k[0] in ("seg", "other")]
    if len(segs) < 2 or not any("rev" in got[k] or "revTotal" in got[k] for k in segs):
        return None
    unit = float(hint.get("unit", 1_000_000))
    names = {norm(k): v for k, v in hint.get("names", {}).items()}
    by_label = {norm(p["lab"].get(m) or ""): m for m in p["order"] if p["lab"].get(m)}
    roles = p.setdefault("roleOverride", {})
    for n, (role, cell) in enumerate(got):
        full = names.get(cell, cell)
        if role in ("seg", "other"):
            mem = by_label.get(norm(full))
            if mem is None:   # 見出しが短い呼び名の時 (「プリンティング」→「プリンティングビジネスユニット」): 前から同じ名前が 1 つだけならそれ
                pre = [m for lb, m in by_label.items() if lb.startswith(norm(full)) and len(norm(full)) >= 3]
                mem = pre[0] if len(pre) == 1 else None
            if mem is None:
                mem = f"TextSegment{n}Member"
                p["lab"][mem] = full
        else:
            mem = {"adj": "TextAdjustmentMember", "total": "TextSegmentTotalMember", "cons": "TextConsolidatedMember"}[role]
            p["lab"][mem] = {"adj": "調整額", "total": "計", "cons": "連結"}[role]
        roles[mem] = {"seg": "seg", "other": "other", "adj": "adj", "total": "total_rep", "cons": "total"}[role]
        if mem not in p["seg"]:
            p["order"].append(mem)
        for item, v in got[(role, cell)].items():
            p["seg"][mem][TAGS[item]] = {per: x * unit for per, x in v.items()}
    for item, label in hint["rows"].items():
        p["lab"][TAGS[item]] = hint.get("labels", {}).get(item) or re.sub(r"^[\s(（]*[\d①-⑳]+[)）.．]?\s*|^[①-⑳]\s*", "", label).strip()
    return {"chosen": {KEYS[item]: TAGS[item] for item in hint["rows"]}, "block": hint["block"]}

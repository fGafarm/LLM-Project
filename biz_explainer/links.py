#!/usr/bin/env python3
"""
【役割】全社の束 (in/*.json) の「主要な顧客ごとの情報」(売上の 10% 以上を占める相手) の表を読み、
        会社どうしの売り買いのつながり (誰が誰を主な顧客に挙げているか) を links.json にまとめる。
        pack.py は、これがあれば束に「この会社を主な顧客に挙げている上場会社」を足す (業界の構造の材料)
【呼び出し元】手動 (pack.py --all の後)。その後もう一度 pack.py を回すと束に入る
【状態】2026-12-23 新規。表で書いている会社だけ (IFRS の会社は文章で書くことが多く、ここでは取れない)

単位は表の近くの「単位」から取り、無ければ「主要な顧客は売上の 1 割以上」という決まりから逆算する
(金額 ÷ 連結の売上 が 5%〜100% になる単位を選ぶ)。合わないものは捨てる。
"""
import collections
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack as P  # noqa: E402

HEAD = re.compile(r"主要な顧客(ごと|毎)の情報|主要な顧客に関する情報")
STOP = re.compile(r"^【|報告セグメントごとの|減損損失|のれん|^[（(]?\d+[)）]?\s*(主要な)?地域|^[（(]?(注|のれん)")
NOT_NAME = re.compile(r"^[\d,.\s]+$|売上債権|移転される|顧客との契約|^個人$|会計年度|事業年度|税引前|当期末残高|当期償却額|減損損失|のれん|未償却残高|顧客の名称|相手先|氏名|^計$|合計|外部顧客|売上高|売上収益|営業収益|経常収益|^(日本|国内|海外|アジア|ヨーロッパ|アメリカ|欧州|北米|米州|中国|米国|中南米|オセアニア|アフリカ|中東)(地域)?$|その他|^―$|^-$|該当|ありません|省略")
UNITS = (("百万円", 10**6), ("千円", 10**3), ("円", 1))
# 名前が同じだけで、同じ会社だと束から確かめられない組 (売り手の証券コード, 相手の名前を norm_name に通した物)。
# 上場会社に結び付けない。阿波製紙の主な顧客「株式会社サンコー」は、プレス部品の 6964 サンコーの束に紙の仕入れの記述が無い。2026-12-29
NOT_SAME = {("3896", "サンコー")}


def norm_name(n: str) -> str:
    n = unicodedata.normalize("NFKC", n)
    n = re.sub(r"\(.*?\)|（.*?）", "", n)
    n = re.sub(r"株式会社|㈱|\(株\)|有限会社|合同会社|及びその(グループ|関係|子)会社.*$|およびその(グループ|関係|子)会社.*$|グループ$|\s", "", n)
    return n.lower()


def parse_company(pack: dict) -> list[dict]:
    note = next((t["text"] for t in pack["texts"] if t["title"].startswith("セグメント情報")), "")
    ms = list(HEAD.finditer(note))
    rev = pack["cons"].get("revenue", {}).get("cur")
    if not ms or not rev:
        return []
    chunk = note[ms[-1].end():ms[-1].end() + 2500]   # 最後の見出し = 当期の表 (前期 → 当期の順に並ぶ)
    unit_m = re.search(r"単位\s*[:：]?\s*(百万円|千円|円)", unicodedata.normalize("NFKC", chunk[:300]))
    rows = []
    started = False
    mode = None   # 1 つの見出しの下に前期と当期の表が並ぶ会社がある (並ぶ順は会社による)。行ごとにどちらの表かを覚える
    side = None   # 前期と当期が 1 つの表の列として横に並ぶ会社 ("pc" = 前期が左・"cp" = 当期が左)。
    #               2 列目をそのまま取ると前期の金額を当期の売上で割ってしまう (5027 の Google 9,237 は前期の金額。2026-12-26)
    for line in chunk.split("\n"):
        if "|" in line and side is None:
            pp = re.search(r"前(連結会計年度|事業年度|期)", line)
            cc = re.search(r"当(連結会計年度|事業年度|期)", line)
            if pp and cc:
                side = "pc" if pp.start() < cc.start() else "cp"
                continue
        if side and "|" in line:
            cells = [c.strip() for c in line.split("|") if c.strip()]
            if len(cells) < 2:
                continue
            started = True
            name = cells[0]
            vals = [unicodedata.normalize("NFKC", c).replace(",", "") for c in cells[1:]]
            vals = [v for v in vals if re.fullmatch(r"\d+|[－―\-‐—ー]", v)]   # 割合 (13.95 など) の列は数えない
            if NOT_NAME.search(name) or len(vals) != 2:
                continue
            amt = vals[1] if side == "pc" else vals[0]
            if not re.fullmatch(r"\d{2,}", amt):
                continue   # 当期は「－」(主な顧客ではなくなった)
            seg = next((c for c in cells[1:] if not re.fullmatch(r"[\d,.%－―\-‐—ー]+", unicodedata.normalize("NFKC", c).replace(",", ""))), None)
            rows.append({"name": name, "raw": int(amt), "mode": "cur", "segment": seg})
            continue
        if re.match(r"\s*[（(]?注", line) and "|" not in line:
            continue   # 表の下の注。前期の表の注の後ろに当期の表が続くことがあるので、ここでは止めない
        if STOP.search(line) and (started or "【" in line):
            break
        if "|" not in line:
            pm = re.match(r"\s*(当|前)(連結会計年度|事業年度|期)", line)
            if pm:
                mode = "cur" if pm.group(1) == "当" else "pri"
                continue
            if started and len(rows) >= 1 and len(line) > 60:
                break
            continue
        cells = [c.strip() for c in line.split("|") if c.strip()]
        if len(cells) < 2:
            continue
        started = True
        name, amt = cells[0], unicodedata.normalize("NFKC", cells[1]).replace(",", "")
        if NOT_NAME.search(name) or not re.fullmatch(r"\d{2,}", amt):
            continue
        rows.append({"name": name, "raw": int(amt), "mode": mode,
                     "segment": cells[2] if len(cells) > 2 and not re.fullmatch(r"[\d,.%]+", cells[2]) else None})
    if side:   # 名前の欄が空で、セグメント名だけが左に来た行は、上の行の相手先の別のセグメントの分 (7296 の本田技研工業の「四輪事業」)
        segs = {r["segment"] for r in rows if r["segment"]}
        merged = []
        for r in rows:
            if merged and r["segment"] is None and r["name"] in segs:
                merged[-1]["raw"] += r["raw"]
                merged[-1]["segment"] = "、".join(x for x in (merged[-1]["segment"], r["name"]) if x)
                continue
            merged.append(r)
        rows = merged
    if any(r["mode"] == "cur" for r in rows):
        rows = [r for r in rows if r["mode"] == "cur"]
    elif any(r["mode"] is None for r in rows):
        rows = [r for r in rows if r["mode"] is None]
    else:
        rows = []   # 前期の表しか読めなかった (当期の売上で割ると割合が違ってしまう)
    for r in rows:
        r.pop("mode")
    last = {}
    for r in rows:   # それでも同じ名前が 2 回あれば、後ろ (当期) を残す
        last[(r["name"], r["segment"])] = r
    rows = list(last.values())
    out = []
    for r in rows:
        cand = [(u, k) for u, k in UNITS if (not unit_m or unit_m.group(1) == u) and 0.05 <= r["raw"] * k / rev <= 1.0]
        if len(cand) != 1:
            continue
        r["amount"] = r["raw"] * cand[0][1]
        r["share"] = round(r["amount"] / rev * 100, 1)
        out.append(r)
    return out


def main() -> int:
    tab = P.site_table()
    by_name = {}
    for t, r in tab.items():
        by_name.setdefault(norm_name(r["name"]), t)
    links = collections.defaultdict(list)     # 顧客の証券コード → [売り手]
    named = collections.Counter()
    sellers = {}
    n_co = 0
    for p in sorted(P.IN.glob("*.json")):
        pack = json.loads(p.read_text(encoding="utf-8"))
        rows = parse_company(pack)
        if not rows:
            continue
        n_co += 1
        sellers[pack["code"]] = []
        for r in rows:
            key = norm_name(r["name"])
            tick = None if (pack["code"], key) in NOT_SAME else by_name.get(key)
            named[r["name"]] += 1
            e = {"name": r["name"], "ticker": tick, "amount": r["amount"], "share": r["share"], "segment": r["segment"]}
            sellers[pack["code"]].append(e)
            if tick and tick != pack["code"]:
                links[tick].append({"seller": pack["code"], "sellerName": P.short_name(pack["name"]), "amount": r["amount"], "share": r["share"],
                                    "segment": r["segment"], "periodEnd": pack["periodEnd"]})
    for t in links:
        links[t].sort(key=lambda x: -x["amount"])
    out = {"customersOf": sellers, "sellersTo": links}
    (P.WORK / "links.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"主要な顧客を表で書いている会社 {n_co}・顧客の行 {sum(len(v) for v in sellers.values())}・相手が上場会社と分かった行 {sum(len(v) for v in links.values())}"
          f"・主な顧客に挙げられている上場会社 {len(links)}")
    top = sorted(links.items(), key=lambda x: -len(x[1]))[:15]
    for t, v in top:
        print(f"  {t} {P.short_name(tab[t]['name'])}: {len(v)} 社 (例 {v[0]['sellerName']} {P.fmt_yen(v[0]['amount'])} {v[0]['share']}%)")
    print("上場会社に結び付かなかった名前の上位:", [(n, c) for n, c in named.most_common(60) if not by_name.get(norm_name(n))][:25])
    return 0


if __name__ == "__main__":
    sys.exit(main())

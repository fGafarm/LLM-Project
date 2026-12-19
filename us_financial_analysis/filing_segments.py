"""
【役割】書類ごとの XBRL から、事業セグメント別・地域別・製品サービス別の売上 (と営業利益) を読む → edgar_data/filing_segments/{ticker}.json
【呼び出し元】手動 (fetch_filing_xbrl.py の後)。サイトの生成 (StockFlow/scripts/generate_us_tw_companies.py) がこの出力を読む
【状態】2026-12-19 新規。一覧: us_financial_analysis/README.md

companyfacts は「軸なし」の数値だけなので、内訳は書類の XBRL (軸つきの数値) から読む。
読むのは 3 つの軸:
  事業セグメント us-gaap:StatementBusinessSegmentsAxis / 地域 srt:StatementGeographicalAxis / 製品・サービス srt:ProductOrServiceAxis

**出すのは検算に通った内訳だけ。** 内訳の合計が、同じ書類の連結の売上 (軸なしの数値) と一致 (0.5% 以内) した時だけ採る。
- 親子の重なり (製品 = iPhone + Mac + … と「製品」自身) は、軸の親子 (def) を見て「いちばん細かい階層」か「いちばん上の階層」で合うほうを採る。
  親子が読めない書類は、合計がぴったり一致する組み合わせを探す (1 通りに決まる時だけ)
- セグメント間の消去・全社 (ConsolidationItemsAxis) がある会社は、それを足して連結に一致するかを見る
- 営業利益は、同じ顔ぶれで「セグメントの合計 + 全社・消去 = 連結の営業利益」が成り立つ時だけ付ける
合わなかった会社は理由を記録して何も出さない (--report)。

1 つの 10-K には 3 年分の内訳が入っている。会社ごとのファイルは年度 (期末日) をキーに持ち、新しい書類を読むたびに足していく
(同じ期末日は新しい書類の数字で上書き = 組替後の数字)。

Usage:
    python filing_segments.py --report ../logs/us_enrich_YYYYMMDD/filing_segments_report.json
    python filing_segments.py --tickers AAPL,MSFT --show
"""
import argparse
import datetime
import gzip
import itertools
import json
import re
import sys
import xml.etree.ElementTree as ET
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
from us_tag_mapping import PL_TAGS  # noqa: E402

XBRL_DIR = config.EDGAR_DATA_DIR / "filing_xbrl"
OUT_DIR = config.EDGAR_DATA_DIR / "filing_segments"
PARSER_VERSION = 1

XI = "{http://www.xbrl.org/2003/instance}"
XD = "{http://xbrl.org/2006/xbrldi}"
LK = "{http://www.xbrl.org/2003/linkbase}"
XL = "{http://www.w3.org/1999/xlink}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

AXES = {"business": "us-gaap:StatementBusinessSegmentsAxis", "geographic": "srt:StatementGeographicalAxis",
        "product": "srt:ProductOrServiceAxis"}
CONS_AXIS = "srt:ConsolidationItemsAxis"
OPSEG = "us-gaap:OperatingSegmentsMember"
REV_TAGS = list(dict.fromkeys(PL_TAGS["revenue"] + ["Revenues", "SalesRevenueNet"]))
OI_TAGS = ["OperatingIncomeLoss"]
TOL = 0.005          # 内訳の合計と連結の差 (丸めの範囲)
MAX_ROWS = 25        # これより細かい内訳は表にしない (店舗別・契約別など)

# 国コード (country:XX) と、地域・製品の標準メンバーの日本語
COUNTRY_JA = {
    "US": "米国", "CA": "カナダ", "MX": "メキシコ", "BR": "ブラジル", "AR": "アルゼンチン", "CL": "チリ", "CO": "コロンビア", "PE": "ペルー",
    "GB": "英国", "DE": "ドイツ", "FR": "フランス", "IT": "イタリア", "ES": "スペイン", "NL": "オランダ", "BE": "ベルギー", "CH": "スイス",
    "SE": "スウェーデン", "NO": "ノルウェー", "DK": "デンマーク", "FI": "フィンランド", "IE": "アイルランド", "AT": "オーストリア", "PL": "ポーランド",
    "PT": "ポルトガル", "LU": "ルクセンブルク", "CZ": "チェコ", "HU": "ハンガリー", "GR": "ギリシャ", "TR": "トルコ", "RU": "ロシア", "UA": "ウクライナ",
    "IL": "イスラエル", "SA": "サウジアラビア", "AE": "アラブ首長国連邦", "QA": "カタール", "EG": "エジプト", "ZA": "南アフリカ", "NG": "ナイジェリア",
    "CN": "中国", "JP": "日本", "KR": "韓国", "TW": "台湾", "HK": "香港", "SG": "シンガポール", "IN": "インド", "ID": "インドネシア", "TH": "タイ",
    "MY": "マレーシア", "PH": "フィリピン", "VN": "ベトナム", "AU": "オーストラリア", "NZ": "ニュージーランド", "PR": "プエルトリコ", "BM": "バミューダ",
    "KY": "ケイマン諸島", "PA": "パナマ", "CR": "コスタリカ", "DO": "ドミニカ共和国", "KZ": "カザフスタン", "MO": "マカオ", "MT": "マルタ", "RO": "ルーマニア",
}
MEMBER_JA = {
    "us-gaap:NonUsMember": "米国以外", "srt:AmericasMember": "米州", "srt:NorthAmericaMember": "北米", "srt:SouthAmericaMember": "南米",
    "srt:LatinAmericaMember": "中南米", "srt:EuropeMember": "欧州", "srt:AsiaMember": "アジア", "srt:AsiaPacificMember": "アジア太平洋",
    "us-gaap:EMEAMember": "欧州・中東・アフリカ", "srt:AfricaMember": "アフリカ", "us-gaap:MiddleEastMember": "中東", "srt:MiddleEastMember": "中東",
    "us-gaap:EuropeanUnionMember": "EU", "us-gaap:ProductMember": "製品", "us-gaap:ServiceMember": "サービス",
    "us-gaap:ProductAndServiceOtherMember": "その他", "us-gaap:AllOtherSegmentsMember": "その他のセグメント",
    "us-gaap:CorporateAndOtherMember": "全社・その他", "us-gaap:CorporateNonSegmentMember": "全社", "us-gaap:CorporateMember": "全社",
    "us-gaap:ServiceOtherMember": "その他サービス", "us-gaap:SubscriptionAndCirculationMember": "サブスクリプション",
    "us-gaap:LicenseMember": "ライセンス", "us-gaap:AdvertisingMember": "広告", "us-gaap:RoyaltyMember": "ロイヤルティ",
    "us-gaap:TechnologyServiceMember": "技術サービス", "us-gaap:MaintenanceMember": "保守", "us-gaap:FinancialServiceMember": "金融サービス",
    "us-gaap:FranchiseMember": "フランチャイズ", "us-gaap:HotelOwnedMember": "直営ホテル", "us-gaap:OccupancyMember": "客室",
    "us-gaap:FoodAndBeverageMember": "飲食", "us-gaap:RealEstateMember": "不動産", "us-gaap:OilAndGasMember": "石油・ガス",
    "us-gaap:NaturalGasProductionMember": "天然ガス", "us-gaap:ElectricityMember": "電力", "us-gaap:HealthCareMember": "ヘルスケア",
    "us-gaap:CargoAndFreightMember": "貨物", "us-gaap:PassengerMember": "旅客", "us-gaap:ShippingAndHandlingMember": "配送",
}
# 会社が自分で付けた名前のうち、よくある地域名の日本語 (ラベルの文字で引く)
LABEL_JA = {
    "united states": "米国", "u.s.": "米国", "us": "米国", "usa": "米国", "domestic": "国内 (米国)", "international": "海外", "foreign": "海外",
    "non-u.s.": "米国以外", "non-us": "米国以外", "outside united states": "米国以外", "outside the united states": "米国以外",
    "outside u.s.": "米国以外", "rest of world": "その他の地域", "rest of the world": "その他の地域", "other": "その他", "all other": "その他",
    "other countries": "その他の国", "other international": "その他の海外", "other foreign": "その他の海外", "other foreign countries": "その他の国",
    "all other countries": "その他の国", "americas": "米州", "north america": "北米", "south america": "南米", "latin america": "中南米",
    "europe": "欧州", "asia": "アジア", "asia pacific": "アジア太平洋", "asia-pacific": "アジア太平洋", "apac": "アジア太平洋", "emea": "欧州・中東・アフリカ",
    "europe, middle east and africa": "欧州・中東・アフリカ", "greater china": "中華圏", "china": "中国", "japan": "日本", "canada": "カナダ",
    "mexico": "メキシコ", "united kingdom": "英国", "germany": "ドイツ", "france": "フランス", "india": "インド", "australia": "オーストラリア",
    "korea": "韓国", "south korea": "韓国", "taiwan": "台湾", "brazil": "ブラジル", "israel": "イスラエル", "middle east": "中東", "africa": "アフリカ",
    "rest of asia pacific": "その他のアジア太平洋", "products": "製品", "product": "製品", "services": "サービス", "service": "サービス",
    "corporate and other": "全社・その他", "corporate": "全社", "other segments": "その他のセグメント", "all other segments": "その他のセグメント",
}


def _qname(href: str) -> str:
    """lab/def の loc の href (…#us-gaap_ProductMember) → us-gaap:ProductMember"""
    frag = href.rsplit("#", 1)[-1]
    pre, _, name = frag.partition("_")
    return f"{pre}:{name}" if name else frag


def _load(d: Path, kind: str) -> ET.Element | None:
    p = d / f"{kind}.xml.gz"
    if not p.exists():
        return None
    try:
        return ET.fromstring(gzip.decompress(p.read_bytes()))
    except ET.ParseError:
        return None


def read_labels(roots: list[ET.Element]) -> dict[str, str]:
    """メンバーの表示名。短い名前 (terseLabel) → 標準の名前の順で、英語のもの"""
    out: dict[str, tuple[int, str]] = {}
    for root in roots:
        for link in root.iter(LK + "labelLink"):
            locs = {l.get(XL + "label"): _qname(l.get(XL + "href", "")) for l in link.iter(LK + "loc")}
            labs: dict[str, list[tuple[int, str]]] = {}
            for lb in link.iter(LK + "label"):
                if (lb.get(XML_LANG) or "en").lower()[:2] != "en" or not (lb.text or "").strip():
                    continue
                role = (lb.get(XL + "role") or "").rsplit("/", 1)[-1]
                rank = {"terseLabel": 0, "label": 1, "verboseLabel": 2}.get(role)
                if rank is not None:
                    labs.setdefault(lb.get(XL + "label"), []).append((rank, lb.text.strip()))
            for arc in link.iter(LK + "labelArc"):
                q = locs.get(arc.get(XL + "from"))
                for cand in labs.get(arc.get(XL + "to"), []):
                    if q and (q not in out or cand[0] < out[q][0]):
                        out[q] = cand
    return {q: v[1] for q, v in out.items()}


def read_parents(roots: list[ET.Element]) -> dict[str, set[str]]:
    """軸の中のメンバーの親子 (def の domain-member)。子 → 親たち"""
    par: dict[str, set[str]] = {}
    for root in roots:
        for link in root.iter(LK + "definitionLink"):
            locs = {l.get(XL + "label"): _qname(l.get(XL + "href", "")) for l in link.iter(LK + "loc")}
            for arc in link.iter(LK + "definitionArc"):
                if not (arc.get(XL + "arcrole") or "").endswith("domain-member"):
                    continue
                a, b = locs.get(arc.get(XL + "from")), locs.get(arc.get(XL + "to"))
                if a and b and a != b:
                    par.setdefault(b, set()).add(a)
    return par


def _ancestors(m: str, par: dict[str, set[str]]) -> set[str]:
    seen, stack = set(), list(par.get(m, ()))
    while stack:
        x = stack.pop()
        if x not in seen:
            seen.add(x)
            stack.extend(par.get(x, ()))
    return seen


def clean_label(q: str, labels: dict[str, str]) -> str:
    s = labels.get(q)
    if not s:
        s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", q.split(":", 1)[-1])
    s = re.sub(r"\s*\[(?:Member|Domain)\]\s*$", "", s, flags=re.I).strip()
    s = re.sub(r"\s+(?:Member|Domain)$", "", s).strip()
    t = re.sub(r"\s+(?:Reportable\s+|Operating\s+|Business\s+)?Segments?$", "", s, flags=re.I).strip()
    return t or s


def name_ja(q: str, label: str) -> str | None:
    if q.startswith("country:"):
        return COUNTRY_JA.get(q.split(":", 1)[1])
    return MEMBER_JA.get(q) or LABEL_JA.get(label.lower().strip())


def read_instance(root: ET.Element) -> tuple[dict, dict]:
    """(文脈, 数値)。数値は {タグ: [(文脈id, 値, decimals)]} で、売上と営業利益のタグだけ"""
    ctx = {}
    for c in root.iter(XI + "context"):
        if next(c.iter(XD + "typedMember"), None) is not None:
            continue
        dims = tuple(sorted((m.get("dimension"), (m.text or "").strip()) for m in c.iter(XD + "explicitMember")))
        p = c.find(XI + "period")
        if p is None:
            continue
        s, e = p.findtext(XI + "startDate"), p.findtext(XI + "endDate")
        if not s or not e:
            continue
        ctx[c.get("id")] = (dims, s.strip()[:10], e.strip()[:10])
    want = set(REV_TAGS) | set(OI_TAGS)
    facts: dict[str, list] = {}
    for el in root:
        ns, _, tag = el.tag[1:].partition("}")
        if tag not in want or "us-gaap" not in ns or el.get("contextRef") not in ctx:
            continue
        try:
            v = float((el.text or "").strip())
        except ValueError:
            continue
        facts.setdefault(tag, []).append((el.get("contextRef"), v, el.get("decimals")))
    return ctx, facts


def _days(s: str, e: str) -> int:
    return (datetime.date.fromisoformat(e) - datetime.date.fromisoformat(s)).days


def _near(a: float, b: float) -> bool:
    return abs(a - b) <= max(abs(b) * TOL, 1.0)


def pick_members(vals: dict[str, float], total: float, extra: float, par: dict[str, set[str]]) -> tuple[list[str], str] | None:
    """合計 (+ 全社・消去 extra) が連結 total に合うメンバーの組。(メンバー, どう選んだか)"""
    ms = [m for m in vals if vals[m] != 0] or list(vals)
    if not ms:
        return None
    anc = {m: _ancestors(m, par) & set(ms) for m in ms}
    leaves = [m for m in ms if not any(m in anc[o] for o in ms if o != m)]
    roots = [m for m in ms if not anc[m]]
    for cand, how in ((ms, "all"), (leaves, "leaves"), (roots, "roots")):
        if cand and _near(sum(vals[m] for m in cand) + extra, total):
            return cand, how
    # 親子が読めない・合わない時: ぴったり一致する組み合わせが 1 通りだけならそれ (いちばん細かい組)
    if 2 <= len(ms) <= 14:
        hits = []
        for r in range(len(ms), 1, -1):
            for comb in itertools.combinations(ms, r):
                if abs(sum(vals[m] for m in comb) + extra - total) < 0.5:
                    hits.append(comb)
            if hits:
                break
        if len(hits) == 1:
            return list(hits[0]), "exact"
    return None


def parse_filing(d: Path) -> dict:
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    res = {"ticker": meta["ticker"], "cik": meta["cik"], "accession": meta["accession"], "filed": meta.get("filed"),
           "years": {}, "why": {}}
    inst = _load(d, "instance")
    if inst is None:
        res["why"]["_"] = "XBRL が読めない"
        return res
    link_roots = [r for r in (_load(d, "lab"), _load(d, "def"), _load(d, "xsd")) if r is not None]
    labels, par = read_labels(link_roots), read_parents(link_roots)
    ctx, facts = read_instance(inst)

    # 年度 (12か月の期間) ごとに、タグ → {軸の組: 値}
    by_period: dict[tuple[str, str], dict[str, dict[tuple, float]]] = {}
    for tag, arr in facts.items():
        for cid, v, _dec in arr:
            dims, s, e = ctx[cid]
            if not (340 <= _days(s, e) <= 385):
                continue
            by_period.setdefault((s, e), {}).setdefault(tag, {})[dims] = v
    ends = sorted({e for (_s, e) in by_period}, reverse=True)[:4]
    for (s, e), tags in sorted(by_period.items(), key=lambda x: x[0][1], reverse=True):
        if e not in ends:
            continue
        totals = {t: v[()] for t, v in tags.items() if t in REV_TAGS and () in v and v[()] > 0}
        if not totals:
            res["why"][e] = "連結の売上 (軸なし) が無い"
            continue
        oi_total = next((tags[t][()] for t in OI_TAGS if t in tags and () in tags[t]), None)
        year = {"periodStart": s}
        for key, axis in AXES.items():
            best = None
            for tag in REV_TAGS:
                if tag not in tags:
                    continue
                plain = {d[0][1]: v for d, v in tags[tag].items() if len(d) == 1 and d[0][0] == axis}
                seg = {next(m for a, m in d if a == axis): v for d, v in tags[tag].items()
                       if len(d) == 2 and (CONS_AXIS, OPSEG) in d and any(a == axis for a, _ in d)}
                cons = {d[0][1]: v for d, v in tags[tag].items() if len(d) == 1 and d[0][0] == CONS_AXIS and d[0][1] != OPSEG}
                cands = [(plain, 0.0, "plain"), (seg, 0.0, "opseg")]
                # 全社・消去 (ConsolidationItemsAxis) を足すと連結に合う形。「セグメント合計」を別名で置いている会社があるので
                # (コカ・コーラの MaterialReconcilingItems = 各セグメントの合計)、合計そのものと同じ値のメンバーは足さない
                seg_sum = sum(seg.values())
                cons_use = {m: v for m, v in cons.items() if not _near(v, seg_sum) or len(seg) < 2}
                if seg and cons_use:
                    keys = list(cons_use)
                    for r in range(len(keys), 0, -1):
                        for comb in itertools.combinations(keys, r):
                            cands.append((seg, sum(cons_use[k] for k in comb), "opseg+cons"))
                        if len(keys) > 6:
                            break
                # 2 つの軸の掛け合わせだけで出している会社 (地域 × セグメント など): もう一方の軸で合計する
                for other in AXES.values():
                    if other == axis:
                        continue
                    cross: dict[str, float] = {}
                    for d, v in tags[tag].items():
                        if len(d) == 2 and {a for a, _ in d} == {axis, other}:
                            m = next(mm for a, mm in d if a == axis)
                            cross[m] = cross.get(m, 0.0) + v
                    if len(cross) >= 2:
                        cands.append((cross, 0.0, "cross"))
                for vals, extra, kind in cands:
                    if len(vals) < 2:
                        continue
                    for ttag, total in [(tag, totals[tag])] if tag in totals else list(totals.items()):
                        got = pick_members(vals, total, extra, par)
                        if got and 2 <= len(got[0]) <= MAX_ROWS:
                            best = (tag, ttag, total, vals, extra, kind, got)
                            break
                    if best:
                        break
                if best:
                    break
            if not best:
                if any(any(a == axis for a, _ in d) for t in REV_TAGS if t in tags for d in tags[t]):
                    res["why"].setdefault(e, {}) if isinstance(res["why"].get(e), dict) or e not in res["why"] else None
                    if isinstance(res["why"].get(e), dict):
                        res["why"][e][key] = "内訳はあるが合計が連結と合わない"
                continue
            tag, ttag, total, vals, extra, kind, (members, how) = best
            rows = [{"member": m, "name": clean_label(m, labels), "revenue": vals[m]} for m in members]
            for r in rows:
                ja = name_ja(r["member"], r["name"])
                if ja:
                    r["nameJa"] = ja
            # 営業利益: 同じ顔ぶれで「セグメント合計 + 全社・消去 = 連結」が成り立つ時だけ
            if oi_total is not None:
                for ot in OI_TAGS:
                    if ot not in tags:
                        continue
                    if kind == "plain":
                        ov = {d[0][1]: v for d, v in tags[ot].items() if len(d) == 1 and d[0][0] == axis}
                    else:
                        ov = {next(m for a, m in d if a == axis): v for d, v in tags[ot].items()
                              if len(d) == 2 and (CONS_AXIS, OPSEG) in d and any(a == axis for a, _ in d)}
                    if not all(m in ov for m in members):
                        continue
                    osum = sum(ov[m] for m in members)
                    # 「セグメント合計」を別名で置いたメンバーは足さない (売上と同じ扱い)
                    ocons = sum(v for d, v in tags[ot].items() if len(d) == 1 and d[0][0] == CONS_AXIS and d[0][1] != OPSEG
                                and not _near(v, osum))
                    if _near(osum + ocons, oi_total) or _near(osum, oi_total):
                        for r in rows:
                            r["operatingIncome"] = ov[r["member"]]
                        adj = oi_total - sum(ov[m] for m in members)
                        if abs(adj) > max(abs(oi_total) * TOL, 1.0):
                            year.setdefault("operatingIncomeAdjustment", {})[key] = adj
                        break
            rows.sort(key=lambda r: -r["revenue"])
            block = {"rows": rows, "total": total, "tag": tag, "how": f"{kind}/{how}"}
            if extra:
                block["adjustment"] = extra
            year[key] = block
        if any(k in year for k in AXES):
            year["revenueTotal"] = max(totals.values())
            if oi_total is not None:
                year["operatingIncomeTotal"] = oi_total
            res["years"][e] = year
    res["why"] = {k: v for k, v in res["why"].items() if v}
    return res


def process(d_str: str) -> dict:
    d = Path(d_str)
    try:
        return parse_filing(d)
    except Exception as e:  # noqa: BLE001  1社の失敗で止めない
        return {"ticker": d.parent.name, "error": f"{type(e).__name__}: {e}", "years": {}, "accession": d.name}


def merge_save(res: dict) -> bool:
    """会社ごとのファイルに年度を足す。同じ期末日は、後から提出された書類の数字を残す"""
    p = OUT_DIR / f"{res['ticker']}.json"
    cur = {"ticker": res["ticker"], "cik": res.get("cik"), "years": {}, "filings": {}}
    if p.exists():
        try:
            cur = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    cur.setdefault("filings", {})[res["accession"]] = {"filed": res.get("filed"), "parser": PARSER_VERSION,
                                                       "years": sorted(res["years"])}
    for end, y in res["years"].items():
        old = cur["years"].get(end)
        if old and (old.get("filed") or "") > (res.get("filed") or ""):
            continue
        cur["years"][end] = dict(y, accession=res["accession"], filed=res.get("filed"))
    p.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    return bool(res["years"])


def main() -> int:
    ap = argparse.ArgumentParser(description="書類の XBRL からセグメント別・地域別・製品別の売上を読む")
    ap.add_argument("--tickers", help="カンマ区切り (既定: 取ってある書類すべて)")
    ap.add_argument("--redo", action="store_true", help="読み済みの書類も読み直す")
    ap.add_argument("--show", action="store_true", help="読んだ内訳を表示する")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--report", help="会社ごとの結果 (採れた軸・採れない理由) を JSON で書く")
    args = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    want = {t.strip().upper() for t in args.tickers.split(",")} if args.tickers else None
    todo = []
    for mp in sorted(XBRL_DIR.glob("CIK*/*/meta.json")):
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if m.get("status") != "ok" or (want and m["ticker"] not in want):
            continue
        if not args.redo:
            p = OUT_DIR / f"{m['ticker']}.json"
            if p.exists():
                try:
                    f = json.loads(p.read_text(encoding="utf-8")).get("filings", {}).get(m["accession"])
                    if f and f.get("parser") == PARSER_VERSION:
                        continue
                except Exception:  # noqa: BLE001
                    pass
        todo.append(str(mp.parent))
    print(f"読む書類: {len(todo)}")
    report, n_any = {}, 0
    count = {k: 0 for k in AXES}
    with Pool(max(1, args.workers)) as pool:
        for i, res in enumerate(pool.imap_unordered(process, todo, chunksize=4), 1):
            if "error" in res and "cik" not in res:
                report[res["ticker"] + "/" + res["accession"]] = {"error": res["error"]}
                continue
            got = merge_save(res)
            n_any += got
            latest = res["years"][max(res["years"])] if res["years"] else {}
            for k in AXES:
                count[k] += k in latest
            report[res["ticker"]] = {"accession": res["accession"], "years": {e: [k for k in AXES if k in y] for e, y in res["years"].items()},
                                     "why": res.get("why")}
            if args.show:
                for e, y in sorted(res["years"].items(), reverse=True):
                    print(f"== {res['ticker']} {e} 連結 {y['revenueTotal']:,.0f}")
                    for k in AXES:
                        if k in y:
                            print(f"  [{k}] {y[k]['how']} 調整 {y[k].get('adjustment', 0):,.0f}")
                            for r in y[k]["rows"]:
                                print(f"     {r['revenue']:>18,.0f}  {r.get('operatingIncome', '')!s:>16}  {r['name']}  {r.get('nameJa', '')}")
                if res.get("why"):
                    print("  why:", res["why"])
            if i % 500 == 0:
                print(f"  {i}/{len(todo)} 内訳あり {n_any} {count}", flush=True)
    print(f"done: {len(todo)} 書類 → 内訳が1つでも採れた {n_any} 社 / 最新年度の軸別 {count}")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
【役割】「何で稼いでいるか」の説明を書くための材料を、有報の XBRL (ZIP) から会社ごとに 1 束にまとめる。
        - 数字の表: 連結の売上・利益、事業セグメントごとの売上・利益・資産・設備投資など (当期・前期)。
          セグメントの合計が連結の数字と合うかを確かめ、合わないものは「未照合」と印を付ける
        - 本文: 事業の内容・経営方針・経営者による分析・セグメント注記・収益の分解・重要な契約 など (表は行の形を残す)
        - 同じ業種の会社の並び (サイトのデータから)
【呼び出し元】手動。書く人 (Claude のサブエージェント) が in/{code}.txt を読み、検査 (check.py) が in/{code}.json を使う
【状態】2026-12-23 新規。xbrl_store・サイトのデータには書かない (読むだけ)。出力は output/biz_explainer/ (git 管理外)

使い方:
  .venv/bin/python biz_explainer/pack.py 7203 6902        # その会社だけ
  .venv/bin/python biz_explainer/pack.py --all            # 全社 (並列)
  .venv/bin/python biz_explainer/pack.py --stats          # 済みの束から、照合できた社数などを数える
"""
from __future__ import annotations

import argparse
import collections
import html
import json
import os
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PDF = ROOT / "pdf_xbrl"
SITE = ROOT / "StockFlow" / "frontend" / "public" / "data"
WORK = ROOT / "output" / "biz_explainer"
IN = WORK / "in"

XBRLI = "{http://www.xbrl.org/2003/instance}"
XBRLDI = "{http://xbrl.org/2006/xbrldi}"
LINK = "{http://www.xbrl.org/2003/linkbase}"
XLINK = "{http://www.w3.org/1999/xlink}"
XSI_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"

# セグメントの表の項目 → タグ (先に書いたものを優先)
SEG_TAGS = {
    "revExt": ["RevenuesFromExternalCustomers", "RevenueFromExternalCustomersIFRS", "SalesToExternalCustomersIFRS",
               "RevenueFromExternalCustomers2IFRS"],
    "revInter": ["TransactionsWithOtherSegments", "IntersegmentRevenueIFRS", "IntersegmentSalesIFRS", "IntersegmentRevenue2IFRS"],
    "revTotal": ["NetSales", "RevenueIFRS", "NetSalesIFRS", "OperatingRevenue1", "Revenue2IFRS", "OrdinaryIncomeBNK",
                 "RevenueFromContractsWithCustomers"],
    "gross": ["GrossProfitIFRS", "GrossProfit"],
    "profit": ["OperatingIncome", "OperatingProfitLossIFRS", "SegmentProfitLossIFRS", "OrdinaryIncome", "BusinessProfitLossIFRS",
               "ProfitLossBeforeTaxIFRS", "ProfitLossAttributableToOwnersOfParentIFRS", "ProfitLossAttributableToOwnersOfParent"],
    "assets": ["Assets", "AssetsIFRS"],
    "dep": ["DepreciationSegmentInformation", "DepreciationAndAmortizationOperatingExpensesIFRS"],
    "capex": ["CapitalExpendituresOverviewOfCapitalExpendituresEtc"],                      # 「設備投資等の概要」のセグメント別
    "assetAdd": ["IncreaseInPropertyPlantAndEquipmentAndIntangibleAssets", "CapitalExpendituresIFRS",   # セグメント注記の「固定資産の増加額」
                 "IncreaseInPropertyPlantAndEquipmentAndIntangibleAssetsIFRS", "AdditionsToNonCurrentAssetsIFRS"],
    "rnd": ["ResearchAndDevelopmentExpensesResearchAndDevelopmentActivities"],
    "impairment": ["ImpairmentLossEL", "ImpairmentLossesPLIFRS", "ImpairmentLossesSegmentInformation", "ImpairmentLossSegmentInformation"],
    "employees": ["NumberOfEmployees"],
}
SEG_LABEL = {"gross": "売上総利益", "revExt": "外部顧客への売上", "revInter": "セグメント間の売上", "revTotal": "売上 (セグメント間を含む)", "profit": "セグメント利益",
             "assets": "資産", "dep": "減価償却費", "capex": "設備投資", "assetAdd": "固定資産の増加額", "rnd": "研究開発費", "impairment": "減損損失", "employees": "従業員数"}
# 連結の数字 (軸なし)。先に書いたものを優先
CONS_TAGS = {
    "revenue": ["NetSales", "RevenueIFRS", "NetSalesIFRS", "OperatingRevenue1", "Revenue2IFRS", "OrdinaryIncomeBNK", "OperatingRevenue2",
                "RevenuesUSGAAPSummaryOfBusinessResults", "NetSalesSummaryOfBusinessResults", "RevenueIFRSSummaryOfBusinessResults",
                "OperatingRevenue1SummaryOfBusinessResults", "OrdinaryIncomeSummaryOfBusinessResults",
                "NetSalesIFRSSummaryOfBusinessResults", "OperatingRevenue2SummaryOfBusinessResults",
                "OperatingRevenueSEC", "OperatingRevenueRWY", "OperatingRevenueELE", "RevenuesFromExternalCustomers"],
    "operatingIncome": ["OperatingIncome", "OperatingProfitLossIFRS", "OperatingIncomeLossUSGAAPSummaryOfBusinessResults",
                        "OperatingProfitLossIFRSSummaryOfBusinessResults"],
    "ordinaryIncome": ["OrdinaryIncome", "OrdinaryIncomeLossSummaryOfBusinessResults"],
    "pretaxIncome": ["ProfitLossBeforeTaxIFRS", "IncomeBeforeIncomeTaxes", "ProfitLossBeforeTaxIFRSSummaryOfBusinessResults"],
    "businessProfit": ["BusinessProfitLossIFRS", "BusinessProfitIFRS"],
    "netIncome": ["ProfitLossAttributableToOwnersOfParent", "ProfitLossAttributableToOwnersOfParentIFRS",
                  "ProfitLossAttributableToOwnersOfParentSummaryOfBusinessResults",
                  "ProfitLossAttributableToOwnersOfParentIFRSSummaryOfBusinessResults", "ProfitLoss", "NetIncomeLossSummaryOfBusinessResults"],
    "totalAssets": ["Assets", "AssetsIFRS", "TotalAssetsSummaryOfBusinessResults", "TotalAssetsIFRSSummaryOfBusinessResults"],
    "employees": ["NumberOfEmployees"],
    "rnd": ["ResearchAndDevelopmentExpensesResearchAndDevelopmentActivities", "ResearchAndDevelopmentExpensesSGA"],
    "capex": ["CapitalExpendituresOverviewOfCapitalExpendituresEtc"],
}
CONS_LABEL = {"revenue": "売上高", "operatingIncome": "営業利益", "ordinaryIncome": "経常利益", "pretaxIncome": "税引前利益",
              "businessProfit": "事業利益", "netIncome": "親会社株主に帰属する当期純利益", "totalAssets": "総資産", "employees": "従業員数",
              "rnd": "研究開発費", "capex": "設備投資"}
REV_NAME = {"NetSales": "売上高", "RevenueIFRS": "売上収益", "NetSalesIFRS": "売上高", "OperatingRevenue1": "営業収益",
            "Revenue2IFRS": "収益", "OrdinaryIncomeBNK": "経常収益", "OperatingRevenue2": "営業収益",
            "OrdinaryIncomeSummaryOfBusinessResults": "経常収益", "OperatingRevenueSEC": "営業収益", "OperatingRevenueRWY": "営業収益",
            "OperatingRevenueELE": "営業収益", "OperatingRevenue1SummaryOfBusinessResults": "営業収益",
            "RevenueIFRSSummaryOfBusinessResults": "売上収益", "RevenuesUSGAAPSummaryOfBusinessResults": "売上高"}

STD_MEMBER = {  # 標準のメンバー → (役割, 呼び名)
    "ReportableSegmentsMember": ("total_rep", "報告セグメント計"),
    "TotalOfReportableSegmentsAndOthersMember": ("total", "合計"),
    "OperatingSegmentsNotIncludedInReportableSegmentsAndOtherRevenueGeneratingBusinessActivitiesMember": ("other", "その他"),
    "OtherReportableSegmentsMember": ("other", "その他"),
    "OtherOperatingSegmentsAxisMember": ("other", "その他"),
    "ReconcilingItemsMember": ("adj", "調整額"),
    "UnallocatedAmountsAndEliminationMember": ("adj", "全社・消去"),
    "CorporateSharedMember": ("corp", "全社 (共通)"),
}

# 本文の節: (見出し, タグに含まれる語 [どれか], 字数の上限)
SECTIONS = [
    ("事業の内容", ("DescriptionOfBusinessTextBlock",), 12000),
    ("経営方針、経営環境及び対処すべき課題等", ("BusinessPolicyBusinessEnvironmentIssuesToAddressEtcTextBlock",), 14000),
    ("経営者による財政状態、経営成績及びキャッシュ・フローの状況の分析", ("ManagementAnalysisOfFinancialPositionOperatingResultsAndCashFlowsTextBlock",), 26000),
    ("セグメント情報 (注記)", ("NotesSegmentInformation", "DescriptionOfReportableSegments", "MajorCustomers", "ProductsAndServices",
                       "GeographicalAreas", "GeographicArea", "SegmentInformation"), 16000),
    ("収益の分解 (注記)", ("NotesRevenue", "NotesSalesRevenues", "NotesNetSales", "DisaggregationOfRevenue", "RevenueFromContractsWithCustomers",
                    "NotesOperatingRevenue"), 9000),
    ("重要な契約等", ("CriticalContracts", "ImportantContracts", "MaterialContracts"), 5000),
    ("研究開発活動", ("ResearchAndDevelopmentActivitiesTextBlock",), 5000),
    ("設備投資等の概要", ("OverviewOfCapitalExpendituresEtcTextBlock",), 3000),
    ("事業等のリスク", ("BusinessRisksTextBlock",), 7000),
    ("売上原価明細書 (提出会社の単体)", ("DetailedScheduleOfCostOfSales", "ScheduleOfCostOfSales", "DetailedScheduleOfOperatingExpenses",
                             "ScheduleOfOperatingExpenses"), 3000),
    ("関係会社の状況", ("OverviewOfAffiliatedEntitiesTextBlock",), 5000),
]


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def zip_candidates() -> dict[str, list[str]]:
    """証券コード → 有報 (訂正でないもの) の ZIP を新しい順に。いちばん新しいのが会社の有報でない時
    (会社が出す投資信託の書類など。XBRL に会社の数字が無い) に、次の候補へ下がるために使う"""
    allz: dict[str, list[tuple]] = {}
    for y in ("2027", "2026", "2025", "2024"):
        d = PDF / y / "有報"
        if not d.is_dir():
            continue
        for f in os.listdir(d):
            if not f.endswith(".zip") or "訂正" in f:
                continue
            m = re.search(r"_(\d{8})_", f)
            if m:
                allz.setdefault(f.split("_")[0], []).append(((m.group(1), f), str(d / f)))
    return {c: [x[1] for x in sorted(v, reverse=True)] for c, v in allz.items()}


def latest_zips() -> dict[str, str]:
    """証券コード → いちばん新しい有報 (訂正でないもの) の ZIP"""
    best: dict[str, tuple] = {}
    for y in ("2027", "2026", "2025", "2024"):
        d = PDF / y / "有報"
        if not d.is_dir():
            continue
        for f in os.listdir(d):
            if not f.endswith(".zip") or "訂正" in f:
                continue
            m = re.search(r"_(\d{8})_", f)
            if not m:
                continue
            code = f.split("_")[0]
            key = (m.group(1), f)
            if code not in best or key > best[code][0]:
                best[code] = (key, str(d / f))
    return {c: v[1] for c, v in best.items()}


def html2text(h: str) -> str:
    """表の行と列を残して HTML を文字にする (表の 1 行 = 1 行、列は | で区切る)"""
    h = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", h)

    def row(m: re.Match) -> str:    # 1 行分のセルを 1 行にまとめる (セルの間の改行を消す)
        cells = re.findall(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]\s*>", m.group(1))
        return "\n" + " | ".join(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in cells) + " |\n"

    h = re.sub(r"(?is)<tr\b[^>]*>(.*?)</tr\s*>", row, h)
    h = re.sub(r"(?i)<br\s*/?>|</p\s*>|</div\s*>|</h\d\s*>|</li\s*>|</?table\b[^>]*>", "\n", h)
    h = re.sub(r"<[^>]+>", "", h)
    h = html.unescape(h).replace("　", " ").replace("\xa0", " ")
    out = []
    for line in h.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if "|" in line:
            cells = [c.strip() for c in line.split("|")]
            while cells and not cells[-1]:
                cells.pop()
            if not any(cells):
                continue
            if sum(1 for c in cells if c) == 1:      # 1 つしか中身の無い行は、ただの文として出す
                line = next(c for c in cells if c)
            else:
                line = " | ".join(cells)
        if line:
            out.append(line)
    return "\n".join(out)


def labels(z: zipfile.ZipFile) -> dict[str, str]:
    """会社が独自に作った項目 (セグメントのメンバーなど) の日本語名"""
    lab: dict[str, str] = {}
    for n in z.namelist():
        if "/PublicDoc/" in n and n.endswith("_lab.xml"):
            try:
                r = ET.fromstring(z.read(n))
            except ET.ParseError:
                continue
            loc, arcs, res = {}, [], {}
            for el in r.iter():
                t = el.tag
                if t == LINK + "loc":
                    loc[el.get(XLINK + "label")] = (el.get(XLINK + "href") or "").split("#")[-1]
                elif t == LINK + "labelArc":
                    arcs.append((el.get(XLINK + "from"), el.get(XLINK + "to")))
                elif t == LINK + "label" and (el.get(XLINK + "role") or "").endswith("/label"):
                    res[el.get(XLINK + "label")] = (el.text or "").strip()
            for f, to in arcs:
                if to in res and f in loc and res[to]:
                    lab[loc[f].rsplit("_", 1)[-1]] = res[to]
    return lab


def _num(s: str | None):
    if s is None:
        return None
    s = s.strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return int(v) if v == int(v) else v


def parse(zpath: str) -> dict:
    z = zipfile.ZipFile(zpath)
    inst = [n for n in z.namelist() if "/PublicDoc/" in n and n.endswith(".xbrl") and "jpcrp" in n.split("/")[-1]]
    if not inst:
        raise ValueError("no_inst")
    root = ET.fromstring(z.read(inst[0]))
    lab = labels(z)
    ctx = {}
    for c in root.iter(XBRLI + "context"):
        dims = {m.get("dimension").split(":")[-1]: m.text.split(":")[-1] for m in c.iter(XBRLDI + "explicitMember")}
        end = c.find(f"{XBRLI}period/{XBRLI}endDate")
        ins = c.find(f"{XBRLI}period/{XBRLI}instant")
        start = c.find(f"{XBRLI}period/{XBRLI}startDate")
        ctx[c.get("id")] = {"dims": dims, "end": (end.text if end is not None else ins.text if ins is not None else None),
                            "start": start.text if start is not None else None}
    seg = collections.defaultdict(lambda: collections.defaultdict(dict))   # member → tag → {cur/pri: v}
    order: list[str] = []
    cons = collections.defaultdict(dict)       # tag → {cur/pri: v}  (連結・軸なし)
    solo = collections.defaultdict(dict)       # tag → {cur/pri: v}  (単体)
    texts: dict[str, str] = {}
    dei: dict[str, str] = {}
    ifrs = False
    for el in root:
        tag = el.tag.split("}")[-1]
        cid = el.get("contextRef") or ""
        if el.get(XSI_NIL) == "true":
            continue
        if "IFRS" in tag:
            ifrs = True
        if tag.endswith("TextBlock"):
            if cid.startswith(("CurrentYear", "FilingDate")) and el.text and len(el.text) > len(texts.get(tag, "")):
                texts[tag] = el.text
            continue
        if el.tag.startswith("{http://disclosure.edinet-fsa.go.jp/taxonomy/jpdei"):
            if el.text:
                dei[tag] = el.text.strip()
            continue
        per = ("cur" if cid.startswith(("CurrentYearDuration", "CurrentYearInstant"))
               else "pri" if cid.startswith(("Prior1YearDuration", "Prior1YearInstant")) else None)
        if not per:
            continue
        v = _num(el.text)
        if v is None:
            continue
        d = ctx.get(cid, {}).get("dims", {})
        if not d:
            cons[tag].setdefault(per, v)
        elif d == {"ConsolidatedOrNonConsolidatedAxis": "NonConsolidatedMember"}:
            solo[tag].setdefault(per, v)
        elif set(d) == {"OperatingSegmentsAxis"}:
            mem = d["OperatingSegmentsAxis"]
            if mem not in seg:
                order.append(mem)
            seg[mem][tag].setdefault(per, v)
    cur = ctx.get("CurrentYearDuration") or {}
    return {"lab": lab, "seg": seg, "order": order, "cons": cons, "solo": solo, "texts": texts, "dei": dei, "ifrs": ifrs,
            "periodStart": cur.get("start"), "periodEnd": cur.get("end")}


def pick(table: dict, tags: list[str]):
    for t in tags:
        if t in table and "cur" in table[t]:
            return t, table[t]
    return None, {}


# 標準のタグ (会社の辞書に名前が無いもの) の呼び名。セグメントの「ほかの項目」に出す
STD_TAG_LABEL = {
    "AverageNumberOfTemporaryWorkers": "平均臨時雇用者数", "AmortizationOfGoodwillSGA": "のれん償却額", "Goodwill": "のれんの残高",
    "GoodwillBeforeOffsetting": "のれんの残高", "InvestmentsInEntitiesAccountedForUsingEquityMethod": "持分法適用会社への投資額",
    "InvestmentsAccountedForUsingEquityMethodIFRS": "持分法で会計処理されている投資", "EquityInEarningsLossesOfAffiliates": "持分法による投資損益",
    "ShareOfProfitLossOfInvestmentsAccountedForUsingEquityMethodIFRS": "持分法による投資損益", "InterestIncomeNOI": "受取利息",
    "InterestExpensesNOE": "支払利息", "Liabilities": "負債", "ExtraordinaryIncome": "特別利益", "ExtraordinaryLoss": "特別損失",
    "OperatingExpensesIFRS": "営業費用", "GrossProfit": "売上総利益", "GrossProfitIFRS": "売上総利益", "IncomeTaxExpense": "税金費用",
    "FinanceIncomeIFRS": "金融収益", "FinanceCostsIFRS": "金融費用", "InterestIncomeOIBNK": "資金運用収益", "InterestExpensesOEBNK": "資金調達費用",
}
# 会社が独自に作ったタグを、呼び名で見分ける
LABEL_RULES = [
    ("revExt", r"外部顧客"),
    ("revInter", r"セグメント間|内部(営業収益|売上|収益)"),
    ("revTotal", r"^(売上高|売上収益|営業収益|収益|経常収益|粗利益|業務粗利益|営業総収入|純営業収益|完成工事高)(合計|計)?$"),
    ("profit", r"セグメント(利益|損益)|^営業(利益|損益|純益)|^業務純益|^事業(利益|損益)|^経常(利益|損益)|^当期(純)?利益|^税引前(当期)?利益"),
]
BASIS_BY_TAG = {"OperatingIncome": "営業利益", "OperatingProfitLossIFRS": "営業利益", "OrdinaryIncome": "経常利益",
                "BusinessProfitLossIFRS": "事業利益", "ProfitLossBeforeTaxIFRS": "税引前利益",
                "ProfitLossAttributableToOwnersOfParentIFRS": "親会社の所有者に帰属する当期利益",
                "ProfitLossAttributableToOwnersOfParent": "親会社株主に帰属する当期純利益"}
BASIS_NAME = {"operatingIncome": "営業利益", "ordinaryIncome": "経常利益", "businessProfit": "事業利益", "pretaxIncome": "税引前利益",
              "netIncome": "当期純利益"}


def _clean(s: str) -> str:
    return re.sub(r"[\s　、,（）()\[\]【】]", "", s or "")


# 英語のメンバー名だけで「合計」「調整」と決めてよい語 (呼び名が無い時だけ使う)
_TOTAL_VOCAB = {"Total", "Sub", "Subtotal", "Reportable", "Reporting", "Segments", "Segment", "Operating", "Of", "Consolidated", "Business", "Businesses", "All", "Grand"}
_ADJ_VOCAB = {"Corporate", "Elimination", "Eliminations", "Eliminated", "Reconciling", "Reconciliation", "Reconciliations", "Unallocated", "Adjustment", "Adjustments",
              "Items", "Item", "Amounts", "Amount", "And", "Or", "Shared", "Expenses", "Intersegment", "Inter", "Segment", "Company", "Wide", "Assets", "Others", "Other",
              "Total", "Of", "Common"}
_ADJ_KEY = {"Elimination", "Eliminations", "Eliminated", "Reconciling", "Reconciliation", "Reconciliations", "Unallocated", "Adjustment", "Adjustments", "Corporate"}


def member_role(mem: str, label: str) -> str:
    """メンバーが「事業」か、合計・その他・調整かを決める。
    日本語の呼び名があれば呼び名で決める。英語の名前の一部 (Total…・Corporate…) では決めない
    (「トータルパックプロデュース事業」「コーポレートバンキング事業本部」を合計・調整と取り違えたため。2026-12-23)"""
    if mem in STD_MEMBER:
        return STD_MEMBER[mem][0]
    lb = _clean(re.sub(r"[（(]注[^）)]*[）)]|※\d*", "", label or ""))
    if re.search(r"(小計|合計|総計|セグメント計|部門計|事業計|連結|連結財務諸表計上額)$|^計$", lb) or (lb.endswith("計") and re.match(r"(Total|Subtotal)", mem)):
        return "total"
    if re.search(r"調整|消去|全社|配賦不能", lb):
        return "adj"
    if re.fullmatch(r"その他(の事業|事業|の?セグメント)?", lb):
        return "other"
    if re.search(r"[ぁ-んァ-ヶ一-龥]", lb):
        return "seg"
    toks = re.findall(r"[A-Z][a-z0-9]*|[a-z0-9]+", re.sub(r"Member$", "", mem))
    if toks and toks[0] in ("Total", "Subtotal") and all(t in _TOTAL_VOCAB for t in toks):
        return "total"
    if toks and all(t in _ADJ_VOCAB for t in toks) and any(t in _ADJ_KEY for t in toks):
        return "adj"
    if re.fullmatch(r"(All)?Other(s|Businesses|Segments?|ReportableSegments?)?(Member)?", mem):
        return "other"
    return "seg"


def close(a, b, tol=0.004) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= max(abs(b) * tol, 2_000_000)


def choose_tags(p: dict, mems: list[str]) -> dict[str, str]:
    """会社ごとに、表の各項目に使うタグを 1 つ決める (決まった名前 → 無ければ呼び名で)"""
    count = collections.Counter(t for m in mems for t, v in p["seg"][m].items() if "cur" in v)
    chosen: dict[str, str] = {}
    for key, tags in SEG_TAGS.items():
        for t in tags:
            if count.get(t):
                chosen[key] = t
                break
    for key, pat in LABEL_RULES:
        if key in chosen:
            continue
        cands = [(n, t) for t, n in count.items() if t not in chosen.values() and re.search(pat, _clean(p["lab"].get(t, "")))]
        if cands:
            chosen[key] = max(cands)[1]
    return chosen


def build_segments(p: dict, cons: dict) -> dict:
    """セグメントの表を作り、連結の数字 (同じタグの軸なしの値) と合うかを確かめる"""
    metas = []
    for mem in p["order"]:
        label = p["lab"].get(mem) or STD_MEMBER.get(mem, (None, None))[1] or p["lab"].get(mem.replace("Member", "")) or mem
        metas.append((mem, re.sub(r"\s+", "", label), member_role(mem, label)))
    seg_mems = [m for m, _, role in metas if role == "seg"]
    chosen = choose_tags(p, seg_mems or [m for m, _, _ in metas])
    rows = []
    for mem, name, role in metas:
        row = {"member": mem, "name": name, "role": role}
        for key, t in chosen.items():
            v = p["seg"][mem].get(t)
            if v and "cur" in v:
                row[key] = dict(v)
        if "revTotal" not in row and "revExt" in row and "revInter" in row:
            row["revTotal"] = {per: row["revExt"][per] + row["revInter"].get(per, 0) for per in row["revExt"]}
        extra = {}
        for t, v in p["seg"][mem].items():
            if t in chosen.values() or "cur" not in v:
                continue
            lb = p["lab"].get(t) or STD_TAG_LABEL.get(t)
            if lb:
                extra[re.sub(r"\s+", "", lb)] = dict(v)
        if extra:
            row["extra"] = extra
        rows.append(row)
    # 「その他」が 2 行に分かれている時 (会社の独自メンバーと標準メンバー) は 1 行にまとめる
    others = [r for r in rows if r["role"] == "other"]
    if len(others) > 1:
        main = others[0]
        for o in others[1:]:
            if not any(k in main for k in o if k not in ("member", "name", "role", "extra")):
                main.update({k: v for k, v in o.items() if k not in ("member", "name", "role")})
                rows.remove(o)
    out = {"rows": rows, "tags": chosen, "labels": {k: re.sub(r"\s+", "", p["lab"].get(t, "")) for k, t in chosen.items() if p["lab"].get(t)}}
    segs = [r for r in rows if r["role"] == "seg"]
    # 売上がセグメントごとに無く、売上総利益で出している会社 (総合商社など) は、売上総利益を大きさの物差しにする
    rev_key = next((k for k in ("revExt", "revTotal", "gross") if any(k in r for r in segs)), "revExt")
    out["revKey"] = rev_key
    out["nSeg"] = len([r for r in segs if rev_key in r])
    if not out["nSeg"]:
        return out

    def total(key, per, rs):
        vs = [r[key][per] for r in rs if key in r and per in r[key]]
        return sum(vs) if vs else None

    def adj_candidates(key, per):
        vs = [r[key][per] for r in rows if r["role"] in ("adj", "corp") and key in r and per in r[key]]
        cands = {0, *vs}
        if vs:
            cands.add(sum(vs))
        return cands

    def targets(key, per, generic):
        """照合の相手: 同じタグの軸なしの値 (= 表の「連結」の列) → 連結の代表的な数字 → 表の合計の行"""
        t = chosen.get(key)
        res = []
        if t and per in p["cons"].get(t, {}):
            res.append(("same", p["cons"][t][per]))
        for g in generic:
            if per in cons.get(g, {}):
                res.append((g, cons[g][per]))
        for r in rows:
            if r["role"] == "total" and key in r and per in r[key]:
                res.append(("segmentTotal", r[key][per]))
        return res

    def drop_subtotals(key):
        """合計が合わない時: 直前の何行かの合計と同じ値の行 (小計) を「事業」から外す"""
        changed = False
        seq = [r for r in rows if r["role"] == "seg" and key in r]
        for i, r in enumerate(seq):
            for j in range(0, i - 1):
                part = seq[j:i]
                if len(part) >= 2 and all(x["role"] == "seg" for x in part) and close(sum(x[key]["cur"] for x in part), r[key]["cur"], 0.0005):
                    r["role"] = "total"
                    changed = True
                    break
        return changed

    check = {}
    for attempt in (0, 1):
        segs = [r for r in rows if r["role"] == "seg"]
        others = [r for r in rows if r["role"] == "other"]
        for per in ("cur", "pri"):
            s = total(rev_key, per, segs + others)
            hit = tgt = None
            if s is not None:
                for name, c in targets(rev_key, per, ["revenue"]):
                    if any(close(s + a, c) for a in adj_candidates(rev_key, per)):
                        hit, tgt = name, c
                        break
            check[f"revenue_{per}"] = {"sum": s, "match": hit, "target": tgt if hit else None}
        if check["revenue_cur"]["match"] or attempt or not drop_subtotals(rev_key):
            break
    segs = [r for r in rows if r["role"] == "seg"]
    others = [r for r in rows if r["role"] == "other"]
    out["nSeg"] = len([r for r in segs if rev_key in r])
    if any("profit" in r for r in segs):
        ptag = chosen.get("profit")
        for per in ("cur", "pri"):
            s = total("profit", per, segs + others)
            hit = basis = ptgt = None
            if s is not None:
                for name, c in targets("profit", per, ["operatingIncome", "ordinaryIncome", "businessProfit", "pretaxIncome", "netIncome"]):
                    if any(close(s + a, c, 0.002) for a in adj_candidates("profit", per)):
                        hit, ptgt = name, c
                        basis = (BASIS_BY_TAG.get(ptag) or re.sub(r"\s+", "", p["lab"].get(ptag, "")) or "セグメント利益") if name == "same" \
                            else BASIS_NAME.get(name) or "セグメント利益の合計"
                        break
            check[f"profit_{per}"] = {"sum": s, "match": hit, "basis": basis, "target": ptgt if hit else None}
    out["check"] = check
    out["revenueMatch"] = check["revenue_cur"]["match"]
    out["profitMatch"] = check.get("profit_cur", {}).get("match")
    out["profitBasis"] = check.get("profit_cur", {}).get("basis")
    return out


def share_base(pack: dict) -> tuple[float | None, str]:
    """「売上の割合」の分母を決める。
    事業の合計が連結の売上とほぼ同じ (2% 以内) なら連結の売上 (「売上の◯%」と書いて、割り直しても合う)。
    そうでない会社 (セグメント間の取引が大きい・売上総利益で比べる・管理上の数字・調整額が大きい) は事業の合計"""
    s = pack["segments"]
    rk = s.get("revKey", "revExt")
    rows = [r for r in s.get("rows", []) if r["role"] in ("seg", "other")]
    tot = sum(r[rk]["cur"] for r in rows if rk in r) or None
    cons = (pack["cons"].get("revenue") or {}).get("cur")
    if tot and cons and s.get("revenueMatch") in ("same", "revenue") and abs(tot / cons - 1) <= 0.02:
        return cons, "consolidated"
    return tot, "segments"


def profit_base(pack: dict) -> tuple[float | None, str | None]:
    """「利益の割合」の分母。全部の事業が黒字の時だけ出す。
    事業の利益の合計が、照合で合った連結の利益と 2% 以内なら連結の利益 (「営業利益の◯%」と書いて、割り直しても合う)。
    全社費用などの調整が大きい会社・管理上の数字の会社は、事業の利益の合計"""
    s = pack["segments"]
    rows = [r for r in s.get("rows", []) if r["role"] in ("seg", "other")]
    pos = [r["profit"]["cur"] for r in rows if "profit" in r]
    if not pos or not all(x >= 0 for x in pos):
        return None, None
    tot = sum(pos)
    chk = (s.get("check") or {}).get("profit_cur") or {}
    tgt = chk.get("target")
    if tot and tgt and chk.get("match") not in (None, "segmentTotal") and abs(tot / tgt - 1) <= 0.02:
        return tgt, "consolidated"
    return tot or None, "segments"


# ---------- 表記 ----------

def fmt_yen(v, sign=False) -> str:
    """円 → 「45兆2,020億円」「8,518億円」「3億2,400万円」「8,300万円」 (下の位は四捨五入。会社が本文で書く形に合わせる)"""
    if v is None:
        return "—"
    neg = v < 0
    a = abs(int(v))

    def rnd(x: int, unit: int) -> int:
        return (x + unit // 2) // unit * unit

    if a >= 10**10:
        a = rnd(a, 10**8)
    elif a >= 10**8:
        a = rnd(a, 10**6)
    elif a >= 10**4:
        a = rnd(a, 10**4)
    if a >= 10**12:
        cho, oku = a // 10**12, (a % 10**12) // 10**8
        s = f"{cho:,}兆{oku:,}億円" if oku else f"{cho:,}兆円"
    elif a >= 10**10:
        s = f"{a // 10**8:,}億円"
    elif a >= 10**8:
        oku, man = a // 10**8, (a % 10**8) // 10**4
        s = f"{oku:,}億{man:,}万円" if man else f"{oku:,}億円"
    elif a >= 10**4:
        s = f"{a // 10**4:,}万円"
    else:
        s = f"{a:,}円"
    return ("△" if neg else "+" if sign else "") + s


def fmt_change(cur, pri) -> str:
    if cur is None or pri is None:
        return "—"
    if pri == 0:
        return "—"
    if pri < 0 and cur >= 0:
        return "黒字転換"
    if pri > 0 and cur < 0:
        return "赤字転落"
    if pri < 0 and cur < 0:
        return "赤字縮小" if cur > pri else "赤字拡大"
    r = (cur - pri) / pri * 100
    if r >= 100:
        return f"{cur / pri:.1f}倍"
    return f"{r:+.1f}%"


def fmt_pct(a, b) -> str:
    if a is None or not b:
        return "—"
    return f"{a / b * 100:.1f}%"


# ---------- 同じ業種の会社 ----------

_PEERS = None


def site_table() -> dict:
    """サイトのデータ (会社ごとの JSON) から、最新年度の売上・営業利益を集める (キャッシュする)"""
    global _PEERS
    if _PEERS is not None:
        return _PEERS
    cache = WORK / "site_table.json"
    if cache.exists() and cache.stat().st_mtime > (SITE / "index.json").stat().st_mtime:
        _PEERS = json.loads(cache.read_text(encoding="utf-8"))
        return _PEERS
    idx = json.loads((SITE / "index.json").read_text(encoding="utf-8"))
    rows = idx.get("companies") if isinstance(idx, dict) else idx
    tab = {}
    for r in rows:
        t = str(r.get("ticker") or "")
        if not re.fullmatch(r"\d{3}[0-9A-Z]", t):
            continue
        f = SITE / f"{t}.json"
        if not f.exists():
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        reps = [x for x in d.get("reports", []) if x.get("financialStatements")]
        if not reps:
            continue
        rep = max(reps, key=lambda x: x.get("year") or 0)
        pl = (rep.get("financialStatements") or {}).get("pl") or {}
        tab[t] = {"name": nfc(r.get("name") or d.get("companyName") or ""), "sector": r.get("sector"), "year": rep.get("year"),
                  "revenue": pl.get("revenue"), "operatingIncome": pl.get("operatingIncome"),
                  "ordinaryIncome": pl.get("ordinaryIncome"), "delisted": bool(r.get("delisted"))}
    WORK.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(tab, ensure_ascii=False), encoding="utf-8")
    _PEERS = tab
    return tab


def short_name(n: str) -> str:
    n = unicodedata.normalize("NFKC", n or "")
    return re.sub(r"\s+", "", re.sub(r"株式会社|\(株\)|㈱", "", n))


def peers(code: str) -> dict | None:
    tab = site_table()
    me = tab.get(code)
    if not me or not me.get("sector"):
        return None
    same = [(t, r) for t, r in tab.items() if r["sector"] == me["sector"] and r.get("revenue") and not r.get("delisted")]
    same.sort(key=lambda x: -x[1]["revenue"])
    rank = next((i for i, (t, _) in enumerate(same) if t == code), None)
    if rank is None:
        return None
    show = list(range(min(8, len(same))))
    for i in (rank - 1, rank, rank + 1):
        if 0 <= i < len(same) and i not in show:
            show.append(i)
    return {"sector": me["sector"], "count": len(same), "rank": rank + 1,
            "rows": [{"rank": i + 1, "ticker": same[i][0], "name": short_name(same[i][1]["name"]), "year": same[i][1]["year"],
                      "revenue": same[i][1]["revenue"], "operatingIncome": same[i][1].get("operatingIncome")} for i in sorted(show)]}


_LINKS = None


def links_for(code: str) -> dict | None:
    """links.py が作った「誰が誰を主な顧客に挙げているか」から、この会社の分を取る"""
    global _LINKS
    if _LINKS is None:
        f = WORK / "links.json"
        _LINKS = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    out = {}
    if _LINKS.get("customersOf", {}).get(code):
        out["customers"] = _LINKS["customersOf"][code]
    if _LINKS.get("sellersTo", {}).get(code):
        out["sellers"] = _LINKS["sellersTo"][code]
    return out or None


# ---------- 1 社分 ----------

def build(code: str, zpath: str) -> dict:
    p = parse(zpath)
    solo_only = not any(t in p["cons"] for t in ("NetSales", "RevenueIFRS", "OperatingIncome", "OrdinaryIncome", "Assets", "AssetsIFRS",
                                                 "NetSalesIFRS", "OperatingRevenue1", "OrdinaryIncomeBNK", "ProfitLoss", "ProfitLossIFRS"))
    base = p["solo"] if solo_only and p["solo"] else p["cons"]
    if solo_only:  # 連結を作っていない会社: 経営指標の欄 (軸なしで単体の数字が入る) も合わせて見る
        base = {**p["cons"], **p["solo"]}
    cons = {}
    for key, tags in CONS_TAGS.items():
        t, v = pick(base, tags)
        if t:
            cons[key] = {"tag": t, **v}
    segs = build_segments(p, cons)
    if "revenue" not in cons:   # 独自のタグで売上を出している会社 (トヨタなど)
        cand = [segs.get("tags", {}).get(k) for k in ("revExt", "revTotal")]
        cand += [t for t in base if re.search(r"^(NetSales|Revenues?|OperatingRevenues?\d?|SalesRevenues|TotalNetRevenues|NetRevenues?)"
                                              r"\w*(SummaryOfBusinessResults|KeyFinancialData)$", t)]
        cand += [t for t in base if re.fullmatch(r"(売上高|売上収益|営業収益|収益)(合計)?", _clean(p["lab"].get(t, "")))]
        for t in cand:
            if t and "cur" in base.get(t, {}):
                cons["revenue"] = {"tag": t, **base[t]}
                segs = build_segments(p, cons)
                break
    rtag = cons.get("revenue", {}).get("tag")
    rev_name = REV_NAME.get(rtag) or re.sub(r"^外部顧客(への|に対する)", "", _clean(p["lab"].get(rtag, ""))) or "売上高"
    if not re.fullmatch(r"(売上高|売上収益|営業収益|収益|経常収益|営業総収入|完成工事高)", rev_name):
        rev_name = "売上高"
    name = nfc(p["dei"].get("FilerNameInJapaneseDEI") or Path(zpath).name.split("_")[1])
    texts = []
    used = set()
    for title, pats, cap in SECTIONS:
        parts = []
        for tag, raw in p["texts"].items():
            if tag in used or not any(k in tag for k in pats):
                continue
            # 会計方針の長い説明 (収益の計上基準など) は分解の表ではないので、収益の節では後ろに回す
            used.add(tag)
            parts.append((tag, html2text(raw)))
        if not parts:
            continue
        flat = [(tag, t, re.sub(r"\s", "", t)) for tag, t in parts]
        parts = [(tag, t) for i, (tag, t, f) in enumerate(flat)
                 if not any(j != i and len(g) > len(f) and f[:400] in g for j, (_, _, g) in enumerate(flat))
                 and not any(j < i and g == f for j, (_, _, g) in enumerate(flat))]
        body = "\n\n".join(t for _, t in parts)
        cut = len(body) > cap
        texts.append({"title": title, "tags": [t for t, _ in parts], "text": body[:cap], "truncated": cut, "fullLength": len(body)})
    slides = WORK / "slides" / f"{code}.txt"
    if slides.exists():   # fetch_slides.py が取った通期の決算説明資料 (あれば)
        body = slides.read_text(encoding="utf-8")
        meta = json.loads((WORK / "slides" / f"{code}.json").read_text(encoding="utf-8")) if (WORK / "slides" / f"{code}.json").exists() else {}
        texts.append({"title": "決算説明資料 (会社が決算説明会で使ったスライド。ページごとに --- p.N --- で区切ってある)", "tags": ["slides"],
                      "text": body[:22000], "truncated": len(body) > 22000, "fullLength": len(body),
                      "url": (meta.get("found") or {}).get("href")})
    pack = {
        "code": code, "name": name, "zip": Path(zpath).name, "docId": Path(zpath).stem.rsplit("_", 1)[-1],
        "periodStart": p["periodStart"], "periodEnd": p["periodEnd"], "ifrs": p["ifrs"], "consolidated": not solo_only,
        "accounting": p["dei"].get("AccountingStandardsDEI"), "revenueName": rev_name,
        "cons": cons, "segments": segs, "peers": peers(code), "links": links_for(code), "texts": texts,
    }
    return pack


def facts_text(pack: dict) -> str:
    """書く人に渡す「数字の表」(文章にそのまま使える表記つき)"""
    L = []
    cons = pack["cons"]
    L.append("## 数字の表 (機械が有報の XBRL から取った数字。ここにある表記はそのまま文章に使ってよい)")
    L.append(f"決算期: {pack['periodStart']} 〜 {pack['periodEnd']}" + ("" if pack["consolidated"] else " (連結を作っていない会社 = 単体の数字)"))
    L.append("")
    L.append("### 全体")
    for key in ("revenue", "operatingIncome", "ordinaryIncome", "businessProfit", "pretaxIncome", "netIncome", "totalAssets", "employees", "rnd", "capex"):
        c = cons.get(key)
        if not c:
            continue
        label = pack["revenueName"] if key == "revenue" else CONS_LABEL[key]
        if key == "employees":
            L.append(f"- {label}: {c['cur']:,}人" + (f" (前期 {c['pri']:,}人)" if "pri" in c else ""))
        else:
            L.append(f"- {label}: {fmt_yen(c['cur'])}" + (f" (前期 {fmt_yen(c['pri'])}、前期比 {fmt_change(c['cur'], c['pri'])})" if "pri" in c else ""))
    if cons.get("revenue") and cons.get("operatingIncome"):
        L.append(f"- 営業利益率: {fmt_pct(cons['operatingIncome']['cur'], cons['revenue']['cur'])}"
                 + (f" (前期 {fmt_pct(cons['operatingIncome'].get('pri'), cons['revenue'].get('pri'))})" if "pri" in cons["revenue"] else ""))
    s = pack["segments"]
    L.append("")
    if not s.get("nSeg"):
        L.append("### 事業セグメント\n- セグメントごとの売上の数字は XBRL に無い (単一セグメントの会社か、注記の文章にだけ書いてある)。本文の「セグメント情報」「収益の分解」を見ること")
    else:
        rk = s.get("revKey", "revExt")
        rev_label = s.get("labels", {}).get(rk) or SEG_LABEL[rk]
        profit_label = s.get("labels", {}).get("profit") or "セグメント利益"
        if rk == "gross":
            L.append("- この会社はセグメントごとの売上を出していない。大きさは売上総利益 (粗利) で比べる。表の「売上の割合」は売上総利益の割合、「利益率」は出していない")
        how = {"same": "連結の数字と一致", "revenue": "連結の" + pack["revenueName"] + "と一致", "segmentTotal": "表の合計の行と一致 (連結の損益計算書とは別の、会社の管理上の数字)"}
        L.append("### 事業セグメント")
        m = s.get("revenueMatch")
        L.append(f"- 売上の照合: {'セグメントの合計が' + how.get(m, '連結の数字と一致') if m else '未照合 (合計が連結と合わない。使う時は本文の表で確かめること)'}")
        if any("profit" in r for r in s["rows"]):
            pm = s.get("profitMatch")
            L.append("- 利益の照合: " + (f"セグメントの合計 (調整後) が連結の{s['profitBasis']}と一致" if pm and pm != "segmentTotal"
                                    else "表の合計の行と一致 (連結の損益計算書とは別の、会社の管理上の数字)" if pm else "未照合 (どの連結の利益とも合わない)"))
        rows = [r for r in s["rows"] if r["role"] in ("seg", "other")]
        seg_tot = sum(r[rk]["cur"] for r in rows if rk in r) or None
        tot, base_kind = share_base(pack)
        pos = [r["profit"]["cur"] for r in rows if "profit" in r]
        ptot, pbase_kind = profit_base(pack)
        L.append("")
        L.append(f"| 事業 | {rev_label} | 前期比 | 売上の割合 | 売上 (セグメント間を含む) | その前期比 | {profit_label} | 前期比 | 利益率 | 利益の割合 | 資産 | 減価償却費 | 設備投資 | 固定資産の増加額 | 研究開発費 | 従業員数 |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for r in s["rows"]:
            if r["role"] in ("total", "total_rep"):
                continue
            g = lambda k, per="cur": r.get(k, {}).get(per)  # noqa: E731
            base_rev = g("revTotal") if g("revTotal") else g(rk)
            is_seg = r["role"] in ("seg", "other")
            with_total = rk != "revTotal" and g("revTotal") is not None
            L.append("| " + " | ".join([
                r["name"], fmt_yen(g(rk)), fmt_change(g(rk), g(rk, "pri")), fmt_pct(g(rk), tot) if is_seg and g(rk) is not None else "—",
                fmt_yen(g("revTotal")) if with_total else "—", fmt_change(g("revTotal"), g("revTotal", "pri")) if with_total else "—",
                fmt_yen(g("profit")), fmt_change(g("profit"), g("profit", "pri")),
                fmt_pct(g("profit"), base_rev) if is_seg and g("profit") is not None and rk != "gross" else "—",
                fmt_pct(g("profit"), ptot) if is_seg and ptot and g("profit") is not None else "—",
                fmt_yen(g("assets")), fmt_yen(g("dep")), fmt_yen(g("capex")), fmt_yen(g("assetAdd")), fmt_yen(g("rnd")),
                f"{g('employees'):,}人" if g("employees") is not None else "—"]) + " |")
        L.append("")
        crev = (cons.get("revenue") or {}).get("cur")
        if base_kind == "consolidated":
            L.append(f"- 売上の割合 = その事業の売上 ÷ 連結の{pack['revenueName']} ({fmt_yen(crev)})"
                     + (f"。事業の合計は {fmt_yen(seg_tot)} で、差はどの事業にも入らない売上や調整" if seg_tot and crev and abs(seg_tot / crev - 1) > 0.0005 else ""))
        else:
            L.append(f"- 売上の割合 = その事業 ÷ 事業の合計 ({fmt_yen(seg_tot)})。" + (f"連結の{pack['revenueName']} ({fmt_yen(crev)}) とは別の物差しなので、" if crev else "")
                     + "文では「売上の◯%」ではなく「事業の合計の◯%」と書く (連結の売上に対する割合を書きたい時は、自分で割って calcs に式を書く)")
        if pbase_kind == "consolidated":
            L.append(f"- 利益の割合 = その事業の利益 ÷ 連結の{s.get('profitBasis') or '利益'} ({fmt_yen(ptot)})。全部の事業が黒字の時だけ出している")
        elif pbase_kind == "segments":
            L.append(f"- 利益の割合 = その事業の利益 ÷ 事業の利益の合計 ({fmt_yen(ptot)}。どの事業にも配っていない全社費用などの調整を引く前で、連結の利益とは違う)。"
                     "全部の事業が黒字の時だけ出している。文では「利益の◯%」ではなく「事業の利益の合計の◯%」と書く (headline でも同じ)")
        L.append("- 利益率 = 利益 ÷ 売上 (セグメント間を含む売上がある時はそれで割っている。外部顧客への売上と並べて書く時は、そう断る)")
        L.append("- 「前期比」は外部顧客への売上の増減、「その前期比」はセグメント間を含む売上の増減。経営者による分析の文章がどちらの数字で増減を語っているかを確かめ、理由はその数字に付ける")
        L.append("- 「設備投資」は「設備投資等の概要」のセグメント別の金額。「固定資産の増加額」はセグメント注記の数字で、範囲が違うので合計は全体の設備投資と合わないことがある")
        L.append("- 前期の数字: " + "、".join(
            f"{r['name']} 売上 {fmt_yen(r.get(rk, {}).get('pri'))}・利益 {fmt_yen(r.get('profit', {}).get('pri'))}" for r in rows))
        extras = collections.OrderedDict()
        for r in s["rows"]:
            if r["role"] in ("total", "total_rep"):
                continue
            for lb, v in (r.get("extra") or {}).items():
                extras.setdefault(lb, []).append((r["name"], v))
        if extras:
            L.append("")
            L.append("#### セグメントのほかの項目 (当期 / 前期)")
            for lb, items in extras.items():
                unit = "人" if "雇用者" in lb or "従業員" in lb else None
                f = (lambda x: "—" if x is None else f"{x:,}人") if unit else fmt_yen
                L.append(f"- {lb}: " + "、".join(f"{n} {f(v.get('cur'))} / {f(v.get('pri'))}" for n, v in items))
    pe = pack.get("peers")
    if pe:
        L.append("")
        L.append(f"### 同じ業種 (東証の業種「{pe['sector']}」) の上場会社の並び — サイトのデータ (各社の最新の通期)")
        L.append(f"- この会社は売上で {pe['count']}社中 {pe['rank']}位")
        L.append("| 順位 | 会社 | 売上 | 営業利益率 |")
        L.append("|---|---|---|---|")
        for r in pe["rows"]:
            mark = " ← この会社" if r["ticker"] == pack["code"] else ""
            L.append(f"| {r['rank']} | {r['name']} ({r['ticker']}){mark} | {fmt_yen(r['revenue'])} | {fmt_pct(r.get('operatingIncome'), r['revenue'])} |")
    lk = pack.get("links") or {}
    if lk.get("sellers"):
        sl = lk["sellers"]
        L.append("")
        L.append(f"### この会社を「主な顧客」(売上の 1 割以上を占める相手) に挙げている上場会社 — {len(sl)}社 (各社の有報の表から機械で集めた。表で書いている会社だけなので、これで全部ではない)")
        L.append("| 会社 | この会社への売上 | その会社の売上に占める割合 |")
        L.append("|---|---|---|")
        for x in sl[:15]:
            L.append(f"| {x['sellerName']} ({x['seller']}) | {fmt_yen(x['amount'])} | {x['share']}% |")
    return "\n".join(L)


def pack_text(pack: dict) -> str:
    head = [f"# {pack['name']} ({pack['code']})", f"材料: 有価証券報告書 {pack['periodEnd']} 期 (EDINET 書類番号 {pack['docId']})"
            + ("・IFRS" if pack["ifrs"] else ""), "", facts_text(pack), "", "## 有価証券報告書の本文 (抜き出し。表は 1 行 = 1 行、列は | 区切り)"]
    for t in pack["texts"]:
        head.append("")
        head.append(f"### 【{t['title']}】" + (f" (長いので先頭 {len(t['text']):,} 字。全体は {t['fullLength']:,} 字)" if t["truncated"] else ""))
        head.append(t["text"])
    return "\n".join(head) + "\n"


def run_one(args) -> dict:
    code, zpath = args
    pack = None
    for zp in ([zpath] if isinstance(zpath, str) else zpath)[:4]:   # 新しい順。会社の数字が無い書類 (no_inst) なら次へ
        try:
            pack = build(code, zp)
            break
        except ValueError as e:
            if str(e) != "no_inst":
                return {"code": code, "err": f"{type(e).__name__}: {e}"}
            err = f"{type(e).__name__}: {e}"
        except Exception as e:  # noqa: BLE001
            return {"code": code, "err": f"{type(e).__name__}: {e}"}
    if pack is None:
        return {"code": code, "err": err}
    IN.mkdir(parents=True, exist_ok=True)
    (IN / f"{code}.json").write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    txt = pack_text(pack)
    (IN / f"{code}.txt").write_text(txt, encoding="utf-8")
    s = pack["segments"]
    return {"code": code, "name": pack["name"], "nSeg": s.get("nSeg", 0), "revenueOk": s.get("revenueMatch"), "profitOk": s.get("profitMatch"),
            "profitBasis": s.get("profitBasis"), "hasProfit": any("profit" in r for r in s.get("rows", [])),
            "chars": len(txt), "periodEnd": pack["periodEnd"], "consolidated": pack["consolidated"], "ifrs": pack["ifrs"],
            "hasRevenue": "revenue" in pack["cons"]}


def main() -> int:
    ap = argparse.ArgumentParser(description="有報から、事業の説明を書くための材料の束を作る")
    ap.add_argument("codes", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--stats", action="store_true")
    args = ap.parse_args()
    if args.stats:
        rows = json.loads((WORK / "pack_report.json").read_text(encoding="utf-8"))
        ok = [r for r in rows if "err" not in r]
        multi = [r for r in ok if r["nSeg"] >= 2]
        print(f"束: {len(ok)} 社 (失敗 {len(rows) - len(ok)})")
        print(f"セグメント 2 つ以上: {len(multi)} 社 → 売上が連結と一致 {sum(bool(r['revenueOk']) for r in multi)}"
              f"・利益の数字あり {sum(r['hasProfit'] for r in multi)}・利益が連結と一致 {sum(bool(r['profitOk']) for r in multi)}")
        print("利益が合った相手:", collections.Counter(r["profitBasis"] for r in multi if r["profitOk"]).most_common())
        import statistics
        cs = sorted(r["chars"] for r in ok)
        print(f"束の字数: 中央 {statistics.median(cs):,.0f}・90% {cs[int(len(cs) * .9)]:,}・最大 {cs[-1]:,}")
        print(f"連結の売上が取れない: {sum(not r['hasRevenue'] for r in ok)} 社")
        return 0
    zips = zip_candidates()
    site_table()   # 先に 1 回作っておく (並列の中で作らせない)
    links_for("")
    if args.all:
        todo = sorted(zips.items())
    else:
        todo = [(c, zips[c]) for c in args.codes if c in zips]
        for c in args.codes:
            if c not in zips:
                print(f"{c}: 有報の ZIP が無い")
    if len(todo) > 8:
        with ProcessPoolExecutor(8) as ex:
            rows = list(ex.map(run_one, todo, chunksize=10))
    else:
        rows = [run_one(t) for t in todo]
    for r in rows[:40] if not args.all else []:
        print(json.dumps(r, ensure_ascii=False))
    if args.all:
        (WORK / "pack_report.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        print(f"{len(rows)} 社・失敗 {sum('err' in r for r in rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

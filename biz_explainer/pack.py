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
MERGE_RENAMED = True   # build_segments: 名前を変えた事業の旧名・新名の 2 行を 1 行に (2026-12-24)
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
    "revenue": ["NetSales", "RevenueIFRS", "NetSalesIFRS", "OperatingRevenue1", "Revenue2IFRS", "InsuranceRevenueIFRS", "OrdinaryIncomeBNK", "OperatingIncomeINS", "OperatingRevenue2",
                "RevenuesUSGAAPSummaryOfBusinessResults", "NetSalesSummaryOfBusinessResults", "RevenueIFRSSummaryOfBusinessResults",
                "OperatingRevenue1SummaryOfBusinessResults", "OrdinaryIncomeSummaryOfBusinessResults",
                "NetSalesIFRSSummaryOfBusinessResults", "OperatingRevenue2SummaryOfBusinessResults",
                "OperatingRevenueSEC", "OperatingRevenueRWY", "OperatingRevenueELE", "RevenuesFromExternalCustomers"],
    "operatingIncome": ["OperatingIncome", "OperatingProfitLossIFRS", "OperatingIncomeLossUSGAAPSummaryOfBusinessResults",
                        "OperatingProfitLossIFRSSummaryOfBusinessResults"],
    "ordinaryIncome": ["OrdinaryIncome", "OrdinaryIncomeLossSummaryOfBusinessResults"],
    "pretaxIncome": ["ProfitLossBeforeTaxIFRS", "IncomeBeforeIncomeTaxes", "ProfitLossBeforeTaxIFRSSummaryOfBusinessResults",
                     "ProfitLossBeforeTaxUSGAAPSummaryOfBusinessResults"],
    "businessProfit": ["BusinessProfitLossIFRS", "BusinessProfitIFRS"],
    "netIncome": ["ProfitLossAttributableToOwnersOfParent", "ProfitLossAttributableToOwnersOfParentIFRS",
                  "ProfitLossAttributableToOwnersOfParentSummaryOfBusinessResults",
                  "ProfitLossAttributableToOwnersOfParentIFRSSummaryOfBusinessResults",
                  "NetIncomeLossAttributableToOwnersOfParentUSGAAPSummaryOfBusinessResults", "ProfitLoss", "NetIncomeLossSummaryOfBusinessResults"],
    "totalAssets": ["Assets", "AssetsIFRS", "TotalAssetsSummaryOfBusinessResults", "TotalAssetsIFRSSummaryOfBusinessResults",
                    "TotalAssetsUSGAAPSummaryOfBusinessResults"],
    "employees": ["NumberOfEmployees"],
    "rnd": ["ResearchAndDevelopmentExpensesResearchAndDevelopmentActivities", "ResearchAndDevelopmentExpensesSGA"],
    "capex": ["CapitalExpendituresOverviewOfCapitalExpendituresEtc"],
}
CONS_LABEL = {"revenue": "売上高", "operatingIncome": "営業利益", "ordinaryIncome": "経常利益", "pretaxIncome": "税引前利益",
              "businessProfit": "事業利益", "netIncome": "親会社株主に帰属する当期純利益", "totalAssets": "総資産", "employees": "従業員数",
              "rnd": "研究開発費", "capex": "設備投資"}
REV_NAME = {"NetSales": "売上高", "RevenueIFRS": "売上収益", "NetSalesIFRS": "売上高", "OperatingRevenue1": "営業収益",
            "Revenue2IFRS": "収益", "InsuranceRevenueIFRS": "保険収益", "OrdinaryIncomeBNK": "経常収益", "OperatingIncomeINS": "経常収益", "OperatingRevenue2": "営業収益",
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


FIGURE_MARK = "[図: 有報のこの位置に図 (画像) がある。中身はこの束に入っていない]"


def _figure(m: re.Match) -> str:
    """大きい画像 (事業の系統図・グラフなど) の位置に印を残す。小さい画像 (矢印などの記号) は印を付けない"""
    size = {k.lower(): float(v) for k, v in re.findall(r'(?i)\b(width|height)\s*[=:]\s*"?\s*(\d+(?:\.\d+)?)', m.group(0))}   # width="624" と style="width: 604px" の両方
    if size.get("width", 999) < 200 or size.get("height", 999) < 100:
        return ""
    return f"<br/>{FIGURE_MARK}<br/>"


def html2text(h: str, figures: bool = False) -> str:
    """表の行と列を残して HTML を文字にする (表の 1 行 = 1 行、列は | で区切る)。figures=True なら図の位置に印を残す"""
    h = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", h)
    if figures:
        h = re.sub(r"(?is)<img\b[^>]*>", _figure, h)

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


# 文章の中に手で印を付ける数字 (設備投資等の概要・研究開発活動)。「552億円」の 552 に百万円の印を付けている会社がある
TEXT_FACTS = ("CapitalExpendituresOverviewOfCapitalExpendituresEtc", "ResearchAndDevelopmentExpensesResearchAndDevelopmentActivities")
_UNIT_SCALE = {"兆円": 12, "億円": 8, "百万円": 6, "万円": 4, "千円": 3, "円": 0}


def text_fact_fixes(z: zipfile.ZipFile) -> dict[tuple[str, str], float]:
    """(contextRef, タグ) → 直した値。数字の印 (scale) と、数字のすぐ後ろに書いてある単位が食い違う物だけ"""
    out: dict[tuple[str, str], float] = {}
    for n in z.namelist():
        if "/PublicDoc/" not in n or not n.endswith(".htm"):
            continue
        t = z.read(n).decode("utf-8", "replace")
        if not any(k in t for k in TEXT_FACTS):
            continue
        for m in re.finditer(r"<ix:nonFraction([^>]*)>([^<]*)</ix:nonFraction>", t):
            at = m.group(1)
            nm = re.search(r'name="[^":]*:([^"]+)"', at)
            if not nm or nm.group(1) not in TEXT_FACTS:
                continue
            sc = re.search(r'scale="(-?\d+)"', at)
            cid = re.search(r'contextRef="([^"]+)"', at)
            tail = html.unescape(re.sub(r"<[^>]+>", "", t[m.end():m.end() + 200])).lstrip()
            um = re.match(r"(兆円|億円|百万円|万円|千円|円)", tail)
            if not (sc and cid and um) or _UNIT_SCALE[um.group(1)] == int(sc.group(1)):
                continue
            try:
                num = float(m.group(2).replace(",", ""))
            except ValueError:
                continue
            out[(cid.group(1), nm.group(1))] = num * 10 ** _UNIT_SCALE[um.group(1)] * (-1 if 'sign="-"' in at else 1)
    return out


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
    fixes = None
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
        if tag in TEXT_FACTS:
            if fixes is None:
                fixes = text_fact_fixes(z)
            v = fixes.get((cid, tag), v)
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
    # 会計基準は DEI の「会計基準」を正にする。名前に IFRS を含むタグ (任意適用の検討の注記など) があるだけの日本基準の会社 (みずほなど 8 社) を
    # IFRS と書いていた (2026-12-24)
    if dei.get("AccountingStandardsDEI"):
        ifrs = dei["AccountingStandardsDEI"] == "IFRS"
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
    # 上の決まりで決まらなかった時だけ: 銀行の「連結粗利益」「実質業務粗利益」「業務粗利益 (信託勘定償却前)…」、保険の「保険収益」、
    # 「連結業務純益」「実質業務純益」「調整後営業利益」「財務・法人所得税前利益」 (2026-12-24)
    ("revTotal", r"^(連結|実質)?(業務)?粗利益|^保険収益$"),
    ("profit", r"^(連結|実質)業務純益|^調整後営業(利益|損益)|^財務・法人所得税前(利益|損益)"),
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
    raw = re.sub(r"[（(]注[^）)]*[）)]|※\d*", "", label or "").strip()
    lb = _clean(raw)
    # 「◯◯（連結）」は、子会社グループを 1 つの事業として出している呼び名 (Ｔ＆Ｄユナイテッドキャピタル（連結）)。合計の行ではない
    sub_group = bool(re.search(r".[（(]連結[）)]$", raw))
    if not sub_group and (re.search(r"(小計|合計|総計|セグメント計|部門計|事業計|連結|連結財務諸表計上額)$|^計$", lb)
                          or (lb.endswith("計") and re.match(r"(Total|Subtotal)", mem))):
        return "total"
    if re.search(r"調整|消去|全社|配賦不能|^本社管理", lb):   # 「本社管理等」(三井住友FG) は事業でなく、本社の勘定と消去
        return "adj"
    # 「非継続事業への振替」(THK) は、各事業の数字から非継続事業の分を除いて連結に合わせる行。事業ではない (2026-12-24)
    if "TransferToDiscontinued" in mem or re.match(r"非継続事業", lb):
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
    chosen: dict[str, str] = dict(p.get("chosenOverride") or {})   # 注記の表 (文章) から読んだ項目 (segtext.py)
    for key, tags in SEG_TAGS.items():
        if key in chosen:
            continue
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
        metas.append((mem, re.sub(r"\s+", "", label), (p.get("roleOverride") or {}).get(mem) or member_role(mem, label)))
    seg_mems = [m for m, _, role in metas if role == "seg"]
    chosen = choose_tags(p, seg_mems or [m for m, _, _ in metas])
    rows = []
    for mem, name, role in metas:
        row = {"member": mem, "name": name, "role": role}
        for key, t in chosen.items():
            v = p["seg"][mem].get(t)
            if v and "cur" in v:
                row[key] = dict(v)
        if "revTotal" in row and "revExt" in row and "revInter" in row:
            # 合計のタグが外部顧客への売上と同じ物 (収益の分解の表の RevenueFromContractsWithCustomers など) を拾うと、
            # セグメント間の売上があるのに「セグメント間を含む」が外部顧客への売上と同じになる (6349 小森。2026-12-25)
            tot, ext, inter = row["revTotal"].get("cur"), row["revExt"].get("cur"), row["revInter"].get("cur")
            if None not in (tot, ext, inter) and inter and abs(tot - (ext + inter)) > max(1e6, abs(inter) * 0.5):
                del row["revTotal"]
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
    # まとめられずに残った 2 本目の「その他」で、売上も利益も無い行 (別の軸の端数。資生堂の「設備投資だけ」の行) は表から外す
    for o in [r for r in rows if r["role"] == "other"][1:]:
        if not any(k in o for k in ("revExt", "revTotal", "gross", "profit")):
            rows.remove(o)
    # 同じ呼び名の「事業」が 2 行に分かれている時 (メンバーが 2 つある。東京海上の「ソリューション・その他事業」) も、項目が重ならなければ 1 行に
    seen: dict[str, dict] = {}
    for r in list(rows):
        if r["role"] != "seg":
            continue
        first = seen.setdefault(r["name"], r)
        if first is not r and not any(k in first for k in r if k not in ("member", "name", "role", "extra")):
            first.update({k: v for k, v in r.items() if k not in ("member", "name", "role", "extra")})
            if r.get("extra"):
                first["extra"] = {**r["extra"], **first.get("extra", {})}
            rows.remove(r)
    # 呼び名の末尾の「事業」「部門」「セグメント」だけが違う 2 行 (研究開発費や従業員数だけが別のメンバーに付いている。
    # 日本電気の「ITサービス事業」(研究開発費だけ) と「ITサービス」) も、片方に売上も利益も無く、項目が重ならなければ 1 行に。名前は売上のある行のもの
    base = lambda n: re.sub(r"(事業|部門|セグメント)$", "", n)
    main_keys = ("revExt", "revTotal", "gross", "profit")
    for r in [x for x in rows if x["role"] == "seg" and not any(k in x for k in main_keys)]:
        cand = [x for x in rows if x is not r and x["role"] == "seg" and any(k in x for k in main_keys) and base(x["name"]) == base(r["name"])]
        if len(cand) == 1 and not any(k in cand[0] for k in r if k not in ("member", "name", "role", "extra")):
            cand[0].update({k: v for k, v in r.items() if k not in ("member", "name", "role", "extra")})
            if r.get("extra"):
                cand[0]["extra"] = {**r["extra"], **cand[0].get("extra", {})}
            rows.remove(r)
    # 呼び名の片方がもう片方を末尾に含む 2 行 (会社が事業の名前を変えた後も、数字に旧名のメンバーを使い続けている。クオールの
    # 「保険薬局事業」(数字) と「薬局事業」(従業員数だけ))。片方に売上も利益も無く、候補が 1 つで項目が重ならない時だけ 1 行に。
    # 名前は有報の文章に多く出る方 (今の呼び名)。2026-12-24
    if MERGE_RENAMED:
        body = "".join(v for v in p.get("texts", {}).values() if isinstance(v, str))
        for r in [x for x in rows if x["role"] == "seg" and not any(k in x for k in main_keys)]:
            br = base(r["name"])
            # 「建築事業及び土木事業」のような、2 つ以上の事業をまとめた行 (従業員数をまとめて出す) は別の話なので触らない
            joint = lambda n: re.search(r"及び|および|並びに|[・、,，&＆/／]", n)
            # 両方が「〜事業」の呼び名の時だけ (「◯◯グループ日本」のような地域の内訳の行・「自動車電池国内」を巻き込まない)
            if len(br) < 2 or joint(r["name"]) or not r["name"].endswith("事業"):
                continue
            cand = [x for x in rows if x is not r and x["role"] == "seg" and any(k in x for k in main_keys) and len(base(x["name"])) >= 2
                    and x["name"].endswith("事業") and not joint(x["name"]) and base(x["name"]) != br
                    and (base(x["name"]).endswith(br) or br.endswith(base(x["name"])))]
            if len(cand) == 1 and not any(k in cand[0] for k in r if k not in ("member", "name", "role", "extra")):
                c = cand[0]
                c.update({k: v for k, v in r.items() if k not in ("member", "name", "role", "extra")})
                if r.get("extra"):
                    c["extra"] = {**r["extra"], **c.get("extra", {})}
                # 短い名前は長い名前の中にも出るので、長い名前の中の分を引いて数える
                long_, short_ = (c["name"], r["name"]) if len(c["name"]) > len(r["name"]) else (r["name"], c["name"])
                n_long, n_short = body.count(long_), body.count(short_) - body.count(long_)
                c["name"] = short_ if n_short > n_long else long_
                rows.remove(r)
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
            # 直前までの続き (k = i) を先に見て、無ければ、間に別の事業をはさんだ続き (k < i) も見る
            runs = [(j, i) for j in range(0, i - 1)] + [(j, k) for k in range(i - 1, 1, -1) for j in range(0, k - 1)]
            for j, k in runs:
                part = seq[j:k]
                if len(part) >= 2 and all(x["role"] == "seg" for x in part) and close(sum(x[key]["cur"] for x in part), r[key]["cur"], 0.0005):
                    r["role"] = "total"
                    changed = True
                    break
        if changed:
            return True
        # 小計の行が先にあり、その内訳が後ろに並ぶ表 (ジーエス・ユアサ: 自動車電池 = 国内 + 海外)。内訳の行を「事業」から外し、
        # 小計の行を事業として残す (内訳の名前は「国内」「海外」だけで、事業の名前として読めないため。2026-12-24)
        for i, r in enumerate(seq):
            if r["role"] != "seg":
                continue
            for j in range(i + 1, len(seq)):
                for k in range(j + 2, len(seq) + 1):
                    part = seq[j:k]
                    if all(x["role"] == "seg" for x in part) and close(sum(x[key]["cur"] for x in part), r[key]["cur"], 0.0005):
                        for x in part:
                            x["role"] = "sub"
                        return True
        return changed

    def rep_total_hit(key, per, segs, others):
        """表に「報告セグメント計」の行しか無い会社 (銀行の管理会計の表など): 事業の合計 (+ その他・調整) がその行と合うか"""
        for r in rows:
            if r["role"] == "total_rep" and key in r and per in r[key]:
                c = r[key][per]
                for s in (total(key, per, segs), total(key, per, segs + others)):
                    if s is not None and any(close(s + a, c) for a in adj_candidates(key, per)):
                        return c
        return None

    check = {}
    for attempt in (0, 1, 2):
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
                if not hit:
                    c = rep_total_hit(rev_key, per, segs, others)
                    if c is not None:
                        hit, tgt = "segmentTotal", c
            check[f"revenue_{per}"] = {"sum": s, "match": hit, "target": tgt if hit else None}
        if check["revenue_cur"]["match"] or attempt == 2:
            break
        if attempt == 1:
            # 内訳の行を外しても合わない時は、外したのを戻す (合わないまま事業の顔ぶれだけ変えない)
            subs = [r for r in rows if r["role"] == "sub"]
            if not subs:
                break
            for r in subs:
                r["role"] = "seg"
            continue
        if not drop_subtotals(rev_key):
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
                        basis = (BASIS_BY_TAG.get(ptag) or re.sub(r"[（(]△[^）)]*[）)]", "", re.sub(r"\s+", "", p["lab"].get(ptag, ""))) or "セグメント利益") if name == "same" \
                            else BASIS_NAME.get(name) or "セグメント利益の合計"
                        break
                if not hit:
                    c = rep_total_hit("profit", per, segs, others)
                    if c is not None:
                        hit, ptgt, basis = "segmentTotal", c, "セグメント利益の合計"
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
    if tot and tgt and chk.get("match") not in (None, "segmentTotal"):
        if abs(tot / tgt - 1) <= 0.02:
            return tgt, "consolidated"
        # 「その他」を除いた事業の合計が連結の利益と合い、「その他」が外にはほとんど売っていない会社
        # (持株会社が子会社から受け取る配当が「その他」に入り、調整額で消える。コムシス HD など)。
        # 「その他」が本当の事業 (外への売上がある。清水建設など) の時は、たまたま調整額と近いだけかもしれないので当てはめない
        rk = s.get("revKey", "revExt")
        seg_only = sum(r["profit"]["cur"] for r in rows if "profit" in r and r["role"] == "seg")
        other_ext = sum(r.get("revExt", r.get(rk, {})).get("cur") or 0 for r in rows if r["role"] == "other")
        cons_rev = (pack["cons"].get("revenue") or {}).get("cur")
        if seg_only and abs(seg_only / tgt - 1) <= 0.02 and cons_rev and other_ext / cons_rev < 0.02 and (tot - seg_only) / tot > 0.05:
            return tgt, "consolidated_ex_other"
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
        op = pl.get("operatingIncome")
        g, sga, pbt, rev = pl.get("grossProfit"), pl.get("sgaExpenses"), pl.get("incomeBeforeTax"), pl.get("revenue")
        if (op is not None and "ordinaryIncome" not in pl and None not in (g, sga, pbt) and rev and abs((g - sga) - op) <= 1e6
                and abs(op - pbt) > rev * 0.10):
            # サイトの営業利益が「売上総利益 − 販管費」で作った数字で、税引前利益から売上の 1 割超ずれている会社 (2026-12-24 時点で
            # 協和キリン: 研究開発費 1,012億円を引いていない 2,035億円 / ソフトバンクグループ: △48億円)。有報の数字ではないので並びの表に出さない
            op = None
        tab[t] = {"name": nfc(r.get("name") or d.get("companyName") or ""), "sector": r.get("sector"), "year": rep.get("year"),
                  "revenue": pl.get("revenue"), "operatingIncome": op,
                  "ordinaryIncome": pl.get("ordinaryIncome"), "delisted": bool(r.get("delisted"))}
    WORK.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(tab, ensure_ascii=False), encoding="utf-8")
    _PEERS = tab
    return tab


def short_name(n: str) -> str:
    n = unicodedata.normalize("NFKC", n or "")
    return re.sub(r"\s+", "", re.sub(r"株式会社|\(株\)|㈱", "", n))


STORE = ROOT / "financial_analysis_system" / "xbrl_store"
_RE_SOURCE_NAME = re.compile(r"^[0-9A-Z]{4}_(.+?)_(\d{8})_(?:有報|訂正有報)_")
_FILED: dict = {}


def filed_name(ticker: str) -> str | None:
    """いちばん新しい有報の原本の社名 (source_file の「コード_社名_決算日_有報_」)。社名を変えた会社を並びの表で新しい名前にする
    (サイトの generate_all_companies.py と同じ決まり・2026-12-24。束の並びの表はサイトの古い社名を持っていた: マルハニチロ → Umios など)"""
    if ticker not in _FILED:
        best = None
        for yf in STORE.glob(f"{ticker}_*/[0-9][0-9][0-9][0-9].json"):
            try:
                src = unicodedata.normalize("NFC", str(json.loads(yf.read_text(encoding="utf-8")).get("source_file") or ""))
            except Exception:  # noqa: BLE001
                continue
            m = _RE_SOURCE_NAME.match(src)
            if m and (best is None or (m.group(2), yf.name) > best[0]):
                best = ((m.group(2), yf.name), m.group(1))
        _FILED[ticker] = best[1] if best else None
    return _FILED[ticker]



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


def mark_affiliates(links: dict | None, aff_text: str) -> dict | None:
    """この会社を主な顧客に挙げている上場会社のうち、この会社の有報の「関係会社の状況」に名前がある会社に印を付ける。
    子会社・関連会社との取引はグループの中の取引なので、外の仕入先と並べて読ませない (5401 日本製鉄の表に
    日鉄ソリューションズ・黒崎播磨が印なしで並んでいた。2026-12-24)"""
    if not links or not links.get("sellers") or not aff_text:
        return links
    t = re.sub(r"\s", "", unicodedata.normalize("NFKC", aff_text))
    out = []
    for x in links["sellers"]:
        n = re.sub(r"\s", "", unicodedata.normalize("NFKC", x.get("sellerName") or ""))
        hit = bool(n) and (n in t if len(n) >= 3 else bool(re.search(rf"(?:\(株\)|株式会社){re.escape(n)}|{re.escape(n)}(?:\(株\)|株式会社)", t)))
        out.append({**x, "affiliate": True} if hit else x)
    return {**links, "sellers": out}


# ---------- 1 社分 ----------

def summary_row_name(zpath: str, tag: str) -> str | None:
    """経営指標の表で、そのタグの数字が載っている行の見出し。米国基準の売上の欄 (RevenuesUSGAAPSummaryOfBusinessResults) は、
    会社によって「売上高」「営業収益」(オリックス)「収益合計」(野村) と呼び名が違う (2026-12-24)"""
    with zipfile.ZipFile(zpath) as z:
        for n in sorted(z.namelist()):
            if not n.endswith(".htm"):
                continue
            h = z.read(n).decode("utf-8", "ignore")
            m = re.search(rf'name="[^"]*:{tag}"', h)
            if not m:
                continue
            cells = [c.strip() for c in re.split(r"[|\n]", html2text(h[max(0, m.start() - 3000):m.start()])) if c.strip()]
            for c in reversed(cells[-4:]):
                c = re.sub(r"[（(]注[)）]\s*[\d０-９]*", "", c)
                c = re.sub(r"[（(][^）)]*[)）]|\s", "", c)
                if re.fullmatch(r"売上高|営業収益|収益合計|売上収益|収益|純売上高|営業総収入|売上高及び営業収入", c):
                    return c
            return None
    return None


def build(code: str, zpath: str) -> dict:
    p = parse(zpath)
    solo_only = not any(t in p["cons"] for t in ("NetSales", "RevenueIFRS", "OperatingIncome", "OrdinaryIncome", "Assets", "AssetsIFRS",
                                                 "NetSalesIFRS", "OperatingRevenue1", "OrdinaryIncomeBNK", "ProfitLoss", "ProfitLossIFRS"))
    # 米国基準で連結を作る会社 (コマツ・キヤノンなど) は、連結の財務諸表にタグが無く、連結の数字は経営指標の USGAAP の欄だけ。
    # これを「連結なし」と見て単体の数字を会社全体に使っていた (2026-12-24 に直した)
    if solo_only and any(t.endswith("USGAAPSummaryOfBusinessResults") and "cur" in v for t, v in p["cons"].items()):
        solo_only = False
    base = p["solo"] if solo_only and p["solo"] else p["cons"]
    if solo_only:  # 連結を作っていない会社: 経営指標の欄 (軸なしで単体の数字が入る) も合わせて見る
        base = {**p["cons"], **p["solo"]}
    cons = {}
    for key, tags in CONS_TAGS.items():
        t, v = pick(base, tags)
        if t:
            cons[key] = {"tag": t, **v}
    # 損益計算書の一番上が営業収益 (売上高 + 営業収入) の会社 (イオン・セブン＆アイ・髙島屋など): 売上高は会社の売上の一部なので、
    # 営業収益を連結の売上に使う。同じ額の時は呼び名を変えない (2026-12-24)
    r = cons.get("revenue")
    if r and r["tag"] in ("NetSales", "NetSalesSummaryOfBusinessResults"):
        alt = "OperatingRevenue1" + r["tag"][len("NetSales"):]
        v = base.get(alt, {})
        if "cur" in v and v["cur"] > r["cur"] * 1.0005:
            cons["revenue"] = {"tag": alt, **v}
        elif r["tag"] == "NetSales" and "OperatingRevenue1" not in base:
            # 損益計算書に営業収益の合計の行が無く、売上高と営業収入が別の行の会社 (コーナン・コメリなど): 経営指標の欄の合計を使う
            for alt in ("OperatingRevenue1SummaryOfBusinessResults", "NetSalesAndOperatingRevenueSummaryOfBusinessResults"):
                v = base.get(alt, {})
                if "cur" in v and v["cur"] > r["cur"] * 1.0005:
                    cons["revenue"] = {"tag": alt, **v}
                    break
    # IFRS の会社に経常利益は無い。経営指標の表に日本基準の参考の数字 (監査を受けていない) を載せる会社 (東京海上・MS&AD) の
    # 経常利益を、IFRS の数字と同じ「全体」に並べない (2026-12-24)
    if p.get("ifrs"):
        cons.pop("ordinaryIncome", None)
    # 「収益」が保険収益と同じ額の保険会社 (MS&AD) は、会社の呼び名の「保険収益」で出す (2026-12-24)
    rr = cons.get("revenue")
    if rr and rr["tag"] == "Revenue2IFRS" and base.get("InsuranceRevenueIFRS", {}).get("cur") == rr["cur"]:
        cons["revenue"] = {"tag": "InsuranceRevenueIFRS", **base["InsuranceRevenueIFRS"]}
    # IFRS で、損益計算書の「収益」(その他の収益を含む合計) と、経営指標の表の売上が違う会社 (JPX): 経営指標の表の売上と同じ額の
    # 「営業収益」の行が損益計算書にあれば、それを連結の売上にする (業種の並びの表・会社の文と物差しをそろえる。2026-12-24)
    if r and r["tag"] == "Revenue2IFRS":
        sv = base.get("RevenueIFRSSummaryOfBusinessResults", {}).get("cur")
        if sv and abs(sv - r["cur"]) > abs(r["cur"]) * 0.0005:
            for t, v in base.items():
                if t.endswith("IFRS") and "Summary" not in t and v.get("cur") == sv and "pri" in v \
                        and re.sub(r"\s", "", _clean(p["lab"].get(t, ""))) == "営業収益":
                    cons["revenue"] = {"tag": t, **v}
                    break
    segs = build_segments(p, cons)
    if not segs.get("nSeg"):
        # セグメントの数字が XBRL に無い会社 (米国基準の会社・リコー): 注記の表 (文章) から読む。合計が表・連結と合った時だけ使う
        import copy
        import segtext
        q = copy.deepcopy(p)
        got = segtext.inject(q, code, html2text)
        if got:
            q["chosenOverride"] = got["chosen"]
            alt = build_segments(q, cons)
            if alt.get("nSeg", 0) >= 2 and alt.get("revenueMatch"):
                alt["source"] = "text"
                alt["sourceBlock"] = got["block"]
                p, segs = q, alt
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
    if rtag in ("RevenuesUSGAAPSummaryOfBusinessResults", "NetSalesAndOperatingRevenueSummaryOfBusinessResults"):
        rev_name = summary_row_name(zpath, rtag) or rev_name
    if not re.fullmatch(r"(売上高|売上収益|営業収益|収益|収益合計|純売上高|経常収益|営業総収入|完成工事高|売上高及び営業収入|保険収益)", rev_name):
        rev_name = "売上高"
    name = nfc(p["dei"].get("FilerNameInJapaneseDEI") or Path(zpath).name.split("_")[1])
    texts = []
    aff_full = ""
    used = set()
    for title, pats, cap in SECTIONS:
        parts = []
        for tag, raw in p["texts"].items():
            if tag in used or not any(k in tag for k in pats):
                continue
            # 会計方針の長い説明 (収益の計上基準など) は分解の表ではないので、収益の節では後ろに回す
            used.add(tag)
            parts.append((tag, html2text(raw, figures=True)))
        if not parts:
            continue
        flat = [(tag, t, re.sub(r"\s", "", t)) for tag, t in parts]
        parts = [(tag, t) for i, (tag, t, f) in enumerate(flat)
                 if not any(j != i and len(g) > len(f) and f[:400] in g for j, (_, _, g) in enumerate(flat))
                 and not any(j < i and g == f for j, (_, _, g) in enumerate(flat))]
        body = "\n\n".join(t for _, t in parts)
        if title == "関係会社の状況":
            aff_full = body   # 上限で切る前の全文。主な顧客の表の「関係会社」の印に使う
        extra = 0           # 図の印の字数は上限に数えない (印を入れた分だけ本文が削られないように)
        for _ in range(5):
            n = body[:cap + extra].count(FIGURE_MARK) * (len(FIGURE_MARK) + 1)
            if n == extra:
                break
            extra = n
        cut = len(body) > cap + extra
        texts.append({"title": title, "tags": [t for t, _ in parts], "text": body[:cap + extra], "truncated": cut,
                      "fullLength": len(body) - body.count(FIGURE_MARK) * (len(FIGURE_MARK) + 1)})
    us_notes = p["texts"].get("NotesToConsolidatedFinancialStatementsUSGAAPTextBlock")
    if us_notes and not any(t["title"].startswith("セグメント情報") for t in texts):
        # 米国基準の会社は注記がひとかたまり。「セグメント情報」の見出しから先 (事業別・地域別・製品別の表) を切り出す
        ls = html2text(us_notes).splitlines()
        heads = [i for i, l in enumerate(ls) if len(l.strip()) <= 30 and "。" not in l and re.search(r"セグメント情報|事業別セグメント", l)]
        if heads:
            body = "\n".join(ls[heads[0]:])
            cap = 16000
            entry = {"title": "セグメント情報 (注記)", "tags": ["NotesToConsolidatedFinancialStatementsUSGAAPTextBlock"], "text": body[:cap],
                     "truncated": len(body) > cap, "fullLength": len(body)}
            at = next((i + 1 for i, t in enumerate(texts) if t["title"].startswith("経営者による")), len(texts))
            texts.insert(at, entry)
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
        "cons": cons, "segments": segs, "peers": peers(code), "links": mark_affiliates(links_for(code), aff_full), "texts": texts,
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
        # 決まった名前のタグ (OperatingIncome など) を使い、会社が別に「セグメント利益」を出していて値が違う時は、
        # 表の見出しをタグの呼び名 (営業利益など) にする。東京瓦斯は持分法を足した額をセグメント利益と呼ぶ (2026-12-24)
        own_seg_profit = not s.get("labels", {}).get("profit") and any(
            re.search(r"セグメント(利益|損益)", k) and "cur" in v and "profit" in r and v["cur"] != r["profit"]["cur"]
            for r in s["rows"] if r["role"] == "seg" for k, v in (r.get("extra") or {}).items())
        if own_seg_profit and BASIS_BY_TAG.get(s.get("tags", {}).get("profit")):
            profit_label = BASIS_BY_TAG[s["tags"]["profit"]]
            L.append(f"- 表の「{profit_label}」は、会社が別に出している「セグメント利益」とは額が違う (何を含めるかが違う。違いの中身は注記で確かめること)。"
                     "会社の言うセグメント利益は下の「セグメントのほかの項目」にある")
        if rk == "gross":
            L.append("- この会社はセグメントごとの売上を出していない。大きさは売上総利益 (粗利) で比べる。表の「売上の割合」は売上総利益の割合、「利益率」は出していない")
        how = {"same": "連結の数字と一致", "revenue": "連結の" + pack["revenueName"] + "と一致", "segmentTotal": "表の合計の行と一致 (連結の損益計算書とは別の、会社の管理上の数字)"}
        L.append("### 事業セグメント")
        m = s.get("revenueMatch")
        if s.get("source") == "text":
            L.append("- 事業ごとの売上・利益は、XBRL のタグではなく、連結財務諸表注記の「セグメント情報」の表 (下の本文にある) から機械が読み取った数字。"
                     "合計が表の合計・連結の数字と合うことを確かめてある")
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
        # 事業ごとの売上がセグメント間を含む数字しか無い会社 (双日・銀行など 27 社) は、5 列目が 1 列目と同じ物になる。同じ見出しが 2 つ並ばないようにする (2026-12-24)
        col5 = "(1 列目と同じ)" if rk == "revTotal" else "売上 (セグメント間を含む)"
        L.append(f"| 事業 | {rev_label} | 前期比 | 売上の割合 | {col5} | その前期比 | {profit_label} | 前期比 | 利益率 | 利益の割合 | 資産 | 減価償却費 | 設備投資 | 固定資産の増加額 | 研究開発費 | 従業員数 |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for r in s["rows"]:
            if r["role"] in ("total", "total_rep"):
                continue
            g = lambda k, per="cur": r.get(k, {}).get(per)  # noqa: E731
            base_rev = g("revTotal") if g("revTotal") else g(rk)
            is_seg = r["role"] in ("seg", "other")
            with_total = rk != "revTotal" and g("revTotal") is not None
            # 調整額・全社の行はセグメント間の消去や全社費用で、損益ではない。「赤字縮小」「赤字拡大」などの言葉は付けない (2026-12-24)
            chg = fmt_change if is_seg else (lambda c, p: (lambda t: "—" if "字" in t else t)(fmt_change(c, p)))  # noqa: E731
            L.append("| " + " | ".join([
                r["name"], fmt_yen(g(rk)), chg(g(rk), g(rk, "pri")), fmt_pct(g(rk), tot) if is_seg and g(rk) is not None else "—",
                fmt_yen(g("revTotal")) if with_total else "—", chg(g("revTotal"), g("revTotal", "pri")) if with_total else "—",
                fmt_yen(g("profit")), chg(g("profit"), g("profit", "pri")),
                # 利益率が ±100% を超える行は出さない (売上の物差しが利益と合っていない。保険収益に対する税引前損失など)
                fmt_pct(g("profit"), base_rev) if is_seg and g("profit") is not None and rk != "gross" and base_rev and abs(g("profit")) <= abs(base_rev) else "—",
                fmt_pct(g("profit"), ptot) if is_seg and ptot and g("profit") is not None and not (pbase_kind == "consolidated_ex_other" and r["role"] == "other") else "—",
                # 減価償却費は、事業の行では大きさで出す (費用としてマイナスで出す会社・事業で符号が違う会社がある。2026-12-25)
                fmt_yen(g("assets")), fmt_yen(abs(g("dep")) if is_seg and g("dep") is not None else g("dep")), fmt_yen(g("capex")), fmt_yen(g("assetAdd")), fmt_yen(g("rnd")),
                f"{g('employees'):,}人" if g("employees") is not None else "—"]) + " |")
        L.append("")
        crev = (cons.get("revenue") or {}).get("cur")
        if base_kind == "consolidated":
            L.append(f"- 売上の割合 = その事業の売上 ÷ 連結の{pack['revenueName']} ({fmt_yen(crev)})"
                     + (f"。事業の合計は {fmt_yen(seg_tot)} で、差はどの事業にも入らない売上や調整" if seg_tot and crev and abs(seg_tot / crev - 1) > 0.0005 else ""))
        else:
            L.append(f"- 売上の割合 = その事業 ÷ 事業の合計 ({fmt_yen(seg_tot)})。" + (f"連結の{pack['revenueName']} ({fmt_yen(crev)}) とは別の物差しなので、" if crev else "")
                     + "文では「売上の◯%」ではなく「事業の合計の◯%」と書く (連結の売上に対する割合を書きたい時は、自分で割って calcs に式を書く)")
        # 照合の相手が表の「連結」の列の数字で、損益計算書の営業利益と違う会社 (ジーエス・ユアサ: のれん等償却前 610億円 と 営業利益 602億円)。
        # 分母を「連結の営業利益」と読まれないように、損益計算書の数字と並べて断る (2026-12-24)
        pt = ((s.get("check") or {}).get("profit_cur") or {}).get("target")
        oi = (cons.get("operatingIncome") or {}).get("cur")
        pnote = (f"。この {fmt_yen(pt)} はセグメント情報の表の連結の列の数字で、損益計算書の営業利益 ({fmt_yen(oi)}) とは違う。文では分母を「連結の営業利益」と書かず、表の呼び名か金額で示す"
                 if s.get("profitMatch") == "same" and pt and oi and abs(pt / oi - 1) > 0.002 and s.get("profitBasis") in ("営業利益", "営業利益又は営業損失", "営業損益") else "")
        if pbase_kind == "consolidated":
            L.append(f"- 利益の割合 = その事業の利益 ÷ 連結の{s.get('profitBasis') or '利益'} ({fmt_yen(ptot)})。全部の事業が黒字の時だけ出している" + pnote)
        elif pbase_kind == "consolidated_ex_other":
            L.append(f"- 利益の割合 = その事業の利益 ÷ 連結の{s.get('profitBasis') or '利益'} ({fmt_yen(ptot)})。「その他」の利益は調整額でほぼ消える (子会社からの配当など) ので、"
                     "「その他」には割合を出していない。文で「その他」の利益を事業の稼ぎとして書かない")
        elif pbase_kind == "segments":
            L.append(f"- 利益の割合 = その事業の利益 ÷ 事業の利益の合計 ({fmt_yen(ptot)}。どの事業にも配っていない全社費用や、事業どうしの取引の消去などの調整を引く前で、連結の利益とは違う)。"
                     "全部の事業が黒字の時だけ出している。文では「利益の◯%」と書かず、分母が分かる形で書く (headline でも同じ)。ふつうは「事業の利益の合計の◯%」。ただし会社が「事業利益」「コア営業利益」などを連結の指標として出している時は、その指標に対する割合に読めるので、「各事業の利益を足した合計◯億円 (全社費用などを引く前) の◯%」のように合計の金額を添える")
        L.append("- 利益率 = 利益 ÷ 売上 (セグメント間を含む売上がある時はそれで割っている。外部顧客への売上と並べて書く時は、そう断る)")
        if rk == "revTotal":
            # セグメント間の取引を消す調整額が無く、事業の合計が連結の売上と合う会社 (三井物産・ファーストリテイリングなど) は、
            # 事業の間の売上が無い (ごく小さい)。「セグメント間を含む」とだけ書くと、要らない断りを書かせる (2026-12-24)
            adj_rev = [r for r in s["rows"] if r["role"] in ("adj", "corp") and (r.get(rk) or {}).get("cur")]
            if not adj_rev and (s.get("check") or {}).get("revenue_cur", {}).get("match") == "same" and seg_tot and crev and abs(seg_tot / crev - 1) <= 0.0005:
                L.append(f"- この会社は事業ごとの売上を、外部顧客への売上とセグメント間の売上に分けて出していない。ただ、セグメント間の取引を消す調整額が無く、"
                         f"事業の合計が連結の{pack['revenueName']}と合うので、事業の間の売上は無いか、ごく小さい。1 列目の売上は外部顧客への売上とみてよい")
            else:
                L.append("- この会社は事業ごとの売上を、外部顧客への売上とセグメント間の売上に分けて出していない。1 列目の売上はセグメント間を含む数字で、「前期比」もその増減")
        else:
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
        more = " (下の表は金額の大きい 15社)" if len(sl) > 15 else ""
        L.append(f"### この会社を「主な顧客」に挙げている上場会社 — {len(sl)}社{more} (各社が有報の主な相手先の表に載せた物を機械で集めた。ふつうは売上の 1 割以上の相手だが、1 割に満たない相手を載せる会社もある。表で書いている会社だけなので、これで全部ではない)")
        L.append("| 会社 | この会社への売上 | その会社の売上に占める割合 |")
        L.append("|---|---|---|")
        for x in sl[:15]:
            L.append(f"| {x['sellerName']} ({x['seller']}){' ※' if x.get('affiliate') else ''} | {fmt_yen(x['amount'])} | {x['share']}% |")
        if any(x.get("affiliate") for x in sl[:15]):
            L.append("※ = この会社の有報の「関係会社の状況」に名前がある会社 (子会社・関連会社など)。グループの中の取引なので、外の取引先と並べて書かない")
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

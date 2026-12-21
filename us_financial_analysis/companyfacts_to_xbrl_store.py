"""
【役割】SEC companyfacts → us_xbrl_store (年次 {fy}.json + 四半期累計 {fy}_Q{n}.json)
【呼び出し元】手動 (fetch_companyfacts.py で取り直した後)
【状態】2026-12-14 改修: 年度は取れる全年 (2009〜)・10-Q の四半期 (累計)・期末日と提出日を保存。一覧: us_financial_analysis/README.md

SEC EDGAR companyfacts (1ファイル/CIK, 全年度混在) を日本側 xbrl_store と同じ構造に変換する。

出力: {out}/{ticker}_{company_name}/{fy}.json      年次 (10-K)
      {out}/{ticker}_{company_name}/{fy}_Q{n}.json 四半期 (10-Q、期首からの累計。日本の四半期と同じ)
構造: {"company_code", "fiscal_year", ["quarter"], "period_end", "filed", "data": {field: value}}
  fiscal_year = 期末の年 (日本の「〇年〇月期」と同じ。Apple の 2026 = 2026年9月期、Kroger の 2026 = 2026年1月期)。
                四半期は、その四半期が属する年度の期末の年
  period_end  = その期の期末日 / filed = その期の書類 (10-K・10-Q) の最初の提出日

値の選び方 (2026-12-14 に厳しくした):
  まず「その期の期末日」を書類の中の期間から決め (年次=10〜14か月の期間の最も新しい期末、
  四半期=3n か月の累計期間の最も新しい期末)、期末日が ±7日で一致する値だけを採る。
  旧版は「fy が一致する中で最も新しい期末」を採っていたため、会社が途中でタグを変えた年に
  前年の比較数字を今年の値として拾うことがあった。

Usage:
    python companyfacts_to_xbrl_store.py --tickers-file sp500.txt            # 指定銘柄
    python companyfacts_to_xbrl_store.py --tickers AAPL,MSFT --out /tmp/x     # 試し書き
    python companyfacts_to_xbrl_store.py --sp500                               # sp500.txt (互換)
"""

import argparse
import json
import math
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

from config import COMPANYFACTS_DIR, COMPANY_TICKERS_FILE, EDGAR_DATA_DIR, US_XBRL_STORE
from us_tag_mapping import ALL_TAGS, FALLBACK_TAGS, SUPPLEMENT_FIELDS

FIRST_YEAR = 2009          # SEC の XBRL 義務化 (大企業 2009〜)。これより前は companyfacts にほぼ無い
UNIT_ORDER = ["USD", "shares", "USD/shares", "pure"]
TOLERANCE_DAYS = 7         # 52/53週決算の期末ずれ


def load_tickers() -> tuple[dict, dict]:
    """company_tickers.json → ({TICKER: (cik, title)}, {cik: 最初の ticker})。
    1社に複数の銘柄 (GOOGL/GOOG・WFC と優先株 WFC-PA 等) があるので ticker で引く
    (旧版は cik で引き、最後に出た優先株の ticker で上書きされ WFC・MS 等 11社が引けなかった)"""
    with open(COMPANY_TICKERS_FILE, "r", encoding="utf-8") as f:
        raw = json.load(f)
    by_ticker, primary = {}, {}
    for entry in raw.values():
        cik, t = entry.get("cik_str"), str(entry.get("ticker", "")).upper()
        if not cik or not t:
            continue
        hit = (int(cik), entry.get("title", ""))
        for k in (t, t.replace("-", "."), t.replace(".", "-")):
            by_ticker.setdefault(k, hit)
        primary.setdefault(int(cik), t)
    return by_ticker, primary


def sanitize_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]', '', name)
    name = re.sub(r'\s+', '_', name.strip())
    # 末尾の「.」は落とす (旧 store は Windows で作られ、Windows がフォルダ名末尾の「.」を消していた。
    # 名前をそろえないと同じ会社のフォルダが2つになる: AAPL_Apple_Inc と AAPL_Apple_Inc.)
    return name[:80].rstrip(". ")


def _d(s: str):
    try:
        return datetime.strptime(s, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def _months(e: dict) -> int | None:
    """期間の長さ (か月)。時点の値 (start なし) は None"""
    s, t = _d(e.get("start")), _d(e.get("end"))
    if not s or not t:
        return None
    return round((t - s).days / 30.44)


def _shift_year(end: str) -> int:
    """期末日の「年」。1月上旬に終わる 52/53週決算 (例 2026-01-03 = 2025年度) を前年に寄せるため2週間戻す"""
    return (_d(end) - timedelta(days=14)).year


def _doc_ends(a: dict, lo: int, hi: int) -> list[str]:
    """書類の中の lo〜hi か月の期間の期末のうち、書類の基準日 (貸借対照表の日付) までに終わるもの。
    基準日 = 時点の値 (start なし) が多く集まる日のうち最も新しい日。
    基準日より後に終わる期間は書類の期間ではない (TEL の 10-K にある「翌年3月までの配当決議」、
    BX の 10-Q にある「決算日後の10月の配当」)。件数では判断しない: 合併の年は通年の値がわずかしか無い
    (PSKY の 2025年度は合併前後に分かれ、12か月の値は3件)"""
    cnt: dict[str, int] = {}
    for e in a["insts"]:
        cnt[e] = cnt.get(e, 0) + 1
    limit = None
    if cnt:
        top = max(cnt.values())
        limit = _d(max(e for e, n in cnt.items() if n >= 0.2 * top)) + timedelta(days=TOLERANCE_DAYS)
    return [e for e, m in a["durs"] if lo <= m <= hi and (limit is None or _d(e) <= limit)]


def _iter_facts(usgaap: dict, ifrs: dict):
    for src in (usgaap, ifrs):
        for tag in src.values():
            for arr in tag.get("units", {}).values():
                yield from arr


def find_periods(usgaap: dict, ifrs: dict) -> tuple[dict, list[str]]:
    """書類 (accn) ごとに「その書類の本来の期間」を決め、期間 → 書類の対応を作る。
    SEC の fy ラベルは信用しない (PPL は 2022〜24 年の 10-K すべてが fy=2021 だった)。

    年次: 10-K の中で 10〜14 か月の期間の最も新しい期末 = その書類の期末。
          年度の呼び方は全社一律で「期末の年」(日本の「2026年1月期」と同じ。1月上旬に終わる 52/53週決算は前年)。
          会社自身の呼び方 (fy) は使わない: 誤記が多く (PPL は 2022〜24 年の 10-K が全部 fy=2021、
          Kroger は 2025-02 期末と 2026-01 期末の両方が fy=2025)、会社ごとに期末年と1年ずれる流儀もある
    四半期: 10-Q の中の最も新しい期末と、そこで終わる最長の期間 (3/6/9 か月の累計) から Q1〜Q3。
          年度は「その後に来る年度末」の年度。まだ年度末が来ていなければ前年度 + 1
    → ({("FY"|"Q1".., 年度): {"end", "filed", "accns"}}, 警告)"""
    acc: dict[str, dict] = {}
    for e in _iter_facts(usgaap, ifrs):
        form = e.get("form") or ""
        if not (form.startswith("10-K") or form.startswith("10-Q")):
            continue
        a = acc.setdefault(e.get("accn", ""), {"form": form, "filed": e.get("filed", ""), "fys": {}, "durs": [], "insts": []})
        if e.get("fy"):
            a["fys"][e["fy"]] = a["fys"].get(e["fy"], 0) + 1
        m = _months(e)
        if m is not None:
            a["durs"].append((e.get("end", ""), m))
        elif e.get("end"):
            a["insts"].append(e["end"])
    warns: list[str] = []

    # ---- 年次 ----
    annual: dict[str, dict] = {}   # 期末日 → {"filed", "accns", "fy"}
    for accn, a in acc.items():
        if not a["form"].startswith("10-K"):
            continue
        ends = _doc_ends(a, 10, 14)
        if not ends:
            continue  # 移行期間だけの 10-KT 等
        end = max(ends)
        key = next((k for k in annual if abs((_d(k) - _d(end)).days) <= TOLERANCE_DAYS), end)
        rec = annual.setdefault(key, {"filed": a["filed"], "accns": []})
        rec["accns"].append(accn)
        rec["filed"] = min(rec["filed"], a["filed"])
    # 10-K が SEC のデータに無い年 (SPGI の 2024 年度など) は、翌年の 10-K の前年比較の期間で補う。
    # 決算期の周期 (既知の期末から ほぼ n 年) に合う期末だけを採る (途中の12か月の参考数字を拾わない)
    known = sorted(annual)
    for accn, a in acc.items():
        if not a["form"].startswith("10-K"):
            continue
        # 52/53週決算は同じ年度末が 1〜数日ちがいで2つ出る (El Pollo Loco の 2012-12-26 と 2012-12-31)。
        # set のままだと実行のたびに採る方が変わった (2026-12-19)。値の数が多い期末 = 本来の期末から見る (同数なら新しい方)
        cnt: dict[str, int] = {}
        for end in _doc_ends(a, 10, 14):
            cnt[end] = cnt.get(end, 0) + 1
        for end in sorted(cnt, key=lambda e: (cnt[e], e), reverse=True):
            if any(abs((_d(k) - _d(end)).days) <= TOLERANCE_DAYS for k in annual):
                continue
            if any(any(abs(abs((_d(k) - _d(end)).days) - round(365.25 * n)) <= 10 for n in (1, 2, 3)) for k in known):
                annual[end] = {"filed": "", "accns": []}
    periods: dict[tuple[str, int], dict] = {}
    label_of_end: dict[str, int] = {}
    # 書類のある期末を先に決め、補った期末 (翌年の比較数字) は年度が空いている時だけ使う。
    # 年度末の一覧 (四半期の判断に使う) は採用した期末だけ: LHX の決算期変更 (6月期 → 12月期) の
    # 参考の12か月 (2020-07-03 まで) が残ると、2020年4月の四半期を「年度末まで3か月 = 第3四半期」と取り違えた
    for end in sorted(annual, key=lambda e: (not annual[e]["accns"], e)):
        label = _shift_year(end)
        cur = periods.get(("FY", label))
        if cur:
            if not annual[end]["accns"]:
                continue
            warns.append(f"年度 {label} に期末が2つ ({cur['end']} / {end}) → 新しい方を採用")
            label_of_end.pop(cur["end"], None)
        periods[("FY", label)] = {"end": end, "filed": annual[end]["filed"] or None, "accns": annual[end]["accns"]}
        label_of_end[end] = label
    annual_ends = sorted(label_of_end)

    # ---- 四半期 ----
    for accn, a in acc.items():
        if not a["form"].startswith("10-Q") or not a["durs"]:
            continue
        # 期末は「四半期の長さ (2〜10か月) の期間が終わる日」の最も新しいもの。
        # 1か月だけの期間は決算日後の出来事 (BX の 2026-09 期の 10-Q にある 10月の配当等) なので使わない
        qends = _doc_ends(a, 2, 10)
        if not qends:
            continue
        end = max(qends)
        lens = {m for e, m in a["durs"] if abs((_d(e) - _d(end)).days) <= TOLERANCE_DAYS}
        nxt = [x for x in annual_ends if _d(x) >= _d(end) + timedelta(days=TOLERANCE_DAYS)]
        prv = [x for x in annual_ends if _d(x) < _d(end) - timedelta(days=TOLERANCE_DAYS)]
        if nxt and (_d(nxt[0]) - _d(end)).days < 370:
            # 次の年度末が分かっている時は「年度末まで あと何か月か」で決める。
            # 決算期を変えた年 (ADM・GPN・MOS: 6月期・5月期 → 12月期) も取り違えない
            left = round((_d(nxt[0]) - _d(end)).days / 30.44)
            q = 4 - round(left / 3)
            label = label_of_end[nxt[0]]
            basis = f"年度末 {nxt[0]} まで {left}か月"
            ok = q in (1, 2, 3) and abs(left - 3 * (4 - q)) <= 1
        elif prv:
            # 最新の年度末より後の四半期は「前年度末から何か月か」で決める (合併直後の会社は累計期間が年度の途中から始まり、
            # 長さで決めると取り違える: PSKY の 2026-03 期末は 8か月の期間を持つが Q1)。
            # 直前の年度の 10-K が SEC のデータに無い (CLX の 2026年6月期) 時は、決算期の周期で年度末を1年ずつ進める
            base, label = _d(prv[-1]), label_of_end[prv[-1]] + 1
            gap = round((_d(end) - base).days / 30.44)
            while gap > 12:
                base += timedelta(days=round(365.25))
                label += 1
                gap = round((_d(end) - base).days / 30.44)
            q = round(gap / 3)
            basis = f"前年度末 {base:%Y-%m-%d} から {gap}か月"
            ok = q in (1, 2, 3) and abs(gap - 3 * q) <= 1
        else:
            q = round(max(m for m in lens if m <= 10) / 3) if any(m <= 10 for m in lens) else 0
            if q not in (1, 2, 3) or not a["fys"]:
                continue
            label = max(a["fys"], key=a["fys"].get)
            basis, ok = "年度末が不明", True
        if not ok or not any(abs(m - 3 * q) <= 1 for m in lens):
            warns.append(f"10-Q {accn} 期末 {end} ({basis}・累計 {3 * q}か月の値なし) → 除外")
            continue
        key = (f"Q{q}", label)
        rec = periods.get(key)
        if rec and abs((_d(rec["end"]) - _d(end)).days) > TOLERANCE_DAYS:
            # 同じ年度・四半期に別の期末 = 決算期変更の前後。新しい方を採る
            if end <= rec["end"]:
                continue
            rec = None
        if rec is None:
            periods[key] = {"end": end, "filed": a["filed"], "accns": [accn]}
        else:
            rec["accns"].append(accn)
            rec["filed"] = min(rec["filed"], a["filed"])
    return periods, warns


def _pick(entries: list, accns: set | None, end: str, lo: int, hi: int, latest: bool):
    pe = _d(end)
    cands = []
    for e in entries:
        if e.get("val") is None:
            continue
        if accns is not None and e.get("accn") not in accns:
            continue
        form = e.get("form") or ""
        if not (form.startswith("10-K") or form.startswith("10-Q")):
            continue
        t = _d(e.get("end"))
        if not t or abs((t - pe).days) > TOLERANCE_DAYS:
            continue
        m = _months(e)
        if m is not None and not (lo <= m <= hi):
            continue  # 四半期の「3か月だけ」の値など (累計にそろえる)
        cands.append(e)
    if not cands:
        return None
    # 自分の書類の中では訂正 (後の提出) を優先。他の書類から補う時は最も早い提出 (= 当時の数字に近い)
    cands.sort(key=lambda e: e.get("filed", ""), reverse=latest)
    return cands[0]["val"]


# 契約外の収益がある証拠になる項目 (extract_period の総収益の判断に使う)
NON_CONTRACT_TAGS = ("RevenueNotFromContractWithCustomer", "OperatingLeaseLeaseIncome", "OperatingLeasesIncomeStatementLeaseRevenue",
                     "PremiumsEarnedNet", "InterestAndDividendIncomeOperating", "InterestIncomeOperating")


def extract_period(usgaap: dict, ifrs: dict, kind: str, period: dict) -> dict:
    non_contract = any(t in usgaap for t in NON_CONTRACT_TAGS)
    lo, hi = (10, 14) if kind == "FY" else (3 * int(kind[1]) - 1, 3 * int(kind[1]) + 1)
    own = set(period["accns"])

    def first_value(own_only: bool, tags: list[str]):
        for tag_name in tags:
            tag = usgaap.get(tag_name) or ifrs.get(tag_name)
            if not tag:
                continue
            units = tag.get("units", {})
            for u in UNIT_ORDER:
                if u in units:
                    v = _pick(units[u], own if own_only else None, period["end"], lo, hi, latest=own_only)
                    if v is not None:
                        return v
        return None

    out = {}
    for field, tags in ALL_TAGS.items():
        # まずその期の書類 (原本+訂正) から。無ければ後の書類の比較数字で補う
        v = first_value(True, tags)
        if v is None:
            v = first_value(False, tags)
        if v is not None:
            out[field] = v
    # 予備の項目: 上で取れなかった (無い・0) 時だけ。補助の項目しか無い期には足さない (期の一覧を変えないため)。
    # どれも「払った額・受け取った額」なのでプラスだけ採る (American Airlines 2021 の設備投資は前払金の返還で
    # マイナス = 現金が戻った期。支払いとして出すと向きが逆になる)
    if any(k not in SUPPLEMENT_FIELDS for k in out):
        for field, tags in FALLBACK_TAGS.items():
            if out.get(field):
                continue
            v = next((v for own_only in (True, False) for t in tags if (v := first_value(own_only, [t])) and v > 0), None)
            # 歯止め: 総資産を超える設備投資は会社側の桁の付け間違い (Corning 2011 Q1 の 1,000億ドルなど)
            if v and not (field == "capex" and (out.get("total_assets") or 0) > 0 and v > out["total_assets"]):
                out[field] = v
    # 過少計上修正: RevenueFromContractWithCustomer* は ASC606 の契約収益だけで、保険料・賃料・金利等を含まない。
    # 総収益 Revenues の方が大きく、かつ「契約外の収益がある」証拠がある時だけ Revenues を採る:
    #   ① 契約外の収益の項目 (賃料・保険料・営業上の受取利息・RevenueNotFromContract) を報告している
    #      (2026-07-11 はバークシャー型 = RevenueNotFromContract だけ。AvalonBay は賃料 2.91B・契約収益 0.007B で漏れていた)
    #   ② Revenues が契約収益の2倍以上 (契約収益が明らかに一部だけ: Charter・GE・Humana 等)
    # 無条件にしないのは、Revenues に相殺前のグロスを入れる会社があるため (Republic Services 18.42B vs 売上 16.03B、Hasbro)
    if "revenue" in out:
        total = first_value(True, ["Revenues"]) or first_value(False, ["Revenues"])
        if total and total > out["revenue"] and (non_contract or total >= 2 * out["revenue"]):
            out["revenue"] = total
        _check_revenue(out, lambda tag: first_value(True, [tag]) or first_value(False, [tag]))
    return out


def _check_revenue(out: dict, value_of) -> None:
    """売上の検算 (2026-12-17。全上場企業に広げたら、会社側の付け間違いが小型株で見つかった)。直した時は out に記録を残す。

    ① 桁の付け間違い: 売上の項目どうしがちょうど 1,000倍・100万倍ずれている時は、売上原価 (無ければ総資産) と
       桁が近い方を採る。Tigo Energy は契約収益を 54,014,000,000、Revenues を 54,014,000 で出している (正しいのは後者)
    ② 内訳に総収益の印: Revenues を採ったが SalesRevenueNet がその2倍以上ある (Andersons 2015 は Revenues 5.4M・
       SalesRevenueNet 4,198M)。営業上の受取利息・配当を採ったが総投資収益がそれより大きい (BDC の Blue Owl Technology Finance)
    """
    v = out["revenue"]
    if not v or v <= 0:
        return
    cands = {t: value_of(t) for t in ("RevenueFromContractWithCustomerExcludingAssessedTax",
                                      "RevenueFromContractWithCustomerIncludingAssessedTax", "Revenues",
                                      "SalesRevenueNet", "GrossInvestmentIncomeOperating",
                                      "InterestAndDividendIncomeOperating")}
    cands = {t: x for t, x in cands.items() if x and x > 0}
    ref = out.get("cost_of_sales") or out.get("total_assets")
    for t, w in cands.items():
        for k in (1e3, 1e6):
            for a, b in ((v, w), (w, v)):   # a が b の k 倍
                if abs(a / b / k - 1) < 0.002 and ref and ref > 0:
                    better = min((a, b), key=lambda x: abs(math.log10(x) - math.log10(abs(ref))))
                    if better != v:
                        out["_revenue_check"] = f"桁の付け間違いを修正: {v:.0f} → {better:.0f} ({t} と {k:.0f}倍ずれ)"
                        out["revenue"] = v = better
    srn = cands.get("SalesRevenueNet")
    if srn and v == cands.get("Revenues") and srn >= 2 * v:
        out["_revenue_check"] = f"Revenues {v:.0f} は内訳。SalesRevenueNet {srn:.0f} を採用"
        out["revenue"] = v = srn
    gross = cands.get("GrossInvestmentIncomeOperating")
    if gross and v == cands.get("InterestAndDividendIncomeOperating") and gross > v:
        out["_revenue_check"] = f"受取利息・配当 {v:.0f} は内訳。総投資収益 {gross:.0f} を採用"
        out["revenue"] = v = gross
    # ③ 銀行で総収益 (Revenues・RevenuesNetOfInterestExpense) を出していない会社は、契約収益 (= 手数料収入。
    # 非金利収入の一部) が売上になっていた (2026-12-21: Provident Financial 0.73億ドル・Huntington 15.6億ドル。
    # 純利益の方が大きく見える)。純金利収入 + 非金利収入 にそろえる (JPM の Revenues 1,824億ドルと同じ組み立て)。
    # 売上が非金利収入以下 (= その一部) のときと、受取利息の総額 (InterestAndDividendIncomeOperating) を売上に
    # していたとき。Fifth Third は年度によって 手数料収入 (2023年 5.8億ドル) と 受取利息の総額 (2025年 99億ドル)
    # が入れ替わり、前年比が意味をなさなかった
    # 非金利収入はマイナスの年がある (Truist 2024: 有価証券の売却損 66.5億ドルで -12億ドル。プラスに限ると
    # その年だけ受取利息の総額が残り、前後の年との比が崩れる)。合計がプラスの時だけ
    nii, nonii = value_of("InterestIncomeExpenseNet"), value_of("NoninterestIncome")
    if (nii and nonii and nii > 0 and nii + nonii > 0
            and (v <= nonii or v == value_of("InterestAndDividendIncomeOperating"))
            and not value_of("Revenues") and not value_of("RevenuesNetOfInterestExpense")):
        what = "非金利収入の内訳" if v <= nonii else "受取利息の総額 (支払利息・非金利収入を含まない)"
        out["_revenue_check"] = f"銀行: 売上 {v:.0f} は{what}。純金利収入 {nii:.0f} + 非金利収入 {nonii:.0f} を採用"
        out["revenue"] = nii + nonii


# 通年の値が無い期間項目を「第3四半期までの累計 + 第4四半期 (10-K の3か月)」で補う対象 (金額の損益・CF だけ。
# 1株当たり・株数・比率は足せないので除く)
from us_tag_mapping import PL_TAGS, CF_TAGS  # noqa: E402
SUMMABLE = [f for f in {**PL_TAGS, **CF_TAGS} if not any(k in f for k in ("eps", "per_share", "shares", "ratio", "rate"))]


def fill_from_q4(usgaap: dict, ifrs: dict, annual: dict, fy_period: dict, q3: dict, q3_period: dict) -> list[str]:
    """L3Harris FY2025 のように、10-K に通年の売上が無く第4四半期 (3か月) だけある会社の補完。
    Q3 累計の期末と年度末の間が3か月の時だけ使う。補った項目名を返す"""
    gap = round((_d(fy_period["end"]) - _d(q3_period["end"])).days / 30.44)
    if gap != 3:
        return []
    filled = []
    own = set(fy_period["accns"])
    for field in SUMMABLE:
        if field in annual or field not in q3:
            continue
        for tag_name in ALL_TAGS[field]:
            tag = usgaap.get(tag_name) or ifrs.get(tag_name)
            if not tag or "USD" not in tag.get("units", {}):
                continue
            v = _pick(tag["units"]["USD"], own, fy_period["end"], 2, 4, latest=True)
            if v is None:
                continue
            base = q3[field]
            # 歯止め: L3Harris FY2025 の「第4四半期」219億ドルは、実は通年の値に誤った開始日が付いたもの
            # (9か月累計 162億ドルより大きい)。足すと 381億ドルになる
            if base > 0 and v >= 0:
                if 1.15 * base <= v <= 1.6 * base:
                    annual[field] = v              # 日付を誤った通年の値
                elif v <= 0.8 * base:
                    annual[field] = base + v       # 普通の第4四半期
                else:
                    break                          # 判断できない → 補わない
                filled.append(field)
            break
    return filled


FILING_FACTS_DIR = EDGAR_DATA_DIR / "filing_facts"


def merge_filing_facts(cik: int, usgaap: dict, ifrs: dict) -> int:
    """companyfacts に無い書類の値 (fetch_missing_filings.py → filing_facts.py) を合流させる。
    companyfacts に後から入った書類は companyfacts の方を使う (同じ書類を二重にしない)。→ 合流した書類の数"""
    p = FILING_FACTS_DIR / f"CIK{cik:010d}.json"
    if not p.exists():
        return 0
    have = {e.get("accn") for e in _iter_facts(usgaap, ifrs)}
    extra = json.loads(p.read_text(encoding="utf-8"))
    added = set()
    for ns, target in (("us-gaap", usgaap), ("ifrs-full", ifrs)):
        for tag, v in extra.get("facts", {}).get(ns, {}).items():
            for unit, arr in v.get("units", {}).items():
                new = [e for e in arr if e.get("accn") not in have]
                if new:
                    target.setdefault(tag, {"units": {}}).setdefault("units", {}).setdefault(unit, []).extend(new)
                    added.update(e["accn"] for e in new)
    return len(added)


def _merge_facts(usgaap: dict, ifrs: dict, src: dict) -> None:
    """別の CIK の companyfacts (前身の会社) の値を足す。同じ書類・同じ期間・同じ値は重ねない"""
    for tax, dst in (("us-gaap", usgaap), ("ifrs-full", ifrs)):
        for tag, obj in (src.get(tax) or {}).items():
            units = dst.setdefault(tag, {}).setdefault("units", {})
            for unit, arr in (obj.get("units") or {}).items():
                cur = units.setdefault(unit, [])
                seen = {(x.get("accn"), x.get("start"), x.get("end"), x.get("val")) for x in cur}
                cur.extend(x for x in arr if (x.get("accn"), x.get("start"), x.get("end"), x.get("val")) not in seen)


def convert_company(cik: int, predecessors: tuple[int, ...] = ()) -> tuple[dict, list[str]]:
    """→ ({(fy, "FY"|"Q1"..): {"period_end", "filed", "data"}}, 警告)
    predecessors: 持株会社化などで登録番号 (CIK) が変わった会社の前の CIK (us_universe.py が社名の一致で決める)。
    ExxonMobil は 2026 年に新しい持株会社 (CIK 2115436) へ移り、過去の決算は旧 CIK 34088 にある"""
    path = COMPANYFACTS_DIR / f"CIK{cik:010d}.json"
    usgaap, ifrs, warns_pre = {}, {}, []
    if path.exists():
        facts = json.loads(path.read_text(encoding="utf-8")).get("facts", {})
        usgaap, ifrs = facts.get("us-gaap", {}), facts.get("ifrs-full", {})
    for pc in predecessors:
        pp = COMPANYFACTS_DIR / f"CIK{pc:010d}.json"
        if pp.exists():
            _merge_facts(usgaap, ifrs, json.loads(pp.read_text(encoding="utf-8")).get("facts", {}))
            merge_filing_facts(pc, usgaap, ifrs)
            warns_pre.append(f"前身の CIK {pc} の値を合流")
    if not usgaap and not ifrs:
        return {}, ["companyfacts なし"]
    n_extra = merge_filing_facts(cik, usgaap, ifrs)
    periods, warns = find_periods(usgaap, ifrs)
    warns = warns_pre + warns
    if n_extra:
        warns.append(f"companyfacts に無い書類 {n_extra} 件の値を書類の XBRL から合流 (filing_facts)")
    out = {}
    for (kind, fy), p in sorted(periods.items(), key=lambda x: (x[0][1], x[0][0])):
        if fy < FIRST_YEAR:
            continue
        vals = extract_period(usgaap, ifrs, kind, p)
        if any(k not in SUPPLEMENT_FIELDS for k in vals):   # 補助の項目だけの期は作らない
            out[(fy, kind)] = {"period_end": p["end"], "filed": p["filed"], "data": vals}
    for (fy, kind), rec in out.items():
        q3 = out.get((fy, "Q3"))
        if kind == "FY" and q3:
            filled = fill_from_q4(usgaap, ifrs, rec["data"], periods[("FY", fy)], q3["data"], periods[("Q3", fy)])
            if filled:
                rec["data"]["_q4_derived_fields"] = filled
                warns.append(f"{fy} 通年の値が無い {len(filled)} 項目を Q3累計+Q4 で補完 ({', '.join(filled[:5])})")
    return out, warns


def save_company(out_root: Path, ticker: str, company_name: str, periods: dict) -> int:
    d = out_root / f"{ticker}_{sanitize_name(company_name)}"
    d.mkdir(parents=True, exist_ok=True)
    n = 0
    for (fy, fp), p in periods.items():
        doc = {"company_code": ticker, "fiscal_year": fy}
        if fp != "FY":
            doc["quarter"] = int(fp[1])
        doc.update({"period_end": p["period_end"], "filed": p["filed"], "data": p["data"]})
        name = f"{fy}.json" if fp == "FY" else f"{fy}_{fp}.json"
        (d / name).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description="companyfacts → us_xbrl_store (年次+四半期)")
    ap.add_argument("--ticker", help="1社 (互換)")
    ap.add_argument("--tickers", help="カンマ区切り")
    ap.add_argument("--tickers-file", help="1行1銘柄のファイル")
    ap.add_argument("--sp500", action="store_true", help="sp500.txt (互換)")
    ap.add_argument("--out", default=str(US_XBRL_STORE), help="出力先 (既定 us_xbrl_store)")
    ap.add_argument("--report", help="社ごとの結果 (期数・警告) を JSON で書く")
    args = ap.parse_args()

    by_ticker, primary = load_tickers()
    # us_universe.py の結果 (掲載企業の CIK と前身の CIK)。無ければ company_tickers.json だけで引く
    universe = {}
    uni_path = EDGAR_DATA_DIR / "us_universe.json"
    if uni_path.exists():
        universe = {r["ticker"]: r for r in json.loads(uni_path.read_text(encoding="utf-8")).get("included", [])}

    wanted: list[str] = []
    if args.ticker:
        wanted = [args.ticker.upper()]
    elif args.tickers:
        wanted = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    elif args.tickers_file or args.sp500:
        f = Path(args.tickers_file) if args.tickers_file else Path(__file__).parent / "sp500.txt"
        wanted = [l.strip().upper() for l in f.read_text().splitlines() if l.strip()]
    else:
        wanted = sorted(primary.values())

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    report = {}
    ok = empty = missing = 0
    for i, t in enumerate(wanted, 1):
        hit = by_ticker.get(t)
        if not hit:
            missing += 1
            report[t] = {"error": "company_tickers.json に無い"}
            continue
        cik, title = hit
        if t in universe:
            cik = universe[t].get("cik", cik)
        try:
            periods, warns = convert_company(cik, tuple(universe.get(t, {}).get("predecessorCiks", [])))
        except Exception as e:  # 1社の失敗で全体を止めない (結果に残す)
            report[t] = {"error": repr(e)}
            continue
        if not periods:
            empty += 1
            report[t] = {"cik": cik, "periods": 0, "warnings": warns}
            continue
        # フォルダ名の ticker は指定どおり (サイトの銘柄コード。WFC・GOOG・BRK-A 等)
        n = save_company(out_root, t, title, periods)
        ok += 1
        fys = sorted(fy for fy, fp in periods if fp == "FY")
        qs = sorted(f"{fy}{fp}" for fy, fp in periods if fp != "FY")
        report[t] = {"cik": cik, "files": n, "annual": [fys[0], fys[-1]] if fys else None,
                     "latest_quarter": qs[-1] if qs else None, "warnings": warns}
        if i % 100 == 0:
            print(f"  {i}/{len(wanted)} ok={ok} empty={empty} missing={missing}")
    print(f"done: {len(wanted)} 社 → ok={ok} empty={empty} missing={missing} (出力 {out_root})")
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()

"""
【役割】fetch_missing_filings.py が保存した書類の XBRL インスタンス → companyfacts と同じ形の値 (edgar_data/filing_facts/)
【呼び出し元】手動 (fetch_missing_filings.py の後)。ネットには出ない
【状態】2026-12-14 新設。companyfacts_to_xbrl_store.py が companyfacts に無い書類の値として合流させる。一覧: README.md

読むのは「次元の無い」値だけ (会社全体の数字)。電力会社などが子会社と1本で出す書類では、子会社の数字は
dei:LegalEntityAxis などの次元つきで入っているので、それを除けば親会社の数字だけが残る。

出力: edgar_data/filing_facts/CIK{cik:010d}.json
    {"cik", "accns": [...], "facts": {"us-gaap": {tag: {"units": {"USD": [{"start", "end", "val", "accn", "fy", "fp", "form", "filed"}]}}}}}

Usage:
    ../.venv/bin/python filing_facts.py            # 保存済みの書類すべて
"""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402

FILINGS_DIR = config.EDGAR_DATA_DIR / "filings"
OUT_DIR = config.EDGAR_DATA_DIR / "filing_facts"

# 取り込まない書類 (理由つき)。同じ CIK でも中身が別の会社の続きになっている書類など
EXCLUDE = {
    # EQR (CIK 906107) は AvalonBay と合併し VIVMARK RESIDENTIAL (VMRK) に (AVB は 2026-08-17 に上場廃止の 25-NSE)。
    # この 10-Q の比較数字 (2025年末の不動産・現金など) は EQR 自身の過去と一致せず、EQR の続きとして並べられない
    "0001193125-26-453735": "EQR の合併後の 10-Q (比較数字が EQR の過去と続かない)",
}

XBRLI = "http://www.xbrl.org/2003/instance"
NS_PREFIX = (("fasb.org/us-gaap", "us-gaap"), ("ifrs.org", "ifrs-full"), ("xbrl.sec.gov/dei", "dei"))


def _ns(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        uri, local = tag[1:].split("}", 1)
        return uri, local
    return "", tag


def _prefix(uri: str) -> str | None:
    for key, p in NS_PREFIX:
        if key in uri:
            return p
    return None


def _unit_name(unit: ET.Element) -> str:
    def m(e):
        return (e.text or "").strip().split(":")[-1]
    measure = f"{{{XBRLI}}}measure"
    div = unit.find(f"{{{XBRLI}}}divide")
    if div is not None:
        num = div.find(f"{{{XBRLI}}}unitNumerator")
        den = div.find(f"{{{XBRLI}}}unitDenominator")
        return "*".join(m(x) for x in num.iter(measure)) + "/" + "*".join(m(x) for x in den.iter(measure))
    return "*".join(m(x) for x in unit.iter(measure))  # iso4217:USD → USD、xbrli:shares → shares (companyfacts と同じ)


def parse_instance(path: Path, meta: dict) -> dict:
    """→ {"us-gaap": {tag: {"units": {unit: [entry]}}}, ...}"""
    root = ET.parse(path).getroot()
    contexts: dict[str, dict | None] = {}
    for c in root.iter(f"{{{XBRLI}}}context"):
        dims = any(_ns(x.tag)[1] in ("explicitMember", "typedMember") for x in c.iter())
        if dims:
            contexts[c.get("id")] = None  # 次元つき (子会社・事業区分など) は使わない
            continue
        per = c.find(f"{{{XBRLI}}}period")
        inst = per.find(f"{{{XBRLI}}}instant")
        if inst is not None:
            contexts[c.get("id")] = {"end": inst.text.strip()}
        else:
            contexts[c.get("id")] = {"start": per.find(f"{{{XBRLI}}}startDate").text.strip(),
                                     "end": per.find(f"{{{XBRLI}}}endDate").text.strip()}
    units = {u.get("id"): _unit_name(u) for u in root.iter(f"{{{XBRLI}}}unit")}

    fy = fp = None
    for e in root:
        uri, local = _ns(e.tag)
        if _prefix(uri) == "dei" and contexts.get(e.get("contextRef")) is not None:
            if local == "DocumentFiscalYearFocus" and (e.text or "").strip().isdigit():
                fy = int(e.text.strip())
            elif local == "DocumentFiscalPeriodFocus":
                fp = (e.text or "").strip()

    out: dict = {}
    seen = set()
    for e in root:
        uri, local = _ns(e.tag)
        p = _prefix(uri)
        if p not in ("us-gaap", "ifrs-full") or e.get("unitRef") is None:
            continue
        ctx = contexts.get(e.get("contextRef"))
        if ctx is None:
            continue
        if e.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true":
            continue
        try:
            val = float((e.text or "").strip())
        except ValueError:
            continue
        if val == int(val) and abs(val) < 1e18:
            val = int(val)
        unit = units.get(e.get("unitRef"), "")
        key = (p, local, unit, ctx.get("start"), ctx["end"])
        if key in seen:
            continue  # 同じ値が表と注記に二重に出る
        seen.add(key)
        entry = {**ctx, "val": val, "accn": meta["accn"], "fy": fy, "fp": fp, "form": meta["form"], "filed": meta["filed"]}
        out.setdefault(p, {}).setdefault(local, {"units": {}})["units"].setdefault(unit, []).append(entry)
    return out


def main() -> int:
    if not FILINGS_DIR.exists():
        print(f"{FILINGS_DIR} がありません (先に fetch_missing_filings.py)")
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    n_co = n_doc = 0
    for cdir in sorted(FILINGS_DIR.glob("CIK*")):
        merged: dict = {}
        accns = []
        for ddir in sorted(cdir.iterdir()):
            mp = ddir / "meta.json"
            if not mp.exists():
                continue
            meta = json.loads(mp.read_text(encoding="utf-8"))
            if meta["accn"] in EXCLUDE:
                print(f"  {meta['ticker']:6} {meta['form']:6} {meta['report']} 除外: {EXCLUDE[meta['accn']]}")
                continue
            facts = parse_instance(ddir / meta["instance"], meta)
            for p, tags in facts.items():
                for tag, v in tags.items():
                    for unit, arr in v["units"].items():
                        merged.setdefault(p, {}).setdefault(tag, {"units": {}})["units"].setdefault(unit, []).extend(arr)
            accns.append(meta["accn"])
            n_doc += 1
            n_vals = sum(len(a) for t in facts.values() for v in t.values() for a in v["units"].values())
            print(f"  {meta['ticker']:6} {meta['form']:6} {meta['report']} {n_vals:5} 値")
        if accns:
            cik = int(cdir.name[3:])
            (OUT_DIR / f"{cdir.name}.json").write_text(
                json.dumps({"cik": cik, "accns": accns, "facts": merged}, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8")
            n_co += 1
    print(f"done: {n_co} 社・{n_doc} 書類 → {OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

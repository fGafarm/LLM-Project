"""
【役割】10-K から書いた日本語のまとめ (out/{id}.json) を機械で検査する。--apply で、通ったものを output/ja10k/ に出典つきで保存する
【呼び出し元】サブエージェント (自分の担当分の検査) と手動 (--apply)。規則は ja_10k/GUIDE.md
【状態】2026-12-19 新規

検査すること (1つでも外れたら FAIL = サイトに出さない):
- 形 (キー・件数・長さ)、日本語で書いてある、文末が「。」
- 金額 ($・ドル) と割合 (%) が無い
- 数字は、抜き出し (in/{id}.json) にある数字だけ
- アルファベットの語 (固有名詞) は、抜き出し・会社名にある語か、一般的な略語だけ → 知識で補った名前を落とす
- 資料への言及・投資判断の言葉・「です・ます」が無い

Usage:
    python ja_10k/check.py AAPL_FY2026 MSFT_FY2026      # 検査だけ
    python ja_10k/check.py --all --apply                 # out/ にあるもの全部を検査し、通ったものを保存
"""
import argparse
import datetime
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import OUT, WORK  # noqa: E402

MONEY = re.compile(r"[$＄]|(?<![ァ-ヶー])ドル|USD|(?<![ァ-ヶー])セント(?![ァ-ヶー])")   # エクアドル・ハンドル・パーセントは金額ではない
PCT = re.compile(r"\d\s*(?:%|％|パーセント)|割(?:以上|未満|超|弱|強|程度)")
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9'’&\-]*[A-Za-z0-9]|[A-Za-z]")
KANA = re.compile(r"[ぁ-んァ-ヶ]")
META = re.compile(r"10-K|Form\s*10|年次報告書|本報告書|記載され|記載があ|記載がな|開示され|開示してい|によれば|によると|と述べ|と説明してい|と報告してい"
                  r"|抜き出し|提供された|入力|不明|情報がな|言及")
JUDGE = re.compile(r"有望|魅力的|割安|割高|買い時|売り時|買い推奨|おすすめ|強気|弱気|投資すべき|狙い目|期待できる|期待される|見込まれる|と予想")
POLITE = re.compile(r"(?:です|ます|でした|ました|ません)(?:。|が、|ので)")
ENGLISH_RUN = re.compile(r"(?:[A-Za-z][A-Za-z'’\-]*[,;]?\s+){6,}[A-Za-z]")   # 英語の文が残っている (7語以上の連なり)
WORD_NUM = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
            "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "single": "1", "first": "1", "second": "2", "third": "3",
            "both": "2", "dual": "2", "fourth": "4"}
# 抜き出しに無くても使ってよい一般的な略語・単位 (固有名詞ではないもの)
ALLOW = {w.lower() for w in """
AI IT IoT SaaS PaaS IaaS API OS PC EC CRM ERP DX ID EV HEV PHEV LED LCD OLED GPS RFID TV DVD CD AR VR XR ML GPU CPU RAM SSD HDD
FDA EPA SEC FTC FCC FAA DOE DOD DOJ IRS FDIC OCC CFPB FINRA NASA EU UK US USA UAE ASEAN OPEC NATO WHO WTO GDP CPI ESG
REIT ETF IPO SPAC BDC LLC LP LLP Inc Corp Co Ltd PLC NV SA AG SE
M&A R&D OEM ODM EMS CMO CDMO CRO PBM HMO PPO NGL LNG LPG CNG RNG E&P MLP CO2 ESOP SBA
B2B B2C D2C DTC OTC ATM POS HVAC MRO EPC MSO ISP MVNO 5G 4G LTE WiFi Wi-Fi
CEO CFO COO CTO GAAP NASDAQ NYSE SOFR LIBOR FX KYC AML PPP COVID COVID-19 mRNA DNA RNA CAR-T PD-1 HIV
kg km kW MW GW kWh MWh GWh Bcf MMBtu boe
""".split()}


NAME_GENERIC = {"corp", "corporation", "company", "holdings", "holding", "group", "limited", "incorporated", "international",
                "technologies", "technology", "therapeutics", "energy", "financial", "bancorp", "capital", "global",
                "health", "sciences", "solutions", "systems", "industries", "resources", "trust", "acquisition"}


def numbers(s: str) -> set[str]:
    return {m.group(0).replace(",", "").rstrip(".") for m in NUM.finditer(s)}


def check_one(cid: str) -> tuple[list[str], list[str], dict | None]:
    """(FAIL の理由, WARN, 保存する中身)"""
    fails, warns = [], []
    src_p, out_p = WORK / "in" / f"{cid}.json", WORK / "out" / f"{cid}.json"
    if not src_p.exists():
        return [f"in/{cid}.json が無い"], warns, None
    if not out_p.exists():
        return [f"out/{cid}.json が無い"], warns, None
    src = json.loads(src_p.read_text(encoding="utf-8"))
    try:
        out = json.loads(out_p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return [f"JSON として読めない: {e}"], warns, None
    biz, risks = out.get("businessOverview"), out.get("risks")
    if out.get("id") != cid:
        fails.append(f"id が違う ({out.get('id')!r})")
    if not isinstance(biz, str) or not isinstance(risks, list):
        return fails + ["businessOverview (文字列) か risks (リスト) が無い"], warns, None
    if not (180 <= len(biz) <= 520):
        fails.append(f"businessOverview が {len(biz)} 字 (250〜450字)")
    if src.get("riskFactors") is None:
        if risks:
            fails.append("リスク要因の抜き出しが NONE なのに risks を書いている")
    elif not (3 <= len(risks) <= 5):
        fails.append(f"risks が {len(risks)} 件 (3〜5件)")
    texts = [("businessOverview", biz)]
    seen = set()
    for i, r in enumerate(risks):
        if not isinstance(r, dict) or not isinstance(r.get("category"), str) or not isinstance(r.get("description"), str):
            fails.append(f"risks[{i}] の形が違う (category と description)")
            continue
        c, d = r["category"].strip(), r["description"].strip()
        if not (1 <= len(c) <= 12):
            fails.append(f"risks[{i}].category が {len(c)} 字 (12字以内)")
        if not (45 <= len(d) <= 200):
            fails.append(f"risks[{i}].description が {len(d)} 字 (60〜160字)")
        if d in seen:
            fails.append(f"risks[{i}] が重複")
        seen.add(d)
        texts.append((f"risks[{i}]", c + "。" + d))
    source = " ".join(str(src.get(k) or "") for k in ("business", "riskFactors", "companyName", "industry", "ticker"))
    src_nums = numbers(source) | {str(src.get("fiscalYear"))}
    src_lower = source.lower()
    for w, n in WORD_NUM.items():
        if re.search(rf"\b{w}\b", src_lower):
            src_nums.add(n)
    src_words = {w.lower().replace("’", "'") for w in WORD.findall(source)}
    src_flat = re.sub(r"[^a-z0-9]", "", src_lower)
    for name, t in texts:
        if not KANA.search(t):
            fails.append(f"{name}: 日本語で書かれていない")
        if not t.rstrip().endswith("。"):
            fails.append(f"{name}: 文末が「。」でない")
        if MONEY.search(t):
            fails.append(f"{name}: 金額が入っている ({MONEY.search(t).group(0)})")
        if PCT.search(t):
            fails.append(f"{name}: 割合が入っている ({PCT.search(t).group(0)})")
        bad = sorted(n for n in numbers(t) if n not in src_nums)
        if bad:
            fails.append(f"{name}: 抜き出しに無い数字 {bad}")
        badw = []
        for w in WORD.findall(t):
            k = w.lower().replace("’", "'")
            if k in src_words or k in ALLOW or len(k) < 2:
                continue
            # つなぎ方の違い (Wi-Fi / WiFi、e-commerce / ecommerce) と所有格は同じ語とみなす
            if re.sub(r"[^a-z0-9]", "", k) in src_flat and len(k) >= 4:
                continue
            badw.append(w)
        if badw:
            fails.append(f"{name}: 抜き出しに無いアルファベットの語 {sorted(set(badw))}")
        for pat, label in ((META, "資料についての言及"), (JUDGE, "投資判断・予測の言葉"), (POLITE, "です・ます"),
                           (ENGLISH_RUN, "英語の文が残っている")):
            m = pat.search(t)
            if m:
                fails.append(f"{name}: {label} ({m.group(0)[:30]})")
        if "®" in t or "™" in t:
            fails.append(f"{name}: ®・™ が付いている")
    # 社名が提出後に変わった会社: 文の主語は 10-K を出した時の社名。今の社名だけにある語で書き出していたら落とす
    # (Perceptive Capital Solutions Corp の 10-K を「Freenome, Inc. は blank check company」と書いた例)
    if src.get("currentName"):
        lead = re.split(r"\s*は[、,\s]", biz, maxsplit=1)[0][:120].lower()
        filed_words = set(re.findall(r"[a-z0-9]+", (src.get("companyName") or "").lower()))
        only_new = [w for w in re.findall(r"[a-z0-9]+", src["currentName"].lower())
                    if len(w) >= 4 and w not in filed_words and w not in NAME_GENERIC]
        lead_words = set(re.findall(r"[a-z0-9]+", lead))   # 語の単位で比べる (LASE Corp. の lase が Laser に当たらないように)
        hit = [w for w in only_new if w in lead_words]
        if hit:
            fails.append(f"businessOverview: 書き出しが今の社名 ({src['currentName']})。10-K の社名 ({src.get('companyName')}) で書く")
    first = (src.get("companyName") or "").split()[0].lower().strip(",.")
    if first and first not in biz[:120].lower():
        warns.append("1文目に会社名が見当たらない")
    if fails:
        return fails, warns, None
    saved = {"id": cid, "ticker": src["ticker"], "companyName": src.get("companyName"), "fiscalYear": src["fiscalYear"],
             "periodEnd": src.get("periodEnd"), "accession": src.get("accession"),
             "source": "10-K Item 1 (Business)・Item 1A (Risk Factors) の本文", "written": datetime.date.today().isoformat(),
             "businessOverview": biz.strip(),
             "risks": [{"category": r["category"].strip(), "description": r["description"].strip()} for r in risks]}
    if src.get("currentName"):
        saved["currentName"] = src["currentName"]   # 10-K の後に社名が変わった (companyName は提出時の社名)
    return fails, warns, saved


def main() -> int:
    ap = argparse.ArgumentParser(description="10-K から書いた日本語のまとめを検査する")
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--all", action="store_true", help="out/ にあるもの全部")
    ap.add_argument("--apply", action="store_true", help="通ったものを output/ja10k/ に保存する")
    ap.add_argument("--quiet", action="store_true", help="PASS の行を出さない")
    ap.add_argument("--report", help="結果を JSON で書く")
    args = ap.parse_args()
    ids = sorted(p.stem for p in (WORK / "out").glob("*.json")) if args.all else args.ids
    if not ids:
        print("id を指定する (または --all)")
        return 2
    if args.apply:
        OUT.mkdir(parents=True, exist_ok=True)
    n_pass = n_fail = 0
    rep = {}
    for cid in ids:
        fails, warns, saved = check_one(cid)
        rep[cid] = {"fails": fails, "warns": warns}
        if fails:
            n_fail += 1
            print(f"FAIL {cid}")
            for f in fails:
                print(f"   - {f}")
        else:
            n_pass += 1
            if not args.quiet:
                print(f"PASS {cid}" + (f"  (WARN: {'; '.join(warns)})" if warns else ""))
            if args.apply:
                (OUT / f"{cid}.json").write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"--- PASS {n_pass} / FAIL {n_fail} (全 {len(ids)})")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())

"""訳文 (作業場所の out/*.json) の機械検査。usage: check.py [id ...]  (省略で out/ 全部)

FAIL: 項目・件数の不一致 / 英文の数字が訳文に無い / 英語の文が残っている / 日本語が無い / 見出し数の違い / 長さが極端
WARN: 原文に無い数字 (日付の変換などで正しいこともある)
"""
import json
import re
import sys

from _paths import WORK

NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
ENGRUN = re.compile(r"(?:\b[A-Za-z][A-Za-z'’\-]*\b[\s,;:()]+){6,}[A-Za-z]")
JA = re.compile(r"[぀-ヿ一-鿿]")
# 金額 ($ 付き) でない "3.3 million" "1 billion" は、日本語の数え方 (330万・10億) に直してよい
UNIT = re.compile(r"(?<![$\d.,])(\d[\d,]*(?:\.\d+)?)\s?(million|billion|trillion)(?![A-Za-z])", re.I)


def ja_amount(num: str, unit: str) -> str:
    """'3.3', 'million' → '330万'。'200', 'million' → '2億'。桁区切りは付けない"""
    man = round(float(num.replace(",", "")) * {"million": 100, "billion": 100000, "trillion": 100000000}[unit.lower()], 6)
    for size, name in ((1e8, "兆"), (1e4, "億"), (1, "万")):
        if man >= size:
            return f"{man / size:.10g}{name}"
    return f"{man:.10g}万"


def nums(s):
    return {n.replace(",", "").rstrip(".") for n in NUM.findall(s)}


def pairs(a, b, path=""):
    if isinstance(a, str):
        yield path, a, b
    elif isinstance(a, list):
        if not isinstance(b, list) or len(a) != len(b):
            yield path, None, f"件数 {len(a)}→{len(b) if isinstance(b, list) else type(b).__name__}"
            return
        for i, (x, y) in enumerate(zip(a, b)):
            yield from pairs(x, y, f"{path}[{i}]")
    elif isinstance(a, dict):
        if not isinstance(b, dict) or set(a) != set(b):
            yield path, None, "辞書のキーが違う"
            return
        for k in a:
            yield from pairs(a[k], b[k], f"{path}.{k}")


def check(i):
    en = json.loads((WORK / "in" / f"{i}.json").read_text(encoding="utf-8"))["fields"]
    try:
        ja = json.loads((WORK / "out" / f"{i}.json").read_text(encoding="utf-8"))["fields"]
    except Exception as e:
        return [f"読めない: {e}"], []
    errs, warns = [], []
    if set(en) != set(ja):
        errs.append(f"項目の違い: 不足 {sorted(set(en) - set(ja))} 余分 {sorted(set(ja) - set(en))}")
    for k in en:
        if k not in ja:
            continue
        for path, a, b in pairs(en[k], ja[k], k):
            if a is None:
                errs.append(f"{path}: {b}")
                continue
            if not isinstance(b, str):
                errs.append(f"{path}: 文字列でない")
                continue
            nb = {n.replace(",", "") for n in NUM.findall(b)}
            jb = b.replace(",", "")
            alt = {m.group(1).replace(",", "").rstrip("."): ja_amount(m.group(1), m.group(2)) for m in UNIT.finditer(a)}
            lost = [n for n in nums(a) if n not in jb and not (n in alt and alt[n] in jb)]
            if lost:
                errs.append(f"{path}: 数字が消えた {lost[:6]}")
            extra = [n for n in nb - nums(a) if not (n.isdigit() and int(n) <= 12)]
            if extra:
                warns.append(f"{path}: 原文に無い数字 {sorted(extra)[:6]}")
            if len(a) > 25 and not JA.search(b):
                errs.append(f"{path}: 日本語が無い")
            m = ENGRUN.search(b)
            if m:
                errs.append(f"{path}: 英文が残っている「{m.group(0)[:60]}」")
            if a.count("\n#") != b.count("\n#") or a.startswith("#") != b.startswith("#"):
                errs.append(f"{path}: 見出しの数 {a.count(chr(10) + '#')}→{b.count(chr(10) + '#')}")
            if len(a) > 80 and not (0.18 <= len(b) / len(a) <= 1.3):
                errs.append(f"{path}: 長さ {len(a)}→{len(b)}")
    return errs, warns


def main() -> int:
    ids = sys.argv[1:] or sorted(p.stem for p in (WORK / "out").glob("*.json"))
    fail = 0
    for i in ids:
        errs, warns = check(i)
        if errs:
            fail += 1
            print(f"FAIL {i}")
            for e in errs[:12]:
                print(f"   {e}")
        else:
            print(f"PASS {i}" + (f"  (WARN {len(warns)}: {warns[0][:90]})" if warns else ""))
    print(f"--- {len(ids)} 件 / FAIL {fail} 件")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())

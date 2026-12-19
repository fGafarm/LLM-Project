"""訳文に残った "200 million" "1 billion" を日本語の数え方 (2億・10億) に直す。金額 ($ 付き) は触らない。

usage: normalize.py [--ja]   (既定は作業場所の out/。--ja で output/ja/ の日本語版)
"""
import json
import re
import sys

from _paths import FIELDS, JA, WORK
from check import JA as JA_CHAR
from check import UNIT, ja_amount


_UNIT_JA = re.compile(UNIT.pattern + r"(?:\s(?=[ぁ-んァ-ヶ一-龥]))?", re.I)  # 後ろの空白も詰める


_HYAKUMAN = re.compile(r"(?<![$\d.,])(\d[\d,]*\.\d+)百万(?!ドル)")  # 「3.3百万件」→「330万件」


def _conv(num: str, unit: str = "million") -> str:
    s = ja_amount(num, unit)
    head, name = s[:-1], s[-1]
    if "." not in head and len(head) > 3:
        head = f"{int(head):,}"
    return head + name


def fix(text: str) -> str:
    if not JA_CHAR.search(text):  # 英語のままの文は触らない
        return text

    text = _HYAKUMAN.sub(lambda m: _conv(m.group(1)), text)
    return _UNIT_JA.sub(lambda m: _conv(m.group(1), m.group(2)), text)


def walk(x):
    if isinstance(x, str):
        return fix(x)
    if isinstance(x, list):
        return [walk(v) for v in x]
    if isinstance(x, dict):
        return {k: walk(v) for k, v in x.items()}
    return x


def main() -> None:
    ja = "--ja" in sys.argv
    n = 0
    for p in sorted((JA if ja else WORK / "out").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        box = d["report"] if ja else d["fields"]
        done = (d.get("meta") or {}).get("translation", {}).get("fields", []) if ja else FIELDS
        new = {k: (walk(v) if (k in done) else v) for k, v in box.items()}
        if new != box:
            d["report" if ja else "fields"] = new
            p.write_text(json.dumps(d, ensure_ascii=False, indent=2 if ja else 1), encoding="utf-8")
            n += 1
            print("直した", p.stem)
    print(f"{n} 件")


if __name__ == "__main__":
    main()

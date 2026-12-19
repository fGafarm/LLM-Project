"""英語の分析 (output/{ticker}_FY{year}.json) から、訳す項目だけを作業場所の in/ に抜き出す。

usage: extract.py [--fields businessOverview,risks] [--all]
  --fields  訳す項目 (既定は事業内容とリスク。数字の分析の欄はサイトに出していないので訳さない)
  --all     訳し済みの会社も出す (既定は、その項目がまだ日本語になっていない会社だけ)
"""
import argparse
import json

from _paths import FIELDS, JA, SRC, WORK


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fields", default="businessOverview,risks")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    fields = [f for f in args.fields.split(",") if f in FIELDS]
    (WORK / "in").mkdir(parents=True, exist_ok=True)
    (WORK / "out").mkdir(parents=True, exist_ok=True)
    n = chars = 0
    for p in sorted(SRC.glob("*_FY*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        rep = d.get("report") or {}
        want = fields
        ja_path = JA / p.name
        if ja_path.exists() and not args.all:
            done = (json.loads(ja_path.read_text(encoding="utf-8")).get("meta") or {}).get("translation", {}).get("fields", [])
            want = [f for f in fields if f not in done]
        f = {k: rep.get(k) for k in want if rep.get(k) not in (None, "", [])}
        if not f:
            continue
        out = {"id": p.stem, "companyName": d.get("companyName"), "fields": f}
        (WORK / "in" / p.name).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        n += 1
        chars += len(json.dumps(f, ensure_ascii=False))
    print(f"{n} 社 / {chars:,} 字 → {WORK / 'in'}")


if __name__ == "__main__":
    main()

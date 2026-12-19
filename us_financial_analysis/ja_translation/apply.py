"""検査を通った訳文を output/ja/{id}.json に反映する (英語版と同じ構造で、訳した項目だけ日本語)。

usage: apply.py [id ...]   (省略で作業場所の out/ 全部)
サイトの JSON はここでは触らない。反映後に StockFlow/scripts/generate_us_tw_companies.py を回す。
"""
import datetime
import json
import sys

from _paths import FIELDS, JA, SRC, WORK
from check import check


def main() -> None:
    ids = sys.argv[1:] or sorted(p.stem for p in (WORK / "out").glob("*.json"))
    bad = [i for i in ids if check(i)[0]]
    ok = [i for i in ids if i not in set(bad)]
    print(f"反映 {len(ok)} 件 / 検査で除外 {len(bad)} 件 {bad[:10]}")
    JA.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()
    for i in ok:
        ja_path = JA / f"{i}.json"
        # 前に訳した項目を残すため、日本語版があればそれを土台にする
        base = json.loads((ja_path if ja_path.exists() else SRC / f"{i}.json").read_text(encoding="utf-8"))
        tr = json.loads((WORK / "out" / f"{i}.json").read_text(encoding="utf-8"))["fields"]
        for k in FIELDS:
            if k in tr:
                base["report"][k] = tr[k]
        meta = base.setdefault("meta", {})
        done = set((meta.get("translation") or {}).get("fields", [])) | set(tr)
        meta["translation"] = {"lang": "ja", "from": "en", "at": today, "fields": [k for k in FIELDS if k in done]}
        ja_path.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

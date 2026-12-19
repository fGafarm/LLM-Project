#!/usr/bin/env python3
"""生タグ (raw_tags) から、B/S 内訳・CF 明細など追加項目を data に足す。

【役割】patch_comprehensive_tags.py の 134 項目を、抽出の中で毎回入れる (2026-12-19)。
  それまでは手動で一度流しただけで日次に入っておらず、2026年3月期の年次ほぼ全社・四半期のほぼ全期間で
  134 項目が空だった。空のところに公開側が前年の値を残し、CF の内訳が前年と同じ数字になっていた。
【呼び出し元】xbrl_batch_extractor._extract_with_lxml (抽出のたび) / このファイルを直接実行 (過去分の穴埋め)

patch_comprehensive_tags.py との違い:
  - 足すだけ。既にある値は書き換えない (抽出本体の値を優先)
  - 前期の文脈 (Prior...) のタグは使わない。旧スクリプトは区別せず、前期の数字が当期として入っていた
    → 過去分の穴埋めでは、前期のタグと同じ値が入っている項目を消す

使い方 (過去分):
  python raw_tag_fields.py            # 数えるだけ
  python raw_tag_fields.py --apply    # 書き込む (変更は logs に全件残す)
"""
import argparse, collections, csv, gzip, json, os, sys
from pathlib import Path

from patch_comprehensive_tags import COMPREHENSIVE_TAGS

STORE_DIR = Path(os.environ.get("XBRL_STORE") or (Path(__file__).resolve().parent / "xbrl_store"))

# 抽出本体の対応表に後から足され、古い抽出分に入っていない項目 (2026-12-19 の突き合わせで件数の多かったもの)。
# ordinary_income・operating_income は抽出側がわざと外す場合があるので、ここでは足さない
LATE_FALLBACK_FIELDS = ("interest_expenses", "interest_income_pl", "allowance_for_doubtful_current",
                        "accrued_income_receivable", "allowance_for_doubtful_total")


def _is_prior(td: dict) -> bool:
    return str(td.get("context") or "").startswith("Prior")


def _pick(tags: dict, candidates):
    """候補の先頭から、数値のタグを 1 つ返す (patch_comprehensive_tags と同じ優先順)。"""
    for name in candidates:
        td = tags.get(name)
        if isinstance(td, dict) and isinstance(td.get("value"), (int, float)):
            return td
    return None


def add_fields(data: dict, tags: dict, extra: dict | None = None, drop_prior: bool = False) -> list:
    """data に項目を足す。返り値は [(項目, 'add'|'drop', 値)]。"""
    changes = []
    table = dict(COMPREHENSIVE_TAGS)
    for k, v in (extra or {}).items():
        table.setdefault(k, v)
    for field, candidates in table.items():
        td = _pick(tags, candidates)
        if td is None:
            continue
        if _is_prior(td):
            if drop_prior and data.get(field) is not None and data.get(field) == td["value"]:
                changes.append((field, "drop", data.pop(field)))
            continue
        if data.get(field) is None:
            data[field] = td["value"]
            changes.append((field, "add", td["value"]))
    return changes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--log", default=str(Path(__file__).resolve().parent.parent / "logs" / "statement_links_20261219" / "raw_tag_fields.csv.gz"))
    args = ap.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from xbrl_batch_extractor import FALLBACK_TAGS
    extra = {f: [t.split(":")[-1] for t, _ in sorted(FALLBACK_TAGS[f], key=lambda x: x[1])] for f in LATE_FALLBACK_FIELDS}
    c = collections.Counter()
    log = args.log if args.apply else args.log.replace(".csv.gz", "_dryrun.csv.gz")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with gzip.open(log, "wt", newline="", encoding="utf-8") as lf:
        w = csv.writer(lf)
        w.writerow(["file", "field", "action", "value"])
        for raw_path in sorted(STORE_DIR.glob("*/20*_raw_tags.json")):
            main_path = raw_path.with_name(raw_path.name.replace("_raw_tags.json", ".json"))
            try:
                doc = json.loads(main_path.read_text(encoding="utf-8"))
                raw = json.loads(raw_path.read_text(encoding="utf-8"))
                tags = raw.get("tags") or {}
            except (OSError, json.JSONDecodeError):
                c["unreadable"] += 1
                continue
            # 生タグは R2 の snapshot に入らないので、CI が抽出し直した期は手元の生タグの方が古い書類のことがある
            if doc.get("source_file") != raw.get("source_file"):
                c["skip: 生タグが別の書類"] += 1
                continue
            data = doc.get("data")
            if not isinstance(data, dict):
                continue
            c["files"] += 1
            changes = add_fields(data, tags, extra, drop_prior=True)
            if not changes:
                continue
            c["files changed"] += 1
            rel = str(main_path.relative_to(STORE_DIR))
            for field, action, value in changes:
                c[action] += 1
                w.writerow([rel, field, action, value])
            if args.apply:
                tmp = main_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, main_path)
    for k, v in sorted(c.items()):
        print(f"{k}: {v}")
    print(("書き込み済み" if args.apply else "数えただけ (書き込みなし)"), "→", log)


if __name__ == "__main__":
    main()

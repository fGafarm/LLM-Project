#!/usr/bin/env python3
"""
【役割】事業の説明づくりが、会社ごとにどの段まで進んだかを数える (ファイルがあるかだけを見る。読むだけ)
        段: 束 → 書いた → 見直し → 直し → 2 回目の見直し → 通過 (final/ にあり、見直しより新しい)
【呼び出し元】手動
【状態】2026-12-24 新規

使い方:
  .venv/bin/python biz_explainer/status.py                 # 日経 225 (nikkei225.txt)
  .venv/bin/python biz_explainer/status.py 7203 6902 …     # 指定した会社
  .venv/bin/python biz_explainer/status.py --list 見直し    # その段で止まっている会社のコード
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack as P  # noqa: E402

W = P.WORK
STAGES = ["束なし", "束", "書いた", "見直し", "直し", "通過"]


def stage(code: str) -> str:
    f = lambda d, suf=".json": W / d / f"{code}{suf}"  # noqa: E731
    if not f("in").exists():
        return "束なし"
    if not f("out").exists():
        return "束"
    if not f("review").exists():
        return "書いた"
    try:
        rv = json.loads(f("review").read_text(encoding="utf-8"))
    except ValueError:
        return "書いた"
    has_findings = bool(rv.get("findings"))
    if has_findings and not f("review2", ".diff.json").exists():
        return "見直し"
    if has_findings and not f("review2").exists():
        # 直し役が 1 字も変えなかった時 (指摘をすべて反映しないと決めた時) は、直しの見直しが要らない (6479)
        try:
            d = json.loads(f("review2", ".diff.json").read_text(encoding="utf-8"))
            same = not d.get("changed") and not d.get("removed") and f("out_before_fix", ".out.json").read_bytes() == f("out").read_bytes()
        except (ValueError, OSError):
            same = False
        if not same:
            return "直し"
    fin = f("final")
    newest = max(p.stat().st_mtime for p in (f("out"), f("review")) if p.exists())
    return "通過" if fin.exists() and fin.stat().st_mtime >= newest - 1 and f("out").stat().st_mtime <= fin.stat().st_mtime + 1 else "直し"


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    want = None
    if "--list" in sys.argv:
        want = sys.argv[sys.argv.index("--list") + 1]
        args = [a for a in args if a != want]
    if args:
        codes = args
    else:
        txt = (Path(__file__).resolve().parent / "nikkei225.txt").read_text(encoding="utf-8")
        codes = re.findall(r"\b[0-9][0-9A-Z]{3}\b", "\n".join(ln for ln in txt.splitlines() if not ln.startswith("#")))
    by: dict[str, list[str]] = {s: [] for s in STAGES}
    for c in codes:
        by[stage(c)].append(c)
    if want:
        print(" ".join(by.get(want, [])))
        return 0
    print(f"全 {len(codes)} 社: " + "・".join(f"{s} {len(by[s])}" for s in STAGES if by[s]))
    for s in STAGES[:-1]:
        if by[s] and s != "束":
            print(f"  {s}: {' '.join(by[s])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

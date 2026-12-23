#!/usr/bin/env python3
"""
【役割】全社の束 (in/*.json) から、カタカナ語・アルファベット語が何社の有報に出てくるかを数える。
        多くの会社が使う語 = 一般の言葉 (サービス・システムなど)。少ない会社にしか出ない語 = 固有名詞の疑い。
        check.py が「書いた文に、その会社の有報に無い固有名詞が入っていないか」を見る時に使う
【呼び出し元】手動 (pack.py --all の後に 1 回)
【状態】2026-12-23 新規
"""
import collections
import json
import re
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pack import IN, WORK  # noqa: E402

KATA = re.compile(r"[ァ-ヶー]{3,}")
ALPHA = re.compile(r"[A-Za-z][A-Za-z0-9&\-]*[A-Za-z0-9]")


def words(path: str):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    t = unicodedata.normalize("NFKC", " ".join(x["text"] for x in d["texts"]))
    return set(KATA.findall(t)), {w.lower() for w in ALPHA.findall(t)}


if __name__ == "__main__":
    files = sorted(str(p) for p in IN.glob("*.json"))
    k, a = collections.Counter(), collections.Counter()
    with ProcessPoolExecutor(8) as ex:
        for ks, as_ in ex.map(words, files, chunksize=50):
            k.update(ks)
            a.update(as_)
    out = {"n": len(files), "kata": {w: n for w, n in k.items() if n >= 20}, "alpha": {w: n for w, n in a.items() if n >= 20}}
    (WORK / "vocab.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(len(files), "社", "カタカナ", len(out["kata"]), "アルファベット", len(out["alpha"]))
    for w in sys.argv[1:]:
        print(w, k.get(w), a.get(w.lower()))

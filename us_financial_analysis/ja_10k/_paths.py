"""10-K の本文から事業内容・リスクを日本語でまとめる道具が使う場所。作業用の in/ out/ は output/ の下 (git 管理外)。"""
from pathlib import Path

US_DIR = Path(__file__).resolve().parent.parent
OUT = US_DIR / "output" / "ja10k"          # 検査を通った日本語のまとめ ({ticker}_FY{year}.json)。サイトの生成が読む
WORK = US_DIR / "output" / "_ja10k_work"   # 作業場所 (in/ = 10-K の抜き出し、out/ = 書いたまとめ)
BUSINESS_CHARS = 7000                      # 「事業」の章の先頭から渡す文字数
RISK_CHARS = 6000                          # 「リスク要因」の章の先頭から渡す文字数

"""翻訳の道具が使う場所。作業用の in/ out/ は output/ の下 (git 管理外) に置く。"""
from pathlib import Path

US_DIR = Path(__file__).resolve().parent.parent
SRC = US_DIR / "output"            # us_analyzer.py が書いた英語の分析 ({ticker}_FY{year}.json)
JA = SRC / "ja"                    # 日本語版 (同じ構造。サイトの生成はこちらを優先して読む)
WORK = SRC / "_ja_work"            # 翻訳の作業場所 (in/ = 訳す前、out/ = 訳した後)
FIELDS = ["highlights", "businessOverview", "revenueAnalysis", "profitabilityAnalysis", "risks", "outlook", "fullReport"]

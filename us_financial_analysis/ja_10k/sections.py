"""
【役割】10-K のテキストから Item 1 (Business) と Item 1A (Risk Factors) の本文を切り出す
【呼び出し元】ja_10k/extract.py
【状態】2026-12-19 新規

section_splitter.py は目次の終わりを 1 か所に決めてから切るので、約 460 社で「事業」の章を取り逃がしていた
(目次の終わりの判定が本文の見出しを越える・"Items 1 and 2. Business and Properties" の形 など)。
ここは見出しの候補を全部拾い、「文中の引用 (see "Item 1A. Risk Factors")」と「目次の行」を外して本文の見出しを選ぶ。
"""
import re

_H1 = re.compile(r"items?\s*1\s*(?:(?:and|&)\s*2\s*)?[.:\-–—]*\s*(?:and\s*2[.:]?\s*)?business", re.I)
_H1A = re.compile(r"item\s*1\s*a\s*[.:\-–—]*\s*risk\s*factors", re.I)
_HNEXT = re.compile(r"item\s*(?:1\s*b|1\s*c|2|3)\s*[.:\-–—]*\s*(?:unresolved|cybersecurity|properties|legal|description\s+of\s+propert)", re.I)
_QUOTE_BEFORE = re.compile(r"(?:[“\"'‘(,]|\b(?:see|in|under|of|to|and|our|the|this|caption(?:ed)?|entitled|titled|heading|section)\s*[“\"'‘]?)\s*$", re.I)
_QUOTE_AFTER = re.compile(r"^\s*[.,]?\s*[”\"'’)]")


def _headers(text: str, pat: re.Pattern) -> list[tuple[int, int]]:
    """見出しらしい出現だけ (文中の引用を外す)。(開始位置, 終了位置) の一覧"""
    out = []
    for m in pat.finditer(text):
        before = text[max(0, m.start() - 40):m.start()].replace("\xa0", " ")
        after = text[m.end():m.end() + 6].replace("\xa0", " ")
        if _QUOTE_BEFORE.search(before) or _QUOTE_AFTER.search(after):
            continue
        out.append((m.start(), m.end()))
    return out


def split_business_risk(text: str) -> dict:
    """{"business": str|None, "risk": str|None}。見つからない章は None"""
    h1, h1a, hn = _headers(text, _H1), _headers(text, _H1A), _headers(text, _HNEXT)
    res = {"business": None, "risk": None}
    marks = sorted([(p, "1A") for p, _ in h1a] + [(p, "N") for p, _ in hn] + [(p, "1") for p, _ in h1])

    def body(start: int, end_pos: int, kinds: tuple[str, ...], min_len: int) -> str | None:
        """start の見出しの後ろ〜次の見出し。次の見出しが近すぎる (目次の行) なら None"""
        nxt = next((p for p, k in marks if p > end_pos and k in kinds), None)
        if nxt is None or nxt - end_pos < min_len:
            return None
        return text[end_pos:nxt].strip(" .:-–—\xa0\n\t")

    for s, e in h1:
        b = body(s, e, ("1A", "N"), 1500)
        if b:
            res["business"] = b
            break
    for s, e in h1a:
        b = body(s, e, ("N",), 300)
        if b:
            res["risk"] = b
            break
    return res


# 章の頭に置かれた「将来の見通しに関する注意書き」(Forward-Looking Statements)。長い会社は 7,000 字を超え、
# 抜き出しが注意書きだけになる (2026-12-19: 3,885 社のうち 96 社)。注意書きの締めの決まり文句の後ろから読む
_FLS_HEAD = re.compile(r"forward[-\s]looking|cautionary\s+(?:note|statement)|safe\s+harbor", re.I)
_FLS_END = re.compile(r"undertakes?\s+no\s+(?:obligation|duty)|(?:do(?:es)?\s+not|no)\s+(?:undertake|intend|assume|intention|plan)[^.]{0,120}?(?:obligation|update|revise)"
                      r"|disclaims?\s+any\s+(?:obligation|intent|duty)|undue\s+reliance|speaks?\s+only\s+as\s+of", re.I)


_SENT_END = re.compile(r"(?<![A-Z])\.[”\"’']?(?:\s|$)")
_FLS_WORD = re.compile(r"forward[-\s]looking", re.I)


def drop_forward_looking(business: str, head_chars: int = 600, max_gap: int = 12000, word_gap: int = 6000,
                         limit: int = 40000) -> str:
    """章の頭が将来見通しの注意書きなら、その終わりの文の後ろから返す。見つからない・短くなりすぎる時は元のまま。
    終わり = 締めの決まり文句 (前の目印から max_gap 字以内) か「forward-looking」の語 (同 word_gap 字以内) が続く最後の所"""
    if not _FLS_HEAD.search(business[:head_chars]):
        return business
    marks = sorted([(m.start(), m.end(), max_gap) for m in _FLS_END.finditer(business[:limit])]
                   + [(m.start(), m.end(), word_gap) for m in _FLS_WORD.finditer(business[:limit])])
    pos = 0
    for st, en, gap in marks:
        if st - pos > gap:
            continue   # 離れた語は本文の中の言及。締めの決まり文句はもっと先まで見る
        pos = max(pos, en)
    if not pos:
        return business
    m = _SENT_END.search(business, pos)   # 文の終わり (U.S. や頭文字の後ろの点は数えない)
    cut = m.end() if m else pos
    rest = business[cut:].lstrip(" .:-–—”\"\xa0\n\t")
    return rest if len(rest) >= 1500 else business

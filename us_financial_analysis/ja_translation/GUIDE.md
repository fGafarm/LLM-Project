# 米国企業の分析文を日本語にする — 翻訳ルール

金脈コード (日本語の企業分析サイト) の米国企業ページに出ている英語の文章を、日本の個人投資家向けの自然な日本語に訳す。

## 入出力

作業場所は `us_financial_analysis/output/_ja_work/` (git 管理外)。

- 入力: `in/{id}.json` = `{"id", "companyName", "fields": {...}}`
- 出力: `out/{id}.json` = **同じ形** `{"id", "companyName", "fields": {...}}`。`fields` のキー・リストの件数・順番は入力と完全に同じにし、文字列の中身だけを訳す。`id` と `companyName` は入力のまま。
- 有効な JSON (UTF-8) で書く。文字列中の改行は `\n`、ダブルクォートは `\"` にエスケープする。

## 数字 (最重要 — 機械で全件検査する)

- **原文の数字はすべて、原文と同じ表記で残す。** `$394.3B`・`$1,234.5M`・`7.8%`・`4.60x`・`-65 days`→`-65日`・`FY2024`→`2024年度` のように、数字の部分 (桁区切り・小数点を含む) を変えない。円換算・億ドルへの換算・四捨五入はしない。
- 原文に無い数字を足さない。計算もしない。
- 日付は日本式にしてよい (`December 28, 2024` → `2024年12月28日`)。

## 書き方

- 文体は「です・ます」ではなく、簡潔な説明文 (「〜した」「〜である」「〜となった」)。箇条書き・見出しは体言止めでよい。
- 文の終わりは必ず「。」にする (出典表記の後ろも `…である (10-K)。`)。サイト側が「。」で文を区切って処理する。
- `(10-K)`・`(XBRL)`・`($6.5B R&D expense, XBRL)` のような出典表記は、原文と同じ文に、同じつづり `(10-K)` `(XBRL)` `XBRL)` のまま残す。訳して消さない・別の文に移さない。
- Markdown の形 (見出し `#` の数と階層、箇条書き、太字、表の行と列) をそのまま保つ。見出しの文言は訳す。
- 会社名・ブランド名・製品名は原文の英語表記のまま (例: Apple Inc.、iPhone、AWS)。一般名詞は訳す。
- 原文が「10-K に記載が無い」等と書いている箇所は、その意味のまま訳す (推測で埋めない)。
- 英語の文を残さない。略語 (EPS、ROE、FCF、EBITDA、D/E、CCC、YoY→前年比) は日本の決算書でも使う形にする。

## 用語

revenue / net sales → 売上高 ・ operating income → 営業利益 ・ net income → 純利益 ・ gross profit → 売上総利益 ・ gross margin → 売上総利益率 ・ operating margin → 営業利益率 ・ operating cash flow → 営業キャッシュフロー ・ free cash flow → フリーキャッシュフロー ・ equity ratio → 自己資本比率 ・ total equity → 純資産 (自己資本) ・ debt-to-equity → D/Eレシオ ・ share repurchases / buybacks → 自社株買い ・ dividends → 配当 ・ guidance → 会社の見通し (ガイダンス) ・ segment → セグメント ・ backlog → 受注残 ・ net interest income → 純金利収入 ・ provision for credit losses → 貸倒引当金繰入 ・ FFO → FFO ・ same-store → 既存店 ・ headwinds / tailwinds → 逆風 / 追い風 ・ YoY → 前年比 ・ 10-K → 10-K (年次報告書。ただし出典表記の `(10-K)` はそのまま)

## 手順

1. 担当の id を1つずつ: `in/{id}.json` を読む → 訳す → `out/{id}.json` に書く。
2. 全部書いたら `python ja_translation/check.py {担当の id をスペース区切り}` を実行し、FAIL が出たらその id を直して再実行。FAIL が 0 になるまで。WARN (原文に無い数字) は、日付の変換などで正しいなら放置でよい。
3. 最後に、担当 id ごとの結果 (PASS/FAIL と直した内容) を短く報告する。

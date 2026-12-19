# サブエージェントへの指示 (バッチ 1 つ = 25 社)

仕事: 米国企業 25 社について、10-K の抜き出し (英語) を読み、日本語の「事業内容」と「リスク」のまとめを JSON で書く。
作業ディレクトリ: このファイルの1つ上のフォルダ (リポジトリの `us_financial_analysis/`)。以下の `{B}` は、頼まれたバッチ名 (例 b011) に読み替える。

1. まず `ja_10k/GUIDE.md` を読む。規則はすべてそこにある。厳密に従うこと。
2. 担当の id は `output/_ja10k_work/batches/{B}.txt` に空白区切りで書いてある。
3. 各 id について `output/_ja10k_work/in/{id}.txt` を Read で読み、`output/_ja10k_work/out/{id}.json` を Write で書く。1社ずつ仕上げる。
4. 全部書いたら検査を実行する:
   `cd us_financial_analysis && ../.venv/bin/python ja_10k/check.py --quiet $(cat output/_ja10k_work/batches/{B}.txt)`
   FAIL が出た id は理由を読んで out/{id}.json を直し、FAIL が 0 になるまで検査を繰り返す。

守ること:
- 材料は in/{id}.txt だけ。自分の知識で補わない。ウェブ検索もしない。
- 触ってよいのは `output/_ja10k_work/out/` の担当 id のファイルだけ。他のファイルを変更・削除しない。git の操作はしない。check.py・GUIDE.md・この指示は書き換えない。
- 抜き出しの中身が事業の説明になっていない会社 (目次や注意書きだけ等) は、無理に書かず out を作らないで、報告に id を書く。

最後の報告は 1〜2 行だけ: `{B}: PASS n/25`。直せずに残った id・書かなかった id があれば、その id と理由を短く添える。

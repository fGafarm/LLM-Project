#!/usr/bin/env python3
"""
【役割】検査を通った説明 (final/*.json) を、人が読んで確かめるための 1 枚のページにする (試作の確認用。本番のページではない)。
        output/biz_explainer/preview/ に index.html と data.json を書く
【呼び出し元】手動 (check.py --all --apply の後)
【状態】2026-12-23 新規。本番の表示は StockFlow 側 (UI のセッション) が作る。これは中身を見るためだけのもの
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack as P  # noqa: E402

FINAL = P.WORK / "final"
DEST = P.WORK / "preview"

HTML = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>事業の説明 試作</title>
<meta name="claude:search" content="日本の上場会社が何で稼いでいるかを、有価証券報告書から 1 社ずつ書いた説明の試作。会社を選ぶと、稼ぎ方の一言、事業ごとの事業内容・業界の位置・強み・数字、売上の内訳、取引のつながりが読める。企業分析ページの中身の確認用。">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+JP:wght@400;500;700&family=Shippori+Mincho:wght@600;700&display=swap" rel="stylesheet">
<style>
:root {
  /* 金脈コードの配色 (紺 × 金)。1 列の読み物 + 事業ごとのカード。明るい面だけ */
  --navy: #16213B; --gold: #C9A227; --gold-d: #8A6D10; --gold-bg: #F6EFD8;
  --ink: #1F2430; --sub: #5A6474; --line: #E2E6EC; --bg: #F2F4F7; --card: #FFFFFF;
  --up: #1E7A4E; --down: #B23A2E;
  --font-display: "Shippori Mincho", "Hiragino Mincho ProN", serif;
  --font-body: "Noto Sans JP", "Hiragino Sans", system-ui, sans-serif;
  color-scheme: light;
}
* { box-sizing: border-box; }
html, body { margin: 0; }
body { background: var(--bg); color: var(--ink); font-family: var(--font-body); font-size: 15px; line-height: 1.8; }
.wrap { max-width: 980px; margin: 0 auto; padding: 20px 16px 64px; }
.top { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px 16px; margin-bottom: 12px; }
.top h1 { font-family: var(--font-display); font-size: 20px; margin: 0; color: var(--navy); }
.top p { margin: 0; color: var(--sub); font-size: 13px; }
.picker { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 20px; }
.picker a { text-decoration: none; color: var(--navy); background: var(--card); border: 1px solid var(--line); border-radius: 999px; padding: 3px 12px; font-size: 13px; }
.picker a:hover { border-color: var(--gold); }
.picker a:focus-visible, summary:focus-visible { outline: 2px solid var(--gold); outline-offset: 2px; }
.picker a[aria-current="true"] { background: var(--navy); color: #fff; border-color: var(--navy); }
.head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px 24px; align-items: flex-end; margin-bottom: 12px; }
.head h2 { margin: 0; font-size: 24px; font-family: var(--font-display); color: var(--navy); text-wrap: balance; }
.head .meta { color: var(--sub); font-size: 13px; }
.kpis { display: flex; flex-wrap: wrap; gap: 4px 24px; font-variant-numeric: tabular-nums; }
.kpis div { font-size: 13px; color: var(--sub); }
.kpis b { font-size: 17px; color: var(--ink); margin: 0 4px; }
.up { color: var(--up); } .down { color: var(--down); }
.hero { background: var(--navy); color: #fff; border-radius: 10px; padding: 24px 24px 20px; margin-bottom: 16px; }
.hero .eyebrow { color: var(--gold); font-size: 12px; letter-spacing: .12em; margin: 0 0 6px; }
.hero h3 { font-family: var(--font-display); font-size: 26px; line-height: 1.5; margin: 0 0 12px; text-wrap: balance; word-break: auto-phrase; }
.hero p { margin: 0; color: #E4E8F0; max-width: 46em; }
.hero .pts { margin: 0; padding: 0 0 0 1.15em; color: #E4E8F0; max-width: 46em; }
.hero .pts li { margin: 5px 0; }
.hero .pts li::marker { color: var(--gold); }
.bars { margin-top: 18px; display: grid; gap: 10px; }
.bar-row { display: grid; grid-template-columns: 5.5em 1fr; gap: 10px; align-items: center; font-size: 12px; color: #C9D1E0; }
.bar { display: flex; gap: 2px; height: 26px; }
.bar span { display: flex; align-items: center; justify-content: center; min-width: 2px; overflow: hidden; white-space: nowrap; font-size: 11px; color: #fff; border-radius: 3px; font-variant-numeric: tabular-nums; }
.legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: #C9D1E0; margin-top: 2px; }
.legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; }
section.card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 18px 20px; margin-bottom: 16px; }
section.card > h3 { margin: 0 0 12px; font-size: 16px; color: var(--navy); border-left: 4px solid var(--gold); padding-left: 10px; line-height: 1.4; }
.seg { border-top: 1px solid var(--line); padding: 16px 0 6px; }
.seg:first-of-type { border-top: 0; padding-top: 2px; }
.seg h4 { margin: 0 0 4px; font-size: 18px; font-family: var(--font-display); color: var(--navy); }
.segnums { display: flex; flex-wrap: wrap; gap: 2px 20px; font-size: 13px; color: var(--sub); margin-bottom: 8px; font-variant-numeric: tabular-nums; }
.segnums b { color: var(--ink); font-size: 15px; margin-left: 4px; }
dl.rows { display: grid; grid-template-columns: 7.5em 1fr; gap: 8px 14px; margin: 0; }
dl.rows dt { color: var(--gold-d); font-weight: 700; font-size: 13px; padding-top: 2px; }
dl.rows dd { margin: 0; max-width: 44em; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chips span { background: var(--gold-bg); color: #5C4A0C; border-radius: 4px; padding: 0 8px; font-size: 13px; }
ul.plain { margin: 0; padding-left: 1.2em; }
details.q { margin-top: 2px; font-size: 12px; color: var(--sub); }
details.q summary { cursor: pointer; display: inline-block; color: var(--sub); }
details.q blockquote { margin: 4px 0 6px; padding: 6px 10px; border-left: 3px solid var(--line); background: #FAFBFC; line-height: 1.6; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; }
.tile { border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; }
.tile .l { font-size: 12px; color: var(--sub); } .tile .v { font-size: 20px; font-weight: 700; color: var(--navy); font-variant-numeric: tabular-nums; line-height: 1.4; }
.tile .n { font-size: 12px; color: var(--sub); line-height: 1.6; }
.tablewrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 13px; font-variant-numeric: tabular-nums; }
th, td { padding: 6px 8px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
th:first-child, td:first-child { text-align: left; white-space: normal; }
th { color: var(--sub); font-weight: 500; font-size: 12px; }
tr.me td { background: var(--gold-bg); font-weight: 700; }
.hbar { display: grid; grid-template-columns: minmax(8em, 14em) 1fr 12em; gap: 10px; align-items: center; font-size: 13px; margin: 5px 0; }
.hbar .track { background: #EEF1F5; height: 14px; border-radius: 3px; }
.hbar .fill { background: var(--navy); height: 14px; border-radius: 3px; min-width: 2px; }
.hbar .val { text-align: right; font-variant-numeric: tabular-nums; color: var(--sub); white-space: nowrap; }
.note { color: var(--sub); font-size: 12px; margin: 10px 0 0; }
.calcs { font-size: 12px; color: var(--sub); }
.calcs code { font-family: ui-monospace, Menlo, monospace; font-size: 12px; }
@media (max-width: 560px) { dl.rows { grid-template-columns: 1fr; gap: 2px 0; } dl.rows dd { margin-bottom: 8px; } .hbar { grid-template-columns: 1fr auto; } .hbar .track { grid-column: 1 / -1; order: 3; } .hero h3 { font-size: 21px; } }
</style>
</head>
<body>
<div class="wrap">
  <div class="top"><h1>事業の説明 試作</h1><p>有価証券報告書を読んで 1 社ずつ書き、数字・引用・固有名詞を機械で照合して通ったもの。見た目は仮で、中身の確認用。</p></div>
  <nav class="picker" id="picker" aria-label="会社を選ぶ"></nav>
  <main id="view"><p class="note">読み込み中…</p></main>
</div>
<script>
const COLORS = ["#C9A227", "#5B8DB8", "#4FA39B", "#C97B5A", "#9A86C4", "#8FA65A", "#B8869B", "#7F8FA6"];
const OTHER = "#69738A";
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
function yen(v) {
  if (v == null) return "—";
  const neg = v < 0; let a = Math.abs(Math.round(v)); let s;
  const rnd = (x, u) => Math.floor((x + u / 2) / u) * u;
  if (a >= 1e10) a = rnd(a, 1e8); else if (a >= 1e8) a = rnd(a, 1e6); else if (a >= 1e4) a = rnd(a, 1e4);
  if (a >= 1e12) { const c = Math.floor(a / 1e12), o = Math.floor((a % 1e12) / 1e8); s = o ? `${c.toLocaleString()}兆${o.toLocaleString()}億円` : `${c.toLocaleString()}兆円`; }
  else if (a >= 1e10) s = `${Math.floor(a / 1e8).toLocaleString()}億円`;
  else if (a >= 1e8) { const o = Math.floor(a / 1e8), m = Math.floor((a % 1e8) / 1e4); s = m ? `${o}億${m.toLocaleString()}万円` : `${o}億円`; }
  else if (a >= 1e4) s = `${Math.floor(a / 1e4).toLocaleString()}万円`;
  else s = `${a.toLocaleString()}円`;
  return (neg ? "△" : "") + s;
}
function change(cur, pri) {
  if (cur == null || pri == null || pri === 0) return "";
  if (pri < 0 && cur >= 0) return `<span class="up">黒字転換</span>`;
  if (pri > 0 && cur < 0) return `<span class="down">赤字転落</span>`;
  if (pri < 0) return `<span class="${cur > pri ? "up" : "down"}">${cur > pri ? "赤字縮小" : "赤字拡大"}</span>`;
  const r = (cur - pri) / pri * 100;
  if (r >= 100) return `<span class="up">${(cur / pri).toFixed(1)}倍</span>`;
  return `<span class="${r >= 0 ? "up" : "down"}">${r >= 0 ? "+" : "−"}${Math.abs(r).toFixed(1)}%</span>`;
}
const quote = q => q ? `<details class="q"><summary>根拠にした有報の一節</summary>${[].concat(q).map(x => `<blockquote>${esc(x)}</blockquote>`).join("")}</details>` : "";
function block(o) {
  let h = "";
  if (o.business) h += `<dt>事業内容</dt><dd>${esc(o.business)}</dd>`;
  if (o.products && o.products.length) h += `<dt>主な商品</dt><dd><div class="chips">${o.products.map(p => `<span>${esc(p)}</span>`).join("")}</div></dd>`;
  if (o.customers) h += `<dt>主な顧客</dt><dd>${esc(o.customers.text)}${quote(o.customers.quote)}</dd>`;
  if (o.position) h += `<dt>業界の位置</dt><dd>${esc(o.position.text)}${o.position.quote ? quote(o.position.quote) : `<div class="note" style="margin:2px 0 0">業種の中の売上の順位から</div>`}</dd>`;
  if (o.strengths && o.strengths.length) h += `<dt>強み</dt><dd><ul class="plain">${o.strengths.map(s => `<li>${esc(s.text)}${quote(s.quote)}</li>`).join("")}</ul></dd>`;
  if (o.numbers) h += `<dt>数字へ</dt><dd>${esc(o.numbers)}${quote(o.numbersQuotes)}</dd>`;
  return h ? `<dl class="rows">${h}</dl>` : "";
}
function shareBar(segs, key, label) {
  const rows = segs.filter(s => s[key] != null && s[key] > 0);
  if (rows.length < 2) return "";
  return `<div class="bar-row"><div>${label}</div><div class="bar">${rows.map(s => `<span style="flex:${s[key]} 0 0;background:${s._c}" title="${esc(s.name)} ${s[key]}%">${s[key] >= 12 ? s[key] + "%" : ""}</span>`).join("")}</div></div>`;
}
function render(c) {
  const t = c.total || {}, rev = t.revenue || {}, op = t.operatingIncome || t.ordinaryIncome || {};
  const opName = t.operatingIncome ? "営業利益" : "経常利益";
  let ci = 0;
  c.segments.forEach(s => { s._c = s.name.startsWith("その他") ? OTHER : COLORS[ci++ % COLORS.length]; });
  const hasNums = c.segments.some(s => s.revenue != null);
  const sizeName = c.segmentRevenueName === "売上総利益" ? "売上総利益" : (c.segmentRevenueName && !/外部顧客/.test(c.segmentRevenueName) ? c.segmentRevenueName : "売上");
  let h = `<div class="head"><div><h2>${esc(c.name.normalize("NFKC").replace(/株式会社/g, "").trim())}</h2><div class="meta">${esc(c.code)}・${esc(c.periodEnd)} 期の有価証券報告書 (${esc(c.docId)})</div></div>
    <div class="kpis"><div>${esc(c.revenueName)}<b>${yen(rev.cur)}</b>${change(rev.cur, rev.pri)}</div><div>${opName}<b>${yen(op.cur)}</b>${change(op.cur, op.pri)}</div></div></div>`;
  h += `<div class="hero"><p class="eyebrow">何で稼いでいるか</p><h3>${esc(c.headline)}</h3>${c.points && c.points.length ? `<ul class="pts">${c.points.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p>${esc(c.summary)}</p>`}`;
  if (hasNums) {
    const bars = shareBar(c.segments, "revenueShare", sizeName) + shareBar(c.segments, "profitShare", "利益");
    if (bars) h += `<div class="bars">${bars}<div class="legend">${c.segments.filter(s => s.revenueShare != null).map(s => `<span><i style="background:${s._c}"></i>${esc(s.name)}</span>`).join("")}</div></div>`;
  }
  h += `</div>`;
  if (c.points && c.points.length) h += `<section class="card"><h3>まとめ</h3><p style="margin:0;max-width:46em">${esc(c.summary)}</p></section>`;
  if (c.company) h += `<section class="card"><h3>会社全体</h3>${block(c.company)}</section>`;
  h += `<section class="card"><h3>事業ごと</h3>`;
  for (const s of c.segments) {
    let n = "";
    if (s.revenue != null) {
      n += `<span>${esc(sizeName)}<b>${yen(s.revenue)}</b> ${change(s.revenue, s.revenuePrior)}</span>`;
      if (s.revenueShare != null) n += `<span>全体の<b>${s.revenueShare}%</b></span>`;
      if (s.profit != null) n += `<span>${esc(c.segmentProfitName || "利益")}<b>${yen(s.profit)}</b> ${change(s.profit, s.profitPrior)}</span>`;
      if (s.margin != null) n += `<span>利益率<b>${s.margin}%</b></span>`;
      if (s.employees != null) n += `<span>従業員<b>${s.employees.toLocaleString()}人</b></span>`;
    }
    h += `<div class="seg"><h4><i style="display:inline-block;width:10px;height:10px;border-radius:2px;background:${s._c};margin-right:8px"></i>${esc(s.name)}</h4>${n ? `<div class="segnums">${n}</div>` : ""}${block(s)}</div>`;
  }
  if (c.segmentsNote) h += `<p class="note">${esc(c.segmentsNote)}</p>`;
  h += `</section>`;
  if (c.drivers && c.drivers.length) h += `<section class="card"><h3>数字を動かすもの</h3><div class="tiles">${c.drivers.map(d => `<div class="tile"><div class="l">${esc(d.label)}</div><div class="v">${esc(d.value)}</div><div class="n">${esc(d.note || "")}</div></div>`).join("")}</div></section>`;
  for (const b of c.breakdowns || []) {
    const u = {"百万円": 1e6, "千円": 1e3, "円": 1, "億円": 1e8}[b.unit], tot = b.items.reduce((a, x) => a + x.amount, 0), mx = Math.max(...b.items.map(x => x.amount));
    h += `<section class="card"><h3>売上の内訳 (${esc(b.basis)})</h3>${b.items.map(x => `<div class="hbar"><div>${esc(x.label)}</div><div class="track"><div class="fill" style="width:${(x.amount / mx * 100).toFixed(1)}%"></div></div><div class="val">${yen(x.amount * u)}・${(x.amount / tot * 100).toFixed(1)}%</div></div>`).join("")}<p class="note">金額は有報の表のまま。合計が連結の売上と合うことを確かめてある。</p></section>`;
  }
  if (c.structure || (c.links && (c.links.sellers || c.links.customers))) {
    h += `<section class="card"><h3>業界の構造・事業のしくみ</h3>`;
    if (c.structure) h += `<p style="margin:0;max-width:44em">${esc(c.structure.text)}</p>${quote(c.structure.quotes)}`;
    const lk = c.links || {};
    if (lk.customers && lk.customers.length) h += `<h4 style="margin:16px 0 4px;font-size:14px">この会社が「主な顧客」に挙げている相手</h4><div class="tablewrap"><table><thead><tr><th scope="col">相手</th><th scope="col">売上</th><th scope="col">売上に占める割合</th></tr></thead><tbody>${lk.customers.map(x => `<tr><td>${esc(x.name)}${x.ticker ? ` (${x.ticker})` : ""}</td><td>${yen(x.amount)}</td><td>${x.share}%</td></tr>`).join("")}</tbody></table></div>`;
    if (lk.sellers && lk.sellers.length) h += `<h4 style="margin:16px 0 4px;font-size:14px">この会社を「主な顧客」に挙げている上場会社 ${lk.sellers.length}社</h4><div class="tablewrap"><table><thead><tr><th scope="col">会社</th><th scope="col">この会社への売上</th><th scope="col">その会社の売上に占める割合</th></tr></thead><tbody>${lk.sellers.slice(0, 12).map(x => `<tr><td>${esc(x.sellerName)} (${x.seller})</td><td>${yen(x.amount)}</td><td>${x.share}%</td></tr>`).join("")}</tbody></table></div><p class="note">各社の有報の「主要な顧客」の表から機械で集めた。文章で書いている会社 (IFRS の会社に多い) は入っていない。</p>`;
    h += `</section>`;
  }
  if (c.segmentHistory && c.segmentHistory.length >= 2) {
    const hs = c.segmentHistory.slice(-8), names = [];
    for (const y of hs.slice().reverse()) for (const it of y.items) if (!names.includes(it.name)) names.push(it.name);
    const oku = v => v == null ? "—" : (v < 0 ? "△" : "") + Math.round(Math.abs(v) / 1e8).toLocaleString();
    const tbl = key => `<div class="tablewrap"><table><thead><tr><th scope="col">${key === "revenue" ? "大きさ" : "利益"} (億円)</th>${hs.map(y => `<th scope="col">${y.fy}</th>`).join("")}</tr></thead><tbody>${names.map(n => `<tr><td>${esc(n)}</td>${hs.map(y => { const it = y.items.find(i => i.name === n); return `<td>${oku(it ? it[key] : null)}</td>`; }).join("")}</tr>`).join("")}</tbody></table></div>`;
    h += `<section class="card"><h3>事業ごとの推移 (過去の有価証券報告書から)</h3>${tbl("revenue")}<div style="height:10px"></div>${hs.some(y => y.items.some(i => i.profit != null)) ? tbl("profit") : ""}<p class="note">${esc(c.segmentHistoryNote || "")} 年は決算期の終わる年。</p></section>`;
  }
  if (c.peers) h += `<section class="card"><h3>同じ業種の中で (${esc(c.peers.sector)}・売上で ${c.peers.count}社中 ${c.peers.rank}位)</h3><div class="tablewrap"><table><thead><tr><th scope="col">会社</th><th scope="col">順位</th><th scope="col">売上</th><th scope="col">営業利益率</th></tr></thead><tbody>${c.peers.rows.map(r => `<tr class="${r.ticker === c.code ? "me" : ""}"><td>${esc(r.name)} (${r.ticker})</td><td>${r.rank}</td><td>${yen(r.revenue)}</td><td>${r.operatingIncome != null && r.revenue ? (r.operatingIncome / r.revenue * 100).toFixed(1) + "%" : "—"}</td></tr>`).join("")}</tbody></table></div></section>`;
  if (c.calcs && c.calcs.length) h += `<section class="card"><h3>文中で計算した数字 (機械で計算し直して確認済み)</h3><div class="calcs">${c.calcs.map(x => `<div>${esc(x.text)} = <code>${esc(x.formula)}</code></div>`).join("")}</div></section>`;
  const rv = c.review;
  h += `<section class="card"><h3>この説明の確かめ方</h3><ul class="plain" style="font-size:13px;color:var(--sub)">
    <li>文中の数字は全部、有報の数字と機械で照合 (自分で計算した数字は式を計算し直す)。根拠の一節は有報の本文に一字一句あることを確認。有報に無い社名・商品名は落とす。</li>
    ${rv ? `<li>書いた人とは別の読み手 (AI) が、有報と 1 文ずつ照合: ${rv.checked ?? "?"} 文を確認、事実の間違い ${rv.facts} 件・言い回しや抜けの指摘 ${rv.findings - rv.facts} 件${rv.findings ? (rv.applied ? " → 直して再検査済み" : " → まだ直していない") : ""}。${rv.second ? `直した文は、さらに別の読み手がもう一度照合: 事実の間違い ${rv.second.facts} 件・軽い指摘 ${rv.second.findings - rv.second.facts} 件${rv.second.findings ? (rv.second.applied ? " (反映済み)" : " (未反映)") : ""}。` : ""}</li>` : `<li>別の読み手による見直しは、まだ。</li>`}
    ${rv && rv.points ? `<li>上の枠の要点 ${rv.points.checked ?? "?"} 本は後から足したので、別の読み手がまとめと有報に照らして確認: 指摘 ${rv.points.findings} 件${rv.points.findings ? (rv.points.applied ? " → 直して再検査済み" : " → まだ直していない") : ""}。</li>` : ""}
    <li>事業ごとの金額は XBRL から機械で取り、合計が連結の数字と合うことを確認。文章は AI が書いている。</li></ul></section>`;
  document.getElementById("view").innerHTML = h;
}
let DATA = [];
function show() {
  const code = (location.hash || "").replace("#c-", "");
  const c = DATA.find(x => x.code === code) || DATA[0];
  if (!c) return;
  document.querySelectorAll("#picker a").forEach(a => a.setAttribute("aria-current", a.dataset.code === c.code ? "true" : "false"));
  render(c);
}
fetch("data.json").then(r => r.json()).then(d => {
  DATA = d;
  document.getElementById("picker").innerHTML = d.map(c => `<a href="#c-${c.code}" data-code="${c.code}">${esc(c.name.normalize("NFKC").replace(/株式会社/g, "").trim())}</a>`).join("");
  show();
}).catch(() => { document.getElementById("view").innerHTML = '<p class="note">データを読み込めなかった。</p>'; });
addEventListener("hashchange", show);
</script>
</body>
</html>
"""


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    recs = []
    for f in sorted(FINAL.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        pk = json.loads((P.IN / f"{d['code']}.json").read_text(encoding="utf-8"))
        if pk.get("links"):
            d["links"] = pk["links"]
        sp = P.WORK / "site" / f"{d['code']}.json"      # export.py の出力 (セグメントの推移はここから)
        if sp.exists():
            site = json.loads(sp.read_text(encoding="utf-8"))
            for k in ("segmentHistory", "segmentHistoryNote", "segmentsNote"):
                if site.get(k):
                    d[k] = site[k]
        rp = P.WORK / "review" / f"{d['code']}.json"    # 見直し (REVIEW.md) の結果
        if rp.exists():
            rv = json.loads(rp.read_text(encoding="utf-8"))
            fact = sum(1 for x in rv.get("findings", []) if x.get("kind") in ("数字の取り違え", "理由", "外の知識", "計算"))
            d["review"] = {"checked": rv.get("checked"), "findings": len(rv.get("findings", [])), "facts": fact,
                           "applied": f.stat().st_mtime > rp.stat().st_mtime}
            r2 = P.WORK / "review2" / f"{d['code']}.json"   # 直した文だけの 2 回目の見直し
            if r2.exists():
                rv2 = json.loads(r2.read_text(encoding="utf-8"))
                d["review"]["second"] = {"findings": len(rv2.get("findings", [])),
                                         "facts": sum(1 for x in rv2.get("findings", []) if x.get("kind") in ("数字の取り違え", "理由", "外の知識", "計算")),
                                         "applied": f.stat().st_mtime > r2.stat().st_mtime}
        rpp = P.WORK / "review_points" / f"{d['code']}.json"   # 要点 (points) だけの見直し
        if rpp.exists() and d.get("points"):
            rv3 = json.loads(rpp.read_text(encoding="utf-8"))
            d.setdefault("review", {})["points"] = {"checked": rv3.get("checked"), "findings": len(rv3.get("findings", [])),
                                                    "verdict": rv3.get("verdict"), "applied": f.stat().st_mtime > rpp.stat().st_mtime}
        recs.append(d)
    order = sys.argv[1:]
    if order:
        recs.sort(key=lambda d: order.index(d["code"]) if d["code"] in order else 999)
    (DEST / "data.json").write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n]\n", encoding="utf-8")
    (DEST / "index.html").write_text(HTML, encoding="utf-8")
    print(f"{len(recs)} 社 → {DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

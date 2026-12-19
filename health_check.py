"""
【役割】パイプライン全体の健康診断 (朝の1コマンド)
【呼び出し元】手動 / ops/weekly_audit.sh / ops/ops_auto_diag.sh
【状態】稼働 (Mac + GitHub Actions 運用版。2026-12-05 改訂)。一覧: README.md / 全体図: ARCHITECTURE.md

Health Check — kinmyakucode パイプライン全体の健全性を1コマンドで診断する。

POSTMORTEM_2026-07-05 §4 P0-2 (日次ヘルスレポート) の実装。
「エラーなく終わった」ではなく「動くべきものが動き、出るべきものが出たか」を確認する。

毎日の自動更新は GitHub Actions が正 (PC 不要)。そのため標準の検査は
「クラウドで動いたか・本番サイトにデータが出たか」を見る。手元の Mac でパイプラインを
動かしたとき (長期停止からの回収など) だけ、--local で手元の store・ログも見る。
(旧版は手元のログ・ファイル時刻で判定していたため、Actions 運用では誤った CRIT が出ていた)

標準のチェック項目:
  1. ACTIONS  : daily-update.yml が有効か / 直近 run の成否と失敗ステップ / cron が止まっていないか / Secrets 7種
  2. SITE     : kinmyakucode (origin/main) の public/data を最後に更新した commit = 本番データの鮮度
  3. GIT      : 両リポの未コミット・未push・origin 先行
  4. SCHEDULE : この Mac の launchd に登録した定期ジョブ (com.kinmyaku.*)。情報表示
  5. HYGIENE  : 秘密情報 (backend/.env・backend/keys・credentials.json・.wrangler) が git 管理外か
--local で追加:
  6. MOUNT    : 手元の pdf_xbrl・正史 xbrl_store
  7. LOGS     : 手元の daily_update ログ
  8. DATA     : 手元の xbrl_store・public/data の更新時刻
  9. AUDITS   : 手元で実行した yuho_audit の前回結果

使い方:
  python health_check.py            # 標準 (git fetch + GitHub 参照) 約10秒
  python health_check.py --fast     # ネットワークなし (git fetch・GitHub 参照を省略)
  python health_check.py --local    # + 手元のデータ・ログ (Mac で daily_update を回したとき)
  python health_check.py --audit    # + yuho_audit / tanshin_audit を手元の store に対して実走 (--local を含む)
  python health_check.py --gates    # + 品質ゲート3種 (+ out/ があれば audit_meta)
  python health_check.py --full     # 全部
  python health_check.py --json     # 機械可読 JSON

終了コード: 0=全OK / 1=WARNあり / 2=CRITあり
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(os.environ.get("PROJECT_ROOT") or Path(__file__).resolve().parent)
PDF_ROOT = Path(os.environ.get("PDF_ROOT") or (PROJECT_ROOT / "pdf_xbrl"))
XBRL_STORE = Path(os.environ.get("XBRL_STORE") or (PROJECT_ROOT / "financial_analysis_system" / "xbrl_store"))
STOCKFLOW_ROOT = Path(os.environ.get("STOCKFLOW_ROOT") or (PROJECT_ROOT / "StockFlow"))
FRONTEND_DATA = STOCKFLOW_ROOT / "frontend" / "public" / "data"
LOG_DIR = PROJECT_ROOT / "logs"
PYTHON = os.environ.get("PYTHON_EXE") or sys.executable

WORKFLOW = "daily-update.yml"
# 本番サイト (/data の中身を origin/main と比べる)
SITE_URL = (os.environ.get("SITE_URL") or "https://kinmyakucode.com").rstrip("/")
# daily-update.yml の Secrets (DAILY_UPDATE_CLOUD_SETUP.md 手順3)。名前だけを見る (値は gh でも読めない)
REQUIRED_SECRETS = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET",
                    "KINMYAKU_PUSH_TOKEN", "EDINET_API_KEY", "FUDOUSAN_API_KEY")
# cron は毎日 21:00 UTC (06:00 JST)。GitHub 側の遅延 (数時間あり得る) を見込んで 30 時間
CRON_GRACE_H = 30
# 失敗ステップ名 (前方一致) → よくある原因
STEP_HINTS = (
    ("Checkout kinmyakucode", "KINMYAKU_PUSH_TOKEN が未登録か期限切れ (2026-07 の連続失敗と同じ)"),
    ("Download data from R2", "R2 の Secrets 未登録か、初回 snapshot-upload 未実施 (DAILY_UPDATE_CLOUD_SETUP.md 手順4)"),
    ("Run daily_update", "パイプライン本体のエラー。run ログの [ERROR] 行を確認"),
    ("Validate frontend data quality", "品質ゲート落ち (このときサイトには push されていない)"),
    ("Upload", "REFUSED ならファイル数が前回比99%未満 = 巻き戻りの疑い (DAILY_UPDATE_CLOUD_SETUP.md)"),
    ("Commit and push frontend", "kinmyakucode への push 失敗 (トークン権限・競合)"),
    ("Yuho ingestion audit", "有報・半期の取込漏れ。run ログの named 一覧 → OPS.md §5"),
)

OK, WARN, CRIT = "OK", "WARN", "CRIT"
_SEV = {OK: 0, WARN: 1, CRIT: 2}


class Report:
    def __init__(self) -> None:
        self.sections: list[dict] = []

    def add(self, section: str, status: str, message: str) -> None:
        self.sections.append({"section": section, "status": status, "message": message})

    @property
    def worst(self) -> int:
        return max((_SEV[s["status"]] for s in self.sections), default=0)


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 60) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True,
                           text=True, timeout=timeout, encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return -1, "(timeout)"
    except FileNotFoundError:
        return -2, "(command not found)"


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def hours_since(d: datetime) -> float:
    return (datetime.now(timezone.utc) - d).total_seconds() / 3600


def repo_slug() -> str:
    """LLM-Project の owner/name (GH_REPO > git remote > 既定)。"""
    if os.environ.get("GH_REPO"):
        return os.environ["GH_REPO"]
    rc, url = run(["git", "-C", str(PROJECT_ROOT), "remote", "get-url", "origin"])
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?\s*$", url.strip()) if rc == 0 else None
    return m.group(1) if m else "fGafarm/LLM-Project"


# ===========================================================================
# 1. ACTIONS (毎日の自動更新の本体)
# ===========================================================================
def check_actions(rep: Report, offline: bool) -> None:
    if offline:
        rep.add("ACTIONS", OK, "(--fast のため GitHub を参照せず省略)")
        return
    gh = shutil.which("gh")
    if not gh:
        rep.add("ACTIONS", CRIT, "gh CLI が無いので、毎日の自動更新 (GitHub Actions) の成否を確認できない → `brew install gh` のあと `gh auth login`")
        return
    repo = repo_slug()

    # (a) ワークフローが有効か。public リポは60日間動きが無いと GitHub が schedule を自動で止める
    rc, out = run([gh, "api", f"repos/{repo}/actions/workflows/{WORKFLOW}", "--jq", ".state"], timeout=30)
    if rc != 0:
        rep.add("ACTIONS", WARN, f"gh api が失敗 (認証切れ? `gh auth status`): {out.strip()[:120]}")
        return
    state = out.strip()
    if state != "active":
        rep.add("ACTIONS", CRIT, f"{WORKFLOW} が無効 (state={state})。disabled_inactivity は60日間リポに動きが無かったため → `gh workflow enable {WORKFLOW} -R {repo}`")

    # (b) 直近の run
    rc, out = run([gh, "run", "list", "-R", repo, "--workflow", WORKFLOW, "--limit", "5",
                   "--json", "conclusion,status,createdAt,event,databaseId"], timeout=45)
    try:
        runs = json.loads(out) if rc == 0 else None
    except json.JSONDecodeError:
        runs = None
    if runs is None:
        rep.add("ACTIONS", WARN, f"gh run list が失敗: {out.strip()[:120]}")
    elif not runs:
        rep.add("ACTIONS", CRIT, f"{WORKFLOW} の実行履歴が無い (cron 未発火・ワークフロー未登録)")
    else:
        latest = runs[0]
        created = parse_iso(latest.get("createdAt"))
        when = created.strftime("%Y-%m-%d %H:%M UTC") if created else "?"
        age_h = hours_since(created) if created else 1e9
        status, concl = latest.get("status"), latest.get("conclusion") or ""
        fails = sum(1 for r in runs if r.get("conclusion") == "failure")

        if status != "completed":
            result, sev = f"実行中 ({when} 開始)", OK
        elif concl == "success":
            result, sev = f"成功 ({when}, {latest.get('event')}) / 直近{len(runs)}回中 失敗{fails}", OK
        else:
            steps = failed_steps(gh, repo, latest.get("databaseId"))
            hints = [h for s in steps for prefix, h in STEP_HINTS if s.startswith(prefix)]
            result = (f"{concl} ({when}) 失敗ステップ: {', '.join(steps) or '?'}"
                      + (f" — {hints[0]}" if hints else "")
                      + f"。詳細: `gh run view {latest.get('databaseId')} -R {repo} --log-failed`")
            sev = CRIT

        if age_h <= CRON_GRACE_H:
            rep.add("ACTIONS", sev, f"直近 run: {result}")
        else:
            # cron が止まっている。ただしワークフローを更新した直後なら初回発火待ち
            changed = last_commit_time(PROJECT_ROOT, ".github/workflows/" + WORKFLOW)
            if changed and created and changed > created and hours_since(changed) <= CRON_GRACE_H:
                rep.add("ACTIONS", WARN, f"直近 run は {age_h / 24:.0f}日前。{WORKFLOW} が "
                        f"{changed.astimezone().strftime('%m-%d %H:%M')} に更新されたので次の 06:00 JST が初回。前回の結果: {result}")
            else:
                rep.add("ACTIONS", CRIT, f"直近 run が {age_h / 24:.1f}日前 — 毎日の自動更新が動いていない "
                        f"(origin の {WORKFLOW} の schedule・ワークフローの有効状態を確認)。前回の結果: {result}")

    # (c) Secrets (名前のみ)
    rc, out = run([gh, "secret", "list", "-R", repo, "--json", "name"], timeout=30)
    try:
        names = {s["name"] for s in json.loads(out)} if rc == 0 else None
    except (json.JSONDecodeError, KeyError, TypeError):
        names = None
    if names is None:
        rep.add("ACTIONS", WARN, "Secrets の一覧を取得できない (権限不足?)")
    else:
        missing = [n for n in REQUIRED_SECRETS if n not in names]
        if missing:
            rep.add("ACTIONS", CRIT, f"Actions の Secrets 未登録: {', '.join(missing)} → DAILY_UPDATE_CLOUD_SETUP.md 手順3 (値はチャットに貼らない)")
        else:
            rep.add("ACTIONS", OK, f"Secrets {len(REQUIRED_SECRETS)}種 登録済み")


def failed_steps(gh: str, repo: str, run_id) -> list[str]:
    if not run_id:
        return []
    rc, out = run([gh, "run", "view", str(run_id), "-R", repo, "--json", "jobs",
                   "--jq", '[.jobs[].steps[] | select(.conclusion=="failure") | .name]'], timeout=45)
    try:
        return json.loads(out) if rc == 0 else []
    except json.JSONDecodeError:
        return []


def last_commit_time(repo: Path, path: str, ref: str = "origin/main") -> datetime | None:
    rc, out = run(["git", "-C", str(repo), "log", "-1", "--format=%cI", ref, "--", path])
    return parse_iso(out) if rc == 0 else None


# ===========================================================================
# 2. SITE (本番データの鮮度 = kinmyakucode の origin/main)
# ===========================================================================
def check_site(rep: Report, offline: bool) -> None:
    if not (STOCKFLOW_ROOT / ".git").exists():
        rep.add("SITE", WARN, f"StockFlow (kinmyakucode) の clone が無い: {STOCKFLOW_ROOT}")
        return
    rc, out = run(["git", "-C", str(STOCKFLOW_ROOT), "log", "-1", "--format=%cI%x1f%an%x1f%s%x1f%b",
                   "origin/main", "--", "frontend/public/data"])
    parts = out.split("\x1f") if rc == 0 else []
    when = parse_iso(parts[0]) if parts else None
    if not when:
        rep.add("SITE", WARN, f"origin/main の public/data の履歴を読めない: {out.strip()[:120]}")
        return
    author, subject = parts[1].strip(), parts[2].strip()
    summary = next((l.strip() for l in (parts[3] if len(parts) > 3 else "").splitlines() if l.strip()), "")
    age_h = hours_since(when)
    # 週末・祝日は提出が無く commit されない日がある (年末年始は最大6日程度)
    status = OK if age_h < 96 else (WARN if age_h < 168 else CRIT)
    msg = (f"本番データの最終更新: {age_h / 24:.1f}日前 ({when.astimezone().strftime('%Y-%m-%d %H:%M')}, "
           f"{author}: {subject[:60]})" + (f" / {summary[:100]}" if summary else ""))
    if status == WARN:
        msg += " — 更新が止まっている疑い。ACTIONS が成功していて提出が無かっただけ (連休) なら問題なし"
    elif status == CRIT:
        msg += " — 1週間以上サイトのデータが更新されていない。ACTIONS の結果を確認"
    if offline:
        msg += " (--fast: 前回 fetch 時点)"
    rep.add("SITE", status, msg)
    if not offline:
        check_site_copy(rep, age_h)


def check_site_copy(rep: Report, data_age_h: float) -> None:
    """本番が配っている /data が origin/main と同じかを見る。

    2026-12 から /data/* はデプロイに含めず、R2 の写し (site-data/) を Functions が配っている。
    写しは kinmyakucode の sync-site-data ワークフローが push のたびに揃えるので、
    それが動かないと「git は新しいのにサイトのデータは古い」まま静かに止まる。
    """
    rc, blob = run(["git", "-C", str(STOCKFLOW_ROOT), "rev-parse", "origin/main:frontend/public/data/index.json"])
    if rc != 0:
        rep.add("SITE", WARN, f"origin/main の index.json を読めない: {blob.strip()[:120]}")
        return
    try:
        want = subprocess.run(["git", "-C", str(STOCKFLOW_ROOT), "cat-file", "blob", blob.strip()],
                              capture_output=True, timeout=60, check=True).stdout
        req = urllib.request.Request(f"{SITE_URL}/data/index.json", headers={"User-Agent": "kinmyaku-health-check"})
        with urllib.request.urlopen(req, timeout=60) as r:
            got = r.read()
    except Exception as e:  # 通信・git のどちらが落ちても朝の診断は続ける
        rep.add("SITE", WARN, f"本番の /data/index.json を確かめられない: {type(e).__name__} {str(e)[:100]}")
        return
    if hashlib.md5(got).hexdigest() == hashlib.md5(want).hexdigest():
        rep.add("SITE", OK, "本番が配っている /data は origin/main と同じ (R2 の写しが最新)")
        return
    hint = "kinmyakucode の sync-site-data ワークフローを確認 (`gh run list -w sync-site-data.yml` を StockFlow/ で)"
    if data_age_h < 1:
        rep.add("SITE", WARN, f"本番の /data が origin/main とまだ違う (push から {data_age_h * 60:.0f} 分。反映待ちの可能性) — {hint}")
    else:
        rep.add("SITE", CRIT, f"本番の /data が origin/main と違う = R2 の写しが古く、サイトに新しいデータが出ていない — {hint}")


# ===========================================================================
# 3. GIT (両リポ)
# ===========================================================================
def fetch_all() -> None:
    for path in (PROJECT_ROOT, STOCKFLOW_ROOT):
        if (path / ".git").exists():
            run(["git", "-C", str(path), "fetch", "-q", "origin"], timeout=60)


def check_git(rep: Report) -> None:
    for label, path, critical_files in (
        ("root(LLM-Project)", PROJECT_ROOT, ("daily_update.py", "yuho_audit.py", "tanshin_audit.py", ".github/workflows/daily-update.yml")),
        ("StockFlow(kinmyakucode)", STOCKFLOW_ROOT, ()),
    ):
        if not (path / ".git").exists():
            rep.add("GIT", WARN, f"{label}: .git が見つからない ({path})")
            continue
        rc, porcelain = run(["git", "-C", str(path), "status", "--porcelain"])
        dirty = [l for l in porcelain.splitlines() if l.strip()]
        paths = [l[3:] for l in dirty]
        rc, counts = run(["git", "-C", str(path), "rev-list", "--left-right", "--count", "origin/main...main"])
        behind = ahead = 0
        m = re.match(r"\s*(\d+)\s+(\d+)", counts)
        if m:
            behind, ahead = int(m.group(1)), int(m.group(2))
        msg = f"{label}: 未コミット{len(dirty)}件 / origin 比 ahead {ahead}・behind {behind}"
        is_root = label.startswith("root")

        if ahead > 0 and is_root:
            rep.add("GIT", WARN, msg + f" — 未push {ahead}件。Actions は origin のコードで動くので、手元の修正はまだ毎朝の自動更新に入っていない")
        elif ahead > 0:
            rep.add("GIT", WARN, msg + f" — 未push {ahead}件。main への push はそのまま本番に出る (先に品質ゲート: --gates)")
        elif behind > 0:
            hint = "bot の毎朝の更新。作業前に `git -C StockFlow pull --rebase`" if not is_root else "`git pull --ff-only`"
            rep.add("GIT", WARN, msg + f" — origin が {behind}件先行 ({hint})")
        else:
            crit_mod = [f for f in critical_files if any(p.endswith(f) for p in paths)]
            rep.add("GIT", OK if not crit_mod else WARN,
                    msg + (f" — 基幹ファイルが未コミット: {', '.join(crit_mod)}" if crit_mod else ""))

        if not is_root:
            data_dirty = [p for p in paths if p.startswith("frontend/public/data")]
            if data_dirty:
                rep.add("GIT", WARN, f"StockFlow の public/data に手元の変更 {len(data_dirty)}件 — bot も毎朝 public/data を push するので、"
                        "これを commit すると衝突・巻き戻しの元。手元で daily_update を回した結果なら中身を確認して push、不要なら破棄")


# ===========================================================================
# 4. SCHEDULE (この Mac の launchd)
# ===========================================================================
def check_schedule(rep: Report) -> None:
    if sys.platform != "darwin":
        rep.add("SCHEDULE", OK, "(macOS 以外のため省略)")
        return
    rc, out = run(["launchctl", "list"], timeout=15)
    jobs = []
    for line in out.splitlines():
        cols = line.split("\t")
        if len(cols) == 3 and cols[2].startswith("com.kinmyaku."):
            jobs.append(cols)
    # 毎朝の更新の「開始役」。未登録だと GitHub の予備 schedule 頼みになり 5〜14 時間遅れる
    # (2026-12-12〜14 に README は「登録済み」なのに実は未登録で、OK 表示のまま見落とした)
    if not any(label == "com.kinmyaku.trigger-daily" for _, _, label in jobs):
        rep.add("SCHEDULE", WARN, "com.kinmyaku.trigger-daily が未登録 → 毎朝の更新が GitHub の予備 schedule 頼み (数時間遅れる)。登録手順は ops/README.md")
    if not jobs:
        return
    for pid, last_exit, label in jobs:
        if last_exit in ("0", "-"):
            rep.add("SCHEDULE", OK, f"{label}: 登録済み (前回の終了コード {last_exit}{', 実行中' if pid != '-' else ''})")
        else:
            rep.add("SCHEDULE", WARN, f"{label}: 前回の終了コード {last_exit} — logs/ の該当ログを確認")


# ===========================================================================
# 5. HYGIENE (秘密情報)
# ===========================================================================
def check_hygiene(rep: Report) -> None:
    problems = []
    for repo, rel in ((PROJECT_ROOT, "backend/.env"), (PROJECT_ROOT, "backend/keys"),
                      (PROJECT_ROOT, "financial_analysis_system/credentials.json"),
                      (STOCKFLOW_ROOT, ".wrangler")):
        if not (repo / ".git").exists():
            continue
        rc, tracked = run(["git", "-C", str(repo), "ls-files", "--", rel])
        if tracked.strip():
            problems.append(f"{rel} が git 管理下にある (`git rm -r --cached {rel}` で外し、中の鍵を作り直す)")
        elif (repo / rel).exists():
            rc, _ = run(["git", "-C", str(repo), "check-ignore", "-q", rel])
            if rc != 0:
                problems.append(f"{rel} が .gitignore されていない (誤 commit の危険)")
    if problems:
        rep.add("HYGIENE", CRIT, "秘密情報の扱い: " + " / ".join(problems) + "。LLM-Project は公開リポ")
    else:
        rep.add("HYGIENE", OK, "秘密情報 (backend/.env・backend/keys・credentials.json・.wrangler) は git 管理外")


# ===========================================================================
# 6-9. 手元 (--local)
# ===========================================================================
def check_mount(rep: Report) -> None:
    if not PDF_ROOT.exists():
        rep.add("MOUNT", CRIT, f"pdf_xbrl が無い: {PDF_ROOT} — 外付け SSD から戻す (ops/restore_from_ssd.sh) か、環境変数 PDF_ROOT で場所を指定")
    else:
        years = sorted(p.name for p in PDF_ROOT.glob("20*") if p.is_dir())
        if not years:
            rep.add("MOUNT", CRIT, f"pdf_xbrl 配下に年フォルダが無い (中身が空): {PDF_ROOT}")
        else:
            rep.add("MOUNT", OK, f"pdf_xbrl OK (年フォルダ {years[0]}..{years[-1]})")
    if not XBRL_STORE.is_dir():
        rep.add("MOUNT", CRIT, f"正史 xbrl_store が無い: {XBRL_STORE}")
    else:
        n = sum(1 for p in XBRL_STORE.iterdir() if p.is_dir())
        rep.add("MOUNT", OK if n > 3000 else WARN, f"正史 xbrl_store: {n:,} 企業フォルダ" + ("" if n > 3000 else " (少なすぎ — store 破損の疑い)"))


def check_logs(rep: Report) -> None:
    logs = sorted(LOG_DIR.glob("daily_update_*.log"))
    if not logs:
        rep.add("LOGS", OK, f"手元の daily_update ログなし ({LOG_DIR})。毎日の更新は Actions のログ (gh run view --log)")
        return
    latest = logs[-1]
    m = re.search(r"(\d{8})", latest.name)
    log_date = datetime.strptime(m.group(1), "%Y%m%d") if m else None
    age_days = (datetime.now() - log_date).days if log_date else 999
    text = latest.read_text(encoding="utf-8", errors="replace")
    n_err = text.count("[ERROR]")
    complete = "Pipeline complete" in text
    msg = f"手元の最新ログ {latest.name} ({age_days}日前, ERROR {n_err}件, 完走={'有' if complete else '無'})"
    if n_err > 0 or not complete:
        rep.add("LOGS", WARN, msg + f" — logs/{latest.name} の [ERROR] 行を確認")
    else:
        rep.add("LOGS", OK, msg)


def check_data(rep: Report) -> None:
    now = datetime.now()
    if XBRL_STORE.is_dir():
        newest = 0.0
        for d in XBRL_STORE.iterdir():
            try:
                newest = max(newest, d.stat().st_mtime)
            except OSError:
                continue
        age_d = (now - datetime.fromtimestamp(newest)).total_seconds() / 86400 if newest else 9999
        # 毎日の更新は Actions 側の store (R2 snapshot) に入る。手元が古いのは異常ではないが、
        # 手元で修復・監査をする前には最新化が要る
        rep.add("DATA", OK if age_d < 7 else WARN, f"手元の xbrl_store 最終更新: {age_d:.1f}日前"
                + ("" if age_d < 7 else " — Actions 側より古い可能性。手元で修復・監査をする前に最新化 (DAILY_UPDATE_CLOUD_SETUP.md)"))
    for f, label in ((FRONTEND_DATA / "index.json", "public/data/index.json"),
                     (FRONTEND_DATA / "metrics_summary.json", "public/data/metrics_summary.json")):
        if not f.exists():
            rep.add("DATA", CRIT, f"{label} が無い: {f}")
            continue
        age_d = (now - datetime.fromtimestamp(f.stat().st_mtime)).total_seconds() / 86400
        rep.add("DATA", OK, f"手元の {label} 最終更新: {age_d:.1f}日前 (本番の鮮度は SITE を参照)")


def check_audits(rep: Report, run_audits: bool) -> None:
    last = LOG_DIR / "yuho_audit_last.json"
    if last.exists():
        try:
            j = json.loads(last.read_text(encoding="utf-8"))
            ran = j.get("ran_at", "?")
            st = j.get("status")
            note = "(毎日の監査は Actions の最終ステップ。ここは手元で実行した分)"
            if st == "PASS":
                rep.add("AUDITS", OK, f"手元の yuho_audit 前回 PASS ({ran}) {note}")
            elif st == "ENV_ERROR":
                rep.add("AUDITS", WARN, f"手元の yuho_audit 前回=環境エラー ({ran}): {'; '.join(j.get('problems', [])[:2])}")
            else:
                rep.add("AUDITS", WARN, f"手元の yuho_audit 前回 {st} ({ran}): 欠落{j.get('hard_fail')}件 STALE{j.get('stale')}件 {note}")
        except (json.JSONDecodeError, OSError):
            rep.add("AUDITS", WARN, "logs/yuho_audit_last.json が読めない")
    else:
        rep.add("AUDITS", OK, "手元の yuho_audit 実行記録なし (毎日の監査は Actions 側)")

    if run_audits:
        # 手元の store に対する監査。手元が Actions 側より古いと欠落・STALE が出る (DATA の鮮度も見ること)
        rc, out = run([PYTHON, str(PROJECT_ROOT / "yuho_audit.py"), "--days", "3", "--strict"], cwd=PROJECT_ROOT, timeout=900)
        tail = " / ".join(out.strip().splitlines()[-2:])
        rep.add("AUDITS", OK if rc == 0 else (CRIT if rc == 2 else WARN), f"yuho_audit --days 3 を手元で実走: rc={rc} {tail[:160]}")
        rc, out = run([PYTHON, str(PROJECT_ROOT / "tanshin_audit.py"), "--days", "2", "--strict"], cwd=PROJECT_ROOT, timeout=900)
        tail = " / ".join(out.strip().splitlines()[-2:])
        rep.add("AUDITS", OK if rc == 0 else WARN, f"tanshin_audit --days 2 を手元で実走: rc={rc} {tail[:160]}")


# ===========================================================================
# GATES (--gates)
# ===========================================================================
def check_gates(rep: Report) -> None:
    scripts_dir = STOCKFLOW_ROOT / "frontend" / "scripts"
    for name in ("validate_payout.py", "scan_forbidden.py", "scan_report_quality.py"):
        s = scripts_dir / name
        if not s.exists():
            rep.add("GATES", WARN, f"{name} が見つからない")
            continue
        rc, out = run([PYTHON, str(s)], cwd=STOCKFLOW_ROOT / "frontend", timeout=600)
        tail = out.strip().splitlines()[-1] if out.strip() else ""
        rep.add("GATES", OK if rc == 0 else CRIT, f"{name} (手元の checkout): {'PASS' if rc == 0 else 'FAIL'} {tail[:120]}")
    out_dir = STOCKFLOW_ROOT / "frontend" / "out"
    if out_dir.is_dir():
        rc, out = run([PYTHON, str(scripts_dir / "audit_meta.py")], cwd=STOCKFLOW_ROOT / "frontend", timeout=600)
        tail = out.strip().splitlines()[-1] if out.strip() else ""
        rep.add("GATES", OK if rc == 0 else CRIT, f"audit_meta.py: {'PASS' if rc == 0 else 'FAIL'} {tail[:120]}")
    else:
        rep.add("GATES", OK, "audit_meta.py: 省略 (out/ 未ビルド — npm run build の後に実行)")


# ===========================================================================
# Main
# ===========================================================================
def main() -> int:
    ap = argparse.ArgumentParser(description="kinmyakucode pipeline health check (Mac + GitHub Actions)")
    ap.add_argument("--fast", action="store_true", help="ネットワークなし (git fetch・GitHub 参照を省略)")
    ap.add_argument("--local", action="store_true", help="手元の pdf_xbrl・store・ログ・監査記録も見る")
    ap.add_argument("--audit", action="store_true", help="yuho/tanshin audit を手元の store に対して実走 (--local を含む)")
    ap.add_argument("--gates", action="store_true", help="品質ゲートを実走")
    ap.add_argument("--full", action="store_true", help="--local --audit --gates すべて")
    ap.add_argument("--json", dest="json_out", action="store_true", help="JSON 出力")
    args = ap.parse_args()
    if args.full:
        args.local = args.audit = args.gates = True
    if args.audit:
        args.local = True

    rep = Report()
    if not args.fast:
        fetch_all()
    check_actions(rep, offline=args.fast)
    check_site(rep, offline=args.fast)
    check_git(rep)
    check_schedule(rep)
    check_hygiene(rep)
    if args.local:
        check_mount(rep)
        check_logs(rep)
        check_data(rep)
        check_audits(rep, run_audits=args.audit)
    if args.gates:
        check_gates(rep)

    if args.json_out:
        print(json.dumps({"ran_at": datetime.now().isoformat(timespec="seconds"),
                          "worst": rep.worst, "sections": rep.sections}, ensure_ascii=False, indent=1))
        return rep.worst

    icons = {OK: "[OK]  ", WARN: "[WARN]", CRIT: "[CRIT]"}
    print(f"=== HEALTH CHECK {datetime.now().strftime('%Y-%m-%d %H:%M')} ===")
    cur = None
    for s in rep.sections:
        if s["section"] != cur:
            cur = s["section"]
            print(f"\n--- {cur} ---")
        print(f"  {icons[s['status']]} {s['message']}")
    n_warn = sum(1 for s in rep.sections if s["status"] == WARN)
    n_crit = sum(1 for s in rep.sections if s["status"] == CRIT)
    verdict = ("ALL GREEN" if rep.worst == 0 else
               f"WARN {n_warn}件" if rep.worst == 1 else f"CRITICAL {n_crit}件 / WARN {n_warn}件")
    print(f"\n=== 結果: {verdict} ===")
    if not args.local:
        print("(手元の store・ログは見ていません。手元でパイプラインを動かしたときは --local)")
    if rep.worst > 0:
        print("対処: OPS.md §2 の表を参照")
    return rep.worst


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())

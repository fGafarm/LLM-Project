"""
【役割】Cloudflare R2 との入出力 (日次入力 snapshot の往復・ZIP/raw_tags の個別アーカイブ)
【呼び出し元】daily-update.yml の Download/Upload ステップ / Mac からの初回 snapshot-upload
【状態】稼働中。一覧: README.md / 全体図: ARCHITECTURE.md

Cloudflare R2 sync helper.

R2 は S3 互換なので boto3 を使う。

Env vars:
  R2_ACCOUNT_ID
  R2_ACCESS_KEY_ID
  R2_SECRET_ACCESS_KEY
  R2_BUCKET

使い方:
  python r2_sync.py download xbrl_store fixed_assets_store land_price_data
  python r2_sync.py upload-all xbrl_store
  python r2_sync.py upload-changed xbrl_store fixed_assets_store --since 86400
"""
from __future__ import annotations

import argparse
import hashlib
import math
import os
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

try:
    import boto3
    from botocore.config import Config
except ImportError:
    print("boto3 not installed. pip install boto3", file=sys.stderr)
    sys.exit(1)


def get_client():
    account = os.environ["R2_ACCOUNT_ID"]
    return boto3.client(
        "s3",
        endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        config=Config(retries={"max_attempts": 5, "mode": "standard"}),
        region_name="auto",
    )


def get_bucket():
    return os.environ["R2_BUCKET"]


def list_remote_objects(client, bucket: str, prefix: str) -> dict[str, dict]:
    """Return {key: {size, etag, last_modified}} for all objects under prefix."""
    paginator = client.get_paginator("list_objects_v2")
    out = {}
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            out[obj["Key"]] = {
                "size": obj["Size"],
                "etag": obj["ETag"].strip('"'),
                "last_modified": obj["LastModified"],
            }
    return out


def upload_file(client, bucket: str, local_path: Path, key: str):
    client.upload_file(str(local_path), bucket, key)


def download_file(client, bucket: str, key: str, local_path: Path):
    local_path.parent.mkdir(parents=True, exist_ok=True)
    client.download_file(bucket, key, str(local_path))


def remote_key(fp: Path, base: Path) -> str:
    """R2 上の名前 (tar 内の名前も同じ)。Unicode は NFC に揃える。

    Mac (APFS) では社名フォルダが NFD (濁点・半濁点が別の文字) で保存されていることがある
    (2026-12 時点で xbrl_store の約2,800社)。APFS は NFC と NFD を同じ名前として扱うので手元では
    問題にならないが、Linux (GitHub Actions) と R2 は別の名前として扱う。そのまま上げると CI 側で
    同じ会社のフォルダが2つに割れ、`{code}_*` で探す処理がどちらを読むか決まらなくなる。
    """
    return unicodedata.normalize("NFC", fp.relative_to(base).as_posix())


def file_md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_download(args):
    client = get_client()
    bucket = get_bucket()
    base = Path(args.base or ".")

    total_dl = 0
    total_skip = 0
    for prefix in args.prefixes:
        remote = list_remote_objects(client, bucket, prefix + "/")
        print(f"  {prefix}: {len(remote)} remote objects")

        tasks = []
        for key, meta in remote.items():
            local = base / key
            if local.exists() and local.stat().st_size == meta["size"]:
                total_skip += 1
                continue
            tasks.append((key, local, meta))

        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(download_file, client, bucket, k, l) for k, l, _ in tasks]
            for i, f in enumerate(as_completed(futs)):
                f.result()
                if (i + 1) % 200 == 0:
                    print(f"    {i + 1}/{len(tasks)} downloaded")
        total_dl += len(tasks)
        print(f"  {prefix}: {len(tasks)} downloaded, {len(remote) - len(tasks)} skipped")

    print(f"Total: {total_dl} downloaded, {total_skip} skipped")


def cmd_upload_all(args):
    client = get_client()
    bucket = get_bucket()
    base = Path(args.base or ".")

    total_up = 0
    for prefix in args.prefixes:
        local_root = base / prefix
        if not local_root.exists():
            print(f"  {prefix}: local not found, skip")
            continue

        files = [p for p in local_root.rglob("*") if p.is_file()]
        print(f"  {prefix}: {len(files)} local files")

        tasks = []
        for fp in files:
            tasks.append((fp, remote_key(fp, base)))

        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(upload_file, client, bucket, fp, k) for fp, k in tasks]
            for i, f in enumerate(as_completed(futs)):
                f.result()
                if (i + 1) % 200 == 0:
                    print(f"    {i + 1}/{len(tasks)} uploaded")
        total_up += len(files)
        print(f"  {prefix}: {len(files)} uploaded")

    print(f"Total: {total_up} uploaded")


def cmd_upload_changed(args):
    """Upload only files modified in the last N seconds (default 7200 = 2h)."""
    client = get_client()
    bucket = get_bucket()
    base = Path(args.base or ".")
    cutoff = time.time() - args.since

    total_up = 0
    for prefix in args.prefixes:
        local_root = base / prefix
        if not local_root.exists():
            continue

        changed = [p for p in local_root.rglob("*") if p.is_file() and p.stat().st_mtime >= cutoff]
        print(f"  {prefix}: {len(changed)} changed in last {args.since}s")

        tasks = [(fp, remote_key(fp, base)) for fp in changed]
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(upload_file, client, bucket, fp, k) for fp, k in tasks]
            for f in as_completed(futs):
                f.result()
        total_up += len(changed)

    print(f"Total: {total_up} uploaded")


# ---------------------------------------------------------------------------
# Snapshot mode (2026-12): CI 用の「1ファイル tar.gz」同期
#   xbrl_store は raw_tags 込みで ~87GB / 20万ファイルあり、ファイル単位 download は
#   ランナーのディスク (~14GB) にも R2 無料枠 (10GB) にも収まらない。日次処理が読むのは
#   core JSON + statements (~1.2GB) だけなので、raw_tags を除いた tar.gz 1個を往復させる。
#   巻き戻り防止: manifest のファイル数が前回より min_ratio 未満に減る upload は拒否する。
# ---------------------------------------------------------------------------
SNAPSHOT_PREFIX = "snapshots"


def _snapshot_members(base: Path, paths: list[str], excludes: list[str]) -> list[Path]:
    import fnmatch
    out = []
    for p in paths:
        root = base / p
        if root.is_file():
            out.append(root)
            continue
        if not root.exists():
            raise SystemExit(f"snapshot: {p} が存在しません (空スナップショットで上書きしない)")
        for fp in root.rglob("*"):
            if fp.is_file() and not any(fnmatch.fnmatch(fp.name, ex) for ex in excludes):
                out.append(fp)
    return out


def _get_remote_manifest(client, bucket: str, name: str) -> dict | None:
    import json
    try:
        obj = client.get_object(Bucket=bucket, Key=f"{SNAPSHOT_PREFIX}/{name}/manifest.json")
        return json.loads(obj["Body"].read())
    except client.exceptions.NoSuchKey:
        return None
    except Exception as e:  # 404 は botocore の ClientError で来ることもある
        if "NoSuchKey" in str(e) or "404" in str(e):
            return None
        raise


def cmd_snapshot_upload(args):
    import json
    import tarfile
    import tempfile
    from datetime import datetime, timezone

    client = get_client()
    bucket = get_bucket()
    base = Path(args.base or ".")
    files = _snapshot_members(base, args.paths, args.exclude)
    # tar 内の名前は NFC に揃える (remote_key 参照)。揃えると同名になる2ファイルがあれば上げない
    arcnames: dict[str, Path] = {}
    for fp in files:
        arc = remote_key(fp, base)
        if arc in arcnames:
            raise SystemExit(f"REFUSED: NFC に揃えると同じ名前になるファイルが2つある: {arcnames[arc]} / {fp}")
        arcnames[arc] = fp
    manifest = {
        "name": args.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "paths": args.paths,
        "exclude": args.exclude,
        "file_count": len(files),
        "total_bytes": sum(f.stat().st_size for f in files),
    }
    print(f"snapshot {args.name}: {manifest['file_count']} files, {manifest['total_bytes'] / 1e9:.2f} GB (raw)")

    prev = _get_remote_manifest(client, bucket, args.name)
    if prev and not args.force:
        floor = math.ceil(prev["file_count"] * args.min_ratio)
        if manifest["file_count"] < floor:
            raise SystemExit(
                f"REFUSED: ファイル数 {manifest['file_count']} < 前回 {prev['file_count']} x {args.min_ratio} = {floor}。"
                " 巻き戻りの疑い。意図的なら --force")

    with tempfile.TemporaryDirectory() as td:
        tar_path = Path(td) / "snapshot.tar.gz"
        with tarfile.open(tar_path, "w:gz", compresslevel=6) as tar:
            for arc, fp in arcnames.items():
                tar.add(fp, arcname=arc)
        manifest["archive_bytes"] = tar_path.stat().st_size
        print(f"  compressed: {manifest['archive_bytes'] / 1e6:.0f} MB")

        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        dated_key = f"{SNAPSHOT_PREFIX}/{args.name}/history/{day}.tar.gz"
        client.upload_file(str(tar_path), bucket, dated_key)
        client.copy_object(Bucket=bucket, Key=f"{SNAPSHOT_PREFIX}/{args.name}/latest.tar.gz",
                           CopySource={"Bucket": bucket, "Key": dated_key})
        client.put_object(Bucket=bucket, Key=f"{SNAPSHOT_PREFIX}/{args.name}/manifest.json",
                          Body=json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
                          ContentType="application/json")
        print(f"  uploaded: {dated_key} (+ latest, manifest)")

    # 履歴は keep 世代だけ残す (ロールバック用)
    hist = sorted(list_remote_objects(client, bucket, f"{SNAPSHOT_PREFIX}/{args.name}/history/"))
    for key in hist[:-args.keep] if args.keep > 0 else []:
        client.delete_object(Bucket=bucket, Key=key)
        print(f"  pruned: {key}")


def cmd_snapshot_download(args):
    import tarfile
    import tempfile

    client = get_client()
    bucket = get_bucket()
    base = Path(args.base or ".")
    manifest = _get_remote_manifest(client, bucket, args.name)
    if not manifest:
        raise SystemExit(f"snapshot {args.name}: manifest が R2 にありません (初回は snapshot-upload を先に)")
    key = f"{SNAPSHOT_PREFIX}/{args.name}/" + (f"history/{args.date}.tar.gz" if args.date else "latest.tar.gz")
    print(f"snapshot {args.name}: {key} (manifest {manifest['file_count']} files, {manifest['created_at']})")

    with tempfile.TemporaryDirectory() as td:
        tar_path = Path(td) / "snapshot.tar.gz"
        client.download_file(bucket, key, str(tar_path))
        n = 0
        with tarfile.open(tar_path, "r:gz") as tar:
            for m in tar:
                # パストラバーサル防止: base の外へは書かない
                if m.name.startswith("/") or ".." in Path(m.name).parts or not (m.isfile() or m.isdir()):
                    raise SystemExit(f"不正なエントリ: {m.name}")
                tar.extract(m, base)
                n += m.isfile()
    print(f"  extracted {n} files")
    if not args.date and n != manifest["file_count"]:
        raise SystemExit(f"展開数 {n} != manifest {manifest['file_count']} (破損の疑い)")


def main():
    parser = argparse.ArgumentParser(description="Cloudflare R2 sync helper")
    parser.add_argument("--base", default=None, help="Local base directory (default: cwd)")
    parser.add_argument("--workers", type=int, default=16, help="Concurrent upload/download workers")

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_dl = sub.add_parser("download", help="Download all remote objects under given prefixes")
    p_dl.add_argument("prefixes", nargs="+")
    p_dl.set_defaults(func=cmd_download)

    p_up = sub.add_parser("upload-all", help="Upload all local files under given prefixes")
    p_up.add_argument("prefixes", nargs="+")
    p_up.set_defaults(func=cmd_upload_all)

    p_uc = sub.add_parser("upload-changed", help="Upload files modified within --since seconds")
    p_uc.add_argument("prefixes", nargs="+")
    p_uc.add_argument("--since", type=int, default=7200, help="Seconds (default 7200=2h)")
    p_uc.set_defaults(func=cmd_upload_changed)

    p_su = sub.add_parser("snapshot-upload", help="paths を tar.gz 1個にまとめて snapshots/<name>/ へ")
    p_su.add_argument("name")
    p_su.add_argument("paths", nargs="+")
    p_su.add_argument("--exclude", action="append", default=[], help="除外するファイル名glob (複数可)")
    p_su.add_argument("--min-ratio", type=float, default=0.99, help="前回比ファイル数の下限 (巻き戻り防止)")
    p_su.add_argument("--keep", type=int, default=14, help="history に残す世代数")
    p_su.add_argument("--force", action="store_true", help="巻き戻りチェックを無視")
    p_su.set_defaults(func=cmd_snapshot_upload)

    p_sd = sub.add_parser("snapshot-download", help="snapshots/<name>/latest.tar.gz を展開")
    p_sd.add_argument("name")
    p_sd.add_argument("--date", help="history/<YYYY-MM-DD> を指定してロールバック")
    p_sd.set_defaults(func=cmd_snapshot_download)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

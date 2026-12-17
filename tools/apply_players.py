#!/usr/bin/env python3
"""Add/replace players.txt inside the VPA .7z archives.

Dry-run is the default: nothing is modified unless ``--apply`` is given.
The staged content comes from ``build/players_txt/<stem>.txt`` and the
archive checksums from ``build/players_index.json`` (both produced by
``scripts/build_bases.py``).

Safety rules implemented here:

* before touching an archive its sha256 must match the value recorded in
  ``build/players_index.json`` (protects against concurrent/foreign edits);
* the original archive is copied to a backup directory first;
* the update is performed on a *copy*, which is then verified with
  ``7z t`` and ``7z l -slt`` (every original member keeps its size, CRC and
  timestamp; only ``players.txt`` is added/replaced);
* the verified copy atomically replaces the original and the original
  mtime is restored.

Usage::

    python3 scripts/apply_players.py                     # dry-run, all archives
    python3 scripts/apply_players.py --dry-run --only G04P04,K800_1
    python3 scripts/apply_players.py --apply             # real update
    python3 scripts/apply_players.py --verify            # check updated archives
    python3 scripts/apply_players.py --apply --archive-dir /tmp/opencode/apply_test
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(MODULE_DIR)

DEFAULT_INDEX = os.path.join(PROJECT_ROOT, "build", "players_index.json")
DEFAULT_ARCHIVE_DIR = os.path.join(PROJECT_ROOT, "vpa_db_top_bases")
DEFAULT_PLAYERS_DIR = os.path.join(PROJECT_ROOT, "build", "players_txt")
DEFAULT_BACKUP_DIR = "/tmp/opencode/originals_backup_7z"
DEFAULT_REPORT = os.path.join(PROJECT_ROOT, "build", "apply_report.json")
PLAYERS_NAME = "players.txt"
SEVEN_ZIP = shutil.which("7z") or shutil.which("7za") or "7z"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return _dt.datetime.now().replace(microsecond=0).isoformat()


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def run_7z(args, cwd=None):
    proc = subprocess.run(
        [SEVEN_ZIP] + args,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    return proc.returncode, proc.stdout


def list_archive(path: str):
    """Return {member_path: {size, crc, modified, attributes}} for files."""
    code, output = run_7z(["l", "-slt", "-ba", path])
    if code != 0:
        raise RuntimeError(f"7z l failed for {path}: {output[-500:]}")
    entries = {}
    current = {}
    for line in output.splitlines():
        if not line.strip():
            if current.get("Path"):
                entries[current["Path"]] = current
            current = {}
            continue
        if " = " in line:
            key, value = line.split(" = ", 1)
            current[key.strip()] = value.strip()
    if current.get("Path"):
        entries[current["Path"]] = current
    files = {}
    for name, meta in entries.items():
        if meta.get("Folder") == "+":
            continue
        files[name] = {
            "size": int(meta.get("Size") or 0),
            "crc": meta.get("CRC"),
            "modified": meta.get("Modified"),
            "attributes": meta.get("Attributes"),
        }
    return files


def test_archive(path: str):
    code, output = run_7z(["t", path])
    return code == 0, output


def extract_member(path: str, member: str):
    proc = subprocess.run(
        [SEVEN_ZIP, "e", "-so", path, member],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

def discover_archives(archive_dir):
    result = []
    for name in sorted(os.listdir(archive_dir), key=str.casefold):
        if name.lower().endswith(".7z"):
            result.append((name[:-3], os.path.join(archive_dir, name)))
    return result


def plan_one(stem, archive_path, entry, players_dir):
    item = {
        "stem": stem,
        "archive": os.path.basename(archive_path),
        "archive_path": archive_path,
        "players_path": os.path.join(players_dir, stem + ".txt"),
        "expected_archive_sha256": (entry or {}).get("archive_sha256"),
        "current_archive_sha256": sha256_file(archive_path),
        "status": None,
        "reason": None,
        "players_bytes": None,
        "players_sha256": None,
        "existing_players_sha256": None,
    }
    if not os.path.exists(item["players_path"]):
        item["status"] = "error"
        item["reason"] = "staged players.txt is missing"
        return item
    with open(item["players_path"], "rb") as fh:
        payload = fh.read()
    item["players_bytes"] = len(payload)
    item["players_sha256"] = sha256_bytes(payload)
    if entry is None:
        item["status"] = "error"
        item["reason"] = "no index entry"
        return item
    files = list_archive(archive_path)
    existing = None
    if PLAYERS_NAME in files:
        existing = extract_member(archive_path, PLAYERS_NAME)
        item["existing_players_sha256"] = sha256_bytes(existing or b"")
        if existing == payload:
            item["status"] = "skip_same"
            item["reason"] = "players.txt already has the expected content"
            return item
    if item["current_archive_sha256"] != item["expected_archive_sha256"]:
        item["status"] = "hash_mismatch"
        item["reason"] = "archive sha256 differs from players_index.json"
        return item
    if existing is not None:
        item["status"] = "would_replace"
        item["reason"] = "players.txt exists with different content"
    else:
        item["status"] = "would_add"
        item["reason"] = "players.txt is not in the archive"
    return item


# ---------------------------------------------------------------------------
# Applying
# ---------------------------------------------------------------------------

def backup_archive(archive_path, backup_dir, expected_sha, force=False):
    os.makedirs(backup_dir, exist_ok=True)
    target = os.path.join(backup_dir, os.path.basename(archive_path))
    if os.path.exists(target):
        if sha256_file(target) == expected_sha:
            return target, "already_backed_up"
        if not force:
            raise RuntimeError(
                f"backup {target} exists with a different checksum; use --force"
            )
    shutil.copy2(archive_path, target)
    return target, "backed_up"


def update_archive(archive_path, players_path, expected_sha, backup_dir,
                   players_sha256, force=False, no_backup=False):
    # The working copy must live on the same filesystem as the target: the
    # final step is an atomic os.replace(), which fails across devices
    # (e.g. /tmp is tmpfs while the project lives on /).
    work_dir = tempfile.mkdtemp(
        prefix=".vpa_apply_", dir=os.path.dirname(os.path.abspath(archive_path))
    )
    work_archive = os.path.join(work_dir, os.path.basename(archive_path))
    staging = os.path.join(work_dir, PLAYERS_NAME)
    try:
        shutil.copyfile(players_path, staging)
        backup = None
        if not no_backup:
            backup, backup_status = backup_archive(
                archive_path, backup_dir, expected_sha, force=force
            )
            if backup_status == "backed_up":
                # Make sure the backup is byte-identical.
                if sha256_file(backup) != expected_sha:
                    raise RuntimeError("backup checksum mismatch")
        shutil.copy2(archive_path, work_archive)
        before = list_archive(work_archive)

        code, output = run_7z(["a", "-t7z", work_archive, PLAYERS_NAME], cwd=work_dir)
        if code != 0:
            raise RuntimeError(f"7z a failed: {output[-800:]}")

        ok, test_output = test_archive(work_archive)
        if not ok:
            raise RuntimeError(f"7z t failed after update: {test_output[-800:]}")

        after = list_archive(work_archive)
        # Every original member except players.txt must be untouched.
        for name, meta in before.items():
            if name == PLAYERS_NAME:
                continue
            if name not in after:
                raise RuntimeError(f"member disappeared: {name}")
            if after[name] != meta:
                raise RuntimeError(
                    f"member changed: {name}: {meta} -> {after[name]}"
                )
        extra = set(after) - set(before) - {PLAYERS_NAME}
        if extra:
            raise RuntimeError(f"unexpected new members: {sorted(extra)}")
        if PLAYERS_NAME not in after:
            raise RuntimeError("players.txt was not added")
        with open(players_path, "rb") as fh:
            expected_payload = fh.read()
        if sha256_bytes(expected_payload) != players_sha256:
            raise RuntimeError("staged players.txt changed during apply")
        written = extract_member(work_archive, PLAYERS_NAME)
        if written != expected_payload:
            raise RuntimeError("players.txt content inside the archive differs")

        stat = os.stat(archive_path)
        os.replace(work_archive, archive_path)
        os.utime(archive_path, (stat.st_atime, stat.st_mtime))
        return {
            "status": "applied",
            "backup": backup,
            "new_archive_sha256": sha256_file(archive_path),
            "members_before": len(before),
            "members_after": len(after),
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Verification of already-updated archives
# ---------------------------------------------------------------------------

def verify_one(stem, archive_path, players_path, backup_dir):
    """Check players.txt, 7z integrity and that no original member changed."""
    result = {
        "stem": stem,
        "archive": os.path.basename(archive_path),
        "seven_zip_test": None,
        "players_present": None,
        "players_match": None,
        "players_bytes": None,
        "members_before": None,
        "members_after": None,
        "missing_members": [],
        "changed_members": [],
        "extra_members": [],
        "members_ok": None,
        "ok": False,
    }
    if not os.path.exists(players_path):
        result["reason"] = "staged players.txt is missing"
        return result
    with open(players_path, "rb") as fh:
        payload = fh.read()
    result["players_bytes"] = len(payload)
    ok, _output = test_archive(archive_path)
    result["seven_zip_test"] = ok
    inside = extract_member(archive_path, PLAYERS_NAME)
    result["players_present"] = inside is not None
    result["players_match"] = inside == payload

    backup = os.path.join(backup_dir, os.path.basename(archive_path))
    if os.path.exists(backup):
        before = list_archive(backup)
        after = list_archive(archive_path)
        result["members_before"] = len(before)
        result["members_after"] = len(after)
        result["missing_members"] = sorted(name for name in before if name not in after)
        result["changed_members"] = sorted(
            name for name in before
            if name != PLAYERS_NAME and name in after and before[name] != after[name]
        )
        result["extra_members"] = sorted(set(after) - set(before) - {PLAYERS_NAME})
        result["members_ok"] = not (
            result["missing_members"] or result["changed_members"] or result["extra_members"]
        )
    else:
        result["reason"] = "backup archive not found"
    result["ok"] = bool(
        result["seven_zip_test"]
        and result["players_match"]
        and result["members_ok"] is True
    )
    return result


def run_verify(archives, args):
    """Verify all archives and merge the outcome into the report JSON."""
    results = []
    for stem, path in archives:
        results.append(
            verify_one(
                stem, path,
                os.path.join(args.players_dir, stem + ".txt"),
                args.backup_dir,
            )
        )
    ok = sum(1 for item in results if item["ok"])
    summary = {
        "total": len(results),
        "ok": ok,
        "failed": len(results) - ok,
        "seven_zip_test_ok": sum(1 for item in results if item["seven_zip_test"]),
        "players_match": sum(1 for item in results if item["players_match"]),
        "members_ok": sum(1 for item in results if item["members_ok"] is True),
    }
    report = load_json(args.report) if os.path.exists(args.report) else {}
    report["verification"] = {
        "generated_at": now_iso(),
        "archive_dir": os.path.abspath(args.archive_dir),
        "backup_dir": os.path.abspath(args.backup_dir),
        "summary": summary,
        "results": results,
    }
    write_json(args.report, report)
    if not args.quiet:
        print("verify summary:", summary)
        for item in results:
            if not item["ok"]:
                print(
                    f"{item['stem']:16} FAIL test={item['seven_zip_test']} "
                    f"players={item['players_match']} members={item['members_ok']} "
                    f"{item.get('reason', '')}"
                )
        print("verification written to", args.report)
    return 0 if summary["failed"] == 0 else 1


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="really modify archives (default: dry-run)")
    parser.add_argument("--dry-run", action="store_true",
                        help="explicit dry-run (default)")
    parser.add_argument("--archive-dir", default=DEFAULT_ARCHIVE_DIR)
    parser.add_argument("--players-dir", default=DEFAULT_PLAYERS_DIR)
    parser.add_argument("--index", default=DEFAULT_INDEX)
    parser.add_argument("--backup-dir", default=DEFAULT_BACKUP_DIR)
    parser.add_argument("--report", default=DEFAULT_REPORT)
    parser.add_argument("--only", default=None,
                        help="comma-separated archive stems")
    parser.add_argument("--verify", action="store_true",
                        help="verify already-updated archives against the backups")
    parser.add_argument("--force", action="store_true",
                        help="allow hash mismatch and overwrite a different backup")
    parser.add_argument("--no-backup", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    apply_mode = bool(args.apply) and not args.dry_run
    only = {s.strip() for s in args.only.split(",")} if args.only else None
    archives = discover_archives(args.archive_dir)
    if only:
        archives = [(stem, path) for stem, path in archives if stem in only]
    if not archives:
        print("no archives found", file=sys.stderr)
        return 2
    if args.verify:
        return run_verify(archives, args)
    index = load_json(args.index)["entries"]

    items = []
    for stem, path in archives:
        items.append(plan_one(stem, path, index.get(stem), args.players_dir))

    counts = {}
    for item in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1

    if not args.quiet:
        for item in items:
            if item["status"] in ("would_add", "would_replace", "skip_same"):
                continue
            print(f"{item['stem']:16} {item['status']:14} {item['reason'] or ''}")
        print("summary:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))

    errors = [i for i in items if i["status"] in ("error", "hash_mismatch")]
    if not apply_mode:
        if errors and not args.force:
            return 2
        return 0

    report = {
        "generated_at": now_iso(),
        "archive_dir": os.path.abspath(args.archive_dir),
        "players_dir": os.path.abspath(args.players_dir),
        "index": os.path.abspath(args.index),
        "backup_dir": os.path.abspath(args.backup_dir),
        "results": [],
    }
    failures = 0
    for item in items:
        result = {
            "stem": item["stem"],
            "archive": item["archive"],
            "old_archive_sha256": item["current_archive_sha256"],
            "players_sha256": item["players_sha256"],
            "players_bytes": item["players_bytes"],
        }
        if item["status"] == "skip_same":
            result["status"] = "unchanged"
            report["results"].append(result)
            continue
        if item["status"] not in ("would_add", "would_replace"):
            result["status"] = "skipped"
            result["reason"] = item["reason"]
            report["results"].append(result)
            failures += 1
            continue
        try:
            update = update_archive(
                item["archive_path"], item["players_path"],
                item["expected_archive_sha256"], args.backup_dir,
                item["players_sha256"], force=args.force,
                no_backup=args.no_backup,
            )
            result.update(update)
            result["new_size"] = os.path.getsize(item["archive_path"])
        except Exception as exc:  # keep going, report the failure
            result["status"] = "failed"
            result["reason"] = str(exc)
            failures += 1
        report["results"].append(result)
    report["summary"] = {
        "total": len(items),
        "applied": sum(1 for r in report["results"] if r["status"] == "applied"),
        "unchanged": sum(1 for r in report["results"] if r["status"] == "unchanged"),
        "skipped": sum(1 for r in report["results"] if r["status"] == "skipped"),
        "failed": sum(1 for r in report["results"] if r["status"] == "failed"),
    }
    write_json(args.report, report)
    if not args.quiet:
        print("apply summary:", report["summary"])
        print("report:", args.report)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

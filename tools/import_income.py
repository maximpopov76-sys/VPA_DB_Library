#!/usr/bin/env python3
"""Import user-provided VPA bases from INCOME_DB into the library.

Scans INCOME_DB for .7z/.zip/.rar files, validates/normalizes them, moves
accepted archives into vpa_db_top_bases, rebuilds data/bases.json and
data/reports.json, and adds players.txt to newly imported archives.

Usage:
  python3 tools/import_income.py
  python3 tools/import_income.py --dry-run
  python3 tools/import_income.py --income-dir /path/INCOME_DB
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT_DEFAULT = os.path.dirname(MODULE_DIR)
if MODULE_DIR not in sys.path:
    sys.path.insert(0, MODULE_DIR)

try:
    from archive_inventory import try_decode
except Exception:  # pragma: no cover
    try_decode = None

SUPPORTED_EXTS = {".7z", ".zip", ".rar"}
VPA_DB_RE = re.compile(r"(?i)(?:^|/)vpa\d+(?:_[A-Za-z0-9]+)?\.db$")
TEXT_EXTS = {
    ".txt", ".r1", ".r2", ".r3", ".r4", ".r5", ".r6", ".r7", ".r8", ".r9", ".r10", ".r11",
    ".diz", ".bbs", ".ion", ".log", ".cfg", ".ini", ".msg", ".nm", ".cap", ".rst",
    ".dat", ".csv", ".md", ".html", ".htm",
}
REPORT_NAME_RE = re.compile(r"(?i)(^|/)(otchet|!otchet|0tchet|report|readme|file_id\.diz|players\.txt)([^/]*)$")


def now_iso() -> str:
    return _dt.datetime.now().replace(microsecond=0).isoformat()


def log(msg: str, *, quiet: bool = False) -> None:
    if not quiet:
        print(msg, flush=True)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_7z() -> str:
    for name in ("7z", "7zz", "7za", "7z.exe"):
        p = shutil.which(name)
        if p:
            return p
    return "7z"


def run(cmd, *, cwd=None, timeout=300):
    return subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace", timeout=timeout)


def atomic_copy(src: str, dst: str) -> None:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(dst))
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def atomic_write_json(path: str, payload) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path), suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_json(path: str):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def is_hidden(path: Path) -> bool:
    return path.name.startswith(".")


def list_income_files(income_dir: str):
    p = Path(income_dir)
    if not p.is_dir():
        return []
    items = []
    for child in sorted(p.iterdir(), key=lambda x: x.name.casefold()):
        if not child.is_file() or is_hidden(child):
            continue
        if child.suffix.lower() not in SUPPORTED_EXTS:
            continue
        items.append(child)
    return items


def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def move_to_dir(src: str, dst_dir: str) -> str:
    ensure_dir(dst_dir)
    base = os.path.basename(src)
    dst = os.path.join(dst_dir, base)
    if os.path.exists(dst):
        stem, ext = os.path.splitext(base)
        i = 2
        while os.path.exists(dst):
            dst = os.path.join(dst_dir, f"{stem}__{i}{ext}")
            i += 1
    shutil.move(src, dst)
    return dst


def copy_to_dir(src: str, dst_dir: str) -> str:
    ensure_dir(dst_dir)
    base = os.path.basename(src)
    dst = os.path.join(dst_dir, base)
    if os.path.exists(dst):
        stem, ext = os.path.splitext(base)
        i = 2
        while os.path.exists(dst):
            dst = os.path.join(dst_dir, f"{stem}__{i}{ext}")
            i += 1
    shutil.copy2(src, dst)
    return dst


def write_error_sidecar(original_name: str, failed_dir: str, message: str) -> None:
    ensure_dir(failed_dir)
    side = os.path.join(failed_dir, original_name + ".error.txt")
    with open(side, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(message.rstrip() + "\n")


def list_archive_members(seven_zip: str, archive: str):
    proc = run([seven_zip, "l", "-slt", "-ba", "--", archive], timeout=300)
    if proc.returncode != 0:
        raise RuntimeError((proc.stdout or "").strip()[-2000:] or "7z l failed")
    members = []
    cur = {}
    for line in proc.stdout.splitlines():
        if not line.strip():
            if cur.get("Path"):
                members.append(cur)
            cur = {}
            continue
        if " = " in line:
            k, v = line.split(" = ", 1)
            cur[k.strip()] = v
    if cur.get("Path"):
        members.append(cur)
    out = []
    for m in members:
        if m.get("Folder") == "+":
            continue
        path = (m.get("Path") or "").replace("\\", "/")
        if not path:
            continue
        try:
            size = int(m.get("Size") or 0)
        except ValueError:
            size = 0
        out.append({"path": path, "size": size})
    return out


def test_archive(seven_zip: str, archive: str) -> tuple[bool, str]:
    proc = run([seven_zip, "t", "--", archive], timeout=300)
    return proc.returncode == 0, (proc.stdout or "").strip()[-2000:]


def extract_archive(seven_zip: str, archive: str, dest: str) -> None:
    ensure_dir(dest)
    proc = run([seven_zip, "x", "-y", f"-o{dest}", "--", archive], timeout=600)
    if proc.returncode != 0:
        raise RuntimeError((proc.stdout or "").strip()[-2000:] or "7z x failed")


def create_7z(seven_zip: str, archive: str, source_dir: str) -> None:
    if os.path.exists(archive):
        os.unlink(archive)
    proc = run([seven_zip, "a", "-t7z", "-mx=6", archive, "."], cwd=source_dir, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError((proc.stdout or "").strip()[-2000:] or "7z a failed")


BINARY_EXTS = {
    ".db", ".exe", ".dll", ".bin", ".com", ".obj", ".lib", ".ico", ".bmp", ".png", ".jpg",
    ".jpeg", ".gif", ".zip", ".rar", ".7z", ".arj", ".lzh", ".gz", ".tar", ".wav", ".mp3",
    ".fnt", ".fon", ".ovl", ".sys", ".drv",
}

def is_probably_text(path: str, data: bytes) -> bool:
    name = os.path.basename(path).lower()
    ext = os.path.splitext(name)[1].lower()
    if ext in BINARY_EXTS:
        return False
    sample = data[:8192]
    if b"\x00" in sample:
        return False
    if name in {"files.bbs", "descript.ion", "players.txt"}:
        return True
    if ext in TEXT_EXTS:
        # still require text-like content
        if not sample:
            return True
        printable = sum(1 for b in sample if 32 <= b <= 126 or b in (9, 10, 13) or b >= 128)
        return printable / len(sample) > 0.70
    if REPORT_NAME_RE.search(path.replace("\\", "/")):
        if not sample:
            return False
        printable = sum(1 for b in sample if 32 <= b <= 126 or b in (9, 10, 13) or b >= 128)
        return printable / len(sample) > 0.70
    if not sample:
        return False
    # unknown extension: only if very text-like
    printable = sum(1 for b in sample if 32 <= b <= 126 or b in (9, 10, 13) or b >= 128)
    return printable / len(sample) > 0.85


def _cyr_score(text: str) -> float:
    if not text:
        return 0.0
    # common Russian letters/space/punct are good; rare Serbian/Macedonian letters from cp866->cp1251 mojibake are bad
    good = sum(1 for ch in text if ('а' <= ch.lower() <= 'я') or ch.lower() in 'ё')
    bad = sum(1 for ch in text if ch in "ЂЃ‚ѓ„…†‡€‰Љ‹ЊЌЋЏђ''""•–—˜™љ›њќћџЎўЈҐ¦§Ё©Є«¬®Ї" or ord(ch) < 32 and ch not in '\r\n\t')
    return good - bad * 3


def decode_bytes(data: bytes):
    # returns (text, encoding, needs_recode)
    # UTF-8 first
    try:
        text = data.decode("utf-8")
        # valid utf-8; but could be mojibake text that is valid utf-8. leave as-is.
        return text, "utf-8", False
    except UnicodeDecodeError:
        pass

    candidates = []
    for enc in ("cp866", "cp1251", "koi8-r"):
        try:
            t = data.decode(enc)
        except UnicodeDecodeError:
            continue
        candidates.append((enc, t, _cyr_score(t)))
    if candidates:
        candidates.sort(key=lambda x: x[2], reverse=True)
        enc, text, _ = candidates[0]
        return text, enc, True

    if try_decode is not None:
        try:
            text, enc, _conf = try_decode(data)
            if text is not None:
                return text, enc, enc != "utf-8"
        except Exception:
            pass

    for enc in ("latin-1",):
        try:
            return data.decode(enc), enc, True
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-replace", True


def normalize_tree_texts(root: str) -> tuple[bool, list[str]]:
    """Return (changed, notes)."""
    changed = False
    notes = []
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace("\\", "/")
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            if not data:
                continue
            if not is_probably_text(rel, data):
                continue
            try:
                text, enc, needs = decode_bytes(data)
            except Exception:
                continue
            # also normalize mojibake-ish? try_decode already does.
            if needs or enc != "utf-8":
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(text)
                changed = True
                notes.append(f"{rel}: {enc} -> utf-8")
    return changed, notes


def archive_has_vpa_db(members) -> bool:
    for m in members:
        name = os.path.basename(m["path"])
        if re.match(r"(?i)^vpa\d+(?:_[A-Za-z0-9]+)?\.db$", name):
            return True
    return False


def archive_has_text_report(members) -> bool:
    for m in members:
        p = m["path"]
        name = os.path.basename(p)
        if name.lower() == "players.txt":
            return True
        if REPORT_NAME_RE.search(p.replace("\\", "/")):
            # exclude obvious binaries by extension
            ext = os.path.splitext(name)[1].lower()
            if ext in {".db", ".exe", ".dll", ".bin"}:
                continue
            return True
        # any plain text-like extension
        ext = os.path.splitext(name)[1].lower()
        if ext in {".txt", ".msg", ".r1", ".r2", ".r3", ".r4", ".r5", ".r6", ".r7", ".r8", ".r9", ".r10", ".r11"}:
            return True
    return False


def normalize_source_to_7z(seven_zip: str, src: Path, work_dir: str, *, quiet=False) -> tuple[str, list[str]]:
    """Return (path_to_normalized_7z, notes)."""
    notes = []
    ext = src.suffix.lower()
    if ext == ".7z":
        # inspect for non-utf8 texts; if any need recode, repack
        extract_dir = os.path.join(work_dir, "extract")
        extract_archive(seven_zip, str(src), extract_dir)
        changed, change_notes = normalize_tree_texts(extract_dir)
        if not changed:
            # no recoding needed, use original as-is
            return str(src), ["UTF-8/бинарные тексты: перекодирование не требуется"]
        notes.extend(change_notes[:20])
        if len(change_notes) > 20:
            notes.append(f"... и ещё {len(change_notes) - 20} файлов")
        out = os.path.join(work_dir, src.stem + ".7z")
        create_7z(seven_zip, out, extract_dir)
        ok, msg = test_archive(seven_zip, out)
        if not ok:
            raise RuntimeError(f"перепакованный архив не прошёл 7z t: {msg}")
        notes.append("архив перепакован в UTF-8")
        return out, notes
    else:
        # zip/rar: extract, normalize texts, pack to 7z
        extract_dir = os.path.join(work_dir, "extract")
        extract_archive(seven_zip, str(src), extract_dir)
        changed, change_notes = normalize_tree_texts(extract_dir)
        notes.append(f"исходный формат {ext} распакован")
        if changed:
            notes.extend(change_notes[:20])
            if len(change_notes) > 20:
                notes.append(f"... и ещё {len(change_notes) - 20} файлов")
            notes.append("тексты нормализованы в UTF-8")
        else:
            notes.append("текстовые файлы уже UTF-8/бинарные")
        out = os.path.join(work_dir, src.stem + ".7z")
        create_7z(seven_zip, out, extract_dir)
        ok, msg = test_archive(seven_zip, out)
        if not ok:
            raise RuntimeError(f"созданный .7z не прошёл 7z t: {msg}")
        return out, notes


def unique_stem(stem: str, existing_stems: set[str], archives_dir: str) -> str:
    base = stem
    candidate = base
    i = 2
    while candidate.lower() in {s.lower() for s in existing_stems} or os.path.exists(os.path.join(archives_dir, candidate + ".7z")):
        candidate = f"{base}_{i}"
        i += 1
    return candidate


def backup_data_files(project_root: str, state_dir: str) -> dict:
    backup_dir = os.path.join(state_dir, "backup_data")
    ensure_dir(backup_dir)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    result = {"dir": backup_dir, "files": {}}
    for name in ("bases.json", "reports.json"):
        src = os.path.join(project_root, "data", name)
        if os.path.exists(src):
            dst = os.path.join(backup_dir, f"{stamp}_{name}")
            shutil.copy2(src, dst)
            result["files"][name] = dst
    # also keep latest pointers
    for name in ("bases.json", "reports.json"):
        src = os.path.join(project_root, "data", name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(backup_dir, f"latest_{name}"))
    return result


def restore_data_files(backup: dict, project_root: str) -> None:
    for name, src in (backup.get("files") or {}).items():
        if src and os.path.exists(src):
            atomic_copy(src, os.path.join(project_root, "data", name))


def snapshot_hashes(archives_dir: str) -> dict[str, str]:
    out = {}
    if not os.path.isdir(archives_dir):
        return out
    for name in os.listdir(archives_dir):
        if name.lower().endswith(".7z"):
            path = os.path.join(archives_dir, name)
            if os.path.isfile(path):
                out[name] = sha256_file(path)
    return out


def build_existing_sha_map(archives_dir: str) -> dict[str, str]:
    """sha256 -> archive filename"""
    out = {}
    for name, digest in snapshot_hashes(archives_dir).items():
        out[digest] = name
    return out


def load_last_report(state_dir: str) -> dict | None:
    path = os.path.join(state_dir, "last_import.json")
    if not os.path.exists(path):
        return None
    try:
        return load_json(path)
    except Exception:
        return None


def save_last_report(state_dir: str, report: dict) -> None:
    ensure_dir(state_dir)
    atomic_write_json(os.path.join(state_dir, "last_import.json"), report)


def run_cmd_logged(cmd, *, cwd=None, timeout=1800, quiet=False, label=None):
    if label:
        log(label, quiet=quiet)
    proc = run(cmd, cwd=cwd, timeout=timeout)
    out = (proc.stdout or "").strip()
    if not quiet and out:
        # print tail for long outputs
        lines = out.splitlines()
        tail = lines[-30:] if len(lines) > 30 else lines
        for line in tail:
            print("  " + line, flush=True)
    if proc.returncode != 0:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{out[-4000:]}")
    return out


def post_fix_changed_archives(project_root: str, state_dir: str, changed_stems: list[str], *, quiet=False) -> None:
    if not changed_stems:
        return
    bases_path = os.path.join(project_root, "data", "bases.json")
    index_path = os.path.join(state_dir, "build", "players_index.json")
    archives_dir = os.path.join(project_root, "vpa_db_top_bases")
    bases_doc = load_json(bases_path)
    index_doc = load_json(index_path) if os.path.exists(index_path) else {"entries": {}}
    entries = index_doc.setdefault("entries", {})
    changed = {s.lower() for s in changed_stems}
    for base in bases_doc.get("bases") or []:
        if str(base.get("id", "")).lower() not in changed:
            continue
        archive = base.get("archive") or (base["id"] + ".7z")
        archive_path = os.path.join(archives_dir, archive)
        if not os.path.isfile(archive_path):
            continue
        digest = sha256_file(archive_path)
        size = os.path.getsize(archive_path)
        base["sha256"] = digest
        base["archive_size"] = size
        # update players.txt report line size if present
        for rep in base.get("reports") or []:
            if os.path.basename(rep.get("source_member") or "") == "players.txt" or rep.get("id") == "players.txt":
                # actual size inside archive is unknown cheaply; keep as-is
                pass
        ent = entries.get(base["id"]) or entries.get(base.get("id"))
        if ent is not None:
            ent["archive_sha256"] = digest
            ent["archive_size"] = size
    atomic_write_json(bases_path, bases_doc)
    atomic_write_json(index_path, index_doc)
    log(f"post-fix: обновлены sha256/size для {len(changed_stems)} архивов", quiet=quiet)


def make_result(state="idle", found=None, added=None, skipped=None, errors=None, started_at=None, finished_at=None, message="", stage=""):
    return {
        "state": state,
        "found": found or [],
        "added": added or [],
        "skipped": skipped or [],
        "errors": errors or [],
        "started_at": started_at,
        "finished_at": finished_at,
        "message": message,
        "stage": stage,
    }


def run_import(project_root=None, income_dir=None, progress=None, *, quiet=False, dry_run=False):
    project_root = os.path.abspath(project_root or PROJECT_ROOT_DEFAULT)
    income_dir = os.path.abspath(income_dir or os.path.join(project_root, "INCOME_DB"))
    archives_dir = os.path.join(project_root, "vpa_db_top_bases")
    state_dir = os.path.join(project_root, "tools", ".state")
    failed_dir = os.path.join(income_dir, "failed")
    processed_dir = os.path.join(income_dir, "processed")
    seven_zip = find_7z()

    started_at = now_iso()
    report = make_result(state="idle", started_at=started_at, stage="scan")
    files = list_income_files(income_dir)
    names = [p.name for p in files]
    report["found"] = names
    if not files:
        report["message"] = "Новых файлов в INCOME_DB нет"
        report["finished_at"] = now_iso()
        save_last_report(state_dir, report)
        return report

    report["state"] = "running"
    report["message"] = f"Найдены новые базы: {', '.join(names)} — добавляю в библиотеку…"
    report["stage"] = "scan"
    if progress:
        progress(dict(report))

    ensure_dir(state_dir)
    added = []
    skipped = []
    errors = []
    new_stems = []
    moved_to_archive = []  # (target_path, original_source_backup) for rollback
    backup = None

    # Snapshot existing archives for "existing 97 not changed" check and duplicate detection
    existing_hashes_before = snapshot_hashes(archives_dir)
    existing_sha_to_name = {digest: name for name, digest in existing_hashes_before.items()}
    existing_stems = {os.path.splitext(name)[0] for name in existing_hashes_before}

    for src in files:
        item_stage = f"file:{src.name}"
        report["stage"] = item_stage
        report["message"] = f"Обработка {src.name}…"
        if progress:
            progress(dict(report))
        log(f"[income] файл: {src.name}", quiet=quiet)
        src_original = str(src)
        work = tempfile.mkdtemp(prefix="vpa-income-", dir=os.environ.get("TMPDIR") or tempfile.gettempdir())
        try:
            ok, msg = test_archive(seven_zip, src_original)
            if not ok:
                err = f"архив повреждён или не читается 7z: {msg[:500]}"
                errors.append({"file": src.name, "error": err})
                if not dry_run:
                    moved = move_to_dir(src_original, failed_dir)
                    write_error_sidecar(os.path.basename(moved), failed_dir, err)
                log(f"[income] ОШИБКА {src.name}: {err}", quiet=quiet)
                continue

            members = list_archive_members(seven_zip, src_original)
            if not members:
                err = "архив пустой"
                errors.append({"file": src.name, "error": err})
                if not dry_run:
                    moved = move_to_dir(src_original, failed_dir)
                    write_error_sidecar(os.path.basename(moved), failed_dir, err)
                continue
            if not archive_has_vpa_db(members) and not archive_has_text_report(members):
                err = "в архиве нет VPA*.DB и текстовых отчётов"
                errors.append({"file": src.name, "error": err})
                if not dry_run:
                    moved = move_to_dir(src_original, failed_dir)
                    write_error_sidecar(os.path.basename(moved), failed_dir, err)
                continue

            normalized_7z, notes = normalize_source_to_7z(seven_zip, src, work, quiet=quiet)
            ok, msg = test_archive(seven_zip, normalized_7z)
            if not ok:
                err = f"нормализованный архив не прошёл 7z t: {msg[:500]}"
                errors.append({"file": src.name, "error": err})
                if not dry_run:
                    moved = move_to_dir(src_original, failed_dir)
                    write_error_sidecar(os.path.basename(moved), failed_dir, err)
                continue

            digest = sha256_file(normalized_7z)
            if digest in existing_sha_to_name:
                reason = f"дубликат существующего архива {existing_sha_to_name[digest]}"
                skipped.append({"file": src.name, "reason": reason, "sha256": digest})
                log(f"[income] пропуск {src.name}: {reason}", quiet=quiet)
                if not dry_run:
                    move_to_dir(src_original, processed_dir)
                continue

            # also duplicate among newly added in this run
            if digest in {a["sha256"] for a in added}:
                reason = "дубликат другого файла из этой же партии"
                skipped.append({"file": src.name, "reason": reason, "sha256": digest})
                if not dry_run:
                    move_to_dir(src_original, processed_dir)
                continue

            stem = src.stem
            target_stem = unique_stem(stem, existing_stems | {a["stem"] for a in added}, archives_dir)
            if target_stem != stem:
                notes.append(f"имя скорректировано: {stem} -> {target_stem}")
            archive_name = target_stem + ".7z"
            target_path = os.path.join(archives_dir, archive_name)

            if dry_run:
                added.append({
                    "stem": target_stem, "id": target_stem, "archive": archive_name,
                    "title": target_stem, "source_file": src.name,
                    "sha256": digest, "notes": notes,
                })
                existing_sha_to_name[digest] = archive_name
                log(f"[income] dry-run: будет добавлен {src.name} -> {archive_name}", quiet=quiet)
                continue

            # place archive into library
            atomic_copy(normalized_7z, target_path)
            ok, msg = test_archive(seven_zip, target_path)
            if not ok:
                try:
                    os.unlink(target_path)
                except OSError:
                    pass
                err = f"скопированный архив не прошёл 7z t: {msg[:500]}"
                errors.append({"file": src.name, "error": err})
                moved = move_to_dir(src_original, failed_dir)
                write_error_sidecar(os.path.basename(moved), failed_dir, err)
                continue

            # remove source from INCOME_DB
            if os.path.abspath(normalized_7z) == os.path.abspath(src_original):
                # original .7z was already good; it was copied? no - we copied. move original out.
                # actually we should move src into archive location atomically; but we already copied.
                # remove original from INCOME_DB
                try:
                    os.unlink(src_original)
                except OSError:
                    pass
            else:
                # source was zip/rar or recoded 7z: move original to processed
                try:
                    move_to_dir(src_original, processed_dir)
                except Exception:
                    # if already gone, ignore
                    if os.path.exists(src_original):
                        raise

            added.append({
                "stem": target_stem,
                "id": target_stem,
                "archive": archive_name,
                "title": target_stem,
                "source_file": src.name,
                "sha256": digest,
                "archive_size": os.path.getsize(target_path),
                "notes": notes,
            })
            moved_to_archive.append(target_path)
            new_stems.append(target_stem)
            existing_sha_to_name[digest] = archive_name
            log(f"[income] добавлен архив: {src.name} -> {archive_name}", quiet=quiet)
        except Exception as exc:
            err = f"{exc}"
            errors.append({"file": src.name, "error": err})
            tb = traceback.format_exc(limit=5)
            log(f"[income] ОШИБКА {src.name}: {err}", quiet=quiet)
            if not dry_run:
                try:
                    if os.path.exists(src_original):
                        moved = move_to_dir(src_original, failed_dir)
                        write_error_sidecar(os.path.basename(moved), failed_dir, err + "\n" + tb)
                except Exception:
                    pass
        finally:
            shutil.rmtree(work, ignore_errors=True)

    report["added"] = added
    report["skipped"] = skipped
    report["errors"] = errors

    if dry_run:
        report["state"] = "done"
        report["stage"] = "dry-run"
        report["finished_at"] = now_iso()
        report["message"] = f"Dry-run: добавлено {len(added)}, пропущено {len(skipped)}, ошибок {len(errors)}"
        save_last_report(state_dir, report)
        return report

    # If nothing new was added, finish.
    if not new_stems:
        report["state"] = "done" if not errors else "done"
        report["stage"] = "done"
        report["finished_at"] = now_iso()
        report["message"] = f"Новых баз не добавлено. Пропущено: {len(skipped)}, ошибок: {len(errors)}."
        if progress:
            progress(dict(report))
        save_last_report(state_dir, report)
        return report

    # Run pipeline for new archives
    pipeline_ok = False
    try:
        report["stage"] = "backup"
        report["message"] = f"Найдены новые базы: {', '.join(names)} — обновляю каталог…"
        if progress:
            progress(dict(report))
        backup = backup_data_files(project_root, state_dir)

        # 1) inventory
        report["stage"] = "inventory"
        report["message"] = "Сканирую архивы (inventory)…"
        if progress:
            progress(dict(report))
        inv_out = os.path.join(state_dir, "analysis", "archives")
        inv_tmp = os.path.join(tempfile.gettempdir(), "vpa_income_inventory")
        ensure_dir(inv_out)
        cmd = [sys.executable, os.path.join(project_root, "tools", "archive_inventory.py"),
               "--archives-dir", archives_dir,
               "--out-dir", inv_out,
               "--tmp-dir", inv_tmp]
        # Optimization: if there are many existing archives and we have cached inventory, update only new ones.
        cached_inv = os.path.join(inv_out, "archive_inventory.json")
        if os.path.exists(cached_inv) and len(new_stems) < max(1, len(existing_hashes_before)):
            # rescan only new stems and merge? archive_inventory supports --only but writes full output for those only.
            # safest: scan only new stems into temp out then merge into cached inventory.
            tmp_out = os.path.join(state_dir, "analysis", "archives_tmp")
            if os.path.isdir(tmp_out):
                shutil.rmtree(tmp_out, ignore_errors=True)
            ensure_dir(tmp_out)
            cmd_only = cmd + ["--only", ",".join(new_stems), "--out-dir", tmp_out]
            run_cmd_logged(cmd_only, cwd=project_root, timeout=3600, quiet=quiet,
                           label=f"[income] inventory (только новые: {', '.join(new_stems)})")
            # merge
            old = load_json(cached_inv)
            new = load_json(os.path.join(tmp_out, "archive_inventory.json"))
            old.setdefault("archives", {}).update(new.get("archives") or {})
            # also copy decoded_text
            new_dec = os.path.join(tmp_out, "decoded_text")
            old_dec = os.path.join(inv_out, "decoded_text")
            if os.path.isdir(new_dec):
                for stem in os.listdir(new_dec):
                    srcd = os.path.join(new_dec, stem)
                    dstd = os.path.join(old_dec, stem)
                    if os.path.isdir(srcd):
                        if os.path.exists(dstd):
                            shutil.rmtree(dstd)
                        shutil.copytree(srcd, dstd)
            old["generated_at"] = now_iso()
            # keep notes/other top-level fields; update count-ish info not critical
            atomic_write_json(cached_inv, old)
            shutil.rmtree(tmp_out, ignore_errors=True)
        else:
            run_cmd_logged(cmd, cwd=project_root, timeout=7200, quiet=quiet,
                           label=f"[income] inventory (все архивы, {len(existing_hashes_before) + len(new_stems)} шт.)")

        # 2) build_bases
        report["stage"] = "build"
        report["message"] = "Собираю data/bases.json и data/reports.json…"
        if progress:
            progress(dict(report))
        cmd = [sys.executable, os.path.join(project_root, "tools", "build_bases.py"),
               "--check",
               "--project-root", project_root,
               "--state-dir", state_dir,
               "--inventory", os.path.join(state_dir, "analysis", "archives", "archive_inventory.json"),
               "--reports-index", os.path.join(project_root, "tools", "assets", "reports_index.json"),
               "--report-links", os.path.join(project_root, "tools", "assets", "report_links_final.json"),
               "--decoded-dir", os.path.join(state_dir, "analysis", "archives", "decoded_text"),
               "--archives-dir", archives_dir,
               "--out-bases", os.path.join(project_root, "data", "bases.json"),
               "--out-reports", os.path.join(project_root, "data", "reports.json"),
               "--out-players-dir", os.path.join(state_dir, "build", "players_txt"),
               "--out-index", os.path.join(state_dir, "build", "players_index.json"),
               "--out-audit", os.path.join(state_dir, "build", "players_audit.json"),
               "--out-report-md", os.path.join(state_dir, "build", "PLAYERS_REPORT.md"),
               "--db", os.path.join(project_root, "VGAP_Rlist_db", "rlist.db"),
               ]
        run_cmd_logged(cmd, cwd=project_root, timeout=3600, quiet=quiet, label="[income] build_bases --check")

        # 3) apply players.txt only to new archives
        report["stage"] = "players"
        report["message"] = "Добавляю players.txt в новые архивы…"
        if progress:
            progress(dict(report))
        apply_report = os.path.join(state_dir, "apply_report.json")
        cmd = [sys.executable, os.path.join(project_root, "tools", "apply_players.py"),
               "--apply",
               "--archive-dir", archives_dir,
               "--players-dir", os.path.join(state_dir, "build", "players_txt"),
               "--index", os.path.join(state_dir, "build", "players_index.json"),
               "--backup-dir", os.path.join(state_dir, "backups_players"),
               "--report", apply_report,
               "--only", ",".join(new_stems)]
        run_cmd_logged(cmd, cwd=project_root, timeout=1800, quiet=quiet,
                       label=f"[income] apply_players --only {','.join(new_stems)}")

        # Post-fix sha256/size for changed archives
        report["stage"] = "postfix"
        if progress:
            progress(dict(report))
        post_fix_changed_archives(project_root, state_dir, new_stems, quiet=quiet)

        # Verify existing 97 archives unchanged (by hash)
        after_hashes = snapshot_hashes(archives_dir)
        changed_existing = []
        for name, digest in existing_hashes_before.items():
            if name not in after_hashes:
                changed_existing.append(f"{name}: missing")
            elif after_hashes[name] != digest:
                changed_existing.append(f"{name}: hash changed")
        # changed_existing should be empty (we only touched new stems)
        for stem in new_stems:
            # remove from changed_existing if any (shouldn't be)
            pass
        if changed_existing:
            raise RuntimeError("существующие архивы изменились: " + "; ".join(changed_existing[:10]))

        # Enrich added entries with info from built bases.json
        try:
            bases_doc = load_json(os.path.join(project_root, "data", "bases.json"))
            by_id = {b.get("id"): b for b in bases_doc.get("bases") or []}
            for item in added:
                b = by_id.get(item["stem"])
                if b:
                    item["title"] = b.get("title") or item["title"]
                    item["players_count"] = b.get("players_count")
                    item["reports_count"] = len(b.get("reports") or [])
                    item["has_players"] = b.get("has_players")
        except Exception:
            pass

        pipeline_ok = True
    except Exception as exc:
        err = str(exc)
        tb = traceback.format_exc(limit=8)
        log(f"[income] ОШИБКА пайплайна: {err}", quiet=quiet)
        log(tb, quiet=quiet)
        # rollback data
        if backup:
            try:
                restore_data_files(backup, project_root)
                log("[income] data/bases.json и data/reports.json восстановлены из backup", quiet=quiet)
            except Exception as restore_exc:
                log(f"[income] не удалось восстановить backup: {restore_exc}", quiet=quiet)
        # move newly added archives back to INCOME_DB so files are not lost
        for target_path in moved_to_archive:
            try:
                if os.path.exists(target_path):
                    name = os.path.basename(target_path)
                    dest = os.path.join(income_dir, name)
                    if os.path.exists(dest):
                        stem, ext = os.path.splitext(name)
                        dest = os.path.join(income_dir, f"{stem}_returned{ext}")
                    shutil.move(target_path, dest)
                    log(f"[income] возвращён в INCOME_DB: {os.path.basename(dest)}", quiet=quiet)
            except Exception as move_exc:
                log(f"[income] не удалось вернуть {target_path}: {move_exc}", quiet=quiet)
        errors.append({"file": "(pipeline)", "error": err})
        report["state"] = "error"
        report["stage"] = "error"
        report["finished_at"] = now_iso()
        report["message"] = f"Ошибка импорта: {err}"
        report["errors"] = errors
        report["added"] = []  # not committed
        if progress:
            progress(dict(report))
        save_last_report(state_dir, report)
        return report

    # success
    report["state"] = "done"
    report["stage"] = "done"
    report["finished_at"] = now_iso()
    report["added"] = added
    report["skipped"] = skipped
    report["errors"] = errors
    report["message"] = f"Импорт завершён: добавлено {len(added)}, пропущено {len(skipped)}, ошибок {len(errors)}."
    if progress:
        progress(dict(report))
    save_last_report(state_dir, report)
    log(f"[income] {report['message']}", quiet=quiet)
    return report


def build_parser():
    p = argparse.ArgumentParser(description="Import VPA bases from INCOME_DB")
    p.add_argument("--project-root", default=PROJECT_ROOT_DEFAULT,
                   help="Project root (default: parent of tools/)")
    p.add_argument("--income-dir", default=None,
                   help="INCOME_DB directory (default: <project-root>/INCOME_DB)")
    p.add_argument("--dry-run", "--no-apply", action="store_true", dest="dry_run",
                   help="Scan and validate only; do not move files or rebuild data")
    p.add_argument("--quiet", action="store_true", help="Less output")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        report = run_import(
            project_root=args.project_root,
            income_dir=args.income_dir,
            progress=None,
            quiet=args.quiet,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 1
    # print summary
    if not args.quiet:
        print("")
        print("=== IMPORT REPORT ===")
        print(f"state:   {report.get('state')}")
        print(f"message: {report.get('message')}")
        print(f"found:   {len(report.get('found') or [])}")
        for name in report.get('found') or []:
            print(f"  - {name}")
        print(f"added:   {len(report.get('added') or [])}")
        for item in report.get('added') or []:
            print(f"  + {item.get('archive')} (from {item.get('source_file')}) players={item.get('players_count')} reports={item.get('reports_count')}")
        print(f"skipped: {len(report.get('skipped') or [])}")
        for item in report.get('skipped') or []:
            print(f"  ~ {item.get('file')}: {item.get('reason')}")
        print(f"errors:  {len(report.get('errors') or [])}")
        for item in report.get('errors') or []:
            print(f"  ! {item.get('file')}: {item.get('error')}")
    if report.get("state") == "error":
        return 1
    if report.get("errors") and report.get("state") != "idle":
        # per-file errors but overall completed
        return 1 if not report.get("added") and not report.get("skipped") else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inventory the VPA archive collection in ``vpa_db_top_bases``.

What it does
------------
* extracts every ``*.7z`` into a temporary directory (one archive at a time,
  so the 1 GB tmpfs is not exhausted), recursively unpacking nested archives
  (``GAME74.7z -> GAME7/PLAYER.7z`` etc.);
* classifies every extracted file as text / binary and detects the encoding of
  text files (UTF-8, CP866, CP1251, UTF-16 with BOM), converting old encodings
  to UTF-8 for analysis;
* saves UTF-8 copies of report / game-note texts under
  ``analysis/archives/decoded_text/<archive_stem>/<relative_path>.txt``
  (binary VPA*.DB bases and technical config/data files are not saved);
* parses ``FILES.BBS`` and ``DESCRIPT.ION`` (race codes, nicks, free text,
  expansion of the abbreviations from the FILES.BBS header);
* extracts player / race candidates from internal reports (``players``,
  ``otchet``, ``!otchet``, ``REPORT``, ``0TCHET.*``, README, FILE_ID.DIZ,
  turn files, participants tables, FidoNet headers, ``@RealName`` ...);
  every candidate carries source_file, line, evidence fragment, evidence_type
  and confidence;
* inspects binary VPA*.DB strings for known player names (best effort);
* writes ``analysis/archives/archive_inventory.json`` and
  ``analysis/archives/REPORT_ARCHIVES.md``.

The source ``.7z`` files are never modified.  ``players.txt`` is *not* created
here - that is the next stage.

Usage
-----
    python3 tools/archive_inventory.py --archives-dir vpa_db_top_bases --out-dir tools/.state/analysis/archives
    python3 tools/archive_inventory.py --only G04P01,glist_9 --keep-tmp

Requirements: Python 3.10+, ``7z`` (and optionally ``unrar`` / ``arj`` for
nested archives of those types).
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
import tempfile
from collections import Counter, OrderedDict, defaultdict
from datetime import datetime
from pathlib import Path

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ARCHIVES = ROOT / "vpa_db_top_bases"
DEFAULT_OUT = ROOT / "tools" / ".state" / "analysis" / "archives"
DEFAULT_TMP = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()) / "vpa_archives_inventory"

SEVEN_Z = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za") or "7z"
UNRAR = shutil.which("unrar")
ARJ = shutil.which("arj")

MAX_NESTED_DEPTH = 6
MAX_TEXT_READ = 16 * 1024 * 1024      # do not decode files bigger than 16 MB
MAX_SAVE_TEXT = 4 * 1024 * 1024       # do not save decoded texts bigger than 4 MB
MAX_DB_STRINGS = 4000                # per archive, for binary string inspection

RACE_EN = {
    1: "Federation", 2: "Lizard", 3: "Bird Man", 4: "Fascist",
    5: "Privateer", 6: "Cyborg", 7: "Crystalline", 8: "Empire",
    9: "Robotic", 10: "Rebel", 11: "Colonial",
}
RACE_RU = {
    1: "Федерация", 2: "Ящеры", 3: "Птицы", 4: "Фашисты",
    5: "Пираты", 6: "Киборги", 7: "Кристалл", 8: "Империя",
    9: "Роботы", 10: "Ребелы", 11: "Колонисты",
}
# Short names used by RACE.NM files (classic order 1..11).
RACE_NM_ALIASES = {
    1: ("federation", "fed"),
    2: ("lizard", "lizards"),
    3: ("birdman", "bird man", "birdmen"),
    4: ("reich", "fascist", "fascists"),
    5: ("pirates", "privateer", "privateers", "orion"),
    6: ("borg", "cyborg"),
    7: ("crystalline", "crystal"),
    8: ("imperial", "empire", "evil empire"),
    9: ("droid", "droids", "robotic", "robots"),
    10: ("rebel", "rebels"),
    11: ("colonies", "colonial", "colony"),
}

# Race words as they appear in Russian/English reports and notes.
RACE_WORD_SPECS = [
    (8, r"evil\s+empire"),
    (3, r"bird\s*man|birdman|birdmen|birds?"),
    (11, r"lost\s+colonies|colonial\w*|colonies"),
    (2, r"lizards?|ящер\w*|лизард\w*"),
    (3, r"бирд\w*|птиц\w*"),
    (4, r"fascists?|reich|фаш(?:ист\w*|изм\w*)?|рейх\w*"),
    (5, r"privateers?|orions?|пират\w*|приватир\w*"),
    (6, r"cyborgs?|borg|киборг\w*|киберг\w*|киб(?:а|у|ом|е)"),
    (7, r"crystall?\w*|кристал\w*"),
    (8, r"evil|empire|импер(?:ия|ии|ию|ией|ец|ца|цу|цем|ский|ского|ские|ских)?"),
    (9, r"robotic\w*|robots?|droids?|робот\w*|дроид\w*"),
    (10, r"rebels?|ребел\w*"),
    (1, r"federation|fed|федерац\w*|федерат\w*|фед(?:ов|а|у|ом|е|ы)?"),
]


def _race_word_regex() -> re.Pattern:
    by_code: "OrderedDict[int, list[str]]" = OrderedDict()
    for code, pat in RACE_WORD_SPECS:
        by_code.setdefault(code, []).append(pat)
    parts = []
    for code, pats in by_code.items():
        parts.append("(?P<r%d>%s)" % (code, "|".join(pats)))
    body = "|".join(parts)
    return re.compile(r"(?<![0-9A-Za-zА-Яа-яЁё])(?:%s)(?![0-9A-Za-zА-Яа-яЁё])" % body,
                      re.IGNORECASE | re.UNICODE)


RACE_WORD_RE = _race_word_regex()
RACE_CODES_IN_WORD_RE = sorted(int(m.group(1))
                               for m in (re.match(r"r(\d+)", g)
                                         for g in RACE_WORD_RE.groupindex))


def race_from_text(text: str) -> list[dict]:
    """Return all race mentions in *text*: {race_code, word, start, end}."""
    out = []
    for m in RACE_WORD_RE.finditer(text):
        for code in RACE_CODES_IN_WORD_RE:
            if m.group("r%d" % code) is not None:
                out.append({"race_code": code, "word": m.group(0),
                            "start": m.start(), "end": m.end()})
                break
    return out


# Common Russian/English words used to score a decoding.
CYR_LOWER = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюя")
COMMON_RU = {
    "и", "в", "на", "не", "что", "это", "за", "по", "с", "я", "он", "как", "а",
    "то", "же", "бы", "из", "у", "к", "о", "от", "до", "для", "или", "но", "да",
    "нет", "мы", "вы", "они", "мой", "его", "её", "их", "был", "была", "были",
    "игра", "игры", "игрок", "игроки", "партия", "партии", "ход", "ходы", "раса",
    "расы", "отчет", "отчёт", "письмо", "привет", "все", "всё", "так", "только",
    "меня", "мне", "тебя", "если", "когда", "где", "кто", "чем", "при", "про",
    "над", "под", "без", "через", "после", "перед", "между", "можно", "надо",
    "есть", "будет", "чтобы", "этого", "этом", "этой", "здравствуйте", "спасибо",
}
COMMON_EN = {
    "the", "and", "to", "of", "in", "is", "it", "for", "on", "with", "as", "at",
    "by", "from", "or", "be", "this", "that", "was", "are", "not", "but", "all",
    "my", "his", "her", "they", "you", "we", "i", "game", "games", "player",
    "players", "race", "turn", "host", "report", "hello", "hi", "planet", "planets",
}
BOX_CHARS = set("─│┌┐└┘├┤┬┴┼═║╔╗╚╝╠╣╦╩╬▀▄█▌▐░▒▓╒╓╕╖╘╙╛╜╞╟╡╢╤╥╧╨╪╫")


def score_decoded(s: str) -> float:
    low = s.lower()
    words = re.findall(r"[a-zа-яё]+", low)
    if not words:
        return 0.0
    ru = sum(1 for w in words if w in COMMON_RU)
    en = sum(1 for w in words if w in COMMON_EN)
    cyr = sum(1 for ch in low if ch in CYR_LOWER)
    box = sum(1 for ch in s if ch in BOX_CHARS)
    repl = s.count("\ufffd")
    junk = sum(1 for ch in s if ord(ch) < 32 and ch not in "\t\r\n\f")
    return ru * 8 + en * 6 + min(cyr, 3000) * 0.05 - box * 0.5 - repl * 4 - junk * 4


def try_decode(data: bytes):
    """Decode bytes trying UTF-8/UTF-16 first, then CP866/CP1251.

    Returns (encoding, text, score) or None.
    """
    if data.startswith(b"\xef\xbb\xbf"):
        try:
            return ("utf-8-sig", data.decode("utf-8-sig"), 1e9)
        except UnicodeDecodeError:
            pass
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return ("utf-16", data.decode("utf-16"), 1e9)
        except UnicodeDecodeError:
            pass
    try:
        return ("utf-8", data.decode("utf-8"), 1e9)
    except UnicodeDecodeError:
        pass
    best = None
    for enc in ("cp866", "cp1251"):
        s = data.decode(enc, errors="replace")
        sc = score_decoded(s)
        if best is None or sc > best[2]:
            best = (enc, s, sc)
    return best


def is_text(data: bytes, decoded) -> bool:
    if not data or decoded is None:
        return False
    sample = data[:200000]
    if b"\x00" in sample:
        return False
    text = decoded[1][:200000]
    if not text:
        return True
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\r\n\t\f")
    ctrl = sum(1 for ch in text if ord(ch) < 32 and ch not in "\r\n\t\f")
    return printable / len(text) > 0.90 and ctrl < len(text) * 0.02


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def name_key(s: str) -> str:
    return norm_space(s).lower().replace("ё", "е")


def clean_name(s: str) -> str:
    s = norm_space(s)
    s = s.strip(" .,;:()[]{}<>\"'«»")
    # drop trailing FidoNet address / e-mail
    s = re.sub(r"\s+\d+:\d+(?:/\d+)*(?:\.\d+)?\s*$", "", s)
    s = re.sub(r"\s*<[^>]*>\s*$", "", s)
    # old CP866/CP1251 texts often use Latin H instead of Cyrillic Н
    s = re.sub(r"\bH(?=[а-яё])", "Н", s)
    s = re.sub(r"\bh(?=[а-яё])", "н", s)
    return s


def stem_of(name: str) -> str:
    return os.path.splitext(os.path.basename(name))[0].lower()


def norm_stem_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 600):
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout)


def race_obj(code):
    if not code:
        return None, None
    return RACE_RU.get(code), RACE_EN.get(code)


# --------------------------------------------------------------------------
# Archive handling
# --------------------------------------------------------------------------

ARCHIVE_EXTS = {
    ".7z", ".rar", ".zip", ".arj", ".lha", ".lzh", ".zoo", ".gz", ".tgz",
    ".tar", ".bz2", ".xz", ".cab",
}


def archive_kind(path: Path):
    ext = path.suffix.lower()
    if ext in ARCHIVE_EXTS:
        return ext
    try:
        head = path.open("rb").read(8)
    except OSError:
        return None
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return ".7z"
    if head.startswith(b"Rar!\x1a\x07"):
        return ".rar"
    if head.startswith(b"PK\x03\x04"):
        return ".zip"
    if head.startswith(b"\x60\xea"):
        return ".arj"
    if head.startswith(b"\x1f\x8b"):
        return ".gz"
    return None


def list_archive(path: Path) -> list[dict]:
    """Return [{path,size,modified,is_dir}] using 7z -slt."""
    try:
        res = run([SEVEN_Z, "l", "-slt", str(path)])
    except Exception:
        return []
    if res.returncode != 0:
        return []
    out = res.stdout.decode("utf-8", "replace")
    entries, cur = [], {}
    for line in out.splitlines():
        if line.startswith("Path = "):
            if cur:
                entries.append(cur)
            cur = {"path": line[7:]}
        elif " = " in line and cur:
            k, v = line.split(" = ", 1)
            cur[k] = v
    if cur:
        entries.append(cur)
    result = []
    for e in entries:
        p = e.get("path", "")
        if not p or p == path.name:
            continue
        if "Size" not in e and "Folder" not in e:
            continue
        result.append({
            "path": p,
            "size": int(e.get("Size", "0") or 0),
            "modified": (e.get("Modified", "") or "")[:19].replace(" ", "T"),
            "is_dir": e.get("Folder") == "+" or e.get("Attributes", "").startswith("D"),
        })
    return result


def extract_archive(path: Path, dest: Path):
    """Extract *path* into *dest*.  Returns (ok, method, error)."""
    dest.mkdir(parents=True, exist_ok=True)
    kind = archive_kind(path) or path.suffix.lower()
    attempts = []
    if SEVEN_Z:
        attempts.append(("7z", [SEVEN_Z, "x", "-y", "-bd", "-o" + str(dest), str(path)], None))
    if kind == ".rar" and UNRAR:
        attempts.append(("unrar", [UNRAR, "x", "-o+", "-idq", str(path), str(dest) + "/"], None))
    if kind == ".arj" and ARJ:
        attempts.append(("arj", [ARJ, "x", "-y", str(path)], dest))
    errors = []
    for method, cmd, cwd in attempts:
        try:
            res = run(cmd, cwd=cwd)
        except Exception as exc:  # timeout etc.
            errors.append("%s: %s" % (method, exc))
            continue
        if res.returncode == 0:
            return True, method, None
        err = (res.stderr or res.stdout).decode("utf-8", "replace").strip().splitlines()
        errors.append("%s: %s" % (method, " | ".join(err[-3:]) if err else "exit %d" % res.returncode))
    return False, None, "; ".join(errors)


def expand_nested(root: Path, depth: int = 0, records: list | None = None,
                  reuse: bool = False) -> list[dict]:
    """Recursively unpack archives inside *root*; returns nested archive records."""
    if records is None:
        records = []
    if depth >= MAX_NESTED_DEPTH:
        return records
    files = sorted(p for p in root.rglob("*") if p.is_file())
    for path in files:
        kind = archive_kind(path)
        if not kind:
            continue
        rel = path.relative_to(root).as_posix()
        dest = path.with_name(path.name + "__extracted")
        if reuse and dest.exists() and any(dest.iterdir()):
            ok, method, err = True, "reused", None
        else:
            if dest.exists():
                shutil.rmtree(dest)
            ok, method, err = extract_archive(path, dest)
        rec = {"path": rel, "kind": kind, "size": path.stat().st_size,
               "dest": dest.relative_to(root).as_posix(), "ok": ok,
               "method": method}
        if err:
            rec["error"] = err
        records.append(rec)
        if ok:
            expand_nested(dest, depth + 1, records, reuse=reuse)
    return records


# --------------------------------------------------------------------------
# Notes: FILES.BBS / DESCRIPT.ION
# --------------------------------------------------------------------------

NOTE_FILENAME_RE = re.compile(
    r"^\s*([^\s].*?\.(?:rar|zip|arj|7z|lha|lzh|zoo|gz|tar))\s+(.*)$", re.IGNORECASE)
RACE_BRACKET_RE = re.compile(r"\[([0-9][0-9,\s\-bB]*)\]")
URL_BRACKET_RE = re.compile(r"\[(?:https?|ftp)://[^\]]*\]", re.IGNORECASE)

HOST_KEYS = {"HHH", "LKKSH", "VVH", "GH"}

STOP_NAME_WORDS = {
    "vs", "win", "lose", "lost", "not", "finished", "game", "games", "host",
    "map", "all", "the", "and", "for", "with", "from", "this", "that", "new",
    "old", "turn", "report", "readme", "rules", "player", "players", "dmb",
    "dmb2", "vpa", "phost", "mi", "ex", "crazy", "hydra", "st", "nd", "rd",
    "игра", "игры", "партия", "партии", "ход", "ходы", "раса", "расы", "место",
    "игрок", "игроки", "заменялся", "замена", "замены", "не", "законченные",
    "закончена", "со", "стороны", "сводная", "база", "базы", "дуэли", "дуэль",
    "карта", "для", "это", "если", "кто", "то", "хочет", "знать", "что",
    "представляет", "себя", "типичная", "на", " PlanetsServer", "планет",
    "планетсервере", "она", "есть", "примечание", "сокращения", "имен",
    "игроков", "супер", "базы", "мои", "партейки", "дуэли", "прочие", "игры",
    "хост", "хостмастер", "гм", "gm", "победил", "победа", "занял", "первое",
    "второе", "третье", "место", "против", "счет", "счёт", "открыл", "в",
    "ми", "win", "генцид", "геноцид", "замена", "ходов", "ход", "манго",
    "dreams", "vplhost", "vice", "versa", "lazer", "cws", "grizzly", "high",
    "hill", "lost", "kk", "soul", "solar", "flash", "b-host", "bhost",
    "wolf", "wolfish", "firefall", "rating", "coordinator", "planets",
}

STOP_NAME_WORDS |= {
    "вышел", "вышла", "вышли", "играл", "играет", "играла", "играли", "занял",
    "заняла", "победил", "бросил", "смог", "стал", "был", "была", "было",
    "будут", "есть", "нет", "только", "уже", "еще", "ещё", "очень", "вот",
    "этот", "эта", "эти", "который", "которая", "которые", "так", "там", "тут",
    "потом", "теперь", "класс", "крейсер", "фрегат", "корабль", "hull",
    "кто-то", "кто", "что-то", "на", "в", "у", "с", "к", "по", "за", "из", "от", "до", "для", "при",
    "про", "над", "под", "без", "через", "после", "перед", "между", "и", "а",
    "но", "или", "не", "что", "это", "как", "же", "бы", "ли", "замену",
}


def parse_race_bracket(raw: str) -> list[int]:
    codes = []
    for token in re.split(r"[,\s]+", raw.strip()):
        if not token:
            continue
        token = token.lower().replace("b", "11") if token == "b" else token
        if "-" in token:
            a, b = token.split("-", 1)
            try:
                lo, hi = int(a), int(b)
            except ValueError:
                continue
            codes.extend(c for c in range(lo, hi + 1) if 1 <= c <= 11)
        else:
            try:
                c = int(token)
            except ValueError:
                continue
            if 1 <= c <= 11:
                codes.append(c)
    out = []
    for c in codes:
        if c not in out:
            out.append(c)
    return out


def parse_header_comments(lines: list[str]) -> dict:
    """Parse the '-- KEY - value' header of FILES.BBS."""
    hosts, abbrevs, comments = {}, {}, []
    for line in lines:
        raw = line.rstrip("\r\n")
        if not raw.lstrip().startswith("--"):
            continue
        comments.append(raw.strip())
        body = raw.lstrip()[2:].strip()
        body = re.sub(r"^Примечание:\s*", "", body)
        if " - " in body:
            key, val = body.split(" - ", 1)
        else:
            m = re.match(r"^(\S+?)\s*[-–]\s*(.+)$", body)
            if not m:
                continue
            key, val = m.group(1), m.group(2)
        key, val = key.strip(), val.strip()
        if not key:
            continue
        is_host = ("host" in key.lower() or key.upper() in HOST_KEYS
                   or "host" in val.lower()[:30])
        if is_host:
            segments = [s.strip() for s in val.split(",") if s.strip()]
            if "host" in key.lower():
                host_title = key
            else:
                host_title = segments[0] if segments and not re.search(r"\d+:\d+", segments[0]) else key
            person = None
            address = None
            for seg in segments[1:]:
                if seg in ("??", "?", "-"):
                    continue
                m = re.search(r"\d+:\d+(?:/\d+)*(?:\.\d+)?", seg)
                if m:
                    address = m.group(0)
                cand = clean_name(re.sub(r"\d+:\d+(?:/\d+)*(?:\.\d+)?", "", seg))
                if cand and re.search(r"[A-Za-zА-Яа-яЁё]", cand):
                    person = cand
                    break
            if not person:
                m = re.search(r"\d+:\d+(?:/\d+)*(?:\.\d+)?", val)
                if m:
                    address = m.group(0)
                person = clean_name(re.sub(r"\d+:\d+(?:/\d+)*(?:\.\d+)?", "", val))
            hosts[key] = {"title": host_title, "person": person,
                          "address": address, "raw": raw.strip()}
        else:
            expansion = clean_name(val.split(",")[0])
            note = None
            if not expansion or not re.search(r"[A-Za-zА-Яа-яЁё]", expansion):
                expansion = None
                note = val
            elif "брат" in val.lower():
                expansion = None
                note = val
            abbrevs[key] = {"expansion": expansion, "note": note, "raw": raw.strip()}
    return {"hosts": hosts, "abbreviations": abbrevs, "comment_lines": comments}


NAME_WORD = r"[А-ЯЁA-Z][а-яёa-zA-Z'`\-]+"
LATIN_NAME_RE = re.compile(r"\b[A-Z][a-zA-Z'`\-]+(?:\s+[A-Z][a-zA-Z'`\-]+){1,3}\b")
# mixed Latin/Cyrillic capitals: old CP866 texts often use Latin H instead of Н
CYR_NAME_RE = re.compile(r"\b[А-ЯЁA-Z][а-яёa-z]+(?:\s+[А-ЯЁA-Z][а-яёa-z]+){1,3}\b")
SINGLE_NAME_RE = re.compile(r"\b[А-ЯЁа-яёA-Za-z][А-Яа-яЁёA-Za-z'`\-]{1,}\b")

HOSTISH_RE = re.compile(r"host|хост|робот|robot|vvhost|vpl|gamemaster|гейммастер|"
                        r"гм\b|coordinator|координатор", re.IGNORECASE)
NON_PERSON_NAMES = {"all", "everyone", "все", "your host", "vvhost", "vpl host",
                    "host", "хост", "робот", "robot", "gm", "гм"}


def is_cyr_name(s: str) -> bool:
    return any("а" <= ch <= "я" or ch in "Ёё" for ch in s)


PERSON_NAME_RE = re.compile(
    r"\b(?:[А-ЯЁA-Z][а-яёa-z'`\-]+(?:\s+[А-ЯЁA-Z][а-яёa-z'`\-]+){1,3}|"
    r"[A-Z][a-zA-Z'`\-]+(?:\s+[A-Z][a-zA-Z'`\-]+){1,3})\b")


def extract_person_names(text: str) -> list[tuple[str, int, int]]:
    """Return (name, start, end) for plausible person-name sequences."""
    out = []
    for m in PERSON_NAME_RE.finditer(text):
        name = clean_name(m.group(0))
        if plausible_person_name(name):
            out.append((name, m.start(), m.end()))
    return out


def plausible_person_name(name: str) -> bool:
    """Conservative filter for a string that could be a person's name/nick."""
    n = clean_name(name)
    if not n or len(n) < 3:
        return False
    low = n.lower()
    if low in NON_PERSON_NAMES or HOSTISH_RE.search(n):
        return False
    words = low.split()
    if any(w in STOP_NAME_WORDS for w in words):
        return False
    if any(w in {"class", "cruiser", "freighter", "warship", "scout", "carrier",
                 "escort", "destroyer", "battleship", "torpedo", "hull"}
           for w in words):
        return False
    if RACE_WORD_RE.search(n):
        return False
    if not re.search(r"[A-Za-zА-Яа-яЁё]", n):
        return False
    if re.search(r"\d{2,}|[<>@]", n):
        return False
    return True


def _known_alias_matches(text: str, aliases: dict, hosts: dict) -> list[dict]:
    """Find known nicks / expansions / host phrases in *text*."""
    found = []
    items = []
    for alias, info in aliases.items():
        items.append((alias, alias, info.get("expansion"), "alias"))
        if info.get("expansion"):
            items.append((info["expansion"], alias, info["expansion"], "expansion"))
    for hkey, hinfo in hosts.items():
        items.append((hkey, hkey, hinfo.get("person"), "host_key"))
        if hinfo.get("person"):
            items.append((hinfo["person"], hkey, hinfo["person"], "host_person"))
        if hinfo.get("title") and hinfo["title"] != hkey:
            items.append((hinfo["title"], hkey, hinfo.get("person"), "host_title"))
    # longest first so ARj wins over AR
    items.sort(key=lambda x: len(x[0]), reverse=True)
    occupied = []
    for needle, raw, expansion, kind in items:
        if not needle or len(needle) < 2:
            continue
        flags = re.IGNORECASE if (len(needle) > 3 or " " in needle or any(c.islower() for c in needle)) else 0
        pat = re.compile(r"(?<![0-9A-Za-zА-Яа-яЁё])" + re.escape(needle) +
                         r"(?![0-9A-Za-zА-Яа-яЁё])", flags)
        for m in pat.finditer(text):
            span = (m.start(), m.end())
            if any(not (span[1] <= a or span[0] >= b) for a, b in occupied):
                continue
            occupied.append(span)
            found.append({"raw": raw, "matched": m.group(0), "expansion": expansion,
                          "kind": kind, "start": m.start(), "end": m.end()})
    return sorted(found, key=lambda x: x["start"])


def _extract_free_names(text: str, has_race_context: bool, marker: bool) -> list[dict]:
    out = []
    for rx, kind in ((LATIN_NAME_RE, "latin_full"), (CYR_NAME_RE, "cyr_full")):
        for m in rx.finditer(text):
            raw = m.group(0)
            if kind == "cyr_full" and not is_cyr_name(raw):
                continue
            if not plausible_person_name(raw):
                continue
            if not has_race_context and not marker:
                continue
            out.append({"raw": raw, "matched": raw, "expansion": None,
                        "kind": kind, "start": m.start(), "end": m.end()})
    return out


def parse_note_entry(filename: str, desc: str, source: str, lineno: int,
                     aliases: dict, hosts: dict) -> dict:
    """Parse one FILES.BBS / DESCRIPT.ION entry into a structured note."""
    desc = desc.rstrip()
    clean = URL_BRACKET_RE.sub(lambda m: " " * len(m.group(0)), desc)
    race_groups = []
    for m in RACE_BRACKET_RE.finditer(clean):
        codes = parse_race_bracket(m.group(1))
        if codes:
            race_groups.append({"raw": m.group(0), "codes": codes,
                                "start": m.start(), "end": m.end()})
    race_words = race_from_text(clean)
    names = _known_alias_matches(clean, aliases, hosts)
    names += _extract_free_names(clean, bool(race_groups or race_words),
                                 bool(re.search(r"играл|играет|игрок|player|место|замен", clean, re.I)))
    # owner slot: first alphabetic token after the first race bracket / filename
    slot_start = race_groups[0]["end"] if race_groups else 0
    slot = clean[slot_start:]
    slot = re.split(r"[,;]", slot, 1)[0]
    no_bracket = not race_groups
    for m in SINGLE_NAME_RE.finditer(slot):
        tok = m.group(0).strip("-_.")
        low = tok.lower()
        if low in STOP_NAME_WORDS or low.isdigit():
            if no_bracket:
                break
            continue
        if len(re.findall(r"[A-Za-zА-Яа-яЁё]", tok)) < 2:
            if no_bracket:
                break
            continue
        if race_from_text(tok):
            if no_bracket:
                break
            continue
        if any(h.lower() in low for h in hosts):
            if no_bracket:
                break
            continue
        # without a race bracket the slot is free text: only accept lowercase
        # surnames/nics (тарасюк, kopytov) or short uppercase nicks
        if no_bracket and not (tok[:1].islower() or (tok.isupper() and len(tok) <= 4)):
            break
        names.append({"raw": tok, "matched": tok, "expansion": None,
                      "kind": "owner_slot", "start": m.start() + slot_start,
                      "end": m.end() + slot_start})
        break
    # dedupe overlapping spans, prefer known/longer
    names.sort(key=lambda n: (n["start"], -(n["end"] - n["start"]), n["kind"] != "alias"))
    kept = []
    for n in names:
        if any(not (n["end"] <= k["start"] or n["start"] >= k["end"]) for k in kept):
            continue
        kept.append(n)
    names = sorted(kept, key=lambda n: n["start"])

    vs_pos = clean.lower().find("vs")
    owner_races = race_groups[0]["codes"] if race_groups else []
    # brackets assign to the name directly before them
    bracket_assign = {}
    for gi, g in enumerate(race_groups[1:], start=1):
        prev = None
        for ni, n in enumerate(names):
            if n["end"] <= g["start"] and (prev is None or n["end"] > names[prev]["end"]):
                prev = ni
        if prev is not None and g["start"] - names[prev]["end"] <= 18:
            bracket_assign[prev] = g["codes"]

    mentions = []
    for ni, n in enumerate(names):
        races = bracket_assign.get(ni)
        if races is None:
            if n["kind"] in ("host_key", "host_title", "host_person"):
                races = None
            elif not race_groups or vs_pos == -1 or n["start"] < vs_pos:
                races = owner_races[:] if owner_races else None
            else:
                races = None
        if races is None and race_words:
            nearest = min(race_words, key=lambda r: abs(r["start"] - n["start"]))
            if abs(nearest["start"] - n["start"]) <= 60:
                races = [nearest["race_code"]]
        race_code = races[0] if races and len(races) == 1 else None
        if n["kind"] in ("host_key", "host_title", "host_person"):
            role = "host"
        elif vs_pos != -1 and n["start"] > vs_pos:
            role = "opponent"
        elif re.search(r"место", clean[max(0, n["start"] - 40):n["start"]], re.I):
            role = "winner"
        elif re.search(r"замен", clean[max(0, n["start"] - 60):n["start"]], re.I):
            role = "replacement"
        elif re.search(r"играл|играет|player", clean[max(0, n["start"] - 60):n["start"]], re.I):
            role = "mentioned_player"
        else:
            role = "owner"
        aliases_list = [n["raw"]]
        if n["expansion"] and name_key(n["expansion"]) != name_key(n["raw"]):
            aliases_list.append(n["expansion"])
        mentions.append({
            "race_code": race_code,
            "race_codes_context": races,
            "race_ru": RACE_RU.get(race_code) if race_code else None,
            "race_en": RACE_EN.get(race_code) if race_code else None,
            "player_name": n["expansion"] or n["raw"],
            "name_raw": n["raw"],
            "aliases": aliases_list,
            "role": role,
            "evidence_type": "note_" + n["kind"],
            "confidence": "high" if n["kind"] in ("alias", "expansion") and race_code else
                          ("medium" if race_code or n["kind"] in ("alias", "expansion") else "low"),
            "source": source,
            "source_file": source,
            "line": lineno,
            "fragment": desc[:300],
        })
    race_codes = []
    for g in race_groups:
        for c in g["codes"]:
            if c not in race_codes:
                race_codes.append(c)
    for r in race_words:
        if r["race_code"] not in race_codes:
            race_codes.append(r["race_code"])
    return {
        "filename_raw": filename,
        "archive_stem": stem_of(filename),
        "description_raw": desc,
        "source": source,
        "line": lineno,
        "race_groups": race_groups,
        "race_codes": race_codes,
        "owner_race_codes": owner_races,
        "mentions": mentions,
        "free_text": norm_space(re.sub(r"\[[^\]]*\]", " ", desc))[:300],
    }


def parse_notes(path: Path, source: str, archive_stems: dict[str, str],
                archive_stems_norm: dict[str, str] | None = None,
                header_override: dict | None = None) -> dict:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    header = header_override or (parse_header_comments(lines) if source == "files_bbs" else {
        "hosts": {}, "abbreviations": {}, "comment_lines": []})
    entries = []
    for lineno, line in enumerate(lines, 1):
        if not line.strip():
            continue
        if line.lstrip().startswith("--"):
            continue
        m = NOTE_FILENAME_RE.match(line)
        if not m:
            if line.lstrip().startswith("-"):
                continue
            if entries:
                entries[-1]["description_raw"] += " " + line.strip()
            continue
        filename, desc = m.group(1), m.group(2)
        entry = parse_note_entry(filename, desc, source, lineno,
                                 header["abbreviations"], header["hosts"])
        note_stem = stem_of(filename)
        matched = archive_stems.get(note_stem)
        if matched is None and archive_stems_norm:
            matched = archive_stems_norm.get(norm_stem_key(note_stem))
        entry["matched_archive_stem"] = matched
        entry["matched_fuzzy"] = bool(matched) and matched.lower() != note_stem
        entries.append(entry)
    return {"header": header, "entries": entries}


# --------------------------------------------------------------------------
# Internal report extraction
# --------------------------------------------------------------------------

FIDO_HEADER_RE = re.compile(
    r"^\s*(From|От|To|Кому|Subj|Сабж|Тема|@RealName)\s*[:：]\s*(.+?)\s*$",
    re.IGNORECASE)
ADDRESS_RE = re.compile(r"\d+:\d+(?:/\d+)*(?:\.\d+)?")


def header_name(value: str) -> str:
    value = value.strip()
    value = re.split(r"[│|]", value)[0]
    value = re.sub(r"<.*$", "", value)
    value = re.split(r"\s{2,}", value)[0]
    value = re.split(r"\s+(?:HostName|HostMaster|GameMaster|FidoNet|PlanetsNet|"
                     r"E-?Mail|DataPhone|VoicePhone|Адрес|Хост|ГеймМастер)\b",
                     value, flags=re.IGNORECASE)[0]
    m = ADDRESS_RE.search(value)
    if m:
        value = value[:m.start()]
    value = re.split(r"\s+\(", value)[0]
    return clean_name(value)


def parse_fido_headers(lines: list[str]) -> list[dict]:
    """Return header fields with line numbers."""
    out = []
    for i, line in enumerate(lines, 1):
        m = FIDO_HEADER_RE.match(line)
        if not m:
            continue
        key = m.group(1).lower()
        key = {"от": "from", "кому": "to", "сабж": "subj", "тема": "subj",
               "@realname": "realname"}.get(key, key)
        out.append({"key": key, "value": m.group(2).strip(), "line": i})
    return out


def logical_lines(lines: list[str]):
    """Yield (start_line, joined_text) merging indented continuation lines."""
    buf, start = None, None
    for i, line in enumerate(lines, 1):
        if not line.strip():
            if buf is not None:
                yield start, buf
                buf, start = None, None
            continue
        if line[:1].isspace() and buf is not None:
            buf += " " + line.strip()
            continue
        if buf is not None:
            yield start, buf
        buf, start = line.rstrip(), i
    if buf is not None:
        yield start, buf


def parse_players_file(relpath: str, text: str) -> list[dict]:
    """Parse a 'Раса: Имя' players file (G04P01 style)."""
    mentions = []
    lines = text.splitlines()
    for lineno, joined in logical_lines(lines):
        m = re.match(r"^\s*([^:]{2,30}?)\s*:\s*(.+)$", joined)
        if not m:
            continue
        race_mentions = race_from_text(m.group(1))
        if not race_mentions:
            continue
        race = race_mentions[0]["race_code"]
        rest = m.group(2)
        replacement_from = None
        mr = re.search(r"(новый\s+игрок|замена|заменял|играл)\s*[:：-]?\s*", rest, re.IGNORECASE)
        if mr:
            replacement_from = mr.end()
        for name, nm_start, _ in extract_person_names(rest):
            role = "replacement" if replacement_from is not None and nm_start >= replacement_from else "player"
            mentions.append({
                "race_code": race, "race_ru": RACE_RU[race], "race_en": RACE_EN[race],
                "player_name": name, "name_raw": name, "aliases": [name],
                "role": role, "evidence_type": "players_file",
                "confidence": "high", "source": "internal_report",
                "source_file": relpath, "line": lineno,
                "fragment": joined[:300],
            })
    return mentions


def parse_participants_table(relpath: str, text: str) -> list[dict]:
    """Parse table rows like ' 1  Rebel     Igor Shashkov   2:463/246.33'."""
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        races = race_from_text(line)
        if not races:
            continue
        m = re.match(r"^\s*(\d+)\s+(.+)$", line)
        if not m:
            continue
        rest = m.group(2)
        # race must be near the start, right after the place number
        near = [r for r in races if r["start"] <= 25]
        if len(near) != 1:
            continue
        # remove the race word itself (race positions are relative to the full line)
        off = m.start(2)
        rest_wo = rest
        for r in sorted(near, key=lambda x: x["start"], reverse=True):
            a, b = max(0, r["start"] - off), max(0, r["end"] - off)
            rest_wo = rest_wo[:a] + " " * (b - a) + rest_wo[b:]
        names = [n for n, _, _ in extract_person_names(rest_wo)]
        if not names:
            continue
        race = near[0]["race_code"]
        out.append({
            "race_code": race, "race_ru": RACE_RU[race], "race_en": RACE_EN[race],
            "player_name": names[0], "name_raw": names[0], "aliases": names,
            "role": "player", "evidence_type": "participants_table",
            "confidence": "high", "source": "internal_report",
            "source_file": relpath, "line": lineno, "fragment": line[:300],
        })
    return out


MULTISCORE_ROW_RE = re.compile(
    r"^\s*([A-Za-zА-Яа-яЁё][\w' .-]{1,30}?)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+"
    r"(.+?)\s+-\s+\S+@\S+", re.UNICODE)


def parse_multiscore_table(relpath: str, text: str,
                           race_nm_map: dict[str, int]) -> list[dict]:
    """'<Race>  TQ SI CQ Result  <Player> - email' ranking tables."""
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        m = MULTISCORE_ROW_RE.match(line)
        if not m:
            continue
        race_name = m.group(1).strip()
        code = race_nm_map.get(race_name.lower())
        if not code:
            rs = race_from_text(race_name)
            code = rs[0]["race_code"] if rs else None
        if not code:
            continue
        names = extract_person_names(m.group(6))
        if not names:
            single = re.match(r"\s*([А-ЯЁA-Z][\w'`-]{2,}(?:\s+[А-ЯЁA-Z][\w'`-]+)?)",
                              m.group(6))
            if single:
                names = [(clean_name(single.group(1)), single.start(1), single.end(1))]
        if not names:
            continue
        name = names[0][0]
        out.append({
            "race_code": code, "race_ru": RACE_RU[code], "race_en": RACE_EN[code],
            "player_name": name, "name_raw": m.group(6).strip(),
            "aliases": [name], "role": "player",
            "evidence_type": "multiscore_table", "confidence": "high",
            "source": "internal_report", "source_file": relpath,
            "line": lineno, "fragment": line[:300],
        })
    return out


def parse_parenthesized_race(relpath: str, text: str) -> list[dict]:
    """Race ... (Name) patterns, e.g. FILE_ID.DIZ 'HHH-D-97 - FED (Konst Kopytov)'."""
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        races = race_from_text(line)
        if not races:
            continue
        for m in re.finditer(r"\(([^()]{2,60})\)", line):
            inner = m.group(1)
            if re.search(r"\d|https?|ftp|@|[=%:]", inner, re.I):
                continue
            names = [n for n, _, _ in extract_person_names(inner)]
            if not names:
                continue
            nearest = min(races, key=lambda r: abs(r["start"] - m.start()))
            if abs(nearest["start"] - m.start()) > 80:
                continue
            race = nearest["race_code"]
            out.append({
                "race_code": race, "race_ru": RACE_RU[race], "race_en": RACE_EN[race],
                "player_name": names[0], "name_raw": m.group(0), "aliases": names,
                "role": "mentioned_player", "evidence_type": "parenthesized_name",
                "confidence": "medium", "source": "internal_report",
                "source_file": relpath, "line": lineno, "fragment": line[:300],
            })
    return out


def parse_turn_headers(relpath: str, text: str) -> list[dict]:
    """'REPORT FOR: The Robotic Imperium' in turn files - owner race."""
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        m = re.search(r"REPORT\s+FOR\s*:\s*(.+)", line, re.IGNORECASE)
        if not m:
            continue
        races = race_from_text(m.group(1))
        if not races:
            continue
        race = races[0]["race_code"]
        out.append({
            "race_code": race, "race_ru": RACE_RU[race], "race_en": RACE_EN[race],
            "player_name": None, "name_raw": None, "aliases": [],
            "role": "owner", "evidence_type": "turn_report_race",
            "confidence": "medium", "source": "internal_report",
            "source_file": relpath, "line": lineno, "fragment": line[:300],
        })
    return out


def parse_gamemaster(relpath: str, text: str) -> list[dict]:
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        m = re.search(r"(?:GameMaster|HostMaster|HostName|ГеймМастер|ХостМастер)\s*[:=]\s*(.+)",
                      line, re.IGNORECASE)
        if not m:
            continue
        value = m.group(1)
        name = header_name(value)
        if not name or not plausible_person_name(name):
            continue
        out.append({
            "race_code": None, "race_ru": None, "race_en": None,
            "player_name": name, "name_raw": value.strip(), "aliases": [name],
            "role": "host", "evidence_type": "gamemaster_field",
            "confidence": "high", "source": "internal_report",
            "source_file": relpath, "line": lineno, "fragment": line[:300],
        })
    return out


def parse_explicit_phrases(relpath: str, text: str) -> list[dict]:
    """Explicit 'играл за <race>', '<race>: <name>' and similar phrases."""
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        races = race_from_text(line)
        if not races:
            continue
        # race: name  (player list style) - avoid turn-report ship lists like
        # '117. Фед: Ред Винд.' and require a name-like person, not a ship.
        m = re.match(r"^\s*([^:]{2,20}?)\s*[:：]\s*(.+)$", line)
        if (m and race_from_text(m.group(1)) and not HOSTISH_RE.search(m.group(1))
                and not re.match(r"^\s*\d+\.", line)):
            race = race_from_text(m.group(1))[0]["race_code"]
            nm = extract_person_names(m.group(2))
            has_addr = bool(re.search(r"\d+:\d+|@", m.group(2)))
            file_hint = re.search(r"player|report|otchet|readme|отч", relpath, re.IGNORECASE)
            if nm and (has_addr or file_hint):
                name = nm[0][0]
                out.append({
                    "race_code": race, "race_ru": RACE_RU[race], "race_en": RACE_EN[race],
                    "player_name": name, "name_raw": name, "aliases": [name],
                    "role": "player", "evidence_type": "race_colon_name",
                    "confidence": "high", "source": "internal_report",
                    "source_file": relpath, "line": lineno, "fragment": line[:300],
                })
        # 'играл <Фамилия>' / 'игрок: <Ник>' - a single-word name is enough here
        for m in re.finditer(r"(?i:играл|играет|играла|играли|игрок|замена|заменял)"
                             r"\s*[:：-]?\s+([А-ЯЁ][а-яё]{2,}|[A-Z][a-z]{2,})", line):
            tail = line[m.start(1):]
            full = extract_person_names(tail)
            name = full[0][0] if full else m.group(1)
            if name.lower() in STOP_NAME_WORDS or race_from_text(name):
                continue
            if not races:
                continue
            nearest = min(races, key=lambda r: abs(r["start"] - m.start(1)))
            race = nearest["race_code"]
            out.append({
                "race_code": race, "race_ru": RACE_RU[race], "race_en": RACE_EN[race],
                "player_name": name, "name_raw": name, "aliases": [name],
                "role": "mentioned_player", "evidence_type": "explicit_single_name",
                "confidence": "medium", "source": "internal_report",
                "source_file": relpath, "line": lineno, "fragment": line[:300],
            })
        # "за <race> играет <Name>"
        for m in re.finditer(r"за\s+([^.,;:!?]{2,30}?)\s+(?:играл|играет|играла|играли)", line,
                             re.IGNORECASE):
            rs = race_from_text(m.group(1))
            tail = line[m.end():m.end() + 60]
            nm = extract_person_names(tail)
            if rs and nm:
                race = rs[0]["race_code"]
                name = nm[0][0]
                out.append({
                    "race_code": race, "race_ru": RACE_RU[race], "race_en": RACE_EN[race],
                    "player_name": name, "name_raw": name, "aliases": [name],
                    "role": "player", "evidence_type": "explicit_phrase",
                    "confidence": "high", "source": "internal_report",
                    "source_file": relpath, "line": lineno, "fragment": line[:300],
                })
    return out


def parse_config_names(relpath: str, text: str) -> list[dict]:
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        m = re.match(r"^\s*(UserName|PlayerName|Owner|Nick|Player)\s*=\s*(.+?)\s*$",
                     line, re.IGNORECASE)
        if not m:
            continue
        value = clean_name(m.group(2))
        if not value or not re.search(r"[A-Za-zА-Яа-яЁё]", value):
            continue
        out.append({
            "race_code": None, "race_ru": None, "race_en": None,
            "player_name": value, "name_raw": m.group(2).strip(), "aliases": [value],
            "role": "owner", "evidence_type": "config_" + m.group(1).lower(),
            "confidence": "high", "source": "internal_report",
            "source_file": relpath, "line": lineno, "fragment": line[:300],
        })
    return out


def parse_subject_race(relpath: str, lines: list[str], headers: list[dict]) -> list[dict]:
    """Pair a From name with a race mentioned in the Subject line."""
    out = []
    from_name, from_line = None, None
    realname = None
    subj, subj_line = None, None
    for h in headers:
        if h["key"] == "from" and from_name is None:
            from_name, from_line = header_name(h["value"]), h["line"]
        elif h["key"] == "realname":
            realname = header_name(h["value"])
        elif h["key"] == "subj":
            subj, subj_line = h["value"], h["line"]
    if not subj:
        return out
    races = race_from_text(subj)
    if not races:
        return out
    if not re.search(r"отч[её]т|report|база|base|игр|game|парт", subj, re.IGNORECASE):
        return out
    if not from_name:
        return out
    race = races[0]["race_code"]
    aliases = [from_name]
    if realname and name_key(realname) != name_key(from_name):
        aliases.append(realname)
    out.append({
        "race_code": race, "race_ru": RACE_RU[race], "race_en": RACE_EN[race],
        "player_name": from_name, "name_raw": from_name, "aliases": aliases,
        "role": "report_author", "evidence_type": "subject_race",
        "confidence": "high", "source": "internal_report",
        "source_file": relpath, "line": subj_line,
        "fragment": ("Subj: " + subj)[:300],
    })
    return out


def parse_from_headers(relpath: str, headers: list[dict]) -> list[dict]:
    out = []
    last_from = None
    for h in headers:
        if h["key"] not in ("from", "realname", "to"):
            continue
        name = header_name(h["value"])
        if not name or len(name) < 3 or not plausible_person_name(name):
            continue
        if h["key"] == "realname" and last_from is not None:
            if name not in last_from["aliases"]:
                last_from["aliases"].append(name)
            continue
        cand = {
            "race_code": None, "race_ru": None, "race_en": None,
            "player_name": name, "name_raw": h["value"], "aliases": [name],
            "role": "report_author" if h["key"] != "to" else "recipient",
            "evidence_type": "message_" + h["key"],
            "confidence": "low",
            "source": "internal_report", "source_file": relpath,
            "line": h["line"], "fragment": (h["key"] + ": " + h["value"])[:300],
        }
        if h["key"] == "from":
            last_from = cand
        out.append(cand)
    return out


# --------------------------------------------------------------------------
# Candidate merging
# --------------------------------------------------------------------------

CONF_RANK = {"high": 3, "medium": 2, "low": 1}


def merge_raceless_candidates(players: list[dict]) -> list[dict]:
    """Fold a race-less mention into the single raced candidate of the same name."""
    raced = defaultdict(list)
    for p in players:
        if p.get("player_name") and p.get("race_code"):
            raced[name_key(p["player_name"])].append(p)
    out = []
    for p in players:
        name = p.get("player_name")
        if name and not p.get("race_code"):
            roles = set(p.get("roles") or ([p["role"]] if p.get("role") else []))
            matches = raced.get(name_key(name), [])
            if len(matches) == 1 and not roles <= {"host", "recipient"}:
                target = matches[0]
                for a in p.get("aliases") or []:
                    if a and a not in target.setdefault("aliases", []):
                        target["aliases"].append(a)
                for role in roles:
                    if role not in target.setdefault("roles", []):
                        target["roles"].append(role)
                for ev in p.get("all_evidence") or []:
                    target.setdefault("all_evidence", []).append(ev)
                if CONF_RANK.get(p.get("confidence"), 0) > CONF_RANK.get(target.get("confidence"), 0):
                    target["confidence"] = p["confidence"]
                continue
        out.append(p)
    return out


def is_playerish(cand: dict) -> bool:
    """A named candidate that is plausibly a player (not just a host/recipient)."""
    if not cand.get("player_name"):
        return False
    roles = set(cand.get("roles") or ([cand["role"]] if cand.get("role") else []))
    if roles and roles <= {"host", "recipient"}:
        return False
    return bool(cand.get("race_code")) or cand.get("confidence") in ("high", "medium")


def add_candidate(store: list[dict], cand: dict):
    name = cand.get("player_name")
    if name:
        key = ("named", cand.get("race_code"), name_key(name))
    else:
        key = ("race_only", cand.get("race_code"), cand.get("evidence_type"))
    for existing in store:
        ename = existing.get("player_name")
        ekey = (("named", existing.get("race_code"), name_key(ename)) if ename else
                ("race_only", existing.get("race_code"), existing.get("evidence_type")))
        if ekey != key:
            continue
        for a in cand.get("aliases") or []:
            if a and a not in existing.setdefault("aliases", []):
                existing["aliases"].append(a)
        existing.setdefault("all_evidence", [])
        ev = {"source": cand.get("source"), "source_file": cand.get("source_file"),
              "line": cand.get("line"), "evidence_type": cand.get("evidence_type"),
              "fragment": cand.get("fragment"), "confidence": cand.get("confidence")}
        if ev not in existing["all_evidence"] and len(existing["all_evidence"]) < 8:
            existing["all_evidence"].append(ev)
        if CONF_RANK.get(cand.get("confidence"), 0) > CONF_RANK.get(existing.get("confidence"), 0):
            for field in ("confidence", "source", "source_file", "line",
                          "evidence_type", "fragment", "role"):
                if cand.get(field) is not None:
                    existing[field] = cand[field]
        roles = existing.setdefault("roles", [])
        if cand.get("role") and cand["role"] not in roles:
            roles.append(cand["role"])
        return existing
    cand = dict(cand)
    cand.setdefault("all_evidence", [])
    cand["roles"] = [cand["role"]] if cand.get("role") else []
    store.append(cand)
    return cand


# --------------------------------------------------------------------------
# Binary VPA DB strings
# --------------------------------------------------------------------------

def binary_strings(data: bytes, limit: int = MAX_DB_STRINGS):
    """Extract printable ASCII and CP866-decoded runs from binary data."""
    out = []
    seen = set()

    def push(offset, s):
        s = s.strip()
        if len(s) < 4:
            return
        s = s[:160]
        if s in seen:
            return
        seen.add(s)
        out.append((offset, s))

    for m in re.finditer(rb"[ -~]{4,}", data):
        push(m.start(), m.group().decode("ascii", "ignore"))
        if len(out) >= limit:
            return out
    for m in re.finditer(rb"[\x20-\x7e\x80-\xff]{4,}", data):
        chunk = m.group()
        if not any(b >= 0x80 for b in chunk):
            continue
        push(m.start(), chunk.decode("cp866", "ignore"))
        if len(out) >= limit:
            return out
    return out


# --------------------------------------------------------------------------
# File classification
# --------------------------------------------------------------------------

REPORT_EXTS = {".txt", ".me", ".doc", ".htm", ".html", ".log", ".lst", ".msg",
               ".bbs", ".ion", ".diz", ".ref", ".ali", ".adv", ".snt", ".vvh",
               ".124", ".hst", ".rst", ".old", ".tx1", ".tx2", ".gm", ".liz",
               ".n!", ".3", ".7"}
DOC_EXTS = REPORT_EXTS | {""}
CONFIG_EXTS = {".ini", ".cfg", ".src", ".bat", ".map", ".key", ".mnu", ".pln",
               ".loc", ".cc", ".com", ".exe", ".tmp"}
DATA_EXTS = {".dat", ".nm", ".nm2", ".dis", ".trn", ".bin", ".ext", ".db",
             ".db1", ".bak", ".ged", ".xls", ".uue", ".gif", ".hrt", ".snt"}
REPORT_NAMES = {
    "otchet", "players", "report", "report.txt", "!otchet", "readme", "read.me",
    "read.me.", "read.me", "file_id.diz", "!report6", "0tchet.gm", "0tchet.3",
    "0tchet.liz", "0tchet.tx1", "0tchet.tx2", "!0tchet.7", "rating.lst",
    "score.log", "reg.log", "host.log", "error.log", "errorold.log", "chktrn.log",
    "cactus.log", "pvcr.log", "analiz.map", "party.124", "features",
}
TURN_BASENAME_RE = re.compile(r"^(?:T\d+(?:LIMIT|END)?|T\d+[A-Z]*|"
                              r"\d+[A-Z]?(?:-[A-Za-z0-9]+)?|"
                              r"[0-9A-Z]+-limit|[0-9A-Z]+-end)$", re.IGNORECASE)
# Renamed internal reports: otchet_<player>.r1 .. r11 (scripts/link_reports.py).
OTCHET_RE = re.compile(r"(?i)^otchet_.*\.r(?:[1-9]|1[01])$")


def classify_file(relpath: str) -> str:
    p = Path(relpath)
    name = p.name
    low = name.lower()
    ext = p.suffix.lower()
    if OTCHET_RE.match(name):
        return "report"
    if low in REPORT_NAMES:
        return "report"
    if ext in CONFIG_EXTS:
        return "config"
    if ext in DATA_EXTS:
        return "data"
    if ext in REPORT_EXTS:
        if ext == ".txt" or ext in (".doc", ".htm", ".html", ".me", ".vvh", ".diz",
                                   ".msg", ".log", ".lst", ".ref", ".ali", ".adv"):
            return "doc" if ext in (".doc", ".htm", ".html", ".diz") else "report"
        return "report"
    if not ext:
        if TURN_BASENAME_RE.match(name) or low.startswith(("t", "!")):
            return "report"
        return "unknown_text"
    return "other"


# --------------------------------------------------------------------------
# Archive processing (pass 1)
# --------------------------------------------------------------------------

class Inventory:
    def __init__(self, args):
        self.args = args
        self.archives: dict[str, dict] = {}
        self.texts: dict[str, list[dict]] = {}      # stem -> [{path,text,encoding,...}]
        self.db_strings: dict[str, list] = {}       # stem -> [(path, offset, s)]
        self.file_hashes: dict[str, dict] = {}      # stem -> {relpath: sha256}
        self.global_names: dict[str, str] = {}      # name -> source description
        self.race_nm_observations = []
        self.race_nm_maps: dict[str, dict[str, int]] = {}  # stem -> {short race name: slot}
        self.extraction_errors = []
        self.txt_stats = Counter()
        self.encodings = Counter()

    # ---- names ---------------------------------------------------------
    def register_name(self, name: str | None, source: str = "",
                      min_words: int = 1):
        if not name:
            return
        name = clean_name(name)
        if not name or len(name) < 2 or not plausible_person_name(name):
            return
        if min_words > 1 and len(name.split()) < min_words:
            return
        key = name_key(name)
        if key not in self.global_names:
            self.global_names[key] = {"name": name, "sources": [source] if source else []}
        elif source and source not in self.global_names[key]["sources"]:
            self.global_names[key]["sources"].append(source)

    # ---- RACE.NM -------------------------------------------------------
    def observe_race_nm(self, stem: str, relpath: str, text: str):
        """RACE.NM ends with a block of 11 short race names, 12 chars each."""
        flat = text.replace("\r", "").replace("\n", "")
        short_names = []
        tail = flat[-11 * 12:]
        if len(tail) == 11 * 12:
            short_names = [tail[i * 12:(i + 1) * 12].strip() for i in range(11)]
        parsed = len(short_names) == 11 and all(short_names)
        matches = []
        custom = []
        if parsed:
            for code, raw in enumerate(short_names, 1):
                low = raw.lower()
                ok = any(alias in low for alias in RACE_NM_ALIASES[code])
                matches.append(ok)
                if not ok:
                    custom.append({"race_code": code, "name": raw})
        if parsed:
            self.race_nm_maps[stem] = {n.lower(): i for i, n in enumerate(short_names, 1)}
        self.race_nm_observations.append({
            "archive": stem, "file": relpath,
            "order_ok": parsed,
            "matches_canonical": sum(matches),
            "short_names": short_names,
            "custom_slots": custom,
            "excerpt": norm_space(text)[-220:],
        })

    # ---- main per archive ---------------------------------------------
    def process_archive(self, archive: Path):
        stem = archive.stem
        work = self.args.tmp_dir / stem
        reuse = bool(self.args.no_extract and work.exists() and any(work.iterdir()))
        if work.exists() and not reuse:
            shutil.rmtree(work)
        work.mkdir(parents=True, exist_ok=True)
        entries = list_archive(archive)
        file_entries = [e for e in entries if not e["is_dir"]]
        dates = [e["modified"] for e in file_entries if e["modified"]]
        archive_date = max(dates) if dates else datetime.fromtimestamp(
            archive.stat().st_mtime).strftime("%Y-%m-%dT%H:%M:%S")

        if reuse:
            ok, method, error = True, "reused", None
        else:
            ok, method, error = extract_archive(archive, work)
        if not ok:
            self.extraction_errors.append({"archive": stem, "error": error})
            result = {
                "archive_file": archive.name, "archive_size": archive.stat().st_size,
                "archive_mtime": datetime.fromtimestamp(archive.stat().st_mtime).strftime("%Y-%m-%dT%H:%M:%S"),
                "archive_date": archive_date, "file_count": len(file_entries),
                "extraction_ok": False, "extraction_error": error,
                "duplicate_hash": sha256_file(archive),
                "notes_raw": "", "race_codes": [], "players": [],
                "report_files": [], "text_files": [], "binary_files": [],
                "nested_archives": [],
            }
            self.archives[stem] = result
            if not self.args.keep_tmp:
                shutil.rmtree(work, ignore_errors=True)
            return result

        nested = expand_nested(work, reuse=reuse)
        all_files = sorted(p for p in work.rglob("*") if p.is_file())
        file_hashes = {}
        text_files = []
        binary_files = []
        report_files = []
        saved_count = 0
        race_nm_pending = []
        decoded_root = self.args.out_dir / "decoded_text" / stem
        if decoded_root.exists():
            shutil.rmtree(decoded_root)

        for path in all_files:
            rel = path.relative_to(work).as_posix()
            size = path.stat().st_size
            try:
                file_hashes[rel] = sha256_file(path)
            except OSError:
                file_hashes[rel] = ""
            # nested archive files themselves are binary containers
            if archive_kind(path):
                binary_files.append({"path": rel, "size": size, "kind": "nested_archive"})
                continue
            if size > MAX_TEXT_READ:
                binary_files.append({"path": rel, "size": size, "kind": "too_large"})
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            decoded = try_decode(data)
            text_ok = is_text(data, decoded)
            if not text_ok:
                binary_files.append({"path": rel, "size": size, "kind": "binary"})
                continue
            enc, text, score = decoded
            self.encodings[enc] += 1
            self.txt_stats[enc] += 1
            category = classify_file(rel)
            save = (category in ("report", "doc") and size <= MAX_SAVE_TEXT
                    and Path(rel).suffix.lower() not in (".db", ".dat", ".dis", ".trn"))
            if save:
                dest = decoded_root / (rel + ".txt")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(text, encoding="utf-8")
                saved_count += 1
                report_files.append(rel)
            text_files.append({"path": rel, "size": size, "encoding": enc,
                               "category": category, "saved": save,
                               "lines": text.count("\n") + 1})
            entry = {"path": rel, "text": text, "encoding": enc,
                     "category": category, "saved": save, "size": size}
            self.texts.setdefault(stem, []).append(entry)
            if rel.upper().endswith("RACE.NM"):
                race_nm_pending.append((rel, text))
            if re.match(r"(?:.*/)?VPA\d*\.DB\d?$", rel, re.IGNORECASE) or \
                    (rel.lower().endswith((".db", ".db1")) and "vpa" in rel.lower()):
                strs = binary_strings(data)
                self.db_strings.setdefault(stem, []).extend(
                    (rel, off, s) for off, s in strs)

        for rel, text in race_nm_pending:
            self.observe_race_nm(stem, rel, text)

        # binary files summary: list significant ones, count the rest
        significant = [b for b in binary_files if b["size"] >= 50000 or b["kind"] != "binary"]
        other_counts = Counter(Path(b["path"]).suffix.lower() or "(noext)"
                               for b in binary_files if b not in significant)

        notes = self.collect_notes(stem)
        players: list[dict] = []
        race_mentions: list[dict] = []
        # notes candidates
        for src in ("files_bbs", "descript_ion"):
            for entry in notes.get(src, {}).get("entries", []):
                if norm_stem_key(entry.get("matched_archive_stem") or "") != norm_stem_key(stem):
                    continue
                for mention in entry["mentions"]:
                    cand = dict(mention)
                    cand["source"] = src
                    cand["source_file"] = src
                    add_candidate(players, cand)
                    self.register_name(cand.get("player_name"), src)
                    for a in cand.get("aliases") or []:
                        self.register_name(a, src)
                if not entry["mentions"]:
                    for code in entry["race_codes"]:
                        add_candidate(players, {
                            "race_code": code, "race_ru": RACE_RU[code],
                            "race_en": RACE_EN[code], "player_name": None,
                            "name_raw": None, "aliases": [],
                            "role": "owner", "evidence_type": "note_race_only",
                            "confidence": "medium", "source": src,
                            "source_file": src, "line": entry["line"],
                            "fragment": entry["description_raw"][:300],
                        })
        # internal reports
        for tf in self.texts.get(stem, []):
            rel, text = tf["path"], tf["text"]
            lines = text.splitlines()
            headers = parse_fido_headers(lines)
            found = []
            basename = Path(rel).name.lower()
            if basename in ("players", "players.txt", "player", "player.txt") or \
                    (sum(1 for l in lines if race_from_text(l.split(":")[0]) and ":" in l) >= 3
                     and basename.startswith("player")):
                found += parse_players_file(rel, text)
            found += parse_participants_table(rel, text)
            found += parse_multiscore_table(rel, text, self.race_nm_maps.get(stem, {}))
            found += parse_parenthesized_race(rel, text)
            found += parse_turn_headers(rel, text)
            found += parse_gamemaster(rel, text)
            found += parse_from_headers(rel, headers)
            found += parse_subject_race(rel, lines, headers)
            found += parse_explicit_phrases(rel, text)
            for cand in found:
                add_candidate(players, cand)
                min_words = 1 if cand.get("evidence_type") in (
                    "players_file", "race_colon_name", "config_username",
                    "config_playername", "config_owner", "config_nick") else 2
                self.register_name(cand.get("player_name"), rel, min_words)
                for a in cand.get("aliases") or []:
                    self.register_name(a, rel, min_words)
                race_mentions.append({
                    "race_code": cand.get("race_code"),
                    "source_file": rel, "line": cand.get("line"),
                    "evidence_type": cand.get("evidence_type"),
                    "fragment": cand.get("fragment"),
                })
            # race-only mentions from any report text (kept for the web)
            if not found:
                for r in race_from_text(text)[:6]:
                    race_mentions.append({
                        "race_code": r["race_code"], "source_file": rel,
                        "line": text[:r["start"]].count("\n") + 1,
                        "evidence_type": "race_word",
                        "fragment": r["word"],
                    })
        self.file_hashes[stem] = file_hashes
        result = {
            "archive_file": archive.name,
            "archive_size": archive.stat().st_size,
            "archive_mtime": datetime.fromtimestamp(archive.stat().st_mtime).strftime("%Y-%m-%dT%H:%M:%S"),
            "archive_date": archive_date,
            "file_count": len(file_entries),
            "extracted_file_count": len(all_files),
            "extraction_ok": True,
            "extraction_method": method,
            "duplicate_hash": sha256_file(archive),
            "content_file_list_hash": hashlib.sha256(
                "\n".join(sorted(file_hashes)).encode()).hexdigest(),
            "nested_archives": nested,
            "notes": notes,
            "notes_raw": self.notes_raw(stem, notes),
            "race_codes": self.race_codes(stem, notes, players),
            "players": players,
            "report_files": report_files,
            "saved_text_files": saved_count,
            "text_files": text_files,
            "binary_files": significant,
            "binary_other_counts": dict(sorted(other_counts.items())),
            "db_files": [b["path"] for b in binary_files
                         if re.match(r".*VPA\d*\.DB\d?$", Path(b["path"]).name, re.IGNORECASE)],
            "race_mentions": race_mentions[:120],
        }
        self.archives[stem] = result
        if not self.args.keep_tmp:
            shutil.rmtree(work, ignore_errors=True)
        return result

    # ---- notes helpers -------------------------------------------------
    def collect_notes(self, stem: str) -> dict:
        notes = {}
        for src, parsed in self.notes_data.items():
            entries = [e for e in parsed["entries"]
                       if norm_stem_key(e.get("matched_archive_stem") or "") == norm_stem_key(stem)]
            for e in entries:
                e["matched_fuzzy"] = e.get("matched_archive_stem") != stem
            notes[src] = {"header": parsed["header"], "entries": entries}
        return notes

    def notes_raw(self, stem: str, notes: dict) -> str:
        parts = []
        for src in ("files_bbs", "descript_ion"):
            for e in notes.get(src, {}).get("entries", []):
                parts.append("%s:%d %s %s" % (src, e["line"], e["filename_raw"],
                                              e["description_raw"]))
        return "\n".join(parts)

    def race_codes(self, stem: str, notes: dict, players: list[dict]) -> list[int]:
        codes = []
        for src in ("files_bbs", "descript_ion"):
            for e in notes.get(src, {}).get("entries", []):
                for c in e["race_codes"]:
                    if c not in codes:
                        codes.append(c)
        for p in players:
            c = p.get("race_code")
            if c and c not in codes:
                codes.append(c)
        return codes


# --------------------------------------------------------------------------
# Pass 2: prose / config scan with the global name dictionary
# --------------------------------------------------------------------------

def build_name_regex(names: dict[str, dict]) -> re.Pattern | None:
    alternatives = []
    for key, info in names.items():
        name = info["name"]
        if len(name) < 3:
            continue
        if len(name) == 3 and name.isupper() and " " not in name:
            continue  # AR, MB, SM ... too ambiguous in prose
        alternatives.append(re.escape(name))
    if not alternatives:
        return None
    alternatives.sort(key=len, reverse=True)
    return re.compile(r"(?<![0-9A-Za-zА-Яа-яЁё])(?:%s)(?![0-9A-Za-zА-Яа-яЁё])" %
                      "|".join(alternatives), re.IGNORECASE)


PLAY_KEYWORDS = re.compile(
    r"играл|играет|играла|играли|игрок|игрока|игроки|player|players|"
    r"замена|заменял|место|vs|отч[её]т|report|winner|побед|занял|duel|дуэл",
    re.IGNORECASE)

PLAYERS_LINE_RE = re.compile(r"^\s*[^:]{2,20}:\s+\S")


def filter_host_races(text: str, races: list[dict]) -> list[dict]:
    """Drop race words that are part of 'Хост-робот' / 'Host ...' phrases."""
    out = []
    for r in races:
        ctx = text[max(0, r["start"] - 15):r["end"] + 10].lower()
        if "хост" in ctx or "host" in ctx:
            continue
        out.append(r)
    return out


def scan_prose(entry: dict, name_re: re.Pattern | None) -> list[dict]:
    """Pair known names with race words in the same sentence."""
    if name_re is None:
        return []
    text = entry["text"]
    rel = entry["path"]
    out = []
    # sentence-ish chunks with offsets
    for chunk in re.finditer(r"[^\n]+(?:\n(?!\s*\n)[^\n]+)*", text):
        s = chunk.group(0)
        if len(s) > 3000:
            s = s[:3000]
        base = chunk.start()
        if "\n" in s and any(MULTISCORE_ROW_RE.match(l) for l in s.splitlines()):
            s = "\n".join("" if MULTISCORE_ROW_RE.match(l) else l for l in s.splitlines())
        if PLAYERS_LINE_RE.match(s.strip()) and race_from_text(s.split(":")[0]):
            continue  # a players-file style line is parsed structurally elsewhere
        races = filter_host_races(s, race_from_text(s))
        if not races:
            continue
        names = list(name_re.finditer(s))
        if not names:
            continue
        has_kw = bool(PLAY_KEYWORDS.search(s))
        for nm in names:
            name = nm.group(0)
            nearest = min(races, key=lambda r: min(abs(r["start"] - nm.start()),
                                                  abs(r["end"] - nm.end())))
            dist = min(abs(nearest["start"] - nm.end()), abs(nm.start() - nearest["end"]))
            if dist > 160:
                continue
            if not has_kw and dist > 30:
                continue
            race = nearest["race_code"]
            line_no = text[:base + nm.start()].count("\n") + 1
            out.append({
                "race_code": race, "race_ru": RACE_RU[race], "race_en": RACE_EN[race],
                "player_name": name, "name_raw": name, "aliases": [name],
                "role": "mentioned_player",
                "evidence_type": "prose_proximity",
                "confidence": "high" if has_kw and dist <= 25 else "medium",
                "source": "internal_report", "source_file": rel,
                "line": line_no, "fragment": norm_space(s)[:300],
            })
    return out


def scan_config_known_names(entry: dict, name_re: re.Pattern | None) -> list[dict]:
    if name_re is None:
        return []
    rel, text = entry["path"], entry["text"]
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if not re.search(r"для|player|owner|user|name|race|игрок", line, re.IGNORECASE):
            continue
        for m in name_re.finditer(line):
            name = m.group(0)
            out.append({
                "race_code": None, "race_ru": None, "race_en": None,
                "player_name": name, "name_raw": name, "aliases": [name],
                "role": "owner", "evidence_type": "config_named_mention",
                "confidence": "medium", "source": "internal_report",
                "source_file": rel, "line": lineno, "fragment": line[:300],
            })
    return out


def scan_db_strings(strings, name_map: dict[str, str]) -> list[dict]:
    """Search collected binary strings for known player names."""
    tokens = []
    for key, name in name_map.items():
        parts = [p for p in re.split(r"\s+", name) if len(p) >= 4]
        for p in parts:
            tokens.append((p, name))
    tokens.sort(key=lambda x: len(x[0]), reverse=True)
    hits = []
    seen = set()
    for rel, offset, s in strings:
        low = s.lower()
        for token, full in tokens:
            if token.lower() in low:
                k = (rel, full)
                if k in seen:
                    continue
                seen.add(k)
                hits.append({"file": rel, "offset": offset, "token": token,
                             "name": full, "string": s[:120]})
                break
    return hits[:40]


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--archives-dir", type=Path, default=DEFAULT_ARCHIVES)
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    p.add_argument("--tmp-dir", type=Path, default=DEFAULT_TMP)
    p.add_argument("--only", default=None,
                   help="comma-separated archive stems (default: all)")
    p.add_argument("--keep-tmp", action="store_true",
                   help="keep extracted files in the temp directory")
    p.add_argument("--no-extract", action="store_true",
                   help="reuse existing temp dirs instead of extracting")
    p.add_argument("--quiet", action="store_true")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    archives_dir = args.archives_dir.resolve()
    args.out_dir = args.out_dir.resolve()
    args.tmp_dir = args.tmp_dir.resolve()
    args.tmp_dir.mkdir(parents=True, exist_ok=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    archives = sorted(archives_dir.glob("*.7z"), key=lambda p: p.name.lower())
    if args.only:
        wanted = {s.strip().lower() for s in args.only.split(",") if s.strip()}
        archives = [a for a in archives if a.stem.lower() in wanted]
    if not archives:
        print("No archives found in %s" % archives_dir, file=sys.stderr)
        return 2

    inv = Inventory(args)

    # notes are parsed first: their header aliases feed everything else
    inv.notes_data = {}
    # match notes against *all* archives on disk, even when --only is used
    archives_stems = {a.stem.lower(): a.stem for a in archives_dir.glob("*.7z")}
    archives_stems_norm = {norm_stem_key(k): v for k, v in archives_stems.items()}
    files_bbs_path = archives_dir / "FILES.BBS"
    descript_path = archives_dir / "DESCRIPT.ION"
    if files_bbs_path.exists():
        inv.notes_data["files_bbs"] = parse_notes(
            files_bbs_path, "files_bbs", archives_stems, archives_stems_norm)
    if descript_path.exists():
        shared_header = (inv.notes_data.get("files_bbs") or {}).get("header")
        inv.notes_data["descript_ion"] = parse_notes(
            descript_path, "descript_ion", archives_stems, archives_stems_norm,
            header_override=shared_header)
    for parsed in inv.notes_data.values():
        for e in parsed["entries"]:
            for m in e["mentions"]:
                inv.register_name(m.get("player_name"), e["source"])
                inv.register_name(m.get("name_raw"), e["source"])

    # pass 1: extract and structured parse
    for i, archive in enumerate(archives, 1):
        if not args.quiet:
            print("[%3d/%3d] %s" % (i, len(archives), archive.name), file=sys.stderr)
        if args.no_extract and not (args.tmp_dir / archive.stem).exists():
            inv.extraction_errors.append({"archive": archive.stem,
                                          "error": "temp dir missing (--no-extract)"})
            continue
        inv.process_archive(archive)

    # pass 2: prose and config scan with the global name dictionary
    name_re = build_name_regex(inv.global_names)
    for stem, entries in inv.texts.items():
        result = inv.archives.get(stem)
        if not result:
            continue
        for entry in entries:
            cands = []
            if entry["category"] in ("report", "doc", "unknown_text"):
                cands = scan_prose(entry, name_re)
            elif entry["category"] == "config":
                cands = scan_config_known_names(entry, name_re)
            for c in cands:
                add_candidate(result["players"], c)
        # binary DB strings
        if inv.db_strings.get(stem):
            name_map = {k: v["name"] for k, v in inv.global_names.items()}
            hits = scan_db_strings(inv.db_strings[stem], name_map)
            result["db_string_hits"] = hits

    # a few derived fields
    for stem, result in inv.archives.items():
        result["players"] = merge_raceless_candidates(result.get("players", []))
        # race codes may come from candidates discovered in pass 2
        result["race_codes"] = inv.race_codes(stem, result.get("notes", {}), result["players"])
        named = [p for p in result.get("players", []) if is_playerish(p)]
        result["player_candidates_named"] = len(named)
        result["player_names_named"] = sorted({p["player_name"] for p in named},
                                              key=str.lower)
        result["player_candidates_total"] = len(result.get("players", []))
        result["db_string_hits"] = result.get("db_string_hits", [])
        if result.get("players"):
            result["players"].sort(key=lambda p: (p.get("race_code") or 99,
                                                  name_key(p.get("player_name") or ""),
                                                  p.get("evidence_type") or ""))

    data = build_output(inv, args)
    out_json = args.out_dir / "archive_inventory.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    write_markdown(data, args.out_dir / "REPORT_ARCHIVES.md", args)
    if not args.quiet:
        print("Wrote %s" % out_json, file=sys.stderr)
        print("Wrote %s" % (args.out_dir / "REPORT_ARCHIVES.md"), file=sys.stderr)
    return 0


# --------------------------------------------------------------------------
# Output assembly
# --------------------------------------------------------------------------

def build_output(inv: Inventory, args) -> dict:
    archives = OrderedDict(sorted(inv.archives.items(), key=lambda kv: kv[0].lower()))
    files_bbs = inv.notes_data.get("files_bbs", {"header": {}, "entries": []})
    descript_ion = inv.notes_data.get("descript_ion", {"header": {}, "entries": []})
    named_archives = [s for s, a in archives.items() if a.get("player_candidates_named")]
    notes_archives = [s for s, a in archives.items() if a.get("notes_raw")]
    race_code_archives = [s for s, a in archives.items() if a.get("race_codes")]
    report_archives = [s for s, a in archives.items() if a.get("report_files")]
    no_data = [s for s, a in archives.items()
               if not a.get("notes_raw") and not a.get("race_codes")
               and not a.get("report_files") and not a.get("players")]
    # duplicates
    by_hash = defaultdict(list)
    for s, a in archives.items():
        by_hash[a.get("duplicate_hash")].append(s)
    duplicates = [sorted(v) for v in by_hash.values() if len(v) > 1]
    # same stem ignoring case
    by_stem = defaultdict(list)
    for s in archives:
        by_stem[s.lower()].append(s)
    stem_groups = [sorted(v) for v in by_stem.values() if len(v) > 1]
    stem_analysis = []
    for group in stem_groups:
        if len(group) < 2:
            continue
        a, b = group[0], group[1]
        ha = inv.file_hashes.get(a, {})
        hb = inv.file_hashes.get(b, {})
        common = sorted(set(ha) & set(hb))
        identical = [p for p in common if ha[p] and ha[p] == hb[p]]
        stem_analysis.append({
            "archives": group,
            "sha256_equal": archives[a].get("duplicate_hash") == archives[b].get("duplicate_hash"),
            "common_files": len(common),
            "identical_common_files": len(identical),
            "differing_common_files": [p for p in common if p not in identical][:20],
            "only_in_%s" % a: sorted(set(ha) - set(hb))[:20],
            "only_in_%s" % b: sorted(set(hb) - set(ha))[:20],
        })
    # near-duplicate stems (same name ignoring punctuation: hhh97b-a vs HHH97B_A)
    def basename_hash_map(stem):
        m = defaultdict(set)
        for rel, h in inv.file_hashes.get(stem, {}).items():
            m[Path(rel).name.lower()].add(h)
        return m

    norm_groups = defaultdict(list)
    for s in archives:
        norm_groups[re.sub(r"[^a-z0-9]", "", s.lower())].append(s)
    near_dupes = []
    for key, group in norm_groups.items():
        if len(group) < 2:
            continue
        group = sorted(group)
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                ma, mb = basename_hash_map(a), basename_hash_map(b)
                common = sorted(set(ma) & set(mb))
                identical = [n for n in common if ma[n] & mb[n]]
                near_dupes.append({
                    "archives": [a, b],
                    "outer_sha256_equal": archives[a].get("duplicate_hash") == archives[b].get("duplicate_hash"),
                    "common_basenames": len(common),
                    "identical_basenames": len(identical),
                    "differing_basenames": [n for n in common if n not in identical][:20],
                    "only_in_%s" % a: sorted(set(ma) - set(mb))[:25],
                    "only_in_%s" % b: sorted(set(mb) - set(ma))[:25],
                })
    # notes duplicates / unmatched
    all_entries = []
    for src, parsed in (("files_bbs", files_bbs), ("descript_ion", descript_ion)):
        for e in parsed["entries"]:
            if not e.get("matched_archive_stem"):
                all_entries.append({"source": src, "line": e["line"],
                                    "filename": e["filename_raw"]})
    note_dupes = []
    seen = defaultdict(list)
    for src, parsed in (("files_bbs", files_bbs), ("descript_ion", descript_ion)):
        for e in parsed["entries"]:
            if e.get("matched_archive_stem"):
                seen[(e["matched_archive_stem"], norm_space(e["description_raw"]).lower())].append(
                    "%s:%d" % (src, e["line"]))
    for k, v in seen.items():
        if len(v) > 1:
            note_dupes.append({"archive": k[0], "entries": v})
    # ambiguities
    ambiguities = []
    for s, a in archives.items():
        for e in a.get("notes", {}).get("files_bbs", {}).get("entries", []) + \
                a.get("notes", {}).get("descript_ion", {}).get("entries", []):
            if len(e.get("owner_race_codes") or []) > 1:
                ambiguities.append({"archive": s, "issue": "multi_race_note",
                                    "detail": e["description_raw"][:160]})
            if e.get("race_codes") and not e.get("mentions"):
                ambiguities.append({"archive": s, "issue": "race_without_player_name",
                                    "detail": e["description_raw"][:160]})
        for p in a.get("players", []):
            if p.get("player_name") and not p.get("race_code"):
                ambiguities.append({"archive": s, "issue": "player_without_race",
                                    "detail": "%s (%s)" % (p["player_name"], p.get("source_file"))})
        if not a.get("notes_raw") and not a.get("player_candidates_named"):
            ambiguities.append({"archive": s, "issue": "no_notes_no_named_player",
                                "detail": "только внутренние файлы/расы"})
    # unresolved aliases
    unresolved = {}
    for src, parsed in (("files_bbs", files_bbs), ("descript_ion", descript_ion)):
        for e in parsed["entries"]:
            for m in e.get("mentions", []):
                raw = m.get("name_raw")
                aliases = m.get("aliases") or []
                if raw and len(aliases) <= 1 and raw.upper() == raw and len(raw) <= 4:
                    unresolved.setdefault(raw, set()).add(src)
    header_aliases = files_bbs.get("header", {}).get("abbreviations", {})
    for raw, info in header_aliases.items():
        if not info.get("expansion"):
            unresolved.setdefault(raw, set()).add("files_bbs_header")
    # races only / conflicts
    race_only = [s for s, a in archives.items()
                 if a.get("race_codes") and not a.get("player_candidates_named")]
    # encodings
    converted = []
    for s, texts in inv.texts.items():
        for t in texts:
            if t["encoding"] in ("cp866", "cp1251") and t["saved"]:
                converted.append({"archive": s, "file": t["path"], "encoding": t["encoding"]})
    summary = {
        "archives_total": len(archives),
        "archives_extracted_ok": sum(1 for a in archives.values() if a.get("extraction_ok")),
        "archives_with_notes": len(notes_archives),
        "archives_with_files_bbs_notes": sum(1 for a in archives.values()
                                            if a.get("notes", {}).get("files_bbs", {}).get("entries")),
        "archives_with_descript_ion_notes": sum(1 for a in archives.values()
                                               if a.get("notes", {}).get("descript_ion", {}).get("entries")),
        "archives_with_race_codes": len(race_code_archives),
        "archives_with_internal_reports": len(report_archives),
        "archives_with_named_players": len(named_archives),
        "archives_without_any_data": no_data,
        "archives_race_only": race_only,
        "players_named_total": sum(a.get("player_candidates_named", 0) for a in archives.values()),
        "unique_player_names": sorted({p["player_name"] for a in archives.values()
                                       for p in a.get("players", []) if is_playerish(p)},
                                      key=str.lower),
        "text_files_total": sum(len(v) for v in inv.texts.values()),
        "text_files_saved": sum(a.get("saved_text_files", 0) for a in archives.values()),
        "encodings": dict(sorted(inv.encodings.items())),
        "encodings_converted_files": converted[:200],
        "duplicates_by_sha256": duplicates,
        "duplicate_notes": note_dupes,
        "duplicate_stem_analysis": stem_analysis,
        "near_duplicate_stem_analysis": near_dupes,
        "unmatched_note_entries": all_entries,
        "unresolved_aliases": {k: sorted(v) for k, v in sorted(unresolved.items())},
        "ambiguities": ambiguities,
        "extraction_errors": inv.extraction_errors,
        "race_nm_order_confirmed": sum(1 for r in inv.race_nm_observations if r["order_ok"]),
        "race_nm_files_checked": len(inv.race_nm_observations),
        "race_nm_slots_matching_canonical": sum(r.get("matches_canonical", 0)
                                                for r in inv.race_nm_observations),
    }
    return {
        "meta": {
            "generated": now_iso(),
            "script": "scripts/archive_inventory.py",
            "archives_dir": str(args.archives_dir),
            "tmp_dir": str(args.tmp_dir),
            "only": args.only,
            "race_reference": {
                "canonical_en": RACE_EN,
                "canonical_ru": RACE_RU,
                "race_nm_observed": inv.race_nm_observations[:20],
            },
        },
        "archives": archives,
        "files_bbs": files_bbs,
        "descript_ion": descript_ion,
        "summary": summary,
    }


# --------------------------------------------------------------------------
# Markdown report
# --------------------------------------------------------------------------

def md_cell(s, limit=80) -> str:
    s = norm_space(str(s if s is not None else ""))
    s = s.replace("|", "\\|")
    return s if len(s) <= limit else s[:limit - 1] + "…"


def fmt_candidates(archive: dict, limit: int = 6) -> str:
    parts = []
    for p in archive.get("players", [])[:limit]:
        label = ("[%02d] " % p["race_code"]) if p.get("race_code") else ""
        name = p.get("player_name") or "(имя не указано)"
        roles = p.get("roles") or []
        if "host" in roles and len(roles) == 1:
            name += " (host)"
        parts.append(label + name)
    return "; ".join(parts) or "—"


def write_markdown(data: dict, path: Path, args):
    archives = data["archives"]
    summary = data["summary"]
    lines = []
    add = lines.append
    add("# Инвентаризация архивов VPA (`vpa_db_top_bases`)")
    add("")
    add("Сгенерировано `scripts/archive_inventory.py` — %s." % data["meta"]["generated"])
    add("")
    add("## Роадмап")
    add("")
    add("| Этап/пункт | Статус | Комментарий/зависимости |")
    add("|---|---|---|")
    add("| Инвентаризация 100 архивов | Done | размер, даты, sha256, вложенные архивы |")
    add("| Декодирование текстов в UTF-8 | Done | UTF-8 / CP866 / CP1251, копии в `decoded_text/` |")
    add("| Разбор FILES.BBS и DESCRIPT.ION | Done | race codes, ники, свободный текст |")
    add("| Внутренние отчёты и README | Done | players, otchet, REPORT, 0TCHET, таблицы участников |")
    add("| Кандидаты «раса — игрок» | Done | с source_file, evidence, confidence |")
    add("| `players.txt` в каждом архиве | Очередь | следующий этап, здесь не создаётся |")
    add("| Веб-страница баз/игроков | Очередь | зависит от `players.txt` и базы рейтингов |")
    add("")
    add("## Ключевые цифры")
    add("")
    add("| Показатель | Значение |")
    add("|---|---|")
    for label, key in [
        ("Архивов всего", "archives_total"),
        ("Распаковано успешно", "archives_extracted_ok"),
        ("С notes (FILES.BBS или DESCRIPT.ION)", "archives_with_notes"),
        ("Из них FILES.BBS", "archives_with_files_bbs_notes"),
        ("Из них DESCRIPT.ION", "archives_with_descript_ion_notes"),
        ("С race codes", "archives_with_race_codes"),
        ("С внутренними отчётами", "archives_with_internal_reports"),
        ("С именованными игроками", "archives_with_named_players"),
        ("Кандидатов-игроков всего", "players_named_total"),
        ("Текстовых файлов", "text_files_total"),
        ("Сохранено UTF-8 текстов", "text_files_saved"),
    ]:
        add("| %s | %s |" % (label, summary.get(key)))
    add("| Уникальных имён игроков | %d |" % len(summary["unique_player_names"]))
    add("")
    add("Кодировки текстовых файлов: %s." %
        ", ".join("%s — %d" % (k, v) for k, v in summary["encodings"].items()))
    add("")
    add("RACE.NM: разобрано %d файл(ов), порядок 11 слотов подтверждён у %d; "
        "совпадений коротких имён с классическими — %d." %
        (summary.get("race_nm_files_checked", 0),
         summary.get("race_nm_order_confirmed", 0),
         summary.get("race_nm_slots_matching_canonical", 0)))
    add("")
    add("## Архивы с notes")
    add("")
    add("| Архив | Notes (расы/ники) | Внутренние отчёты | Кандидаты (раса → игрок) |")
    add("|---|---|---|---|")
    for stem, a in archives.items():
        if not a.get("notes_raw"):
            continue
        note_bits = []
        for src in ("files_bbs", "descript_ion"):
            for e in a.get("notes", {}).get(src, {}).get("entries", []):
                note_bits.append("%s: %s" % (src.replace("_", "."), e["description_raw"]))
        add("| `%s` | %s | %s | %s |" % (
            stem, md_cell("; ".join(note_bits), 90),
            md_cell(", ".join(a.get("report_files", [])[:4]) or "—", 60),
            md_cell(fmt_candidates(a), 90)))
    add("")
    add("## Архивы без notes (только внутренние источники)")
    add("")
    add("| Архив | Внутренние отчёты | Кандидаты (раса → игрок) | Race mentions |")
    add("|---|---|---|---|")
    for stem, a in archives.items():
        if a.get("notes_raw"):
            continue
        add("| `%s` | %s | %s | %s |" % (
            stem, md_cell(", ".join(a.get("report_files", [])[:5]) or "—", 60),
            md_cell(fmt_candidates(a), 90),
            md_cell(", ".join(str(m.get("race_code")) for m in a.get("race_mentions", [])[:8]), 40)))
    add("")
    add("## Пробелы и неоднозначности")
    add("")
    if summary["archives_without_any_data"]:
        add("Архивы без каких-либо данных: " +
            ", ".join("`%s`" % s for s in summary["archives_without_any_data"]) + ".")
    else:
        add("Архивов совсем без данных нет.")
    if summary["archives_race_only"]:
        add("")
        add("Известна раса, но нет игрока с уверенностью medium/high: " +
            ", ".join("`%s`" % s for s in summary["archives_race_only"]) +
            " (низкоуверенные упоминания имён могут быть в таблицах выше).")
    if summary["unresolved_aliases"]:
        add("")
        add("Неразвёрнутые ники (нет полного имени в шапке FILES.BBS): " +
            ", ".join("`%s`" % k for k in summary["unresolved_aliases"]) + ".")
    if summary["ambiguities"]:
        add("")
        counts = Counter(a["issue"] for a in summary["ambiguities"])
        add("По типам: " + ", ".join("%s — %d" % (k, v) for k, v in sorted(counts.items())) + ".")
        add("")
        add("| Архив | Проблема | Детали |")
        add("|---|---|---|")
        for amb in summary["ambiguities"][:40]:
            add("| `%s` | %s | %s |" % (amb["archive"], amb["issue"],
                                       md_cell(amb.get("detail"), 100)))
        if len(summary["ambiguities"]) > 40:
            add("")
            add("… ещё %d записей — полный список в `archive_inventory.json`." %
                (len(summary["ambiguities"]) - 40))
    add("")
    add("Дубли по sha256: %s." %
        (", ".join(" / ".join("`%s`" % x for x in g) for g in summary["duplicates_by_sha256"])
         or "нет"))
    for sa in summary["duplicate_stem_analysis"]:
        add("")
        add("Одинаковые имена без учёта регистра: %s." %
            " vs ".join("`%s`" % x for x in sa["archives"]))
        add("- sha256 архивов совпадает: %s" % ("да" if sa["sha256_equal"] else "нет"))
        add("- общих файлов: %d, из них идентичных: %d" %
            (sa["common_files"], sa["identical_common_files"]))
        if sa["differing_common_files"]:
            add("- отличаются: %s" % ", ".join("`%s`" % p for p in sa["differing_common_files"]))
        for k, v in sa.items():
            if k.startswith("only_in_") and v:
                add("- %s: %s" % (k, ", ".join("`%s`" % p for p in v)))
    for sa in summary.get("near_duplicate_stem_analysis", []):
        add("")
        add("Похожие имена (без пунктуации): %s." %
            " vs ".join("`%s`" % x for x in sa["archives"]))
        add("- sha256 архивов совпадает: %s" % ("да" if sa["outer_sha256_equal"] else "нет"))
        add("- общих имён файлов (по basename): %d, из них с идентичным содержимым: %d" %
            (sa["common_basenames"], sa["identical_basenames"]))
        if sa["differing_basenames"]:
            add("- отличаются: %s" % ", ".join("`%s`" % p for p in sa["differing_basenames"]))
        for k, v in sa.items():
            if k.startswith("only_in_") and v:
                add("- %s: %s" % (k, ", ".join("`%s`" % p for p in v)))
        if sa["common_basenames"] and sa["common_basenames"] == sa["identical_basenames"]:
            add("- Вывод: это одна и та же база, по-разному упакованная; общие файлы "
                "побайтово идентичны, отличаются только составом/упаковкой.")
    add("")
    add("## Кодировки")
    add("")
    if summary["encodings_converted_files"]:
        add("Файлы, перекодированные из старой кодировки (CP866/CP1251):")
        add("")
        add("| Архив | Файл | Кодировка |")
        add("|---|---|---|")
        for c in summary["encodings_converted_files"]:
            add("| `%s` | `%s` | %s |" % (c["archive"], c["file"], c["encoding"]))
    else:
        add("Все текстовые файлы уже были в UTF-8 (или UTF-16 с BOM) — файлов в CP866/CP1251 не найдено.")
    add("")
    add("## Бинарные VPA*.DB и другие бинарники")
    add("")
    add("Бинарные базы (VPA*.DB) не сохранялись в `decoded_text/`: это игровые базы, а не отчёты. "
        "Их строки проверены на известные имена игроков; результат — в `db_string_hits` каждого архива в JSON.")
    hits = [(s, a["db_string_hits"]) for s, a in archives.items() if a.get("db_string_hits")]
    add("")
    add("Найдено совпадений имён в строках DB: %d архив(ов)." % len(hits))
    if hits:
        for s, h in hits[:30]:
            add("- `%s`: %s" % (s, "; ".join("%s (%s)" % (x["name"], x["file"]) for x in h[:3])))
    add("")
    add("## Оценка полноты")
    add("")
    add("Notes покрывают %d из %d архивов; внутренние отчёты найдены в %d; "
        "именованные игроки извлечены для %d архивов. Оставшиеся архивы — в основном "
        "технические базы VPA с turn-файлами без списков игроков; для них известна "
        "только раса из отчётов ходов или ничего." %
        (summary["archives_with_notes"], summary["archives_total"],
         summary["archives_with_internal_reports"], summary["archives_with_named_players"]))
    add("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())

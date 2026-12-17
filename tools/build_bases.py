#!/usr/bin/env python3
"""Build the consolidated VPA bases dataset (data/bases.json) and stage players.txt.

Reads the archive inventory and the REPORTS index produced by the earlier
pipeline stages, consolidates the noisy player candidates into a trustworthy
per-archive participant list, matches names against the historical R-LIST DB
(``VGAP_Rlist_db/rlist.db``, read-only through ``scripts/rlist_match.py``) and
writes:

* ``data/bases.json`` -- one record per archive in ``vpa_db_top_bases/``;
* ``data/reports.json`` -- normalised REPORTS artifacts and their mapping;
* ``build/players_txt/<stem>.txt`` -- staged ``players.txt`` for every archive;
* ``build/PLAYERS_REPORT.md`` -- human-readable audit report;
* ``analysis/players/players_audit.json`` -- machine audit of every candidate;
* ``build/players_index.json`` -- archive sha256 + expected players.txt for apply.

Only the Python 3 standard library is used.  Nothing in
``vpa_db_top_bases/``, ``analysis/archives/`` or ``analysis/reports/`` is
modified; the script only reads them.

Usage::

    python3 scripts/build_bases.py            # build everything
    python3 scripts/build_bases.py --check    # build, then validate all outputs
    python3 scripts/build_bases.py --check-only
"""

from __future__ import annotations

import argparse
import collections
import datetime as _dt
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(MODULE_DIR)
if MODULE_DIR not in sys.path:
    sys.path.insert(0, MODULE_DIR)

import rlist_match as rm  # noqa: E402

STATE_DIR = os.path.join(PROJECT_ROOT, "tools", ".state")
INVENTORY_PATH = os.path.join(STATE_DIR, "analysis", "archives", "archive_inventory.json")
REPORTS_INDEX_PATH = os.path.join(MODULE_DIR, "assets", "reports_index.json")
REPORT_LINKS_PATH = os.path.join(MODULE_DIR, "assets", "report_links_final.json")
DECODED_DIR = os.path.join(STATE_DIR, "analysis", "archives", "decoded_text")
ARCHIVES_DIR = os.path.join(PROJECT_ROOT, "vpa_db_top_bases")

OUT_BASES = os.path.join(PROJECT_ROOT, "data", "bases.json")
OUT_REPORTS = os.path.join(PROJECT_ROOT, "data", "reports.json")
OUT_PLAYERS_DIR = os.path.join(STATE_DIR, "build", "players_txt")
OUT_REPORT_MD = os.path.join(STATE_DIR, "build", "PLAYERS_REPORT.md")
OUT_AUDIT = os.path.join(STATE_DIR, "build", "players_audit.json")
OUT_INDEX = os.path.join(STATE_DIR, "build", "players_index.json")
ARCHIVE_URI_ROOT = "vpa_db_top_bases"

#: Dates after this year are treated as broken metadata (mtime of copied files),
#: not as a real archive date.
MAX_PLAUSIBLE_YEAR = 2010

# ---------------------------------------------------------------------------
# Race names
# ---------------------------------------------------------------------------

DEFAULT_RACES = {
    1: ("Федерация", "Federation"),
    2: ("Ящеры", "Lizard"),
    3: ("Птицы", "Bird Man"),
    4: ("Фашисты", "Fascist"),
    5: ("Пираты", "Privateer"),
    6: ("Киборги", "Cyborg"),
    7: ("Кристалл", "Crystalline"),
    8: ("Империя", "Empire"),
    9: ("Роботы", "Robotic"),
    10: ("Ребелы", "Rebel"),
    11: ("Колонисты", "Colonial"),
}

# All spellings seen in reports/tables -> race code.
RACE_LOOKUP = {
    # English canonical / short
    "federation": 1, "fed": 1, "feds": 1, "solar federation": 1,
    "lizard": 2, "lizards": 2, "lizard alliance": 2, "gorn": 2, "gorns": 2,
    "bird man": 3, "birdman": 3, "birdmen": 3, "bird men": 3, "birds": 3, "romulan": 3, "romulans": 3,
    "fascist": 4, "fascists": 4, "fascist empire": 4, "klingon": 4, "klingons": 4,
    "privateer": 5, "privateers": 5, "privateer bands": 5, "orion": 5, "orions": 5,
    "cyborg": 6, "cyborgs": 6, "borg": 6, "borgs": 6,
    "crystalline": 7, "crystall": 7, "crystal": 7, "crystals": 7, "crystalline confederation": 7, "tholian": 7, "tholians": 7,
    "empire": 8, "evil empire": 8, "imperial": 8, "imperials": 8, "evil": 8, "the evil empire": 8,
    "robotic": 9, "robot": 9, "robots": 9, "robotic imperium": 9, "cylon": 9, "cylons": 9,
    "rebel": 10, "rebels": 10, "rebel confederation": 10,
    "colonial": 11, "colonials": 11, "colonies": 11, "the colonies": 11, "colonists": 11,
    # Russian
    "федерация": 1, "фед": 1, "феды": 1,
    "ящеры": 2, "ящер": 2, "ящерки": 2,
    "птицы": 3, "птиц": 3, "птица": 3, "бирдмен": 3, "бирд": 3, "птички": 3,
    "фашисты": 4, "фашист": 4, "фаш": 4, "фаша": 4, "фашу": 4, "фашем": 4,
    "пираты": 5, "пират": 5, "пирату": 5,
    "киборги": 6, "киборг": 6, "киба": 6, "киб": 6, "борги": 6, "борг": 6,
    "кристалл": 7, "кристаллы": 7, "кристал": 7, "криса": 7,
    "империя": 8, "имперец": 8, "имперцы": 8, "ивил": 8, "эвил": 8,
    "роботы": 9, "робот": 9, "робота": 9,
    "ребелы": 10, "ребел": 10, "ребела": 10, "ребельский": 10, "мятежники": 10,
    "колонисты": 11, "колонист": 11, "колонии": 11, "колоний": 11,
}

# Words used to test whether a prose fragment explicitly pairs a race and a name.
RACE_WORDS = {}
for _word, _code in RACE_LOOKUP.items():
    RACE_WORDS.setdefault(_code, []).append(_word)
# Longest first so "bird man" wins over "bird".
for _code in RACE_WORDS:
    RACE_WORDS[_code].sort(key=len, reverse=True)

RACE_ALT = "|".join(
    sorted((re.escape(w) for w in RACE_LOOKUP), key=len, reverse=True)
)

# Nicknames that are known but have no documented expansion.
NICK_OVERRIDES = {"гарц"}
KNOWN_ALIAS_KEYS = {str(k).casefold(): v for k, v in rm.KNOWN_ALIASES.items()}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return _dt.datetime.now().replace(microsecond=0).isoformat()


def natkey(value: str):
    return [int(part) if part.isdigit() else part.casefold()
            for part in re.split(r"(\d+)", str(value))]


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path, payload, indent=1):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=indent)
        fh.write("\n")
    os.replace(tmp, path)


def _valid_archive_uri(uri, project_root):
    prefix = f"archive://{ARCHIVE_URI_ROOT}/"
    if not isinstance(uri, str) or not uri.startswith(prefix):
        return False
    rest = uri[len(prefix):]
    archive_name, sep, member = rest.partition("::")
    if not sep or not archive_name or not member:
        return False
    if "/" in archive_name or "\\" in archive_name or not archive_name.lower().endswith(".7z"):
        return False
    if member.startswith("/") or "\\" in member or ".." in member.split("/"):
        return False
    archive_path = os.path.join(project_root, ARCHIVE_URI_ROOT, archive_name)
    return os.path.isfile(archive_path)


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def relpath(path: str) -> str:
    return os.path.relpath(path, PROJECT_ROOT)


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_archive_date(value):
    if not value:
        return None, None, None
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})", str(value))
    if not match:
        return None, None, None
    date = "-".join(match.group(i) for i in (1, 2, 3))
    year = int(match.group(1))
    return str(value), date, year


def member_modified_dates(archive_path):
    """Modified timestamps of file members, via the system 7z (best effort)."""
    seven_zip = shutil.which("7z") or shutil.which("7za")
    if not seven_zip or not os.path.exists(archive_path):
        return []
    try:
        proc = subprocess.run(
            [seven_zip, "l", "-slt", archive_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    dates = []
    current = {}
    for line in proc.stdout.splitlines():
        if not line.strip():
            if current.get("Path") and current.get("Folder") != "+" and current.get("Modified"):
                path = current["Path"]
                if not path.lower().endswith(".7z"):
                    dates.append(current["Modified"])
            current = {}
            continue
        if " = " in line:
            key, value = line.split(" = ", 1)
            current[key.strip()] = value.strip()
    if current.get("Path") and current.get("Folder") != "+" and current.get("Modified"):
        path = current["Path"]
        if not path.lower().endswith(".7z"):
            dates.append(current["Modified"])
    # Normalise "2003-12-28 20:40:46.0000000" -> "2003-12-28T20:40:46".
    normalised = []
    for value in dates:
        match = re.match(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})", value)
        if match:
            normalised.append(
                f"{match.group(1)}-{match.group(2)}-{match.group(3)}T"
                f"{match.group(4)}:{match.group(5)}:{match.group(6)}"
            )
    return normalised


def choose_archive_date(archive_path, raw_date):
    """Pick a representative archive date, ignoring obviously broken mtimes.

    The inventory takes the maximum member mtime, which is sometimes a broken
    value (2030, 2016, extraction artifacts from 2026).  When the raw year is
    later than MAX_PLAUSIBLE_YEAR, re-read the 7z listing and take the maximum
    member date not later than that year.  If nothing plausible exists, keep
    the raw value and flag it.
    """
    raw, date, year = parse_archive_date(raw_date)
    if year is None or year <= MAX_PLAUSIBLE_YEAR:
        return raw, date, year, "inventory", False, None
    candidates = [
        value for value in member_modified_dates(archive_path)
        if int(value[:4]) <= MAX_PLAUSIBLE_YEAR
    ]
    if candidates:
        best = max(candidates)
        return best, best[:10], int(best[:4]), "member_max_le_2010", False, raw
    return raw, date, year, "inventory", True, None


def clean_name(value: str) -> str:
    name = str(value or "").strip()
    name = re.sub(r"\s*\(\*\)\s*$", "", name)
    name = re.sub(r"\s+", " ", name)
    name = name.strip(" -|.,;:")
    name = re.split(r"\s+aka\s+", name, flags=re.I)[0].strip()
    return name


def clean_person_name(value: str) -> str:
    """Clean a table/roster name cell: drop address, ratings and comments."""
    name = clean_name(value)
    name = re.split(r"\s+-\s*", name)[0]
    tokens = []
    for token in name.split():
        if re.search(r"\d", token) or "@" in token:
            break
        tokens.append(token)
    return " ".join(tokens).strip()


def truncate(value, limit):
    if not isinstance(value, str):
        return value
    return value if len(value) <= limit else value[: limit - 1] + "…"


def compact_evidence(evidence, limit=260):
    keys = ("source", "source_file", "line", "evidence_type", "confidence", "fragment")
    out = {}
    for key in keys:
        if key in evidence and evidence[key] is not None:
            out[key] = truncate(evidence[key], limit) if key == "fragment" else evidence[key]
    return out


# ---------------------------------------------------------------------------
# Supplementary table / roster scanning (fills gaps of the inventory)
# ---------------------------------------------------------------------------

TABLE_A_HEADER = re.compile(r"^\s*(?:\S{2,6}>\s*)?место\s+\S*аса\s+\S*г[пp]ок", re.I)
TABLE_B_HEADER = re.compile(r"^\s*(?:\S{2,6}>\s*)?Race\s+HWs\s+Score\s+Player", re.I)
SEPARATOR_LINE = re.compile(r"^\s*(?:\S{2,6}>\s*)?[-=─]{5,}\s*$")

ROW_A = re.compile(
    r"^\s*(?:\S{2,6}>\s*)?(?P<place>\d+(?:-\d+)?)\s*[\.|\s]\s*(?P<race>"
    + RACE_ALT
    + r")\s+(?P<name>[^\d].*?)\s*$",
    re.I,
)
ROW_B = re.compile(
    r"^\s*(?:\S{2,6}>\s*)?(?P<race>"
    + RACE_ALT
    + r")\s+\d+\(\s*[+-]?\d+\)\s+\d+\(\s*[+-]?\d+\)\s+(?P<name>.+?)\s*$",
    re.I,
)
ROSTER_HEADER = re.compile(r"Роли\s+в\s+этой\s+партии\s+исполняли", re.I)
ROSTER_RACE_LINE = re.compile(r"^(?P<race>" + RACE_ALT + r")\s+(?P<name>\S.*)$", re.I)
ROSTER_CONT_LINE = re.compile(r"^\s{4,}(?P<name>[^\s].*?)\s{2,}\S")


def _scan_tables(path):
    rows = []
    mode = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.rstrip("\r\n")
            if TABLE_A_HEADER.search(line):
                mode = "A"
                continue
            if TABLE_B_HEADER.search(line):
                mode = "B"
                continue
            if mode is None:
                continue
            if not line.strip():
                continue
            if SEPARATOR_LINE.match(line):
                continue
            regex = ROW_A if mode == "A" else ROW_B
            match = regex.match(line)
            if not match:
                # A table may be followed by prose; tolerate description lines
                # in table A, otherwise leave the table mode.
                if mode == "A" and re.match(r"^\s*(?:\S{2,6}>\s*)?[А-Яа-яЁё ]{12,}", line):
                    continue
                mode = None
                continue
            race = RACE_LOOKUP.get(match.group("race").strip().lower())
            if race is None:
                continue
            name = clean_person_name(match.group("name"))
            if not name:
                continue
            rows.append(
                {
                    "race_code": race,
                    "name": name,
                    "line": lineno,
                    "evidence_type": "participants_table",
                    "fragment": line.strip(),
                    "confidence": "high",
                }
            )
    return rows


def _scan_roster(path):
    rows = []
    active = False
    current_race = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.rstrip("\r\n")
            if not active:
                if ROSTER_HEADER.search(line):
                    active = True
                continue
            if not line.strip():
                continue
            if SEPARATOR_LINE.match(line):
                continue
            match = ROSTER_RACE_LINE.match(line)
            if match:
                current_race = RACE_LOOKUP.get(match.group("race").strip().lower())
                name = clean_person_name(match.group("name"))
                if current_race and name:
                    rows.append(
                        {
                            "race_code": current_race,
                            "name": name,
                            "line": lineno,
                            "evidence_type": "participants_roster",
                            "fragment": line.strip(),
                            "confidence": "high",
                        }
                    )
                continue
            if line[:1].isspace() and current_race is not None:
                cont = ROSTER_CONT_LINE.match(line)
                if cont:
                    name = clean_person_name(cont.group("name"))
                    if name and re.search(r"[A-Za-zА-Яа-яЁё]", name):
                        rows.append(
                            {
                                "race_code": current_race,
                                "name": name,
                                "line": lineno,
                                "evidence_type": "participants_roster",
                                "fragment": line.strip(),
                                "confidence": "high",
                            }
                        )
                continue
            # A non-indented, non-race line ends the roster block.
            active = False
            current_race = None
    return rows


def scan_decoded_tables():
    """Return {stem: [row, ...]} for supplementary table/roster rows."""
    found = collections.defaultdict(list)
    if not os.path.isdir(DECODED_DIR):
        return found
    for stem in sorted(os.listdir(DECODED_DIR)):
        stem_dir = os.path.join(DECODED_DIR, stem)
        if not os.path.isdir(stem_dir):
            continue
        for dirpath, _dirnames, filenames in os.walk(stem_dir):
            for filename in sorted(filenames):
                path = os.path.join(dirpath, filename)
                member = os.path.relpath(path, stem_dir)
                if member.endswith(".txt"):
                    member = member[:-4]
                for row in _scan_tables(path):
                    row["source_file"] = member
                    found[stem].append(row)
                for row in _scan_roster(path):
                    row["source_file"] = member
                    found[stem].append(row)
    return found


# ---------------------------------------------------------------------------
# Manual, evidence-backed supplements
# ---------------------------------------------------------------------------

def _manual(stem, race, name, source_file, line, fragment, evidence_type,
            confidence="high", note=None, roles=None):
    return {
        "stem": stem,
        "race_code": race,
        "name": name,
        "source_file": source_file,
        "line": line,
        "fragment": fragment,
        "evidence_type": evidence_type,
        "confidence": confidence,
        "note": note,
        "roles": roles or ["player"],
    }


KG1_TABLE = [
    (1, "Мошник"), (2, "Подкидов"), (3, "Монахов"), (4, "Матвиевский"),
    (5, "Шевелюк"), (6, "А. Романов"), (7, "Пименов"), (8, "Рыжов"),
    (9, "Опульский"), (10, "Гаврилов"), (11, "Алексеев"),
]

MANUAL_SUPPLEMENTS = (
    [
        _manual(
            "G04P01", 11, "Николай Стребков", "players", 12,
            "Колонист: Hиколай Стребков (/9.3).",
            "players_file", "high",
            "Строка из players-файла, не попавшая в inventory.",
        ),
        _manual(
            "G04P04", 4, "Максим Попов", "otchet_Max_Popov.r4", 5,
            "Subj : g04p04 отчет убиенного фаша :) / @RealName: Максим Владимирович Попов / стандартное начало за фаша",
            "author_is_race", "high",
            "Автор отчёта сам пишет, что играл фашистом; REPORTS_utf8/G04P04~1 "
            "подтверждает авторство Максима Попова.",
        ),
    ]
    + [
        _manual(
            "kg1_9", race, name, "kg1_9/otchet_Vano_Opulsky.r9.txt", 59 + race,
            f"участники со 100% попаданием: {race} - {name}",
            "participants_roster", "high",
            "Итоговая таблица участников из отчёта робота (Vano Opulsky).",
        )
        for race, name in KG1_TABLE
    ]
    + [
        _manual(
            "ukr-6", 4, "Alex Zavgorodniy", "UKR-6/!report6.txt", 21,
            "я случайно узнал, что за Фаша играет мой друг Леша Завгородний",
            "prose_explicit", "high",
            "Явное указание расы и игрока; строка про пиво (Киборг) ниже ошибочна.",
        ),
        _manual(
            "VVH_GD_A", 6, "Victor Kachsheev", "0TCHET.GM.txt", 62,
            "Victor Kachsheev (vic@sokol.stinet.com.ru) - Cyborg - примерно с 30-го хода",
            "participants_roster", "high", "Список игроков на замену из GM-отчёта.",
        ),
        _manual(
            "VVH_GD_A", 8, "Oleg Zaharia", "0TCHET.GM.txt", 64,
            "Oleg Zaharia (2:469/134) - с ~70-го хода заменял потерявшего доступ к компьютеру Эвила",
            "participants_roster", "high", "Список игроков на замену из GM-отчёта.",
        ),
    ]
)

# PARTY.124 final report is inside the merged DMB98 archive (was in all four
# DMB98_2/4/7/X archives before the merge).
for _stem in ("DMB98",):
    MANUAL_SUPPLEMENTS += (
        _manual(_stem, 8, "Алексей Ревин", "PARTY.124.txt", 57,
                "с 28-го хода вместо Копытова вышел Алексей Ревин",
                "prose_explicit", "high", "Замена в Империи."),
        _manual(_stem, 5, "Александр Синельников", "PARTY.124.txt", 58,
                "с 30-го хода вместо Спольникова вышел Ал-др Синельников",
                "prose_explicit", "high", "Замена у Пиратов."),
        _manual(_stem, 1, "Евгений Горох", "PARTY.124.txt", 59,
                "на 57,58 ходах Белоносова подменял Евгений Горох",
                "prose_explicit", "high", "Замена в Федерации."),
        _manual(_stem, 1, "Денис Малышкин", "PARTY.124.txt", 60,
                "а с 59-го хода на замену им вышел Денис Малышкин",
                "prose_explicit", "high", "Замена в Федерации."),
    )

MANUAL_EXCLUDES = [
    {
        "stem": "ukr-6",
        "race_code": 6,
        "name_contains": "Загородний",
        "reason": "шутка/спор про пиво: Киборгом Загородний не играл, "
                  "сам отчёт ниже говорит, что это оказалось ошибкой; "
                  "реально Завгородний играл Фашистом (раса 4).",
    },
]


# ---------------------------------------------------------------------------
# Identity resolution against the R-LIST DB
# ---------------------------------------------------------------------------

def _name_tokens(name):
    text = rm.normalize_name(name or "")
    return [t for t in re.split(r"[^0-9a-z]+", text) if t]


def names_mergeable(a, b):
    """True when two R-LIST display names look like the same person."""
    ta, tb = _name_tokens(a), _name_tokens(b)
    if not ta or not tb:
        return False
    if ta[-1] == tb[-1] and difflib.SequenceMatcher(None, ta[0], tb[0]).ratio() >= 0.72:
        return True
    return difflib.SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio() >= 0.92


class IdentityResolver:
    """Match names via rlist_match and merge duplicate person spellings."""

    def __init__(self, db_path=None):
        self.db_path = db_path or rm.DEFAULT_DB
        self._match_cache = {}
        self._best_cache = {}
        self._group_cache = {}

    def best(self, person_id):
        if person_id not in self._best_cache:
            self._best_cache[person_id] = rm.best_rating(person_id, self.db_path)
        return self._best_cache[person_id]

    def _candidates(self, query):
        result = rm.match_player(query, db_path=self.db_path, limit=10)
        out = []
        for match in result["matches"]:
            if not match.get("in_db"):
                continue
            if match["confidence"] not in ("high", "medium"):
                continue
            for person_id in match["person_ids"]:
                best = self.best(person_id)
                out.append(
                    {
                        "person_id": person_id,
                        "display_name": match["display_name"],
                        "score": match["score"],
                        "confidence": match["confidence"],
                        "reason": match["reason"],
                        "best": best,
                    }
                )
        return out

    def resolve(self, query):
        """Return the merged identity for a name (or an unmatched marker)."""
        if query in self._match_cache:
            return self._match_cache[query]
        candidates = self._candidates(query)
        # Keep only candidates that are reasonable: exact/translit matches or
        # strong fuzzy ones.  Low-score fuzzy noise must not drag persons in.
        candidates = [c for c in candidates if c["score"] >= 0.72]
        if not candidates:
            result = {
                "matched": False, "person_id": None, "person_ids": [],
                "canonical_name": None,
                "rlist_name": None, "rlist_address": None,
                "match_confidence": None, "match_reason": "no rlist candidate",
                "best": None, "max": None,
            }
            self._match_cache[query] = result
            return result

        # Union-find over person ids: merge same address or near-equal names.
        parent = {c["person_id"]: c["person_id"] for c in candidates}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(x, y):
            rx, ry = find(x), find(y)
            if rx != ry:
                parent[ry] = rx

        for i, a in enumerate(candidates):
            for b in candidates[i + 1:]:
                addr_a = (a["best"] or {}).get("best_address")
                addr_b = (b["best"] or {}).get("best_address")
                if addr_a and addr_a == addr_b:
                    union(a["person_id"], b["person_id"])
                elif names_mergeable(a["display_name"], b["display_name"]):
                    union(a["person_id"], b["person_id"])

        groups = collections.defaultdict(list)
        for cand in candidates:
            groups[find(cand["person_id"])].append(cand)

        # The group of the best-scoring candidate is "the" identity.
        top = max(candidates, key=lambda c: (c["score"], -c["person_id"]))
        members = groups[find(top["person_id"])]

        best_person = min(
            members,
            key=lambda c: (
                (c["best"] or {}).get("best_rank") if (c["best"] or {}).get("best_rank") is not None else 10 ** 9,
                -((c["best"] or {}).get("best_rating") or 0),
                (c["best"] or {}).get("best_snapshot_date") or "9999",
                (c["best"] or {}).get("best_version") or 0,
            ),
        )
        best_entry = best_person["best"]
        max_person = max(
            members,
            key=lambda c: (
                ((c["best"] or {}).get("max_rating") if (c["best"] or {}).get("max_rating") is not None else -1),
                -(((c["best"] or {}).get("max_rating_rank")) or 10 ** 9),
            ),
        )
        max_entry = max_person["best"]
        confidence = "high" if any(c["confidence"] == "high" for c in members) else "medium"
        reasons = sorted({c["reason"] for c in members})
        person_ids = sorted(c["person_id"] for c in members)

        # Canonical name: rlist display name for high confidence, or for a
        # medium match only when it is a full (2+ token) name with a good score.
        canonical = None
        if confidence == "high":
            canonical = best_person["display_name"]
        else:
            can_tokens = _name_tokens(top["display_name"])
            src_tokens = _name_tokens(query)
            surname_ok = (
                can_tokens and src_tokens
                and difflib.SequenceMatcher(None, can_tokens[-1], src_tokens[-1]).ratio() >= 0.85
            )
            if top["score"] >= 0.72 and len(can_tokens) >= 2 and surname_ok:
                canonical = top["display_name"]
        # A single-token source (surname) must not be replaced by a single-token
        # rlist name of a different root (e.g. "Алексеев" -> "Alexei").
        rejected = False
        if canonical:
            src_tokens = _name_tokens(query)
            can_tokens = _name_tokens(canonical)
            if (len(src_tokens) == 1 and len(can_tokens) == 1
                    and difflib.SequenceMatcher(None, src_tokens[0], can_tokens[0]).ratio() < 0.9):
                canonical = None
                rejected = True

        if rejected:
            result = {
                "matched": False, "person_id": None, "person_ids": [],
                "canonical_name": None,
                "rlist_name": top["display_name"], "rlist_address": None,
                "match_confidence": None,
                "match_reason": f"rejected candidate {top['display_name']!r}: "
                                "single-token surname does not match",
                "best": None, "max": None,
            }
            self._match_cache[query] = result
            return result

        result = {
            "matched": True,
            "person_id": best_person["person_id"],
            "person_ids": person_ids,
            "canonical_name": canonical,
            "rlist_name": top["display_name"],
            "rlist_address": (best_entry or {}).get("best_address"),
            "match_confidence": confidence,
            "match_reason": "; ".join(reasons),
            "best": best_entry,
            "max": max_entry,
        }
        self._match_cache[query] = result
        return result


# ---------------------------------------------------------------------------
# Candidate assembly / classification
# ---------------------------------------------------------------------------

EVIDENCE_PRIORITY = {
    "players_file": 6,
    "participants_table": 6,
    "participants_roster": 6,
    "multiscore_table": 6,
    "note_alias": 5,
    "note_latin_full": 5,
    "note_expansion": 5,
    "explicit_single_name": 5,
    "author_is_race": 5,
    "prose_explicit": 5,
    "note_owner_slot": 4,
    "subject_race": 4,
    "turn_report_race": 3,
    "note_race_only": 2,
    "prose_proximity": 2,
}

ROLE_PRIORITY = {
    "player": 3, "owner": 3, "replacement": 3,
    "winner": 2, "opponent": 2,
    "mentioned_player": 1, "report_author": 1,
    "host": 0, "recipient": 0,
}


def entry_priority(entry):
    base = EVIDENCE_PRIORITY.get(entry.get("evidence_type") or "", 1)
    role = max((ROLE_PRIORITY.get(r, 0) for r in entry.get("roles") or []), default=0)
    conf = {"high": 2, "medium": 1, "low": 0}.get(entry.get("confidence"), 0)
    return (base, role, conf)


def is_unresolved_nick(name):
    text = (name or "").strip()
    if not text:
        return False
    if text.casefold() in NICK_OVERRIDES:
        return True
    key = text.casefold()
    if key in KNOWN_ALIAS_KEYS and not KNOWN_ALIAS_KEYS[key]:
        return True
    # Short all-caps token like "XX" that is not a documented expansion.
    if re.fullmatch(r"[A-ZА-ЯЁ]{2,4}", text):
        if key not in KNOWN_ALIAS_KEYS or not KNOWN_ALIAS_KEYS[key]:
            return True
    return False


def explicit_prose_pairing(entry):
    fragment = entry.get("fragment") or ""
    name = entry.get("name") or ""
    race = entry.get("race")
    if not fragment or not name or race not in RACE_WORDS:
        return False
    if re.search(r"\b(думал|подозревал|казалось|наверное|возможно|может быть|вроде|якобы)\b",
                 fragment, re.I):
        return False
    low = fragment.casefold()
    words = RACE_WORDS[race]
    if not any(word in low for word in words):
        return False
    tokens = [t for t in re.split(r"\W+", name) if len(t) >= 3]
    if not tokens:
        return False
    if not any(t.casefold() in low for t in tokens):
        return False
    for word in words:
        pos = low.find(word)
        if pos < 0:
            continue
        for token in tokens:
            tpos = low.find(token.casefold())
            if tpos >= 0 and abs(pos - tpos) <= 160:
                return True
    return False


def classify(entry):
    """Return (decision, reason) for one candidate entry."""
    name = (entry.get("name") or "").strip()
    race = entry.get("race")
    roles = set(entry.get("roles") or [])
    evidence_type = entry.get("evidence_type") or ""
    confidence = entry.get("confidence") or "low"

    if entry.get("excluded_by"):
        return "exclude", entry["excluded_by"]
    if roles and roles <= {"host"}:
        return "exclude", "host_only"
    if roles and roles <= {"recipient"}:
        return "exclude", "recipient_only"
    if is_unresolved_nick(name):
        return "unresolved", "nick_without_documented_expansion"
    if race not in DEFAULT_RACES:
        return "exclude", "race_missing"
    if not name:
        return "race_only", "race_without_player_name"
    if roles <= {"report_author"} and evidence_type not in (
        "subject_race", "players_file", "participants_table",
        "multiscore_table", "author_is_race", "participants_roster",
    ):
        return "exclude", "report_author_without_explicit_race"
    if evidence_type == "prose_proximity":
        if confidence == "high":
            return "include", "prose_high"
        if confidence == "medium" and explicit_prose_pairing(entry):
            return "include", "prose_medium_explicit_pairing"
        return "exclude", "prose_uncertain"
    if evidence_type == "explicit_single_name" and confidence == "medium":
        if explicit_prose_pairing(entry):
            return "include", "single_name_explicit_pairing"
        return "exclude", "single_name_speculative"
    if confidence == "low":
        return "exclude", "low_confidence"
    return "include", "structured_evidence"


# ---------------------------------------------------------------------------
# Dataset building
# ---------------------------------------------------------------------------

class Builder:
    def __init__(self, inventory, reports_index, tables, resolver, report_links=None):
        self.inventory = inventory
        self.reports_index = reports_index
        self.tables = tables
        self.resolver = resolver
        self.report_links = {}
        for record in (report_links or {}).get("renames") or []:
            if not record.get("attach"):
                continue
            key = (record["stem"], record.get("race_code"),
                   (record.get("player_name") or "").casefold())
            self.report_links[key] = record
        self.race_names = {}
        meta = inventory.get("meta") or {}
        ref = meta.get("race_reference") or {}
        ru = ref.get("canonical_ru") or {}
        en = ref.get("canonical_en") or {}
        for code, default in DEFAULT_RACES.items():
            self.race_names[code] = {
                "ru": ru.get(str(code)) or default[0],
                "en": en.get(str(code)) or default[1],
            }
        self.audit = {}

    # -- candidate assembly ------------------------------------------------
    def _entries_for(self, stem, archive):
        entries = []
        for idx, player in enumerate(archive.get("players") or []):
            evidence = {
                "source": player.get("source"),
                "source_file": player.get("source_file"),
                "line": player.get("line"),
                "evidence_type": player.get("evidence_type"),
                "confidence": player.get("confidence"),
                "fragment": player.get("fragment"),
            }
            entries.append(
                {
                    "origin": "inventory",
                    "origin_index": idx,
                    "name": player.get("player_name"),
                    "race": player.get("race_code"),
                    "roles": list(player.get("roles") or ([player["role"]] if player.get("role") else [])),
                    "aliases": list(player.get("aliases") or []),
                    "confidence": player.get("confidence"),
                    "evidence_type": player.get("evidence_type"),
                    "evidence": evidence,
                    "all_evidence": (player.get("all_evidence") or [])[:3],
                }
            )
        for row in self.tables.get(stem, []):
            entries.append(
                {
                    "origin": "table_scan",
                    "name": row["name"],
                    "race": row["race_code"],
                    "roles": ["player"],
                    "aliases": [],
                    "confidence": row["confidence"],
                    "evidence_type": row["evidence_type"],
                    "evidence": {
                        "source": "internal_report",
                        "source_file": row["source_file"],
                        "line": row["line"],
                        "evidence_type": row["evidence_type"],
                        "confidence": row["confidence"],
                        "fragment": row["fragment"],
                    },
                    "all_evidence": [],
                }
            )
        for item in MANUAL_SUPPLEMENTS:
            if item["stem"] != stem:
                continue
            entries.append(
                {
                    "origin": "manual",
                    "name": item["name"],
                    "race": item["race_code"],
                    "roles": list(item["roles"]),
                    "aliases": [],
                    "confidence": item["confidence"],
                    "evidence_type": item["evidence_type"],
                    "evidence": {
                        "source": "internal_report",
                        "source_file": item["source_file"],
                        "line": item["line"],
                        "evidence_type": item["evidence_type"],
                        "confidence": item["confidence"],
                        "fragment": item["fragment"],
                    },
                    "all_evidence": [],
                    "manual_note": item.get("note"),
                }
            )
        # Manual exclusions.
        for rule in MANUAL_EXCLUDES:
            if rule["stem"] != stem:
                continue
            for entry in entries:
                if entry.get("race") == rule["race_code"] and rule["name_contains"].casefold() in (entry.get("name") or "").casefold():
                    entry["excluded_by"] = "manual: " + rule["reason"]
        return entries

    # -- clustering --------------------------------------------------------
    def _identity_for(self, name):
        return self.resolver.resolve(name)

    @staticmethod
    def _name_key(name):
        return rm.normalize_name(name or "")

    def _cluster(self, entries):
        """Union-find over entries that denote the same person."""
        parent = list(range(len(entries)))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(x, y):
            rx, ry = find(x), find(y)
            if rx != ry:
                parent[ry] = rx

        identities = [self._identity_for(e["name"]) for e in entries]
        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                ii, jj = identities[i], identities[j]
                if ii["matched"] and jj["matched"] and set(ii["person_ids"]) & set(jj["person_ids"]):
                    union(i, j)
                elif self._name_key(entries[i]["name"]) == self._name_key(entries[j]["name"]):
                    union(i, j)
        clusters = collections.defaultdict(list)
        for idx in range(len(entries)):
            clusters[find(idx)].append(idx)
        return clusters, identities

    def _pick_name(self, entries):
        """Choose a display name for an unmatched cluster."""
        candidates = [e["name"] for e in entries if e.get("name")]
        if not candidates:
            return ""
        def key(name):
            tokens = re.findall(r"\S+", name)
            latin = bool(re.search(r"[A-Za-z]", name))
            return (len(tokens), latin, len(name))
        return max(candidates, key=key).strip()

    def _build_player(self, stem, race, pairs):
        best_entry = max(
            pairs,
            key=lambda pair: (entry_priority(pair[0]), pair[1]["matched"]),
        )
        members = [pair[0] for pair in pairs]
        ident = best_entry[1]
        source_names = []
        aliases = []
        roles = []
        evidence = []
        all_evidence = []
        manual_notes = []
        for entry in sorted(members, key=lambda e: entry_priority(e), reverse=True):
            if entry.get("name") and entry["name"] not in source_names:
                source_names.append(entry["name"])
            for alias in entry.get("aliases") or []:
                if alias not in aliases:
                    aliases.append(alias)
            for role in entry.get("roles") or []:
                if role not in roles:
                    roles.append(role)
            if entry.get("evidence"):
                evidence.append(compact_evidence(entry["evidence"]))
            for ev in entry.get("all_evidence") or []:
                all_evidence.append(compact_evidence(ev))
            if entry.get("manual_note"):
                manual_notes.append(entry["manual_note"])
        # Deduplicate evidence by (source_file, line, fragment prefix).
        seen = set()
        uniq_evidence = []
        for ev in evidence:
            key = (ev.get("source_file"), ev.get("line"), (ev.get("fragment") or "")[:60])
            if key in seen:
                continue
            seen.add(key)
            uniq_evidence.append(ev)
        confidence = "high" if any(e.get("confidence") == "high" for e in members) else (
            "medium" if any(e.get("confidence") == "medium" for e in members) else "low"
        )
        record = {
            "race": self.race_names[race]["ru"],
            "race_en": self.race_names[race]["en"],
            "race_code": race,
            "name": (ident["canonical_name"] if ident["matched"] and ident.get("canonical_name")
                     else self._pick_name(members)),
            "source_names": source_names,
            "aliases": [a for a in aliases if a not in source_names],
            "roles": roles,
            "confidence": confidence,
            "evidence": uniq_evidence[:6],
            "matched": bool(ident["matched"]),
            "person_id": ident["person_id"],
            "person_ids": ident["person_ids"],
            "rlist_name": ident["rlist_name"],
            "rlist_address": ident["rlist_address"],
            "match_confidence": ident["match_confidence"],
            "match_reason": ident["match_reason"],
            "best_rank": (ident["best"] or {}).get("best_rank"),
            "best_rating": (ident["best"] or {}).get("best_rating"),
            "best_version": (ident["best"] or {}).get("best_version"),
            "best_snapshot_date": (ident["best"] or {}).get("best_snapshot_date"),
            "best_archive": (ident["best"] or {}).get("best_archive"),
            "max_rating": (ident["max"] or {}).get("max_rating"),
            "max_rating_version": (ident["max"] or {}).get("max_rating_version"),
            "max_rating_date": (ident["max"] or {}).get("max_rating_date"),
            "max_rating_rank": (ident["max"] or {}).get("max_rating_rank"),
        }
        if manual_notes:
            record["manual_notes"] = manual_notes
        return record

    def build_players(self, stem, archive):
        entries = self._entries_for(stem, archive)
        included, excluded, unresolved, race_only = [], [], [], []
        for entry in entries:
            decision, reason = classify(entry)
            item = {
                "name": entry.get("name"),
                "race_code": entry.get("race"),
                "origin": entry.get("origin"),
                "evidence_type": entry.get("evidence_type"),
                "confidence": entry.get("confidence"),
                "roles": entry.get("roles") or [],
                "decision": decision,
                "reason": reason,
                "evidence": compact_evidence(entry.get("evidence") or {}),
            }
            if decision == "include":
                included.append(entry)
            elif decision == "unresolved":
                unresolved.append(item)
            elif decision == "race_only":
                race_only.append(item)
            else:
                excluded.append(item)

        # Cluster per race.
        by_race = collections.defaultdict(list)
        for entry in included:
            by_race[entry["race"]].append(entry)

        players = []
        merges = []
        for race in sorted(by_race):
            entries_race = by_race[race]
            clusters, identities = self._cluster(entries_race)
            for indices in clusters.values():
                pairs = [(entries_race[i], identities[i]) for i in indices]
                record = self._build_player(stem, race, pairs)
                record["_priority"] = max(entry_priority(pair[0]) for pair in pairs)
                players.append(record)
                if len(pairs) > 1:
                    merges.append(
                        {
                            "race_code": race,
                            "canonical": record["name"],
                            "source_names": record["source_names"],
                            "person_ids": record["person_ids"],
                        }
                    )

        # Cross-race duplicates: same person in several races of one archive.
        by_person = collections.defaultdict(list)
        for player in players:
            if player["matched"]:
                key = ("pid", min(player["person_ids"]))
            else:
                key = ("name", self._name_key(player["name"]))
            by_person[key].append(player)

        dropped = []
        final = []
        for key, group in by_person.items():
            if len(group) == 1:
                final.extend(group)
                continue
            group.sort(key=lambda p: (p["_priority"], p["confidence"] == "high"), reverse=True)
            best = group[0]
            # Keep two lines only when both races have strong explicit evidence.
            strong = [p for p in group if p["_priority"][0] >= 5]
            if len(strong) > 1:
                final.extend(strong)
                for player in group:
                    if player not in strong:
                        dropped.append({
                            "name": player["name"], "race_code": player["race_code"],
                            "reason": "duplicate person in another race with stronger evidence",
                        })
            else:
                final.append(best)
                for player in group[1:]:
                    dropped.append({
                        "name": player["name"], "race_code": player["race_code"],
                        "reason": "duplicate person in another race; kept race "
                                  f"{best['race_code']} with stronger evidence",
                    })

        for player in final:
            player.pop("_priority", None)
        final.sort(key=lambda p: (p["race_code"], p["name"].casefold()))

        lines = []
        seen_lines = set()
        for player in final:
            line = f"{player['race']} - {player['name']}"
            if line in seen_lines:
                continue
            seen_lines.add(line)
            lines.append(line)

        self.audit[stem] = {
            "included": [
                {
                    "name": p["name"], "race_code": p["race_code"],
                    "matched": p["matched"], "person_ids": p["person_ids"],
                    "source_names": p["source_names"],
                    "evidence": p["evidence"][:2],
                }
                for p in final
            ],
            "excluded": excluded,
            "unresolved": unresolved,
            "race_only": race_only,
            "cross_race_dropped": dropped,
            "merges": merges,
            "unmatched": [p["name"] for p in final if not p["matched"]],
        }
        return final, lines, unresolved, race_only

    def _match_player_name(self, player, target_name):
        target = str(target_name or "").strip().casefold().replace("ё", "е").replace("_", " ")
        target = re.sub(r"\s+", " ", target).strip()
        if not target:
            return False
        names = [player.get("name"), player.get("rlist_name")]
        names.extend(player.get("aliases") or [])
        names.extend(player.get("source_names") or [])
        for name in names:
            cand = str(name or "").strip().casefold().replace("ё", "е")
            cand = re.sub(r"\s+", " ", cand).strip()
            if not cand:
                continue
            if cand == target:
                return True
            if set(cand.split()) == set(target.split()) and cand.split():
                return True
        return False

    def _attach_reports(self, stem, archive_name, players, reports):
        """Add ``player.report`` for renames linked to an existing player row."""
        report_members = {item.get("source_member") for item in (reports or [])}
        for player in players:
            key = (stem, player["race_code"], player["name"].casefold())
            record = self.report_links.get(key)
            if not record:
                continue
            member = record.get("new_member") or record.get("source_member")
            player["report"] = {
                "path": f"archive://{ARCHIVE_URI_ROOT}/{archive_name}::{member}",
                "title": os.path.basename(member or ""),
                "source_member": member,
                "original_member": record.get("old_member"),
                "confidence": record.get("confidence"),
                "source": "report_links",
            }

        # Fallback: for new/imported archives, bind otchet_<Name>.r<N> by filename.
        for item in reports or []:
            member = item.get("source_member") or ""
            base = os.path.basename(member)
            m = re.match(r"(?i)^!?otchet_(.+)\.r([0-9]+)$", base)
            if not m:
                continue
            name_part = m.group(1).replace("_", " ").strip()
            try:
                race_code = int(m.group(2))
            except ValueError:
                continue
            for player in players:
                if player.get("race_code") != race_code:
                    continue
                if player.get("report"):
                    continue
                if self._match_player_name(player, name_part):
                    player["report"] = {
                        "path": item["path"],
                        "title": base,
                        "source_member": member,
                        "confidence": "medium",
                        "source": "filename",
                    }
                    break

    # -- archive metadata --------------------------------------------------
    def _title_host(self, stem, archive):
        host = None
        host_title = None
        host_key = None
        notes = archive.get("notes") or {}
        for source in ("files_bbs", "descript_ion"):
            for entry in (notes.get(source) or {}).get("entries") or []:
                for mention in entry.get("mentions") or []:
                    if mention.get("role") == "host" and mention.get("player_name"):
                        host = mention["player_name"]
                        host_key = mention.get("name_raw")
                        break
                if host:
                    break
            if host:
                break
        if not host:
            for player in archive.get("players") or []:
                if "host" in (player.get("roles") or []) and player.get("player_name"):
                    host = player["player_name"]
                    host_key = player.get("name_raw")
                    break
        if host:
            host = re.split(r"[│|]", host)[0]
            host = re.sub(r"\s*\([^)]*\)\s*", " ", host)
            host = re.split(r"\s{2,}", host)[0].strip(" -:")
            if len(host) > 40:
                host = None
        header_hosts = (((notes.get("files_bbs") or {}).get("header") or {}).get("hosts") or {})
        if host_key and host_key in header_hosts:
            host_title = header_hosts[host_key].get("title") or host_key
        elif host_key:
            host_title = host_key
        if host_title:
            host_title = re.split(r"\s{2,}", host_title)[0].strip()
            if len(host_title) > 30 or "Хост" in host_title or re.search(r"[│|:]", host_title):
                host_title = None
        free_text = None
        for source in ("files_bbs", "descript_ion"):
            entries = (notes.get(source) or {}).get("entries") or []
            if entries:
                free_text = entries[0].get("free_text") or entries[0].get("description_raw")
                break
        game = self._game_name(stem, free_text)
        if game and host_title:
            if host_title.startswith("/") or len(host_title) <= 10:
                title = f"{game}, {host_title}"
            else:
                title = f"{game} — {host_title}"
        elif game and host:
            title = f"{game} — {host}"
        elif game:
            title = game
        elif free_text:
            title = truncate(free_text, 90)
        else:
            title = stem
        return title, game, host, free_text

    @staticmethod
    def _game_name(stem, free_text):
        text = free_text or ""
        match = re.search(r"\bGame\s*0?(\d+)\b", text, re.I)
        if match:
            return f"Game {int(match.group(1)):02d}"
        match = re.search(r"\bGAME\s*([A-Z])\b", text)
        if match:
            return f"Game {match.group(1)}"
        match = re.search(r"\b(HHH-\d{4,5})\b", text)
        if match:
            return match.group(1)
        match = re.search(r"\b(DMB\d*)\b", text)
        if match:
            return match.group(1)
        match = re.search(r"\b(K799|K800)\b", text)
        if match:
            return match.group(1)
        patterns = [
            (r"^G(\d\d)P(\d\d)$", lambda m: f"Game {int(m.group(1)):02d}"),
            (r"^g(\d\d)p(\d\d)$", lambda m: f"Game {int(m.group(1)):02d}"),
            (r"^GAME(\d+)(TXT)?$", lambda m: f"Game {int(m.group(1))}"),
            (r"^HHH(\d\d)", lambda m: f"HHH {m.group(1)}"),
            (r"^DMB(\d\d)", lambda m: f"DMB {m.group(1)}"),
            (r"^VVH_G(\d)", lambda m: f"VVH Game {m.group(1)}"),
            (r"^VVH_GD", lambda m: "VVH Game D"),
            (r"^K800", lambda m: "K800"),
            (r"^sw5", lambda m: "Wolf 5"),
            (r"^R7-", lambda m: "R7"),
            (r"^3d-", lambda m: "3D"),
            (r"^kg1", lambda m: "Kiev Grands 1"),
            (r"^kg2", lambda m: "Kiev Grands 2"),
            (r"^ukr-", lambda m: "UKR"),
        ]
        for pattern, func in patterns:
            match = re.match(pattern, stem)
            if match:
                return func(match)
        return None

    @staticmethod
    def _notes_block(archive):
        notes = archive.get("notes") or {}
        files_bbs = None
        descript = None
        summary = None
        for source, target in (("files_bbs", "files_bbs"), ("descript_ion", "descript")):
            entries = (notes.get(source) or {}).get("entries") or []
            if not entries:
                continue
            raw = entries[0].get("description_raw")
            if target == "files_bbs":
                files_bbs = raw
                summary = entries[0].get("free_text")
            else:
                descript = raw
        return {"files_bbs": files_bbs, "descript_ion": descript, "summary": summary}

    def _internal_reports(self, stem, archive):
        out = []
        archive_name = archive.get("archive_file") or f"{stem}.7z"
        for item in archive.get("text_files") or []:
            if item.get("category") != "report":
                continue
            member = item["path"]
            out.append(
                {
                    "id": member,
                    "title": os.path.basename(member),
                    "path": f"archive://{ARCHIVE_URI_ROOT}/{archive_name}::{member}",
                    "source_member": member,
                    "lines": item.get("lines"),
                    "size": item.get("size"),
                }
            )
        return out

    @staticmethod
    def _status(lines, race_codes, unresolved, race_only):
        if lines:
            return "partial" if (unresolved or race_only) else "known"
        if race_codes or unresolved or race_only:
            return "race_only"
        return "empty"

    def build(self):
        bases = []
        for stem in sorted(self.inventory["archives"], key=natkey):
            archive = self.inventory["archives"][stem]
            archive_path = os.path.join(
                ARCHIVES_DIR, archive.get("archive_file") or f"{stem}.7z"
            )
            archive_date, date, year, date_source, date_suspect, date_raw = choose_archive_date(
                archive_path, archive.get("archive_date")
            )
            title, game, host, _free = self._title_host(stem, archive)
            notes = self._notes_block(archive)
            players, lines, unresolved, race_only = self.build_players(stem, archive)
            archive_name = archive.get("archive_file") or f"{stem}.7z"
            reports = self._internal_reports(stem, archive)
            self._attach_reports(stem, archive_name, players, reports)
            matched_count = sum(1 for line, p in zip(lines, players) if p["matched"])
            bases.append(
                {
                    "id": stem,
                    "archive": archive.get("archive_file") or f"{stem}.7z",
                    "archive_size": archive.get("archive_size"),
                    "sha256": archive.get("duplicate_hash"),
                    "archive_date": archive_date,
                    "date": date,
                    "year": year,
                    "date_source": date_source,
                    "date_suspect": bool(date_suspect),
                    "archive_date_inventory": date_raw,
                    "title": title,
                    "game": game,
                    "host": host,
                    "notes": notes,
                    "race_codes": archive.get("race_codes") or [],
                    "players": players,
                    "players_txt": lines,
                    "players_count": len(lines),
                    "matched_count": matched_count,
                    "unresolved_players": unresolved,
                    "race_only": race_only,
                    "reports": reports,
                    "external_reports": [],
                    "has_players": bool(lines),
                    "status": self._status(lines, archive.get("race_codes") or [], unresolved, race_only),
                }
            )
        return bases


# ---------------------------------------------------------------------------
# Reports normalisation
# ---------------------------------------------------------------------------

def _artifact_id(artifact):
    source = (artifact.get("source") or {}).get("path") or ""
    base = os.path.basename(source)
    return base or "artifact"


def _norm_report_path(path):
    if not isinstance(path, str) or not path:
        return path
    p = path.replace("\\", "/")
    if p.startswith("REPORTS_utf8/"):
        return "reports/external/" + p[len("REPORTS_utf8/"):]
    return p


def _normalize_reports(reports_index):
    artifacts = []
    for artifact in reports_index.get("artifacts") or []:
        identity = artifact.get("identity") or {}
        matches = []
        for match in artifact.get("matches") or []:
            matches.append(
                {
                    "archive": match.get("archive"),
                    "confidence": match.get("confidence"),
                    "evidence": match.get("evidence"),
                }
            )
        title = identity.get("title") or _artifact_id(artifact)
        damaged = bool(
            "ПОВРЕЖД" in (title or "").upper()
            or (artifact.get("output_check") or {}).get("ok") is False
            or (artifact.get("conversion") or {}).get("roundtrip_ok") is False
        )
        utf8_paths = [_norm_report_path(p) for p in (artifact.get("utf8_outputs") or []) if p]
        utf8_zip = _norm_report_path(artifact.get("utf8_zip"))
        artifacts.append(
            {
                "id": _artifact_id(artifact),
                "kind": artifact.get("kind"),
                "title": identity.get("title"),
                "summary": identity.get("summary"),
                "game": identity.get("game"),
                "host": identity.get("host"),
                "date": identity.get("date"),
                "author": identity.get("author"),
                "players": identity.get("players") or [],
                "matches": matches,
                "utf8_paths": utf8_paths,
                "utf8_zip": utf8_zip,
                "source_path": (artifact.get("source") or {}).get("path"),
                "source_sha256": (artifact.get("source") or {}).get("sha256"),
                "encoding": (artifact.get("conversion") or {}).get("source_encoding"),
                "notes": identity.get("notes") or [],
                "members": len(artifact.get("members") or []),
                "damaged": damaged,
            }
        )
    return artifacts


#: Source stems of archives that were merged into one file (see
#: ``scripts/link_reports.py``); references in external reports still point at
#: the old names and must resolve to the merged archive.
MERGED_ARCHIVE_SOURCES = {
    "DMB98_2": "DMB98", "DMB98_4": "DMB98", "DMB98_7": "DMB98", "DMB98_X": "DMB98",
}


def _archive_stems_for_match(text, known_stems):
    """Map a free-form archive reference like 'DMB98_2.7z (и DMB98_4/7/X)' to stems."""
    stems = set()
    if not text:
        return stems
    by_lower = {stem.lower(): stem for stem in known_stems}
    merged_by_lower = {old.lower(): new for old, new in MERGED_ARCHIVE_SOURCES.items()}

    def add(token):
        stem = by_lower.get(token.lower())
        if stem:
            stems.add(stem)
            return
        merged = merged_by_lower.get(token.lower())
        if merged and merged.lower() in by_lower:
            stems.add(by_lower[merged.lower()])

    for token in re.findall(r"([A-Za-z0-9#`_\-]+)\.7z", text):
        add(token)
    # Series shorthand "DMB98_4/7/X": expand numeric suffixes.
    for prefix, first, second, last in re.findall(r"([A-Za-z0-9]+)_(\d+)/(\d+)/(X)", text):
        for suffix in (first, second, last):
            add(f"{prefix}_{suffix}")
    return stems


def attach_external_reports(bases, artifacts):
    known = {base["id"] for base in bases}
    by_stem = {base["id"]: base for base in bases}
    order = {"high": 0, "medium": 1, "low": 2, None: 3}
    for artifact in artifacts:
        for match in artifact["matches"]:
            stems = _archive_stems_for_match(match.get("archive"), known)
            for stem in stems:
                target = by_stem[stem]
                existing = {item["id"]: item for item in target["external_reports"]}
                candidate = {
                    "id": artifact["id"],
                    "title": artifact["title"],
                    "kind": artifact["kind"],
                    "confidence": match.get("confidence"),
                    "evidence": match.get("evidence"),
                    "utf8_paths": artifact["utf8_paths"][:3],
                    "utf8_zip": artifact["utf8_zip"],
                    "damaged": artifact["damaged"],
                }
                if artifact["id"] in existing:
                    if order.get(candidate["confidence"], 9) < order.get(existing[artifact["id"]]["confidence"], 9):
                        target["external_reports"] = [
                            candidate if item["id"] == artifact["id"] else item
                            for item in target["external_reports"]
                        ]
                else:
                    target["external_reports"].append(candidate)


# ---------------------------------------------------------------------------
# Summary / report
# ---------------------------------------------------------------------------

def _group_unmatched_names(names):
    """Group transliteration variants of the same person ("Dmitry Tetuhin"/"Дмитрий Тетюхин")."""
    items = sorted(set(names))
    parent = list(range(len(items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    def tokens(name):
        return rm.normalize_name(name).split()

    for i in range(len(items)):
        ti = tokens(items[i])
        if len(ti) < 2:
            continue
        for j in range(i + 1, len(items)):
            tj = tokens(items[j])
            if len(tj) < 2:
                continue
            if (difflib.SequenceMatcher(None, ti[-1], tj[-1]).ratio() >= 0.8
                    and difflib.SequenceMatcher(None, ti[0], tj[0]).ratio() >= 0.8):
                union(i, j)
    groups = collections.defaultdict(list)
    for idx, name in enumerate(items):
        groups[find(idx)].append(name)
    result = []
    for members in groups.values():
        # Prefer a Latin, longer spelling as the visible representative.
        result.append(max(members, key=lambda n: (bool(re.search(r"[A-Za-z]", n)), len(n))))
    return sorted(result)


def build_summary(bases):
    lines_total = sum(base["players_count"] for base in bases)
    matched_unique = {}
    unmatched_names = []
    for base in bases:
        for player in base["players"]:
            if player["matched"]:
                matched_unique[("pid", min(player["person_ids"]))] = player
            else:
                unmatched_names.append(player["name"])
    unmatched_groups = _group_unmatched_names(unmatched_names)
    unique_count = len(matched_unique) + len(unmatched_groups)
    years = collections.Counter()
    for base in bases:
        if base["year"]:
            years[str(base["year"])] += 1
    top = sorted(
        (p for p in matched_unique.values() if p.get("best_rank") is not None),
        key=lambda p: (p["best_rank"], -(p.get("best_rating") or 0)),
    )[:10]
    return {
        "bases_total": len(bases),
        "bases_with_players": sum(1 for b in bases if b["has_players"]),
        "bases_with_matched_players": sum(1 for b in bases if b["matched_count"]),
        "players_total_distinct_entries": lines_total,
        "players_with_report": sum(
            1 for base in bases for player in base["players"] if player.get("report")
        ),
        "unique_players": unique_count,
        "matched_distinct_players": len(matched_unique),
        "unmatched_distinct_players": len(unmatched_groups),
        "unmatched_unique_players": unmatched_groups,
        "bases_empty_players": [b["id"] for b in bases if not b["has_players"]],
        "bases_race_only": [b["id"] for b in bases if b["status"] == "race_only"],
        "bases_partial": [b["id"] for b in bases if b["status"] == "partial"],
        "years": dict(sorted(years.items())),
        "date_suspect": [b["id"] for b in bases if b.get("date_suspect")],
        "top_ratings": [
            {
                "name": p["name"], "best_rank": p["best_rank"],
                "best_rating": p["best_rating"], "best_version": p["best_version"],
                "best_snapshot_date": p["best_snapshot_date"],
                "max_rating": p["max_rating"],
            }
            for p in top
        ],
        "unresolved_nicks": sorted(
            {u["name"] for b in bases for u in b["unresolved_players"] if u.get("name")}
        ),
    }


def render_report(bases, summary, artifacts, generated_at):
    out = []
    out.append(f"# Игроки в {len(bases)} базах VPA: консолидированный отчёт")
    out.append("")
    out.append(f"Сгенерировано: {generated_at} (`scripts/build_bases.py`).")
    out.append("")
    out.append("## Роадмап этапа")
    out.append("")
    out.append("| Этап/пункт | Статус | Комментарий/зависимости |")
    out.append("|---|---|---|")
    out.append(f"| Инвентаризация {len(bases)} архивов | Done | `analysis/archives/archive_inventory.json` |")
    out.append("| Разбор REPORTS | Done | `analysis/reports/reports_index.json`, `REPORTS_utf8/` |")
    out.append("| Извлечение участников из таблиц/ростеров | Done | доп. скан `decoded_text` |")
    out.append("| Консолидация игроков и матчинг с R-LIST | Done | `data/bases.json` |")
    out.append("| Staging `players.txt` | Done | `build/players_txt/` |")
    out.append("| Dry-run применения к архивам | Done | `scripts/apply_players.py --dry-run` |")
    out.append("| Реальная запись в `vpa_db_top_bases/*.7z` | План | отдельный шаг после проверки оркестратора |")
    out.append("")
    out.append("## Сводка")
    out.append("")
    out.append("| Показатель | Значение |")
    out.append("|---|---|")
    out.append(f"| Баз всего | {summary['bases_total']} |")
    out.append(f"| Баз с игроками в players.txt | {summary['bases_with_players']} |")
    out.append(f"| Баз с найденными в R-LIST | {summary['bases_with_matched_players']} |")
    out.append(f"| Строк players.txt всего | {summary['players_total_distinct_entries']} |")
    out.append(f"| Уникальных игроков | {summary['unique_players']} |")
    out.append(f"| Из них найдено в R-LIST | {summary['matched_distinct_players']} |")
    out.append(f"| Из них не найдено | {summary['unmatched_distinct_players']} |")
    out.append(f"| Без игроков (пустые/race-only) | {len(summary['bases_empty_players'])} |")
    out.append("")
    out.append("## Топ-5 рейтингов (по лучшему месту)")
    out.append("")
    out.append("| Игрок | Место | Рейтинг | Срез | Макс. рейтинг |")
    out.append("|---|---|---|---|---|")
    for row in summary["top_ratings"][:5]:
        out.append(
            f"| {row['name']} | {row['best_rank']} | {row['best_rating']} | "
            f"{row['best_version']} ({row['best_snapshot_date']}) | {row['max_rating']} |"
        )
    out.append("")
    out.append(f"## Таблица по {len(bases)} архивам")
    out.append("")
    out.append("| Архив | Дата | Статус | Строк | R-LIST | Без R-LIST | Внеш. отчёты |")
    out.append("|---|---|---|---|---|---|---|")
    for base in bases:
        unmatched = base["players_count"] - base["matched_count"]
        out.append(
            f"| {base['id']} | {base['date'] or '?'} | {base['status']} | "
            f"{base['players_count']} | {base['matched_count']} | {unmatched} | "
            f"{len(base['external_reports'])} |"
        )
    out.append("")
    out.append("## Неразрешённые ники (в players.txt не попадают)")
    out.append("")
    if summary["unresolved_nicks"]:
        out.append(", ".join(f"`{n}`" for n in summary["unresolved_nicks"]))
    else:
        out.append("Нет.")
    out.append("")
    out.append("## Не найдены в R-LIST (но включены как известные участники)")
    out.append("")
    if summary["unmatched_unique_players"]:
        out.append(", ".join(summary["unmatched_unique_players"]))
    else:
        out.append("Нет.")
    out.append("")
    out.append("## Архивы без именованных игроков")
    out.append("")
    empty = [b for b in bases if not b["has_players"]]
    if empty:
        out.append("| Архив | Статус | Расы/ники |")
        out.append("|---|---|---|")
        for base in empty:
            extra = ", ".join(str(c) for c in base["race_codes"]) or "—"
            nicks = ", ".join(u["name"] for u in base["unresolved_players"] if u.get("name")) or "—"
            out.append(f"| {base['id']} | {base['status']} | расы: {extra}; ники: {nicks} |")
    else:
        out.append("Нет.")
    out.append("")
    out.append("## Спорные решения")
    out.append("")
    out.append("- **G04P04**: `max popov` был только автором отчёта; он сам пишет «отчет убиенного фаша» и «стандартное начало за фаша», поэтому добавлен как Фашисты — Максим Попов. Хост `/21 Host` Дмитрий Кузьмин в игроки не включён.")
    out.append("- **G04P01**: записи `DK`/`Дмитрий Кузьмин` слиты в одну строку; замены Пиратов, Киборгов и Ребелов сохранены отдельными строками.")
    out.append("- **DMB98** (объединённый архив DMB98_2/4/7/X): основная таблица PARTY.124 добавлена целиком (11 рас); из прозы дополнительно взяты замены (Ревин, Синельников, Горох, Малышкин). Проза «Опульский» исключена как предположение («я думал, что Бирдом играет Опульский»).")
    out.append("- **ukr-6**: Завгородний реально играл Фашистом (явная фраза в отчёте); строка «Киборгом играл Загородний» исключена как проигранный спор про пиво.")
    out.append("- **kg1_9**: итоговая таблица участников «со 100% попаданием» из отчёта робота добавлена как roster; ники без расшифровки не добавлены.")
    out.append("- **GGAME8_7**: запись Ihor Shashkov для Ребелов отброшена: таблица партии говорит, что Ребелами играл Denis Mazlov, а Шашков был Кристаллом (owner [07]).")
    out.append("- **G3P3FLSH**: список «Роли в этой партии исполняли» разобран как roster (включая замены); это точнее прозаических упоминаний.")
    out.append("- **Ники** (`NP`, `ARj`, `MP`, `EG`, `KK`, `Гарц`): не включаются в players.txt, сохраняются в `unresolved_players` и в аудите.")
    out.append("- **Даты**: inventory берёт максимум mtime членов архива, изредка это битые значения (2030) или mtime распаковки (2026/2016). Если год > 2010, дата пересчитывается по 7z-листингу как максимум mtime членов не позже 2010; если таких нет, дата остаётся исходной и помечается `date_suspect`. Так `3d-all` получил 2003-12-28, `K800_10` — 2002-11-25, а `G410_4B`, `G413_4B`, `G413_6`, `GPL07P10` (все члены 2016 года) помечены `date_suspect`.")
    out.append("")
    out.append("## Внешние отчёты REPORTS")
    out.append("")
    out.append("| ID | Тип | Заголовок | Повреждён | Привязка |")
    out.append("|---|---|---|---|---|")
    for artifact in artifacts:
        order = {"high": 0, "medium": 1, "low": 2}
        best = {}
        for match in artifact["matches"]:
            key = match.get("archive")
            if key not in best or order.get(match.get("confidence"), 9) < order.get(best[key], 9):
                best[key] = match.get("confidence")
        links = ", ".join(
            f"{key or '—'} ({confidence})" for key, confidence in best.items()
        ) or "—"
        out.append(
            f"| {artifact['id']} | {artifact['kind']} | {truncate(artifact['title'] or '', 60)} | "
            f"{'да' if artifact['damaged'] else 'нет'} | {links} |"
        )
    out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_outputs(bases, artifacts, index, report_links=None, expected_bases=None):
    errors = []
    attach_expected = {}
    for record in (report_links or {}).get("renames") or []:
        if not record.get("attach"):
            continue
        key = (record["stem"], record.get("race_code"),
               (record.get("player_name") or "").casefold())
        attach_expected[key] = record
    seen_attach = set()
    if expected_bases is not None and len(bases) != expected_bases:
        errors.append(f"expected {expected_bases} bases, got {len(bases)}")
    ids = [b["id"] for b in bases]
    if len(set(ids)) != len(ids):
        errors.append("duplicate base ids")
    for base in bases:
        stem = base["id"]
        lines = base["players_txt"]
        expected = []
        for player in base["players"]:
            line = f"{player['race']} - {player['name']}"
            if line not in expected:
                expected.append(line)
        if lines != expected:
            errors.append(f"{stem}: players_txt does not match players order/content")
        if lines != sorted(set(lines), key=lambda s: (
            next((p["race_code"] for p in base["players"] if f"{p['race']} - {p['name']}" == s), 99),
            s.split(" - ", 1)[-1].casefold(),
        )):
            errors.append(f"{stem}: players_txt not sorted/unique")
        if len(lines) != len(base["players"]):
            errors.append(f"{stem}: players_txt length {len(lines)} != players {len(base['players'])}")
        for player in base["players"]:
            if not player.get("evidence"):
                errors.append(f"{stem}: player {player['name']} has no evidence")
            if player["matched"]:
                if player.get("person_id") is None:
                    errors.append(f"{stem}: matched player {player['name']} without person_id")
                if player.get("best_rank") is None and player.get("best_rating") is None:
                    errors.append(f"{stem}: matched player {player['name']} without rank/rating")
            key = (stem, player["race_code"], player["name"].casefold())
            expected_report = attach_expected.get(key)
            report = player.get("report")
            if expected_report:
                if not report:
                    errors.append(
                        f"{stem}: player {player['name']} has no report "
                        f"although {expected_report['new_member']} is attached"
                    )
                else:
                    if report.get("source_member") != expected_report["new_member"]:
                        errors.append(
                            f"{stem}: player {player['name']} report source_member "
                            f"{report.get('source_member')!r} != {expected_report['new_member']!r}"
                        )
                    expected_path = f"archive://{ARCHIVE_URI_ROOT}/{base['archive']}::{expected_report['new_member']}"
                    if report.get("path") not in (expected_report.get("decoded_path"), expected_path):
                        errors.append(
                            f"{stem}: player {player['name']} report path "
                            f"{report.get('path')!r} != {expected_path!r}"
                        )
                    if report.get("title") != os.path.basename(report.get("source_member") or ""):
                        errors.append(
                            f"{stem}: player {player['name']} report title "
                            f"{report.get('title')!r} is not the basename of source_member"
                        )
                    rpath = report.get("path") or ""
                    if rpath.startswith("archive://"):
                        if not _valid_archive_uri(rpath, PROJECT_ROOT):
                            errors.append(f"{stem}: player {player['name']} invalid report uri: {rpath}")
                    elif not os.path.exists(os.path.join(PROJECT_ROOT, rpath)):
                        errors.append(
                            f"{stem}: player {player['name']} report file missing: {rpath}"
                        )
                    if report.get("source_member") not in {
                        item.get("source_member") for item in base["reports"]
                    }:
                        errors.append(
                            f"{stem}: player {player['name']} report source_member "
                            f"{report.get('source_member')!r} missing from base reports"
                        )
                    seen_attach.add(key)
            elif report:
                # allow filename-fallback attachments for imported/new bases
                if report.get("source") not in ("filename",):
                    errors.append(
                        f"{stem}: player {player['name']} has report "
                        f"{report.get('source_member')!r} but no attach mapping"
                    )
        for report in base["reports"]:
            rpath = report.get("path") or ""
            if rpath.startswith("archive://"):
                if not _valid_archive_uri(rpath, PROJECT_ROOT):
                    errors.append(f"{stem}: invalid archive report uri {rpath}")
            elif not os.path.exists(os.path.join(PROJECT_ROOT, rpath)):
                errors.append(f"{stem}: missing report file {rpath}")
        if base["archive_size"] is None:
            errors.append(f"{stem}: missing archive size")
        if not base["sha256"]:
            errors.append(f"{stem}: missing sha256")
        staged = os.path.join(OUT_PLAYERS_DIR, stem + ".txt")
        if not os.path.exists(staged):
            errors.append(f"{stem}: missing staged players.txt")
        else:
            with open(staged, encoding="utf-8") as fh:
                content = fh.read()
            if content != "".join(line + "\n" for line in lines):
                errors.append(f"{stem}: staged players.txt differs from bases.json")
        entry = index.get(stem)
        if not entry:
            errors.append(f"{stem}: missing players_index entry")
        else:
            if entry["archive_sha256"] != base["sha256"]:
                errors.append(f"{stem}: index sha256 mismatch")
    for key in sorted(attach_expected):
        if key not in seen_attach:
            errors.append(f"report mapping not attached to a player: {key}")
    if len(artifacts) != 16:
        errors.append(f"expected 16 report artifacts, got {len(artifacts)}")
    return errors


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def configure(project_root=None, state_dir=None, inventory_path=None, reports_index_path=None,
              report_links_path=None, decoded_dir=None, archives_dir=None,
              out_bases=None, out_reports=None, out_players_dir=None, out_report_md=None,
              out_audit=None, out_index=None):
    global PROJECT_ROOT, STATE_DIR, INVENTORY_PATH, REPORTS_INDEX_PATH, REPORT_LINKS_PATH
    global DECODED_DIR, ARCHIVES_DIR, OUT_BASES, OUT_REPORTS, OUT_PLAYERS_DIR, OUT_REPORT_MD
    global OUT_AUDIT, OUT_INDEX
    if project_root:
        PROJECT_ROOT = os.path.abspath(project_root)
    if state_dir:
        STATE_DIR = os.path.abspath(state_dir)
    if inventory_path:
        INVENTORY_PATH = os.path.abspath(inventory_path)
    if reports_index_path:
        REPORTS_INDEX_PATH = os.path.abspath(reports_index_path)
    if report_links_path:
        REPORT_LINKS_PATH = os.path.abspath(report_links_path)
    if decoded_dir:
        DECODED_DIR = os.path.abspath(decoded_dir)
    if archives_dir:
        ARCHIVES_DIR = os.path.abspath(archives_dir)
    if out_bases:
        OUT_BASES = os.path.abspath(out_bases)
    if out_reports:
        OUT_REPORTS = os.path.abspath(out_reports)
    if out_players_dir:
        OUT_PLAYERS_DIR = os.path.abspath(out_players_dir)
    if out_report_md:
        OUT_REPORT_MD = os.path.abspath(out_report_md)
    if out_audit:
        OUT_AUDIT = os.path.abspath(out_audit)
    if out_index:
        OUT_INDEX = os.path.abspath(out_index)
    # derived defaults when project/state changed
    if project_root and not archives_dir:
        ARCHIVES_DIR = os.path.join(PROJECT_ROOT, "vpa_db_top_bases")
    if project_root and not out_bases:
        OUT_BASES = os.path.join(PROJECT_ROOT, "data", "bases.json")
    if project_root and not out_reports:
        OUT_REPORTS = os.path.join(PROJECT_ROOT, "data", "reports.json")
    if state_dir:
        if not inventory_path:
            INVENTORY_PATH = os.path.join(STATE_DIR, "analysis", "archives", "archive_inventory.json")
        if not decoded_dir:
            DECODED_DIR = os.path.join(STATE_DIR, "analysis", "archives", "decoded_text")
        if not out_players_dir:
            OUT_PLAYERS_DIR = os.path.join(STATE_DIR, "build", "players_txt")
        if not out_report_md:
            OUT_REPORT_MD = os.path.join(STATE_DIR, "build", "PLAYERS_REPORT.md")
        if not out_audit:
            OUT_AUDIT = os.path.join(STATE_DIR, "build", "players_audit.json")
        if not out_index:
            OUT_INDEX = os.path.join(STATE_DIR, "build", "players_index.json")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate outputs after building")
    parser.add_argument("--check-only", action="store_true", help="only validate existing outputs")
    parser.add_argument("--db", default=None, help="path to rlist.db (default: project DB)")
    parser.add_argument("--project-root", default=None)
    parser.add_argument("--state-dir", default=None)
    parser.add_argument("--inventory", default=None)
    parser.add_argument("--reports-index", default=None)
    parser.add_argument("--report-links", default=None)
    parser.add_argument("--decoded-dir", default=None)
    parser.add_argument("--archives-dir", default=None)
    parser.add_argument("--out-bases", default=None)
    parser.add_argument("--out-reports", default=None)
    parser.add_argument("--out-players-dir", default=None)
    parser.add_argument("--out-index", default=None)
    parser.add_argument("--out-audit", default=None)
    parser.add_argument("--out-report-md", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    configure(
        project_root=args.project_root,
        state_dir=args.state_dir,
        inventory_path=args.inventory,
        reports_index_path=args.reports_index,
        report_links_path=args.report_links,
        decoded_dir=args.decoded_dir,
        archives_dir=args.archives_dir,
        out_bases=args.out_bases,
        out_reports=args.out_reports,
        out_players_dir=args.out_players_dir,
        out_report_md=args.out_report_md,
        out_audit=args.out_audit,
        out_index=args.out_index,
    )

    started = time.time()
    inventory = load_json(INVENTORY_PATH)
    reports_index = load_json(REPORTS_INDEX_PATH)
    report_links = load_json(REPORT_LINKS_PATH) if os.path.exists(REPORT_LINKS_PATH) else None

    if args.check_only:
        bases = load_json(OUT_BASES)
        reports = load_json(OUT_REPORTS)
        index = load_json(OUT_INDEX)["entries"]
        errors = validate_outputs(bases["bases"], reports["artifacts"], index, report_links,
                                  expected_bases=len(inventory["archives"]))
        if errors:
            for error in errors:
                print("ERROR:", error)
            return 1
        print("OK: all checks passed")
        return 0

    tables = scan_decoded_tables()
    resolver = IdentityResolver(args.db)
    builder = Builder(inventory, reports_index, tables, resolver, report_links)
    bases = builder.build()

    artifacts = _normalize_reports(reports_index)
    attach_external_reports(bases, artifacts)
    summary = build_summary(bases)
    generated_at = now_iso()

    bases_payload = {
        "generated_at": generated_at,
        "generator": "tools/build_bases.py",
        "race_names": {str(k): v for k, v in builder.race_names.items()},
        "bases": bases,
        "summary": summary,
    }
    reports_payload = {
        "generated_at": generated_at,
        "generator": "tools/build_bases.py",
        "source": relpath(REPORTS_INDEX_PATH),
        "artifacts": artifacts,
    }

    # Staging players.txt for every archive.
    os.makedirs(OUT_PLAYERS_DIR, exist_ok=True)
    for base in bases:
        content = "".join(line + "\n" for line in base["players_txt"])
        write_text(os.path.join(OUT_PLAYERS_DIR, base["id"] + ".txt"), content)

    # Apply index: archive sha256 + expected players.txt.
    index = {}
    for base in bases:
        content = "".join(line + "\n" for line in base["players_txt"]).encode("utf-8")
        index[base["id"]] = {
            "archive": base["archive"],
            "archive_sha256": base["sha256"],
            "archive_size": base["archive_size"],
            "players_lines": base["players_txt"],
            "players_bytes": len(content),
            "players_sha256": hashlib.sha256(content).hexdigest(),
        }
    index_payload = {
        "generated_at": generated_at,
        "generator": "tools/build_bases.py",
        "archive_dir": relpath(ARCHIVES_DIR),
        "entries": index,
    }

    audit_payload = {
        "generated_at": generated_at,
        "generator": "tools/build_bases.py",
        "rules": {
            "include": "валидная раса 1..11 + имя; owner/player/replacement/winner/opponent/mentioned_player; "
                      "prose high всегда, prose medium только при явной паре «раса+имя»; "
                      "host/recipient/report_author без явной расы исключаются",
            "unresolved": "ники без задокументированной расшифровки (NP, ARj, MP, EG, KK, Гарц) не попадают в players.txt",
            "canonical_name": "display_name из rlist.db при high; при medium только полное имя со score>=0.80",
            "duplicates": "слияние по person_ids, общему адресу и почти одинаковому написанию; "
                          "при разных расах одной персоны остаётся более сильное свидетельство",
        },
        "archives": builder.audit,
        "summary": summary,
    }

    write_json(OUT_BASES, bases_payload)
    write_json(OUT_REPORTS, reports_payload)
    write_json(OUT_INDEX, index_payload)
    write_json(OUT_AUDIT, audit_payload)
    write_text(OUT_REPORT_MD, render_report(bases, summary, artifacts, generated_at))

    errors = validate_outputs(bases, artifacts, index, report_links,
                              expected_bases=len(inventory["archives"]))
    elapsed = time.time() - started
    if not args.quiet:
        print(f"bases: {len(bases)}; players lines: {summary['players_total_distinct_entries']}; "
              f"unique players: {summary['unique_players']} "
              f"(matched {summary['matched_distinct_players']}); "
              f"elapsed {elapsed:.1f}s")
        print(f"wrote: {relpath(OUT_BASES)}, {relpath(OUT_REPORTS)}, {relpath(OUT_INDEX)}, "
              f"{relpath(OUT_AUDIT)}, {relpath(OUT_REPORT_MD)}, {relpath(OUT_PLAYERS_DIR)}/")
    if errors:
        for error in errors:
            print("ERROR:", error)
        return 1
    if args.check:
        print("OK: all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

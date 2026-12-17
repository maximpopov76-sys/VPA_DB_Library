#!/usr/bin/env python3
"""Read-only web UI and JSON API for the VGA Planets base library.

Only the Python standard library is used (``ThreadingHTTPServer`` +
``json``).  The server reads ``data/bases.json`` and ``data/reports.json``
once at startup and serves the small SPA from ``web/static``.

Run from the project root::

    python3 web/server.py --host 127.0.0.1 --port 8766

Report texts are served on demand: internal reports are read straight from
the game archives in ``vpa_db_top_bases`` using
``archive://vpa_db_top_bases/<archive>.7z::<member>`` URIs, and external
report artifacts from the UTF-8 tree ``reports/external`` (both relative to
``--project-root``, which defaults to the parent directory of ``web/``).
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PROJECT_ROOT = os.path.dirname(WEB_DIR)
DEFAULT_STATIC_DIR = os.path.join(WEB_DIR, "static")
DEFAULT_DATA_DIR = os.path.join(DEFAULT_PROJECT_ROOT, "data")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8766

# External report artifacts are plain files from this project-relative tree.
# Internal reports are addressed as archive:// URIs into vpa_db_top_bases.
REPORT_ROOTS = ("reports/external",)
ARCHIVE_URI_PREFIX = "archive://"
ARCHIVE_URI_ROOT = "vpa_db_top_bases"
ARCHIVE_NESTED_MARKER = "__extracted/"
ARCHIVE_REPORT_CACHE_LIMIT = 128
ARCHIVE_REPORT_TIMEOUT = 120
ARCHIVE_MAX_NESTING = 4
MAX_REPORT_BYTES = 8 * 1024 * 1024

# Java VPA DB Viewer integration.
DEFAULT_VIEWER_SUBDIR = ("viewer", "vpa_base_viewer")
DEFAULT_VIEWER_CACHE_NAME = "vpa_web_viewer_cache"
MAX_JSON_BODY = 1024 * 1024
VIEWER_START_GRACE = 0.8
SEVEN_ZIP_TIMEOUT = 300

# Native VPA (VGA Planets client) integration.
DEFAULT_VPA_SUBDIR = ("viewer", "vpa")
DEFAULT_VPA_RUN_NAME = "vpa_web_vpa_runs"
SEVEN_ZIP_NAMES = ("7z", "7zz", "7za", "7z.exe")
VPA_DB_RE = re.compile(r"(?i)^VPA(\d+)(?:_[A-Za-z0-9]+)?\.DB$")
VPA_MAX_GAME_DIR = 66
VPA_SUPPORT_FILES = (
    "PLANET.NM",
    "RACE.NM",
    "HULLSPEC.DAT",
    "HULLFUNC.TXT",
    "HULLFUNC.DAT",
    "TRUEHULL.DAT",
    "BEAMSPEC.DAT",
    "TORPSPEC.DAT",
    "ENGSPEC.DAT",
    "STORM.NM",
)

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}

PAGE_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; "
    "script-src 'self'; connect-src 'self'; base-uri 'none'; "
    "form-action 'none'"
)

TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off"}


def is_windows():
    return os.name == "nt"


def default_vpa_dir(project_root):
    """Platform-specific bundled VPA client directory (or None)."""
    if is_windows():
        return os.path.join(project_root, *DEFAULT_VPA_SUBDIR, "windows-x86")
    if sys.platform.startswith("linux"):
        return os.path.join(project_root, *DEFAULT_VPA_SUBDIR, "linux-x86_64")
    return None


def find_seven_zip():
    for name in SEVEN_ZIP_NAMES:
        found = shutil.which(name)
        if found:
            return found
    return None


def spawn_kwargs():
    """Detach launched child processes in a cross-platform way."""
    if is_windows():
        return {
            "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        }
    return {"start_new_session": True}


def display_value(env):
    """X11 display for the child; empty on Windows where it is irrelevant."""
    if is_windows():
        return env.get("DISPLAY") or ""
    return env.get("DISPLAY") or ":0"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


class ApiError(Exception):
    """An error rendered as a JSON response."""

    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.payload = {"error": message}
        self.payload.update(extra)


def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def first_param(params, name, default=None):
    values = params.get(name)
    if not values:
        return default
    return values[0]


def int_param(params, name):
    raw = first_param(params, name)
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        raise ApiError(400, "invalid integer parameter: {}".format(name))


def bool_param(params, name):
    raw = first_param(params, name)
    if raw is None or raw == "":
        return None
    value = raw.strip().lower()
    if value in TRUE_VALUES:
        return True
    if value in FALSE_VALUES:
        return False
    raise ApiError(400, "invalid boolean parameter: {}".format(name))


def race_name(race_names, code, lang):
    entry = race_names.get(str(code))
    if isinstance(entry, dict):
        return entry.get(lang) or ""
    return ""


def base_haystack(base, race_names):
    parts = [
        base.get("id"),
        base.get("archive"),
        base.get("title"),
        base.get("game"),
        base.get("host"),
        base.get("date"),
        str(base.get("year") or ""),
        base.get("status"),
    ]
    notes = base.get("notes") or {}
    parts.extend(str(v) for v in notes.values() if v)
    for code in base.get("race_codes") or []:
        parts.extend(
            [
                race_name(race_names, code, "ru"),
                race_name(race_names, code, "en"),
                str(code),
            ]
        )
    for player in base.get("players") or []:
        parts.extend(
            [
                player.get("name"),
                player.get("rlist_name"),
                player.get("race"),
                player.get("race_en"),
            ]
        )
        parts.extend(player.get("source_names") or [])
        parts.extend(player.get("aliases") or [])
    for race_only in base.get("race_only") or []:
        parts.append(race_only.get("name"))
        parts.append(race_name(race_names, race_only.get("race_code"), "ru"))
    return " \n ".join(str(item) for item in parts if item).lower()


def player_haystack(base):
    parts = []
    for player in base.get("players") or []:
        parts.extend(
            [
                player.get("name"),
                player.get("rlist_name"),
                player.get("race"),
                player.get("race_en"),
            ]
        )
        parts.extend(player.get("source_names") or [])
        parts.extend(player.get("aliases") or [])
    return " \n ".join(str(item) for item in parts if item).lower()


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------


class DataStore:
    """In-memory view over bases.json and reports.json."""

    def __init__(self, data_dir):
        self.data_dir = os.path.abspath(data_dir)
        self._lock = threading.RLock()
        self._load()

    def _load(self):
        bases_doc = load_json(os.path.join(self.data_dir, "bases.json"))
        reports_doc = load_json(os.path.join(self.data_dir, "reports.json"))
        bases = list(bases_doc.get("bases") or [])
        race_names = bases_doc.get("race_names") or {}
        summary = bases_doc.get("summary") or {}
        bases_generated_at = bases_doc.get("generated_at")
        artifacts = list(reports_doc.get("artifacts") or [])
        reports_generated_at = reports_doc.get("generated_at")
        bases_by_id = {base["id"]: base for base in bases if base.get("id")}
        artifacts_by_id = {
            artifact["id"]: artifact for artifact in artifacts if artifact.get("id")
        }
        haystacks = {
            base["id"]: base_haystack(base, race_names)
            for base in bases
            if base.get("id")
        }
        player_haystacks = {
            base["id"]: player_haystack(base)
            for base in bases
            if base.get("id")
        }
        self.bases_doc = bases_doc
        self.reports_doc = reports_doc
        self.bases = bases
        self.race_names = race_names
        self.summary = summary
        self.bases_generated_at = bases_generated_at
        self.artifacts = artifacts
        self.reports_generated_at = reports_generated_at
        self.bases_by_id = bases_by_id
        self.artifacts_by_id = artifacts_by_id
        self._haystacks = haystacks
        self._player_haystacks = player_haystacks

    def reload(self):
        with self._lock:
            self._load()

    def summary_payload(self):
        with self._lock:
            return {
                "generated_at": self.bases_generated_at,
                "race_names": self.race_names,
                "summary": self.summary,
                "reports": {
                    "count": len(self.artifacts),
                    "generated_at": self.reports_generated_at,
                },
            }

    def filter_bases(self, params):
        query = (first_param(params, "q") or "").strip().lower()
        year = int_param(params, "year")
        race = int_param(params, "race")
        status = first_param(params, "status")
        player = (first_param(params, "player") or "").strip().lower()
        matched = bool_param(params, "matched")
        has_players = bool_param(params, "has_players")

        with self._lock:
            bases = list(self.bases)
            haystacks = self._haystacks
            player_haystacks = self._player_haystacks

        result = []
        for base in bases:
            base_id = base.get("id")
            if query and query not in haystacks.get(base_id, ""):
                continue
            if year is not None and base.get("year") != year:
                continue
            if race is not None:
                codes = set(base.get("race_codes") or [])
                codes.update(
                    p.get("race_code")
                    for p in base.get("players") or []
                    if p.get("race_code") is not None
                )
                if race not in codes:
                    continue
            if status and base.get("status") != status:
                continue
            if player and player not in player_haystacks.get(base_id, ""):
                continue
            if matched is True and not (base.get("matched_count") or 0) > 0:
                continue
            if matched is False and (base.get("matched_count") or 0) > 0:
                continue
            if has_players is True and not base.get("has_players"):
                continue
            if has_players is False and base.get("has_players"):
                continue
            result.append(base)
        return result


# ---------------------------------------------------------------------------
# R-LIST HISTORY / FAMEHALL game matching
# ---------------------------------------------------------------------------


CYR_TO_LAT = str.maketrans(
    {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "i", "к": "k", "л": "l",
        "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s",
        "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch",
        "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e",
        "ю": "yu", "я": "ya",
    }
)

GAME_TOKEN_RE = re.compile(
    r"(?i)\b(?:vv\s*host\s*)?game\s*[-_#]?\s*([0-9]{1,2}|[a-z])\b"
)
SHORT_GAME_RE = re.compile(r"(?i)\bG\s*[-_]?\s*([0-9]{1,2})\b")
DATE_DMY_RE = re.compile(r"\b(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})\b")
DATE_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")


def normalize_person_name(value):
    text = str(value or "").casefold().replace("ё", "е")
    text = text.translate(CYR_TO_LAT)
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text).split())


def name_tokens(value):
    return normalize_person_name(value).split()


def canonical_game_id(value):
    text = str(value or "").casefold().replace("ё", "е")
    text = re.sub(r"[^0-9a-zа-я]+", "", text).replace("vvhost", "")
    match = re.match(r"^(?:game|гейм)?([0-9]+|[a-z])$", text)
    if match:
        part = match.group(1)
        return "game" + (str(int(part)) if part.isdigit() else part)
    match = re.match(r"^g([0-9]+)$", text)
    if match:
        return "game" + str(int(match.group(1)))
    return text


def extract_game_ids(text):
    found = set()
    for match in GAME_TOKEN_RE.finditer(str(text or "")):
        found.add(canonical_game_id("game" + match.group(1)))
    for match in SHORT_GAME_RE.finditer(str(text or "")):
        found.add(canonical_game_id("game" + match.group(1)))
    return found


def names_compatible(left, right):
    """Loose person-name match: exact, surname+first name, or token overlap."""
    if not left or not right:
        return False
    if left == right:
        return True
    if left[-1] == right[-1] and len(left[-1]) >= 3:
        first_left, first_right = left[0], right[0]
        if first_left == first_right:
            return True
        if len(first_left) == 1 or len(first_right) == 1:
            return True
        if min(len(first_left), len(first_right)) >= 3 and (
            first_left.startswith(first_right) or first_right.startswith(first_left)
        ):
            return True
    return len(set(left) & set(right)) >= 2


def artifact_text(artifact):
    parts = [
        artifact.get("game"),
        artifact.get("title"),
        artifact.get("summary"),
        artifact.get("host"),
        artifact.get("date"),
        artifact.get("id"),
    ]
    notes = artifact.get("notes")
    if isinstance(notes, dict):
        parts.extend(notes.values())
    elif isinstance(notes, (list, tuple)):
        parts.extend(notes)
    elif notes:
        parts.append(notes)
    return "\n".join(str(part) for part in parts if part)


def artifact_player_names(artifact):
    names = []
    for player in artifact.get("players") or []:
        if isinstance(player, dict):
            name = player.get("name") or player.get("rlist_name")
        else:
            name = str(player)
        if name:
            names.append(name)
    return names


def artifact_date_info(text):
    years = {int(value) for value in YEAR_RE.findall(text)}
    exact = set()
    for match in DATE_DMY_RE.finditer(text):
        day, month, year = (int(value) for value in match.groups())
        if 1 <= month <= 12:
            exact.add((year, month, day))
    for match in DATE_ISO_RE.finditer(text):
        year, month, day = (int(value) for value in match.groups())
        if 1 <= month <= 12:
            exact.add((year, month, day))
    months = {month for (_, month, _) in exact}
    return years, exact, months


def game_date_parts(game):
    iso = game.get("finished_date_iso") or ""
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", iso)
    if match:
        return tuple(int(value) for value in match.groups())
    match = DATE_DMY_RE.search(game.get("finished_date") or "")
    if match:
        day, month, year = (int(value) for value in match.groups())
        return year, month, day
    return None


class RlistGameMatcher:
    """Read-only matcher for orphan REPORTS artifacts against HISTORY/FAMEHALL."""

    MAX_MATCHES = 4
    MIN_SCORE = 25
    MAX_CONTEXT_PLAYERS = 30

    def __init__(self, db_path, store):
        self.db_path = os.path.abspath(os.path.expanduser(db_path))
        self.store = store

    def _connect(self):
        if not os.path.isfile(self.db_path):
            raise ApiError(503, "rlist.db не найден: {}".format(self.db_path))
        try:
            uri = "file:{}?mode=ro".format(quote(self.db_path))
            conn = sqlite3.connect(uri, uri=True)
        except sqlite3.Error as exc:
            raise ApiError(500, "не удалось открыть rlist.db: {}".format(exc))
        conn.row_factory = sqlite3.Row
        return conn

    def game_payload(self, artifact_id):
        artifact = self.store.artifacts_by_id.get(artifact_id)
        if artifact is None:
            raise ApiError(404, "artifact not found", id=artifact_id)

        conn = self._connect()
        try:
            snapshot = conn.execute(
                "SELECT id, version, snapshot_date FROM snapshots "
                "ORDER BY version DESC LIMIT 1"
            ).fetchone()
            if snapshot is None:
                raise ApiError(503, "в rlist.db нет срезов")
            games = [
                dict(row) for row in conn.execute(
                    "SELECT game_no, game_id, game_master, finished_date, "
                    "finished_date_iso, avg_rating FROM history_games "
                    "WHERE snapshot_id = ? ORDER BY game_no",
                    (snapshot["id"],),
                )
            ]
            entries = [
                dict(row) for row in conn.execute(
                    "SELECT game_no, player_order, player_name, name_norm, person_id, "
                    "old_rating, game_rating, new_rating FROM history_entries "
                    "WHERE snapshot_id = ? ORDER BY game_no, player_order",
                    (snapshot["id"],),
                )
            ]
            famehall = [
                dict(row) for row in conn.execute(
                    "SELECT rank, name, name_norm, person_id, games, rating, last_game, "
                    "last_game_year, last_game_month FROM famehall_entries "
                    "WHERE snapshot_id = ? ORDER BY rank",
                    (snapshot["id"],),
                )
            ]
        except sqlite3.Error as exc:
            raise ApiError(500, "ошибка чтения rlist.db: {}".format(exc))
        finally:
            conn.close()

        entries_by_game = {}
        for row in entries:
            entries_by_game.setdefault(row["game_no"], []).append(row)
        famehall_by_person, famehall_by_norm, famehall_by_surname = {}, {}, {}
        for row in famehall:
            famehall_by_person.setdefault(row["person_id"], []).append(row)
            famehall_by_norm.setdefault(row["name_norm"], []).append(row)
            tokens = (row["name_norm"] or "").split()
            if tokens:
                famehall_by_surname.setdefault(tokens[-1], []).append(row)
        indexes = (famehall_by_person, famehall_by_norm, famehall_by_surname)

        matches = []
        for game in games:
            match = self._match_game(
                artifact, game, entries_by_game.get(game["game_no"], []), indexes, snapshot
            )
            if match and match["score"] >= self.MIN_SCORE:
                matches.append(match)
        matches.sort(key=lambda item: (-item["score"], item["game_no"]))
        if matches:
            cutoff = max(self.MIN_SCORE, matches[0]["score"] * 0.6)
            matches = [item for item in matches if item["score"] >= cutoff]
        matches = matches[: self.MAX_MATCHES]

        for index, match in enumerate(matches):
            if index == 0:
                margin = match["score"] - (matches[1]["score"] if len(matches) > 1 else 0)
            else:
                margin = match["score"] - matches[0]["score"]
            decisive = match["_game_or_date"]
            if match["score"] >= 80 and margin >= 25 and decisive:
                match["confidence"] = "high"
            elif match["score"] >= 45 and margin >= 10:
                match["confidence"] = "medium"
            else:
                match["confidence"] = "low"
            match.pop("_game_or_date", None)

        if not matches:
            note = "Совпадений по названию игры, GM/хосту, дате и составу не найдено."
        elif matches[0]["confidence"] == "low":
            note = ("Найдены только кандидаты с низкой уверенностью: в отчёте мало "
                    "признаков (нет состава, точной даты или названия игры).")
        else:
            note = ("Кандидаты отсортированы по score; confidence учитывает силу "
                    "лучшего совпадения и его отрыв от остальных.")
        return {
            "artifact_id": artifact_id,
            "game_title": artifact.get("game") or artifact.get("title") or artifact_id,
            "snapshot_version": snapshot["version"],
            "snapshot_date": snapshot["snapshot_date"],
            "game_matches": matches,
            "note": note,
        }

    def _match_game(self, artifact, game, game_entries, indexes, snapshot):
        famehall_by_person, famehall_by_norm, famehall_by_surname = indexes
        text = artifact_text(artifact)
        artifact_game_ids = extract_game_ids(text)
        host_tokens = set(name_tokens(artifact.get("host")))
        years, exact_dates, months = artifact_date_info(text)
        artifact_tokens = [name_tokens(name) for name in artifact_player_names(artifact)]

        score = 0
        reasons = []
        game_or_date = False

        game_norm = canonical_game_id(game["game_id"])
        if game_norm and game_norm in artifact_game_ids:
            score += 30
            game_or_date = True
            reasons.append("название игры: {} → {}".format(
                artifact.get("game") or artifact.get("title") or "?", game["game_id"]))

        gm_tokens = name_tokens(game["game_master"])
        if gm_tokens and host_tokens:
            if all(token in host_tokens for token in gm_tokens):
                score += 15
                reasons.append("GM/хост: {}".format(game["game_master"]))
            elif gm_tokens[-1] in host_tokens:
                score += 8
                reasons.append("GM/хост (фамилия): {}".format(game["game_master"]))

        date_parts = game_date_parts(game)
        if date_parts:
            year, month, day = date_parts
            date_bits = []
            if year in years:
                score += 12
                date_bits.append("год {}".format(year))
                if month in months:
                    score += 8
                    date_bits.append("месяц {:02d}".format(month))
                    if (year, month, day) in exact_dates:
                        score += 5
                        date_bits.append("точная дата")
                        game_or_date = True
            if date_bits:
                reasons.append("дата: " + ", ".join(date_bits))

        matched_names = []
        for entry in game_entries:
            entry_tokens = name_tokens(entry["player_name"])
            if any(names_compatible(tokens, entry_tokens) for tokens in artifact_tokens):
                matched_names.append(entry["player_name"])
        if matched_names:
            points = min(48, 8 * len(matched_names))
            if len(matched_names) >= 3 and len(matched_names) / max(1, len(artifact_tokens)) >= 0.5:
                points += 5
            score += points
            shown = ", ".join(matched_names[:4])
            if len(matched_names) > 4:
                shown += " и др."
            reasons.append("игроки: {} совпадений ({})".format(len(matched_names), shown))

        if score < self.MIN_SCORE:
            return None

        players = []
        for entry in game_entries:
            famehall_row = self._famehall_for(
                entry, famehall_by_person, famehall_by_norm, famehall_by_surname
            )
            players.append({
                "order": entry["player_order"],
                "name": entry["player_name"],
                "old_rating": entry["old_rating"],
                "game_rating": entry["game_rating"],
                "new_rating": entry["new_rating"],
                "famehall": self._famehall_payload(famehall_row, snapshot)
                if famehall_row else None,
            })

        context = []
        context_date = game_date_parts(game)
        if context_date:
            year, month, _ = context_date
            for row in sorted((r for r in _flatten(famehall_by_norm.values())
                               if r["last_game_year"] == year and r["last_game_month"] == month),
                              key=lambda r: r["rank"])[: self.MAX_CONTEXT_PLAYERS]:
                context.append({
                    "rank": row["rank"], "name": row["name"], "games": row["games"],
                    "rating": row["rating"], "last_game": row["last_game"],
                    "last_game_year": row["last_game_year"],
                    "last_game_month": row["last_game_month"],
                })

        return {
            "game_no": game["game_no"],
            "game_id": game["game_id"],
            "game_master": game["game_master"],
            "finished_date": game["finished_date"],
            "finished_date_iso": game["finished_date_iso"],
            "avg_rating": game["avg_rating"],
            "snapshot_version": snapshot["version"],
            "snapshot_date": snapshot["snapshot_date"],
            "score": score,
            "match_reasons": reasons,
            "players": players,
            "famehall_last_game_players": context,
            "_game_or_date": game_or_date,
        }

    @staticmethod
    def _famehall_for(entry, by_person, by_norm, by_surname):
        if entry["person_id"] is not None:
            rows = by_person.get(entry["person_id"])
            if rows:
                return min(rows, key=lambda row: row["rank"])
        rows = by_norm.get(entry["name_norm"] or "")
        if rows:
            return min(rows, key=lambda row: row["rank"])
        tokens = (entry["name_norm"] or "").split()
        if tokens:
            candidates = by_surname.get(tokens[-1], [])
            compatible = [
                row for row in candidates
                if names_compatible(tokens, (row["name_norm"] or "").split())
            ]
            if compatible:
                return min(compatible, key=lambda row: row["rank"])
        return None

    @staticmethod
    def _famehall_payload(row, snapshot):
        if row is None:
            return None
        return {
            "rank": row["rank"],
            "rating": row["rating"],
            "games": row["games"],
            "last_game": row["last_game"],
            "snapshot_version": snapshot["version"],
            "snapshot_date": snapshot["snapshot_date"],
        }


def _flatten(groups):
    for group in groups:
        for item in group:
            yield item


def validate_archive_member(member, label="archive member"):
    """Reject absolute, traversal and backslash member paths."""
    if not isinstance(member, str) or not member:
        raise ApiError(400, "invalid {}".format(label))
    if "\x00" in member or "\\" in member:
        raise ApiError(400, "invalid {}".format(label))
    if member.startswith(("/", "-")) or re.match(r"^[A-Za-z]:", member):
        raise ApiError(400, "invalid {}".format(label))
    parts = member.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ApiError(400, "invalid {}".format(label))
    return member


class ArchiveReportReader:
    """Read internal report texts from the game ``.7z`` archives on demand.

    Internal report paths look like::

        archive://vpa_db_top_bases/G3P3FLSH.7z::otchet_Max_Popov.r3

    A report stored in an archive that is itself a member of the game
    archive uses ``__extracted/`` between the two members::

        archive://vpa_db_top_bases/ukr-6.7z::UKR-6/2PLAYER.7z__extracted/RULES.TXT

    Only archives directly inside ``vpa_db_top_bases`` are accepted and both
    the archive name and the member are validated against traversal.  The
    member is extracted with ``7z e -so``; successful reads are cached in
    memory under a lock (the HTTP server is threaded).
    """

    def __init__(self, project_root, seven_zip=None, cache_limit=ARCHIVE_REPORT_CACHE_LIMIT):
        self.project_root = os.path.abspath(project_root)
        self.archive_dir = os.path.join(self.project_root, ARCHIVE_URI_ROOT)
        self.seven_zip = seven_zip
        self.cache_limit = max(1, int(cache_limit))
        self._cache = OrderedDict()
        self._listing_cache = OrderedDict()
        self._lock = threading.Lock()

    # -- path parsing ------------------------------------------------------

    def parse(self, raw_path):
        """Return ``(archive_path, member)`` for a validated archive:// URI."""
        if not isinstance(raw_path, str) or not raw_path.startswith(ARCHIVE_URI_PREFIX):
            raise ApiError(400, "invalid archive report path")
        rest = raw_path[len(ARCHIVE_URI_PREFIX):]
        if "\x00" in rest:
            raise ApiError(400, "invalid archive report path")
        root_prefix = ARCHIVE_URI_ROOT + "/"
        if not rest.startswith(root_prefix):
            raise ApiError(
                400,
                "archive report path must be "
                "archive://vpa_db_top_bases/<archive>.7z::<member>",
            )
        rest = rest[len(root_prefix):]
        archive_name, sep, member = rest.partition("::")
        if not sep or not archive_name or not member:
            raise ApiError(
                400,
                "archive report path must be "
                "archive://vpa_db_top_bases/<archive>.7z::<member>",
            )
        if (
            archive_name in (".", "..")
            or archive_name.startswith(("/", "-"))
            or "/" in archive_name
            or "\\" in archive_name
            or not archive_name.lower().endswith(".7z")
        ):
            raise ApiError(400, "invalid archive name")
        validate_archive_member(member)

        archive_root = os.path.realpath(self.archive_dir)
        archive_path = os.path.realpath(os.path.join(archive_root, archive_name))
        try:
            inside = os.path.commonpath([archive_path, archive_root]) == archive_root
        except ValueError:
            inside = False
        if not inside or not os.path.isfile(archive_path):
            raise ApiError(404, "archive not found", archive=archive_name)
        return archive_path, member

    # -- reading -----------------------------------------------------------

    def read(self, raw_path):
        """Return the UTF-8 text of an internal report (cached)."""
        archive_path, member = self.parse(raw_path)
        seven_zip = self._seven_zip()
        if not seven_zip:
            raise ApiError(
                503,
                "7z не найден в PATH: чтение отчётов из архивов недоступно",
            )
        stat = os.stat(archive_path)
        cache_key = (archive_path, stat.st_mtime_ns, member)
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                return cached

        data = self._extract(seven_zip, archive_path, member)
        if len(data) > MAX_REPORT_BYTES:
            raise ApiError(413, "report is too large", size=len(data))
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ApiError(
                422, "report is not valid UTF-8 text", detail=str(exc)
            )

        with self._lock:
            self._cache[cache_key] = text
            self._cache.move_to_end(cache_key)
            while len(self._cache) > self.cache_limit:
                self._cache.popitem(last=False)
        return text

    def _seven_zip(self):
        if not self.seven_zip:
            self.seven_zip = find_seven_zip()
        return self.seven_zip

    def _extract(self, seven_zip, archive_path, member):
        """Extract ``member``, following ``__extracted/`` nested archives."""
        temps = []
        try:
            current_archive = archive_path
            remaining = member
            depth = 0
            while True:
                index = remaining.find(ARCHIVE_NESTED_MARKER)
                if index < 0:
                    return self._extract_one(seven_zip, current_archive, remaining)
                depth += 1
                if depth > ARCHIVE_MAX_NESTING:
                    raise ApiError(400, "archive nesting is too deep")
                outer = validate_archive_member(
                    remaining[:index], "outer archive member"
                )
                inner = validate_archive_member(
                    remaining[index + len(ARCHIVE_NESTED_MARKER):],
                    "inner archive member",
                )
                data = self._extract_one(seven_zip, current_archive, outer)
                suffix = posixpath.splitext(outer)[1].lower() or ".7z"
                fd, tmp = tempfile.mkstemp(prefix="vpa-report-", suffix=suffix)
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(data)
                except BaseException:
                    os.unlink(tmp)
                    raise
                temps.append(tmp)
                current_archive = tmp
                remaining = inner
        finally:
            for tmp in temps:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def _extract_one(self, seven_zip, archive_path, member):
        if member not in self._members(seven_zip, archive_path):
            raise ApiError(
                404, "member not found in archive", member=member
            )
        proc = self._run(
            [seven_zip, "e", "-so", "-spd", "--", archive_path, member]
        )
        return proc.stdout

    def _members(self, seven_zip, archive_path):
        """Set of file paths in ``archive_path`` (cached by path+mtime)."""
        stat = os.stat(archive_path)
        key = (archive_path, stat.st_mtime_ns, stat.st_size)
        with self._lock:
            cached = self._listing_cache.get(key)
            if cached is not None:
                self._listing_cache.move_to_end(key)
                return cached

        proc = self._run([seven_zip, "l", "-slt", "--", archive_path])
        members = set()
        started = False
        current = None
        is_folder = False
        for line in proc.stdout.decode("utf-8", "replace").splitlines():
            if line.startswith("----------"):
                started = True
                continue
            if not started:
                continue
            if line.startswith("Path = "):
                current = line[len("Path = "):].replace("\\", "/")
                is_folder = False
            elif line.startswith("Folder = "):
                is_folder = line[len("Folder = "):].strip() == "+"
            elif not line.strip() and current is not None:
                if not is_folder:
                    members.add(current)
                current = None
                is_folder = False
        if current is not None and not is_folder:
            members.add(current)

        with self._lock:
            self._listing_cache[key] = members
            self._listing_cache.move_to_end(key)
            while len(self._listing_cache) > self.cache_limit:
                self._listing_cache.popitem(last=False)
        return members

    @staticmethod
    def _run(command):
        try:
            proc = subprocess.run(
                command, capture_output=True, timeout=ARCHIVE_REPORT_TIMEOUT
            )
        except subprocess.TimeoutExpired:
            raise ApiError(504, "7z не успел прочитать архив")
        except OSError as exc:
            raise ApiError(500, "не удалось запустить 7z: {}".format(exc))
        if proc.returncode != 0:
            raise ApiError(
                500,
                "не удалось прочитать архив",
                detail=(proc.stderr or b"").decode("utf-8", "replace")[-1500:],
            )
        return proc


def resolve_report_path(project_root, raw_path):
    """Map a project-relative report path to a safe absolute path.

    Raises ApiError(400) for malformed/absolute/traversal paths and
    ApiError(404) for paths outside the allowed report directory or missing
    files.
    """
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ApiError(400, "empty report path")
    candidate = raw_path.strip()
    if "\x00" in candidate:
        raise ApiError(400, "invalid report path")
    if candidate.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", candidate):
        raise ApiError(400, "absolute paths are not allowed")
    if "\\" in candidate:
        raise ApiError(400, "backslashes are not allowed in report paths")
    if any(part == ".." for part in candidate.split("/")):
        raise ApiError(400, "path traversal is not allowed")

    normalized = posixpath.normpath(candidate)
    if normalized in (".", "") or normalized.startswith("../"):
        raise ApiError(400, "invalid report path")

    root_rel = None
    for allowed in REPORT_ROOTS:
        if normalized == allowed or normalized.startswith(allowed + "/"):
            root_rel = allowed
            break
    if root_rel is None:
        raise ApiError(404, "path is outside the allowed report directories")

    root_abs = os.path.realpath(os.path.join(project_root, root_rel))
    abs_path = os.path.realpath(os.path.join(project_root, normalized))
    try:
        common = os.path.commonpath([abs_path, root_abs])
    except ValueError:
        raise ApiError(404, "invalid report path")
    if common != root_abs:
        raise ApiError(404, "path escapes the allowed report directories")
    if not os.path.isfile(abs_path):
        raise ApiError(404, "report file not found")
    return abs_path


# ---------------------------------------------------------------------------
# Java VPA DB Viewer
# ---------------------------------------------------------------------------


def human_size(size):
    try:
        size = int(size)
    except (TypeError, ValueError):
        return "?"
    if size < 1024:
        return "{} Б".format(size)
    if size < 1024 * 1024:
        return "{:.1f} КБ".format(size / 1024).replace(".", ",")
    return "{:.2f} МБ".format(size / 1024 / 1024).replace(".", ",")


def safe_component(value):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "")).strip("._")
    return cleaned or "item"


class ViewerManager:
    """Extract base archives into a cache and launch the Java DB viewer."""

    def __init__(
        self,
        project_root,
        store,
        viewer_dir,
        cache_dir,
        java="java",
        seven_zip=None,
    ):
        self.project_root = os.path.abspath(project_root)
        self.store = store
        self.viewer_dir = os.path.abspath(os.path.expanduser(viewer_dir))
        self.cache_dir = os.path.abspath(os.path.expanduser(cache_dir))
        self.java = java
        self.seven_zip = seven_zip or find_seven_zip()
        self.archive_dir = os.path.join(self.project_root, "vpa_db_top_bases")
        self.jc_jar = os.path.join(self.viewer_dir, "jc.jar")
        self._scan_cache = {}
        self._scan_guard = threading.Lock()
        self._extract_locks = {}
        self._extract_guard = threading.Lock()
        self._children = []
        self._children_guard = threading.Lock()

    # -- availability ------------------------------------------------------

    def java_path(self):
        return shutil.which(self.java)

    def availability(self):
        if not self.seven_zip:
            return False, "7z не найден в PATH (нужен для чтения .7z архивов)"
        if not os.path.isfile(self.jc_jar):
            return False, "не найден просмотрщик: {}".format(self.jc_jar)
        if not self.java_path():
            return False, "Java не найдена: {}".format(self.java)
        return True, None

    # -- archive / DB discovery -------------------------------------------

    def base(self, base_id):
        if not base_id:
            raise ApiError(400, "id parameter is required")
        base = self.store.bases_by_id.get(base_id)
        if base is None:
            raise ApiError(404, "base not found", id=base_id)
        return base

    def archive_path(self, base):
        archive = base.get("archive") or ""
        if not archive:
            return None
        path = os.path.join(self.archive_dir, archive)
        if os.path.isfile(path):
            return path
        if os.path.isdir(self.archive_dir):
            lowered = archive.lower()
            for name in os.listdir(self.archive_dir):
                if name.lower() == lowered:
                    return os.path.join(self.archive_dir, name)
        return None

    def scan_archive(self, archive_path):
        stat = os.stat(archive_path)
        cache_key = (archive_path, stat.st_mtime_ns, stat.st_size)
        with self._scan_guard:
            cached = self._scan_cache.get(cache_key)
        if cached is not None:
            return cached

        proc = subprocess.run(
            [self.seven_zip, "l", "-slt", archive_path],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            raise ApiError(
                500,
                "не удалось прочитать архив",
                detail=((proc.stderr or "") + (proc.stdout or ""))[-1500:],
            )

        entries = []
        current = {}
        for line in proc.stdout.splitlines():
            if not line.strip():
                if current:
                    entries.append(current)
                    current = {}
                continue
            if " = " in line:
                key, value = line.split(" = ", 1)
                current[key.strip()] = value
        if current:
            entries.append(current)

        dbs = []
        for entry in entries:
            if entry.get("Folder") == "+":
                continue
            path = (entry.get("Path") or "").replace("\\", "/")
            name = posixpath.basename(path)
            if not re.match(r"(?i)^vpa.*\.db$", name):
                continue
            try:
                size = int(entry.get("Size") or 0)
            except ValueError:
                size = 0
            dbs.append({"path": path, "name": name, "size": size})
        dbs.sort(key=lambda item: item["path"])
        default = max(dbs, key=lambda item: (item["size"], item["path"])) if dbs else None
        for item in dbs:
            item["size_human"] = human_size(item["size"])
            item["default"] = bool(default and item["path"] == default["path"])

        with self._scan_guard:
            for key in [k for k in self._scan_cache if k[0] == archive_path]:
                del self._scan_cache[key]
            self._scan_cache[cache_key] = dbs
        return dbs

    def attach_viewer_dbs(self):
        """Attach the archive DB list to every base for the initial UI render.

        Scanning all archives takes well under a second on this library, so
        the SPA can disable VPA/JC buttons for races without a DB without an
        extra request per card.  Errors never abort startup: the base gets an
        empty list plus ``viewer_dbs_error``.
        """
        if not self.seven_zip:
            for base in self.store.bases:
                base["viewer_dbs"] = []
                base["viewer_dbs_error"] = "7z не найден в PATH"
            return

        for base in self.store.bases:
            archive_path = self.archive_path(base)
            if archive_path is None:
                base["viewer_dbs"] = []
                base["viewer_dbs_error"] = "архив базы не найден"
                continue
            try:
                dbs = self.scan_archive(archive_path)
            except ApiError as exc:
                base["viewer_dbs"] = []
                base["viewer_dbs_error"] = exc.payload.get("error") or str(exc)
                continue
            except Exception as exc:  # pragma: no cover - defensive
                base["viewer_dbs"] = []
                base["viewer_dbs_error"] = "не удалось прочитать архив: {}".format(exc)
                continue
            base["viewer_dbs"] = dbs
            base["viewer_dbs_default"] = next(
                (item["path"] for item in dbs if item.get("default")), None
            )
            base.pop("viewer_dbs_error", None)

    def dbs_payload(self, base_id):
        base = self.base(base_id)
        archive_path = self.archive_path(base)
        if archive_path is None:
            raise ApiError(
                404,
                "архив базы не найден",
                id=base_id,
                archive=base.get("archive"),
            )
        available, viewer_error = self.availability()
        payload = {
            "id": base_id,
            "archive": base.get("archive"),
            "archive_size": base.get("archive_size"),
            "viewer_available": available,
            "viewer_error": viewer_error,
            "dbs": [],
            "default": None,
        }
        if not self.seven_zip:
            payload["dbs_error"] = "7z не найден в PATH"
            return payload
        dbs = self.scan_archive(archive_path)
        payload["dbs"] = dbs
        payload["default"] = next(
            (item["path"] for item in dbs if item["default"]), None
        )
        return payload

    # -- extraction --------------------------------------------------------

    def _extract_lock(self, key):
        with self._extract_guard:
            return self._extract_locks.setdefault(key, threading.Lock())

    def extract(self, base, archive_path):
        sha = (base.get("sha256") or "nosha")[:12]
        key = safe_component(base.get("id")) + "_" + safe_component(sha)
        dest = os.path.join(self.cache_dir, key)
        marker = os.path.join(dest, ".ready.json")
        if os.path.isfile(marker):
            return dest, True

        with self._extract_lock(key):
            if os.path.isfile(marker):
                return dest, True
            os.makedirs(self.cache_dir, exist_ok=True)
            tmp = dest + ".tmp-{}-{}".format(os.getpid(), threading.get_ident())
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp, exist_ok=True)
            try:
                proc = subprocess.run(
                    [self.seven_zip, "x", "-y", "-o" + tmp, archive_path],
                    capture_output=True,
                    text=True,
                    timeout=SEVEN_ZIP_TIMEOUT,
                )
                if proc.returncode != 0:
                    raise ApiError(
                        500,
                        "не удалось распаковать архив",
                        detail=((proc.stderr or "") + (proc.stdout or ""))[-1500:],
                    )
                with open(os.path.join(tmp, ".ready.json"), "w", encoding="utf-8") as fh:
                    json.dump(
                        {
                            "base_id": base.get("id"),
                            "archive": base.get("archive"),
                            "sha256": base.get("sha256"),
                            "extracted_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        },
                        fh,
                        ensure_ascii=False,
                    )
                shutil.rmtree(dest, ignore_errors=True)
                os.replace(tmp, dest)
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
        return dest, False

    # -- launch ------------------------------------------------------------

    def select_db(self, base_id, db_path):
        """Resolve a base archive and validate the requested VPA DB path.

        Returns ``(base, archive_path, chosen_db)``.  The ``db`` argument is
        optional (the largest DB is the default) and must name a DB that was
        really found inside the archive.
        """
        base = self.base(base_id)
        archive_path = self.archive_path(base)
        if archive_path is None:
            raise ApiError(
                404, "архив базы не найден", id=base_id, archive=base.get("archive")
            )
        return base, archive_path, self.choose_db(base_id, archive_path, db_path)

    def choose_db(self, base_id, archive_path, db_path):
        dbs = self.scan_archive(archive_path)
        if not dbs:
            raise ApiError(409, "в архиве нет VPA DB", id=base_id)
        by_path = {item["path"]: item for item in dbs}
        if db_path:
            if not isinstance(db_path, str):
                raise ApiError(400, "db должен быть строкой")
            db_path = db_path.replace("\\", "/").strip()
            if db_path.startswith("/") or any(
                part == ".." for part in db_path.split("/")
            ):
                raise ApiError(400, "недопустимый путь db")
            if db_path not in by_path:
                raise ApiError(
                    400,
                    "db не найден в этом архиве",
                    db=db_path,
                    available=[item["path"] for item in dbs],
                )
            return by_path[db_path]
        return next(item for item in dbs if item["default"])

    def track_child(self, proc):
        """Keep a launched child process referenced until it exits."""
        with self._children_guard:
            self._children.append(proc)
        threading.Thread(target=proc.wait, daemon=True).start()

    def open(self, base_id, db_path):
        base = self.base(base_id)
        archive_path = self.archive_path(base)
        if archive_path is None:
            raise ApiError(
                404, "архив базы не найден", id=base_id, archive=base.get("archive")
            )
        available, viewer_error = self.availability()
        if not available:
            raise ApiError(503, viewer_error or "просмотрщик недоступен")

        chosen = self.choose_db(base_id, archive_path, db_path)

        extracted_dir, cached = self.extract(base, archive_path)
        extracted_real = os.path.realpath(extracted_dir)
        db_abs = os.path.realpath(os.path.join(extracted_real, chosen["path"]))
        try:
            common = os.path.commonpath([db_abs, extracted_real])
        except ValueError:
            common = None
        if common != extracted_real or not os.path.isfile(db_abs):
            raise ApiError(
                500, "DB не найдена после распаковки", db=chosen["path"]
            )

        runs_dir = os.path.join(self.cache_dir, "runs")
        os.makedirs(runs_dir, exist_ok=True)
        run_dir = tempfile.mkdtemp(
            prefix="{}-{}-".format(
                safe_component(base_id), safe_component(chosen["name"])
            ),
            dir=runs_dir,
        )
        log_path = os.path.join(run_dir, "viewer.log")
        env = os.environ.copy()
        display = display_value(env)
        env["DISPLAY"] = display

        try:
            with open(log_path, "wb") as log:
                proc = subprocess.Popen(
                    [self.java_path(), "-jar", self.jc_jar, db_abs],
                    cwd=run_dir,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    **spawn_kwargs()
                )
        except OSError as exc:
            raise ApiError(500, "не удалось запустить Java: {}".format(exc))

        time.sleep(VIEWER_START_GRACE)
        if proc.poll() is not None:
            tail = ""
            for candidate in (log_path, os.path.join(run_dir, "jc.log")):
                if os.path.isfile(candidate):
                    with open(candidate, "r", encoding="utf-8", errors="replace") as fh:
                        tail = fh.read()[-1500:]
            raise ApiError(
                500,
                "просмотрщик завершился сразу после запуска",
                returncode=proc.returncode,
                log=log_path,
                detail=tail,
            )

        self.track_child(proc)
        return {
            "ok": True,
            "started": True,
            "pid": proc.pid,
            "base_id": base_id,
            "db": chosen["path"],
            "db_name": chosen["name"],
            "archive": base.get("archive"),
            "log": log_path,
            "jc_log": os.path.join(run_dir, "jc.log"),
            "display": display,
            "extracted_dir": extracted_dir,
            "cached": cached,
        }


# ---------------------------------------------------------------------------
# Native VPA client
# ---------------------------------------------------------------------------


class VpaLauncher:
    """Launch the native VPA client on a DB from a base archive.

    The archive is extracted through :class:`ViewerManager` (shared cache),
    then the directory containing the chosen DB is copied into a fresh run
    directory.  VPA writes ``VPACLRx.INI``, ``MAP.INI``, ``VPAx.DB`` and other
    files next to the game data, so the cached extraction and the original
    archive are never modified.
    """

    def __init__(self, viewer, vpa_dir, game_template, run_dir, scale=None):
        self.viewer = viewer
        self.vpa_dir = (
            os.path.abspath(os.path.expanduser(vpa_dir)) if vpa_dir else None
        )
        self.game_template = os.path.abspath(os.path.expanduser(game_template))
        self.run_dir = os.path.abspath(os.path.expanduser(run_dir))
        self.scale = scale

    @property
    def binary(self):
        if not self.vpa_dir:
            return None
        primary = "VPA.exe" if is_windows() else "VPA"
        alternate = "VPA" if primary == "VPA.exe" else "VPA.exe"
        candidate = os.path.join(self.vpa_dir, primary)
        if os.path.isfile(candidate):
            return candidate
        fallback = os.path.join(self.vpa_dir, alternate)
        if os.path.isfile(fallback):
            return fallback
        return candidate

    # -- availability ------------------------------------------------------

    def availability(self):
        if not self.vpa_dir:
            return False, (
                "VPA-клиент не вложен для платформы {}; укажите --vpa-dir".format(
                    sys.platform
                )
            )
        if not self.viewer.seven_zip:
            return False, "7z не найден в PATH (нужен для чтения .7z архивов)"
        if not os.path.isfile(self.binary):
            return False, "не найден VPA: {}".format(self.binary)
        if not is_windows() and not os.access(self.binary, os.X_OK):
            return False, "VPA не исполняемый: {}".format(self.binary)
        return True, None

    def dbs_payload(self, base_id):
        payload = self.viewer.dbs_payload(base_id)
        available, error = self.availability()
        payload["vpa_available"] = available
        payload["vpa_error"] = error
        return payload

    # -- game directory preparation ---------------------------------------

    def _run_root(self):
        root = self.run_dir
        # A run directory is "<root>/vpa-XXXXXXXX" and the game directory is
        # "<run>/g": 15 extra characters.  VPA silently exits when the game
        # directory path is longer than 66 characters.
        if len(root) + 15 > VPA_MAX_GAME_DIR:
            root = tempfile.gettempdir()
        return root

    def _install_support_files(self, game_dir):
        """Copy missing game-support files from --vpa-game-template.

        Archives often contain only the DB; VPA then fails with
        "Can't read file PLANET.NM" / "RACE.NM".  Files already present in
        the archive are never overwritten.
        """
        if not os.path.isdir(self.game_template):
            return
        present = {name.lower() for name in os.listdir(game_dir)}
        template = {}
        for name in os.listdir(self.game_template):
            template.setdefault(name.lower(), name)
        for needed in VPA_SUPPORT_FILES:
            if needed.lower() in present:
                continue
            source_name = template.get(needed.lower())
            if source_name is None:
                continue
            source = os.path.join(self.game_template, source_name)
            if not os.path.isfile(source):
                continue
            shutil.copyfile(source, os.path.join(game_dir, needed))

    # -- launch ------------------------------------------------------------

    def open(self, base_id, db_path):
        available, vpa_error = self.availability()
        if not available:
            raise ApiError(503, vpa_error or "VPA недоступна")

        base, archive_path, chosen = self.viewer.select_db(base_id, db_path)
        match = VPA_DB_RE.match(chosen["name"])
        if not match:
            raise ApiError(
                400,
                "не удалось определить расу из имени DB",
                db=chosen["path"],
            )
        race = int(match.group(1))
        if not 1 <= race <= 11:
            raise ApiError(
                400, "раса вне диапазона 1..11", db=chosen["path"], race=race
            )

        extracted_dir, cached = self.viewer.extract(base, archive_path)
        extracted_real = os.path.realpath(extracted_dir)
        db_abs = os.path.realpath(os.path.join(extracted_real, chosen["path"]))
        try:
            common = os.path.commonpath([db_abs, extracted_real])
        except ValueError:
            common = None
        if common != extracted_real or not os.path.isfile(db_abs):
            raise ApiError(
                500, "DB не найдена после распаковки", db=chosen["path"]
            )
        source_dir = os.path.dirname(db_abs)

        run_root = self._run_root()
        try:
            os.makedirs(run_root, exist_ok=True)
            run_dir = tempfile.mkdtemp(prefix="vpa-", dir=run_root)
        except OSError as exc:
            raise ApiError(
                500, "не удалось создать каталог запуска VPA: {}".format(exc)
            )
        game_dir = os.path.join(run_dir, "g")
        if len(game_dir) > VPA_MAX_GAME_DIR:
            raise ApiError(
                500,
                "слишком длинный путь к каталогу игры для VPA (лимит {} символов)".format(
                    VPA_MAX_GAME_DIR
                ),
                game_dir=game_dir,
                length=len(game_dir),
            )

        try:
            os.makedirs(game_dir, exist_ok=True)
            shutil.copytree(source_dir, game_dir, dirs_exist_ok=True)
            self._install_support_files(game_dir)
        except OSError as exc:
            raise ApiError(
                500, "не удалось подготовить каталог игры VPA: {}".format(exc)
            )

        log_path = os.path.join(run_dir, "vpa.log")
        env = os.environ.copy()
        display = display_value(env)
        env["DISPLAY"] = display
        if self.scale is not None:
            env["VPA_SCALE"] = str(self.scale)

        try:
            with open(log_path, "wb") as log:
                proc = subprocess.Popen(
                    [self.binary, str(race), game_dir],
                    cwd=self.vpa_dir,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    **spawn_kwargs()
                )
        except OSError as exc:
            raise ApiError(500, "не удалось запустить VPA: {}".format(exc))

        time.sleep(VIEWER_START_GRACE)
        if proc.poll() is not None:
            tail = ""
            if os.path.isfile(log_path):
                with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    tail = fh.read()[-1500:]
            raise ApiError(
                500,
                "VPA завершилась сразу после запуска",
                returncode=proc.returncode,
                log=log_path,
                detail=tail,
            )

        self.viewer.track_child(proc)
        return {
            "ok": True,
            "started": True,
            "pid": proc.pid,
            "base_id": base_id,
            "db": chosen["path"],
            "db_name": chosen["name"],
            "race": race,
            "game_dir": game_dir,
            "log": log_path,
            "display": display,
            "extracted_dir": extracted_dir,
            "cached": cached,
            "launcher": "vpa",
        }


# ---------------------------------------------------------------------------
# INCOME_DB import status / background runner
# ---------------------------------------------------------------------------


class ImportStatus:
    def __init__(self):
        self._lock = threading.Lock()
        self._data = {
            "state": "idle",
            "found": [],
            "added": [],
            "skipped": [],
            "errors": [],
            "started_at": None,
            "finished_at": None,
            "message": "",
            "stage": "",
        }

    def snapshot(self):
        with self._lock:
            return json.loads(json.dumps(self._data))

    def update(self, **fields):
        with self._lock:
            self._data.update(fields)
            return json.loads(json.dumps(self._data))

    def set(self, data):
        with self._lock:
            self._data = {
                "state": data.get("state", "idle"),
                "found": list(data.get("found") or []),
                "added": list(data.get("added") or []),
                "skipped": list(data.get("skipped") or []),
                "errors": list(data.get("errors") or []),
                "started_at": data.get("started_at"),
                "finished_at": data.get("finished_at"),
                "message": data.get("message") or "",
                "stage": data.get("stage") or "",
            }
            return json.loads(json.dumps(self._data))


def _load_import_runner(project_root):
    # Load tools/import_income.py as a module without requiring package install.
    import importlib.util

    tools_dir = os.path.join(project_root, "tools")
    module_path = os.path.join(tools_dir, "import_income.py")
    if not os.path.isfile(module_path):
        return None
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    spec = importlib.util.spec_from_file_location("vpa_import_income", module_path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def start_income_import_thread(httpd, project_root, income_dir):
    status = httpd.import_status
    store = httpd.store
    viewer = httpd.viewer

    def progress(data):
        status.set(data)

    def worker():
        try:
            runner = _load_import_runner(project_root)
            if runner is None:
                status.set({
                    "state": "error",
                    "found": [],
                    "added": [],
                    "skipped": [],
                    "errors": [{"file": "(import)", "error": "tools/import_income.py не найден"}],
                    "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "message": "Импорт недоступен: tools/import_income.py не найден",
                    "stage": "error",
                })
                return
            result = runner.run_import(
                project_root=project_root,
                income_dir=income_dir,
                progress=progress,
                quiet=False,
                dry_run=False,
            )
            status.set(result)
            added = result.get("added") or []
            if result.get("state") == "done" and added:
                try:
                    store.reload()
                    viewer.attach_viewer_dbs()
                    httpd.rlist.store = store
                    print(
                        "[income] каталог перезагружен: {} баз".format(len(store.bases)),
                        file=sys.stderr,
                        flush=True,
                    )
                except Exception as exc:
                    status.update(
                        state="error",
                        message="Импорт завершён, но не удалось перезагрузить каталог: {}".format(exc),
                        errors=list(result.get("errors") or []) + [{"file": "(reload)", "error": str(exc)}],
                    )
                    traceback.print_exc()
        except Exception as exc:
            traceback.print_exc()
            status.set({
                "state": "error",
                "found": [],
                "added": [],
                "skipped": [],
                "errors": [{"file": "(import)", "error": str(exc)}],
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "message": "Ошибка импорта: {}".format(exc),
                "stage": "error",
            })

    t = threading.Thread(target=worker, name="income-import", daemon=True)
    t.start()
    return t


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "VPABaseWeb/1.1"
    sys_version = ""

    # -- plumbing ----------------------------------------------------------

    def do_GET(self):
        self._handle(head=False)

    def do_HEAD(self):
        self._handle(head=True)

    def do_POST(self):
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            params = parse_qs(parsed.query, keep_blank_values=True)
            if path in ("/api/viewer/open", "/api/vpa/open"):
                payload = self._read_request_body(params)
                base_id = payload.get("id")
                if not isinstance(base_id, str) or not base_id:
                    raise ApiError(400, "id parameter is required")
                db_path = payload.get("db")
                if db_path is not None and not isinstance(db_path, str):
                    raise ApiError(400, "db must be a string")
                if path == "/api/vpa/open":
                    result = self.server.vpa.open(base_id, db_path)
                else:
                    result = self.server.viewer.open(base_id, db_path)
                self._send_json(200, result)
            else:
                raise ApiError(404, "unknown API endpoint", path=path)
        except ApiError as exc:
            self._send_json(exc.status, exc.payload)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:  # pragma: no cover - defensive
            traceback.print_exc()
            self._send_json(500, {"error": "internal server error"})

    def _read_request_body(self, params):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            raise ApiError(400, "invalid Content-Length")
        if length < 0:
            raise ApiError(400, "invalid Content-Length")
        if length > MAX_JSON_BODY:
            raise ApiError(413, "request body too large")
        raw = self.rfile.read(length) if length else b""

        payload = {}
        if raw:
            content_type = (
                (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            )
            if content_type == "application/x-www-form-urlencoded":
                form = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
                payload = {key: values[0] for key, values in form.items() if values}
            else:
                try:
                    data = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise ApiError(400, "invalid JSON body")
                if not isinstance(data, dict):
                    raise ApiError(400, "JSON body must be an object")
                payload = data

        for key in ("id", "db"):
            if key not in payload and params.get(key):
                payload[key] = params[key][0]
        return payload

    def _handle(self, head):
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            params = parse_qs(parsed.query, keep_blank_values=True)
            if path == "/api/health":
                self._send_json(200, {"ok": True}, head=head)
            elif path == "/api/import-status":
                self._send_json(200, self.server.import_status.snapshot(), head=head)
            elif path == "/api/summary":
                self._send_json(200, self.server.store.summary_payload(), head=head)
            elif path == "/api/bases":
                self._send_json(
                    200, self.server.store.filter_bases(params), head=head
                )
            elif path == "/api/base" or path.startswith("/api/base/"):
                self._serve_base(path, params, head)
            elif path == "/api/viewer/dbs":
                base_id = first_param(params, "id")
                if not base_id:
                    raise ApiError(400, "id parameter is required")
                self._send_json(
                    200, self.server.vpa.dbs_payload(base_id), head=head
                )
            elif path == "/api/rlist-game":
                artifact_id = first_param(params, "id")
                if not artifact_id:
                    raise ApiError(400, "id parameter is required")
                self._send_json(
                    200, self.server.rlist.game_payload(artifact_id), head=head
                )
            elif path == "/api/reports":
                self._send_json(200, self.server.store.artifacts, head=head)
            elif path == "/api/report":
                self._serve_report(params, head)
            elif path.startswith("/api/"):
                raise ApiError(404, "unknown API endpoint", path=path)
            else:
                self._serve_static(path, head)
        except ApiError as exc:
            self._send_json(exc.status, exc.payload, head=head)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:  # pragma: no cover - defensive
            traceback.print_exc()
            self._send_json(500, {"error": "internal server error"}, head=head)

    def _send_json(self, status, payload, head=False):
        body = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        self._send_bytes(
            status, body, "application/json; charset=utf-8", head=head
        )

    def _send_bytes(self, status, body, content_type, head=False, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def log_message(self, fmt, *args):
        sys.stderr.write(
            "[{}] {}\n".format(self.log_date_time_string(), fmt % args)
        )

    # -- API ---------------------------------------------------------------

    def _serve_base(self, path, params, head):
        base_id = first_param(params, "id")
        if base_id is None and path.startswith("/api/base/"):
            base_id = path[len("/api/base/") :]
        if not base_id:
            raise ApiError(400, "id parameter is required")
        base = self.server.store.bases_by_id.get(base_id)
        if base is None:
            raise ApiError(404, "base not found", id=base_id)
        self._send_json(200, base, head=head)

    def _serve_report(self, params, head):
        raw_path = first_param(params, "path")
        if raw_path is None:
            report_id = first_param(params, "id")
            if report_id:
                artifact = self.server.store.artifacts_by_id.get(report_id)
                utf8_paths = (artifact or {}).get("utf8_paths") or []
                if not utf8_paths:
                    raise ApiError(
                        404,
                        "report has no UTF-8 text file",
                        id=report_id,
                    )
                raw_path = utf8_paths[0]
        if not raw_path:
            raise ApiError(400, "path parameter is required")

        if raw_path.startswith(ARCHIVE_URI_PREFIX):
            text = self.server.archive_reports.read(raw_path)
            self._send_bytes(
                200,
                text.encode("utf-8"),
                "text/plain; charset=utf-8",
                head=head,
            )
            return

        abs_path = resolve_report_path(self.server.project_root, raw_path)
        try:
            size = os.path.getsize(abs_path)
            if size > MAX_REPORT_BYTES:
                raise ApiError(413, "report is too large", size=size)
            with open(abs_path, "rb") as fh:
                data = fh.read()
        except FileNotFoundError:
            raise ApiError(404, "report file not found")
        except OSError as exc:
            raise ApiError(500, "cannot read report: {}".format(exc))

        text = data.decode("utf-8", errors="replace")
        self._send_bytes(
            200, text.encode("utf-8"), "text/plain; charset=utf-8", head=head
        )

    # -- static ------------------------------------------------------------

    def _serve_static(self, path, head):
        static_dir = self.server.static_dir
        if path in ("/", "/index.html"):
            rel = "index.html"
        elif path == "/favicon.ico":
            self._send_bytes(204, b"", "image/x-icon", head=head)
            return
        elif path.startswith("/static/"):
            rel = path[len("/static/") :]
        else:
            raise ApiError(404, "not found", path=path)
        if not rel:
            raise ApiError(404, "not found")

        static_root = os.path.realpath(static_dir)
        abs_path = os.path.realpath(os.path.join(static_root, rel))
        try:
            common = os.path.commonpath([abs_path, static_root])
        except ValueError:
            raise ApiError(404, "not found")
        if common != static_root or not os.path.isfile(abs_path):
            raise ApiError(404, "not found")

        ext = os.path.splitext(abs_path)[1].lower()
        content_type = CONTENT_TYPES.get(ext, "application/octet-stream")
        headers = {}
        if content_type.startswith("text/html"):
            headers["Content-Security-Policy"] = PAGE_CSP
        with open(abs_path, "rb") as fh:
            data = fh.read()
        self._send_bytes(
            200, data, content_type, head=head, headers=headers
        )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def build_parser():
    parser = argparse.ArgumentParser(
        description="Read-only web UI and JSON API for the VGA Planets base library."
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="bind address")
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="TCP port (default 8766)"
    )
    parser.add_argument(
        "--data-dir",
        default=DEFAULT_DATA_DIR,
        help="directory with bases.json and reports.json",
    )
    parser.add_argument(
        "--project-root",
        default=DEFAULT_PROJECT_ROOT,
        help="project root used to resolve report paths",
    )
    parser.add_argument(
        "--static",
        default=DEFAULT_STATIC_DIR,
        help="directory with index.html, app.js and style.css",
    )
    parser.add_argument(
        "--viewer-dir",
        default=None,
        help="directory with the Java VPA DB Viewer (jc.jar, lib/); "
        "default: <project-root>/viewer/vpa_base_viewer",
    )
    parser.add_argument(
        "--viewer-cache-dir",
        default=None,
        help="cache for extracted archives and viewer logs; "
        "default: <tmp>/vpa_web_viewer_cache",
    )
    parser.add_argument(
        "--java",
        default="java",
        help="Java executable used to launch the viewer (default: java)",
    )
    parser.add_argument(
        "--rlist-db",
        default=None,
        help="sqlite R-LIST database with HISTORY/FAMEHALL for /api/rlist-game; "
        "default: <project-root>/VGAP_Rlist_db/rlist.db",
    )
    parser.add_argument(
        "--vpa-dir",
        default=None,
        help="directory with the native VPA client (VPA/VPA.exe, VPA.MSG, "
        "plugins/); default: <project-root>/viewer/vpa/linux-x86_64 on Linux, "
        "<project-root>/viewer/vpa/windows-x86 on Windows, unset elsewhere",
    )
    parser.add_argument(
        "--vpa-game-template",
        default=None,
        help="directory with real game-support files (PLANET.NM, RACE.NM, "
        "HULLSPEC.DAT, ...) used when an archive does not contain them; "
        "default: <project-root>/viewer/vpa/game_data",
    )
    parser.add_argument(
        "--vpa-run-dir",
        default=None,
        help="root for isolated VPA run directories (short paths required, "
        "VPA limit is 66 chars for the game directory); "
        "default: <tmp>/{}".format(DEFAULT_VPA_RUN_NAME),
    )
    parser.add_argument(
        "--vpa-scale",
        default=None,
        help="optional value passed to VPA as the VPA_SCALE environment "
        "variable (not set by default)",
    )
    parser.add_argument(
        "--income-dir",
        default=None,
        help="directory with incoming user archives to import at startup; "
        "default: <project-root>/INCOME_DB",
    )
    parser.add_argument(
        "--no-income",
        action="store_true",
        help="do not scan/import INCOME_DB at startup",
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    project_root = os.path.abspath(os.path.expanduser(args.project_root))
    data_dir = os.path.abspath(os.path.expanduser(args.data_dir))
    static_dir = os.path.abspath(os.path.expanduser(args.static))
    viewer_dir = (
        os.path.abspath(os.path.expanduser(args.viewer_dir))
        if args.viewer_dir
        else os.path.join(project_root, *DEFAULT_VIEWER_SUBDIR)
    )
    viewer_cache_dir = (
        os.path.abspath(os.path.expanduser(args.viewer_cache_dir))
        if args.viewer_cache_dir
        else os.path.join(tempfile.gettempdir(), DEFAULT_VIEWER_CACHE_NAME)
    )
    vpa_dir = (
        os.path.abspath(os.path.expanduser(args.vpa_dir))
        if args.vpa_dir
        else default_vpa_dir(project_root)
    )
    vpa_game_template = (
        os.path.abspath(os.path.expanduser(args.vpa_game_template))
        if args.vpa_game_template
        else os.path.join(project_root, *DEFAULT_VPA_SUBDIR, "game_data")
    )
    vpa_run_dir = (
        os.path.abspath(os.path.expanduser(args.vpa_run_dir))
        if args.vpa_run_dir
        else os.path.join(tempfile.gettempdir(), DEFAULT_VPA_RUN_NAME)
    )
    rlist_db = (
        os.path.abspath(os.path.expanduser(args.rlist_db))
        if args.rlist_db
        else os.path.join(project_root, "VGAP_Rlist_db", "rlist.db")
    )

    if not os.path.isdir(project_root):
        parser.error("project root is not a directory: {}".format(project_root))
    if not os.path.isdir(data_dir):
        parser.error("data directory is not a directory: {}".format(data_dir))
    if not os.path.isdir(static_dir):
        parser.error("static directory is not a directory: {}".format(static_dir))
    for name in ("bases.json", "reports.json"):
        if not os.path.isfile(os.path.join(data_dir, name)):
            parser.error("missing {} in {}".format(name, data_dir))

    try:
        store = DataStore(data_dir)
    except (OSError, ValueError) as exc:
        parser.error("cannot load data: {}".format(exc))

    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as exc:
        print(
            "cannot bind {}:{}: {}".format(args.host, args.port, exc),
            file=sys.stderr,
        )
        return 1

    viewer = ViewerManager(
        project_root,
        store,
        viewer_dir,
        viewer_cache_dir,
        java=args.java,
    )
    scan_started = time.time()
    viewer.attach_viewer_dbs()
    print(
        "viewer dbs: scanned {} bases in {:.2f}s".format(
            len(store.bases), time.time() - scan_started
        ),
        file=sys.stderr,
        flush=True,
    )
    vpa = VpaLauncher(
        viewer,
        vpa_dir,
        vpa_game_template,
        vpa_run_dir,
        scale=args.vpa_scale,
    )
    httpd.daemon_threads = True
    httpd.store = store
    httpd.project_root = project_root
    httpd.static_dir = static_dir
    httpd.viewer = viewer
    httpd.vpa = vpa
    httpd.rlist = RlistGameMatcher(rlist_db, store)
    httpd.archive_reports = ArchiveReportReader(
        project_root, seven_zip=viewer.seven_zip
    )
    httpd.import_status = ImportStatus()
    httpd.income_dir = (
        os.path.abspath(os.path.expanduser(args.income_dir))
        if args.income_dir
        else os.path.join(project_root, "INCOME_DB")
    )
    host, port = httpd.server_address[:2]
    print(
        "VGA Planets base library: http://{}:{}/  (data: {}, project: {})".format(
            host, port, data_dir, project_root
        ),
        flush=True,
    )
    viewer_ok, viewer_error = viewer.availability()
    print(
        "viewer: {} ({})".format(
            "ready" if viewer_ok else "unavailable",
            viewer_error or viewer_dir,
        ),
        file=sys.stderr,
        flush=True,
    )
    vpa_ok, vpa_error = vpa.availability()
    print(
        "vpa: {} ({})".format(
            "ready" if vpa_ok else "unavailable",
            vpa_error or vpa_dir or "not configured",
        ),
        file=sys.stderr,
        flush=True,
    )
    print(
        "rlist db: {} ({})".format(
            "ready" if os.path.isfile(rlist_db) else "missing",
            rlist_db,
        ),
        file=sys.stderr,
        flush=True,
    )
    if args.no_income:
        httpd.import_status.update(state="idle", message="Импорт INCOME_DB отключён (--no-income)")
        print("income: disabled (--no-income)", file=sys.stderr, flush=True)
    else:
        found_names = []
        try:
            if os.path.isdir(httpd.income_dir):
                for name in sorted(os.listdir(httpd.income_dir)):
                    p = os.path.join(httpd.income_dir, name)
                    if os.path.isfile(p) and not name.startswith(".") and os.path.splitext(name)[1].lower() in {".7z", ".zip", ".rar"}:
                        found_names.append(name)
        except OSError:
            found_names = []
        if found_names:
            httpd.import_status.update(
                state="running",
                found=found_names,
                message="Найдены новые базы: {} — добавляю в библиотеку…".format(", ".join(found_names)),
                stage="scan",
                started_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
            )
            print("income: found {} file(s) in {}, importing in background".format(len(found_names), httpd.income_dir), file=sys.stderr, flush=True)
            start_income_import_thread(httpd, project_root, httpd.income_dir)
        else:
            httpd.import_status.update(state="idle", message="Новых файлов в INCOME_DB нет")
            print("income: idle (no files in {})".format(httpd.income_dir), file=sys.stderr, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

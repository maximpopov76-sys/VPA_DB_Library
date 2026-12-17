#!/usr/bin/env python3
"""Match VGA Planets player names against persons in the historical R-LIST DB.

The R-LIST database (``VGAP_Rlist_db/rlist.db``) stores player names in Latin
transliteration, while reports, FILES.BBS and player lists use Russian names,
short nicknames or mixed spellings.  This module provides:

* ``translit_ru_to_lat(name)`` -- several transliteration variants for a name;
* ``find_persons(query, ...)`` -- ranked person candidates with a confidence;
* ``best_rating(person_id, ...)`` -- best R-LIST rank/rating ever for a person;
* ``match_player(name, ...)`` -- convenience wrapper combining both;
* a CLI (``python3 scripts/rlist_match.py "Дмитрий Кузьмин"``, ``--probe``,
  ``--selftest``).

Only the Python 3 standard library is used (sqlite3, unicodedata, difflib, re,
json, argparse, ...).  The SQLite database is always opened read-only.
"""

from __future__ import annotations

import argparse
import difflib
import functools
import heapq
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from urllib.parse import quote

__all__ = [
    "KNOWN_ALIASES",
    "ALIAS_NOTES",
    "DEFAULT_DB",
    "translit_ru_to_lat",
    "normalize_name",
    "find_persons",
    "best_rating",
    "match_player",
]

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(MODULE_DIR)
DEFAULT_DB = os.environ.get("VPA_RLIST_DB") or os.path.join(
    PROJECT_ROOT, "VGAP_Rlist_db", "rlist.db"
)
DEFAULT_PROBE_OUT = os.path.join(
    PROJECT_ROOT, "analysis", "rlist", "rlist_match_probe.json"
)

# ---------------------------------------------------------------------------
# Transliteration
# ---------------------------------------------------------------------------

# Russian letter -> possible Latin renderings, most common first.  The order
# matters: variant generation is ordered by "cost" (number of deviations from
# the most common spelling), so the first option always wins ties.
_RU_TRANSLIT = {
    "а": ("a",),
    "б": ("b",),
    "в": ("v",),
    "г": ("g",),
    "д": ("d",),
    "е": ("e", "ye"),
    "ё": ("e", "yo"),
    "ж": ("zh", "j"),
    "з": ("z",),
    "и": ("i",),
    "й": ("y", "i", "j"),
    "к": ("k", "c"),
    "л": ("l",),
    "м": ("m",),
    "н": ("n",),
    "о": ("o",),
    "п": ("p",),
    "р": ("r",),
    "с": ("s",),
    "т": ("t",),
    "у": ("u",),
    "ф": ("f", "ph"),
    "х": ("kh", "h"),
    "ц": ("ts", "c"),
    "ч": ("ch",),
    "ш": ("sh",),
    "щ": ("shch", "sch", "sh"),
    "ъ": ("",),
    "ы": ("y", "i"),
    "ь": ("",),
    "э": ("e",),
    "ю": ("yu", "iu", "ju", "u"),
    "я": ("ya", "ia", "ja"),
}

# Consonant digraphs that are transliterated as a unit.
_RU_DIGRAPHS = {
    "дж": ("j", "dzh"),
    "кс": ("x", "ks"),
}

_MAX_TOKEN_VARIANTS = 24
_MAX_NAME_VARIANTS = 40

_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
_PUNCT_RE = re.compile(
    r"[.\-_/\\:;,\"()\[\]{}!?«»“”„…|+*=~^#$%&<>]+", re.UNICODE
)


def _is_cyrillic(ch: str) -> bool:
    return "\u0400" <= ch <= "\u04FF"


def _strip_accents(text: str) -> str:
    """Remove Latin diacritics without decomposing Cyrillic letters (й, ё)."""
    out = []
    for ch in text:
        if _is_cyrillic(ch):
            out.append(ch)
        else:
            decomposed = unicodedata.normalize("NFKD", ch)
            out.extend(c for c in decomposed if not unicodedata.combining(c))
    return "".join(out)


def _clean_text(value) -> str:
    """Normalise punctuation/whitespace but keep letters and digits."""
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = _strip_accents(text)
    text = text.replace("’", "'").replace("`", "'")
    # Drop apostrophes inside words: grebl'ov -> greblov.
    text = re.sub(r"(?<=[^\W\d_])'(?=[^\W\d_])", "", text, flags=re.UNICODE)
    text = _PUNCT_RE.sub(" ", text)
    return " ".join(text.split())


def _tokens(value) -> list[str]:
    return _WORD_RE.findall(_clean_text(value))


def _alias_key(value) -> str:
    """Key used for nickname/alias lookups (keeps digits, e.g. '/21 host')."""
    return _clean_text(value).lower().replace("ё", "е")


def _capped_combinations(options, cap: int):
    """Enumerate combinations of per-position options, cheapest first."""
    if not options:
        return [()]
    start = tuple(0 for _ in options)
    heap = [(0, start)]
    seen = {start}
    result = []
    while heap and len(result) < cap:
        cost, indexes = heapq.heappop(heap)
        result.append(tuple(options[i][j] for i, j in enumerate(indexes)))
        for pos in range(len(options)):
            if indexes[pos] + 1 < len(options[pos]):
                nxt = list(indexes)
                nxt[pos] += 1
                nxt = tuple(nxt)
                if nxt not in seen:
                    seen.add(nxt)
                    heapq.heappush(heap, (cost + 1, nxt))
    return result


def _suffix_variants(word: str) -> list[str]:
    """Common Russian surname/name ending spellings (-ov/-off/-ow, -y/-iy...)."""
    out = []
    if word.endswith("ov"):
        out.extend((word[:-2] + "off", word[:-2] + "ow"))
    if word.endswith("ev"):
        out.extend((word[:-2] + "eff", word[:-2] + "ew"))
    if word.endswith("y"):
        out.extend((word[:-1] + "iy", word[:-1] + "i"))
    elif word.endswith("i"):
        out.append(word[:-1] + "y")
    if word.endswith("iy"):
        out.append(word[:-2] + "y")
    if word.endswith("ii"):
        out.append(word[:-2] + "i")
    if word.endswith("sky"):
        out.extend((word[:-3] + "ski", word[:-3] + "skiy"))
    elif word.endswith("skiy"):
        out.append(word[:-3] + "sky")
    return out


def _translit_token(token: str) -> list[str]:
    """All reasonable Latin renderings of one token (may be mixed script)."""
    options = []
    i = 0
    lowered = token.lower()
    while i < len(lowered):
        pair = lowered[i : i + 2]
        if pair in _RU_DIGRAPHS and _is_cyrillic(pair[0]):
            options.append(_RU_DIGRAPHS[pair])
            i += 2
            continue
        ch = lowered[i]
        if _is_cyrillic(ch):
            options.append(_RU_TRANSLIT.get(ch, (ch,)))
        else:
            options.append((ch,))
        i += 1

    combos = ["".join(combo) for combo in _capped_combinations(options, _MAX_TOKEN_VARIANTS)]
    variants = []
    for index, word in enumerate(combos):
        variants.append(word)
        if index == 0:
            # Suffix spelling variants only for the primary rendering: this
            # keeps them from crowding out genuinely different transliterations.
            variants.extend(_suffix_variants(word))

    result = []
    seen = set()
    for word in variants:
        if word and word not in seen:
            seen.add(word)
            result.append(word)
    return result[:_MAX_TOKEN_VARIANTS]


def _latin_variants(name) -> list[str]:
    """Latin transliteration variants of a full name (tokens combined)."""
    tokens = _tokens(name)
    if not tokens:
        return []
    token_options = [_translit_token(token) for token in tokens]
    if any(not options for options in token_options):
        return []
    result = []
    seen = set()
    for combo in _capped_combinations(token_options, _MAX_NAME_VARIANTS):
        variant = " ".join(combo)
        if variant not in seen:
            seen.add(variant)
            result.append(variant)
    return result


def translit_ru_to_lat(name) -> list[str]:
    """Return Latin transliteration variants for a Russian/Latin name.

    Handles mixed Latin/Cyrillic spellings, initials, hyphens and punctuation.
    The first variant is always the most common (scientific-ish) rendering.

    >>> translit_ru_to_lat("Дмитрий Кузьмин")[0]
    'dmitry kuzmin'
    """
    return _latin_variants(name)


def normalize_name(value) -> str:
    """Lower-case Latin form of a name using the primary transliteration."""
    variants = _latin_variants(value)
    if variants:
        return variants[0]
    return " ".join(_tokens(value)).lower()


# ---------------------------------------------------------------------------
# Nicknames / aliases
# ---------------------------------------------------------------------------

#: Known nicknames and host abbreviations.  Keys are matched case-insensitively
#: after punctuation normalisation; values are full player names (str or list).
#: An empty tuple means "known alias, but the real name is unknown".
KNOWN_ALIASES = {
    # FILES.BBS "Сокращения имен игроков"
    "AR": ("Alexey Ryahovsky",),
    "ARj": (),  # younger brother of AR; real name is not documented
    "MB": ("Max Buldukyan",),
    "AG": ("Alexander Gulak",),
    "Foma": ("Viktor Grachev",),
    "DK": ("Dmitry Kuzmin",),
    "DT": ("Dmitry Tetuhin",),
    "SM": ("Sergey Murzin",),
    "IM": ("Igor Markevich",),
    "IMo": ("Igor Monahov",),
    "IS": ("Ihor Shashkov",),
    "AS": ("Alexandre Sinelnikov",),
    "JM": ("John Matvievsky",),
    "GO": ("George Osipov",),
    "YB": ("Yaroslav Berezhovsky",),
    "AI": ("Alex Ivlev",),
    "VO": ("Vano Opulsky",),
    # Abbreviations present in FILES.BBS but never expanded there
    "NP": (),
    "KK": (),
    "EG": (),
    "MP": (),
    # Host nicknames (FILES.BBS header)
    "HHH": ("Alexander Sessa",),
    "High Hill Host": ("Alexander Sessa",),
    "GH": ("Mike Belonosov",),
    "Grizzly Host": ("Mike Belonosov",),
    "VVH": ("Vano Opulsky",),
    "Vice Versa Host": ("Vano Opulsky",),
    "LKKSH": ("Dmitry Shimalin",),
    "Lost KK Soul Host": ("Dmitry Shimalin",),
    "Lazer Host": ("Andrey Chuprakov",),
    "CWS Host": ("Nik Paramzin",),
    "/21 Host": ("Dmitry Kuzmin",),
    # Nicknames from reports / player lists
    "Бирдмен": ("Dmitry Tetuhin",),
    "Birdman": ("Dmitry Tetuhin",),
    "Бёрдмен": ("Dmitry Tetuhin",),
}

#: Human-readable notes for aliases that cannot be resolved (or need context).
ALIAS_NOTES = {
    "arj": "ARj -- младший брат AR (Alexey Ryahovsky); настоящее имя не задокументировано",
    "np": "NP -- сокращение из FILES.BBS, расшифровка не задокументирована",
    "kk": "KK -- сокращение из FILES.BBS, расшифровка не задокументирована",
    "eg": "EG -- сокращение из FILES.BBS, расшифровка не задокументирована",
    "mp": "MP -- сокращение из FILES.BBS, расшифровка не задокументирована",
    "foma": "Foma -- по FILES.BBS это Viktor Grachev (в rlist.db отсутствует)",
    "dt": "DT -- по FILES.BBS это Dmitry Tetuhin (в rlist.db отсутствует)",
    "sm": "SM -- по FILES.BBS это Sergey Murzin (в rlist.db отсутствует)",
    "mb": "MB -- по FILES.BBS это Max Buldukyan (в rlist.db отсутствует)",
    "yb": "YB -- Yaroslav Berezhovsky; в базе записан как Yaroslav Berezovsky",
    "go": "GO -- George Osipov; в базе записан как George Ossipov",
}


def _merged_aliases(aliases=None) -> dict:
    merged = {}
    for key, value in KNOWN_ALIASES.items():
        merged[_alias_key(key)] = value
    if aliases:
        for key, value in aliases.items():
            merged[_alias_key(key)] = value
    return merged


# ---------------------------------------------------------------------------
# String similarity
# ---------------------------------------------------------------------------

# First-name equivalence groups.  They only give a small score bonus; they are
# deliberately not used as hard replacements (Alex can be Alexander or Alexey).
_FIRST_NAME_GROUPS = (
    ("dmitry", "dmitriy", "dimitry", "dmitri", "dima", "mitya"),
    ("alexander", "alexandr", "aleksandr", "aleksander", "sasha", "shura"),
    ("alexey", "alexei", "aleksey", "aleksei", "alesha", "lyosha"),
    ("alex",),
    ("max", "maxim", "maksim", "maxsim"),
    ("mike", "michael", "mikhail", "mihail", "misha"),
    ("mayk", "mayk", "majk", "maik", "mike"),
    ("nikolay", "nikolai", "nick", "nickolay", "kolya"),
    ("sergey", "sergei", "serg", "serge", "sergej", "sergiy", "serezha"),
    ("eugene", "evgeny", "eugeny", "evgeniy", "evgeni", "zhenya"),
    ("vladimir", "vova", "vlad", "volodya"),
    ("yuri", "yury", "yuriy", "yura"),
    ("andrey", "andrei", "andrew", "andy"),
    ("viktor", "victor", "vitya"),
    ("george", "georgy", "georgi", "gosha", "zhora"),
    ("ivan", "vano", "vanya", "vania"),
    ("pavel", "pasha", "paul"),
    ("konstantin", "kostya", "constantine"),
    ("anatoly", "anatoli", "tolya"),
    ("vitaly", "vitaliy", "vitali"),
    ("valery", "valeri"),
    ("vasily", "vasili", "vasya"),
    ("roman", "roma"),
    ("yaroslav", "yarik"),
    ("svetlana", "sveta"),
    ("tatiana", "tatyana", "tanya"),
)

_FIRST_NAME_INDEX = {}
for _group_id, _group in enumerate(_FIRST_NAME_GROUPS):
    for _token in _group:
        _FIRST_NAME_INDEX.setdefault(_token, set()).add(_group_id)


@functools.lru_cache(maxsize=131072)
def _token_ratio(a: str, b: str) -> float:
    """Similarity of two name tokens (initials and diminutives included)."""
    if a == b:
        return 1.0
    if len(a) == 1 or len(b) == 1:
        short, long_ = (a, b) if len(a) == 1 else (b, a)
        if long_.startswith(short):
            return 0.9
        return difflib.SequenceMatcher(None, a, b).ratio() * 0.5
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    if min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)):
        ratio = max(ratio, 0.9)
    return ratio


def _surname_ratio(a: str, b: str) -> float:
    """Strict surname similarity (no prefix bonus: Orlov != Orlovsky)."""
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _first_names_related(a: str, b: str) -> bool:
    if a == b:
        return True
    if _FIRST_NAME_INDEX.get(a, set()) & _FIRST_NAME_INDEX.get(b, set()):
        return True
    return _token_ratio(a, b) >= 0.8


def _compare(qv: str, qt: tuple, pv: str, pt: tuple) -> float:
    """Score one query variant against one person variant (0..1)."""
    if qv == pv:
        return 1.0
    if qt == pt:
        return 0.97

    full = difflib.SequenceMatcher(None, qv, pv).ratio()
    token_scores = [max(_token_ratio(q, p) for p in pt) for q in qt]
    average = sum(token_scores) / len(token_scores)

    extra_q = max(0, len(qt) - len(pt))
    extra_p = max(0, len(pt) - len(qt))
    score = average * (1.0 - 0.03 * min(extra_p, 4) - 0.02 * min(extra_q, 4))
    score = max(score, full * 0.96)

    if len(qt) >= 2 and len(pt) >= 2:
        first_ratio = _token_ratio(qt[0], pt[0])
        if _first_names_related(qt[0], pt[0]):
            score += 0.05
        surname_ratio = _surname_ratio(qt[-1], pt[-1])
        if surname_ratio >= 0.995:
            score += 0.02
        elif surname_ratio < 0.55:
            # Different surname: do not pretend this is the same person.
            score = min(score, 0.42)
        elif surname_ratio < 0.72:
            score = min(score, 0.55)
        elif surname_ratio < 0.85:
            # Similar but distinct surname (Orlov / Orlovsky, Kuzmin /
            # Kuzminyh): keep it visible, never call it a high-confidence match.
            score = min(score, 0.8)
        first_related = _first_names_related(qt[0], pt[0])
        different_first = qt[0][:1] != pt[0][:1] and not first_related
        if (
            not first_related
            and (first_ratio < 0.55 or different_first)
            and surname_ratio < 0.995
        ):
            # Clearly different first name and not the same surname.
            score = min(score, 0.6)
        if first_ratio < 0.7 and surname_ratio < 0.8:
            # Neither the first name nor the surname is convincing.
            score = min(score, 0.62)
    elif len(pt) == 1 and len(qt) >= 2:
        # A person known only by a bare first name/nickname is a weak match
        # for a full "first last" query.
        score = min(score, 0.6)
    elif len(qt) == 1 and len(pt) >= 2:
        # A single token (usually a surname or nickname) must at least be
        # close to the person's surname; matching just the first name is weak.
        if _token_ratio(qt[0], pt[-1]) < 0.7:
            score = min(score, 0.6)
    if len(qt) == 1 and len(qt[0]) <= 2 and qt[0] != pt[0]:
        # Two-letter nicknames are only convincing through the alias table.
        score = min(score, 0.6)
    return min(score, 0.999)


# ---------------------------------------------------------------------------
# Person index
# ---------------------------------------------------------------------------

_PERSON_CACHE = {}


def _connect(db_path: str) -> sqlite3.Connection:
    path = os.path.abspath(os.path.expanduser(db_path))
    if not os.path.exists(path):
        raise FileNotFoundError(f"R-LIST database not found: {path}")
    uri = "file:" + quote(path) + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _load_persons(db_path: str) -> list:
    path = os.path.abspath(os.path.expanduser(db_path))
    if not os.path.exists(path):
        raise FileNotFoundError(f"R-LIST database not found: {path}")
    stat = os.stat(path)
    key = (path, stat.st_mtime_ns, stat.st_size)
    cached = _PERSON_CACHE.get(key)
    if cached is not None:
        return cached

    conn = _connect(path)
    try:
        rows = conn.execute(
            "SELECT id, person_key, name_norm, display_name, distinguisher "
            "FROM persons ORDER BY id"
        ).fetchall()
    finally:
        conn.close()

    persons = []
    for row in rows:
        variants = []
        surname_initials = set()
        for variant in _latin_variants(row["name_norm"]):
            tokens = tuple(variant.split())
            variants.append((variant, tokens))
            if tokens:
                surname_initials.add(tokens[-1][:1])
        persons.append(
            {
                "id": row["id"],
                "person_key": row["person_key"],
                "name_norm": row["name_norm"],
                "display_name": row["display_name"],
                "distinguisher": row["distinguisher"],
                "variants": tuple(variants),
                "surname_initials": surname_initials,
            }
        )

    # Keep only the cache entry for the current database file.
    _PERSON_CACHE.clear()
    _PERSON_CACHE[key] = persons
    return persons


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

def _query_variants(query) -> list:
    """Latin variants for a query, trying cleaned-up forms of the input."""
    raw = str(query or "")
    forms = []

    def add_form(value):
        value = _clean_text(value)
        if value and value not in forms:
            forms.append(value)

    add_form(raw)
    add_form(re.sub(r"\([^)]*\)", " ", raw))  # drop "(/21)" addresses
    # "Фед: Дмитрий Кузьмин (/21)." -> "Дмитрий Кузьмин (/21)."
    match = re.match(r"^\s*[^:\s]{1,24}:\s*(.+)$", raw.strip())
    if match:
        add_form(match.group(1))
        add_form(re.sub(r"\([^)]*\)", " ", match.group(1)))

    variants = []
    seen = set()
    for form in forms:
        tokens = _tokens(form)
        # Drop patronymics from long Russian-style names.
        if len(tokens) >= 3:
            trimmed = [
                token
                for token in tokens
                if not re.search(
                    r"(ovich|evich|ovna|evna|ichna)$", token.lower()
                )
            ]
            if len(trimmed) >= 2 and trimmed != tokens:
                form = " ".join(trimmed)
        for variant in _latin_variants(form):
            if variant not in seen:
                seen.add(variant)
                variants.append((variant, tuple(variant.split())))
    return variants


def _score_persons(query, persons) -> list:
    """Return ``[(person, score, reason), ...]`` for every person."""
    q_variants = _query_variants(query)
    if not q_variants:
        return []

    # For full names the surname must share its first letter with one of the
    # person's surname variants.  Transliteration variants (kh/h, ts/c, zh/j,
    # ya/ia/ja, ...) are generated on both sides, so this pruning is safe while
    # cutting the comparison count by an order of magnitude.  If nothing
    # survives the filter (heavily misspelled surname), the full scan is used.
    pool = persons
    if all(len(tokens) >= 2 for _variant, tokens in q_variants):
        query_initials = {tokens[-1][:1] for _variant, tokens in q_variants}
        filtered = [
            person for person in persons if query_initials & person["surname_initials"]
        ]
        if filtered:
            pool = filtered

    results = []
    for person in pool:
        best = 0.0
        best_tag = ""
        for qv, qt in q_variants:
            for pv, pt in person["variants"]:
                # Cheap length pruning: very different lengths cannot match.
                if len(qt) >= 2 and len(pt) >= 2:
                    if abs(len(qv) - len(pv)) > max(
                        4, int(0.45 * max(len(qv), len(pv)))
                    ):
                        continue
                elif len(qt) == 1:
                    # A single token must be close in length to at least one
                    # token of the person name (it may be any of them).
                    if all(
                        abs(len(qt[0]) - len(token))
                        > max(3, int(0.5 * max(len(qt[0]), len(token))))
                        for token in pt
                    ):
                        continue
                score = _compare(qv, qt, pv, pt)
                if score > best:
                    best = score
                    if qv == pv:
                        best_tag = "exact"
                    elif qt == pt:
                        best_tag = "token-exact"
                    elif score >= 0.9:
                        best_tag = "translit"
                    else:
                        best_tag = "fuzzy"
                    if best >= 0.999:
                        break
            if best >= 0.999:
                break
        if best > 0.0:
            results.append((person, best, best_tag or "fuzzy"))
    results.sort(key=lambda item: (-item[1], item[0]["id"]))
    return results


def _confidence(score: float) -> str:
    if score >= 0.88:
        return "high"
    if score >= 0.65:
        return "medium"
    if score >= 0.45:
        return "low"
    return "none"


def _merge_result(groups: dict, person: dict, score: float, reason: str):
    key = person["name_norm"]
    group = groups.get(key)
    if group is None:
        group = {
            "name_norm": key,
            "person_ids": [],
            "display_names": [],
            "distinguishers": [],
            "score": 0.0,
            "reason": reason,
        }
        groups[key] = group
    if person["id"] not in group["person_ids"]:
        group["person_ids"].append(person["id"])
    if person["display_name"] not in group["display_names"]:
        group["display_names"].append(person["display_name"])
    if person["distinguisher"] and person["distinguisher"] not in group["distinguishers"]:
        group["distinguishers"].append(person["distinguisher"])
    if score > group["score"]:
        group["score"] = score
        group["reason"] = reason


def find_persons(
    query,
    db_path: str = DEFAULT_DB,
    aliases=None,
    limit: int = 10,
    min_score: float = 0.45,
    include_unresolved_alias: bool = True,
) -> list:
    """Find persons in the R-LIST DB matching a Russian/Latin name or nickname.

    Returns a list of dicts (best first)::

        {"name_norm", "display_name", "display_names", "distinguisher",
         "distinguishers", "person_ids", "score", "confidence", "reason",
         "in_db"}

    Persons sharing the same ``name_norm`` are grouped in one candidate with
    all ``person_ids`` (they differ only by address).  A known alias whose
    target is absent from the DB is returned as an ``in_db: False`` marker with
    score 0 (unless ``include_unresolved_alias`` is false).
    """
    if query is None or not str(query).strip():
        return []
    persons = _load_persons(db_path)
    alias_map = _merged_aliases(aliases)
    groups = {}

    for person, score, reason in _score_persons(query, persons):
        if score >= min_score:
            _merge_result(groups, person, score, reason)

    query_key = _alias_key(query)
    alias_target = alias_map.get(query_key)
    unresolved = []
    if alias_target is not None:
        targets = (
            alias_target
            if isinstance(alias_target, (list, tuple))
            else (alias_target,)
        )
        if not targets:
            unresolved.append({"target": None, "best": None})
        for target in targets:
            target_matches = _score_persons(target, persons)
            best = target_matches[0] if target_matches else None
            # Only take matches close to the best one: an exact target must not
            # drag in unrelated people with a similar first name.
            margin = max(0.8, (best[1] if best else 0.0) - 0.08)
            good = [item for item in target_matches if item[1] >= margin]
            if good:
                for person, score, _reason in good:
                    _merge_result(
                        groups,
                        person,
                        min(0.985, score * 0.98),
                        f"alias:{query_key}->{target}",
                    )
            else:
                unresolved.append({"target": target, "best": best})

    candidates = []
    for group in groups.values():
        score = group["score"]
        candidates.append(
            {
                "name_norm": group["name_norm"],
                "display_name": group["display_names"][0],
                "display_names": sorted(group["display_names"]),
                "distinguisher": "; ".join(group["distinguishers"]) or None,
                "distinguishers": sorted(group["distinguishers"]),
                "person_ids": sorted(group["person_ids"]),
                "score": round(score, 4),
                "confidence": _confidence(score),
                "reason": group["reason"],
                "in_db": True,
            }
        )
    candidates.sort(key=lambda item: (-item["score"], item["person_ids"][0]))
    candidates = candidates[: max(0, int(limit))]

    if include_unresolved_alias and unresolved:
        for item in unresolved:
            target = item["target"]
            best = item["best"]
            note = ALIAS_NOTES.get(query_key)
            if target is None:
                display = query_key.upper()
                reason = f"alias:{query_key}: цель неизвестна"
            else:
                display = target
                reason = f"alias:{query_key}->{target}: нет надёжного совпадения в rlist.db"
                if best is not None:
                    reason += (
                        f" (лучший нечёткий кандидат: {best[0]['display_name']},"
                        f" score={best[1]:.2f})"
                    )
            marker = {
                "name_norm": None,
                "display_name": display,
                "display_names": [display],
                "distinguisher": None,
                "distinguishers": [],
                "person_ids": [],
                "score": 0.0,
                "confidence": "none",
                "reason": reason,
                "in_db": False,
                "note": note,
            }
            candidates.append(marker)
    return candidates


# ---------------------------------------------------------------------------
# Best rating
# ---------------------------------------------------------------------------

_BEST_ENTRY_SQL = """
SELECT e.rank, e.rating, e.games, e.address, e.name, e.flag,
       s.id AS snapshot_id, s.version, s.snapshot_date, s.source_archive
FROM rlist_entries e
JOIN snapshots s ON s.id = e.snapshot_id
WHERE e.person_id = ?
ORDER BY e.rank ASC, e.rating DESC, s.snapshot_date ASC, s.version ASC
LIMIT 1
"""

_MAX_RATING_SQL = """
SELECT e.rank, e.rating, e.games, e.address, e.name,
       s.version, s.snapshot_date, s.source_archive
FROM rlist_entries e
JOIN snapshots s ON s.id = e.snapshot_id
WHERE e.person_id = ?
ORDER BY e.rating DESC, e.rank ASC, s.snapshot_date ASC, s.version ASC
LIMIT 1
"""

_AGG_SQL = """
SELECT COUNT(*) AS entries,
       COUNT(DISTINCT e.snapshot_id) AS snapshots,
       MIN(s.snapshot_date) AS first_date,
       MAX(s.snapshot_date) AS last_date
FROM rlist_entries e
JOIN snapshots s ON s.id = e.snapshot_id
WHERE e.person_id = ?
"""

_FAMEHALL_BEST_SQL = """
SELECT f.rank, f.rating, f.games, f.last_game,
       s.version, s.snapshot_date
FROM famehall_entries f
JOIN snapshots s ON s.id = f.snapshot_id
WHERE f.person_id = ?
ORDER BY f.rating DESC, f.rank ASC, s.snapshot_date DESC, s.version DESC
LIMIT 1
"""

_NLIST_BEST_SQL = """
SELECT n.rank, n.rating, n.games,
       s.version, s.snapshot_date
FROM nlist_entries n
JOIN snapshots s ON s.id = n.snapshot_id
WHERE n.person_id = ?
ORDER BY n.rank ASC, n.rating DESC, s.snapshot_date ASC, s.version ASC
LIMIT 1
"""


def _entry_to_dict(row) -> dict:
    if row is None:
        return None
    return {
        "rank": row["rank"],
        "rating": row["rating"],
        "games": row["games"],
        "address": row["address"],
        "entry_name": row["name"],
        "version": row["version"],
        "snapshot_date": row["snapshot_date"],
        "archive": row["source_archive"],
    }


def best_rating(person_id, db_path: str = DEFAULT_DB):
    """Best R-LIST result ever for one person.

    "Best" follows the project rule: lowest rank first, then higher rating,
    then the earlier snapshot (date, version).  The returned dict also contains
    the highest rating ever, aggregate counts and separate FameHall/N-LIST
    summaries.  Returns ``None`` if the person id is unknown.
    """
    person_id = int(person_id)
    conn = _connect(db_path)
    try:
        person = conn.execute(
            "SELECT id, person_key, name_norm, display_name, distinguisher "
            "FROM persons WHERE id = ?",
            (person_id,),
        ).fetchone()
        if person is None:
            return None

        best_row = conn.execute(_BEST_ENTRY_SQL, (person_id,)).fetchone()
        max_row = conn.execute(_MAX_RATING_SQL, (person_id,)).fetchone()
        agg = conn.execute(_AGG_SQL, (person_id,)).fetchone()

        famehall_count = conn.execute(
            "SELECT COUNT(*) FROM famehall_entries WHERE person_id = ?",
            (person_id,),
        ).fetchone()[0]
        famehall_row = (
            conn.execute(_FAMEHALL_BEST_SQL, (person_id,)).fetchone()
            if famehall_count
            else None
        )
        nlist_count = conn.execute(
            "SELECT COUNT(*) FROM nlist_entries WHERE person_id = ?",
            (person_id,),
        ).fetchone()[0]
        nlist_row = (
            conn.execute(_NLIST_BEST_SQL, (person_id,)).fetchone()
            if nlist_count
            else None
        )
        same_name = [
            row[0]
            for row in conn.execute(
                "SELECT id FROM persons WHERE name_norm = ? AND id <> ? ORDER BY id",
                (person["name_norm"], person_id),
            )
        ]
    finally:
        conn.close()

    best = _entry_to_dict(best_row)
    highest = _entry_to_dict(max_row)
    result = {
        "person_id": person["id"],
        "person_key": person["person_key"],
        "name_norm": person["name_norm"],
        "display_name": person["display_name"],
        "distinguisher": person["distinguisher"],
        "same_name_person_ids": same_name,
        "entries_count": agg["entries"],
        "snapshots_count": agg["snapshots"],
        "first_snapshot_date": agg["first_date"],
        "last_snapshot_date": agg["last_date"],
        "best_rank": best["rank"] if best else None,
        "best_rating": best["rating"] if best else None,
        "best_version": best["version"] if best else None,
        "best_snapshot_date": best["snapshot_date"] if best else None,
        "best_archive": best["archive"] if best else None,
        "best_address": best["address"] if best else None,
        "best_games": best["games"] if best else None,
        "best_entry_name": best["entry_name"] if best else None,
        "best_flag": best_row["flag"] if best_row else None,
        "max_rating": highest["rating"] if highest else None,
        "max_rating_rank": highest["rank"] if highest else None,
        "max_rating_version": highest["version"] if highest else None,
        "max_rating_date": highest["snapshot_date"] if highest else None,
        "max_rating_archive": highest["archive"] if highest else None,
        "famehall": (
            {
                "entries_count": famehall_count,
                "best_rank": famehall_row["rank"],
                "max_rating": famehall_row["rating"],
                "games": famehall_row["games"],
                "last_game": famehall_row["last_game"],
                "version": famehall_row["version"],
                "snapshot_date": famehall_row["snapshot_date"],
            }
            if famehall_row
            else ({"entries_count": 0} if not famehall_count else None)
        ),
        "nlist": (
            {
                "entries_count": nlist_count,
                "best_rank": nlist_row["rank"],
                "max_rating": nlist_row["rating"],
                "games": nlist_row["games"],
                "version": nlist_row["version"],
                "snapshot_date": nlist_row["snapshot_date"],
            }
            if nlist_row
            else ({"entries_count": 0} if not nlist_count else None)
        ),
    }
    return result


# ---------------------------------------------------------------------------
# Convenience wrapper
# ---------------------------------------------------------------------------

def _sort_key(entry: dict):
    return (
        entry.get("best_rank") if entry.get("best_rank") is not None else 10**9,
        -(entry.get("best_rating") or 0),
        entry.get("best_snapshot_date") or "",
        entry.get("best_version") or 0,
    )


def match_player(
    name,
    aliases=None,
    db_path: str = DEFAULT_DB,
    limit: int = 5,
    min_score: float = 0.45,
) -> dict:
    """Find a player and compute best ratings for every matching person.

    Returns ``{"query", "matches", "match_count"}``; each match contains the
    ``find_persons`` fields plus ``by_person`` (full ``best_rating`` dicts),
    ``best`` (short summary of the best entry in the group) and
    ``max_rating`` (highest rating across the group).
    """
    matches = find_persons(
        name, db_path=db_path, aliases=aliases, limit=limit, min_score=min_score
    )
    enriched = []
    for match in matches:
        item = dict(match)
        if match.get("in_db"):
            per_person = []
            for person_id in match["person_ids"]:
                best = best_rating(person_id, db_path)
                if best:
                    per_person.append(best)
            per_person.sort(key=_sort_key)
            item["by_person"] = per_person
            if per_person:
                top = per_person[0]
                item["best"] = {
                    "person_id": top["person_id"],
                    "display_name": top["display_name"],
                    "best_rank": top["best_rank"],
                    "best_rating": top["best_rating"],
                    "best_version": top["best_version"],
                    "best_snapshot_date": top["best_snapshot_date"],
                }
                max_entry = max(
                    per_person,
                    key=lambda entry: (
                        entry.get("max_rating") or -1,
                        -(entry.get("max_rating_rank") or 10**9),
                    ),
                )
                item["max_rating"] = max_entry["max_rating"]
                item["max_rating_person_id"] = max_entry["person_id"]
                item["max_rating_version"] = max_entry["max_rating_version"]
                item["max_rating_date"] = max_entry["max_rating_date"]
        enriched.append(item)
    return {"query": name, "matches": enriched, "match_count": len(enriched)}


# ---------------------------------------------------------------------------
# Probe data
# ---------------------------------------------------------------------------

# (query, source) -- abbreviations from FILES.BBS, names from G04P01/players,
# host nicknames from FILES.BBS notes, names from REPORTS and the players
# explicitly mentioned in the project brief.
PROBE_QUERIES = (
    # FILES.BBS abbreviations (all of them)
    ("AR", "FILES.BBS"),
    ("ARj", "FILES.BBS"),
    ("MB", "FILES.BBS"),
    ("AG", "FILES.BBS"),
    ("Foma", "FILES.BBS"),
    ("DK", "FILES.BBS"),
    ("DT", "FILES.BBS"),
    ("SM", "FILES.BBS"),
    ("IM", "FILES.BBS"),
    ("IMo", "FILES.BBS"),
    ("IS", "FILES.BBS"),
    ("AS", "FILES.BBS"),
    ("JM", "FILES.BBS"),
    ("GO", "FILES.BBS"),
    ("YB", "FILES.BBS"),
    ("AI", "FILES.BBS"),
    ("VO", "FILES.BBS"),
    ("NP", "FILES.BBS"),
    ("KK", "FILES.BBS"),
    ("EG", "FILES.BBS"),
    ("MP", "FILES.BBS"),
    # G04P01/players (race: player)
    ("Дмитрий Кузьмин", "G04P01/players"),
    ("Дмитрий Тетюхин", "G04P01/players"),
    ("Максим Попов", "G04P01/players"),
    ("Евгений Коняев", "G04P01/players"),
    ("Михаил Черкасов", "G04P01/players"),
    ("Александр Гулак", "G04P01/players"),
    ("Сергей Диденко", "G04P01/players"),
    ("Николай Жилин", "G04P01/players"),
    ("Андрей Колбышев", "G04P01/players"),
    ("Алексей Кудрявцев", "G04P01/players"),
    ("Виктор Грачёв", "G04P01/players"),
    ("Николай Леонтьев", "G04P01/players"),
    ("Николай Стребков", "G04P01/players"),
    # FILES.BBS host notes
    ("Александр Сесса", "FILES.BBS hosts"),
    ("Дмитрий Шималин", "FILES.BBS hosts"),
    ("Вано Опульский", "FILES.BBS hosts"),
    ("Майк Белоносов", "FILES.BBS hosts"),
    ("Андрей Чупраков", "FILES.BBS hosts"),
    ("Ник Парамзин", "FILES.BBS hosts"),
    # Names found in REPORTS text files
    ("Vano Opulsky", "REPORTS"),
    ("max popov", "REPORTS"),
    ("Alexander Chervjakov", "REPORTS"),
    ("Ander Romanov", "REPORTS"),
    ("Slava Sheveljuk", "REPORTS"),
    ("Vladimir Zakharov", "REPORTS"),
    ("Victor Arshavsky", "REPORTS"),
    ("Vlad Petrenko", "REPORTS"),
    ("Evgeny Bulanov", "REPORTS"),
    ("Evgeniy Mityaev", "REPORTS"),
    ("Eugene Gusev", "REPORTS"),
    ("Artur Frolov", "REPORTS"),
    ("Andrey Vratsky", "REPORTS"),
    ("Andrew Marchenko", "REPORTS"),
    ("Alexander Sinelnikov", "REPORTS"),
    ("Бирдмен", "REPORTS"),
    # Players explicitly mentioned in the project brief
    ("Игорь Маркевич", "brief"),
    ("Игорь Монахов", "brief"),
    ("Игорь Шашков", "brief"),
    ("Александр Синельников", "brief"),
    ("Джон Матвиевский", "brief"),
    ("Георгий Осипов", "brief"),
    ("Ярослав Бережовский", "brief"),
    ("Алексей Ивлев", "brief"),
    ("Ваня Опульский", "brief"),
    ("Алексей Ряховский", "brief"),
    ("Максим Булдукян", "brief"),
    ("Сергей Мурзин", "brief"),
    ("Дмитрий Кузьмин (/21)", "brief"),
)


def _probe_entry(query: str, source: str, db_path: str, limit: int = 3) -> dict:
    result = match_player(query, db_path=db_path, limit=limit)
    matches = []
    for match in result["matches"]:
        item = {
            "display_name": match["display_name"],
            "display_names": match["display_names"],
            "person_ids": match["person_ids"],
            "distinguisher": match["distinguisher"],
            "score": match["score"],
            "confidence": match["confidence"],
            "reason": match["reason"],
            "in_db": match["in_db"],
        }
        if match.get("best"):
            item["best"] = match["best"]
            item["max_rating"] = match.get("max_rating")
            item["max_rating_version"] = match.get("max_rating_version")
            item["max_rating_date"] = match.get("max_rating_date")
        if match.get("note"):
            item["note"] = match["note"]
        matches.append(item)

    db_matches = [m for m in matches if m["in_db"]]
    alias_resolved = any(
        m["reason"].startswith("alias:") and m["confidence"] in ("high", "medium")
        for m in db_matches
    )
    alias_unresolved = any(not m["in_db"] for m in matches)
    if alias_unresolved and not alias_resolved:
        status = "alias_unresolved"
    elif not db_matches:
        status = "no_match"
    elif any(m["confidence"] in ("high", "medium") for m in db_matches):
        status = "matched"
    else:
        status = "low_confidence"
    return {
        "query": query,
        "source": source,
        "status": status,
        "alias_unresolved": alias_unresolved,
        "matches": matches,
    }


def run_probe(db_path: str = DEFAULT_DB, out_path: str = DEFAULT_PROBE_OUT) -> dict:
    """Run the research probe, write the JSON report and return it."""
    started = time.perf_counter()
    entries = []
    seen = set()
    for query, source in PROBE_QUERIES:
        key = _alias_key(query)
        if key in seen:
            continue
        seen.add(key)
        entries.append(_probe_entry(query, source, db_path))
    probe_ms = (time.perf_counter() - started) * 1000.0

    # Benchmark: best_rating for every person in the DB (index/speed check).
    persons = _load_persons(db_path)
    bench_started = time.perf_counter()
    for person in persons:
        best_rating(person["id"], db_path)
    bench_ms = (time.perf_counter() - bench_started) * 1000.0

    counts = {
        "queries": len(entries),
        "matched": 0,
        "low_confidence": 0,
        "alias_unresolved": 0,
        "no_match": 0,
    }
    for entry in entries:
        counts[entry["status"]] += 1

    report = {
        "tool": "scripts/rlist_match.py",
        "db": os.path.relpath(os.path.abspath(db_path), PROJECT_ROOT),
        "query_count": len(entries),
        "counts": counts,
        "timing": {
            "probe_ms": round(probe_ms, 1),
            "best_rating_all_persons_ms": round(bench_ms, 1),
            "persons": len(persons),
            "best_rating_avg_ms": round(bench_ms / max(1, len(persons)), 3),
        },
        "queries": entries,
    }

    if out_path:
        directory = os.path.dirname(os.path.abspath(out_path))
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    return report


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

def _selftest(db_path: str = DEFAULT_DB) -> int:
    failures = []

    def check(condition, message):
        if not condition:
            failures.append(message)

    variants = translit_ru_to_lat("Дмитрий Кузьмин")
    check("dmitry kuzmin" in variants, f"translit Дмитрий Кузьмин: {variants[:5]}")
    check(
        normalize_name("Дмитрий Кузьмин").split()[1] == "kuzmin", "normalize_name"
    )

    kudr = translit_ru_to_lat("Кудрявцев")
    check("kudryavtsev" in kudr, f"Кудрявцев base: {kudr[:8]}")
    check("kudriavcev" in kudr, "Кудрявцев kudriavcev variant")
    check("kudrjavtsev" in kudr, "Кудрявцев kudrjavtsev variant")

    check("tetuhin" in translit_ru_to_lat("Тетюхин"), "Тетюхин tetuhin variant")
    check("grachev" in translit_ru_to_lat("Грачёв"), "Грачёв grachev variant")
    check(
        any("konstantin" in v for v in translit_ru_to_lat("Koнстантин Михайлов")),
        "mixed-script Konstantine",
    )
    check(
        translit_ru_to_lat("Д. Кузьмин")
        and translit_ru_to_lat("Д. Кузьмин")[0].startswith("d kuzmin"),
        "initials",
    )

    if os.path.exists(db_path):
        top = find_persons("Дмитрий Кузьмин", db_path=db_path)
        check(top and 314 in top[0]["person_ids"], f"find Дмитрий Кузьмин: {top[:1]}")

        ar = find_persons("AR", db_path=db_path)
        ar_ids = {pid for item in ar for pid in item["person_ids"]}
        check(129 in ar_ids, f"alias AR should include 129, got {ar_ids}")

        no_exact = find_persons("Виктор Грачёв", db_path=db_path)
        check(
            not no_exact or no_exact[0]["confidence"] in ("low", "medium", "none"),
            f"Виктор Грачёв must not be high confidence: {no_exact[:1]}",
        )

        vano = best_rating(774, db_path=db_path)
        check(vano and vano["best_rank"] == 1, "Vano best rank")
        check(
            vano and vano["best_rank"] == 1 and vano["best_rating"] == 16100,
            f"Vano rank-1 tie-break should pick rating 16100, got {vano and vano['best_rating']}",
        )

        kuzmin = best_rating(314, db_path=db_path)
        check(kuzmin and kuzmin["best_rank"] == 187, "Kuzmin best rank")
        check(best_rating(999999, db_path=db_path) is None, "unknown person -> None")
    else:
        print(f"note: database not found, skipping DB checks: {db_path}")

    if failures:
        print("SELFTEST FAILED")
        for failure in failures:
            print(" -", failure)
        return 1
    print("SELFTEST OK")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _print_match(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(f"Запрос: {result['query']}")
    if not result["matches"]:
        print("  не найдено")
        return
    for number, match in enumerate(result["matches"], 1):
        if not match["in_db"]:
            print(f"{number}. [нет в rlist.db] {match['display_name']}")
            print(f"   {match['reason']}")
            if match.get("note"):
                print(f"   note: {match['note']}")
            continue
        print(
            f"{number}. {match['display_name']}  score={match['score']:.2f}"
            f" {match['confidence']} ({match['reason']})"
            f"  person_id={','.join(str(pid) for pid in match['person_ids'])}"
        )
        if match.get("distinguisher"):
            print(f"   адрес(а): {match['distinguisher']}")
        best = match.get("best")
        if best and best.get("best_rank") is not None:
            print(
                f"   лучшее место: #{best['best_rank']}, рейтинг {best['best_rating']},"
                f" срез {best['best_version']} ({best['best_snapshot_date']})"
            )
            print(
                f"   максимум рейтинга: {match.get('max_rating')} "
                f"(срез {match.get('max_rating_version')}, {match.get('max_rating_date')})"
            )
        else:
            print("   нет записей в активном R-LIST (возможно, только FameHall/N-LIST)")


def _print_probe(report: dict, out_path: str) -> None:
    counts = report["counts"]
    print(
        f"Probe: {counts['queries']} запросов, matched={counts['matched']},"
        f" low_confidence={counts['low_confidence']},"
        f" alias_unresolved={counts.get('alias_unresolved', 0)},"
        f" no_match={counts['no_match']}"
    )
    print(
        f"Timing: probe={report['timing']['probe_ms']} ms,"
        f" best_rating avg={report['timing']['best_rating_avg_ms']} ms"
        f" over {report['timing']['persons']} persons"
    )
    print()
    print(f"{'query':<28} {'status':<15} top match")
    print("-" * 90)
    for entry in report["queries"]:
        top = entry["matches"][0] if entry["matches"] else None
        if top is None:
            summary = "не найдено"
        elif not top["in_db"]:
            summary = f"нет в БД: {top['display_name']}"
        else:
            best = top.get("best") or {}
            rank = best.get("best_rank")
            rating = best.get("best_rating")
            summary = f"{top['display_name']} ({top['score']:.2f} {top['confidence']})"
            if rank is not None:
                summary += f" -> rank {rank}, rating {rating}"
        print(f"{entry['query']:<28} {entry['status']:<15} {summary}")
    if out_path:
        print()
        print(f"JSON: {out_path}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Match VGA Planets player names against the R-LIST database."
    )
    parser.add_argument("name", nargs="?", help="player name, nickname or FILES.BBS abbreviation")
    parser.add_argument("--db", default=DEFAULT_DB, help="path to rlist.db")
    parser.add_argument("--limit", type=int, default=5, help="max candidates (default 5)")
    parser.add_argument("--min-score", type=float, default=0.45, help="minimum score")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--person-id", type=int, help="show best rating for a person id")
    parser.add_argument("--aliases", help="JSON file with extra aliases {nick: name}")
    parser.add_argument(
        "--probe",
        nargs="?",
        const=DEFAULT_PROBE_OUT,
        default=None,
        metavar="OUT.json",
        help="run the research probe and write JSON (default: analysis/rlist/rlist_match_probe.json)",
    )
    parser.add_argument("--selftest", action="store_true", help="run built-in checks")
    args = parser.parse_args(argv)

    aliases = None
    if args.aliases:
        with open(args.aliases, encoding="utf-8") as handle:
            aliases = json.load(handle)

    try:
        if args.selftest:
            return _selftest(args.db)
        if args.probe is not None:
            report = run_probe(args.db, args.probe)
            _print_probe(report, args.probe)
            return 0
        if args.person_id is not None:
            best = best_rating(args.person_id, args.db)
            if best is None:
                print(f"person_id {args.person_id} не найден", file=sys.stderr)
                return 2
            print(json.dumps(best, ensure_ascii=False, indent=2))
            return 0
        if not args.name:
            parser.print_help()
            return 2
        result = match_player(
            args.name,
            aliases=aliases,
            db_path=args.db,
            limit=args.limit,
            min_score=args.min_score,
        )
        _print_match(result, args.json)
        return 0
    except FileNotFoundError as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

# VPA DB Library — VGA Planets base library

[Русский](README.md) · English · [Español](README.es.md)

**Version 1.1** · [MIT](LICENSE) license · author and owner: **Max Popov (2026)**

A library of VGA Planets 3 game archives and bases with a web catalog for
browsing: **97 archives** (`.7z`), **95 unique players**, **78 of them matched
against R-LIST**, **30 personal player reports**, **16 external report
artifacts**, of which **13 are unassigned** and are searched by game in
HISTORY/FAMEHALL. The number 97 comes from merging 4 DMB2 archives into a
single `DMB98.7z` (containing 4 VPA DBs and 7 reports). For each base you can
open a player report, the Java viewer `VPA DB Viewer` or the real native VPA
client.

Version **1.1** translates the catalog interface into three languages
(RU/EN/ES); expanding the library through `INCOME_DB` and the `tools/`
utilities appeared already in 1.0. Version history is in
[`CHANGELOG.md`](CHANGELOG.md).

## Screenshots

### Web catalog

![Base catalog — Russian interface](docs/screenshots/catalog-ru.png)

![Base catalog — Spanish interface](docs/screenshots/catalog-es.png)

![REPORTS tab and FAMEHALL game lookup](docs/screenshots/reports-famehall.png)

![Player report by John Matvievsky (DMB2) opened directly from the `.7z` archive](docs/screenshots/game_report.png)

### VPA clients

![Native VPA-Linux 3.67.7 — an opened base](docs/screenshots/vpa_linux.png)

![Java VPA DB Viewer — viewing the DMB2 base](docs/screenshots/java_vpa_db_viewer.png)

## Dedication and acknowledgements

This archive is my humble contribution **to all the monsters, giants and
titans, the best VGA Planets players**, who showed an incredible level of play
and taught me a lot. I knew many of them personally, and it was an honour.

A special thanks to **Alex V. Ivlev, the creator of VPA**. He also comes from
the same town as me, and in the 90s we had a very strong VGAP community here —
FidoNet echoes and conferences, lively discussions of games, tactics and
homemade utilities. Such people and such gatherings shaped an entire era of
the game.

All of this is the legacy they left: bases, reports, ratings, the memory of
games. I am only a humble librarian who gathered and prepared it all for
everyone to browse. Thanks to everyone who played, hosted, wrote reports,
built clients and supported the community.

## Web catalog features

- **Cards for 97 bases**: two columns of cards and a wide detail panel (on
  narrow screens the detail opens on top of the list).
- **Three interface languages** (RU/EN/ES): a flag switcher in the top right
  corner of the header; the selected language is remembered in the browser.
  The catalog interface is translated (including race names), while
  historical data and reports remain in their original language.
- **Search** by player, nick/alias, race (ru/en), `id`, title, host, game and
  notes.
- **Sorting**: by year, player, race, rating, title and number of players
  (with direction).
- **Filters**: year, race, player, "only with players", "only matched" (found
  in R-LIST).
- **Base card**: archive metadata (size, SHA-256, date), notes from
  `FILES.BBS`/`DESCRIPT.ION`, players with R-LIST rating, place, snapshot date
  and match evidence, base reports, and for `DMB98` all 4 DBs.
- **Buttons in the player row and the left game card**: `REPORT`, `👁 VPA`,
  `👁 JC`. Availability depends on the presence of a report and of
  `VPA<N>.DB` for the player's race; launch status or an error is shown right
  in the row.
- **"Browse base" section**: launch the Java VPA DB Viewer and the real VPA,
  choosing the desired `VPA*.DB` when there are several.
- **"REPORTS" tab**: two columns of cards, 16 artifacts, an "Open …" button
  for the ready UTF-8 texts. The 13 unassigned artifacts have a **"Show game
  from FAMEHALL"** button: it searches for the game in HISTORY/FAMEHALL from
  `rlist.db`, showing the GM, date, participants, ratings and FAMEHALL
  entries. Matches for GAMEA/GAME6 are confident; for GAME2/G9 they are
  low-confidence candidates.

## Running

Requirements:

- **Python 3.10+** — only the standard library is used;
- **a browser**;
- for the `👁 JC` button — **Java 17+**;
- for working with `.7z`, viewing internal reports and the viewers —
  **`7z`** (p7zip/7-Zip) in `PATH`;
- for native VPA:
  - **Linux x86_64** with X11 or Wayland (the official VPA-Linux 3.67.7 is
    bundled in the project);
  - **Windows x86/x64** (the official VPA for Windows 3.67.7 is bundled);
  - **macOS**: there is no native VPA, the VPA button will be disabled (you
    can point to your own client with `--vpa-dir`).

Commands:

```bash
# Linux / macOS-like systems
./start.sh

# or directly
python3 web/server.py --host 127.0.0.1 --port 8766
```

```bat
:: Windows
start.bat
:: or
start.cmd
:: or directly
py -3 web\server.py --host 127.0.0.1 --port 8766
```

Then open <http://127.0.0.1:8766/>.

The default port is **8766**. Main CLI options: `--host`, `--port`,
`--data-dir`, `--project-root`, `--static`, `--viewer-dir`, `--viewer-cache-dir`,
`--java`, `--rlist-db`, `--vpa-dir`, `--vpa-game-template`, `--vpa-run-dir`,
`--vpa-scale`. The full table with defaults is in
[`web/README.md`](web/README.md). Most often `--vpa-dir` (use another VPA
client) and `--rlist-db` (another R-LIST SQLite database) are enough.

## Adding your own bases (`INCOME_DB`)

You can expand the library with your own archives (your VPA games/saves):

1. Put `.7z`, `.zip` or `.rar` archives with bases into the `INCOME_DB/`
   directory.
2. Run `./start.sh` / `start.bat` (or `python3 web/server.py`).

On startup the web client detects the new files, shows the banner "New bases
found…", imports them in the background and, when done, shows a report (what
was added / skipped / errors). The new bases appear in the catalog without
restarting the server.

What happens inside:
- archive check (`7z t`), normalization of texts to UTF-8 (CP866/CP1251/mojibake);
- adding the `.7z` to `vpa_db_top_bases/` (duplicates by content are skipped);
- rebuilding `data/bases.json` and `data/reports.json`, auto-adding `players.txt`;
- an attempt to link `otchet_<Name>.rN` reports to players.

Import errors go to `INCOME_DB/failed/` (next to them `<file>.error.txt`).
Manual run/diagnostics: `python3 tools/import_income.py` (see
`tools/README.md`). The tool's service state is in `tools/.state/` (created
while running).

## Data

- `vpa_db_top_bases/` — **97 `.7z` archives** with VGA Planets game bases,
  plus `FILES.BBS`, `DESCRIPT.ION` and `REPORTS/` with raw external artifacts.
- Each archive contains `players.txt` in "race - player" format and renamed
  reports like `otchet_<player>.r<N>`.
- `DMB98.7z` — the merged archive: 4 VPA DBs (races 2, 3, 4, 7) and 7 reports.
- `data/bases.json` and `data/reports.json` — prepared indexes of bases and
  report artifacts for the web catalog.
- `reports/external/` — **UTF-8 versions** of the external `REPORTS`
  artifacts (the raw files from `vpa_db_top_bases/REPORTS` re-encoded).
- Internal reports of game archives are not stored in a separate folder. All
  **782 text files inside the 97 game `.7z` archives are already UTF-8**; old
  CP866/CP1251/mojibake remained only in the external artifacts of
  `vpa_db_top_bases/REPORTS`, whose re-encoded versions are in
  `reports/external/`. The server reads internal reports directly from the
  `.7z` on demand (`archive://...`, with caching), so there is no duplicate
  folder.
- `VGAP_Rlist_db/rlist.db` — SQLite database of R-LIST/FAMEHALL/HISTORY for
  searching games and ratings.

Research/re-encoding materials have been moved to a dev archive, and the
library expansion tools are in `tools/`.

## Project structure

```
VPA_DB_Library/  (version 1.1)
├── README.md, LICENSE, THIRD_PARTY_NOTICES.md, CHANGELOG.md, .gitignore
├── start.sh                  # Linux/macOS-like: python3 + browser
├── start.bat / start.cmd     # Windows: py -3/python + browser
├── web/                      # web catalog on Python stdlib
│   ├── server.py
│   ├── static/               # index.html, app.js, style.css
│   └── README.md
├── data/                     # bases.json, reports.json
├── reports/
│   └── external/             # UTF-8 external REPORTS artifacts
├── INCOME_DB/                # incoming archives to expand the library (INCOME_DB/README.md)
├── tools/                    # import_income.py expansion tool, pipeline (tools/README.md)
├── viewer/
│   ├── vpa_base_viewer/      # Java VPA DB Viewer (jc.jar + lib/, jc.cmd)
│   └── vpa/
│       ├── linux-x86_64/     # official VPA-Linux 3.67.7 + support/licenses
│       ├── windows-x86/      # official VPA for Windows 3.67.7 + plugins/licenses
│       ├── game_data/        # fallback game files for VPA
│       └── README.md
├── vpa_db_top_bases/         # 97 .7z archives, FILES.BBS, DESCRIPT.ION, REPORTS/
└── VGAP_Rlist_db/            # thin runtime copy: rlist.db + web/
```

More about the viewers and bundled clients: [`viewer/README.md`](viewer/README.md)
and [`viewer/vpa/README.md`](viewer/vpa/README.md).

## Limitations and honest notes

- **22 reports** are renamed but not linked to a player button: the
  corresponding base simply has no row for that player.
- **`CHYDRAM` and `CHYDRAS`** are not renamed: these are team reports and the
  race in them is ambiguous.
- **3 corrupted RARs** (`HHH11.RAR`, `HHHDMB.RAR`, `G9TXT.RAR`) were not
  extracted.
- **13 external unassigned artifacts** remain in the REPORTS tab: they can be
  viewed and their game searched through FAMEHALL, but there is no
  unambiguous link to a base.
- Player-name matching is **heuristic**: namesakes and misses are possible.
- VPA and Java viewer windows open on the **local graphical display**
  (X11/Wayland/Windows). On a headless machine without X there will be an
  error.
- Launch caches and logs live outside the project:
  `<tmp>/vpa_web_viewer_cache` and `<tmp>/vpa_web_vpa_runs`.
- Java client and legacy VGA Planets files — see
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
- The server is intended **for local use only**, without authentication: do
  not expose it to the open network.

## License

The project code and documentation are distributed under the **MIT** license
(see [`LICENSE`](LICENSE)). Third-party components, bundled VPA clients, the
Java viewer, historical data and legacy VGA Planets files are described in
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Links

- Documentation languages: [Русский](README.md) · [English](README.en.md) ·
  [Español](README.es.md)
- [CHANGELOG.md](CHANGELOG.md) — version history
- [LICENSE](LICENSE) · [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- [web/README.md](web/README.md) · [viewer/README.md](viewer/README.md) ·
  [viewer/vpa/README.md](viewer/vpa/README.md)
- [tools/README.md](tools/README.md) · [INCOME_DB/README.md](INCOME_DB/README.md)

## Abstract

VPA DB Library is a non-commercial archival library of 97 VGA Planets 3 game
archives with a local Python web catalog. It includes 95 unique players (78
matched against the historical R-LIST), 30 personal player reports, 16
external report artifacts (13 unassigned, searchable through HISTORY/FAMEHALL),
bundled official VPA 3.67.7 builds for Linux and Windows, and a Java VPA DB
viewer. Run `./start.sh` (Linux/macOS-like) or `start.bat` (Windows), then open
<http://127.0.0.1:8766/>. The project code and documentation are MIT-licensed;
third-party components are covered in `THIRD_PARTY_NOTICES.md`.

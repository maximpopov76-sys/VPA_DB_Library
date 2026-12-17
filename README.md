# VPA DB Library — Библиотека баз VGA Planets

Русский · [English](README.en.md) · [Español](README.es.md)

**Версия 1.1** · лицензия [MIT](LICENSE) · автор и владелец: **Max Popov (2026)**

Библиотека игровых архивов и баз VGA Planets 3 с веб-каталогом для просмотра:
**97 архивов** (`.7z`), **95 уникальных игроков**, **78 из них сопоставлены с
R-LIST**, **30 персональных отчётов игроков**, **16 внешних артефактов отчётов**,
из которых **13 бесхозных** и ищутся по партии в HISTORY/FAMEHALL. Число 97
получилось после объединения 4 архивов DMB2 в один `DMB98.7z` (внутри 4 VPA DB
и 7 отчётов). Для каждой базы можно открыть отчёт игрока, Java-просмотрщик
`VPA DB Viewer` или настоящий нативный клиент VPA.

В версии **1.1** интерфейс каталога переведён на три языка (RU/EN/ES);
пополнение библиотеки через `INCOME_DB` и инструменты `tools/` появились уже
в 1.0. История версий — в [`CHANGELOG.md`](CHANGELOG.md).

## Скриншоты

### Веб-каталог

![Каталог баз — русский интерфейс](docs/screenshots/catalog-ru.png)

![Каталог баз — испанский интерфейс](docs/screenshots/catalog-es.png)

![Отчёты REPORTS и поиск партии в FAMEHALL](docs/screenshots/reports-famehall.png)

![Просмотр отчёта игрока John Matvievsky (DMB2) прямо из архива `.7z`](docs/screenshots/game_report.png)

### Клиенты VPA

![Нативный VPA-Linux 3.67.7 — открытая база](docs/screenshots/vpa_linux.png)

![Java VPA DB Viewer — просмотр базы DMB2](docs/screenshots/java_vpa_db_viewer.png)

## Посвящение и благодарности

Этот архив — мой скромный contribution **всем монстрам, гигантам и атлантам,
лучшим игрокам VGA Planets**, которые показали невероятный уровень игры и
многому меня научили. Со многими из них я был знаком лично, и это была честь.

Отдельная благодарность **создателю VPA Алексу Ивлеву (Alex V. Ivlev)**. Он
тоже родом из одного со мной города, и в 90-е у нас была очень мощная
VGAP-тусовка — FidoNet-эхи и конференции, живые обсуждения партий, тактик и
самодельных утилит. Такие люди и такие встречи сформировали целую эпоху игры.

Всё это — наследие, оставленное ими: базы, отчёты, рейтинги, память о партиях.
Я лишь скромный библиотекарь, который собрал и подготовил всё это для
просмотра всем желающим. Спасибо каждому, кто играл, хостил, писал отчёты,
делал клиенты и поддерживал сообщество.

## Возможности веб-каталога

- **Карточки 97 баз**: две колонки карточек и широкая панель деталей
  (на узких экранах деталь открывается поверх списка).
- **Три языка интерфейса** (RU/EN/ES): переключатель флажками в правом верхнем
  углу шапки; выбранный язык запоминается в браузере. Переводится интерфейс
  каталога (включая названия рас), а исторические данные и отчёты остаются на
  языке оригинала.
- **Поиск** по игрокам, никам/алиасам, расам (ru/en), `id`, названию, хосту,
  игре и заметкам.
- **Сортировки**: по году, игроку, расе, рейтингу, названию и числу игроков
  (с направлением).
- **Фильтры**: год, раса, игрок, «только с игроками», «только matched»
  (найденные в R-LIST).
- **Карточка базы**: метаданные архива (размер, SHA-256, дата), заметки из
  `FILES.BBS`/`DESCRIPT.ION`, игроки с рейтингом R-LIST, местом, датой среза и
  доказательствами матча, отчёты базы, а у `DMB98` — все 4 DB.
- **Кнопки в строке игрока и в левой карточке игры**: `ОТЧЕТ`, `👁 VPA`,
  `👁 JC`. Доступность зависит от наличия отчёта и `VPA<N>.DB` для расы
  игрока; статус запуска или ошибка показываются прямо в строке.
- **Секция «Просмотр базы»**: запуск Java VPA DB Viewer и реального VPA с
  выбором нужной `VPA*.DB`, если их несколько.
- **Вкладка «Отчёты REPORTS»**: две колонки карточек, 16 артефактов, кнопка
  «Открыть …» для готовых UTF-8 текстов. У 13 бесхозных артефактов есть кнопка
  **«Показать игру из FAMEHALL»**: поиск партии в HISTORY/FAMEHALL из
  `rlist.db` с выводом GM, даты, участников, рейтингов и записей FAMEHALL.
  Для GAMEA/GAME6 совпадения уверенные, для GAME2/G9 — кандидаты с низкой
  уверенностью.

## Запуск

Требования:

- **Python 3.10+** — используется только стандартная библиотека;
- **браузер**;
- для кнопки `👁 JC` — **Java 17+**;
- для работы с `.7z`, просмотра внутренних отчётов и просмотрщиков —
  **`7z`** (p7zip/7-Zip) в `PATH`;
- для нативного VPA:
  - **Linux x86_64** с X11 или Wayland (внутри проекта лежит официальный
    VPA-Linux 3.67.7);
  - **Windows x86/x64** (внутри лежит официальный VPA for Windows 3.67.7);
  - **macOS**: нативного VPA нет, кнопка VPA будет отключена (можно указать
    свой клиент через `--vpa-dir`).

Команды:

```bash
# Linux / macOS-подобные системы
./start.sh

# или напрямую
python3 web/server.py --host 127.0.0.1 --port 8766
```

```bat
:: Windows
start.bat
:: или
start.cmd
:: или напрямую
py -3 web\server.py --host 127.0.0.1 --port 8766
```

Затем открыть <http://127.0.0.1:8766/>.

Порт по умолчанию — **8766**. Основные параметры CLI: `--host`, `--port`,
`--data-dir`, `--project-root`, `--static`, `--viewer-dir`, `--viewer-cache-dir`,
`--java`, `--rlist-db`, `--vpa-dir`, `--vpa-game-template`, `--vpa-run-dir`,
`--vpa-scale`. Полная таблица с дефолтами — в [`web/README.md`](web/README.md).
Чаще всего достаточно `--vpa-dir` (указать другой клиент VPA) и `--rlist-db`
(другая SQLite-база R-LIST).

## Добавление своих баз (`INCOME_DB`)

Можно пополнять библиотеку своими архивами (свои игры/сейвы VPA):

1. Положите архивы `.7z`, `.zip` или `.rar` с базами в каталог `INCOME_DB/`.
2. Запустите `./start.sh` / `start.bat` (или `python3 web/server.py`).

При старте веб-клиент обнаружит новые файлы, покажет баннер
«Найдены новые базы…», выполнит импорт в фоне и после завершения покажет отчёт
(что добавлено / пропущено / ошибки). Новые базы появятся в каталоге без
перезапуска сервера.

Что происходит внутри:
- проверка архива (`7z t`), нормализация текстов в UTF-8 (CP866/CP1251/mojibake);
- добавление `.7z` в `vpa_db_top_bases/` (дубликаты по содержимому пропускаются);
- пересборка `data/bases.json` и `data/reports.json`, авто-добавление `players.txt`;
- попытка привязать отчёты `otchet_<Имя>.rN` к игрокам.

Ошибки импорта попадают в `INCOME_DB/failed/` (рядом `<файл>.error.txt`).
Ручной запуск/диагностика: `python3 tools/import_income.py` (см. `tools/README.md`).
Служебное состояние инструмента — в `tools/.state/` (создаётся при работе).

## Данные

- `vpa_db_top_bases/` — **97 архивов `.7z`** с игровыми базами VGA Planets,
  плюс `FILES.BBS`, `DESCRIPT.ION` и `REPORTS/` с сырыми внешними артефактами.
- В каждом архиве есть `players.txt` в формате «раса - игрок» и
  переименованные отчёты вида `otchet_<player>.r<N>`.
- `DMB98.7z` — объединённый архив: 4 VPA DB (расы 2, 3, 4, 7) и 7 отчётов.
- `data/bases.json` и `data/reports.json` — подготовленные индексы баз и
  артефактов отчётов для веб-каталога.
- `reports/external/` — **UTF-8-версии** внешних артефактов `REPORTS`
  (перекодированные сырые файлы из `vpa_db_top_bases/REPORTS`).
- Внутренние отчёты игровых архивов в отдельной папке не хранятся. Все
  **782 текстовых файла внутри 97 игровых `.7z` уже в UTF-8**; старые
  CP866/CP1251/mojibake оставались только во внешних артефактах
  `vpa_db_top_bases/REPORTS`, их перекодированные версии — в
  `reports/external/`. Сервер читает внутренние отчёты прямо из `.7z` по
  требованию (`archive://...`, с кэшем), поэтому дублирующей папки нет.
- `VGAP_Rlist_db/rlist.db` — SQLite-база R-LIST/FAMEHALL/HISTORY для поиска
  партий и рейтингов.

Исследовательские/перекодировочные материалы вынесены в dev-архив, а инструменты
пополнения библиотеки находятся в `tools/`.

## Структура проекта

```
VPA_DB_Library/  (версия 1.1)
├── README.md, LICENSE, THIRD_PARTY_NOTICES.md, CHANGELOG.md, .gitignore
├── start.sh                  # Linux/macOS-подобные: python3 + браузер
├── start.bat / start.cmd     # Windows: py -3/python + браузер
├── web/                      # веб-каталог на Python stdlib
│   ├── server.py
│   ├── static/               # index.html, app.js, style.css
│   └── README.md
├── data/                     # bases.json, reports.json
├── reports/
│   └── external/             # UTF-8 внешние артефакты REPORTS
├── INCOME_DB/                # входящие архивы для пополнения библиотеки (INCOME_DB/README.md)
├── tools/                    # инструмент пополнения import_income.py, пайплайн (tools/README.md)
├── viewer/
│   ├── vpa_base_viewer/      # Java VPA DB Viewer (jc.jar + lib/, jc.cmd)
│   └── vpa/
│       ├── linux-x86_64/     # официальный VPA-Linux 3.67.7 + поддержка/лицензии
│       ├── windows-x86/      # официальный VPA for Windows 3.67.7 + плагины/лицензии
│       ├── game_data/        # fallback-файлы игры для VPA
│       └── README.md
├── vpa_db_top_bases/         # 97 архивов .7z, FILES.BBS, DESCRIPT.ION, REPORTS/
└── VGAP_Rlist_db/            # тонкая runtime-копия: rlist.db + web/
```

Подробнее о просмотрщиках и вложенных клиентах: [`viewer/README.md`](viewer/README.md)
и [`viewer/vpa/README.md`](viewer/vpa/README.md).

## Ограничения и честные заметки

- **22 отчёта** переименованы, но не привязаны к кнопке игрока: в соответствующей
  базе просто нет строки этого игрока.
- **`CHYDRAM` и `CHYDRAS`** не переименованы: это командные отчёты, раса в них
  неоднозначна.
- **3 повреждённых RAR** (`HHH11.RAR`, `HHHDMB.RAR`, `G9TXT.RAR`) не извлечены.
- **13 внешних бесхозных артефактов** остаются во вкладке REPORTS: их можно
  смотреть и искать партию через FAMEHALL, но однозначной привязки к базе нет.
- Матчинг имён игроков **эвристический**: возможны однофамильцы и пропуски.
- Окна VPA и Java-просмотрщика открываются на **локальном графическом
  дисплее** (X11/Wayland/Windows). На headless-машине без X будет ошибка.
- Кэш и логи запусков лежат вне проекта: `<tmp>/vpa_web_viewer_cache` и
  `<tmp>/vpa_web_vpa_runs`.
- Java-клиент и легаси-файлы VGA Planets — см.
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
- Сервер предназначен **только для локального использования**, без
  аутентификации: не выставляйте его в открытую сеть.

## Лицензия

Код и документация проекта распространяются по лицензии **MIT**
(см. [`LICENSE`](LICENSE)). Сторонние компоненты, вложенные клиенты VPA,
Java-просмотрщик, исторические данные и легаси-файлы VGA Planets описаны в
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Ссылки

- Языки документации: [Русский](README.md) · [English](README.en.md) ·
  [Español](README.es.md)
- [CHANGELOG.md](CHANGELOG.md) — история версий
- [LICENSE](LICENSE) · [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- [web/README.md](web/README.md) · [viewer/README.md](viewer/README.md) ·
  [viewer/vpa/README.md](viewer/vpa/README.md)
- [tools/README.md](tools/README.md) · [INCOME_DB/README.md](INCOME_DB/README.md)

## English abstract

VPA DB Library is a non-commercial archival library of 97 VGA Planets 3 game
archives with a local Python web catalog. It includes 95 unique players (78
matched against the historical R-LIST), 30 personal player reports, 16 external
report artifacts (13 unassigned, searchable through HISTORY/FAMEHALL), bundled
official VPA 3.67.7 builds for Linux and Windows, and a Java VPA DB viewer.
Run `./start.sh` (Linux/macOS-like) or `start.bat` (Windows), then open
<http://127.0.0.1:8766/>. The project code and documentation are MIT-licensed;
third-party components are covered in `THIRD_PARTY_NOTICES.md`.

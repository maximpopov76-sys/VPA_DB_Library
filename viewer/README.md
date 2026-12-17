# Viewer components

В `viewer/` лежат три независимых способа посмотреть базу VGA Planets. Веб-сервер
`web/server.py` умеет запускать каждый из них по кнопке в карточке базы.

```
viewer/
├── vpa_base_viewer/   # Java VPA DB Viewer (jc.jar + lib/, jc.cmd)
└── vpa/
    ├── linux-x86_64/  # официальный VPA-Linux 3.67.7
    ├── windows-x86/   # официальный VPA for Windows 3.67.7
    ├── game_data/     # fallback-файлы игры
    └── README.md
```

## 1. VPA-Linux 3.67.7 (`vpa/linux-x86_64/`)

Официальный Linux-порт нативного клиента VPA для x86_64. Апстрим:
<https://github.com/promano7/vpa-linux> (релиз `v3.67.7`). Сервер использует его
по умолчанию на Linux для кнопки `👁 VPA`. Подробности о составе, лицензиях и
хешах — в [`vpa/README.md`](vpa/README.md).

## 2. VPA for Windows 3.67.7 (`vpa/windows-x86/`)

Официальный Windows-порт VPA. Апстрим:
<https://github.com/mlengle/vpa-windows> (релиз `v3.67.7-win1`). Используется для
кнопки `👁 VPA` на Windows. Проверка на Windows не проводилась на Linux-машине
(см. [`vpa/README.md`](vpa/README.md)).

## 3. Java VPA DB Viewer (`vpa_base_viewer/`)

Старый Java Swing-клиент (2007) для просмотра `VPA*.DB`: `jc.jar`, библиотеки
`lib/flexdock-0.4.0.jar` и `lib/picocontainer-1.2.jar`, командный файл `jc.cmd`.
Это кнопка `👁 JC`. Нужен Java 17+ и графический дисплей. Происхождение и
проверка описаны в разделе ниже.

## Как сервер их использует

- `--viewer-dir` (по умолчанию `viewer/vpa_base_viewer`) и `--java` задают
  Java-просмотрщик.
- `--vpa-dir` задаёт клиент VPA. По умолчанию сервер берёт вложенный клиент для
  текущей ОС (`vpa/linux-x86_64` на Linux, `vpa/windows-x86` на Windows). На
  macOS нативного VPA нет — кнопка отключается, пока не указан свой `--vpa-dir`.
- `--vpa-game-template` (по умолчанию `vpa/game_data`) подставляет недостающие
  файлы поддержки игры (`PLANET.NM`, `RACE.NM`, `HULLSPEC.DAT`, …), если их нет
  в архиве базы.
- `--vpa-run-dir` и `--viewer-cache-dir` задают временные каталоги запусков.

## Почему legacy-файлы

В каталогах VPA лежат файлы из оригинальной установки VGA Planets
(`RESOURCE.PLN`, `PLANETS.EXE`, `VPH35.DLL`, `REG.KEY`, `STORM.NM`): шрифты,
графика и регистрация, без которых исторический клиент не запустится. Это не
открытое ПО, они не покрыты MIT и принадлежат правообладателям оригинальной
игры. Их можно заменить файлами из собственной установки VGA Planets.

## Лицензии

- VPA-Linux / VPA for Windows: MPL, PCC II License Terms, LGPL со
  static-linking exception, zlib, BSD-3-Clause. Полные тексты лежат рядом с
  клиентами (`LICENSE.md`, `MPL-2.0.txt`, `LICENSE.SDL3.txt`).
- Java VPA DB Viewer: лицензия автора неизвестна; включается как есть.
- Legacy-файлы VGA Planets: не открытое ПО, права у соответствующих владельцев.

Подробный и честный разбор всех третьих сторон, ссылок и хешей —
в [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).

## Как заменить VPA или указать свой клиент

```bash
python3 web/server.py --vpa-dir /path/to/VPA
```

Каталог должен содержать исполняемый `VPA` (или `VPA.exe`), `VPA.MSG`,
`plugins/` и при необходимости файлы поддержки. Полный список параметров —
в [`../web/README.md`](../web/README.md).

---

## Java VPA DB Viewer: происхождение и проверка

Распакованное Java Swing-приложение для просмотра баз VGA Planets
(`VPA*.DB`), найденное в архиве JC-PACK/DB_view (файл «vpa base viewer.rar»).

- `jc.jar` (Main-Class `jc.core.Booter`,
  Class-Path `lib/flexdock-0.4.0.jar lib/picocontainer-1.2.jar`), `lib/`,
  `jc.cmd` (`java -jar jc.jar %1`).
- Старый лог автора 2016 года в релиз не входит: новые запуски пишут свой
  `jc.log` в текущий рабочий каталог, поэтому запускать просмотрщик нужно из
  отдельного временного каталога (сервер так и делает).

### Запуск вручную

```bash
mkdir -p /tmp/vpa_viewer_run && cd /tmp/vpa_viewer_run
DISPLAY=:0 java -jar /path/to/viewer/vpa_base_viewer/jc.jar /path/to/VPA1.DB
```

- `jc.jar` можно указывать абсолютным путём из любого cwd: manifest
  Class-Path резолвится относительно расположения jar.
- Нужен Java 17+ и графический дисплей. Дополнительные `--add-opens`/`-D`
  флаги не требуются.
- Без графической сессии используйте Xvfb:
  `Xvfb :99 -screen 0 1600x1000x24 & DISPLAY=:99 java -jar ...`.
- Первым аргументом принимается путь к DB. Можно передать и каталог с файлами
  поддержки (`hullspec.dat`, `race.nm`, `hullfunc.txt`, …), если они есть
  рядом с DB: приложение ищет их в каталоге DB.

### Проверка на базах проекта

Открывались на Xvfb :99 (окно `VPA DB Viewer`, 1280×800), все прочитаны:

| DB | VPA-версия | Turn blocks read |
|---|---|---|
| `G04P04/VPA4.DB` | 3.51 | 39 |
| `DMB98-4/VPA4.DB` | 3.58 | 91 |
| `K800_1/K800_1/VPA1.DB` | 3.51 | 61 |
| `CHYDRAM/VPA11.DB` | 3.51 | 22 |
| `3d-r4/3D-R4/VPA4.DB` | 3.61 | 75 |

Наблюдения:

- Приложение работает под Java 17 без флагов; предупреждение flexdock
  `ConnectException` при старте некритично (эффект «резиновой рамки»).
- Предупреждения `FileNotFoundException` для `hullspec.dat`, `engspec.dat`,
  `beamspec.dat`, `torpspec.dat`, `race.nm`, `truehull.dat`, `hullfunc.txt` не
  фатальны: таблицы и карта открываются, но часть расчётов кораблей может быть
  неполной, если положить эти файлы рядом с DB.
- Старые базы (VPA 3.5x–3.6x) читаются все; при нескольких DB в архиве каждая
  открывается отдельным запуском.

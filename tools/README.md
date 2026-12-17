# tools/ — импорт своих баз (INCOME_DB)

Инструмент пополняет библиотеку архивами из `INCOME_DB/` и пересобирает каталог
(`data/bases.json`, `data/reports.json`).

## Быстрый старт

```bash
# положите .7z/.zip/.rar в INCOME_DB/, затем:
python3 tools/import_income.py
# или просто запустите веб-клиент — он импортирует сам при старте:
python3 web/server.py
```

## CLI `tools/import_income.py`

```
python3 tools/import_income.py [--project-root PATH] [--income-dir PATH] [--dry-run] [--quiet]
```

- по умолчанию **применяет** импорт (перемещает файлы, обновляет данные);
- `--dry-run` / `--no-apply` — только проверка и отчёт, без изменений;
- `--income-dir` — каталог входящих (по умолчанию `<project-root>/INCOME_DB`);
- `--project-root` — корень проекта (по умолчанию родитель `tools/`).

Коды выхода: `0` — успех/нечего импортировать; `1` — ошибка.

## Что делает импорт

1. Сканирует `INCOME_DB/` (нерекурсивно): берёт только обычные файлы `.7z`, `.zip`, `.rar`.
2. Для каждого файла:
   - проверяет архив (`7z t`);
   - проверяет, что внутри есть хотя бы один `VPA*.DB` или текстовый отчёт;
   - нормализует текстовые файлы в UTF-8 (CP866/CP1251/mojibake → UTF-8); при необходимости перепаковывает в `.7z`;
   - считает sha256 и пропускает дубликат уже имеющегося архива;
   - при коллизии имени (другое содержимое) выбирает уникальное имя `<stem>_2.7z` и т.д.
3. Кладёт принятый `.7z` в `vpa_db_top_bases/` (атомарно, с проверкой `7z t`).
4. Если добавлен хотя бы один архив, запускает пайплайн:
   - `archive_inventory.py` — инвентаризация **всех** архивов `vpa_db_top_bases/` → `tools/.state/analysis/archives/` (кэш; при небольшом импорте обновляются только новые архивы);
   - `build_bases.py --check` — пересборка `data/bases.json` и `data/reports.json` (отчёты внутри `.7z` адресуются как `archive://vpa_db_top_bases/<archive>.7z::<member>`);
   - `apply_players.py --only <новые>` — добавляет/обновляет `players.txt` только в новых архивах (бэкап в `tools/.state/backups_players/`).
5. После изменения архива обновляет `sha256`/`archive_size` новых записей в `data/bases.json`.

## Куда деваются файлы

- принятый `.7z` — перемещается в `vpa_db_top_bases/<stem>.7z` (из `INCOME_DB` исчезает);
- исходник `.zip`/`.rar` (после конвертации в `.7z`) — в `INCOME_DB/processed/`;
- дубликат — в `INCOME_DB/processed/`;
- битый/неподходящий файл — в `INCOME_DB/failed/` + `<имя>.error.txt` с причиной.

`INCOME_DB/failed/` и `INCOME_DB/processed/` создаются по необходимости.

## Состояние и отчёты

- `tools/.state/last_import.json` — последний отчёт импорта (JSON);
- `tools/.state/analysis/archives/archive_inventory.json` — кэш инвентаря;
- `tools/.state/build/players_index.json`, `players_audit.json`, `players_txt/` — промежуточные данные сборки;
- `tools/.state/backups_players/` — бэкапы архивов перед записью `players.txt`;
- `tools/.state/backup_data/` — бэкапы `data/bases.json`/`reports.json` перед пересборкой.

`tools/.state/` создаётся при работе и не входит в релиз (в `.gitignore`).

## Восстановление

- Если пайплайн упал, `data/bases.json`/`data/reports.json` автоматически
  восстанавливаются из `tools/.state/backup_data/latest_*.json`, а добавленные
  архивы возвращаются в `INCOME_DB/`.
- Для ручного отката данных: скопировать `tools/.state/backup_data/latest_bases.json`
  и `latest_reports.json` в `data/`.
- Бэкапы оригинальных архивов перед записью `players.txt` лежат в
  `tools/.state/backups_players/`.

## Ограничения

- Требуется установленный `7z` (`p7zip-full` / `7zz`) в `PATH`.
- R-LIST матчинг использует локальную `VGAP_Rlist_db/rlist.db` (если есть).
- Полный inventory по всем архивам может занимать заметное время; при повторном
  импорте одного архива используется кэш и пересканируются только новые.
- Авто-привязка отчёта к игроку по имени файла работает для шаблона
  `otchet_<Имя_Фамилия>.r<N>` (N — код расы); остальные отчёты видны в карточке базы.

# VGAP R-LIST DB (runtime-копия)

Тонкая runtime-копия исторической базы VGA Planets R-LIST/FAMEHALL/HISTORY:
`rlist.db` (SQLite) и мини-веб-сервер `web/` на Python stdlib. Используется
основным веб-каталогом VPA DB Library для поиска партии бесхозного отчёта в
HISTORY/FAMEHALL (`/api/rlist-game`).

Полный исходный проект, методология, схема базы, dev-скрипты сборки и
сгенерированные каталоги: <https://github.com/maximpopov76-sys/VGAP_Rlist_db>.
В релиз вынесена только runtime-часть.

## Запуск отдельного мини-сервера

```bash
python3 web/server.py --db rlist.db
```

Сервер этого мини-приложения по умолчанию слушает порт **8765** (см. его
`web/server.py`) и открывается по адресу <http://127.0.0.1:8765/>. Порт 8765
не конфликтует с основным каталогом на 8766.

Данные: срезы R-LIST 1998–2004 (R-LIST, FAMEHALL, HISTORY, N-LIST). Права на
имена и данные игроков принадлежат сообществу VGA Planets и самим игрокам.

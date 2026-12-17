# Third-Party Notices

Проект **VPA DB Library** (код и документация) распространяется по лицензии
MIT (см. `LICENSE`). В его состав входят сторонние компоненты, данные и файлы,
которые **не покрыты MIT** и сохраняют лицензии и права своих авторов. Ниже —
честный перечень того, что лежит в релизе и откуда это взято.

---

## 1. VPA-Linux 3.67.7 (x86_64)

- **Что это**: официальный Linux-порт нативного клиента VPA (VGA Planets
  Assistant) версии 3.67.7.
- **Где лежит**: `viewer/vpa/linux-x86_64/`.
- **Апстрим**: <https://github.com/promano7/vpa-linux> (релиз `v3.67.7`,
  архив `vpa-linux-3.67.7-x86_64.tar.gz`).
- **SHA-256 архива**:
  `2b750274c201ad5f46d061ceffff304a19452eb70b1095b155556bad1183806c`.
- **Лицензии**:
  - **MPL** — VPA core, © Alex V. Ivlev 1993–96, VPA Team;
  - **PCC II License Terms** — Stefan Reuther / PCC2;
  - **LGPL со static-linking exception** — Free Pascal / PTCPas;
  - **zlib** — SDL3 bindings; SDL3 © Sam Lantinga;
  - **BSD-3-Clause** — порт, © 2026 Pablo Romano Gómez.
- **Полные тексты лицензий** лежат рядом с клиентом:
  `viewer/vpa/linux-x86_64/LICENSE.md`, `MPL-2.0.txt`, `LICENSE.SDL3.txt`.
- **Как включено**: бинарник включён **без изменений**, как опубликован в
  апстрим-релизе. Исходники и условия — в репозитории выше.

## 2. VPA for Windows 3.67.7 (windows-x86)

- **Что это**: официальный Windows-порт VPA версии 3.67.7.
- **Где лежит**: `viewer/vpa/windows-x86/`.
- **Апстрим**: <https://github.com/mlengle/vpa-windows> (релиз
  `v3.67.7-win1`, архив `vpa-windows-3.67.7-x86.zip`).
- **SHA-256 архива**:
  `8ca7fd940b58b672cf673a2b3795f20bb7e37c80437c3edb647c5694f54fb89`.
- **Лицензии**: те же, что и у Linux-порта — **MPL** (VPA core, © Alex V.
  Ivlev 1993–96, VPA Team), **PCC II License Terms**, **LGPL с
  static-linking exception**, **zlib** (SDL3 bindings, SDL3 © Sam Lantinga) и
  **BSD-3-Clause**. Windows-порт основан на VPA-Linux Pablo Romano Gómez;
  изменения Windows-порта © mlengle/vpa-windows contributors и
  лицензированы по BSD-3-Clause.
- **Полные тексты лицензий**: `viewer/vpa/windows-x86/LICENSE.md`,
  `MPL-2.0.txt`, `LICENSE.SDL3.txt`.
- **Как включено**: файлы включены без изменений, как в апстрим-релизе.

## 3. VPA DB Viewer (Java Swing)

- **Что это**: старый Java-клиент для просмотра баз `VPA*.DB` (2007 год).
- **Где лежит**: `viewer/vpa_base_viewer/` — `jc.jar`, `lib/flexdock-0.4.0.jar`,
  `lib/picocontainer-1.2.jar`, `jc.cmd`.
- **Происхождение**: найден в архиве JC-PACK/DB_view (файл
  «vpa base viewer.rar»). Включается **как есть**, для сохранения
  совместимости с историческими базами.
- **Лицензия**: лицензия автора **неизвестна**, автор неизвестен. Права
  принадлежат их авторам. Если правообладатель возражает против
  распространения — соответствующий файл можно удалить или заменить.
  **Никаких гарантий** не предоставляется.
- `flexdock` и `picocontainer` — сторонние Java-библиотеки своих авторов
  (соответственно, FlexDock и PicoContainer), включены в составе клиента.

## 4. VGAP R-LIST база (`VGAP_Rlist_db/rlist.db`)

- **Что это**: исторические данные R-LIST, FAMEHALL, HISTORY и N-LIST VGA
  Planets (срезы 1998–2004), собранные из архивов сообщества.
- **Источник/репозиторий**: <https://github.com/maximpopov76-sys/VGAP_Rlist_db>
  (Max Popov).
- **Где лежит**: `VGAP_Rlist_db/` — тонкая runtime-копия (`rlist.db` + `web/`)
  для встроенного поиска FAMEHALL/HISTORY.
- **Права**: на имена и данные игроков права принадлежат сообществу VGA
  Planets и самим игрокам; база является исторической компиляцией этих данных.

## 5. Legacy runtime-файлы VGA Planets

- **Что это**: `RESOURCE.PLN`, `PLANETS.EXE`, `VPH35.DLL`, `REG.KEY`,
  `STORM.NM` в каталогах `viewer/vpa/linux-x86_64/` и
  `viewer/vpa/windows-x86/` (а также `STORM.NM` в `viewer/vpa/game_data/`).
- **Откуда**: из оригинальной установки VGA Planets; нужны VPA для запуска
  (шрифты, графика, регистрация).
- **Статус**: это **НЕ открытое ПО** и **не** покрыто MIT. Права принадлежат
  правообладателям оригинальной VGA Planets и соответствующим владельцам.
  Мы не утверждаем, кто именно ими владеет.
- **Зачем включены**: исключительно для работоспособности исторического
  клиента в некоммерческой архивной библиотеке.
- **Как заменить**: при желании эти файлы можно заменить файлами из
  собственной установки VGA Planets.

## 6. Торговые марки

`VPA` и `VGA Planets` являются торговыми марками соответствующих владельцев.
Этот проект **неофициальный** и не аффилирован с ними.

## Ссылки на апстрим

- VPA-Linux: <https://github.com/promano7/vpa-linux>
- VPA for Windows: <https://github.com/mlengle/vpa-windows>
- VGAP R-LIST DB: <https://github.com/maximpopov76-sys/VGAP_Rlist_db>

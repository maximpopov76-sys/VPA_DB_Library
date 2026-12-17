# VPA DB Library — Biblioteca de bases de VGA Planets

[Русский](README.md) · [English](README.en.md) · Español

**Versión 1.1** · licencia [MIT](LICENSE) · autor y propietario: **Max Popov (2026)**

Biblioteca de archivos de partidas y bases de VGA Planets 3 con un catálogo web
para explorarlos: **97 archivos** (`.7z`), **95 jugadores únicos**, **78 de ellos
cotejados con R-LIST**, **30 informes personales de jugadores**, **16 artefactos
externos de informes**, de los cuales **13 están sin asignar** y se buscan por
partida en HISTORY/FAMEHALL. El número 97 resulta de fusionar 4 archivos DMB2 en
un único `DMB98.7z` (que contiene 4 VPA DB y 7 informes). Para cada base se puede
abrir el informe de un jugador, el visor Java `VPA DB Viewer` o el cliente nativo
real de VPA.

La versión **1.1** traduce la interfaz del catálogo a tres idiomas (RU/EN/ES);
la ampliación de la biblioteca mediante `INCOME_DB` y las herramientas de
`tools/` ya llegaron en la 1.0. El historial de versiones está en
[`CHANGELOG.md`](CHANGELOG.md).

## Capturas de pantalla

### Catálogo web

![Catálogo de bases — interfaz en ruso](docs/screenshots/catalog-ru.png)

![Catálogo de bases — interfaz en español](docs/screenshots/catalog-es.png)

![Pestaña REPORTS y búsqueda de partidas en FAMEHALL](docs/screenshots/reports-famehall.png)

![Informe del jugador John Matvievsky (DMB2) abierto directamente desde el archivo `.7z`](docs/screenshots/game_report.png)

### Clientes VPA

![VPA-Linux 3.67.7 nativo — una base abierta](docs/screenshots/vpa_linux.png)

![Java VPA DB Viewer — visualización de la base DMB2](docs/screenshots/java_vpa_db_viewer.png)

## Dedicatoria y agradecimientos

Este archivo es mi humilde contribución **a todos los monstruos, gigantes y
atlantes, los mejores jugadores de VGA Planets**, que demostraron un nivel de
juego increíble y me enseñaron muchísimo. A muchos de ellos los conocí en
persona, y fue un honor.

Un agradecimiento especial a **Alex V. Ivlev, creador de VPA**. Él también es
de mi misma ciudad y, en los años 90, teníamos una comunidad VGAP muy potente:
ecos y conferencias de FidoNet, discusiones animadas sobre partidas, tácticas y
utilidades caseras. Esa gente y esos encuentros dieron forma a toda una época
del juego.

Todo esto es el legado que dejaron: bases, informes, clasificaciones, la
memoria de las partidas. Yo soy solo un humilde bibliotecario que reunió y
preparó todo esto para que cualquiera pueda explorarlo. Gracias a todos los que
jugaron, alojaron partidas, escribieron informes, hicieron clientes y
sostuvieron la comunidad.

## Funciones del catálogo web

- **Fichas de 97 bases**: dos columnas de fichas y un amplio panel de detalles
  (en pantallas estrechas el detalle se abre encima de la lista).
- **Tres idiomas de interfaz** (RU/EN/ES): selector con banderas en la esquina
  superior derecha de la cabecera; el idioma elegido se recuerda en el
  navegador. Se traduce la interfaz del catálogo (incluidos los nombres de las
  razas), mientras que los datos históricos y los informes permanecen en su
  idioma original.
- **Búsqueda** por jugador, apodo/alias, raza (ru/en), `id`, título, host,
  partida y notas.
- **Ordenaciones**: por año, jugador, raza, clasificación, título y número de
  jugadores (con sentido ascendente/descendente).
- **Filtros**: año, raza, jugador, «solo con jugadores», «solo cotejados»
  (encontrados en R-LIST).
- **Ficha de la base**: metadatos del archivo (tamaño, SHA-256, fecha), notas de
  `FILES.BBS`/`DESCRIPT.ION`, jugadores con clasificación R-LIST, puesto, fecha
  del corte y evidencias del cotejo, informes de la base y, en `DMB98`, las 4 DB.
- **Botones en la fila del jugador y en la ficha izquierda de la partida**:
  `INFORME`, `👁 VPA`, `👁 JC`. La disponibilidad depende de que existan un
  informe y `VPA<N>.DB` para la raza del jugador; el estado del lanzamiento o el
  error se muestran en la propia fila.
- **Sección «Explorar base»**: lanzamiento del visor Java VPA DB Viewer y del
  VPA real, eligiendo la `VPA*.DB` deseada si hay varias.
- **Pestaña «INFORMES REPORTS»**: dos columnas de fichas, 16 artefactos y un
  botón «Abrir …» para los textos UTF-8 ya listos. Los 13 artefactos sin asignar
  tienen un botón **«Mostrar partida de FAMEHALL»**: busca la partida en
  HISTORY/FAMEHALL de `rlist.db` y muestra el GM, la fecha, los participantes,
  las clasificaciones y los registros de FAMEHALL. Para GAMEA/GAME6 las
  coincidencias son seguras; para GAME2/G9 son candidatas de baja confianza.

## Ejecución

Requisitos:

- **Python 3.10+** — solo se usa la biblioteca estándar;
- **un navegador**;
- para el botón `👁 JC` — **Java 17+**;
- para trabajar con `.7z`, ver los informes internos y usar los visores —
  **`7z`** (p7zip/7-Zip) en el `PATH`;
- para el VPA nativo:
  - **Linux x86_64** con X11 o Wayland (el proyecto incluye el VPA-Linux
    oficial 3.67.7, el port nativo para Linux creado por Pablo Romano);
  - **Windows x86/x64** (incluye el VPA for Windows oficial 3.67.7);
  - **macOS**: no hay VPA nativo; el botón VPA se desactivará (se puede
    indicar un cliente propio con `--vpa-dir`).

Comandos:

```bash
# Linux / sistemas tipo macOS
./start.sh

# o directamente
python3 web/server.py --host 127.0.0.1 --port 8766
```

```bat
:: Windows
start.bat
:: o
start.cmd
:: o directamente
py -3 web\server.py --host 127.0.0.1 --port 8766
```

Luego abrir <http://127.0.0.1:8766/>.

El puerto por defecto es **8766**. Principales opciones de la CLI: `--host`,
`--port`, `--data-dir`, `--project-root`, `--static`, `--viewer-dir`,
`--viewer-cache-dir`, `--java`, `--rlist-db`, `--vpa-dir`,
`--vpa-game-template`, `--vpa-run-dir`, `--vpa-scale`. La tabla completa con los
valores por defecto está en [`web/README.md`](web/README.md). Casi siempre basta
con `--vpa-dir` (indicar otro cliente VPA) y `--rlist-db` (otra base SQLite de
R-LIST).

## Añadir tus propias bases (`INCOME_DB`)

Puedes ampliar la biblioteca con tus propios archivos (tus partidas/guardados
de VPA):

1. Coloca los archivos `.7z`, `.zip` o `.rar` con bases en el directorio
   `INCOME_DB/`.
2. Ejecuta `./start.sh` / `start.bat` (o `python3 web/server.py`).

Al arrancar, el cliente web detecta los archivos nuevos, muestra el aviso «Se
han encontrado nuevas bases…», realiza la importación en segundo plano y, al
terminar, muestra un informe (qué se añadió / omitió / errores). Las nuevas
bases aparecen en el catálogo sin reiniciar el servidor.

Qué ocurre por dentro:
- comprobación del archivo (`7z t`) y normalización de los textos a UTF-8
  (CP866/CP1251/mojibake);
- adición del `.7z` a `vpa_db_top_bases/` (se omiten los duplicados por
  contenido);
- reconstrucción de `data/bases.json` y `data/reports.json`, y adición
  automática de `players.txt`;
- intento de vincular los informes `otchet_<Nombre>.rN` con los jugadores.

Los errores de importación van a `INCOME_DB/failed/` (junto a ellos,
`<archivo>.error.txt`). Ejecución manual/diagnóstico:
`python3 tools/import_income.py` (ver `tools/README.md`). El estado interno de
la herramienta está en `tools/.state/` (se crea al ejecutarla).

## Datos

- `vpa_db_top_bases/` — **97 archivos `.7z`** con bases de partidas de VGA
  Planets, además de `FILES.BBS`, `DESCRIPT.ION` y `REPORTS/` con los artefactos
  externos en bruto.
- Cada archivo contiene `players.txt` en formato «raza - jugador» e informes
  renombrados como `otchet_<player>.r<N>`.
- `DMB98.7z` — archivo fusionado: 4 VPA DB (razas 2, 3, 4 y 7) y 7 informes.
- `data/bases.json` y `data/reports.json` — índices preparados de bases y
  artefactos de informes para el catálogo web.
- `reports/external/` — **versiones UTF-8** de los artefactos externos
  `REPORTS` (los archivos en bruto de `vpa_db_top_bases/REPORTS`
  recodificados).
- Los informes internos de los archivos de partidas no se guardan en una
  carpeta aparte. Los **782 archivos de texto dentro de los 97 `.7z` de
  partidas ya están en UTF-8**; los antiguos CP866/CP1251/mojibake solo quedaban
  en los artefactos externos de `vpa_db_top_bases/REPORTS`, cuyas versiones
  recodificadas están en `reports/external/`. El servidor lee los informes
  internos directamente del `.7z` cuando se necesitan (`archive://...`, con
  caché), por lo que no hay carpeta duplicada.
- `VGAP_Rlist_db/rlist.db` — base SQLite de R-LIST/FAMEHALL/HISTORY para buscar
  partidas y clasificaciones.

Los materiales de investigación/recodificación se han movido a un archivo de
desarrollo, y las herramientas de ampliación de la biblioteca están en `tools/`.

## Estructura del proyecto

```
VPA_DB_Library/  (versión 1.1)
├── README.md, LICENSE, THIRD_PARTY_NOTICES.md, CHANGELOG.md, .gitignore
├── start.sh                  # Linux/tipo macOS: python3 + navegador
├── start.bat / start.cmd     # Windows: py -3/python + navegador
├── web/                      # catálogo web sobre la biblioteca estándar de Python
│   ├── server.py
│   ├── static/               # index.html, app.js, style.css
│   └── README.md
├── data/                     # bases.json, reports.json
├── reports/
│   └── external/             # artefactos REPORTS externos en UTF-8
├── INCOME_DB/                # archivos entrantes para ampliar la biblioteca (INCOME_DB/README.md)
├── tools/                    # herramienta de ampliación import_income.py, canalización (tools/README.md)
├── viewer/
│   ├── vpa_base_viewer/      # visor Java VPA DB Viewer (jc.jar + lib/, jc.cmd)
│   └── vpa/
│       ├── linux-x86_64/     # VPA-Linux oficial 3.67.7 + soporte/licencias
│       ├── windows-x86/      # VPA for Windows oficial 3.67.7 + plugins/licencias
│       ├── game_data/        # archivos de juego de reserva para VPA
│       └── README.md
├── vpa_db_top_bases/         # 97 archivos .7z, FILES.BBS, DESCRIPT.ION, REPORTS/
└── VGAP_Rlist_db/            # copia ligera de ejecución: rlist.db + web/
```

Más información sobre los visores y los clientes incluidos:
[`viewer/README.md`](viewer/README.md) y
[`viewer/vpa/README.md`](viewer/vpa/README.md).

## Limitaciones y notas honestas

- **22 informes** están renombrados pero no vinculados al botón de un jugador:
  la base correspondiente simplemente no tiene una fila para ese jugador.
- **`CHYDRAM` y `CHYDRAS`** no se renombraron: son informes de equipo y la raza
  en ellos es ambigua.
- **3 RAR dañados** (`HHH11.RAR`, `HHHDMB.RAR`, `G9TXT.RAR`) no se extrajeron.
- **13 artefactos externos sin asignar** permanecen en la pestaña REPORTS: se
  pueden ver y buscar su partida mediante FAMEHALL, pero no hay un vínculo
  inequívoco con una base.
- El cotejo de nombres de jugadores es **heurístico**: puede haber homónimos y
  omisiones.
- Las ventanas de VPA y del visor Java se abren en la **pantalla gráfica local**
  (X11/Wayland/Windows). En una máquina sin interfaz gráfica y sin X se
  producirá un error.
- La caché y los registros de los lanzamientos están fuera del proyecto:
  `<tmp>/vpa_web_viewer_cache` y `<tmp>/vpa_web_vpa_runs`.
- Cliente Java y archivos heredados de VGA Planets: ver
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
- El servidor está pensado **solo para uso local**, sin autenticación: no lo
  expongas a la red abierta.

## Licencia

El código y la documentación del proyecto se distribuyen bajo la licencia
**MIT** (ver [`LICENSE`](LICENSE)). Los componentes de terceros, los clientes
VPA incluidos, el visor Java, los datos históricos y los archivos heredados de
VGA Planets se describen en
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Enlaces

- Idiomas de la documentación: [Русский](README.md) · [English](README.en.md) ·
  [Español](README.es.md)
- [CHANGELOG.md](CHANGELOG.md) — historial de versiones
- [LICENSE](LICENSE) · [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- [web/README.md](web/README.md) · [viewer/README.md](viewer/README.md) ·
  [viewer/vpa/README.md](viewer/vpa/README.md)
- [tools/README.md](tools/README.md) · [INCOME_DB/README.md](INCOME_DB/README.md)

## Resumen

VPA DB Library es una biblioteca de archivo sin ánimo de lucro de 97 archivos
de partidas de VGA Planets 3 con un catálogo web local en Python. Incluye 95
jugadores únicos (78 cotejados con la R-LIST histórica), 30 informes personales
de jugadores, 16 artefactos externos de informes (13 sin asignar, buscables
mediante HISTORY/FAMEHALL), compilaciones oficiales de VPA 3.67.7 incluidas
para Linux y Windows, y un visor Java de VPA DB. Ejecuta `./start.sh`
(Linux/tipo macOS) o `start.bat` (Windows) y abre <http://127.0.0.1:8766/>. El
código y la documentación del proyecto tienen licencia MIT; los componentes de
terceros se detallan en `THIRD_PARTY_NOTICES.md`.

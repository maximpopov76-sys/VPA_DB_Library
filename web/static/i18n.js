"use strict";

/*
 * VPA DB Library web UI translations (RU / EN / ES).
 *
 * The dictionary below is the single place for UI strings. Historical data
 * (base titles, player names, notes, report texts, file names) is never
 * translated: it comes from data/bases.json, data/reports.json or the API and
 * is rendered as-is.
 */
(function (global) {
  const STORAGE_KEY = "vpa_db_library_lang";
  const LANGS = ["ru", "en", "es"];
  const DEFAULT_LANG = "ru";
  const LOCALES = { ru: "ru-RU", en: "en-US", es: "es-ES" };

  // Spanish VGA Planets race names (data/bases.json only has ru/en).
  const RACE_ES = {
    1: "Federación",
    2: "Lagartos",
    3: "Hombres Pájaro",
    4: "Fascistas",
    5: "Corsarios",
    6: "Cíborgs",
    7: "Cristalinos",
    8: "Imperio",
    9: "Robots",
    10: "Rebeldes",
    11: "Coloniales",
  };

  const messages = {
    ru: {
      page: {
        title: "VGA Planets — базы, игроки и отчёты",
        description: "Каталог баз VGA Planets: игроки, расы, R-LIST и отчёты.",
      },
      brand: {
        subtitle: "базы · игроки · отчёты",
        version: "Версия 1.1",
        githubAria: "Репозиторий проекта на GitHub",
      },
      tabs: { aria: "Разделы", bases: "Базы", reports: "Отчёты REPORTS" },
      stats: {
        aria: "Сводка",
        bases: "Баз",
        withPlayers: "С игроками",
        uniquePlayers: "Уникальных игроков",
        matched: "Найдено в R-LIST",
        unmatched: "Не найдено",
        reports: "Отчётов REPORTS",
      },
      search: {
        label: "Поиск",
        placeholder: "Игрок, ник, алиас, раса, id, title, host, notes…",
      },
      sort: {
        label: "Сортировка",
        year: "По году",
        player: "По игроку (A→Z)",
        race: "По расе / коду",
        rank: "По лучшему месту",
        title: "По названию / архиву",
        players: "По числу игроков",
      },
      dir: {
        label: "Направление",
        desc: "По убыванию / новые",
        asc: "По возрастанию / старые",
      },
      filters: {
        year: "Год",
        race: "Раса",
        player: "Игрок",
        playerPlaceholder: "Имя, ник или алиас",
        onlyPlayers: "Только с игроками",
        onlyMatched: "Только найденные в R-LIST",
        reset: "Сбросить фильтры",
        allYears: "Все годы",
        allRaces: "Все расы",
        yearOption: "{year} · {count}",
        dateSuspect: "дата под вопросом",
      },
      list: {
        loading: "Загрузка…",
        aria: "Список баз",
        detailEmpty: "Выберите базу в списке, чтобы увидеть игроков, R-LIST-матчи и отчёты.",
        shown: "Показано {shown} из {total} баз · {players} с игроками",
        activeFilters: "Активные фильтры: {list}",
        searchChip: "поиск: «{q}»",
        yearChip: "год: {year}",
        raceChip: "раса: {race}",
        playerChip: "игрок: {player}",
        onlyPlayersChip: "только с игроками",
        onlyMatchedChip: "только найденные в R-LIST",
        empty: "Ничего не найдено.",
      },
      status: {
        known: "Игроки известны",
        partial: "Частично",
        race_only: "Только расы",
        empty: "Нет игроков",
      },
      role: { player: "игрок", opponent: "соперник", mentioned_player: "упомянут", owner: "владелец" },
      confidence: { high: "высокая", medium: "средняя", low: "низкая" },
      common: {
        unnamed: "Без имени",
        dateUnknown: "дата неизвестна",
        dateSuspect: "дата сомнительна",
        notInRlist: "нет в R-LIST",
      },
      generatedAt: {
        dataFrom: "данные от {date}",
        bases: "{n} баз",
        reports: "{n} отчётов REPORTS",
      },
      playerChip: { notFound: "Игрок не найден в R-LIST" },
      race: { fallback: "Раса {code}" },
      card: {
        aria: "База {archive}: {title}",
        host: "хост: {host}",
        playersMatched: "{players} игроков · {matched} в R-LIST",
        racesOnlyTitle: "Указаны только расы, без имён",
        racesOnly: "только расы: {races}",
        noPlayers: "Игроки не расшифрованы",
        hasPlayers: "есть игроки",
      },
      badge: { damaged: "повреждён" },
      players: {
        heading: "Игроки",
        count: "{players} · в R-LIST {matched}",
        noNames: "Имена игроков не расшифрованы.",
        unresolved: "Неразобранные ники: ",
        source: "источник: {names}",
        roles: "роль: {roles}",
        confidenceData: "уверенность в данных: {c}",
        inList: "в списке: {name}",
        match: "матч: ",
        place: "место #{rank}",
      },
      table: {
        race: "Раса",
        player: "Игрок",
        rlist: "R-LIST: место / рейтинг",
        max: "Максимум",
        actions: "Действия",
      },
      evidence: { summary: "Доказательства ({n})" },
      action: {
        report: "ОТЧЕТ",
        reportTitle: "Открыть отчёт игрока",
        reportMissing: "Отчёт игрока не найден в архиве",
        reportViewerTitle: "Отчёт: {name}",
        openIn: "Открыть {db} в {target}",
        launchingVpa: "Запускаю VPA…",
        launchingViewer: "Запускаю просмотрщик…",
        vpaStarted: "VPA запущен · PID {pid} · DB {db} · раса {race}",
        viewerStarted: "VPA DB Viewer запущен · PID {pid} · DB {db}",
        raceUndefined: "Раса игрока не определена",
        dbMissing: "В архиве нет {db} для этой расы",
        dbLoading: "Загрузка списка DB…",
        dbError: "Не удалось получить список DB: {error}",
        vpaUnavailable: "VPA недоступна",
        viewerUnavailable: "Просмотрщик недоступен",
      },
      notes: { heading: "Заметки", summary: "Сводка", none: "Заметок нет." },
      viewer: {
        heading: "Просмотр базы",
        retry: "Повторить",
        noDb: "В архиве нет VPA DB",
        selectAria: "Выбор DB для просмотра",
        default: "по умолчанию",
        openJavaTitle: "Открыть VPA DB в локальном Java-просмотрщике",
        openVpaTitle: "Открыть базу в настоящем VPA (клиент VGA Planets)",
        viewJava: "Просмотреть базу (VPA DB Viewer)",
        viewVpa: "Просмотреть базу (VPA)",
        dbCount: "{n} DB в архиве",
        launchFail: "Не удалось запустить просмотрщик: {error}",
        vpaLaunchFail: "Не удалось запустить VPA: {error}",
        log: "лог: {path}",
        reportTitle: "Отчёт",
        reportLoading: "Загрузка отчёта…",
        reportError: "Не удалось открыть отчёт: {error}",
        wrap: "Перенос строк",
        close: "Закрыть",
      },
      reports: {
        heading: "Отчёты REPORTS",
        none: "Отчётов для этой базы нет.",
        internal: "Внутренние (из .7z) · {n}",
        lines: "{n} строк",
        open: "Открыть отчёт",
        related: "Связанные REPORTS · {n}",
        meta: "{n} артефактов REPORTS · UTF-8 копии в reports/external",
        noneAll: "Отчётов нет.",
        artifactPlayers: "Игроки · {n}",
        matchesHeading: "Связь с базами",
        noBase: "без базы",
        utf8Files: "UTF-8 файлы · {n}",
        source: "Исходник: ",
        damagedNoUtf8: "Архив повреждён: UTF-8 текст не извлечён.",
        utf8Unavailable: "UTF-8 текст недоступен.",
        openExternal: "Открыть {file}",
        utf8Zip: "UTF-8 архив: ",
        members: "Файлов внутри архива: {n}",
        externalDamaged: "Архив повреждён, UTF-8 файлы не извлечены.",
      },
      artifact: {
        game: "Игра",
        host: "Хост",
        date: "Дата",
        author: "Автор",
        encoding: "Кодировка",
      },
      artifactTable: {
        race: "Раса",
        player: "Игрок",
        address: "Адрес",
        planets: "Планеты",
        rating: "Рейтинг / MI",
      },
      famehall: {
        show: "Показать игру из FAMEHALL",
        hide: "Скрыть игру из FAMEHALL",
        title: "Найти партию этой игры в R-LIST HISTORY и FAMEHALL",
        searching: "Ищу игру в HISTORY/FAMEHALL…",
        loadError: "Не удалось загрузить игру из FAMEHALL: {error}",
        notFound: "В HISTORY/FAMEHALL игра не найдена.",
        note: {
          none: "Совпадений по названию игры, GM/хосту, дате и составу не найдено.",
          low: "Найдены только кандидаты с низкой уверенностью: в отчёте мало признаков (нет состава, точной даты или названия игры).",
          sorted: "Кандидаты отсортированы по score; confidence учитывает силу лучшего совпадения и его отрыв от остальных.",
        },
        reason: {
          game: "название игры: {detail}",
          gm: "GM/хост: {name}",
          gmSurname: "GM/хост (фамилия): {name}",
          date: "дата: {detail}",
          year: "год {year}",
          month: "месяц {month}",
          exactDate: "точная дата",
          players: "игроки: {n} совпадений ({names})",
          andMore: "и др.",
        },
        snapshot: "R-LIST срез v{v} · {date}",
        avgRating: "ср. рейтинг {rating}",
        score: "score {score}",
        month: "FAMEHALL на {month} · {n}",
        playerLine: "#{rank} {name} · {rating} · {games} игр · последняя {last}",
        noPlayers: "Участники партии в HISTORY не указаны.",
        headerOrder: "№",
        headerPlayer: "Игрок",
        headerOld: "Рейтинг до",
        headerGame: "Партия",
        headerNew: "После",
        headerFamehall: "FAMEHALL: место / рейтинг / партий / последняя",
      },
      meta: {
        date: "Дата",
        size: "Размер архива",
        game: "Игра",
        host: "Хост",
        dateSource: "Источник даты",
        sha: "SHA-256",
        dateSuspectSuffix: " · дата сомнительна",
      },
      detail: { close: "Закрыть", closeAria: "Закрыть карточку базы" },
      import: {
        title: "Импорт новых баз",
        titleDone: "Импорт новых баз завершён",
        titleErrors: "Импорт новых баз: ошибки",
        close: "Закрыть",
        found: "Найдены новые базы: ",
        adding: " — добавляю в библиотеку…",
        stage: "Стадия: {stage}",
        waiting: "Это может занять немного времени. Каталог уже доступен.",
        started: "начало: {time}",
        finished: "конец: {time}",
        added: "Добавлено",
        skipped: "Пропущено",
        errors: "Ошибки",
        none: "Нет.",
        sourceFrom: "из {file}",
        playersCount: "игроков: {n}",
        reportsCount: "отчётов: {n}",
        reloadError: "Не удалось обновить каталог после импорта: {error}",
        toastPrefix: "Импорт: {message}",
        errorFallback: "ошибка",
        stageNames: { scan: "сканирование", error: "ошибка" },
      },
      init: {
        loadFailed: "Не удалось загрузить данные",
        loadError: "Ошибка загрузки: {error}",
        loadFailedDetail: "Не удалось загрузить данные: {error}",
        serverHint: "Проверьте, что сервер запущен и data/bases.json доступен.",
      },
      unit: { bytes: "Б", kb: "КБ", mb: "МБ" },
      lang: { group: "Язык" },
      langName: { ru: "Русский", en: "English", es: "Español" },
    },

    en: {
      page: {
        title: "VGA Planets — bases, players and reports",
        description: "VGA Planets base catalog: players, races, R-LIST and reports.",
      },
      brand: {
        subtitle: "bases · players · reports",
        version: "Version 1.1",
        githubAria: "Project repository on GitHub",
      },
      tabs: { aria: "Sections", bases: "Bases", reports: "Reports REPORTS" },
      stats: {
        aria: "Summary",
        bases: "Bases",
        withPlayers: "With players",
        uniquePlayers: "Unique players",
        matched: "Found in R-LIST",
        unmatched: "Not found",
        reports: "REPORTS reports",
      },
      search: {
        label: "Search",
        placeholder: "Player, nick, alias, race, id, title, host, notes…",
      },
      sort: {
        label: "Sort by",
        year: "By year",
        player: "By player (A→Z)",
        race: "By race / code",
        rank: "By best rank",
        title: "By title / archive",
        players: "By player count",
      },
      dir: {
        label: "Direction",
        desc: "Descending / newest",
        asc: "Ascending / oldest",
      },
      filters: {
        year: "Year",
        race: "Race",
        player: "Player",
        playerPlaceholder: "Name, nick or alias",
        onlyPlayers: "With players only",
        onlyMatched: "Found in R-LIST only",
        reset: "Reset filters",
        allYears: "All years",
        allRaces: "All races",
        yearOption: "{year} · {count}",
        dateSuspect: "date uncertain",
      },
      list: {
        loading: "Loading…",
        aria: "Base list",
        detailEmpty: "Select a base from the list to see players, R-LIST matches and reports.",
        shown: "Showing {shown} of {total} bases · {players} with players",
        activeFilters: "Active filters: {list}",
        searchChip: "search: “{q}”",
        yearChip: "year: {year}",
        raceChip: "race: {race}",
        playerChip: "player: {player}",
        onlyPlayersChip: "with players only",
        onlyMatchedChip: "found in R-LIST only",
        empty: "Nothing found.",
      },
      status: {
        known: "Players known",
        partial: "Partial",
        race_only: "Races only",
        empty: "No players",
      },
      role: { player: "player", opponent: "opponent", mentioned_player: "mentioned", owner: "owner" },
      confidence: { high: "high", medium: "medium", low: "low" },
      common: {
        unnamed: "Unnamed",
        dateUnknown: "date unknown",
        dateSuspect: "date uncertain",
        notInRlist: "not in R-LIST",
      },
      generatedAt: {
        dataFrom: "data from {date}",
        bases: "{n} bases",
        reports: "{n} REPORTS reports",
      },
      playerChip: { notFound: "Player not found in R-LIST" },
      race: { fallback: "Race {code}" },
      card: {
        aria: "Base {archive}: {title}",
        host: "host: {host}",
        playersMatched: "{players} players · {matched} in R-LIST",
        racesOnlyTitle: "Only races listed, no names",
        racesOnly: "races only: {races}",
        noPlayers: "Players not decoded",
        hasPlayers: "has players",
      },
      badge: { damaged: "damaged" },
      players: {
        heading: "Players",
        count: "{players} · {matched} in R-LIST",
        noNames: "Player names not decoded.",
        unresolved: "Unresolved nicks: ",
        source: "source: {names}",
        roles: "role: {roles}",
        confidenceData: "data confidence: {c}",
        inList: "in list: {name}",
        match: "match: ",
        place: "rank #{rank}",
      },
      table: {
        race: "Race",
        player: "Player",
        rlist: "R-LIST: rank / rating",
        max: "Maximum",
        actions: "Actions",
      },
      evidence: { summary: "Evidence ({n})" },
      action: {
        report: "REPORT",
        reportTitle: "Open player report",
        reportMissing: "Player report not found in archive",
        reportViewerTitle: "Report: {name}",
        openIn: "Open {db} in {target}",
        launchingVpa: "Launching VPA…",
        launchingViewer: "Launching viewer…",
        vpaStarted: "VPA launched · PID {pid} · DB {db} · race {race}",
        viewerStarted: "VPA DB Viewer launched · PID {pid} · DB {db}",
        raceUndefined: "Player race not determined",
        dbMissing: "No {db} for this race in the archive",
        dbLoading: "Loading DB list…",
        dbError: "Could not get DB list: {error}",
        vpaUnavailable: "VPA unavailable",
        viewerUnavailable: "Viewer unavailable",
      },
      notes: { heading: "Notes", summary: "Summary", none: "No notes." },
      viewer: {
        heading: "Base viewer",
        retry: "Retry",
        noDb: "No VPA DB in archive",
        selectAria: "DB to view",
        default: "default",
        openJavaTitle: "Open VPA DB in the local Java viewer",
        openVpaTitle: "Open base in the real VPA (VGA Planets client)",
        viewJava: "View base (VPA DB Viewer)",
        viewVpa: "View base (VPA)",
        dbCount: "{n} DB in archive",
        launchFail: "Could not launch viewer: {error}",
        vpaLaunchFail: "Could not launch VPA: {error}",
        log: "log: {path}",
        reportTitle: "Report",
        reportLoading: "Loading report…",
        reportError: "Could not open report: {error}",
        wrap: "Wrap lines",
        close: "Close",
      },
      reports: {
        heading: "Reports REPORTS",
        none: "No reports for this base.",
        internal: "Internal (from .7z) · {n}",
        lines: "{n} lines",
        open: "Open report",
        related: "Related REPORTS · {n}",
        meta: "{n} REPORTS artifacts · UTF-8 copies in reports/external",
        noneAll: "No reports.",
        artifactPlayers: "Players · {n}",
        matchesHeading: "Related bases",
        noBase: "no base",
        utf8Files: "UTF-8 files · {n}",
        source: "Source: ",
        damagedNoUtf8: "Archive damaged: UTF-8 text not extracted.",
        utf8Unavailable: "UTF-8 text unavailable.",
        openExternal: "Open {file}",
        utf8Zip: "UTF-8 archive: ",
        members: "Files inside archive: {n}",
        externalDamaged: "Archive damaged, UTF-8 files not extracted.",
      },
      artifact: {
        game: "Game",
        host: "Host",
        date: "Date",
        author: "Author",
        encoding: "Encoding",
      },
      artifactTable: {
        race: "Race",
        player: "Player",
        address: "Address",
        planets: "Planets",
        rating: "Rating / MI",
      },
      famehall: {
        show: "Show game from FAMEHALL",
        hide: "Hide game from FAMEHALL",
        title: "Find this game's match in R-LIST HISTORY and FAMEHALL",
        searching: "Searching for the game in HISTORY/FAMEHALL…",
        loadError: "Could not load game from FAMEHALL: {error}",
        notFound: "Game not found in HISTORY/FAMEHALL.",
        note: {
          none: "No matches found by game name, GM/host, date or roster.",
          low: "Only low-confidence candidates found: the report has few clues (no roster, exact date or game name).",
          sorted: "Candidates are sorted by score; confidence reflects the strength of the best match and its lead over the others.",
        },
        reason: {
          game: "game name: {detail}",
          gm: "GM/host: {name}",
          gmSurname: "GM/host (surname): {name}",
          date: "date: {detail}",
          year: "year {year}",
          month: "month {month}",
          exactDate: "exact date",
          players: "players: {n} matches ({names})",
          andMore: "et al.",
        },
        snapshot: "R-LIST snapshot v{v} · {date}",
        avgRating: "avg rating {rating}",
        score: "score {score}",
        month: "FAMEHALL at {month} · {n}",
        playerLine: "#{rank} {name} · {rating} · {games} games · last {last}",
        noPlayers: "No game participants listed in HISTORY.",
        headerOrder: "No.",
        headerPlayer: "Player",
        headerOld: "Rating before",
        headerGame: "Game",
        headerNew: "After",
        headerFamehall: "FAMEHALL: rank / rating / games / last",
      },
      meta: {
        date: "Date",
        size: "Archive size",
        game: "Game",
        host: "Host",
        dateSource: "Date source",
        sha: "SHA-256",
        dateSuspectSuffix: " · date uncertain",
      },
      detail: { close: "Close", closeAria: "Close base card" },
      import: {
        title: "Import new bases",
        titleDone: "New base import complete",
        titleErrors: "New base import: errors",
        close: "Close",
        found: "New bases found: ",
        adding: " — adding to the library…",
        stage: "Stage: {stage}",
        waiting: "This may take a moment. The catalog is already available.",
        started: "started: {time}",
        finished: "finished: {time}",
        added: "Added",
        skipped: "Skipped",
        errors: "Errors",
        none: "None.",
        sourceFrom: "from {file}",
        playersCount: "players: {n}",
        reportsCount: "reports: {n}",
        reloadError: "Could not reload the catalog after import: {error}",
        toastPrefix: "Import: {message}",
        errorFallback: "error",
        stageNames: { scan: "scanning", error: "error" },
      },
      init: {
        loadFailed: "Could not load data",
        loadError: "Loading error: {error}",
        loadFailedDetail: "Could not load data: {error}",
        serverHint: "Check that the server is running and data/bases.json is available.",
      },
      unit: { bytes: "B", kb: "KB", mb: "MB" },
      lang: { group: "Language" },
      langName: { ru: "Русский", en: "English", es: "Español" },
    },

    es: {
      page: {
        title: "VGA Planets — bases, jugadores e informes",
        description: "Catálogo de bases de VGA Planets: jugadores, razas, R-LIST e informes.",
      },
      brand: {
        subtitle: "bases · jugadores · informes",
        version: "Versión 1.1",
        githubAria: "Repositorio del proyecto en GitHub",
      },
      tabs: { aria: "Secciones", bases: "Bases", reports: "Informes REPORTS" },
      stats: {
        aria: "Resumen",
        bases: "Bases",
        withPlayers: "Con jugadores",
        uniquePlayers: "Jugadores únicos",
        matched: "Encontrados en R-LIST",
        unmatched: "No encontrados",
        reports: "Informes REPORTS",
      },
      search: {
        label: "Buscar",
        placeholder: "Jugador, nick, alias, raza, id, título, host, notas…",
      },
      sort: {
        label: "Ordenar por",
        year: "Por año",
        player: "Por jugador (A→Z)",
        race: "Por raza / código",
        rank: "Por mejor puesto",
        title: "Por título / archivo",
        players: "Por número de jugadores",
      },
      dir: {
        label: "Dirección",
        desc: "Descendente / nuevos",
        asc: "Ascendente / antiguos",
      },
      filters: {
        year: "Año",
        race: "Raza",
        player: "Jugador",
        playerPlaceholder: "Nombre, nick o alias",
        onlyPlayers: "Solo con jugadores",
        onlyMatched: "Solo encontrados en R-LIST",
        reset: "Restablecer filtros",
        allYears: "Todos los años",
        allRaces: "Todas las razas",
        yearOption: "{year} · {count}",
        dateSuspect: "fecha dudosa",
      },
      list: {
        loading: "Cargando…",
        aria: "Lista de bases",
        detailEmpty: "Selecciona una base de la lista para ver jugadores, coincidencias con R-LIST e informes.",
        shown: "Mostrando {shown} de {total} bases · {players} con jugadores",
        activeFilters: "Filtros activos: {list}",
        searchChip: "búsqueda: «{q}»",
        yearChip: "año: {year}",
        raceChip: "raza: {race}",
        playerChip: "jugador: {player}",
        onlyPlayersChip: "solo con jugadores",
        onlyMatchedChip: "solo encontrados en R-LIST",
        empty: "No se encontró nada.",
      },
      status: {
        known: "Jugadores conocidos",
        partial: "Parcial",
        race_only: "Solo razas",
        empty: "Sin jugadores",
      },
      role: { player: "jugador", opponent: "rival", mentioned_player: "mencionado", owner: "propietario" },
      confidence: { high: "alta", medium: "media", low: "baja" },
      common: {
        unnamed: "Sin nombre",
        dateUnknown: "fecha desconocida",
        dateSuspect: "fecha dudosa",
        notInRlist: "no está en R-LIST",
      },
      generatedAt: {
        dataFrom: "datos de {date}",
        bases: "{n} bases",
        reports: "{n} informes REPORTS",
      },
      playerChip: { notFound: "Jugador no encontrado en R-LIST" },
      race: { fallback: "Raza {code}" },
      card: {
        aria: "Base {archive}: {title}",
        host: "host: {host}",
        playersMatched: "{players} jugadores · {matched} en R-LIST",
        racesOnlyTitle: "Solo se indican razas, sin nombres",
        racesOnly: "solo razas: {races}",
        noPlayers: "Jugadores sin descifrar",
        hasPlayers: "tiene jugadores",
      },
      badge: { damaged: "dañado" },
      players: {
        heading: "Jugadores",
        count: "{players} · {matched} en R-LIST",
        noNames: "Nombres de jugadores sin descifrar.",
        unresolved: "Nicks sin resolver: ",
        source: "fuente: {names}",
        roles: "rol: {roles}",
        confidenceData: "confianza en los datos: {c}",
        inList: "en la lista: {name}",
        match: "coincidencia: ",
        place: "puesto #{rank}",
      },
      table: {
        race: "Raza",
        player: "Jugador",
        rlist: "R-LIST: puesto / clasificación",
        max: "Máximo",
        actions: "Acciones",
      },
      evidence: { summary: "Pruebas ({n})" },
      action: {
        report: "INFORME",
        reportTitle: "Abrir informe del jugador",
        reportMissing: "Informe del jugador no encontrado en el archivo",
        reportViewerTitle: "Informe: {name}",
        openIn: "Abrir {db} en {target}",
        launchingVpa: "Iniciando VPA…",
        launchingViewer: "Iniciando visor…",
        vpaStarted: "VPA iniciado · PID {pid} · DB {db} · raza {race}",
        viewerStarted: "VPA DB Viewer iniciado · PID {pid} · DB {db}",
        raceUndefined: "Raza del jugador no determinada",
        dbMissing: "No hay {db} para esta raza en el archivo",
        dbLoading: "Cargando lista de DB…",
        dbError: "No se pudo obtener la lista de DB: {error}",
        vpaUnavailable: "VPA no disponible",
        viewerUnavailable: "Visor no disponible",
      },
      notes: { heading: "Notas", summary: "Resumen", none: "No hay notas." },
      viewer: {
        heading: "Visor de la base",
        retry: "Reintentar",
        noDb: "No hay VPA DB en el archivo",
        selectAria: "DB para ver",
        default: "predeterminada",
        openJavaTitle: "Abrir VPA DB en el visor Java local",
        openVpaTitle: "Abrir la base en el VPA real (cliente de VGA Planets)",
        viewJava: "Ver base (VPA DB Viewer)",
        viewVpa: "Ver base (VPA)",
        dbCount: "{n} DB en el archivo",
        launchFail: "No se pudo iniciar el visor: {error}",
        vpaLaunchFail: "No se pudo iniciar VPA: {error}",
        log: "registro: {path}",
        reportTitle: "Informe",
        reportLoading: "Cargando informe…",
        reportError: "No se pudo abrir el informe: {error}",
        wrap: "Ajuste de líneas",
        close: "Cerrar",
      },
      reports: {
        heading: "Informes REPORTS",
        none: "No hay informes para esta base.",
        internal: "Internos (de .7z) · {n}",
        lines: "{n} líneas",
        open: "Abrir informe",
        related: "REPORTS relacionados · {n}",
        meta: "{n} artefactos REPORTS · copias UTF-8 en reports/external",
        noneAll: "No hay informes.",
        artifactPlayers: "Jugadores · {n}",
        matchesHeading: "Relación con las bases",
        noBase: "sin base",
        utf8Files: "Archivos UTF-8 · {n}",
        source: "Origen: ",
        damagedNoUtf8: "Archivo dañado: texto UTF-8 no extraído.",
        utf8Unavailable: "Texto UTF-8 no disponible.",
        openExternal: "Abrir {file}",
        utf8Zip: "Archivo UTF-8: ",
        members: "Archivos dentro del archivo comprimido: {n}",
        externalDamaged: "Archivo dañado, archivos UTF-8 no extraídos.",
      },
      artifact: {
        game: "Partida",
        host: "Host",
        date: "Fecha",
        author: "Autor",
        encoding: "Codificación",
      },
      artifactTable: {
        race: "Raza",
        player: "Jugador",
        address: "Dirección",
        planets: "Planetas",
        rating: "Clasificación / MI",
      },
      famehall: {
        show: "Mostrar partida de FAMEHALL",
        hide: "Ocultar partida de FAMEHALL",
        title: "Buscar la partida de este informe en R-LIST HISTORY y FAMEHALL",
        searching: "Buscando la partida en HISTORY/FAMEHALL…",
        loadError: "No se pudo cargar la partida de FAMEHALL: {error}",
        notFound: "Partida no encontrada en HISTORY/FAMEHALL.",
        note: {
          none: "No se encontraron coincidencias por nombre de partida, GM/host, fecha o participantes.",
          low: "Solo se encontraron candidatos de baja confianza: el informe tiene pocas pistas (sin participantes, fecha exacta o nombre de partida).",
          sorted: "Los candidatos están ordenados por puntuación; la confianza refleja la fuerza de la mejor coincidencia y su ventaja sobre las demás.",
        },
        reason: {
          game: "nombre de la partida: {detail}",
          gm: "GM/host: {name}",
          gmSurname: "GM/host (apellido): {name}",
          date: "fecha: {detail}",
          year: "año {year}",
          month: "mes {month}",
          exactDate: "fecha exacta",
          players: "jugadores: {n} coincidencias ({names})",
          andMore: "y otros",
        },
        snapshot: "Corte de R-LIST v{v} · {date}",
        avgRating: "clasificación media {rating}",
        score: "puntuación {score}",
        month: "FAMEHALL en {month} · {n}",
        playerLine: "#{rank} {name} · {rating} · {games} partidas · última {last}",
        noPlayers: "Participantes de la partida no indicados en HISTORY.",
        headerOrder: "N.º",
        headerPlayer: "Jugador",
        headerOld: "Clasificación antes",
        headerGame: "Partida",
        headerNew: "Después",
        headerFamehall: "FAMEHALL: puesto / clasificación / partidas / última",
      },
      meta: {
        date: "Fecha",
        size: "Tamaño del archivo",
        game: "Partida",
        host: "Host",
        dateSource: "Origen de la fecha",
        sha: "SHA-256",
        dateSuspectSuffix: " · fecha dudosa",
      },
      detail: { close: "Cerrar", closeAria: "Cerrar ficha de la base" },
      import: {
        title: "Importación de bases nuevas",
        titleDone: "Importación de bases nuevas completada",
        titleErrors: "Importación de bases nuevas: errores",
        close: "Cerrar",
        found: "Se han encontrado bases nuevas: ",
        adding: " — añadiendo a la biblioteca…",
        stage: "Fase: {stage}",
        waiting: "Puede tardar un poco. El catálogo ya está disponible.",
        started: "inicio: {time}",
        finished: "fin: {time}",
        added: "Añadidas",
        skipped: "Omitidas",
        errors: "Errores",
        none: "Ninguno.",
        sourceFrom: "de {file}",
        playersCount: "jugadores: {n}",
        reportsCount: "informes: {n}",
        reloadError: "No se pudo recargar el catálogo tras la importación: {error}",
        toastPrefix: "Importación: {message}",
        errorFallback: "error",
        stageNames: { scan: "escaneo", error: "error" },
      },
      init: {
        loadFailed: "No se pudieron cargar los datos",
        loadError: "Error de carga: {error}",
        loadFailedDetail: "No se pudieron cargar los datos: {error}",
        serverHint: "Comprueba que el servidor está en marcha y que data/bases.json está disponible.",
      },
      unit: { bytes: "B", kb: "KB", mb: "MB" },
      lang: { group: "Idioma" },
      langName: { ru: "Русский", en: "English", es: "Español" },
    },
  };

  let current = detectLang();

  function normalizeLang(value) {
    if (!value) return null;
    const lower = String(value).toLowerCase();
    for (const lang of LANGS) {
      if (lower === lang || lower.startsWith(lang + "-") || lower.startsWith(lang + "_")) return lang;
    }
    return null;
  }

  function detectLang() {
    try {
      const saved = normalizeLang(global.localStorage.getItem(STORAGE_KEY));
      if (saved) return saved;
    } catch (_) {
      /* storage may be unavailable */
    }
    const nav = typeof navigator !== "undefined"
      ? normalizeLang(navigator.language || (navigator.languages || [])[0])
      : null;
    return nav || DEFAULT_LANG;
  }

  function lookup(lang, key) {
    let node = messages[lang];
    for (const part of String(key).split(".")) {
      if (!node || typeof node !== "object" || !(part in node)) return undefined;
      node = node[part];
    }
    return node;
  }

  function interpolate(template, params) {
    if (typeof template !== "string" || !params) return template;
    return template.replace(/\{(\w+)\}/g, (match, name) => (
      params[name] === undefined || params[name] === null ? match : String(params[name])
    ));
  }

  function t(key, params, lang) {
    const useLang = normalizeLang(lang) || current;
    let value = lookup(useLang, key);
    if (value === undefined) value = lookup(DEFAULT_LANG, key);
    if (value === undefined) return String(key);
    return interpolate(value, params);
  }

  function has(key, lang) {
    return lookup(normalizeLang(lang) || current, key) !== undefined;
  }

  function setLang(lang) {
    current = normalizeLang(lang) || DEFAULT_LANG;
    try {
      global.localStorage.setItem(STORAGE_KEY, current);
    } catch (_) {
      /* storage may be unavailable */
    }
    return current;
  }

  function applyStatic(root) {
    const scope = root || document;
    if (!scope.querySelectorAll) return;
    const targets = [
      ["data-i18n", null],
      ["data-i18n-placeholder", "placeholder"],
      ["data-i18n-title", "title"],
      ["data-i18n-aria-label", "aria-label"],
      ["data-i18n-content", "content"],
    ];
    for (const [dataAttr, attribute] of targets) {
      for (const node of scope.querySelectorAll("[" + dataAttr + "]")) {
        const value = t(node.getAttribute(dataAttr));
        if (attribute) node.setAttribute(attribute, value);
        else node.textContent = value;
      }
    }
  }

  function applyDocument(root) {
    document.documentElement.lang = current;
    document.title = t("page.title");
    const meta = document.querySelector('meta[name="description"]');
    if (meta) meta.setAttribute("content", t("page.description"));
    applyStatic(root || document);
  }

  function raceNameFor(lang, code, raceNames) {
    const useLang = normalizeLang(lang) || current;
    const entry = (raceNames || {})[String(code)] || null;
    if (useLang === "es") return RACE_ES[code] || (entry && entry.en) || t("race.fallback", { code }, useLang);
    if (useLang === "en") return (entry && entry.en) || t("race.fallback", { code }, useLang);
    return (entry && entry.ru) || t("race.fallback", { code }, useLang);
  }

  // Some FAMEHALL notes/reasons are composed by web/server.py in Russian.
  // Translate the known patterns; unknown strings are shown verbatim.
  const SERVER_NOTE_KEYS = {
    "Совпадений по названию игры, GM/хосту, дате и составу не найдено.": "famehall.note.none",
    "Найдены только кандидаты с низкой уверенностью: в отчёте мало признаков (нет состава, точной даты или названия игры).": "famehall.note.low",
    "Кандидаты отсортированы по score; confidence учитывает силу лучшего совпадения и его отрыв от остальных.": "famehall.note.sorted",
  };

  function serverNote(note) {
    if (!note || current === "ru") return note || "";
    const key = SERVER_NOTE_KEYS[note];
    return key ? t(key) : note;
  }

  function serverReason(reason) {
    if (!reason || current === "ru") return reason || "";
    let match = /^название игры:\s*(.+)$/.exec(reason);
    if (match) return t("famehall.reason.game", { detail: match[1] });
    match = /^GM\/хост \(фамилия\):\s*(.+)$/.exec(reason);
    if (match) return t("famehall.reason.gmSurname", { name: match[1] });
    match = /^GM\/хост:\s*(.+)$/.exec(reason);
    if (match) return t("famehall.reason.gm", { name: match[1] });
    match = /^дата:\s*(.+)$/.exec(reason);
    if (match) {
      const detail = match[1].split(", ").map((part) => {
        let bit = /^год (\d+)$/.exec(part);
        if (bit) return t("famehall.reason.year", { year: bit[1] });
        bit = /^месяц (\d+)$/.exec(part);
        if (bit) return t("famehall.reason.month", { month: bit[1] });
        if (part === "точная дата") return t("famehall.reason.exactDate");
        return part;
      }).join(", ");
      return t("famehall.reason.date", { detail });
    }
    match = /^игроки:\s*(\d+)\s*совпадений\s*\((.*)\)$/.exec(reason);
    if (match) {
      const names = match[2].replace(/\s+и др\.$/, " " + t("famehall.reason.andMore"));
      return t("famehall.reason.players", { n: match[1], names });
    }
    return reason;
  }

  global.VPAI18N = {
    STORAGE_KEY,
    LANGS,
    LOCALES,
    RACE_ES,
    defaultLang: DEFAULT_LANG,
    get lang() { return current; },
    locale() { return LOCALES[current] || LOCALES[DEFAULT_LANG]; },
    normalizeLang,
    detectLang,
    setLang,
    t,
    has,
    applyStatic,
    applyDocument,
    raceNameFor,
    serverNote,
    serverReason,
  };
})(typeof window !== "undefined" ? window : globalThis);

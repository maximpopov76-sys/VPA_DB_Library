"use strict";

(() => {
  // ---------------------------------------------------------------------
  // State
  // ---------------------------------------------------------------------

  const state = {
    summaryDoc: null,
    raceNames: {},
    summary: {},
    bases: [],
    baseById: new Map(),
    artifacts: [],
    artifactById: new Map(),
    haystacks: new Map(),
    playerHaystacks: new Map(),
    q: "",
    sort: "year",
    dir: "desc",
    year: "all",
    race: "all",
    player: "",
    onlyPlayers: false,
    onlyMatched: false,
    selectedId: null,
    view: "bases",
    viewerReturnFocus: null,
    viewerCache: new Map(),
    import: {
      pollTimer: null,
      lastState: null,
      reportShownKey: null,
      modalOpen: false,
    },
  };

  const collator = new Intl.Collator("ru", { sensitivity: "base" });
  const numberFmt = new Intl.NumberFormat("ru-RU");

  const STATUS = {
    known: { label: "Игроки известны", cls: "status-known" },
    partial: { label: "Частично", cls: "status-partial" },
    race_only: { label: "Только расы", cls: "status-race" },
    empty: { label: "Нет игроков", cls: "status-empty" },
  };

  const ROLE_RU = {
    player: "игрок",
    opponent: "соперник",
    mentioned_player: "упомянут",
    owner: "владелец",
  };

  // ---------------------------------------------------------------------
  // Tiny DOM helpers (text is always inserted as text nodes → no XSS)
  // ---------------------------------------------------------------------

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  function append(node, children) {
    for (const child of children) {
      if (child === null || child === undefined || child === false) continue;
      if (Array.isArray(child)) append(node, child);
      else if (child instanceof Node) node.appendChild(child);
      else node.appendChild(document.createTextNode(String(child)));
    }
  }

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [key, value] of Object.entries(attrs)) {
        if (value === null || value === undefined || value === false) continue;
        if (key === "class") node.className = value;
        else if (key === "dataset") Object.assign(node.dataset, value);
        else if (key === "on") {
          for (const [event, handler] of Object.entries(value)) {
            node.addEventListener(event, handler);
          }
        } else if (key === "text") node.textContent = String(value);
        else if (typeof value === "boolean") {
          if (key in node) node[key] = value;
          else if (value) node.setAttribute(key, "");
        } else if (key === "value") node.value = value;
        else node.setAttribute(key, String(value));
      }
    }
    append(node, children);
    return node;
  }

  function clear(node) {
    node.replaceChildren();
    return node;
  }

  function badge(text, cls) {
    return el("span", { class: "badge" + (cls ? " " + cls : "") }, text);
  }

  function muted(text, cls) {
    return el("span", { class: "muted" + (cls ? " " + cls : "") }, text);
  }

  // ---------------------------------------------------------------------
  // Formatting
  // ---------------------------------------------------------------------

  function fmtNumber(value) {
    if (value === null || value === undefined || Number.isNaN(value)) return "—";
    return numberFmt.format(value);
  }

  function fmtSize(bytes) {
    if (!Number.isFinite(bytes)) return "—";
    if (bytes < 1024) return bytes + " Б";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1).replace(".", ",") + " КБ";
    return (bytes / 1024 / 1024).toFixed(2).replace(".", ",") + " МБ";
  }

  function raceRu(code) {
    const entry = state.raceNames[String(code)];
    return entry ? entry.ru : "Раса " + code;
  }

  function raceEn(code) {
    const entry = state.raceNames[String(code)];
    return entry ? entry.en : "";
  }

  function raceTitle(code) {
    const ru = raceRu(code);
    const en = raceEn(code);
    return en && en !== ru ? `${ru} (${en})` : ru;
  }

  function playerName(player) {
    return player.name || player.rlist_name || "Без имени";
  }

  function statusBadge(status) {
    const info = STATUS[status] || { label: status || "?", cls: "status-empty" };
    return badge(info.label, info.cls);
  }

  function confidenceBadge(confidence) {
    if (!confidence) return muted("—");
    const map = { high: "высокая", medium: "средняя", low: "низкая" };
    return badge(map[confidence] || confidence, "conf-" + confidence);
  }

  function roleRu(role) {
    return ROLE_RU[role] || role;
  }

  function joinList(values, sep = ", ") {
    return (values || []).filter(Boolean).join(sep);
  }

  function debounce(fn, wait) {
    let timer = null;
    return (...args) => {
      clearTimeout(timer);
      timer = setTimeout(() => fn(...args), wait);
    };
  }

  // ---------------------------------------------------------------------
  // Haystacks for client-side search
  // ---------------------------------------------------------------------

  function buildBaseHaystack(base) {
    const parts = [
      base.id,
      base.archive,
      base.title,
      base.game,
      base.host,
      base.date,
      base.year,
      base.status,
    ];
    for (const value of Object.values(base.notes || {})) parts.push(value);
    for (const code of base.race_codes || []) {
      parts.push(raceRu(code), raceEn(code), code);
    }
    for (const player of base.players || []) {
      parts.push(player.name, player.rlist_name, player.race, player.race_en);
      parts.push(...(player.source_names || []));
      parts.push(...(player.aliases || []));
    }
    for (const raceOnly of base.race_only || []) {
      parts.push(raceOnly.name, raceRu(raceOnly.race_code));
    }
    return parts.filter((v) => v !== null && v !== undefined && v !== "").join(" \n ").toLowerCase();
  }

  function buildPlayerHaystack(base) {
    const parts = [];
    for (const player of base.players || []) {
      parts.push(player.name, player.rlist_name, player.race, player.race_en);
      parts.push(...(player.source_names || []));
      parts.push(...(player.aliases || []));
    }
    return parts.filter(Boolean).join(" \n ").toLowerCase();
  }

  // ---------------------------------------------------------------------
  // Loading
  // ---------------------------------------------------------------------

  async function fetchJSON(url) {
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok) {
      let message = "HTTP " + response.status;
      try {
        const payload = await response.json();
        if (payload && payload.error) message = payload.error;
      } catch (_) {
        /* not JSON */
      }
      throw new Error(message);
    }
    return response.json();
  }

  // ---------------------------------------------------------------------
  // INCOME_DB import status / modal
  // ---------------------------------------------------------------------

  function importReportKey(report) {
    if (!report) return "";
    return [report.state || "", report.started_at || "", report.finished_at || "", (report.found || []).join("|"), (report.added || []).length, (report.errors || []).length, (report.skipped || []).length].join("::");
  }

  function showImportBanner(report) {
    const banner = $("#import-banner");
    if (!banner) return;
    clear(banner);
    const found = Array.isArray(report.found) ? report.found : [];
    const title = el("div", { class: "import-banner-title" },
      "Найдены новые базы: ",
      found.length ? found.join(", ") : "…",
      " — добавляю в библиотеку…");
    const stage = report.stage ? `Стадия: ${report.stage}` : "";
    const meta = el("div", { class: "import-banner-meta" },
      stage || "Это может занять немного времени. Каталог уже доступен.");
    banner.classList.toggle("is-error", report.state === "error");
    banner.append(title, meta);
    banner.hidden = false;
  }

  function hideImportBanner() {
    const banner = $("#import-banner");
    if (!banner) return;
    banner.hidden = true;
    banner.classList.remove("is-error");
    clear(banner);
  }

  function closeImportModal() {
    const modal = $("#import-modal");
    if (!modal) return;
    modal.hidden = true;
    state.import.modalOpen = false;
  }

  function openImportModal(report) {
    const modal = $("#import-modal");
    const body = $("#import-modal-body");
    const sub = $("#import-modal-sub");
    const title = $("#import-modal-title");
    if (!modal || !body || !sub || !title) return;
    clear(body);
    const added = Array.isArray(report.added) ? report.added : [];
    const skipped = Array.isArray(report.skipped) ? report.skipped : [];
    const errors = Array.isArray(report.errors) ? report.errors : [];
    const hasProblems = errors.length > 0;
    title.textContent = hasProblems ? "Импорт новых баз: ошибки" : "Импорт новых баз завершён";
    const parts = [];
    if (report.started_at) parts.push("начало: " + String(report.started_at).replace("T", " "));
    if (report.finished_at) parts.push("конец: " + String(report.finished_at).replace("T", " "));
    sub.textContent = parts.join(" · ");
    sub.classList.toggle("error", hasProblems && added.length === 0);

    function section(titleText, count, cls, items, renderItem) {
      const sec = el("section", { class: "import-modal-section" });
      sec.append(el("h3", null, titleText + " ", el("span", { class: "import-pill " + cls }, String(count))));
      if (!items.length) {
        sec.append(el("p", { class: "muted small" }, "Нет."));
      } else {
        const ul = el("ul", { class: "import-modal-list" });
        for (const item of items) ul.append(el("li", null, renderItem(item)));
        sec.append(ul);
      }
      body.append(sec);
    }

    section("Добавлено", added.length, "ok", added, (item) => {
      const bits = [];
      if (item.archive) bits.push(item.archive);
      if (item.source_file) bits.push("из " + item.source_file);
      if (item.players_count !== undefined && item.players_count !== null) bits.push("игроков: " + item.players_count);
      if (item.reports_count !== undefined && item.reports_count !== null) bits.push("отчётов: " + item.reports_count);
      return el("span", null,
        el("strong", null, item.title || item.id || item.stem || item.archive || "?"),
        bits.length ? el("span", { class: "import-kv" }, " — " + bits.join(" · ")) : null);
    });

    section("Пропущено", skipped.length, "warn", skipped, (item) => {
      return el("span", null,
        el("strong", null, item.file || item.archive || "?"),
        item.reason ? el("span", { class: "muted" }, " — " + item.reason) : null);
    });

    section("Ошибки", errors.length, "err", errors, (item) => {
      return el("span", null,
        el("strong", null, item.file || "?"),
        item.error ? el("span", { class: "error" }, " — " + item.error) : null);
    });

    if (report.message) {
      body.append(el("p", { class: "muted small", style: "margin-top:14px;" }, report.message));
    }

    modal.hidden = false;
    state.import.modalOpen = true;
    const closeBtn = $("#import-modal-close");
    if (closeBtn) closeBtn.focus();
  }

  function shouldShowImportReport(report) {
    if (!report) return false;
    const stateName = report.state;
    if (stateName !== "done" && stateName !== "error") return false;
    const added = Array.isArray(report.added) ? report.added : [];
    const skipped = Array.isArray(report.skipped) ? report.skipped : [];
    const errors = Array.isArray(report.errors) ? report.errors : [];
    if (stateName === "done" && added.length === 0 && skipped.length === 0 && errors.length === 0) return false;
    const key = importReportKey(report);
    if (!key) return false;
    const seen = sessionStorage.getItem("vpa_income_report_seen");
    if (seen === key) return false;
    return true;
  }

  function markImportReportSeen(report) {
    const key = importReportKey(report);
    if (key) {
      try { sessionStorage.setItem("vpa_income_report_seen", key); } catch (_) {}
    }
    state.import.reportShownKey = key;
  }

  async function reloadCatalogAfterImport() {
    try {
      const [summaryDoc, bases, artifacts] = await Promise.all([
        fetchJSON("/api/summary"),
        fetchJSON("/api/bases"),
        fetchJSON("/api/reports"),
      ]);
      const prevSelected = state.selectedId;
      state.summaryDoc = summaryDoc;
      state.raceNames = summaryDoc.race_names || {};
      state.summary = summaryDoc.summary || {};
      state.bases = Array.isArray(bases) ? bases : [];
      state.artifacts = Array.isArray(artifacts) ? artifacts : [];
      state.baseById = new Map();
      state.artifactById = new Map();
      state.haystacks = new Map();
      state.playerHaystacks = new Map();
      state.viewerCache = new Map();
      for (const base of state.bases) {
        state.baseById.set(base.id, base);
        state.haystacks.set(base.id, buildBaseHaystack(base));
        state.playerHaystacks.set(base.id, buildPlayerHaystack(base));
      }
      for (const artifact of state.artifacts) {
        state.artifactById.set(artifact.id, artifact);
      }
      buildFilterOptions();
      // restore filter controls values
      $("#q").value = state.q;
      $("#sort").value = state.sort;
      $("#dir").value = state.dir;
      $("#year").value = state.year;
      $("#race").value = state.race;
      $("#player").value = state.player;
      $("#only-players").checked = state.onlyPlayers;
      $("#only-matched").checked = state.onlyMatched;
      if (prevSelected && state.baseById.has(prevSelected)) state.selectedId = prevSelected;
      renderStats();
      renderGeneratedAt();
      renderList();
      renderReports();
      renderDetail();
      $("#tab-bases-count").textContent = String(state.bases.length);
    } catch (error) {
      showToast("Не удалось обновить каталог после импорта: " + error.message);
    }
  }

  async function pollImportStatusOnce() {
    let report;
    try {
      report = await fetchJSON("/api/import-status");
    } catch (error) {
      // don't break UI on polling error
      return;
    }
    const prev = state.import.lastState;
    state.import.lastState = report ? report.state : null;

    if (report.state === "running") {
      showImportBanner(report);
      return;
    }

    if (prev === "running") {
      hideImportBanner();
      await reloadCatalogAfterImport();
      if (shouldShowImportReport(report)) {
        markImportReportSeen(report);
        openImportModal(report);
      } else if (report.state === "error") {
        showToast("Импорт: " + (report.message || "ошибка"));
      }
      return;
    }

    // Page loaded when import already finished.
    if ((report.state === "done" || report.state === "error") && shouldShowImportReport(report)) {
      markImportReportSeen(report);
      openImportModal(report);
    }
  }

  function startImportPolling() {
    if (state.import.pollTimer) return;
    // initial check now
    pollImportStatusOnce().finally(() => {
      // if it was running, continue polling; also poll once more after delay to catch fast completion
      const tick = async () => {
        try {
          const report = await fetchJSON("/api/import-status");
          const prev = state.import.lastState;
          state.import.lastState = report.state;
          if (report.state === "running") {
            showImportBanner(report);
            return;
          }
          if (prev === "running") {
            hideImportBanner();
            await reloadCatalogAfterImport();
            if (shouldShowImportReport(report)) {
              markImportReportSeen(report);
              openImportModal(report);
            } else if (report.state === "error") {
              showToast("Импорт: " + (report.message || "ошибка"));
            }
            // stop polling after terminal state handled
            if (state.import.pollTimer) {
              clearInterval(state.import.pollTimer);
              state.import.pollTimer = null;
            }
            return;
          }
          // idle/done/error without transition: stop polling
          if (state.import.pollTimer) {
            clearInterval(state.import.pollTimer);
            state.import.pollTimer = null;
          }
        } catch (_) {
          // keep polling silently; server may be restarting
        }
      };
      // If initial state was running, poll every 1s.
      if (state.import.lastState === "running") {
        state.import.pollTimer = setInterval(tick, 1000);
      } else {
        // no background import running; nothing to poll
      }
    });
  }

  async function init() {
    bindControls();
    startImportPolling();
    try {
      const [summaryDoc, bases, artifacts] = await Promise.all([
        fetchJSON("/api/summary"),
        fetchJSON("/api/bases"),
        fetchJSON("/api/reports"),
      ]);
      state.summaryDoc = summaryDoc;
      state.raceNames = summaryDoc.race_names || {};
      state.summary = summaryDoc.summary || {};
      state.bases = Array.isArray(bases) ? bases : [];
      state.artifacts = Array.isArray(artifacts) ? artifacts : [];

      for (const base of state.bases) {
        state.baseById.set(base.id, base);
        state.haystacks.set(base.id, buildBaseHaystack(base));
        state.playerHaystacks.set(base.id, buildPlayerHaystack(base));
      }
      for (const artifact of state.artifacts) {
        state.artifactById.set(artifact.id, artifact);
      }

      buildFilterOptions();
      renderStats();
      renderGeneratedAt();
      renderList();
      renderReports();
      $("#tab-bases-count").textContent = String(state.bases.length);
    } catch (error) {
      $("#shown-count").textContent = "Не удалось загрузить данные";
      showToast("Ошибка загрузки: " + error.message);
      $("#base-list").replaceChildren(
        el("div", { class: "empty-state" },
          el("p", null, "Не удалось загрузить данные: " + error.message),
          el("p", { class: "muted small" }, "Проверьте, что сервер запущен и data/bases.json доступен."),
        ),
      );
    }
  }

  // ---------------------------------------------------------------------
  // Summary / filter options
  // ---------------------------------------------------------------------

  function renderStats() {
    const summary = state.summary;
    const items = [
      ["Баз", summary.bases_total ?? state.bases.length],
      ["С игроками", summary.bases_with_players],
      ["Уникальных игроков", summary.unique_players],
      ["Найдено в R-LIST", summary.matched_distinct_players],
      ["Не найдено", summary.unmatched_distinct_players],
      ["Отчётов REPORTS", state.artifacts.length],
    ];
    const root = clear($("#stats"));
    for (const [label, value] of items) {
      if (value === undefined || value === null) continue;
      root.append(
        el("div", { class: "stat" },
          el("span", { class: "stat-value" }, fmtNumber(value)),
          el("span", { class: "stat-label" }, label),
        ),
      );
    }
  }

  function renderGeneratedAt() {
    const parts = [];
    if (state.summaryDoc && state.summaryDoc.generated_at) {
      parts.push("данные от " + String(state.summaryDoc.generated_at).replace("T", " "));
    }
    parts.push(`${state.bases.length} баз`);
    parts.push(`${state.artifacts.length} отчётов REPORTS`);
    $("#generated-at").textContent = parts.join(" · ");
  }

  function buildFilterOptions() {
    const yearCounts = state.summary.years || {};
    const suspectYears = new Set(
      state.bases.filter((base) => base.date_suspect).map((base) => String(base.year)),
    );
    const years = Array.from(
      new Set([
        ...Object.keys(yearCounts).map(Number),
        ...state.bases.map((base) => Number(base.year)),
      ]),
    )
      .filter((year) => Number.isFinite(year))
      .sort((a, b) => b - a);

    const yearSelect = clear($("#year"));
    yearSelect.append(el("option", { value: "all" }, "Все годы"));
    for (const year of years) {
      const count = yearCounts[String(year)] ?? state.bases.filter((b) => b.year === year).length;
      const suspect = suspectYears.has(String(year));
      yearSelect.append(
        el("option", { value: String(year) },
          `${year} · ${count}${suspect ? " · дата под вопросом" : ""}`),
      );
    }

    const raceCodes = Array.from(
      new Set([
        ...Object.keys(state.raceNames).map(Number),
        ...state.bases.flatMap((base) => base.race_codes || []),
      ]),
    )
      .filter((code) => Number.isFinite(code))
      .sort((a, b) => a - b);

    const raceSelect = clear($("#race"));
    raceSelect.append(el("option", { value: "all" }, "Все расы"));
    for (const code of raceCodes) {
      const count = state.bases.filter((base) =>
        (base.race_codes || []).includes(code) ||
        (base.players || []).some((player) => player.race_code === code),
      ).length;
      raceSelect.append(
        el("option", { value: String(code) }, `${raceTitle(code)} · ${count}`),
      );
    }

    const names = new Set();
    for (const base of state.bases) {
      for (const player of base.players || []) {
        if (player.name) names.add(player.name);
        if (player.rlist_name) names.add(player.rlist_name);
        for (const value of player.source_names || []) names.add(value);
        for (const value of player.aliases || []) names.add(value);
      }
    }
    const datalist = clear($("#player-list"));
    for (const name of Array.from(names).sort(collator.compare)) {
      datalist.append(el("option", { value: name }));
    }
  }

  // ---------------------------------------------------------------------
  // Filtering and sorting
  // ---------------------------------------------------------------------

  function filteredBases() {
    const query = state.q.trim().toLowerCase();
    const player = state.player.trim().toLowerCase();
    return state.bases.filter((base) => {
      if (query && !(state.haystacks.get(base.id) || "").includes(query)) return false;
      if (state.year !== "all" && String(base.year) !== state.year) return false;
      if (state.race !== "all") {
        const code = Number(state.race);
        const hasRace =
          (base.race_codes || []).includes(code) ||
          (base.players || []).some((p) => p.race_code === code);
        if (!hasRace) return false;
      }
      if (player && !(state.playerHaystacks.get(base.id) || "").includes(player)) return false;
      if (state.onlyPlayers && !(base.players_count > 0)) return false;
      if (state.onlyMatched && !(base.matched_count > 0)) return false;
      return true;
    });
  }

  function bestRank(base) {
    const ranks = (base.players || [])
      .filter((player) => player.matched && player.best_rank !== null && player.best_rank !== undefined)
      .map((player) => player.best_rank);
    return ranks.length ? Math.min(...ranks) : null;
  }

  function bestRating(base) {
    const ratings = (base.players || [])
      .filter((player) => player.matched && Number.isFinite(player.best_rating))
      .map((player) => player.best_rating);
    return ratings.length ? Math.max(...ratings) : null;
  }

  function sortKey(base, sort) {
    switch (sort) {
      case "year":
        return base.year ?? null;
      case "player": {
        const first = (base.players || [])[0];
        return first ? playerName(first) : null;
      }
      case "race": {
        const codes = Array.from(new Set(base.race_codes || [])).sort((a, b) => a - b);
        return codes.length ? codes.map((code) => String(code).padStart(2, "0") + raceRu(code)).join(", ") : null;
      }
      case "rank":
        return bestRank(base);
      case "title":
        return (base.title || base.archive || base.id || "").toLowerCase();
      case "players":
        return base.players_count || 0;
      default:
        return base.id;
    }
  }

  function compareBases(a, b) {
    if (state.sort === "rank") {
      const rankA = bestRank(a);
      const rankB = bestRank(b);
      if (rankA === null && rankB === null) return collator.compare(a.id, b.id);
      if (rankA === null) return 1;
      if (rankB === null) return -1;
      let cmp = rankA - rankB;
      if (cmp === 0) cmp = (bestRating(b) ?? -1) - (bestRating(a) ?? -1);
      if (cmp === 0) cmp = collator.compare(a.id, b.id);
      return state.dir === "asc" ? cmp : -cmp;
    }

    const keyA = sortKey(a, state.sort);
    const keyB = sortKey(b, state.sort);
    const missingA = keyA === null || keyA === undefined || keyA === "";
    const missingB = keyB === null || keyB === undefined || keyB === "";
    if (missingA && missingB) return collator.compare(a.id, b.id);
    if (missingA) return 1;
    if (missingB) return -1;

    let cmp;
    if (typeof keyA === "number" && typeof keyB === "number") cmp = keyA - keyB;
    else cmp = collator.compare(String(keyA), String(keyB));
    if (cmp === 0) cmp = collator.compare(a.id, b.id);
    return state.dir === "asc" ? cmp : -cmp;
  }

  function sortedFilteredBases() {
    return filteredBases().slice().sort(compareBases);
  }

  // ---------------------------------------------------------------------
  // Base list
  // ---------------------------------------------------------------------

  function playerChip(player) {
    const chip = el("span", {
      class: "chip " + (player.matched ? "matched" : "unmatched"),
      title: player.matched
        ? `R-LIST: ${joinList([player.rlist_name, player.rlist_address])}`
        : "Игрок не найден в R-LIST",
    });
    chip.append(
      el("span", { class: "chip-race race-" + (player.race_code || 0) }, raceRu(player.race_code)),
      el("span", { class: "chip-name" }, playerName(player)),
    );
    if (player.matched) {
      const bits = [];
      if (player.best_rank !== null && player.best_rank !== undefined) bits.push("#" + player.best_rank);
      if (player.best_rating !== null && player.best_rating !== undefined) bits.push(fmtNumber(player.best_rating));
      chip.append(el("span", { class: "chip-rank" }, bits.join(" · ") || "R-LIST"));
    } else {
      chip.append(el("span", { class: "chip-badge" }, "нет в R-LIST"));
    }
    return chip;
  }

  function baseCard(base) {
    const selected = base.id === state.selectedId;
    const card = el("article", {
      class: "base-card" + (selected ? " is-selected" : ""),
      tabindex: "0",
      "aria-label": `База ${base.archive || base.id}: ${base.title || ""}`,
      dataset: { id: base.id },
      on: {
        click: (event) => {
          if (event.target.closest("button, .player-actions-block")) return;
          selectBase(base.id);
        },
        keydown: (event) => {
          // Only the card itself selects the base; keys on nested buttons do not.
          if (event.target !== event.currentTarget) return;
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            selectBase(base.id);
          }
        },
      },
    });

    const dateNode = el("span", { class: "date" + (base.date_suspect ? " suspect" : "") },
      base.date || "дата неизвестна");
    card.append(
      el("header", { class: "card-head" },
        el("div", { class: "card-title" },
          el("h3", null, base.title || base.archive || base.id),
          el("p", { class: "card-sub" },
            el("code", null, base.archive || base.id),
            " · ", dateNode,
            base.year ? el("span", { class: "muted" }, ` (${base.year})`) : null,
            base.date_suspect
              ? badge("дата сомнительна", "badge-warn")
              : null,
          ),
        ),
        statusBadge(base.status),
      ),
    );

    const meta = el("div", { class: "card-meta" });
    if (base.game) meta.append(el("span", null, base.game));
    if (base.host) meta.append(el("span", null, "хост: " + base.host));
    meta.append(el("span", null, `${base.players_count ?? 0} игроков · ${base.matched_count ?? 0} в R-LIST`));
    card.append(meta);

    const players = base.players || [];
    if (!players.length) {
      const chips = el("div", { class: "chips" });
      const races = Array.from(
        new Set((base.race_only || []).map((raceOnly) => raceTitle(raceOnly.race_code))),
      );
      if (races.length) {
        chips.append(el("span", { class: "chip chip-race-only", title: "Указаны только расы, без имён" },
          "только расы: " + races.join(", ")));
      } else {
        chips.append(muted("Игроки не расшифрованы", "small"));
      }
      card.append(chips);
      return card;
    }

    const playerList = el("div", { class: "player-action-list" });
    for (const player of players) {
      playerList.append(
        el("div", { class: "player-action-row" },
          playerChip(player),
          playerActionControls(base, player, { lazy: true }),
        ),
      );
    }
    card.append(playerList);
    return card;
  }

  function renderList() {
    const list = clear($("#base-list"));
    const filtered = sortedFilteredBases();
    const fragment = document.createDocumentFragment();
    for (const base of filtered) fragment.append(baseCard(base));
    list.append(fragment);

    if (!filtered.length) {
      list.append(
        el("div", { class: "empty-state" },
          el("p", null, "Ничего не найдено."),
          el("button", {
            class: "btn ghost", type: "button",
            on: { click: resetFilters },
          }, "Сбросить фильтры"),
        ),
      );
    }

    const withPlayers = filtered.filter((base) => base.players_count > 0).length;
    $("#shown-count").textContent =
      `Показано ${filtered.length} из ${state.bases.length} баз · ${withPlayers} с игроками`;
    renderActiveFilters();

    if (state.selectedId && !filtered.some((base) => base.id === state.selectedId)) {
      state.selectedId = null;
      renderDetail();
    }
  }

  function renderActiveFilters() {
    const active = [];
    if (state.q.trim()) active.push(`поиск: «${state.q.trim()}»`);
    if (state.year !== "all") active.push("год: " + state.year);
    if (state.race !== "all") active.push("раса: " + raceRu(Number(state.race)));
    if (state.player.trim()) active.push("игрок: " + state.player.trim());
    if (state.onlyPlayers) active.push("только с игроками");
    if (state.onlyMatched) active.push("только найденные в R-LIST");
    $("#active-filters").textContent = active.length ? "Активные фильтры: " + active.join(" · ") : "";
  }

  function selectBase(id) {
    state.selectedId = id;
    renderList();
    renderDetail();
  }

  function resetFilters() {
    state.q = "";
    state.year = "all";
    state.race = "all";
    state.player = "";
    state.onlyPlayers = false;
    state.onlyMatched = false;
    $("#q").value = "";
    $("#year").value = "all";
    $("#race").value = "all";
    $("#player").value = "";
    $("#only-players").checked = false;
    $("#only-matched").checked = false;
    renderList();
  }

  // ---------------------------------------------------------------------
  // Base detail
  // ---------------------------------------------------------------------

  function evidenceDetails(player) {
    const evidence = player.evidence || [];
    if (!evidence.length) return null;
    const details = el("details", { class: "evidence" },
      el("summary", null, `Доказательства (${evidence.length})`));
    const list = el("ul", { class: "evidence-list" });
    for (const item of evidence) {
      const sourceBits = [
        item.source_file || item.source,
        item.line !== null && item.line !== undefined ? ":" + item.line : null,
        item.evidence_type ? " · " + item.evidence_type : null,
        item.confidence ? " · " + item.confidence : null,
      ].filter(Boolean).join("");
      list.append(
        el("li", null,
          sourceBits ? el("div", { class: "small muted" }, sourceBits) : null,
          item.fragment ? el("div", { class: "fragment" }, item.fragment) : null,
        ),
      );
    }
    details.append(list);
    return details;
  }

  function playersSection(base) {
    const section = el("section", { class: "detail-section" },
      el("h3", null,
        "Игроки ",
        el("span", { class: "count" },
          `${base.players_count ?? 0} · в R-LIST ${base.matched_count ?? 0}`),
      ),
    );

    const players = base.players || [];
    if (!players.length) {
      section.append(el("p", { class: "muted" }, "Имена игроков не расшифрованы."));

      const raceOnly = base.race_only || [];
      if (raceOnly.length) {
        const list = el("ul", { class: "race-only-list" });
        for (const item of raceOnly) {
          const evidence = item.evidence || {};
          list.append(
            el("li", null,
              badge(raceTitle(item.race_code), "race-badge race-" + (item.race_code || 0)),
              item.name ? el("span", null, " · " + item.name) : null,
              el("span", { class: "muted small" },
                ` · ${item.origin || "?"} · ${item.reason || ""} · уверенность: ${item.confidence || "?"}`),
              evidence.fragment ? el("div", { class: "fragment" }, evidence.fragment) : null,
            ),
          );
        }
        section.append(list);
      }

      const unresolved = base.unresolved_players || [];
      if (unresolved.length) {
        section.append(
          el("p", null,
            muted("Неразобранные ники: "),
            unresolved.map((item) => (typeof item === "string" ? item : item.name || JSON.stringify(item))).join(", ")),
        );
      }
      return section;
    }

    const table = el("table", { class: "players-table" },
      el("thead", null,
        el("tr", null,
          el("th", null, "Раса"),
          el("th", null, "Игрок"),
          el("th", null, "R-LIST: место / рейтинг"),
          el("th", null, "Максимум"),
          el("th", { class: "th-actions" }, "Действия"),
        ),
      ),
    );
    const tbody = el("tbody");
    for (const player of players) {
      const row = el("tr");

      row.append(
        el("td", { class: "cell-race" },
          el("span", { class: "race-dot race-" + (player.race_code || 0) }),
          el("strong", null, player.race || raceRu(player.race_code)),
          el("div", { class: "small muted" },
            joinList([player.race_en || raceEn(player.race_code),
              player.race_code !== null && player.race_code !== undefined ? "#" + player.race_code : null], " · ")),
        ),
      );

      const aliases = el("div", { class: "aliases" });
      for (const alias of player.aliases || []) aliases.append(el("span", { class: "alias" }, alias));

      row.append(
        el("td", { class: "cell-player" },
          el("strong", null, playerName(player)),
          (player.source_names || []).length
            ? el("div", { class: "small muted" }, "источник: " + player.source_names.join(", "))
            : null,
          (player.aliases || []).length ? aliases : null,
          (player.roles || []).length
            ? el("div", { class: "small muted" }, "роль: " + player.roles.map(roleRu).join(", "))
            : null,
          evidenceDetails(player),
        ),
      );

      if (!player.matched) {
        row.append(
          el("td", null,
            badge("нет в R-LIST", "badge-none"),
            player.confidence
              ? el("div", { class: "small muted" }, "уверенность в данных: " + player.confidence)
              : null,
          ),
        );
      } else {
        const best = el("div", { class: "rlist-best" });
        if (player.best_rank !== null && player.best_rank !== undefined) {
          best.append(el("span", { class: "rank" }, "#" + player.best_rank));
        }
        if (player.best_rating !== null && player.best_rating !== undefined) {
          best.append(el("span", { class: "rating" }, fmtNumber(player.best_rating)));
        }
        row.append(
          el("td", null,
            best.childNodes.length ? best : muted("R-LIST"),
            el("div", { class: "small muted" },
              joinList([
                player.best_version !== null && player.best_version !== undefined ? "v" + player.best_version : null,
                player.best_snapshot_date,
              ], " · ")),
            player.rlist_name ? el("div", { class: "small" }, "в списке: " + player.rlist_name) : null,
            player.rlist_address ? el("div", { class: "small muted mono" }, player.rlist_address) : null,
            el("div", { class: "small match-line" },
              "матч: ", confidenceBadge(player.match_confidence),
              player.match_reason ? ` (${player.match_reason})` : ""),
            (player.manual_notes || []).length
              ? el("div", { class: "manual-note small" }, player.manual_notes.join(" "))
              : null,
          ),
        );
      }

      row.append(
        el("td", null,
          player.max_rating !== null && player.max_rating !== undefined
            ? el("div", { class: "rating" }, fmtNumber(player.max_rating))
            : muted("—"),
          player.max_rating_date ? el("div", { class: "small muted" }, player.max_rating_date) : null,
          player.max_rating_rank !== null && player.max_rating_rank !== undefined
            ? el("div", { class: "small muted" },
                "место #" + player.max_rating_rank +
                (player.max_rating_version !== null && player.max_rating_version !== undefined
                  ? ` · v${player.max_rating_version}` : ""))
            : null,
        ),
      );

      row.append(playerActionsCell(base, player));

      tbody.append(row);
    }
    table.append(tbody);
    section.append(el("div", { class: "table-wrap" }, table));

    const unresolved = base.unresolved_players || [];
    if (unresolved.length) {
      section.append(
        el("p", null,
          muted("Неразобранные ники: "),
          unresolved.map((item) => (typeof item === "string" ? item : item.name || JSON.stringify(item))).join(", ")),
      );
    }
    return section;
  }

  // ---------------------------------------------------------------------
  // Player row actions: report / VPA / JC
  // ---------------------------------------------------------------------

  const VPA_DB_RE = /^VPA(\d+)(?:[._].*)?\.DB$/i;

  function dbRaceCode(db) {
    const match = VPA_DB_RE.exec((db && db.name) || "");
    return match ? Number(match[1]) : null;
  }

  function dbsForRace(dbs, raceCode) {
    if (raceCode === null || raceCode === undefined) return [];
    const code = Number(raceCode);
    if (!Number.isInteger(code) || code <= 0) return [];
    const matching = (dbs || []).filter((db) => dbRaceCode(db) === code);
    if (!matching.length) return [];
    const preferred = matching.find((db) => db.default);
    return preferred
      ? [preferred, ...matching.filter((db) => db !== preferred)]
      : matching;
  }

  function apiErrorMessage(payload, status) {
    if (!payload) return "HTTP " + status;
    let message = payload.error || "HTTP " + status;
    if (payload.detail) {
      const detail = String(payload.detail).trim().split("\n").slice(-3).join(" ").slice(0, 300);
      if (detail) message += " · " + detail;
    }
    return message;
  }

  function playerActionControls(base, player, options = {}) {
    // Cards are rendered for every base at once: never fetch the DB list there
    // until the user actually clicks. The detail table can preload eagerly.
    const lazy = options.lazy === true;
    const status = el("div", { class: "player-action-status small", "aria-live": "polite" });
    const report = player.report && player.report.path ? player.report : null;
    const raceCode = player.race_code;
    const hasRace = raceCode !== null && raceCode !== undefined;
    const raceDbName = hasRace ? `VPA${raceCode}.DB` : null;

    // server.py attaches viewer_dbs to every base at startup, so a missing DB
    // can disable the buttons immediately (no /api/viewer/dbs round-trip).
    const preliminaryDbs = Array.isArray(base.viewer_dbs) ? base.viewer_dbs : null;
    const preliminaryDb = preliminaryDbs
      ? dbsForRace(preliminaryDbs, raceCode)[0] || null
      : null;
    const knownMissingDb = preliminaryDbs !== null && preliminaryDb === null;
    const missingDbTitle = raceDbName
      ? `В архиве нет ${raceDbName} для этой расы` +
        (base.viewer_dbs_error ? ` (${base.viewer_dbs_error})` : "")
      : "Раса игрока не определена";

    function initialButtonState(kind) {
      if (!hasRace) return { disabled: true, title: "Раса игрока не определена" };
      if (knownMissingDb) return { disabled: true, title: missingDbTitle };
      if (lazy) {
        return {
          disabled: false,
          title: `Открыть ${preliminaryDb ? preliminaryDb.name : raceDbName} в ` +
            (kind === "vpa" ? "VPA" : "VPA DB Viewer"),
        };
      }
      return { disabled: true, title: "Загрузка списка DB…" };
    }
    const vpaInitial = initialButtonState("vpa");
    const jcInitial = initialButtonState("viewer");

    const reportButton = el("button", {
      class: "btn action-btn", type: "button",
      disabled: !report,
      title: report ? "Открыть отчёт игрока" : "Отчёт игрока не найден в архиве",
    }, "ОТЧЕТ");
    if (report) {
      reportButton.addEventListener("click", () =>
        openReport(report.path, "Отчёт: " + playerName(player)));
    }

    const vpaButton = el("button", {
      class: "btn action-btn", type: "button",
      disabled: vpaInitial.disabled,
      title: vpaInitial.title,
    }, "👁 VPA");
    const jcButton = el("button", {
      class: "btn action-btn", type: "button",
      disabled: jcInitial.disabled,
      title: jcInitial.title,
    }, "👁 JC");

    const actions = { availability: {}, dbs: [], ready: false };

    function refreshButtons() {
      const db = dbsForRace(actions.dbs, raceCode)[0] || null;
      if (!actions.ready) return;

      let blockedTitle = null;
      if (!raceDbName) blockedTitle = "Раса игрока не определена";
      else if (!db) {
        blockedTitle = actions.availability.dbs_error ||
          `В архиве нет ${raceDbName} для этой расы`;
      }

      if (blockedTitle) {
        vpaButton.disabled = true;
        jcButton.disabled = true;
        vpaButton.title = blockedTitle;
        jcButton.title = blockedTitle;
        return;
      }

      const vpaBlocked = actions.availability.vpa_available === false;
      const jcBlocked = actions.availability.viewer_available === false;
      vpaButton.disabled = vpaBlocked;
      jcButton.disabled = jcBlocked;
      vpaButton.title = vpaBlocked
        ? (actions.availability.vpa_error || "VPA недоступна")
        : `Открыть ${db.name} в VPA`;
      jcButton.title = jcBlocked
        ? (actions.availability.viewer_error || "Просмотрщик недоступен")
        : `Открыть ${db.name} в VPA DB Viewer`;
    }

    if (!lazy) {
      // Never block the table render on the DB list: update the buttons later.
      ensureViewerDbs(base.id).then((result) => {
        actions.ready = true;
        if (result.error) {
          vpaButton.title = jcButton.title = "Не удалось получить список DB: " + result.error;
          return;
        }
        const data = result.data || {};
        actions.availability = data;
        actions.dbs = Array.isArray(data.dbs) ? data.dbs : [];
        refreshButtons();
      });
    }

    async function launch(kind, button) {
      const isVpa = kind === "vpa";
      const result = await ensureViewerDbs(base.id);
      if (result.error) {
        clear(status).append(
          el("span", { class: "error" }, "Не удалось получить список DB: " + result.error));
        return;
      }

      const data = result.data || {};
      actions.ready = true;
      actions.availability = data;
      actions.dbs = Array.isArray(data.dbs) ? data.dbs : [];
      refreshButtons();

      const unavailable = isVpa
        ? data.vpa_available === false
        : data.viewer_available === false;
      if (unavailable) {
        clear(status).append(
          el("span", { class: "error" },
            isVpa
              ? (data.vpa_error || "VPA недоступна")
              : (data.viewer_error || "Просмотрщик недоступен")));
        return;
      }

      const db = dbsForRace(actions.dbs, raceCode)[0];
      if (!db) {
        clear(status).append(
          el("span", { class: "error" },
            raceDbName
              ? `В архиве нет ${raceDbName} для этой расы`
              : "Раса игрока не определена"));
        return;
      }

      button.disabled = true;
      clear(status).append(
        el("span", { class: "muted" }, isVpa ? "Запускаю VPA…" : "Запускаю просмотрщик…"));
      try {
        const response = await fetch(isVpa ? "/api/vpa/open" : "/api/viewer/open", {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ id: base.id, db: db.path }),
        });
        const payload = await response.json().catch(() => null);
        if (!response.ok) throw new Error(apiErrorMessage(payload, response.status));
        clear(status).append(
          el("span", { class: "viewer-ok" },
            isVpa
              ? `VPA запущен · PID ${payload.pid} · DB ${payload.db_name || db.name} · раса ${payload.race}`
              : `VPA DB Viewer запущен · PID ${payload.pid} · DB ${payload.db_name || db.name}`));
      } catch (error) {
        clear(status).append(
          el("span", { class: "error" },
            (isVpa ? "VPA: " : "Viewer: ") + error.message));
      } finally {
        refreshButtons();
      }
    }

    vpaButton.addEventListener("click", () => launch("vpa", vpaButton));
    jcButton.addEventListener("click", () => launch("viewer", jcButton));

    const block = el("div", { class: "player-actions-block" },
      el("div", { class: "player-actions" }, reportButton, vpaButton, jcButton),
      status,
    );
    // These controls live inside a clickable card: never select the card.
    for (const type of ["click", "keydown", "keyup"]) {
      block.addEventListener(type, (event) => event.stopPropagation());
    }
    return block;
  }

  function playerActionsCell(base, player) {
    return el("td", { class: "cell-actions" }, playerActionControls(base, player));
  }

  function baseNotesSection(base) {
    const notes = base.notes || {};
    const entries = [
      ["FILES.BBS", notes.files_bbs],
      ["DESCRIPT.ION", notes.descript_ion],
      ["Сводка", notes.summary],
    ].filter(([, value]) => value);
    const section = el("section", { class: "detail-section" }, el("h3", null, "Заметки"));
    if (!entries.length) {
      section.append(el("p", { class: "muted" }, "Заметок нет."));
      return section;
    }
    for (const [label, value] of entries) {
      section.append(
        el("div", { class: "note" },
          el("div", { class: "note-label" }, label),
          el("pre", { class: "note-text" }, value),
        ),
      );
    }
    return section;
  }

  // ---------------------------------------------------------------------
  // Java VPA DB viewer
  // ---------------------------------------------------------------------

  function ensureViewerDbs(id) {
    if (!state.viewerCache.has(id)) {
      state.viewerCache.set(
        id,
        fetchJSON("/api/viewer/dbs?id=" + encodeURIComponent(id))
          .then((data) => ({ data }))
          .catch((error) => ({ error: error.message })),
      );
    }
    return state.viewerCache.get(id);
  }

  function viewerSection(base) {
    const controls = el("div", { class: "viewer-controls" },
      muted("Загрузка списка DB…", "small"));
    const section = el("section", { class: "detail-section viewer-section" },
      el("h3", null, "Просмотр базы"),
      controls,
    );
    ensureViewerDbs(base.id).then((result) => {
      if (state.selectedId !== base.id) return;
      renderViewerControls(controls, base, result);
    });
    return section;
  }

  function retryViewerDbs(base, controls) {
    state.viewerCache.delete(base.id);
    clear(controls).append(muted("Загрузка списка DB…", "small"));
    ensureViewerDbs(base.id).then((result) => {
      if (state.selectedId !== base.id) return;
      renderViewerControls(controls, base, result);
    });
  }

  function renderViewerControls(container, base, result) {
    clear(container);
    if (result.error) {
      container.append(
        el("p", { class: "error small" }, "Не удалось получить список DB: " + result.error),
        el("button", {
          class: "btn small ghost", type: "button",
          on: { click: () => retryViewerDbs(base, container) },
        }, "Повторить"),
      );
      return;
    }

    const data = result.data || {};
    const dbs = Array.isArray(data.dbs) ? data.dbs : [];
    if (!dbs.length) {
      container.append(
        el("div", { class: "viewer-row" },
          el("button", {
            class: "btn viewer-btn", type: "button", disabled: true,
            title: "В архиве нет VPA DB",
          }, "Просмотреть базу (VPA DB Viewer)"),
          el("button", {
            class: "btn viewer-btn", type: "button", disabled: true,
            title: "В архиве нет VPA DB",
          }, "Просмотреть базу (VPA)"),
          muted(data.dbs_error || "В архиве нет VPA DB", "small"),
        ),
      );
      return;
    }

    let select = null;
    if (dbs.length > 1) {
      select = el("select", {
        class: "viewer-db-select",
        "aria-label": "Выбор DB для просмотра",
      });
      for (const db of dbs) {
        select.append(el("option", { value: db.path },
          `${db.name} (${db.size_human || fmtSize(db.size)})${db.default ? " · по умолчанию" : ""}`));
      }
      const preferred = dbs.find((db) => db.default) || dbs[0];
      select.value = preferred.path;
    }

    const selectedDb = () => (select ? select.value : dbs[0].path);
    const javaStatus = el("div", { class: "viewer-status small", "aria-live": "polite" });
    const vpaStatus = el("div", { class: "viewer-status small", "aria-live": "polite" });

    const javaButton = el("button", {
      class: "btn viewer-btn", type: "button",
      title: "Открыть VPA DB в локальном Java-просмотрщике",
    }, "Просмотреть базу (VPA DB Viewer)");
    javaButton.addEventListener("click", () =>
      openViewer(base.id, selectedDb(), javaButton, javaStatus));

    const vpaButton = el("button", {
      class: "btn viewer-btn", type: "button",
      title: "Открыть базу в настоящем VPA (клиент VGA Planets)",
    }, "Просмотреть базу (VPA)");
    vpaButton.addEventListener("click", () =>
      openVpa(base.id, selectedDb(), vpaButton, vpaStatus));

    container.append(
      el("div", { class: "viewer-row" },
        select,
        el("div", { class: "viewer-btn-group" }, javaButton, vpaButton),
        el("span", { class: "muted small" },
          dbs.length === 1
            ? `${dbs[0].name} (${dbs[0].size_human || fmtSize(dbs[0].size)})`
            : `${dbs.length} DB в архиве`),
      ),
      javaStatus,
      vpaStatus,
    );

    if (data.viewer_available === false) {
      javaButton.disabled = true;
      javaButton.title = data.viewer_error || "Просмотрщик недоступен";
      javaStatus.append(el("span", { class: "muted" }, data.viewer_error || "Просмотрщик недоступен"));
    }
    if (data.vpa_available === false) {
      vpaButton.disabled = true;
      vpaButton.title = data.vpa_error || "VPA недоступна";
      vpaStatus.append(el("span", { class: "muted" }, data.vpa_error || "VPA недоступна"));
    }
  }

  async function openViewer(baseId, dbPath, button, status) {
    button.disabled = true;
    clear(status).append(el("span", { class: "muted" }, "Запускаю просмотрщик…"));
    try {
      const response = await fetch("/api/viewer/open", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ id: baseId, db: dbPath }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error((payload && payload.error) || "HTTP " + response.status);
      }
      const statusNode = clear(status);
      append(statusNode, [
        el("span", { class: "viewer-ok" },
          `VPA DB Viewer запущен · PID ${payload.pid} · DB ${payload.db_name || dbPath.split("/").pop()}`),
        payload.log ? el("div", { class: "muted mono tiny" }, "лог: " + payload.log) : null,
      ]);
    } catch (error) {
      clear(status).append(
        el("span", { class: "error" }, "Не удалось запустить просмотрщик: " + error.message),
      );
    } finally {
      button.disabled = false;
    }
  }

  async function openVpa(baseId, dbPath, button, status) {
    button.disabled = true;
    clear(status).append(el("span", { class: "muted" }, "Запускаю VPA…"));
    try {
      const response = await fetch("/api/vpa/open", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ id: baseId, db: dbPath }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error((payload && payload.error) || "HTTP " + response.status);
      }
      const statusNode = clear(status);
      append(statusNode, [
        el("span", { class: "viewer-ok" },
          `VPA запущен · PID ${payload.pid} · DB ${payload.db_name || dbPath.split("/").pop()} · раса ${payload.race}`),
        payload.log ? el("div", { class: "muted mono tiny" }, "лог: " + payload.log) : null,
      ]);
    } catch (error) {
      clear(status).append(
        el("span", { class: "error" }, "Не удалось запустить VPA: " + error.message),
      );
    } finally {
      button.disabled = false;
    }
  }

  function externalReportCard(external) {
    const artifact = state.artifactById.get(external.id);
    const card = el("div", { class: "external-report" });
    card.append(
      el("div", { class: "external-head" },
        el("strong", null, external.title || external.id),
        el("code", { class: "small" }, external.id),
        external.kind ? badge(external.kind) : null,
        external.damaged ? badge("повреждён", "badge-warn") : null,
        external.confidence ? confidenceBadge(external.confidence) : null,
      ),
    );
    if (external.evidence) card.append(el("p", { class: "small muted" }, external.evidence));

    const paths = external.utf8_paths || [];
    if (paths.length) {
      const actions = el("div", { class: "report-actions" });
      for (const path of paths) {
        actions.append(
          el("button", {
            class: "btn small ghost", type: "button",
            on: { click: () => openReport(path, path.split("/").pop()) },
          }, "Открыть " + path.split("/").pop()),
        );
      }
      card.append(actions);
    }
    if (external.utf8_zip) {
      card.append(el("p", { class: "small muted" }, "UTF-8 архив: ", el("code", null, external.utf8_zip)));
    }
    if (!paths.length) {
      card.append(
        el("p", { class: "small muted" },
          external.damaged
            ? "Архив повреждён, UTF-8 файлы не извлечены."
            : "UTF-8 текст недоступен."),
      );
      if (artifact) {
        if ((artifact.notes || []).length) {
          const notes = el("ul", { class: "notes small" });
          for (const note of artifact.notes) notes.append(el("li", null, note));
          card.append(notes);
        }
        if (artifact.members) {
          card.append(el("p", { class: "small muted" }, `Файлов внутри архива: ${artifact.members}`));
        }
        if (artifact.summary) card.append(el("p", { class: "small" }, artifact.summary));
      }
    }
    return card;
  }

  function baseReportsSection(base) {
    const section = el("section", { class: "detail-section" }, el("h3", null, "Отчёты"));
    const reports = base.reports || [];
    const external = base.external_reports || [];
    if (!reports.length && !external.length) {
      section.append(el("p", { class: "muted" }, "Отчётов для этой базы нет."));
      return section;
    }

    if (reports.length) {
      section.append(el("h4", null, `Внутренние (из .7z) · ${reports.length}`));
      const list = el("ul", { class: "report-items" });
      for (const report of reports) {
        list.append(
          el("li", null,
            el("div", { class: "report-item-main" },
              el("strong", null, report.title || report.id),
              el("div", { class: "small muted mono" }, report.path),
              el("div", { class: "small muted" },
                joinList([
                  report.lines !== null && report.lines !== undefined ? report.lines + " строк" : null,
                  report.size !== null && report.size !== undefined ? fmtSize(report.size) : null,
                ], " · ")),
            ),
            el("button", {
              class: "btn small", type: "button",
              on: { click: () => openReport(report.path, report.title || report.id) },
            }, "Открыть отчёт"),
          ),
        );
      }
      section.append(list);
    }

    if (external.length) {
      section.append(el("h4", null, `Связанные REPORTS · ${external.length}`));
      for (const item of external) section.append(externalReportCard(item));
    }
    return section;
  }

  function renderDetail() {
    const root = $("#detail");
    const layout = root.closest(".layout");
    const base = state.selectedId ? state.baseById.get(state.selectedId) : null;
    clear(root);

    if (!base) {
      root.classList.remove("is-open");
      if (layout) layout.classList.remove("has-detail");
      root.append(
        el("div", { class: "detail-empty" },
          "Выберите базу в списке, чтобы увидеть игроков, R-LIST-матчи и отчёты."),
      );
      return;
    }

    root.classList.add("is-open");
    if (layout) layout.classList.add("has-detail");
    root.append(
      el("header", { class: "detail-head" },
        el("div", null,
          el("div", { class: "detail-kicker" },
            el("code", null, base.archive || base.id), " · ", base.id),
          el("h2", null, base.title || base.archive || base.id),
          el("div", { class: "badges" },
            statusBadge(base.status),
            base.date_suspect ? badge("дата сомнительна", "badge-warn") : null,
            base.has_players ? badge("есть игроки", "badge-soft") : null,
          ),
        ),
        el("button", {
          class: "btn ghost detail-close", type: "button",
          "aria-label": "Закрыть карточку базы",
          on: { click: () => selectBase(null) },
        }, "Закрыть"),
      ),
    );

    const meta = el("dl", { class: "meta-grid" });
    const metaRows = [
      ["Дата", (base.date || "?") + (base.year ? ` (${base.year})` : "") + (base.date_suspect ? " · дата сомнительна" : "")],
      ["Размер архива", fmtSize(base.archive_size)],
      ["Игра", base.game || "—"],
      ["Хост", base.host || "—"],
      ["Источник даты", base.date_source || "—"],
      ["SHA-256", base.sha256 || "—", "sha"],
    ];
    for (const [label, value, cls] of metaRows) {
      meta.append(
        el("div", { class: "meta-item" },
          el("dt", null, label),
          el("dd", { class: cls || null }, value),
        ),
      );
    }
    root.append(meta);
    root.append(viewerSection(base));
    root.append(baseNotesSection(base));
    root.append(playersSection(base));
    root.append(baseReportsSection(base));
  }

  // ---------------------------------------------------------------------
  // Reports tab
  // ---------------------------------------------------------------------

  function artifactPlayersTable(players) {
    const table = el("table", { class: "players-table artifact-players" },
      el("thead", null,
        el("tr", null,
          el("th", null, "Раса"),
          el("th", null, "Игрок"),
          el("th", null, "Адрес"),
          el("th", null, "Планеты"),
          el("th", null, "Рейтинг / MI"),
        ),
      ),
    );
    const tbody = el("tbody");
    for (const player of players) {
      let rating = "—";
      if (player.rating_new !== null && player.rating_new !== undefined) {
        rating = player.rating_old !== null && player.rating_old !== undefined
          ? `${player.rating_old} → ${player.rating_new}`
          : String(player.rating_new);
      } else if (player.rating_old !== null && player.rating_old !== undefined) {
        rating = String(player.rating_old);
      } else if (player.rating !== null && player.rating !== undefined) {
        rating = String(player.rating);
      }
      tbody.append(
        el("tr", null,
          el("td", null, player.race || "—"),
          el("td", null, player.name || "—"),
          el("td", { class: "mono small" }, player.address || "—"),
          el("td", null, player.planets !== null && player.planets !== undefined ? String(player.planets) : "—"),
          el("td", null,
            rating,
            player.mi_score !== null && player.mi_score !== undefined
              ? el("div", { class: "small muted" }, "MI: " + player.mi_score)
              : null,
          ),
        ),
      );
    }
    table.append(tbody);
    return el("div", { class: "table-wrap" }, table);
  }

  function isOrphanArtifact(artifact) {
    return !(artifact.matches || []).some((match) => match && match.archive);
  }

  function famehallBlock(artifact) {
    const result = el("div", { class: "famehall-result", hidden: true });
    const button = el("button", {
      class: "btn small ghost famehall-btn", type: "button",
      title: "Найти партию этой игры в R-LIST HISTORY и FAMEHALL",
    }, "Показать игру из FAMEHALL");
    const block = el("div", { class: "famehall-block" }, button, result);
    let loaded = false;

    button.addEventListener("click", async () => {
      if (loaded) {
        result.hidden = !result.hidden;
        button.textContent = result.hidden
          ? "Показать игру из FAMEHALL"
          : "Скрыть игру из FAMEHALL";
        return;
      }
      button.disabled = true;
      result.hidden = false;
      clear(result).append(el("p", { class: "muted small" }, "Ищу игру в HISTORY/FAMEHALL…"));
      try {
        const response = await fetch(
          "/api/rlist-game?id=" + encodeURIComponent(artifact.id),
          { headers: { Accept: "application/json" } });
        const payload = await response.json().catch(() => null);
        if (!response.ok) {
          throw new Error((payload && payload.error) || "HTTP " + response.status);
        }
        renderFamehallResult(result, payload);
        loaded = true;
        button.textContent = "Скрыть игру из FAMEHALL";
      } catch (error) {
        clear(result).append(
          el("p", { class: "error small" },
            "Не удалось загрузить игру из FAMEHALL: " + error.message));
      } finally {
        button.disabled = false;
      }
    });
    return block;
  }

  function renderFamehallResult(container, payload) {
    clear(container);
    container.append(
      el("div", { class: "famehall-meta small muted" },
        `R-LIST срез v${payload.snapshot_version ?? "?"} · ${payload.snapshot_date || "?"}` +
        (payload.note ? " · " + payload.note : "")),
    );
    const matches = payload.game_matches || [];
    if (!matches.length) {
      container.append(
        el("p", { class: "muted small" }, "В HISTORY/FAMEHALL игра не найдена."));
      return;
    }
    for (const match of matches) container.append(famehallMatch(match));
  }

  function famehallMatch(match) {
    const date = match.finished_date_iso || match.finished_date || "дата ?";
    const box = el("div", { class: "famehall-match" },
      el("div", { class: "famehall-head" },
        el("strong", null, `${match.game_id || "?"} · GM ${match.game_master || "?"}`),
        el("span", { class: "muted small" },
          ` · ${date} · ср. рейтинг ${fmtNumber(match.avg_rating)} · score ${match.score}`),
        confidenceBadge(match.confidence),
      ),
    );
    if ((match.match_reasons || []).length) {
      const reasons = el("ul", { class: "famehall-reasons small muted" });
      for (const reason of match.match_reasons) reasons.append(el("li", null, reason));
      box.append(reasons);
    }
    box.append(famehallPlayersTable(match.players || []));
    const context = match.famehall_last_game_players || [];
    if (context.length) {
      const month = date.length >= 7 ? date.slice(0, 7) : "дату партии";
      const details = el("details", { class: "famehall-context small" },
        el("summary", null, `FAMEHALL на ${month} · ${context.length}`));
      const list = el("ul", { class: "notes" });
      for (const row of context) {
        list.append(el("li", null,
          `#${row.rank} ${row.name} · ${fmtNumber(row.rating)} · ${row.games} игр · ` +
          `последняя ${row.last_game || "?"}`));
      }
      details.append(list);
      box.append(details);
    }
    return box;
  }

  function famehallPlayersTable(players) {
    if (!players.length) {
      return el("p", { class: "muted small" }, "Участники партии в HISTORY не указаны.");
    }
    const table = el("table", { class: "players-table famehall-players" },
      el("thead", null,
        el("tr", null,
          el("th", null, "№"),
          el("th", null, "Игрок"),
          el("th", null, "Рейтинг до"),
          el("th", null, "Партия"),
          el("th", null, "После"),
          el("th", null, "FAMEHALL: место / рейтинг / партий / последняя"),
        ),
      ),
    );
    const tbody = el("tbody");
    for (const player of players) {
      const famehall = player.famehall;
      tbody.append(
        el("tr", null,
          el("td", null, String(player.order)),
          el("td", null, player.name),
          el("td", { class: "rating" }, fmtNumber(player.old_rating)),
          el("td", { class: "rating" }, fmtNumber(player.game_rating)),
          el("td", { class: "rating" }, fmtNumber(player.new_rating)),
          el("td", { class: famehall ? "small" : "small muted" },
            famehall
              ? `#${famehall.rank} · ${fmtNumber(famehall.rating)} · ${famehall.games} · ${famehall.last_game || "?"}`
              : "—"),
        ),
      );
    }
    table.append(tbody);
    return el("div", { class: "table-wrap" }, table);
  }

  function artifactCard(artifact) {
    const card = el("article", { class: "artifact-card" });
    card.append(
      el("header", { class: "artifact-head" },
        el("div", null,
          el("h3", null, artifact.title || artifact.id),
          el("div", { class: "small muted" },
            el("code", null, artifact.id),
            artifact.kind ? " · " + artifact.kind : "",
          ),
        ),
        el("div", { class: "badges" },
          artifact.damaged ? badge("повреждён", "badge-warn") : null,
          artifact.confidence ? confidenceBadge(artifact.confidence) : null,
        ),
      ),
    );

    const metaRows = [];
    if (artifact.game) metaRows.push(["Игра", artifact.game]);
    if (artifact.host) metaRows.push(["Хост", artifact.host]);
    if (artifact.date) metaRows.push(["Дата", artifact.date]);
    if (artifact.author) metaRows.push(["Автор", artifact.author]);
    if (artifact.encoding) metaRows.push(["Кодировка", artifact.encoding]);
    if (metaRows.length) {
      const meta = el("dl", { class: "meta-grid compact" });
      for (const [label, value] of metaRows) {
        meta.append(el("div", { class: "meta-item" }, el("dt", null, label), el("dd", null, value)));
      }
      card.append(meta);
    }

    if (artifact.summary) card.append(el("p", { class: "summary" }, artifact.summary));

    if (isOrphanArtifact(artifact)) card.append(famehallBlock(artifact));

    if ((artifact.players || []).length) {
      card.append(el("h4", null, `Игроки · ${artifact.players.length}`));
      card.append(artifactPlayersTable(artifact.players));
    }

    if ((artifact.matches || []).length) {
      card.append(el("h4", null, "Связь с базами"));
      const list = el("ul", { class: "match-list" });
      for (const match of artifact.matches) {
        list.append(
          el("li", null,
            match.archive ? el("code", null, match.archive) : muted("без базы"),
            match.confidence ? badge(match.confidence) : null,
            match.evidence ? el("div", { class: "small muted" }, match.evidence) : null,
          ),
        );
      }
      card.append(list);
    }

    const paths = artifact.utf8_paths || [];
    if (paths.length) {
      card.append(el("h4", null, `UTF-8 файлы · ${paths.length}`));
      const actions = el("div", { class: "report-actions" });
      for (const path of paths) {
        actions.append(
          el("button", {
            class: "btn small ghost", type: "button",
            on: { click: () => openReport(path, path.split("/").pop()) },
          }, path.split("/").pop()),
        );
      }
      card.append(actions);
    }
    if (artifact.utf8_zip) {
      card.append(el("p", { class: "small muted" }, "UTF-8 архив: ", el("code", null, artifact.utf8_zip)));
    }
    if (!paths.length) {
      card.append(
        el("p", { class: "muted small" },
          artifact.damaged
            ? "Архив повреждён: UTF-8 текст не извлечён."
            : "UTF-8 текст недоступен."),
      );
    }
    if ((artifact.notes || []).length) {
      const notes = el("ul", { class: "notes small" });
      for (const note of artifact.notes) notes.append(el("li", null, note));
      card.append(notes);
    }
    if (artifact.source_path) {
      card.append(el("p", { class: "small muted" }, "Исходник: ", el("code", null, artifact.source_path)));
    }
    return card;
  }

  function renderReports() {
    const root = clear($("#report-list"));
    $("#reports-meta").textContent =
      `${state.artifacts.length} артефактов REPORTS · UTF-8 копии в reports/external`;
    $("#tab-reports-count").textContent = String(state.artifacts.length);
    if (!state.artifacts.length) {
      root.append(el("p", { class: "muted" }, "Отчётов нет."));
      return;
    }
    for (const artifact of state.artifacts) root.append(artifactCard(artifact));
  }

  // ---------------------------------------------------------------------
  // Report viewer
  // ---------------------------------------------------------------------

  function applyWrap() {
    const pre = $("#viewer-body pre");
    if (pre) pre.classList.toggle("wrap", $("#wrap-toggle").checked);
  }

  async function openReport(path, title) {
    state.viewerReturnFocus = document.activeElement;
    $("#viewer-title").textContent = title || "Отчёт";
    $("#viewer-path").textContent = path;
    $("#viewer").hidden = false;
    $("#viewer-close").focus();
    const body = clear($("#viewer-body"));
    body.append(el("p", { class: "muted" }, "Загрузка отчёта…"));

    try {
      const response = await fetch("/api/report?path=" + encodeURIComponent(path), {
        headers: { Accept: "text/plain" },
      });
      if (!response.ok) {
        let message = "HTTP " + response.status;
        try {
          const payload = await response.json();
          if (payload && payload.error) message = payload.error;
        } catch (_) {
          /* not JSON */
        }
        throw new Error(message);
      }
      const text = await response.text();
      clear(body).append(el("pre", { class: "report-pre" }, text));
      applyWrap();
      body.scrollTop = 0;
    } catch (error) {
      clear(body).append(
        el("p", { class: "error" }, "Не удалось открыть отчёт: " + error.message),
      );
    }
  }

  function closeViewer() {
    if ($("#viewer").hidden) return;
    $("#viewer").hidden = true;
    clear($("#viewer-body"));
    if (state.viewerReturnFocus && typeof state.viewerReturnFocus.focus === "function") {
      state.viewerReturnFocus.focus();
    }
    state.viewerReturnFocus = null;
  }

  // ---------------------------------------------------------------------
  // Controls
  // ---------------------------------------------------------------------

  function defaultDir(sort) {
    if (sort === "year" || sort === "players") return "desc";
    if (sort === "rank") return "asc";
    return "asc";
  }

  function switchView(view) {
    state.view = view;
    for (const tab of $$(".tab")) {
      const active = tab.dataset.view === view;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-pressed", active ? "true" : "false");
    }
    $("#view-bases").hidden = view !== "bases";
    $("#view-reports").hidden = view !== "reports";
  }

  function bindControls() {
    $("#q").addEventListener("input", debounce((event) => {
      state.q = event.target.value;
      renderList();
    }, 120));

    $("#sort").addEventListener("change", (event) => {
      state.sort = event.target.value;
      state.dir = defaultDir(state.sort);
      $("#dir").value = state.dir;
      renderList();
    });

    $("#dir").addEventListener("change", (event) => {
      state.dir = event.target.value;
      renderList();
    });

    $("#year").addEventListener("change", (event) => {
      state.year = event.target.value;
      renderList();
    });

    $("#race").addEventListener("change", (event) => {
      state.race = event.target.value;
      renderList();
    });

    $("#player").addEventListener("input", debounce((event) => {
      state.player = event.target.value;
      renderList();
    }, 120));

    $("#only-players").addEventListener("change", (event) => {
      state.onlyPlayers = event.target.checked;
      renderList();
    });

    $("#only-matched").addEventListener("change", (event) => {
      state.onlyMatched = event.target.checked;
      renderList();
    });

    $("#reset").addEventListener("click", resetFilters);

    for (const tab of $$(".tab")) {
      tab.addEventListener("click", () => switchView(tab.dataset.view));
    }

    $("#viewer-close").addEventListener("click", closeViewer);
    $("[data-close-viewer]").addEventListener("click", closeViewer);
    $("#wrap-toggle").addEventListener("change", applyWrap);

    const importClose = $("#import-modal-close");
    if (importClose) importClose.addEventListener("click", closeImportModal);
    const importBackdrop = $("[data-close-import]");
    if (importBackdrop) importBackdrop.addEventListener("click", closeImportModal);

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if (state.import && state.import.modalOpen) {
          closeImportModal();
          return;
        }
        closeViewer();
      }
    });
  }

  // ---------------------------------------------------------------------
  // Toast
  // ---------------------------------------------------------------------

  let toastTimer = null;

  function showToast(message) {
    const toast = $("#toast");
    toast.textContent = message;
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toast.hidden = true;
    }, 6000);
  }

  init();
})();

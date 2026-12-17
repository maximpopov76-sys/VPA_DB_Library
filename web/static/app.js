"use strict";

(() => {
  // ---------------------------------------------------------------------
  // State
  // ---------------------------------------------------------------------

  const state = {
    lang: (window.VPAI18N && window.VPAI18N.lang) || "ru",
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
    viewer: {
      path: null,
      titleFactory: null,
      bodyState: { kind: "empty" },
    },
    import: {
      pollTimer: null,
      lastState: null,
      reportShownKey: null,
      modalOpen: false,
      bannerReport: null,
      modalReport: null,
    },
  };

  const I18N = window.VPAI18N;
  const t = (key, params) => I18N.t(key, params);

  let collator = new Intl.Collator(I18N.locale(), { sensitivity: "base" });
  let numberFmt = new Intl.NumberFormat(I18N.locale());
  let sizeFmt1 = new Intl.NumberFormat(I18N.locale(), { maximumFractionDigits: 1 });
  let sizeFmt2 = new Intl.NumberFormat(I18N.locale(), { maximumFractionDigits: 2 });

  function refreshFormatters() {
    collator = new Intl.Collator(I18N.locale(), { sensitivity: "base" });
    numberFmt = new Intl.NumberFormat(I18N.locale());
    sizeFmt1 = new Intl.NumberFormat(I18N.locale(), { maximumFractionDigits: 1 });
    sizeFmt2 = new Intl.NumberFormat(I18N.locale(), { maximumFractionDigits: 2 });
  }

  const STATUS_CLASS = {
    known: "status-known",
    partial: "status-partial",
    race_only: "status-race",
    empty: "status-empty",
  };

  function statusInfo(status) {
    const key = "status." + status;
    return {
      label: I18N.has(key) ? t(key) : (status || "?"),
      cls: STATUS_CLASS[status] || "status-empty",
    };
  }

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
    if (bytes < 1024) return fmtNumber(bytes) + " " + t("unit.bytes");
    if (bytes < 1024 * 1024) return sizeFmt1.format(bytes / 1024) + " " + t("unit.kb");
    return sizeFmt2.format(bytes / 1024 / 1024) + " " + t("unit.mb");
  }

  function raceEntry(code) {
    return state.raceNames[String(code)] || null;
  }

  function raceRu(code) {
    const entry = raceEntry(code);
    return entry ? entry.ru : "";
  }

  function raceEn(code) {
    const entry = raceEntry(code);
    return entry ? entry.en : "";
  }

  function raceName(code) {
    return I18N.raceNameFor(state.lang, code, state.raceNames);
  }

  function raceTitle(code) {
    const primary = raceName(code);
    const en = raceEn(code);
    if (state.lang === "ru" && en && en !== primary) return `${primary} (${en})`;
    return primary;
  }

  function playerName(player) {
    return player.name || player.rlist_name || t("common.unnamed");
  }

  function statusBadge(status) {
    const info = statusInfo(status);
    return badge(info.label, info.cls);
  }

  function confidenceBadge(confidence) {
    if (!confidence) return muted("—");
    const key = "confidence." + confidence;
    const label = I18N.has(key) ? t(key) : confidence;
    return badge(label, "conf-" + confidence);
  }

  function roleLabel(role) {
    const key = "role." + role;
    return I18N.has(key) ? t(key) : role;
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
      parts.push(raceRu(code), raceEn(code), I18N.raceNameFor("es", code, state.raceNames), code);
    }
    for (const player of base.players || []) {
      parts.push(player.name, player.rlist_name, player.race, player.race_en);
      parts.push(...(player.source_names || []));
      parts.push(...(player.aliases || []));
    }
    for (const raceOnly of base.race_only || []) {
      parts.push(raceOnly.name, raceRu(raceOnly.race_code), raceEn(raceOnly.race_code));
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
    state.import.bannerReport = report || null;
    clear(banner);
    const found = Array.isArray(report.found) ? report.found : [];
    const title = el("div", { class: "import-banner-title" },
      t("import.found"),
      found.length ? found.join(", ") : "…",
      t("import.adding"));
    const stage = report.stage
      ? t("import.stage", {
        stage: I18N.has("import.stageNames." + report.stage)
          ? t("import.stageNames." + report.stage)
          : report.stage,
      })
      : "";
    const meta = el("div", { class: "import-banner-meta" },
      stage || t("import.waiting"));
    banner.classList.toggle("is-error", report.state === "error");
    banner.append(title, meta);
    banner.hidden = false;
  }

  function hideImportBanner() {
    const banner = $("#import-banner");
    if (!banner) return;
    state.import.bannerReport = null;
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
  function openImportModal(report, focus = true) {
    const modal = $("#import-modal");
    const body = $("#import-modal-body");
    const sub = $("#import-modal-sub");
    const title = $("#import-modal-title");
    if (!modal || !body || !sub || !title) return;
    state.import.modalReport = report || null;
    clear(body);
    const added = Array.isArray(report.added) ? report.added : [];
    const skipped = Array.isArray(report.skipped) ? report.skipped : [];
    const errors = Array.isArray(report.errors) ? report.errors : [];
    const hasProblems = errors.length > 0;
    title.textContent = hasProblems ? t("import.titleErrors") : t("import.titleDone");
    const parts = [];
    if (report.started_at) parts.push(t("import.started", { time: String(report.started_at).replace("T", " ") }));
    if (report.finished_at) parts.push(t("import.finished", { time: String(report.finished_at).replace("T", " ") }));
    sub.textContent = parts.join(" · ");
    sub.classList.toggle("error", hasProblems && added.length === 0);

    function section(titleText, count, cls, items, renderItem) {
      const sec = el("section", { class: "import-modal-section" });
      sec.append(el("h3", null, titleText + " ", el("span", { class: "import-pill " + cls }, String(count))));
      if (!items.length) {
        sec.append(el("p", { class: "muted small" }, t("import.none")));
      } else {
        const ul = el("ul", { class: "import-modal-list" });
        for (const item of items) ul.append(el("li", null, renderItem(item)));
        sec.append(ul);
      }
      body.append(sec);
    }

    section(t("import.added"), added.length, "ok", added, (item) => {
      const bits = [];
      if (item.archive) bits.push(item.archive);
      if (item.source_file) bits.push(t("import.sourceFrom", { file: item.source_file }));
      if (item.players_count !== undefined && item.players_count !== null) {
        bits.push(t("import.playersCount", { n: fmtNumber(item.players_count) }));
      }
      if (item.reports_count !== undefined && item.reports_count !== null) {
        bits.push(t("import.reportsCount", { n: fmtNumber(item.reports_count) }));
      }
      return el("span", null,
        el("strong", null, item.title || item.id || item.stem || item.archive || "?"),
        bits.length ? el("span", { class: "import-kv" }, " — " + bits.join(" · ")) : null);
    });

    section(t("import.skipped"), skipped.length, "warn", skipped, (item) => {
      return el("span", null,
        el("strong", null, item.file || item.archive || "?"),
        item.reason ? el("span", { class: "muted" }, " — " + item.reason) : null);
    });

    section(t("import.errors"), errors.length, "err", errors, (item) => {
      return el("span", null,
        el("strong", null, item.file || "?"),
        item.error ? el("span", { class: "error" }, " — " + item.error) : null);
    });

    if (report.message) {
      body.append(el("p", { class: "muted small import-modal-message" }, report.message));
    }

    modal.hidden = false;
    state.import.modalOpen = true;
    const closeBtn = $("#import-modal-close");
    if (focus && closeBtn) closeBtn.focus();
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
      showToast(t("import.reloadError", { error: error.message }));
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
        showToast(t("import.toastPrefix", { message: report.message || t("import.errorFallback") }));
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
              showToast(t("import.toastPrefix", { message: report.message || t("import.errorFallback") }));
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
    state.lang = I18N.lang;
    I18N.setLang(state.lang);
    refreshFormatters();
    I18N.applyDocument();
    updateLangButtons();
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
      $("#shown-count").textContent = t("init.loadFailed");
      showToast(t("init.loadError", { error: error.message }));
      $("#base-list").replaceChildren(
        el("div", { class: "empty-state" },
          el("p", null, t("init.loadFailedDetail", { error: error.message })),
          el("p", { class: "muted small" }, t("init.serverHint")),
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
      [t("stats.bases"), summary.bases_total ?? state.bases.length],
      [t("stats.withPlayers"), summary.bases_with_players],
      [t("stats.uniquePlayers"), summary.unique_players],
      [t("stats.matched"), summary.matched_distinct_players],
      [t("stats.unmatched"), summary.unmatched_distinct_players],
      [t("stats.reports"), state.artifacts.length],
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
      parts.push(t("generatedAt.dataFrom", {
        date: String(state.summaryDoc.generated_at).replace("T", " "),
      }));
    }
    parts.push(t("generatedAt.bases", { n: fmtNumber(state.bases.length) }));
    parts.push(t("generatedAt.reports", { n: fmtNumber(state.artifacts.length) }));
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
    yearSelect.append(el("option", { value: "all" }, t("filters.allYears")));
    for (const year of years) {
      const count = yearCounts[String(year)] ?? state.bases.filter((b) => b.year === year).length;
      const suspect = suspectYears.has(String(year));
      yearSelect.append(
        el("option", { value: String(year) },
          t("filters.yearOption", { year, count: fmtNumber(count) }) +
          (suspect ? " · " + t("filters.dateSuspect") : "")),
      );
    }
    if (state.year !== "all" && yearSelect.querySelector(`option[value="${state.year}"]`)) {
      yearSelect.value = state.year;
    } else {
      state.year = "all";
      yearSelect.value = "all";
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
    raceSelect.append(el("option", { value: "all" }, t("filters.allRaces")));
    for (const code of raceCodes) {
      const count = state.bases.filter((base) =>
        (base.race_codes || []).includes(code) ||
        (base.players || []).some((player) => player.race_code === code),
      ).length;
      raceSelect.append(
        el("option", { value: String(code) }, `${raceTitle(code)} · ${fmtNumber(count)}`),
      );
    }
    if (state.race !== "all" && raceSelect.querySelector(`option[value="${state.race}"]`)) {
      raceSelect.value = state.race;
    } else {
      state.race = "all";
      raceSelect.value = "all";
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
        return first ? (first.name || first.rlist_name || "") : null;
      }
      case "race": {
        const codes = Array.from(new Set(base.race_codes || [])).sort((a, b) => a - b);
        return codes.length ? codes.map((code) => String(code).padStart(2, "0") + raceName(code)).join(", ") : null;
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
        : t("playerChip.notFound"),
    });
    chip.append(
      el("span", { class: "chip-race race-" + (player.race_code || 0) }, raceName(player.race_code)),
      el("span", { class: "chip-name" }, playerName(player)),
    );
    if (player.matched) {
      const bits = [];
      if (player.best_rank !== null && player.best_rank !== undefined) bits.push("#" + player.best_rank);
      if (player.best_rating !== null && player.best_rating !== undefined) bits.push(fmtNumber(player.best_rating));
      chip.append(el("span", { class: "chip-rank" }, bits.join(" · ") || "R-LIST"));
    } else {
      chip.append(el("span", { class: "chip-badge" }, t("common.notInRlist")));
    }
    return chip;
  }

  function baseCard(base) {
    const selected = base.id === state.selectedId;
    const card = el("article", {
      class: "base-card" + (selected ? " is-selected" : ""),
      tabindex: "0",
      "aria-label": t("card.aria", { archive: base.archive || base.id, title: base.title || "" }),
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
      base.date || t("common.dateUnknown"));
    card.append(
      el("header", { class: "card-head" },
        el("div", { class: "card-title" },
          el("h3", null, base.title || base.archive || base.id),
          el("p", { class: "card-sub" },
            el("code", null, base.archive || base.id),
            " · ", dateNode,
            base.year ? el("span", { class: "muted" }, ` (${base.year})`) : null,
            base.date_suspect
              ? badge(t("common.dateSuspect"), "badge-warn")
              : null,
          ),
        ),
        statusBadge(base.status),
      ),
    );

    const meta = el("div", { class: "card-meta" });
    if (base.game) meta.append(el("span", null, base.game));
    if (base.host) meta.append(el("span", null, t("card.host", { host: base.host })));
    meta.append(el("span", null, t("card.playersMatched", {
      players: fmtNumber(base.players_count ?? 0),
      matched: fmtNumber(base.matched_count ?? 0),
    })));
    card.append(meta);

    const players = base.players || [];
    if (!players.length) {
      const chips = el("div", { class: "chips" });
      const races = Array.from(
        new Set((base.race_only || []).map((raceOnly) => raceTitle(raceOnly.race_code))),
      );
      if (races.length) {
        chips.append(el("span", { class: "chip chip-race-only", title: t("card.racesOnlyTitle") },
          t("card.racesOnly", { races: races.join(", ") })));
      } else {
        chips.append(muted(t("card.noPlayers"), "small"));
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
          el("p", null, t("list.empty")),
          el("button", {
            class: "btn ghost", type: "button",
            on: { click: resetFilters },
          }, t("filters.reset")),
        ),
      );
    }

    const withPlayers = filtered.filter((base) => base.players_count > 0).length;
    $("#shown-count").textContent = t("list.shown", {
      shown: fmtNumber(filtered.length),
      total: fmtNumber(state.bases.length),
      players: fmtNumber(withPlayers),
    });
    renderActiveFilters();

    if (state.selectedId && !filtered.some((base) => base.id === state.selectedId)) {
      state.selectedId = null;
      renderDetail();
    }
  }

  function renderActiveFilters() {
    const active = [];
    if (state.q.trim()) active.push(t("list.searchChip", { q: state.q.trim() }));
    if (state.year !== "all") active.push(t("list.yearChip", { year: state.year }));
    if (state.race !== "all") active.push(t("list.raceChip", { race: raceName(Number(state.race)) }));
    if (state.player.trim()) active.push(t("list.playerChip", { player: state.player.trim() }));
    if (state.onlyPlayers) active.push(t("list.onlyPlayersChip"));
    if (state.onlyMatched) active.push(t("list.onlyMatchedChip"));
    $("#active-filters").textContent = active.length
      ? t("list.activeFilters", { list: active.join(" · ") })
      : "";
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
      el("summary", null, t("evidence.summary", { n: evidence.length })));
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
        t("players.heading") + " ",
        el("span", { class: "count" },
          t("players.count", {
            players: fmtNumber(base.players_count ?? 0),
            matched: fmtNumber(base.matched_count ?? 0),
          })),
      ),
    );

    const players = base.players || [];
    if (!players.length) {
      section.append(el("p", { class: "muted" }, t("players.noNames")));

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
                ` · ${item.origin || "?"} · ${item.reason || ""} · ${t("players.confidenceData", { c: item.confidence || "?" })}`),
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
            muted(t("players.unresolved")),
            unresolved.map((item) => (typeof item === "string" ? item : item.name || JSON.stringify(item))).join(", ")),
        );
      }
      return section;
    }

    const table = el("table", { class: "players-table" },
      el("thead", null,
        el("tr", null,
          el("th", null, t("table.race")),
          el("th", null, t("table.player")),
          el("th", null, t("table.rlist")),
          el("th", null, t("table.max")),
          el("th", { class: "th-actions" }, t("table.actions")),
        ),
      ),
    );
    const tbody = el("tbody");
    for (const player of players) {
      const row = el("tr");

      row.append(
        el("td", { class: "cell-race" },
          el("span", { class: "race-dot race-" + (player.race_code || 0) }),
          el("strong", null, raceName(player.race_code)),
          el("div", { class: "small muted" },
            joinList([
              state.lang !== "en" ? raceEn(player.race_code) : null,
              player.race_code !== null && player.race_code !== undefined ? "#" + player.race_code : null,
            ], " · ")),
        ),
      );

      const aliases = el("div", { class: "aliases" });
      for (const alias of player.aliases || []) aliases.append(el("span", { class: "alias" }, alias));

      row.append(
        el("td", { class: "cell-player" },
          el("strong", null, playerName(player)),
          (player.source_names || []).length
            ? el("div", { class: "small muted" }, t("players.source", { names: player.source_names.join(", ") }))
            : null,
          (player.aliases || []).length ? aliases : null,
          (player.roles || []).length
            ? el("div", { class: "small muted" }, t("players.roles", { roles: player.roles.map(roleLabel).join(", ") }))
            : null,
          evidenceDetails(player),
        ),
      );

      if (!player.matched) {
        row.append(
          el("td", null,
            badge(t("common.notInRlist"), "badge-none"),
            player.confidence
              ? el("div", { class: "small muted" }, t("players.confidenceData", { c: player.confidence }))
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
            player.rlist_name ? el("div", { class: "small" }, t("players.inList", { name: player.rlist_name })) : null,
            player.rlist_address ? el("div", { class: "small muted mono" }, player.rlist_address) : null,
            el("div", { class: "small match-line" },
              t("players.match"), confidenceBadge(player.match_confidence),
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
                t("players.place", { rank: player.max_rating_rank }) +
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
          muted(t("players.unresolved")),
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
      ? t("action.dbMissing", { db: raceDbName }) +
        (base.viewer_dbs_error ? ` (${base.viewer_dbs_error})` : "")
      : t("action.raceUndefined");

    function initialButtonState(kind) {
      if (!hasRace) return { disabled: true, title: t("action.raceUndefined") };
      if (knownMissingDb) return { disabled: true, title: missingDbTitle };
      if (lazy) {
        return {
          disabled: false,
          title: t("action.openIn", {
            db: preliminaryDb ? preliminaryDb.name : raceDbName,
            target: kind === "vpa" ? "VPA" : "VPA DB Viewer",
          }),
        };
      }
      return { disabled: true, title: t("action.dbLoading") };
    }
    const vpaInitial = initialButtonState("vpa");
    const jcInitial = initialButtonState("viewer");

    const reportButton = el("button", {
      class: "btn action-btn", type: "button",
      disabled: !report,
      title: report ? t("action.reportTitle") : t("action.reportMissing"),
    }, t("action.report"));
    if (report) {
      reportButton.addEventListener("click", () =>
        openReport(report.path, () => t("action.reportViewerTitle", { name: playerName(player) })));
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
      if (!raceDbName) blockedTitle = t("action.raceUndefined");
      else if (!db) {
        blockedTitle = actions.availability.dbs_error ||
          t("action.dbMissing", { db: raceDbName });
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
        ? (actions.availability.vpa_error || t("action.vpaUnavailable"))
        : t("action.openIn", { db: db.name, target: "VPA" });
      jcButton.title = jcBlocked
        ? (actions.availability.viewer_error || t("action.viewerUnavailable"))
        : t("action.openIn", { db: db.name, target: "VPA DB Viewer" });
    }

    if (!lazy) {
      // Never block the table render on the DB list: update the buttons later.
      ensureViewerDbs(base.id).then((result) => {
        actions.ready = true;
        if (result.error) {
          vpaButton.title = jcButton.title = t("action.dbError", { error: result.error });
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
          el("span", { class: "error" }, t("action.dbError", { error: result.error })));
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
              ? (data.vpa_error || t("action.vpaUnavailable"))
              : (data.viewer_error || t("action.viewerUnavailable"))));
        return;
      }

      const db = dbsForRace(actions.dbs, raceCode)[0];
      if (!db) {
        clear(status).append(
          el("span", { class: "error" },
            raceDbName
              ? t("action.dbMissing", { db: raceDbName })
              : t("action.raceUndefined")));
        return;
      }

      button.disabled = true;
      clear(status).append(
        el("span", { class: "muted" }, isVpa ? t("action.launchingVpa") : t("action.launchingViewer")));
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
              ? t("action.vpaStarted", { pid: payload.pid, db: payload.db_name || db.name, race: payload.race })
              : t("action.viewerStarted", { pid: payload.pid, db: payload.db_name || db.name })));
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
      [t("notes.summary"), notes.summary],
    ].filter(([, value]) => value);
    const section = el("section", { class: "detail-section" }, el("h3", null, t("notes.heading")));
    if (!entries.length) {
      section.append(el("p", { class: "muted" }, t("notes.none")));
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
      muted(t("action.dbLoading"), "small"));
    const section = el("section", { class: "detail-section viewer-section" },
      el("h3", null, t("viewer.heading")),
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
    clear(controls).append(muted(t("action.dbLoading"), "small"));
    ensureViewerDbs(base.id).then((result) => {
      if (state.selectedId !== base.id) return;
      renderViewerControls(controls, base, result);
    });
  }

  function renderViewerControls(container, base, result) {
    clear(container);
    if (result.error) {
      container.append(
        el("p", { class: "error small" }, t("action.dbError", { error: result.error })),
        el("button", {
          class: "btn small ghost", type: "button",
          on: { click: () => retryViewerDbs(base, container) },
        }, t("viewer.retry")),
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
            title: t("viewer.noDb"),
          }, t("viewer.viewJava")),
          el("button", {
            class: "btn viewer-btn", type: "button", disabled: true,
            title: t("viewer.noDb"),
          }, t("viewer.viewVpa")),
          muted(data.dbs_error || t("viewer.noDb"), "small"),
        ),
      );
      return;
    }

    let select = null;
    if (dbs.length > 1) {
      select = el("select", {
        class: "viewer-db-select",
        "aria-label": t("viewer.selectAria"),
      });
      for (const db of dbs) {
        select.append(el("option", { value: db.path },
          `${db.name} (${db.size_human || fmtSize(db.size)})${db.default ? " · " + t("viewer.default") : ""}`));
      }
      const preferred = dbs.find((db) => db.default) || dbs[0];
      select.value = preferred.path;
    }

    const selectedDb = () => (select ? select.value : dbs[0].path);
    const javaStatus = el("div", { class: "viewer-status small", "aria-live": "polite" });
    const vpaStatus = el("div", { class: "viewer-status small", "aria-live": "polite" });

    const javaButton = el("button", {
      class: "btn viewer-btn", type: "button",
      title: t("viewer.openJavaTitle"),
    }, t("viewer.viewJava"));
    javaButton.addEventListener("click", () =>
      openViewer(base.id, selectedDb(), javaButton, javaStatus));

    const vpaButton = el("button", {
      class: "btn viewer-btn", type: "button",
      title: t("viewer.openVpaTitle"),
    }, t("viewer.viewVpa"));
    vpaButton.addEventListener("click", () =>
      openVpa(base.id, selectedDb(), vpaButton, vpaStatus));

    container.append(
      el("div", { class: "viewer-row" },
        select,
        el("div", { class: "viewer-btn-group" }, javaButton, vpaButton),
        el("span", { class: "muted small" },
          dbs.length === 1
            ? `${dbs[0].name} (${dbs[0].size_human || fmtSize(dbs[0].size)})`
            : t("viewer.dbCount", { n: dbs.length })),
      ),
      javaStatus,
      vpaStatus,
    );

    if (data.viewer_available === false) {
      javaButton.disabled = true;
      javaButton.title = data.viewer_error || t("action.viewerUnavailable");
      javaStatus.append(el("span", { class: "muted" }, data.viewer_error || t("action.viewerUnavailable")));
    }
    if (data.vpa_available === false) {
      vpaButton.disabled = true;
      vpaButton.title = data.vpa_error || t("action.vpaUnavailable");
      vpaStatus.append(el("span", { class: "muted" }, data.vpa_error || t("action.vpaUnavailable")));
    }
  }

  async function openViewer(baseId, dbPath, button, status) {
    button.disabled = true;
    clear(status).append(el("span", { class: "muted" }, t("action.launchingViewer")));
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
          t("action.viewerStarted", {
            pid: payload.pid,
            db: payload.db_name || dbPath.split("/").pop(),
          })),
        payload.log ? el("div", { class: "muted mono tiny" }, t("viewer.log", { path: payload.log })) : null,
      ]);
    } catch (error) {
      clear(status).append(
        el("span", { class: "error" }, t("viewer.launchFail", { error: error.message })),
      );
    } finally {
      button.disabled = false;
    }
  }

  async function openVpa(baseId, dbPath, button, status) {
    button.disabled = true;
    clear(status).append(el("span", { class: "muted" }, t("action.launchingVpa")));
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
          t("action.vpaStarted", {
            pid: payload.pid,
            db: payload.db_name || dbPath.split("/").pop(),
            race: payload.race,
          })),
        payload.log ? el("div", { class: "muted mono tiny" }, t("viewer.log", { path: payload.log })) : null,
      ]);
    } catch (error) {
      clear(status).append(
        el("span", { class: "error" }, t("viewer.vpaLaunchFail", { error: error.message })),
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
        external.damaged ? badge(t("badge.damaged"), "badge-warn") : null,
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
          }, t("reports.openExternal", { file: path.split("/").pop() })),
        );
      }
      card.append(actions);
    }
    if (external.utf8_zip) {
      card.append(el("p", { class: "small muted" }, t("reports.utf8Zip"), el("code", null, external.utf8_zip)));
    }
    if (!paths.length) {
      card.append(
        el("p", { class: "small muted" },
          external.damaged
            ? t("reports.externalDamaged")
            : t("reports.utf8Unavailable")),
      );
      if (artifact) {
        if ((artifact.notes || []).length) {
          const notes = el("ul", { class: "notes small" });
          for (const note of artifact.notes) notes.append(el("li", null, note));
          card.append(notes);
        }
        if (artifact.members) {
          card.append(el("p", { class: "small muted" }, t("reports.members", { n: artifact.members })));
        }
        if (artifact.summary) card.append(el("p", { class: "small" }, artifact.summary));
      }
    }
    return card;
  }

  function baseReportsSection(base) {
    const section = el("section", { class: "detail-section" }, el("h3", null, t("reports.heading")));
    const reports = base.reports || [];
    const external = base.external_reports || [];
    if (!reports.length && !external.length) {
      section.append(el("p", { class: "muted" }, t("reports.none")));
      return section;
    }

    if (reports.length) {
      section.append(el("h4", null, t("reports.internal", { n: reports.length })));
      const list = el("ul", { class: "report-items" });
      for (const report of reports) {
        list.append(
          el("li", null,
            el("div", { class: "report-item-main" },
              el("strong", null, report.title || report.id),
              el("div", { class: "small muted mono" }, report.path),
              el("div", { class: "small muted" },
                joinList([
                  report.lines !== null && report.lines !== undefined ? t("reports.lines", { n: fmtNumber(report.lines) }) : null,
                  report.size !== null && report.size !== undefined ? fmtSize(report.size) : null,
                ], " · ")),
            ),
            el("button", {
              class: "btn small", type: "button",
              on: { click: () => openReport(report.path, report.title || report.id) },
            }, t("reports.open")),
          ),
        );
      }
      section.append(list);
    }

    if (external.length) {
      section.append(el("h4", null, t("reports.related", { n: external.length })));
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
        el("div", { class: "detail-empty" }, t("list.detailEmpty")),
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
            base.date_suspect ? badge(t("common.dateSuspect"), "badge-warn") : null,
            base.has_players ? badge(t("card.hasPlayers"), "badge-soft") : null,
          ),
        ),
        el("button", {
          class: "btn ghost detail-close", type: "button",
          "aria-label": t("detail.closeAria"),
          on: { click: () => selectBase(null) },
        }, t("detail.close")),
      ),
    );

    const meta = el("dl", { class: "meta-grid" });
    const metaRows = [
      [t("meta.date"), (base.date || "?") + (base.year ? ` (${base.year})` : "") + (base.date_suspect ? t("meta.dateSuspectSuffix") : "")],
      [t("meta.size"), fmtSize(base.archive_size)],
      [t("meta.game"), base.game || "—"],
      [t("meta.host"), base.host || "—"],
      [t("meta.dateSource"), base.date_source || "—"],
      [t("meta.sha"), base.sha256 || "—", "sha"],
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
          el("th", null, t("artifactTable.race")),
          el("th", null, t("artifactTable.player")),
          el("th", null, t("artifactTable.address")),
          el("th", null, t("artifactTable.planets")),
          el("th", null, t("artifactTable.rating")),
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
      title: t("famehall.title"),
    }, t("famehall.show"));
    const block = el("div", { class: "famehall-block" }, button, result);
    let loaded = false;

    button.addEventListener("click", async () => {
      if (loaded) {
        result.hidden = !result.hidden;
        button.textContent = result.hidden
          ? t("famehall.show")
          : t("famehall.hide");
        return;
      }
      button.disabled = true;
      result.hidden = false;
      clear(result).append(el("p", { class: "muted small" }, t("famehall.searching")));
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
        button.textContent = t("famehall.hide");
      } catch (error) {
        clear(result).append(
          el("p", { class: "error small" },
            t("famehall.loadError", { error: error.message })));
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
        t("famehall.snapshot", {
          v: payload.snapshot_version ?? "?",
          date: payload.snapshot_date || "?",
        }) + (payload.note ? " · " + I18N.serverNote(payload.note) : "")),
    );
    const matches = payload.game_matches || [];
    if (!matches.length) {
      container.append(
        el("p", { class: "muted small" }, t("famehall.notFound")));
      return;
    }
    for (const match of matches) container.append(famehallMatch(match));
  }

  function famehallMatch(match) {
    const date = match.finished_date_iso || match.finished_date || "?";
    const box = el("div", { class: "famehall-match" },
      el("div", { class: "famehall-head" },
        el("strong", null, `${match.game_id || "?"} · GM ${match.game_master || "?"}`),
        el("span", { class: "muted small" },
          ` · ${date} · ${t("famehall.avgRating", { rating: fmtNumber(match.avg_rating) })} · ` +
          t("famehall.score", { score: match.score })),
        confidenceBadge(match.confidence),
      ),
    );
    if ((match.match_reasons || []).length) {
      const reasons = el("ul", { class: "famehall-reasons small muted" });
      for (const reason of match.match_reasons) reasons.append(el("li", null, I18N.serverReason(reason)));
      box.append(reasons);
    }
    box.append(famehallPlayersTable(match.players || []));
    const context = match.famehall_last_game_players || [];
    if (context.length) {
      const month = date.length >= 7 ? date.slice(0, 7) : "?";
      const details = el("details", { class: "famehall-context small" },
        el("summary", null, t("famehall.month", { month, n: context.length })));
      const list = el("ul", { class: "notes" });
      for (const row of context) {
        list.append(el("li", null,
          t("famehall.playerLine", {
            rank: row.rank,
            name: row.name,
            rating: fmtNumber(row.rating),
            games: row.games,
            last: row.last_game || "?",
          })));
      }
      details.append(list);
      box.append(details);
    }
    return box;
  }

  function famehallPlayersTable(players) {
    if (!players.length) {
      return el("p", { class: "muted small" }, t("famehall.noPlayers"));
    }
    const table = el("table", { class: "players-table famehall-players" },
      el("thead", null,
        el("tr", null,
          el("th", null, t("famehall.headerOrder")),
          el("th", null, t("famehall.headerPlayer")),
          el("th", null, t("famehall.headerOld")),
          el("th", null, t("famehall.headerGame")),
          el("th", null, t("famehall.headerNew")),
          el("th", null, t("famehall.headerFamehall")),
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
          artifact.damaged ? badge(t("badge.damaged"), "badge-warn") : null,
          artifact.confidence ? confidenceBadge(artifact.confidence) : null,
        ),
      ),
    );

    const metaRows = [];
    if (artifact.game) metaRows.push([t("artifact.game"), artifact.game]);
    if (artifact.host) metaRows.push([t("artifact.host"), artifact.host]);
    if (artifact.date) metaRows.push([t("artifact.date"), artifact.date]);
    if (artifact.author) metaRows.push([t("artifact.author"), artifact.author]);
    if (artifact.encoding) metaRows.push([t("artifact.encoding"), artifact.encoding]);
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
      card.append(el("h4", null, t("reports.artifactPlayers", { n: artifact.players.length })));
      card.append(artifactPlayersTable(artifact.players));
    }

    if ((artifact.matches || []).length) {
      card.append(el("h4", null, t("reports.matchesHeading")));
      const list = el("ul", { class: "match-list" });
      for (const match of artifact.matches) {
        list.append(
          el("li", null,
            match.archive ? el("code", null, match.archive) : muted(t("reports.noBase")),
            match.confidence ? confidenceBadge(match.confidence) : null,
            match.evidence ? el("div", { class: "small muted" }, match.evidence) : null,
          ),
        );
      }
      card.append(list);
    }

    const paths = artifact.utf8_paths || [];
    if (paths.length) {
      card.append(el("h4", null, t("reports.utf8Files", { n: paths.length })));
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
      card.append(el("p", { class: "small muted" }, t("reports.utf8Zip"), el("code", null, artifact.utf8_zip)));
    }
    if (!paths.length) {
      card.append(
        el("p", { class: "muted small" },
          artifact.damaged
            ? t("reports.damagedNoUtf8")
            : t("reports.utf8Unavailable")),
      );
    }
    if ((artifact.notes || []).length) {
      const notes = el("ul", { class: "notes small" });
      for (const note of artifact.notes) notes.append(el("li", null, note));
      card.append(notes);
    }
    if (artifact.source_path) {
      card.append(el("p", { class: "small muted" }, t("reports.source"), el("code", null, artifact.source_path)));
    }
    return card;
  }

  function renderReports() {
    const root = clear($("#report-list"));
    $("#reports-meta").textContent =
      t("reports.meta", { n: fmtNumber(state.artifacts.length) });
    $("#tab-reports-count").textContent = String(state.artifacts.length);
    if (!state.artifacts.length) {
      root.append(el("p", { class: "muted" }, t("reports.noneAll")));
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

  function setViewerTitle() {
    const factory = state.viewer.titleFactory;
    const title = typeof factory === "function" ? factory() : factory;
    $("#viewer-title").textContent = title || t("viewer.reportTitle");
  }

  function renderViewerBodyState() {
    const body = $("#viewer-body");
    if (!body) return;
    const view = state.viewer.bodyState || { kind: "empty" };
    if (view.kind === "loading") {
      clear(body).append(el("p", { class: "muted" }, t("viewer.reportLoading")));
    } else if (view.kind === "error") {
      clear(body).append(el("p", { class: "error" }, t("viewer.reportError", { error: view.message })));
    }
  }

  function refreshViewerUi() {
    if (!$("#viewer") || $("#viewer").hidden) return;
    setViewerTitle();
    if (state.viewer.bodyState && state.viewer.bodyState.kind !== "text") renderViewerBodyState();
  }

  async function openReport(path, title) {
    state.viewerReturnFocus = document.activeElement;
    state.viewer.path = path;
    state.viewer.titleFactory = title || null;
    state.viewer.bodyState = { kind: "loading" };
    setViewerTitle();
    $("#viewer-path").textContent = path;
    $("#viewer").hidden = false;
    $("#viewer-close").focus();
    renderViewerBodyState();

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
      state.viewer.bodyState = { kind: "text" };
      clear($("#viewer-body")).append(el("pre", { class: "report-pre" }, text));
      applyWrap();
      $("#viewer-body").scrollTop = 0;
    } catch (error) {
      state.viewer.bodyState = { kind: "error", message: error.message };
      renderViewerBodyState();
    }
  }

  function closeViewer() {
    if ($("#viewer").hidden) return;
    $("#viewer").hidden = true;
    clear($("#viewer-body"));
    state.viewer.path = null;
    state.viewer.titleFactory = null;
    state.viewer.bodyState = { kind: "empty" };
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

  // ---------------------------------------------------------------------
  // Language switching
  // ---------------------------------------------------------------------

  function updateLangButtons() {
    for (const button of $$(".lang-btn")) {
      const active = button.dataset.lang === state.lang;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    }
  }

  function rerenderImportUi() {
    if (state.import.bannerReport) showImportBanner(state.import.bannerReport);
    if (state.import.modalOpen && state.import.modalReport) {
      openImportModal(state.import.modalReport, false);
    }
  }

  function setLanguage(lang) {
    if (!I18N.LANGS.includes(lang) || lang === state.lang) return;
    state.lang = I18N.setLang(lang);
    I18N.applyDocument();
    updateLangButtons();
    refreshFormatters();
    buildFilterOptions();
    renderStats();
    renderGeneratedAt();
    renderList();
    renderReports();
    renderDetail();
    rerenderImportUi();
    refreshViewerUi();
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

    for (const button of $$(".lang-btn")) {
      button.addEventListener("click", () => setLanguage(button.dataset.lang));
    }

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

/* Cantatio Frontend Application — Vector SVG Score Viewer, Practice Mode & Compose Studio */
(() => {
  const { WebPianoSynth, FallingNotesController, pitchName } = window.CantatioAudio;

  const KEY_TO_MIDI = {
    a: 60, w: 61, s: 62, e: 63, d: 64, f: 65, t: 66,
    g: 67, y: 68, h: 69, u: 70, j: 71, k: 72,
  };

  const state = {
    settings: { theme: "Midnight", text_size: "Medium", language: "en" },
    labels: {},
    library: { recent: [], composed: [], sample: null },
    sheet: null,
    activeView: "home",
    previousView: "home",
    workspaceMode: "score",
    zoom: 1.0,
    practiceInput: "midi",
    practiceRunning: false,
    practiceStartQuarter: 0,
    practiceQuarter: null,
    practiceWrong: false,
    practiceMarks: [],
    composeRecording: false,
    composeOrigin: null,
    composeNotes: [],
    composeHeld: new Map(),
    composeMetroTimer: null,
    composeOctaveShift: 0,
    heldComputerKeys: new Map(),
    dropdown: null, // { item, cardEl, gridEl, rowTop, el, pointerEl }
  };

  const ICONS = {
    match: `<svg class="btn-icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="1,8 4,8 6,4 9,12 11,7 15,7"/></svg>`,
    falling: `<svg class="btn-icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><line x1="3" y1="5" x2="3" y2="9"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="13" y1="7" x2="13" y2="11"/><line x1="1" y1="14" x2="15" y2="14"/></svg>`,
    trash: `<svg class="btn-icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><line x1="3" y1="4" x2="13" y2="4"/><polyline points="6,4 6,2 10,2 10,4"/><polyline points="4.5,4 5.2,13.5 10.8,13.5 11.5,4"/><line x1="7" y1="6.8" x2="7" y2="11.2"/><line x1="9" y1="6.8" x2="9" y2="11.2"/></svg>`,
  };

  const synth = new WebPianoSynth();

  let deferredInstallPrompt = null;

  function isStandaloneApp() {
    return window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
  }

  function setupPwaInstall() {
    if ("serviceWorker" in navigator && (window.isSecureContext || ["127.0.0.1", "localhost"].includes(window.location.hostname))) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }

    const btnInstall = document.getElementById("btnInstallApp");
    const isLocalDesktop = ["127.0.0.1", "localhost", "::1"].includes(window.location.hostname);

    // On phones/tablets opened in a mobile browser (not yet installed), show the Install App button!
    if (!isLocalDesktop && !isStandaloneApp()) {
      btnInstall.classList.remove("hidden");
    }

    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      deferredInstallPrompt = e;
      if (!isLocalDesktop && !isStandaloneApp()) {
        btnInstall.classList.remove("hidden");
      }
    });

    window.addEventListener("appinstalled", () => {
      deferredInstallPrompt = null;
      btnInstall.classList.add("hidden");
      toast("Cantatio installed on your device!", "success");
    });

    btnInstall.addEventListener("click", async () => {
      if (deferredInstallPrompt) {
        deferredInstallPrompt.prompt();
        const choice = await deferredInstallPrompt.userChoice;
        deferredInstallPrompt = null;
        if (choice?.outcome === "accepted") {
          btnInstall.classList.add("hidden");
        }
        return;
      }
      // Tailored step-by-step install guide for iOS Safari or plain HTTP Android
      const ua = navigator.userAgent || "";
      const isIOS = /iPhone|iPad|iPod/i.test(ua);
      const body = document.getElementById("installGuideBody");
      if (isIOS) {
        body.innerHTML = `
          <div class="install-step-item"><strong>1.</strong> Tap the <strong>Share</strong> icon (square with upward arrow) in Safari.</div>
          <div class="install-step-item"><strong>2.</strong> Scroll down and tap <strong>Add to Home Screen</strong>, then tap <strong>Add</strong>.</div>
        `;
      } else {
        body.innerHTML = `
          <div class="install-step-item"><strong>1.</strong> Tap the browser menu (<strong>⋮</strong>) in the top-right corner of Chrome.</div>
          <div class="install-step-item"><strong>2.</strong> Choose <strong>Install app</strong> or <strong>Add to Home screen</strong> to download Cantatio to your home screen.</div>
          <p class="muted tiny">Tip: Enable the HTTPS link from Cantatio Desktop for automatic 1-tap app installation.</p>
        `;
      }
      document.getElementById("installModal").classList.remove("hidden");
    });

    document.getElementById("btnInstallClose").addEventListener("click", () =>
      document.getElementById("installModal").classList.add("hidden")
    );
    document.getElementById("btnInstallGotIt").addEventListener("click", () =>
      document.getElementById("installModal").classList.add("hidden")
    );
    document.getElementById("installModal").addEventListener("click", (e) => {
      if (e.target.id === "installModal") e.target.classList.add("hidden");
    });
  }

  function isRemoteOrMobile() {
    const h = window.location.hostname;
    const isLocal = h === "127.0.0.1" || h === "localhost" || h === "::1";
    return !isLocal || window.innerWidth <= 860;
  }

  function closeMobileDrawers() {
    document.getElementById("practiceSidebar")?.classList.remove("mobile-open");
    document.getElementById("composeSidebar")?.classList.remove("mobile-open");
    document.querySelector(".falling-sidebar")?.classList.remove("mobile-open");
    document.getElementById("drawerBackdrop")?.classList.add("hidden");
  }

  function toggleMobileDrawer() {
    const target =
      state.workspaceMode === "practice"
        ? document.getElementById("practiceSidebar")
        : state.workspaceMode === "compose"
          ? document.getElementById("composeSidebar")
          : document.querySelector(".falling-sidebar");
    if (!target) return;
    const willOpen = !target.classList.contains("mobile-open");
    closeMobileDrawers();
    if (willOpen) {
      target.classList.add("mobile-open");
      document.getElementById("drawerBackdrop").classList.remove("hidden");
    }
  }

  async function api(url, opts = {}) {
    const fetchOpts = { method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined) {
      fetchOpts.headers["Content-Type"] = "application/json";
      fetchOpts.body = JSON.stringify(opts.body);
    }
    const resp = await fetch(url, fetchOpts);
    return resp.json();
  }

  const falling = new FallingNotesController(synth, api);

  function toast(msg, kind = "info") {
    const stack = document.getElementById("toastStack");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s ease";
      setTimeout(() => el.remove(), 260);
    }, 3600);
  }

  function showLoading(message, { cancellable = false, completed = null, total = null } = {}) {
    const overlay = document.getElementById("loadingOverlay");
    const bar = document.getElementById("loadingBar");
    document.getElementById("loadingMessage").textContent = message || "Loading...";
    document.getElementById("btnCancelLoad").classList.toggle("hidden", !cancellable);
    if (completed !== null && total > 0) {
      bar.classList.add("determinate");
      bar.style.width = `${Math.max(8, Math.round((completed / total) * 100))}%`;
    } else {
      bar.classList.remove("determinate");
      bar.style.width = "35%";
    }
    overlay.classList.remove("hidden");
  }

  function hideLoading() {
    document.getElementById("loadingOverlay").classList.add("hidden");
  }

  const ENGLISH_EDITORIAL = {
    "RECENTLY OPENED": "Recently opened",
    "COMPOSED MUSIC": "Composed music",
  };

  function t(text) {
    const lang = state.settings.language;
    if (lang === "en") return ENGLISH_EDITORIAL[text] || text;
    const pair = state.labels[text];
    if (!pair) return text;
    const translated = lang === "zh-TW" ? pair[0] : pair[1];
    // Avoid shouting ALL-CAPS on localized section headings too.
    if (text === "RECENTLY OPENED" && lang === "id") return "Baru dibuka";
    if (text === "COMPOSED MUSIC" && lang === "id") return "Musik komposisi";
    return translated;
  }

  function applySettingsToDOM() {
    document.documentElement.setAttribute("data-theme", state.settings.theme);
    document.documentElement.setAttribute("data-size", state.settings.text_size);
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-theme-choice]").forEach((b) =>
      b.classList.toggle("selected", b.dataset.themeChoice === state.settings.theme)
    );
    document.querySelectorAll("[data-size-choice]").forEach((b) =>
      b.classList.toggle("selected", b.dataset.sizeChoice === state.settings.text_size)
    );
    document.querySelectorAll("[data-lang-choice]").forEach((b) =>
      b.classList.toggle("selected", b.dataset.langChoice === state.settings.language)
    );
  }

  async function updateSettings(patch) {
    Object.assign(state.settings, patch);
    applySettingsToDOM();
    await api("/api/settings", { method: "POST", body: state.settings });
  }

  function setView(viewName) {
    if (viewName !== "settings") state.previousView = viewName;
    if (viewName !== "workspace") {
      if (falling.running) falling.stop(true);
      stopComposeIfActive();
    }
    state.activeView = viewName;
    document.getElementById("viewHome").classList.toggle("active", viewName === "home");
    document.getElementById("viewWorkspace").classList.toggle("active", viewName === "workspace");
    document.getElementById("viewSettings").classList.toggle("active", viewName === "settings");
    document.getElementById("btnHome").classList.toggle("active", viewName === "home");
    document.getElementById("btnSettings").classList.toggle("active", viewName === "settings");
    document.getElementById("btnMobileDrawer").classList.toggle("hidden", viewName !== "workspace");
    closeMobileDrawers();
    hideLibraryDropdown();
  }

  function setWorkspaceMode(mode) {
    if (mode === "falling" && !state.sheet) {
      toast("Open a score first to play Falling notes.", "error");
      return;
    }
    if (mode !== "falling" && falling.running) falling.stop(true);
    if (mode !== "practice" && state.practiceRunning) stopPractice();
    if (mode !== "compose") stopComposeIfActive();

    state.workspaceMode = mode;
    setView("workspace");

    const isFalling = mode === "falling";
    document.getElementById("practiceSidebar").classList.toggle("hidden", mode !== "practice");
    document.getElementById("composeSidebar").classList.toggle("hidden", mode !== "compose");
    document.getElementById("stageScore").classList.toggle("active", !isFalling);
    document.getElementById("stageFalling").classList.toggle("active", isFalling);
    document.getElementById("sidebarRight").classList.toggle("hidden", isFalling);
    document.getElementById("composeKeyboardDock").classList.toggle("hidden", mode !== "compose");

    document.querySelectorAll(".score-page-card").forEach((c) =>
      c.classList.toggle("seekable", mode === "practice")
    );

    if (mode === "practice") {
      refreshPracticeDevices();
    } else if (mode === "falling") {
      falling.loadSheet(state.sheet);
    } else if (mode === "compose") {
      refreshComposeDevices();
      if (!state.sheet) renderBlankSheet();
    }
  }

  function renderLibrary() {
    const recent = state.library.recent || [];
    const composed = state.library.composed || [];
    const total = recent.length + composed.length;
    const badge = document.getElementById("libraryCountBadge");
    badge.textContent = String(total);
    badge.classList.toggle("hidden", total === 0);

    const renderGrid = (items, gridId, emptyId) => {
      const grid = document.getElementById(gridId);
      const empty = document.getElementById(emptyId);
      grid.innerHTML = "";
      empty.classList.toggle("hidden", items.length > 0);
      for (const item of items) {
        const card = document.createElement("div");
        card.className = "score-card";
        card.dataset.path = item.path;
        const extLabel = item.ext === "MUSICXML" ? "MusicXML" : item.ext;
        card.innerHTML = `
          <div class="score-card-thumb">
            <img loading="lazy" src="/api/thumbnail?path=${encodeURIComponent(item.path)}" alt="" />
          </div>
          <div class="score-card-meta">
            <div class="score-card-title"></div>
            <div class="score-card-format"></div>
          </div>
        `;
        card.querySelector(".score-card-title").textContent = item.title;
        card.querySelector(".score-card-format").textContent = extLabel;
        card.addEventListener("click", (e) => {
          e.stopPropagation();
          toggleLibraryDropdown(item, card, grid);
        });
        grid.appendChild(card);
      }
    };

    hideLibraryDropdown();
    renderGrid(recent, "recentGrid", "recentEmpty");
    renderGrid(composed, "composedGrid", "composedEmpty");
    document.getElementById("btnTrySample").classList.toggle("hidden", !state.library.sample);
  }

  function positionDropdownPointer(dropdown, animate = true) {
    if (!dropdown || !dropdown.cardEl || !dropdown.el) return;
    const gridRect = dropdown.gridEl.getBoundingClientRect();
    const cardRect = dropdown.cardEl.getBoundingClientRect();
    const cx = cardRect.left - gridRect.left + cardRect.width / 2;
    const maxX = Math.max(18, gridRect.width - 18);
    const clamped = Math.max(18, Math.min(maxX, cx));
    if (!animate) {
      dropdown.pointerEl.style.transition = "none";
      dropdown.pointerEl.style.transform = `translate3d(${clamped - 10}px, 0, 0)`;
      dropdown.pointerEl.getBoundingClientRect();
      dropdown.pointerEl.style.transition = "";
    } else {
      dropdown.pointerEl.style.transform = `translate3d(${clamped - 10}px, 0, 0)`;
    }
  }

  let confirmResolver = null;

  function showConfirmDialog({ title, message, note = "", confirmLabel = t("Delete") }) {
    return new Promise((resolve) => {
      if (confirmResolver) confirmResolver(false);
      confirmResolver = resolve;
      document.getElementById("confirmTitle").textContent = title;
      document.getElementById("confirmMessage").textContent = message;
      const noteEl = document.getElementById("confirmNote");
      noteEl.textContent = note;
      noteEl.classList.toggle("hidden", !note);
      document.getElementById("btnConfirmOk").textContent = confirmLabel;
      document.getElementById("confirmModal").classList.remove("hidden");
      document.getElementById("btnConfirmCancel").focus();
    });
  }

  function closeConfirmDialog(accepted) {
    document.getElementById("confirmModal").classList.add("hidden");
    const resolve = confirmResolver;
    confirmResolver = null;
    if (resolve) resolve(Boolean(accepted));
  }

  async function deleteLibraryItem(item) {
    if (!item) return;
    const ok = await showConfirmDialog({
      title: "Remove from library",
      message: `Remove '${item.title}' from your library?`,
      note: "The original file on your computer will not be deleted.",
      confirmLabel: t("Delete"),
    });
    if (!ok) return;
    hideLibraryDropdown();
    const res = await api("/api/library/delete", { method: "POST", body: { path: item.path } });
    if (res.library) {
      state.library = res.library;
      renderLibrary();
      toast(`Removed ${item.title} from your library.`);
    }
  }

  function toggleLibraryDropdown(item, cardEl, gridEl) {
    const cur = state.dropdown;
    // Clicking the same card toggles it closed.
    if (cur && cur.item.path === item.path) {
      hideLibraryDropdown();
      return;
    }

    const rowTop = cardEl.offsetTop;

    // Clicking another card in the SAME section & SAME visual row smoothly slides only the pointer!
    if (cur && cur.gridEl === gridEl && Math.abs(cur.rowTop - rowTop) <= 4) {
      cur.cardEl.classList.remove("active");
      cur.item = item;
      cur.cardEl = cardEl;
      cardEl.classList.add("active");
      positionDropdownPointer(cur, true);
      return;
    }

    hideLibraryDropdown();

    // Find the last card in this visual row so the full-width bar sits cleanly beneath the row.
    const cards = Array.from(gridEl.querySelectorAll(".score-card"));
    let lastInRow = cardEl;
    for (const c of cards) {
      if (Math.abs(c.offsetTop - rowTop) <= 4) {
        lastInRow = c;
      }
    }

    const wrapper = document.createElement("div");
    wrapper.className = "library-dropdown";
    wrapper.addEventListener("click", (e) => e.stopPropagation());

    const pointer = document.createElement("div");
    pointer.className = "library-dropdown-pointer";
    pointer.innerHTML = `<svg viewBox="0 0 20 11"><polygon points="1,11 10,1.5 19,11" fill="var(--hover)"/><polyline points="1,11 10,1.5 19,11" fill="none" stroke="var(--accent)" stroke-width="1.5" stroke-linejoin="round"/></svg>`;

    const bar = document.createElement("div");
    bar.className = "library-dropdown-bar";

    const btnPractice = document.createElement("button");
    btnPractice.className = "btn btn-mode-practice";
    btnPractice.innerHTML = `${ICONS.match}<span data-i18n="Practice mode">${t("Practice mode")}</span>`;
    btnPractice.addEventListener("click", () => {
      const target = state.dropdown?.item;
      hideLibraryDropdown();
      if (target) openScorePath(target.path, "practice");
    });

    const btnFalling = document.createElement("button");
    btnFalling.className = "btn btn-mode-falling";
    btnFalling.innerHTML = `${ICONS.falling}<span data-i18n="Falling notes">${t("Falling notes")}</span>`;
    btnFalling.addEventListener("click", () => {
      const target = state.dropdown?.item;
      hideLibraryDropdown();
      if (target) openScorePath(target.path, "falling");
    });

    const btnDelete = document.createElement("button");
    btnDelete.className = "btn btn-danger";
    btnDelete.innerHTML = `${ICONS.trash}<span data-i18n="Delete">${t("Delete")}</span>`;
    btnDelete.addEventListener("click", () => {
      const target = state.dropdown?.item;
      if (target) deleteLibraryItem(target);
    });

    bar.append(btnPractice, btnFalling, btnDelete);
    wrapper.append(pointer, bar);

    if (lastInRow.nextSibling) {
      gridEl.insertBefore(wrapper, lastInRow.nextSibling);
    } else {
      gridEl.appendChild(wrapper);
    }

    cardEl.classList.add("active");
    const dd = { item, cardEl, gridEl, rowTop, el: wrapper, pointerEl: pointer };
    state.dropdown = dd;
    positionDropdownPointer(dd, false);
    wrapper.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function hideLibraryDropdown() {
    if (!state.dropdown) return;
    if (state.dropdown.cardEl) state.dropdown.cardEl.classList.remove("active");
    if (state.dropdown.el) state.dropdown.el.remove();
    state.dropdown = null;
  }

  async function promptOpenScore(targetMode = "practice") {
    pendingOpenMode = targetMode;
    if (isRemoteOrMobile()) {
      const picker = document.getElementById("mobileFileInput");
      picker.value = "";
      picker.click();
      return;
    }
    const res = await api("/api/dialog/open", { method: "POST", body: { kind: "score" } });
    if (res.path) await openScorePath(res.path, targetMode);
  }

  let pendingOpenMode = "practice";

  async function openScorePath(path, targetMode = "practice") {
    pendingOpenMode = targetMode;
    showLoading("Opening score...", { cancellable: true });
    try {
      const res = await api("/api/score/open", { method: "POST", body: { path } });
      if (res.error) { hideLoading(); toast(res.error, "error"); return; }
      if (res.async) { showLoading(res.message || "Recognizing score...", { cancellable: true }); return; }
      hideLoading();
      if (res.library) { state.library = res.library; renderLibrary(); }
      applyLoadedSheet(res.sheet, targetMode);
    } catch (err) {
      hideLoading();
      toast(`Could not open score: ${err.message}`, "error");
    }
  }

  async function uploadDroppedFile(file) {
    pendingOpenMode = state.activeView === "home" ? "practice" : state.workspaceMode;
    showLoading(`Loading ${file.name}...`, { cancellable: true });
    try {
      const resp = await fetch("/api/upload", {
        method: "POST",
        headers: { "X-Filename": encodeURIComponent(file.name) },
        body: file,
      });
      const res = await resp.json();
      if (res.error) { hideLoading(); toast(res.error, "error"); return; }
      if (res.async) { showLoading(res.message || "Recognizing scan...", { cancellable: true }); return; }
      hideLoading();
      if (res.library) { state.library = res.library; renderLibrary(); }
      applyLoadedSheet(res.sheet, pendingOpenMode === "compose" ? "practice" : pendingOpenMode);
    } catch (err) {
      hideLoading();
      toast(`Upload failed: ${err.message}`, "error");
    }
  }

  function applyLoadedSheet(sheet, targetMode = "practice") {
    state.sheet = sheet;
    state.practiceStartQuarter = 0;
    state.practiceQuarter = null;
    state.practiceMarks = [];

    const onsetsMap = new Map();
    const noteIdByQuarterPitch = new Map();
    sheet.pages.forEach((page, pageIdx) => {
      for (const [q, x, y, w, pitch, noteId] of page.note_positions || []) {
        if (!onsetsMap.has(q)) onsetsMap.set(q, []);
        onsetsMap.get(q).push({ pageIdx, x, y, w, pitch, noteId });
        if (pitch !== null && pitch !== undefined && noteId) {
          const key = `${Math.round(q * 1000)}:${pitch}`;
          if (!noteIdByQuarterPitch.has(key)) noteIdByQuarterPitch.set(key, []);
          noteIdByQuarterPitch.get(key).push({ pageIdx, noteId });
        }
      }
    });
    sheet._onsets = Array.from(onsetsMap.keys()).sort((a, b) => a - b);
    sheet._onsetsMap = onsetsMap;
    sheet._noteIdMap = noteIdByQuarterPitch;

    const pill = document.getElementById("topbarScorePill");
    pill.textContent = sheet.title;
    pill.classList.remove("hidden");
    document.getElementById("docStateBadge").textContent = sheet.recognized ? "Recognized" : "Loaded";
    document.getElementById("docTitle").textContent = sheet.title;
    const pCount = sheet.pages.length;
    document.getElementById("docMeta").textContent = `${pCount} ${pCount === 1 ? "page" : "pages"}, ${sheet.note_count} notes`;
    document.getElementById("btnSaveMusicXml").disabled = false;
    document.getElementById("btnMobSaveXml").disabled = false;

    if (window.innerWidth <= 860 && sheet.pages?.[0]?.width) {
      const avail = Math.max(240, window.innerWidth - 24);
      state.zoom = Math.max(0.32, Math.min(1.0, Math.round((avail / sheet.pages[0].width) * 20) / 20));
      document.getElementById("btnZoomReset").textContent = `${Math.round(state.zoom * 100)}%`;
    }

    renderScorePages();
    renderLibrary();
    setWorkspaceMode(targetMode);
  }

  function escapeHtml(str) {
    return String(str).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function renderBlankSheet() {
    const container = document.getElementById("scorePages");
    container.innerHTML = `
      <div class="blank-sheet">
        <h2>${escapeHtml(document.getElementById("composeTitle").value || "Untitled composition")}</h2>
        ${Array.from({ length: 5 }, () => `<div class="blank-staff"><span></span><span></span><span></span><span></span><span></span></div>`).join("")}
      </div>
    `;
    document.getElementById("docStateBadge").textContent = "New sheet";
    document.getElementById("docTitle").textContent = "Untitled score";
    document.getElementById("docMeta").textContent = "Blank piano sheet";
  }

  function renderScorePages() {
    const container = document.getElementById("scorePages");
    container.innerHTML = "";
    if (!state.sheet) { renderBlankSheet(); return; }

    state.sheet.pages.forEach((page, pageIdx) => {
      const card = document.createElement("div");
      card.className = "score-page-card" + (state.workspaceMode === "practice" ? " seekable" : "");
      card.dataset.pageIdx = String(pageIdx);
      const cardW = Math.round(page.width * state.zoom);
      const cardH = Math.round(page.height * state.zoom);
      card.style.width = `${cardW}px`;
      card.style.height = `${cardH}px`;

      if (pageIdx === 0 && state.sheet.title) {
        const titleEl = document.createElement("div");
        titleEl.className = "score-page-title";
        titleEl.style.fontSize = `${Math.max(13, Math.round(24 * state.zoom))}px`;
        titleEl.style.top = `${Math.round(24 * state.zoom)}px`;
        titleEl.textContent = state.sheet.title;
        card.appendChild(titleEl);
      }

      const svgWrap = document.createElement("div");
      svgWrap.innerHTML = page.svg;
      const svgEl = svgWrap.querySelector("svg");
      if (svgEl) {
        svgEl.style.width = `${cardW}px`;
        svgEl.style.height = `${cardH}px`;
        card.appendChild(svgEl);
      }

      const hoverRect = document.createElement("div");
      hoverRect.className = "measure-hover-rect";
      card.appendChild(hoverRect);

      const cursor = document.createElement("div");
      cursor.className = "score-cursor-bar";
      card.appendChild(cursor);

      const marksLayer = document.createElement("div");
      marksLayer.className = "marks-layer";
      card.appendChild(marksLayer);

      const measures = page.measures || [];
      card.addEventListener("mousemove", (e) => {
        const r = card.getBoundingClientRect();
        const mx = (e.clientX - r.left) / state.zoom;
        const my = (e.clientY - r.top) / state.zoom;
        let hit = null;
        for (const m of measures) {
          const [x1, y1, x2, y2] = m.bounds;
          if (my >= y1 && my <= y2 && mx >= x1 && mx <= x2) { hit = m; break; }
        }
        if (hit) {
          const [x1, y1, x2, y2] = hit.bounds;
          hoverRect.style.left = `${x1 * state.zoom}px`;
          hoverRect.style.top = `${y1 * state.zoom}px`;
          hoverRect.style.width = `${(x2 - x1) * state.zoom}px`;
          hoverRect.style.height = `${(y2 - y1) * state.zoom}px`;
          hoverRect.classList.add("visible");
          card._hoveredMeasure = hit;
        } else {
          hoverRect.classList.remove("visible");
          card._hoveredMeasure = null;
        }
      });

      card.addEventListener("mouseleave", () => {
        hoverRect.classList.remove("visible");
        card._hoveredMeasure = null;
      });

      card.addEventListener("click", () => {
        const m = card._hoveredMeasure;
        if (m && m.qstamp !== undefined && state.workspaceMode === "practice") {
          seekPracticeTo(m.qstamp, m.number);
        }
      });

      container.appendChild(card);
    });

    if (state.practiceQuarter !== null) updateScoreCursor(state.practiceQuarter, false);
    if (state.practiceMarks.length) applyMidiMarks(state.practiceMarks);
  }

  function setZoom(nextZoom) {
    const clamped = Math.max(0.3, Math.min(2.5, Math.round(nextZoom * 20) / 20));
    if (clamped === state.zoom) return;
    state.zoom = clamped;
    document.getElementById("btnZoomReset").textContent = `${Math.round(clamped * 100)}%`;
    const mobReset = document.getElementById("btnMobZoomReset");
    if (mobReset) mobReset.textContent = `${Math.round(clamped * 100)}%`;
    if (!state.sheet) return;
    document.querySelectorAll(".score-page-card").forEach((card, idx) => {
      const page = state.sheet.pages[idx];
      if (!page) return;
      const w = Math.round(page.width * state.zoom);
      const h = Math.round(page.height * state.zoom);
      card.style.width = `${w}px`;
      card.style.height = `${h}px`;
      const svg = card.querySelector("svg");
      if (svg) { svg.style.width = `${w}px`; svg.style.height = `${h}px`; }
      const titleEl = card.querySelector(".score-page-title");
      if (titleEl) {
        titleEl.style.fontSize = `${Math.max(13, Math.round(24 * state.zoom))}px`;
        titleEl.style.top = `${Math.round(24 * state.zoom)}px`;
      }
    });
    if (state.practiceQuarter !== null) updateScoreCursor(state.practiceQuarter, false);
    if (state.practiceMarks.length) applyMidiMarks(state.practiceMarks);
  }

  async function refreshPracticeDevices() {
    const sel = document.getElementById("practiceDevice");
    const hint = document.getElementById("practiceDeviceHint");
    hint.textContent = t("Scanning input devices...");
    const res = await api(`/api/devices?input_type=${state.practiceInput}`);
    const devs = res.devices || [];
    sel.innerHTML = "";
    const addOpt = (label, value) => {
      const o = document.createElement("option");
      o.textContent = label;
      o.value = value;
      sel.appendChild(o);
    };
    addOpt(t("Default"), "Default");
    if (state.practiceInput === "midi") addOpt(t("Computer keyboard"), "Computer keyboard");
    for (const d of devs) addOpt(d.label, String(d.value));

    if (state.practiceInput === "midi" && devs.length === 0) {
      sel.value = "Computer keyboard";
      hint.textContent = "A S D F G H J K: white | W E T Y U: black | Z / X: octave";
    } else if (devs.length > 0) {
      hint.textContent = `${devs.length} input device(s) found`;
    } else {
      hint.textContent = res.error || t("No input devices detected. You can still match a performance file.");
    }
    document.getElementById("chkPracticeSound").disabled = state.practiceInput !== "midi";
  }

  async function startPracticeLive(performanceFile = null) {
    if (!state.sheet || !state.sheet.score_file) { toast("Open a score first.", "error"); return; }
    clearMidiMarks();
    const device = document.getElementById("practiceDevice").value;
    const playSound = document.getElementById("chkPracticeSound").checked;
    const res = await api("/api/match/start", {
      method: "POST",
      body: {
        score_file: state.sheet.score_file,
        input_type: state.practiceInput,
        device,
        performance_file: performanceFile,
        play_sound: playSound,
        start_quarter: state.practiceStartQuarter || 0,
      },
    });
    if (res.error) { toast(res.error, "error"); return; }
    state.practiceRunning = true;
    setPracticeButtons(true);
    document.getElementById("practiceStatus").textContent = performanceFile
      ? "Matching performance file..."
      : "Starting live follower...";
  }

  async function stopPractice() {
    await api("/api/match/stop", { method: "POST", body: {} });
    state.practiceRunning = false;
    setPracticeButtons(false);
    document.getElementById("practiceStatus").textContent = "Stopped. Click any measure or press Start live.";
  }

  function setPracticeButtons(running) {
    document.getElementById("btnMatchStart").disabled = running;
    document.getElementById("btnMatchFile").disabled = running;
    document.getElementById("btnMatchStop").disabled = !running;
    document.getElementById("practiceDevice").disabled = running;
  }

  async function seekPracticeTo(quarter, measureNumber) {
    state.practiceStartQuarter = quarter;
    updateScoreCursor(quarter, false);
    clearMidiMarks();
    document.getElementById("practiceStatus").textContent = `Starting from measure ${measureNumber}`;
    if (state.practiceRunning) await api("/api/match/seek", { method: "POST", body: { quarter } });
  }

  function findNearestOnset(quarter) {
    const onsets = state.sheet?._onsets;
    if (!onsets || !onsets.length) return null;
    let lo = 0, hi = onsets.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (onsets[mid] < quarter - 0.001) lo = mid + 1;
      else hi = mid;
    }
    if (lo > 0 && onsets[lo] - quarter > 0.001) lo -= 1;
    return onsets[lo];
  }

  function updateScoreCursor(quarter, shouldFollow = true) {
    state.practiceQuarter = quarter;
    const cards = document.querySelectorAll(".score-page-card");
    cards.forEach((c) => {
      const bar = c.querySelector(".score-cursor-bar");
      if (bar) bar.style.transform = "translate3d(-9999px, 0, 0)";
    });
    if (!state.sheet || quarter === null) return;
    const onset = findNearestOnset(quarter);
    if (onset === null) return;
    const entries = state.sheet._onsetsMap.get(onset);
    if (!entries || !entries.length) return;

    const first = entries[0];
    const page = state.sheet.pages[first.pageIdx];
    const card = cards[first.pageIdx];
    if (!page || !card) return;

    let top = Math.min(...entries.map((e) => e.y)) - 34;
    let bottom = Math.max(...entries.map((e) => e.y)) + 34;
    for (const m of page.measures || []) {
      const [x1, y1, x2, y2] = m.bounds;
      if (first.x >= x1 - 4 && first.x <= x2 + 4 && first.y >= y1 - 24 && first.y <= y2 + 24) {
        top = y1 - 10; bottom = y2 + 10; break;
      }
    }

    const x = (first.x - (first.w || 8) * 0.6) * state.zoom;
    const y = top * state.zoom;
    const h = Math.max(24, (bottom - top) * state.zoom);

    const bar = card.querySelector(".score-cursor-bar");
    if (bar) {
      bar.classList.toggle("wrong", state.practiceWrong);
      bar.style.height = `${h}px`;
      bar.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    }

    if (shouldFollow && document.getElementById("chkFollow").checked) {
      const vp = document.getElementById("scoreViewport");
      const targetTop = card.offsetTop + y - vp.clientHeight * 0.32;
      if (Math.abs(vp.scrollTop - targetTop) > 70) {
        vp.scrollTo({ top: Math.max(0, targetTop), behavior: "smooth" });
      }
    }
  }

  function clearMidiMarks() {
    state.practiceMarks = [];
    document.querySelectorAll(".score-page-card svg .cantatio-missed").forEach((el) =>
      el.classList.remove("cantatio-missed")
    );
    document.querySelectorAll(".score-page-card .marks-layer").forEach((el) => (el.innerHTML = ""));
  }

  function applyMidiMarks(marks) {
    clearMidiMarks();
    state.practiceMarks = marks || [];
    if (!state.sheet) return;
    const cards = document.querySelectorAll(".score-page-card");
    const extrasByOnset = new Map();

    for (const [quarter, pitch, kind] of state.practiceMarks) {
      const onset = findNearestOnset(quarter);
      if (onset === null) continue;
      if (kind === "missing") {
        const matches = state.sheet._noteIdMap.get(`${Math.round(onset * 1000)}:${pitch}`) || [];
        for (const { pageIdx, noteId } of matches) {
          const el = cards[pageIdx]?.querySelector(`svg #${CSS.escape(noteId)}`);
          if (el) el.classList.add("cantatio-missed");
        }
      } else {
        if (!extrasByOnset.has(onset)) extrasByOnset.set(onset, []);
        extrasByOnset.get(onset).push(pitch);
      }
    }

    for (const [onset, pitches] of extrasByOnset.entries()) {
      const entries = state.sheet._onsetsMap.get(onset);
      if (!entries || !entries.length) continue;
      const first = entries[0];
      const layer = cards[first.pageIdx]?.querySelector(".marks-layer");
      if (!layer) continue;
      pitches.forEach((p, row) => {
        const tag = document.createElement("div");
        tag.className = "extra-note-tag";
        tag.textContent = `+${pitchName(p)}`;
        tag.style.left = `${first.x * state.zoom}px`;
        tag.style.top = `${(first.y - 26) * state.zoom - row * 16}px`;
        layer.appendChild(tag);
      });
    }
  }

  function buildComposeKeyboard() {
    const dock = document.getElementById("composePianoKeys");
    dock.innerHTML = "";
    // Show an octave on either side of middle C without moving the A–K shortcuts.
    const middle = 60 + state.composeOctaveShift;
    const base = middle - 12;
    document.getElementById("composeOctaveLabel").textContent = pitchName(middle);

    const whiteOffsets = [0, 2, 4, 5, 7, 9, 11, 12, 14, 16, 17, 19, 21, 23, 24];
    const keyHintByOffset = Object.fromEntries(Object.entries(KEY_TO_MIDI).map(
      ([key, note]) => [note + state.composeOctaveShift - base, key.toUpperCase()]
    ));
    const blackAfterWhite = { 0: 1, 1: 3, 3: 6, 4: 8, 5: 10, 7: 13, 8: 15, 10: 18, 11: 20, 12: 22 };

    const totalW = whiteOffsets.length;
    whiteOffsets.forEach((off, idx) => {
      const midi = base + off;
      const el = document.createElement("div");
      el.className = "pkey-white";
      el.dataset.midi = String(midi);
      el.innerHTML = `<span>${keyHintByOffset[off] || ""}</span><span>${pitchName(midi)}</span>`;
      bindPianoKeyPointer(el, midi);
      dock.appendChild(el);

      if (blackAfterWhite[idx] !== undefined) {
        const bOff = blackAfterWhite[idx];
        const bMidi = base + bOff;
        const bEl = document.createElement("div");
        bEl.className = "pkey-black";
        bEl.dataset.midi = String(bMidi);
        bEl.style.left = `${((idx + 0.68) / totalW) * 100}%`;
        bEl.style.width = `${(0.64 / totalW) * 100}%`;
        bEl.textContent = keyHintByOffset[bOff] || "";
        bindPianoKeyPointer(bEl, bMidi);
        dock.appendChild(bEl);
      }
    });
  }

  function bindPianoKeyPointer(el, midi) {
    el.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      try { el.setPointerCapture(e.pointerId); } catch (_) {}
      handleComposeNote("note_on", midi, 95);
    });
    const up = () => handleComposeNote("note_off", midi, 0);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
  }

  function shiftOctave(delta) {
    state.composeOctaveShift = Math.max(-36, Math.min(36, state.composeOctaveShift + delta));
    buildComposeKeyboard();
  }

  async function refreshComposeDevices() {
    const sel = document.getElementById("composeDevice");
    const res = await api("/api/devices?input_type=midi");
    const ports = (res.devices || []).map((d) => d.label);
    sel.innerHTML = "";
    for (const name of ["Computer keyboard", ...ports]) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      sel.appendChild(opt);
    }
    if (ports.length) {
      sel.value = ports[0];
      await api("/api/midi/open", { method: "POST", body: { device: ports[0] } });
    }
  }

  function startComposeRecording(nowSec = performance.now() / 1000) {
    state.composeRecording = true;
    state.composeOrigin = nowSec;
    state.composeNotes = [];
    state.composeHeld.clear();
    document.getElementById("btnComposeRecord").textContent = "Stop";
    document.getElementById("composeStatus").textContent = "Recording... play notes, then click Stop to engrave.";
    document.getElementById("composeNoteCount").textContent = "0 notes";
    syncComposeMetronome();
  }

  function composeBpm() {
    return Math.max(30, Math.min(300, parseFloat(document.getElementById("composeBpm").value) || 100));
  }

  async function stopComposeRecording() {
    if (!state.composeRecording) return;
    const now = performance.now() / 1000;
    for (const [pitch, startRel] of state.composeHeld.entries()) {
      state.composeNotes.push([pitch, startRel, now - state.composeOrigin]);
    }
    state.composeHeld.clear();
    state.composeRecording = false;
    stopComposeMetronome();
    document.getElementById("btnComposeRecord").textContent = t("Record");

    if (!state.composeNotes.length) {
      document.getElementById("composeStatus").textContent = "No notes recorded yet.";
      return;
    }

    document.getElementById("composeStatus").textContent = "Engraving your composition...";
    const bpm = composeBpm();
    const title = document.getElementById("composeTitle").value.trim() || "Piano recording";
    const res = await api("/api/compose/engrave", {
      method: "POST",
      body: { notes: state.composeNotes, bpm, title },
    });
    if (res.error) { toast(res.error, "error"); return; }
    applyLoadedSheet(res.sheet, "compose");
    document.getElementById("composeStatus").textContent =
      `Engraved ${state.composeNotes.length} notes! Click Save MusicXML to keep it in your library.`;
  }

  function stopComposeIfActive() {
    stopComposeMetronome();
    synth.releaseAll();
    if (state.workspaceMode === "compose") api("/api/midi/close", { method: "POST", body: {} }).catch(() => {});
  }

  function syncComposeMetronome() {
    stopComposeMetronome();
    if (!document.getElementById("chkComposeMetro").checked) return;
    const bpm = composeBpm();
    let beat = 0;
    synth.playClick(0.45, true);
    state.composeMetroTimer = setInterval(() => {
      beat = (beat + 1) % 4;
      synth.playClick(0.45, beat === 0);
    }, (60 / bpm) * 1000);
  }

  function stopComposeMetronome() {
    if (state.composeMetroTimer !== null) {
      clearInterval(state.composeMetroTimer);
      state.composeMetroTimer = null;
    }
  }

  function handleComposeNote(type, pitch, velocity = 80) {
    const keyEl = document.querySelector(`#composePianoKeys [data-midi="${pitch}"]`);
    if (type === "note_on" && velocity > 0) {
      if (keyEl) keyEl.classList.add("active");
      if (document.getElementById("chkComposeSound").checked) synth.press(pitch, velocity / 127);
      const now = performance.now() / 1000;
      if (!state.composeRecording) startComposeRecording(now);
      state.composeHeld.set(pitch, now - state.composeOrigin);
      document.getElementById("composeStatus").textContent = `Recording • Last note: ${pitchName(pitch)}`;
    } else {
      if (keyEl) keyEl.classList.remove("active");
      synth.release(pitch);
      if (state.composeRecording && state.composeHeld.has(pitch)) {
        const startRel = state.composeHeld.get(pitch);
        state.composeHeld.delete(pitch);
        state.composeNotes.push([pitch, startRel, performance.now() / 1000 - state.composeOrigin]);
        document.getElementById("composeNoteCount").textContent = `${state.composeNotes.length} notes`;
      }
    }
  }

  function connectEvents() {
    const es = new EventSource("/api/events");
    es.addEventListener("score_progress", (e) => {
      const info = JSON.parse(e.data);
      showLoading(info.message || "Processing...", {
        cancellable: true, completed: info.completed ?? null, total: info.total ?? null,
      });
    });
    es.addEventListener("score_ready", (e) => {
      const data = JSON.parse(e.data);
      hideLoading();
      if (data.library) { state.library = data.library; renderLibrary(); }
      applyLoadedSheet(data.sheet, pendingOpenMode);
      toast("Score recognized and loaded!", "success");
    });
    es.addEventListener("score_cancelled", () => { hideLoading(); toast("Import cancelled."); });
    es.addEventListener("score_error", (e) => {
      const data = JSON.parse(e.data);
      hideLoading();
      toast(data.error || "Could not recognize score.", "error");
    });
    es.addEventListener("match_event", (e) => {
      const { kind, value } = JSON.parse(e.data);
      if (kind === "status") document.getElementById("practiceStatus").textContent = value;
      else if (kind === "quarter") updateScoreCursor(value, true);
      else if (kind === "wrong_note") {
        state.practiceWrong = Boolean(value);
        if (state.practiceQuarter !== null) updateScoreCursor(state.practiceQuarter, false);
      } else if (kind === "midi_marks") applyMidiMarks(value);
      else if (kind === "clear_marks") clearMidiMarks();
      else if (kind === "complete") {
        state.practiceRunning = false;
        setPracticeButtons(false);
        document.getElementById("practiceStatus").textContent = "Performance complete!";
        toast("Practice session complete!", "success");
      } else if (kind === "error") {
        state.practiceRunning = false;
        setPracticeButtons(false);
        document.getElementById("practiceStatus").textContent = value;
        toast(value, "error");
      }
    });
    es.addEventListener("midi_event", (e) => {
      const msg = JSON.parse(e.data);
      if (state.workspaceMode === "falling") {
        falling.handleNoteInput(msg.type, msg.note, msg.velocity);
      } else if (state.workspaceMode === "compose") {
        handleComposeNote(msg.type, msg.note, msg.velocity);
      } else if (state.workspaceMode === "practice" && document.getElementById("chkPracticeSound").checked) {
        if (msg.type === "note_on" && msg.velocity > 0) synth.press(msg.note, msg.velocity / 127);
        else synth.release(msg.note);
      }
    });
  }

  function isTypingInInput(target) {
    return target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
  }

  function setupGlobalEvents() {
    // Disable web-browser feel: suppress default context menu outside text inputs.
    window.addEventListener("contextmenu", (e) => {
      if (!isTypingInInput(e.target)) e.preventDefault();
    });

    window.addEventListener("keydown", (e) => {
      // Block browser-only shortcuts (print, find, reload, history nav).
      const lower = e.key.toLowerCase();
      if ((e.ctrlKey && ["p", "f", "g", "r", "u"].includes(lower)) ||
          (e.altKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) ||
          ["F3", "F5", "F7"].includes(e.key)) {
        e.preventDefault();
        return;
      }
      if (e.key === "F11") {
        e.preventDefault();
        api("/api/window/fullscreen", { method: "POST", body: {} }).catch(() => {});
        return;
      }
      if (e.ctrlKey && lower === "o") {
        e.preventDefault();
        promptOpenScore(state.activeView === "home" ? "practice" : state.workspaceMode);
        return;
      }
      if (e.ctrlKey && e.key === ",") { e.preventDefault(); setView("settings"); return; }
      if (e.key === "Escape") {
        if (confirmResolver) { closeConfirmDialog(false); return; }
        closeMobileDrawers();
        document.getElementById("mobileModal").classList.add("hidden");
        hideLibraryDropdown();
        document.getElementById("infoModal").classList.add("hidden");
        return;
      }
      if (e.key === "Delete" && state.activeView === "home" && state.dropdown) {
        e.preventDefault();
        deleteLibraryItem(state.dropdown.item);
        return;
      }
      if (isTypingInInput(e.target) || e.ctrlKey || e.altKey || e.metaKey || e.repeat) return;

      const k = e.key.toLowerCase();
      if (k === "z" || k === "x") {
        if (["compose", "falling", "practice"].includes(state.workspaceMode)) {
          state.composeOctaveShift = Math.max(-36, Math.min(36, state.composeOctaveShift + (k === "x" ? 12 : -12)));
          buildComposeKeyboard();
          toast(`Octave: ${pitchName(60 + state.composeOctaveShift)}`);
        }
        return;
      }

      if (KEY_TO_MIDI[k] === undefined) return;
      const midi = KEY_TO_MIDI[k] + state.composeOctaveShift;
      if (state.heldComputerKeys.has(k)) return;
      state.heldComputerKeys.set(k, midi);

      if (state.workspaceMode === "falling" && document.getElementById("fallDevice").value === "Computer keyboard") {
        e.preventDefault();
        falling.handleNoteInput("note_on", midi, 90);
      } else if (state.workspaceMode === "compose") {
        e.preventDefault();
        handleComposeNote("note_on", midi, 90);
      } else if (state.workspaceMode === "practice" && document.getElementById("practiceDevice").value === "Computer keyboard") {
        e.preventDefault();
        if (document.getElementById("chkPracticeSound").checked) synth.press(midi, 0.78);
        if (state.practiceRunning) api("/api/match/key", { method: "POST", body: { type: "note_on", note: midi, velocity: 85 } });
      }
    });

    window.addEventListener("keyup", (e) => {
      const k = e.key.toLowerCase();
      if (!state.heldComputerKeys.has(k)) return;
      const midi = state.heldComputerKeys.get(k);
      state.heldComputerKeys.delete(k);

      if (state.workspaceMode === "falling") falling.handleNoteInput("note_off", midi, 0);
      else if (state.workspaceMode === "compose") handleComposeNote("note_off", midi, 0);
      else if (state.workspaceMode === "practice") {
        synth.release(midi);
        if (state.practiceRunning) api("/api/match/key", { method: "POST", body: { type: "note_off", note: midi, velocity: 0 } });
      }
    });

    document.getElementById("scoreViewport").addEventListener("wheel", (e) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      setZoom(state.zoom + (e.deltaY < 0 ? 0.1 : -0.1));
    }, { passive: false });

    let dragDepth = 0;
    const dropOverlay = document.getElementById("dropOverlay");
    window.addEventListener("dragenter", (e) => { e.preventDefault(); dragDepth++; dropOverlay.classList.remove("hidden"); });
    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) dropOverlay.classList.add("hidden");
    });
    window.addEventListener("drop", (e) => {
      e.preventDefault(); dragDepth = 0; dropOverlay.classList.add("hidden");
      const file = e.dataTransfer?.files?.[0];
      if (file) uploadDroppedFile(file);
    });

    window.addEventListener("click", () => {
      if (state.dropdown) hideLibraryDropdown();
    });

    window.addEventListener("resize", () => {
      if (!state.dropdown) return;
      const { item, cardEl, gridEl } = state.dropdown;
      if (!cardEl || !cardEl.isConnected) { hideLibraryDropdown(); return; }
      // If responsive grid reflowed into different columns, re-insert under the card's new row.
      const newTop = cardEl.offsetTop;
      if (Math.abs(newTop - state.dropdown.rowTop) > 4) {
        hideLibraryDropdown();
        toggleLibraryDropdown(item, cardEl, gridEl);
      } else {
        positionDropdownPointer(state.dropdown, false);
      }
    });
  }

  function bindControls() {
    document.getElementById("btnLogo").addEventListener("click", () => setView("home"));
    document.getElementById("btnHome").addEventListener("click", () => setView("home"));
    document.getElementById("btnSettings").addEventListener("click", () => setView("settings"));
    document.getElementById("btnMobileDrawer").addEventListener("click", toggleMobileDrawer);
    document.getElementById("drawerBackdrop").addEventListener("click", closeMobileDrawers);
    document.getElementById("mobileFileInput").addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (file) uploadDroppedFile(file);
    });

    // Desktop -> Mobile Access Modal (QR Code + APK Download Mode)
    const btnMobile = document.getElementById("btnMobile");
    if (!["127.0.0.1", "localhost", "::1"].includes(window.location.hostname)) {
      btnMobile.classList.add("hidden");
    }
    let lastMobileStatus = null;
    let mobileQrMode = "app";

    function renderMobileModalStatus(res) {
      lastMobileStatus = res;
      const qrBox = document.getElementById("mobileQrBox");
      const urlInput = document.getElementById("mobileUrlText");
      const httpsBtn = document.getElementById("btnMobileHttps");
      const tip = document.getElementById("mobileInstallTip");
      const hasHttps = Boolean(res.https_url);

      if (mobileQrMode === "apk") {
        if (res.apk_ready && res.apk_url) {
          urlInput.value = res.apk_url;
          qrBox.innerHTML = res.apk_qr_svg || "";
          tip.textContent = "Scan this QR code on Android to directly download and install Cantatio.apk.";
        } else {
          urlInput.value = "Project/assets/Cantatio.apk not found yet";
          qrBox.innerHTML = `<span class="muted tiny" style="text-align:center;padding:8px">Push to GitHub → Actions → Build Cantatio Android APK → place Cantatio.apk in Project/assets/</span>`;
          tip.textContent = "Once Cantatio.apk is placed in Project/assets/Cantatio.apk, this QR will directly download the APK to Android.";
        }
      } else {
        urlInput.value = res.url || "";
        qrBox.innerHTML = res.qr_svg || "";
        tip.textContent = "Scan on Android or iOS to connect. In Cantatio Android APK, enter this URL once to link.";
      }

      document.getElementById("mobileServerBadge").textContent = hasHttps ? "HTTPS Active (4G/5G)" : "Active on Wi-Fi";
      httpsBtn.textContent = hasHttps ? "Switch back to local Wi-Fi link" : "Enable HTTPS link (1-tap Install App & 4G/5G)";
      httpsBtn.dataset.httpsActive = hasHttps ? "1" : "0";
    }

    document.querySelectorAll("#mobileQrMode .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        document.querySelectorAll("#mobileQrMode .seg-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        mobileQrMode = b.dataset.qrmode;
        if (lastMobileStatus) renderMobileModalStatus(lastMobileStatus);
      });
    });

    btnMobile.addEventListener("click", async () => {
      const modal = document.getElementById("mobileModal");
      document.getElementById("mobileQrBox").innerHTML = `<span class="muted small">Starting...</span>`;
      document.getElementById("mobileUrlText").value = "Starting mobile server...";
      modal.classList.remove("hidden");
      const res = await api("/api/mobile/start", { method: "POST", body: { port: 8765 } });
      if (res.error) { toast(res.error, "error"); return; }
      renderMobileModalStatus(res);
    });
    document.getElementById("btnMobileHttps").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const isHttps = btn.dataset.httpsActive === "1";
      btn.disabled = true;
      btn.textContent = isHttps ? "Stopping HTTPS link..." : "Creating secure HTTPS link...";
      try {
        const res = await api(isHttps ? "/api/mobile/tunnel/stop" : "/api/mobile/tunnel/start", { method: "POST", body: {} });
        if (res.error) {
          toast(res.error, "error");
          btn.textContent = "Enable HTTPS link (1-tap Install App & 4G/5G)";
          return;
        }
        renderMobileModalStatus(res);
        if (res.https_url) toast("HTTPS link ready!", "success");
      } finally {
        btn.disabled = false;
      }
    });
    document.getElementById("btnMobileClose").addEventListener("click", () =>
      document.getElementById("mobileModal").classList.add("hidden")
    );
    document.getElementById("mobileModal").addEventListener("click", (e) => {
      if (e.target.id === "mobileModal") e.target.classList.add("hidden");
    });
    document.getElementById("btnCopyMobileUrl").addEventListener("click", async () => {
      const val = document.getElementById("mobileUrlText").value;
      try { await navigator.clipboard.writeText(val); toast("Mobile link copied!", "success"); }
      catch (_) { document.getElementById("mobileUrlText").select(); document.execCommand("copy"); toast("Copied!", "success"); }
    });
    document.getElementById("btnMobileStop").addEventListener("click", async () => {
      await api("/api/mobile/stop", { method: "POST", body: {} });
      document.getElementById("mobileModal").classList.add("hidden");
      toast("Mobile Wi-Fi access turned off.");
    });
    document.getElementById("btnInfo").addEventListener("click", () => document.getElementById("infoModal").classList.remove("hidden"));
    document.getElementById("btnInfoClose").addEventListener("click", () => document.getElementById("infoModal").classList.add("hidden"));
    document.getElementById("infoModal").addEventListener("click", (e) => {
      if (e.target.id === "infoModal") e.target.classList.add("hidden");
    });
    document.getElementById("btnConfirmCancel").addEventListener("click", () => closeConfirmDialog(false));
    document.getElementById("btnConfirmOk").addEventListener("click", () => closeConfirmDialog(true));
    document.getElementById("confirmModal").addEventListener("click", (e) => {
      if (e.target.id === "confirmModal") closeConfirmDialog(false);
    });

    document.getElementById("btnHomeOpen").addEventListener("click", () => promptOpenScore("practice"));
    document.getElementById("btnTrySample").addEventListener("click", () => {
      if (state.library.sample) openScorePath(state.library.sample, "practice");
    });
    document.getElementById("btnHomeCompose").addEventListener("click", (e) => { e.stopPropagation(); setWorkspaceMode("compose"); });
    document.getElementById("homeComposeCard").addEventListener("click", () => setWorkspaceMode("compose"));

    document.getElementById("btnPracticeToFalling").addEventListener("click", () => setWorkspaceMode("falling"));
    document.getElementById("btnPracticeOpenScore").addEventListener("click", () => promptOpenScore("practice"));
    document.getElementById("btnComposeNewSheet").addEventListener("click", () => {
      state.sheet = null;
      document.getElementById("topbarScorePill").classList.add("hidden");
      document.getElementById("btnSaveMusicXml").disabled = true;
      renderBlankSheet();
      setWorkspaceMode("compose");
    });

    const triggerScoreSave = async () => {
      if (isRemoteOrMobile()) {
        window.location.href = "/api/score/download";
        return;
      }
      const res = await api("/api/score/save", { method: "POST", body: {} });
      if (res.error) toast(res.error, "error");
      else if (res.saved) {
        toast(`Saved MusicXML to ${res.saved}`, "success");
        if (res.library) { state.library = res.library; renderLibrary(); }
      }
    };

    document.getElementById("btnZoomIn").addEventListener("click", () => setZoom(state.zoom + 0.15));
    document.getElementById("btnZoomOut").addEventListener("click", () => setZoom(state.zoom - 0.15));
    document.getElementById("btnZoomReset").addEventListener("click", () => setZoom(1.0));
    document.getElementById("btnSaveMusicXml").addEventListener("click", triggerScoreSave);

    document.getElementById("btnMobZoomIn").addEventListener("click", () => setZoom(state.zoom + 0.12));
    document.getElementById("btnMobZoomOut").addEventListener("click", () => setZoom(state.zoom - 0.12));
    document.getElementById("btnMobZoomReset").addEventListener("click", () => {
      if (state.sheet?.pages?.[0]?.width) {
        setZoom((window.innerWidth - 24) / state.sheet.pages[0].width);
      } else {
        setZoom(1.0);
      }
    });
    document.getElementById("btnMobSaveXml").addEventListener("click", triggerScoreSave);
    document.getElementById("btnOctaveDown").addEventListener("click", () => shiftOctave(-12));
    document.getElementById("btnOctaveUp").addEventListener("click", () => shiftOctave(12));
    document.getElementById("btnFallingStart").addEventListener("click", closeMobileDrawers);
    document.getElementById("btnMatchStart").addEventListener("click", closeMobileDrawers);

    document.querySelectorAll("#practiceInputToggle .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#practiceInputToggle .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.practiceInput = btn.dataset.input;
        refreshPracticeDevices();
      });
    });
    document.getElementById("btnPracticeRefresh").addEventListener("click", refreshPracticeDevices);
    document.getElementById("btnMatchStart").addEventListener("click", () => startPracticeLive(null));
    document.getElementById("btnMatchFile").addEventListener("click", async () => {
      const pick = await api("/api/dialog/open", {
        method: "POST", body: { kind: "performance", input_type: state.practiceInput },
      });
      if (pick.path) startPracticeLive(pick.path);
    });
    document.getElementById("btnMatchStop").addEventListener("click", stopPractice);
    document.getElementById("chkPracticeSound").addEventListener("change", (e) => {
      if (state.practiceRunning) api("/api/match/sound", { method: "POST", body: { enabled: e.target.checked } });
    });

    document.getElementById("btnFallDone").addEventListener("click", () => setWorkspaceMode("practice"));
    document.getElementById("btnFallToPractice").addEventListener("click", () => setWorkspaceMode("practice"));

    document.getElementById("btnComposeBpmDown").addEventListener("click", () => {
      const el = document.getElementById("composeBpm");
      el.value = String(Math.max(30, (parseInt(el.value, 10) || 100) - 5));
      if (state.composeMetroTimer) syncComposeMetronome();
    });
    document.getElementById("btnComposeBpmUp").addEventListener("click", () => {
      const el = document.getElementById("composeBpm");
      el.value = String(Math.min(300, (parseInt(el.value, 10) || 100) + 5));
      if (state.composeMetroTimer) syncComposeMetronome();
    });
    document.getElementById("btnComposeRecord").addEventListener("click", () => {
      if (state.composeRecording) stopComposeRecording();
      else startComposeRecording();
    });
    document.getElementById("btnComposeClear").addEventListener("click", () => {
      state.composeRecording = false; state.composeNotes = []; state.composeHeld.clear();
      stopComposeMetronome();
      document.getElementById("btnComposeRecord").textContent = t("Record");
      document.getElementById("composeNoteCount").textContent = "0 notes";
      document.getElementById("composeStatus").textContent = "Composition cleared.";
      renderBlankSheet();
    });
    document.getElementById("btnComposeRefresh").addEventListener("click", refreshComposeDevices);
    document.getElementById("composeDevice").addEventListener("change", async (e) => {
      if (e.target.value === "Computer keyboard") await api("/api/midi/close", { method: "POST", body: {} });
      else await api("/api/midi/open", { method: "POST", body: { device: e.target.value } });
    });
    document.getElementById("chkComposeMetro").addEventListener("change", syncComposeMetronome);
    document.getElementById("btnComposeSave").addEventListener("click", async () => {
      if (state.composeRecording) await stopComposeRecording();
      if (!state.composeNotes.length) { toast("Record at least one note before saving.", "error"); return; }
      const bpm = composeBpm();
      const title = document.getElementById("composeTitle").value.trim() || "Piano recording";
      if (isRemoteOrMobile()) {
        // Also save to host library & download .musicxml directly to the mobile device!
        await api("/api/compose/save", {
          method: "POST", body: { notes: state.composeNotes, bpm, title, ask_path: false },
        });
        const resp = await fetch("/api/compose/download", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ notes: state.composeNotes, bpm, title }),
        });
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${title.replace(/[<>:"/\\|?*]+/g, "_")}.musicxml`;
        a.click();
        URL.revokeObjectURL(url);
        toast("MusicXML downloaded to your device!", "success");
        return;
      }
      const res = await api("/api/compose/save", {
        method: "POST", body: { notes: state.composeNotes, bpm, title, ask_path: true },
      });
      if (res.error) toast(res.error, "error");
      else if (res.saved) {
        toast(`Composition saved to ${res.saved}`, "success");
        if (res.library) { state.library = res.library; renderLibrary(); }
      }
    });

    document.getElementById("btnSettingsDone").addEventListener("click", () => setView(state.previousView));
    document.querySelectorAll("[data-theme-choice]").forEach((btn) =>
      btn.addEventListener("click", () => updateSettings({ theme: btn.dataset.themeChoice }))
    );
    document.querySelectorAll("[data-size-choice]").forEach((btn) =>
      btn.addEventListener("click", () => updateSettings({ text_size: btn.dataset.sizeChoice }))
    );
    document.querySelectorAll("[data-lang-choice]").forEach((btn) =>
      btn.addEventListener("click", () => updateSettings({ language: btn.dataset.langChoice }))
    );

    document.getElementById("btnCancelLoad").addEventListener("click", () => {
      api("/api/score/cancel", { method: "POST", body: {} });
      hideLoading();
    });
  }

  async function init() {
    bindControls();
    setupPwaInstall();
    setupGlobalEvents();
    buildComposeKeyboard();
    connectEvents();

    const boot = await api("/api/bootstrap");
    if (boot.settings) state.settings = boot.settings;
    if (boot.labels) state.labels = boot.labels;
    if (boot.library) state.library = boot.library;
    applySettingsToDOM();
    renderLibrary();
    setView("home");

    const splash = document.getElementById("splashScreen");
    if (splash) {
      splash.classList.add("fade-out");
      setTimeout(() => splash.remove(), 280);
    }

    setInterval(() => {
      api("/api/heartbeat", { method: "POST", body: {} }).catch(() => {});
    }, 10000);
  }

  init();
})();

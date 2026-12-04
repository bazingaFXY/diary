(() => {
  const TOKEN_KEY = "diary_token";
  const state = {
    token: localStorage.getItem(TOKEN_KEY) || "",
    username: "",
    role: "",
    tab: "calendar",
    calMode: "month", // month | year
    cal: { year: new Date().getFullYear(), month: new Date().getMonth() + 1 },
    selectedDate: null,
    selectedEntryId: null,
    dayEntries: [],
    dirty: false,
    calendarDays: {},
    yearDays: {},
    editorView: localStorage.getItem("diary_editor_view") || "split", // edit | split | preview
    splitOrient: localStorage.getItem("diary_split_orient") || "horizontal", // horizontal | vertical
    autosaveTimer: null,
    saving: false,
    autosaveDelayMs: 1500,
    publicSettingsLoaded: false,
    moods: [],
    tagStats: [],
    currentAttachments: [],
    openingDate: false,
    trashView: false,
    editorFocus: false,
    selectedTags: [],
    selectedMoods: [],
    monthPickerOpen: false,
    monthPickerYear: new Date().getFullYear(),
    monthsWithEntries: {}, // { "2024": Set(1,2,3) } cached lightly
    themePref: localStorage.getItem("diary_theme") || "system", // system | light | dark
    mobilePane: "list", // list | day | editor (mobile step flow)
    lastRevisionAt: 0,
    lastRevisionContent: "",
    revisionCheckTimer: null,
  };

  const REVISION_INTERVAL_MS = 2 * 60 * 1000;
  const REVISION_CHECK_MS = 15 * 1000;

  function roleLabel(role) {
    return role === "admin" ? "管理员" : "普通用户";
  }

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function systemPrefersDark() {
    return !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
  }

  function resolveTheme(pref) {
    if (pref === "dark") return "dark";
    if (pref === "light") return "light";
    return systemPrefersDark() ? "dark" : "light";
  }

  function applyTheme(pref) {
    const mode = pref === "light" || pref === "dark" || pref === "system" ? pref : "system";
    state.themePref = mode;
    localStorage.setItem("diary_theme", mode);
    const theme = resolveTheme(mode);
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.setAttribute("data-theme-pref", mode);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = theme === "dark" ? "#12181e" : "#0f6b6b";
    $$("[data-theme-set]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-theme-set") === mode);
    });
  }

  function initThemeControls() {
    applyTheme(state.themePref);
    document.addEventListener("click", (e) => {
      const btn = e.target && e.target.closest ? e.target.closest("[data-theme-set]") : null;
      if (!btn) return;
      e.preventDefault();
      applyTheme(btn.getAttribute("data-theme-set"));
    });
    if (window.matchMedia) {
      const mq = window.matchMedia("(prefers-color-scheme: dark)");
      const onChange = () => {
        if (state.themePref === "system") applyTheme("system");
      };
      if (mq.addEventListener) mq.addEventListener("change", onChange);
      else if (mq.addListener) mq.addListener(onChange);
    }
  }

  async function api(path, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    const isForm = typeof FormData !== "undefined" && options.body instanceof FormData;
    if (!isForm && !headers["Content-Type"] && options.json !== false && options.body && typeof options.body === "string") {
      headers["Content-Type"] = "application/json";
    }
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    const res = await fetch(path, { ...options, headers });
    if (res.status === 401) {
      logout(false);
      throw new Error("未登录");
    }
    if (options.raw) {
      if (!res.ok) {
        const t = await res.text();
        let detail = t;
        try { detail = JSON.parse(t).detail || t; } catch {}
        throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
      }
      return res;
    }
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    if (!res.ok) {
      const detail = (data && data.detail) || res.statusText;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return data;
  }

  function fileUrl(url) {
    if (!url) return url;
    const u = new URL(url, location.origin);
    if (state.token) u.searchParams.set("access_token", state.token);
    return u.pathname + u.search;
  }

  async function loadMetaOptions() {
    try {
      const meta = await api("/api/entries/meta");
      state.moods = meta.moods || [];
      state.tagStats = meta.tags || [];
      fillMoodSelects();
      fillTagSuggestions();
    } catch {}
  }

  function fillMoodSelects() {
    const searchMood = $("#search-mood");
    if (searchMood) {
      const cur = searchMood.value;
      searchMood.innerHTML = [`<option value="">全部情绪</option>`]
        .concat(state.moods.map((m) => `<option value="${escapeHtml(m.key)}">${escapeHtml(m.label)}</option>`))
        .join("");
      searchMood.value = cur;
    }
    renderMoodMenu();
  }

  function fillTagSuggestions() {
    const dl = $("#tag-suggestions");
    if (dl) {
      dl.innerHTML = state.tagStats.map((t) => `<option value="${escapeHtml(t.tag)}"></option>`).join("");
    }
    renderTagMenu();
  }

  function moodLabel(key) {
    const hit = state.moods.find((m) => m.key === key || m.label === key);
    return hit ? hit.label : key;
  }

  function getSelectedMoods() {
    return [...(state.selectedMoods || [])];
  }

  function setSelectedMoods(keys) {
    const seen = new Set();
    const out = [];
    for (const raw of keys || []) {
      const t = String(raw || "").trim();
      if (!t) continue;
      const low = t.toLowerCase();
      if (seen.has(low)) continue;
      seen.add(low);
      out.push(t.slice(0, 32));
    }
    state.selectedMoods = out;
    renderMoodMenu();
  }

  function allMoodOptions() {
    const map = new Map();
    for (const m of state.moods || []) {
      map.set(String(m.key).toLowerCase(), { key: m.key, label: m.label || m.key });
    }
    for (const m of state.selectedMoods || []) {
      const low = m.toLowerCase();
      if (!map.has(low)) map.set(low, { key: m, label: m });
    }
    return [...map.values()];
  }

  const BUILTIN_MOOD_KEYS = new Set([
    "happy", "calm", "sad", "angry", "anxious", "tired", "thoughtful", "excited",
  ]);

  function isBuiltinMood(key) {
    return BUILTIN_MOOD_KEYS.has(String(key || "").toLowerCase());
  }

  function removeMoodOption(key) {
    const low = String(key || "").toLowerCase();
    state.selectedMoods = (state.selectedMoods || []).filter((m) => m.toLowerCase() !== low);
    // Drop custom moods from the local catalog; builtins stay in the list.
    if (!isBuiltinMood(key)) {
      state.moods = (state.moods || []).filter((m) => {
        const k = String(m.key || "").toLowerCase();
        const lab = String(m.label || "").toLowerCase();
        return k !== low && lab !== low;
      });
    }
    fillMoodSelects();
    state.dirty = true;
    scheduleAutosave();
  }

  function renderMoodMenu() {
    const list = $("#mood-menu-list");
    const toggle = $("#mood-toggle");
    if (!list || !toggle) return;
    const selected = new Set((state.selectedMoods || []).map((t) => t.toLowerCase()));
    const opts = allMoodOptions();
    list.innerHTML = opts.map((m) => `
      <div class="meta-option-row">
        <label>
          <input type="checkbox" value="${escapeHtml(m.key)}" ${selected.has(String(m.key).toLowerCase()) ? "checked" : ""} />
          <span>${escapeHtml(m.label)}</span>
        </label>
        <button type="button" class="meta-remove" data-mood="${escapeHtml(m.key)}" title="删除" aria-label="删除">×</button>
      </div>
    `).join("");
    list.querySelectorAll('input[type="checkbox"]').forEach((box) => {
      box.addEventListener("change", () => {
        state.selectedMoods = Array.from(list.querySelectorAll('input[type="checkbox"]:checked')).map((el) => el.value);
        updateMoodToggleLabel();
        state.dirty = true;
        scheduleAutosave();
      });
    });
    list.querySelectorAll("button.meta-remove").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        removeMoodOption(btn.dataset.mood);
      });
    });
    updateMoodToggleLabel();
  }

  function updateMoodToggleLabel() {
    const toggle = $("#mood-toggle");
    if (!toggle) return;
    const keys = state.selectedMoods || [];
    if (!keys.length) {
      toggle.textContent = "情绪";
      toggle.classList.remove("has-value");
      return;
    }
    toggle.textContent = keys.map(moodLabel).join(" · ");
    toggle.classList.add("has-value");
  }

  function addMoodFromInput() {
    const input = $("#mood-add-input");
    if (!input) return;
    const raw = input.value.trim();
    if (!raw) return;
    const parts = raw.split(/[,，]+/).map((s) => s.trim()).filter(Boolean);
    setSelectedMoods([...(state.selectedMoods || []), ...parts]);
    // keep custom mood visible in catalog immediately
    for (const p of parts) {
      if (!state.moods.some((m) => m.key.toLowerCase() === p.toLowerCase() || m.label === p)) {
        state.moods.push({ key: p, label: p });
      }
    }
    renderMoodMenu();
    input.value = "";
    state.dirty = true;
    scheduleAutosave();
  }

  function setMoodPickerDisabled(disabled) {
    const toggle = $("#mood-toggle");
    if (toggle) toggle.disabled = !!disabled;
    if (disabled) hide($("#mood-menu"));
  }

  function getSelectedTags() {
    return [...(state.selectedTags || [])];
  }

  function setSelectedTags(tags) {
    const seen = new Set();
    const out = [];
    for (const raw of tags || []) {
      const t = String(raw || "").trim();
      if (!t) continue;
      const key = t.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(t.slice(0, 32));
    }
    state.selectedTags = out;
    renderTagMenu();
  }

  function allTagOptions() {
    const map = new Map();
    for (const t of state.tagStats || []) {
      if (t.tag) map.set(t.tag.toLowerCase(), t.tag);
    }
    for (const t of state.selectedTags || []) {
      map.set(t.toLowerCase(), t);
    }
    return [...map.values()].sort((a, b) => a.localeCompare(b, "zh"));
  }

  function removeTagOption(tag) {
    const low = String(tag || "").toLowerCase();
    state.selectedTags = (state.selectedTags || []).filter((t) => t.toLowerCase() !== low);
    state.tagStats = (state.tagStats || []).filter((t) => String(t.tag || "").toLowerCase() !== low);
    fillTagSuggestions();
    state.dirty = true;
    scheduleAutosave();
  }

  function renderTagMenu() {
    const list = $("#tag-menu-list");
    const toggle = $("#tag-toggle");
    if (!list || !toggle) return;
    const selected = new Set((state.selectedTags || []).map((t) => t.toLowerCase()));
    const opts = allTagOptions();
    if (!opts.length) {
      list.innerHTML = `<div class="muted sm" style="padding:6px 8px">暂无标签，下方可新增</div>`;
    } else {
      list.innerHTML = opts.map((t) => `
        <div class="meta-option-row">
          <label>
            <input type="checkbox" value="${escapeHtml(t)}" ${selected.has(t.toLowerCase()) ? "checked" : ""} />
            <span>#${escapeHtml(t)}</span>
          </label>
          <button type="button" class="meta-remove" data-tag="${escapeHtml(t)}" title="删除" aria-label="删除">×</button>
        </div>
      `).join("");
      list.querySelectorAll('input[type="checkbox"]').forEach((box) => {
        box.addEventListener("change", () => {
          const next = Array.from(list.querySelectorAll('input[type="checkbox"]:checked')).map((el) => el.value);
          state.selectedTags = next;
          updateTagToggleLabel();
          state.dirty = true;
          scheduleAutosave();
        });
      });
      list.querySelectorAll("button.meta-remove").forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.preventDefault();
          e.stopPropagation();
          removeTagOption(btn.dataset.tag);
        });
      });
    }
    updateTagToggleLabel();
  }

  function updateTagToggleLabel() {
    const toggle = $("#tag-toggle");
    if (!toggle) return;
    const tags = state.selectedTags || [];
    if (!tags.length) {
      toggle.textContent = "标签";
      toggle.classList.remove("has-value");
      return;
    }
    toggle.textContent = tags.map((t) => `#${t}`).join(" ");
    toggle.classList.add("has-value");
  }

  function addTagFromInput() {
    const input = $("#tag-add-input");
    if (!input) return;
    const raw = input.value.trim();
    if (!raw) return;
    const parts = raw.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean);
    const cur = getSelectedTags();
    setSelectedTags([...cur, ...parts]);
    input.value = "";
    state.dirty = true;
    scheduleAutosave();
  }

  function setTagPickerDisabled(disabled) {
    const toggle = $("#tag-toggle");
    if (toggle) toggle.disabled = !!disabled;
    if (disabled) hide($("#tag-menu"));
  }

  function show(el) { el.classList.remove("hidden"); }
  function hide(el) { el.classList.add("hidden"); }

  function isMobileLayout() {
    return !!(window.matchMedia && window.matchMedia("(max-width: 900px)").matches);
  }

  function setMobilePane(pane) {
    const next = pane === "day" || pane === "editor" ? pane : "list";
    state.mobilePane = next;
    const layout = $("#main-layout");
    if (layout) layout.setAttribute("data-mobile-pane", next);
  }

  function syncMobileChrome() {
    if (!isMobileLayout()) {
      const layout = $("#main-layout");
      if (layout) layout.removeAttribute("data-mobile-pane");
      return;
    }
    setMobilePane(state.mobilePane || "list");
  }

  function logout(clearOnly) {
    state.token = "";
    localStorage.removeItem(TOKEN_KEY);
    hide($("#view-main"));
    show($("#view-auth"));
    if (!clearOnly) $("#auth-error").textContent = "";
  }

  function setToken(token, username, role) {
    state.token = token;
    state.username = username;
    if (role) state.role = role;
    localStorage.setItem(TOKEN_KEY, token);
    $("#whoami").textContent = state.role === "admin"
      ? `${username} · 管理员`
      : username;
  }

  async function loadPublicSettings() {
    const cfg = await api("/api/settings/public");
    state.autosaveDelayMs = Number(cfg.autosave_delay_ms) || 1500;
    if (!localStorage.getItem("diary_editor_view") && cfg.default_editor_view) {
      state.editorView = cfg.default_editor_view;
    }
    if (!localStorage.getItem("diary_split_orient") && cfg.default_split_orient) {
      state.splitOrient = cfg.default_split_orient;
    }
    if (cfg.app_name) document.title = cfg.app_name;
    state.publicSettingsLoaded = true;
    return cfg;
  }

  async function boot() {
    await loadPublicSettings().catch(() => {});
    const status = await api("/api/auth/status");
    $("#auth-hint").textContent = status.has_users ? "登录后继续写日记" : "首次使用，请注册账号";
    if (status.allow_register) show($("#btn-register"));
    else hide($("#btn-register"));
    if (status.app_name) document.title = status.app_name;

    if (state.token) {
      try {
        const me = await api("/api/auth/me");
        setToken(state.token, me.username, me.role);
        enterApp();
        return;
      } catch {
        logout(true);
      }
    }
    show($("#view-auth"));
  }

  function enterApp() {
    hide($("#view-auth"));
    show($("#view-main"));
    setEditorView(state.editorView);
    ensureRevisionWatcher();
    loadMetaOptions().finally(() => {
      switchTab(state.tab);
      const today = new Date();
      openDate(toISO(today.getFullYear(), today.getMonth() + 1, today.getDate()));
    });
  }

  function toISO(y, m, d) {
    return `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
  }

  function formatDateTitle(iso) {
    if (!iso) return "选择一天";
    const [y, m, d] = iso.split("-").map(Number);
    if (!y || !m || !d) return iso;
    return `${y}年${m}月${d}日`;
  }

  function isDateLikeTitle(title, iso) {
    const t = String(title || "").trim();
    if (!t || !iso) return false;
    if (t === iso) return true;
    if (t === formatDateTitle(iso)) return true;
    // e.g. 2026.12.02 / 2026/12/02
    const compact = t.replace(/[./]/g, "-");
    if (compact === iso) return true;
    return false;
  }

  function displayEntryLabel(label, iso) {
    // Only real titles — never fall back to preview/snippet text.
    const text = String(label || "").trim();
    if (!text || isDateLikeTitle(text, iso)) return "";
    return text;
  }

  function renderEditorTitle(rawTitle) {
    const sub = $("#editor-entry-title");
    if (!sub) return;
    // Leave edit mode if any
    if (sub.dataset.editing === "1") return;
    const titleText = displayEntryLabel(rawTitle || "", state.selectedDate);
    const canEdit = state.editorView !== "preview" && !!state.selectedDate;
    const inCalendar = state.tab === "calendar";
    // Calendar untitled → show「日志」as clickable placeholder; elsewhere hide when empty.
    const placeholder = canEdit ? (inCalendar ? "日志" : "点击添加标题") : "";
    sub.classList.remove("hidden");
    sub.classList.toggle("is-placeholder", !titleText);
    sub.classList.toggle("is-editable", canEdit);
    sub.textContent = titleText || placeholder;
    if (!titleText && !canEdit) sub.classList.add("hidden");
    sub.title = canEdit ? "点击修改标题" : "";
  }

  async function ensureEntryExists() {
    if (state.selectedEntryId) return state.selectedEntryId;
    if (!state.selectedDate) throw new Error("请先选择日期");
    const created = await api(`/api/entries/by-date/${state.selectedDate}`, { method: "POST" });
    state.selectedEntryId = created.id;
    renderEditorTitle(created.title || "");
    $("#btn-star").disabled = false;
    $("#btn-history").disabled = false;
    $("#btn-delete").disabled = false;
    $("#btn-star").textContent = created.is_starred ? "★ 已星标" : "☆ 星标";
    $("#btn-star").dataset.starred = created.is_starred ? "1" : "0";
    await refreshDayEntries(state.selectedDate);
    if (state.tab === "calendar" && state.calMode === "month") renderCalendar();
    return created.id;
  }

  async function beginEditTitle() {
    const sub = $("#editor-entry-title");
    if (!sub || state.editorView === "preview" || !state.selectedDate) return;
    if (sub.dataset.editing === "1") return;
    try {
      await ensureEntryExists();
    } catch (e) {
      alert(e.message || "无法创建日记");
      return;
    }
    const row = state.dayEntries.find((r) => r.id === state.selectedEntryId) || {};
    const current = displayEntryLabel(row.title || "", state.selectedDate);
    sub.dataset.editing = "1";
    sub.classList.remove("is-placeholder");
    sub.innerHTML = "";
    const input = document.createElement("input");
    input.type = "text";
    input.className = "entry-title-edit";
    input.maxLength = 200;
    input.placeholder = state.tab === "calendar" ? "日志（可改成自定义标题）" : "输入标题，留空则只显示日期";
    input.value = current;
    sub.appendChild(input);
    input.focus();
    input.select();

    const finish = async (save) => {
      if (sub.dataset.editing !== "1") return;
      sub.dataset.editing = "0";
      const next = save ? input.value.trim() : current;
      try {
        if (save) {
          const entry = await api(`/api/entries/${state.selectedEntryId}`, {
            method: "PUT",
            body: JSON.stringify({
              title: next || "",
              content_md: $("#entry-md").value,
              moods: getSelectedMoods(),
              tags: getSelectedTags(),
            }),
          });
          await refreshDayEntries(state.selectedDate);
          renderEditorTitle(entry.title || "");
          if (state.tab !== "calendar" && state.tab !== "account") loadTimeline(state.tab);
        } else {
          renderEditorTitle(current);
        }
      } catch (e) {
        renderEditorTitle(current);
        alert(e.message || "标题保存失败");
      }
    };
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        finish(true);
      } else if (e.key === "Escape") {
        e.preventDefault();
        finish(false);
      }
    });
    input.addEventListener("blur", () => finish(true));
  }

  function setSplitOrient(orient) {
    state.splitOrient = orient === "vertical" ? "vertical" : "horizontal";
    localStorage.setItem("diary_split_orient", state.splitOrient);
    const split = $("#editor-split");
    split.classList.remove("orient-horizontal", "orient-vertical");
    split.classList.add(`orient-${state.splitOrient}`);
    $$("#split-orient-switch .view-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.orient === state.splitOrient);
    });
  }

  function setEditorFocus(on) {
    state.editorFocus = !!on;
    document.body.classList.toggle("editor-focus", state.editorFocus);
    $("#view-main")?.classList.toggle("editor-focus", state.editorFocus);
    $("#main-layout")?.classList.toggle("editor-focus", state.editorFocus);
    const btn = $("#btn-editor-focus");
    if (btn) {
      btn.textContent = state.editorFocus ? "缩小" : "放大";
      btn.title = state.editorFocus
        ? "退出全屏编辑（Esc）"
        : "放大编辑区，减少干扰（Esc 退出）";
      btn.setAttribute("aria-pressed", state.editorFocus ? "true" : "false");
      btn.classList.toggle("is-active", state.editorFocus);
    }
    // Year / account modes conflict with a focused editor surface.
    if (state.editorFocus) {
      if (state.calMode === "year") {
        state.calMode = "month";
        exitYearMode();
      }
      if (state.tab === "account") {
        state.tab = "calendar";
        $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === "calendar"));
      }
      exitAccountMode();
      show($("#panel-editor"));
      hide($("#panel-list"));
      hide($("#panel-year"));
    } else {
      // Restore list panel visibility for normal layout.
      if (state.tab !== "account") show($("#panel-list"));
    }
  }

  function setEditorView(view, opts = {}) {
    const allowed = ["edit", "split", "preview"];
    state.editorView = allowed.includes(view) ? view : "split";
    if (opts.persist !== false) {
      localStorage.setItem("diary_editor_view", state.editorView);
    }
    const split = $("#editor-split");
    split.classList.remove("view-edit", "view-split", "view-preview");
    split.classList.add(`view-${state.editorView}`);
    $("#panel-editor").classList.toggle("view-preview-mode", state.editorView === "preview");
    $("#entry-md").disabled = state.editorView === "preview" || !state.selectedDate;
    setMoodPickerDisabled(state.editorView === "preview" || !state.selectedDate);
    setTagPickerDisabled(state.editorView === "preview" || !state.selectedDate);
    if (state.editorView === "split") {
      show($("#split-orient-switch"));
      setSplitOrient(state.splitOrient);
    } else {
      hide($("#split-orient-switch"));
    }
    $$("#view-switch .view-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === state.editorView);
    });
  }

  function clearAutosave() {
    if (state.autosaveTimer) {
      clearTimeout(state.autosaveTimer);
      state.autosaveTimer = null;
    }
  }

  function showAutosaveError(msg) {
    const banner = $("#autosave-banner");
    const text = $("#autosave-banner-text");
    if (text) text.textContent = `自动保存失败：${msg || "未知错误"}`;
    if (banner) banner.classList.remove("hidden");
    $("#editor-meta").textContent = `自动保存失败：${msg || "未知错误"}`;
  }

  function hideAutosaveError() {
    const banner = $("#autosave-banner");
    if (banner) banner.classList.add("hidden");
  }

  function showTransfer(text, pct) {
    const toast = $("#transfer-toast");
    const label = $("#transfer-toast-text");
    const fill = $("#transfer-bar-fill");
    if (label) label.textContent = text || "处理中…";
    if (fill) fill.style.width = `${Math.max(0, Math.min(100, pct || 0))}%`;
    if (toast) toast.classList.remove("hidden");
  }

  function hideTransfer() {
    const toast = $("#transfer-toast");
    if (toast) toast.classList.add("hidden");
    const fill = $("#transfer-bar-fill");
    if (fill) fill.style.width = "0%";
  }

  function apiUpload(path, formData, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", path);
      if (state.token) xhr.setRequestHeader("Authorization", `Bearer ${state.token}`);
      xhr.upload.onprogress = (e) => {
        if (!onProgress || !e.lengthComputable) return;
        onProgress(Math.round((e.loaded / e.total) * 100));
      };
      xhr.onload = () => {
        if (xhr.status === 401) {
          logout(false);
          reject(new Error("未登录"));
          return;
        }
        let data = null;
        try { data = xhr.responseText ? JSON.parse(xhr.responseText) : null; } catch { data = xhr.responseText; }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else {
          const detail = (data && data.detail) || xhr.statusText;
          reject(new Error(typeof detail === "string" ? detail : JSON.stringify(detail)));
        }
      };
      xhr.onerror = () => reject(new Error("网络错误"));
      xhr.send(formData);
    });
  }

  function scheduleAutosave() {
    clearAutosave();
    if (!state.selectedDate || $("#entry-md").disabled) return;
    state.autosaveTimer = setTimeout(() => {
      if (!state.dirty || state.saving) return;
      saveEntry({ silent: true }).catch((e) => {
        showAutosaveError(e.message || "未知错误");
      });
    }, state.autosaveDelayMs || 1500);
  }

  function resetRevisionTracking(content) {
    state.lastRevisionAt = Date.now();
    state.lastRevisionContent = content || "";
  }

  function markRevisionCheckpoint(content) {
    state.lastRevisionAt = Date.now();
    state.lastRevisionContent = content || "";
  }

  function ensureRevisionWatcher() {
    if (state.revisionCheckTimer) return;
    state.revisionCheckTimer = setInterval(() => {
      maybeTimedRevision().catch(() => {});
    }, REVISION_CHECK_MS);
  }

  async function maybeTimedRevision() {
    if (state.saving || state.trashView || state.openingDate) return;
    if (!state.selectedDate || !state.selectedEntryId) return;
    if ($("#entry-md")?.disabled) return;
    const content = $("#entry-md")?.value || "";
    if (!(content || "").trim()) return;
    const due = Date.now() - (state.lastRevisionAt || 0) >= REVISION_INTERVAL_MS;
    const changed = content !== (state.lastRevisionContent || "");
    if (!due || !changed) return;
    await saveEntry({ silent: true, forceRevision: true });
  }

  function exitTrashEditor() {
    if (!state.trashView && state.tab !== "trash") return;
    state.trashView = false;
    const preferred = localStorage.getItem("diary_editor_view") || "split";
    setEditorView(preferred, { persist: false });
    $$("#view-switch .view-btn").forEach((btn) => { btn.disabled = false; });
    // Drop restore/purge chrome left in the preview pane.
    const actions = $("#entry-preview")?.querySelector(".trash-actions");
    if (actions) actions.remove();
  }

  function switchTab(tab) {
    const leavingTrash = state.tab === "trash" && tab !== "trash";
    const trashDate = leavingTrash ? state.selectedDate : null;
    // Leaving the editor surface exits focus mode so chrome comes back.
    if (tab === "account" || (state.editorFocus && tab !== state.tab)) {
      setEditorFocus(false);
    }
    state.tab = tab;
    $$(".tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
    if (leavingTrash) {
      exitTrashEditor();
      // Trash entry ids are not valid in calendar/timeline — clear so we reopen a live entry.
      state.selectedEntryId = null;
    }
    if (tab === "account") {
      enterAccountMode();
      if (isMobileLayout()) setMobilePane("list");
      updateGotoDayButton();
      return;
    }
    exitAccountMode();
    if (tab === "calendar") {
      show($("#calendar-wrap"));
      hide($("#timeline-wrap"));
      if (state.calMode === "year") enterYearMode();
      else enterMonthMode();
      // Re-open the day with a normal (non-trash) editor after leaving recycle bin.
      if (leavingTrash && trashDate) {
        openDate(trashDate).catch((e) => {
          $("#editor-meta").textContent = e.message || "加载失败";
        });
      } else if (isMobileLayout()) {
        setMobilePane("list");
      }
    } else {
      exitYearMode();
      hide($("#calendar-wrap"));
      show($("#timeline-wrap"));
      loadTimeline(tab);
      if (isMobileLayout()) setMobilePane("list");
      if (leavingTrash) {
        // Clear trash preview so timeline doesn't keep showing a deleted body.
        applyEntryToEditor(
          {
            id: 0,
            entry_date: trashDate || state.selectedDate || toISO(new Date().getFullYear(), new Date().getMonth() + 1, new Date().getDate()),
            content_md: "",
            moods: [],
            tags: [],
            attachments: [],
            is_starred: false,
            updated_at: null,
          },
          trashDate || state.selectedDate
        ).catch(() => {});
        $("#editor-meta").textContent = "从列表选择一篇日记";
        $("#btn-save").disabled = true;
      }
    }
    updateGotoDayButton();
  }

  function enterAccountMode() {
    state.calMode = "month";
    $("#main-layout").classList.remove("year-mode");
    $("#main-layout").classList.add("account-mode");
    hide($("#panel-list"));
    hide($("#panel-editor"));
    hide($("#panel-year"));
    show($("#panel-account"));
    loadAccount().catch((e) => {
      $("#password-msg").textContent = e.message || "加载失败";
      $("#password-msg").className = "form-msg err";
    });
  }

  function exitAccountMode() {
    $("#main-layout").classList.remove("account-mode");
    hide($("#panel-account"));
    show($("#panel-list"));
    show($("#panel-editor"));
  }

  async function loadAccount() {
    const me = await api("/api/auth/me");
    state.role = me.role;
    setToken(state.token, me.username, me.role);
    $("#account-username").textContent = me.username;
    $("#account-role").textContent = roleLabel(me.role);
    $("#account-id").textContent = String(me.id);
    $("#account-created").textContent = formatTime(me.created_at);
    $("#new-username").value = me.username;
    $("#username-msg").textContent = "";
    $("#password-msg").textContent = "";
    $("#create-user-msg").textContent = "";
    $("#username-msg").className = "form-msg";
    $("#password-msg").className = "form-msg";
    $("#create-user-msg").className = "form-msg";
    $("#current-password").value = "";
    $("#new-password").value = "";
    $("#new-password2").value = "";
    $("#username-password").value = "";
    if (me.role === "admin") {
      show($("#admin-users-card"));
      show($("#admin-settings-card"));
      show($("#admin-backup-card"));
      await loadUsers();
      await loadAdminSettings();
      await loadDbBackups();
    } else {
      hide($("#admin-users-card"));
      hide($("#admin-settings-card"));
      hide($("#admin-backup-card"));
    }
  }

  function formatBytes(n) {
    const v = Number(n) || 0;
    if (v < 1024) return `${v} B`;
    if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
    if (v < 1024 * 1024 * 1024) return `${(v / (1024 * 1024)).toFixed(1)} MB`;
    return `${(v / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  async function loadDbBackups() {
    const box = $("#backup-list");
    const msg = $("#backup-msg");
    if (!box) return;
    try {
      const res = await api("/api/settings/db-backups");
      const items = res.items || [];
      if (!items.length) {
        box.innerHTML = `<div>还没有数据库备份</div>`;
        return;
      }
      box.innerHTML = items.map((b) => `
        <button type="button" class="btn ghost sm" data-backup="${escapeHtml(b.name)}">
          ${escapeHtml(b.name)} · ${formatBytes(b.bytes)}
        </button>
      `).join("");
      box.querySelectorAll("[data-backup]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const a = document.createElement("a");
          a.href = fileUrl(`/api/settings/db-backups/${encodeURIComponent(btn.dataset.backup)}`);
          a.download = btn.dataset.backup;
          a.click();
        });
      });
      if (msg && !msg.textContent) msg.className = "form-msg";
    } catch (e) {
      box.innerHTML = "";
      if (msg) {
        msg.textContent = e.message || "加载备份失败";
        msg.className = "form-msg err";
      }
    }
  }

  async function loadAdminSettings() {
    const cfg = await api("/api/settings");
    $("#cfg-app-name").value = cfg.app_name || "Diary";
    $("#cfg-allow-register").value = cfg.allow_register ? "true" : "false";
    $("#cfg-max-revisions").value = cfg.max_revisions_per_entry;
    $("#cfg-trash-days").value = cfg.trash_retain_days;
    $("#cfg-token-hours").value = cfg.access_token_expire_hours;
    $("#cfg-autosave-ms").value = cfg.autosave_delay_ms;
    $("#cfg-min-password").value = cfg.min_password_length;
    $("#cfg-default-view").value = cfg.default_editor_view || "split";
    $("#cfg-default-orient").value = cfg.default_split_orient || "horizontal";
    $("#settings-msg").textContent = "";
    $("#settings-msg").className = "form-msg";
  }

  async function loadUsers() {
    const users = await api("/api/users");
    const box = $("#users-list");
    box.innerHTML = "";
    users.forEach((u) => {
      const row = document.createElement("div");
      row.className = "user-row";
      const activeBadge = u.is_active
        ? `<span class="badge">启用</span>`
        : `<span class="badge warn">停用</span>`;
      row.innerHTML = `
        <div class="user-row-head">
          <div>
            <strong>${escapeHtml(u.username)}</strong>
            <span class="muted sm">#${u.id}</span>
            <div class="muted sm" style="margin-top:4px">${roleLabel(u.role)} · 创建 ${formatTime(u.created_at)}</div>
          </div>
          ${activeBadge}
        </div>
        <div class="user-row-actions">
          <select data-act="role">
            <option value="user" ${u.role === "user" ? "selected" : ""}>普通用户</option>
            <option value="admin" ${u.role === "admin" ? "selected" : ""}>管理员</option>
          </select>
          <button type="button" class="btn ghost sm" data-act="toggle">${u.is_active ? "停用" : "启用"}</button>
          <input type="password" data-act="pwd" placeholder="重置密码" minlength="6" />
          <button type="button" class="btn ghost sm" data-act="reset">重置密码</button>
        </div>
      `;
      const roleSel = row.querySelector('[data-act="role"]');
      roleSel.addEventListener("change", async () => {
        try {
          await api(`/api/users/${u.id}`, {
            method: "PATCH",
            body: JSON.stringify({ role: roleSel.value }),
          });
          await loadUsers();
          await loadAccount();
        } catch (err) {
          alert(err.message || "更新失败");
          await loadUsers();
        }
      });
      row.querySelector('[data-act="toggle"]').addEventListener("click", async () => {
        try {
          await api(`/api/users/${u.id}`, {
            method: "PATCH",
            body: JSON.stringify({ is_active: !u.is_active }),
          });
          await loadUsers();
        } catch (err) {
          alert(err.message || "更新失败");
        }
      });
      row.querySelector('[data-act="reset"]').addEventListener("click", async () => {
        const pwd = row.querySelector('[data-act="pwd"]').value;
        if (!pwd || pwd.length < 6) {
          alert("新密码至少 6 位");
          return;
        }
        try {
          await api(`/api/users/${u.id}`, {
            method: "PATCH",
            body: JSON.stringify({ password: pwd }),
          });
          row.querySelector('[data-act="pwd"]').value = "";
          alert("密码已重置");
        } catch (err) {
          alert(err.message || "重置失败");
        }
      });
      box.appendChild(row);
    });
  }

  function closeMonthPicker() {
    state.monthPickerOpen = false;
    hide($("#month-picker"));
    $("#cal-title")?.classList.remove("open");
  }

  function renderMonthPicker() {
    const y = state.monthPickerYear;
    $("#mp-year").textContent = `${y} 年`;
    const grid = $("#mp-grid");
    grid.innerHTML = "";
    const hasMonths = state.monthsWithEntries[String(y)] || new Set();
    for (let m = 1; m <= 12; m++) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = `${m} 月`;
      if (state.cal.year === y && state.cal.month === m) btn.classList.add("active");
      if (hasMonths.has(m)) btn.classList.add("has");
      btn.addEventListener("click", async () => {
        state.cal = { year: y, month: m };
        closeMonthPicker();
        await renderCalendar();
      });
      grid.appendChild(btn);
    }
  }

  async function loadMonthPickerMarks(year) {
    try {
      const data = await api(`/api/entries/calendar/year?year=${year}`);
      const set = new Set();
      (data.days || []).forEach((d) => {
        if (d.has_content) set.add(d.month);
      });
      state.monthsWithEntries[String(year)] = set;
    } catch (_) {
      /* ignore */
    }
  }

  async function openMonthPicker() {
    state.monthPickerOpen = true;
    state.monthPickerYear = state.cal.year;
    show($("#month-picker"));
    $("#cal-title")?.classList.add("open");
    await loadMonthPickerMarks(state.monthPickerYear);
    renderMonthPicker();
  }

  function toggleMonthPicker() {
    if (state.monthPickerOpen) closeMonthPicker();
    else openMonthPicker();
  }

  function enterMonthMode() {
    state.calMode = "month";
    exitAccountMode();
    $("#main-layout").classList.remove("year-mode");
    hide($("#panel-year"));
    show($("#panel-list"));
    show($("#panel-editor"));
    show($("#month-view"));
    closeMonthPicker();
    $("#cal-title").textContent = `${state.cal.year} 年 ${state.cal.month} 月`;
    renderCalendar();
  }

  async function enterYearMode() {
    setEditorFocus(false);
    state.calMode = "year";
    state.tab = "calendar";
    exitAccountMode();
    $$(".tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === "calendar"));
    show($("#calendar-wrap"));
    hide($("#timeline-wrap"));
    $("#main-layout").classList.add("year-mode");
    hide($("#panel-list"));
    hide($("#panel-editor"));
    show($("#panel-year"));
    $("#year-title").textContent = `${state.cal.year} 年`;
    if (isMobileLayout()) setMobilePane("list");
    await renderYear();
  }

  function exitYearMode() {
    state.calMode = "month";
    $("#main-layout").classList.remove("year-mode");
    hide($("#panel-year"));
    if (state.tab !== "account") {
      show($("#panel-list"));
      show($("#panel-editor"));
    }
  }

  async function renderCalendar() {
    const { year, month } = state.cal;
    $("#cal-title").textContent = `${year} 年 ${month} 月`;
    const data = await api(`/api/entries/calendar?year=${year}&month=${month}`);
    state.calendarDays = {};
    data.days.forEach((d) => { state.calendarDays[d.day] = d; });

    const first = new Date(year, month - 1, 1);
    let startIdx = first.getDay();
    startIdx = startIdx === 0 ? 6 : startIdx - 1;
    const daysInMonth = new Date(year, month, 0).getDate();
    const today = new Date();
    const grid = $("#cal-grid");
    grid.innerHTML = "";

    for (let i = 0; i < startIdx; i++) {
      const cell = document.createElement("div");
      cell.className = "cal-cell empty";
      grid.appendChild(cell);
    }
    for (let d = 1; d <= daysInMonth; d++) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cal-cell";
      btn.textContent = d;
      const meta = state.calendarDays[d];
      if (meta && meta.has_content) btn.classList.add("has");
      if (meta && meta.is_starred) btn.classList.add("starred");
      if (meta && meta.count > 1) {
        const badge = document.createElement("span");
        badge.className = "count-badge";
        badge.textContent = String(meta.count);
        btn.appendChild(badge);
      }
      const iso = toISO(year, month, d);
      if (
        today.getFullYear() === year &&
        today.getMonth() + 1 === month &&
        today.getDate() === d
      ) btn.classList.add("today");
      if (state.selectedDate === iso) btn.classList.add("selected");
      btn.addEventListener("click", () => openDate(iso));
      grid.appendChild(btn);
    }
  }

  function renderDayEntryList() {
    const box = $("#day-entry-list");
    const title = $("#day-entries-title");
    if (!box) return;
    if (title) {
      title.textContent = state.selectedDate
        ? `${formatDateTitle(state.selectedDate)} · ${state.dayEntries.length} 篇`
        : "当日日记";
    }
    box.innerHTML = "";
    if (!state.selectedDate) {
      box.innerHTML = `<p class="day-entry-empty">选择日期后显示列表</p>`;
      return;
    }
    if (!state.dayEntries.length) {
      box.innerHTML = `<p class="day-entry-empty">这一天还没有日记，点「新建一篇」开始写</p>`;
      return;
    }
    state.dayEntries.forEach((row) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "day-entry-item" + (state.selectedEntryId === row.id ? " active" : "");
      const star = row.is_starred ? " ★" : "";
      const label = displayEntryLabel(row.title || "", state.selectedDate) || "日志";
      const time = row.updated_at ? formatTime(row.updated_at) : "";
      btn.innerHTML = `
        <div class="label">${escapeHtml(label)}${star}</div>
        <div class="preview">${escapeHtml(row.preview || "（空）")}</div>
        ${time ? `<div class="meta">${escapeHtml(time)}</div>` : ""}
      `;
      btn.addEventListener("click", () => {
        openEntry(row.id, { dateIso: state.selectedDate }).catch((e) => alert(e.message || "打开失败"));
      });
      box.appendChild(btn);
    });
  }

  async function refreshDayEntries(iso) {
    const day = iso || state.selectedDate;
    if (!day) {
      state.dayEntries = [];
      renderDayEntryList();
      return [];
    }
    const rows = await api(`/api/entries/by-date/${day}/list`);
    state.dayEntries = rows || [];
    renderDayEntryList();
    return state.dayEntries;
  }

  async function createEntryForSelectedDay() {
    if (!state.selectedDate) {
      alert("请先选择日期");
      return;
    }
    if (state.dirty) {
      try {
        await saveEntry({ silent: true });
      } catch (e) {
        if (!confirm(`保存当前篇失败：${e.message || "未知错误"}\n仍要新建并丢弃修改？`)) return;
        state.dirty = false;
        clearAutosave();
      }
    }
    const entry = await api(`/api/entries/by-date/${state.selectedDate}`, { method: "POST" });
    await refreshDayEntries(state.selectedDate);
    await openEntry(entry.id, { dateIso: state.selectedDate, skipSave: true });
    if (state.tab === "calendar" && state.calMode === "month") renderCalendar();
  }

  function renderYearStats(stats, activeYear) {
    const box = $("#year-stats");
    if (!box) return;
    if (!stats || !stats.total) {
      box.innerHTML = `<div class="year-stats-summary muted">还没有日记</div>`;
      return;
    }
    const earliest = stats.earliest_year ?? "—";
    const latest = stats.latest_year ?? "—";
    const chips = (stats.by_year || [])
      .map((y) => {
        const active = y.year === activeYear ? " active" : "";
        const starred = y.starred
          ? `<span class="s" title="收藏">★ ${y.starred}</span>`
          : "";
        return `<button type="button" class="year-stat-chip${active}" data-year="${y.year}">${y.year}<span class="n">${y.count} 篇</span>${starred}</button>`;
      })
      .join("");
    box.innerHTML = `
      <div class="year-stats-summary">
        <span>最早 <strong>${earliest}</strong></span>
        <span>最近 <strong>${latest}</strong></span>
        <span>共 <strong>${stats.total}</strong> 篇</span>
        <span class="star-stat">★ 收藏 <strong>${stats.starred}</strong></span>
      </div>
      <div class="year-stats-years">${chips}</div>
    `;
    box.querySelectorAll(".year-stat-chip").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const y = Number(btn.dataset.year);
        if (!y || y === state.cal.year) return;
        state.cal.year = y;
        await renderYear();
      });
    });
  }

  async function renderYear() {
    const year = state.cal.year;
    $("#year-title").textContent = `${year} 年`;
    const [data, stats] = await Promise.all([
      api(`/api/entries/calendar/year?year=${year}`),
      api(`/api/entries/stats`),
    ]);
    state.yearDays = {};
    data.days.forEach((d) => {
      state.yearDays[`${d.month}-${d.day}`] = d;
    });
    renderYearStats(stats, year);

    const grid = $("#year-grid");
    grid.innerHTML = "";
    const today = new Date();
    for (let m = 1; m <= 12; m++) {
      const box = document.createElement("div");
      box.className = "year-month";
      const title = document.createElement("button");
      title.type = "button";
      title.className = "year-month-title";
      title.textContent = `${m} 月`;
      title.addEventListener("click", () => {
        state.cal.month = m;
        enterMonthMode();
      });
      box.appendChild(title);

      const weekdays = document.createElement("div");
      weekdays.className = "cal-weekdays";
      weekdays.innerHTML = "<span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span><span>日</span>";
      box.appendChild(weekdays);

      const days = document.createElement("div");
      days.className = "cal-grid";
      const first = new Date(year, m - 1, 1);
      let startIdx = first.getDay();
      startIdx = startIdx === 0 ? 6 : startIdx - 1;
      const daysInMonth = new Date(year, m, 0).getDate();
      for (let i = 0; i < startIdx; i++) {
        const empty = document.createElement("div");
        empty.className = "cal-cell empty";
        days.appendChild(empty);
      }
      for (let d = 1; d <= daysInMonth; d++) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "cal-cell";
        btn.textContent = d;
        const meta = state.yearDays[`${m}-${d}`];
        if (meta && meta.has_content) btn.classList.add("has");
        if (meta && meta.is_starred) btn.classList.add("starred");
        const iso = toISO(year, m, d);
        if (
          today.getFullYear() === year &&
          today.getMonth() + 1 === m &&
          today.getDate() === d
        ) btn.classList.add("today");
        if (state.selectedDate === iso) btn.classList.add("selected");
        btn.addEventListener("click", async () => {
          state.cal.month = m;
          enterMonthMode();
          await openDate(iso);
        });
        days.appendChild(btn);
      }
      box.appendChild(days);
      grid.appendChild(box);
    }
  }


  function hasActiveSearch() {
    const q = ($("#search-q")?.value || "").trim();
    const mood = ($("#search-mood")?.value || "").trim();
    const tag = ($("#search-tag")?.value || "").trim();
    const from = ($("#search-from")?.value || "").trim();
    const to = ($("#search-to")?.value || "").trim();
    return !!(q || mood || tag || from || to);
  }

  function updateSearchToggleState() {
    const dot = $("#search-active-dot");
    if (!dot) return;
    if (hasActiveSearch()) show(dot);
    else hide(dot);
  }

  function expandSearch(focusInput = true) {
    const box = $("#search-box");
    if (!box) return;
    box.classList.remove("collapsed");
    if (focusInput) setTimeout(() => $("#search-q")?.focus(), 0);
  }

  function collapseSearch() {
    const box = $("#search-box");
    if (!box) return;
    box.classList.add("collapsed");
    updateSearchToggleState();
  }

  function highlightSnippet(snippet, q) {
    const safe = escapeHtml(snippet || "");
    if (!q) return safe;
    const re = new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "ig");
    return safe.replace(re, (m) => `<mark>${m}</mark>`);
  }

  async function loadTimeline(tab) {
    const q = $("#search-q").value.trim();
    const mood = ($("#search-mood") && $("#search-mood").value) || "";
    const tag = ($("#search-tag") && $("#search-tag").value.trim()) || "";
    const from = ($("#search-from") && $("#search-from").value) || "";
    const to = ($("#search-to") && $("#search-to").value) || "";
    // Keyword/tag/mood search returns all matches (no pagination). Plain browsing stays paged in SQL.
    const searching = !!(q || mood || tag);
    let url = `/api/entries?limit=${searching ? 5000 : 300}`;
    if (tab === "stars") url += "&starred=true";
    if (tab === "trash") url += "&trash=true";
    if (q) url += `&q=${encodeURIComponent(q)}`;
    if (mood) url += `&mood=${encodeURIComponent(mood)}`;
    if (tag) url += `&tag=${encodeURIComponent(tag)}`;
    if (from) url += `&from=${encodeURIComponent(from)}`;
    if (to) url += `&to=${encodeURIComponent(to)}`;
    const rows = await api(url);
    updateSearchToggleState();
    const list = $("#timeline-list");
    list.innerHTML = "";
    if (!rows.length) {
      list.innerHTML = `<p class="muted">暂无内容</p>`;
      return;
    }
    rows.forEach((row) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "entry-item" + (state.selectedEntryId === row.id ? " active" : "");
      const star = row.is_starred ? " ★" : "";
      const chips = [];
      (row.moods || []).forEach((m) => chips.push(`<span class="chip mood">${escapeHtml(moodLabel(m))}</span>`));
      (row.tags || []).forEach((t) => chips.push(`<span class="chip">#${escapeHtml(t)}</span>`));
      // Timeline / stars / trash: no title → date only (never use preview as title)
      const label = displayEntryLabel(row.title || "", row.entry_date);
      const bodyHtml = row.snippet
        ? `<div class="snippet">${highlightSnippet(row.snippet, q)}</div>`
        : `<div class="preview">${escapeHtml(row.preview || "（无预览）")}</div>`;
      item.innerHTML = `
        <div class="date">${formatDateTitle(row.entry_date)}${label ? ` · ${escapeHtml(label)}` : ""}${star}</div>
        ${bodyHtml}
        ${chips.length ? `<div class="meta-chips">${chips.join("")}</div>` : ""}
      `;
      item.addEventListener("click", async () => {
        if (tab === "trash") {
          if (isMobileLayout()) setMobilePane("editor");
          await openTrashItem(row);
        } else {
          openEntry(row.id, { dateIso: row.entry_date });
        }
      });
      list.appendChild(item);
    });
  }

  function updateGotoDayButton() {
    const gotoBtn = $("#btn-goto-day");
    if (!gotoBtn) return;
    const onCalendarDay =
      state.tab === "calendar" &&
      state.calMode === "month" &&
      !!state.selectedDate;
    // Already on that day's calendar view — no need for the jump control.
    if (!state.selectedDate || onCalendarDay) {
      hide(gotoBtn);
      gotoBtn.disabled = true;
      return;
    }
    show(gotoBtn);
    gotoBtn.disabled = false;
  }

  async function jumpToDay(iso, preferEntryId) {
    const fromTrash = state.tab === "trash" || state.trashView;
    if (fromTrash) {
      exitTrashEditor();
      // Don't try to reopen a deleted entry id in calendar.
      preferEntryId = null;
      state.selectedEntryId = null;
    } else if (preferEntryId) {
      state.selectedEntryId = preferEntryId;
    }
    state.tab = "calendar";
    $$(".tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === "calendar"));
    exitAccountMode();
    exitYearMode();
    show($("#calendar-wrap"));
    hide($("#timeline-wrap"));
    show($("#panel-list"));
    show($("#panel-editor"));
    state.calMode = "month";
    if (isMobileLayout() && preferEntryId) {
      await openEntry(preferEntryId, { dateIso: iso, skipSave: true });
    } else {
      await openDate(iso);
    }
    updateGotoDayButton();
  }

  async function openTrashItem(row) {
    clearAutosave();
    state.dirty = false;
    state.trashView = true;
    state.selectedDate = row.entry_date;
    state.selectedEntryId = row.id;
    const entry = await api(`/api/entries/${row.id}`);
    // Trash opens as preview-only; don't overwrite the user's preferred editor view.
    setEditorView("preview", { persist: false });
    $$("#view-switch .view-btn").forEach((btn) => { btn.disabled = true; });
    $("#editor-date").textContent = formatDateTitle(entry.entry_date || row.entry_date);
    renderEditorTitle(entry.title || row.title || "");
    const deletedAt = entry.deleted_at || row.deleted_at || "-";
    $("#editor-meta").textContent = `回收站 · 已删除于 ${formatTime(deletedAt)}`;
    updateGotoDayButton();
    $("#entry-md").value = entry.content_md || "";
    $("#entry-md").disabled = true;
    setSelectedMoods(entry.moods || []);
    setSelectedTags(entry.tags || []);
    setMoodPickerDisabled(true);
    setTagPickerDisabled(true);
    state.currentAttachments = entry.attachments || [];
    renderAttachments();
    renderPreview();
    const actions = document.createElement("div");
    actions.className = "row gap trash-actions";
    actions.innerHTML = `
      <button type="button" class="btn primary sm" id="trash-restore">恢复</button>
      <button type="button" class="btn danger ghost sm" id="trash-purge">彻底删除</button>
    `;
    const preview = $("#entry-preview");
    preview.prepend(actions);
    $("#btn-save").disabled = true;
    $("#btn-star").disabled = true;
    $("#btn-history").disabled = true;
    $("#btn-delete").disabled = true;
    $("#trash-restore").onclick = async () => {
      await api(`/api/entries/${row.id}/restore`, { method: "POST" });
      state.trashView = false;
      $$("#view-switch .view-btn").forEach((btn) => { btn.disabled = false; });
      const preferred = localStorage.getItem("diary_editor_view") || "split";
      setEditorView(preferred, { persist: false });
      switchTab("timeline");
      openEntry(row.id, { dateIso: row.entry_date, skipSave: true });
    };
    $("#trash-purge").onclick = async () => {
      if (!confirm("彻底删除后不可恢复，确定吗？")) return;
      await api(`/api/entries/${row.id}/purge`, { method: "DELETE" });
      state.selectedEntryId = null;
      state.trashView = false;
      switchTab("trash");
    };
  }

  async function applyEntryToEditor(entry, iso) {
    state.trashView = false;
    state.selectedDate = iso || entry.entry_date;
    state.selectedEntryId = entry.id || null;
    state.dirty = false;
    resetRevisionTracking(entry.content_md || "");
    $$("#view-switch .view-btn").forEach((btn) => { btn.disabled = false; });
    $("#editor-date").textContent = formatDateTitle(state.selectedDate);
    renderEditorTitle(entry.title || "");
    $("#editor-meta").textContent = entry.id
      ? `更新于 ${formatTime(entry.updated_at)}`
      : "新日记";
    updateGotoDayButton();
    const ta = $("#entry-md");
    // Allow typing on empty days; first save will create an entry.
    ta.disabled = state.editorView === "preview";
    ta.value = entry.content_md || "";
    ta.scrollTop = 0;
    setSelectedMoods(entry.moods || []);
    setSelectedTags(entry.tags || []);
    const metaDisabled = state.editorView === "preview" || !state.selectedDate;
    setMoodPickerDisabled(metaDisabled);
    setTagPickerDisabled(metaDisabled);
    state.currentAttachments = entry.attachments || [];
    renderAttachments();
    renderPreview();
    const preview = $("#entry-preview");
    if (preview) preview.scrollTop = 0;
    $("#btn-save").disabled = state.editorView === "preview";
    $("#btn-star").disabled = !entry.id;
    $("#btn-history").disabled = !entry.id;
    $("#btn-delete").disabled = !entry.id;
    $("#btn-star").textContent = entry.is_starred ? "★ 已星标" : "☆ 星标";
    $("#btn-star").dataset.starred = entry.is_starred ? "1" : "0";
    renderDayEntryList();
  }

  async function openEntry(entryId, opts = {}) {
    if (state.openingDate) return;
    state.openingDate = true;
    try {
      if (!opts.skipSave && state.dirty && state.selectedEntryId && state.selectedEntryId !== entryId) {
        try {
          await saveEntry({ silent: true });
        } catch (e) {
          if (!confirm(`切换前自动保存失败：${e.message || "未知错误"}\n仍要切换并丢弃修改？`)) return;
          state.dirty = false;
          clearAutosave();
        }
      }
      clearAutosave();
      const entry = await api(`/api/entries/${entryId}`);
      const iso = opts.dateIso || entry.entry_date;
      const [y, m] = iso.split("-").map(Number);
      state.cal.year = y;
      state.cal.month = m;
      await applyEntryToEditor(entry, iso);
      await refreshDayEntries(iso);
      if (state.tab === "calendar" && state.calMode === "month") renderCalendar();
      else if (state.tab !== "calendar" && state.tab !== "account") loadTimeline(state.tab);
      if (isMobileLayout()) {
        // Prefer single-pane editing on phones; keep user's desktop preference intact.
        if (state.editorView === "split" && !state.trashView) {
          setEditorView("edit", { persist: false });
        }
        setMobilePane("editor");
      }
    } finally {
      state.openingDate = false;
    }
  }

  async function openDate(iso) {
    if (state.openingDate) return;
    state.openingDate = true;
    try {
      if (state.dirty && state.selectedDate && state.selectedDate !== iso) {
        try {
          await saveEntry({ silent: true });
        } catch (e) {
          if (!confirm(`切换前自动保存失败：${e.message || "未知错误"}\n仍要切换并丢弃修改？`)) return;
          state.dirty = false;
          clearAutosave();
        }
      }
      clearAutosave();
      state.selectedDate = iso;
      state.dirty = false;
      const [y, m] = iso.split("-").map(Number);
      state.cal.year = y;
      state.cal.month = m;
      const rows = await refreshDayEntries(iso);

      // Mobile calendar: stop on the day-entry picker so multi-entry days are easy to choose.
      if (isMobileLayout() && state.tab === "calendar" && state.calMode === "month") {
        state.selectedEntryId = rows.find((r) => r.id === state.selectedEntryId)?.id || null;
        renderDayEntryList();
        renderCalendar();
        setMobilePane("day");
        return;
      }

      if (rows.length) {
        const prefer =
          rows.find((r) => r.id === state.selectedEntryId) || rows[0];
        state.openingDate = false;
        await openEntry(prefer.id, { dateIso: iso, skipSave: true });
        return;
      }
      state.selectedEntryId = null;
      await applyEntryToEditor(
        {
          id: 0,
          entry_date: iso,
          content_md: "",
          moods: [],
          tags: [],
          attachments: [],
          is_starred: false,
          updated_at: null,
        },
        iso
      );
      if (state.tab === "calendar" && state.calMode === "month") renderCalendar();
      else if (state.tab !== "calendar" && state.tab !== "account") loadTimeline(state.tab);
    } finally {
      state.openingDate = false;
    }
  }

  function renderAttachments() {
    const bar = $("#attachments-bar");
    const list = $("#attachments-list");
    const rows = state.currentAttachments || [];
    if (!rows.length) {
      hide(bar);
      list.innerHTML = "";
      return;
    }
    show(bar);
    list.innerHTML = "";
    rows.forEach((att) => {
      const el = document.createElement("div");
      el.className = "att-item";
      const url = fileUrl(att.url);
      const thumb = att.is_image
        ? `<img src="${escapeHtml(url)}" alt="" />`
        : `<span class="chip">FILE</span>`;
      el.innerHTML = `
        ${thumb}
        <div>
          <div class="att-name" title="${escapeHtml(att.original_name)}">${escapeHtml(att.original_name)}</div>
          <div class="row gap">
            <a class="btn ghost sm" href="${escapeHtml(url)}" target="_blank" rel="noopener">打开</a>
            <button type="button" class="btn ghost sm" data-insert="${att.id}">插入</button>
            <button type="button" class="btn danger ghost sm" data-del="${att.id}">删除</button>
          </div>
        </div>`;
      el.querySelector("[data-insert]").onclick = () => insertAttachment(att);
      el.querySelector("[data-del]").onclick = () => deleteAttachment(att.id);
      list.appendChild(el);
    });
  }

  function insertAttachment(att) {
    const url = att.url;
    if (att.is_image) insertBlock(`![${att.original_name}](${url})\n`);
    else insertBlock(`[${att.original_name}](${url})\n`);
  }

  async function deleteAttachment(id) {
    if (!state.selectedEntryId) return;
    if (!confirm("删除该附件？")) return;
    await api(`/api/entries/${state.selectedEntryId}/files/${id}`, { method: "DELETE" });
    state.currentAttachments = (state.currentAttachments || []).filter((a) => a.id !== id);
    renderAttachments();
  }

  async function uploadSelectedFile(file, asImage) {
    if (!file) return;
    if (!state.selectedEntryId) {
      if (!state.selectedDate) return;
      const created = await api(`/api/entries/by-date/${state.selectedDate}`, { method: "POST" });
      state.selectedEntryId = created.id;
      await refreshDayEntries(state.selectedDate);
    }
    const fd = new FormData();
    fd.append("file", file);
    showTransfer(`上传 ${file.name}…`, 0);
    try {
      const att = await apiUpload(`/api/entries/${state.selectedEntryId}/files`, fd, (pct) => {
        showTransfer(`上传 ${file.name}… ${pct}%`, pct);
      });
      state.currentAttachments = [...(state.currentAttachments || []), att];
      renderAttachments();
      if (asImage || att.is_image) insertAttachment(att);
      $("#btn-star").disabled = false;
      $("#btn-history").disabled = false;
      $("#btn-delete").disabled = false;
      showTransfer("上传完成", 100);
      setTimeout(hideTransfer, 800);
      return att;
    } catch (e) {
      hideTransfer();
      throw e;
    }
  }

  function renderPreview() {
    const md = $("#entry-md").value;
    const root = $("#entry-preview");
    if (window.marked) {
      root.innerHTML = marked.parse(md || "_暂无内容_");
      root.querySelectorAll("img").forEach((img) => {
        const src = img.getAttribute("src") || "";
        if (src.startsWith("/api/entries/")) img.setAttribute("src", fileUrl(src));
      });
      root.querySelectorAll("a").forEach((a) => {
        const href = a.getAttribute("href") || "";
        if (href.startsWith("/api/entries/")) a.setAttribute("href", fileUrl(href));
      });
    } else {
      root.textContent = md;
    }
    // Keep split panes aligned after markdown reflow.
    if (state.editorView === "split") {
      const ta = $("#entry-md");
      if (ta && root) syncSplitScroll(ta, root);
    }
  }

  let splitScrollLock = false;

  function syncSplitScroll(from, to) {
    if (!from || !to || splitScrollLock) return;
    const fromMax = from.scrollHeight - from.clientHeight;
    const toMax = to.scrollHeight - to.clientHeight;
    splitScrollLock = true;
    if (fromMax <= 0 || toMax <= 0) {
      to.scrollTop = fromMax <= 0 ? 0 : to.scrollTop;
    } else {
      to.scrollTop = (from.scrollTop / fromMax) * toMax;
    }
    requestAnimationFrame(() => {
      splitScrollLock = false;
    });
  }

  async function saveEntry(opts = {}) {
    if (!state.selectedDate || state.saving) return;
    const silent = !!opts.silent;
    const forceRevision = !!opts.forceRevision;
    const content = $("#entry-md").value;
    const createRevision = !silent || forceRevision;
    const ta = $("#entry-md");
    const scrollTop = ta ? ta.scrollTop : 0;
    const preview = $("#entry-preview");
    const previewScroll = preview ? preview.scrollTop : 0;
    state.saving = true;
    try {
      if (!state.selectedEntryId) {
        const created = await api(`/api/entries/by-date/${state.selectedDate}`, { method: "POST" });
        state.selectedEntryId = created.id;
      }
      const body = {
        content_md: content,
        moods: getSelectedMoods(),
        tags: getSelectedTags(),
        create_revision: createRevision,
      };
      const entry = await api(`/api/entries/${state.selectedEntryId}`, {
        method: "PUT",
        body: JSON.stringify(body),
      });
      state.selectedEntryId = entry.id;
      state.dirty = false;
      clearAutosave();
      hideAutosaveError();
      if (createRevision) markRevisionCheckpoint(content);
      state.currentAttachments = entry.attachments || state.currentAttachments || [];
      if (!silent) renderAttachments();
      if (!silent) {
        $("#editor-meta").textContent = `已保存 ${formatTime(entry.updated_at)}`;
      } else if (forceRevision) {
        $("#editor-meta").textContent = `已自动存档 ${formatTime(entry.updated_at)}`;
      } else {
        $("#editor-meta").textContent = `已自动保存 ${formatTime(entry.updated_at)}`;
      }
      $("#btn-star").disabled = false;
      $("#btn-history").disabled = false;
      $("#btn-delete").disabled = false;
      $("#btn-star").textContent = entry.is_starred ? "★ 已星标" : "☆ 星标";
      $("#entry-md").disabled = state.editorView === "preview";
      $("#btn-save").disabled = state.editorView === "preview";
      if (!silent) {
        await loadMetaOptions();
        await refreshDayEntries(state.selectedDate);
        if (state.tab === "calendar" && state.calMode === "month") renderCalendar();
        else if (state.tab !== "calendar" && state.tab !== "account") loadTimeline(state.tab);
      } else if (state.tab === "calendar" && state.calMode === "month") {
        await refreshDayEntries(state.selectedDate);
        renderCalendar();
      }
      if (ta) ta.scrollTop = scrollTop;
      if (preview) preview.scrollTop = previewScroll;
    } finally {
      state.saving = false;
    }
  }

  async function toggleStar() {
    if (!state.selectedEntryId) return;
    const next = $("#btn-star").dataset.starred !== "1";
    const entry = await api(`/api/entries/${state.selectedEntryId}/star`, {
      method: "PATCH",
      body: JSON.stringify({ is_starred: next }),
    });
    $("#btn-star").dataset.starred = entry.is_starred ? "1" : "0";
    $("#btn-star").textContent = entry.is_starred ? "★ 已星标" : "☆ 星标";
    await refreshDayEntries(state.selectedDate);
    if (state.tab === "calendar" && state.calMode === "month") renderCalendar();
    else if (state.tab !== "calendar") loadTimeline(state.tab);
  }

  async function deleteEntry() {
    if (!state.selectedEntryId || !state.selectedDate) return;
    if (!confirm("移到回收站？")) return;
    const deletedDate = state.selectedDate;
    const deletedId = state.selectedEntryId;
    clearAutosave();
    await api(`/api/entries/${deletedId}`, { method: "DELETE" });
    state.dirty = false;
    state.selectedEntryId = null;
    if (state.tab === "calendar" && state.calMode === "month") renderCalendar();
    else if (state.tab === "trash") loadTimeline("trash");
    else if (state.tab !== "calendar" && state.tab !== "account") loadTimeline(state.tab);
    await openDate(deletedDate);
    $("#editor-meta").textContent = `${formatDateTitle(deletedDate)} 的一篇已移到回收站`;
  }

  async function showHistory() {
    if (!state.selectedEntryId) return;
    const rows = await api(`/api/entries/${state.selectedEntryId}/revisions`);
    $("#modal-title").textContent = `历史版本 · ${state.selectedDate}`;
    const body = $("#modal-body");
    body.innerHTML = "";
    if (!rows.length) {
      body.innerHTML = `<p class="muted">暂无历史</p>`;
    } else {
      rows.forEach((rev) => {
        const el = document.createElement("div");
        el.className = "rev-item";
        el.innerHTML = `
          <div class="row gap" style="justify-content:space-between">
            <strong>v${rev.version}</strong>
            <span class="muted sm">${formatTime(rev.created_at)}</span>
          </div>
          <pre>${escapeHtml(rev.content_md || "")}</pre>
          <button class="btn sm" data-ver="${rev.version}">回滚到此版本</button>
        `;
        el.querySelector("button").onclick = async () => {
          if (!confirm(`回滚到 v${rev.version}？当前内容会进入历史`)) return;
          await api(`/api/entries/${state.selectedEntryId}/revisions/${rev.version}/restore`, {
            method: "POST",
          });
          hide($("#modal"));
          openEntry(state.selectedEntryId, { dateIso: state.selectedDate, skipSave: true });
        };
        body.appendChild(el);
      });
    }
    show($("#modal"));
  }

  function formatTime(v) {
    if (!v) return "-";
    return String(v).replace("T", " ").slice(0, 19);
  }

  function escapeHtml(s) {
    return String(s)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  // ---- Markdown helpers ----
  // Prefer execCommand('insertText') so Ctrl/Cmd+Z undo stack stays intact.
  function replaceRange(ta, start, end, text) {
    ta.focus({ preventScroll: true });
    ta.setSelectionRange(start, end);
    let ok = false;
    try {
      ok = document.execCommand("insertText", false, text);
    } catch {
      ok = false;
    }
    if (!ok) {
      const value = ta.value;
      ta.setRangeText(text, start, end, "end");
      // dispatch input so listeners still fire if any
      ta.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
    }
  }

  function withEditorSelection(fn) {
    const ta = $("#entry-md");
    if (!ta || ta.disabled) return;
    const scrollTop = ta.scrollTop;
    const preview = $("#entry-preview");
    const previewScroll = preview ? preview.scrollTop : 0;
    fn(ta);
    requestAnimationFrame(() => {
      ta.scrollTop = scrollTop;
      if (preview) preview.scrollTop = previewScroll;
    });
    state.dirty = true;
    renderPreview();
    if (preview) preview.scrollTop = previewScroll;
    scheduleAutosave();
  }

  function toggleSurround(before, after = before, placeholder = "") {
    withEditorSelection((ta) => {
      let start = ta.selectionStart;
      let end = ta.selectionEnd;
      const value = ta.value;

      if (start < end) {
        const selected = value.slice(start, end);
        // already wrapped inside selection: **text**
        if (
          selected.startsWith(before) &&
          selected.endsWith(after) &&
          selected.length >= before.length + after.length
        ) {
          const inner = selected.slice(before.length, selected.length - after.length);
          replaceRange(ta, start, end, inner);
          ta.setSelectionRange(start, start + inner.length);
          return;
        }
        // markers just outside selection
        if (
          start >= before.length &&
          value.slice(start - before.length, start) === before &&
          value.slice(end, end + after.length) === after
        ) {
          replaceRange(ta, start - before.length, end + after.length, selected);
          const from = start - before.length;
          ta.setSelectionRange(from, from + selected.length);
          return;
        }
        // wrap
        replaceRange(ta, start, end, before + selected + after);
        ta.setSelectionRange(start + before.length, start + before.length + selected.length);
        return;
      }

      // caret only: insert wrapped placeholder and select it
      replaceRange(ta, start, end, before + placeholder + after);
      ta.setSelectionRange(start + before.length, start + before.length + placeholder.length);
    });
  }

  function toggleLinePrefix(prefix) {
    withEditorSelection((ta) => {
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      const value = ta.value;
      const lineStart = value.lastIndexOf("\n", start - 1) + 1;
      const lineEnd = value.indexOf("\n", end);
      const endPos = lineEnd === -1 ? value.length : lineEnd;
      const block = value.slice(lineStart, endPos);
      const lines = block.split("\n");
      const meaningful = lines.filter((l) => l.trim().length > 0);
      const allOn =
        meaningful.length > 0 && meaningful.every((l) => l.startsWith(prefix));
      const nextBlock = lines
        .map((line) => {
          if (!line.trim()) return line;
          if (allOn) return line.startsWith(prefix) ? line.slice(prefix.length) : line;
          return line.startsWith(prefix) ? line : prefix + line;
        })
        .join("\n");
      replaceRange(ta, lineStart, endPos, nextBlock);
      ta.setSelectionRange(lineStart, lineStart + nextBlock.length);
    });
  }

  function toggleHeading(level) {
    const prefix = `${"#".repeat(level)} `;
    withEditorSelection((ta) => {
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      const value = ta.value;
      const lineStart = value.lastIndexOf("\n", start - 1) + 1;
      const lineEnd = value.indexOf("\n", end);
      const endPos = lineEnd === -1 ? value.length : lineEnd;
      const block = value.slice(lineStart, endPos);
      const lines = block.split("\n");
      const headingRe = /^#{1,6}\s+/;
      const meaningful = lines.filter((l) => l.trim().length > 0);
      const allSame =
        meaningful.length > 0 &&
        meaningful.every((l) => l.startsWith(prefix));
      const nextBlock = lines
        .map((line) => {
          if (!line.trim()) return line;
          const stripped = line.replace(headingRe, "");
          if (allSame) return stripped;
          return prefix + stripped;
        })
        .join("\n");
      replaceRange(ta, lineStart, endPos, nextBlock);
      ta.setSelectionRange(lineStart, lineStart + nextBlock.length);
    });
  }

  function insertBlock(text) {
    withEditorSelection((ta) => {
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      const value = ta.value;
      const needsNL = start > 0 && value[start - 1] !== "\n" ? "\n" : "";
      const insertion = needsNL + text;
      replaceRange(ta, start, end, insertion);
      const pos = start + insertion.length;
      ta.setSelectionRange(pos, pos);
    });
  }

  function applyMd(action) {
    switch (action) {
      case "bold": return toggleSurround("**", "**", "粗体");
      case "italic": return toggleSurround("*", "*", "斜体");
      case "strike": return toggleSurround("~~", "~~", "删除线");
      case "h1": return toggleHeading(1);
      case "h2": return toggleHeading(2);
      case "h3": return toggleHeading(3);
      case "quote": return toggleLinePrefix("> ");
      case "ul": return toggleLinePrefix("- ");
      case "ol": return toggleLinePrefix("1. ");
      case "task": return toggleLinePrefix("- [ ] ");
      case "code": return toggleSurround("`", "`", "code");
      case "codeblock": return insertBlock("```\n代码\n```\n");
      case "link": {
        const ta = $("#entry-md");
        const selected = ta.value.slice(ta.selectionStart, ta.selectionEnd) || "链接文字";
        // links: wrap once; second press on [text](url) unwraps roughly
        return toggleSurround("[", "](https://)", selected);
      }
      case "image": return insertBlock("![描述](https://)\n");
      case "hr": return insertBlock("\n---\n");
      default: return;
    }
  }

  // events
  $("#auth-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("#auth-error").textContent = "";
    try {
      const body = {
        username: $("#auth-username").value.trim(),
        password: $("#auth-password").value,
      };
      const data = await api("/api/auth/login", { method: "POST", body: JSON.stringify(body) });
      setToken(data.access_token, data.username, data.role);
      enterApp();
    } catch (err) {
      $("#auth-error").textContent = err.message || "登录失败";
    }
  });

  $("#btn-register").addEventListener("click", async () => {
    $("#auth-error").textContent = "";
    try {
      const body = {
        username: $("#auth-username").value.trim(),
        password: $("#auth-password").value,
      };
      const data = await api("/api/auth/register", { method: "POST", body: JSON.stringify(body) });
      setToken(data.access_token, data.username, data.role);
      enterApp();
    } catch (err) {
      $("#auth-error").textContent = err.message || "注册失败";
    }
  });

  $("#btn-logout").addEventListener("click", () => logout(false));
  $("#btn-logout-account").addEventListener("click", () => logout(false));
  $("#btn-account").addEventListener("click", () => switchTab("account"));
  $$(".tab").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));

  $("#form-password").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = $("#password-msg");
    msg.className = "form-msg";
    msg.textContent = "";
    const currentPassword = $("#current-password").value;
    const newPassword = $("#new-password").value;
    const newPassword2 = $("#new-password2").value;
    if (newPassword !== newPassword2) {
      msg.textContent = "两次输入的新密码不一致";
      msg.className = "form-msg err";
      return;
    }
    try {
      await api("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      msg.textContent = "密码已更新";
      msg.className = "form-msg ok";
      $("#current-password").value = "";
      $("#new-password").value = "";
      $("#new-password2").value = "";
    } catch (err) {
      msg.textContent = err.message || "修改失败";
      msg.className = "form-msg err";
    }
  });

  $("#form-username").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = $("#username-msg");
    msg.className = "form-msg";
    msg.textContent = "";
    try {
      const data = await api("/api/auth/change-username", {
        method: "POST",
        body: JSON.stringify({
          new_username: $("#new-username").value.trim(),
          password: $("#username-password").value,
        }),
      });
      setToken(data.access_token, data.username, data.role);
      $("#username-password").value = "";
      msg.textContent = "用户名已更新";
      msg.className = "form-msg ok";
      await loadAccount();
    } catch (err) {
      msg.textContent = err.message || "修改失败";
      msg.className = "form-msg err";
    }
  });

  $("#form-create-user").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = $("#create-user-msg");
    msg.className = "form-msg";
    msg.textContent = "";
    try {
      await api("/api/users", {
        method: "POST",
        body: JSON.stringify({
          username: $("#create-username").value.trim(),
          password: $("#create-password").value,
          role: $("#create-role").value,
        }),
      });
      msg.textContent = "用户已创建";
      msg.className = "form-msg ok";
      $("#create-username").value = "";
      $("#create-password").value = "";
      $("#create-role").value = "user";
      await loadUsers();
    } catch (err) {
      msg.textContent = err.message || "创建失败";
      msg.className = "form-msg err";
    }
  });

  $("#form-settings").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = $("#settings-msg");
    msg.className = "form-msg";
    msg.textContent = "";
    try {
      const cfg = await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          app_name: $("#cfg-app-name").value.trim(),
          allow_register: $("#cfg-allow-register").value === "true",
          max_revisions_per_entry: Number($("#cfg-max-revisions").value),
          trash_retain_days: Number($("#cfg-trash-days").value),
          access_token_expire_hours: Number($("#cfg-token-hours").value),
          autosave_delay_ms: Number($("#cfg-autosave-ms").value),
          min_password_length: Number($("#cfg-min-password").value),
          default_editor_view: $("#cfg-default-view").value,
          default_split_orient: $("#cfg-default-orient").value,
        }),
      });
      state.autosaveDelayMs = Number(cfg.autosave_delay_ms) || 1500;
      if (cfg.app_name) document.title = cfg.app_name;
      msg.textContent = "配置已保存";
      msg.className = "form-msg ok";
    } catch (err) {
      msg.textContent = err.message || "保存失败";
      msg.className = "form-msg err";
    }
  });

  $("#btn-purge-trash").addEventListener("click", async () => {
    const msg = $("#settings-msg");
    try {
      const res = await api("/api/entries/maintenance/purge-expired-trash", { method: "POST" });
      msg.textContent = `已清理过期回收站 ${res.purged || 0} 篇`;
      msg.className = "form-msg ok";
    } catch (err) {
      msg.textContent = err.message || "清理失败";
      msg.className = "form-msg err";
    }
  });

  $("#cal-prev").addEventListener("click", () => {
    if (state.calMode === "year") {
      state.cal.year -= 1;
      renderYear();
      return;
    }
    closeMonthPicker();
    let { year, month } = state.cal;
    month -= 1;
    if (month < 1) { month = 12; year -= 1; }
    state.cal = { year, month };
    renderCalendar();
  });
  $("#cal-next").addEventListener("click", () => {
    if (state.calMode === "year") {
      state.cal.year += 1;
      renderYear();
      return;
    }
    closeMonthPicker();
    let { year, month } = state.cal;
    month += 1;
    if (month > 12) { month = 1; year += 1; }
    state.cal = { year, month };
    renderCalendar();
  });
  $("#cal-title").addEventListener("click", () => {
    if (state.calMode === "year") return;
    toggleMonthPicker();
  });
  $("#mp-prev-year")?.addEventListener("click", async () => {
    state.monthPickerYear -= 1;
    await loadMonthPickerMarks(state.monthPickerYear);
    renderMonthPicker();
  });
  $("#mp-next-year")?.addEventListener("click", async () => {
    state.monthPickerYear += 1;
    await loadMonthPickerMarks(state.monthPickerYear);
    renderMonthPicker();
  });
  document.addEventListener("click", (e) => {
    if (!state.monthPickerOpen) return;
    const picker = $("#month-picker");
    const title = $("#cal-title");
    if (picker?.contains(e.target) || title?.contains(e.target)) return;
    closeMonthPicker();
  });
  $("#cal-year-toggle").addEventListener("click", () => {
    closeMonthPicker();
    enterYearMode();
  });
  $("#cal-today").addEventListener("click", () => {
    const t = new Date();
    state.cal = { year: t.getFullYear(), month: t.getMonth() + 1 };
    closeMonthPicker();
    openDate(toISO(t.getFullYear(), t.getMonth() + 1, t.getDate())).then(() => {
      if (state.calMode === "year") enterYearMode();
      else enterMonthMode();
    });
  });
  $("#btn-new-entry")?.addEventListener("click", () => {
    createEntryForSelectedDay().catch((e) => alert(e.message || "新建失败"));
  });
  $("#btn-goto-day")?.addEventListener("click", () => {
    if (!state.selectedDate) return;
    jumpToDay(state.selectedDate, state.selectedEntryId).catch((e) => alert(e.message || "跳转失败"));
  });
  $("#year-prev").addEventListener("click", () => {
    state.cal.year -= 1;
    renderYear();
  });
  $("#year-next").addEventListener("click", () => {
    state.cal.year += 1;
    renderYear();
  });
  $("#year-back-month").addEventListener("click", () => enterMonthMode());

  $("#btn-search-toggle")?.addEventListener("click", () => expandSearch(true));
  $("#btn-search-collapse")?.addEventListener("click", () => collapseSearch());
  $("#search-q").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      const tab = state.tab === "calendar" ? "timeline" : state.tab;
      if (state.tab === "calendar") switchTab("timeline");
      else loadTimeline(tab);
    }
    if (e.key === "Escape") collapseSearch();
  });
  $("#btn-search")?.addEventListener("click", () => {
    if (state.tab === "calendar") switchTab("timeline");
    else loadTimeline(state.tab);
  });
  ["search-mood", "search-tag", "search-from", "search-to"].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener("change", () => {
      updateSearchToggleState();
      if (state.tab === "trash") return;
      if (state.tab === "calendar") switchTab("timeline");
      else loadTimeline(state.tab);
    });
  });
  $("#search-q").addEventListener("input", () => updateSearchToggleState());
  $("#entry-md").addEventListener("input", () => {
    state.dirty = true;
    renderPreview();
    scheduleAutosave();
  });
  $("#entry-md").addEventListener("scroll", () => {
    if (state.editorView !== "split") return;
    syncSplitScroll($("#entry-md"), $("#entry-preview"));
  });
  $("#entry-preview").addEventListener("scroll", () => {
    if (state.editorView !== "split") return;
    syncSplitScroll($("#entry-preview"), $("#entry-md"));
  });
  $("#mood-toggle").addEventListener("click", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    if ($("#mood-toggle").disabled) return;
    try {
      await ensureEntryExists();
    } catch (err) {
      alert(err.message || "请先选择日期");
      return;
    }
    hide($("#tag-menu"));
    $("#mood-menu").classList.toggle("hidden");
  });
  $("#tag-toggle").addEventListener("click", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    if ($("#tag-toggle").disabled) return;
    try {
      await ensureEntryExists();
    } catch (err) {
      alert(err.message || "请先选择日期");
      return;
    }
    hide($("#mood-menu"));
    $("#tag-menu").classList.toggle("hidden");
  });
  $("#editor-entry-title")?.addEventListener("click", () => {
    beginEditTitle().catch((err) => alert(err.message || "无法编辑标题"));
  });
  document.addEventListener("click", (e) => {
    const moodPicker = $("#mood-picker");
    const tagPicker = $("#tag-picker");
    if (moodPicker && !moodPicker.contains(e.target)) hide($("#mood-menu"));
    if (tagPicker && !tagPicker.contains(e.target)) hide($("#tag-menu"));
  });
  // avoid browser scrolling focused checkbox into view (page jump),
  // but never block the "add new mood/tag" text inputs from taking focus
  ["mood-menu", "tag-menu"].forEach((id) => {
    const menu = document.getElementById(id);
    if (!menu) return;
    menu.addEventListener("mousedown", (e) => {
      const el = e.target;
      if (!el) return;
      if (el.closest(".tag-add-row") || (el.matches && el.matches('input[type="text"]'))) return;
      if (el.closest("label") || (el.matches && el.matches('input[type="checkbox"], button'))) {
        e.preventDefault();
      }
    });
    menu.addEventListener("click", (e) => e.stopPropagation());
  });
  $("#tag-add-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      addTagFromInput();
    }
  });
  $("#mood-add-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      addMoodFromInput();
    }
  });
  $("#btn-upload-image").addEventListener("click", () => $("#file-image").click());
  $("#btn-upload-file").addEventListener("click", () => $("#file-attach").click());
  $("#file-image").addEventListener("change", async () => {
    const f = $("#file-image").files?.[0];
    $("#file-image").value = "";
    if (!f) return;
    try { await uploadSelectedFile(f, true); }
    catch (e) { alert(e.message || "上传失败"); }
  });
  $("#file-attach").addEventListener("change", async () => {
    const f = $("#file-attach").files?.[0];
    $("#file-attach").value = "";
    if (!f) return;
    try { await uploadSelectedFile(f, false); }
    catch (e) { alert(e.message || "上传失败"); }
  });
  $("#entry-md").addEventListener("paste", async (e) => {
    const items = e.clipboardData?.items;
    if (!items || !state.selectedDate) return;
    for (const item of items) {
      if (item.type && item.type.startsWith("image/")) {
        e.preventDefault();
        const file = item.getAsFile();
        if (!file) return;
        try { await uploadSelectedFile(file, true); }
        catch (err) { alert(err.message || "粘贴图片失败"); }
        return;
      }
    }
  });
  $("#btn-export").addEventListener("click", async () => {
    try {
      showTransfer("正在打包导出…", 10);
      const res = await api("/api/entries/export", { raw: true });
      showTransfer("下载导出文件…", 70);
      const blob = await res.blob();
      const a = document.createElement("a");
      const url = URL.createObjectURL(blob);
      a.href = url;
      a.download = `diary-${state.username || "export"}.zip`;
      a.click();
      URL.revokeObjectURL(url);
      showTransfer("导出完成", 100);
      setTimeout(hideTransfer, 900);
    } catch (e) {
      hideTransfer();
      alert(e.message || "导出失败");
    }
  });
  $("#btn-import").addEventListener("click", () => $("#file-import").click());
  $("#file-import").addEventListener("change", async () => {
    const f = $("#file-import").files?.[0];
    $("#file-import").value = "";
    const msg = $("#import-msg");
    if (!f) return;
    msg.className = "form-msg";
    msg.textContent = "导入中…";
    showTransfer(`导入 ${f.name}…`, 0);
    try {
      const fd = new FormData();
      fd.append("file", f);
      const res = await apiUpload("/api/entries/import", fd, (pct) => {
        showTransfer(`导入上传 ${pct}%…`, pct);
      });
      showTransfer("解析导入中…", 95);
      msg.textContent = `导入完成：${res.imported} 篇` + (res.errors?.length ? `；警告 ${res.errors.length}` : "");
      msg.className = "form-msg ok";
      await loadMetaOptions();
      if (state.selectedDate) await openDate(state.selectedDate);
      showTransfer("导入完成", 100);
      setTimeout(hideTransfer, 900);
    } catch (e) {
      hideTransfer();
      msg.textContent = e.message || "导入失败";
      msg.className = "form-msg err";
    }
  });
  $("#btn-db-backup")?.addEventListener("click", async () => {
    const msg = $("#backup-msg");
    msg.className = "form-msg";
    msg.textContent = "备份中…";
    showTransfer("正在备份数据库…", 30);
    try {
      const info = await api("/api/settings/db-backups", { method: "POST" });
      msg.textContent = `备份完成：${info.path}（${formatBytes(info.bytes)}）`;
      msg.className = "form-msg ok";
      await loadDbBackups();
      showTransfer("数据库备份完成", 100);
      setTimeout(hideTransfer, 900);
    } catch (e) {
      hideTransfer();
      msg.textContent = e.message || "备份失败";
      msg.className = "form-msg err";
    }
  });
  $("#btn-db-backup-refresh")?.addEventListener("click", () => {
    loadDbBackups().catch((e) => {
      const msg = $("#backup-msg");
      msg.textContent = e.message || "刷新失败";
      msg.className = "form-msg err";
    });
  });
  $("#autosave-retry")?.addEventListener("click", () => {
    hideAutosaveError();
    saveEntry({ silent: true }).catch((e) => showAutosaveError(e.message || "未知错误"));
  });
  window.addEventListener("beforeunload", (e) => {
    if (!state.dirty) return;
    e.preventDefault();
    e.returnValue = "";
  });
  $$("#view-switch .view-btn").forEach((btn) => {
    btn.addEventListener("click", () => setEditorView(btn.dataset.view));
  });
  $("#btn-editor-focus")?.addEventListener("click", () => {
    if (state.tab === "account") return;
    setEditorFocus(!state.editorFocus);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !state.editorFocus) return;
    // Don't steal Esc from title edit / open menus.
    if ($("#editor-entry-title")?.dataset.editing === "1") return;
    if (!$("#mood-menu")?.classList.contains("hidden")) return;
    if (!$("#tag-menu")?.classList.contains("hidden")) return;
    e.preventDefault();
    setEditorFocus(false);
  });
  $$("#split-orient-switch .view-btn").forEach((btn) => {
    btn.addEventListener("click", () => setSplitOrient(btn.dataset.orient));
  });
  $("#btn-save").addEventListener("click", () => saveEntry().catch((e) => alert(e.message)));
  $("#btn-star").addEventListener("click", () => toggleStar().catch((e) => alert(e.message)));
  $("#btn-delete").addEventListener("click", () => deleteEntry().catch((e) => alert(e.message)));
  $("#btn-history").addEventListener("click", () => showHistory().catch((e) => alert(e.message)));
  $("#modal-close").addEventListener("click", () => hide($("#modal")));

  $$("#md-toolbar button").forEach((btn) => {
    btn.addEventListener("mousedown", (e) => e.preventDefault()); // keep textarea selection
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      applyMd(btn.dataset.md);
    });
  });

  $("#entry-md").addEventListener("keydown", (e) => {
    const mod = e.metaKey || e.ctrlKey;
    if (!mod) return;
    const key = e.key.toLowerCase();
    if (key === "b") { e.preventDefault(); applyMd("bold"); }
    else if (key === "i") { e.preventDefault(); applyMd("italic"); }
    else if (key === "k") { e.preventDefault(); applyMd("link"); }
    else if (key === "s") { e.preventDefault(); saveEntry().catch((err) => alert(err.message)); }
  });

  initThemeControls();
  setMobilePane("list");
  window.addEventListener("resize", () => {
    syncMobileChrome();
  });
  boot().catch((e) => {
    $("#auth-error").textContent = e.message || "无法连接服务";
    show($("#view-auth"));
  });
})();

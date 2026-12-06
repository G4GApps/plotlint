"use strict";

const SHIFTS = ["--", "-", "+", "++"];
const SHIFT_LEVEL = { "--": 0, "-": 1, "+": 2, "++": 3 };

const state = {
  workspace: "",
  books: [],
  series: [],
  packs: [],
  settings: {},
  currentBookPath: "",
  bookData: null,
  canonData: null,
  scrubConfig: null,
  availableStylePacks: ["universal", "en-us", "plain-spoken"],
  activeTab: "board",
  selectedSceneId: "",
  sceneData: null,
  sceneDirty: false,
  autoSaveEnabled: false,
  autoSaveTimer: null,
  previewMode: false,
  focusMode: false,
  onboardingStep: 1,
  boardEdit: { brief: false, clock: false, antagonist: false },
  draftClues: [],
  draftMilestones: [],
  draftChapters: [],
  diagnostics: null,
  dragPayload: null,
  exportHistory: [],
  coverBust: Date.now(),
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showToast(message, isError = false) {
  const bar = $("#toast-bar");
  bar.textContent = message;
  bar.className = `toast-bar ${isError ? "is-err" : "is-ok"}`;
  bar.hidden = false;
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => {
    bar.hidden = true;
  }, 4500);
}

function apiUrl(endpoint, extraParams = {}) {
  const params = new URLSearchParams();
  if (state.currentBookPath) {
    params.set("book", state.currentBookPath);
  }
  for (const [k, v] of Object.entries(extraParams)) {
    if (v !== undefined && v !== null && v !== "") {
      params.set(k, String(v));
    }
  }
  const qs = params.toString();
  return qs ? `${endpoint}?${qs}` : endpoint;
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let data = null;
  try {
    data = await res.json();
  } catch {
    throw new Error(`HTTP ${res.status} (${res.statusText})`);
  }
  if (!res.ok) {
    throw new Error((data && data.error) || `Request failed (${res.status})`);
  }
  return data;
}

function parseCsvList(raw) {
  return String(raw || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function shiftBadgeHtml(pair) {
  if (!Array.isArray(pair) || pair.length !== 2) {
    return `<span class="badge badge-neutral">—</span>`;
  }
  const [fromVal, toVal] = pair;
  const cls =
    toVal === "++" || toVal === "+"
      ? "shift-pos"
      : toVal === "--"
        ? "shift-dneg"
        : "shift-neg";
  return `<span class="shift-badge ${cls}">${esc(fromVal)} &rarr; ${esc(toVal)}</span>`;
}

function statusBadgeHtml(st) {
  const s = String(st || "planned");
  if (s === "locked") return `<span class="badge badge-ok">locked</span>`;
  if (s === "drafted") return `<span class="badge badge-warn">drafted</span>`;
  return `<span class="badge badge-neutral">${esc(s)}</span>`;
}

function sceneThreadsDetailed(scene, canon) {
  const out = [];
  if (Array.isArray(scene.threads) && scene.threads.length > 0) {
    for (const item of scene.threads) {
      if (typeof item === "string" && item) {
        out.push({ key: item, beat: "", rest: "" });
      } else if (item && typeof item === "object") {
        const k = item.key || item.thread;
        if (k) {
          out.push({
            key: String(k),
            beat: String(item.beat || ""),
            rest: String(item.rest || ""),
          });
        }
      }
    }
  }
  if (out.length === 0 && canon && canon.subplot_beats) {
    const beats = canon.subplot_beats[scene.id] || [];
    for (const item of beats) {
      if (typeof item === "string" && item) {
        out.push({ key: item, beat: "", rest: "" });
      } else if (item && typeof item === "object" && !("density_waiver" in item)) {
        const k = item.key || item.thread;
        if (k) {
          out.push({
            key: String(k),
            beat: String(item.beat || ""),
            rest: String(item.rest || ""),
          });
        }
      }
    }
  }
  return out;
}

function sceneThreadsFor(scene, canon) {
  return sceneThreadsDetailed(scene, canon)
    .filter((t) => !t.rest)
    .map((t) => t.key);
}

/* -------------------------------------------------------------------------- */
/* Bootstrap, Onboarding & Navigation                                         */
/* -------------------------------------------------------------------------- */

function updateOnboardingStep(step) {
  state.onboardingStep = Math.max(1, Math.min(3, step));
  $$("#onboarding-form .wizard-step").forEach((el) => {
    el.hidden = Number(el.dataset.step) !== state.onboardingStep;
  });
  $$("#wizard-step-pills .step-pill").forEach((pill) => {
    const n = Number(pill.dataset.step);
    pill.classList.toggle("is-active", n === state.onboardingStep);
    pill.classList.toggle("is-done", n < state.onboardingStep);
  });
  $("#onb-prev-btn").hidden = state.onboardingStep === 1;
  $("#onb-next-btn").hidden = state.onboardingStep === 3;
  $("#onb-submit-btn").hidden = state.onboardingStep !== 3;
}

function renderOnboardingState() {
  const hasBooks = state.books.length > 0;
  $("#onboarding-wizard").hidden = hasBooks;
  $("#studio-main").hidden = !hasBooks;
  $(".tabbar").hidden = !hasBooks;

  if (!hasBooks) {
    const dirInput = $("#onb-dir");
    if (!dirInput.value && state.workspace) {
      dirInput.value = state.workspace;
    }
    const packSel = $("#onb-pack");
    packSel.innerHTML = "";
    const packs = state.packs.length ? state.packs : ["cozy-mystery", "romance", "thriller", "ya-mystery"];
    for (const p of packs) {
      const opt = document.createElement("option");
      opt.value = p;
      opt.textContent = p;
      packSel.appendChild(opt);
    }
    updateOnboardingStep(state.onboardingStep);
  }
}

async function loadWorkspace() {
  const ws = await apiJson("/api/workspace");
  state.workspace = ws.workspace || "";
  state.books = ws.books || [];
  state.series = ws.series || [];
  state.packs = ws.packs || [];
  state.settings = ws.settings || {};
  $("#workspace-path").textContent = state.workspace || "New Workspace";

  const pressInput = $("#press-site-dir-input");
  if (pressInput && state.settings.press_site_dir) {
    pressInput.value = state.settings.press_site_dir;
  }

  const select = $("#book-select");
  select.innerHTML = "";
  if (state.books.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "No books found";
    select.appendChild(opt);
    state.currentBookPath = "";
    state.bookData = null;
    renderHealthBadge();
    renderOnboardingState();
    return;
  }

  for (const b of state.books) {
    const opt = document.createElement("option");
    opt.value = b.path;
    opt.textContent = b.series ? `${b.title} (${b.series})` : b.title;
    select.appendChild(opt);
  }

  if (!state.currentBookPath || !state.books.some((b) => b.path === state.currentBookPath)) {
    state.currentBookPath = state.books[0].path;
  }
  select.value = state.currentBookPath;
  renderOnboardingState();
}

async function loadBook(preserveScene = true) {
  if (!state.currentBookPath && state.books.length === 0) return;
  const [data, scrubRes] = await Promise.all([
    apiJson(apiUrl("/api/book")),
    apiJson(apiUrl("/api/scrub/config")).catch(() => null),
  ]);
  state.bookData = data;
  state.canonData = data.canon || {};
  if (scrubRes && scrubRes.ok) {
    state.scrubConfig = scrubRes.config || {};
    state.availableStylePacks = scrubRes.available_style_packs || state.availableStylePacks;
  } else {
    state.scrubConfig = {};
  }

  state.draftChapters = structuredClone((data.plan && data.plan.chapters) || []);
  state.draftClues = structuredClone((data.plan && data.plan.clues) || []);
  state.draftMilestones = structuredClone((data.plan && data.plan.genre_milestones) || []);

  const scenes = (data.plan && data.plan.scenes) || [];
  if (!preserveScene || !scenes.some((s) => s.id === state.selectedSceneId)) {
    state.selectedSceneId = scenes.length ? scenes[0].id : "";
  }

  renderHealthBadge();
  renderBoard();
  renderChapterGrouper();
  renderSceneSidebarAndOptions();
  renderSetupTab();

  if (state.selectedSceneId) {
    await loadScene(state.selectedSceneId);
  } else {
    state.sceneData = null;
    renderEditorEmpty();
  }

  if (state.activeTab === "diagnostics") {
    await loadDiagnostics();
  }
}

function renderHealthBadge() {
  const badge = $("#health-badge");
  const data = state.bookData;
  if (!data) {
    badge.className = "badge badge-neutral";
    badge.textContent = "No book";
    return;
  }
  const lint = data.lint || {};
  const st = data.status || {};
  const errs = (lint.errors || []).length;
  const warns = (lint.warnings || []).length;
  const stats = `${st.drafted || 0}/${st.total_scenes || 0} drafted · ${st.locked || 0} locked · ${st.total_words || 0}w`;

  if (errs > 0) {
    badge.className = "badge badge-err";
    badge.textContent = `FAIL (${errs} err) · ${stats}`;
  } else if (warns > 0) {
    badge.className = "badge badge-warn";
    badge.textContent = `WARN (${warns}) · ${stats}`;
  } else {
    badge.className = "badge badge-ok";
    badge.textContent = `PASS · ${stats}`;
  }
}

function switchTab(tabName) {
  state.activeTab = tabName;
  for (const btn of $$(".tab-btn")) {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-selected", String(active));
  }
  for (const panel of $$(".tab-panel")) {
    const active = panel.id === `tab-${tabName}`;
    panel.classList.toggle("is-active", active);
    panel.hidden = !active;
  }
  if (tabName === "diagnostics" && !state.diagnostics) {
    loadDiagnostics().catch((err) => showToast(err.message, true));
  }
}

function openNewBookModal() {
  const sel = $("#nb-series-slug");
  sel.innerHTML = "";
  const seriesMap = new Map();
  for (const s of state.series) {
    seriesMap.set(s.slug, s.title || s.slug);
  }
  for (const b of state.books) {
    if (b.series_slug && !seriesMap.has(b.series_slug)) {
      seriesMap.set(b.series_slug, b.series || b.series_slug);
    }
  }
  if (seriesMap.size === 0) {
    showToast("Initialize a workspace and series first.", true);
    return;
  }
  for (const [slug, title] of seriesMap.entries()) {
    const opt = document.createElement("option");
    opt.value = slug;
    opt.textContent = `${title} (${slug})`;
    sel.appendChild(opt);
  }
  $("#nb-title").value = "";
  $("#nb-number").value = "";
  $("#new-book-modal").hidden = false;
  $("#nb-title").focus();
}

function closeNewBookModal() {
  $("#new-book-modal").hidden = true;
}

/* -------------------------------------------------------------------------- */
/* 1. Story Plan Board + Visual Editors + Tension Arc + Thread Matrix        */
/* -------------------------------------------------------------------------- */

function renderBoard() {
  const data = state.bookData;
  if (!data) return;
  const plan = data.plan || {};
  const canon = data.canon || {};
  const status = data.status || {};

  renderBriefCard(plan, data.pack, status);
  renderClockCard(plan);
  renderAntagonistCard(plan);
  renderTensionArc(plan);
  renderThreadBraidMatrix(plan, canon);
  renderCluesEditor(plan);
  renderMomentsEditor(plan);
  renderActsContainer(plan);
  renderSceneMatrix(plan, canon, status);
  renderLintCard("#lint-report-card", data.lint);
}

function renderBriefCard(plan, pack, status) {
  const brief_obj = plan.brief || {};
  const genre = brief_obj.genre || {};
  const goals_obj = brief_obj.protagonist_goals || {};
  const stakes_obj = brief_obj.core_stakes || {};
  const editing = state.boardEdit.brief;

  const viewHtml = `
    <div class="section-header">
      <h2>${esc(plan.title || status.title || "Untitled Book")}</h2>
      <div class="toolbar-actions">
        <span class="mono-pill">${esc((pack && pack.name) || "Default Pack")}</span>
        <button id="toggle-brief-edit" class="btn btn-small btn-secondary" type="button">${editing ? "Cancel" : "Edit Book Brief"}</button>
      </div>
    </div>
    <p class="premise-quote">${esc(brief_obj.premise_line || "Premise line not set yet.")}</p>
    <div class="kv-grid">
      <div class="kv-item"><div class="kv-label">POV</div><div class="kv-val">${esc(brief_obj.pov || "—")}</div></div>
      <div class="kv-item"><div class="kv-label">Primary Genre</div><div class="kv-val">${esc(genre.primary_genre || "—")}</div></div>
      <div class="kv-item"><div class="kv-label">Character Arc</div><div class="kv-val">${esc(genre.internal_arc || "—")}</div></div>
      <div class="kv-item"><div class="kv-label">Structure / Style</div><div class="kv-val">${esc(genre.narrative_structure || "—")} / ${esc(genre.prose_style || "—")}</div></div>
      <div class="kv-item"><div class="kv-label">External Goal</div><div class="kv-val">${esc(goals_obj.external_goal || "—")}</div></div>
      <div class="kv-item"><div class="kv-label">Internal Need</div><div class="kv-val">${esc(goals_obj.internal_need || "—")}</div></div>
      <div class="kv-item"><div class="kv-label">External Stakes</div><div class="kv-val">${esc((stakes_obj.external || []).join(" · ") || "—")}</div></div>
      <div class="kv-item"><div class="kv-label">Internal Stakes</div><div class="kv-val">${esc((stakes_obj.internal || []).join(" · ") || "—")}</div></div>
    </div>
  `;

  const formHtml = editing
    ? `
      <form id="brief-edit-form" class="inline-editor-box plan-form">
        <div class="plan-field">
          <label>Premise Line</label>
          <textarea name="premise_line">${esc(brief_obj.premise_line || "")}</textarea>
        </div>
        <div class="form-grid-2">
          <div class="plan-field"><label>POV</label><input type="text" name="pov" value="${esc(brief_obj.pov || "")}" /></div>
          <div class="plan-field"><label>Timespan</label><input type="text" name="timespan" value="${esc(genre.timespan || "")}" /></div>
          <div class="plan-field"><label>Primary Genre</label><input type="text" name="primary_genre" value="${esc(genre.primary_genre || "")}" /></div>
          <div class="plan-field"><label>Character Arc</label><input type="text" name="internal_arc" value="${esc(genre.internal_arc || "")}" /></div>
          <div class="plan-field"><label>Setting Realism</label><input type="text" name="setting_realism" value="${esc(genre.setting_realism || "")}" /></div>
          <div class="plan-field"><label>Prose Style</label><input type="text" name="prose_style" value="${esc(genre.prose_style || "")}" /></div>
          <div class="plan-field"><label>Narrative Structure</label><input type="text" name="narrative_structure" value="${esc(genre.narrative_structure || "")}" /></div>
        </div>
        <div class="form-grid-2">
          <div class="plan-field"><label>External Goal</label><textarea name="external_goal">${esc(goals_obj.external_goal || "")}</textarea></div>
          <div class="plan-field"><label>Internal Need</label><textarea name="internal_need">${esc(goals_obj.internal_need || "")}</textarea></div>
        </div>
        <div class="form-grid-2">
          <div class="plan-field"><label>External Core Stakes (comma-separated)</label><input type="text" name="ext_stakes" value="${esc((stakes_obj.external || []).join(", "))}" /></div>
          <div class="plan-field"><label>Internal Core Stakes (comma-separated)</label><input type="text" name="int_stakes" value="${esc((stakes_obj.internal || []).join(", "))}" /></div>
        </div>
        <div class="toolbar-actions">
          <button type="submit" class="btn btn-primary btn-small">Save Book Brief</button>
        </div>
      </form>
    `
    : "";

  const card = $("#brief-card");
  card.innerHTML = viewHtml + formHtml;
  card.querySelector("#toggle-brief-edit").addEventListener("click", () => {
    state.boardEdit.brief = !state.boardEdit.brief;
    renderBriefCard(plan, pack, status);
  });
  const form = card.querySelector("#brief-edit-form");
  if (form) {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(form);
      await savePlanMeta({
        brief: {
          premise_line: String(fd.get("premise_line") || ""),
          pov: String(fd.get("pov") || ""),
          genre: {
            primary_genre: String(fd.get("primary_genre") || ""),
            internal_arc: String(fd.get("internal_arc") || ""),
            time: String(fd.get("time") || ""),
            setting_realism: String(fd.get("setting_realism") || ""),
            prose_style: String(fd.get("prose_style") || ""),
            narrative_structure: String(fd.get("narrative_structure") || ""),
          },
          protagonist_goals: {
            external_goal: String(fd.get("external_goal") || ""),
            internal_need: String(fd.get("internal_need") || ""),
          },
          core_stakes: {
            external: parseCsvList(fd.get("ext_stakes")),
            internal: parseCsvList(fd.get("int_stakes")),
          },
        },
      }, "Saved Book Brief.");
      state.boardEdit.brief = false;
    });
  }
}

function renderClockCard(plan) {
  const clk = plan.clock || {};
  const editing = state.boardEdit.clock;
  const card = $("#clock-card");

  card.innerHTML = `
    <div class="section-header">
      <h3>Clock</h3>
      <button id="toggle-clock-edit" class="btn btn-small btn-secondary" type="button">${editing ? "Cancel" : "Edit"}</button>
    </div>
    ${
      clk.type || clk.intro_scene
        ? `<div class="kv-grid">
             <div class="kv-item"><div class="kv-label">Type</div><div class="kv-val">${esc(clk.type || "—")}</div></div>
             <div class="kv-item"><div class="kv-label">Window</div><div class="kv-val"><span class="mono-pill">${esc(clk.intro_scene || "?")} &rarr; ${esc(clk.expires_scene || "?")}</span></div></div>
           </div>
           <p class="section-meta" style="margin-top:0.55rem">${esc(clk.anchor || "")}</p>`
        : `<p class="section-meta">No clock configured.</p>`
    }
    ${
      editing
        ? `<form id="clock-edit-form" class="inline-editor-box plan-form">
             <div class="plan-field"><label>Clock Type</label><input type="text" name="type" value="${esc(clk.type || "")}" placeholder="e.g. Council vote deadline" /></div>
             <div class="form-row-2">
               <div class="plan-field"><label>Intro Scene</label><input type="text" name="intro_scene" value="${esc(clk.intro_scene || "")}" placeholder="S01" /></div>
               <div class="plan-field"><label>Expires Scene</label><input type="text" name="expires_scene" value="${esc(clk.expires_scene || "")}" placeholder="S06" /></div>
             </div>
             <div class="plan-field"><label>Anchor</label><input type="text" name="anchor" value="${esc(clk.anchor || "")}" /></div>
             <label class="checkbox-inline"><input type="checkbox" name="soft_secondary" ${clk.soft_secondary ? "checked" : ""} /> Soft secondary clock</label>
             <div class="toolbar-actions"><button type="submit" class="btn btn-primary btn-small">Save Clock</button></div>
           </form>`
        : ""
    }
  `;

  card.querySelector("#toggle-clock-edit").addEventListener("click", () => {
    state.boardEdit.clock = !state.boardEdit.clock;
    renderClockCard(plan);
  });
  const form = card.querySelector("#clock-edit-form");
  if (form) {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(form);
      await savePlanMeta({
        clock: {
          type: String(fd.get("type") || ""),
          intro_scene: String(fd.get("intro_scene") || ""),
          expires_scene: String(fd.get("expires_scene") || ""),
          anchor: String(fd.get("anchor") || ""),
          soft_secondary: form.querySelector("[name='soft_secondary']").checked,
        },
      }, "Saved Clock.");
      state.boardEdit.clock = false;
    });
  }
}

function renderAntagonistCard(plan) {
  const ant = plan.antagonist || {};
  const ps = plan.personal_stakes || {};
  const editing = state.boardEdit.antagonist;
  const card = $("#antagonist-card");

  card.innerHTML = `
    <div class="section-header">
      <h3>Antagonist &amp; Stakes</h3>
      <button id="toggle-ant-edit" class="btn btn-small btn-secondary" type="button">${editing ? "Cancel" : "Edit"}</button>
    </div>
    ${
      ant.name || ant.role
        ? `<div class="kv-grid">
             <div class="kv-item"><div class="kv-label">Name (${esc(ant.role || "antagonist")})</div><div class="kv-val">${esc(ant.name || "—")}</div></div>
             <div class="kv-item"><div class="kv-label">Token / On Page</div><div class="kv-val">${esc(ant.token || "—")} · <span class="mono-pill">${esc(ant.on_page_by_scene || (ant.on_page_by_pct !== undefined ? `${Math.round(ant.on_page_by_pct * 100)}%` : "—"))}</span></div></div>
           </div>
           <p class="section-meta" style="margin-top:0.55rem">Deaths off-page: <strong>${plan.deaths_offpage ? "Yes" : "No"}</strong>${ps.cost_of_delay_intro_scene ? ` · Cost of delay: <code>${esc(ps.cost_of_delay_intro_scene)}</code>` : ""}</p>`
        : `<p class="section-meta">No antagonist block defined.</p>`
    }
    ${
      editing
        ? `<form id="ant-edit-form" class="inline-editor-box plan-form">
             <div class="form-row-2">
               <div class="plan-field"><label>Name</label><input type="text" name="name" value="${esc(ant.name || "")}" /></div>
               <div class="plan-field"><label>Token</label><input type="text" name="token" value="${esc(ant.token || "")}" /></div>
             </div>
             <div class="form-row-2">
               <div class="plan-field"><label>Role</label><input type="text" name="role" value="${esc(ant.role || "antagonist")}" /></div>
               <div class="plan-field"><label>On Page By Scene</label><input type="text" name="on_page_by_scene" value="${esc(ant.on_page_by_scene || "")}" placeholder="e.g. S03" /></div>
             </div>
             <div class="form-row-2">
               <div class="plan-field"><label>Cost of Delay Scene</label><input type="text" name="cost_of_delay" value="${esc(ps.cost_of_delay_intro_scene || "")}" placeholder="e.g. S02" /></div>
               <div class="plan-field"><label style="margin-bottom:0.35rem">Deaths Off-Page</label><label class="checkbox-inline"><input type="checkbox" name="deaths_offpage" ${plan.deaths_offpage ? "checked" : ""} /> Off-page only</label></div>
             </div>
             <div class="toolbar-actions"><button type="submit" class="btn btn-primary btn-small">Save Antagonist &amp; Stakes</button></div>
           </form>`
        : ""
    }
  `;

  card.querySelector("#toggle-ant-edit").addEventListener("click", () => {
    state.boardEdit.antagonist = !state.boardEdit.antagonist;
    renderAntagonistCard(plan);
  });
  const form = card.querySelector("#ant-edit-form");
  if (form) {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(form);
      const nextStakes = { ...ps };
      const cod = String(fd.get("cost_of_delay") || "").trim();
      if (cod) nextStakes.cost_of_delay_intro_scene = cod;
      else delete nextStakes.cost_of_delay_intro_scene;

      await savePlanMeta({
        antagonist: {
          name: String(fd.get("name") || ""),
          token: String(fd.get("token") || ""),
          role: String(fd.get("role") || "antagonist"),
          on_page_by_scene: String(fd.get("on_page_by_scene") || ""),
        },
        deaths_offpage: form.querySelector("[name='deaths_offpage']").checked,
        personal_stakes: nextStakes,
      }, "Saved Antagonist & Stakes.");
      state.boardEdit.antagonist = false;
    });
  }
}

function renderTensionArc(plan) {
  const container = $("#tension-arc-card");
  const scenes = plan.scenes || [];
  if (scenes.length === 0) {
    container.innerHTML = `<p class="section-meta">Add scenes to visualize the external and internal stakes tension arc.</p>`;
    return;
  }

  const padL = 48;
  const padR = 32;
  const padT = 26;
  const padB = 42;
  const stepX = Math.max(76, Math.min(130, 720 / Math.max(1, scenes.length)));
  const width = Math.max(560, padL + padR + Math.max(0, scenes.length - 1) * stepX);
  const height = 210;
  const plotH = height - padT - padB;
  const yForLevel = (lvl) => padT + ((3 - lvl) / 3) * plotH;

  const scaleLines = ["++", "+", "-", "--"]
    .map((lbl) => {
      const y = yForLevel(SHIFT_LEVEL[lbl]);
      return `
        <line x1="${padL - 8}" y1="${y}" x2="${width - padR + 8}" y2="${y}" stroke="#e2dcd0" stroke-dasharray="4 4" />
        <text x="${padL - 14}" y="${y + 4}" text-anchor="end" font-size="11" font-family="ui-monospace, monospace" fill="#586069">${esc(lbl)}</text>
      `;
    })
    .join("");

  const extPts = [];
  const intPts = [];
  const nodes = [];

  scenes.forEach((sc, idx) => {
    const x = scenes.length === 1 ? width / 2 : padL + idx * stepX;
    const extTo = Array.isArray(sc.ext) && sc.ext.length === 2 ? sc.ext[1] : "+";
    const intTo = Array.isArray(sc.int) && sc.int.length === 2 ? sc.int[1] : "+";
    const yExt = yForLevel(SHIFT_LEVEL[extTo] ?? 2);
    const yInt = yForLevel(SHIFT_LEVEL[intTo] ?? 2);
    extPts.push(`${x},${yExt}`);
    intPts.push(`${x},${yInt}`);

    nodes.push(`
      <g class="tension-node" data-scene-id="${esc(sc.id)}">
        <title>${esc(sc.id)}: ${esc(sc.title || "")} | Ext: ${(sc.ext || []).join("->")} | Int: ${(sc.int || []).join("->")}</title>
        <line x1="${x}" y1="${padT}" x2="${x}" y2="${height - padB}" stroke="#f0ece3" />
        <circle cx="${x}" cy="${yInt}" r="6" fill="#fffdf9" stroke="#b45309" stroke-width="2.5" />
        <circle cx="${x}" cy="${yExt}" r="6.5" fill="#245b63" stroke="#ffffff" stroke-width="2" />
        <text x="${x}" y="${height - 16}" text-anchor="middle" font-size="11" font-weight="700" font-family="ui-monospace, monospace" fill="#245b63">${esc(sc.id)}</text>
      </g>
    `);
  });

  container.innerHTML = `
    <div style="display:flex; gap:1rem; align-items:center; margin-bottom:0.45rem; font-size:0.8rem">
      <span><span style="display:inline-block;width:12px;height:3px;background:#245b63;vertical-align:middle;margin-right:4px"></span>External Shift (<code>ext</code>)</span>
      <span><span style="display:inline-block;width:12px;height:3px;border-top:2px dashed #b45309;vertical-align:middle;margin-right:4px"></span>Internal Shift (<code>int</code>)</span>
    </div>
    <svg class="tension-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="Stakes Tension Arc">
      ${scaleLines}
      <polyline fill="none" stroke="#b45309" stroke-width="2.2" stroke-dasharray="5 4" points="${intPts.join(" ")}" />
      <polyline fill="none" stroke="#245b63" stroke-width="2.8" points="${extPts.join(" ")}" />
      ${nodes.join("")}
    </svg>
  `;

  container.querySelectorAll(".tension-node").forEach((node) => {
    node.addEventListener("click", async () => {
      switchTab("editor");
      await loadScene(node.dataset.sceneId);
    });
  });
}

function renderThreadBraidMatrix(plan, canon) {
  const wrap = $("#thread-braid-matrix");
  const scenes = plan.scenes || [];
  if (scenes.length === 0) {
    wrap.innerHTML = `<div style="padding:0.85rem"><p class="section-meta">No scenes yet.</p></div>`;
    return;
  }

  const threadMeta = new Map();
  const st = canon.subplot_threads;
  if (st && typeof st === "object" && !Array.isArray(st)) {
    for (const [k, v] of Object.entries(st)) {
      threadMeta.set(k, typeof v === "object" ? (v.label || k) : String(v));
    }
  } else if (Array.isArray(st)) {
    for (const item of st) {
      if (item && item.key) threadMeta.set(item.key, item.label || item.key);
    }
  }

  const perScene = {};
  for (const sc of scenes) {
    const detailed = sceneThreadsDetailed(sc, canon);
    perScene[sc.id] = {};
    for (const t of detailed) {
      if (!threadMeta.has(t.key)) threadMeta.set(t.key, t.key);
      perScene[sc.id][t.key] = t;
    }
  }

  const threads = Array.from(threadMeta.entries());
  if (threads.length === 0) {
    wrap.innerHTML = `<div style="padding:0.85rem"><p class="section-meta">No subplot threads defined yet. Add threads in Scene Meta or Book Setup &amp; Canon.</p></div>`;
    return;
  }

  const headerCols = scenes
    .map((sc) => `<th><button type="button" class="scene-jump-link" data-scene="${esc(sc.id)}">${esc(sc.id)}</button></th>`)
    .join("");

  const rows = threads
    .map(([key, label]) => {
      const cells = scenes
        .map((sc) => {
          const hit = perScene[sc.id][key];
          if (!hit) return `<td class="braid-empty" style="text-align:center">&middot;</td>`;
          if (hit.rest) {
            return `<td style="text-align:center" title="REST: ${esc(hit.rest)}"><span class="braid-rest"></span></td>`;
          }
          return `<td style="text-align:center" title="${esc(hit.beat || key)}"><span class="braid-dot"></span></td>`;
        })
        .join("");
      return `<tr><td><span class="thread-pill">${esc(key)}</span> <span class="section-meta">${esc(label !== key ? label : "")}</span></td>${cells}</tr>`;
    })
    .join("");

  wrap.innerHTML = `
    <table class="data-table">
      <thead><tr><th>Thread</th>${headerCols}</tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;

  wrap.querySelectorAll(".scene-jump-link").forEach((btn) => {
    btn.addEventListener("click", async () => {
      switchTab("editor");
      await loadScene(btn.dataset.scene);
    });
  });
}

function renderCluesEditor(plan) {
  const card = $("#clues-editor-card");
  const rowsHtml = state.draftClues
    .map(
      (c, idx) => `
      <div class="mini-item-row" data-clue-idx="${idx}">
        <div class="mini-row-cols">
          <input type="text" data-ck="id" value="${esc(c.id || "")}" placeholder="CL-ID" />
          <select data-ck="kind" class="select-input">
            ${["technical", "human", "herring", "setup"]
              .map((k) => `<option value="${k}" ${c.kind === k ? "selected" : ""}>${k}</option>`)
              .join("")}
          </select>
          <input type="text" data-ck="intro_scene" value="${esc(c.intro_scene || "")}" placeholder="Intro S01" />
          <input type="text" data-ck="pays_scene" value="${esc(c.pays_scene || "")}" placeholder="Pays S06" />
          <button type="button" class="btn btn-small btn-ghost" data-del-clue="${idx}">Remove</button>
        </div>
        <input type="text" data-ck="anchor" value="${esc(c.anchor || "")}" placeholder="Clue anchor description" />
      </div>
    `
    )
    .join("");

  card.innerHTML = `
    <div class="section-header">
      <h3>Clues (${state.draftClues.length})</h3>
      <div class="toolbar-actions">
        <button id="add-clue-btn" class="btn btn-small btn-secondary" type="button">+ Add Clue</button>
        <button id="save-clues-btn" class="btn btn-small btn-primary" type="button">Save Clues</button>
      </div>
    </div>
    <div>${rowsHtml || `<p class="section-meta">No clues yet.</p>`}</div>
  `;

  card.querySelectorAll("[data-clue-idx]").forEach((row) => {
    const idx = Number(row.dataset.clueIdx);
    row.querySelectorAll("[data-ck]").forEach((inp) => {
      inp.addEventListener("input", () => {
        state.draftClues[idx][inp.dataset.ck] = inp.value;
      });
    });
  });

  card.querySelectorAll("[data-del-clue]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.draftClues.splice(Number(btn.dataset.delClue), 1);
      renderCluesEditor(plan);
    });
  });

  card.querySelector("#add-clue-btn").addEventListener("click", () => {
    const scenes = plan.scenes || [];
    const first = scenes[0] ? scenes[0].id : "S01";
    const last = scenes.length ? scenes[scenes.length - 1].id : "S01";
    state.draftClues.push({
      id: `CL-${state.draftClues.length + 1}`,
      kind: "technical",
      intro_scene: first,
      pays_scene: last,
      anchor: "",
    });
    renderCluesEditor(plan);
  });

  card.querySelector("#save-clues-btn").addEventListener("click", async () => {
    await savePlanMeta({ clues: state.draftClues }, "Saved clues to story-plan.json.");
  });
}

function renderMomentsEditor(plan) {
  const card = $("#milestones-editor-card");
  const rowsHtml = state.draftMilestones
    .map((m, idx) => {
      const sceneVal = Array.isArray(m.scene_ids) && m.scene_ids.length ? m.scene_ids.join(", ") : m.scene_id || "";
      return `
        <div class="mini-item-row" data-milestone-idx="${idx}">
          <div class="mini-row-cols">
            <input type="text" data-mk="id" value="${esc(m.id || "")}" placeholder="moment_id" />
            <select data-mk="axis" class="select-input">
              <option value="external" ${m.axis === "external" ? "selected" : ""}>external</option>
              <option value="internal" ${m.axis === "internal" ? "selected" : ""}>internal</option>
            </select>
            <input type="text" data-mk="scenes" value="${esc(sceneVal)}" placeholder="S01 or S01, S06" />
            <button type="button" class="btn btn-small btn-ghost" data-del-milestone="${idx}">Remove</button>
          </div>
          <input type="text" data-mk="anchor" value="${esc(m.anchor || "")}" placeholder="Milestone anchor description" />
        </div>
      `;
    })
    .join("");

  card.innerHTML = `
    <div class="section-header">
      <h3>Genre Milestones (${state.draftMilestones.length})</h3>
      <div class="toolbar-actions">
        <button id="add-milestone-btn" class="btn btn-small btn-secondary" type="button">+ Add Milestone</button>
        <button id="save-milestones-btn" class="btn btn-small btn-primary" type="button">Save Milestones</button>
      </div>
    </div>
    <div>${rowsHtml || `<p class="section-meta">No genre milestones yet.</p>`}</div>
  `;

  card.querySelectorAll("[data-milestone-idx]").forEach((row) => {
    const idx = Number(row.dataset.momentIdx);
    row.querySelectorAll("[data-mk]").forEach((inp) => {
      inp.addEventListener("input", () => {
        const key = inp.dataset.mk;
        if (key === "scenes") {
          const list = parseCsvList(inp.value);
          delete state.draftMilestones[idx].scene_id;
          delete state.draftMilestones[idx].scene_ids;
          if (list.length > 1) state.draftMilestones[idx].scene_ids = list;
          else if (list.length === 1) state.draftMilestones[idx].scene_id = list[0];
        } else {
          state.draftMilestones[idx][key] = inp.value;
        }
      });
    });
  });

  card.querySelectorAll("[data-del-milestone]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.draftMilestones.splice(Number(btn.dataset.delMoment), 1);
      renderMomentsEditor(plan);
    });
  });

  card.querySelector("#add-milestone-btn").addEventListener("click", () => {
    const first = (plan.scenes && plan.scenes[0] && plan.scenes[0].id) || "S01";
    state.draftMilestones.push({
      id: "genre_milestone",
      axis: "external",
      scene_id: first,
      anchor: "",
    });
    renderMomentsEditor(plan);
  });

  card.querySelector("#save-milestones-btn").addEventListener("click", async () => {
    await savePlanMeta({ genre_milestones: state.draftMilestones }, "Saved genre milestones.");
  });
}

function renderActsContainer(plan) {
  const acts = plan.acts || [];
  const actsEl = $("#acts-container");
  actsEl.innerHTML = "";
  acts.forEach((act, idx) => {
    const act_beats = act.beats || {};
    const turn_obj = act_beats.turn || {};
    const dilemma_obj = act_beats.dilemma || {};
    const details = document.createElement("details");
    details.className = "card act-card";
    if (idx === 0) details.open = true;
    details.innerHTML = `
      <summary>
        <span><span class="mono-pill">${esc(act.id)}</span> ${esc(act.name || "")}</span>
        <span class="section-meta">${Array.isArray(act.scenes_range) ? esc(act.scenes_range.join("–")) : ""}</span>
      </summary>
      <form class="plan-form" data-act-id="${esc(act.id)}">
        <div class="plan-field">
          <label>Inciting Incident</label>
          <textarea name="inciting">${esc(act_beats.inciting || "")}</textarea>
        </div>
        <div class="plan-field">
          <label>Complication</label>
          <textarea name="complication">${esc(act_beats.complication || "")}</textarea>
        </div>
        <div class="plan-field">
          <label>Key Turn</label>
          <div class="plan-inline-row">
            <select name="turn_type" class="select-input">
              <option value="action" ${turn_obj.type === "action" ? "selected" : ""}>action</option>
              <option value="revelation" ${turn_obj.type === "revelation" ? "selected" : ""}>revelation</option>
            </select>
            <textarea name="turn_what">${esc(turn_obj.what || "")}</textarea>
          </div>
        </div>
        <div class="plan-field">
          <label>Dilemma</label>
          <div class="plan-inline-row">
            <select name="dilemma_type" class="select-input">
              <option value="hard-choice" ${dilemma_obj.type === "hard-choice" ? "selected" : ""}>hard-choice</option>
              <option value="competing-goods" ${dilemma_obj.type === "competing-goods" ? "selected" : ""}>competing-goods</option>
            </select>
            <textarea name="dilemma_q">${esc(dilemma_obj.q || "")}</textarea>
          </div>
        </div>
        <div class="plan-field">
          <label>Climax</label>
          <textarea name="climax">${esc(act_beats.climax || "")}</textarea>
        </div>
        <div class="plan-field">
          <label>Resolution</label>
          <textarea name="resolution">${esc(act_beats.resolution || "")}</textarea>
        </div>
        <div class="toolbar-actions">
          <button type="submit" class="btn btn-primary btn-small">Save Act ${esc(act.id)} Beats</button>
        </div>
      </form>
    `;
    details.querySelector("form").addEventListener("submit", async (e) => {
      e.preventDefault();
      await saveBeats("act", act.id, e.currentTarget);
    });
    actsEl.appendChild(details);
  });
}

function renderSceneMatrix(plan, canon, status) {
  const sceneToChapter = {};
  for (const ch of plan.chapters || []) {
    for (const sid of ch.scenes || []) {
      sceneToChapter[sid] = ch.number;
    }
  }
  const statusMap = {};
  for (const row of status.scenes || []) {
    statusMap[row.id] = row;
  }

  const scenes = plan.scenes || [];
  $("#scene-matrix-meta").textContent = `${scenes.length} scene(s) across ${(plan.chapters || []).length} chapter(s)`;
  const tbody = $("#scene-matrix-body");
  tbody.innerHTML = "";
  for (const sc of scenes) {
    const tr = document.createElement("tr");
    const cluesIn = (sc.clues_in || []).map((c) => `<span class="mono-pill">in:${esc(c)}</span>`).join(" ");
    const cluesOut = (sc.clues_out || []).map((c) => `<span class="mono-pill">out:${esc(c)}</span>`).join(" ");
    const threads = sceneThreadsFor(sc, canon)
      .map((t) => `<span class="thread-pill">${esc(t)}</span>`)
      .join("");
    const stRow = statusMap[sc.id];
    const effectiveStatus = (stRow && stRow.state) || sc.status || "planned";

    tr.innerHTML = `
      <td><button class="scene-jump-link" data-scene="${esc(sc.id)}" type="button">${esc(sc.id)}</button></td>
      <td><strong>${esc(sc.title || "")}</strong><div class="section-meta">${esc(sc.location || "")}${sc.day ? " · " + esc(sc.day) : ""}</div></td>
      <td><span class="mono-pill">${esc(sc.act || "")}</span></td>
      <td>${sceneToChapter[sc.id] ? `Ch ${esc(sceneToChapter[sc.id])}` : "—"}</td>
      <td>${shiftBadgeHtml(sc.ext)}</td>
      <td>${shiftBadgeHtml(sc.int)}</td>
      <td>${cluesIn} ${cluesOut}</td>
      <td>${threads || "—"}</td>
      <td>${statusBadgeHtml(effectiveStatus)}</td>
    `;
    tr.querySelector(".scene-jump-link").addEventListener("click", async () => {
      switchTab("editor");
      await loadScene(sc.id);
    });
    tbody.appendChild(tr);
  }
}

async function savePlanMeta(patch, successMsg) {
  try {
    await apiJson(apiUrl("/api/plan/meta"), {
      method: "PUT",
      body: JSON.stringify(patch),
    });
    showToast(successMsg);
    await loadBook(true);
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderLintCard(selector, lint) {
  const el = $(selector);
  if (!lint) {
    el.innerHTML = `<p class="section-meta">Lint data unavailable.</p>`;
    return;
  }
  const errors = lint.errors || [];
  const warnings = lint.warnings || [];
  const stats = lint.stats || {};
  if (selector === "#lint-report-card") {
    $("#lint-summary-meta").textContent =
      `Acts Beats: ${stats.acts_beats_filled || 0}/${stats.acts_total || 0} · ` +
      `Scenes Beats: ${stats.scenes_beats_filled || 0}/${stats.scenes_total || 0} · ` +
      `Braid: ${stats.braid_ratio ?? "n/a"}`;
  }

  if (errors.length === 0 && warnings.length === 0) {
    el.innerHTML = `<span class="badge badge-ok">VALID — 0 Story Plan errors or warnings</span>`;
    return;
  }

  const items = [
    ...errors.map(
      (e) => `<li class="issue-item is-err"><strong>[${esc(e.code)}]</strong> <code>${esc(e.scope)}</code>: ${esc(e.message)}</li>`
    ),
    ...warnings.map(
      (w) => `<li class="issue-item is-warn"><strong>[${esc(w.code)}]</strong> <code>${esc(w.scope)}</code>: ${esc(w.message)}</li>`
    ),
  ].join("");
  el.innerHTML = `<ul class="issue-list">${items}</ul>`;
}

async function saveBeats(target, id, formEl) {
  const fd = new FormData(formEl);
  const payload = {
    target,
    id,
    beats: {
      inciting: String(fd.get("inciting") || ""),
      complication: String(fd.get("complication") || ""),
      turn: {
        type: String(fd.get("turn_type") || "action"),
        what: String(fd.get("turn_what") || ""),
      },
      dilemma: {
        type: String(fd.get("dilemma_type") || "hard-choice"),
        q: String(fd.get("dilemma_q") || ""),
      },
      climax: String(fd.get("climax") || ""),
      resolution: String(fd.get("resolution") || ""),
    },
  };
  try {
    const res = await apiJson(apiUrl("/api/plan/beats"), {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    showToast(`Saved ${target} ${id} Scene Beat Arc.`);
    await loadBook(true);
    if (state.bookData) state.bookData.lint = res.lint;
  } catch (err) {
    showToast(err.message, true);
  }
}

/* -------------------------------------------------------------------------- */
/* 2. Chapter Grouper                                                         */
/* -------------------------------------------------------------------------- */

function computeChapterThreads(ch) {
  const plan = (state.bookData && state.bookData.plan) || {};
  const canon = (state.bookData && state.bookData.canon) || {};
  const scenesMap = Object.fromEntries((plan.scenes || []).map((s) => [s.id, s]));
  const distinct = new Set();
  for (const sid of ch.scenes || []) {
    const sc = scenesMap[sid];
    if (sc) {
      for (const k of sceneThreadsFor(sc, canon)) distinct.add(k);
    }
  }
  return Array.from(distinct);
}

function renderChapterGrouper() {
  const data = state.bookData;
  if (!data) return;
  const plan = data.plan || {};
  const pack = data.pack || {};
  const scenesMap = Object.fromEntries((plan.scenes || []).map((s) => [s.id, s]));
  const chapters = state.draftChapters;

  let braided = 0;
  for (const ch of chapters) {
    const threads = computeChapterThreads(ch);
    const waived = Boolean(ch.density_waiver && ch.density_waiver.trim());
    if (threads.length >= 2 || waived) braided += 1;
  }
  const ratio = chapters.length ? braided / chapters.length : 0;
  const minRatio = Number(pack.braid_min_chapter_ratio ?? 0.5);
  $("#braid-summary-line").textContent =
    `Braid Density: ${braided}/${chapters.length} chapter(s) braided (${ratio.toFixed(2)}, threshold ${minRatio.toFixed(2)}). Drag scenes or use arrow controls.`;

  const banner = $("#chapters-lint-banner");
  const chErrors = ((data.lint && data.lint.errors) || []).filter(
    (e) => e.code === "PL-CHAPTERS" || e.code === "PL-BRAID-DENSITY"
  );
  if (chErrors.length) {
    banner.innerHTML = `<div class="card" style="margin-bottom:0.85rem"><ul class="issue-list">${chErrors
      .map((e) => `<li class="issue-item is-err"><strong>[${esc(e.code)}]</strong> ${esc(e.message)}</li>`)
      .join("")}</ul></div>`;
  } else {
    banner.innerHTML = "";
  }

  const board = $("#chapters-board");
  board.innerHTML = "";

  chapters.forEach((ch, chIdx) => {
    const threads = computeChapterThreads(ch);
    const waived = Boolean(ch.density_waiver && ch.density_waiver.trim());
    const isBraided = threads.length >= 2 || waived;

    const card = document.createElement("article");
    card.className = "chapter-card";
    card.dataset.chapterIndex = String(chIdx);

    card.addEventListener("dragover", (e) => {
      e.preventDefault();
      card.classList.add("is-drop-target");
    });
    card.addEventListener("dragleave", () => {
      card.classList.remove("is-drop-target");
    });
    card.addEventListener("drop", (e) => {
      e.preventDefault();
      card.classList.remove("is-drop-target");
      if (!state.dragPayload) return;
      moveSceneToChapter(state.dragPayload.fromCh, state.dragPayload.fromIdx, chIdx, (ch.scenes || []).length);
      state.dragPayload = null;
    });

    const head = document.createElement("div");
    head.className = "chapter-card-head";
    head.innerHTML = `<span class="chapter-num-badge">Ch ${esc(ch.number)}</span>`;
    const titleInput = document.createElement("input");
    titleInput.type = "text";
    titleInput.className = "chapter-title-input";
    titleInput.value = ch.title || `Chapter ${ch.number}`;
    titleInput.addEventListener("input", () => {
      ch.title = titleInput.value;
    });
    head.appendChild(titleInput);
    card.appendChild(head);

    const threadsRow = document.createElement("div");
    threadsRow.className = "chapter-threads-row";
    threadsRow.innerHTML = `
      <span class="badge ${isBraided ? "badge-ok" : "badge-warn"}">${
        waived ? "waived" : isBraided ? `braided (${threads.length})` : `${threads.length} thread`
      }</span>
      ${threads.map((t) => `<span class="thread-pill">${esc(t)}</span>`).join("")}
    `;
    card.appendChild(threadsRow);

    const dropzone = document.createElement("div");
    dropzone.className = "chapter-scenes-dropzone";

    (ch.scenes || []).forEach((sid, sIdx) => {
      const sc = scenesMap[sid] || { id: sid, title: "(unknown scene)", ext: null };
      const chip = document.createElement("div");
      chip.className = "chapter-scene-chip";
      chip.draggable = true;

      chip.addEventListener("dragstart", (e) => {
        state.dragPayload = { fromCh: chIdx, fromIdx: sIdx };
        if (e.dataTransfer) {
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData("text/plain", sid);
        }
      });
      chip.addEventListener("dragover", (e) => {
        e.preventDefault();
        e.stopPropagation();
      });
      chip.addEventListener("drop", (e) => {
        e.preventDefault();
        e.stopPropagation();
        card.classList.remove("is-drop-target");
        if (!state.dragPayload) return;
        moveSceneToChapter(state.dragPayload.fromCh, state.dragPayload.fromIdx, chIdx, sIdx);
        state.dragPayload = null;
      });

      chip.innerHTML = `
        <div class="chapter-scene-top">
          <span><strong class="mono-pill">${esc(sid)}</strong> ${esc(sc.title || "")}</span>
          ${shiftBadgeHtml(sc.ext)}
        </div>
        <div class="chapter-scene-top">
          <span class="section-meta">${esc(sc.act || "")} ${sc.pov ? "· " + esc(sc.pov) : ""}</span>
          <div class="chapter-scene-actions">
            <button type="button" class="btn-icon" data-mv="left" title="Move to previous chapter" ${chIdx === 0 ? "disabled" : ""}>&larr;</button>
            <button type="button" class="btn-icon" data-mv="up" title="Move up" ${sIdx === 0 ? "disabled" : ""}>&uarr;</button>
            <button type="button" class="btn-icon" data-mv="down" title="Move down" ${sIdx === ch.scenes.length - 1 ? "disabled" : ""}>&darr;</button>
            <button type="button" class="btn-icon" data-mv="right" title="Move to next chapter" ${chIdx === chapters.length - 1 ? "disabled" : ""}>&rarr;</button>
          </div>
        </div>
      `;

      chip.querySelectorAll("[data-mv]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const dir = btn.dataset.mv;
          if (dir === "up" && sIdx > 0) {
            moveSceneToChapter(chIdx, sIdx, chIdx, sIdx - 1);
          } else if (dir === "down" && sIdx < ch.scenes.length - 1) {
            moveSceneToChapter(chIdx, sIdx, chIdx, sIdx + 1);
          } else if (dir === "left" && chIdx > 0) {
            moveSceneToChapter(chIdx, sIdx, chIdx - 1, chapters[chIdx - 1].scenes.length);
          } else if (dir === "right" && chIdx < chapters.length - 1) {
            moveSceneToChapter(chIdx, sIdx, chIdx + 1, chapters[chIdx + 1].scenes.length);
          }
        });
      });

      dropzone.appendChild(chip);
    });

    if ((ch.scenes || []).length === 0) {
      const empty = document.createElement("div");
      empty.className = "section-meta";
      empty.style.padding = "0.5rem";
      empty.textContent = "Drop scenes here";
      dropzone.appendChild(empty);
    }
    card.appendChild(dropzone);

    const waiverRow = document.createElement("div");
    waiverRow.className = "chapter-waiver-row";
    waiverRow.innerHTML = `<label>Density Waiver (optional)</label>`;
    const waiverInput = document.createElement("input");
    waiverInput.type = "text";
    waiverInput.placeholder = "Reason if single-thread chapter";
    waiverInput.value = ch.density_waiver || "";
    waiverInput.addEventListener("input", () => {
      ch.density_waiver = waiverInput.value;
    });
    waiverRow.appendChild(waiverInput);
    card.appendChild(waiverRow);

    board.appendChild(card);
  });
}

function moveSceneToChapter(fromCh, fromIdx, toCh, toIdx) {
  const chapters = state.draftChapters;
  const sourceList = chapters[fromCh].scenes;
  if (!sourceList || fromIdx < 0 || fromIdx >= sourceList.length) return;
  const [moved] = sourceList.splice(fromIdx, 1);
  const targetList = chapters[toCh].scenes;
  let insertAt = Math.max(0, Math.min(toIdx, targetList.length));
  if (fromCh === toCh && fromIdx < toIdx && insertAt > targetList.length) {
    insertAt = targetList.length;
  }
  targetList.splice(insertAt, 0, moved);
  renderChapterGrouper();
}

function addNewChapter() {
  const maxNum = state.draftChapters.reduce((m, c) => Math.max(m, Number(c.number) || 0), 0);
  const nextNum = maxNum + 1;
  state.draftChapters.push({
    number: nextNum,
    title: `Chapter ${nextNum}`,
    scenes: [],
  });
  renderChapterGrouper();
}

async function saveChaptersOrder() {
  try {
    const payload = {
      chapters: state.draftChapters.map((ch, idx) => {
        const entry = {
          number: Number(ch.number) || idx + 1,
          title: ch.title || `Chapter ${idx + 1}`,
          scenes: ch.scenes || [],
        };
        if (ch.density_waiver && ch.density_waiver.trim()) {
          entry.density_waiver = ch.density_waiver.trim();
        }
        return entry;
      }),
    };
    await apiJson(apiUrl("/api/plan/chapters"), {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    showToast("Chapter grouping saved to story-plan.json.");
    await loadBook(true);
  } catch (err) {
    showToast(err.message, true);
  }
}

/* -------------------------------------------------------------------------- */
/* 3. Scene Editor, Markdown Preview, Focus Mode, Meta Drawer & Approvals     */
/* -------------------------------------------------------------------------- */

function renderSceneSidebarAndOptions() {
  const data = state.bookData;
  if (!data) return;
  const plan = data.plan || {};
  const status = data.status || {};
  const statusRows = Object.fromEntries((status.scenes || []).map((r) => [r.id, r]));
  const scenes = plan.scenes || [];

  const list = $("#scene-selector-list");
  list.innerHTML = "";
  for (const sc of scenes) {
    const row = statusRows[sc.id] || {};
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `scene-list-btn ${sc.id === state.selectedSceneId ? "is-active" : ""}`;
    btn.innerHTML = `
      <div class="scene-list-top">
        <strong><span class="mono-pill">${esc(sc.id)}</span> ${esc(sc.title || "")}</strong>
      </div>
      <div class="scene-list-top">
        ${statusBadgeHtml(row.state || sc.status)}
        <span class="section-meta">${row.words || 0}w</span>
      </div>
    `;
    btn.addEventListener("click", () => loadScene(sc.id));
    li.appendChild(btn);
    list.appendChild(li);
  }

  const actSelect = $("#new-scene-act");
  actSelect.innerHTML = "";
  const acts = plan.acts || [];
  if (acts.length === 0) {
    actSelect.innerHTML = `<option value="A1">A1</option>`;
  } else {
    for (const a of acts) {
      const opt = document.createElement("option");
      opt.value = a.id;
      opt.textContent = `${a.id}: ${a.name || ""}`;
      actSelect.appendChild(opt);
    }
  }

  const lockSelect = $("#lock-scene-select");
  const prevLock = lockSelect.value;
  lockSelect.innerHTML = "";
  for (const sc of scenes) {
    const opt = document.createElement("option");
    opt.value = sc.id;
    opt.textContent = `${sc.id} — ${sc.title || ""}`;
    lockSelect.appendChild(opt);
  }
  if (prevLock && scenes.some((s) => s.id === prevLock)) {
    lockSelect.value = prevLock;
  }
}

function renderEditorEmpty() {
  $("#editor-scene-heading").textContent = "No scenes in book";
  $("#editor-filename").textContent = "";
  $("#editor-scene-status").textContent = "—";
  $("#scene-markdown-editor").value = "";
  $("#scene-markdown-preview").innerHTML = "";
  $("#drawer-brief").innerHTML = `<p class="section-meta">Create a scene to view its structural brief.</p>`;
  $("#drawer-meta").innerHTML = "";
  $("#drawer-issues").innerHTML = "";
}

function renderMarkdownInline(safeText) {
  return safeText
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>");
}

function renderMarkdownHtml(markdown) {
  let body = String(markdown || "");
  if (body.startsWith("---\n")) {
    const endIdx = body.indexOf("\n---\n", 4);
    if (endIdx !== -1) {
      body = body.slice(endIdx + 5);
    }
  }
  const lines = body.split("\n");
  const blocks = [];
  let para = [];

  const flushPara = () => {
    if (para.length) {
      blocks.push(`<p>${renderMarkdownInline(esc(para.join(" ")))}</p>`);
      para = [];
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      flushPara();
      continue;
    }
    if (/^<!--.*-->$/.test(line)) {
      continue;
    }
    if (/^(\*\s*\*\s*\*|-{3,})$/.test(line)) {
      flushPara();
      blocks.push("<hr />");
      continue;
    }
    const hMatch = line.match(/^(#{1,3})\s+(.+)$/);
    if (hMatch) {
      flushPara();
      const lvl = hMatch[1].length;
      blocks.push(`<h${lvl}>${renderMarkdownInline(esc(hMatch[2]))}</h${lvl}>`);
      continue;
    }
    if (line.startsWith("> ")) {
      flushPara();
      blocks.push(`<blockquote><p>${renderMarkdownInline(esc(line.slice(2)))}</p></blockquote>`);
      continue;
    }
    para.push(line);
  }
  flushPara();
  return blocks.join("") || `<p class="section-meta">Nothing drafted in this scene yet.</p>`;
}

function setEditorPreviewMode(enabled) {
  state.previewMode = Boolean(enabled);
  const ta = $("#scene-markdown-editor");
  const preview = $("#scene-markdown-preview");
  const btn = $("#preview-toggle-btn");
  if (state.previewMode) {
    preview.innerHTML = renderMarkdownHtml(ta.value);
    ta.hidden = true;
    preview.hidden = false;
    btn.textContent = "Edit Markdown";
  } else {
    ta.hidden = false;
    preview.hidden = true;
    btn.textContent = "Preview";
  }
}

function toggleFocusMode(forceState) {
  state.focusMode = forceState !== undefined ? Boolean(forceState) : !state.focusMode;
  $("#app").classList.toggle("is-focus-mode", state.focusMode);
  $("#focus-mode-btn").textContent = state.focusMode ? "Exit Focus (Esc)" : "Focus Mode";
}

async function loadScene(sceneId) {
  if (!sceneId) return;
  try {
    const data = await apiJson(apiUrl("/api/scene", { id: sceneId }));
    state.selectedSceneId = sceneId;
    state.sceneData = data;
    state.sceneDirty = false;
    $("#editor-dirty-pill").hidden = true;

    const sc = data.scene || {};
    $("#editor-scene-heading").textContent = `${sc.id} — ${sc.title || ""}`;
    $("#editor-filename").textContent = data.filename || "";
    $("#editor-scene-status").outerHTML = `<span id="editor-scene-status">${statusBadgeHtml(sc.status)}</span>`;

    const textarea = $("#scene-markdown-editor");
    textarea.value = data.markdown || "";
    updateEditorWordCount();
    if (state.previewMode) {
      $("#scene-markdown-preview").innerHTML = renderMarkdownHtml(textarea.value);
    }

    renderSceneSidebarAndOptions();
    renderSceneBriefDrawer();
    renderSceneMetaDrawer();
    renderSceneIssuesDrawer();
  } catch (err) {
    showToast(err.message, true);
  }
}

function updateEditorWordCount() {
  const text = $("#scene-markdown-editor").value.trim();
  const words = text ? text.split(/\s+/).length : 0;
  $("#editor-word-count").textContent = `${words} words`;
}

async function saveCurrentScene({ silent = false } = {}) {
  if (!state.selectedSceneId) return;
  const markdown = $("#scene-markdown-editor").value;
  try {
    const res = await apiJson(apiUrl("/api/scene", { id: state.selectedSceneId }), {
      method: "PUT",
      body: JSON.stringify({ markdown }),
    });
    state.sceneDirty = false;
    $("#editor-dirty-pill").hidden = true;
    state.sceneData = {
      ...state.sceneData,
      scene: res.scene,
      filename: res.filename,
      markdown,
      scrub: res.scrub,
      brief: res.brief,
      regression: res.regression,
    };
    renderSceneBriefDrawer();
    renderSceneMetaDrawer();
    renderSceneIssuesDrawer();
    if (!silent) {
      showToast(`Saved ${res.filename}.`);
    }
    const statusRes = await apiJson(apiUrl("/api/book"));
    state.bookData = statusRes;
    renderHealthBadge();
    renderSceneSidebarAndOptions();
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderSceneBriefDrawer() {
  const data = state.sceneData;
  const el = $("#drawer-brief");
  if (!data || !data.brief) {
    el.innerHTML = `<p class="section-meta">No brief available.</p>`;
    return;
  }
  const b = data.brief;
  const sc = b.scene || {};
  const brief_obj = b.beats || {};
  const turn_obj = brief_obj.turn || {};
  const dilemma_obj = brief_obj.dilemma || {};

  const embargoes = (b.embargo_active || [])
    .map(
      (e) => `<li><strong>${esc(e.term)}</strong> (until <code>${esc(e.reveal_scene)}</code>): ${esc(e.secret || "")}</li>`
    )
    .join("");

  const reqBeats = (b.required_beats || []).map((beat) => `<li><code>${esc(beat)}</code></li>`).join("");
  const plants = (b.clues_plant || [])
    .map((c) => `<li><strong>${esc(c.id)}</strong> (${esc(c.kind)} &rarr; ${esc(c.pays_scene)}): ${esc(c.anchor || "")}</li>`)
    .join("");
  const payoffs = (b.clues_payoff || [])
    .map((c) => `<li><strong>${esc(c.id)}</strong> (${esc(c.kind)} &larr; ${esc(c.intro_scene)}): ${esc(c.anchor || "")}</li>`)
    .join("");
  const moments = (b.genre_milestones || [])
    .map((m) => `<li><strong>[${esc(m.axis)}] ${esc(m.id)}</strong>: ${esc(m.anchor || "")}</li>`)
    .join("");
  const threads = (b.threads || [])
    .map(
      (t) => `<li><span class="thread-pill">${esc(t.key)}</span> ${esc(t.beat || (t.rest ? "REST: " + t.rest : ""))}</li>`
    )
    .join("");

  el.innerHTML = `
    <div class="brief-block">
      <h4>Context</h4>
      <p style="margin:0 0 0.35rem 0"><strong>Event:</strong> ${esc(sc.event || "—")}</p>
      <p class="section-meta">POV: ${esc(b.pov || "—")} · ${esc(sc.location || "—")} · ${esc(sc.day || "")} ${esc(sc.time || "")}</p>
      <div style="margin-top:0.45rem; display:flex; gap:0.5rem; flex-wrap:wrap">
        <span>Ext: ${shiftBadgeHtml(b.stakes_shifts && b.stakes_shifts.ext)}</span>
        <span>Int: ${shiftBadgeHtml(b.stakes_shifts && b.stakes_shifts.int)}</span>
      </div>
    </div>

    ${
      embargoes
        ? `<div class="embargo-box">
             <strong>Active Embargo — DO NOT REVEAL YET</strong>
             <ul style="margin:0.35rem 0 0 1.1rem; padding:0">${embargoes}</ul>
           </div>`
        : ""
    }

    ${
      reqBeats
        ? `<div class="brief-block">
             <h4>Required Beats (canon.json)</h4>
             <ul style="margin:0.2rem 0 0 1.1rem; padding:0">${reqBeats}</ul>
           </div>`
        : ""
    }

    ${
      plants || payoffs
        ? `<div class="brief-block">
             <h4>Clues</h4>
             ${plants ? `<div><strong>Plant:</strong><ul style="margin:0.2rem 0 0.4rem 1.1rem; padding:0">${plants}</ul></div>` : ""}
             ${payoffs ? `<div><strong>Payoff:</strong><ul style="margin:0.2rem 0 0 1.1rem; padding:0">${payoffs}</ul></div>` : ""}
           </div>`
        : ""
    }

    ${
      moments
        ? `<div class="brief-block">
             <h4>Genre Milestones</h4>
             <ul style="margin:0.2rem 0 0 1.1rem; padding:0">${moments}</ul>
           </div>`
        : ""
    }

    ${
      threads
        ? `<div class="brief-block">
             <h4>Threads</h4>
             <ul style="margin:0.2rem 0 0 1rem; padding:0; list-style:none">${threads}</ul>
           </div>`
        : ""
    }

    <div class="brief-block">
      <h4>Scene Beat Arc</h4>
      <form id="scene-beats-form" class="plan-form" style="margin-top:0.45rem">
        <div class="plan-field"><label>Inciting</label><textarea name="inciting">${esc(brief_obj.inciting || "")}</textarea></div>
        <div class="plan-field"><label>Complication</label><textarea name="complication">${esc(brief_obj.complication || "")}</textarea></div>
        <div class="plan-field">
          <label>Key Turn</label>
          <select name="turn_type" class="select-input">
            <option value="action" ${turn_obj.type === "action" ? "selected" : ""}>action</option>
            <option value="revelation" ${turn_obj.type === "revelation" ? "selected" : ""}>revelation</option>
          </select>
          <textarea name="turn_what">${esc(turn_obj.what || "")}</textarea>
        </div>
        <div class="plan-field">
          <label>Dilemma</label>
          <select name="dilemma_type" class="select-input">
            <option value="hard-choice" ${dilemma_obj.type === "hard-choice" ? "selected" : ""}>hard-choice</option>
            <option value="competing-goods" ${dilemma_obj.type === "competing-goods" ? "selected" : ""}>competing-goods</option>
          </select>
          <textarea name="dilemma_q">${esc(dilemma_obj.q || "")}</textarea>
        </div>
        <div class="plan-field"><label>Climax</label><textarea name="climax">${esc(brief_obj.climax || "")}</textarea></div>
        <div class="plan-field"><label>Resolution</label><textarea name="resolution">${esc(brief_obj.resolution || "")}</textarea></div>
        <button class="btn btn-secondary btn-small" type="submit">Save Scene Beats</button>
      </form>
    </div>
  `;

  el.querySelector("#scene-beats-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await saveBeats("scene", b.scene_id, e.currentTarget);
  });
}

function shiftSelectOptions(selectedVal) {
  return SHIFTS.map((v) => `<option value="${v}" ${v === selectedVal ? "selected" : ""}>${v}</option>`).join("");
}

function renderSceneMetaDrawer() {
  const data = state.sceneData;
  const el = $("#drawer-meta");
  if (!data || !data.scene) {
    el.innerHTML = `<p class="section-meta">Select a scene to edit metadata.</p>`;
    return;
  }
  const sc = data.scene;
  const acts = (state.bookData && state.bookData.plan && state.bookData.plan.acts) || [];
  const actOptions = acts.length
    ? acts.map((a) => `<option value="${esc(a.id)}" ${a.id === sc.act ? "selected" : ""}>${esc(a.id)}: ${esc(a.name || "")}</option>`).join("")
    : `<option value="${esc(sc.act || "A1")}">${esc(sc.act || "A1")}</option>`;

  const ext = Array.isArray(sc.ext) && sc.ext.length === 2 ? sc.ext : ["-", "+"];
  const intv = Array.isArray(sc.int) && sc.int.length === 2 ? sc.int : ["-", "+"];
  const threadLines = (sc.threads || [])
    .map((t) => {
      if (typeof t === "string") return t;
      if (t && t.rest) return `${t.key} | REST: ${t.rest}`;
      return `${t.key}: ${t.beat || ""}`;
    })
    .join("\n");

  el.innerHTML = `
    <form id="scene-meta-form" class="plan-form" style="margin-top:0">
      <div class="plan-field"><label>Scene Title</label><input type="text" name="title" value="${esc(sc.title || "")}" required /></div>
      <div class="form-row-2">
        <div class="plan-field"><label>Act</label><select name="act" class="select-input">${actOptions}</select></div>
        <div class="plan-field"><label>POV</label><input type="text" name="pov" value="${esc(sc.pov || "")}" /></div>
      </div>
      <div class="form-row-2">
        <div class="plan-field"><label>Location</label><input type="text" name="location" value="${esc(sc.location || "")}" /></div>
        <div class="plan-field"><label>Day</label><input type="text" name="day" value="${esc(sc.day || "")}" /></div>
      </div>
      <div class="form-row-2">
        <div class="plan-field"><label>Time</label><input type="text" name="time" value="${esc(sc.time || "")}" /></div>
        <div class="plan-field"><label>Duration</label><input type="text" name="duration" value="${esc(sc.duration || "")}" /></div>
      </div>
      <div class="plan-field"><label>Event Summary</label><textarea name="event">${esc(sc.event || "")}</textarea></div>
      <div class="form-row-2">
        <div class="plan-field">
          <label>Ext Shift</label>
          <div class="form-row-2">
            <select name="ext0" class="select-input">${shiftSelectOptions(ext[0])}</select>
            <select name="ext1" class="select-input">${shiftSelectOptions(ext[1])}</select>
          </div>
        </div>
        <div class="plan-field">
          <label>Int Shift</label>
          <div class="form-row-2">
            <select name="int0" class="select-input">${shiftSelectOptions(intv[0])}</select>
            <select name="int1" class="select-input">${shiftSelectOptions(intv[1])}</select>
          </div>
        </div>
      </div>
      <div class="plan-field"><label>Avatars (comma-separated)</label><input type="text" name="avatars" value="${esc((sc.avatars || []).join(", "))}" /></div>
      <div class="plan-field"><label>Mentioned Only (comma-separated)</label><input type="text" name="mentioned_only" value="${esc((sc.mentioned_only || []).join(", "))}" /></div>
      <div class="form-row-2">
        <div class="plan-field"><label>Clues In</label><input type="text" name="clues_in" value="${esc((sc.clues_in || []).join(", "))}" /></div>
        <div class="plan-field"><label>Clues Out</label><input type="text" name="clues_out" value="${esc((sc.clues_out || []).join(", "))}" /></div>
      </div>
      <div class="plan-field">
        <label>Threads (one per line: <code>key: beat</code> or <code>key | REST: reason</code>)</label>
        <textarea name="threads" rows="3">${esc(threadLines)}</textarea>
      </div>
      <button type="submit" class="btn btn-primary btn-small">Save Scene Metadata</button>
    </form>
  `;

  el.querySelector("#scene-meta-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const parsedThreads = String(fd.get("threads") || "")
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean)
      .map((line) => {
        const restMatch = line.match(/^([^|:]+)\|\s*REST:\s*(.*)$/i);
        if (restMatch) {
          return { key: restMatch[1].trim(), rest: restMatch[2].trim() };
        }
        const idx = line.indexOf(":");
        if (idx !== -1) {
          return { key: line.slice(0, idx).trim(), beat: line.slice(idx + 1).trim() };
        }
        return { key: line, beat: "" };
      });

    try {
      await apiJson(apiUrl("/api/scene/meta", { id: sc.id }), {
        method: "PUT",
        body: JSON.stringify({
          id: sc.id,
          title: String(fd.get("title") || ""),
          act: String(fd.get("act") || "A1"),
          pov: String(fd.get("pov") || ""),
          location: String(fd.get("location") || ""),
          day: String(fd.get("day") || ""),
          time: String(fd.get("time") || ""),
          duration: String(fd.get("duration") || ""),
          event: String(fd.get("event") || ""),
          ext: [String(fd.get("ext0") || "-"), String(fd.get("ext1") || "+")],
          int: [String(fd.get("int0") || "-"), String(fd.get("int1") || "+")],
          avatars: parseCsvList(fd.get("avatars")),
          mentioned_only: parseCsvList(fd.get("mentioned_only")),
          clues_in: parseCsvList(fd.get("clues_in")),
          clues_out: parseCsvList(fd.get("clues_out")),
          threads: parsedThreads,
        }),
      });
      showToast(`Saved metadata for ${sc.id}.`);
      await loadBook(true);
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

function jumpToEditorLine(lineNumber) {
  if (state.previewMode) {
    setEditorPreviewMode(false);
  }
  const ta = $("#scene-markdown-editor");
  const lines = ta.value.split("\n");
  const idx = Math.max(0, Math.min(lines.length - 1, lineNumber - 1));
  let start = 0;
  for (let i = 0; i < idx; i += 1) {
    start += lines[i].length + 1;
  }
  const end = start + (lines[idx] ? lines[idx].length : 0);
  ta.focus();
  ta.setSelectionRange(start, end);

  const lineHeight = parseFloat(getComputedStyle(ta).lineHeight) || 26;
  ta.scrollTop = Math.max(0, idx * lineHeight - ta.clientHeight * 0.35);

  ta.classList.remove("is-line-flash");
  void ta.offsetWidth;
  ta.classList.add("is-line-flash");
  setTimeout(() => ta.classList.remove("is-line-flash"), 950);
}

function renderScrubIssueItem(item, isErr) {
  const canApprove = String(item.rule || "").startsWith("STYLE-RULING") && item.fragment;
  return `
    <li class="issue-item ${isErr ? "is-err" : "is-warn"}">
      <div style="display:flex; justify-content:space-between; gap:0.4rem; align-items:center">
        <strong>[${esc(item.rule)}]</strong>
        ${item.line ? `<button type="button" class="line-link" data-line="${item.line}">L${item.line}</button>` : ""}
      </div>
      <div><code>${esc(item.fragment)}</code></div>
      <div class="section-meta">${esc(item.note)}</div>
      ${
        canApprove
          ? `<div class="issue-actions-row">
               <button type="button" class="btn-approve" data-approve-pattern="${esc(item.fragment)}" data-approve-note="${esc(item.note || "Approved style ruling")}">Approve Literal</button>
             </div>`
          : ""
      }
    </li>
  `;
}

function renderSceneIssuesDrawer() {
  const data = state.sceneData;
  const el = $("#drawer-issues");
  if (!data) {
    el.innerHTML = "";
    $("#editor-issues-count").textContent = "0";
    return;
  }
  const scrub = data.scrub || {};
  const reg = data.regression || {};
  const hits = scrub.hits || [];
  const reports = scrub.reports || [];
  const regErrors = reg.errors || [];
  const regWarns = reg.warnings || [];
  const totalCount = hits.length + reports.length + regErrors.length + regWarns.length;
  $("#editor-issues-count").textContent = String(totalCount);

  if (totalCount === 0) {
    el.innerHTML = `<span class="badge badge-ok">Clean — 0 prose scrub or regression issues</span>`;
    return;
  }

  const sections = [];
  if (regErrors.length || regWarns.length) {
    const items = [
      ...regErrors.map(
        (e) => `<li class="issue-item is-err"><strong>[${esc(e.code)}]</strong> ${esc(e.message)}</li>`
      ),
      ...regWarns.map(
        (w) => `<li class="issue-item is-warn"><strong>[${esc(w.code)}]</strong> ${esc(w.message)}</li>`
      ),
    ].join("");
    sections.push(`<div class="brief-block"><h4>Structural Regression</h4><ul class="issue-list">${items}</ul></div>`);
  }

  if (hits.length) {
    sections.push(
      `<div class="brief-block"><h4>Craft Hard Hits (${hits.length})</h4><ul class="issue-list">${hits
        .map((h) => renderScrubIssueItem(h, true))
        .join("")}</ul></div>`
    );
  }

  if (reports.length) {
    sections.push(
      `<div class="brief-block"><h4>Craft Advisories (${reports.length})</h4><ul class="issue-list">${reports
        .map((r) => renderScrubIssueItem(r, false))
        .join("")}</ul></div>`
    );
  }

  el.innerHTML = sections.join("");
  el.querySelectorAll(".line-link").forEach((btn) => {
    btn.addEventListener("click", () => {
      jumpToEditorLine(Number(btn.dataset.line || 1));
    });
  });
  el.querySelectorAll("[data-approve-pattern]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        const res = await apiJson(apiUrl("/api/scrub/approve"), {
          method: "POST",
          body: JSON.stringify({
            pattern: btn.dataset.approvePattern,
            note: btn.dataset.approveNote || "Approved in Studio",
            scene_id: state.selectedSceneId,
          }),
        });
        if (res.scrub && state.sceneData) {
          state.sceneData.scrub = res.scrub;
        }
        if (res.config) {
          state.scrubConfig = res.config;
          renderScrubConfigCard();
        }
        renderSceneIssuesDrawer();
        showToast(`Approved literal "${btn.dataset.approvePattern}".`);
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
}

/* -------------------------------------------------------------------------- */
/* 4. Diagnostics & Lock Gate                                                 */
/* -------------------------------------------------------------------------- */

async function loadDiagnostics() {
  const data = await apiJson(apiUrl("/api/diagnostics"));
  state.diagnostics = data;
  renderDiagnostics();
}

function renderIssueRows(errors = [], warnings = []) {
  if (!errors.length && !warnings.length) {
    return `<span class="badge badge-ok">PASS — 0 issues</span>`;
  }
  return `<ul class="issue-list">${[
    ...errors.map((e) => `<li class="issue-item is-err"><strong>[${esc(e.code)}]</strong> <code>${esc(e.scope)}</code>: ${esc(e.message)}</li>`),
    ...warnings.map((w) => `<li class="issue-item is-warn"><strong>[${esc(w.code)}]</strong> <code>${esc(w.scope)}</code>: ${esc(w.message)}</li>`),
  ].join("")}</ul>`;
}

function renderDiagnostics() {
  const d = state.diagnostics;
  if (!d) return;

  const reg = d.regression || {};
  const tl = d.timeline || {};
  const bleed = d.bleed || {};
  const heat = d.heat || {};
  const ceil = d.ceilings || {};
  const obj = d.object_sweep || {};
  const prom = d.promise_scan || {};

  const stripItems = [
    { label: "Regression", ok: reg.ok, sub: `${(reg.errors || []).length} err / ${(reg.warnings || []).length} warn` },
    { label: "Timeline", ok: tl.ok, sub: `${(tl.stats && tl.stats.rows) || 0} rows` },
    { label: "Bleed", ok: bleed.ok, sub: `${(bleed.echoes || []).length} echo(es)` },
    { label: "Ceilings", ok: ceil.ok, sub: `${(ceil.findings || []).length} finding(s)` },
    { label: "Object Sweep", ok: obj.ok, sub: `${(obj.items || []).length} item(s)` },
    { label: "Promise Scan", ok: prom.ok, sub: `${(prom.stats && prom.stats.threads_tracked) || 0} threads` },
  ];

  $("#diagnostics-summary-strip").innerHTML = stripItems
    .map(
      (item) => `
        <div class="diag-stat-card">
          <div class="kv-label">${esc(item.label)}</div>
          <div style="margin:0.25rem 0"><span class="badge ${item.ok ? "badge-ok" : "badge-err"}">${item.ok ? "PASS" : "FLAGGED"}</span></div>
          <div class="section-meta">${esc(item.sub)}</div>
        </div>`
    )
    .join("");

  const bleedRows = (bleed.echoes || [])
    .map(
      (e) => `
        <tr>
          <td>${esc(e.word_count)}w</td>
          <td><code>${esc(e.phrase)}</code></td>
          <td>${(e.occurrences || []).map((o) => `<span class="mono-pill">${esc(o.file)}:L${esc(o.line)}</span>`).join(" ")}</td>
        </tr>`
    )
    .join("");

  const heatTop = (heat.top_words || [])
    .slice(0, 12)
    .map(
      (w) => `<tr><td><strong>${esc(w.word)}</strong></td><td>${esc(w.count)}</td><td>${esc(w.per_1000)}</td></tr>`
    )
    .join("");

  const spikeRows = (heat.spikes || [])
    .map(
      (s) => `<li><strong>${esc(s.file)}</strong>: <code>${esc(s.word)}</code> x${esc(s.scene_count)} (${esc(s.ratio)}x baseline)</li>`
    )
    .join("");

  const ceilRows = (ceil.findings || [])
    .map(
      (f) => `<tr><td><code>${esc(f.kind)}</code></td><td>${esc(f.file)}${f.line ? `:L${f.line}` : ""}</td><td>${esc(f.detail)}</td></tr>`
    )
    .join("");

  const cp = ceil.ceiling_pressure || {};
  const ratioText = cp.under_over_ratio === null && cp.under_ceiling > 0 ? "∞" : String(cp.under_over_ratio ?? 0);

  $("#diagnostics-panels").innerHTML = `
    <article class="card">
      <h3>Regression Gate</h3>
      ${renderIssueRows(reg.errors, reg.warnings)}
    </article>

    <article class="card">
      <h3>Timeline Chronology</h3>
      ${renderIssueRows(tl.errors, tl.warnings)}
    </article>

    <article class="card">
      <h3>Cross-Scene Bleed (&ge;${esc(bleed.min_ngram || 5)} words)</h3>
      ${
        bleedRows
          ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>Len</th><th>Shared Phrase</th><th>Locations</th></tr></thead><tbody>${bleedRows}</tbody></table></div>`
          : `<span class="badge badge-ok">PASS — 0 cross-scene echoes</span>`
      }
    </article>

    <article class="card">
      <h3>Word Heat (${esc(heat.total_words || 0)} words)</h3>
      ${
        spikeRows
          ? `<div class="embargo-box" style="margin-bottom:0.65rem"><strong>Frequency Spikes</strong><ul style="margin:0.25rem 0 0 1.1rem">${spikeRows}</ul></div>`
          : ""
      }
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Content Word</th><th>Count</th><th>Per 1k</th></tr></thead>
          <tbody>${heatTop || `<tr><td colspan="3" class="section-meta">No prose words yet.</td></tr>`}</tbody>
        </table>
      </div>
    </article>

    <article class="card">
      <h3>Pacing Ceilings &amp; Rhythm</h3>
      <p class="section-meta" style="margin-bottom:0.55rem">
        Total sentences: <strong>${esc(cp.total_sentences || 0)}</strong> · Under/Over ceiling ratio: <strong>${esc(ratioText)}</strong>
      </p>
      ${
        ceilRows
          ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>Kind</th><th>Location</th><th>Detail</th></tr></thead><tbody>${ceilRows}</tbody></table></div>`
          : `<span class="badge badge-ok">PASS — Within paragraph &amp; sentence ceilings</span>`
      }
    </article>

    <article class="card">
      <h3>Object Sweep &amp; Promise Scan</h3>
      <div style="margin-bottom:0.65rem">
        <strong>Object Sweep:</strong>
        ${renderIssueRows(obj.errors, obj.warnings)}
      </div>
      <div>
        <strong>Promise Scan:</strong>
        ${renderIssueRows(prom.errors, prom.warnings)}
      </div>
    </article>
  `;
}

async function triggerLockScene() {
  const sceneId = $("#lock-scene-select").value;
  if (!sceneId) return;
  const force = $("#lock-force-check").checked;
  const box = $("#lock-result-box");
  box.hidden = false;
  box.innerHTML = `<span class="section-meta">Running lock gate for ${esc(sceneId)}…</span>`;

  try {
    const res = await apiJson(apiUrl("/api/lock"), {
      method: "POST",
      body: JSON.stringify({ scene_id: sceneId, force }),
    });
    const ok = Boolean(res.locked);
    const errs = res.errors || [];
    box.innerHTML = `
      <div style="display:flex; align-items:center; gap:0.65rem; flex-wrap:wrap">
        <span class="badge ${ok ? "badge-ok" : "badge-err"}">${ok ? `LOCKED ${esc(sceneId)}` : `BLOCKED ${esc(sceneId)}`}</span>
        ${res.manuscript_path ? `<code>${esc(res.manuscript_path)}</code>` : ""}
      </div>
      ${
        errs.length
          ? `<ul class="issue-list" style="margin-top:0.55rem">${errs
              .map((e) => `<li class="issue-item is-err"><strong>[${esc(e.code)}]</strong> ${esc(e.message)}</li>`)
              .join("")}</ul>`
          : ""
      }
    `;
    showToast(ok ? `Scene ${sceneId} locked into manuscript/.` : `Lock gate blocked ${sceneId}.`, !ok);
    await loadBook(true);
  } catch (err) {
    box.innerHTML = `<span class="badge badge-err">${esc(err.message)}</span>`;
    showToast(err.message, true);
  }
}

/* -------------------------------------------------------------------------- */
/* 5. Book Setup & Canon Tab                                                  */
/* -------------------------------------------------------------------------- */

function renderSetupTab() {
  if (!state.bookData) return;
  renderBookMetaCard();
  renderNameToolsCard();
  renderCanonEditorCard();
  renderScrubConfigCard();
}

function renderBookMetaCard() {
  const card = $("#book-meta-card");
  const book = (state.bookData && state.bookData.book) || {};
  const links = Object.entries(book.store_links || {});
  const pressDir = state.settings.press_site_dir || "";
  const hasCover = Boolean(book.cover_path);
  const coverSrc = hasCover ? apiUrl("/api/book/cover", { t: state.coverBust }) : "";

  card.innerHTML = `
    <h3>Book Metadata &amp; Cover (<code>book.json</code>)</h3>
    <div class="cover-upload-row">
      <div class="cover-preview-box" id="cover-preview-box">
        ${hasCover ? `<img src="${esc(coverSrc)}" alt="Book cover" />` : `<span>No cover</span>`}
      </div>
      <div class="plan-form" style="margin:0; flex:1">
        <label class="field-stack">
          <span>Cover Image (PNG, JPEG, or WEBP)</span>
          <input type="file" id="cover-file-input" accept="image/png,image/jpeg,image/webp" />
        </label>
        <div class="toolbar-actions">
          <button type="button" id="upload-cover-btn" class="btn btn-secondary btn-small">Upload Cover</button>
          ${hasCover ? `<span class="mono-pill">${esc(book.cover_path)}</span>` : ""}
        </div>
      </div>
    </div>

    <form id="book-meta-form" class="plan-form">
      <div class="form-grid-2">
        <div class="plan-field"><label>Title</label><input type="text" name="title" value="${esc(book.title || "")}" required /></div>
        <div class="plan-field"><label>Subtitle</label><input type="text" name="subtitle" value="${esc(book.subtitle || "")}" /></div>
      </div>
      <div class="form-grid-2">
        <div class="plan-field">
          <label>Status</label>
          <select name="status" class="select-input">
            ${["planned", "drafting", "ready", "published"]
              .map((s) => `<option value="${s}" ${book.status === s ? "selected" : ""}>${s}</option>`)
              .join("")}
          </select>
        </div>
        <div class="plan-field"><label>PlotLint Press Site Dir (optional)</label><input type="text" name="press_site_dir" value="${esc(pressDir)}" placeholder="/path/to/author-press" /></div>
      </div>
      <div class="plan-field"><label>Blurb</label><textarea name="blurb" rows="3">${esc(book.blurb || "")}</textarea></div>
      <div class="plan-field">
        <div style="display:flex; justify-content:space-between; align-items:center">
          <label>Store Links</label>
          <button type="button" id="add-store-link-btn" class="btn btn-ghost btn-small">+ Add Link</button>
        </div>
        <div id="store-links-rows">
          ${links
            .map(
              ([k, v]) => `
                <div class="mini-row-cols" style="margin-bottom:0.35rem">
                  <input type="text" class="sl-key" value="${esc(k)}" placeholder="Store (e.g. amazon)" />
                  <input type="text" class="sl-val" value="${esc(v)}" placeholder="https://..." />
                  <button type="button" class="btn btn-ghost btn-small sl-del">Remove</button>
                </div>`
            )
            .join("")}
        </div>
      </div>
      <div class="toolbar-actions"><button type="submit" class="btn btn-primary btn-small">Save Book Metadata</button></div>
    </form>
  `;

  const wireSlDel = () => {
    card.querySelectorAll(".sl-del").forEach((btn) => {
      btn.addEventListener("click", () => btn.closest(".mini-row-cols").remove());
    });
  };
  wireSlDel();

  card.querySelector("#add-store-link-btn").addEventListener("click", () => {
    const row = document.createElement("div");
    row.className = "mini-row-cols";
    row.style.marginBottom = "0.35rem";
    row.innerHTML = `
      <input type="text" class="sl-key" placeholder="Store (e.g. kobo)" />
      <input type="text" class="sl-val" placeholder="https://..." />
      <button type="button" class="btn btn-ghost btn-small sl-del">Remove</button>
    `;
    card.querySelector("#store-links-rows").appendChild(row);
    wireSlDel();
  });

  card.querySelector("#upload-cover-btn").addEventListener("click", async () => {
    const fileInput = card.querySelector("#cover-file-input");
    const file = fileInput.files && fileInput.files[0];
    if (!file) {
      showToast("Choose a PNG, JPEG, or WEBP image file first.", true);
      return;
    }
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        await apiJson(apiUrl("/api/book/cover"), {
          method: "POST",
          body: JSON.stringify({
            filename: file.name,
            data_base64: String(reader.result || ""),
          }),
        });
        state.coverBust = Date.now();
        showToast("Cover uploaded and saved to book.json.");
        await loadBook(true);
      } catch (err) {
        showToast(err.message, true);
      }
    };
    reader.readAsDataURL(file);
  });

  card.querySelector("#book-meta-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const storeLinks = {};
    card.querySelectorAll("#store-links-rows .mini-row-cols").forEach((row) => {
      const k = row.querySelector(".sl-key").value.trim();
      const v = row.querySelector(".sl-val").value.trim();
      if (k && v) storeLinks[k] = v;
    });
    const nextPress = String(fd.get("press_site_dir") || "").trim();
    try {
      const res = await apiJson(apiUrl("/api/book/meta"), {
        method: "PUT",
        body: JSON.stringify({
          title: String(fd.get("title") || ""),
          subtitle: String(fd.get("subtitle") || ""),
          status: String(fd.get("status") || "planned"),
          blurb: String(fd.get("blurb") || ""),
          store_links: storeLinks,
          press_site_dir: nextPress,
        }),
      });
      state.settings.press_site_dir = res.press_site_dir || "";
      const pressInput = $("#press-site-dir-input");
      if (pressInput) pressInput.value = state.settings.press_site_dir;
      showToast("Saved book metadata.");
      await loadWorkspace();
      await loadBook(true);
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

function renderNameToolsCard() {
  const card = $("#name-tools-card");
  card.innerHTML = `
    <h3>Name Drawer &amp; Phonetic Checker</h3>
    <p class="section-meta" style="margin-bottom:0.65rem">Draw collision-free cast names from the built-in corpus or test a name against <code>canon.json</code>.</p>

    <div class="plan-form" style="margin-top:0">
      <div class="plan-field">
        <label>Check Candidate Name</label>
        <div style="display:flex; gap:0.45rem">
          <input type="text" id="name-check-input" placeholder="e.g. Clara Vance" style="flex:1" />
          <button type="button" id="name-check-btn" class="btn btn-secondary btn-small">Check Name</button>
        </div>
      </div>
      <div id="name-check-result"></div>

      <hr style="border:none; border-top:1px solid var(--border); margin:0.45rem 0" />

      <div class="form-row-2">
        <div class="plan-field">
          <label>Gender Pool</label>
          <select id="name-draw-gender" class="select-input">
            <option value="any">Any</option>
            <option value="f">Female</option>
            <option value="m">Male</option>
          </select>
        </div>
        <div class="plan-field">
          <label>Count</label>
          <input type="number" id="name-draw-count" value="6" min="1" max="20" />
        </div>
      </div>
      <div>
        <button type="button" id="name-draw-btn" class="btn btn-primary btn-small">Draw Cast Names</button>
      </div>
      <div id="name-draw-results" style="display:flex; flex-direction:column; gap:0.4rem"></div>
    </div>
  `;

  card.querySelector("#name-check-btn").addEventListener("click", async () => {
    const name = card.querySelector("#name-check-input").value.trim();
    if (!name) return;
    const resBox = card.querySelector("#name-check-result");
    try {
      const res = await apiJson(apiUrl("/api/names/check", { name }));
      const collisions = res.collisions || [];
      resBox.innerHTML = `
        <div class="brief-block">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:0.5rem">
            <span class="badge ${res.ok ? "badge-ok" : "badge-err"}">${res.ok ? "CLEAR" : `${collisions.length} COLLISION(S)`}</span>
            <span class="section-meta">Soundex: <code>${esc((res.soundex || []).join(" "))}</code> · Metaphone: <code>${esc((res.metaphone || []).join(" "))}</code></span>
          </div>
          ${
            collisions.length
              ? `<ul class="issue-list" style="margin-top:0.5rem">${collisions
                  .map((c) => `<li class="issue-item is-warn"><strong>[${esc(c.type)}]</strong> ${esc(c.reason)}</li>`)
                  .join("")}</ul>`
              : ""
          }
        </div>
      `;
    } catch (err) {
      showToast(err.message, true);
    }
  });

  card.querySelector("#name-draw-btn").addEventListener("click", async () => {
    const gender = card.querySelector("#name-draw-gender").value;
    const count = card.querySelector("#name-draw-count").value || "6";
    const listBox = card.querySelector("#name-draw-results");
    try {
      const res = await apiJson(apiUrl("/api/names/draw", { gender, count }));
      const items = res.names || [];
      listBox.innerHTML = items
        .map(
          (item) => `
            <div class="name-candidate-row">
              <span><strong>${esc(item.name)}</strong> <span class="section-meta">(${esc(item.gender || "")})</span></span>
              <button type="button" class="btn btn-secondary btn-small add-cast-name-btn" data-name="${esc(item.name)}">+ Add to Cast</button>
            </div>`
        )
        .join("");

      listBox.querySelectorAll(".add-cast-name-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const castField = $("#canon-cast-input");
          const current = parseCsvList(castField ? castField.value : "");
          if (!current.includes(btn.dataset.name)) {
            current.push(btn.dataset.name);
            if (castField) castField.value = current.join(", ");
            await saveCanonPayload({
              approved_names: {
                ...(state.canonData && state.canonData.approved_names ? state.canonData.approved_names : {}),
                cast: current,
              },
            }, `Added "${btn.dataset.name}" to approved cast.`);
          }
        });
      });
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

function renderCanonEditorCard() {
  const card = $("#canon-editor-card");
  const canon = state.canonData || {};
  const an = canon.approved_names || {};
  const tokensText = Object.entries(canon.character_tokens || {})
    .map(([name, toks]) => `${name}: ${(toks || []).join(", ")}`)
    .join("\n");

  const threads = canon.subplot_threads || {};
  const threadsText = Array.isArray(threads)
    ? threads.map((t) => `${t.key}: ${t.label || t.key}`).join("\n")
    : Object.entries(threads)
        .map(([k, v]) => `${k}: ${typeof v === "object" ? (v.label || k) : String(v)}`)
        .join("\n");

  const beatsText = Object.entries(canon.required_beats || {})
    .map(([sid, arr]) => `${sid}: ${(arr || []).join(", ")}`)
    .join("\n");

  const embargoes = canon.embargo || [];

  card.innerHTML = `
    <div class="section-header">
      <h3>Canon, Cast Roster &amp; Embargo (<code>canon.json</code>)</h3>
    </div>
    <form id="canon-editor-form" class="plan-form">
      <div class="form-grid-2">
        <div class="plan-field"><label>Approved Cast (comma-separated)</label><textarea id="canon-cast-input" name="cast" rows="2">${esc((an.cast || []).join(", "))}</textarea></div>
        <div class="plan-field"><label>Places &amp; Brands (comma-separated)</label><textarea name="places_brands" rows="2">${esc((an.places_brands || []).join(", "))}</textarea></div>
      </div>
      <div class="plan-field"><label>Whitelist Terms (comma-separated)</label><input type="text" name="whitelist" value="${esc((an.whitelist || []).join(", "))}" /></div>
      <div class="form-grid-2">
        <div class="plan-field"><label>Character Tokens (one per line: <code>Full Name: Alias1, Alias2</code>)</label><textarea name="character_tokens" rows="4">${esc(tokensText)}</textarea></div>
        <div class="plan-field"><label>Subplot Threads (one per line: <code>key: Label</code>)</label><textarea name="subplot_threads" rows="4">${esc(threadsText)}</textarea></div>
      </div>
      <div class="plan-field"><label>Required Beats (one per line: <code>S01: phrase1, phrase2</code>)</label><textarea name="required_beats" rows="3">${esc(beatsText)}</textarea></div>
      <div class="plan-field">
        <div style="display:flex; justify-content:space-between; align-items:center">
          <label>Spoiler Embargo Rules</label>
          <button type="button" id="add-embargo-btn" class="btn btn-secondary btn-small">+ Add Embargo</button>
        </div>
        <div id="embargo-rows">
          ${embargoes
            .map(
              (e) => `
                <div class="mini-row-cols" style="margin-bottom:0.4rem">
                  <input type="text" class="emb-term" value="${esc(e.term || "")}" placeholder="Forbidden term" />
                  <input type="text" class="emb-rev" value="${esc(e.reveal_scene || "")}" placeholder="Reveal scene (S04)" />
                  <input type="text" class="emb-sec" value="${esc(e.secret || "")}" placeholder="Secret summary" />
                  <button type="button" class="btn btn-ghost btn-small emb-del">Remove</button>
                </div>`
            )
            .join("")}
        </div>
      </div>
      <div class="toolbar-actions"><button type="submit" class="btn btn-primary btn-small">Save Canon</button></div>
    </form>
  `;

  const wireEmbDel = () => {
    card.querySelectorAll(".emb-del").forEach((btn) => {
      btn.addEventListener("click", () => btn.closest(".mini-row-cols").remove());
    });
  };
  wireEmbDel();

  card.querySelector("#add-embargo-btn").addEventListener("click", () => {
    const row = document.createElement("div");
    row.className = "mini-row-cols";
    row.style.marginBottom = "0.4rem";
    row.innerHTML = `
      <input type="text" class="emb-term" placeholder="Forbidden term" />
      <input type="text" class="emb-rev" placeholder="Reveal scene (S04)" />
      <input type="text" class="emb-sec" placeholder="Secret summary" />
      <button type="button" class="btn btn-ghost btn-small emb-del">Remove</button>
    `;
    card.querySelector("#embargo-rows").appendChild(row);
    wireEmbDel();
  });

  card.querySelector("#canon-editor-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);

    const charTokens = {};
    String(fd.get("character_tokens") || "")
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean)
      .forEach((line) => {
        const idx = line.indexOf(":");
        if (idx !== -1) {
          const name = line.slice(0, idx).trim();
          const toks = parseCsvList(line.slice(idx + 1));
          if (name) charTokens[name] = toks;
        }
      });

    const subplotThreads = {};
    String(fd.get("subplot_threads") || "")
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean)
      .forEach((line, orderIdx) => {
        const idx = line.indexOf(":");
        if (idx !== -1) {
          const k = line.slice(0, idx).trim();
          const lbl = line.slice(idx + 1).trim() || k;
          if (k) subplotThreads[k] = { label: lbl, order: orderIdx + 1 };
        } else {
          subplotThreads[line] = { label: line, order: orderIdx + 1 };
        }
      });

    const reqBeats = {};
    String(fd.get("required_beats") || "")
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean)
      .forEach((line) => {
        const idx = line.indexOf(":");
        if (idx !== -1) {
          const sid = line.slice(0, idx).trim();
          const items = parseCsvList(line.slice(idx + 1));
          if (sid && items.length) reqBeats[sid] = items;
        }
      });

    const embargoList = [];
    card.querySelectorAll("#embargo-rows .mini-row-cols").forEach((row) => {
      const term = row.querySelector(".emb-term").value.trim();
      const reveal_scene = row.querySelector(".emb-rev").value.trim();
      const secret = row.querySelector(".emb-sec").value.trim();
      if (term && reveal_scene) {
        embargoList.push({ secret, term, reveal_scene });
      }
    });

    await saveCanonPayload({
      approved_names: {
        cast: parseCsvList(fd.get("cast")),
        places_brands: parseCsvList(fd.get("places_brands")),
        whitelist: parseCsvList(fd.get("whitelist")),
      },
      character_tokens: charTokens,
      subplot_threads: subplotThreads,
      required_beats: reqBeats,
      embargo: embargoList,
    }, "Saved canon.json.");
  });
}

async function saveCanonPayload(payload, msg) {
  try {
    const res = await apiJson(apiUrl("/api/canon"), {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    state.canonData = res.canon || state.canonData;
    showToast(msg);
    await loadBook(true);
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderScrubConfigCard() {
  const card = $("#scrub-config-card");
  const cfg = state.scrubConfig || {};
  const activePacks = new Set(cfg.style_packs || ["universal", "en-us", "plain-spoken"]);
  const packChoices = Array.from(new Set([...(state.availableStylePacks || []), ...activePacks]));
  const approved = Array.isArray(cfg.approved_literals) ? cfg.approved_literals : [];

  card.innerHTML = `
    <h3>Style Packs &amp; Prose Scrub Rules (<code>scrub-config.json</code>)</h3>
    <form id="scrub-config-form" class="plan-form">
      <div class="plan-field">
        <label>Active Style Packs</label>
        <div class="style-pack-plan">
          ${packChoices
            .map(
              (p) => `
                <label class="pack-check-card">
                  <input type="checkbox" name="style_packs" value="${esc(p)}" ${activePacks.has(p) ? "checked" : ""} />
                  <span>${esc(p)}</span>
                </label>`
            )
            .join("")}
        </div>
      </div>
      <div class="plan-field">
        <label>Stop N-gram Names (comma-separated, lowercase)</label>
        <input type="text" name="stop_ngram_names" value="${esc((cfg.stop_ngram_names || []).join(", "))}" />
      </div>
      <div class="plan-field">
        <label>Approved Literals (${approved.length})</label>
        <div id="approved-literals-list">
          ${
            approved.length
              ? approved
                  .map((lit, idx) => {
                    const pat = typeof lit === "string" ? lit : lit.pattern || lit.context || JSON.stringify(lit);
                    const note = typeof lit === "object" && lit ? lit.note || "" : "";
                    const date = typeof lit === "object" && lit ? lit.date || "" : "";
                    return `
                      <div class="name-candidate-row" style="margin-bottom:0.35rem">
                        <span><code>${esc(pat)}</code> <span class="section-meta">${esc(note)}${date ? " · " + esc(date) : ""}</span></span>
                        <button type="button" class="btn btn-ghost btn-small del-lit-btn" data-lit-idx="${idx}">Remove</button>
                      </div>`;
                  })
                  .join("")
              : `<p class="section-meta">No approved literals yet. Click "Approve Literal" on any STYLE-RULING advisory in the Scene Editor.</p>`
          }
        </div>
      </div>
      <div class="toolbar-actions"><button type="submit" class="btn btn-primary btn-small">Save Style &amp; Scrub Config</button></div>
    </form>
  `;

  card.querySelectorAll(".del-lit-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const next = approved.filter((_, idx) => idx !== Number(btn.dataset.litIdx));
      await saveScrubConfig({ approved_literals: next }, "Removed approved literal.");
    });
  });

  card.querySelector("#scrub-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const selectedPacks = Array.from(card.querySelectorAll("input[name='style_packs']:checked")).map((cb) => cb.value);
    const stopNames = parseCsvList(card.querySelector("input[name='stop_ngram_names']").value);
    await saveScrubConfig({
      style_packs: selectedPacks,
      stop_ngram_names: stopNames,
    }, "Saved scrub-config.json.");
  });
}

async function saveScrubConfig(payload, msg) {
  try {
    const res = await apiJson(apiUrl("/api/scrub/config"), {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    state.scrubConfig = res.config || state.scrubConfig;
    renderScrubConfigCard();
    showToast(msg);
    if (state.selectedSceneId) {
      await loadScene(state.selectedSceneId);
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

/* -------------------------------------------------------------------------- */
/* 6. Exports & PlotLint Press Sync                                           */
/* -------------------------------------------------------------------------- */

async function triggerExport(kind, extraBody = {}) {
  try {
    const res = await apiJson(apiUrl("/api/export"), {
      method: "POST",
      body: JSON.stringify({ kind, ...extraBody }),
    });
    state.exportHistory.unshift(res);
    renderExportResults();
    showToast(`Exported ${kind.toUpperCase()} successfully.`);
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderExportResults() {
  const el = $("#export-results");
  el.innerHTML = state.exportHistory
    .map(
      (r) => `
        <article class="card">
          <div style="display:flex; align-items:center; justify-content:space-between; gap:0.5rem; flex-wrap:wrap">
            <div>
              <span class="badge ${r.ok ? "badge-ok" : "badge-err"}">${esc((r.kind || "export").toUpperCase())} ${r.ok ? "READY" : "FAILED"}</span>
              <code style="margin-left:0.5rem">${esc(r.path || r.bundle_path || r.press_site_dir || "")}</code>
            </div>
            <div class="section-meta">
              ${r.bytes !== undefined ? `${esc(r.bytes)} bytes · ` : ""}
              ${r.chapters !== undefined ? `${esc(r.chapters)} chapters · ` : ""}
              ${r.words !== undefined ? `${esc(r.words)} words` : ""}
              ${r.books !== undefined ? `${esc(r.books)} book(s)${r.validated !== undefined ? ` · schema validated: ${r.validated ? "yes" : "no"}` : ""}` : ""}
            </div>
          </div>
          ${r.import_output ? `<pre class="output-pre">${esc(r.import_output)}${r.check_output ? "\n" + esc(r.check_output) : ""}</pre>` : ""}
        </article>`
    )
    .join("");
}

/* -------------------------------------------------------------------------- */
/* Event Wiring                                                               */
/* -------------------------------------------------------------------------- */

function wireEvents() {
  $$(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  $("#book-select").addEventListener("change", async (e) => {
    state.currentBookPath = e.target.value;
    state.diagnostics = null;
    await loadBook(false);
  });

  $("#refresh-btn").addEventListener("click", async () => {
    state.diagnostics = null;
    await loadWorkspace();
    await loadBook(true);
    showToast("Workspace refreshed.");
  });

  // Onboarding wizard
  $("#onb-next-btn").addEventListener("click", () => {
    if (state.onboardingStep === 1 && !$("#onb-author").value.trim()) {
      showToast("Please enter an author name.", true);
      $("#onb-author").focus();
      return;
    }
    if (state.onboardingStep === 2 && !$("#onb-series").value.trim()) {
      showToast("Please enter a series title.", true);
      $("#onb-series").focus();
      return;
    }
    updateOnboardingStep(state.onboardingStep + 1);
  });
  $("#onb-prev-btn").addEventListener("click", () => {
    updateOnboardingStep(state.onboardingStep - 1);
  });
  $("#onboarding-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await apiJson("/api/workspace/init", {
        method: "POST",
        body: JSON.stringify({
          dir: $("#onb-dir").value.trim() || null,
          author_name: $("#onb-author").value.trim(),
          series_title: $("#onb-series").value.trim(),
          genre_pack: $("#onb-pack").value || "cozy-mystery",
          book_title: $("#onb-book").value.trim(),
        }),
      });
      if (res.book && res.book.path) {
        state.currentBookPath = res.book.path;
      }
      showToast("Workspace and book initialized.");
      await loadWorkspace();
      await loadBook(false);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // + New Book modal
  $("#new-book-btn").addEventListener("click", openNewBookModal);
  $("#close-new-book-modal").addEventListener("click", closeNewBookModal);
  $("#cancel-new-book-btn").addEventListener("click", closeNewBookModal);
  $("#new-book-modal").addEventListener("click", (e) => {
    if (e.target === $("#new-book-modal")) closeNewBookModal();
  });
  $("#new-book-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const series_slug = $("#nb-series-slug").value;
    const title = $("#nb-title").value.trim();
    const numVal = $("#nb-number").value.trim();
    if (!series_slug || !title) return;
    try {
      const res = await apiJson("/api/books", {
        method: "POST",
        body: JSON.stringify({
          series_slug,
          title,
          number: numVal ? Number(numVal) : null,
        }),
      });
      closeNewBookModal();
      state.currentBookPath = res.book.path;
      showToast(`Created book "${res.book.title}".`);
      await loadWorkspace();
      await loadBook(false);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#add-chapter-btn").addEventListener("click", addNewChapter);
  $("#save-chapters-btn").addEventListener("click", saveChaptersOrder);

  // New Scene form
  $("#toggle-new-scene-btn").addEventListener("click", () => {
    const form = $("#new-scene-form");
    form.hidden = !form.hidden;
    if (!form.hidden) $("#new-scene-title").focus();
  });
  $("#cancel-new-scene-btn").addEventListener("click", () => {
    $("#new-scene-form").hidden = true;
  });
  $("#new-scene-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = $("#new-scene-title").value.trim();
    const act = $("#new-scene-act").value || "A1";
    const chVal = $("#new-scene-chapter").value.trim();
    const pov = $("#new-scene-pov").value.trim();
    if (!title) return;
    try {
      const res = await apiJson(apiUrl("/api/scene"), {
        method: "POST",
        body: JSON.stringify({
          title,
          act,
          chapter: chVal ? Number(chVal) : null,
          pov,
        }),
      });
      $("#new-scene-title").value = "";
      $("#new-scene-chapter").value = "";
      $("#new-scene-form").hidden = true;
      state.selectedSceneId = res.scene.id;
      showToast(`Created scene ${res.scene.id}.`);
      await loadBook(true);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Scene markdown editor + Auto-save + Preview + Focus Mode
  $("#scene-markdown-editor").addEventListener("input", () => {
    state.sceneDirty = true;
    $("#editor-dirty-pill").hidden = false;
    updateEditorWordCount();
    if (state.autoSaveEnabled) {
      clearTimeout(state.autoSaveTimer);
      state.autoSaveTimer = setTimeout(() => {
        if (state.sceneDirty) {
          saveCurrentScene({ silent: true });
        }
      }, 1200);
    }
  });

  $("#scene-markdown-editor").addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      saveCurrentScene();
    }
  });

  $("#autosave-toggle").addEventListener("change", (e) => {
    state.autoSaveEnabled = e.target.checked;
    if (state.autoSaveEnabled && state.sceneDirty) {
      saveCurrentScene({ silent: true });
    }
  });

  $("#preview-toggle-btn").addEventListener("click", () => {
    setEditorPreviewMode(!state.previewMode);
  });

  $("#focus-mode-btn").addEventListener("click", () => {
    toggleFocusMode();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.focusMode) {
      toggleFocusMode(false);
    }
  });

  $("#save-scene-btn").addEventListener("click", () => saveCurrentScene());

  // Drawer tabs
  $$(".drawer-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.drawer;
      $$(".drawer-tab-btn").forEach((b) => b.classList.toggle("is-active", b === btn));
      $("#drawer-brief").hidden = target !== "brief";
      $("#drawer-meta").hidden = target !== "meta";
      $("#drawer-issues").hidden = target !== "issues";
    });
  });

  // Diagnostics & Lock
  $("#run-diagnostics-btn").addEventListener("click", () => {
    loadDiagnostics().catch((err) => showToast(err.message, true));
  });
  $("#lock-scene-btn").addEventListener("click", triggerLockScene);

  // Exports & Press Sync
  $$(".export-trigger").forEach((btn) => {
    btn.addEventListener("click", () => triggerExport(btn.dataset.kind));
  });

  $("#save-press-dir-btn").addEventListener("click", async () => {
    const dir = $("#press-site-dir-input").value.trim();
    try {
      const res = await apiJson(apiUrl("/api/workspace/settings"), {
        method: "PUT",
        body: JSON.stringify({ press_site_dir: dir || null }),
      });
      state.settings = res.settings || state.settings;
      showToast("Saved PlotLint Press directory setting.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#press-sync-btn").addEventListener("click", async () => {
    const dir = $("#press-site-dir-input").value.trim();
    await triggerExport("press-sync", dir ? { press_site_dir: dir } : {});
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  wireEvents();
  try {
    await loadWorkspace();
    if (state.books.length > 0) {
      await loadBook(false);
    }
  } catch (err) {
    showToast(err.message, true);
  }
});

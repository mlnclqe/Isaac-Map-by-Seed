"use strict";
// The app window. Everything it knows comes from the controller (app/controller.py) through api(); it keeps only
// what is on screen: the chosen room, the map view and the open dialogs.

let C = null;          // constants: texts and choices (controller.constants)
let T = {};            // short texts (theme.WEB_TEXT)
let S = null;          // the last state from the controller
let lastStatusId = 0;
let selectedRooms = [];      // indexes of the rooms open in the panel, in click order
let roomInfos = new Map();   // index -> the controller's data for that room
let drawnFloorKey = null;

const $ = (id) => document.getElementById(id);
const esc = (text) => String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const el = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };

async function api(name, args = {}) {
  const response = await fetch(`/api/${name}`, {
    method: "POST", headers: { "Content-Type": "application/json", "X-Token": window.APP_TOKEN }, body: JSON.stringify(args),
  });
  const data = await response.json().catch(() => ({ error: `HTTP ${response.status}` }));
  if (!response.ok || data.error) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

async function call(name, args, busyText) {
  if (busyText) showBusy(busyText);
  try {
    return await api(name, args);
  } catch (error) {
    toast(`${T.error}: ${error.message}`, "error");
    return null;
  } finally {
    if (busyText) hideBusy();
  }
}

async function update(name, args, busyText) {
  const state = await call(name, args, busyText);
  if (state && state.mode) render(state);
  return state;
}

// --- colours of the rooms on the map --------------------------------------------------------
const ROOM_COLORS = {
  default: ["#26262c", "#383840"], start: ["#34343c", "#4c4c57"], 2: ["#3b3019", "#665429"], 4: ["#43391a", "#74622a"],
  5: ["#451d1a", "#7e3128"], 6: ["#38282b", "#5a3b40"], 9: ["#2f2a3d", "#4d4465"], 10: ["#33203a", "#57365f"],
  11: ["#3d2020", "#6c3232"], 12: ["#2a2f22", "#48533b"], 13: ["#3a2222", "#5e3636"], 14: ["#3a1616", "#6b2626"],
  15: ["#35352b", "#5e5e4a"], 17: ["#3d2020", "#6c3232"], 18: ["#2c2838", "#4b4462"], 19: ["#2e2a26", "#4b453f"],
  20: ["#3a2f1e", "#604e31"], 21: ["#1f3033", "#37555d"], 22: ["#232326", "#3c3c42"], 24: ["#1d2840", "#35496f"],
  25: ["#1f3033", "#37555d"], 26: ["#1f3033", "#37555d"],
};
const HIDDEN_COLORS = ["#141417", "#565662"];  // opaque, so the door links under them do not show through
function roomColors(room) {
  if (room.hidden) return HIDDEN_COLORS;
  if (room.start) return ROOM_COLORS.start;
  return ROOM_COLORS[room.type] || ROOM_COLORS.default;
}
const CORNER_ICON = 166;  // fallback frame for the room-type icon; the floor sends its own (MAP_CORNER_ICON)

// --- pan and zoom (the map, and the big room view) ----------------------------------------------
class PanZoom {
  constructor(area, content, options) {
    this.area = area; this.content = content; this.o = options;
    this.x = this.y = this.tx = this.ty = 0; this.s = this.ts = 1;
    this.w = this.h = 1; this.anchor = null; this.frame = null; this.drag = null; this.moving = false;
    area.addEventListener("wheel", (e) => this.wheel(e), { passive: false });
    area.addEventListener("pointerdown", (e) => this.down(e));
    area.addEventListener("pointermove", (e) => this.move(e));
    area.addEventListener("pointerup", (e) => this.up(e));
    area.addEventListener("pointercancel", () => { this.drag = null; area.classList.remove("dragging"); });
    if (options.dblclick) area.addEventListener("dblclick", (e) => options.dblclick(e, this));
    // The area changes size (the room panel opens or closes, the window is resized): keep the same middle.
    this.size = null;
    new ResizeObserver(() => {
      const v = this.view(), old = this.size;
      this.size = { w: v.w, h: v.h };
      if (!old || (old.w === v.w && old.h === v.h)) return;
      this.anchor = null;
      this.tx += (v.w - old.w) / 2; this.ty += (v.h - old.h) / 2;
      this.start();
    }).observe(area);
  }
  view() { const r = this.area.getBoundingClientRect(); return { w: r.width, h: r.height, left: r.left, top: r.top }; }
  setSize(w, h) { this.w = w; this.h = h; }
  fitScale() {
    const v = this.view(), pad = this.o.pad || { x: 40, top: 40, bottom: 40 };
    return Math.min(this.o.maxFit || 1, (v.w - 2 * pad.x) / this.w, (v.h - pad.top - pad.bottom) / this.h);
  }
  fit(instant) {
    const v = this.view(), pad = this.o.pad || { x: 40, top: 40, bottom: 40 };
    const s = Math.max(this.o.min, this.fitScale());
    this.anchor = null;
    this.ts = s;
    this.tx = (v.w - this.w * s) / 2;
    this.ty = pad.top + (v.h - pad.top - pad.bottom - this.h * s) / 2;
    if (instant) { this.s = this.ts; this.x = this.tx; this.y = this.ty; this.moving = false; this.apply(); } else this.start();
  }
  limits() { return [Math.max(0.05, Math.min(this.o.min, this.fitScale() * 0.8)), Math.max(this.o.max, this.fitScale() * 1.5)]; }
  zoomTo(scale, sx, sy) {
    const [low, high] = this.limits();
    scale = Math.min(high, Math.max(low, scale));
    const v = this.view();
    if (sx === undefined) { sx = v.w / 2; sy = v.h / 2; }
    this.anchor = { wx: (sx - this.x) / this.s, wy: (sy - this.y) / this.s, sx, sy };
    this.ts = scale;
    this.start();
  }
  wheel(e) {
    e.preventDefault();
    const v = this.view();
    this.zoomTo(this.ts * Math.pow(1.0018, -e.deltaY), e.clientX - v.left, e.clientY - v.top);
  }
  down(e) {
    if (e.button !== 0) return;
    this.drag = { x: e.clientX, y: e.clientY, t: performance.now(), moved: false, vx: 0, vy: 0, id: e.pointerId };
  }
  move(e) {
    const d = this.drag;
    if (!d) { if (this.o.hover) this.o.hover(e); return; }
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    if (!d.moved && Math.abs(dx) + Math.abs(dy) < 5) return;
    if (!d.moved) { d.moved = true; this.area.setPointerCapture(d.id); this.area.classList.add("dragging"); if (this.o.dragStart) this.o.dragStart(); }
    const now = performance.now(), dt = Math.max(1, now - d.t);
    d.vx = 0.6 * d.vx + 0.4 * dx / dt; d.vy = 0.6 * d.vy + 0.4 * dy / dt;
    d.x = e.clientX; d.y = e.clientY; d.t = now;
    this.anchor = null;
    this.x += dx; this.y += dy; this.tx = this.x; this.ty = this.y;
    this.clamp(true);
    this.moving = true;
    this.apply();
  }
  up(e) {
    const d = this.drag;
    this.drag = null;
    this.area.classList.remove("dragging");
    if (!d) return;
    if (!d.moved) { if (this.o.click) this.o.click(e); return; }
    if (performance.now() - d.t < 60) {  // still moving when released: glide a little
      this.tx = this.x + d.vx * 170; this.ty = this.y + d.vy * 170;
      this.clamp(false);
      this.start();
    } else { this.moving = false; this.apply(); }
  }
  clamp(now) {
    const v = this.view(), s = now ? this.s : this.ts, keep = 80;
    const minX = keep - this.w * s, maxX = v.w - keep, minY = keep - this.h * s, maxY = v.h - keep;
    if (now) { this.x = Math.min(maxX, Math.max(minX, this.x)); this.y = Math.min(maxY, Math.max(minY, this.y)); }
    this.tx = Math.min(maxX, Math.max(minX, this.tx)); this.ty = Math.min(maxY, Math.max(minY, this.ty));
  }
  start() {
    if (this.frame) return;
    this.last = performance.now();
    this.frame = requestAnimationFrame((t) => this.step(t));
  }
  step(now) {
    this.frame = null;
    const dt = Math.min(0.05, Math.max(0.001, (now - this.last) / 1000));
    this.last = now;
    const kz = 1 - Math.exp(-dt / 0.085), kp = 1 - Math.exp(-dt / 0.11);
    this.s = Math.exp(Math.log(this.s) + (Math.log(this.ts) - Math.log(this.s)) * kz);
    if (this.anchor) {
      const a = this.anchor;
      this.x = a.sx - a.wx * this.s; this.y = a.sy - a.wy * this.s;
      this.tx = a.sx - a.wx * this.ts; this.ty = a.sy - a.wy * this.ts;
    } else {
      this.x += (this.tx - this.x) * kp; this.y += (this.ty - this.y) * kp;
    }
    const done = Math.abs(this.ts - this.s) * Math.max(this.w, this.h) < 0.05 && Math.abs(this.tx - this.x) < 0.05 && Math.abs(this.ty - this.y) < 0.05;
    if (done) {
      this.s = this.ts; this.x = this.tx; this.y = this.ty;
      if (this.anchor) { this.anchor = null; this.clamp(false); if (Math.abs(this.tx - this.x) > 0.05 || Math.abs(this.ty - this.y) > 0.05) { this.apply(); this.start(); return; } }
    }
    this.moving = !done;
    this.apply();
    if (!done) this.frame = requestAnimationFrame((t) => this.step(t));
  }
  apply() {
    // Standing still, the map sits on whole pixels. Anything that makes the browser paint it again (the pointer, a
    // tooltip) rounds it to them anyway, so half a pixel of offset showed up as the whole map twitching.
    const x = this.moving ? this.x : Math.round(this.x), y = this.moving ? this.y : Math.round(this.y);
    this.content.style.transform = `translate(${x}px, ${y}px) scale(${this.s})`;
    // Room pictures: smooth when shrunk (no jagged pixels), sharp pixels once zoomed past their own size.
    if (this.content.tagName === "IMG") this.content.style.imageRendering = this.s >= 0.999 ? "pixelated" : "auto";
    if (this.o.changed) this.o.changed(this);
  }
}

// --- start ----------------------------------------------------------------------------------------
let mapZoom;

async function main() {
  C = await api("constants");
  T = C.text;
  document.documentElement.lang = C.language;
  document.querySelectorAll("[data-text]").forEach((node) => { node.textContent = T[node.dataset.text] ?? node.textContent; });
  document.querySelectorAll("[data-title]").forEach((node) => { node.title = T[node.dataset.title] ?? ""; });
  document.querySelectorAll("[data-label]").forEach((node) => { node.setAttribute("aria-label", T[node.dataset.label]); });
  mapZoom = new PanZoom($("viewport"), $("world"), {
    min: 0.12, max: 3, maxFit: 1.3, pad: { x: 60, top: 110, bottom: 80 },
    changed: (z) => { $("zoom-value").textContent = `${Math.round(z.s * 100)}%`; },
    click: mapClicked, hover: mapHover, dragStart: hideTooltip,
    dblclick: (e, z) => { const v = z.view(); z.zoomTo(z.ts * 1.8, e.clientX - v.left, e.clientY - v.top); },
  });
  $("viewport").addEventListener("pointerleave", hideTooltip);
  $("zoom-in").onclick = () => mapZoom.zoomTo(mapZoom.ts * 1.3);
  $("zoom-out").onclick = () => mapZoom.zoomTo(mapZoom.ts / 1.3);
  $("zoom-fit").onclick = () => mapZoom.fit();
  $("settings-button").onclick = openSettings;
  $("new-run").onclick = () => { closeRoom(); update("new_run"); };
  $("pills-toggle").onclick = () => { pillsOpen = !pillsOpen; if (S) renderPills(S); };
  $("export-json").onclick = () => update("export_json");
  $("export-png").onclick = () => update("export_png");
  $("open-output-folder").onclick = () => call("open_output_folder");
  $("copy-run").onclick = copyRun;
  const seed = $("seed-input");
  seed.addEventListener("input", () => {
    const compact = seed.value.replace(/\s+/g, "").toUpperCase().slice(0, 8);
    const formatted = compact.length > 4 ? `${compact.slice(0, 4)} ${compact.slice(4)}` : compact;
    if (formatted !== seed.value) seed.value = formatted;
    clearTimeout(seed.timer);
    seed.timer = setTimeout(() => update("set_seed", { seed: seed.value }), 250);
  });
  seed.addEventListener("keydown", async (e) => {
    if (e.key === "Enter") { clearTimeout(seed.timer); await update("set_seed", { seed: seed.value }); startSetup(false); }
  });
  document.addEventListener("keydown", onKey);
  window.addEventListener("resize", () => { if (S && S.floor) mapZoom.clamp(false); });
  render(await api("state"));
  await startup();
  if (sessionStorage.getItem("reopenSettings")) {
    sessionStorage.removeItem("reopenSettings");
    await openSettings();
  }
}

async function startup() {
  let info = await call("startup");
  if (!info) return;
  if (!info.game_ready) info = await firstRun();
  if (!info) return;
  showVersionWarning(info.version_warning);
  if (info.ask_saves) await askSaves();
}

async function firstRun() {
  showBusy(T.preparing);
  let result = await call("prepare_game");
  hideBusy();
  while (result && result.need_game) {
    const pick = await message(T.game_title, result.message, [[T.later, false], [T.choose_exe, true, true]]);
    if (!pick) return null;
    result = await pickGame();
  }
  if (!result) return null;
  await message(T.game_title, result.message, [[T.ok, true, true]]);
  return result.ok ? result : null;
}

async function pickGame() {
  for (;;) {
    showBusy(T.preparing);
    const result = await call("pick_game");
    hideBusy();
    if (!result || result.cancelled) return null;
    if (!result.wrong) return result;
    if (!await message(T.game_title, result.message, [[T.cancel, false], [T.pick_again, true, true]])) return null;
  }
}

async function askSaves() {
  if (await message(T.saves_title, C.saves_not_found, [[T.later, false], [T.pick_folder, true, true]])) await pickSaves();
}

async function pickSaves() {
  for (;;) {
    const result = await call("pick_saves");
    if (!result || result.cancelled) return null;
    if (!result.empty) { refresh(); return result; }
    const answer = await message(T.saves_title, result.message, [[T.cancel, false], [T.pick_again, "retry"], [T.use, true, true]]);
    if (answer === true) { const used = await call("pick_saves", { force_path: result.empty }); refresh(); return used; }
    if (answer !== "retry") return null;
  }
}

async function refresh() { const state = await call("state"); if (state) render(state); }

// "2DZ7 CMCV, Hard, Caves I": the shown floor, or what is chosen when nothing is generated yet.
async function copyRun() {
  if (!S) return;
  const floor = S.floor;
  const difficulty = (C.difficulties.find(([value]) => value === S.difficulty) || [, S.difficulty])[1];
  const text = floor ? `${floor.seed}, ${floor.difficulty}, ${floor.name}` : `${S.seed}, ${difficulty}, ${S.floor_label}`;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = el(`<textarea style="position:fixed;opacity:0"></textarea>`);
    area.value = text;
    document.body.append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  const button = $("copy-run");
  button.classList.add("done");
  setTimeout(() => button.classList.remove("done"), 1200);
  toast(T.copied.replace("{text}", text));
}

function showVersionWarning(text) {
  const box = $("version-warning");
  box.hidden = !text;
  box.textContent = text || "";
}

// --- drawing the state -------------------------------------------------------------------------------
function render(state) {
  S = state;
  const auto = state.mode === "auto";
  renderSegmented($("mode"), C.modes, state.mode, (mode) => { closeRoom(); update("set_mode", { mode }); });
  // Auto mode takes the difficulty from the run save, so until one is read there is nothing to show: a dash, not the
  // last thing picked by hand, which was read as "this run is Greed".
  const unknown = auto && !state.run;
  renderSegmented($("difficulty"), unknown ? [["", "—"]] : C.difficulties, unknown ? "" : state.difficulty,
    auto ? null : (d) => update("set_difficulty", { difficulty: d }));
  $("difficulty").classList.toggle("locked", auto);
  $("difficulty").classList.toggle("empty", unknown);
  const seedInput = $("seed-input");
  seedInput.hidden = auto;
  $("seed-text").hidden = !auto;
  $("seed-text").textContent = auto ? (state.run ? state.run.seed : "— — — —") : "";
  if (!auto && document.activeElement !== seedInput) seedInput.value = state.seed;
  renderRunCard(state, auto);
  renderRebuild(state);
  renderRoute(state, auto);
  renderPills(state);
  renderStage(state, auto);
  $("export-json").disabled = $("export-png").disabled = !state.floor;
  if (state.status.id !== lastStatusId) {
    lastStatusId = state.status.id;
    if (state.status.text) toast(state.status.text, state.status.level);
  }
}

// ``asHtml``: the health buttons hold hearts, not words, so their label is markup (their title still names them).
function renderSegmented(box, choices, value, pick, asHtml) {
  box.innerHTML = "";
  for (const [key, text] of choices) {
    const button = el(`<button class="${key === value ? "on" : ""}">${asHtml ? text : esc(text)}</button>`);
    if (pick) button.onclick = () => { if (key !== value) pick(key); };
    else button.tabIndex = -1;
    box.append(button);
  }
}

function faceUrl(type) { return `/assets/characters/faces/${type}.png`; }

function shortHealth(text) { return text === C.health_low ? "≤½ ♥" : text; }
function healthLabel(text) { return text === C.health_low ? T.health_low_label : text; }

// The health answers as the HUD's own hearts (assets/hearts, built from the game's ui_hearts sheet): Full is three
// filled containers, Not full one filled of three, the last one half a red heart.
function heartIcon(name) { return `<img class="px heart" src="/assets/hearts/${name}.png" alt="">`; }

function healthIcons(choice) {
  if (choice === C.health_full) return heartIcon("full").repeat(3);
  if (choice === C.health_low) return heartIcon("half");
  return heartIcon("full") + heartIcon("empty").repeat(2);
}

// Help texts name a heart with {full} / {half} / {empty} / {soul}; everything else in them is escaped.
function withHearts(text) {
  return esc(text).replace(/\{(full|half|empty|soul)\}/g, (_match, name) => heartIcon(name));
}

// The Planetarium chance of the next floor, where the run's Treasure Rooms used to be counted: skipping one is what
// raises this number, and it is the number the count was only a step towards.
function planetariumStat(floor) {
  const chance = floor && floor.planetarium !== null ? floor.planetarium : null;
  const text = chance === null ? "—" : `${chance}%`;
  return `<div class="stat" title="${esc(T.planetarium_chance)}">` +
    // 32 px is the 16 px icon doubled exactly: any other size smears the pixels it is drawn from.
    `<img src="/icons/planetarium.png" width="32" height="32" style="margin:-9px -4px" onerror="this.remove()" alt="">${text}</div>`;
}

function renderRunCard(state, auto) {
  const card = $("run-card");
  if (auto) {
    const run = state.run;
    const button = `<button id="auto-go" class="primary-button">${esc(state.floor ? T.next : T.start)}
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button>`;
    card.innerHTML = run ? `
      <div class="run-head">
        <div class="face-box"><img class="px" src="${faceUrl(run.player_type)}" onerror="this.src='${faceUrl(0)}'" alt=""></div>
        <div><div class="title">${esc(run.floor)}</div><div class="sub">${esc(T.from_save)} · ${esc(run.difficulty)}</div></div>
      </div>
      <div class="stats">
        <div class="stat" title="${esc(T.coins)}"><img src="/assets/entity_icons/5.20.png" width="18" height="13" alt="">${run.coins}</div>
        <div class="stat" title="${esc(T.keys)}"><img src="/assets/entity_icons/5.30.png" width="11" height="16" alt="">${run.keys}</div>
        <div class="stat small-text" title="${esc(healthLabel(run.health))}"><img src="/assets/entity_icons/5.10.png" width="16" height="13" alt="">${esc(shortHealth(run.health))}</div>
      </div>
      <div class="stats pair">
        <div class="stat unused" title="${esc(T.bombs)}"><img src="/assets/entity_icons/5.40.png" width="15" height="15" alt="">${run.bombs}</div>
        ${planetariumStat(state.floor)}
      </div>
      ${run.mid_run ? `<div class="note">${esc(run.mid_run)}</div>` : ""}
      ${button}` : `<div class="hint">${esc(T.auto_hint)}</div>${button}`;
    $("auto-go").onclick = () => { closeRoom(); update(state.floor ? "auto_next" : "auto_start", {}, T.generating); };
  } else {
    // The floor is picked from a map of the chapters, not from a list of 32 names where the paths of one chapter sit
    // far apart -- the button says which floor is chosen and opens that picker.
    card.innerHTML = `
      <div class="field-label">${esc(T.floor.toUpperCase())}</div>
      <button id="floor-pick" class="picker-button" aria-label="${esc(T.floor_pick)}">
        <span class="picked">${esc(state.floor_label)}</span>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>
      </button>
      ${state.floor_problem ? `<div class="problem">${esc(state.floor_problem)}</div>` : ""}
      ${state.floor ? `<button id="next-floor" class="primary-button">${esc(T.next_floor)} →</button>` : ""}
      <button id="manual-go" class="${state.floor ? "secondary-button" : "primary-button"}">${esc(T.generate)}</button>`;
    $("floor-pick").onclick = floorDialog;
    // "Next floor" sits right above "Generate": over the map it read as a different thing entirely, and picking a
    // floor by hand and pressing Generate looked like it would rebuild the floor already on screen. Once a floor is
    // on screen the accent moves with it: going on is the usual thing to do, building another floor is not.
    const next = $("next-floor");
    if (next) next.onclick = () => startSetup(true);
    $("manual-go").onclick = () => startSetup(false);
  }
}

// The floor can be built again without the player leaving it -- Forget Me Now, the Dice Room's five pips -- and the
// run save does not always say so. This tells the app, from wherever the player is, instead of "Новый забег".
function renderRebuild(state) {
  const card = $("rebuild-card"), floor = state.floor;
  card.hidden = !(floor && floor.can_rebuild);
  card.innerHTML = "";
  if (card.hidden) return;
  // Forget Me Now (127) is the item that does this, so it is the button's picture.
  const button = el(`<button class="secondary-button rebuild" title="${esc(T.rebuild_hint)}">
    <img class="px" src="/assets/items/127.png" width="20" height="20" alt="" onerror="this.remove()">${esc(T.rebuild_button)}</button>`);
  button.onclick = () => { closeRoom(); update("reroll_floor", { step: 1 }, T.generating); };
  card.append(button);
  if (floor.rerolls) {
    const undo = el(`<button class="link-button">${esc(T.reroll_undo)}</button>`);
    undo.onclick = () => { closeRoom(); update("reroll_floor", { step: -1 }, T.generating); };
    card.append(el(`<span class="muted small">${esc(T.rerolled.replace("{count}", floor.rerolls))}</span>`), undo);
  }
}

function renderRoute(state, auto) {
  const list = $("route-list");
  list.innerHTML = "";
  $("new-run").hidden = !state.route.length;
  if (!state.route.length) { list.append(el(`<div class="route-empty">${esc(T.no_floors)}</div>`)); return; }
  const check = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#6fbf87" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5L20 7"/></svg>`;
  for (const item of state.route) {
    const node = el(item.current
      ? `<div class="route-item current"><span class="dot"><svg width="8" height="8"><circle cx="4" cy="4" r="4" fill="#f0604a"/></svg></span>${esc(item.name)}<span class="now">${esc(T.now)}</span></div>`
      : `<button class="route-item"><span class="dot">${check}</span>${esc(item.name)}</button>`);
    if (!item.current) node.onclick = () => { closeRoom(); update("show_floor", { key: item.key }); };
    list.append(node);
  }
  for (const item of state.ahead) {
    // A floor the run can skip (Blue Womb) is dashed and says so, so "ahead" is not read as "always next".
    list.append(el(`<div class="route-item ahead ${item.optional ? "optional" : ""}" ${item.optional ? `title="${esc(item.optional)}"` : ""}>` +
      `<span class="dot"><svg width="9" height="9"><circle cx="4.5" cy="4.5" r="3.5" fill="none" stroke="${item.optional ? "#8a7a4a" : "#4a4a54"}" stroke-width="1.5" ${item.optional ? 'stroke-dasharray="2.5 2"' : ""}/></svg></span>` +
      `${esc(item.name)}${item.optional ? `<span class="skip">${esc(T.floor_optional)}</span>` : ""}</div>`));
  }
}

// The floor picker: the chapters as cards, each with the floors of both its paths, in the order a run meets them.
function floorDialog() {
  const box = el(`<div style="display:flex;flex-direction:column;gap:16px">
    <div class="modal-head"><div class="grow"><div class="modal-title">${esc(T.floor_pick)}</div>
    <div class="modal-sub">${esc(T.floor_pick_hint)}</div></div></div>
    <div class="floor-groups"></div>
    <div class="modal-actions"><button class="secondary-button" style="min-width:120px">${esc(T.cancel)}</button></div></div>`);
  const groups = box.querySelector(".floor-groups");
  const entry = openModal(box, { wide: true });
  for (const group of C.floor_groups) {
    // A long card (the Ascent, with a floor per chapter on the way up) takes two columns and lists in two.
    const card = el(`<div class="floor-group ${group.floors.length > 4 ? "wide" : ""}"><span class="caption">${esc(group.name)}</span><div class="floor-list"></div></div>`);
    const list = card.querySelector(".floor-list");
    for (const floor of group.floors) {
      // A floor with a door of its own (Blue Womb) says so on hover: it is pickable, it just is not on the way down.
      const button = el(`<button class="floor-option ${floor.alt ? "alt" : ""} ${floor.label === S.floor_label ? "on" : ""}"` +
        `${floor.note ? ` title="${esc(floor.note)}"` : ""}>${esc(floor.short)}</button>`);
      // Picking a floor goes straight on to the setup card: pressing "Generate" only to be asked who the player is
      // read as two steps for one answer. The card's Cancel / ✕ comes back here with the floor still chosen.
      button.onclick = async () => {
        closeModal(entry);
        await update("set_floor", { label: floor.label });
        if (S && S.mode === "manual" && !S.floor_problem) startSetup(false, floorDialog);
      };
      list.append(button);
    }
    groups.append(card);
  }
  box.querySelector(".modal-actions button").onclick = () => closeModal(entry);
}

// Open from the start: with the exports out of the rail the whole list fits, and a floor always has the same pills.
let pillsOpen = true;

function renderPills(state) {
  const pills = state.floor && state.floor.pills || [];
  $("pills-card").hidden = !pills.length;
  const list = $("pills-list");
  list.hidden = !pillsOpen;
  $("pills-card").classList.toggle("open", pillsOpen);
  if (!pills.length || !pillsOpen) { if (!pillsOpen) list.innerHTML = ""; return; }
  list.innerHTML = "";
  for (const pill of pills) {
    // Each colour's art has its own size (the pill lies at its own angle), so nothing is given a width here: drawn
    // to one box they came out stretched or squashed. `.pill-row i` is the box they are centred in.
    list.append(el(`<div class="pill-row"><i><img class="px" src="/assets/pills/${pill.colour}.png" alt=""></i>` +
      `<span>${esc(pill.name)}</span></div>`));
  }
}

function renderStage(state, auto) {
  const floor = state.floor;
  $("placeholder").textContent = floor ? "" : (auto ? T.auto_placeholder : T.manual_placeholder);
  $("floor-title").textContent = floor ? floor.name : "";
  $("floor-subtitle").textContent = floor ? `${floor.difficulty} · ${floor.room_count} ${T.rooms}` +
    `${floor.rerolls ? ` · ${T.rerolled.replace("{count}", floor.rerolls)}` : ""} · ${T.map_hint}` : "";
  $("zoom").hidden = !floor;
  $("world").style.display = floor ? "" : "none";
  if (!floor) { drawnFloorKey = null; return; }
  const drawKey = `${floor.key}#${floor.rerolls || 0}`;  // a Dice Room reroll keeps the key but not the map
  if (drawKey !== drawnFloorKey) {
    drawnFloorKey = drawKey;
    closeRoom();
    drawMap(floor);
    requestAnimationFrame(() => openMapView(floor));
  }
}

// A room on the map is drawn big enough to read, so a floor rarely fits the window: rather than shrink it to fit and
// make every room unreadable, the map opens at its own size on the start room and is panned from there. The whole
// floor is one press of "вписать" away.
function openMapView(floor) {
  const fit = mapZoom.fitScale();
  if (fit >= 1) { mapZoom.fit(true); return; }
  const start = floor.rooms.find((room) => room.start) || floor.rooms[0];
  const view = mapZoom.view();
  mapZoom.anchor = null;
  mapZoom.moving = false;
  mapZoom.ts = mapZoom.s = 1;
  mapZoom.tx = mapZoom.x = view.w / 2 - start.cx;
  mapZoom.ty = mapZoom.y = view.h / 2 - start.cy;
  mapZoom.apply();
}

function drawMap(floor) {
  const svg = $("world");
  svg.setAttribute("width", floor.width);
  svg.setAttribute("height", floor.height);
  svg.setAttribute("viewBox", `0 0 ${floor.width} ${floor.height}`);
  const parts = [];
  parts.push(`<g stroke="#3d3d47" stroke-width="7" stroke-linecap="round">`);
  for (const [x1, y1, x2, y2] of floor.links) parts.push(`<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`);
  parts.push(`</g>`);
  for (const room of floor.rooms) {
    const [fill, stroke] = roomColors(room);
    const dash = room.hidden ? ` stroke-dasharray="6 5"` : "";
    // Every room is its own picture, clipped to its shape so an L-shaped one does not fill its bounding box. The
    // tile is rendered at its box's aspect: geometry fills the internal gaps, while entity art keeps its proportions.
    // "none" only absorbs sub-pixel rounding between the PNG and the SVG box.
    const [bx, by, bw, bh] = room.box;
    const clip = `room-clip-${room.index}`;
    parts.push(`<clipPath id="${clip}"><path d="${room.path}"/></clipPath>`);
    const picture = `<image class="room-art" href="${roomUrl(room.index, null, true)}" x="${bx}" y="${by}" width="${bw}" height="${bh}" preserveAspectRatio="none" clip-path="url(#${clip})"/>`;
    // The type icon stays small enough to fit on the top and right walls without covering the floor.
    let mark = "";
    // The frame is about twice the drawing inside it, so it is placed by its centre -- the point the controller
    // worked out (corner_mark_center), which steps away from a neighbour whose picture covers this corner.
    const [mx, my] = room.mark_at;
    if (room.icon) {
      const icon = floor.corner_icon || CORNER_ICON;
      mark = `<image class="room-mark" href="/icons/${room.icon}.center.png" x="${mx - icon / 2}" y="${my - icon / 2}" width="${icon}" height="${icon}"/>`;
    } else if (room.start || room.mark) {
      const text = room.start ? T.start_mark : room.mark.slice(0, 5).toUpperCase();
      const size = Math.round((floor.corner_icon || CORNER_ICON) * 0.45);  // a text mark stands in for an icon
      mark = `<text class="room-text" x="${mx}" y="${my}" font-size="${size}" text-anchor="middle" dominant-baseline="central">${esc(text)}</text>`;
    }
    // The pointed-at room is lit by a white sheet over its shape. It used to be a CSS filter, which makes the browser
    // rasterise that room on its own and rounds it to whole screen pixels, so the icon on it jumped by a pixel.
    // "shut": nothing to open -- no glow under the pointer and no hand cursor, so it does not promise a panel.
    parts.push(`<g class="room${room.panel ? "" : " shut"}" data-index="${room.index}"><path class="room-shape" d="${room.path}" fill="${fill}"/>${picture}` +
      `<path class="room-glow" d="${room.path}"/><path class="room-select" d="${room.path}"/>${mark}` +
      `<path class="room-edge" d="${room.path}" fill="none" stroke="${stroke}" stroke-width="2.5"${dash}/></g>`);
  }
  for (const marker of floor.markers) {
    parts.push(`<image href="/assets/map_marks/${esc(marker.image)}" x="${marker.x}" y="${marker.y}" width="${marker.w}" height="${marker.h}" preserveAspectRatio="xMidYMid meet"/>`);
  }
  svg.innerHTML = parts.join("");
  mapZoom.setSize(floor.width, floor.height);
}

function roomUnder(e) {
  const node = e.target.closest && e.target.closest(".room");
  if (!node || !S || !S.floor) return null;
  return S.floor.rooms.find((r) => r.index === Number(node.dataset.index)) || null;
}

function mapHover(e) {
  const room = roomUnder(e);
  if (!room) { hideTooltip(); return; }
  // The room's grid number and nothing else: what it is, the map shows; the items are one click away in the panel.
  // The number stays so the user can name the room when something looks wrong. A sprite-catalogue page carries its
  // own name instead.
  const tip = $("tooltip");
  tip.innerHTML = `<b>${esc(room.title || T.room.replace("{n}", room.grid))}</b>`;
  tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let x = e.clientX + 16, y = e.clientY + 16;
  if (x + w > window.innerWidth - 8) x = e.clientX - w - 12;
  if (y + h > window.innerHeight - 8) y = e.clientY - h - 12;
  tip.style.left = `${x}px`; tip.style.top = `${y}px`;
}

function hideTooltip() { $("tooltip").hidden = true; }

function mapClicked(e) {
  const room = roomUnder(e);
  if (room && room.panel) openRoom(room.index);
}

// --- the room panel -------------------------------------------------------------------------------------
// One room at a time: the panel slides up from the bottom of the map and holds what the map cannot show --
// the items. Clicking the room again, or anywhere outside it, puts it away.
function paintSelection() {
  document.querySelectorAll(".room.selected").forEach((node) => node.classList.remove("selected"));
  for (const index of selectedRooms) {
    const node = document.querySelector(`.room[data-index="${index}"]`);
    if (node) node.classList.add("selected");
  }
}

async function openRoom(index) {
  hideTooltip();
  if (selectedRooms.includes(index)) { removeRoom(index); return; }
  clearRooms();
  selectedRooms.push(index);
  paintSelection();
  const drawer = $("drawer");
  const block = el(`<div class="room-block" data-index="${index}"></div>`);  // added now: blocks keep the click order
  drawer.append(block);
  drawer.hidden = false;
  const info = await call("room", { index });
  if (!selectedRooms.includes(index)) return;  // closed while it was loading
  if (!info || !info.name) { removeRoom(index); return; }
  roomInfos.set(index, info);
  fillBlock(block, info);
}

function roomImageUrl(index) {
  return roomUrl(index);
}

// ``tile``: the small copy the map tiles are made of, instead of the big one the room panel opens.
function roomUrl(index, view, tile) {
  return `/room.png?index=${index}&floor=${encodeURIComponent(drawnFloorKey || "")}`
    + (view != null ? `&view=${view}` : "") + (tile ? "&tile=1" : "");
}

function fillBlock(block, info) {
  const index = info.index;
  const room = S.floor.rooms.find((r) => r.index === index) || { type: info.type };
  const [fill, stroke] = roomColors(room);
  block.innerHTML = `
    <div class="drawer-head">
      <div class="drawer-icon" style="background:${fill};border:1px solid ${stroke}">${info.icon ? `<img class="px" src="/icons/${info.icon}.png" alt="">` : ""}</div>
      <div><div class="title">${esc(T.room.replace("{n}", info.grid_index))}</div>${info.variant >= 0 ? `<div class="sub">#${info.variant}</div>` : ""}</div>
      <button class="icon-button block-close" aria-label="${esc(T.close)}"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
    </div>
    ${info.has_layout ? "" : `<div class="room-picture"><div class="message">${esc(T.no_layout)}</div></div>`}
    ${info.dice ? `<div class="dice-box"><b>${esc(info.dice.title)}</b> — ${esc(info.dice.text)}${info.dice.reroll ? `
      <div class="dice-actions"><button class="small-button reroll">${esc(T.reroll_button)}</button>
      ${info.dice.rerolls ? `<button class="small-button reroll-undo">${esc(T.reroll_undo)}</button>` : ""}</div>
      <div class="muted small">${esc(T.reroll_hint)}</div>` : ""}</div>` : ""}
    ${info.items.map((line) => `<div class="section"><span class="caption">${esc(line.title.toUpperCase())}</span>
      ${line.items.map((item) => `<div class="item-row"><div class="pic"><img src="/assets/items/${item.id}.png" onerror="this.remove()" alt=""></div>
        <div><div class="name">${esc(item.name)}${item.price ? ` <span class="price">${esc(item.price)}</span>` : ""}</div>${item.text ? `<div class="src">${esc(item.text)}</div>` : ""}</div></div>`).join("")}</div>`).join("")}
    ${info.approximate ? `<div class="note">${esc(info.approximate)}</div>` : ""}
    ${info.sale_note ? `<div class="muted small">${esc(info.sale_note)}</div>` : ""}
    ${info.shop_note ? `<div class="muted small">${esc(info.shop_note)}</div>` : ""}
    ${info.more_options ? `<div class="section alt-items"><span class="caption">${esc(info.more_options.title.toUpperCase())}</span>
      ${info.more_options.items.map((item) => `<div class="item-row"><div class="pic"><img src="/assets/items/${item.id}.png" onerror="this.remove()" alt=""></div>
        <div><div class="name">${esc(item.name)}</div>${item.text ? `<div class="src">${esc(item.text)}</div>` : ""}</div></div>`).join("")}
      <div class="muted small">${esc(info.more_options.note)}</div></div>` : ""}
    ${info.pocket ? `<div class="section"><span class="caption">${esc(info.pocket.title.toUpperCase())}</span>
      ${info.pocket.items.map((item) => `<div class="item-row"><div class="pic"><img src="${item.icon}" onerror="this.remove()" alt=""></div>
        <div><div class="name">${esc(item.name)}</div>${item.text ? `<div class="src">${esc(item.text)}</div>` : ""}</div></div>`).join("")}</div>` : ""}
    ${info.trinket ? `<div class="section"><span class="caption">${esc(T.trinket_title)}</span>
      ${info.trinket.id ? `<div class="item-row"><div class="pic"><img src="/assets/trinkets/${info.trinket.id}.png" onerror="this.remove()" alt=""></div>
        <div><div class="name">${esc(info.trinket.name)}</div>${info.trinket.text ? `<div class="src">${esc(info.trinket.text)}</div>` : ""}</div></div>` : ""}
      <div class="muted small">${esc(info.trinket.note)}</div></div>` : ""}`;
  block.querySelector(".block-close").onclick = () => removeRoom(index);
  const reroll = (step) => { closeRoom(); update("reroll_floor", { step }, T.generating); };
  const rerollButton = block.querySelector(".reroll"), undoButton = block.querySelector(".reroll-undo");
  if (rerollButton) rerollButton.onclick = () => reroll(1);
  if (undoButton) undoButton.onclick = () => reroll(-1);
}
// The block used to repeat the room as a picture, with a button that opened it over the whole map. The map itself
// is the rooms now, drawn big enough to read by panning, so the panel is only what the map cannot say: the items.

function removeRoom(index) {
  selectedRooms = selectedRooms.filter((open) => open !== index);
  roomInfos.delete(index);
  const block = $("drawer").querySelector(`.room-block[data-index="${index}"]`);
  if (block) block.remove();
  if (!selectedRooms.length) closeRoom(); else paintSelection();
}

function clearRooms() {
  selectedRooms = [];
  roomInfos.clear();
  $("drawer").innerHTML = "";
  document.querySelectorAll(".room.selected").forEach((node) => node.classList.remove("selected"));
}

function closeRoom() {
  clearRooms();
  $("drawer").hidden = true;
}

// --- busy, toasts --------------------------------------------------------------------------------------
function showBusy(text) { $("busy-text").textContent = text || ""; $("busy").hidden = false; }
function hideBusy() { $("busy").hidden = true; }

function toast(text, level = "good") {
  const node = el(`<div class="toast ${level}">${esc(text)}</div>`);
  $("toasts").append(node);
  const life = level === "error" ? 9000 : level === "warn" ? 7000 : 4000;
  node.onclick = () => node.remove();
  setTimeout(() => { node.classList.add("leaving"); setTimeout(() => node.remove(), 320); }, life);
  while ($("toasts").children.length > 3) $("toasts").firstElementChild.remove();
}

// --- dialogs ----------------------------------------------------------------------------------------------
const modalStack = [];

function openModal(content, { wide = false, onClose = null } = {}) {
  const back = el(`<div class="modal-back"><div class="modal ${wide ? "wide" : ""}" role="dialog"></div></div>`);
  back.firstElementChild.append(content);
  $("modals").append(back);
  const entry = { back, onClose };
  modalStack.push(entry);
  back.addEventListener("pointerdown", (e) => { if (e.target === back) closeModal(entry); });
  return entry;
}

function closeModal(entry, value) {
  const at = modalStack.indexOf(entry);
  if (at < 0) return;
  modalStack.splice(at, 1);
  entry.back.remove();
  if (entry.onClose) entry.onClose(value);
}

function message(title, paragraphs, buttons = [[T.ok, true, true]]) {
  return new Promise((resolve) => {
    const box = el(`<div style="display:flex;flex-direction:column;gap:14px"></div>`);
    box.append(el(`<div class="modal-title">${esc(title)}</div>`));
    for (const paragraph of paragraphs || []) box.append(el(`<p>${esc(paragraph)}</p>`));
    const actions = el(`<div class="modal-actions"></div>`);
    box.append(actions);
    const entry = openModal(box, { onClose: (value) => resolve(value ?? null) });
    for (const [text, value, primary] of buttons) {
      const button = el(`<button class="${primary ? "primary-button" : "secondary-button"}">${esc(text)}</button>`);
      button.onclick = () => closeModal(entry, value);
      actions.append(button);
    }
    actions.lastElementChild.focus();
  });
}

function onKey(e) {
  if (e.key !== "Escape") return;
  if (modalStack.length) closeModal(modalStack[modalStack.length - 1]);
  else if (selectedRooms.length) closeRoom();
}

// --- the floor setup card -----------------------------------------------------------------------------------
async function startSetup(nextFloor, back) {
  if (!S) return;
  if (!nextFloor) {
    const seed = $("seed-input");
    if (S.mode === "manual" && seed.value !== S.seed) await update("set_seed", { seed: seed.value });
  }
  const result = await call("setup", { next_floor: nextFloor });
  if (!result) return;
  if (result.state) { render(result.state); return; }
  const answer = await setupDialog(result.setup, back);
  if (answer) { closeRoom(); await update("accept_setup", { answer }, T.generating); }
  else if (back) back();
}

// ``back``: the card was opened by picking a floor, so leaving it goes back to the picker instead of nowhere.
function setupDialog(card, back) {
  return new Promise((resolve) => {
    const a = { ...card.player, trinkets: new Set(card.player.trinkets), visited: new Set(card.ticked) };
    const box = el(`<div style="display:flex;flex-direction:column;gap:16px"></div>`);
    const first = card.first_floor;
    box.append(el(`<div class="modal-head">
      <div class="grow"><div class="modal-title">${esc(card.title)}${card.from_game ? `<span class="tag">${esc(T.from_game)}</span>` : ""}</div>
      <div class="modal-sub">${esc(card.hint)}</div></div>
      ${first || card.greed ? "" : `<button id="setup-help" class="small-button">${esc(T.help)}</button>`}
      <button id="setup-close" class="icon-button" aria-label="${esc(T.close)}" style="width:32px;height:32px;border:0;background:#1f1f24"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
    </div>`));

    const greed = card.greed;
    if (greed && !C.greed_characters.includes(a.character)) a.character = C.greed_characters[0];
    // Blocks in rows: the character on top across the card, then what you carry beside where you have been, then
    // items beside trinkets. Full-width bands read as one long list rather than a few small answers.
    const midRow = el(`<div class="setup-grid"></div>`);
    const block = (caption, extra = "") => el(`<div class="setup-block ${extra}">${caption ? `<span class="caption">${caption}</span>` : ""}<div class="block-body"></div></div>`);

    let healthBox = null;
    if (!first && !greed) {
      const stats = block("");
      const grid = el(`<div class="stat-rows"></div>`);
      stats.querySelector(".block-body").append(grid);
      const column = (label, icon, w, h) => {
        const node = el(`<div class="stat-row"><div class="label"><img src="/assets/entity_icons/${icon}.png" width="${w}" height="${h}" alt="">${esc(label)}</div><div class="segmented wide small"></div></div>`);
        grid.append(node);
        return node.querySelector(".segmented");
      };
      const keys = column(T.keys, "5.30", 11, 16), coins = column(T.coins, "5.20", 18, 13);
      healthBox = column(T.hp, "5.10", 16, 13);
      const draw = () => {
        renderSegmented(keys, C.keys.map((k) => [k, k]), a.keys, (v) => { a.keys = v; draw(); });
        renderSegmented(coins, C.coins.map((k) => [k, k]), a.coins, (v) => { a.coins = v; draw(); });
        renderSegmented(healthBox, C.health.map((k) => [k, healthIcons(k)]), a.health, (v) => { a.health = v; draw(); }, true);
        const noRed = a.character === C.no_red;
        [...healthBox.children].forEach((button, i) => { button.disabled = noRed && C.health[i] !== C.health_low && C.health[i] !== C.health_full; button.title = healthLabel(C.health[i]); });
      };
      grid.redraw = draw;
      draw();
      midRow.append(stats);
    }

    // Pressed like the item and trinket tiles, with the name in the hint line under the card instead of beside each
    // one: a row of chips as wide as their names read as a different kind of answer from the rest of the card.
    const visitedTiles = [];
    if (card.rooms.length) {
      // The help button sits in the block's corner: after a caption this long it was pushed onto a line of its own.
      const section = block(esc(card.visited_title.toUpperCase()));
      section.append(el(`<button id="visited-help" class="block-help" aria-label="${esc(T.help)}">?</button>`));
      const pictures = el(`<div class="pictures"></div>`);
      section.querySelector(".block-body").append(pictures);
      for (const room of card.rooms) {
        // ".center": the same icon with its drawing centred in the frame (render/minimap_icons), because here it is
        // drawn three times its size and the map's own framing is visibly off to one side.
        const src = room.icon ? `/icons/${room.icon}.center.png` : "";
        const tile = el(`<button class="pic-toggle room ${a.visited.has(room.index) ? "on" : ""}" aria-label="${esc(room.name)}">`
          + (src ? `<img src="${esc(src)}" alt="">` : `<span class="tile-text">${esc(room.name)}</span>`) + `</button>`);
        tile.onclick = () => {
          if (a.visited.has(room.index)) a.visited.delete(room.index); else a.visited.add(room.index);
          tile.classList.toggle("on", a.visited.has(room.index));
        };
        visitedTiles.push([tile, src, room.name]);
        pictures.append(tile);
      }
      midRow.append(section);
    }
    if (midRow.childElementCount === 1) midRow.firstElementChild.classList.add("span-two");

    // One line under everything says what the picture you point at is. Its height is fixed: it used to grow a line
    // when a long text landed in it and pushed everything below, so the card jumped as the mouse crossed the tiles.
    const info = el(`<div class="pic-info"></div>`);
    const showInfo = (src, name, rest) => {
      info.innerHTML = `${src ? `<img src="${esc(src)}" alt="">` : ""}<span><b>${esc(name)}</b>${rest ? ` — ${esc(rest)}` : ""}</span>`;
    };
    // Nothing pointed at: the chosen character, so the card still says who it is without a label of its own.
    const restInfo = () => {
      const group = C.characters.find((g) => g.value === a.character);
      if (group) showInfo(faceUrl(group.faces[0]), group.name, "");
      else info.textContent = T.pic_hint;
    };
    for (const [tile, src, name] of visitedTiles) {
      tile.onmouseenter = () => showInfo(src, name, "");
      tile.onmouseleave = restInfo;
    }

    // The group tile stands for several characters, and naming them all in the hint line made it two lines long.
    // They get a little list beside the tile instead, which is where the mouse already is.
    const groupTip = el(`<div class="group-tip"></div>`);
    const hideTip = () => groupTip.remove();
    const showTip = (tile, group) => {
      groupTip.innerHTML = group.faces.map((face, i) =>
        `<div><img class="px" src="${esc(faceUrl(face))}" alt=""><span>${esc(C.no_red_names[i] || "")}</span></div>`).join("");
      document.body.append(groupTip);
      const at = tile.getBoundingClientRect(), tip = groupTip.getBoundingClientRect();
      groupTip.style.left = `${Math.max(8, Math.min(window.innerWidth - tip.width - 8, at.right + 10))}px`;
      groupTip.style.top = `${Math.max(8, Math.min(window.innerHeight - tip.height - 8, at.top + at.height / 2 - tip.height / 2))}px`;
    };

    // Characters: one row of same-sized tiles across the top, the no-red-hearts group as one tile with a badge.
    // Which of them change the map is behind the block's own "?", as it is over the visited rooms.
    const chars = block(esc(T.setup_character));
    chars.append(el(`<button id="character-help" class="block-help" aria-label="${esc(T.help)}">?</button>`));
    const row = el(`<div class="pictures"></div>`);
    chars.querySelector(".block-body").append(row);
    const tiles = [];
    const drawChars = () => {
      tiles.forEach(([tile, value]) => tile.classList.toggle("on", a.character === value));
      if (a.character === C.no_red && a.health !== C.health_low) a.health = C.health_full;
      const grid = box.querySelector(".stat-rows");
      if (grid) grid.redraw();
      restInfo();
    };
    for (const group of C.characters) {
      if (greed && !C.greed_characters.includes(group.value)) continue;  // Greed: only Tainted Keeper matters
      // Every character is one tile of the same size. The no-red-hearts group is a single tile too -- it is one
      // choice, not several -- with a badge for how many characters it stands for.
      const crowded = group.faces.length > 1;
      const tile = el(`<button class="tile" aria-label="${esc(group.name)}"><img class="px" src="${faceUrl(group.faces[0])}" alt="">
        ${crowded ? `<span class="tile-count">${group.faces.length}</span>` : ""}</button>`);
      tile.onclick = () => { a.character = group.value; drawChars(); };
      tile.onmouseenter = () => { showInfo(faceUrl(group.faces[0]), group.name, ""); if (crowded) showTip(tile, group); };
      tile.onmouseleave = () => { restInfo(); hideTip(); };
      row.append(tile);
      tiles.push([tile, group.value]);
    }
    box.append(chars);  // on top, across the card: it is the answer the rest of the card depends on
    if (midRow.childElementCount) box.append(midRow);

    // Items and trinkets: picture toggles, a block each side by side; the hint line says what the hovered one does.
    const toggle = (src, text, isOn, flip, extra) => {
      const button = el(`<button class="pic-toggle" aria-label="${esc(text.split(" — ")[0])}"><img src="${src}" alt=""></button>`);
      const paint = () => { button.className = `pic-toggle ${extra ? extra() : isOn() ? "on" : ""}`; };
      button.onclick = () => { flip(); paint(); };
      button.onmouseenter = () => { const [name, rest] = text.split(" — "); showInfo(src, name, rest); };
      button.onmouseleave = restInfo;
      paint();
      return button;
    };
    const bottomRow = el(`<div class="setup-grid"></div>`);
    const items = block(esc(T.setup_items), first || greed ? "span-two" : "");
    const itemRow = el(`<div class="pictures"></div>`);
    items.querySelector(".block-body").append(itemRow);
    for (const item of C.items) {
      if (first && item.key !== "r_key") continue;
      if (greed && !C.greed_items.includes(item.key)) continue;
      itemRow.append(toggle(`/assets/items/${item.id}.png`, item.text, () => a[item.key], () => { a[item.key] = !a[item.key]; }));
    }
    bottomRow.append(items);
    if (!first && !greed) {
      const trinkets = block(esc(T.setup_trinkets));
      const trinketRow = el(`<div class="pictures"></div>`);
      trinkets.querySelector(".block-body").append(trinketRow);
      // The Telescope Lens is a trinket like the rest, it only cycles through three states instead of toggling.
      trinketRow.append(toggle(`/assets/trinkets/${C.lens.id}.png`, C.lens.text, () => a.telescope_lens > 0,
        () => { a.telescope_lens = (a.telescope_lens + 1) % 3; }, () => ["", "on", "gold"][a.telescope_lens]));
      for (const trinket of C.trinkets) {
        trinketRow.append(toggle(`/assets/trinkets/${trinket.id}.png`, trinket.text, () => a.trinkets.has(trinket.id),
          () => { if (a.trinkets.has(trinket.id)) a.trinkets.delete(trinket.id); else a.trinkets.add(trinket.id); }));
      }
      bottomRow.append(trinkets);
    }
    box.append(bottomRow, info);

    const actions = el(`<div class="modal-actions"><button class="secondary-button">${esc(back ? T.back : T.cancel)}</button><button class="primary-button">${esc(T.generate)}</button></div>`);
    box.append(actions);
    const entry = openModal(box, { wide: true, onClose: (value) => { hideTip(); resolve(value || null); } });
    actions.children[0].onclick = () => closeModal(entry, null);
    actions.children[1].onclick = () => closeModal(entry, { ...a, trinkets: [...a.trinkets], visited: [...a.visited] });
    box.querySelector("#setup-close").onclick = () => closeModal(entry, null);
    const help = box.querySelector("#setup-help");
    if (help) help.onclick = playerHelp;
    const visitedHelp = box.querySelector("#visited-help");
    if (visitedHelp) visitedHelp.onclick = () => message(C.visited_help.title, C.visited_help.paragraphs);
    const characterHelp = box.querySelector("#character-help");
    if (characterHelp) characterHelp.onclick = () => message(C.character_help.title, C.character_help.paragraphs);
    drawChars();
    actions.children[1].focus();
  });
}

function playerHelp() {
  const help = C.player_help;
  const [intro, ...rest] = help.paragraphs;
  const sections = [[]];
  for (const line of rest) { if (line) sections[sections.length - 1].push(line); else if (sections[sections.length - 1].length) sections.push([]); }
  const icons = [["/assets/entity_icons/5.30.png", "/assets/entity_icons/5.30.png"], ["/assets/entity_icons/5.20.png", "/assets/entity_icons/5.20.png"],
    ["/assets/entity_icons/5.10.png", "/assets/entity_icons/5.10.png"]];
  const box = el(`<div style="display:flex;flex-direction:column;gap:14px"><div class="modal-title">${esc(help.title)}</div><p>${esc(intro)}</p><div class="help-stack"></div></div>`);
  const stack = box.querySelector(".help-stack");
  sections.filter((s) => s.length).forEach(([heading, ...lines], i) => {
    const [left, right] = icons[i] || [];
    const bg = help.backgrounds[i] || "transparent";
    const face = (src) => src && src.includes("faces") ? `style="height:32px;margin:-6px 0"` : "";
    stack.append(el(`<div class="help-block" style="background:${bg}"><div class="head">${left ? `<img src="${left}" ${face(left)} alt="">` : ""}<span>${esc(heading)}</span>${right ? `<img src="${right}" ${face(right)} alt="">` : ""}</div>
      ${lines.map((l) => `<p>${withHearts(l)}</p>`).join("")}</div>`));
  });
  const actions = el(`<div class="modal-actions" style="justify-content:center"><button class="secondary-button" style="min-width:120px">${esc(T.ok)}</button></div>`);
  box.append(actions);
  const entry = openModal(box, { wide: true });
  actions.firstElementChild.onclick = () => closeModal(entry);
}

// --- settings ---------------------------------------------------------------------------------------------------
function settingSwitch(label, off, on, checked, save) {
  const control = el(`<button type="button" class="setting-switch" role="switch" aria-label="${esc(label)}" aria-checked="${checked}">
    <span class="setting-switch-track" aria-hidden="true"><span class="setting-switch-thumb">
      <span class="setting-switch-off">${off}</span><span class="setting-switch-on">${on}</span>
    </span></span>
    <span>${esc(label)}</span>
  </button>`);
  const thumb = control.querySelector(".setting-switch-thumb");
  control.onclick = async () => {
    if (control.hasAttribute("aria-disabled")) return;
    control.setAttribute("aria-disabled", "true");
    control.setAttribute("aria-checked", String(!checked));
    try {
      checked = await save(!checked, thumb);
    } finally {
      control.setAttribute("aria-checked", String(checked));
      control.removeAttribute("aria-disabled");
    }
  };
  return control;
}

async function openSettings() {
  const info = await call("settings_info");
  if (!info) return;
  const box = el(`<div style="display:flex;flex-direction:column;gap:18px"><div class="modal-title">${esc(T.settings)}</div><div class="settings-body"></div>
    <div class="modal-actions"><button class="secondary-button" style="min-width:120px">${esc(T.close)}</button></div></div>`);
  const body = box.querySelector(".settings-body");
  const entry = openModal(box, { wide: true });
  box.querySelector(".modal-actions button").onclick = () => closeModal(entry);
  const path = (text) => esc(text).replace(/\\/g, "\\<wbr>");  // long paths wrap after a folder, not inside a name
  const draw = (info, note) => {
    showVersionWarning(info.version_warning);
    body.innerHTML = `
      <div class="section" style="margin-bottom:18px"><span class="caption">${esc(T.game_folder.toUpperCase())}</span>
        <div class="setting-row"><div class="path-box">${info.game ? path(info.game) : esc(T.not_found)}</div>
        <button id="game-pick" class="secondary-button">${esc(T.pick)}</button><button id="game-auto" class="secondary-button">${esc(T.auto)}</button></div>
        <div class="setting-mode">${esc(note || info.game_mode)}</div></div>
      <div class="section"><span class="caption">${esc(T.saves_folder.toUpperCase())}</span>
        <div class="setting-row"><div class="path-box">${info.saves.length ? info.saves.map(path).join("\n") : esc(T.not_found)}</div>
        <button id="saves-pick" class="secondary-button">${esc(T.pick)}</button><button id="saves-auto" class="secondary-button">${esc(T.auto)}</button></div>
        <div class="setting-mode">${esc(info.saves_mode)}</div></div>`;
    const warning = settingSwitch(T.show_version_warning, "OFF", "ON", info.show_version_warning, async (enabled) => {
      const result = await call("set_show_version_warning", { enabled });
      if (result) {
        Object.assign(info, result);
        showVersionWarning(result.version_warning);
      }
      return info.show_version_warning;
    });
    const language = settingSwitch(T.interface_language, "RU", "EN", info.language === "en", async (enabled, thumb) => {
      const motion = Promise.allSettled(thumb.getAnimations().map((animation) => animation.finished));
      const result = await call("set_language", { language: enabled ? "en" : "ru" });
      if (result) {
        await motion;
        sessionStorage.setItem("reopenSettings", "1");
        window.location.reload();
      }
      return (result?.language ?? info.language) === "en";
    });
    const credits = el('<div class="setting-mode settings-credits"></div>');
    credits.textContent = T.image_sources;
    body.append(warning, language, credits);
    body.querySelector("#game-pick").onclick = async () => {
      const result = await pickGame();
      if (result && result.message) await message(T.game_title, result.message);
      const fresh = await call("settings_info");
      if (fresh) draw(fresh);
    };
    body.querySelector("#game-auto").onclick = async () => {
      showBusy(T.preparing);
      const result = await call("auto_game");
      hideBusy();
      if (!result) return;
      if (result.message) await message(T.game_title, result.message);
      draw(result.settings, result.note);
    };
    body.querySelector("#saves-pick").onclick = async () => {
      await pickSaves();
      const fresh = await call("settings_info");
      if (fresh) draw(fresh);
    };
    body.querySelector("#saves-auto").onclick = async () => {
      const result = await call("auto_saves");
      if (result) { draw(result.settings); refresh(); }
    };
  };
  draw(info);
}

main().catch((error) => { document.body.insertAdjacentHTML("beforeend", `<div class="toast error" style="position:fixed;left:20px;bottom:20px">${esc(error.message)}</div>`); });

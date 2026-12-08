"use strict";

/* Riftbound Collection UI.
 * - All state lives here; Python (via QWebChannel `bridge`) only loads data and persists changes.
 * - Count changes update the DOM immediately and are saved in the background.
 * - The grid is virtualized: only tiles in (or near) the viewport exist in the DOM.
 */

const $ = (s) => document.querySelector(s);
const GAP = 12;          // px between tiles
const INFO_H = 82;       // tile height below the art (name, set line, counters)
const RATIO = 1039 / 744;
const DOMAINS = ["Fury", "Calm", "Mind", "Body", "Chaos", "Order", "Colorless"];
const RARITY_ORDER = ["Common", "Uncommon", "Rare", "Epic", "Showcase", "Promo"];
const TYPE_ORDER = ["Legend", "Unit", "Spell", "Gear", "Battlefield", "Rune"];
const DEFAULTS = { set: "", loc: "", owned: "", domains: [], rarities: [], types: [], variant: "", sort: "set",
                   size: 170, dim: true };

const S = {
  cards: [], byId: new Map(), sets: [], list: [],
  selected: null, undo: [], view: "collection",
  stats: { unique: 0, copies: 0, perSet: {} },
  f: { ...DEFAULTS, q: "" },
  setEls: {},
};
let bridge = null;

// ---------------------------------------------------------------- helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
const total = (c) => c.q;
const placed = (c) => Object.values(c.locs || {}).reduce((n, v) => n + v, 0);  // copies in a location
const unsorted = (c) => Math.max(0, c.q - placed(c));                         // owned, no location
const clamp = (n) => Math.max(0, Math.min(999, Number.isFinite(n) ? Math.trunc(n) : 0));
const sized = (url, w, q) => url ? `${url}${url.includes("?") ? "&" : "?"}w=${w}&fm=jpg&q=${q}` : "";
const thumbUrl = (c) => c.thumb || sized(c.img, 300, 80);
const largeUrl = (c) => sized(c.img, 744, 90);
const domainColor = (d) => DOMAINS.includes(d) ? `var(--${d.toLowerCase()})` : "var(--colorless)";
const rarityColor = (r) => RARITY_ORDER.includes(r) ? `var(--r-${r.toLowerCase()})` : "var(--muted)";
const fmt = (n) => n.toLocaleString("en-US");

// ---- ban list (dates come from bans.py; "soon" = announced, not in effect yet)
const todayISO = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const banState = (c) => (!c || !c.ban ? "" : c.ban <= todayISO() ? "banned" : "soon");
const banDate = (c) => new Date(c.ban + "T00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
const banLabel = (c) => banState(c) === "banned" ? `Banned since ${banDate(c)}` : banState(c) === "soon" ? `Banned from ${banDate(c)}` : "";

function saveState() {
  try { const { q, ...rest } = S.f; localStorage.setItem("rb-ui", JSON.stringify(rest)); } catch {}
}
function loadState() {
  try { Object.assign(S.f, JSON.parse(localStorage.getItem("rb-ui") || "{}")); } catch {}
}

// ---------------------------------------------------------------- toasts
let busyToast = null;
function toast(msg, kind = "info", action = null) {
  if (kind !== "busy" && busyToast) { busyToast.remove(); busyToast = null; }
  $("[data-action=sync]").classList.toggle("busy", kind === "busy" && /sync/i.test(msg));
  if (kind === "busy" && busyToast) { busyToast.querySelector("span").textContent = msg; return; }
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.innerHTML = (kind === "busy" ? '<div class="spinner"></div>' : "") + `<span>${esc(msg)}</span>`;
  if (action) {
    const b = document.createElement("button");
    b.textContent = action.label;
    b.onclick = () => { action.run(); el.remove(); };
    el.append(b);
  }
  $("#toasts").append(el);
  if (kind === "busy") busyToast = el;
  else setTimeout(() => el.remove(), kind === "error" ? 6000 : 3200);
  while ($("#toasts").children.length > 4) $("#toasts").firstChild.remove();
}

// ---------------------------------------------------------------- data
function reload(first = false) {
  bridge.getData((json) => {
    const data = JSON.parse(json);
    if (first && !data.cards.length) {
      $("#firstRun").hidden = false;
      bridge.sync();
      return;
    }
    $("#firstRun").hidden = true;
    ingest(data, !first);
    if (first) bridge.prefetchThumbs(JSON.stringify(S.list.map((c) => c.id)));
  });
}

function ingest(data, keepScroll) {
  const selId = S.selected?.id;
  S.sets = data.sets;
  S.locations = data.locations || [];
  S.cards = data.cards;
  S.byId = new Map(S.cards.map((c) => [c.id, c]));
  S.cards.forEach((c, i) => {
    c.idx = i;
    c.s = [c.name, c.plain, c.type, c.supertype, c.artist, c.id, c.set, c.rarity, ...c.tags, ...c.domains]
      .filter(Boolean).join(" ").toLowerCase();
  });
  recomputeStats();
  buildFilterUI();
  applyFilters({ keepScroll });
  select(selId ? S.byId.get(selId) || null : null, { scroll: false });
  window.onCardsLoaded?.();
  document.dispatchEvent(new Event("cards-loaded"));
}

function recomputeStats() {
  const st = { unique: 0, copies: 0, perSet: {} };
  for (const s of S.sets) st.perSet[s.id] = 0;
  for (const c of S.cards) {
    st.copies += total(c);
    if (total(c)) { st.unique++; st.perSet[c.set] = (st.perSet[c.set] || 0) + 1; }
  }
  S.stats = st;
  renderStats();
}

/** The one place counts change. Instant UI update; persisted in the background. */
function setCount(card, q, { record = true, persist = true } = {}) {
  q = clamp(q);
  if (!card || card.q === q) return false;
  if (record) {
    S.undo.push({ id: card.id, q: card.q });
    if (S.undo.length > 500) S.undo.shift();
  }
  const wasOwned = total(card) > 0;
  S.stats.copies += q - card.q;
  card.q = q;
  trimLocations(card);
  const isOwned = total(card) > 0;
  if (wasOwned !== isOwned) {
    const d = isOwned ? 1 : -1;
    S.stats.unique += d;
    S.stats.perSet[card.set] = (S.stats.perSet[card.set] || 0) + d;
  }
  const node = tileById.get(card.id);
  if (node) paintCounts(node, card);
  if (S.selected === card) paintDetailCounts();
  renderStats(card.set);
  if (persist) bridge.setCount(card.id, q);
  window.onCollectionChange?.(card);
  document.dispatchEvent(new CustomEvent("collection-change", { detail: card }));
  return true;
}

/** Copies stored in locations can't exceed the total. Same rule as the Python side:
 *  take copies away from the newest locations first. */
function trimLocations(card) {
  const locs = card.locs || (card.locs = {});
  let excess = Object.values(locs).reduce((n, v) => n + v, 0) - card.q;
  for (const id of Object.keys(locs).sort((a, b) => b - a)) {
    if (excess <= 0) break;
    const take = Math.min(excess, locs[id]);
    excess -= take;
    if (take === locs[id]) delete locs[id]; else locs[id] -= take;
  }
}
const adjust = (card, d) => setCount(card, card.q + d);

function undo() {
  const u = S.undo.pop();
  if (!u) return toast("Nothing to undo");
  const card = S.byId.get(u.id);
  setCount(card, u.q, { record: false });
  select(card, { scroll: true });
  toast(`Undone: ${card.name}`);
}

// ---------------------------------------------------------------- stats & sidebar
function renderStats(onlySet) {
  const st = S.stats, n = S.cards.length;
  const pct = n ? (st.unique / n * 100) : 0;
  $("#stats").innerHTML =
    `<div class="stat"><b>${fmt(st.unique)} <small style="color:var(--muted);font-weight:400">/ ${fmt(n)}</small></b><span>Unique</span></div>` +
    `<div class="stat"><b>${pct.toFixed(1)}%</b><span>Complete</span></div>` +
    `<div class="stat"><b>${fmt(st.copies)}</b><span>Copies</span></div>`;
  for (const s of S.sets) {
    if (onlySet && s.id !== onlySet) continue;
    const el = S.setEls[s.id];
    if (!el) continue;
    const owned = st.perSet[s.id] || 0;
    const p = s.total ? owned / s.total * 100 : 0;
    el.count.textContent = `${owned} / ${s.total} · ${p < 1 && owned ? "<1" : Math.floor(p)}%`;
    el.bar.style.width = `${p}%`;
    el.root.classList.toggle("complete", owned === s.total && s.total > 0);
  }
}

function buildFilterUI() {
  // Sets
  const sets = $("#sets");
  sets.innerHTML = "";
  S.setEls = {};
  const all = document.createElement("button");
  all.className = "set" + (S.f.set ? "" : " active");
  all.innerHTML = `<div class="row"><span class="name">All sets</span><span class="count">${fmt(S.cards.length)} cards</span></div>`;
  all.onclick = () => setFilter("set", "");
  sets.append(all);
  for (const s of S.sets) {
    const b = document.createElement("button");
    b.className = "set" + (S.f.set === s.id ? " active" : "");
    b.dataset.set = s.id;
    b.innerHTML = `<div class="row"><span class="name">${esc(s.name)}</span><span class="count"></span></div><div class="bar"><i></i></div>`;
    b.onclick = () => setFilter("set", S.f.set === s.id ? "" : s.id);
    sets.append(b);
    S.setEls[s.id] = { root: b, count: b.querySelector(".count"), bar: b.querySelector(".bar i") };
  }
  if (S.f.set && !S.setEls[S.f.set]) S.f.set = "";

  // Chips
  const present = (fn) => new Set(S.cards.flatMap(fn).filter(Boolean));
  const domains = DOMAINS.filter((d) => present((c) => c.domains).has(d));
  const rarities = [...present((c) => [c.rarity])].sort((a, b) => idxOr(RARITY_ORDER, a) - idxOr(RARITY_ORDER, b));
  const types = [...present((c) => [c.type])].sort((a, b) => idxOr(TYPE_ORDER, a) - idxOr(TYPE_ORDER, b) || a.localeCompare(b));
  chips("#domainChips", "domains", domains, domainColor, true);
  chips("#rarityChips", "rarities", rarities, rarityColor, false);
  chips("#typeChips", "types", types, () => "var(--accent)", false);
  syncControls();
  renderStats();
}
const idxOr = (arr, v) => { const i = arr.indexOf(v); return i < 0 ? 99 : i; };

function chips(sel, key, values, color, withDot) {
  const box = $(sel);
  box.innerHTML = "";
  S.f[key] = S.f[key].filter((v) => values.includes(v));
  for (const v of values) {
    const b = document.createElement("button");
    b.className = "chip" + (S.f[key].includes(v) ? " on" : "");
    b.style.setProperty("--chip", color(v));
    b.innerHTML = (withDot ? '<span class="dot"></span>' : "") + esc(v);
    b.onclick = () => {
      const cur = new Set(S.f[key]);
      cur.has(v) ? cur.delete(v) : cur.add(v);
      setFilter(key, [...cur]);
    };
    box.append(b);
  }
}

function syncControls() {
  document.querySelectorAll(".seg[data-filter]").forEach((seg) => {
    seg.querySelectorAll("button").forEach((b) => b.classList.toggle("on", S.f[seg.dataset.filter] === b.dataset.v));
  });
  for (const [key, sel] of [["domains", "#domainChips"], ["rarities", "#rarityChips"], ["types", "#typeChips"]]) {
    $(sel).querySelectorAll(".chip").forEach((b) => b.classList.toggle("on", S.f[key].includes(b.textContent)));
  }
  document.querySelectorAll(".set").forEach((b) => b.classList.toggle("active", (b.dataset.set || "") === S.f.set));
  $("#sort").value = S.f.sort;
  $("#size").value = S.f.size;
  $("#dim").checked = S.f.dim;
  document.body.classList.toggle("dim", S.f.dim);
  if (S.cards.length) window.Locations?.renderLocList();
}

function setFilter(key, value) {
  S.f[key] = value;
  syncControls();
  applyFilters();
}

// ---------------------------------------------------------------- filtering
const SORTS = {
  set: (a, b) => a.idx - b.idx,
  name: (a, b) => a.name.localeCompare(b.name) || a.idx - b.idx,
  energy: (a, b) => (a.energy ?? 99) - (b.energy ?? 99) || a.name.localeCompare(b.name),
  rarity: (a, b) => idxOr(RARITY_ORDER, a.rarity) - idxOr(RARITY_ORDER, b.rarity) || a.idx - b.idx,
  owned: (a, b) => total(b) - total(a) || a.idx - b.idx,
};

function applyFilters({ keepScroll = false } = {}) {
  const f = S.f;
  const terms = f.q.toLowerCase().split(/\s+/).filter(Boolean);
  const dom = new Set(f.domains), rar = new Set(f.rarities), typ = new Set(f.types);
  const list = S.cards.filter((c) => {
    if (f.set && c.set !== f.set) return false;
    if (dom.size && !c.domains.some((d) => dom.has(d))) return false;
    if (rar.size && !rar.has(c.rarity)) return false;
    if (typ.size && !typ.has(c.type)) return false;
    const n = total(c);
    switch (f.owned) {
      case "owned": if (!n) return false; break;
      case "missing": if (n) return false; break;
      case "need": if (n >= 3) return false; break;
      case "extra": if (n <= 3) return false; break;
      case "banned": if (!c.ban) return false; break;
    }
    const special = c.alt || c.sig || c.over;
    if (f.variant === "base" && special) return false;
    if (f.variant === "special" && !special) return false;
    if (f.loc === "none" && !unsorted(c)) return false;
    if (f.loc && f.loc !== "none" && !(c.locs && c.locs[f.loc] > 0)) return false;
    for (const t of terms) if (!c.s.includes(t)) return false;
    return true;
  });
  list.sort(SORTS[f.sort] || SORTS.set);
  S.list = list;
  $("#resultCount").innerHTML = `<b>${fmt(list.length)}</b> of ${fmt(S.cards.length)} cards`;
  $("#empty").hidden = list.length > 0;
  if (!keepScroll) $("#scroller").scrollTop = 0;
  layout();
  saveState();
}

// ---------------------------------------------------------------- virtual grid
const grid = { cols: 1, tileW: 0, imgH: 0, rowH: 0 };
const nodes = new Map();     // list index -> tile node
const tileById = new Map();  // card id -> tile node (only for rendered tiles)
const pool = [];
let rafPending = false;

function layout() {
  const scroller = $("#scroller");
  const cw = scroller.clientWidth - 36;  // grid side margins
  const min = S.f.size;
  grid.cols = Math.max(1, Math.floor((cw + GAP) / (min + GAP)));
  grid.tileW = Math.floor((cw - GAP * (grid.cols - 1)) / grid.cols);
  grid.imgH = Math.round(grid.tileW * RATIO);
  grid.rowH = grid.imgH + INFO_H + GAP;
  const rows = Math.ceil(S.list.length / grid.cols);
  $("#grid").style.height = `${Math.max(0, rows * grid.rowH - GAP)}px`;
  for (const [i, node] of nodes) release(i, node);
  renderVisible();
}

function renderVisible() {
  rafPending = false;
  const scroller = $("#scroller");
  const top = scroller.scrollTop - 4;
  const r0 = Math.max(0, Math.floor(top / grid.rowH) - 2);
  const r1 = Math.ceil((top + scroller.clientHeight) / grid.rowH) + 3;
  const i0 = r0 * grid.cols, i1 = Math.min(S.list.length, r1 * grid.cols);
  for (const [i, node] of nodes) if (i < i0 || i >= i1) release(i, node);
  const g = $("#grid");
  for (let i = i0; i < i1; i++) {
    if (nodes.has(i)) continue;
    const node = pool.pop() || createTile(g);
    fill(node, S.list[i], i);
    nodes.set(i, node);
  }
}

function release(i, node) {
  nodes.delete(i);
  if (tileById.get(node._card?.id) === node) tileById.delete(node._card.id);
  node.style.display = "none";
  pool.push(node);
}

function createTile(parent) {
  const node = document.createElement("div");
  node.className = "tile";
  node.innerHTML =
    '<div class="art"><div class="ph"></div><img alt="" decoding="async" draggable="false"><span class="badge"></span><span class="ban"></span></div>' +
    '<div class="meta"><div class="name"></div><div class="sub"><span class="code"></span><span class="rar"></span><span class="dots"></span></div></div>' +
    '<div class="ctrs">' +
    '<div class="ctr"><button data-a="-1" tabindex="-1" title="Remove a copy">−</button><span class="v"></span><button data-a="1" tabindex="-1" title="Add a copy">+</button></div>' +
    "</div>";
  node._art = node.querySelector(".art");
  node._img = node.querySelector("img");
  node._ph = node.querySelector(".ph");
  node._badge = node.querySelector(".badge");
  node._ban = node.querySelector(".ban");
  node._name = node.querySelector(".name");
  node._code = node.querySelector(".code");
  node._rar = node.querySelector(".rar");
  node._dots = node.querySelector(".dots");
  node._vq = node.querySelector(".ctr .v");
  node._img.onload = () => { node._img.classList.add("ok"); node._ph.textContent = ""; };
  parent.append(node);
  return node;
}

function fill(node, card, i) {
  node._card = card;
  const row = Math.floor(i / grid.cols), col = i % grid.cols;
  node.style.transform = `translate(${col * (grid.tileW + GAP)}px, ${row * grid.rowH}px)`;
  if (node._w !== grid.tileW) {
    node.style.width = `${grid.tileW}px`;
    node.style.height = `${grid.imgH + INFO_H}px`;
    node._art.style.height = `${grid.imgH}px`;
    node._w = grid.tileW;
  }
  const src = thumbUrl(card);
  // Don't reload a tile that already shows this card (e.g. when its local copy arrives).
  if (node._src !== src && !(node._cardId === card.id && node._img.classList.contains("ok"))) {
    node._img.classList.remove("ok");
    node._ph.textContent = card.name;
    node._img.src = src;
    node._src = src;
    node._cardId = card.id;
  }
  node._name.textContent = card.name;
  node._name.title = card.name;
  node._code.textContent = `${card.set} #${card.num ?? "?"}`;
  node._rar.textContent = card.rarity || "";
  node._rar.style.color = rarityColor(card.rarity);
  node._dots.innerHTML = card.domains.map((d) => `<span class="dot" style="background:${domainColor(d)}"></span>`).join("");
  const bs = banState(card);
  node._ban.className = "ban" + (bs ? " " + bs : "");
  node._ban.textContent = bs === "banned" ? "BANNED" : bs === "soon" ? `BANNED ${banDate(card).replace(/ \d{4}$/, "").toUpperCase()}` : "";
  node._ban.title = banLabel(card);
  paintCounts(node, card);
  node.classList.toggle("sel", card === S.selected);
  node.style.display = "";
  tileById.set(card.id, node);
}

function paintCounts(node, card) {
  const n = total(card);
  node.classList.toggle("owned", n > 0);
  node._badge.textContent = n ? `×${n}` : "";
  node._vq.textContent = n;
  node._vq.classList.toggle("has", n > 0);
}

function bump(el) {
  el.classList.remove("bump");
  void el.offsetWidth; // restart animation
  el.classList.add("bump");
}

function scrollToCard(card) {
  const i = S.list.indexOf(card);
  if (i < 0) return;
  const sc = $("#scroller");
  const y = Math.floor(i / grid.cols) * grid.rowH + 4;
  if (y < sc.scrollTop) sc.scrollTop = y - 8;
  else if (y + grid.rowH > sc.scrollTop + sc.clientHeight) sc.scrollTop = y + grid.rowH - sc.clientHeight + 8;
}

// ---------------------------------------------------------------- selection & detail
function select(card, { scroll = true } = {}) {
  const prev = S.selected;
  S.selected = card;
  if (prev && tileById.get(prev.id)) tileById.get(prev.id).classList.remove("sel");
  if (card && tileById.get(card.id)) tileById.get(card.id).classList.add("sel");
  if (card && scroll) scrollToCard(card);
  if (prev !== card) showDetail(card);
}

function showDetail(c) {
  $("#detailEmpty").hidden = !!c;
  $("#detailBody").hidden = !c;
  if (!c) return;
  const art = $(".detail-art");
  art.classList.toggle("landscape", c.type === "Battlefield");
  art.style.backgroundImage = `url("${thumbUrl(c)}")`;
  const img = $("#dImg");
  img.classList.remove("ok");
  img.onload = () => img.classList.add("ok");
  img.src = largeUrl(c);

  $("#dName").textContent = c.name;
  const tags = [];
  if (c.ban) tags.push(`<span class="tag ban ${banState(c)}">${esc(banLabel(c))}</span>`);
  if (c.rarity) tags.push(`<span class="tag" style="color:${rarityColor(c.rarity)}">${esc(c.rarity)}</span>`);
  const kind = [c.supertype, c.type].filter(Boolean).join(" ");
  if (kind) tags.push(`<span class="tag">${esc(kind)}</span>`);
  for (const d of c.domains) tags.push(`<span class="tag"><span class="dot" style="background:${domainColor(d)}"></span>${esc(d)}</span>`);
  if (c.alt) tags.push('<span class="tag">Alt art</span>');
  if (c.sig) tags.push('<span class="tag">Signature</span>');
  if (c.over) tags.push('<span class="tag">Overnumbered</span>');
  $("#dTags").innerHTML = tags.join("");

  const stats = [["Energy", c.energy], ["Power", c.power], ["Might", c.might]].filter(([, v]) => v !== null && v !== undefined);
  $("#dStats").innerHTML = stats.map(([k, v]) => `<div><b>${v}</b><span>${k}</span></div>`).join("");
  $("#dStats").hidden = !stats.length;
  $("#dText").innerHTML = formatRules(c.text);
  $("#dFlavour").textContent = c.flavour || "";
  const set = S.sets.find((s) => s.id === c.set);
  const meta = [["Set", `${set ? set.name : c.set} · #${c.num ?? "?"}`], ["ID", c.id], ["Tags", c.tags.join(", ")], ["Artist", c.artist]]
    .filter(([, v]) => v);
  $("#dMeta").innerHTML = meta.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("");
  paintDetailCounts();
}

function paintDetailCounts() {
  const c = S.selected;
  if (!c) return;
  const el = $("#dQ");
  if (document.activeElement !== el || clamp(parseInt(el.value, 10)) !== c.q) el.value = c.q;
  window.renderStorage?.();
}

/** Sanitize the card's rules HTML and render :rb_*: icons and [Keywords]. */
function formatRules(text) {
  if (!text) return "";
  let html;
  if (/<[a-z][\s\S]*>/i.test(text)) {
    const allowed = new Set(["P", "BR", "B", "STRONG", "I", "EM", "UL", "OL", "LI"]);
    const doc = new DOMParser().parseFromString(text, "text/html");
    const walk = (node) => {
      for (const child of [...node.childNodes]) {
        if (child.nodeType === 1) {
          walk(child);
          if (!allowed.has(child.tagName)) child.replaceWith(...child.childNodes);
          else [...child.attributes].forEach((a) => child.removeAttribute(a.name));
        } else if (child.nodeType !== 3) child.remove();
      }
    };
    walk(doc.body);
    html = doc.body.innerHTML;
  } else {
    html = esc(text).replace(/\n/g, "<br>");
  }
  return html
    .replace(/:rb_energy_(\d+):/g, '<span class="tok" title="Energy">$1</span>')
    .replace(/:rb_rune_(\w+):/g, (_, r) => {
      const name = r.charAt(0).toUpperCase() + r.slice(1);
      const bg = r === "rainbow" ? "conic-gradient(var(--fury),var(--order),var(--calm),var(--mind),var(--chaos),var(--fury))" : domainColor(name);
      return `<span class="tok rune" title="${esc(name)} rune" style="background:${bg}"></span>`;
    })
    .replace(/:rb_might:/g, '<span class="tok" title="Might">⚔</span>')
    .replace(/:rb_exhaust:/g, '<span class="tok" title="Exhaust">↷</span>')
    .replace(/:rb_(\w+):/g, (_, n) => `<span class="tok">${esc(n.replace(/_/g, " "))}</span>`)
    .replace(/\[([A-Z][A-Za-z'\- ]*(?: \d+)?)\]/g, '<span class="kw">$1</span>');
}

// ---------------------------------------------------------------- input handling
function moveSelection(dx, dy) {
  if (!S.list.length) return;
  let i = S.list.indexOf(S.selected);
  if (i < 0) i = 0;
  else i = Math.max(0, Math.min(S.list.length - 1, i + dx + dy * grid.cols));
  select(S.list[i]);
}

function quickAdd() {
  const card = S.list[0];
  if (!card) return toast("No card matches the search.", "error");
  adjust(card, 1);
  select(card);
  toast(`${card.name}: ${card.q} ${card.q === 1 ? "copy" : "copies"}`, "ok", { label: "Undo", run: undo });
}

function wire() {
  const scroller = $("#scroller");
  scroller.addEventListener("scroll", () => { if (!rafPending) { rafPending = true; requestAnimationFrame(renderVisible); } }, { passive: true });
  new ResizeObserver(() => layout()).observe(scroller);

  // Tile clicks: pointerdown for zero-latency counters.
  $("#grid").addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const tile = e.target.closest(".tile");
    if (!tile) return;
    const btn = e.target.closest("button[data-a]");
    e.preventDefault();
    if (btn && adjust(tile._card, Number(btn.dataset.a))) bump(tile._vq);
    select(tile._card, { scroll: false });
  });

  // Search
  const q = $("#q");
  let t;
  q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { S.f.q = q.value; applyFilters(); }, 70); });
  q.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      clearTimeout(t);
      if (S.f.q !== q.value) { S.f.q = q.value; applyFilters(); }
      if (e.shiftKey || e.ctrlKey) return quickAdd();
      if (S.list[0]) { select(S.list[0]); q.blur(); }
    } else if (e.key === "Escape") {
      if (q.value) { q.value = ""; S.f.q = ""; applyFilters(); } else q.blur();
    } else if (e.key === "ArrowDown") {
      q.blur();
      if (!S.selected && S.list[0]) select(S.list[0]);
      e.preventDefault();
    }
  });

  // Global keys
  document.addEventListener("keydown", (e) => {
    const inField = e.target.matches("input[type=text], select, textarea");
    if (e.key === "Escape") {
      document.querySelectorAll(".overlay:not(#firstRun)").forEach((o) => (o.hidden = true));
      document.querySelectorAll(".menu-pop").forEach((m) => m.classList.remove("open"));
    }
    if (S.view !== "collection") return;  // collection shortcuts only on the Collection tab
    if ((e.key === "/" && !inField) || (e.key.toLowerCase() === "f" && e.ctrlKey)) {
      e.preventDefault(); q.focus(); q.select(); return;
    }
    if (e.key.toLowerCase() === "z" && e.ctrlKey && !inField) { e.preventDefault(); undo(); return; }
    if (inField || e.ctrlKey || e.altKey || e.metaKey) return;
    const c = S.selected;
    const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    if (arrows[e.key]) { e.preventDefault(); moveSelection(...arrows[e.key]); return; }
    if (!c) return;
    let handled = true;
    if (e.key === "+" || e.key === "=") adjust(c, 1);
    else if (e.key === "-" || e.key === "_") adjust(c, -1);
    else if (/^[0-9]$/.test(e.key)) setCount(c, Number(e.key));
    else handled = false;
    if (handled) {
      e.preventDefault();
      const node = tileById.get(c.id);
      if (node) bump(node._vq);
    }
  });

  // Sidebar controls
  document.querySelectorAll(".seg[data-filter]").forEach((seg) => {
    seg.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      const key = seg.dataset.filter;
      setFilter(key, S.f[key] === b.dataset.v && b.dataset.v ? "" : b.dataset.v);
    });
  });
  $("#sort").onchange = (e) => setFilter("sort", e.target.value);
  $("#size").oninput = (e) => {
    S.f.size = Number(e.target.value);
    const sel = S.selected;
    layout();
    if (sel) scrollToCard(sel);
    saveState();
  };
  $("#dim").onchange = (e) => { S.f.dim = e.target.checked; document.body.classList.toggle("dim", S.f.dim); saveState(); };
  const reset = () => { Object.assign(S.f, structuredClone(DEFAULTS), { size: S.f.size, dim: S.f.dim, q: "" }); q.value = ""; syncControls(); applyFilters(); };
  $("#reset").onclick = reset;
  $("#emptyReset").onclick = reset;

  // Detail counters
  document.querySelectorAll(".big-ctr").forEach((box) => {
    const input = box.querySelector("input");
    box.querySelectorAll("button").forEach((b) => b.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      if (S.selected) adjust(S.selected, Number(b.dataset.d));
    }));
    const commit = () => {
      const c = S.selected;
      if (!c) return;
      setCount(c, clamp(parseInt(input.value, 10)));
      input.value = c.q;
    };
    input.addEventListener("change", commit);
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { commit(); input.blur(); }
      else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        e.preventDefault();
        if (S.selected) adjust(S.selected, e.key === "ArrowUp" ? 1 : -1);
        input.value = S.selected?.q ?? 0;
      } else if (e.key === "Escape") { input.value = S.selected?.q ?? 0; input.blur(); }
    });
    input.addEventListener("focus", () => input.select());
  });

  // Toolbar / menu
  const menu = $("#menuPop");
  $("#menuBtn").onclick = (e) => { e.stopPropagation(); menu.classList.toggle("open"); };
  document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.classList.remove("open"); });
  document.querySelectorAll("[data-action]").forEach((b) => b.addEventListener("click", () => {
    menu.classList.remove("open");
    const a = b.dataset.action;
    if (a === "shortcuts") $("#shortcuts").hidden = false;
    else bridge[a]();
  }));
  document.querySelectorAll("[data-close]").forEach((b) => b.onclick = () => (b.closest(".overlay").hidden = true));
  $("#shortcuts").addEventListener("click", (e) => { if (e.target.id === "shortcuts") e.target.hidden = true; });
}

// ---------------------------------------------------------------- boot
loadState();
syncControls();
wire();
new QWebChannel(qt.webChannelTransport, (channel) => {
  bridge = channel.objects.bridge;
  bridge.status.connect((msg, kind) => toast(msg, kind));
  bridge.reloaded.connect(() => reload(false));
  window.initDecks?.();
  bridge.thumbsReady.connect((json, done, total) => {
    for (const [id, url] of JSON.parse(json)) { const c = S.byId.get(id); if (c) c.thumb = url; }
    const el = $("#imgProgress");
    el.hidden = !total || done >= total;
    el.textContent = `· saving card images for offline use ${done}/${total}`;
  });
  reload(true);
});

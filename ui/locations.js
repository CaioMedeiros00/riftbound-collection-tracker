"use strict";

/* Storage locations: binders, boxes, deck boxes…
 * A card's copies can be split across locations; copies with no location are "unsorted".
 * The total count (card.q) stays the source of truth; locations divide it up.
 */

const locName = (id) => (S.locations.find((l) => String(l.id) === String(id)) || {}).name || "?";

/** Set how many copies of `card` are at location `id`. Raises the total if needed. */
function setLocCount(card, id, qty) {
  id = String(id);
  qty = clamp(qty);
  const locs = card.locs || (card.locs = {});
  if ((locs[id] || 0) === qty) return;
  if (qty) locs[id] = qty; else delete locs[id];
  bridge.setLocationCount(card.id, Number(id), qty);
  const p = placed(card);
  if (p > card.q) setCount(card, p, { persist: false });  // Python raised the total too
  else document.dispatchEvent(new CustomEvent("collection-change", { detail: card }));
  window.onCollectionChange?.(card);
  if (S.selected === card) renderStorage();
}

/** "+" at a location: move an unsorted copy there, or add a new copy if none are unsorted. */
const locPlus = (card, id) => setLocCount(card, id, ((card.locs || {})[id] || 0) + 1);
/** "−" at a location: the copy goes back to unsorted (it isn't removed from the collection). */
const locMinus = (card, id) => setLocCount(card, id, ((card.locs || {})[id] || 0) - 1);

/** Store all unsorted copies at a location (or one new copy if everything is already stored). */
function storeAll(card, id) {
  const n = unsorted(card) || 1;
  setLocCount(card, id, ((card.locs || {})[id] || 0) + n);
  toast(`${card.name}: ${n} ${n === 1 ? "copy" : "copies"} → ${locName(id)}`, "ok");
}

function addLocation(then) {
  const name = prompt("Name of the new location (e.g. Binder 1, Red deck box, Trade binder):");
  if (!name || !name.trim()) return;
  bridge.addLocation(name, (id) => {
    if (id < 0) return;
    if (!S.locations.some((l) => l.id === id)) S.locations.push({ id, name: name.trim().replace(/[;=]/g, " ").replace(/\s+/g, " ").slice(0, 40) });
    renderLocList();
    renderStorage();
    then?.(id);
  });
}

function renameLocation(loc) {
  const name = prompt("Rename location", loc.name);
  if (!name || !name.trim() || name.trim() === loc.name) return;
  bridge.renameLocation(loc.id, name, (saved) => {
    if (!saved) return;
    loc.name = saved;
    renderLocList();
    renderStorage();
    window.onCollectionChange?.();
  });
}

function deleteLocation(loc) {
  const copies = S.cards.reduce((n, c) => n + ((c.locs || {})[loc.id] || 0), 0);
  const msg = copies
    ? `Delete “${loc.name}”? The ${copies} ${copies === 1 ? "copy" : "copies"} stored there stay in your collection, just without a location.`
    : `Delete “${loc.name}”?`;
  if (!confirm(msg)) return;
  bridge.deleteLocation(loc.id);
  for (const c of S.cards) if (c.locs) delete c.locs[loc.id];
  S.locations = S.locations.filter((l) => l !== loc);
  if (String(S.f.loc) === String(loc.id)) { S.f.loc = ""; applyFilters(); }
  renderLocList();
  renderStorage();
  window.onCollectionChange?.();
  toast(`Deleted “${loc.name}”.`);
}

// ---------------------------------------------------------------- sidebar list
function renderLocList() {
  const box = $("#locList");
  if (!box) return;
  const copies = {};
  let none = 0;
  for (const c of S.cards) {
    if (!c.q) continue;
    for (const [id, n] of Object.entries(c.locs || {})) copies[id] = (copies[id] || 0) + n;
    none += unsorted(c);
  }
  if (S.f.loc && S.f.loc !== "none" && !S.locations.some((l) => String(l.id) === String(S.f.loc))) S.f.loc = "";
  box.innerHTML = "";
  const item = (key, name, count, loc) => {
    const b = document.createElement("div");
    b.className = "loc-item" + (String(S.f.loc) === String(key) ? " active" : "") + (loc ? "" : " none");
    b.innerHTML = `<div class="row"><span class="name">${esc(name)}</span><span class="count">${count} ${count === 1 ? "copy" : "copies"}</span>` +
      (loc ? '<span class="loc-actions"><button data-a="rename" title="Rename">✎</button><button data-a="delete" title="Delete">×</button></span>' : "") +
      "</div>";
    b.onclick = (e) => {
      const a = e.target.closest("button")?.dataset.a;
      if (a === "rename") return renameLocation(loc);
      if (a === "delete") return deleteLocation(loc);
      setFilter("loc", String(S.f.loc) === String(key) ? "" : String(key));
      renderLocList();
    };
    box.append(b);
  };
  for (const l of S.locations) item(l.id, l.name, copies[l.id] || 0, l);
  if (S.locations.length || none) item("none", "No location", none, null);
  if (!S.locations.length) {
    const p = document.createElement("p");
    p.className = "muted small loc-hint";
    p.textContent = "Add your binders and boxes, then pick where each card lives from its detail panel.";
    box.append(p);
  }
}

// ---------------------------------------------------------------- detail panel
function renderStorage() {
  const c = S.selected;
  const box = $("#dStorage");
  if (!c || !box) return;
  const rows = $("#dLocRows");
  const entries = Object.entries(c.locs || {}).filter(([, n]) => n > 0)
    .sort((a, b) => a[0] - b[0]);
  const loose = unsorted(c);
  rows.innerHTML =
    entries.map(([id, n]) =>
      `<div class="loc-row"><span class="pin"></span><span class="lname">${esc(locName(id))}</span>` +
      `<button data-loc="${id}" data-d="-1" title="Take a copy out (it stays in your collection)">−</button>` +
      `<span class="v">${n}</span>` +
      `<button data-loc="${id}" data-d="1" title="${loose ? "Move an unsorted copy here" : "Add a new copy here"}">+</button></div>`).join("") +
    (loose ? `<div class="loc-row loose"><span class="pin hollow"></span><span class="lname">No location</span><span class="v">${loose}</span></div>` : "") +
    (!entries.length && !loose ? '<div class="loc-empty">You don\'t own this card yet.</div>' : "");
  rows.querySelectorAll("button[data-loc]").forEach((b) => b.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    (+b.dataset.d > 0 ? locPlus : locMinus)(c, b.dataset.loc);
  }));

  const sel = $("#dLocAdd");
  const label = loose > 1 ? `Store ${loose} copies in…` : loose === 1 ? "Store it in…" : c.q ? "Add a copy to…" : "Add a copy to…";
  sel.innerHTML = `<option value="">${label}</option>` +
    S.locations.map((l) => `<option value="${l.id}">${esc(l.name)}${(c.locs || {})[l.id] ? ` (has ${c.locs[l.id]})` : ""}</option>`).join("") +
    '<option value="__new">+ New location…</option>';
  sel.value = "";
}

function wireLocations() {
  $("#addLoc").onclick = () => addLocation();
  $("#dLocAdd").onchange = (e) => {
    const v = e.target.value;
    e.target.value = "";
    const c = S.selected;
    if (!v || !c) return;
    if (v === "__new") addLocation((id) => storeAll(c, id));
    else storeAll(c, v);
  };
  document.addEventListener("cards-loaded", () => { renderLocList(); renderStorage(); });
  let pending = false;
  document.addEventListener("collection-change", () => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; renderLocList(); });
  });
}

wireLocations();
window.renderStorage = renderStorage;
window.Locations = { setLocCount, locPlus, locMinus, storeAll, renderLocList };

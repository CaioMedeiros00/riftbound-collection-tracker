"use strict";

/* Deck checker: paste a decklist, compare it with the collection, show / export what's missing.
 *
 * Accepted input (can be mixed):
 *   "3 Seal of Unity", "3x Seal of Unity", "Seal of Unity x3", "x3 Seal of Unity"
 *   section headers ("Legend:", "Champion:", "Main deck:", "Runes:", "Sideboard:" …)
 *   card codes, alone or next to names: "OGN-265", "OGN-265/298", "3 Viktor, Leader (OGN-265)"
 *   Tabletop Simulator lists ("OGN-265-1 OGN-246-1 …", one token per copy)
 *   Pixelborn deck codes (base64 of "OGN-265-1$OGN-246-1$…")
 *
 * Every printing of a card counts toward the deck (an alt-art copy is still that card).
 */

const D = {
  decks: [],
  current: null,      // deck object being shown
  editing: null,      // deck object being edited (null id = new)
  groups: new Map(),  // normalized base name -> { key, name, cards: [], base }
  codes: new Map(),   // "OGN-265" -> group
  analysis: null,
};

const VARIANT_RE = /\s*\((alternate art|overnumbered|signature|metal|starter|ultimate|launch exclusive|gg ez|showcase|foil|promo)\)\s*$/i;
const HEADER_RE = /^(legends?|chosen champion|champions?|main ?deck|main|deck|battlefields?|runes?|rune deck|side ?board|side ?deck|units?|spells?|gears?|signatures?|signature (?:spells?|units?|gear)|tokens?)\s*(?:\(\d+\))?\s*:?$/i;
const CODE_IN_TEXT_RE = /\b([A-Z]{2,4})-(\d{1,3}[a-z]?\*?|[RT]\d{2}a?|SP\d)(?:\/\d+)?\b/i;
const CODE_TOKEN_RE = /^([A-Z]{2,4})-(\d{1,3}[a-z]?\*?|[RT]\d{2}a?|SP\d)(?:-\d+)?(?:\/\d+)?$/i;

const norm = (s) => String(s || "")
  .normalize("NFD").replace(/[̀-ͯ]/g, "")
  .toLowerCase().replace(VARIANT_RE, "")
  .replace(/['’`]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
const baseName = (name) => name.replace(VARIANT_RE, "").trim();
const prettyName = (name) => name.replace(" - ", ", ");   // "Viktor - Leader" -> "Viktor, Leader" (how decklists write it)

function normCode(set, num) {
  num = String(num).toUpperCase();
  const m = num.match(/^(\d{1,3})([A-Z]?)(\*?)$/);
  if (m) num = m[1].padStart(3, "0") + m[2] + m[3];
  return `${set.toUpperCase()}-${num}`;
}
const codeOfId = (id) => { const p = id.split("-"); return normCode(p[0], p[1]); };

// ---------------------------------------------------------------- index
window.onCardsLoaded = () => {
  D.groups = new Map();
  D.codes = new Map();
  const special = (c) => (c.alt || c.sig || c.over || VARIANT_RE.test(c.name)) ? 1 : 0;
  for (const c of S.cards) {
    const name = baseName(c.name);
    const key = norm(name);
    let g = D.groups.get(key);
    if (!g) D.groups.set(key, (g = { key, name, cards: [], base: null }));
    g.cards.push(c);
    if (!g.base || special(c) < special(g.base) || (special(c) === special(g.base) && c.idx < g.base.idx)) g.base = c;
    D.codes.set(codeOfId(c.id), g);
  }
  if (S.view === "decks") renderDecks();
};

const owned = (g) => g.cards.reduce((n, c) => n + c.q, 0);

// ---------------------------------------------------------------- parsing
function sectionName(raw) {
  const s = raw.toLowerCase().replace(/\s+/g, " ").trim();
  if (/^legends?$/.test(s)) return "Legend";
  if (/champion/.test(s)) return "Champion";
  if (/^battlefields?$/.test(s)) return "Battlefield";
  if (/^runes?|rune deck/.test(s)) return "Runes";
  if (/^side ?(board|deck)$/.test(s)) return "Sideboard";
  if (/^(main ?deck|main|deck|units?|spells?|gears?|signature.*|tokens?)$/.test(s)) return "Main deck";
  return raw.replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function parseDeck(text) {
  text = String(text || "").trim();
  // Pixelborn code: one base64 blob that decodes to "OGN-265-1$OGN-246-1$…"
  if (text && !/\s/.test(text) && /^[A-Za-z0-9+/=_-]{16,}$/.test(text)) {
    try {
      const decoded = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
      if (/[A-Z]{2,4}-\w+/.test(decoded)) text = decoded.split("$").join(" ");
    } catch { /* not base64 - treat as text */ }
  }
  const entries = [];
  let section = "Main deck";
  for (const raw of text.split(/\r?\n/)) {
    let line = raw.replace(/\t/g, " ").trim();
    if (!line || line.startsWith("//") || line.startsWith("#")) continue;
    if (/^(total|cards|card count|count)\b[^a-z]*\d+\s*(cards?)?$/i.test(line)) continue;  // "Total: 40"

    const header = line.match(HEADER_RE) || (/^[A-Za-z][A-Za-z ]{1,28}:$/.test(line) && [line, line.slice(0, -1)]);
    if (header) { section = sectionName(header[1]); continue; }

    // A line made only of card codes (Tabletop Simulator style: one token per copy)
    const tokens = line.split(/[\s,;$]+/).filter(Boolean);
    if (tokens.length && tokens.every((t) => CODE_TOKEN_RE.test(t))) {
      for (const t of tokens) {
        const m = t.match(CODE_TOKEN_RE);
        entries.push({ qty: 1, code: normCode(m[1], m[2]), name: null, section, line: t });
      }
      continue;
    }

    let qty = 1, name = line, m;
    if ((m = line.match(/^(\d+)\s*[x×]?\s+(.+)$/i))) { qty = +m[1]; name = m[2]; }
    else if ((m = line.match(/^[x×]\s*(\d+)\s+(.+)$/i))) { qty = +m[1]; name = m[2]; }
    else if ((m = line.match(/^(.+?)\s+[x×]\s*(\d+)$/i))) { name = m[1]; qty = +m[2]; }
    else if ((m = line.match(/^(.+?)\s+\((\d+)\)$/))) { name = m[1]; qty = +m[2]; }

    let code = null;
    const cm = name.match(CODE_IN_TEXT_RE);
    if (cm) {
      code = normCode(cm[1], cm[2]);
      name = name.replace(cm[0], "").replace(/[()[\]{}]/g, " ").replace(/\s+[-|·]\s*$/, "").replace(/^\s*[-|·]\s+/, "").trim();
    }
    if (qty > 0) entries.push({ qty, code, name: name || null, section, line });
  }
  return entries;
}

function findGroup(entry, fixes) {
  if (entry.code && D.codes.has(entry.code)) return D.codes.get(entry.code);
  if (!entry.name) return null;
  const k = norm(entry.name);
  if (D.groups.has(k)) return D.groups.get(k);
  if (fixes[k] && D.groups.has(fixes[k])) return D.groups.get(fixes[k]);
  // "Viktor" when only one card is named "Viktor - …", or a name without punctuation differences
  const starts = [...D.groups.values()].filter((g) => g.key.startsWith(k + " "));
  if (starts.length === 1) return starts[0];
  return null;
}

function bigrams(s) {
  const out = new Map();
  for (let i = 0; i < s.length - 1; i++) { const b = s.slice(i, i + 2); out.set(b, (out.get(b) || 0) + 1); }
  return out;
}
function similarity(a, b) {
  const A = bigrams(a), B = bigrams(b);
  let inter = 0, total = 0;
  for (const [k, n] of A) { inter += Math.min(n, B.get(k) || 0); total += n; }
  for (const n of B.values()) total += n;
  return total ? (2 * inter) / total : 0;
}
function suggest(name) {
  const k = norm(name);
  return [...D.groups.values()]
    .map((g) => ({ g, s: similarity(k, g.key) + (g.key.includes(k) || k.includes(g.key) ? 0.25 : 0) }))
    .filter((x) => x.s > 0.35).sort((a, b) => b.s - a.s).slice(0, 3).map((x) => x.g);
}

function analyze(deck) {
  const rows = new Map();
  const unknown = new Map();
  for (const e of parseDeck(deck.list)) {
    const g = findGroup(e, deck.fixes || {});
    if (!g) {
      const label = e.name || e.code;
      const u = unknown.get(label) || { label, qty: 0, key: norm(label) };
      u.qty += e.qty;
      unknown.set(label, u);
      continue;
    }
    const r = rows.get(g.key) || { g, need: 0, sections: new Set() };
    r.need += e.qty;
    r.sections.add(e.section);
    rows.set(g.key, r);
  }
  const typeRank = (t) => { const i = TYPE_ORDER.indexOf(t); return i < 0 ? 99 : i; };
  const list = [...rows.values()].map((r) => {
    const have = owned(r.g);
    return { ...r, have, missing: Math.max(0, r.need - have) };
  }).sort((a, b) => typeRank(a.g.base.type) - typeRank(b.g.base.type) || a.g.name.localeCompare(b.g.name));
  const total = list.reduce((n, r) => n + r.need, 0);
  const missing = list.reduce((n, r) => n + r.missing, 0);
  return {
    rows: list, unknown: [...unknown.values()], total, missing,
    have: total - missing, missingUnique: list.filter((r) => r.missing).length,
  };
}

// ---------------------------------------------------------------- persistence
function loadDecks(selectId) {
  bridge.getDecks((json) => {
    D.decks = JSON.parse(json);
    if (selectId !== undefined) D.current = D.decks.find((d) => d.id === selectId) || null;
    else if (D.current) D.current = D.decks.find((d) => d.id === D.current.id) || null;
    renderDecks();
  });
}

function saveDeck(deck, then) {
  bridge.saveDeck(JSON.stringify({ id: deck.id || null, name: deck.name, list: deck.list, fixes: deck.fixes || {} }),
    (id) => { deck.id = id; loadDecks(id); then?.(id); });
}

// ---------------------------------------------------------------- rendering
function showView(view) {
  S.view = view;
  document.body.classList.toggle("view-decks", view === "decks");
  $("#viewCollection").hidden = view !== "collection";
  $("#viewDecks").hidden = view !== "decks";
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.view === view));
  if (view === "decks") { loadDecks(); }
  else requestAnimationFrame(() => layout());
}

function renderDecks() {
  renderDeckList();
  const showEditor = !!D.editing;
  $("#deckEditor").hidden = !showEditor;
  $("#deckResult").hidden = showEditor || !D.current;
  $("#deckEmpty").hidden = showEditor || !!D.current;
  if (!showEditor && D.current) renderResult();
}

function renderDeckList() {
  const box = $("#deckList");
  box.innerHTML = "";
  if (!D.decks.length) {
    box.innerHTML = '<p class="muted small">No saved decks yet.</p>';
    return;
  }
  for (const deck of D.decks) {
    const a = D.groups.size ? analyze(deck) : null;
    const pct = a && a.total ? (a.have / a.total) * 100 : 0;
    const b = document.createElement("button");
    b.className = "deck-item" + (D.current?.id === deck.id && !D.editing ? " active" : "") + (a && a.total && !a.missing ? " complete" : "");
    b.innerHTML =
      `<div class="row"><span class="name">${esc(deck.name)}</span><span class="count">${a ? `${a.have}/${a.total}` : ""}</span></div>` +
      `<div class="sub">${a ? (a.missing ? `need ${a.missing} card${a.missing === 1 ? "" : "s"}` : "complete") : ""}</div>` +
      `<div class="bar"><i style="width:${pct}%"></i></div>`;
    b.onclick = () => { D.editing = null; D.current = deck; renderDecks(); $("#deckMain").scrollTop = 0; };
    box.append(b);
  }
}

function renderResult() {
  const deck = D.current;
  const a = (D.analysis = analyze(deck));
  $("#dkName").textContent = deck.name;
  const pct = a.total ? (a.have / a.total) * 100 : 0;
  $("#dkSummary").innerHTML = a.total
    ? (a.missing
      ? `You have <b>${a.have}</b> of <b>${a.total}</b> cards · still need <b class="need">${a.missing}</b> card${a.missing === 1 ? "" : "s"} (${a.missingUnique} different)`
      : `You have all <b>${a.total}</b> cards`)
    : "No cards recognised in this list yet.";
  $("#dkBar").style.width = `${pct}%`;
  $("#dkBar").parentElement.classList.toggle("complete", a.total > 0 && !a.missing);
  for (const id of ["#dkSaveImg", "#dkCopyImg", "#dkCopyText"]) $(id).disabled = !a.missing;

  // Unrecognised lines with suggestions
  const unk = $("#dkUnknown");
  unk.hidden = !a.unknown.length;
  unk.innerHTML = a.unknown.length
    ? `<h3>Couldn't match ${a.unknown.length} line${a.unknown.length === 1 ? "" : "s"}</h3>` +
      a.unknown.map((u, i) => {
        const sug = suggest(u.label);
        return `<div class="unknown-row"><span class="label">${u.qty} × “${esc(u.label)}”</span>` +
          (sug.length ? `<span class="muted">did you mean</span>` + sug.map((g) =>
            `<button class="chip" data-fix="${i}" data-group="${esc(g.key)}">${esc(prettyName(g.name))}</button>`).join("")
            : '<span class="muted">no similar card found - it may be from a set that isn\'t tracked</span>') +
          "</div>";
      }).join("")
    : "";
  unk.querySelectorAll("[data-fix]").forEach((b) => b.onclick = () => {
    const u = a.unknown[+b.dataset.fix];
    deck.fixes = { ...(deck.fixes || {}), [u.key]: b.dataset.group };
    saveDeck(deck);
    renderResult();
  });

  // Banned (or soon-to-be-banned) cards in the list
  const banned = a.rows.filter((r) => banState(r.g.base));
  const bx = $("#dkBans");
  bx.hidden = !banned.length;
  bx.innerHTML = banned.length
    ? `<h3>${banned.length} card${banned.length === 1 ? " in this deck is" : "s in this deck are"} on the ban list</h3>` +
      banned.map((r) => `<div class="unknown-row"><span class="label">${r.need} × ${esc(prettyName(r.g.name))}</span>` +
        `<span class="muted">${esc(banLabel(r.g.base))}</span></div>`).join("")
    : "";

  const need = a.rows.filter((r) => r.missing);
  const have = a.rows.filter((r) => !r.missing);
  $("#needTitle").innerHTML = `Still need <span class="pill need">${a.missing}</span>`;
  $("#needTitle").hidden = !need.length;
  $("#allDone").hidden = !!need.length || !a.total;
  $("#haveTitle").innerHTML = `Already have <span class="pill">${have.reduce((n, r) => n + r.need, 0)}</span>`;
  $("#haveTitle").hidden = !have.length;
  fillGrid($("#needGrid"), need, true);
  fillGrid($("#haveGrid"), have, false);
}

function fillGrid(box, rows, isNeed) {
  box.innerHTML = "";
  for (const r of rows) {
    const g = r.g;
    const el = document.createElement("div");
    el.className = "dtile" + (isNeed ? " need" : " ok");
    el.title = `${g.name}\nIn deck: ${[...r.sections].join(", ")}`;
    el.innerHTML =
      `<div class="art${g.base.type === "Battlefield" ? " landscape" : ""}"><img src="${esc(thumbUrl(g.base))}" alt="" loading="lazy">` +
      (isNeed ? `<span class="need-badge">×${r.missing}</span>` : '<span class="ok-badge">✓</span>') +
      (banState(g.base) ? `<span class="ban-flag ${banState(g.base)}" title="${esc(banLabel(g.base))}">BANNED</span>` : "") + "</div>" +
      `<div class="dname">${esc(prettyName(g.name))}</div>` +
      `<div class="dsub">have <b>${r.have}</b> of ${r.need}${r.sections.size === 1 && !r.sections.has("Main deck") ? ` · ${esc([...r.sections][0])}` : ""}</div>` +
      (r.have ? `<div class="dloc" title="Where your copies are">${esc(whereStored(g))}</div>` : "") +
      `<div class="ctr"><button data-d="-1" title="Remove a copy from your collection"${r.have ? "" : " disabled"}>−</button>` +
      `<span class="v${r.have ? " has" : ""}">${r.have}</span><button data-d="1" title="Add a copy to your collection">+</button></div>`;
    el.querySelector("img").onload = (e) => e.target.classList.add("ok");
    el.querySelectorAll("button[data-d]").forEach((b) => b.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      const d = +b.dataset.d;
      // Add to the base printing; remove from whichever printing you own.
      const target = d > 0 ? g.base : (g.base.q ? g.base : g.cards.find((c) => c.q > 0));
      if (target) adjust(target, d);
    }));
    box.append(el);
  }
}

/** "Binder 1 ×2 · Red box ×1 · 1 unsorted" across every printing of the card. */
function whereStored(g) {
  const per = new Map();
  let loose = 0;
  for (const c of g.cards) {
    for (const [id, n] of Object.entries(c.locs || {})) per.set(id, (per.get(id) || 0) + n);
    loose += unsorted(c);
  }
  const parts = [...per.entries()].sort((a, b) => a[0] - b[0]).map(([id, n]) => `${locName(id)} ×${n}`);
  if (loose) parts.push(per.size ? `${loose} unsorted` : "no location set");
  return parts.join(" · ");
}

// Live refresh when counts change (from here or the Collection tab).
let refreshPending = false;
window.onCollectionChange = () => {
  if (S.view !== "decks" || refreshPending) return;
  refreshPending = true;
  requestAnimationFrame(() => { refreshPending = false; renderDecks(); });
};

// ---------------------------------------------------------------- actions
function openEditor(deck) {
  D.editing = deck || { id: null, name: "", list: "", fixes: {} };
  $("#editorTitle").textContent = deck ? `Edit “${deck.name}”` : "New deck";
  $("#deckName").value = D.editing.name;
  $("#deckText").value = D.editing.list;
  renderDecks();
  $("#deckText").focus();
}

function checkDeck() {
  const list = $("#deckText").value.trim();
  if (!list) { toast("Paste a decklist first.", "error"); $("#deckText").focus(); return; }
  const deck = D.editing;
  deck.list = list;
  deck.name = $("#deckName").value.trim() || deck.name || guessName(list);
  const a = analyze(deck);
  if (!a.total && !a.unknown.length) { toast("That doesn't look like a decklist.", "error"); return; }
  D.editing = null;
  D.current = deck;
  saveDeck(deck);
  renderDecks();
  $("#deckMain").scrollTop = 0;
}

/** Name new decks after their legend/champion when the user doesn't give one. */
function guessName(list) {
  const legend = analyze({ list, fixes: {} }).rows.find((r) => r.g.base.type === "Legend");
  const n = D.decks.length + 1;
  return legend ? `${prettyName(legend.g.name)} deck` : `Deck ${n}`;
}

function imagePayload() {
  const a = D.analysis;
  return JSON.stringify({
    title: D.current.name,
    subtitle: `Still need ${a.missing} card${a.missing === 1 ? "" : "s"} (${a.missingUnique} different) · have ${a.have} of ${a.total}`,
    cards: a.rows.filter((r) => r.missing).map((r) => ({
      id: r.g.base.id, img: r.g.base.img, name: prettyName(r.g.name), missing: r.missing, need: r.need, have: r.have,
    })),
  });
}

function missingText() {
  const a = D.analysis;
  return `${D.current.name} - still need:\n` +
    a.rows.filter((r) => r.missing).map((r) => `${r.missing} ${prettyName(r.g.name)}`).join("\n");
}

window.initDecks = () => {
  document.querySelectorAll("#tabs button").forEach((b) => b.onclick = () => showView(b.dataset.view));
  $("#newDeck").onclick = () => openEditor(null);
  $("#emptyNewDeck").onclick = () => openEditor(null);
  $("#cancelEdit").onclick = () => { D.editing = null; renderDecks(); };
  $("#checkDeck").onclick = checkDeck;
  $("#deckText").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); checkDeck(); } });
  $("#pasteBtn").onclick = () => bridge.clipboardText((t) => {
    if (!t.trim()) return toast("The clipboard is empty.", "error");
    $("#deckText").value = t;
    $("#deckText").focus();
  });

  $("#dkSaveImg").onclick = () => bridge.deckImage(imagePayload(), "save");
  $("#dkCopyImg").onclick = () => bridge.deckImage(imagePayload(), "copy");
  $("#dkCopyText").onclick = () => bridge.copyText(missingText());

  const menu = $("#dkMenu");
  $("#dkMenuBtn").onclick = (e) => { e.stopPropagation(); menu.classList.toggle("open"); };
  document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.classList.remove("open"); });
  $("#dkEdit").onclick = () => { menu.classList.remove("open"); openEditor(D.current); };
  $("#dkRename").onclick = () => {
    menu.classList.remove("open");
    const name = prompt("Deck name", D.current.name);
    if (name && name.trim()) { D.current.name = name.trim(); saveDeck(D.current); renderDecks(); }
  };
  $("#dkAcquire").onclick = () => {
    menu.classList.remove("open");
    const a = D.analysis;
    if (!a.missing) return toast("Nothing missing - you already have every card.");
    if (!confirm(`Add the ${a.missing} missing card${a.missing === 1 ? "" : "s"} to your collection?`)) return;
    for (const r of a.rows) if (r.missing) setCount(r.g.base, r.g.base.q + r.missing);
    toast(`Added ${a.missing} card${a.missing === 1 ? "" : "s"} to your collection.`, "ok");
    renderDecks();
  };
  $("#dkDelete").onclick = () => {
    menu.classList.remove("open");
    if (!confirm(`Delete “${D.current.name}”? Your collection isn't affected.`)) return;
    bridge.deleteDeck(D.current.id);
    D.current = null;
    loadDecks();
    toast("Deck deleted.");
  };
};

// Exposed for tests / debugging
window.Decks = { D, parseDeck, analyze, showView, openEditor, checkDeck };

"use strict";
// QR chore sheet: the encoder in taskmate-qr.js draws every code in the
// browser, so it is checked here against matrices from an independent encoder
// (see fixtures/qr-known-good.json), cell for cell. Then the link a code
// holds, the printable sheet, and how the Child card, the Kiosk and the admin
// panel use them. A scan only points a chore out: nothing here completes one.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");

const { loadCard, render, WWW } = require("./harness.cjs");

function loadModule(file, window = {}) {
  vm.runInNewContext(fs.readFileSync(path.join(WWW, file), "utf8"), {
    window, console, URLSearchParams, queueMicrotask: () => {}, document: {},
  });
  return window;
}

const qr = loadModule("taskmate-qr.js").__taskmate_qr;
const KNOWN = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures/qr-known-good.json"), "utf8")).cases;
const SRC = fs.readFileSync(path.join(WWW, "taskmate-qr.js"), "utf8");

/** A matrix in the fixture's form: each row as a hex number, dark = 1. */
const hexRows = (code) => Array.from(code.modules, (row) =>
  BigInt(`0b${Array.from(row, (cell) => (cell ? 1 : 0)).join("")}`).toString(16).padStart(Math.ceil(code.size / 4), "0"));

// The modules run in their own realm; compare plain copies.
const plain = (value) => JSON.parse(JSON.stringify(value));

// ── The encoder ────────────────────────────────────────────────────────────

for (const known of KNOWN) {
  test(`matches the known-good matrix: ${known.name}`, () => {
    const code = qr.encode(known.text, known.mask == null ? {} : { mask: known.mask });
    assert.equal(code.version, known.version);
    assert.equal(code.size, known.size);
    if (known.mask != null) assert.equal(code.mask, known.mask);
    assert.deepEqual(hexRows(code), known.rows);
  });
}

test("the fixture covers every mask and the versions a link can need", () => {
  assert.deepEqual(KNOWN.filter((k) => k.mask != null).map((k) => k.mask), [0, 1, 2, 3, 4, 5, 6, 7]);
  const versions = new Set(KNOWN.map((k) => k.version));
  for (const v of [1, 2, 5, 7, 8, 10, 13]) assert.ok(versions.has(v), `version ${v}`);
  assert.ok(KNOWN.some((k) => k.text.length >= 200), "a 200-character address");
});

test("each version holds the byte count the standard gives for level M", () => {
  const capacities = [];
  for (let v = 1; v <= qr.MAX_VERSION; v++) capacities.push(qr.capacity(v));
  assert.deepEqual(capacities, [14, 26, 42, 62, 84, 106, 122, 152, 180, 213, 251, 287, 331]);
});

test("the smallest version that fits is used, and text that fits none is refused", () => {
  assert.equal(qr.encode("x".repeat(14)).version, 1);
  assert.equal(qr.encode("x".repeat(15)).version, 2);
  assert.equal(qr.encode("x".repeat(213)).version, 10);
  assert.equal(qr.encode("x".repeat(214)).version, 11);
  assert.equal(qr.encode("x".repeat(331)).version, 13);
  assert.equal(qr.encode("x".repeat(332)), null);
  // Bytes count, not characters: é is two.
  assert.equal(qr.encode("é".repeat(7)).version, 1);
  assert.equal(qr.encode("é".repeat(8)).version, 2);
});

test("text is encoded as UTF-8", () => {
  assert.deepEqual(Array.from(qr.utf8("aé日😀")), [0x61, 0xc3, 0xa9, 0xe6, 0x97, 0xa5, 0xf0, 0x9f, 0x98, 0x80]);
});

test("every code has its three finder patterns and the dark module", () => {
  const finder = ["1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111"];
  for (const text of ["a", "x".repeat(100), "x".repeat(331)]) {
    const { modules, size } = qr.encode(text);
    const block = (r0, c0) => finder.map((_, r) => Array.from(modules[r0 + r].slice(c0, c0 + 7), (v) => (v ? 1 : 0)).join(""));
    assert.deepEqual(block(0, 0), finder);
    assert.deepEqual(block(0, size - 7), finder);
    assert.deepEqual(block(size - 7, 0), finder);
    assert.equal(modules[size - 8][8], true);
  }
});

test("the best mask is the one with the lowest penalty", () => {
  const text = "https://example.invalid/lovelace/0?taskmate_chore=abc";
  const auto = qr.encode(text);
  const scores = [0, 1, 2, 3, 4, 5, 6, 7].map((mask) => qr.penalty(qr.encode(text, { mask }).modules));
  assert.equal(scores.indexOf(Math.min(...scores)), auto.mask);
});

test("the SVG has a quiet zone and one dark run per stretch of dark cells", () => {
  const code = qr.encode("a");
  const svg = qr.toSvg(code);
  assert.match(svg, /^<svg xmlns="http:\/\/www\.w3\.org\/2000\/svg" viewBox="0 0 29 29"/);
  assert.match(svg, /<rect width="29" height="29" fill="#fff"\/>/);
  // The top-left finder's first row: seven dark cells, four cells in from each edge.
  assert.ok(svg.includes('d="M4 4h7v1h-7z'));
  const dark = Array.from(code.modules, (row) => Array.from(row).filter(Boolean).length).reduce((a, b) => a + b, 0);
  const drawn = [...svg.matchAll(/h(\d+)v1/g)].reduce((sum, m) => sum + Number(m[1]), 0);
  assert.equal(drawn, dark);
  assert.equal(qr.toSvg(null), "");
});

test("the module calls no outside service", () => {
  const code = SRC.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
  assert.doesNotMatch(code, /fetch\(|XMLHttpRequest|import\(|<script|<img|<link/);
  // The only addresses in it are the SVG namespace and what the caller passes in.
  assert.deepEqual([...new Set(code.match(/https?:\/\/[^"'\s`\\]+/g))], ["http://www.w3.org/2000/svg"]);
});

// ── The link ───────────────────────────────────────────────────────────────

test("a chore link is the address, the page and the chore", () => {
  assert.deepEqual(plain(qr.choreLink("https://ha.example.invalid", "/dashboard-kids/chores", "abc123")),
    { url: "https://ha.example.invalid/dashboard-kids/chores?taskmate_chore=abc123" });
  // A trailing slash on the address and spaces round either are forgiven.
  assert.equal(qr.choreLink(" http://homeassistant.local:8123/ ", " /lovelace/0 ", "abc").url,
    "http://homeassistant.local:8123/lovelace/0?taskmate_chore=abc");
  // A page that already has a query keeps it.
  assert.equal(qr.choreLink("http://ha.invalid", "/wall/kiosk?kiosk", "abc").url,
    "http://ha.invalid/wall/kiosk?kiosk&taskmate_chore=abc");
});

test("a bad address or page is named, never guessed at", () => {
  for (const base of ["", "ha.example.invalid", "ftp://ha.invalid", "javascript:alert(1)", "https://ha.invalid/sub", "https://ha.invalid?x=1"]) {
    assert.deepEqual(plain(qr.choreLink(base, "/lovelace", "abc")), { error: "address" }, base);
  }
  for (const page of ["", "lovelace", "//evil.invalid/x", "/a b", "/a#b"]) {
    assert.deepEqual(plain(qr.choreLink("https://ha.invalid", page, "abc")), { error: "path" }, page);
  }
  assert.deepEqual(plain(qr.choreLink("https://ha.invalid", `/${"p".repeat(330)}`, "abc")), { error: "long" });
});

// ── The sheet ──────────────────────────────────────────────────────────────

const items = (n) => Array.from({ length: n }, (_, i) => ({
  name: `Chore ${i + 1}`, sub: "Scan when done · 5 Stars", url: `https://ha.invalid/kids?taskmate_chore=id${i}`,
}));

test("the sheet puts 6 or 12 codes on a page", () => {
  const six = qr.sheetHtml({ title: "Codes", perPage: 6, items: items(13) });
  assert.equal((six.match(/<section class="page">/g) || []).length, 3);
  assert.equal((six.match(/<div class="cell">/g) || []).length, 13);
  assert.match(six, /<body class="per-6">/);
  assert.match(six, /1 \/ 3/);
  const twelve = qr.sheetHtml({ title: "Codes", perPage: 12, items: items(13) });
  assert.equal((twelve.match(/<section class="page">/g) || []).length, 2);
  assert.match(twelve, /<body class="per-12">/);
  // Anything else falls back to 6.
  assert.match(qr.sheetHtml({ perPage: 7, items: items(1) }), /<body class="per-6">/);
});

test("the sheet is self-contained: inline codes, no scripts, nothing fetched", () => {
  const page = qr.sheetHtml({ title: "Codes", footer: "Tap Done", perPage: 6, items: items(2), lang: "de" });
  assert.match(page, /^<!DOCTYPE html>\n<html lang="de" dir="ltr">/);
  assert.equal((page.match(/<svg /g) || []).length, 2);
  assert.doesNotMatch(page, /<script|<img|<link|@import|url\(|src=/);
  assert.match(page, /<footer>Tap Done<\/footer>/);
  assert.match(page, /@page \{ size: A4 portrait;/);
});

test("chore names are escaped and an unencodable link is left out", () => {
  const page = qr.sheetHtml({
    title: "<Codes>", perPage: 6, dir: "rtl",
    items: [
      { name: '<img src=x onerror="alert(1)">', sub: "a & b", url: "https://ha.invalid/k?taskmate_chore=1" },
      { name: "Too long", url: `https://ha.invalid/${"p".repeat(400)}` },
    ],
  });
  assert.ok(page.includes("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;"));
  assert.ok(page.includes("a &amp; b"));
  assert.ok(page.includes("<h1>&lt;Codes&gt;</h1>"));
  assert.doesNotMatch(page, /Too long/);
  assert.match(page, /<html lang="en" dir="rtl">/);
});

// ── Opening a chore from a code ────────────────────────────────────────────

function scannedFor(search) {
  const window = { location: { search } };
  loadModule("taskmate-attr-resolver.js", window);
  return window.__taskmate_scanned_chore();
}

test("the scanned chore is read from the page address", () => {
  assert.equal(scannedFor("?taskmate_chore=0123456789abcdef"), "0123456789abcdef");
  assert.equal(scannedFor("?kiosk&taskmate_chore=abc"), "abc");
  assert.equal(scannedFor(""), "");
  assert.equal(scannedFor("?edit=1"), "");
  // Only something shaped like an id is accepted.
  assert.equal(scannedFor("?taskmate_chore=%3Cscript%3E"), "");
  assert.equal(scannedFor(`?taskmate_chore=${"a".repeat(65)}`), "");
});

const ENTITY = "sensor.taskmate_overview";
const CHILD = { id: "kid1", name: "Mia", chore_order: [] };

function childRow(scanned, design) {
  const ChildCard = loadCard("taskmate-child-card.js", {
    window: { __taskmate_badge_id: (b) => b.badge_id, ...(scanned === undefined ? {} : { __taskmate_scanned_chore: () => scanned }) },
  }).get("taskmate-child-card");
  const chores = [
    { id: "dish", name: "Dishwasher", points: 5, time_category: "anytime", assigned_to: [], due_days: [], schedule_mode: "specific_days" },
    { id: "bins", name: "Bins", points: 5, time_category: "anytime", assigned_to: [], due_days: [], schedule_mode: "specific_days" },
  ];
  const card = new ChildCard();
  card.config = { entity: ENTITY, child_id: "kid1", ...(design ? { card_design: design } : {}) };
  card.hass = { states: { [ENTITY]: { state: "ok", attributes: { children: [CHILD], chores, todays_completions: [], chore_availability: {} } } } };
  card._loading = {};
  card._optimisticCompletions = {};
  return { card, markup: render(card.render()).markup };
}

test("the Child card rings the scanned chore and only that one", () => {
  const { markup } = childRow("dish");
  assert.equal((markup.match(/tm-scanned/g) || []).length, 1);
  const at = markup.indexOf("tm-scanned");
  const next = markup.indexOf("Dishwasher", at);
  assert.ok(next > at && next < markup.indexOf("Bins", at), "the ring is on the scanned chore's row");
});

test("the designed Child card rings it too", () => {
  for (const design of ["playroom", "console", "cleanpro"]) {
    const { markup } = childRow("bins", design);
    assert.equal((markup.match(/tm-scanned/g) || []).length, 1, design);
  }
});

test("a page not opened from a code is drawn exactly as before", () => {
  const plain = childRow(undefined).markup;
  assert.doesNotMatch(plain, /tm-scanned/);
  assert.equal(childRow("").markup, plain);
  // A code for a chore that is not on this child's list changes nothing either.
  assert.doesNotMatch(childRow("someone-elses").markup, /tm-scanned/);
});

test("a scan completes nothing: the card only adds a class and scrolls", () => {
  const { card } = childRow("dish");
  const calls = [];
  card.hass.callService = (...args) => calls.push(args);
  card.hass.callWS = (...args) => calls.push(args);
  let scrolled = 0;
  card.renderRoot = { querySelector: (sel) => (sel === ".tm-scanned" ? { scrollIntoView: () => { scrolled += 1; } } : null) };
  card._revealScanned();
  card._revealScanned();
  assert.equal(scrolled, 1, "brought into view once");
  assert.deepEqual(calls, []);
});

test("the Kiosk rings the scanned chore on a child's screen", () => {
  const Kiosk = loadCard("taskmate-kiosk-card.js", { window: { __taskmate_scanned_chore: () => "dish" } }).get("taskmate-kiosk-card");
  assert.equal(Kiosk.prototype._scanned({ id: "dish" }), true);
  assert.equal(Kiosk.prototype._scanned({ id: "bins" }), false);
  const Plain = loadCard("taskmate-kiosk-card.js").get("taskmate-kiosk-card");
  assert.equal(Plain.prototype._scanned({ id: "dish" }), false);
  const src = fs.readFileSync(path.join(WWW, "taskmate-kiosk-card.js"), "utf8");
  assert.ok(src.includes('${this._scanned(chore) ? " tm-scanned" : ""}">'), "the row carries the ring's class");
});

test("the ring is still: no animation on the scanned row", () => {
  for (const file of ["taskmate-child-card.js", "taskmate-kiosk-card.js"]) {
    const src = fs.readFileSync(path.join(WWW, file), "utf8");
    const at = src.indexOf("tm-scanned {");
    assert.ok(at >= 0, file);
    assert.doesNotMatch(src.slice(at, src.indexOf("}", at)), /animation|transition/);
  }
});

// ── The admin panel ────────────────────────────────────────────────────────

function panel(state) {
  const P = loadCard("taskmate-panel.js", { window: { __taskmate_qr: qr } });
  const p = Object.create(P.get("taskmate-panel").prototype);
  p._state = { settings: { points_name: "Stars" }, chores: [], children: [], ...state };
  p._render = () => {};
  p._hass = { locale: { language: "en" } };
  return p;
}

const CHORES = [
  { id: "aaaa", name: "Feed the cat", points: 5 },
  { id: "bbbb", name: "Bins <out>", points: 10 },
  { id: "cccc", name: "Retired", points: 1, enabled: false },
];

test("the dialog lists enabled chores and says what stops it printing", () => {
  const p = panel({ chores: CHORES });
  p._dialog = { kind: "qr-sheet", data: { base: "https://ha.invalid", path: "/kids", per_page: 6, ids: ["aaaa", "bbbb"] } };
  const html = p._renderQrSheetDialog();
  assert.match(html, /data-act="qr-chore" data-id="aaaa"/);
  assert.ok(html.includes("Bins &lt;out&gt;"));
  assert.doesNotMatch(html, /Retired/);
  assert.ok(html.includes("https://ha.invalid/kids?taskmate_chore=aaaa"));
  assert.doesNotMatch(html, /data-act="qr-print" disabled/);

  p._dialog.data.path = "";
  assert.match(p._renderQrSheetDialog(), /data-act="qr-print" disabled/);
  assert.equal(p._qrProblem(p._dialog.data), "Enter the dashboard page, starting with /.");
  p._dialog.data.path = "/kids";
  p._dialog.data.base = "ha.invalid";
  assert.match(p._qrProblem(p._dialog.data), /http:\/\/ or https:\/\//);
  p._dialog.data.base = "https://ha.invalid";
  p._dialog.data.ids = [];
  assert.equal(p._qrProblem(p._dialog.data), "Pick at least one chore.");
});

test("picking chores keeps the list's order, and 6 or 12 are the only page sizes", () => {
  const p = panel({ chores: CHORES });
  p._dialog = { kind: "qr-sheet", data: { base: "https://ha.invalid", path: "/kids", per_page: 6, ids: [] } };
  const click = (act, id) => p._qrClick(act, { dataset: { id } });
  click("qr-chore", "bbbb");
  click("qr-chore", "aaaa");
  assert.deepEqual([...p._dialog.data.ids], ["aaaa", "bbbb"]);
  click("qr-chore", "aaaa");
  assert.deepEqual([...p._dialog.data.ids], ["bbbb"]);
  click("qr-all");
  assert.deepEqual([...p._dialog.data.ids], ["aaaa", "bbbb"]);
  click("qr-none");
  assert.deepEqual([...p._dialog.data.ids], []);
  click("qr-per", "12");
  assert.equal(p._dialog.data.per_page, 12);
  click("qr-per", "40");
  assert.equal(p._dialog.data.per_page, 6);
});

test("the panel builds the sheet in the browser and calls no service", () => {
  const src = fs.readFileSync(path.join(WWW, "taskmate-panel.js"), "utf8");
  const from = src.indexOf("  async _qrPrint() {");
  const body = src.slice(from, src.indexOf("\n  }\n", from));
  assert.doesNotMatch(body, /_callWS|callService|fetch\(/);
  assert.match(body, /qr\.sheetHtml\(/);
  // Loaded on demand, never as a Lovelace resource.
  assert.match(src, /import\(`\/taskmate\/taskmate-qr\.js\?v=\$\{PANEL_VERSION\}`\)/);
});

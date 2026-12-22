const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

// Handover notes: a chore that passes between children can carry one short
// note from the child who finished it to whoever has it next. The child card
// shows it on the next child's row and offers the box before completing; the
// kiosk and the panel show it. The note is another child's text, so it is
// only ever drawn as text.

// Timers never fire: a completion would otherwise hold the run open for the
// card's 30-second optimistic clean-up.
const quiet = { setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {} };
const { get } = loadCard("taskmate-child-card.js", { sandbox: quiet });
const ChildCard = get("taskmate-child-card");

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const NASTY = `<img src=x onerror="alert(1)">`;

function bins(extra = {}) {
  return {
    id: "bins",
    name: "Take the bins out",
    points: 10,
    time_category: "anytime",
    assigned_to: ["mia", "leo"],
    due_days: [],
    schedule_mode: "specific_days",
    assignment_mode: "first_come",
    requires_approval: false,
    handover: true,
    ...extra,
  };
}

function makeCard({ chore = bins(), design = "classic", preReader = false, childId = "leo", typed } = {}) {
  const card = new ChildCard();
  card.setConfig({ entity: ENTITY, child_id: childId, card_design: design, ...(preReader ? { pre_reader: true } : {}) });
  const calls = [];
  card.hass = {
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [
            { id: "mia", name: "Mia", chore_order: [] },
            { id: "leo", name: "Leo", chore_order: [] },
            { id: "sam", name: "Sam", chore_order: [] },
          ],
          chores: [chore],
          todays_completions: [],
          chore_availability: {},
          today_day_of_week: "wednesday",
          points_icon: "mdi:star",
        },
      },
    },
    callService: async (domain, service, data) => {
      calls.push({ domain, service, data });
    },
  };
  card._loading = {};
  card._optimisticCompletions = {};
  card._playSound = () => {};
  card._spawnConfetti = () => {};
  if (typed !== undefined) card.renderRoot = { querySelector: (sel) => (sel === "#tm-handover-note" ? { value: typed } : null) };
  return { card, calls, child: { id: childId, name: childId === "leo" ? "Leo" : "Mia" } };
}

// True when `needle` sits in the fixed part of a template rather than in a
// bound value: Lit escapes bound values, never the fixed parts.
function inStatic(tree, needle) {
  if (tree == null || typeof tree !== "object") return false;
  if (Array.isArray(tree)) return tree.some((item) => inStatic(item, needle));
  if (!tree.__tmTemplate) return false;
  return tree.strings.some((s) => s.includes(needle)) || tree.values.some((v) => inStatic(v, needle));
}

const fromMia = (note) => localize("child.handover_from", { name: "Mia", note });

for (const design of DESIGNS) {
  test(`handover: ${design} row shows the note the last child left`, () => {
    const { card } = makeCard({ design, chore: bins({ handover_note: { text: "Bin bag roll is empty", from: "mia" } }) });
    const { markup } = render(card.render());
    assert.ok(markup.includes(fromMia("Bin bag roll is empty")));
  });

  test(`handover: ${design} tap offers the note box instead of completing`, async () => {
    const { card, calls, child } = makeCard({ design });
    await card._handleComplete(bins(), child);
    assert.equal(calls.length, 0, "nothing is sent yet");
    assert.ok(card._handoverCapture, "the sheet is open");
    const { markup } = render(card.render());
    assert.match(markup, /id="tm-handover-note"/);
    assert.match(markup, /maxlength="140"/);
    assert.ok(markup.includes(localize("child.handover_label")));
  });
}

test("handover: the writer does not see their own note", () => {
  const { card } = makeCard({ childId: "mia", chore: bins({ handover_note: { text: "Bin bag roll is empty", from: "mia" } }) });
  assert.ok(!render(card.render()).markup.includes("Bin bag roll is empty"));
});

test("handover: a note from a child who is gone, or on a chore without the switch, is not shown", () => {
  const gone = makeCard({ chore: bins({ handover_note: { text: "Old note", from: "zed" } }) });
  assert.ok(!render(gone.card.render()).markup.includes("Old note"));
  const off = makeCard({ chore: bins({ handover: undefined, handover_note: { text: "Old note", from: "mia" } }) });
  assert.ok(!render(off.card.render()).markup.includes("Old note"));
});

test("handover: the note is only ever a bound value, never markup", () => {
  for (const design of DESIGNS) {
    const { card } = makeCard({ design, chore: bins({ handover_note: { text: NASTY, from: "mia" } }) });
    const tree = card.render();
    assert.ok(render(tree).markup.includes(NASTY), "the note is drawn");
    assert.ok(!inStatic(tree, "onerror"), "but not as part of the template");
  }
  const src = require("node:fs").readFileSync(require("node:path").join(__dirname, "../../custom_components/taskmate/www/taskmate-child-card.js"), "utf8");
  const start = src.indexOf("// ── Handover note");
  const block = src.slice(start, src.indexOf("// ── Quantity chores", start));
  assert.ok(block.length > 500);
  assert.doesNotMatch(block, /unsafeHTML|innerHTML/);
});

test("handover: an over-long note from the sensor is cut when shown", () => {
  const { card, child } = makeCard();
  const note = card._handoverNote(bins({ handover_note: { text: "x".repeat(400), from: "mia" } }), child);
  assert.equal(note.text.length, 140);
});

test("handover: the typed note travels on complete_chore, flattened and cut", async () => {
  const { card, calls, child } = makeCard({ typed: `  Green bin\nlid is cracked ${"y".repeat(300)}` });
  await card._handleComplete(bins(), child);
  await card._submitHandoverCapture();
  assert.equal(card._handoverCapture, null);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].service, "complete_chore");
  assert.equal(calls[0].data.chore_id, "bins");
  assert.equal(calls[0].data.handover_note.length, 140);
  assert.ok(calls[0].data.handover_note.startsWith("Green bin lid is cracked y"));
});

test("handover: finishing with the box empty sends no note", async () => {
  const { card, calls, child } = makeCard({ typed: "   " });
  await card._handleComplete(bins(), child);
  await card._submitHandoverCapture();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].service, "complete_chore");
  assert.ok(!("handover_note" in calls[0].data));
});

test("handover: cancel sends nothing", async () => {
  const { card, calls, child } = makeCard();
  await card._handleComplete(bins(), child);
  card._closeHandoverCapture();
  assert.equal(calls.length, 0);
  assert.equal(card._handoverCapture, null);
});

test("handover: a chore without the switch completes on the tap as before", async () => {
  const { card, calls, child } = makeCard({ chore: bins({ handover: undefined }) });
  await card._handleComplete(bins({ handover: undefined }), child);
  assert.equal(card._handoverCapture ?? null, null);
  assert.equal(calls.length, 1);
  assert.deepEqual(Object.keys(calls[0].data).sort(), ["child_id", "chore_id"]);
});

test("handover: a pre-reader card never asks, and shows the note under the tiles", async () => {
  const chore = bins({ handover_note: { text: "Bin bag roll is empty", from: "mia" } });
  const { card, calls, child } = makeCard({ preReader: true, chore });
  const { markup } = render(card.render());
  assert.match(markup, /pre-tile-handover/);
  assert.ok(markup.includes(fromMia("Bin bag roll is empty")));
  await card._handleComplete(chore, child);
  assert.equal(card._handoverCapture ?? null, null);
  assert.equal(calls.length, 1);
  assert.ok(!("handover_note" in calls[0].data));
});

test("handover: the box names the next child only on a plain rotation", async () => {
  const { card, child } = makeCard();
  assert.equal(card._handoverNextName(bins({ assignment_mode: "alternating" }), child), "Mia");
  assert.equal(card._handoverNextName(bins({ assignment_mode: "alternating", assigned_to: [] }), child), "Sam");
  assert.equal(card._handoverNextName(bins({ assignment_mode: "alternating", assigned_to: ["leo"] }), child), "");
  for (const mode of ["first_come", "random", "balanced"]) {
    assert.equal(card._handoverNextName(bins({ assignment_mode: mode }), child), "");
  }
  const rota = bins({ assignment_mode: "alternating" });
  await card._handleComplete(rota, child);
  assert.ok(render(card.render()).markup.includes(localize("child.handover_label_named", { name: "Mia" })));
});

// ── kiosk ─────────────────────────────────────────────────────────────────

test("handover: the kiosk row shows the note to the next child only", () => {
  const { get: kget } = loadCard("taskmate-kiosk-card.js", { sandbox: quiet });
  const Kiosk = kget("taskmate-kiosk-card");
  const card = new Kiosk();
  card.setConfig({ entity: ENTITY });
  card.hass = {
    locale: { language: "en" },
    states: { [ENTITY]: { state: "ok", attributes: { children: [{ id: "mia", name: "Mia" }, { id: "leo", name: "Leo" }] } } },
  };
  const row = { chore: bins({ handover_note: { text: NASTY, from: "mia" } }), state: "todo" };
  const tree = card._renderHandoverNote({ id: "leo" }, row);
  assert.ok(render(tree).markup.includes(fromMia(NASTY)));
  assert.ok(!inStatic(tree, "onerror"));
  assert.equal(card._renderHandoverNote({ id: "mia" }, row), "");
  assert.equal(card._renderHandoverNote({ id: "leo" }, { ...row, state: "done" }), "");
  assert.equal(card._renderHandoverNote({ id: "leo" }, { chore: bins(), state: "todo" }), "");
});

// ── admin panel ───────────────────────────────────────────────────────────

const { get: pget } = loadCard("taskmate-panel.js");
const Panel = pget("taskmate-panel");

function panel(state = {}) {
  const p = Object.create(Panel.prototype);
  p._t = (key, params = {}) => (params.name ? `${key}:${params.name}` : key);
  p._state = {
    children: [{ id: "mia", name: "Mia" }, { id: "leo", name: "Leo" }],
    chores: [{ id: "bins", name: "Take the bins out" }],
    ...state,
  };
  return p;
}

test("handover: the Activity page lists waiting notes, escaped, with a remove button", () => {
  const p = panel({ handover_notes: [{ chore_id: "bins", text: NASTY, from: "mia", at: "" }] });
  const markup = p._renderActivityTab();
  assert.match(markup, /panel\.handover_title/);
  assert.match(markup, /panel\.handover_from:Mia/);
  assert.ok(markup.includes("&lt;img src=x onerror="), "the note is escaped");
  assert.ok(!markup.includes(NASTY));
  assert.match(markup, /data-act="handover-remove" data-id="bins"/);
});

test("handover: with no notes the Activity page has no such section", () => {
  assert.doesNotMatch(panel()._renderActivityTab(), /handover/);
  assert.doesNotMatch(panel({ handover_notes: [] })._renderActivityTab(), /handover/);
});

test("handover: an activity row shows the note that completion carried, escaped", () => {
  const p = panel({
    completions: [{ id: "c1", chore_id: "bins", child_id: "mia", approved: true, completed_at: "2026-09-18T12:00:00Z",
      points_awarded: 10, handover_note: NASTY }],
  });
  const markup = p._renderActivityTab();
  assert.match(markup, /panel\.handover_left/);
  assert.ok(markup.includes("&lt;img src=x") && !markup.includes(NASTY));
});

test("handover: remove calls the parent service for that chore", async () => {
  const p = panel();
  const calls = [];
  p._callService = async (service, data) => { calls.push({ service, data }); return { ok: true }; };
  p._fetchState = async () => {};
  p._showToast = () => {};
  await p._doRemoveHandoverNote("bins");
  assert.equal(JSON.stringify(calls), JSON.stringify([{ service: "clear_handover_note", data: { chore_id: "bins" } }]));
});

test("handover: emoji count as one character each and are never halved", () => {
  const { card, child } = makeCard();
  const full = "🐱".repeat(139) + "X";
  assert.equal(card._handoverNote(bins({ handover_note: { text: full, from: "mia" } }), child).text, full);
  const over = card._handoverNote(bins({ handover_note: { text: "x" + "🐱".repeat(200), from: "mia" } }), child).text;
  assert.equal(over, "x" + "🐱".repeat(139));
});

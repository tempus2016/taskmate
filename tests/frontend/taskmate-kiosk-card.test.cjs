// Kiosk card (#930).
//
// A shared wall tablet: pick a face, optionally type a PIN (checked by the
// server), tick off your own chores, and the card returns to the picker after
// a spell without a tap. These pin down the flow, that the PIN is never
// checked or skipped on the client, that the linked-child rule is honoured
// rather than bypassed, that no parent action ever appears, and that it renders
// the same working controls under every design.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const plain = (value) => JSON.parse(JSON.stringify(value));

class CustomEvent {
  constructor(type, init = {}) {
    this.type = type;
    this.detail = init.detail;
  }
}

// Timers never fire on their own: the idle clock is driven by calling _tick().
const timers = [];
const sandbox = {
  CustomEvent,
  setTimeout: (fn, ms) => timers.push({ fn, ms }),
  clearTimeout: () => {},
  setInterval: () => 0,
  clearInterval: () => {},
};
const { get, window: cardWindow } = loadCard("taskmate-kiosk-card.js", { sandbox });
const KioskCard = get("taskmate-kiosk-card");
const KioskEditor = get("taskmate-kiosk-card-editor");

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const future = (s = 60) => new Date(Date.now() + s * 1000).toISOString();

function chore(id, extra = {}) {
  return { id, name: id[0].toUpperCase() + id.slice(1), points: 10, assigned_to: [], ...extra };
}

function makeCard({ config = {}, status, completions = [], chores, verify } = {}) {
  const card = new KioskCard();
  card.setConfig({ entity: ENTITY, ...config });
  card.calls = [];
  card.ws = [];
  const statusReply = status ?? {
    children: [
      { id: "malia", has_pin: true, can_act: true, due: ["dishes", "bins", "photo"] },
      { id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] },
      { id: "isla", has_pin: false, can_act: false, due: ["dishes"] },
    ],
  };
  card.hass = {
    locale: { language: "en" },
    callService: async (domain, service, data) => card.calls.push({ domain, service, data }),
    callWS: async (msg) => {
      card.ws.push(msg);
      if (msg.type === "taskmate/kiosk/status") return statusReply;
      if (msg.type === "taskmate/kiosk/verify_pin") return verify ? verify(msg) : { ok: msg.pin === "1234" };
      throw new Error(`unexpected ${msg.type}`);
    },
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [
            { id: "malia", name: "Malia", points: 340, current_streak: 5, level: 6, level_progress: 3, level_target: 5, chore_order: [] },
            { id: "vaiha", name: "Vaiha", points: 215, current_streak: 2, chore_order: [] },
            { id: "isla", name: "Isla", points: 90, chore_order: [] },
            { id: "guest", name: "Guest", points: 0, is_guest: true, chore_order: [] },
          ],
          chores: chores ?? [
            chore("dishes"),
            chore("bins", { requires_approval: false }),
            chore("photo", { require_photo: true }),
            chore("bed"),
          ],
          todays_completions: completions,
          rewards: [
            { id: "cinema", name: "Cinema trip", cost: 500, assigned_to: [], icon: "mdi:movie" },
            { id: "sweet", name: "Sweet", cost: 50, assigned_to: [] },
          ],
          points_icon: "mdi:star",
        },
      },
    },
  };
  return card;
}

async function ready(opts) {
  const card = makeCard(opts);
  await card._refreshStatus();
  return card;
}

const view = (card) => render(card.render());
const key = (r, d) => r.controls.find((c) => c.attrs.includes("km-key") && c.text === String(d));

// ── picker ────────────────────────────────────────────────────────────────

test("the picker shows every non-guest child by default", async () => {
  const { markup } = view(await ready());
  assert.deepEqual(plain(Array.from(markup.matchAll(/data-kid="([^"]+)"/g), (m) => m[1])), ["malia", "vaiha", "isla"]);
  assert.match(markup, new RegExp(localize("kiosk.who").replace("?", "\\?")));
});

test("configured children appear in the configured order, others hidden", async () => {
  const card = await ready({ config: { children: [{ child_id: "vaiha" }, { child_id: "malia", require_pin: false }] } });
  const ids = Array.from(view(card).markup.matchAll(/data-kid="([^"]+)"/g), (m) => m[1]);
  assert.deepEqual(plain(ids), ["vaiha", "malia"]);
});

test("faces stay inert until the server has said who has a PIN", () => {
  const card = makeCard();
  const face = view(card).control('data-kid="malia"');
  assert.equal(face.disabled, true);
  card._openKid(card._entry("malia"));
  assert.equal(card._screen, "picker");
});

test("a lock marks a child whose PIN is set and required", async () => {
  const { markup } = view(await ready());
  const malia = markup.slice(markup.indexOf('data-kid="malia"'), markup.indexOf('data-kid="vaiha"'));
  const vaiha = markup.slice(markup.indexOf('data-kid="vaiha"'));
  assert.match(malia, /km-lock/);
  assert.doesNotMatch(vaiha.slice(0, vaiha.indexOf("</button>")), /km-lock/);
});

test("picker progress counts done and waiting chores against today's list", async () => {
  const card = await ready({
    status: { children: [{ id: "malia", has_pin: false, can_act: true, due: ["bins"] }] },
    completions: [{ completion_id: "c1", chore_id: "dishes", child_id: "malia", approved: false, completed_at: new Date().toISOString() }],
  });
  assert.match(view(card).markup, new RegExp(localize("kiosk.progress", { done: 1, total: 2 })));
});

// ── PIN ───────────────────────────────────────────────────────────────────

test("a child with a PIN gets the pad; the server decides, then their chores show", async () => {
  const card = await ready();
  await view(card).control('data-kid="malia"').click();
  assert.equal(card._screen, "pin");
  for (const d of ["1", "2", "3"]) await key(view(card), d).click();
  assert.equal(card._screen, "pin");
  await key(view(card), 4).click();
  await new Promise((r) => setImmediate(r));
  const verify = card.ws.filter((m) => m.type === "taskmate/kiosk/verify_pin");
  assert.deepEqual(plain(verify), [{ type: "taskmate/kiosk/verify_pin", child_id: "malia", pin: "1234" }]);
  assert.equal(card._screen, "child");
});

test("a wrong PIN shakes, clears and says try again", async () => {
  const card = await ready();
  card._openKid(card._entry("malia"));
  for (const d of [9, 9, 9, 9]) card._pressDigit(d);
  await new Promise((r) => setImmediate(r));
  assert.equal(card._screen, "pin");
  assert.equal(card._pin, "");
  assert.match(view(card).markup, new RegExp(localize("kiosk.pin_wrong")));
});

test("a locked pad disables the keys and shows the wait", async () => {
  const card = await ready({ verify: () => ({ ok: false, locked_for: 30, attempts_left: 0 }) });
  card._openKid(card._entry("malia"));
  for (const d of [1, 1, 1, 1]) card._pressDigit(d);
  await new Promise((r) => setImmediate(r));
  const r = view(card);
  assert.match(r.markup, /Too many tries/);
  assert.equal(key(r, 5).disabled, true);
});

test("require_pin: false lets a child with a PIN straight in", async () => {
  const card = await ready({ config: { children: [{ child_id: "malia", require_pin: false }] } });
  card._openKid(card._entry("malia"));
  assert.equal(card._screen, "child");
  assert.deepEqual(card.ws.filter((m) => m.type !== "taskmate/kiosk/status"), []);
});

test("a child without a PIN goes straight in", async () => {
  const card = await ready();
  card._openKid(card._entry("vaiha"));
  assert.equal(card._screen, "child");
});

// ── linked-child rule ─────────────────────────────────────────────────────

test("a child this tablet may not act for gets an explanation, not buttons", async () => {
  const card = await ready();
  card._openKid(card._entry("isla"));
  assert.equal(card._screen, "blocked");
  const { markup, controls } = view(card);
  assert.match(markup, new RegExp(localize("kiosk.blocked_title", { name: "Isla" })));
  assert.equal(controls.some((c) => c.attrs.includes("km-done")), false);
});

// ── child view ────────────────────────────────────────────────────────────

async function childView(opts, kid = "vaiha") {
  const card = await ready(opts);
  card._openKid(card._entry(kid));
  if (card._screen === "pin") {
    card._screen = "child";
  }
  return card;
}

test("Done completes through the button entity when there is one", async () => {
  const card = await childView();
  card.hass.states["button.taskmate_vaiha_complete_dishes"] = { attributes: { child_id: "vaiha", chore_id: "dishes" } };
  // The attr-resolver helper isn't loaded in the harness; mirror its lookup.
  cardWindow.__taskmate_find_button = (hass, childId, _action, target) =>
    Object.keys(hass.states).find((id) => id.startsWith("button.taskmate_")
      && hass.states[id].attributes.child_id === childId && hass.states[id].attributes.chore_id === target) || null;
  try {
    await view(card).control("km-done").click();
  } finally {
    delete cardWindow.__taskmate_find_button;
  }
  assert.deepEqual(plain(card.calls), [{ domain: "button", service: "press", data: { entity_id: "button.taskmate_vaiha_complete_dishes" } }]);
});

test("Done falls back to complete_chore — never as_parent", async () => {
  const card = await childView();
  await view(card).control("km-done").click();
  assert.deepEqual(plain(card.calls), [{ domain: "taskmate", service: "complete_chore", data: { chore_id: "dishes", child_id: "vaiha" } }]);
});

test("photo chores are greyed out with no Done button", async () => {
  const card = await childView({}, "malia");
  const { markup, controls } = view(card);
  assert.match(markup, /km-row elsewhere/);
  assert.match(markup, new RegExp(localize("kiosk.do_on_phone")));
  assert.equal(controls.filter((c) => c.attrs.includes('class="km-done"')).length, 2, "dishes and bins only");
});

test("done and waiting chores show their state; approval chores say a grown-up checks", async () => {
  const now = new Date().toISOString();
  const card = await childView({
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] },
    completions: [
      { completion_id: "c1", chore_id: "bins", child_id: "vaiha", approved: true, completed_at: now },
      { completion_id: "c2", chore_id: "bed", child_id: "vaiha", approved: false, completed_at: now },
    ],
  });
  const { markup } = view(card);
  assert.match(markup, /km-row done/);
  assert.match(markup, /km-row wait/);
  assert.match(markup, new RegExp(localize("kiosk.waiting")));
  assert.match(markup, new RegExp(localize("kiosk.needs_check")));
});

test("a first-come chore is marked up for grabs", async () => {
  const card = await childView({
    chores: [chore("dishes"), chore("bins", { assignment_mode: "first_come", requires_approval: false })],
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes", "bins"] }] },
  });
  const { markup } = view(card);
  assert.equal((markup.match(/km-row todo grab/g) || []).length, 1, "only the first-come chore");
  assert.equal((markup.match(new RegExp(localize("kiosk.up_for_grabs"), "g")) || []).length, 1);
});

test("a first-come chore a sibling got first says who, and isn't counted", async () => {
  const now = new Date().toISOString();
  const card = await childView({
    chores: [
      chore("dishes"),
      chore("bins", { assignment_mode: "first_come", requires_approval: false }),
      chore("bed", { assignment_mode: "first_come" }),
      chore("lawn", { assignment_mode: "first_come", assigned_to: ["malia", "isla"] }),
      chore("car"),
    ],
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] },
    completions: [
      { completion_id: "c1", chore_id: "bins", child_id: "malia", approved: true, completed_at: now },
      { completion_id: "c2", chore_id: "bed", child_id: "__parent__", approved: true, completed_at: now },
      // Not in Vaiha's pool, and not first-come: neither shows.
      { completion_id: "c3", chore_id: "lawn", child_id: "malia", approved: true, completed_at: now },
      { completion_id: "c4", chore_id: "car", child_id: "malia", approved: true, completed_at: now },
    ],
  });
  const { markup } = view(card);
  assert.equal((markup.match(/km-row taken/g) || []).length, 2);
  assert.match(markup, new RegExp(localize("kiosk.taken_by", { name: "Malia" })));
  assert.match(markup, new RegExp(localize("kiosk.taken_by_grownup")));
  assert.doesNotMatch(markup, /Lawn|Car/);
  assert.doesNotMatch(markup, /km-row taken grab/, "a lost race is no longer up for grabs");
  const { done, total } = card._progress(card._entry("vaiha").child);
  assert.deepEqual([done, total], [0, 1], "only the chore still Vaiha's to do");
});

// A first-come chore with a shared daily limit (#1159) says how many of
// today's completions are still up for grabs; a single-winner race doesn't.
function grabsView({ limit = 3, completions = [], due = ["dishes", "bins"], extra = {} } = {}) {
  return childView({
    chores: [chore("dishes"), chore("bins", { assignment_mode: "first_come", requires_approval: false, daily_limit: limit, ...extra })],
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due }] },
    completions,
  });
}
const doneBy = (child_id, n, extra = {}) => Array.from({ length: n }, (_, i) => ({
  completion_id: `${child_id}-${i}`, chore_id: "bins", child_id, approved: true,
  completed_at: new Date(Date.now() - (i + 1) * 60000).toISOString(), ...extra,
}));
const leftText = (n) => localize(n === 1 ? "kiosk.left_today_one" : "kiosk.left_today", { count: n });

test("a shared first-come limit shows how many are left today", async () => {
  const card = await grabsView({ limit: 3 });
  const { markup } = view(card);
  assert.match(markup, /km-row todo grab/);
  assert.match(markup, /km-grab-left/);
  assert.match(markup, new RegExp(leftText(3)));
});

test("slots left count every pool completion, whoever made it", async () => {
  const card = await grabsView({ limit: 3, completions: [...doneBy("malia", 1), ...doneBy("vaiha", 1)] });
  assert.match(view(card).markup, new RegExp(leftText(1)));
  assert.equal(card._grabsLeft(card._attrs().chores[1], "vaiha"), 1);
});

test("a pool-wide Parent did it takes a slot; one for a single child doesn't", async () => {
  const card = await grabsView({
    limit: 4,
    completions: [...doneBy("__parent__", 1), ...doneBy("__parent__", 1, { completion_id: "p-one", for_child_id: "malia" })],
  });
  assert.equal(card._grabsLeft(card._attrs().chores[1], "vaiha"), 3);
});

test("slots left skip bonus ticks and children outside the pool", async () => {
  const card = await grabsView({
    limit: 3,
    extra: { assigned_to: ["vaiha", "malia"] },
    completions: [...doneBy("malia", 1, { bonus_subtask_id: "b1" }), ...doneBy("isla", 1)],
  });
  assert.equal(card._grabsLeft(card._attrs().chores[1], "vaiha"), 3);
});

test("a tap held offline takes a slot straight away", async () => {
  const card = await grabsView({ limit: 2 });
  card._queue = [{ child_id: "vaiha", chore_id: "bins", name: "Bins", at: Date.now() }];
  assert.equal(card._grabsLeft(card._attrs().chores[1], "vaiha"), 1);
});

test("a single-winner first-come chore shows no count", async () => {
  for (const limit of [null, 1]) {
    const card = await grabsView({ limit, extra: limit === null ? { daily_limit: undefined } : {} });
    const { markup } = view(card);
    assert.match(markup, /km-row todo grab/);
    assert.doesNotMatch(markup, /km-grab-left/, `daily_limit ${limit}`);
  }
});

test("a chore that isn't first come shows no count, whatever its limit", async () => {
  const card = await grabsView({ limit: 3, extra: { assignment_mode: "everyone" } });
  assert.doesNotMatch(view(card).markup, /km-grab-left/);
});

test("once the slots run out the row turns taken, with no count", async () => {
  const card = await grabsView({ limit: 2, due: ["dishes"], completions: doneBy("malia", 2) });
  const { markup } = view(card);
  assert.match(markup, /km-row taken/);
  assert.doesNotMatch(markup, /km-grab-left/);
  assert.match(markup, new RegExp(localize("kiosk.taken_by", { name: "Malia" })));
});

test("the count follows the language's plural rules", async () => {
  const card = await grabsView();
  card._t = (key) => key;
  card.hass.language = "en";
  assert.equal(card._tn("kiosk.left_today", 1), "kiosk.left_today_one");
  assert.equal(card._tn("kiosk.left_today", 2), "kiosk.left_today");
  card.hass.language = "ru";
  assert.equal(card._tn("kiosk.left_today", 21), "kiosk.left_today_one");
  assert.equal(card._tn("kiosk.left_today", 5), "kiosk.left_today");
});

test("taken first-come chores hide with completed_mode: hide", async () => {
  const card = await childView({
    config: { completed_mode: "hide" },
    chores: [chore("dishes"), chore("bins", { assignment_mode: "first_come" })],
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] },
    completions: [{ completion_id: "c1", chore_id: "bins", child_id: "malia", approved: true, completed_at: new Date().toISOString() }],
  });
  assert.doesNotMatch(view(card).markup, /km-row taken/);
});

// grabs_first: open first-come chores move to the top, unless the child has
// their own chore_order.
const GRAB_CHORES = [
  chore("dishes"),
  chore("bins", { assignment_mode: "first_come", requires_approval: false }),
  chore("bed"),
  chore("lawn", { assignment_mode: "first_come" }),
  chore("car", { assignment_mode: "first_come" }),
];
const GRAB_STATUS = { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes", "bins", "bed", "lawn"] }] };
const GRAB_TAKEN = [{ completion_id: "c1", chore_id: "car", child_id: "malia", approved: true, completed_at: new Date().toISOString() }];
const listed = (card) => plain(card._progress(card._entry("vaiha").child).rows.map((r) => r.chore.id));
async function grabView(config, chore_order) {
  const card = await childView({ config, chores: plain(GRAB_CHORES), status: GRAB_STATUS, completions: GRAB_TAKEN });
  if (chore_order) card.hass.states[ENTITY].attributes.children.find((c) => c.id === "vaiha").chore_order = chore_order;
  return card;
}

test("grabs_first is off by default: the list keeps its order", async () => {
  assert.deepEqual(listed(await grabView({})), ["dishes", "bins", "bed", "lawn", "car"]);
});

test("grabs_first moves open first-come chores to the top, in their own order", async () => {
  const card = await grabView({ grabs_first: true });
  // Car went to Malia: taken, no longer up for grabs, so it stays put.
  assert.deepEqual(listed(card), ["bins", "lawn", "dishes", "bed", "car"]);
  assert.match(view(card).markup, /km-row todo grab[\s\S]*km-row todo grab[\s\S]*Dishes/);
});

test("grabs_first never overrides a child's own chore_order", async () => {
  const order = ["bed", "dishes", "car", "lawn", "bins"];
  assert.deepEqual(listed(await grabView({ grabs_first: true }, order)), order);
});

test("the editor offers grabs_first, off by default", () => {
  const editor = new KioskEditor();
  editor.hass = makeCard().hass;
  editor.config = { entity: ENTITY };
  const field = editor._schema().find((f) => f.name === "grabs_first");
  assert.ok(field && field.selector.boolean, "a toggle");
  assert.equal(editor._computeLabel(field), localize("kiosk.editor.grabs_first"));
  assert.equal(editor._computeHelper(field), localize("kiosk.editor.grabs_first_helper"));
});

// ── chore descriptions (#1255) ────────────────────────────────────────────

const describedChores = () => [
  chore("dishes", { description: "Rinse, stack and wipe the counter" }),
  chore("bins"),
];

test("chore descriptions stay hidden by default", async () => {
  const { markup } = view(await childView({ chores: describedChores() }));
  assert.doesNotMatch(markup, /Rinse, stack and wipe the counter/);
  assert.doesNotMatch(markup, /km-row-desc/);
});

test("show_description: true shows a chore's description under its name", async () => {
  const { markup } = view(await childView({ config: { show_description: true }, chores: describedChores() }));
  const name = markup.indexOf('class="km-row-name">Dishes<');
  const desc = markup.indexOf('class="km-row-desc">Rinse, stack and wipe the counter<');
  assert.ok(name >= 0 && desc > name, "description follows the name");
  assert.equal((markup.match(/class="km-row-desc"/g) || []).length, 1, "a chore without one shows none");
});

test("the editor offers show_description, off by default and stored only when on", () => {
  const editor = new KioskEditor();
  editor.hass = makeCard().hass;
  editor.config = { entity: ENTITY };
  const field = editor._schema().find((f) => f.name === "show_description");
  assert.ok(field && field.selector.boolean, "a toggle");
  assert.equal(editor._computeLabel(field), localize("kiosk.editor.show_description"));
  assert.equal(editor._computeHelper(field), localize("kiosk.editor.show_description_helper"));
  let out;
  editor.dispatchEvent = (e) => { out = e.detail.config; };
  editor._formChanged({ detail: { value: { show_description: true } } });
  assert.equal(out.show_description, true);
  editor._formChanged({ detail: { value: { show_description: false } } });
  assert.equal("show_description" in out, false);
});

test("undo follows the #918 window and goes through undo_chore", async () => {
  const card = await childView({
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: [] }] },
    completions: [
      { completion_id: "c1", chore_id: "bins", child_id: "vaiha", approved: true, completed_at: new Date().toISOString(), child_undo_until: future() },
      { completion_id: "c2", chore_id: "dishes", child_id: "vaiha", approved: true, completed_at: new Date().toISOString() },
    ],
  });
  const undos = view(card).controls.filter((c) => c.attrs.includes("km-undo"));
  assert.equal(undos.length, 1, "only the completion inside the window");
  await undos[0].click();
  assert.deepEqual(plain(card.calls), [{ domain: "taskmate", service: "undo_chore", data: { completion_id: "c1" } }]);
});

test("the next reward is the cheapest one not yet affordable", async () => {
  const card = await childView({}, "vaiha");
  const { markup } = view(card);
  assert.match(markup, /Cinema trip/);
  assert.match(markup, new RegExp(localize("kiosk.to_go", { points: 285 })));
});

test("no parent action exists anywhere in the card", async () => {
  const screens = [];
  const card = await ready();
  screens.push(view(card).markup);
  card._openKid(card._entry("malia"));
  screens.push(view(card).markup);
  card._screen = "child";
  screens.push(view(card).markup);
  card._openKid(card._entry("isla"));
  screens.push(view(card).markup);
  for (const markup of screens) {
    assert.doesNotMatch(markup, /approve|reject|as_parent|penalt|claim|adjust/i);
  }
});

// ── idle + celebration ────────────────────────────────────────────────────

test("inactivity returns to the picker and clears the unlocked child", async () => {
  const card = await childView({ config: { timeout: 20 } });
  for (let i = 0; i < 9; i += 1) card._tick();
  assert.doesNotMatch(view(card).markup, /km-idle/);
  card._tick();
  assert.match(view(card).markup, new RegExp(localize("kiosk.still_there", { name: "Vaiha" })));
  for (let i = 0; i < 10; i += 1) card._tick();
  assert.equal(card._screen, "picker");
  assert.equal(card._kid, null);
});

test("warn_before_return: false skips the countdown overlay", async () => {
  const card = await childView({ config: { timeout: 20, warn_before_return: false } });
  for (let i = 0; i < 15; i += 1) card._tick();
  assert.doesNotMatch(view(card).markup, /km-idle/);
});

test("the timeout is clamped to 15-600 seconds", () => {
  assert.equal(makeCard({ config: { timeout: 1 } })._timeout(), 15);
  assert.equal(makeCard({ config: { timeout: 9999 } })._timeout(), 600);
  assert.equal(makeCard()._timeout(), 60);
});

test("finishing the last chore here celebrates, then goes back to the picker", async () => {
  const card = await childView({ status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] } });
  await view(card).control("km-done").click();
  card._status.vaiha.due = new Set();
  card.hass.states[ENTITY].attributes.todays_completions = [
    { completion_id: "c1", chore_id: "dishes", child_id: "vaiha", approved: false, completed_at: new Date().toISOString() },
  ];
  card._maybeCelebrate();
  assert.equal(card._celebrating, true);
  timers.at(-1).fn();
  assert.equal(card._screen, "picker");
});

// ── completion feedback (#1039) ─────────────────────────────────────────────

// Records what the shared sound engine was asked to play.
function withSounds(fn) {
  const played = [];
  cardWindow.__taskmate_sounds = { play: (name, custom) => played.push({ name, custom }) };
  return Promise.resolve(fn(played)).finally(() => { delete cardWindow.__taskmate_sounds; });
}

test("Done plays the chore's sound, drops confetti and pops up the points", () => withSounds(async (played) => {
  const card = await childView({
    chores: [chore("dishes", { completion_sound: "fanfare", effective_points: 15 })],
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] },
  });
  card.hass.states[ENTITY].attributes.custom_sounds = [{ file: "x.mp3" }];
  await view(card).control("km-done").click();
  assert.deepEqual(plain(played), [{ name: "fanfare", custom: [{ file: "x.mp3" }] }]);
  assert.equal(card._confetti.length, 50);
  assert.match(view(card).markup, /km-confetti/);
  const { markup } = view(card);
  assert.match(markup, /km-pop/);
  assert.match(markup, new RegExp(localize("child.celebration_title")));
  assert.match(markup, /\+15/);
  // The popup closes itself.
  timers.findLast((t) => t.ms === 2500).fn();
  assert.equal(card._popup, null);
}));

test("without a chore sound, default_sound then coin; undo plays undo_sound", () => withSounds(async (played) => {
  const card = await childView({ status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] } });
  await view(card).control("km-done").click();
  card.config = { ...card.config, default_sound: "chime", undo_sound: "fart3" };
  card._busy = "";
  await card._complete(card._entry("vaiha").child, chore("dishes"));
  await card._undo({ completion_id: "c1" });
  assert.deepEqual(plain(played.map((p) => p.name)), ["coin", "chime", "fart3"]);
}));

test("play_sounds, show_confetti and show_completion_popup: false switch each off", () => withSounds(async (played) => {
  const card = await childView({
    config: { play_sounds: false, show_confetti: false, show_completion_popup: false },
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] },
  });
  await view(card).control("km-done").click();
  await card._undo({ completion_id: "c1" });
  assert.deepEqual(plain(played), []);
  assert.equal(card._confetti.length, 0);
  assert.equal(card._popup, null);
  assert.doesNotMatch(view(card).markup, /km-pop|km-confetti/);
}));

test("a failed completion doesn't celebrate", () => withSounds(async (played) => {
  const card = await childView({ status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] } });
  card.hass.callService = async () => { throw new Error("nope"); };
  await view(card).control("km-done").click();
  assert.deepEqual(plain(played), []);
  assert.equal(card._popup, null);
}));

// ── first-come win ("You got it first!") ────────────────────────────────────

const grabStatus = { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["bins", "dishes"] }] };
const winTitle = () => new RegExp(localize("kiosk.win_title").replace("!", "\\!"));

test("winning a first-come chore shows the win popup with the points", () => withSounds(async () => {
  const card = await childView({
    chores: [chore("bins", { assignment_mode: "first_come", requires_approval: false }), chore("dishes")],
    status: grabStatus,
  });
  await card._complete(card._entry("vaiha").child, card.hass.states[ENTITY].attributes.chores[0]);
  assert.equal(card._popup.won, true);
  assert.equal(card._popup.check, false);
  const { markup } = view(card);
  assert.match(markup, /km-pop-won/);
  assert.match(markup, winTitle());
  assert.match(markup, new RegExp(localize("kiosk.win_message")));
  assert.match(markup, /\+10/);
  assert.doesNotMatch(markup, new RegExp(localize("child.celebration_title")));
  assert.ok(card._confetti.length, "the usual confetti still drops");
}));

test("a won first-come chore that needs approval says the points come after the check", () => withSounds(async () => {
  const card = await childView({
    chores: [chore("bins", { assignment_mode: "first_come" }), chore("dishes")],
    status: grabStatus,
  });
  await card._complete(card._entry("vaiha").child, card.hass.states[ENTITY].attributes.chores[0]);
  const { markup } = view(card);
  assert.match(markup, winTitle());
  assert.match(markup, new RegExp(localize("kiosk.win_check")));
  assert.doesNotMatch(markup, /\+10/, "no points promised before a grown-up checks");
}));

test("a first-come slot someone already took today gets the normal popup", () => withSounds(async () => {
  for (const who of ["malia", "__parent__", "vaiha"]) {
    const card = await childView({
      chores: [chore("bins", { assignment_mode: "first_come", daily_limit: 3, requires_approval: false }), chore("dishes")],
      status: grabStatus,
      completions: [{ completion_id: "c0", chore_id: "bins", child_id: who, approved: true, completed_at: new Date().toISOString() }],
    });
    await card._complete(card._entry("vaiha").child, card.hass.states[ENTITY].attributes.chores[0]);
    assert.equal(card._popup.won, false, who);
    assert.match(view(card).markup, new RegExp(localize("child.celebration_title")), who);
  }
}));

test("a bonus subtask on a first-come chore doesn't spoil the win", () => withSounds(async () => {
  const card = await childView({
    chores: [chore("bins", { assignment_mode: "first_come", requires_approval: false }), chore("dishes")],
    status: grabStatus,
    completions: [{ completion_id: "b1", chore_id: "bins", child_id: "malia", bonus_subtask_id: "x", approved: true }],
  });
  await card._complete(card._entry("vaiha").child, card.hass.states[ENTITY].attributes.chores[0]);
  assert.equal(card._popup.won, true);
}));

test("normal chores, offline taps and failed taps never claim a win", () => withSounds(async () => {
  const card = await childView({
    chores: [chore("bins", { assignment_mode: "first_come", requires_approval: false }), chore("dishes")],
    status: grabStatus,
  });
  const vaiha = card._entry("vaiha").child;
  const [bins, dishes] = card.hass.states[ENTITY].attributes.chores;
  await card._complete(vaiha, dishes);
  assert.equal(card._popup.won, false);
  // Offline: the tap is queued and may yet lose the race, so no win.
  card.hass.connection = { connected: false };
  await card._complete(vaiha, bins);
  assert.equal(card._popup.won, false);
  card._queue = [];
  card._saveQueue();
  card.hass.connection = { connected: true };
  card._popup = null;
  card.hass.callService = async () => { throw new Error("Chore 'Bins' was already completed by another child."); };
  await card._complete(vaiha, bins);
  assert.equal(card._popup, null);
}));

test("the win popup's medal animates once and stops under reduced motion", () => {
  const styles = render(KioskCard.styles).markup;
  const rule = styles.slice(styles.indexOf(".km-pop-medal {"), styles.indexOf("}", styles.indexOf(".km-pop-medal {")));
  assert.match(rule, /animation: km-star 0\.6s ease 1;/);
  assert.doesNotMatch(rule, /infinite/);
  const reduced = styles.slice(styles.lastIndexOf("@media (prefers-reduced-motion: reduce)"));
  assert.match(reduced.slice(0, reduced.indexOf("}\n", reduced.indexOf("animation: none"))), /\.km-pop-medal/);
});

for (const design of DESIGNS) {
  test(`${design}: the first-come win popup renders`, () => withSounds(async () => {
    const card = await childView({
      config: { card_design: design },
      chores: [chore("bins", { assignment_mode: "first_come", requires_approval: false }), chore("dishes")],
      status: grabStatus,
    });
    await card._complete(card._entry("vaiha").child, card.hass.states[ENTITY].attributes.chores[0]);
    const { markup } = view(card);
    assert.match(markup, /km-pop-won/);
    assert.match(markup, winTitle());
  }));
}

test("the all-done overlay replaces the chore popup; the picker clears both", () => withSounds(async () => {
  const card = await childView({ status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] } });
  await view(card).control("km-done").click();
  assert.ok(card._popup);
  card._status.vaiha.due = new Set();
  card.hass.states[ENTITY].attributes.todays_completions = [
    { completion_id: "c1", chore_id: "dishes", child_id: "vaiha", approved: false, completed_at: new Date().toISOString() },
  ];
  card._maybeCelebrate();
  assert.equal(card._popup, null);
  assert.match(view(card).markup, /km-party/);
  card._toPicker();
  assert.equal(card._confetti.length, 0);
}));

test("the editor offers the three feedback switches, on by default", () => {
  const editor = new KioskEditor();
  editor.hass = makeCard().hass;
  editor.config = { entity: ENTITY };
  const names = editor._schema().map((f) => f.name);
  for (const n of ["play_sounds", "show_confetti", "show_completion_popup"]) assert.ok(names.includes(n), n);
});

// ── chores the kiosk can't complete (#952) ──────────────────────────────────

const PHONE_CHORES = [
  chore("dishes"),
  chore("photo", { require_photo: true }),
  chore("timer", { task_type: "timed" }),
  chore("open", { open_ended: true }),
];
const phoneStatus = (due) => ({ children: [{ id: "vaiha", has_pin: false, can_act: true, due }] });
const waiting = (id) => ({ completion_id: `c-${id}`, chore_id: id, child_id: "vaiha", approved: false, completed_at: new Date().toISOString() });

test("photo, timed and open-ended chores stay out of the done/total count", async () => {
  const card = await childView({ chores: PHONE_CHORES, status: phoneStatus(["dishes", "photo", "timer", "open"]) });
  const { done, total } = card._progress(card._entry("vaiha").child);
  assert.deepEqual([done, total], [0, 1]);
  assert.match(view(card).markup, /<b>0\/1<\/b>/);
});

test("they show greyed out in their own 'do these on your phone' group, below today's list", async () => {
  const card = await childView({ chores: PHONE_CHORES, status: phoneStatus(["dishes", "photo", "timer", "open"]) });
  const { markup, controls } = view(card);
  const group = markup.indexOf("km-phone-group");
  assert.ok(group > markup.indexOf("Dishes"), "the group comes after the kiosk's own chores");
  assert.match(markup.slice(group), new RegExp(localize("kiosk.phone_group")));
  for (const name of ["Photo", "Timer", "Open"]) assert.ok(markup.indexOf(name, group) > group, `${name} is in the group`);
  assert.equal((markup.match(/km-row elsewhere/g) || []).length, 3);
  assert.equal(controls.filter((c) => c.attrs.includes('class="km-done"')).length, 1, "only dishes gets a Done button");
});

test("finishing the last kiosk chore reaches all done even with phone chores still due", async () => {
  const card = await childView({ chores: PHONE_CHORES, status: phoneStatus(["dishes", "photo", "timer", "open"]) });
  await view(card).control("km-done").click();
  card._status.vaiha.due = new Set(["photo", "timer", "open"]);
  card.hass.states[ENTITY].attributes.todays_completions = [waiting("dishes")];
  assert.match(view(card).markup, new RegExp(localize("kiosk.all_done", { name: "Vaiha" })));
  card._maybeCelebrate();
  assert.equal(card._celebrating, true, "a chore waiting for approval counts: the child has done their part");
  timers.at(-1).fn();
  assert.equal(card._screen, "picker");
  assert.match(view(card).markup, new RegExp(localize("kiosk.all_done_short")));
});

test("a phone chore done on the phone keeps its state in the group, still outside the count", async () => {
  const card = await childView({
    chores: PHONE_CHORES,
    status: phoneStatus(["dishes", "timer", "open"]),
    completions: [waiting("photo")],
  });
  const { done, total } = card._progress(card._entry("vaiha").child);
  assert.deepEqual([done, total], [0, 1]);
  const { markup } = view(card);
  const group = markup.indexOf("km-phone-group");
  assert.ok(markup.indexOf("km-row wait", group) > group, "the photo chore shows as waiting inside the group");
});

test("a child with only phone chores isn't told there's nothing to do", async () => {
  const card = await childView({ chores: PHONE_CHORES, status: phoneStatus(["photo"]) });
  const child = view(card).markup;
  assert.doesNotMatch(child, new RegExp(localize("kiosk.nothing_today")));
  assert.match(child, new RegExp(localize("kiosk.nothing_here")));
  card._maybeCelebrate();
  assert.equal(card._celebrating, false);
  card._toPicker();
  const markup = view(card).markup;
  const at = markup.indexOf('data-kid="vaiha"');
  const picker = markup.slice(at, markup.indexOf("</button>", at));
  assert.doesNotMatch(picker, new RegExp(localize("kiosk.nothing_today")));
  assert.match(picker, new RegExp(localize("kiosk.nothing_here")));
});

// ── designs ───────────────────────────────────────────────────────────────

for (const design of DESIGNS) {
  test(`${design}: the picker and the child view render their controls`, async () => {
    const card = await childView({ config: { card_design: design } });
    const r = view(card);
    assert.ok(r.control("km-done"), "a Done button");
    assert.ok(r.control("km-switch"), "the Switch button");
    card._toPicker();
    assert.equal(view(card).controls.filter((c) => c.attrs.includes("data-kid")).length, 3);
  });
}

// ── editor ────────────────────────────────────────────────────────────────

test("the editor writes the ordered children list with require_pin", () => {
  const editor = new KioskEditor();
  const host = makeCard();
  editor.hass = host.hass;
  editor.setConfig({ entity: ENTITY });
  editor._pins = { malia: true };
  editor._move(1, -1);
  const written = editor.dispatched.at(-1).detail.config;
  assert.deepEqual(plain(written.children.map((c) => c.child_id)), ["vaiha", "malia", "isla"]);
  editor._toggleShown(2);
  assert.deepEqual(plain(editor.dispatched.at(-1).detail.config.children.map((c) => c.child_id)), ["vaiha", "malia"]);
  editor._togglePin(1);
  assert.equal(editor.dispatched.at(-1).detail.config.children[1].require_pin, false);
});

// ── bounties (#1054) ────────────────────────────────────────────────────────

const BOUNTIES = [
  { id: "car", title: "Wash the car", points: 50, status: "open", claim_hours: 4 },
  { id: "shed", title: "Tidy the shed", points: 30, status: "open", claim_hours: 2, eligible: ["malia"] },
  { id: "garden", title: "Weed the garden", points: 40, status: "claimed", claim_hours: 3, claimed_by: "malia", claimed_at: new Date().toISOString(), claim_until: future(3600) },
  { id: "old", title: "Sort the recycling", points: 20, status: "completed", claim_hours: 2, claimed_by: "malia", points_awarded: 20 },
];

async function bountyView({ bounties = BOUNTIES, config = {}, kid = "vaiha", status } = {}) {
  const card = await childView({ config: { show_bounties: true, ...config }, status }, kid);
  card.hass.states[ENTITY].attributes.bounties = plain(bounties);
  return card;
}

// The dialog's backdrop is itself clickable and contains its buttons, so
// dialog buttons are found by tag and class rather than by their text.
const dlgButton = (card, cls) => view(card).controls.find((c) => c.tag === "button" && c.attrs.includes(`class="${cls}"`));

const bountyIds = (markup) => Array.from(markup.matchAll(/data-bounty="([^"]+)"/g), (m) => m[1]);

test("bounties stay off the kiosk unless show_bounties is on", async () => {
  const card = await childView();
  card.hass.states[ENTITY].attributes.bounties = plain(BOUNTIES);
  const { markup } = view(card);
  assert.deepEqual(bountyIds(markup), []);
  assert.doesNotMatch(markup, /km-photo/);
});

test("a child sees what they may claim and a sibling's claim, not others' jobs or history", async () => {
  const { markup } = view(await bountyView());
  assert.deepEqual(plain(bountyIds(markup)), ["car", "garden"]);
  assert.match(markup, new RegExp(localize("bounty.sibling_on_it", { name: "Malia" })));
  assert.match(markup, /km-bounty locked/);
});

test("the claimer sees their own job and their finished one", async () => {
  const { markup } = view(await bountyView({ kid: "malia", status: { children: [{ id: "malia", has_pin: false, can_act: true, due: [] }] } }));
  assert.deepEqual(plain(bountyIds(markup)), ["car", "shed", "garden", "old"]);
  assert.match(markup, /km-bounty mine/);
  assert.match(markup, new RegExp(localize("bounty.you_earned", { points: 20, pointsName: localize("common.points") }).replace("+", "\\+")));
});

test("Claim asks first, then claims for the unlocked child", async () => {
  const card = await bountyView();
  await view(card).control("km-claim").click();
  assert.deepEqual(card.calls, []);
  assert.equal(card._bountyDlg.kind, "claim");
  assert.match(view(card).markup, new RegExp(localize("bounty.claim_it", { points: 50, pointsName: localize("common.points") })));
  await dlgButton(card, "km-primary").click();
  assert.deepEqual(plain(card.calls), [{ domain: "taskmate", service: "claim_bounty", data: { bounty_id: "car", child_id: "vaiha" } }]);
  assert.equal(card._bountyDlg, null);
});

test("holding a claim disables the other Claim buttons", async () => {
  const card = await bountyView({ kid: "malia", status: { children: [{ id: "malia", has_pin: false, can_act: true, due: [] }] } });
  const claims = view(card).controls.filter((c) => c.attrs.includes("km-claim"));
  assert.equal(claims.length, 2);
  assert.ok(claims.every((c) => c.disabled));
  assert.match(view(card).markup, new RegExp(localize("bounty.finish_first")));
});

test("the claimer finishes or gives back their bounty, naming themselves", async () => {
  const opts = { kid: "malia", status: { children: [{ id: "malia", has_pin: false, can_act: true, due: [] }] } };
  let card = await bountyView(opts);
  await view(card).control(localize("bounty.done")).click();
  assert.deepEqual(plain(card.calls), [{ domain: "taskmate", service: "complete_bounty", data: { bounty_id: "garden", child_id: "malia" } }]);
  assert.equal(card._bountyDlg.kind, "yay");
  assert.match(view(card).markup, new RegExp(localize("bounty.yay_title")));

  card = await bountyView(opts);
  await view(card).control(localize("bounty.give_back")).click();
  assert.deepEqual(plain(card.calls), [{ domain: "taskmate", service: "give_back_bounty", data: { bounty_id: "garden", child_id: "malia" } }]);
});

test("a pending bounty waits for a grown-up and can be undone in the window", async () => {
  const card = await bountyView({
    bounties: [{ id: "car", title: "Wash the car", points: 50, status: "pending", claim_hours: 4, claimed_by: "vaiha", completion_id: "c9", undo: true }],
  });
  const r = view(card);
  assert.match(r.markup, new RegExp(localize("kiosk.waiting")));
  await r.control("km-undo").click();
  assert.deepEqual(plain(card.calls), [{ domain: "taskmate", service: "undo_chore", data: { completion_id: "c9" } }]);
});

test("a photo bounty asks for a photo, uploads it and completes for the child who took it", async () => {
  const photoBounty = [{ id: "car", title: "Wash the car", points: 50, status: "claimed", claim_hours: 4, claimed_by: "vaiha", require_photo: true, claim_until: future(3600) }];
  const card = await bountyView({ bounties: photoBounty });
  assert.match(view(card).markup, /id="km-photo"/);
  await view(card).control(localize("bounty.done")).click();
  assert.deepEqual(card.calls, []);
  assert.equal(card._bountyDlg.kind, "photo");
  assert.match(view(card).markup, new RegExp(localize("bounty.take_photo")));
  await dlgButton(card, "km-primary").click();
  assert.deepEqual(plain(card._photoFor), { childId: "vaiha", bountyId: "car" });

  // The camera covers the card: the idle clock waits instead of locking.
  for (let i = 0; i < 90; i += 1) card._tick();
  assert.equal(card._screen, "child");

  card._shrink = async () => "blob";
  card._upload = async (blob) => { assert.equal(blob, "blob"); return "/api/taskmate/photo/abc.jpg"; };
  const target = { files: [{ name: "x.jpg" }], value: "x.jpg" };
  await card._bountyPhotoPicked({ target });
  assert.equal(target.value, "");
  assert.deepEqual(plain(card.calls), [{
    domain: "taskmate", service: "complete_bounty",
    data: { bounty_id: "car", child_id: "vaiha", photo_url: "/api/taskmate/photo/abc.jpg" },
  }]);
  assert.equal(card._bountyDlg.kind, "yay");
});

test("a photo that comes back after the kiosk locked still lands on the right child", async () => {
  const photoBounty = [{ id: "car", title: "Wash the car", points: 50, status: "claimed", claim_hours: 4, claimed_by: "vaiha", require_photo: true, claim_until: future(3600) }];
  const card = await bountyView({ bounties: photoBounty });
  card._bountyDlg = { kind: "photo", id: "car" };
  await dlgButton(card, "km-primary").click();
  card._toPicker();
  card._shrink = async () => "blob";
  card._upload = async () => "/api/taskmate/photo/abc.jpg";
  await card._bountyPhotoPicked({ target: { files: [{}], value: "" } });
  assert.equal(plain(card.calls)[0].data.child_id, "vaiha");
  assert.equal(card._screen, "picker");
  assert.equal(card._bountyDlg, null, "no stale dialog for the next child");
});

test("a cancelled camera releases the idle clock", async () => {
  const card = await bountyView({ config: { timeout: 20 } });
  card._pickBountyPhoto(card._entry("vaiha").child, BOUNTIES[0]);
  card._photoCancelled();
  for (let i = 0; i < 20; i += 1) card._tick();
  assert.equal(card._screen, "picker");
});

test("bounties don't count towards today's chores", async () => {
  const card = await bountyView({ status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] } });
  const { done, total } = card._progress(card._entry("vaiha").child);
  assert.deepEqual([done, total], [0, 1]);
});

for (const design of DESIGNS) {
  test(`${design}: bounty rows render their Claim button`, async () => {
    const card = await bountyView({ config: { card_design: design } });
    assert.ok(view(card).control("km-claim"));
  });
}

test("the editor's show_bounties switch is off by default and stores only 'on'", () => {
  const editor = new KioskEditor();
  editor.hass = makeCard().hass;
  editor.setConfig({ entity: ENTITY });
  assert.ok(editor._schema().some((f) => f.name === "show_bounties"));
  editor._formChanged({ detail: { value: { show_bounties: true } } });
  assert.equal(editor.dispatched.at(-1).detail.config.show_bounties, true);
  editor._formChanged({ detail: { value: { show_bounties: false } } });
  assert.equal("show_bounties" in editor.dispatched.at(-1).detail.config, false);
});

// ── rewards (#1248) ───────────────────────────────────────────────────────

const REWARDS = [
  { id: "cinema", name: "Cinema trip", cost: 500, assigned_to: [], icon: "mdi:movie" },
  { id: "sweet", name: "Sweet", cost: 50, assigned_to: [] },
  { id: "comic", name: "Comic", cost: 100, assigned_to: [], limit_reached: { vaiha: "2026-11-16" } },
  { id: "game", name: "Game time", cost: 20, assigned_to: [], is_time_locked: true },
  { id: "toy", name: "Toy", cost: 30, assigned_to: [] },
  { id: "jar", name: "Family jar", cost: 900, assigned_to: [], is_jackpot: true },
  { id: "pool", name: "Bike", cost: 900, assigned_to: [], pool_enabled: true },
  { id: "freeze", name: "Streak freeze", cost: 40, assigned_to: [], streak_freeze: true },
  { id: "gone", name: "Gone", cost: 10, assigned_to: [], is_sold_out: true },
  { id: "malias", name: "Malia's", cost: 10, assigned_to: ["malia"] },
];

async function rewardView({ rewards = REWARDS, pending = [], config = {} } = {}) {
  const card = await childView({ config: { show_rewards: true, ...config } });
  const attrs = card.hass.states[ENTITY].attributes;
  attrs.rewards = plain(rewards);
  attrs.pending_reward_claims = plain(pending);
  return card;
}

const rewardRows = (markup) => Array.from(markup.matchAll(/class="km-row km-reward ([a-z]+)" data-reward="([^"]+)"/g), (m) => `${m[2]}:${m[1]}`);

test("the next-reward tile counts only the points a child can spend", async () => {
  const card = await childView();
  // Vaiha has 215, 200 of them set aside for a claim: the Sweet (50) isn't affordable any more.
  card.hass.states[ENTITY].attributes.children.find((c) => c.id === "vaiha").spendable_balance = 15;
  const next = card._nextReward(card._entry("vaiha").child);
  assert.equal(next.reward.id, "sweet");
  assert.equal(next.have, 15);
  assert.match(view(card).markup, new RegExp(localize("kiosk.to_go", { points: 35 })));
});

test("rewards stay off the kiosk unless show_rewards is on", async () => {
  const card = await childView();
  assert.deepEqual(rewardRows(view(card).markup), []);
});

test("a child sees the rewards they can claim, cheapest first, with why the rest can't be", async () => {
  const card = await rewardView({ pending: [{ claim_id: "x", reward_id: "toy", child_id: "vaiha" }, { claim_id: "y", reward_id: "sweet", child_id: "malia" }] });
  // Vaiha has 215: jars, pools, streak freezes, sold-out and other children's rewards are left out.
  assert.deepEqual(plain(rewardRows(view(card).markup)), ["game:locked", "toy:wait", "sweet:claim", "comic:limit", "cinema:save"]);
  const { markup } = view(card);
  assert.match(markup, new RegExp(localize("kiosk.rewards_title")));
  assert.match(markup, new RegExp(localize("kiosk.to_go", { points: 285 })));
});

test("points already set aside don't count towards a claim", async () => {
  const card = await rewardView({ rewards: [{ id: "sweet", name: "Sweet", cost: 50, assigned_to: [] }] });
  card.hass.states[ENTITY].attributes.children.find((c) => c.id === "vaiha").spendable_balance = 40;
  assert.deepEqual(plain(rewardRows(view(card).markup)), ["sweet:save"]);
});

test("Claim asks first, then claims the reward for the unlocked child", async () => {
  const card = await rewardView({ rewards: [{ id: "sweet", name: "Sweet", cost: 50, assigned_to: [] }] });
  await view(card).control("km-reward-claim").click();
  assert.deepEqual(card.calls, []);
  assert.equal(card._rewardDlg.kind, "confirm");
  assert.match(view(card).markup, new RegExp(localize("kiosk.reward_confirm_btn", { points: 50, pointsName: localize("common.points") })));
  await dlgButton(card, "km-primary").click();
  assert.deepEqual(plain(card.calls), [{ domain: "taskmate", service: "claim_reward", data: { reward_id: "sweet", child_id: "vaiha" } }]);
  assert.equal(card._rewardDlg.kind, "sent");
  assert.match(view(card).markup, new RegExp(localize("kiosk.reward_sent_title")));
});

test("a refused claim closes the dialog and says why", async () => {
  const card = await rewardView({ rewards: [{ id: "sweet", name: "Sweet", cost: 50, assigned_to: [] }] });
  const notes = [];
  card._notify = (m) => notes.push(m);
  card.hass.callService = async () => { throw new Error("Not enough points"); };
  card._rewardDlg = { kind: "confirm", id: "sweet" };
  await dlgButton(card, "km-primary").click();
  assert.equal(card._rewardDlg, null);
  assert.deepEqual(notes, ["Not enough points"]);
});

test("a reward dialog left open goes back to the picker with the rest of the screen", async () => {
  const card = await rewardView({ rewards: [{ id: "sweet", name: "Sweet", cost: 50, assigned_to: [] }] });
  card._rewardDlg = { kind: "confirm", id: "sweet" };
  for (let i = 0; i < 200; i += 1) card._tick();
  assert.equal(card._screen, "picker");
  assert.equal(card._rewardDlg, null);
});

test("the editor's show_rewards switch is off by default and stores only 'on'", () => {
  const editor = new KioskEditor();
  editor.hass = makeCard().hass;
  editor.setConfig({ entity: ENTITY });
  assert.ok(editor._schema().some((f) => f.name === "show_rewards"));
  editor._formChanged({ detail: { value: { show_rewards: true } } });
  assert.equal(editor.dispatched.at(-1).detail.config.show_rewards, true);
  editor._formChanged({ detail: { value: { show_rewards: false } } });
  assert.equal("show_rewards" in editor.dispatched.at(-1).detail.config, false);
});

// ── less clutter: completed and missed chores (#1079) ──────────────────────

const AT_3PM = 15 * 60;
const TIMED_CHORES = [
  chore("bed", { time_category: "morning" }),
  chore("dishes", { time_category: "evening" }),
  chore("bins", { time_category: "anytime" }),
];
const timedStatus = (due) => ({ children: [{ id: "vaiha", has_pin: false, can_act: true, due }] });

async function timedView({ config = {}, chores = TIMED_CHORES, due = ["bed", "dishes", "bins"], completions = [], now = AT_3PM } = {}) {
  const card = await childView({ config, chores, status: timedStatus(due), completions });
  card._nowMinutes = () => now;
  return card;
}
const doneButtons = (card) => view(card).controls.filter((c) => c.attrs.includes('class="km-done"')).length;
const counts = (card) => { const { done, total } = card._progress(card._entry("vaiha").child); return [done, total]; };

test("by default a missed morning chore still shows with its Done button and counts", async () => {
  const card = await timedView();
  // Bed (missed, shown) and bins (anytime); the evening chore isn't open
  // until 17:00 (#771).
  assert.equal(doneButtons(card), 2);
  assert.deepEqual(counts(card), [0, 3]);
  assert.doesNotMatch(view(card).markup, /km-row missed/);
});

test("elapsed_time_mode: dim greys a missed chore out, refuses the tap and leaves the count", async () => {
  const card = await timedView({ config: { elapsed_time_mode: "dim" } });
  const { markup } = view(card);
  assert.equal((markup.match(/km-row missed/g) || []).length, 1);
  assert.match(markup, new RegExp(localize("kiosk.missed")));
  assert.equal(doneButtons(card), 1, "only the anytime chore can be ticked off: evening opens at 17:00 (#771)");
  assert.deepEqual(counts(card), [0, 2]);
});

test("elapsed_time_mode: hide drops a missed chore and leaves the count", async () => {
  const card = await timedView({ config: { elapsed_time_mode: "hide" } });
  assert.doesNotMatch(view(card).markup, />Bed</);
  assert.deepEqual(counts(card), [0, 2]);
});

test("the rest of today's chores done reaches all done with a missed one hidden", async () => {
  const now = new Date().toISOString();
  const card = await timedView({
    config: { elapsed_time_mode: "hide" },
    due: ["bed"],
    completions: ["dishes", "bins"].map((id) => ({ completion_id: `c-${id}`, chore_id: id, child_id: "vaiha", approved: true, completed_at: now })),
  });
  assert.match(view(card).markup, new RegExp(localize("kiosk.all_done", { name: "Vaiha" })));
});

test("a chore isn't missed in its own period, a later one, anytime, or inside its claim allowance", async () => {
  const card = await timedView({ now: 8 * 60 });
  for (const c of TIMED_CHORES) assert.equal(card._isMissed(c), false, `${c.id} at 08:00`);
  card._nowMinutes = () => AT_3PM;
  assert.equal(card._isMissed(chore("bed", { time_category: "morning" })), true);
  assert.equal(card._isMissed(chore("bed", { time_category: "morning", claim_allowance_minutes: 240 })), false, "12:00 + 4h runs to 16:00");
  assert.equal(card._isMissed(chore("bed", { time_category: "morning", claim_allowance_minutes: 120 })), true, "12:00 + 2h ran out at 14:00");
  assert.equal(card._isMissed(chore("bed")), false, "no time of day");
});

test("missed follows the family's own time periods when the sensor has them", async () => {
  const card = await timedView({ now: 10 * 60 });
  card.hass.states[ENTITY].attributes.time_periods = [
    { id: "morning", start: "05:00", end: "09:00" },
    { id: "school", start: "09:00", end: "15:00" },
  ];
  assert.equal(card._isMissed(chore("bed", { time_category: "morning" })), true, "school started at 09:00");
  assert.equal(card._isMissed(chore("homework", { time_category: "school" })), false);
});

// ── a later part of the day isn't open yet (#771) ─────────────────────────
// The child card shows a chore for a later period as a locked "Available at"
// preview; the tablet used to offer a live Done button for it at any hour.

test("a chore for a later part of the day shows when it opens, with no Done button", async () => {
  const card = await timedView({ now: 8 * 60, due: ["dishes"] });
  const { markup, controls } = view(card);
  assert.match(markup, /km-row later/);
  assert.match(markup, new RegExp(localize("child.chore_locked_until", { time: "17:00" })));
  assert.equal(controls.filter((c) => c.attrs.includes('class="km-done"')).length, 0, "nothing to tap");
  assert.deepEqual(counts(card), [0, 1], "still owed today, so it stays in the count");
});

test("the same chore gets its Done button once its part of the day starts", async () => {
  const card = await timedView({ now: 17 * 60 + 5, due: ["dishes"] });
  const done = view(card).controls.find((c) => c.attrs.includes('class="km-done"'));
  assert.ok(done, "Done is offered from 17:00");
  await done.click();
  assert.equal(card.calls.at(-1).service, "complete_chore");
});

test("a later-period chore's opening time goes through HA's clock helper", async () => {
  const card = await timedView({ now: 8 * 60, due: ["dishes"] });
  // The whole helper, as taskmate-localize.js exposes it: the card's date
  // calls use args() too (fix/dates-follow-ha-language).
  cardWindow.__taskmate_dates = { args: (_h, opts) => [undefined, opts], clock: (_h, t) => `${t} (HA)` };
  try {
    assert.match(view(card).markup, new RegExp(localize("child.chore_locked_until", { time: "17:00 \\(HA\\)" })));
  } finally {
    delete cardWindow.__taskmate_dates;
  }
});

test("opensAt follows the child card's preview rule", async () => {
  const card = await timedView({ now: 8 * 60 });
  assert.equal(card._opensAt(chore("x", { time_category: "evening" })), "17:00");
  assert.equal(card._opensAt(chore("x", { time_category: "morning" })), null, "its own period is open");
  assert.equal(card._opensAt(chore("x", { time_category: "anytime" })), null);
  assert.equal(card._opensAt(chore("x")), null, "no time of day");
  card._nowMinutes = () => 3 * 60;
  assert.equal(card._opensAt(chore("x", { time_category: "morning" })), null, "before 06:00 is still the first period");
  assert.equal(card._opensAt(chore("x", { time_category: "afternoon" })), "12:00");
  card.hass.states[ENTITY].attributes.time_periods = [
    { id: "morning", start: "05:00", end: "09:00" },
    { id: "school", start: "09:30", end: "15:00" },
  ];
  card._nowMinutes = () => 7 * 60;
  assert.equal(card._opensAt(chore("x", { time_category: "school" })), "09:30", "the family's own periods");
});

test("a later chore already done keeps its done state", async () => {
  const card = await timedView({
    now: 8 * 60,
    due: [],
    completions: [{ completion_id: "c1", chore_id: "dishes", child_id: "vaiha", approved: true, completed_at: new Date().toISOString() }],
  });
  const { markup } = view(card);
  assert.match(markup, /km-row done/);
  assert.doesNotMatch(markup, /km-row later/);
});

for (const design of DESIGNS) {
  test(`${design}: a later-period chore has no Done button on the kiosk`, async () => {
    const card = await timedView({ now: 8 * 60, due: ["dishes"], config: { card_design: design } });
    const { markup, controls } = view(card);
    assert.match(markup, new RegExp(localize("child.chore_locked_until", { time: "17:00" })));
    assert.equal(controls.filter((c) => c.attrs.includes('class="km-done"')).length, 0);
  });
}

test("a completed chore is never missed: it keeps its done state", async () => {
  const card = await timedView({
    config: { elapsed_time_mode: "hide" },
    due: ["dishes", "bins"],
    completions: [{ completion_id: "c1", chore_id: "bed", child_id: "vaiha", approved: true, completed_at: new Date().toISOString() }],
  });
  assert.match(view(card).markup, /km-row done/);
  assert.deepEqual(counts(card), [1, 3]);
});

test("completed_mode: hide drops done and waiting rows but still counts them", async () => {
  const now = new Date().toISOString();
  const card = await timedView({
    config: { completed_mode: "hide" },
    due: ["dishes"],
    completions: [
      { completion_id: "c1", chore_id: "bed", child_id: "vaiha", approved: true, completed_at: now },
      { completion_id: "c2", chore_id: "bins", child_id: "vaiha", approved: false, completed_at: now },
    ],
  });
  const { markup } = view(card);
  assert.doesNotMatch(markup, /km-row done|km-row wait/);
  assert.match(markup, />Dishes</);
  assert.deepEqual(counts(card), [2, 3]);
  assert.match(markup, /<b>2\/3<\/b>/);
});

test("completed_mode: hide also tidies the phone group", async () => {
  const card = await childView({
    config: { completed_mode: "hide" },
    chores: PHONE_CHORES,
    status: phoneStatus(["dishes", "timer", "open"]),
    completions: [waiting("photo")],
  });
  assert.doesNotMatch(view(card).markup, />Photo</);
  assert.equal((view(card).markup.match(/km-row elsewhere/g) || []).length, 2);
});

test("the editor offers both list filters, 'show' by default, and stores only a change", () => {
  const editor = new KioskEditor();
  editor.hass = makeCard().hass;
  editor.setConfig({ entity: ENTITY });
  const schema = editor._schema();
  const opts = (name) => schema.find((f) => f.name === name).selector.select.options.map((o) => o.value);
  assert.deepEqual(plain(opts("completed_mode")), ["show", "hide"]);
  assert.deepEqual(plain(opts("elapsed_time_mode")), ["show", "dim", "hide"]);
  editor._formChanged({ detail: { value: { completed_mode: "hide", elapsed_time_mode: "dim" } } });
  const cfg = editor.dispatched.at(-1).detail.config;
  assert.deepEqual([cfg.completed_mode, cfg.elapsed_time_mode], ["hide", "dim"]);
  editor._formChanged({ detail: { value: { completed_mode: "show", elapsed_time_mode: "show" } } });
  const back = editor.dispatched.at(-1).detail.config;
  assert.equal("completed_mode" in back || "elapsed_time_mode" in back, false);
});

// ── set times: the ring counts the chore once ─────────────────────────────

const SET_TIME_CHORES = [
  chore("dishes"),
  chore("hands", { times: [{ id: "am", name: "Breakfast", start: "07:00", end: "09:00", points: 2 }, { id: "pm", name: "Dinner", start: "17:00", end: "19:00", points: 2 }] }),
];

function withSetTimes(layout, states, fn) {
  const before = cardWindow.__taskmate_set_times;
  cardWindow.__taskmate_set_times = {
    states: (c) => c.times.map((t, i) => ({ time: t, state: states[i], opens: t.start })),
    focus: (entries) => entries.find((e) => e.state === "now") || entries[0],
    layout: () => layout,
    nowMinutes: () => 0,
  };
  return fn().finally(() => { cardWindow.__taskmate_set_times = before; });
}

for (const layout of ["rows", "pills"]) {
  test(`set times count once in the done ring (${layout})`, () => withSetTimes(layout, ["done", "now"], async () => {
    const card = await childView({ chores: SET_TIME_CHORES, status: phoneStatus(["dishes", "hands"]) });
    const { done, total } = card._progress(card._entry("vaiha").child);
    assert.deepEqual([done, total], [0, 2], "one of two times done is not the chore done");
  }));

  test(`set times count as done once every time is done or waiting (${layout})`, () => withSetTimes(layout, ["done", "pending"], async () => {
    const card = await childView({ chores: SET_TIME_CHORES, status: phoneStatus(["dishes", "hands"]) });
    const { done, total } = card._progress(card._entry("vaiha").child);
    assert.deepEqual([done, total], [1, 2]);
  }));
}

// Found by the v7.7.0 phone sweep: at 360px the Done button sat beside the
// name, leaving it "ZZ Q…" and the approval note four lines tall.
test("on a phone, Done moves under the chore name and the name wraps", async () => {
  const styles = render(KioskCard.styles).markup;
  const at = styles.indexOf("@container km (max-width: 460px)");
  assert.ok(at >= 0, "a phone-width block exists");
  const phone = styles.slice(at);
  const block = phone.slice(0, phone.indexOf("\n      }\n"));
  assert.match(block, /\.km-row-name \{[^}]*white-space: normal/);
  assert.match(block, /-webkit-line-clamp: 3/);
  assert.match(block, /\.km-row > \.km-done,[^{]*\{[^}]*grid-column: 1 \/ -1/);
  assert.match(block, /\.km-head > \.km-pts-pill \{[^}]*grid-row: 2/);

  const card = await childView({ status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] } });
  assert.match(view(card).markup, /<span class="km-tag"><ha-icon icon="mdi:account-check-outline">/);
});

// The list scrolls (overflow-y: auto), which clips sideways too: the
// accessible style's 2px outer ring was cut off every row's left and right.
test("the chore list leaves room for a row's outer ring", () => {
  const styles = render(KioskCard.styles).markup;
  assert.match(styles, /\.km-list \{ padding: 2px 4px; margin: -2px -4px; \}/);
  const design = require("node:fs").readFileSync(
    require("node:path").join(__dirname, "../../custom_components/taskmate/www/taskmate-design.js"), "utf8");
  assert.match(design, /--tmd-shadow:0 0 0 2px/, "the accessible ring this protects still exists");
});

// At 768 the card is ~490px wide and "Lvl 29" broke onto two lines in the
// header: the badge must never wrap, at any width; the track gives way.
test("the header level badge stays on one line and the track shrinks instead", () => {
  const styles = render(KioskCard.styles).markup;
  const base = styles.slice(0, styles.indexOf("@container km (max-width: 760px)"));
  assert.match(base, /\.km-level-badge \{[^}]*white-space: nowrap/);
  assert.match(base, /\.km-level-track \{[^}]*flex: 0 1 120px; min-width: 24px/);
});

// At 768 the kiosk keeps the side-by-side row, and long names were cut to a
// few letters ("Pack school …") beside Done or a "Do this one on your phone"
// note. They wrap onto up to three lines now, and the note narrows first.
test("beside the Done button a chore name wraps instead of being cut short", () => {
  const styles = render(KioskCard.styles).markup;
  const base = styles.slice(0, styles.indexOf("@container km (max-width: 760px)"));
  assert.match(base, /\.km-row-name \{[^}]*white-space: normal;[^}]*-webkit-line-clamp: 3/);
  assert.doesNotMatch(base.match(/\.km-row-name \{[^}]*\}/)[0], /nowrap/);
  assert.match(base, /\.km-row-body \{ flex: 1 0 120px; min-width: 0; \}/);
  assert.match(base, /\.km-done\.is-wait, \.km-done\.is-elsewhere \{[^}]*flex: 0 1 auto; min-width: 132px; max-width: 300px;[^}]*height: auto/);
  // The phone layout still puts the button under the name.
  const phone = styles.slice(styles.indexOf("@container km (max-width: 460px)"));
  assert.match(phone, /\.km-row \{[^}]*display: grid/);
  assert.match(phone, /min-width: 0; max-width: none; height: 52px/);
});

// A full-width kiosk at 768-820px kept two columns (the card was just over
// 760px), so the chore list was ~380px and names were cut to "ZZ 77…".
// The list only sits beside the side panel once it can be ~460px wide.
test("the kiosk stays one column until the chore list can be ~460px wide", () => {
  const styles = render(KioskCard.styles).markup;
  assert.match(styles, /\.km-body \{\s*flex: 1; display: grid; grid-template-columns: 1fr 320px; gap: 20px;\s*padding: 16px 22px 22px;/);
  const at = styles.indexOf("@container km (max-width: 860px)");
  assert.ok(at >= 0, "a one-column block at 860px exists");
  assert.match(styles.slice(at, styles.indexOf("}", at) + 1), /\.km-body \{ grid-template-columns: 1fr; \}/);
  // 460px list + 20px gap + 320px side panel + 44px padding fits only above it.
  assert.ok(460 + 20 + 320 + 22 * 2 <= 860);
  // The rest of the tablet tweaks still start at 760px.
  const tablet = styles.slice(styles.indexOf("@container km (max-width: 760px)"));
  assert.match(tablet.slice(0, tablet.indexOf("\n      }\n")), /\.km-clock \{ display: none; \}/);
});

// A kiosk list taller than the screen used to centre the popup on the whole
// card, so a child scrolled down to a chore saw only the frosted backdrop.
test("kiosk overlays (popup, party, idle, dialogs) are pinned to the screen", () => {
  const styles = render(KioskCard.styles).markup;
  const at = styles.indexOf(".km-idle {");
  const rule = styles.slice(at, styles.indexOf("}", at));
  assert.match(rule, /position: fixed;/);
  assert.match(rule, /inset: 0;/);
  assert.doesNotMatch(rule, /position: absolute/);
  // A container is the frame position: fixed measures from, so the
  // container query lives on .km-cq and never on the card itself.
  const card = styles.slice(styles.indexOf("ha-card.km {"), styles.indexOf("}", styles.indexOf("ha-card.km {")));
  assert.doesNotMatch(card, /container-type/);
  const cq = styles.slice(styles.indexOf(".km-cq {"), styles.indexOf("}", styles.indexOf(".km-cq {")));
  assert.match(cq, /container-type: inline-size;/);
});

// The div that closes the element opened at `from`, by counting div tags.
function closingDiv(markup, from) {
  const tag = /<\/?div\b/g;
  tag.lastIndex = from;
  let depth = 0;
  for (let m; (m = tag.exec(markup));) {
    depth += m[0] === "<div" ? 1 : -1;
    if (depth === 0) return m.index;
  }
  return -1;
}

test("the win popup is drawn outside the container-query wrapper", () => withSounds(async () => {
  const card = await childView({
    chores: [chore("bins", { assignment_mode: "first_come", requires_approval: false }), chore("dishes")],
    status: grabStatus,
  });
  await card._complete(card._entry("vaiha").child, card.hass.states[ENTITY].attributes.chores[0]);
  const { markup } = view(card);
  const end = closingDiv(markup, markup.indexOf('<div class="km-cq"'));
  assert.ok(end > 0, "the wrapper closes");
  assert.ok(markup.indexOf("km-pop-won") > end, "the popup comes after the wrapper, not inside it");
  assert.ok(markup.indexOf('class="km-main"') < end, "the chore list stays inside it");
}));

// ── mandatory chores carry a tag on the shared tablet ─────────────────────

test("a mandatory chore's row carries a Mandatory tag and a red edge", async () => {
  const card = await childView({
    chores: [chore("dishes", { mandatory: true }), chore("bins")],
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes", "bins"] }] },
  });
  const { markup } = view(card);
  assert.equal((markup.match(/km-mandatory-tag/g) || []).length, 1, "only the mandatory chore");
  assert.match(markup, new RegExp(`km-mandatory-tag"><ha-icon icon="mdi:alert"></ha-icon>${localize("child.mandatory")}`));
  assert.equal((markup.match(/class="km-row [^"]*\bmandatory\b/g) || []).length, 1);
  const styles = render(KioskCard.styles).markup;
  assert.match(styles, /\.km-row\.mandatory \{[^}]*border-inline-start: 4px solid/);
  assert.match(styles, /\.km-tag\.km-mandatory-tag \{[^}]*color: var\(--tmd-text/);
});

test("the Mandatory tag comes before the points in the meta strip", async () => {
  const card = await childView({
    chores: [chore("dishes", { mandatory: true })],
    status: { children: [{ id: "vaiha", has_pin: false, can_act: true, due: ["dishes"] }] },
  });
  const { markup } = view(card);
  const tag = markup.indexOf("km-mandatory-tag");
  assert.ok(tag > 0 && tag < markup.indexOf("km-row-pts"));
});

test("a mandatory set time shows the tag only when it is due now or missed", () =>
  withSetTimes("rows", ["now", "later"], async () => {
    const chores = [chore("hands", { mandatory: true, times: SET_TIME_CHORES[1].times })];
    const card = await childView({ chores, status: phoneStatus(["hands"]) });
    const { markup } = view(card);
    assert.equal((markup.match(/km-mandatory-tag/g) || []).length, 1, "the 'now' time only, not the 'later' one");
  }));

test("a mandatory set time still to come carries no tag", () =>
  withSetTimes("rows", ["later", "later"], async () => {
    const chores = [chore("hands", { mandatory: true, times: SET_TIME_CHORES[1].times })];
    const card = await childView({ chores, status: phoneStatus(["hands"]) });
    const { markup } = view(card);
    assert.ok(!markup.includes("km-mandatory-tag"));
    assert.doesNotMatch(markup, /class="km-row [^"]*\bmandatory\b/);
  }));

"use strict";
// Rooms: an optional room on a chore, and a `rooms` list on the chore board,
// kiosk and child cards that shows (and counts) only the chores in those rooms.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, localize, render } = require("./harness.cjs");

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const ALIAS = { graphite: "cleanpro" };
const NOW = new Date().toISOString();
const plain = (v) => JSON.parse(JSON.stringify(v));

const resolver = loadCard("taskmate-attr-resolver.js", { sandbox: { queueMicrotask: () => {} } }).window;
const inRooms = resolver.__taskmate_chore_in_rooms;

class CustomEvent { constructor(type, init) { this.type = type; this.detail = init?.detail; } }
const sandbox = { CustomEvent, setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {} };
const cardWindow = {
  __taskmate_chore_in_rooms: inRooms,
  __taskmate_rooms_field: resolver.__taskmate_rooms_field,
  __taskmate_attrs: resolver.__taskmate_attrs,
};

// ── the shared helper ───────────────────────────────────────────────────────

test("no filter shows every chore", () => {
  for (const config of [undefined, {}, { rooms: [] }, { rooms: "Kitchen" }, { rooms: null }, { rooms: ["", " ", null] }]) {
    assert.equal(inRooms({ room: "Hall" }, config), true, JSON.stringify(config));
    assert.equal(inRooms({}, config), true, JSON.stringify(config));
  }
});

test("a filter matches ignoring case and outer spaces, and leaves out chores with no room", () => {
  const config = { rooms: [" kitchen ", "Hall"] };
  assert.equal(inRooms({ room: "Kitchen" }, config), true);
  assert.equal(inRooms({ room: "HALL  " }, config), true);
  assert.equal(inRooms({ room: "Bathroom" }, config), false);
  assert.equal(inRooms({}, config), false);
  assert.equal(inRooms(undefined, config), false);
});

test("the known rooms: one of each, first spelling kept, sorted", () => {
  const rooms = resolver.__taskmate_chore_rooms;
  assert.deepEqual(plain(rooms([{ room: "Kitchen" }, {}, { room: "bathroom " }, { room: "kitchen" }, { room: " " }])), ["bathroom", "Kitchen"]);
  assert.deepEqual(plain(rooms(undefined)), []);
});

// ── chore board ─────────────────────────────────────────────────────────────

const BOARD_CHORES = [
  { id: "sink", name: "Clean sink", time_category: "morning", room: "Bathroom" },
  { id: "mirror", name: "Wipe mirror", time_category: "evening", room: "bathroom" },
  { id: "bins", name: "Empty bins", time_category: "morning", room: "Kitchen" },
  { id: "read", name: "Read a book", time_category: "anytime" },
];

function board(config = {}, window = cardWindow) {
  const Card = loadCard("taskmate-chore-board-card.js", { sandbox, window }).get("taskmate-chore-board-card");
  const card = new Card();
  card.setConfig({ entity: ENTITY, ...config });
  const item = (chore_id, status) => ({ chore_id, status, count: status === "done" ? 1 : 0, limit: 1 });
  card.hass = { language: "en", states: { [ENTITY]: { state: "ok", attributes: {
    children: [{ id: "k1", name: "Malia" }, { id: "k2", name: "Vaiha" }],
    chores: BOARD_CHORES,
    time_periods: [{ id: "morning", start: "06:00", end: "12:00" }, { id: "evening", start: "17:00", end: "21:00" }],
    chore_board: {
      board: { date: "2026-10-01", children: [
        { child_id: "k1", chores: [item("sink", "done"), item("mirror", "todo"), item("bins", "done"), item("read", "todo")] },
        { child_id: "k2", chores: [item("bins", "todo")] },
      ] },
      history: { k1: [{ date: "2026-10-01", due: 4, done: 2 }], k2: [{ date: "2026-10-01", due: 1, done: 0 }] },
    },
  } } } };
  return render(card.render()).markup;
}

test("chore board: only the chosen room's chores, and column totals that match", () => {
  const all = board();
  assert.ok(all.includes("Empty bins") && all.includes("Read a book") && all.includes("2/4"));
  const one = board({ rooms: ["Bathroom"] });
  assert.ok(one.includes("Clean sink") && one.includes("Wipe mirror"));
  assert.ok(!one.includes("Empty bins") && !one.includes("Read a book"));
  assert.ok(one.includes("1/2") && one.includes("0/0") && !one.includes("2/4"));
});

test("chore board: This week is not offered while filtered, and default_view: week shows today", () => {
  const week = localize("chore_board.this_week");
  assert.ok(board({ default_view: "week" }).includes('class="cb-week"'));
  assert.ok(board({ rooms: [] }).includes(week));
  const one = board({ rooms: ["Bathroom"], default_view: "week", show_week: true });
  assert.ok(!one.includes(week) && !one.includes('class="cb-week"'));
  assert.ok(one.includes("Clean sink"));
});

test("chore board: without the helper there is no filter", () => {
  const one = board({ rooms: ["Bathroom"] }, {});
  assert.ok(one.includes("Empty bins") && one.includes(localize("chore_board.this_week")));
});

// ── kiosk ───────────────────────────────────────────────────────────────────

function kiosk(config, { states = [] } = {}) {
  const window = { ...cardWindow, __taskmate_set_times: {
    states: (chore) => chore.times.map((time, i) => ({ time, state: states[i] || "open" })),
    layout: () => "rows",
    focus: (entries) => entries[0],
  } };
  const Card = loadCard("taskmate-kiosk-card.js", { sandbox, window }).get("taskmate-kiosk-card");
  const card = new Card();
  card.setConfig({ entity: ENTITY, ...config });
  const chore = (id, extra) => ({ id, name: id, points: 5, assigned_to: [], ...extra });
  card.hass = { language: "en", locale: { language: "en" }, states: { [ENTITY]: { state: "ok", attributes: {
    children: [{ id: "k1", name: "Malia", chore_order: ["bins", "sink"] }],
    chores: [
      chore("sink", { room: "Bathroom" }),
      chore("teeth", { room: "Bathroom", times: [{ id: "am", start: "07:00", end: "09:00" }, { id: "pm", start: "18:00", end: "20:00" }] }),
      chore("tiles", { room: "Bathroom", require_photo: true }),
      chore("bins", { room: "Kitchen" }),
      chore("photo", { room: "Kitchen", require_photo: true }),
      chore("read"),
    ],
    todays_completions: [{ id: "x", chore_id: "bins", child_id: "k1", approved: true, completed_at: NOW }],
  } } } };
  card._status = { k1: { can_act: true, has_pin: false, due: new Set(["sink", "teeth", "tiles", "photo", "read"]) } };
  return card._progress(card._children()[0].child);
}
const names = (rows) => plain(rows.map((r) => r.chore._baseId || r.chore.id));

test("kiosk: rows, child-card rows and the done/total count follow the rooms", () => {
  const all = kiosk({});
  assert.deepEqual(names(all.rows), ["bins", "sink", "teeth", "teeth", "read"]);
  assert.deepEqual(names(all.phoneRows), ["tiles", "photo"]);
  assert.deepEqual([all.done, all.total], [1, 4]);

  const bath = kiosk({ rooms: ["bathroom"] }, { states: ["done", "done"] });
  assert.deepEqual(names(bath.rows), ["sink", "teeth", "teeth"]);
  assert.deepEqual(names(bath.phoneRows), ["tiles"]);
  assert.deepEqual([bath.done, bath.total], [1, 2]);

  const garage = kiosk({ rooms: ["Garage"] });
  assert.deepEqual([garage.done, garage.total, garage.rows.length, garage.phoneRows.length], [0, 0, 0, 0]);
});

// ── child ───────────────────────────────────────────────────────────────────

const ChildCard = loadCard("taskmate-child-card.js", { window: {
  ...cardWindow,
  __taskmate_badge_id: (b) => b.badge_id,
  __taskmate_design: {
    apply: (_c, _h, config) => ALIAS[config?.card_design] || config?.card_design || "classic",
    styles: () => null, editorOptions: () => [],
  },
} }).get("taskmate-child-card");

function child({ config = {}, completions = [], kid = {} } = {}) {
  const card = new ChildCard();
  card.config = { entity: ENTITY, child_id: "k1", ...config };
  const chore = (id, extra) => ({
    id, name: `${id} chore`, points: 5, time_category: "anytime", assigned_to: [], due_days: [],
    schedule_mode: "specific_days", daily_limit: 1, ...extra,
  });
  const swap = { assignment_mode: "alternating", assignment_current_child_id: "k2" };
  card.hass = { language: "en", callService: async () => {}, states: { [ENTITY]: { state: "ok", attributes: {
    children: [{ id: "k1", name: "Mia", chore_order: [], weekly_chore_progress: {}, tomorrow: ["sink", "bins", "read"], ...kid }, { id: "k2", name: "Leo" }],
    chores: [
      chore("sink", { room: "Bathroom", depends_on: ["bins"] }),
      chore("bins", { room: "Kitchen" }),
      chore("read"),
      chore("towels", { room: "Bathroom", ...swap }),
      chore("oven", { room: "Kitchen", ...swap }),
    ],
    todays_completions: completions, chore_availability: {}, today_day_of_week: "wednesday", points_name: "Stars",
  } } } };
  const attrs = card.hass.states[ENTITY].attributes;
  return { card, attrs, kid: attrs.children[0] };
}
const tick = (chore_id, extra) => ({ id: chore_id, chore_id, child_id: "k1", points: 5, approved: true, completed_at: NOW, ...extra });

test("child: the list, tomorrow and swaps follow the rooms", () => {
  const list = ({ card, attrs, kid }) => plain(card._filterAndSortChores(attrs.chores, kid).map((c) => c.id)).sort();
  const none = child({ config: { dependency_mode: "dim" } });
  assert.deepEqual(list(none), ["bins", "read", "sink"]);
  const bath = child({ config: { dependency_mode: "dim", rooms: ["bathroom"] } });
  assert.deepEqual(list(bath), ["sink"]);

  const tomorrow = ({ card, attrs, kid }) => plain(card._tomorrowChores(kid, attrs.chores).map((c) => c.id));
  assert.deepEqual(tomorrow(none), ["sink", "bins", "read"]);
  assert.deepEqual(tomorrow(bath), ["sink"]);

  const swaps = ({ card, attrs, kid }) => render(card._renderSwappable(attrs.chores, kid, "mdi:star")).markup;
  assert.ok(swaps(none).includes("towels chore") && swaps(none).includes("oven chore"));
  assert.ok(swaps(bath).includes("towels chore") && !swaps(bath).includes("oven chore"));
});

test("child: a chore still names the chore it waits for, even one in another room", () => {
  const { card, attrs, kid } = child({ config: { dependency_mode: "dim", rooms: ["Bathroom"] } });
  assert.deepEqual(plain(card._filterAndSortChores(attrs.chores, kid)[0]._dependencyNames), ["bins chore"]);
});

for (const card_design of DESIGNS) {
  test(`child (${card_design}): an empty room is only "all done" for something ticked in that room`, () => {
    const shown = (rooms, completions, kid) => {
      const c = child({ config: { card_design, show_mood: false, ...(rooms ? { rooms } : {}) }, completions, kid });
      return render(c.card.render()).markup;
    };
    const allDone = localize("child.all_done");
    const nothing = localize("child.nothing_to_do");
    const garage = shown(["Garage"], [tick("bins")]);
    assert.ok(garage.includes(nothing) && !garage.includes(allDone));

    // A sick day hides what is still owed, so a list can be empty with ticks
    // behind it: bathroom ticks count for the bathroom, kitchen ones do not.
    const bath = child({ config: { card_design, rooms: ["Bathroom"] } });
    assert.equal(bath.card._emptyIsAllDone(bath.kid, [tick("bins")], bath.attrs.chores), false);
    assert.equal(bath.card._emptyIsAllDone(bath.kid, [tick("sink")], bath.attrs.chores), true);
    assert.equal(bath.card._emptyIsAllDone(bath.kid, [tick("sink@am", { base_chore_id: "sink" })], bath.attrs.chores), true);
    // With no filter, any tick counts, as before — a since-deleted chore's too.
    const none = child({ config: { card_design } });
    assert.equal(none.card._emptyIsAllDone(none.kid, [tick("gone")], none.attrs.chores), true);
  });
}

// ── card editors ────────────────────────────────────────────────────────────

for (const [name, schemaFn] of [["chore-board", "_buildSchema"], ["kiosk", "_schema"], ["child", "_buildSchema"]]) {
  test(`${name} editor: rooms picker lists the rooms in use, saves a choice and drops an empty one`, () => {
    const Editor = loadCard(`taskmate-${name}-card.js`, { sandbox, window: cardWindow }).get(`taskmate-${name}-card-editor`);
    const el = new Editor();
    // The chores live on their own sensor, not on the overview entity.
    el.hass = { language: "en", callWS: async () => ({}), states: {
      [ENTITY]: { attributes: { children: [] } },
      "sensor.taskmate_chores": { attributes: { chores: [{ room: "Kitchen" }, { room: "Bathroom" }, {}] } },
    } };
    el.setConfig({ entity: ENTITY, rooms: ["Attic", "kitchen"] });
    const field = el[schemaFn]().find((f) => f.name === "rooms");
    const { options, ...select } = plain(field.selector.select);
    assert.deepEqual(select, { multiple: true, custom_value: true, mode: "dropdown" });
    assert.deepEqual(options.map((o) => o.value), ["Attic", "Bathroom", "Kitchen"]);
    assert.equal(el._computeLabel(field), "Rooms");
    assert.match(el._computeHelper(field), name === "chore-board" ? /This week is hidden/ : /^Only chores in these rooms are shown\. Leave empty for all\.$/);

    const sent = [];
    el.dispatchEvent = (e) => sent.push(e.detail.config);
    el._formChanged({ detail: { value: { rooms: ["Hall"] } } });
    el._formChanged({ detail: { value: { rooms: [] } } });
    assert.deepEqual(plain(sent[0].rooms), ["Hall"]);
    assert.ok(!("rooms" in sent[1]));
  });
}

// ── admin panel ─────────────────────────────────────────────────────────────

const Panel = loadCard("taskmate-panel.js").get("taskmate-panel");

function panel(chores) {
  const p = Object.create(Panel.prototype);
  Object.assign(p, {
    _state: { chores, children: [], settings: {} }, _filter: "", _choreSort: null, _choreFilt: {},
    _bulkSel: new Set(), _calls: [], _toasts: [],
    _render() {}, _closeDialog() {}, _syncIconPickers() {}, async _fetchState() {},
    _showToast(kind, text) { this._toasts.push([kind, text]); },
    async _callWS(msg) { this._calls.push(plain(msg)); return { ok: true, res: {} }; },
    _openDialog(d) { this._dialog = d; },
    _ensureHaTags: async () => {},
    _t: (k) => localize(k), _tn: (k) => localize(k),
  });
  return p;
}

const PANEL_CHORES = [
  { id: "1", name: "Sink", room: "Bathroom" },
  { id: "2", name: "Bins", room: "Kitchen" },
  { id: "3", name: "Mirror", room: " bathroom" },
  { id: "4", name: "Read" },
  { id: "5", name: "Odd", room: "none" },
  { id: "6", name: "Sly", room: "<img src=x>" },
];

test("panel: saving a chore sends its room, and clearing it sends an empty one", async () => {
  const p = panel(PANEL_CHORES.map((c) => ({ ...c, points: 1, assigned_to: [], schedule_mode: "specific_days", assignment_mode: "everyone" })));
  p._openChoreDialog("1");
  assert.equal(p._dialog.data.room, "Bathroom");
  p._dialog.data.room = "  Hall ";
  await p._doSaveChore();
  p._dialog.data.room = "";
  await p._doSaveChore();
  assert.deepEqual(p._calls.map((c) => [c.type, c.room]), [["taskmate/update_chore", "Hall"], ["taskmate/update_chore", ""]], JSON.stringify(p._toasts));
  p._openChoreDialog();
  assert.equal(p._dialog.data.room, "");
});

test("panel: bulk add sends the room", async () => {
  const p = panel(PANEL_CHORES);
  p._openBulkAddDialog();
  Object.assign(p._dialog.data, { chore_names: "One\nTwo", room: " Hall " });
  await p._doSaveBulkChores();
  assert.equal(p._calls[0].room, "Hall");
});

test("panel: Edit selected sends the room only when switched on, and empty clears it", () => {
  const p = panel(PANEL_CHORES);
  p._bulkSel = new Set(["1", "2"]);
  p._openBulkEditDialog();
  const d = p._dialog.data;
  assert.equal(d.ch_room, false);
  assert.deepEqual(plain(p._bulkEditChanges(d)), {});
  assert.deepEqual(plain(p._bulkEditChanges({ ...d, ch_room: true, room: " Hall " })), { room: "Hall" });
  assert.deepEqual(plain(p._bulkEditChanges({ ...d, ch_room: true, room: "" })), { room: "" });
});

test("panel: the room filter, with no-room chores and a room that is called none", () => {
  const p = panel(PANEL_CHORES);
  const options = plain(p._roomFilterOptions(PANEL_CHORES));
  assert.deepEqual(options.map((o) => o.l), [localize("panel.chore_filt_no_room"), "<img src=x>", "Bathroom", "Kitchen", "none"]);
  assert.equal(new Set(options.map((o) => o.v)).size, options.length);
  const ids = (label) => {
    p._choreFilt = { room: options.filter((o) => o.l === label).at(-1).v };
    return PANEL_CHORES.filter((c) => p._choreMatchesFilters(c)).map((c) => c.id);
  };
  assert.deepEqual(ids("Bathroom"), ["1", "3"]);
  assert.deepEqual(ids("none"), ["5"]);
  assert.deepEqual(ids(localize("panel.chore_filt_no_room")), ["4"]);
});

test("panel: the filter only shows once a chore has a room, and room text is escaped", () => {
  const bar = (chores) => panel(chores)._renderChoreFilters(chores, chores.length);
  assert.ok(!bar([{ id: "4", name: "Read" }]).includes('data-chore-filt="room"'));
  const shown = bar(PANEL_CHORES);
  assert.ok(shown.includes('data-chore-filt="room"') && !shown.includes("<img"));

  const p = panel(PANEL_CHORES);
  const row = (id) => p._renderChoreRow(PANEL_CHORES.find((c) => c.id === id), {});
  assert.match(row("1"), /tm-room-pill[^>]*>.*Bathroom</);
  assert.ok(!row("4").includes("tm-room-pill"));
  assert.ok(!row("6").includes("<img"));
  const field = p._roomField('"><b>');
  assert.match(field, /<datalist id="tm-suggest-room">.*Bathroom.*<\/datalist>/s);
  assert.ok(field.includes('list="tm-suggest-room"') && field.includes('maxlength="40"'));
  assert.ok(!field.includes("<b>") && !field.includes("<img"));
  // Every other field is written exactly as before.
  assert.ok(!/list=|maxlength|datalist/.test(p._field("Name", "name", "x")));
});

test("panel: a filter for a room that no chore has any more is dropped", () => {
  const p = panel([{ id: "1", name: "Sink", room: "Hall" }]);
  p._choreFilt = { room: "room:bathroom", status: "enabled" };
  p._renderChoresTab();
  assert.deepEqual(plain(p._choreFilt), { room: "", status: "enabled" });
  p._choreFilt = { room: "room:hall" };
  p._renderChoresTab();
  assert.equal(p._choreFilt.room, "room:hall");
});

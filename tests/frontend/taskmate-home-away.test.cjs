// Home and away: the pattern editor in the admin panel, the week planner's
// greyed away days and the "Back on …" strip on the child card.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);

const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");

// 2026-11-02 is a Monday; "today" is Tuesday 3 Nov.
const MON = "2026-11-02";
const TUE = "2026-11-03";
const WED = "2026-11-04";
const THU = "2026-11-05";
const TODAY = TUE;

function panel({ homeAway = {}, chores = [] } = {}) {
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => localize(key, params);
  p._hass = { locale: { language: "en-GB" } };
  p._scope = "";
  p._state = {
    children: [
      { id: "malia", name: "Malia", color: "#e53935" },
      { id: "vaiha", name: "Vaiha", color: "#1e88e5" },
    ],
    chores,
    chore_display_order: [],
    settings: { points_name: "Stars" },
    home_away: homeAway,
  };
  p._plTodayIso = () => TODAY;
  p._esc = (s) => String(s);
  p._fmtNum = (n) => String(n);
  p._render = () => { p.renders = (p.renders || 0) + 1; };
  p._toasts = [];
  p._showToast = (kind, text) => p._toasts.push({ kind, text });
  p._openDialog = (d) => { p._dialog = d; };
  p._closeDialog = () => { p._dialog = null; };
  p._haFocus = (sel) => { p.focused = sel; };
  p._fetchState = async () => {};
  return p;
}

// A day button as the click handler sees it.
function dayButton(week, day) {
  const attrs = {};
  const classes = new Set();
  return {
    dataset: { week: String(week), day: String(day) },
    classList: { toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)) },
    setAttribute: (k, v) => { attrs[k] = v; },
    attrs, classes, innerHTML: "",
  };
}

// ── The editor ──────────────────────────────────────────────────────────────

test("opening it for a child with no schedule starts switched off, on this week", () => {
  const p = panel();
  p._homeAwayClick("homeaway-open", { dataset: { id: "malia" } });
  const d = p._dialog.data;
  assert.equal(p._dialog.kind, "home-away");
  assert.equal(d.enabled, false);
  assert.equal(d.start, MON);
  same(d.away, [[], [], [], []]);
  // Switched off, the pattern stays out of the way.
  assert.doesNotMatch(p._renderHomeAwayDialog(), /tm-ha-days/);
});

test("the editor shows one row of seven real buttons per week", () => {
  const p = panel({ homeAway: { malia: { enabled: true, start: MON, away: [[0, 1], [4, 5, 6]], swaps: { [THU]: "away" } } } });
  p._homeAwayClick("homeaway-open", { dataset: { id: "malia" } });
  const html = p._renderHomeAwayDialog();
  assert.equal((html.match(/class="tm-ha-days"/g) || []).length, 2);
  assert.equal((html.match(/<button type="button" class="tm-ha-day /g) || []).length, 14);
  assert.equal((html.match(/aria-pressed="true"/g) || []).length, 5);
  // Each day says what it is in words, not just colour.
  assert.match(html, /aria-label="Monday, Week 1: Away"/);
  assert.match(html, /aria-label="Wednesday, Week 1: Here"/);
  assert.match(html, /aria-label="Sunday, Week 2: Away"/);
  // The swap is listed with a labelled remove button.
  assert.match(html, /5 Nov: away instead of here/);
  assert.match(html, /data-act="homeaway-swap-remove" data-iso="2026-11-05"/);
});

test("toggling a day updates the button in place and never redraws", () => {
  const p = panel({ homeAway: { malia: { enabled: true, start: MON, away: [[0]], swaps: {} } } });
  p._homeAwayClick("homeaway-open", { dataset: { id: "malia" } });
  const btn = dayButton(0, 2);
  assert.equal(p._homeAwayClick("homeaway-day", btn), true);
  same(p._dialog.data.away[0], [0, 2]);
  assert.equal(btn.attrs["aria-pressed"], "true");
  assert.equal(btn.attrs["aria-label"], "Wednesday, Week 1: Away");
  assert.ok(btn.classes.has("tm-ha-away") && !btn.classes.has("tm-ha-here"));
  assert.match(btn.innerHTML, /mdi:bag-suitcase-outline/);
  p._homeAwayClick("homeaway-day", btn);
  same(p._dialog.data.away[0], [0]);
  assert.equal(btn.attrs["aria-pressed"], "false");
  assert.match(btn.innerHTML, /mdi:home"/);
  assert.equal(p.renders || 0, 0, "keyboard focus stays on the day");
});

test("a swap flips whatever the pattern says for that day", () => {
  const p = panel({ homeAway: { malia: { enabled: true, start: MON, away: [[1, 2]], swaps: {} } } });
  p._homeAwayClick("homeaway-open", { dataset: { id: "malia" } });
  const d = p._dialog.data;
  d.swap_date = WED;
  p._homeAwayClick("homeaway-swap-add", {});
  d.swap_date = THU;
  p._homeAwayClick("homeaway-swap-add", {});
  same(d.swaps, { [WED]: "here", [THU]: "away" });
  assert.equal(d.swap_date, "");
  assert.match(p.focused, /swap_date/, "focus goes back to the date box");
  p._homeAwayClick("homeaway-swap-remove", { dataset: { iso: WED } });
  same(d.swaps, { [THU]: "away" });
});

test("a swap needs a day in range", () => {
  const p = panel();
  p._homeAwayClick("homeaway-open", { dataset: { id: "malia" } });
  for (const bad of ["", "2026-10-01", "2028-01-01"]) {
    p._dialog.data.swap_date = bad;
    p._homeAwayClick("homeaway-swap-add", {});
  }
  same(p._dialog.data.swaps, {});
  assert.equal(p._toasts.length, 3);
  assert.equal(p._toasts[0].text, localize("panel.home_away_swap_bad_date"));
});

test("saving sends the chosen weeks, a Monday start and only swaps that still differ", async () => {
  const p = panel({ homeAway: { malia: { enabled: true, start: MON, away: [[1, 2], [0], [3]], swaps: { [WED]: "here", [THU]: "away" } } } });
  p._homeAwayClick("homeaway-open", { dataset: { id: "malia" } });
  const d = p._dialog.data;
  d.weeks = "2";
  d.start = THU;
  // Wednesday is set back to "here" in the pattern: its swap now says nothing.
  d.away[0] = [1];
  let sent = null;
  p._callWS = async (msg) => { sent = msg; return { ok: true, res: {} }; };
  await p._saveHomeAway();
  same(sent, { type: "taskmate/home_away/set", child_id: "malia", enabled: true, start: MON, away: [[1], [0]], swaps: { [THU]: "away" } });
  assert.equal(p._dialog, null);
  assert.equal(p._toasts[0].text, localize("panel.home_away_saved", { name: "Malia" }));
});

test("a refused save keeps the editor open", async () => {
  const p = panel();
  p._homeAwayClick("homeaway-open", { dataset: { id: "malia" } });
  p._callWS = async () => ({ ok: false, err: "nope" });
  await p._saveHomeAway();
  assert.ok(p._dialog);
  same(p._toasts, [{ kind: "err", text: "nope" }]);
});

test("the pattern check matches the backend: nothing before the start, weeks repeat", () => {
  const p = panel();
  const d = { start: THU, weeks: "2", away: [[1], [0], [], []] };
  assert.equal(p._haPatternAway(d, TUE), true);
  assert.equal(p._haPatternAway(d, "2026-10-27"), false, "before week 1");
  assert.equal(p._haPatternAway(d, "2026-11-09"), true, "week 2 Monday");
  assert.equal(p._haPatternAway(d, "2026-11-10"), false);
  assert.equal(p._haPatternAway(d, "2026-11-17"), true, "round to week 1 again");
});

// ── Week planner ────────────────────────────────────────────────────────────

function plannerHtml({ away, scope = "" }) {
  const p = panel({ chores: [
    { id: "walk", name: "Walk dog", points: 5, schedule_mode: "specific_days", due_days: [], assigned_to: ["malia"], assignment_mode: "everyone" },
    { id: "bins", name: "Bins", points: 5, schedule_mode: "specific_days", due_days: [], assigned_to: [], assignment_mode: "everyone" },
  ] });
  p._childColor = () => "#999";
  p._scopeId = () => scope;
  p._scope = scope;
  p._sortChoresByDisplayOrder = (c) => c;
  p._pointsName = () => "Stars";
  p._mdi = (i) => `<ha-icon icon="${i}"></ha-icon>`;
  p._plS().picks[MON] = {};
  p._plS().away[MON] = away;
  const html = p._renderPlannerTab();
  return (iso) => html.split(`data-pl-drop="day" data-iso="${iso}"`)[0].split("<section").pop()
    + html.split(`data-pl-drop="day" data-iso="${iso}"`)[1].split("</section>")[0];
}

test("planner: with no schedules nothing is greyed", () => {
  const day = plannerHtml({ away: {} });
  assert.doesNotMatch(day(WED), /tm-pl-away|tm-pl-kidaway/);
});

test("planner: an away child is marked on the day and their own chores dim", () => {
  const day = plannerHtml({ away: { [WED]: ["malia"] } });
  const wed = day(WED);
  assert.match(wed, /tm-pl-kidaway/);
  assert.match(wed, /Malia: Away/);
  // Malia's own chore is dimmed; the one her sister can still do is not.
  assert.match(wed, /tm-pl-card\s+tm-pl-series\s+tm-pl-dim[^>]*data-id="walk"/);
  assert.doesNotMatch(wed, /tm-pl-dim[^>]*data-id="bins"/);
  // One of two children away does not grey the whole day.
  assert.doesNotMatch(wed, /class="tm-pl-day[^"]*tm-pl-away/);
  assert.doesNotMatch(day(THU), /tm-pl-kidaway|tm-pl-dim/);
});

test("planner: the day is greyed and labelled when everyone is away", () => {
  const day = plannerHtml({ away: { [WED]: ["malia", "vaiha"] } });
  assert.match(day(WED), /class="tm-pl-day[^"]*tm-pl-away/);
  assert.match(day(WED), /tm-pl-awaytag/);
  assert.doesNotMatch(day(THU), /tm-pl-away/);
});

// ── Child card ──────────────────────────────────────────────────────────────

const ChildCard = loadCard("taskmate-child-card.js").get("taskmate-child-card");
const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const isoIn = (days) => {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

function childCard({ child = {}, design = "classic", completions = [] } = {}) {
  const card = new ChildCard();
  card.setConfig({ entity: ENTITY, child_id: "kid1", card_design: design });
  card.hass = {
    states: { [ENTITY]: { state: "ok", attributes: {
      children: [{ id: "kid1", name: "Mia", chore_order: [], ...child }],
      chores: [
        { id: "a", name: "Bins", points: 5, time_category: "anytime", assigned_to: [], due_days: [], schedule_mode: "specific_days", assignment_mode: "everyone" },
        { id: "b", name: "Plants", points: 5, time_category: "anytime", assigned_to: [], due_days: [], schedule_mode: "specific_days", assignment_mode: "everyone" },
      ],
      todays_completions: completions, chore_availability: {}, today_day_of_week: "wednesday", points_icon: "mdi:star",
    } } },
    callService: async () => {},
  };
  card._loading = {};
  card._optimisticCompletions = {};
  card._playSound = () => {};
  card._spawnConfetti = () => {};
  return card;
}

for (const design of DESIGNS) {
  test(`child card: ${design} says away today and when they are back`, () => {
    const { markup } = render(childCard({ design, child: { away_today: isoIn(1) } }).render());
    assert.ok(markup.includes(localize("child.away_title")));
    assert.ok(markup.includes(localize("child.away_back_tomorrow")));
  });
}

test("child card: nothing shows when the child is home", () => {
  const { markup } = render(childCard().render());
  assert.ok(!markup.includes(localize("child.away_title")));
  assert.doesNotMatch(markup, /tm-care-away"/);
  assert.match(markup, /Plants/);
});

test("child card: back within the week names the weekday, later a date", () => {
  const card = childCard();
  const weekday = new Date(`${isoIn(3)}T12:00:00`).toLocaleDateString("en", { weekday: "long" });
  assert.equal(card._awayBackText(isoIn(3)), localize("child.away_back_on", { day: weekday }));
  assert.match(card._awayBackText(isoIn(20)), /\d/);
  assert.equal(card._awayBackText(""), "");
  assert.equal(card._awayBackText(isoIn(0)), "");
});

test("child card: away with no day to promise still says away", () => {
  const { markup } = render(childCard({ child: { away_today: true } }).render());
  assert.ok(markup.includes(localize("child.away_title")));
  assert.ok(!markup.includes(localize("child.away_back_tomorrow")));
});

test("child card: open chores leave the list, done ones stay for undo, never 'all done'", () => {
  const done = { chore_id: "a", child_id: "kid1", approved: true, completed_at: new Date().toISOString() };
  const card = childCard({ child: { away_today: isoIn(2) }, completions: [done] });
  const { markup } = render(card.render());
  assert.match(markup, /Bins/);
  assert.doesNotMatch(markup, /Plants/);
  assert.equal(card._allDoneToday([], { away_today: true }, []), false);
});

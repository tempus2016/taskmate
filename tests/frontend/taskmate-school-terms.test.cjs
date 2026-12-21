// School terms: a chore set to "term time only" or "school holidays only".
// The backend decides today (through the availability matrix every card
// already reads). The calendar card and the admin panel's week planner place
// chores on other days themselves, so they get the holiday dates and mirror
// the rule: nothing is hidden until the feature is set up.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, localize } = require("./harness.cjs");

const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);

// Christmas 2026: Sat 19 Dec to Mon 4 Jan. 14 to 20 Dec is a Monday-to-Sunday week.
const SPANS = [["2026-12-19", "2027-01-04"]];
const WEEK = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20"];
const DOW = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];

const daily = (extra = {}) => ({ id: "bag", name: "Pack school bag", points: 5, schedule_mode: "specific_days", due_days: [], assigned_to: [], ...extra });

// ── Calendar card ───────────────────────────────────────────────────────────

const Cal = loadCard("taskmate-calendar-card.js").get("taskmate-calendar-card");

function calendarDays(chore, spans) {
  const card = new Cal();
  card._schoolHolidays = spans;
  return WEEK.filter((iso, i) => card._isChoreScheduledOn(chore, DOW[i], new Date(`${iso}T12:00:00Z`), "2026-12-14", "UTC"));
}

test("calendar card — a term-time chore stops when the holiday starts", () => {
  same(calendarDays(daily({ term_mode: "term" }), SPANS), WEEK.slice(0, 5));
});

test("calendar card — a holidays-only chore starts when the holiday starts", () => {
  same(calendarDays(daily({ term_mode: "holidays" }), SPANS), WEEK.slice(5));
});

test("calendar card — a chore with no choice is on every day", () => {
  same(calendarDays(daily(), SPANS), WEEK);
  same(calendarDays(daily({ term_mode: "" }), SPANS), WEEK);
});

test("calendar card — without the dates on the sensor nothing is hidden", () => {
  same(calendarDays(daily({ term_mode: "term" }), undefined), WEEK);
  same(calendarDays(daily({ term_mode: "holidays" }), undefined), WEEK);
});

test("calendar card — an occurrence moved onto a holiday stays off", () => {
  const moved = daily({ term_mode: "term", due_days: ["monday"], moved_occurrences: { "2026-12-14": "2026-12-19" } });
  same(calendarDays(moved, SPANS), []);
});

test("calendar card — the holiday's first and last day both count", () => {
  const card = new Cal();
  card._schoolHolidays = SPANS;
  const c = daily({ term_mode: "term" });
  assert.equal(card._schoolTermHides(c, "2026-12-18"), false);
  assert.equal(card._schoolTermHides(c, "2026-12-19"), true);
  assert.equal(card._schoolTermHides(c, "2027-01-04"), true);
  assert.equal(card._schoolTermHides(c, "2027-01-05"), false);
});

// ── Admin panel: week planner and Settings ──────────────────────────────────

const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");

function panel(schoolTerms, settings = {}) {
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => localize(key, params);
  p._hass = { locale: { language: "en-GB" } };
  p._state = { children: [], chores: [], settings: { points_name: "Stars", ...settings } };
  if (schoolTerms) p._state.school_terms = schoolTerms;
  return p;
}

const plannerDays = (p, c) => WEEK.filter(iso => p._plOccurs(c, iso, "2026-12-14"));

test("week planner — follows the holidays the backend sends", () => {
  const p = panel({ configured: true, spans: SPANS });
  same(plannerDays(p, daily({ term_mode: "term" })), WEEK.slice(0, 5));
  same(plannerDays(p, daily({ term_mode: "holidays" })), WEEK.slice(5));
  same(plannerDays(p, daily()), WEEK);
});

test("week planner — nothing is hidden until school terms are set up", () => {
  same(plannerDays(panel(null), daily({ term_mode: "holidays" })), WEEK);
  same(plannerDays(panel({ configured: false, spans: [] }), daily({ term_mode: "holidays" })), WEEK);
});

test("settings — the section lists the saved holidays and the calendar's", () => {
  const p = panel(
    {
      configured: true,
      holiday: null,
      spans: SPANS,
      calendar: { entity_id: "calendar.school", ok: true, holidays: [{ name: "February break", start: "2027-02-13", end: "2027-02-21" }] },
    },
    { school_holidays: [{ id: "x", name: "Christmas", start: "2026-12-19", end: "2027-01-04" }], school_calendar: "calendar.school" },
  );
  p._esc = (v) => String(v ?? "");
  p._haTodayKey = () => "2026-12-17";
  p._entityPickerField = (label, field, value) => `<picker data-field="${field}" data-value="${value}">${label}</picker>`;
  p._fmtIsoDate = (iso) => iso;
  const html = p._renderSchoolTermsSection();
  assert.match(html, /School terms/);
  assert.match(html, /value="Christmas"/);
  assert.match(html, /value="2026-12-19"/);
  assert.match(html, /In 2 days/);
  assert.match(html, /data-field="school_calendar" data-value="calendar\.school"/);
  assert.match(html, /February break/);
  assert.match(html, /Today: term time/);
  assert.doesNotMatch(html, /can't be read/);
});

test("settings — says so when the calendar can't be read", () => {
  const p = panel(
    { configured: true, holiday: { name: "Christmas" }, spans: SPANS, calendar: { entity_id: "calendar.school", ok: false, holidays: [] } },
    { school_calendar: "calendar.school" },
  );
  p._esc = (v) => String(v ?? "");
  p._haTodayKey = () => "2026-12-20";
  p._entityPickerField = () => "";
  const html = p._renderSchoolTermsSection();
  assert.match(html, /can't be read right now/);
  assert.match(html, /No school holidays entered yet/);
  assert.match(html, /Today: school holiday/);
});

test("settings — the tag: on now, tomorrow, in N days, or nothing", () => {
  const p = panel(null);
  p._esc = (v) => String(v ?? "");
  p._haTodayKey = () => "2026-12-18";
  assert.match(p._schoolWhenTag("2026-12-19", "2027-01-04"), /Tomorrow/);
  assert.match(p._schoolWhenTag("2026-12-21", "2027-01-04"), /In 3 days/);
  assert.match(p._schoolWhenTag("2026-12-01", "2026-12-18"), /On now/);
  assert.equal(p._schoolWhenTag("2026-10-01", "2026-10-09"), "", "over");
  assert.equal(p._schoolWhenTag("2027-03-01", "2027-03-09"), "", "more than a month away");
  assert.equal(p._schoolWhenTag("", ""), "", "a row still being typed");
});

// ── Today's list on the cards ───────────────────────────────────────────────
// Found on a real Home Assistant: a "term time only" chore stayed on the child
// card in the holidays. The cards only ask the availability matrix about
// recurring chores; an every-day chore is on unless the chore record says
// `occ_today: false`. So the backend sets that flag on a chore its "School
// terms" choice takes off today (tests/test_school_terms.py pins that), and
// these pin that each card's today list drops such a chore. The chores below
// are exactly what the sensors publish on a school holiday.

const { render } = require("./harness.cjs");

const ENTITY = "sensor.taskmate_overview";
const KID = { id: "kid1", name: "Mia", points: 0, chore_order: [] };
const base = { points: 5, time_category: "anytime", assigned_to: ["kid1"], schedule_mode: "specific_days", daily_limit: 1 };
const TERM_CHORE = { ...base, id: "term", name: "Sim term chore", term_mode: "term", occ_today: false };
const HOLIDAY_CHORE = { ...base, id: "hol", name: "Sim holiday chore", term_mode: "holidays" };
const HOLIDAY_ATTRS = {
  children: [KID],
  chores: [TERM_CHORE, HOLIDAY_CHORE],
  todays_completions: [],
  chore_availability: { term: { kid1: false }, hol: { kid1: true } },
  school_holidays: SPANS,
  today_day_of_week: "saturday",
  points_icon: "mdi:star",
  points_name: "Stars",
};

const ChildCard = loadCard("taskmate-child-card.js", {
  window: { __taskmate_badge_id: (b) => b.badge_id },
}).get("taskmate-child-card");

function childCard(config = {}) {
  const card = new ChildCard();
  card.setConfig({ entity: ENTITY, child_id: "kid1", ...config });
  card.hass = { states: { [ENTITY]: { state: "ok", attributes: JSON.parse(JSON.stringify(HOLIDAY_ATTRS)) } } };
  card._loading = {};
  card._optimisticCompletions = {};
  return card;
}

test("child card — on a holiday only the holidays chore is in today's list", () => {
  for (const mode of ["hide", "dim", "show"]) {
    const card = childCard({ due_days_mode: mode, recurrence_done_mode: "dim" });
    const shown = card._filterAndSortChores(card.hass.states[ENTITY].attributes.chores, KID);
    same(shown.map((c) => c.id), ["hol"], mode);
  }
});

for (const design of ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"]) {
  test(`child card — ${design} leaves the term-time chore off in the holidays`, () => {
    const markup = render(childCard({ card_design: design }).render()).markup;
    assert.match(markup, /Sim holiday chore/);
    assert.doesNotMatch(markup, /Sim term chore/);
  });
}

test("overview card — counts only the holidays chore", () => {
  const Overview = loadCard("taskmate-overview-card.js").get("taskmate-overview-card");
  const card = new Overview();
  same(card._childChoresToday(KID, HOLIDAY_ATTRS.chores, HOLIDAY_ATTRS).map((c) => c.id), ["hol"]);
});

test("parent dashboard — the term-time chore is not in today's total", () => {
  const Dash = loadCard("taskmate-parent-dashboard-card.js").get("taskmate-parent-dashboard-card");
  const card = new Dash();
  assert.equal(card._designChildProgress(KID, HOLIDAY_ATTRS.chores, [], HOLIDAY_ATTRS).total, 1);
});

test("sticker chart — only the holidays chore gets a tile", () => {
  class CustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } }
  const Chart = loadCard("taskmate-sticker-chart-card.js", { topLevelAwait: true, sandbox: { CustomEvent } }).get("taskmate-sticker-chart-card");
  const card = new Chart();
  card.setConfig({ entity: ENTITY, child_id: "kid1" });
  same(card._todaysChores(KID, HOLIDAY_ATTRS).map((r) => (r.chore || r).id), ["hol"]);
});

test("routine card — only the holidays chore is a step", () => {
  class CustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } }
  const Routine = loadCard("taskmate-routine-card.js", { sandbox: { CustomEvent } }).get("taskmate-routine-card");
  const card = new Routine();
  card.setConfig({ entity: ENTITY, child_id: "kid1" });
  card.hass = { states: { [ENTITY]: { state: "ok", attributes: HOLIDAY_ATTRS } } };
  const markup = render(card.render()).markup;
  assert.match(markup, /Sim holiday chore/);
  assert.doesNotMatch(markup, /Sim term chore/);
});

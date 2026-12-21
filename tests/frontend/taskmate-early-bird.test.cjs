"use strict";
// Early-bird bonus: a chore with early_bird_time + early_bird_points carries
// a "🐦 +3 before 08:00" tag on the child card (every design), the kiosk and
// the chore board. The tag is there while the bonus can still be had: until
// the time passes on Home Assistant's clock, and not once the child has
// ticked the chore today.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const ALIAS = { graphite: "cleanpro" };

// A time zone where it is not the last minute of the day, so 23:59 is still
// to come whenever the suite runs; 00:00 has always passed.
const TZ = new Date().getUTCHours() === 23 ? "Pacific/Honolulu" : "UTC";
const STILL_TO_COME = "23:59";
const PASSED = "00:00";
const TAG = localize("child.early_bird_tag", { points: 3, time: STILL_TO_COME });

function minutesLeft(now = new Date()) {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "numeric", minute: "numeric", hourCycle: "h23" }).formatToParts(now);
  const get = (t) => Number(parts.find((p) => p.type === t).value);
  return 23 * 60 + 59 - ((get("hour") % 24) * 60 + get("minute"));
}

function chore(extra = {}) {
  return {
    id: "bed", name: "Make your bed", points: 5, time_category: "anytime", assigned_to: [], due_days: [],
    schedule_mode: "specific_days", daily_limit: 1, early_bird_time: STILL_TO_COME, early_bird_points: 3, ...extra,
  };
}

// ── child card ────────────────────────────────────────────────────────────

const { get: childGet } = loadCard("taskmate-child-card.js", {
  window: {
    __taskmate_badge_id: (b) => b.badge_id,
    __taskmate_design: {
      apply: (_card, _hass, config) => ALIAS[config?.card_design || "classic"] || config?.card_design || "classic",
      styles: () => null,
      editorOptions: () => [],
    },
  },
});
const ChildCard = childGet("taskmate-child-card");

function childMarkup({ chores, completions = [], design }) {
  const card = new ChildCard();
  card.config = { entity: ENTITY, child_id: "kid1", card_design: design };
  card.hass = {
    config: { time_zone: TZ },
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [{ id: "kid1", name: "Mia", chore_order: [], weekly_chore_progress: {} }],
          chores, todays_completions: completions, chore_availability: {}, today_day_of_week: "wednesday",
        },
      },
    },
  };
  card._loading = {};
  card._optimisticCompletions = {};
  return render(card.render()).markup;
}

for (const design of DESIGNS) {
  test(`child card — ${design} shows the early-bird tag until its time passes`, () => {
    const live = childMarkup({ chores: [chore(), chore({ id: "cat", name: "Feed the cat", early_bird_time: undefined, early_bird_points: undefined })], design });
    assert.equal((live.match(/tm-early-bird/g) || []).length, 1, "only the chore with a bonus");
    assert.ok(live.includes(`🐦 ${TAG}`), "says how much and by when");
    const gone = childMarkup({ chores: [chore({ early_bird_time: PASSED })], design });
    assert.ok(!gone.includes("tm-early-bird"), "the tag goes once the time has passed");
  });

  test(`child card — ${design} drops the tag once the chore is ticked`, () => {
    const done = childMarkup({
      chores: [chore()],
      completions: [{ id: "c1", chore_id: "bed", child_id: "kid1", approved: false, completed_at: new Date().toISOString() }],
      design,
    });
    assert.ok(!done.includes("tm-early-bird"));
  });

  test(`child card — ${design} drops the tag on a second go at a several-a-day chore`, () => {
    const again = childMarkup({
      chores: [chore({ daily_limit: 3 })],
      completions: [{ id: "c1", chore_id: "bed", child_id: "kid1", approved: true, completed_at: new Date().toISOString() }],
      design,
    });
    assert.ok(!again.includes("tm-early-bird"), "the day's bonus is already used");
  });
}

test("child card — no bonus set means no tag and no timer", () => {
  const markup = childMarkup({ chores: [chore({ early_bird_time: undefined, early_bird_points: undefined })] });
  assert.ok(!markup.includes("tm-early-bird"));
  const half = childMarkup({ chores: [chore({ early_bird_points: 0 })] });
  assert.ok(!half.includes("tm-early-bird"));
});

test("child card — the last hour counts down, earlier it does not", () => {
  const left = minutesLeft();
  const markup = childMarkup({ chores: [chore()] });
  const countdown = localize("child.deadline_minutes", { mins: left });
  if (left <= 60) assert.ok(markup.includes(`${TAG} · ${countdown}`));
  else assert.ok(!markup.includes(`${TAG} · `), "more than an hour to go: just the tag");
});

test("child card — the clock is Home Assistant's, not the browser's", () => {
  // Two zones exactly twelve hours apart: at any instant it is before noon
  // in one and past it in the other, whatever the machine's own zone.
  const shown = (zone) => {
    const card = new ChildCard();
    card.config = { entity: ENTITY, child_id: "kid1" };
    card.hass = { config: { time_zone: zone }, states: {} };
    return render(card._renderEarlyBirdTag(chore({ early_bird_time: "12:00" }), "x")).markup.includes("tm-early-bird");
  };
  assert.notEqual(shown("Etc/GMT"), shown("Etc/GMT-12"));
});

// ── kiosk ─────────────────────────────────────────────────────────────────

const kiosk = loadCard("taskmate-kiosk-card.js", {
  sandbox: {
    CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
  },
});
const KioskCard = kiosk.get("taskmate-kiosk-card");

async function kioskMarkup(chores, completions = []) {
  const card = new KioskCard();
  card.setConfig({ entity: ENTITY });
  card.hass = {
    locale: { language: "en" },
    config: { time_zone: TZ },
    callService: async () => {},
    callWS: async (msg) => {
      if (msg.type === "taskmate/kiosk/status") {
        return { children: [{ id: "kid1", has_pin: false, can_act: true, due: chores.map((c) => c.id) }] };
      }
      throw new Error(`unexpected ${msg.type}`);
    },
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [{ id: "kid1", name: "Mia", points: 10, chore_order: [] }],
          chores, todays_completions: completions, rewards: [], points_icon: "mdi:star",
        },
      },
    },
  };
  await card._refreshStatus();
  card._openKid(card._entry("kid1"));
  return render(card.render()).markup;
}

test("kiosk — a to-do chore carries the early-bird tag until its time passes", async () => {
  const live = await kioskMarkup([chore(), chore({ id: "cat", name: "Feed the cat", early_bird_points: 0 })]);
  assert.equal((live.match(/km-early-bird-tag/g) || []).length, 1);
  assert.ok(live.includes(`🐦 ${TAG}`));
  const gone = await kioskMarkup([chore({ early_bird_time: PASSED })]);
  assert.ok(!gone.includes("km-early-bird-tag"));
});

test("kiosk — a ticked chore carries no early-bird tag", async () => {
  const done = await kioskMarkup([chore()],
    [{ id: "c1", chore_id: "bed", child_id: "kid1", approved: false, completed_at: new Date().toISOString() }]);
  assert.ok(!done.includes("km-early-bird-tag"));
});

// ── chore board ───────────────────────────────────────────────────────────

function boardMarkup(chores, items) {
  const loaded = loadCard("taskmate-chore-board-card.js", {
    sandbox: {
      CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
      setInterval: () => 0, clearInterval: () => {},
    },
  });
  const card = new (loaded.get("taskmate-chore-board-card"))();
  card.setConfig({ entity: ENTITY });
  card.hass = {
    language: "en",
    config: { time_zone: TZ },
    callService: async () => {},
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [{ id: "kid1", name: "Mia" }],
          chores, time_periods: [], todays_completions: [],
          chore_board: { board: { date: "2026-10-01", children: [{ child_id: "kid1", due: items.length, done: 0, chores: items }] }, history: {} },
        },
      },
    },
  };
  return render(card.render()).markup;
}

test("chore board — a to-do chore carries a small early-bird mark with the words in its tooltip", () => {
  const live = boardMarkup([chore()], [{ chore_id: "bed", status: "todo", count: 0, limit: 1 }]);
  assert.equal((live.match(/class="cb-eb"/g) || []).length, 1);
  assert.ok(live.includes("🐦 +3"));
  assert.ok(live.includes(`· 🐦 ${TAG}`), "tooltip spells it out");
});

test("chore board — no mark once the time has passed, the chore is ticked, or no bonus is set", () => {
  const item = { chore_id: "bed", status: "todo", count: 0, limit: 1 };
  assert.ok(!boardMarkup([chore({ early_bird_time: PASSED })], [item]).includes("cb-eb\""));
  assert.ok(!boardMarkup([chore()], [{ ...item, status: "pending", count: 1 }]).includes("cb-eb\""));
  assert.ok(!boardMarkup([chore()], [{ ...item, status: "done", count: 1 }]).includes("cb-eb\""));
  assert.ok(!boardMarkup([chore({ daily_limit: 2 })], [{ ...item, count: 1, limit: 2 }]).includes("cb-eb\""));
  assert.ok(!boardMarkup([chore({ early_bird_points: 0 })], [item]).includes("cb-eb\""));
});

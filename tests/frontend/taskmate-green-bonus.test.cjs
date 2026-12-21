"use strict";
// Green bonus: a chore with green_bonus_points carries a "🌱 +4 now" tag on
// the child card (every design), the kiosk and the chore board, but only
// while TaskMate's own green_now flag is true. The cards never read the
// family's green source themselves, and with no flag (no source chosen in
// Settings) the feature does not show at all.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const ALIAS = { graphite: "cleanpro" };
const TAG = localize("child.green_bonus_tag", { points: 4 });
const TITLE = localize("child.green_bonus_title", { points: 4 });

function chore(extra = {}) {
  return {
    id: "dish", name: "Start the dishwasher", points: 6, time_category: "anytime", assigned_to: [], due_days: [],
    schedule_mode: "specific_days", daily_limit: 1, green_bonus_points: 4, ...extra,
  };
}

// green: true / false = the flag as the chores sensor publishes it;
// undefined = no flag at all (no source chosen).
const flag = (green) => (green === undefined ? {} : { green_now: green });

test("the strings are real words, with the amount in them", () => {
  assert.ok(TAG.includes("4") && TAG !== "child.green_bonus_tag");
  assert.ok(TITLE.includes("4") && TITLE !== "child.green_bonus_title");
});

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

function childMarkup({ chores, completions = [], design, green }) {
  const card = new ChildCard();
  card.config = { entity: ENTITY, child_id: "kid1", card_design: design };
  card.hass = {
    config: { time_zone: "UTC" },
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [{ id: "kid1", name: "Leo", chore_order: [], weekly_chore_progress: {} }],
          chores, todays_completions: completions, chore_availability: {}, today_day_of_week: "wednesday",
          ...flag(green),
        },
      },
    },
  };
  card._loading = {};
  card._optimisticCompletions = {};
  return render(card.render()).markup;
}

for (const design of DESIGNS) {
  test(`child card — ${design} shows the green tag only while it is green`, () => {
    const chores = [chore(), chore({ id: "cat", name: "Feed the cat", green_bonus_points: undefined })];
    const live = childMarkup({ chores, design, green: true });
    assert.equal((live.match(/tm-green-bonus/g) || []).length, 1, "only the chore with a bonus");
    assert.ok(live.includes(`🌱 ${TAG}`), "says how much");
    assert.ok(live.includes(TITLE), "the tooltip spells it out");
    assert.ok(!childMarkup({ chores, design, green: false }).includes("tm-green-bonus"), "gone when not green");
    assert.ok(!childMarkup({ chores, design }).includes("tm-green-bonus"), "no source chosen: hidden");
  });

  test(`child card — ${design} drops the green tag once the chore is ticked`, () => {
    const done = childMarkup({
      chores: [chore()],
      completions: [{ id: "c1", chore_id: "dish", child_id: "kid1", approved: false, completed_at: new Date().toISOString() }],
      design, green: true,
    });
    assert.ok(!done.includes("tm-green-bonus"));
    const again = childMarkup({
      chores: [chore({ daily_limit: 3 })],
      completions: [{ id: "c1", chore_id: "dish", child_id: "kid1", approved: true, completed_at: new Date().toISOString() }],
      design, green: true,
    });
    assert.ok(!again.includes("tm-green-bonus"), "the day's bonus is already used");
  });
}

test("child card — only a real true counts as green", () => {
  for (const green of ["true", 1, "on", null]) {
    assert.ok(!childMarkup({ chores: [chore()], green }).includes("tm-green-bonus"), String(green));
  }
  assert.ok(!childMarkup({ chores: [chore({ green_bonus_points: 0 })], green: true }).includes("tm-green-bonus"));
});

test("child card — the green tag sits beside the early-bird tag", () => {
  const markup = childMarkup({ chores: [chore({ early_bird_time: "23:59", early_bird_points: 3 })], green: true });
  assert.ok(markup.includes("tm-green-bonus"));
});

// ── kiosk ─────────────────────────────────────────────────────────────────

const kiosk = loadCard("taskmate-kiosk-card.js", {
  sandbox: {
    CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
  },
});
const KioskCard = kiosk.get("taskmate-kiosk-card");

async function kioskMarkup(chores, green, completions = []) {
  const card = new KioskCard();
  card.setConfig({ entity: ENTITY });
  card.hass = {
    locale: { language: "en" },
    config: { time_zone: "UTC" },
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
          children: [{ id: "kid1", name: "Leo", points: 10, chore_order: [] }],
          chores, todays_completions: completions, rewards: [], points_icon: "mdi:star",
          ...flag(green),
        },
      },
    },
  };
  await card._refreshStatus();
  card._openKid(card._entry("kid1"));
  return render(card.render()).markup;
}

test("kiosk — a to-do chore carries the green tag only while it is green", async () => {
  const chores = [chore(), chore({ id: "cat", name: "Feed the cat", green_bonus_points: 0 })];
  const live = await kioskMarkup(chores, true);
  assert.equal((live.match(/km-green-bonus-tag/g) || []).length, 1);
  assert.ok(live.includes(`🌱 ${TAG}`));
  assert.ok(!(await kioskMarkup(chores, false)).includes("km-green-bonus-tag"));
  assert.ok(!(await kioskMarkup(chores, undefined)).includes("km-green-bonus-tag"));
});

test("kiosk — a ticked chore carries no green tag", async () => {
  const done = await kioskMarkup([chore()], true,
    [{ id: "c1", chore_id: "dish", child_id: "kid1", approved: false, completed_at: new Date().toISOString() }]);
  assert.ok(!done.includes("km-green-bonus-tag"));
});

// ── chore board ───────────────────────────────────────────────────────────

function boardMarkup(chores, items, green) {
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
    config: { time_zone: "UTC" },
    callService: async () => {},
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [{ id: "kid1", name: "Leo" }],
          chores, time_periods: [], todays_completions: [],
          chore_board: { board: { date: "2026-10-01", children: [{ child_id: "kid1", due: items.length, done: 0, chores: items }] }, history: {} },
          ...flag(green),
        },
      },
    },
  };
  return render(card.render()).markup;
}

test("chore board — a to-do chore carries a small green mark with the words in its tooltip", () => {
  const live = boardMarkup([chore()], [{ chore_id: "dish", status: "todo", count: 0, limit: 1 }], true);
  assert.equal((live.match(/cb-gb"/g) || []).length, 1);
  assert.ok(live.includes("🌱 +4"));
  assert.ok(live.includes(`· 🌱 ${TITLE}`), "tooltip spells it out");
});

test("chore board — no mark when not green, ticked, or no bonus is set", () => {
  const item = { chore_id: "dish", status: "todo", count: 0, limit: 1 };
  assert.ok(!boardMarkup([chore()], [item], false).includes("cb-gb\""));
  assert.ok(!boardMarkup([chore()], [item], undefined).includes("cb-gb\""));
  assert.ok(!boardMarkup([chore()], [{ ...item, status: "pending", count: 1 }], true).includes("cb-gb\""));
  assert.ok(!boardMarkup([chore()], [{ ...item, status: "done", count: 1 }], true).includes("cb-gb\""));
  assert.ok(!boardMarkup([chore({ daily_limit: 2 })], [{ ...item, count: 1, limit: 2 }], true).includes("cb-gb\""));
  assert.ok(!boardMarkup([chore({ green_bonus_points: 0 })], [item], true).includes("cb-gb\""));
});

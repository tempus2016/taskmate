"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render } = require("./harness.cjs");

// A set-time row celebrates as "<chore>@<time>", but the chores list and
// today's completions key on the base chore id (the time goes in time_id).
// The overlay must still show the points that set time is worth.

const { get } = loadCard("taskmate-child-card.js", {
  window: {
    __taskmate_badge_id: (b) => b.badge_id,
    __taskmate_design: {
      apply: (_card, _hass, config) => config?.card_design || "classic",
      styles: () => null,
      editorOptions: () => [],
    },
  },
});
const ChildCard = get("taskmate-child-card");

const ENTITY = "sensor.taskmate_overview";

function chore(times) {
  return {
    id: "st",
    name: "Set time chore",
    points: 5,
    requires_approval: false,
    time_category: "anytime",
    assigned_to: [],
    due_days: [],
    schedule_mode: "specific_days",
    daily_limit: 1,
    times,
  };
}

function makeCard({ chores, completions = [] }) {
  const card = new ChildCard();
  card.config = { entity: ENTITY, child_id: "kid1", card_design: "classic" };
  card.hass = {
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [{ id: "kid1", name: "Mia", chore_order: [], weekly_chore_progress: {} }],
          chores,
          todays_completions: completions,
          chore_availability: {},
          today_day_of_week: "wednesday",
        },
      },
    },
  };
  return card;
}

function celebrate(card, id) {
  card._celebrating = id;
  return render(card._renderCelebration()).markup;
}

const done = (time_id, points) => ({
  chore_id: "st", child_id: "kid1", approved: true, time_id, points, completed_at: new Date().toISOString(),
});

test("set time with no completion yet shows the set time's points, not +0", () => {
  const markup = celebrate(makeCard({ chores: [chore([{ id: "t1", points: 5 }])] }), "st@t1");
  assert.match(markup, /\+5/);
  assert.doesNotMatch(markup, /\+0/);
});

test("set time worth more than the base points shows the set time's points", () => {
  const markup = celebrate(makeCard({ chores: [chore([{ id: "t1", points: 7 }])] }), "st@t1");
  assert.match(markup, /\+7/);
});

test("a completion of another set time of the same chore is not used", () => {
  const card = makeCard({
    chores: [chore([{ id: "t1", points: 4 }, { id: "t2", points: 9 }])],
    completions: [done("t1", 4)],
  });
  const markup = celebrate(card, "st@t2");
  assert.match(markup, /\+9/);
  assert.doesNotMatch(markup, /\+4/);
});

test("the matching set-time completion's points win", () => {
  const card = makeCard({
    chores: [chore([{ id: "t1", points: 5 }])],
    completions: [done("t1", 6)],
  });
  assert.match(celebrate(card, "st@t1"), /\+6/);
});

test("a plain chore still shows its own points", () => {
  const plain = { ...chore(undefined), id: "pl", points: 3 };
  assert.match(celebrate(makeCard({ chores: [plain] }), "pl"), /\+3/);
});

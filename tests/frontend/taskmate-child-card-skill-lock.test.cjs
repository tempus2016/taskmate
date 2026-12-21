"use strict";
// Skill tracks: a chore that needs a level of its skill is hidden from a child
// who has not reached that level, as the backend refuses it until then. The
// kiosk, routine and sticker chart already hide it through chore_availability.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

const ChildCard = loadCard("taskmate-child-card.js", {
  window: { __taskmate_badge_id: (b) => b.badge_id },
}).get("taskmate-child-card");

const ENTITY = "sensor.taskmate_overview";

function chore(extra = {}) {
  return {
    id: "salad",
    name: "Make a salad",
    points: 5,
    time_category: "anytime",
    assigned_to: [],
    due_days: [],
    schedule_mode: "specific_days",
    ...extra,
  };
}

function visible(c, skills) {
  const child = { id: "kid1", name: "Leo", chore_order: [], ...(skills ? { skills } : {}) };
  const el = new ChildCard();
  el.config = { entity: ENTITY, child_id: "kid1" };
  el.hass = {
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: { children: [child], chores: [c], todays_completions: [], chore_availability: {} },
      },
    },
  };
  el._loading = {};
  el._optimisticCompletions = {};
  return el._filterAndSortChores([c], child).map((x) => x.id);
}

test("a chore that needs a skill level is hidden until the child reaches it", () => {
  const locked = chore({ skill_id: "cook", skill_level: 2 });
  assert.deepEqual(visible(locked), []);
  assert.deepEqual(visible(locked, { cook: 14 }), []);
  assert.deepEqual(visible(locked, { cook: 15 }), ["salad"]);
  assert.deepEqual(visible(locked, { cook: 40 }), ["salad"]);
});

test("a chore on a skill with no level needed, or on no skill, is always shown", () => {
  assert.deepEqual(visible(chore({ skill_id: "cook" })), ["salad"]);
  assert.deepEqual(visible(chore()), ["salad"]);
  assert.deepEqual(visible(chore({ skill_level: 3 })), ["salad"]);
});

test("progress in another skill does not open the chore", () => {
  assert.deepEqual(visible(chore({ skill_id: "cook", skill_level: 1 }), { pets: 30 }), []);
  assert.deepEqual(visible(chore({ skill_id: "cook", skill_level: 1 }), { cook: 5 }), ["salad"]);
});

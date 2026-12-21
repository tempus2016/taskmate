"use strict";
// The classic row's "Mandatory" and "Won at auction" badges sit on their own
// line under the chore name. Inline in the name they were cut off by its
// two-line clamp (one line in compact) on a phone, leaving only the red edge.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const ChildCard = loadCard("taskmate-child-card.js", {
  window: { __taskmate_badge_id: (b) => b.badge_id },
}).get("taskmate-child-card");
const SRC = fs.readFileSync(path.join(__dirname, "../../custom_components/taskmate/www/taskmate-child-card.js"), "utf8");

const ENTITY = "sensor.taskmate_overview";
const CHILDREN = [{ id: "kid1", name: "Mia", chore_order: [] }];
const NAME = "Empty the dishwasher and wipe the counters";

function chore(extra = {}) {
  return {
    id: "dish",
    name: NAME,
    points: 5,
    time_category: "anytime",
    assigned_to: [],
    due_days: [],
    schedule_mode: "specific_days",
    ...extra,
  };
}

function rowMarkup(c) {
  const card = new ChildCard();
  card.config = { entity: ENTITY, child_id: "kid1" };
  card.hass = {
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: { children: CHILDREN, chores: [c], todays_completions: [], chore_availability: {} },
      },
    },
  };
  card._loading = {};
  card._optimisticCompletions = {};
  const child = CHILDREN[0];
  const chores = card._filterAndSortChores([c], child);
  assert.equal(chores.length, 1);
  return render(card._renderChoreCard(chores[0], child, "mdi:star", [], 0)).markup;
}

function rule(selector) {
  const at = SRC.indexOf(`      ${selector} {`);
  assert.ok(at >= 0, `${selector} rule exists`);
  return SRC.slice(at, SRC.indexOf("}", at));
}

test("a mandatory chore's badge sits after the name, not inside it", () => {
  const markup = rowMarkup(chore({ mandatory: true }));
  const nameDiv = `class="chore-name">${NAME}</div>`;
  assert.ok(markup.includes(nameDiv), "the name div holds only the name");
  const badge = markup.indexOf('class="mandatory-badge"');
  assert.ok(badge > markup.indexOf(nameDiv), "the badge follows the name div");
  assert.ok(markup.includes(localize("child.mandatory")));
});

test("an auction-won chore's badge sits after the name, not inside it", () => {
  const markup = rowMarkup(chore({ auction: { child_id: "kid1", points: 7 } }));
  const nameDiv = `class="chore-name">${NAME}</div>`;
  assert.ok(markup.includes(nameDiv), "the name div holds only the name");
  assert.ok(markup.indexOf('class="auction-badge"') > markup.indexOf(nameDiv));
  assert.ok(markup.includes(localize("child.won_at_auction")));
});

test("both badges share one line, mandatory first", () => {
  const markup = rowMarkup(chore({ mandatory: true, auction: { child_id: "kid1", points: 7 } }));
  const m = markup.indexOf('class="mandatory-badge"');
  const a = markup.indexOf('class="auction-badge"');
  assert.ok(m > 0 && a > m, "mandatory comes before auction");
  assert.ok(markup.includes(`class="chore-name">${NAME}</div>`));
});

test("a plain chore has no badge line", () => {
  const markup = rowMarkup(chore());
  assert.ok(!markup.includes("chore-badges"));
  assert.ok(!markup.includes("mandatory-badge"));
});

test("the badges sit on their own line like the deadline badge", () => {
  for (const sel of [".mandatory-badge", ".auction-badge"]) {
    const r = rule(sel);
    assert.doesNotMatch(r, /margin-inline-start/, `${sel} drops the inline margin`);
    assert.doesNotMatch(r, /vertical-align/, `${sel} drops vertical-align`);
    assert.match(r, /width:\s*fit-content/, `${sel} fits its content`);
    assert.match(r, /align-self:\s*flex-start/, `${sel} does not stretch`);
  }
  assert.match(rule(".chore-badges"), /flex-wrap:\s*wrap/);
});

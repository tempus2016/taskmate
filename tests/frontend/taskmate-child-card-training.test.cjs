"use strict";
// Training mode: while a child is still learning a chore, its row says
// "Learning 1 of 3", who will check it, the steps in order and the picture
// of the job done well. Both render paths carry it (two-render-paths rule).

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const ChildCard = loadCard("taskmate-child-card.js", {
  window: { __taskmate_badge_id: (b) => b.badge_id },
}).get("taskmate-child-card");

const ENTITY = "sensor.taskmate_overview";
const CHILDREN = [{ id: "kid1", name: "Leo", chore_order: [] }, { id: "kid2", name: "Mia", chore_order: [] }];
const PICTURE = "/api/taskmate/image/done.jpg?authSig=x";

function chore(extra = {}) {
  return {
    id: "dish",
    name: "Load the dishwasher",
    points: 8,
    time_category: "anytime",
    assigned_to: [],
    due_days: [],
    schedule_mode: "specific_days",
    ...extra,
  };
}

function card(c) {
  const el = new ChildCard();
  el.config = { entity: ENTITY, child_id: "kid1" };
  el.hass = {
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: { children: CHILDREN, chores: [c], todays_completions: [], chore_availability: {} },
      },
    },
  };
  el._loading = {};
  el._optimisticCompletions = {};
  return el;
}

function classicRow(c) {
  const el = card(c);
  const chores = el._filterAndSortChores([c], CHILDREN[0]);
  return render(el._renderChoreCard(chores[0], CHILDREN[0], "mdi:star", [], 0)).markup;
}

const tag = (n, total) => localize("child.training_tag", { n, total });
const plain = (o) => JSON.parse(JSON.stringify(o));

test("where the child is comes from the chores sensor", () => {
  const el = card(chore());
  const of = (training, kid = CHILDREN[0]) => plain(el._trainingOf(chore({ training }), kid));
  assert.deepEqual(of({ times: 3, done: { kid1: 0 } }), { n: 1, total: 3, picture: "" });
  assert.deepEqual(of({ times: 3, done: { kid1: 2 }, reference_image_url: PICTURE }), { n: 3, total: 3, picture: PICTURE });
  assert.equal(of(undefined), null, "a chore without training");
  assert.equal(of({ times: 3, done: { kid1: 0 } }, CHILDREN[1]), null, "a child who is not listed has finished");
  assert.equal(of({ times: 3, done: { kid1: 3 } }), null, "finished");
  assert.equal(of({ times: 0, done: { kid1: 0 } }), null);
  assert.equal(of({ times: 3, done: { kid1: 0 }, reference_image_url: "https://example.com/x.jpg" }).picture, "",
    "only a TaskMate picture is shown");
});

test("the classic row says Learning 1 of 3 and who checks it", () => {
  const markup = classicRow(chore({ training: { times: 3, done: { kid1: 0 } } }));
  assert.ok(markup.includes('class="training-badge"'));
  assert.ok(markup.includes(tag(1, 3)));
  assert.ok(markup.includes(localize("child.training_hint")));
  assert.ok(markup.indexOf('class="training-badge"') > markup.indexOf('class="chore-name"'), "after the name, not in it");
});

test("the steps are listed in order and the picture is shown", () => {
  const markup = classicRow(chore({
    training: { times: 3, done: { kid1: 1 }, reference_image_url: PICTURE },
    steps: [{ id: "a", name: "Scrape plates" }, { id: "b", name: "Cups on top" }],
  }));
  assert.ok(markup.includes(tag(2, 3)));
  assert.ok(markup.indexOf("Scrape plates") > 0 && markup.indexOf("Cups on top") > markup.indexOf("Scrape plates"));
  assert.ok(markup.includes("tm-training-photo"));
  assert.ok(markup.includes(localize("child.training_reference_alt")));
});

test("a chore nobody is learning looks as it always did", () => {
  const markup = classicRow(chore({ steps: [{ id: "a", name: "Scrape plates" }] }));
  assert.ok(!markup.includes("training-badge"));
  assert.ok(!markup.includes("tm-training"));
  assert.ok(!markup.includes("chore-badges"));
});

test("the designed row carries the same tag and help", () => {
  const c = chore({ training: { times: 3, done: { kid1: 0 } }, steps: [{ id: "a", name: "Scrape plates" }] });
  const el = card(c);
  const markup = render(el._designChoreMeta({ chore: c, child: CHILDREN[0], done: false })).markup;
  assert.ok(markup.includes("tmd-tag training"));
  assert.ok(markup.includes(tag(1, 3)));
  assert.ok(markup.includes(localize("child.training_hint")));
  assert.ok(markup.includes("Scrape plates"));
  const done = render(el._designChoreMeta({ chore: c, child: CHILDREN[0], done: true })).markup;
  assert.ok(done.includes(tag(1, 3)), "the tag stays while it waits for a grown-up");
  assert.ok(!done.includes(localize("child.training_hint")), "the help goes once it is ticked");
});

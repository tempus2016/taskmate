const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const { loadCard, render, localize, WWW } = require("./harness.cjs");

// Quests on the child card (#1307): a box per active quest under the advent
// strip, on both render paths, and "Quest step n of N" on the next step's row.

const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const LAYOUT = { graphite: "cleanpro" };
const ENTITY = "sensor.taskmate_overview";

function helpers() {
  const window = { matchMedia: () => ({ matches: false }) };
  vm.runInNewContext(readFileSync(path.join(WWW, "taskmate-design.js"), "utf8"), {
    window,
    document: { documentElement: { getAttribute: () => "" }, getElementById: () => ({}), createElement: () => ({}), head: { appendChild() {} } },
    customElements: { get: () => undefined },
  });
  return {
    __taskmate_fx: window.__taskmate_fx,
    __taskmate_season: window.__taskmate_season,
    __taskmate_design: {
      apply: (_card, _hass, config) => LAYOUT[config?.card_design] || config?.card_design || "classic",
      styles: () => null,
      editorOptions: () => [],
      isDark: () => false,
      childColour: window.__taskmate_design.childColour,
    },
  };
}

const chore = (id, name, points) => ({
  id, name, points, time_category: "anytime", assigned_to: [], due_days: [],
  schedule_mode: "specific_days", assignment_mode: "everyone",
});
const CHORES = [
  chore("bed", "Make bed", 2),
  chore("cards", "Write cards", 10),
  chore("chain", "Make a paper chain", 5),
  chore("biscuits", "Bake biscuits", 5),
];

function today() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const RUNNING = {
  quest_id: "q1", name: "Elf Helper", icon: "mdi:map-marker-path", total_steps: 3, step: 1, done: false,
  times_completed: 0, bonus_points: 30, next_chore_id: "chain", steps: ["cards", "chain", "biscuits"],
};

function childCard({ design = "classic", quests = [RUNNING], config = {}, completions = [] } = {}) {
  const loaded = loadCard("taskmate-child-card.js", { window: helpers() });
  const card = new (loaded.get("taskmate-child-card"))();
  card.setConfig({ entity: ENTITY, child_id: "kid1", card_design: design, ...config });
  card.hass = {
    states: { [ENTITY]: { state: "ok", attributes: {
      children: [{ id: "kid1", name: "Mia", points: 112, chore_order: [], quests }],
      chores: CHORES,
      todays_completions: completions, chore_availability: {}, today_day_of_week: "wednesday",
      points_icon: "mdi:star", points_name: "Stars",
    } } },
    callService: async () => {},
  };
  card._loading = {};
  card._optimisticCompletions = {};
  card._playSound = () => {};
  return card;
}

const stepTag = (step, total) => localize("child.quest_step_tag", { step, total });

for (const design of DESIGNS) {
  test(`quests: ${design} shows the quest box and marks the next step's row`, () => {
    const { markup } = render(childCard({ design }).render());
    assert.match(markup, /class="tm-quests/);
    assert.ok(markup.includes("Elf Helper"));
    assert.ok(markup.includes(localize("child.quest_bonus", { points: 30 })));
    assert.ok(markup.includes(localize("child.quest_step", { step: 2, total: 3 })));
    assert.match(markup, /tm-quest-next[\s\S]*Make a paper chain[\s\S]*<button/);
    assert.equal((markup.match(/<i class="done">/g) || []).length, 1);
    assert.equal((markup.match(/<i class="next">/g) || []).length, 1);
    // The row in the list carries the tag; no other row does.
    assert.equal(markup.split(stepTag(2, 3)).length - 1, 1);
  });

  test(`quests: ${design} shows nothing with show_quests off`, () => {
    const { markup } = render(childCard({ design, config: { show_quests: false } }).render());
    assert.doesNotMatch(markup, /tm-quests/);
    assert.ok(!markup.includes(stepTag(2, 3)));
  });
}

test("quests: no box and no tag without a quest", () => {
  const { markup } = render(childCard({ quests: [] }).render());
  assert.doesNotMatch(markup, /tm-quests/);
  assert.ok(!markup.includes("child.quest_step_tag"));
});

test("quests: the step list is closed by default and lists every step when open", () => {
  const closed = render(childCard().render()).markup;
  assert.doesNotMatch(closed, /tm-quest-trail/);
  assert.match(closed, /aria-expanded="false"/);
  const card = childCard({ config: { quest_layout: "trail" } });
  const { markup } = render(card.render());
  assert.match(markup, /aria-expanded="true"/);
  assert.match(markup, /<li class="done"[\s\S]*Write cards[\s\S]*<li class="next"[\s\S]*Make a paper chain[\s\S]*<li class="later"[\s\S]*Bake biscuits/);
  assert.ok(markup.includes(localize("child.quest_do_next")));
  // The header toggles it back.
  card._toggleQuest("q1", true);
  assert.doesNotMatch(render(card.render()).markup, /tm-quest-trail/);
});

test("quests: the Done button completes the next step", () => {
  const card = childCard();
  const done = [];
  card._handleComplete = (c, child) => { done.push([c.id, child.id]); };
  const child = card.hass.states[ENTITY].attributes.children[0];
  const tpl = card._renderQuests(child, CHORES, CHORES, [], "classic");
  const handlers = [];
  const walk = (v) => {
    if (!v) return;
    if (Array.isArray(v)) return v.forEach(walk);
    if (typeof v === "function") handlers.push(v);
    if (v.values) walk(v.values);
  };
  walk(tpl);
  // The first handler toggles the step list; the last one is Done.
  handlers[handlers.length - 1]();
  assert.deepEqual(done, [["chain", "kid1"]]);
});

test("quests: no Done once the step is done today or not on today's list", () => {
  const card = childCard();
  const child = card.hass.states[ENTITY].attributes.children[0];
  const doneToday = [{ chore_id: "chain", child_id: "kid1", approved: false }];
  let { markup } = render(card._renderQuests(child, CHORES, CHORES, doneToday, "classic"));
  assert.match(markup, /tm-quest-next/);
  assert.doesNotMatch(markup, /<button type="button"\s*\?disabled|tm-quest-next[\s\S]*<button/);
  ({ markup } = render(card._renderQuests(child, CHORES, CHORES.filter(c => c.id !== "chain"), [], "classic")));
  assert.doesNotMatch(markup, /tm-quest-next[\s\S]*<button/);
});

test("quests: a quest finished today says so; one finished before is gone", () => {
  const finished = { ...RUNNING, step: 3, done: true, times_completed: 1, next_chore_id: "", steps: undefined };
  let { markup } = render(childCard({ quests: [{ ...finished, last_completed: today() }] }).render());
  assert.ok(markup.includes(localize("child.quest_complete", { name: "Elf Helper" })));
  ({ markup } = render(childCard({ quests: [{ ...finished, last_completed: "2020-01-01" }] }).render()));
  assert.doesNotMatch(markup, /tm-quests/);
});

test("quests: both render paths call the box", () => {
  const src = readFileSync(path.join(WWW, "taskmate-child-card.js"), "utf8");
  assert.equal((src.match(/this\._renderQuests\(child, allChores, childChores, todaysCompletions, "(classic|tmd)"\)/g) || []).length, 2);
});

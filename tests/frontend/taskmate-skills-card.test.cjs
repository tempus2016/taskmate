const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

// The Skills card (skill tracks), on every design (two-render-paths rule):
// a level and a progress line per skill, and the chores still locked behind
// a level.

const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const ENTITY = "sensor.taskmate_overview";
const plain = (value) => JSON.parse(JSON.stringify(value));

// The real family filter, so adult profiles are left out as on a dashboard.
const resolver = loadCard("taskmate-attr-resolver.js", { sandbox: { queueMicrotask: () => {} } }).window;
const SkillsCard = loadCard("taskmate-skills-card.js", {
  window: { __taskmate_family_children: resolver.__taskmate_family_children },
}).get("taskmate-skills-card");

const SKILLS = [
  { id: "kit", name: "Kitchen", icon: "mdi:silverware-fork-knife" },
  { id: "lau", name: "Laundry", icon: "mdi:washing-machine" },
];
const CHORES = [
  { id: "c1", name: "Wash up", skill_id: "kit", assigned_to: [] },
  { id: "c2", name: "Cook a simple dinner", skill_id: "kit", skill_level: 4, assigned_to: [] },
  { id: "c3", name: "Iron a shirt", skill_id: "lau", skill_level: 1, assigned_to: ["kid2"] },
  { id: "c4", name: "Bake bread", skill_id: "kit", skill_level: 2, assigned_to: [] },
  { id: "c5", name: "Switched off", skill_id: "kit", skill_level: 5, assigned_to: [], enabled: false },
  { id: "c6", name: "Skill deleted", skill_id: "gone", skill_level: 3, assigned_to: [] },
];

function card({ design = "classic", childId = "kid1", skills = SKILLS, chores = CHORES, children, config = {} } = {}) {
  const c = new SkillsCard();
  c.setConfig({ entity: ENTITY, card_design: design, ...(childId ? { child_id: childId } : {}), ...config });
  c.hass = {
    states: {
      [ENTITY]: {
        state: "2",
        attributes: {
          children: children || [
            { id: "kid1", name: "Mia", skills: { kit: 24, lau: 9 } },
            { id: "kid2", name: "Leo" },
            { id: "mum", name: "Mum", is_adult: true, skills: { kit: 100 } },
          ],
          ...(skills ? { skills } : {}),
          chores,
        },
      },
    },
  };
  return c;
}

test("levels come at 5, 15, 30, 60 and 100", () => {
  const c = card();
  const rows = (counts) => plain(c._skillRows({ id: "k", skills: counts }, SKILLS))
    .map(r => [r.count, r.level, r.target, r.next, r.pct]);
  assert.deepEqual(rows({ kit: 0, lau: 4 }), [[0, 0, 5, 1, 0], [4, 0, 5, 1, 80]]);
  assert.deepEqual(rows({ kit: 5, lau: 9 }), [[5, 1, 15, 2, 0], [9, 1, 15, 2, 40]]);
  assert.deepEqual(rows({ kit: 24, lau: 30 }), [[24, 2, 30, 3, 60], [30, 3, 60, 4, 0]]);
  assert.deepEqual(rows({ kit: 99, lau: 100 }), [[99, 4, 100, 5, 98], [100, 5, null, null, 100]]);
  assert.deepEqual(rows({ kit: "junk" }), [[0, 0, 5, 1, 0], [0, 0, 5, 1, 0]]);
});

test("locked chores: only this child's, below the level, lowest level first", () => {
  const c = card();
  const kids = c.hass.states[ENTITY].attributes.children;
  assert.deepEqual(plain(c._lockedChores(kids[0], SKILLS, CHORES)), [
    { id: "c2", name: "Cook a simple dinner", skill: "Kitchen", level: 4 },
  ]);
  assert.deepEqual(plain(c._lockedChores(kids[1], SKILLS, CHORES)).map(l => l.id), ["c3", "c4", "c2"]);
  assert.deepEqual(plain(c._lockedChores(kids[2], SKILLS, CHORES)), []);
});

for (const design of DESIGNS) {
  test(`${design}: a child's skills, levels, progress and the locked chore`, () => {
    const { markup } = render(card({ design }).render());
    assert.ok(markup.includes(localize("skills.title_for", { name: "Mia" })));
    assert.ok(markup.includes(localize("skills.count", { count: 2 })));
    assert.ok(markup.includes("Kitchen") && markup.includes("Laundry"));
    assert.ok(markup.includes(localize("skills.level_tag", { level: 2 })));
    assert.ok(markup.includes(localize("skills.level_tag", { level: 1 })));
    assert.ok(markup.includes(localize("skills.to_next", { count: 24, target: 30, level: 3 })));
    assert.ok(markup.includes(localize("skills.to_next", { count: 9, target: 15, level: 2 })));
    assert.ok(markup.includes("width:60%") && markup.includes("width:40%"));
    assert.ok(markup.includes("Cook a simple dinner"));
    assert.ok(markup.includes(localize("skills.unlocks_at", { skill: "Kitchen", level: 4 })));
    assert.ok(!markup.includes("Bake bread"), "a chore whose level is reached is not listed");
    assert.ok(!markup.includes("Switched off") && !markup.includes("Skill deleted"));
    assert.ok(!markup.includes("Wash up"), "a chore with no level is never listed as locked");
  });

  test(`${design}: the top level says so`, () => {
    const { markup } = render(card({ design, childId: "mum" }).render());
    assert.ok(markup.includes(localize("skills.level_tag", { level: 5 })));
    assert.ok(markup.includes(localize("skills.max_level")));
  });

  test(`${design}: no skills yet`, () => {
    const { markup } = render(card({ design, skills: null }).render());
    assert.ok(markup.includes(localize("skills.none")));
    assert.ok(!markup.includes("Cook a simple dinner"));
  });

  test(`${design}: without a child it lists the children by name, adults left out`, () => {
    const { markup } = render(card({ design, childId: null }).render());
    assert.ok(markup.includes(localize("skills.default_title")));
    assert.ok(markup.includes("Mia") && markup.includes("Leo"));
    assert.ok(!markup.includes("Mum"));
    const withAdults = render(card({ design, childId: null, config: { show_adults: true } }).render()).markup;
    assert.ok(withAdults.includes("Mum"));
  });

  test(`${design}: the family view lists only started skills, one line for a child with none`, () => {
    const children = [
      { id: "kid1", name: "Mia", skills: { kit: 24 } },
      { id: "kid2", name: "Leo" },
    ];
    const { markup } = render(card({ design, childId: null, children, chores: [] }).render());
    // Mia has started Kitchen only; Laundry (0 done) is left out of her list.
    const mia = markup.slice(markup.indexOf("Mia"), markup.indexOf("Leo"));
    assert.ok(mia.includes("Kitchen"));
    assert.ok(!mia.includes("Laundry"));
    // Leo has started nothing: one short line, no rows.
    const leo = markup.slice(markup.indexOf("Leo"));
    assert.ok(leo.includes(localize("skills.none_started")));
    assert.ok(!leo.includes("Kitchen") && !leo.includes("Laundry"));
    assert.equal(markup.split(localize("skills.none_started")).length - 1, 1);
    // A card for one child still lists every skill, started or not.
    const one = render(card({ design, childId: "kid2", children, chores: [] }).render()).markup;
    assert.ok(one.includes("Kitchen") && one.includes("Laundry"));
    assert.ok(!one.includes(localize("skills.none_started")));
  });

  test(`${design}: the header keeps its colour`, () => {
    const { markup } = render(card({ design, config: { header_color: "#123456" } }).render());
    assert.ok(markup.includes("#123456"));
  });
}

test("one skill reads as one", () => {
  const { markup } = render(card({ skills: [SKILLS[0]] }).render());
  assert.ok(markup.includes(localize("skills.count_one")));
});

test("an adult's own card is not filtered", () => {
  const { markup } = render(card({ childId: "mum" }).render());
  assert.ok(markup.includes(localize("skills.title_for", { name: "Mum" })));
});

test("registered in the card picker with an editor", () => {
  const { window } = loadCard("taskmate-skills-card.js");
  const entry = (window.customCards || []).find(c => c.type === "taskmate-skills-card");
  assert.ok(entry);
  assert.equal(entry.name, "TaskMate Skills");
  assert.equal(typeof SkillsCard.getConfigElement, "function");
  assert.deepEqual(plain(SkillsCard.getStubConfig()), { entity: ENTITY });
});

test("no looping animation", () => {
  const src = require("node:fs").readFileSync(require("node:path").join(__dirname, "../../custom_components/taskmate/www/taskmate-skills-card.js"), "utf8");
  assert.doesNotMatch(src, /infinite|@keyframes|animation:/);
});

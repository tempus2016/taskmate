"use strict";
// Combo chain: while a child has a chain running, the overview sensor carries
// a small per-child block (combo_chains[child_id] = { count, length, bonus,
// ends_at }). The child card (every design) and the kiosk show it as a strip:
// "Combo: 2 of 3 🔥 / One more in 18 min for +5". The strip goes when the
// block goes or its clock runs out, and its minutes are repainted in place:
// no looping animation and no whole-card render per tick.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { loadCard, render, localize, WWW } = require("./harness.cjs");

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const ALIAS = { graphite: "cleanpro" };

const inMinutes = (mins) => new Date(Date.now() + mins * 60000).toISOString();
const chain = (extra = {}) => ({ count: 2, length: 3, bonus: 5, ends_at: inMinutes(17.5), ...extra });
const CHORES = [{
  id: "bed", name: "Make your bed", points: 5, time_category: "anytime", assigned_to: [], due_days: [],
  schedule_mode: "specific_days", daily_limit: 1,
}];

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

function childCard({ combo_chains, design, language = "en" } = {}) {
  const card = new ChildCard();
  card.config = { entity: ENTITY, child_id: "kid1", card_design: design };
  card.hass = {
    language,
    config: { time_zone: "UTC" },
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [{ id: "kid1", name: "Mia", chore_order: [], weekly_chore_progress: {} }],
          chores: CHORES, todays_completions: [], chore_availability: {}, today_day_of_week: "wednesday",
          ...(combo_chains ? { combo_chains } : {}),
        },
      },
    },
  };
  card._loading = {};
  card._optimisticCompletions = {};
  return card;
}
const childMarkup = (opts) => render(childCard(opts).render()).markup;

for (const design of DESIGNS) {
  test(`child card — ${design} shows the running chain and what one more chore earns`, () => {
    const markup = childMarkup({ combo_chains: { kid1: chain() }, design });
    assert.equal((markup.match(/class="tm-combo /g) || []).length, 1);
    assert.ok(markup.includes(`${localize("child.combo_title", { count: 2, length: 3 })} 🔥`));
    assert.ok(markup.includes(localize("child.combo_hint_one", { count: 1, mins: 18, points: 5 })), "minutes round up");
    // Two links lit, the third still to come.
    const links = markup.slice(markup.indexOf("tm-combo-links"));
    assert.equal((links.match(/<i class="">/g) || []).length, 2);
    assert.equal((links.match(/<i class="off">/g) || []).length, 1);
  });

  test(`child card — ${design} shows no strip without a chain`, () => {
    assert.ok(!childMarkup({ design }).includes("tm-combo"), "feature off or no chain: no block, no strip");
    assert.ok(!childMarkup({ combo_chains: { kid2: chain() }, design }).includes('class="tm-combo '), "a sibling's chain is not this child's");
    assert.ok(!childMarkup({ combo_chains: { kid1: chain({ ends_at: inMinutes(-0.1) }) }, design }).includes('class="tm-combo '),
      "the clock has run out before the sensor caught up");
  });
}

test("child card — more than one chore to go uses the plural words", () => {
  const markup = childMarkup({ combo_chains: { kid1: chain({ count: 1, length: 4, ends_at: inMinutes(30) }) } });
  assert.ok(markup.includes(localize("child.combo_hint", { count: 3, mins: 30, points: 5 })));
});

test("child card — a block that makes no sense shows nothing", () => {
  for (const bad of [{ count: 0 }, { count: 3 }, { bonus: 0 }, { ends_at: "soon" }]) {
    assert.ok(!childMarkup({ combo_chains: { kid1: chain(bad) } }).includes('class="tm-combo '), JSON.stringify(bad));
  }
});

test("child card — the tick repaints the minutes in place and never renders the card", () => {
  const card = childCard({ combo_chains: { kid1: chain() } });
  card.render();
  assert.ok(card._combo, "render remembers the chain it showed");
  const node = { nodeType: 3, data: "stale" };
  const hint = { childNodes: [{ nodeType: 8 }, node] };
  card.shadowRoot = { querySelector: (sel) => (sel === ".tm-combo-hint" ? hint : null) };
  let renders = 0;
  card.requestUpdate = () => { renders += 1; };
  card._comboTick();
  assert.equal(node.data, localize("child.combo_hint_one", { count: 1, mins: 18, points: 5 }));
  assert.equal(renders, 0, "no card render while the chain runs");
  // The clock runs out: one render, which takes the strip away.
  card._combo = { ...card._combo, endsMs: Date.now() - 1 };
  card._comboTick();
  assert.equal(renders, 1);
  assert.equal(node.data, localize("child.combo_hint_one", { count: 1, mins: 18, points: 5 }), "left alone on the way out");
});

test("child card — a render without a chain forgets it, so the timer stops", () => {
  const card = childCard({ combo_chains: { kid1: chain() } });
  card.render();
  assert.ok(card._combo);
  card.hass.states[ENTITY].attributes.combo_chains = undefined;
  card.render();
  assert.equal(card._combo, null);
});

test("the strip has no animation at all (old iPads)", () => {
  for (const file of ["taskmate-child-card.js", "taskmate-kiosk-card.js"]) {
    const src = fs.readFileSync(path.join(WWW, file), "utf8");
    const rules = src.match(/\.(?:tm|km)-combo[^{}]*\{[^}]*\}/g) || [];
    assert.ok(rules.length >= 5, `${file} styles the strip`);
    for (const rule of rules) {
      assert.ok(!/animation|transition|@keyframes/.test(rule), `${file}: the combo strip must stay still: ${rule}`);
    }
  }
});

// ── kiosk ─────────────────────────────────────────────────────────────────

const kiosk = loadCard("taskmate-kiosk-card.js", {
  sandbox: {
    CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
    setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
  },
});
const KioskCard = kiosk.get("taskmate-kiosk-card");

async function kioskCard(combo_chains) {
  const card = new KioskCard();
  card.setConfig({ entity: ENTITY });
  card.hass = {
    locale: { language: "en" },
    config: { time_zone: "UTC" },
    callService: async () => {},
    callWS: async (msg) => {
      if (msg.type === "taskmate/kiosk/status") {
        return { children: [{ id: "kid1", has_pin: false, can_act: true, due: ["bed"] }] };
      }
      throw new Error(`unexpected ${msg.type}`);
    },
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: {
          children: [{ id: "kid1", name: "Mia", points: 10, chore_order: [] }],
          chores: CHORES, todays_completions: [], rewards: [], points_icon: "mdi:star",
          ...(combo_chains ? { combo_chains } : {}),
        },
      },
    },
  };
  await card._refreshStatus();
  card._openKid(card._entry("kid1"));
  return card;
}

test("kiosk — the child's screen shows the running chain", async () => {
  const card = await kioskCard({ kid1: chain() });
  const markup = render(card.render()).markup;
  assert.equal((markup.match(/class="km-combo"/g) || []).length, 1);
  assert.ok(markup.includes(`${localize("child.combo_title", { count: 2, length: 3 })} 🔥`));
  assert.ok(markup.includes(localize("child.combo_hint_one", { count: 1, mins: 18, points: 5 })));
});

test("kiosk — no chain, a sibling's chain or a clock that has run out shows nothing", async () => {
  assert.ok(!render((await kioskCard()).render()).markup.includes('class="km-combo"'));
  assert.ok(!render((await kioskCard({ kid2: chain() })).render()).markup.includes('class="km-combo"'));
  const card = await kioskCard({ kid1: chain({ ends_at: inMinutes(1) }) });
  assert.ok(render(card.render()).markup.includes('class="km-combo"'));
  // The kiosk's own clock moves past the end: the strip goes with no sensor update.
  card._now = new Date(Date.now() + 61000);
  assert.ok(!render(card.render()).markup.includes('class="km-combo"'));
});

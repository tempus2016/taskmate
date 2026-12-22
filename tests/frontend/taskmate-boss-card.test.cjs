const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { loadCard, render, localize, WWW } = require("./harness.cjs");

// The co-op boss week card: one boss for the family, a health bar that
// approved chores bring down, the biggest hits, and how it ended. Single
// layout, so every design renders the same template; the tests run each one.

const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const ENTITY = "sensor.taskmate_overview";
const NOW = Date.parse("2026-11-04T10:00:00+00:00");

const Card = loadCard("taskmate-boss-card.js").get("taskmate-boss-card");

const boss = (extra = {}) => ({
  id: "b1", name: "The Mess Monster", emoji: "👾", status: "active", health: 500, damage: 310, remaining: 190,
  start: "2026-11-02", end: "2026-11-06", starts_at: "2026-11-02T00:00:00+00:00", ends_at: "2026-11-07T00:00:00+00:00",
  prize_points: 25,
  hits: [
    { child_id: "m1", chore: "Tidy the playroom", points: 20 },
    { child_id: "l1", chore: "Hoover the stairs", points: 15 },
  ],
  ...extra,
});

function hassFor(b) {
  const attributes = { points_name: "Stars", children: [{ id: "m1", name: "Mia", color: "#e67e22" }, { id: "l1", name: "Leo" }] };
  if (b) attributes.boss = b;
  return { states: { [ENTITY]: { entity_id: ENTITY, state: "ok", attributes } }, language: "en", locale: { language: "en" } };
}

function card({ b = boss(), config = {}, design = "classic", now = NOW } = {}) {
  const c = new Card();
  c.setConfig({ entity: ENTITY, card_design: design, ...config });
  c.hass = hassFor(b);
  c._now = () => now;
  return c;
}

const markupOf = (c) => render(c.render()).markup;

test("an active boss shows its name, days left, prize, health and biggest hits", () => {
  for (const design of DESIGNS) {
    const markup = markupOf(card({ design }));
    assert.ok(markup.includes("The Mess Monster"), design);
    assert.ok(markup.includes(localize("boss.days_left", { count: 3 })), design);
    assert.ok(markup.includes(localize("boss.prize_points", { points: "25 Stars" })), design);
    assert.ok(markup.includes(localize("boss.health_left", { remaining: 190, total: 500 })), design);
    assert.ok(markup.includes("width:38%"), design);
    assert.ok(markup.includes(localize("boss.hits_title")), design);
    assert.ok(markup.indexOf("Mia") < markup.indexOf("Leo") && markup.includes("Tidy the playroom") && markup.includes("−20"), design);
  }
});

test("no boss: the header still shows, with the card's title and a short note", () => {
  const markup = markupOf(card({ b: null, config: { title: "Our boss" } }));
  assert.ok(markup.includes("Our boss") && markup.includes(localize("boss.empty")));
  assert.ok(markup.includes("bs-hd"), "the full-colour header is drawn in the empty state too");
  assert.ok(markupOf(card({ b: null })).includes(localize("boss.default_title")));
});

test("the final 24 hours read as the last day, never '1 days left'", () => {
  const markup = markupOf(card({ now: Date.parse("2026-11-06T09:00:00+00:00") }));
  assert.ok(markup.includes(localize("boss.last_day")));
  assert.ok(!markup.includes(localize("boss.days_left", { count: 1 })));
});

test("a boss set for later says when it arrives and shows no hits", () => {
  const later = boss({ status: "upcoming", starts_at: "2026-11-07T00:00:00+00:00", ends_at: "2026-11-14T00:00:00+00:00", remaining: 500, damage: 0 });
  const markup = markupOf(card({ b: later }));
  assert.ok(markup.includes(localize("boss.starts_in_days", { count: 3 })));
  assert.ok(markup.includes(localize("boss.not_yet")) && !markup.includes(localize("boss.hits_title")));
  assert.ok(markupOf(card({ b: later, now: Date.parse("2026-11-06T12:00:00+00:00") })).includes(localize("boss.starts_tomorrow")));
});

test("the card turns over at midnight without waiting for the sensor", () => {
  const started = boss({ status: "upcoming", starts_at: "2026-11-04T00:00:00+00:00", hits: [] });
  assert.ok(markupOf(card({ b: started })).includes(localize("boss.no_hits")), "upcoming on the sensor, already started by the clock");
  const over = markupOf(card({ now: Date.parse("2026-11-07T00:00:30+00:00") }));
  assert.ok(over.includes(localize("boss.status_escaped")) && over.includes(localize("boss.escaped", { remaining: 190 })));
});

test("beaten: an empty bar, the win line, and the hits that did it", () => {
  const won = boss({ status: "won", remaining: 0, damage: 500, ended_at: "2026-11-05T17:00:00+00:00" });
  const markup = markupOf(card({ b: won }));
  assert.ok(markup.includes(localize("boss.status_won")) && markup.includes(localize("boss.won")));
  assert.ok(markup.includes("width:0%") && markup.includes("Tidy the playroom"));
  assert.ok(!markup.includes(localize("boss.days_left", { count: 3 })));
});

test("escaped: says what was left and that nothing is taken away", () => {
  const markup = markupOf(card({ b: boss({ status: "escaped" }) }));
  assert.ok(markup.includes(localize("boss.status_escaped")));
  assert.ok(markup.includes(localize("boss.escaped", { remaining: 190 })));
  assert.ok(!markup.includes(localize("boss.won")));
});

test("the prize line covers points, a treat, both and neither", () => {
  const c = card();
  assert.equal(c._prize(boss()), localize("boss.prize_points", { points: "25 Stars" }));
  assert.equal(c._prize(boss({ prize_points: 0, prize_text: "Film night" })), localize("boss.prize_treat", { prize: "Film night" }));
  assert.equal(
    c._prize(boss({ prize_text: "Film night" })),
    `${localize("boss.prize_points", { points: "25 Stars" })} ${localize("boss.prize_also", { prize: "Film night" })}`,
  );
  assert.equal(c._prize(boss({ prize_points: 0 })), "");
  assert.ok(!markupOf(card({ b: boss({ prize_points: 0 }) })).includes("bs-hd-pill"));
});

test("an active boss with no hits yet invites the first one", () => {
  const markup = markupOf(card({ b: boss({ hits: [], damage: 0, remaining: 500 }) }));
  assert.ok(markup.includes(localize("boss.no_hits")) && markup.includes("width:100%"));
});

test("a hit from a profile the card does not know still renders", () => {
  const markup = markupOf(card({ b: boss({ hits: [{ child_id: "gone", chore: "", points: 7 }] }) }));
  assert.ok(markup.includes("−7") && markup.includes("?"));
});

test("the health bar never loops: no keyframes, no infinite animation", () => {
  const src = readFileSync(path.join(WWW, "taskmate-boss-card.js"), "utf8");
  assert.doesNotMatch(src, /@keyframes|animation\s*:|infinite/);
  assert.match(src, /\.bs-hp-fill \{[^}]*transition: width/);
});

test("the header is full colour and follows header_color", () => {
  const src = readFileSync(path.join(WWW, "taskmate-boss-card.js"), "utf8");
  assert.match(src, /\.bs-hd \{[^}]*background: var\(--bs-accent\)/);
  const props = {};
  const c = card({ config: { header_color: "#123456" } });
  c.style = { setProperty: (k, v) => { props[k] = v; }, removeProperty: (k) => { delete props[k]; } };
  c._applyDesign();
  assert.equal(props["--bs-accent"], "#123456");
  c.setConfig({ entity: ENTITY, header_color: "red; background:url(x)" });
  c._applyDesign();
  assert.equal(props["--bs-accent"], undefined);
});

test("a narrow CARD stacks the prize under the name, not only a narrow screen", () => {
  const src = readFileSync(path.join(WWW, "taskmate-boss-card.js"), "utf8");
  assert.match(src, /ha-card \{[^}]*container-type: inline-size/);
  const rule = /\.bs-hd \{ flex-wrap: wrap; row-gap: 8px; \}\s*\.bs-hd-text \{ flex-basis: calc\(100% - 54px\); \}\s*\.bs-hd-pill \{ max-width: none; margin-inline-start: 54px; \}/;
  const container = src.split("@container (max-width: 420px)")[1] || "";
  const media = src.split("@media (max-width: 420px)")[1] || "";
  assert.match(container, rule, "the container query stacks the header");
  // iOS 15 has no container queries: the phone media query must stay.
  assert.match(media, rule, "the media query fallback stacks the header too");
  // break-word, not anywhere: anywhere lets flexbox shrink the name to one
  // letter wide and split every word.
  assert.match(src, /\.bs-hd-title \{[^}]*overflow-wrap: break-word/);
});

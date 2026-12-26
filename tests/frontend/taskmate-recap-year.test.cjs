// Year in review: the recap card's "year" view. One child's or the family's
// calendar year on a single still page, fetched over the websocket only once
// the view is opened, and honest about where its figures start.

const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync, readdirSync } = require("node:fs");
const path = require("node:path");

const { loadCard, render, localize } = require("./harness.cjs");

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const WWW = path.join(__dirname, "../../custom_components/taskmate/www");

const REVIEW = {
  who: "kid1",
  year: 2026,
  start: "2026-01-01",
  end: "2026-12-31",
  complete: true,
  counted_from: null,
  chores: 412,
  points: 3180,
  days_active: 240,
  streak: { days: 41, start: "2026-05-01", end: "2026-06-10" },
  top_chore: { name: "Feed the cat", icon: "mdi:cat", count: 188 },
  busiest_month: { month: 7, chores: 51 },
  badges: 12,
  newest_badge: { name: "Early Riser", icon: "mdi:weather-sunset-up" },
  rewards: 9,
  biggest_reward: { name: "Skateboard", cost: 500, icon: "mdi:gift" },
};
const FAMILY = { ...REVIEW, who: "family", chores: 900, streak: { days: 41, start: "2026-05-01", end: "2026-06-10", child_name: "Malia" } };

function makeHass(calls, answers = {}) {
  return {
    language: "en",
    states: {
      [ENTITY]: {
        state: "ok",
        attributes: { children: [{ id: "kid1", name: "Malia", avatar: "mdi:account" }], points_name: "Stars", points_icon: "mdi:star" },
      },
    },
    callWS: async (msg) => {
      calls.push(msg);
      if (msg.type === "taskmate/recaps/years") return { years: answers.years || [2026, 2025] };
      if (msg.type === "taskmate/recaps/year") {
        if (answers.year) return answers.year(msg);
        return { review: msg.child_id ? { ...REVIEW, year: msg.year } : { ...FAMILY, year: msg.year } };
      }
      if (msg.type === "taskmate/recaps/list") return { recaps: [], upcoming: [], frequencies: [] };
      throw new Error(`unexpected ${msg.type}`);
    },
  };
}

// The card runs in its own sandbox, so its objects are compared by value.
const plain = (value) => JSON.parse(JSON.stringify(value));

const Card = loadCard("taskmate-recap-card.js").get("taskmate-recap-card");

function makeCard(config, calls = [], answers) {
  const card = new Card();
  card.setConfig({ entity: ENTITY, child_id: "kid1", ...config });
  card.hass = makeHass(calls, answers);
  return card;
}

/** A card already holding a review, as it is once the fetch has landed. */
function shown(config = {}, review = REVIEW) {
  const card = makeCard({ view: "year", ...config });
  card._years = [2026, 2025];
  card._review = review;
  card._yearStatus = "ok";
  return card;
}

test("year in review — the default card never asks for it", async () => {
  const calls = [];
  const card = makeCard({}, calls);
  card._maybeRefetch(true);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(calls.map((c) => c.type), ["taskmate/recaps/list"]);
  const view = render(card.render());
  assert.equal(view.control(localize("recap.year.button")), undefined, "no Year button unless the card opts in");
});

test("year in review — view: both adds a Year button that fetches on first use", async () => {
  const calls = [];
  const card = makeCard({ view: "both" }, calls);
  card._list = { recaps: [], upcoming: [] };
  assert.equal(calls.length, 0);
  await render(card.render()).control(localize("recap.year.button")).click();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(plain(calls), [
    { type: "taskmate/recaps/years", child_id: "kid1" },
    { type: "taskmate/recaps/year", child_id: "kid1", year: 2026 },
  ]);
  const view = render(card.render());
  assert.ok(view.markup.includes("Malia's 2026"), "the header names the child and the year");
  assert.ok(view.markup.includes(localize("recap.year.subtitle")));
  assert.ok(view.control(localize("recap.year.back")), "Recaps leads back to the stories");
  await view.control(localize("recap.year.back")).click();
  assert.ok(!render(card.render()).markup.includes('class="yr"'));
});

for (const design of DESIGNS) {
  test(`year in review — ${design} keeps the full-colour header and shows every figure`, () => {
    const view = render(shown({ card_design: design }).render());
    assert.ok(view.markup.includes("--hd:#9b59b6"));
    assert.ok(view.markup.includes(design === "classic" ? 'class="card-header"' : 'class="tmd-hd"'));
    for (const text of ["412", "3,180", "41", "Feed the cat · 188 times", "12 badges earned", "Newest: Early Riser",
      "9 rewards claimed", "Biggest: Skateboard, 500 Stars", "July · 51 chores"]) {
      assert.ok(view.markup.includes(text), `${design}: ${text}`);
    }
    assert.ok(view.control(localize("recap.year.print")), "the page can be printed");
  });
}

test("year in review — a year that starts part-way says from when", () => {
  const march = render(shown({}, { ...REVIEW, counted_from: "2026-03-01" }).render()).markup;
  assert.ok(march.includes("Counted since March"), march);
  const mid = render(shown({}, { ...REVIEW, counted_from: "2026-03-14" }).render()).markup;
  assert.ok(/Counted since (14 March|March 14)/.test(mid), mid);
  const whole = render(shown().render()).markup;
  assert.ok(!whole.includes("Counted since"), "a whole year carries no such note");
  assert.ok(!whole.includes(localize("recap.year.so_far")));
  const running = render(shown({}, { ...REVIEW, complete: false }).render()).markup;
  assert.ok(running.includes(localize("recap.year.so_far")), "the current year says it isn't over");
});

test("year in review — rows with nothing to say are left out", () => {
  const card = shown({}, { ...REVIEW, top_chore: null, badges: 0, newest_badge: null, rewards: 0, biggest_reward: null, busiest_month: null, streak: null });
  assert.deepEqual(plain(card._yearRows(card._review)), []);
  const markup = render(card.render()).markup;
  assert.ok(!markup.includes("badges earned") && !markup.includes("rewards claimed"));
  assert.ok(!markup.includes('class="yr-row"'));
});

test("year in review — counts of one are singular", () => {
  const card = shown({}, { ...REVIEW, badges: 1, rewards: 1, busiest_month: { month: 7, chores: 1 }, top_chore: { name: "Feed the cat", icon: "", count: 1 } });
  const markup = render(card.render()).markup;
  for (const text of ["1 badge earned", "1 reward claimed", "July · 1 chore", "Feed the cat · 1 time"]) {
    assert.ok(markup.includes(text), text);
  }
});

test("year in review — the child and Family chips switch whose year it is", async () => {
  const calls = [];
  const card = makeCard({ view: "year" }, calls);
  card._maybeRefetch(true);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(calls.some((c) => c.type === "taskmate/recaps/list"), false, "a year-only card skips the stories");
  await render(card.render()).control(localize("recap.year.family")).click();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(plain(calls.slice(-2)), [{ type: "taskmate/recaps/years" }, { type: "taskmate/recaps/year", year: 2026 }]);
  const view = render(card.render());
  assert.ok(view.markup.includes(localize("recap.year.family_title", { year: 2026 })));
  assert.ok(view.markup.includes("<small>Malia</small>"), "the family's best streak names who held it");
});

test("year in review — no child picked shows the family", async () => {
  const calls = [];
  const card = new Card();
  card.setConfig({ entity: ENTITY, view: "year" });
  card.hass = makeHass(calls);
  card._maybeRefetch(true);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(plain(calls[0]), { type: "taskmate/recaps/years" });
  const view = render(card.render());
  assert.ok(view.markup.includes(localize("recap.year.family_title", { year: 2026 })));
  assert.equal(view.control(localize("recap.year.family")), undefined, "nothing to switch between");
});

test("year in review — any past year in the list can be opened", async () => {
  const calls = [];
  const card = makeCard({ view: "year" }, calls);
  card._maybeRefetch(true);
  await new Promise((resolve) => setTimeout(resolve, 0));
  await render(card.render()).controls.find((c) => c.text === "2025").click();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(plain(calls.at(-1)), { type: "taskmate/recaps/year", child_id: "kid1", year: 2025 });
  assert.ok(render(card.render()).markup.includes("Malia's 2025"));
});

test("year in review — nothing counted yet and a failed load both say so", async () => {
  const empty = makeCard({ view: "year" }, [], { years: [] });
  empty._maybeRefetch(true);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.ok(render(empty.render()).markup.includes(localize("recap.year.empty")));

  const failing = makeCard({ view: "year" }, [], { year: () => { throw new Error("boom"); } });
  failing._maybeRefetch(true);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.ok(render(failing.render()).markup.includes("boom"));
});

test("year in review — the print page carries the same figures and escapes names", () => {
  const card = shown({}, { ...REVIEW, counted_from: "2026-03-01", top_chore: { name: "<b>Feed</b> & water", icon: "", count: 3 } });
  const page = card._yearPrintHtml(card._review);
  assert.ok(page.startsWith("<!DOCTYPE html>"));
  assert.ok(page.includes("Malia&#39;s 2026"));
  assert.ok(page.includes("&lt;b&gt;Feed&lt;/b&gt; &amp; water"));
  assert.ok(!page.includes("<b>Feed</b>"));
  for (const text of ["412", "3,180", "Counted since March", "12 badges earned", "Biggest: Skateboard, 500 Stars"]) {
    assert.ok(page.includes(text), text);
  }
});

test("year in review — the view has no looping animation", () => {
  const src = readFileSync(path.join(WWW, "taskmate-recap-card.js"), "utf8");
  assert.ok(!/animation[^;]*infinite/.test(src));
  assert.ok(!/@keyframes/.test(src));
});

test("year in review — every key the view uses exists in every locale", () => {
  const src = readFileSync(path.join(WWW, "taskmate-recap-card.js"), "utf8")
    + readFileSync(path.join(WWW, "editors/taskmate-recap-card-editor.js"), "utf8");
  const used = new Set([...src.matchAll(/"(recap\.(?:year|editor)\.[a-z_.]+)"/g)].map((m) => m[1]));
  for (const key of [...used].filter((k) => k.startsWith("recap.year."))) {
    if (["recap.year.badges", "recap.year.rewards"].includes(key)) used.add(`${key}_singular`);
  }
  for (const view of ["story", "both", "year"]) used.add(`recap.editor.view_${view}`);
  assert.ok(used.has("recap.year.since") && used.has("recap.editor.view_helper"));
  for (const file of readdirSync(path.join(WWW, "locales")).filter((name) => name.endsWith(".json"))) {
    const messages = JSON.parse(readFileSync(path.join(WWW, "locales", file), "utf8"));
    for (const key of used) assert.ok(messages[key], `${file}: ${key}`);
  }
});

test("year in review — a big number is sized to fit, never split over two lines", () => {
  const src = readFileSync(path.join(WWW, "taskmate-recap-card.js"), "utf8");
  assert.match(src, /class="yr-three" style="--yr-n:\$\{longest\}"/);
  const sized = src.slice(src.indexOf("@supports (container-type: inline-size) {\n        .yr-stat b"));
  assert.match(sized.slice(0, 300), /var\(--yr-n, 5\)[^}]*white-space: nowrap/);
});

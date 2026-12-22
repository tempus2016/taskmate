const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

// Give jar card: a child picks a cause and an amount, sees what they give,
// what the family adds and what they keep, then confirms. The family view
// shows the totals with no giving.

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const plain = (v) => JSON.parse(JSON.stringify(v));

const CHILDREN = [
  { id: "mia", name: "Mia", points: 120, chore_order: [] },
  { id: "noah", name: "Noah", points: 3, chore_order: [] },
  { id: "dad", name: "Dad", points: 50, is_adult: true, chore_order: [] },
];

const JAR = {
  match: 50,
  given: 340,
  causes: [
    { id: "dogs", name: "Dog shelter", icon: "🐶", total: 210, matched: 70, by: { mia: 100, noah: 40, dad: 5 }, target: 300 },
    { id: "trees", name: "Plant a tree", icon: "mdi:tree", total: 130 },
  ],
};

const mod = loadCard("taskmate-give-jar-card.js");
const Card = mod.get("taskmate-give-jar-card");

function giveCard(config = {}, jar = JAR, children = CHILDREN) {
  const calls = [];
  const card = new Card();
  card.setConfig({ entity: ENTITY, ...config });
  card.hass = {
    locale: { language: "en" },
    states: { [ENTITY]: { state: "ok", attributes: { children, points_icon: "mdi:star", ...(jar ? { give_jar: jar } : {}) } } },
    callService: async (domain, service, data) => calls.push({ domain, service, data }),
  };
  return { card, calls };
}

for (const design of DESIGNS) {
  test(`give jar: ${design} shows the causes, the family total and the child's balance`, () => {
    const { card } = giveCard({ child_id: "mia", card_design: design });
    const { markup } = render(card.render());
    assert.match(markup, /Dog shelter/);
    assert.match(markup, /Plant a tree/);
    assert.ok(markup.includes(localize("givejar.family_given", { total: 340, points_name: localize("common.points") })));
    assert.ok(markup.includes(localize("givejar.total_of", { total: 210, target: 300 })));
    assert.ok(markup.includes(localize("givejar.total", { total: 130 })));
    assert.ok(markup.includes(localize("givejar.match", { pct: 50 })));
    assert.ok(markup.includes(localize("givejar.you_gave", { points: 100 })));
    assert.match(markup, /Mia: 120/);
  });
}

test("give jar: the bar is progress to the target, or a comparison when there is none", () => {
  const { card } = giveCard({ child_id: "mia" });
  const { markup } = render(card.render());
  assert.match(markup, /aria-valuenow="70"/, "210 of a 300 target");
  assert.match(markup, /aria-valuenow="62"/, "130 against the biggest cause, 210");
});

test("give jar: Give opens the confirm with what you give, what is added and what you keep", async () => {
  const { card } = giveCard({ child_id: "mia" });
  await render(card.render()).controls.find(c => c.text === localize("givejar.give")).click();
  assert.equal(card._open, "dogs");
  assert.equal(card._amount, 10);
  card._setAmount(20, CHILDREN[0]);
  const { markup } = render(card.render());
  assert.ok(markup.includes(localize("givejar.confirm_title", { points: 20, name: "Dog shelter" })));
  assert.ok(markup.includes(localize("givejar.confirm_sum_matched", { points: 20, matched: 10, keep: 100 })));
  assert.ok(markup.includes(localize("givejar.for_good")));
  assert.ok(markup.includes(localize("givejar.give_n", { points: 20 })));
});

test("give jar: confirming calls give_points for the card's child and says thank you", async () => {
  const { card, calls } = giveCard({ child_id: "mia" });
  card._pick(JAR.causes[0], CHILDREN[0]);
  card._setAmount(20, CHILDREN[0]);
  await render(card.render()).control(localize("givejar.give_n", { points: 20 })).click();
  assert.deepEqual(plain(calls), [{ domain: "taskmate", service: "give_points", data: { child_id: "mia", cause_id: "dogs", points: 20 } }]);
  assert.equal(card._open, "");
  assert.ok(render(card.render()).markup.includes(localize("givejar.thanks_matched", { points: 20, matched: 10, name: "Dog shelter" })));
});

test("give jar: with no match the summary and the thanks leave the parents out", async () => {
  const { card } = giveCard({ child_id: "mia" }, { ...JAR, match: undefined });
  card._pick(JAR.causes[1], CHILDREN[0]);
  card._setAmount(5, CHILDREN[0]);
  const view = render(card.render());
  assert.ok(view.markup.includes(localize("givejar.confirm_sum", { points: 5, keep: 115 })));
  assert.ok(!view.markup.includes(localize("givejar.match", { pct: 0 })));
  await view.control(localize("givejar.give_n", { points: 5 })).click();
  assert.ok(render(card.render()).markup.includes(localize("givejar.thanks", { points: 5, name: "Plant a tree" })));
});

test("give jar: the match is rounded down, the same as the backend", () => {
  const { card } = giveCard({ child_id: "mia" });
  assert.equal(card._matchFor(5), 2);
  assert.equal(card._matchFor(1), 0);
  assert.equal(giveCard({}, { ...JAR, match: 200 }).card._matchFor(9), 18);
});

test("give jar: the amount stays between 1 and what the child can give", () => {
  const { card } = giveCard({ child_id: "noah" });
  const noah = CHILDREN[1];
  card._pick(JAR.causes[0], noah);
  assert.equal(card._amount, 3, "starts at the whole balance when it is under 10");
  card._setAmount(50, noah);
  assert.equal(card._amount, 3);
  card._setAmount(0, noah);
  assert.equal(card._amount, 1);
  const { markup } = render(card.render());
  assert.doesNotMatch(markup, /gj-chip/, "no quick amount fits a balance of 3");
});

test("give jar: points promised to a reward are not offered", () => {
  const kids = [{ ...CHILDREN[0], spendable_balance: 15 }];
  const { card } = giveCard({ child_id: "mia" }, JAR, kids);
  assert.equal(card._maxGive(kids[0]), 15);
  assert.match(render(card.render()).markup, /Mia: 15/);
});

test("give jar: a child with nothing to give has no live Give button", () => {
  const kids = [{ ...CHILDREN[1], points: 0 }];
  const { card, calls } = giveCard({ child_id: "noah" }, JAR, kids);
  const view = render(card.render());
  const btn = view.control(localize("givejar.nothing_to_give", { points_name: localize("common.points") }));
  assert.match(btn.attrs, /disabled/);
  assert.equal(calls.length, 0);
});

test("give jar: a refused gift shows the error and keeps the confirm open", async () => {
  const { card } = giveCard({ child_id: "mia" });
  card.hass.callService = async () => { throw new Error("The give jar is switched off."); };
  card._pick(JAR.causes[0], CHILDREN[0]);
  await render(card.render()).control(localize("givejar.give_n", { points: 10 })).click();
  assert.equal(card._open, "dogs");
  assert.match(render(card.render()).markup, /gj-err[^>]*>The give jar is switched off\./);
});

test("give jar: the family view has no giving and leaves grown-ups out", () => {
  const helpers = { __taskmate_family_children: (list, config) => (config && config.child_id ? list : list.filter(c => !c.is_adult)) };
  const FamilyCard = loadCard("taskmate-give-jar-card.js", { window: helpers }).get("taskmate-give-jar-card");
  const card = new FamilyCard();
  card.setConfig({ entity: ENTITY });
  card.hass = { locale: { language: "en" }, states: { [ENTITY]: { state: "ok", attributes: { children: CHILDREN, give_jar: JAR } } } };
  const { markup } = render(card.render());
  assert.match(markup, /Dog shelter/);
  assert.ok(!markup.includes("gj-btn"));
  assert.match(markup, /title="Mia"/);
  assert.match(markup, /title="Noah"/);
  assert.doesNotMatch(markup, /title="Dad"/);
});

test("give jar: switched off, the card says so and offers nothing", () => {
  const { card } = giveCard({ child_id: "mia" }, null);
  const { markup } = render(card.render());
  assert.ok(markup.includes(localize("givejar.off")));
  assert.ok(!markup.includes("gj-btn"));
  assert.ok(!markup.includes(localize("givejar.off_admin")), "only an admin is told where the switch is");
  card.hass = { ...card.hass, user: { is_admin: true } };
  assert.ok(render(card.render()).markup.includes(localize("givejar.off_admin")));
});

test("give jar: on with no causes yet, and an unknown child", () => {
  assert.ok(render(giveCard({ child_id: "mia" }, { causes: [] }).card.render()).markup.includes(localize("givejar.empty")));
  assert.ok(render(giveCard({ child_id: "ghost" }).card.render()).markup.includes(localize("givejar.no_child")));
});

// ── panel ────────────────────────────────────────────────────────────────

const store = new Map();
const asked = [];
const panelMod = loadCard("taskmate-panel.js", { sandbox: { navigator: { userAgent: "test", language: "en" },
  // The first confirm is declined, later ones accepted.
  confirm: (text) => { asked.push(text); return asked.length > 1; },
  localStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) } } });

function panel(giveJar, settings = {}) {
  const P = panelMod.get("taskmate-panel");
  const p = Object.create(P.prototype);
  p._hass = { locale: { language: "en" } };
  p._state = { settings, children: [{ id: "mia", name: "Mia" }], give_jar: giveJar };
  p._pointsName = () => "Stars";
  return p;
}

const ADMIN_JAR = {
  lifetime: 90,
  causes: [
    { id: "dogs", name: "<b>Dogs</b>", icon: "🐶", target: 300, given: 60, matched: 30, total: 90, by: { mia: 60, gone: 5 } },
    { id: "trees", name: "Trees", icon: "mdi:tree", target: 0, given: 0, matched: 0, total: 0, by: {} },
  ],
  donations: [{ id: "d1", cause_id: "dogs", name: "Dogs", icon: "🐶", points: 40, matched: 20, at: "2026-12-01T10:00:00+00:00" }],
};

test("the panel's Give jar section has the switch, the match rate, the causes and the donations log", () => {
  const html = panel(ADMIN_JAR, { give_jar_enabled: true, give_jar_match_percent: 50 })._renderGiveJarSection();
  assert.match(html, /data-setting="give_jar_enabled" checked/);
  assert.match(html, /data-setting="give_jar_match_percent"[^>]*value="50"/);
  assert.match(html, /min="0" max="200"/);
  assert.ok(html.includes("&lt;b&gt;Dogs&lt;/b&gt;"));
  assert.ok(!html.includes("<b>Dogs</b>"));
  assert.ok(html.includes("Mia 60"), "who gave");
  assert.ok(!html.includes("gone"), "a deleted child is not named");
  assert.ok(html.includes(localize("panel.givejar_matched_meta", { given: 60, matched: 30 })));
  assert.match(html, /data-act="givejar-donated" data-id="dogs" >/);
  assert.match(html, /data-act="givejar-donated" data-id="trees" disabled>/, "nothing to donate yet");
  assert.ok(html.includes('data-act="givejar-add"'));
  assert.ok(html.includes(localize("panel.givejar_log_title")));
});

test("the panel's Give jar section is off and empty by default", () => {
  const html = panel(undefined)._renderGiveJarSection();
  assert.doesNotMatch(html, /data-setting="give_jar_enabled" checked/);
  assert.match(html, /data-setting="give_jar_match_percent"[^>]*value="0"/);
  assert.ok(html.includes(localize("panel.givejar_empty")));
  assert.ok(!html.includes(localize("panel.givejar_log_title")));
});

test("the panel can undo a give jar gift from the activity log", () => {
  assert.equal(panel(ADMIN_JAR)._txnReversible("Give jar: Dog shelter"), true);
});

test("the panel shows a give jar row in the reader's language", () => {
  const p = panel(ADMIN_JAR);
  p._t = (key, params) => localize(key, params);
  assert.equal(p._translateReason("Give jar: Dog shelter"), localize("activity.reason_give_jar", { name: "Dog shelter" }));
});

test("Mark as donated asks first, then sends the cause", async () => {
  const p = panel(ADMIN_JAR);
  const sent = [];
  p._petShopWS = async (payload, okKey) => { sent.push({ payload, okKey }); return true; };
  p._giveJarClick("givejar-donated", { dataset: { id: "dogs" } });
  assert.equal(sent.length, 0, "declined: nothing sent");
  p._giveJarClick("givejar-donated", { dataset: { id: "dogs" } });
  assert.deepEqual(plain(sent), [{ payload: { type: "taskmate/give_jar/mark_donated", cause_id: "dogs" }, okKey: "panel.givejar_donated_done" }]);
  assert.ok(asked[0].includes("90"));
});

test("give jar: a long name in the header pill is cut, the balance stays in view", () => {
  const long = "Aleksandra Wiśniewska-Kowalczyk";
  const { card } = giveCard({ child_id: "mia" }, JAR, [{ id: "mia", name: long, points: 89846, chore_order: [] }]);
  const { markup } = render(card.render());
  const pill = markup.slice(markup.indexOf('class="gj-hd-pill"'));
  // The name and the number are separate flex items: the name ellipsises,
  // the number never shrinks. The full text is the tooltip.
  assert.ok(pill.includes(`title="${long}: 89,846"`), "the full text is the tooltip");
  assert.match(pill, new RegExp(`<span class="gj-hd-name">${long}:</span>`));
  assert.match(pill, /<span class="gj-hd-num">89,846<\/span>/);
  const { readFileSync } = require("node:fs");
  const src = readFileSync(require("node:path").join(require("./harness.cjs").WWW, "taskmate-give-jar-card.js"), "utf8");
  assert.match(src, /\.gj-hd-name \{[^}]*min-width: 0;[^}]*text-overflow: ellipsis/);
  assert.match(src, /\.gj-hd-num \{[^}]*flex: none/);
});

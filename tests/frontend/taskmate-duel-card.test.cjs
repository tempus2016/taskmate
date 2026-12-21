const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { loadCard, render, localize, WWW } = require("./harness.cjs");

// Sibling duels: the Duel card. With a child_id it is that child's card (send,
// answer, watch the score); without one it is the family view with no buttons.

const ENTITY = "sensor.taskmate_overview";
const DuelCard = loadCard("taskmate-duel-card.js").get("taskmate-duel-card");
const plain = (o) => JSON.parse(JSON.stringify(o));

const KIDS = [
  { id: "mia", name: "Mia", points: 40, spendable_balance: 40 },
  { id: "leo", name: "Leo", points: 12, spendable_balance: 12 },
  { id: "sam", name: "Sam", points: 30, spendable_balance: 30 },
  { id: "dad", name: "Dad", points: 0, is_adult: true },
  { id: "gus", name: "Gus", points: 9, is_guest: true },
];

const duel = (over = {}) => ({
  id: "d1", challenger_id: "mia", opponent_id: "leo", length: "today", stake: 10, status: "active",
  ends_at: "2026-12-22T00:00:00+00:00", scores: { mia: 7, leo: 5 }, ...over,
});

function duelCard(duels, config = {}, extra = {}) {
  const calls = [];
  const card = new DuelCard();
  card.setConfig({ entity: ENTITY, ...config });
  card.hass = {
    locale: { language: "en" },
    user: { is_admin: false },
    states: { [ENTITY]: { state: "ok", attributes: { children: KIDS, points_name: "Stars", ...(duels ? { duels } : {}), ...extra } } },
    callService: async (domain, service, data) => { calls.push({ domain, service, data }); },
  };
  card._applyDesign = () => {};
  return { card, calls };
}

test("no duels attribute: a short note, and the admin hint only for an admin", () => {
  const { card } = duelCard(null, { child_id: "mia" });
  let { markup, controls } = render(card.render());
  assert.ok(markup.includes(localize("duel.off_title")));
  assert.ok(!markup.includes(localize("duel.off_admin")));
  assert.equal(controls.length, 0);
  card.hass.user = { is_admin: true };
  ({ markup } = render(card.render()));
  assert.ok(markup.includes(localize("duel.off_admin")));
  assert.match(markup, /class="du-hd"/, "the coloured header stays");
});

test("switched off with a duel still open: the duel shows, no new challenge", () => {
  const { card } = duelCard({ off: true, list: [duel()] }, { child_id: "sam" });
  const { markup } = render(card.render());
  assert.ok(!markup.includes(localize("duel.challenge_title")));
  assert.ok(!markup.includes(localize("duel.off_title")));
});

test("an unknown child says so", () => {
  const { card } = duelCard({ max_stake: 20 }, { child_id: "nobody" });
  assert.ok(render(card.render()).markup.includes(localize("duel.no_child")));
});

test("the challenge form offers only children who are free: no self, grown-ups, guests or duellers", () => {
  const { card } = duelCard({ max_stake: 20, list: [duel({ challenger_id: "leo", opponent_id: "zed" })] }, { child_id: "mia" });
  const view = render(card.render());
  const chips = view.controls.filter(c => /du-chip/.test(c.attrs)).map(c => c.text);
  assert.deepEqual(chips, ["S Sam", localize("duel.length_today"), localize("duel.length_week")]);
});

test("sending a challenge calls start_duel with the picked child, length and stake", async () => {
  const { card, calls } = duelCard({ max_stake: 20 }, { child_id: "mia" });
  let view = render(card.render());
  assert.ok(view.control(localize("duel.send")).disabled, "nobody picked yet");
  const leo = (v) => v.controls.find(c => c.text === "L Leo");
  await leo(view).click();
  await render(card.render()).control(localize("duel.length_week")).click();
  await render(card.render()).control(localize("duel.more_stake")).click();
  await render(card.render()).control(localize("duel.more_stake")).click();
  view = render(card.render());
  assert.match(leo(view).attrs, /aria-pressed="true"/);
  await view.control(localize("duel.send")).click();
  assert.deepEqual(plain(calls), [
    { domain: "taskmate", service: "start_duel", data: { child_id: "mia", opponent_id: "leo", length: "week", stake: 10 } },
  ]);
});

test("the stake stops at the parent's cap and at what the child can spend", async () => {
  let { card } = duelCard({ max_stake: 8 }, { child_id: "mia" });
  for (let i = 0; i < 8; i++) await render(card.render()).control(localize("duel.more_stake")).click();
  let view = render(card.render());
  assert.ok(view.control(localize("duel.more_stake")).disabled);
  assert.ok(!view.markup.includes(localize("duel.not_enough", { points_name: "Stars" })));
  // Leo has 12: steps of 5 up to the cap of 20, held at 12.
  ({ card } = duelCard({ max_stake: 20 }, { child_id: "leo" }));
  for (let i = 0; i < 3; i++) await render(card.render()).control(localize("duel.more_stake")).click();
  view = render(card.render());
  assert.ok(view.control(localize("duel.more_stake")).disabled);
  assert.equal(card._form.stake, 12);
  assert.ok(view.markup.includes(localize("duel.not_enough", { points_name: "Stars" })));
});

test("a cap of 0 hides the stake and sends a duel for fun; one free sibling is picked already", async () => {
  const kids = KIDS.filter(k => k.id !== "sam");
  const { card, calls } = duelCard({ max_stake: 0, parent_approval: true }, { child_id: "mia" }, { children: kids });
  const view = render(card.render());
  assert.ok(!view.control(localize("duel.more_stake")));
  assert.ok(view.markup.includes(localize("duel.parent_note")));
  await view.control(localize("duel.send")).click();
  assert.deepEqual(plain(calls[0].data), { child_id: "mia", opponent_id: "leo", length: "today", stake: 0 });
});

test("nobody free to challenge says so", () => {
  const { card } = duelCard({ max_stake: 20, list: [duel({ challenger_id: "leo", opponent_id: "sam" })] }, { child_id: "mia" });
  const view = render(card.render());
  assert.ok(view.markup.includes(localize("duel.no_one")));
  assert.ok(!view.control(localize("duel.send")));
});

test("a challenge sent to me: accept and no call the services with my id", async () => {
  const { card, calls } = duelCard({ max_stake: 20, list: [duel({ status: "pending", scores: undefined })] }, { child_id: "leo" });
  const view = render(card.render());
  assert.ok(view.markup.includes(localize("duel.challenged_you", { name: "Mia" })));
  assert.ok(view.markup.includes(`${localize("duel.length_today")} · ${localize("duel.stake_each", { stake: 10 })}`));
  assert.ok(!view.markup.includes(localize("duel.challenge_title")), "one duel at a time");
  await view.control(localize("duel.accept")).click();
  await view.control(localize("duel.decline")).click();
  assert.deepEqual(plain(calls), [
    { domain: "taskmate", service: "accept_duel", data: { duel_id: "d1", child_id: "leo" } },
    { domain: "taskmate", service: "decline_duel", data: { duel_id: "d1", child_id: "leo" } },
  ]);
});

test("a challenge I sent: I can take it back, not accept it", async () => {
  const { card, calls } = duelCard({ max_stake: 20, list: [duel({ status: "pending", scores: undefined })] }, { child_id: "mia" });
  const view = render(card.render());
  assert.ok(view.markup.includes(localize("duel.waiting_answer", { name: "Leo" })));
  assert.ok(!view.control(localize("duel.accept")));
  await view.control(localize("duel.take_back")).click();
  assert.deepEqual(plain(calls), [{ domain: "taskmate", service: "decline_duel", data: { duel_id: "d1", child_id: "mia" } }]);
});

test("waiting for a parent: either child can back out", async () => {
  const { card, calls } = duelCard({ max_stake: 20, parent_approval: true, list: [duel({ status: "approval", scores: undefined })] }, { child_id: "leo" });
  const view = render(card.render());
  assert.ok(view.markup.includes(localize("duel.waiting_parent")));
  await view.control(localize("duel.back_out")).click();
  assert.equal(calls[0].service, "decline_duel");
});

test("a running duel shows both scores, who is in front, the end and the pot", () => {
  const { card } = duelCard({ max_stake: 20, list: [duel()] }, { child_id: "mia" });
  const { markup, controls } = render(card.render());
  assert.deepEqual([...markup.matchAll(/du-score">(\d+)</g)].map(m => m[1]), ["7", "5"]);
  assert.match(markup, /du-side ahead[\s\S]*?Mia[\s\S]*?du-tag">in front</);
  assert.equal((markup.match(/du-side ahead/g) || []).length, 1);
  assert.ok(markup.includes(localize("duel.ends_today")));
  assert.ok(markup.includes(localize("duel.pot", { pot: 20 })));
  assert.equal(controls.length, 0, "nothing to press while it runs");
});

test("level scores say so and a week duel ends on Sunday", () => {
  const { card } = duelCard({ max_stake: 20, list: [duel({ length: "week", stake: 0, scores: { mia: 2, leo: 2 } })] }, { child_id: "mia" });
  const { markup } = render(card.render());
  assert.equal((markup.match(new RegExp(`du-tag">${localize("duel.level")}<`, "g")) || []).length, 2);
  assert.ok(markup.includes(localize("duel.ends_week")));
  assert.ok(markup.includes(`${localize("duel.length_week")} · ${localize("duel.no_stake")}`));
  assert.ok(!markup.includes("du-hd-pill"), "no pot for a duel with no stake");
});

test("past the end with chores still to check, the card says what it waits for", () => {
  let { card } = duelCard({ max_stake: 20, list: [duel({ waiting: 2 })] }, { child_id: "mia" });
  let { markup } = render(card.render());
  assert.ok(markup.includes(localize("duel.waiting_checks", { count: 2 })));
  assert.ok(!markup.includes(localize("duel.ends_today")));
  ({ card } = duelCard({ max_stake: 20, list: [duel({ waiting: 1 })] }, { child_id: "mia" }));
  ({ markup } = render(card.render()));
  assert.ok(markup.includes(localize("duel.waiting_checks_one")));
});

test("a settled duel names the winner and the pot, and the child can challenge again", () => {
  const { card } = duelCard({ max_stake: 20, list: [duel({ status: "settled", winner_id: "mia" })] }, { child_id: "leo" });
  const { markup } = render(card.render());
  assert.ok(markup.includes(localize("duel.recent")));
  assert.ok(markup.includes(localize("duel.won_pot", { name: "Mia", pot: 20 })));
  assert.equal((markup.match(/du-side[^"]* won/g) || []).length, 1);
  assert.ok(markup.includes(localize("duel.challenge_title")));
});

test("a draw and a win with no stake", () => {
  let { card } = duelCard({ max_stake: 20, list: [duel({ status: "settled", winner_id: "", scores: { mia: 3, leo: 3 } })] });
  assert.ok(render(card.render()).markup.includes(`${localize("duel.draw")} ${localize("duel.stakes_back")}`));
  ({ card } = duelCard({ max_stake: 20, list: [duel({ status: "settled", winner_id: "leo", stake: 0 })] }));
  const { markup } = render(card.render());
  assert.ok(markup.includes(localize("duel.won", { name: "Leo" })));
  assert.ok(!markup.includes(localize("duel.stakes_back")));
});

test("every way a duel is called off has its own line", () => {
  const lines = {
    declined: localize("duel.off_declined", { name: "Leo" }),
    withdrawn: localize("duel.off_withdrawn"),
    parent: localize("duel.off_parent"),
    expired: localize("duel.off_expired"),
    away: localize("duel.off_away"),
    removed: localize("duel.off_removed"),
    something_new: localize("duel.off_removed"),
  };
  for (const [reason, line] of Object.entries(lines)) {
    const { card } = duelCard({ max_stake: 20, list: [duel({ status: "cancelled", reason, scores: undefined })] });
    assert.ok(render(card.render()).markup.includes(`${line} ${localize("duel.stakes_back")}`), reason);
  }
});

test("the family view lists every duel and has no buttons", () => {
  const list = [duel({ id: "d1", status: "pending", scores: undefined }), duel({ id: "d2", challenger_id: "sam", opponent_id: "zed" })];
  const { card } = duelCard({ max_stake: 20, list });
  const { markup, controls } = render(card.render());
  assert.ok(markup.includes(localize("duel.challenged", { a: "Mia", b: "Leo" })));
  assert.equal((markup.match(/class="du-duel/g) || []).length, 2);
  assert.equal(controls.length, 0);
  const empty = duelCard({ max_stake: 20 });
  assert.ok(render(empty.card.render()).markup.includes(localize("duel.empty")));
});

test("a child's card leaves out other children's duels", () => {
  const { card } = duelCard({ max_stake: 20, list: [duel({ challenger_id: "leo", opponent_id: "sam" })] }, { child_id: "mia" });
  assert.ok(!render(card.render()).markup.includes('class="du-duel'));
});

test("a refused service shows the error", async () => {
  const { card } = duelCard({ max_stake: 20, list: [duel({ status: "pending", scores: undefined })] }, { child_id: "leo" });
  card.hass.callService = async () => { throw new Error("nope"); };
  await render(card.render()).control(localize("duel.accept")).click();
  assert.match(render(card.render()).markup, /du-err[^>]*>nope/);
});

test("a grown-up's own card cannot send a challenge", () => {
  const { card } = duelCard({ max_stake: 20 }, { child_id: "dad" });
  const { markup } = render(card.render());
  assert.ok(!markup.includes(localize("duel.challenge_title")));
  assert.ok(markup.includes(localize("duel.empty")));
});

test("the card has no looping animation and keeps the full-colour header", () => {
  const src = readFileSync(path.join(WWW, "taskmate-duel-card.js"), "utf8");
  assert.doesNotMatch(src, /infinite|@keyframes|animation\s*:/);
  assert.match(src, /\.du-hd \{[^}]*background: var\(--du-accent\)/);
  assert.match(src, /__taskmate_family_children/);
});

// ── Admin panel: Settings → Duels ────────────────────────────────────────────

const Panel = loadCard("taskmate-panel.js").get("taskmate-panel");

function panel(settings = {}, duels = []) {
  const p = Object.create(Panel.prototype);
  p._t = (key, params = {}) => (params && Object.keys(params).length ? `${key}:${JSON.stringify(params)}` : key);
  p._state = { settings, points_name: "Stars", children: [{ id: "mia", name: "Mia" }, { id: "leo", name: "<Leo>" }], duels };
  return p;
}

test("panel: duels are off by default, with the stake cap at 20 and no approval", () => {
  const html = panel({})._renderDuelSettings({});
  assert.match(html, /<ha-switch data-setting="duels_enabled" ><\/ha-switch>/);
  assert.match(html, /data-setting="duel_max_stake" value="20"/);
  assert.match(html, /<ha-switch data-setting="duel_parent_approval" ><\/ha-switch>/);
  assert.doesNotMatch(html, /panel\.duels_open/);
});

test("panel: saved settings show, and open duels get Approve and Cancel", () => {
  const s = { duels_enabled: true, duel_max_stake: 50, duel_parent_approval: true };
  const duels = [
    { id: "d1", challenger_id: "mia", opponent_id: "leo", status: "approval", stake: 10 },
    { id: "d2", challenger_id: "leo", opponent_id: "gone", status: "active", stake: 0 },
  ];
  const html = panel(s, duels)._renderDuelSettings(s);
  assert.match(html, /data-setting="duels_enabled" checked/);
  assert.match(html, /data-setting="duel_max_stake" value="50"/);
  assert.match(html, /data-setting="duel_parent_approval" checked/);
  assert.match(html, /Mia ⚔ &lt;Leo&gt;/, "names are escaped");
  assert.match(html, /&lt;Leo&gt; ⚔ \?/);
  assert.match(html, /panel\.duels_status_approval · panel\.duels_stake:\{"stake":"10"\}/);
  assert.equal((html.match(/data-act="duel-approve" data-id="d1"/g) || []).length, 1);
  assert.equal((html.match(/data-act="duel-approve"/g) || []).length, 1, "only the one waiting for a parent");
  assert.equal((html.match(/data-act="duel-cancel"/g) || []).length, 2);
});

test("panel: approve and cancel call the parent services", async () => {
  const p = panel({});
  const calls = [];
  p._callService = async (service, data) => { calls.push([service, data]); return { ok: true }; };
  p._fetchState = async () => {};
  p._showToast = () => {};
  await p._duelAction("approve_duel", "d1", "panel.duels_approved");
  await p._duelAction("cancel_duel", "d1", "panel.duels_cancelled");
  assert.deepEqual(plain(calls), [["approve_duel", { duel_id: "d1" }], ["cancel_duel", { duel_id: "d1" }]]);
});

test("panel: the click handler routes both duel buttons", () => {
  const src = readFileSync(path.join(WWW, "taskmate-panel.js"), "utf8");
  assert.match(src, /if \(act === "duel-approve"\) \{ this\._duelAction\("approve_duel", t\.dataset\.id, "panel\.duels_approved"\); return; \}/);
  assert.match(src, /if \(act === "duel-cancel"\) \{ this\._duelAction\("cancel_duel", t\.dataset\.id, "panel\.duels_cancelled"\); return; \}/);
  assert.match(src, /\$\{this\._renderDuelSettings\(s\)\}/);
});

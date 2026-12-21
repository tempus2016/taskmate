// Real-money ledger: the "Pocket money owed" line on the Parent Dashboard.
//
// The pending-approvals sensor publishes `money_owed` only while the ledger
// is switched on. The card shows one small line above the Overview tab, in
// every design, to admins and TaskMate parents only. show_money_owed: false
// hides it. Without the attribute the card is what it was.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];

const OWED = {
  currency: "£",
  children: [
    { child_id: "kid1", child_name: "Mia", owed: 12.5 },
    { child_id: "kid2", child_name: "Leo", owed: 0 },
    { child_id: "dad", child_name: "Dad", owed: 0 },
  ],
};
const CHILDREN = [
  { id: "kid1", name: "Mia", points: 5 },
  { id: "kid2", name: "Leo", points: 2 },
  { id: "dad", name: "Dad", points: 0, is_adult: true },
];

const loaded = loadCard("taskmate-parent-dashboard-card.js");
const Dash = loaded.get("taskmate-parent-dashboard-card");
// The harness has no family filter; this is the real one's default (#1061).
loaded.window.__taskmate_family_children = (children) => children.filter(c => !c.is_adult);

function dash(design = "classic", { config = {}, attrs = { money_owed: OWED }, user = { id: "u1", is_admin: true } } = {}) {
  const d = new Dash();
  d.setConfig({ entity: ENTITY, card_design: design, ...config });
  d.hass = {
    user,
    states: {
      [ENTITY]: { state: "3", attributes: { children: CHILDREN, chores: [], chore_completions: [], parent_user_ids: ["p1"], ...attrs } },
    },
    callService: async () => {},
    callWS: async () => ({}),
  };
  d._activeSection = "overview";
  return d;
}

for (const design of DESIGNS) {
  test(`${design}: the Overview tab shows what each child is owed`, () => {
    const { markup } = render(dash(design).render());
    assert.ok(markup.includes(localize("dashboard.money_owed_label")));
    assert.match(markup, /Mia\s*<b>£12\.50<\/b>/);
    assert.match(markup, /Leo\s*<b>£0\.00<\/b>/);
    // A grown-up profile that is owed nothing is left out.
    assert.doesNotMatch(markup, /class="money-owed-item[^"]*">Dad/);
    assert.doesNotMatch(markup, /\{[a-z_]+\}/);
  });

  test(`${design}: no ledger, no line`, () => {
    const { markup } = render(dash(design, { attrs: {} }).render());
    assert.ok(!markup.includes('class="money-owed"'));
    assert.ok(!markup.includes(localize("dashboard.money_owed_label")));
  });
}

test("other tabs do not show the line", () => {
  const d = dash("classic");
  d._activeSection = "points";
  assert.ok(!render(d.render()).markup.includes('class="money-owed"'));
});

test("show_money_owed: false hides it", () => {
  const { markup } = render(dash("classic", { config: { show_money_owed: false } }).render());
  assert.ok(!markup.includes('class="money-owed"'));
});

test("a TaskMate parent sees it; another signed-in user does not", () => {
  // The harness treats everyone as a parent; use the real rule's shape here.
  const before = loaded.window.__taskmate_is_parent;
  loaded.window.__taskmate_is_parent = (hass) => !!hass.user && (hass.user.is_admin
    || hass.states[ENTITY].attributes.parent_user_ids.includes(hass.user.id));
  const parent = render(dash("classic", { user: { id: "p1", is_admin: false } }).render()).markup;
  assert.ok(parent.includes('class="money-owed"'));
  const other = render(dash("classic", { user: { id: "kid-login", is_admin: false } }).render()).markup;
  assert.ok(!other.includes('class="money-owed"'));
  loaded.window.__taskmate_is_parent = before;
});

test("paid ahead reads as a minus amount, and a grown-up who is owed money is listed", () => {
  const owed = { currency: "£", children: [
    { child_id: "kid1", child_name: "Mia", owed: -2 },
    { child_id: "dad", child_name: "Dad", owed: 4.05 },
  ] };
  const d = dash("classic", { attrs: { money_owed: owed } });
  const rows = d._moneyOwedRows(d.hass.states[ENTITY].attributes, CHILDREN.filter(c => !c.is_adult));
  assert.deepEqual(JSON.parse(JSON.stringify(rows)), [
    { name: "Mia", money: "\u2212£2.00", owed: -2 },
    { name: "Dad", money: "£4.05", owed: 4.05 },
  ]);
});

test("a damaged attribute cannot take the card down", () => {
  for (const bad of [true, "x", { children: "nope" }, { currency: 5, children: [null, {}] }]) {
    assert.doesNotThrow(() => render(dash("classic", { attrs: { money_owed: bad } }).render()));
  }
});

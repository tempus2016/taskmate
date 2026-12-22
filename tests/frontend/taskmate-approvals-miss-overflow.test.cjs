// A family that never reviews missed mandatory chores piled up 714 of them,
// and the approvals card drew every one: a card 141,000 px tall. It now shows
// the first ten and a "Show N more" toggle, in every design.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

let confirmAnswer = true;
const ApprovalsCard = loadCard("taskmate-approvals-card.js", { window: { confirm: () => confirmAnswer } })
  .get("taskmate-approvals-card");
const ENTITY = "sensor.taskmate_pending_approvals";
const DESIGNS = ["classic", "playroom", "console", "cleanpro"];

const misses = (n) => Array.from({ length: n }, (_, i) => ({
  id: `m${i}`, chore_id: "hoover", child_id: "kid1", child_name: "Mia",
  chore_name: `Miss ${i}`, due_date: "2026-11-17", period_id: "anytime", penalty_points: 0,
}));

function card(design, n) {
  const c = new ApprovalsCard();
  c.setConfig({ entity: ENTITY, card_design: design });
  c.hass = {
    states: { [ENTITY]: { state: String(n), attributes: { chore_completions: [], mandatory_misses: misses(n) } } },
    callService: async () => {},
  };
  c._loading = {};
  return c;
}

const shown = (markup) => (markup.match(/>\s*Miss \d+\s*</g) || []).length;

for (const design of DESIGNS) {
  test(`approvals ${design}: 25 misses show 10 and "Show 15 more"; the toggle opens and closes`, () => {
    const c = card(design, 25);
    let out = render(c.render());
    assert.equal(shown(out.markup), 10);
    assert.ok(out.markup.includes(localize("approvals.misses_show_more", { count: 15 })));
    assert.ok(out.markup.includes("Miss 9") && !out.markup.includes("Miss 10<"));
    const toggle = out.control(/class="miss-more/);
    assert.ok(toggle, "the toggle is a button");
    toggle.click();
    out = render(c.render());
    assert.equal(shown(out.markup), 25);
    assert.ok(out.markup.includes(localize("approvals.misses_show_less")));
    assert.match(out.markup, /aria-expanded="true"/);
    out.control(/class="miss-more/).click();
    assert.equal(shown(render(c.render()).markup), 10);
  });

  test(`approvals ${design}: ten misses or fewer need no toggle`, () => {
    const { markup } = render(card(design, 10).render());
    assert.equal(shown(markup), 10);
    assert.ok(!markup.includes("miss-more"));
  });
}

test("approvals: the header count still counts every miss, in every design", () => {
  assert.match(render(card("classic", 25).render()).markup, /class="pending-count">25</);
  for (const design of DESIGNS.slice(1)) {
    assert.match(render(card(design, 25).render()).markup, /class="cnt">25</, design);
  }
});

for (const design of DESIGNS) {
  test(`approvals ${design}: "Dismiss all" confirms, then sends every miss, hidden ones too`, async () => {
    const c = card(design, 25);
    const calls = [];
    c.hass.callService = async (...args) => { calls.push(args); };
    const button = render(c.render()).control(/miss-dismiss-all/);
    assert.ok(button, "the button is there");
    confirmAnswer = false;
    await button.click();
    assert.equal(calls.length, 0, "cancelled");
    confirmAnswer = true;
    await button.click();
    assert.equal(calls.length, 1);
    assert.equal(calls[0][1], "dismiss_all_mandatory_chores");
    assert.equal(calls[0][2].miss_ids.length, 25);
  });

  test(`approvals ${design}: one miss has no "Dismiss all"`, () => {
    assert.ok(!render(card(design, 1).render()).markup.includes("miss-dismiss-all"));
    assert.ok(render(card(design, 2).render()).markup.includes("miss-dismiss-all"));
  });
}

test("approvals: \"Dismiss all\" on a card for one child leaves the others' misses", async () => {
  const c = card("classic", 4);
  c.config.child_id = "kid1";
  const [entity] = Object.values(c.hass.states);
  entity.attributes.mandatory_misses[3].child_id = "kid2";
  const calls = [];
  c.hass.callService = async (...args) => { calls.push(args); };
  await render(c.render()).control(/miss-dismiss-all/).click();
  assert.deepEqual([...calls[0][2].miss_ids], ["m0", "m1", "m2"]);
});

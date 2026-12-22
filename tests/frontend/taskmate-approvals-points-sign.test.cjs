// The designed approvals rows put "+" in front of every number, so a missed
// chore's penalty of 2 read as "+2", as did what a claimed reward costs.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const ApprovalsCard = loadCard("taskmate-approvals-card.js").get("taskmate-approvals-card");
const ENTITY = "sensor.taskmate_pending_approvals";

function markup(design, attributes) {
  const c = new ApprovalsCard();
  c.setConfig({ entity: ENTITY, card_design: design });
  c.hass = {
    states: { [ENTITY]: { state: "1", attributes: { chore_completions: [], ...attributes } } },
    callService: async () => {},
  };
  c._loading = {};
  return render(c.render()).markup;
}

const miss = (penalty) => ({ mandatory_misses: [{
  id: "m1", chore_id: "c", child_id: "k", child_name: "Mia", chore_name: "Hoover",
  due_date: "2026-11-17", period_id: "anytime", penalty_points: penalty,
}] });

for (const design of ["playroom", "console", "cleanpro"]) {
  test(`approvals ${design}: a missed chore's penalty is taken off, not added`, () => {
    const out = markup(design, miss(37));
    assert.ok(out.includes("−37"));
    assert.ok(!out.includes("+37"));
  });

  test(`approvals ${design}: a miss with no penalty shows no points`, () => {
    const out = markup(design, miss(0));
    assert.doesNotMatch(out, /[+−]0/);
    if (design === "console") assert.ok(out.includes(localize("approvals.no_penalty")));
  });

  test(`approvals ${design}: a reward claim shows its plain cost`, () => {
    const out = markup(design, { reward_claims: [{ claim_id: "r1", reward_name: "Cinema", child_id: "k", child_name: "Mia", cost: 43 }] });
    assert.match(out, /43/);
    assert.doesNotMatch(out, /[+−]43/);
  });

  test(`approvals ${design}: a finished chore still adds its points`, () => {
    const out = markup(design, { chore_completions: [{ completion_id: "d1", chore_name: "Hoover", child_id: "k", child_name: "Mia", points: 29, completed_at: "2026-11-17T10:00:00Z" }] });
    assert.ok(out.includes("+29"));
  });
}

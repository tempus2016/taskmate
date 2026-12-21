// Points loans: "Borrow" on a reward a child is short for, the request in the
// approvals card, "Owes N" on the points card and the two settings in the
// panel. Every design is checked: each card has a classic and a designed path.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const RewardsCard = loadCard("taskmate-rewards-card.js").get("taskmate-rewards-card");
const ApprovalsCard = loadCard("taskmate-approvals-card.js").get("taskmate-approvals-card");
const PointsCard = loadCard("taskmate-points-card.js").get("taskmate-points-card");
const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");

const DESIGNS = ["classic", "playroom", "console", "cleanpro"];
const plain = (o) => JSON.parse(JSON.stringify(o));

// ── rewards card ─────────────────────────────────────────────────────────

const REWARDS = "sensor.taskmate_rewards";
const CINEMA = { id: "cinema", name: "Cinema trip", icon: "mdi:movie", cost: 150, assigned_to: [] };
const LEO = { id: "leo", name: "Leo", points: 90, committed_points: 0 };

function rewards({ loans = { max: 100, share: 50 }, child = LEO, reward = CINEMA, design = "classic" } = {}) {
  const calls = [];
  const card = new RewardsCard();
  card.setConfig({ entity: REWARDS, child_id: child.id, card_design: design });
  card.hass = {
    states: {
      [REWARDS]: {
        attributes: {
          rewards: [reward],
          children: [child],
          pending_reward_claims: [],
          points_name: "Stars",
          ...(loans ? { loans } : {}),
        },
      },
    },
    callService: async (domain, service, data) => calls.push({ domain, service, data }),
  };
  card._loading = {};
  return { card, calls, reward, child };
}

function rows({ card, reward, child }) {
  return {
    classic: render(card._renderRewardRow(reward, "mdi:star", "Stars", { [child.id]: child.name }, [child])),
    designed: render(card._designRewardRow(reward, [child], "mdi:star", "Stars", "playroom")),
  };
}

const BORROW = () => localize("rewards.loan_borrow", { points: "60" });

test("rewards card: a reward the child is short for offers to borrow the difference", () => {
  for (const [path, out] of Object.entries(rows(rewards()))) {
    assert.ok(out.markup.includes(BORROW()), `${path} offers Borrow 60`);
  }
});

test("rewards card: no offer while loans are off", () => {
  for (const [path, out] of Object.entries(rows(rewards({ loans: null })))) {
    assert.ok(!out.markup.includes(BORROW()), `${path} has no Borrow`);
  }
});

for (const [why, setup] of [
  ["the child can already afford it", { child: { ...LEO, points: 150 } }],
  ["it is more than the family allows", { loans: { max: 50, share: 50 } }],
  ["the child already has a loan", { child: { ...LEO, loan: { status: "open", amount: 20, owed: 10 } } }],
  ["the child has already asked", { child: { ...LEO, loan: { status: "pending", amount: 60 } } }],
  ["the profile is an adult", { child: { ...LEO, is_adult: true } }],
  ["the reward is a savings jar", { reward: { ...CINEMA, pool_enabled: true } }],
]) {
  test(`rewards card: no offer when ${why}`, () => {
    for (const [path, out] of Object.entries(rows(rewards(setup)))) {
      assert.ok(!out.markup.includes("tm-loan-btn"), `${path} has no loan button`);
    }
  });
}

test("rewards card: points held by a waiting claim count against what can be spent", () => {
  const out = rows(rewards({ child: { ...LEO, committed_points: 40 } }));
  assert.ok(out.classic.markup.includes(localize("rewards.loan_borrow", { points: "100" })));
});

for (const path of ["classic", "designed"]) {
  test(`rewards card: ${path} asks first, then calls request_loan for that reward`, async () => {
    const ctx = rewards();
    const borrow = rows(ctx)[path].controls.find((b) => (b.text || "").includes(BORROW()));
    assert.ok(borrow, "Borrow button");
    await borrow.click();
    assert.equal(ctx.card._loanAsk, "cinema");
    assert.deepEqual(ctx.calls, [], "nothing is sent on the first tap");

    const asked = rows(ctx)[path];
    assert.ok(asked.markup.includes(localize("rewards.loan_ask_title", { points: "60", points_name: "Stars" })));
    assert.ok(asked.markup.includes(localize("rewards.loan_ask_body", { share: "50" })));
    const ask = asked.controls.find((b) => (b.text || "").trim() === localize("rewards.loan_ask"));
    await ask.click();
    assert.deepEqual(plain(ctx.calls), [
      { domain: "taskmate", service: "request_loan", data: { child_id: "leo", reward_id: "cinema" } },
    ]);
    assert.equal(ctx.card._loanAsk, "");
  });
}

test("rewards card: Cancel closes the question without asking", async () => {
  const ctx = rewards();
  ctx.card._loanAsk = "cinema";
  const cancel = rows(ctx).classic.controls.find((b) => (b.text || "").trim() === localize("common.cancel"));
  await cancel.click();
  assert.equal(ctx.card._loanAsk, "");
  assert.deepEqual(ctx.calls, []);
});

for (const design of DESIGNS) {
  test(`rewards card: ${design} shows a waiting request and then what is owed`, () => {
    const waiting = rewards({ design, child: { ...LEO, loan: { status: "pending", amount: 60 } } });
    assert.ok(
      render(waiting.card.render()).markup.includes(localize("rewards.loan_asked", { points: "60", points_name: "Stars" })),
    );

    const open = rewards({
      design,
      child: { ...LEO, points: 155, loan: { status: "open", amount: 60, owed: 35, last_points: 10, last_repaid: 5 } },
    });
    const { markup } = render(open.card.render());
    assert.ok(markup.includes(localize("rewards.loan_title", { points: "60", points_name: "Stars" })));
    assert.ok(markup.includes(localize("rewards.loan_owes", { points: "35" })));
    assert.ok(markup.includes(localize("rewards.loan_last", { points: "10", kept: "5", repaid: "5" })));
    assert.match(markup, /tm-loan-bar"><i style="width:41\.6/);
  });

  test(`rewards card: ${design} has no loan strip without a loan`, () => {
    assert.ok(!render(rewards({ design }).card.render()).markup.includes("tm-loan-strip"));
  });
}

// ── approvals card ───────────────────────────────────────────────────────

const APPROVALS = "sensor.taskmate_pending_approvals";
const REQUEST = {
  type: "loan",
  child_id: "leo",
  child_name: "Leo",
  amount: 60,
  reward_name: "Cinema trip",
  requested_at: "2026-11-19T07:30:00+00:00",
};

function approvals(design, config = {}, loanRequests = [REQUEST]) {
  const calls = [];
  const c = new ApprovalsCard();
  c.setConfig({ entity: APPROVALS, card_design: design, ...config });
  c.hass = {
    states: {
      [APPROVALS]: {
        state: "1",
        attributes: { chore_completions: [], points_name: "Stars", ...(loanRequests ? { loan_requests: loanRequests } : {}) },
      },
    },
    callService: async (domain, service, data) => calls.push({ domain, service, data }),
  };
  c._loading = {};
  return { c, calls };
}

const ASKS = () => localize("approvals.loan_request_text", { child: "Leo", points: "60", points_name: "Stars" });

for (const design of DESIGNS) {
  test(`approvals card: ${design} lists a loan request and what it is for`, () => {
    const { markup } = render(approvals(design).c.render());
    assert.ok(markup.includes(ASKS()), "names the child and the amount");
    assert.ok(markup.includes(localize("approvals.loan_for", { reward: "Cinema trip" })), "names the reward");
    assert.ok(!markup.includes(localize("approvals.no_pending_approvals")), "not the empty state");
  });

  for (const [label, service] of [["approvals.approve", "approve_loan"], ["approvals.reject", "decline_loan"]]) {
    test(`approvals card: ${design} ${service} calls the parent service for that child`, async () => {
      const { c, calls } = approvals(design);
      const { controls } = render(c.render());
      const btn = controls.find(
        (b) => (b.attr("title") || "") === localize(label) || (b.text || "").includes(localize(label)),
      );
      assert.ok(btn, `${label} button`);
      await btn.click();
      assert.equal(JSON.stringify(calls), JSON.stringify([{ domain: "taskmate", service, data: { child_id: "leo" } }]));
    });
  }

  test(`approvals card: ${design} is empty without requests, and hides another child's`, () => {
    assert.ok(render(approvals(design, {}, null).c.render()).markup.includes(localize("approvals.no_pending_approvals")));
    assert.ok(!render(approvals(design, { child_id: "mia" }).c.render()).markup.includes(ASKS()));
  });
}

// ── points card ──────────────────────────────────────────────────────────

const OVERVIEW = "sensor.taskmate_overview";

function points(design, child) {
  const calls = [];
  const c = new PointsCard();
  c.setConfig({ entity: OVERVIEW, card_design: design });
  c.hass = {
    states: { [OVERVIEW]: { state: "1", attributes: { children: [child], points_name: "Stars", points_icon: "mdi:star" } } },
    callService: async (domain, service, data) => calls.push({ domain, service, data }),
  };
  c._loading = {};
  return { c, calls };
}

const OWES = () => localize("points_card.loan_owes", { points: "35" });
const IN_DEBT = { id: "leo", name: "Leo", points: 155, loan: { status: "open", amount: 60, owed: 35 } };

for (const design of DESIGNS) {
  test(`points card: ${design} shows what is owed under the balance`, () => {
    assert.ok(render(points(design, IN_DEBT).c.render()).markup.includes(OWES()));
  });

  test(`points card: ${design} shows nothing without an open loan`, () => {
    for (const child of [
      { id: "leo", name: "Leo", points: 90 },
      { id: "leo", name: "Leo", points: 90, loan: { status: "pending", amount: 60 } },
    ]) {
      assert.ok(!render(points(design, child).c.render()).markup.includes("tm-owes"));
    }
  });

  test(`points card: ${design} forgives on the second tap`, async () => {
    const { c, calls } = points(design, IN_DEBT);
    const first = render(c.render()).controls.find((b) => (b.text || "").trim() === localize("points_card.loan_forgive"));
    assert.ok(first, "Forgive button");
    await first.click();
    assert.deepEqual(calls, [], "the first tap only asks");
    const confirm = render(c.render()).controls.find(
      (b) => (b.text || "").trim() === localize("points_card.loan_forgive_confirm", { points: "35" }),
    );
    assert.ok(confirm, "the button now asks to confirm");
    await confirm.click();
    assert.deepEqual(plain(calls), [{ domain: "taskmate", service: "forgive_loan", data: { child_id: "leo" } }]);
  });
}

// ── panel settings ───────────────────────────────────────────────────────

function settingsHtml(settings = {}) {
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key) => key;
  p._hass = null;
  p._state = { children: [], chores: [], rewards: [], task_groups: [], settings: { points_name: "Stars", ...settings } };
  return p._renderSettingsTab();
}

test("panel: the loans switch and its two numbers sit with the points settings, off by default", () => {
  const html = settingsHtml();
  const at = html.indexOf('data-setting="loans_enabled"');
  assert.ok(at > html.indexOf('data-setting="interest_percent"'), "after savings interest");
  assert.doesNotMatch(html, /data-setting="loans_enabled" checked/);
  assert.match(html, /data-setting="loan_max" value="50"/);
  assert.match(html, /data-setting="loan_repay_percent" value="50"/);
  assert.ok(html.includes("panel.settings_loans_enabled_hint"));
});

test("panel: saved loan settings are shown", () => {
  const html = settingsHtml({ loans_enabled: true, loan_max: 80, loan_repay_percent: 25 });
  assert.match(html, /data-setting="loans_enabled" checked/);
  assert.match(html, /data-setting="loan_max" value="80"/);
  assert.match(html, /data-setting="loan_repay_percent" value="25"/);
});

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render } = require("./harness.cjs");

const { get } = loadCard("taskmate-rewards-card.js");
const RewardsCard = get("taskmate-rewards-card");

const POINTS_ICON = "mdi:star";
const POINTS_NAME = "Stars";

function makeCard({ pendingClaims = [], config = {}, selectedChildId = null } = {}) {
  const card = new RewardsCard();
  card.config = { entity: "sensor.taskmate_rewards", ...config };
  card.hass = {
    states: {
      "sensor.taskmate_rewards": { attributes: { pending_reward_claims: pendingClaims } },
    },
  };
  card._selectedChildId = selectedChildId;
  return card;
}

/** Render one reward through both the classic row and the designed row. */
function renderRow(card, reward, children) {
  const childMap = Object.fromEntries(children.map((c) => [c.id, c]));
  return {
    classic: render(card._renderRewardRow(reward, POINTS_ICON, POINTS_NAME, childMap, children)),
    designed: render(card._designRewardRow(reward, children, POINTS_ICON, POINTS_NAME, "playroom")),
  };
}

function jackpot(cost, allocations) {
  const children = allocations.map((_, i) => ({ id: `kid${i + 1}`, name: `Kid ${i + 1}`, points: 999 }));
  const reward = {
    id: "jackpot",
    name: "Trampoline",
    icon: "mdi:gift",
    cost,
    is_jackpot: true,
    pool_enabled: true,
    assigned_to: [],
    pool_allocations: Object.fromEntries(children.map((c, i) => [c.id, allocations[i]])),
    jackpot_pool_total: allocations.reduce((sum, points) => sum + points, 0),
  };
  return { reward, children };
}

// ── Contribution bars ────────────────────────────────────────────────────
// Every segment is measured against the shared goal. Sizing a segment against
// an equal per-child share instead capped the over-contributor at their own
// slice, so a fully funded jackpot drew a part-empty bar (#874).

for (const { name, cost, allocations, widths } of [
  { name: "unequal contributions fill the shared goal", cost: 50, allocations: [40, 10], widths: [80, 20] },
  { name: "partial funding leaves only the unfunded portion empty", cost: 50, allocations: [30, 5], widths: [60, 10] },
  { name: "one child can fund the whole goal alone", cost: 50, allocations: [50, 0], widths: [100, 0] },
  { name: "three contributors have no equal-share rounding gap", cost: 50, allocations: [17, 17, 16], widths: [34, 34, 32] },
  { name: "an empty pool draws empty segments", cost: 50, allocations: [0, 0], widths: [0, 0] },
  { name: "a zero-cost jackpot never divides by zero", cost: 0, allocations: [0, 0], widths: [0, 0] },
]) {
  test(`jackpot bar: ${name}`, () => {
    const { reward, children } = jackpot(cost, allocations);
    const { classic, designed } = renderRow(makeCard(), reward, children);

    const segments = classic.all(/class="jackpot-segment color-(\d+)"\s+style="width:\s*([\d.]+)%"/g);
    assert.deepEqual(segments.map(([, width]) => Number(width)), widths);
    assert.deepEqual(segments.map(([color]) => Number(color)), allocations.map((_, i) => i));

    const percentages = classic.all(/class="jackpot-pct">\((\d+)%\)/g).map(Number);
    // Only children who put something in get a chip (bar segments stay).
    assert.deepEqual(percentages, cost > 0 ? widths.filter((_, i) => allocations[i] > 0) : []);

    const designedWidths = designed.all(/<i style="width:([\d.]+)%;background:/g).map(Number);
    assert.deepEqual(designedWidths, widths, "every design measures contributions the same way");

    assert.doesNotMatch(classic.markup + designed.markup, /NaN|Infinity|undefined%/);
  });
}

test("jackpot bar: the selected child does not change the contributions shown", () => {
  const { reward, children } = jackpot(50, [40, 10]);
  const asFirst = renderRow(makeCard({ selectedChildId: "kid1" }), reward, children);
  const asSecond = renderRow(makeCard({ selectedChildId: "kid2" }), reward, children);

  const widths = (rendered) => rendered.all(/class="jackpot-segment color-\d+"\s+style="width:\s*([\d.]+)%"/g).map(Number);
  assert.deepEqual(widths(asFirst.classic), [80, 20]);
  assert.deepEqual(widths(asSecond.classic), widths(asFirst.classic));
  assert.match(asFirst.classic.markup, /50\/50/);
  assert.match(asSecond.classic.markup, /50\/50/);
});

// ── Shared jackpot lock ──────────────────────────────────────────────────
// A jackpot is one pool redeemed once per funding cycle, so a claim from any
// contributor puts it into "awaiting approval" for everyone (#873).

test("a sibling's pending jackpot claim locks the reward for every child", () => {
  const { reward, children } = jackpot(50, [40, 10]);
  const pendingClaims = [{ reward_id: "jackpot", child_id: "kid1", approved: false }];

  for (const childId of ["kid1", "kid2"]) {
    const card = makeCard({ pendingClaims, selectedChildId: childId });
    const { classic, designed } = renderRow(card, reward, children);

    assert.match(classic.markup, /pending-approval/, `${childId}: classic row should read as pending`);
    assert.ok(!classic.control(/class="[^"]*claim-btn/), `${childId}: classic Redeem should be gone`);
    assert.ok(!classic.control(/class="[^"]*pool-/), `${childId}: classic pool controls should be gone`);
    assert.match(designed.markup, /awaiting|pending/i, `${childId}: designed row should read as pending`);
  }
});

test("a pending jackpot claim is not confused with another reward's claim", () => {
  const { reward, children } = jackpot(50, [50, 0]);
  const card = makeCard({
    pendingClaims: [{ reward_id: "other-reward", child_id: "kid2", approved: false }],
    selectedChildId: "kid2",
  });
  const { classic } = renderRow(card, reward, children);

  assert.doesNotMatch(classic.markup, /pending-approval/);
});

test("an ordinary reward only locks for the child who claimed it", () => {
  const children = [
    { id: "kid1", name: "Kid 1", points: 100 },
    { id: "kid2", name: "Kid 2", points: 100 },
  ];
  const reward = { id: "ice-cream", name: "Ice cream", cost: 20, is_jackpot: false, assigned_to: [] };
  const pendingClaims = [{ reward_id: "ice-cream", child_id: "kid1", approved: false }];

  const claimer = renderRow(makeCard({ pendingClaims, selectedChildId: "kid1" }), reward, children);
  const sibling = renderRow(makeCard({ pendingClaims, selectedChildId: "kid2" }), reward, children);

  assert.match(claimer.classic.markup, /pending-approval/);
  assert.doesNotMatch(sibling.classic.markup, /pending-approval/);
  assert.ok(sibling.classic.control(/class="[^"]*claim-btn/), "the sibling can still claim");
});

// ── Claim button wiring ──────────────────────────────────────────────────

test("the classic Redeem button calls the claim handler with the reward and child", async () => {
  const children = [{ id: "kid1", name: "Kid 1", points: 100 }];
  const reward = { id: "ice-cream", name: "Ice cream", cost: 20, is_jackpot: false, assigned_to: [] };
  const card = makeCard({ selectedChildId: "kid1" });

  const calls = [];
  card._promptClaim = (reward, child) => calls.push([reward.id, child.id]);

  const { classic } = renderRow(card, reward, children);
  const claim = classic.control(/class="[^"]*claim-btn/);
  assert.ok(claim, "a claim button is rendered");
  assert.equal(claim.disabled, false);
  await claim.click();

  assert.deepEqual(calls, [["ice-cream", "kid1"]]);
});

test("the classic Redeem button is disabled when the child cannot afford it", () => {
  const children = [{ id: "kid1", name: "Kid 1", points: 5 }];
  const reward = { id: "ice-cream", name: "Ice cream", cost: 20, is_jackpot: false, assigned_to: [] };

  const { classic } = renderRow(makeCard({ selectedChildId: "kid1" }), reward, children);
  const claim = classic.control(/class="[^"]*claim-btn/);

  assert.ok(claim);
  assert.equal(claim.disabled, true);
  assert.match(claim.attrs, /cant-afford/);
});

// ── Progress follows the selected child ──────────────────────────────────
// With no child_id pinned, the progress bar measured every child against the
// first child's points, so switching tabs changed the balance and the claim
// button but not the bar (#1068).

function progress(rendered) {
  const classic = rendered.classic.all(/class="progress-fill" style="width: ([\d.]+)%"/g).map(Number);
  const designed = rendered.designed.all(/<div class="bar"><i style="width:([\d.]+)%;/g).map(Number);
  return { classic, designed };
}

test("the progress bar follows the selected child, not the first one", () => {
  const children = [
    { id: "kid1", name: "Kid 1", points: 30 },
    { id: "kid2", name: "Kid 2", points: 10 },
  ];
  const reward = { id: "film", name: "Film night", cost: 40, is_jackpot: false, assigned_to: [] };

  const first = renderRow(makeCard({ selectedChildId: "kid1" }), reward, children);
  const second = renderRow(makeCard({ selectedChildId: "kid2" }), reward, children);

  assert.deepEqual(progress(first), { classic: [75], designed: [75] });
  assert.deepEqual(progress(second), { classic: [25], designed: [25] });
  assert.match(first.classic.markup, /30\/40/);
  assert.match(second.classic.markup, /10\/40/);
});

test("a card pinned to a child still shows that child's progress", () => {
  const children = [
    { id: "kid1", name: "Kid 1", points: 30 },
    { id: "kid2", name: "Kid 2", points: 10 },
  ];
  const reward = { id: "film", name: "Film night", cost: 40, is_jackpot: false, assigned_to: [] };

  const pinned = renderRow(makeCard({ config: { child_id: "kid2" } }), reward, children);

  assert.deepEqual(progress(pinned), { classic: [25], designed: [25] });
});

// With no child_id pinned, every tab listed every reward, so a child was shown
// a reward assigned only to a sibling, with a claim button the backend then
// refused (#1074). The selected tab now filters the list like a pinned card.

function fullCard(selectedChildId, design, rewards) {
  const card = new RewardsCard();
  card.config = { entity: "sensor.taskmate_overview", ...(design ? { card_design: design } : {}) };
  card.hass = {
    states: {
      "sensor.taskmate_overview": {
        state: "2",
        attributes: {
          children: [
            { id: "kid1", name: "Kid 1", points: 30 },
            { id: "kid2", name: "Kid 2", points: 10 },
          ],
          rewards,
        },
      },
    },
  };
  card._selectedChildId = selectedChildId;
  return render(card.render()).markup;
}

const OPEN = { id: "film", name: "Film night", cost: 40, assigned_to: [] };
const SIBLING = { id: "bike", name: "Bike ride", cost: 20, assigned_to: ["kid2"] };

for (const design of [null, "playroom"]) {
  const label = design || "classic";

  test(`${label}: a tab lists only the rewards that child can have`, () => {
    const kid1 = fullCard("kid1", design, [OPEN, SIBLING]);
    const kid2 = fullCard("kid2", design, [OPEN, SIBLING]);
    assert.match(kid1, /Film night/);
    assert.doesNotMatch(kid1, /Bike ride/);
    assert.match(kid2, /Film night/);
    assert.match(kid2, /Bike ride/);
  });

  test(`${label}: the tabs stay when the selected child has no rewards`, () => {
    const kid1 = fullCard("kid1", design, [SIBLING]);
    assert.doesNotMatch(kid1, /Bike ride/);
    assert.match(kid1, /Kid 2/);
  });
}

// ── Pool icon greys out until the pool is full ───────────────────────────
// Jackpot and savings-jar rows showed a purple circle even when far from the
// goal, so they looked redeemable. The classic circle now uses the same grey
// as an unaffordable claim button until the pool is full.

const NOT_READY = /class="reward-icon-container not-ready"/;
const READY = /class="reward-icon-container\s*"/;

function savingsJar(allocation) {
  const children = [{ id: "kid1", name: "Kid 1", points: 999 }];
  const reward = {
    id: "jar",
    name: "Bike",
    icon: "mdi:gift",
    cost: 20,
    is_jackpot: false,
    pool_enabled: true,
    assigned_to: [],
    pool_allocations: { kid1: allocation },
  };
  return { reward, children };
}

test("pool icon: an underfunded jackpot is grey with a child selected", () => {
  const { reward, children } = jackpot(50, [20, 10]);
  const { classic } = renderRow(makeCard({ selectedChildId: "kid1" }), reward, children);
  assert.match(classic.markup, NOT_READY);
});

test("pool icon: an underfunded jackpot is grey with no child selected", () => {
  const { reward, children } = jackpot(50, [20, 10]);
  const { classic } = renderRow(makeCard(), reward, children);
  assert.match(classic.markup, NOT_READY);
  assert.match(classic.markup, /reward-icon-container not-ready" title="[^"]+"/);
});

test("pool icon: a full jackpot is the normal colour", () => {
  const { reward, children } = jackpot(50, [40, 10]);
  const { classic } = renderRow(makeCard({ selectedChildId: "kid1" }), reward, children);
  assert.match(classic.markup, READY);
  assert.doesNotMatch(classic.markup, /not-ready/);
});

test("pool icon: a savings jar follows the selected child's allocation", () => {
  const low = savingsJar(5);
  assert.match(renderRow(makeCard({ selectedChildId: "kid1" }), low.reward, low.children).classic.markup, NOT_READY);

  const full = savingsJar(20);
  const fullMarkup = renderRow(makeCard({ selectedChildId: "kid1" }), full.reward, full.children).classic.markup;
  assert.match(fullMarkup, READY);
  assert.doesNotMatch(fullMarkup, /not-ready/);

  const noChild = renderRow(makeCard(), low.reward, low.children).classic.markup;
  assert.match(noChild, READY);
  assert.doesNotMatch(noChild, /not-ready/);
});

test("pool icon: a regular unaffordable reward still uses the grey claim button", () => {
  const children = [{ id: "kid1", name: "Kid 1", points: 5 }];
  const reward = { id: "ice-cream", name: "Ice cream", cost: 20, is_jackpot: false, assigned_to: [] };
  const { classic } = renderRow(makeCard({ selectedChildId: "kid1" }), reward, children);
  assert.match(classic.markup, /class="claim-btn cant-afford\s*"/);
  assert.doesNotMatch(classic.markup, /not-ready/);
});

// ── Wallet progress uses the spendable balance, capped at the cost ──────────
// A child with 89,846 points but a big claim waiting drew a full bar and
// "89,846/1": the bar used gross points and the label was never capped.

test("wallet progress uses spendable_balance, not gross points", () => {
  const card = makeCard({ config: { child_id: "kid1" } });
  const reward = { id: "bike", name: "Bike", icon: "mdi:bike", cost: 100, assigned_to: [] };
  const children = [{ id: "kid1", name: "Kid 1", points: 90, committed_points: 60, spendable_balance: 30 }];
  const { classic, designed } = renderRow(card, reward, children);
  assert.match(classic.markup, /width: 30%/);
  assert.match(classic.markup, /30\/100/);
  assert.match(designed.markup, /width:30%/);
});

test("without spendable_balance, progress falls back to points less committed", () => {
  const card = makeCard({ config: { child_id: "kid1" } });
  const reward = { id: "bike", name: "Bike", icon: "mdi:bike", cost: 100, assigned_to: [] };
  const { classic } = renderRow(card, reward, [{ id: "kid1", name: "Kid 1", points: 90, committed_points: 60 }]);
  assert.match(classic.markup, /30\/100/);
  const neg = renderRow(card, reward, [{ id: "kid1", name: "Kid 1", points: -20 }]);
  assert.match(neg.classic.markup, /width: 0%/);
  assert.match(neg.classic.markup, />0\/100/);
});

test("the progress label never shows more than the cost", () => {
  const card = makeCard({ config: { child_id: "kid1" } });
  const reward = { id: "sweet", name: "Sweet", icon: "mdi:candy", cost: 1, assigned_to: [] };
  const children = [{ id: "kid1", name: "Kid 1", points: 45, spendable_balance: 45 }];
  const { classic, designed } = renderRow(card, reward, children);
  assert.match(classic.markup, />1\/1 /);
  assert.doesNotMatch(classic.markup, /45\/1/);
  assert.doesNotMatch(designed.markup, /45/);
});

// ── Jackpot contributor chips ────────────────────────────────────────────
// Twelve children drew twelve chips even at 0%, and a long name wrapped over
// several lines with ": 0" left on its own.

test("jackpot chips: only contributors get one; the amount stays on the name line", () => {
  const long = "Aleksandra Wiśniewska-Kowalczyk";
  const { reward, children } = jackpot(50, [40, 0, 0]);
  children[0].name = long;
  const { classic, designed } = renderRow(makeCard(), reward, children);
  assert.equal(classic.all(/class="jackpot-child-contribution"/g).length, 1);
  assert.ok(!classic.markup.includes("Kid 2") && !classic.markup.includes("Kid 3"));
  assert.match(classic.markup, new RegExp(`title="${long}: 40"`));
  assert.match(classic.markup, new RegExp(`<strong class="jackpot-name">${long}</strong>\\s*<span class="jackpot-val">:`));
  assert.equal(designed.all(/class="chip rw-contrib"/g).length, 1);
  // A very narrow chip row drops the percentage, never the name.
  const src = require("node:fs").readFileSync(require("node:path").join(require("./harness.cjs").WWW, "taskmate-rewards-card.js"), "utf8");
  assert.match(src, /\.jackpot-breakdown \{ container-type: inline-size; \}\s*@container \(max-width: 200px\) \{\s*\.jackpot-child-contribution \.jackpot-pct \{ display: none; \}/);
  // Every segment of the bar is still drawn.
  assert.equal(classic.all(/class="jackpot-segment /g).length, 3);
});

test("jackpot chips: an empty pool draws no chip row at all", () => {
  const { reward, children } = jackpot(50, [0, 0]);
  const { classic, designed } = renderRow(makeCard(), reward, children);
  assert.ok(!classic.markup.includes("jackpot-breakdown"));
  assert.ok(!designed.markup.includes("rw-pool-foot"));
});

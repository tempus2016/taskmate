const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { loadCard, render, localize, WWW } = require("./harness.cjs");

// Mystery box reward: the rewards card (classic and designed rows, the
// confirm dialog) and the panel's reward dialog. The draw itself is made by
// Home Assistant; the card only shows what the rewards sensor says.

const ENTITY = "sensor.taskmate_overview";
const plain = (v) => JSON.parse(JSON.stringify(v));

const KIDS = [
  { id: "kid1", name: "Leo", points: 90, spendable_balance: 90 },
  { id: "kid2", name: "Mia", points: 10 },
];

function rewardsCard({ claims = [], gifting = false, selected = "kid1" } = {}) {
  const RewardsCard = loadCard("taskmate-rewards-card.js").get("taskmate-rewards-card");
  const card = new RewardsCard();
  card.config = { entity: ENTITY };
  const calls = [];
  card.hass = {
    states: { [ENTITY]: { attributes: { pending_reward_claims: claims, children: KIDS, ...(gifting ? { reward_gifting: true } : {}) } } },
    callService: async (...args) => { calls.push(args); },
  };
  card._selectedChildId = selected;
  card._calls = calls;
  return card;
}

function rows(card, reward) {
  const childMap = Object.fromEntries(KIDS.map((c) => [c.id, c]));
  return {
    classic: render(card._renderRewardRow(reward, "mdi:star", "Stars", childMap, KIDS)),
    designed: render(card._designRewardRow(reward, KIDS, "mdi:star", "Stars", "playroom")),
  };
}

const BOX = { id: "box", name: "Mystery box", cost: 40, assigned_to: [], is_available: true, mystery: { count: 4 } };
const SHOWN = {
  ...BOX,
  mystery: {
    count: 3,
    prizes: [
      { name: "Ice cream", tier: "common" },
      { name: "60 points back", tier: "rare", points: 60 },
      { name: "Day out", tier: "very_rare" },
    ],
  },
};

test("mystery: an ordinary reward shows nothing new in either design", () => {
  const { classic, designed } = rows(rewardsCard(), { id: "ice", name: "Ice cream", cost: 40, assigned_to: [] });
  for (const view of [classic, designed]) {
    assert.doesNotMatch(view.markup, /tm-myst/);
    assert.ok(!view.markup.includes(localize("rewards.mystery_label")));
  }
});

test("mystery: a box keeps its prizes secret unless the sensor lists them", () => {
  const { classic, designed } = rows(rewardsCard(), BOX);
  for (const view of [classic, designed]) {
    assert.ok(view.markup.includes(localize("rewards.mystery_label")));
    assert.ok(view.markup.includes(localize("rewards.mystery_count", { count: 4 })));
    assert.doesNotMatch(view.markup, /tm-myst-list/);
    // The fixed cost is what the row charges.
    assert.match(view.markup, /40/);
  }
  const open = designed.controls.find((c) => c.text === localize("rewards.mystery_open"));
  assert.ok(open && !open.disabled, "the designed button says Open a box");
});

test("mystery: shown odds are words, with points back marked", () => {
  const { classic, designed } = rows(rewardsCard(), SHOWN);
  for (const view of [classic, designed]) {
    assert.match(view.markup, /tm-myst-list/);
    assert.match(view.markup, /Ice cream<\/span><span class="tm-myst-tier tm-myst-common">/);
    assert.ok(view.markup.includes(localize("rewards.mystery_common")));
    assert.ok(view.markup.includes(localize("rewards.mystery_rare")));
    assert.ok(view.markup.includes(localize("rewards.mystery_very_rare")));
    assert.match(view.markup, /tm-myst-pts">\+60/);
    // The list carries no numbers but the points back.
    const list = view.markup.match(/<ul class="tm-myst-list">[\s\S]*?<\/ul>/)[0];
    assert.deepEqual(list.match(/\d+/g), ["60", "60"]);
  }
});

test("mystery: an unknown tier from the sensor falls back to common", () => {
  const odd = { ...BOX, mystery: { count: 1, prizes: [{ name: "Odd", tier: 'x" onload="y' }] } };
  const { classic } = rows(rewardsCard(), odd);
  assert.match(classic.markup, /tm-myst-tier tm-myst-common"/);
  assert.doesNotMatch(classic.markup, /onload/);
});

test("mystery: an empty box says why and cannot be opened", () => {
  const empty = { ...BOX, is_available: false, mystery: { empty: true } };
  const { classic, designed } = rows(rewardsCard(), empty);
  for (const view of [classic, designed]) {
    assert.ok(view.markup.includes(localize("rewards.mystery_empty")));
    assert.ok(!view.controls.some((c) => c.attrs.includes("claim-btn") || c.text === localize("rewards.mystery_open")), "no claim button");
  }
});

test("mystery: the prize on the child's waiting claim is revealed, to that child only", () => {
  const claims = [{ claim_id: "c1", reward_id: "box", child_id: "kid1", reward_name: "Mystery box: 60 points back", prize: { name: "60 points back", points: 60 } }];
  const mine = rows(rewardsCard({ claims }), BOX);
  for (const view of [mine.classic, mine.designed]) {
    assert.ok(view.markup.includes(localize("rewards.mystery_won", { prize: "60 points back" })));
    assert.match(view.markup, /class="tm-myst-won" role="status"/);
    assert.ok(view.markup.includes(localize("rewards.awaiting_approval")));
  }
  const sibling = rows(rewardsCard({ claims, selected: "kid2" }), BOX);
  for (const view of [sibling.classic, sibling.designed]) {
    assert.doesNotMatch(view.markup, /tm-myst-won/);
  }
});

test("mystery: the confirm dialog says the prize is a surprise and never offers a gift", async () => {
  const card = rewardsCard({ gifting: true });
  card._promptClaim(BOX, KIDS[0]);
  const view = render(card._renderConfirmDialog("mdi:star", "Stars"));
  assert.ok(view.markup.includes(localize("rewards.mystery_confirm")));
  assert.doesNotMatch(view.markup, /gift-picker/);
  await card._confirmClaim();
  // The claim is the ordinary service call: no prize is chosen in the browser.
  assert.deepEqual(plain(card._calls), [["taskmate", "claim_reward", { reward_id: "box", child_id: "kid1" }]]);

  const ordinary = rewardsCard();
  ordinary._promptClaim({ id: "ice", name: "Ice cream", cost: 40, assigned_to: [] }, KIDS[0]);
  assert.ok(!render(ordinary._renderConfirmDialog("mdi:star", "Stars")).markup.includes(localize("rewards.mystery_confirm")));
});

test("mystery: the card draws nothing itself and its reveal never loops", () => {
  const src = fs.readFileSync(path.join(WWW, "taskmate-rewards-card.js"), "utf8");
  assert.doesNotMatch(src, /Math\.random|getRandomValues/);
  const reveal = src.match(/animation: tm-myst-reveal[^;]*;/);
  assert.ok(reveal, "the reveal has an animation");
  assert.doesNotMatch(reveal[0], /infinite/);
  assert.match(reveal[0], / 1 both;/);
});

// ── panel ───────────────────────────────────────────────────────────────

function panel(reward) {
  const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => `${key}${Object.keys(params).length ? ":" + JSON.stringify(params) : ""}`;
  p._state = { children: [{ id: "kid1", name: "Leo" }], rewards: reward ? [reward] : [], settings: { points_name: "Stars" } };
  const sent = [];
  p._callWS = async (msg) => { sent.push(msg); return { ok: true, res: {} }; };
  p._fetchState = async () => {};
  p._render = () => {};
  p._closeDialog = () => {};
  p._syncIconPickers = () => {};
  p._showToast = (kind, msg) => sent.push({ toast: kind, msg });
  p._openDialog = (dialog) => { p._dialog = dialog; };
  p._sent = sent;
  return p;
}

const STORED = {
  id: "box", name: "Mystery box", cost: 40, icon: "mdi:gift", assigned_to: [],
  mystery_box: true, mystery_show_odds: true, mystery_no_repeats: false,
  mystery_prizes: [
    { id: "ice", name: "Ice cream", weight: 40, points: 0 },
    { id: "back", name: "60 points back", weight: 15, points: 60 },
  ],
};

test("panel: a new reward is not a mystery box and the section stays closed", async () => {
  const p = panel();
  p._openRewardDialog();
  const html = p._renderRewardDialog();
  assert.match(html, /data-section="mystery">/);
  assert.match(html, /data-field="mystery_box"/);
  assert.doesNotMatch(html, /mystery_prizes\[/);
  p._dialog.data.name = "Ice cream";
  await p._doSaveReward();
  const msg = p._sent.find((m) => m.type === "taskmate/add_reward");
  assert.equal(msg.mystery_box, false);
  assert.deepEqual(plain(msg.mystery_prizes), []);
});

test("panel: editing a box lists its prizes and saves them with their ids", async () => {
  const p = panel(STORED);
  p._openRewardDialog("box");
  const html = p._renderRewardDialog();
  assert.match(html, /data-section="mystery" open/);
  assert.match(html, /data-field="mystery_prizes\[0\]\.name" value="Ice cream"/);
  assert.match(html, /data-field="mystery_prizes\[1\]\.weight" value="15"/);
  assert.match(html, /data-field="mystery_prizes\[1\]\.points" value="60"/);
  assert.match(html, /data-field="mystery_show_odds" checked/);
  assert.doesNotMatch(html, /data-field="is_jackpot"/, "a box is never a jackpot");

  // Rows are copies: typing must not change the stored reward before saving.
  p._dialog.data.mystery_prizes[0].name = "Big ice cream";
  assert.equal(p._state.rewards[0].mystery_prizes[0].name, "Ice cream");

  p._mysteryAddPrize();
  assert.equal(p._dialog.data.mystery_prizes.length, 3);
  p._dialog.data.mystery_prizes[2].name = " Day out ";
  p._dialog.data.mystery_prizes[2].weight = 5;
  p._mysteryDelPrize(1);
  await p._doSaveReward();
  const msg = p._sent.find((m) => m.type === "taskmate/update_reward");
  assert.equal(msg.mystery_box, true);
  assert.equal(msg.is_jackpot, false);
  assert.equal(msg.cost, 40);
  assert.deepEqual(plain(msg.mystery_prizes), [
    { id: "ice", name: "Big ice cream", weight: 40, points: 0 },
    { name: "Day out", weight: 5, points: 0 },
  ]);
});

test("panel: no more than 10 prize rows", () => {
  const p = panel(STORED);
  p._openRewardDialog("box");
  for (let i = 0; i < 20; i += 1) p._mysteryAddPrize();
  assert.equal(p._dialog.data.mystery_prizes.length, 10);
  assert.match(p._renderRewardDialog(), /data-act="mystery-add-prize"[^>]*disabled/);
});

test("panel: a streak freeze cannot also be a mystery box", async () => {
  const p = panel({ ...STORED, streak_freeze: true });
  p._openRewardDialog("box");
  assert.doesNotMatch(p._renderRewardDialog(), /data-section="mystery"/);
  await p._doSaveReward();
  assert.equal(p._sent.find((m) => m.type === "taskmate/update_reward").mystery_box, false);
});

test("panel: the reward card marks a mystery box", () => {
  const p = panel(STORED);
  assert.match(p._renderRewardCard(STORED, "Stars"), /📦 panel\.reward_mystery_section/);
  assert.doesNotMatch(p._renderRewardCard({ ...STORED, mystery_box: false }, "Stars"), /reward_mystery_section/);
});

test("rewards card: a prize row wraps before its name is squeezed to single letters", () => {
  const css = fs.readFileSync(path.join(WWW, "taskmate-rewards-card.js"), "utf8");
  assert.match(css, /\.tm-myst-list li \{[^}]*flex-wrap: wrap/);
  assert.match(css, /\.tm-myst-name \{ flex: 1 1 8em;/);
});

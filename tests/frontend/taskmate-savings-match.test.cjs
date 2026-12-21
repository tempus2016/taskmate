// Parent match on savings goals: "reach X and your parents add +Y".
//
// The wishlist card shows the promise up front (a tag, a mark on the bar, a
// line under it) and, once it is paid, a third stripe. The rewards card shows
// the same promise under a savings jar, in the classic row AND the designed
// row. Neither card changes for a wish or reward without a match, and the
// reward's cost is never restated.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const ENTITY = "sensor.taskmate_overview";
const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];

// ── wishlist card ────────────────────────────────────────────────────────

const WishCard = loadCard("taskmate-wishlist-card.js").get("taskmate-wishlist-card");
const BOARD = { id: "w1", name: "Skateboard", target: 500, status: "active", saved: 300 };

function wishCard(wish, { design = "classic", spendable = 1000, calls = [] } = {}) {
  const c = new WishCard();
  c.setConfig({ entity: ENTITY, child_id: "mia", card_design: design });
  c.hass = {
    states: {
      [ENTITY]: { state: "ok", attributes: {
        children: [{ id: "mia", name: "Mia", points: spendable, spendable_balance: spendable }],
        points_icon: "mdi:star", points_name: "Stars",
      } },
      "sensor.mia_wishlist": { state: "1", attributes: { wishlist_child_id: "mia", wishes: [wish], wish_max_open: 5 } },
    },
    callService: async (domain, service, data) => { calls.push(JSON.parse(JSON.stringify({ domain, service, data }))); },
  };
  return c;
}

const button = (rendered, label) => rendered.controls.find((c) => c.tag === "button" && c.text === label);

for (const design of DESIGNS) {
  test(`wishlist — ${design} shows the promise up front, with a mark on the bar`, () => {
    const { markup } = render(wishCard({ ...BOARD, match: { at: 400, points: 100 } }, { design }).render());
    assert.ok(markup.includes(localize("wishlist.match_tag")));
    assert.ok(markup.includes(localize("wishlist.match_promise", { mark: 400, points: 100 })));
    assert.match(markup, /class="wl-mark" style="inset-inline-start:80%"/);
    assert.ok(markup.includes(localize("wishlist.target_tag", { points: 500 })), "the target is still 500");
    assert.ok(!markup.includes('class="wl-match"'), "nothing is in the bar until it is paid");
  });

  test(`wishlist — ${design} shows a paid match as its own stripe`, () => {
    const { markup } = render(wishCard({ ...BOARD, saved: 400, matched: 100 }, { design }).render());
    assert.match(markup, /class="wl-match" style="width:20%"/);
    assert.ok(markup.includes(localize("wishlist.legend_match", { points: 100 })));
    assert.ok(markup.includes(localize("wishlist.match_paid", { points: 100 })));
    assert.ok(!markup.includes('class="wl-mark"'), "the mark goes once the promise is kept");
    assert.ok(markup.includes(localize("wishlist.fully_funded")), "400 saved + 100 matched reaches 500");
  });
}

test("wishlist — a wish without a match renders no match markup at all", () => {
  const { markup } = render(wishCard(BOARD).render());
  for (const cls of ["wl-mark", "wl-match", "wl-tag-match", "wl-match-note"]) {
    assert.ok(!markup.includes(`class="${cls}`), cls);
  }
  assert.ok(markup.includes(localize("wishlist.to_go", { points: 200 })));
});

test("wishlist — the child is only asked for the part the match does not cover", async () => {
  const c = wishCard({ ...BOARD, match: { at: 400, points: 100 } });
  const first = render(c.render());
  assert.ok(first.markup.includes(localize("wishlist.to_go", { points: 100 })), "500 - 300 - the 100 promised");
  await button(first, localize("wishlist.move_points")).click();
  assert.ok(button(render(c.render()), localize("wishlist.all_i_need", { points: 100 })));
});

test("wishlist — taking savings back out after the match leaves it in the wish", () => {
  const { markup } = render(wishCard({ ...BOARD, saved: 0, matched: 100 }).render());
  assert.ok(markup.includes(localize("wishlist.to_go", { points: 400 })), "the 100 still counts towards the target");
  assert.ok(!markup.includes(localize("wishlist.take_back")), "there is nothing of the child's own to take back");
  assert.ok(!markup.includes(localize("wishlist.fully_funded")));
});

test("wishlist — a declined wish drops the promise", () => {
  const { markup } = render(wishCard({ ...BOARD, status: "declined", saved: 0 }).render());
  assert.ok(!markup.includes(localize("wishlist.match_tag")));
});

// ── rewards card: savings jars ───────────────────────────────────────────

const RewardsCard = loadCard("taskmate-rewards-card.js").get("taskmate-rewards-card");
const KIDS = [{ id: "kid1", name: "Kid 1", points: 999 }, { id: "kid2", name: "Kid 2", points: 5 }];
const JAR = { id: "jar", name: "Lego", icon: "mdi:gift", cost: 500, is_jackpot: false, pool_enabled: true, assigned_to: [] };

function rewardRows(reward, selectedChildId = "kid1") {
  const card = new RewardsCard();
  card.config = { entity: ENTITY };
  card.hass = { states: { [ENTITY]: { state: "2", attributes: { children: KIDS, rewards: [reward] } } } };
  card._selectedChildId = selectedChildId;
  card._loading = {};
  return {
    classic: render(card._renderRewardRow(reward, "mdi:star", "Stars", {}, KIDS)).markup,
    designed: render(card._designRewardRow(reward, KIDS, "mdi:star", "Stars", "playroom")).markup,
  };
}

test("rewards — a jar shows the promise in both render paths", () => {
  const rows = rewardRows({ ...JAR, pool_allocations: { kid1: 300 }, match: { at: 400, points: 100 } });
  const promise = localize("rewards.match_promise", { mark: 400, points: 100 });
  assert.ok(rows.classic.includes(promise), "classic");
  assert.ok(rows.designed.includes(promise), "designed");
  assert.match(rows.classic, /class="cost-value">500</, "the cost is still 500");
});

test("rewards — once paid, the jar says so for that child only", () => {
  const reward = { ...JAR, pool_allocations: { kid1: 500, kid2: 0 }, match: { at: 400, points: 100 }, pool_matched: { kid1: 100 } };
  const paid = localize("rewards.match_paid", { points: 100 });
  const promise = localize("rewards.match_promise", { mark: 400, points: 100 });
  const mine = rewardRows(reward, "kid1");
  assert.ok(mine.classic.includes(paid) && mine.designed.includes(paid));
  assert.ok(!mine.classic.includes(promise));
  const sibling = rewardRows(reward, "kid2");
  assert.ok(sibling.classic.includes(promise) && sibling.designed.includes(promise));
  assert.ok(!sibling.classic.includes(paid));
});

test("rewards — a jar already past the mark when the match was added shows no promise", () => {
  const rows = rewardRows({ ...JAR, pool_allocations: { kid1: 450 }, match: { at: 400, points: 100 } });
  assert.ok(!rows.classic.includes("match-note") && !rows.designed.includes("rw-match"));
});

test("rewards — no match, no child or a jackpot: no match line", () => {
  const plain = rewardRows({ ...JAR, pool_allocations: { kid1: 300 } });
  assert.ok(!plain.classic.includes("match-note") && !plain.designed.includes("rw-match"));
  const noChild = rewardRows({ ...JAR, pool_allocations: { kid1: 300 }, match: { at: 400, points: 100 } }, null);
  assert.ok(!noChild.classic.includes("match-note") && !noChild.designed.includes("rw-match"));
  const jackpot = rewardRows({ ...JAR, is_jackpot: true, jackpot_pool_total: 300, pool_allocations: { kid1: 300 }, match: { at: 400, points: 100 } });
  assert.ok(!jackpot.classic.includes("match-note") && !jackpot.designed.includes("rw-match"));
});

// ── the panel ────────────────────────────────────────────────────────────

const Panel = loadCard("taskmate-panel.js").get("taskmate-panel");

function panelWith(wishes) {
  const panel = Object.create(Panel.prototype);
  panel._t = (key, params = {}) => [key, ...Object.values(params)].join(":");
  panel._state = { children: [{ id: "mia", name: "Mia" }], rewards: [], settings: { points_name: "Stars" }, wishes };
  return panel;
}

const SAVING = { id: "w1", child_id: "mia", name: "Skateboard", target: 500, status: "active", saved: 300, pledged: 0, remaining: 200, funded: false, pledges: [] };

test("panel — a reward's match is only sent for a child's own jar", () => {
  const panel = panelWith([]);
  const d = { pool_enabled: true, is_jackpot: false, match_pct: "80", match_points: "100" };
  assert.deepEqual({ ...panel._rewardMatchPayload(d) }, { match_pct: 80, match_points: 100 });
  assert.deepEqual({ ...panel._rewardMatchPayload({ ...d, pool_enabled: false }) }, { match_pct: 0, match_points: 0 });
  assert.deepEqual({ ...panel._rewardMatchPayload({ ...d, is_jackpot: true }) }, { match_pct: 0, match_points: 0 });
  assert.deepEqual({ ...panel._rewardMatchPayload({ ...d, match_pct: 250 }) }, { match_pct: 99, match_points: 100 });
});

test("panel — the reward editor offers the match only on a child's own jar", () => {
  const panel = panelWith([]);
  panel._dialog = { data: {} };
  const jar = panel._renderRewardMatch({ pool_enabled: true, match_pct: 80, match_points: 100 });
  assert.ok(jar.includes('data-field="match_pct"') && jar.includes('data-field="match_points"'));
  assert.ok(jar.includes(" open"), "a reward that has a match opens the section");
  assert.equal(panel._renderRewardMatch({ pool_enabled: false }), "");
  assert.equal(panel._renderRewardMatch({ pool_enabled: true, is_jackpot: true }), "");
});

test("panel — an active wish can be given a match until one is paid", () => {
  const open = panelWith([{ ...SAVING, match_pct: 80, match_points: 100, match_at: 400, remaining: 100 }])._renderWishlistsTab();
  assert.ok(open.includes('data-act="wish-match" data-id="w1"'));
  assert.ok(open.includes("panel.wish_match_promise:400:100"));
  const paid = panelWith([{ ...SAVING, saved: 400, match_pct: 80, match_points: 100, match_at: 400, match_paid: 100, remaining: 0, funded: true }])._renderWishlistsTab();
  assert.ok(!paid.includes('data-act="wish-match"'));
  assert.ok(paid.includes("panel.wish_match_paid:100"));
  assert.ok(paid.includes('class="tm-wl-match" style="width:20%"'));
  const plain = panelWith([SAVING])._renderWishlistsTab();
  assert.ok(!plain.includes("tm-wl-match") && !plain.includes("panel.wish_match_promise"));
});

test("panel — saving a match calls set_wish_match, and remove sends two zeros", async () => {
  const panel = panelWith([SAVING]);
  const calls = [];
  panel._doWishService = async (service, data) => { calls.push(JSON.parse(JSON.stringify({ service, data }))); return true; };
  panel._closeDialog = () => {};
  const toasts = [];
  panel._showToast = (kind, text) => toasts.push(text);
  panel._dialog = { kind: "wish-match", data: { wish_id: "w1", match_pct: "80", match_points: "100" } };
  await panel._doSaveWishMatch();
  await panel._doSaveWishMatch(true);
  panel._dialog.data.match_pct = "0";
  await panel._doSaveWishMatch();
  assert.deepEqual(calls, [
    { service: "set_wish_match", data: { wish_id: "w1", match_percent: 80, match_points: 100 } },
    { service: "set_wish_match", data: { wish_id: "w1", match_percent: 0, match_points: 0 } },
  ]);
  assert.deepEqual(toasts, ["panel.wish_err_match"], "half a match is refused in the dialog");
});

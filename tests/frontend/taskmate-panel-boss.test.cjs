// Co-op boss week: the Boss block at the top of the admin panel's Challenges page.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");
const plain = (value) => JSON.parse(JSON.stringify(value));

const boss = (extra = {}) => ({
  id: "b1", name: "The Mess Monster", emoji: "👾", status: "active", health: 500, damage: 310, remaining: 190,
  start: "2026-11-02", end: "2026-11-06", prize_points: 25, hits: [], ...extra,
});

function panelWith(b, extra = {}) {
  const panel = Object.create(TaskMatePanel.prototype);
  panel._t = (key, params = {}) => `${key}${Object.keys(params).length ? JSON.stringify(params) : ""}`;
  panel._hass = { language: "en", locale: { language: "en" }, config: { time_zone: "UTC" } };
  panel._state = {
    children: [{ id: "k1", name: "Malia" }, { id: "k2", name: "Vaiha" }],
    challenges: [],
    settings: { points_name: "Stars" },
    boss: b,
    ...extra,
  };
  panel._filter = "";
  panel._sent = [];
  panel._toasts = [];
  panel._callWS = async (msg) => { panel._sent.push(msg); return { ok: true }; };
  panel._fetchState = async () => {};
  panel._closeDialog = () => { panel._dialog = null; };
  panel._showToast = (kind, text) => { panel._toasts.push([kind, text]); };
  panel._openDialog = (dialog) => { panel._dialog = dialog; };
  return panel;
}

test("with no boss the Challenges page explains it and offers to start one", () => {
  const html = panelWith(null)._renderChallengesTab();
  assert.ok(html.includes("boss.default_title") && html.includes("panel.boss_intro"));
  assert.ok(html.includes('data-act="add-boss"') && !html.includes('data-act="clear-boss"'));
  assert.ok(html.indexOf("boss.default_title") < html.indexOf("panel.challenge_title"), "the boss sits above the challenges");
});

test("a boss being fought shows its health and prize, and can be edited or called off, not doubled", () => {
  const html = panelWith(boss({ prize_text: "Film night", include_adults: true }))._renderBossSection();
  assert.ok(html.includes("The Mess Monster") && html.includes("panel.boss_status_active"));
  assert.ok(html.includes("boss.health_left") && html.includes("190") && html.includes("500") && html.includes("width:38%"));
  assert.ok(html.includes("boss.prize_points") && html.includes("boss.prize_also") && html.includes("panel.boss_adults"));
  assert.ok(html.includes('data-act="edit-boss"') && html.includes("panel.boss_call_off"));
  assert.ok(!html.includes('data-act="add-boss"'), "one boss at a time");
});

test("a finished boss can be cleared or replaced, not edited", () => {
  for (const [status, pill] of [["won", "boss.status_won"], ["escaped", "boss.status_escaped"]]) {
    const html = panelWith(boss({ status }))._renderBossSection();
    assert.ok(html.includes(pill) && html.includes("panel.boss_clear") && html.includes('data-act="add-boss"'), status);
    assert.ok(!html.includes('data-act="edit-boss"'), status);
  }
});

test("the start sheet opens on a week from today and saves what was typed", async () => {
  const panel = panelWith(null);
  panel._haTodayKey = () => "2026-11-02";
  panel._openBossDialog(false);
  const d = panel._dialog.data;
  assert.equal(panel._dialog.kind, "boss");
  assert.deepEqual(plain([d.start, d.end, d.health, d.name]), ["2026-11-02", "2026-11-08", 200, "panel.boss_name_default"]);
  const sheet = panel._renderBossDialog();
  assert.ok(sheet.includes('data-field="health"') && sheet.includes('data-field="end"') && sheet.includes('data-act="save-boss"'));
  assert.ok(!sheet.includes('data-field="include_adults"'), "no grown-ups in the family: the switch stays out of the way");
  Object.assign(d, { name: " Sock Goblin ", emoji: "🧦", health: "350", prize_points: "25", prize_text: " Film night " });
  await panel._doSaveBoss();
  assert.deepEqual(plain(panel._sent), [{
    type: "taskmate/boss/save", name: "Sock Goblin", emoji: "🧦", health: 350, end: "2026-11-08",
    prize_points: 25, prize_text: "Film night", include_adults: false, start: "2026-11-02",
  }]);
  assert.deepEqual(plain(panel._toasts), [["ok", "panel.boss_saved"]]);
});

test("the grown-ups switch appears once the family has an adult profile", () => {
  const panel = panelWith(null, { children: [{ id: "k1", name: "Malia" }, { id: "mum", name: "Mum", is_adult: true }] });
  panel._haTodayKey = () => "2026-11-02";
  panel._openBossDialog(false);
  assert.ok(panel._renderBossDialog().includes('data-field="include_adults"'));
});

test("bad health or dates never reach the server", async () => {
  const panel = panelWith(null);
  panel._haTodayKey = () => "2026-11-02";
  for (const bad of [{ health: 0 }, { end: "2026-11-01" }, { end: "" }]) {
    panel._openBossDialog(false);
    Object.assign(panel._dialog.data, bad);
    await panel._doSaveBoss();
  }
  panel._openBossDialog(false);
  panel._dialog.data.name = "  ";
  await panel._doSaveBoss();
  assert.deepEqual(plain(panel._sent), []);
  assert.deepEqual(panel._toasts.map((t) => t[1]), ["panel.boss_invalid", "panel.boss_invalid", "panel.boss_invalid", "panel.toast_name_required"]);
});

test("editing a boss that has begun keeps its first day and names the boss", async () => {
  const panel = panelWith(boss());
  panel._openBossDialog(true);
  assert.equal(panel._dialog.mode, "edit");
  assert.match(panel._renderBossDialog(), /data-field="start"[^>]*disabled/);
  panel._dialog.data.end = "2026-11-09";
  await panel._doSaveBoss();
  const [msg] = panel._sent;
  assert.equal(msg.boss_id, "b1");
  assert.equal(msg.end, "2026-11-09");
  assert.ok(!("start" in msg));
});

test("calling off asks first; clearing a finished boss does not", async () => {
  const asked = [];
  let answer = false;
  const Panel = loadCard("taskmate-panel.js", { sandbox: { confirm: (text) => { asked.push(text); return answer; } } }).get("taskmate-panel");
  const withConfirm = (b) => Object.setPrototypeOf(panelWith(b), Panel.prototype);
  const panel = withConfirm(boss());
  await panel._doClearBoss();
  assert.equal(asked.length, 1);
  assert.deepEqual(plain(panel._sent), []);
  answer = true;
  await panel._doClearBoss();
  assert.deepEqual(plain(panel._sent), [{ type: "taskmate/boss/clear" }]);
  const done = withConfirm(boss({ status: "escaped" }));
  await done._doClearBoss();
  assert.equal(asked.length, 2);
  assert.deepEqual(plain(done._sent), [{ type: "taskmate/boss/clear" }]);
  assert.deepEqual(plain(done._toasts), [["ok", "panel.boss_cleared"]]);
});

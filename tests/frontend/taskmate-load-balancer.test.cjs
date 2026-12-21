const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

const plain = (v) => JSON.parse(JSON.stringify(v));

const FAIRNESS = {
  days: 7, start: "2026-10-17", end: "2026-10-23", fair_share: 50, tolerance: 15,
  total_completions: 0, total_points: 0, total_minutes: 0, children: [], balanced: true,
};
const LOAD = {
  days: 7, start: "2026-10-24", end: "2026-10-30", threshold: 20, total_minutes: 245,
  weighted: true, gap: 43, flagged: true,
  children: [
    { id: "kid1", name: "Mia", minutes: 175, fair_minutes: 123, gap: 43, status: "over" },
    { id: "kid2", name: "Leo", minutes: 70, fair_minutes: 123, gap: -43, status: "under" },
  ],
  suggestions: [{
    chore_id: "plants", chore_name: "Water <the> plants", from_id: "kid1", from_name: "Mia", to_id: "kid2", to_name: "Leo",
    minutes: 5, occurrences: 7, gap_before: 43, gap_after: 14, assigned_to: ["kid2"],
  }],
};

function panel(report) {
  const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => `${key}${Object.keys(params).length ? ":" + JSON.stringify(params) : ""}`;
  p._state = { children: [], chores: [], settings: {} };
  p._hass = { locale: { language: "en" } };
  p._ratingOn = () => false;
  const sent = [];
  p._callWS = async (msg) => {
    sent.push(msg);
    if (msg.type === "taskmate/reports/fairness") return { ok: true, res: msg.suggestions ? { ...report, load: LOAD } : report };
    return { ok: true, res: {} };
  };
  p._fetchState = async () => { sent.push({ fetched: true }); };
  p._render = () => {};
  p._showToast = (kind, msg) => sent.push({ toast: kind, msg });
  p._sent = sent;
  return p;
}

const tick = () => new Promise((r) => setTimeout(r, 0));

test("fairness: suggestions are not asked for until the parent presses the button", async () => {
  const p = panel(FAIRNESS);
  p._renderInsightsTab();
  await tick();
  assert.deepEqual(plain(p._sent[0]), { type: "taskmate/reports/fairness", days: 7 });
  const html = p._renderInsightsTab();
  assert.match(html, /data-act="fairness-suggest"/);
  assert.doesNotMatch(html, /insights_load_title/);
  assert.doesNotMatch(html, /data-act="fairness-apply"/);
});

test("fairness: the button loads the week ahead with its rows and moves", async () => {
  const p = panel(FAIRNESS);
  p._fairnessSuggest = true;
  p._renderInsightsTab();
  await tick();
  assert.deepEqual(plain(p._sent[0]), { type: "taskmate/reports/fairness", days: 7, suggestions: true });
  const html = p._renderInsightsTab();
  assert.doesNotMatch(html, /data-act="fairness-suggest"/);
  assert.match(html, /panel\.insights_load_intro_weighted/);
  assert.match(html, /panel\.insights_load_over:\{"percent":43\}/);
  assert.match(html, /panel\.insights_load_under:\{"percent":43\}/);
  assert.match(html, /data-act="fairness-apply" data-id="0"/);
  assert.match(html, /Water &lt;the&gt; plants/, "chore names are escaped");
  assert.match(html, /"before":43,"after":14/);
});

test("fairness: a flagged week with no useful move says so; a fair week says there is nothing to move", async () => {
  const p = panel(FAIRNESS);
  p._fairness = { ...FAIRNESS, load: { ...LOAD, suggestions: [] } };
  assert.match(p._renderInsightsTab(), /panel\.insights_load_no_move/);
  p._fairness = { ...FAIRNESS, load: { ...LOAD, flagged: false, suggestions: [] } };
  assert.match(p._renderInsightsTab(), /panel\.insights_load_ok:\{"threshold":20\}/);
  p._fairness = { ...FAIRNESS, load: { ...LOAD, total_minutes: 0, children: [], suggestions: [] } };
  assert.match(p._renderInsightsTab(), /panel\.insights_load_none/);
});

test("fairness: Apply sends an ordinary chore update and reloads the report", async () => {
  const p = panel(FAIRNESS);
  p._fairnessSuggest = true;
  p._fairness = { ...FAIRNESS, load: LOAD };
  await p._applyLoadMove(0);
  await tick();
  assert.deepEqual(plain(p._sent[0]), { type: "taskmate/update_chore", chore_id: "plants", assigned_to: ["kid2"] });
  assert.deepEqual(plain(p._sent[1]), { fetched: true });
  assert.equal(p._sent[2].toast, "ok");
  assert.deepEqual(plain(p._sent[3]), { type: "taskmate/reports/fairness", days: 7, suggestions: true });
});

test("fairness: a refused Apply shows the reason and moves nothing else", async () => {
  const p = panel(FAIRNESS);
  p._fairness = { ...FAIRNESS, load: LOAD };
  p._callWS = async (msg) => { p._sent.push(msg); return { ok: false, err: "Not allowed" }; };
  await p._applyLoadMove(0);
  assert.deepEqual(plain(p._sent[1]), { toast: "err", msg: "Not allowed" });
  assert.equal(p._sent.length, 2);
  assert.ok(p._fairness, "the report stays on screen");
});

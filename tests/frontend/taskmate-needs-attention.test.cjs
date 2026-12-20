const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

// Insights → Needs attention: chores never done, mostly missed or mostly sent
// back, each with the chore's usual Edit, Pause and Delete, plus Ignore.

const plain = (v) => JSON.parse(JSON.stringify(v));

const REPORT = {
  days: 30, start: "2026-11-21", end: "2026-12-20", min_due: 5, ignore_days: 30,
  chores: [
    { id: "patio", name: "Sweep the patio", icon: "mdi:broom", flags: ["never"], due: 8, done: 0, missed_percent: 100, rejected: 0, attempts: 0, rejected_percent: 0, top_reason: "", children: ["Leo"] },
    { id: "piano", name: "Piano practice", icon: "", flags: ["missed"], due: 30, done: 4, missed_percent: 87, rejected: 0, attempts: 4, rejected_percent: 0, top_reason: "", children: ["Mia"] },
    { id: "sheets", name: "Change <b>sheets</b>", icon: "🛏️", flags: ["rejected"], due: 4, done: 2, missed_percent: 50, rejected: 3, attempts: 5, rejected_percent: 60, top_reason: "Not <i>finished</i>", children: ["Mia", "Leo", "Ava", "Sam", "Kai"] },
  ],
  ignored: [{ id: "bins", name: "Bins out", until: "2027-01-10" }],
};

function panel(report = REPORT) {
  const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => `${key}${Object.keys(params).length ? ":" + JSON.stringify(params) : ""}`;
  p._state = { chores: ["patio", "piano", "sheets", "bins"].map((id) => ({ id, name: id })), settings: {} };
  p._hass = { locale: { language: "en" } };
  p._ltrNums = (s) => s;
  p._ratingOn = () => false;
  p._fmtIsoDate = (iso) => iso;
  p._insightView = "attention";
  const sent = [];
  p._callWS = async (msg) => { sent.push(msg); return { ok: true, res: report }; };
  p._render = () => {};
  p._showToast = (kind, msg) => sent.push({ toast: kind, msg });
  p._sent = sent;
  return p;
}

const tick = () => new Promise((r) => setTimeout(r, 0));

test("needs attention: the Insights switcher offers it and it loads on request", async () => {
  const p = panel();
  let html = p._renderInsightsTab();
  assert.match(html, /data-act="insights-view" data-id="attention"/);
  assert.match(html, /panel\.insights_loading/);
  await tick();
  assert.deepEqual(plain(p._sent), [{ type: "taskmate/reports/needs_attention" }]);
  html = p._renderInsightsTab();
  assert.match(html, /panel\.attention_count:\{"count":3\}/);
  assert.equal(p._sent.length, 1, "drawing the report asks for nothing more");
});

test("needs attention: each flag gets its tag and its line", async () => {
  const p = panel();
  p._attention = REPORT;
  const html = p._renderAttentionReport();
  assert.match(html, /tm-pill-danger">panel\.attention_tag_never/);
  assert.match(html, /panel\.attention_due:\{"count":8\} · Leo/);
  assert.match(html, /tm-pill-warn">panel\.attention_tag_missed:\{"percent":"87%"\}/);
  assert.match(html, /panel\.attention_done_of:\{"done":4,"due":30\} · Mia/);
  assert.match(html, /tm-pill-sentback">panel\.attention_tag_rejected:\{"percent":"60%"\}/);
  assert.match(html, /panel\.attention_rejected_of:\{"rejected":3,"attempts":5\}/);
  assert.match(html, /Mia, Leo, Ava, \+2/);
  assert.match(html, /<ha-icon icon="mdi:broom">/);
  assert.match(html, /🛏️/);
});

test("needs attention: names and reasons are escaped", () => {
  const p = panel();
  p._attention = REPORT;
  const html = p._renderAttentionReport();
  assert.ok(!html.includes("<b>sheets</b>") && !html.includes("<i>finished</i>"));
  assert.match(html, /Change &lt;b&gt;sheets&lt;\/b&gt;/);
  assert.match(html, /Not &lt;i&gt;finished&lt;\/i&gt;/);
});

test("needs attention: rows reuse the chore's own edit, pause and delete actions", () => {
  const p = panel();
  p._attention = REPORT;
  const html = p._renderAttentionReport();
  for (const act of ["edit-chore", "toggle-chore-active", "delete-chore", "attention-ignore"]) {
    assert.match(html, new RegExp(`data-act="${act}" data-id="patio"`));
  }
  const opened = [];
  p._openChoreDialog = (id) => opened.push(["edit", id]);
  p._doToggleChoreActive = (id) => opened.push(["pause", id]);
  p._confirmDelete = (kind, id) => opened.push(["delete", kind, id]);
  for (const act of ["edit-chore", "toggle-chore-active", "delete-chore"]) {
    p._onClick({ target: { closest: () => ({ dataset: { act, id: "patio" }, classList: { contains: () => false } }) }, stopPropagation() {}, preventDefault() {} });
  }
  assert.deepEqual(opened, [["edit", "patio"], ["pause", "patio"], ["delete", "chore", "patio"]]);
  assert.deepEqual(plain(p._sent), [], "nothing is sent until a button is pressed");
});

test("needs attention: a paused or deleted chore leaves the list without a reload", () => {
  const p = panel();
  p._attention = REPORT;
  p._state.chores = [{ id: "patio", enabled: false }, { id: "sheets" }, { id: "bins" }];
  const html = p._renderAttentionReport();
  assert.ok(!html.includes("Sweep the patio") && !html.includes("Piano practice"));
  assert.match(html, /panel\.attention_count_one:\{"count":1\}/);
});

test("needs attention: Ignore and Show again send the chore and redraw from the answer", async () => {
  const after = { ...REPORT, chores: REPORT.chores.slice(1), ignored: [...REPORT.ignored, { id: "patio", name: "Sweep the patio", until: "2027-01-19" }] };
  const p = panel(after);
  p._attention = REPORT;
  await p._ignoreAttention("patio", true);
  assert.deepEqual(plain(p._sent[0]), { type: "taskmate/reports/needs_attention/ignore", chore_id: "patio", ignore: true });
  assert.equal(p._sent[1].toast, "ok");
  let html = p._renderAttentionReport();
  assert.match(html, /data-act="attention-unignore" data-id="patio"/);
  assert.match(html, /panel\.attention_ignored_until:\{"date":"2027-01-19"\}/);
  await p._ignoreAttention("patio", false);
  assert.deepEqual(plain(p._sent[2]), { type: "taskmate/reports/needs_attention/ignore", chore_id: "patio", ignore: false });
  assert.equal(p._sent.length, 3, "no toast for Show again");
});

test("needs attention: an empty report says so", () => {
  const p = panel();
  p._attention = { ...REPORT, chores: [], ignored: [] };
  const html = p._renderAttentionReport();
  assert.match(html, /tm-verdict-ok">panel\.attention_none/);
  assert.ok(!html.includes("tm-att-row"));
});

test("needs attention: every string it uses is in the English locale", () => {
  const fs = require("node:fs");
  const path = require("node:path");
  const www = path.join(__dirname, "..", "..", "custom_components", "taskmate", "www");
  const en = JSON.parse(fs.readFileSync(path.join(www, "locales", "en.json"), "utf8"));
  const src = fs.readFileSync(path.join(www, "taskmate-panel.js"), "utf8");
  const body = src.slice(src.indexOf("_renderAttentionReport() {"), src.indexOf("async _loadFriction("));
  const keys = [...body.matchAll(/"(panel\.[a-z_]+)"/g)].map((m) => m[1]);
  assert.ok(keys.length >= 15);
  for (const key of keys) assert.ok(en[key], `${key} is missing from en.json`);
  assert.ok(en["panel.attention_count_one"] && en["panel.insights_view_attention"]);
});

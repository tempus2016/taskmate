const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

// Insights → Simulator: the what-if sums run in the browser from one report.

const { get } = loadCard("taskmate-panel.js");
const TaskMatePanel = get("taskmate-panel");
const SOURCE = fs.readFileSync(path.join(__dirname, "../../custom_components/taskmate/www/taskmate-panel.js"), "utf8");

function panel() {
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => (params && Object.keys(params).length ? `${key}:${JSON.stringify(params)}` : key);
  p._hass = { locale: { language: "en" } };
  p._state = { settings: { points_name: "Stars" } };
  p._ratingOn = () => false;
  p._simMult = 1;
  p._simRate = null;
  p.calls = [];
  p._callWS = async (msg) => { p.calls.push(msg); return { ok: true, res: report() }; };
  p._render = () => {};
  return p;
}

function report(extra = {}) {
  return {
    history_days: 30, default_rate: 80, slow_weeks: 12, quick_days: 2,
    children: [
      { id: "mia", name: "Mia", scheduled_points: 120, scheduled_chores: 14, completed: 48, has_history: true, rate: 80 },
      { id: "leo", name: "Leo", scheduled_points: 100, scheduled_chores: 14, completed: 0, has_history: false, rate: 60 },
    ],
    rewards: [
      { id: "ice", name: "Ice cream", cost: 20, assigned_to: [], restricted: false, shared: false },
      { id: "cinema", name: "Cinema trip", cost: 150, assigned_to: [], restricted: false, shared: false },
      { id: "board", name: "Skateboard", cost: 900, assigned_to: ["leo"], restricted: true, shared: false },
      { id: "trip", name: "Day out", cost: 780, assigned_to: [], restricted: false, shared: true },
    ],
    ...extra,
  };
}

const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} is not ${b}`);

test("Simulator is an Insights view of its own, next to Economy", () => {
  const p = panel();
  p._insightView = "simulator";
  p._sim = report();
  const html = p._renderInsightsTab();
  assert.match(html, /data-act="insights-view" data-id="economy"/);
  assert.match(html, /data-act="insights-view" data-id="simulator"/);
  assert.match(html, /panel\.sim_title/);
  assert.doesNotMatch(html, /panel\.economy_title/);
});

test("weekly income is scheduled points × the measured rate", () => {
  const { kids } = panel()._simFigures(report(), 1, null);
  near(kids[0].income, 96);
  near(kids[1].income, 60);
});

test("the points slider scales income and the rate slider replaces every child's rate", () => {
  const p = panel();
  let { kids } = p._simFigures(report(), 2, null);
  near(kids[0].income, 192);
  ({ kids } = p._simFigures(report(), 0.5, 50));
  near(kids[0].income, 30);
  near(kids[1].income, 25);
});

test("time to earn is cost over daily income, flagged quick under 2 days and slow over 12 weeks", () => {
  const { rows } = panel()._simFigures(report(), 1, null);
  const [ice, cinema, board, trip] = rows;
  near(ice.cells[0].days, 20 * 7 / 96);
  assert.equal(ice.cells[0].flag, "quick");
  assert.equal(ice.cells[1].flag, "");          // 2.33 days: not quick
  assert.equal(cinema.cells[0].flag, "");
  assert.equal(board.cells[0], null);           // not Mia's reward
  near(board.cells[1].days, 105);
  assert.equal(board.cells[1].flag, "slow");    // 15 weeks
  // A shared reward counts everyone's income: 780 × 7 / (96 + 60) = 35 days.
  near(trip.cells[0].days, 35);
  near(trip.cells[1].days, 35);
});

test("exactly 12 weeks or 2 days is not flagged", () => {
  const p = panel();
  const base = report({
    children: [{ id: "mia", name: "Mia", scheduled_points: 70, rate: 100, has_history: true }],
    rewards: [
      { id: "a", name: "A", cost: 840, assigned_to: [], restricted: false, shared: false },
      { id: "b", name: "B", cost: 20, assigned_to: [], restricted: false, shared: false },
    ],
  });
  const { rows } = p._simFigures(base, 1, null);
  assert.equal(rows[0].cells[0].flag, "");
  assert.equal(rows[1].cells[0].flag, "");
});

test("no income means never, and it counts as slow", () => {
  const p = panel();
  const { rows } = p._simFigures(report(), 1, 0);
  assert.equal(rows[0].cells[0].days, Infinity);
  assert.equal(rows[0].cells[0].flag, "slow");
  assert.equal(p._simDuration(Infinity), "panel.sim_never");
});

test("durations read as days under a week and weeks after", () => {
  const p = panel();
  assert.equal(p._simDuration(0.4), "panel.sim_under_day");
  assert.equal(p._simDuration(1.6), 'panel.sim_days:{"count":"1.6"}');
  assert.equal(p._simDuration(1), 'panel.sim_days:{"count":"1.0"}');
  assert.equal(p._simDuration(3.2), 'panel.sim_days:{"count":"3"}');
  assert.equal(p._simDuration(11.2), 'panel.sim_weeks:{"count":"1.6"}');
  assert.equal(p._simDuration(7), 'panel.sim_weeks_one:{"count":"1.0"}');
  assert.equal(p._simDuration(103.6), 'panel.sim_weeks:{"count":"14.8"}');
});

test("past two years the duration stops counting weeks", () => {
  const p = panel();
  assert.equal(p._simDuration(104 * 7), 'panel.sim_weeks:{"count":"104.0"}');
  assert.equal(p._simDuration(104 * 7 + 1), "panel.sim_over_two_years");
  assert.equal(p._simDuration(204079.6 * 7), "panel.sim_over_two_years");
});

test("weekly income under 1 keeps a decimal so it never reads as 0 beside a finite time", () => {
  const p = panel();
  assert.equal(p._simIncomeText(96.4), "96");
  assert.equal(p._simIncomeText(0), "0");
  assert.equal(p._simIncomeText(0.4), "0.4");
  assert.equal(p._simIncomeText(0.96), "1.0");
  assert.equal(p._simIncomeText(0.01), "<0.1");
});

test("the table has a column per child, tags, and a dash where a reward isn't theirs", () => {
  const p = panel();
  p._sim = report();
  const html = p._renderSimulatorReport();
  assert.match(html, /<th>Mia<\/th>\s*<th>Leo<\/th>/);
  assert.match(html, /tm-pill tm-pill-warn">panel\.sim_tag_quick/);
  assert.match(html, /tm-pill tm-pill-danger">panel\.sim_tag_slow/);
  assert.match(html, /Day out<\/strong> <span class="tm-pill">panel\.sim_tag_shared/);
  assert.match(html, /<td>—<\/td>/);
  assert.match(html, /class="tm-table tm-sim-table"/, "tm-table gets the one-card-per-row phone layout");
  assert.match(html, /panel\.sim_earns_week:\{"name":"Mia"\}/);
  assert.match(html, /panel\.sim_no_history:\{"names":"Leo","days":"30","percent":"80"\}/);
  assert.doesNotMatch(html, /NaN|undefined|Infinity/);
});

test("the sliders start at ×1.0 and the family's measured rate, with Reset off", () => {
  const p = panel();
  p._sim = report();
  const html = p._renderSimulatorReport();
  assert.match(html, /data-sim="mult" min="5" max="20" step="1" value="10"/);
  // Weighted by scheduled points: (80×120 + 60×100) / 220 = 70.9
  assert.match(html, /data-sim="rate" min="0" max="100" step="1" value="71"/);
  assert.match(html, /data-sim-out="mult">×1\.0</);
  assert.match(html, /panel\.sim_rate_measured/);
  assert.match(html, /data-act="sim-reset" disabled/);
});

test("moving a slider repaints in place and makes no WebSocket call", () => {
  const p = panel();
  p._sim = report();
  const nodes = {
    '[data-sim-out="mult"]': { textContent: "" },
    '[data-sim-out="rate"]': { textContent: "" },
    '[data-sim-out="rate-note"]': { textContent: "" },
    ".tm-sim-out": { innerHTML: "" },
  };
  p.querySelector = (sel) => nodes[sel];
  let labelled = 0;
  p._labelTables = () => { labelled += 1; };
  let rendered = 0;
  p._render = () => { rendered += 1; };

  p._simInput({ dataset: { sim: "mult" }, value: "20" });
  assert.equal(p._simMult, 2);
  assert.equal(nodes['[data-sim-out="mult"]'].textContent, "×2.0");
  assert.match(nodes[".tm-sim-out"].innerHTML, />192</);

  p._simInput({ dataset: { sim: "rate" }, value: "50" });
  assert.equal(p._simRate, 50);
  assert.equal(nodes['[data-sim-out="rate"]'].textContent, "50%");
  assert.equal(nodes['[data-sim-out="rate-note"]'].textContent, "panel.sim_rate_try");
  assert.match(nodes[".tm-sim-out"].innerHTML, />120</);
  assert.doesNotMatch(nodes[".tm-sim-out"].innerHTML, /sim_no_history/);

  assert.equal(labelled, 2, "phone labels are re-applied to the repainted table");
  assert.equal(rendered, 0);
  assert.deepEqual(p.calls, []);
});

test("slider values are clamped to ×0.5–×2 and 0–100%", () => {
  const p = panel();
  p._sim = report();
  p.querySelector = () => null;
  p._simInput({ dataset: { sim: "mult" }, value: "99" });
  assert.equal(p._simMult, 2);
  p._simInput({ dataset: { sim: "mult" }, value: "1" });
  assert.equal(p._simMult, 0.5);
  p._simInput({ dataset: { sim: "rate" }, value: "250" });
  assert.equal(p._simRate, 100);
});

test("the report is fetched once, with the one read-only command", async () => {
  const p = panel();
  assert.match(p._renderSimulatorReport(), /panel\.insights_loading/);
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(JSON.parse(JSON.stringify(p.calls)), [{ type: "taskmate/reports/simulator" }]);
  p._renderSimulatorReport();
  p._renderSimulatorReport();
  assert.equal(p.calls.length, 1);
});

test("empty states: no children, no rewards", () => {
  const p = panel();
  p._sim = report({ children: [], rewards: [] });
  assert.match(p._renderSimulatorReport(), /panel\.sim_no_children/);
  p._sim = report({ rewards: [] });
  const html = p._renderSimulatorReport();
  assert.match(html, /panel\.sim_no_rewards/);
  assert.doesNotMatch(html, /<table/);
});

test("names are escaped", () => {
  const p = panel();
  const r = report();
  r.children[0].name = "<b>Mia</b>";
  r.rewards[0].name = "<i>Ice</i>";
  p._sim = r;
  const html = p._renderSimulatorReport();
  assert.doesNotMatch(html, /<b>Mia|<i>Ice/);
});

test("the simulator never saves and never touches reward prices", () => {
  const start = SOURCE.indexOf("// ---- Insights: Simulator");
  const end = SOURCE.indexOf("_renderSettingsTab() {", start);
  const block = SOURCE.slice(start, end);
  assert.ok(start > 0 && end > start);
  const calls = [...block.matchAll(/type:\s*"(taskmate\/[^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(calls, ["taskmate/reports/simulator"]);
  assert.doesNotMatch(block, /update_reward|set_setting|callService|localStorage/);
});

test("every simulator string the panel uses is in the English locale", () => {
  const en = JSON.parse(fs.readFileSync(path.join(__dirname, "../../custom_components/taskmate/www/locales/en.json"), "utf8"));
  const start = SOURCE.indexOf("// ---- Insights: Simulator");
  const block = SOURCE.slice(start, SOURCE.indexOf("_renderSettingsTab() {", start));
  const keys = new Set([...block.matchAll(/"(panel\.sim_[a-z_]+)"/g)].map(m => m[1]));
  for (const flag of ["quick", "slow"]) keys.add(`panel.sim_tag_${flag}`);
  keys.delete("panel.sim_tag_");
  for (const key of ["panel.sim_days", "panel.sim_weeks"]) keys.add(`${key}_one`);
  keys.add("panel.insights_view_simulator");
  assert.ok(keys.size >= 24, `found ${keys.size}`);
  for (const key of keys) assert.ok(en[key], `missing ${key}`);
  const shipped = Object.keys(en).filter(k => k.startsWith("panel.sim_"));
  for (const key of shipped) assert.ok(keys.has(key), `unused ${key}`);
});

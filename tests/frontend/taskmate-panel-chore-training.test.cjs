const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

const { get } = loadCard("taskmate-panel.js");
const TaskMatePanel = get("taskmate-panel");

// Training mode in the chore editor: a switch, how many goes, and where each
// child is with a "Start again" button.

const plain = (o) => JSON.parse(JSON.stringify(o));
const KIDS = [
  { id: "kid1", name: "Leo" },
  { id: "kid2", name: "Mia" },
  { id: "mum", name: "Mum", is_adult: true },
];

function panel(saved = {}) {
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params) => (params ? `${key}|${JSON.stringify(params)}` : key);
  p._hass = null;
  p._state = { children: KIDS, chores: [{ id: "c1", name: "Dishes", ...saved }], task_groups: [], settings: {} };
  return p;
}

function editor(data = {}, saved = {}) {
  const p = panel(saved);
  p._dialog = {
    kind: "chore",
    mode: "edit",
    data: { id: "c1", name: "Dishes", assignment_mode: "everyone", schedule_mode: "specific_days",
      assigned_to: [], due_days: [], points: 5, daily_limit: 1, ...data },
    _openAdvanced: new Set(),
  };
  return p._renderChoreDialog();
}

test("off saves 0, on saves 1 to 10 and starts at 3", () => {
  const p = panel();
  assert.equal(p._choreTrainingTimes({ _training_on: false, training_times: 5 }), 0);
  assert.equal(p._choreTrainingTimes({ _training_on: true, training_times: 0 }), 3);
  assert.equal(p._choreTrainingTimes({ _training_on: true, training_times: null }), 3);
  assert.equal(p._choreTrainingTimes({ _training_on: true, training_times: 5 }), 5);
  assert.equal(p._choreTrainingTimes({ _training_on: true, training_times: 99 }), 10);
  assert.equal(p._choreTrainingTimes({ _training_on: true, training_times: -4 }), 1);
});

test("off shows the switch alone, in the checking section", () => {
  const html = editor();
  assert.match(html, /data-field="_training_on"/);
  assert.ok(html.indexOf("panel.chore_training_label") > html.indexOf("panel.chore_sec_checking"));
  assert.ok(html.indexOf("panel.chore_training_label") < html.indexOf("panel.chore_sec_more"));
  assert.doesNotMatch(html, /data-field="training_times"/);
  assert.doesNotMatch(html, /chore-training-restart/);
});

test("on asks how many times, starting at 3", () => {
  const html = editor({ _training_on: true });
  assert.match(html, /data-field="training_times"\s+value="3"/);
});

test("each child's place: adults never train, unassigned children are left out", () => {
  const p = panel();
  const rows = p._choreTrainingRows({ training_times: 3, training_done: { kid1: 1, kid2: 3 } }, KIDS);
  assert.deepEqual(plain(rows), [
    { id: "kid1", name: "Leo", done: 1, total: 3, finished: false },
    { id: "kid2", name: "Mia", done: 3, total: 3, finished: true },
  ]);
  assert.deepEqual(plain(p._choreTrainingRows({ training_times: 3, assigned_to: ["kid2"] }, KIDS)),
    [{ id: "kid2", name: "Mia", done: 0, total: 3, finished: false }]);
  assert.deepEqual(plain(p._choreTrainingRows({ training_times: 0, training_done: { kid1: 1 } }, KIDS)), []);
});

test("Start again is offered only to a child who has started", () => {
  const html = editor({ _training_on: true, training_times: 3 }, { training_times: 3, training_done: { kid1: 2 } });
  assert.match(html, /panel\.chore_training_progress\|\{&quot;name&quot;:&quot;Leo&quot;,&quot;done&quot;:2,&quot;total&quot;:3\}|panel\.chore_training_progress\|\{"name":"Leo","done":2,"total":3\}/);
  const buttons = [...html.matchAll(/data-act="chore-training-restart"[^>]*data-child="([^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(buttons, ["kid1"]);
});

test("Start again calls the chore-manager command and says so", async () => {
  const p = panel({ training_times: 3 });
  const calls = [];
  const toasts = [];
  p._callWS = async (msg) => { calls.push(msg); return { ok: true }; };
  p._fetchState = async () => {};
  p._showToast = (kind, text) => toasts.push([kind, text]);
  await p._restartChoreTraining("c1", "kid1");
  assert.deepEqual(plain(calls), [{ type: "taskmate/restart_chore_training", chore_id: "c1", child_id: "kid1" }]);
  assert.equal(toasts[0][0], "ok");
  assert.match(toasts[0][1], /panel\.toast_chore_training_restarted/);
});

test("a chore with training on carries the tag on its row", () => {
  const src = require("node:fs").readFileSync(
    require("node:path").join(__dirname, "../../custom_components/taskmate/www/taskmate-panel.js"), "utf8");
  assert.match(src, /Number\(c\.training_times\) > 0\s*\? ` <span class="tm-pill tm-pill-info"/);
});

"use strict";
// Bulk add chores (#1392): the payload only carries keys the server accepts,
// and every setting the dialog shows is sent.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

const P = loadCard("taskmate-panel.js");
const plain = (v) => JSON.parse(JSON.stringify(v));

const panel = () => {
  const p = Object.create(P.get("taskmate-panel").prototype);
  p._sent = [];
  p._toasts = [];
  p._callWS = async (msg) => { p._sent.push(plain(msg)); return { ok: true, res: { count: 2 } }; };
  p._render = () => {};
  p._fetchState = async () => {};
  p._showToast = (kind, text) => p._toasts.push([kind, text]);
  p._closeDialog = () => {};
  p._openDialog = (d) => { p._dialog = d; };
  p._openBulkAddDialog();
  p._dialog.data.chore_names = "Feed the fish\nWater plants";
  return p;
};

test("default settings send no depends_on or icon, and the dialog's own fields", async () => {
  const p = panel();
  await p._doSaveBulkChores();
  assert.equal(p._sent.length, 1);
  const msg = p._sent[0];
  assert.equal(msg.type, "taskmate/add_chores_bulk");
  assert.deepEqual(msg.chore_names, ["Feed the fish", "Water plants"]);
  assert.ok(!("depends_on" in msg));
  assert.ok(!("icon" in msg));
  assert.equal(msg.difficulty, "medium");
  assert.equal(msg.require_photo, false);
  assert.equal(msg.early_bonus, 0);
  assert.equal(msg.late_penalty, 0);
  assert.equal(msg.expires_on, "");
  assert.equal(msg.due_time, "");
  assert.equal(msg.points, 10);
  assert.equal(msg.daily_limit, 1);
  assert.equal(msg.requires_approval, true);
  assert.equal(msg.time_category, "anytime");
  assert.equal(msg.completion_sound, "coin");
  assert.equal(p._toasts[0][0], "ok");
});

test("the dialog's difficulty, dates, bonus/penalty and photo are sent", async () => {
  const p = panel();
  Object.assign(p._dialog.data, {
    difficulty: "hard", expires_on: "2027-01-31", due_time: "08:00",
    early_bonus: "2", late_penalty: "1", require_photo: true,
  });
  await p._doSaveBulkChores();
  const msg = p._sent[0];
  assert.equal(msg.difficulty, "hard");
  assert.equal(msg.expires_on, "2027-01-31");
  assert.equal(msg.due_time, "08:00");
  assert.equal(msg.early_bonus, 2);
  assert.equal(msg.late_penalty, 1);
  assert.equal(msg.require_photo, true);
});

test("numeric fields are always numbers, never NaN or strings", async () => {
  const p = panel();
  Object.assign(p._dialog.data, { early_bonus: "", late_penalty: "abc", points: "7", daily_limit: "3" });
  await p._doSaveBulkChores();
  const msg = p._sent[0];
  for (const k of ["points", "daily_limit", "early_bonus", "late_penalty"]) {
    assert.equal(typeof msg[k], "number", k);
    assert.ok(!Number.isNaN(msg[k]), k);
  }
  assert.equal(msg.points, 7);
  assert.equal(msg.daily_limit, 3);
  assert.equal(msg.early_bonus, 0);
  assert.equal(msg.late_penalty, 0);
});

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

// Settings → Backup → Export data: the form, the message it sends and the
// file it hands to the browser.

function panel({ result = { filename: "taskmate-payouts-all.csv", content: "\ufeffdate\r\n", rows: 3 }, fail = "" } = {}) {
  const saved = [];
  const blobs = [];
  class FakeBlob {
    constructor(parts, opts) { this.parts = parts; this.type = opts.type; blobs.push(this); }
  }
  const link = { click() { saved.push({ href: this.href, download: this.download }); } };
  const loaded = loadCard("taskmate-panel.js", {
    sandbox: { Blob: FakeBlob, URL: { createObjectURL: () => "blob:x", revokeObjectURL() {} } },
  });
  // The panel's own `document` is the sandbox's; only the download link is faked.
  loaded.window.document.createElement = () => link;
  const TaskMatePanel = loaded.get("taskmate-panel");
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => `${key}${Object.keys(params).length ? ":" + JSON.stringify(params) : ""}`;
  p._state = { children: [{ id: "kid1", name: "Mia" }, { id: "kid2", name: "<Leo>" }] };
  const sent = [];
  const toasts = [];
  p._callWS = async (msg) => { sent.push(msg); return fail ? { ok: false, err: fail } : { ok: true, res: result }; };
  p._showToast = (kind, text) => toasts.push([kind, text]);
  const fields = {};
  p.querySelector = (sel) => {
    const m = /data-export='(\w+)'/.exec(sel);
    return m && m[1] in fields ? { value: fields[m[1]] } : null;
  };
  return { p, sent, toasts, saved, blobs, fields };
}

test("the form offers the three files, a date range and every child", () => {
  const { p } = panel();
  const html = p._renderExportData();
  for (const kind of ["transactions", "completions", "payouts"]) {
    assert.ok(html.includes(`<option value="${kind}"`), kind);
    assert.ok(html.includes(`panel.export_kind_${kind}`), kind);
  }
  assert.match(html, /type="date" class="tm-input" data-export="start" value="\d{4}-\d{2}-01"/);
  assert.match(html, /type="date" class="tm-input" data-export="end" value="\d{4}-\d{2}-\d{2}"/);
  assert.ok(html.includes('<option value="">panel.boost_everyone</option>'));
  assert.ok(html.includes('<option value="kid1" >Mia</option>'));
  assert.ok(html.includes("&lt;Leo&gt;"), "child names are escaped");
  assert.match(html, /data-act="csv-export"/);
});

test("Download sends the chosen file, dates and child, then saves what comes back", async () => {
  const { p, sent, toasts, saved, blobs, fields } = panel();
  Object.assign(fields, { kind: "payouts", start: "2026-11-01", end: "2026-11-30", child: "kid1" });
  await p._doExportCsv();
  assert.deepEqual(JSON.parse(JSON.stringify(sent)), [
    { type: "taskmate/export/csv", kind: "payouts", start_date: "2026-11-01", end_date: "2026-11-30", child_id: "kid1" },
  ]);
  assert.deepEqual(saved, [{ href: "blob:x", download: "taskmate-payouts-all.csv" }]);
  assert.equal(blobs[0].type, "text/csv;charset=utf-8");
  assert.equal(blobs[0].parts[0].charCodeAt(0), 0xfeff, "the byte-order mark is kept");
  assert.deepEqual(toasts, [["ok", 'panel.export_done:{"count":3}']]);
});

test("empty dates and Everyone are left out of the message", async () => {
  const { p, sent, fields } = panel();
  Object.assign(fields, { kind: "completions", start: "", end: "", child: "" });
  await p._doExportCsv();
  assert.deepEqual(JSON.parse(JSON.stringify(sent)), [{ type: "taskmate/export/csv", kind: "completions" }]);
});

test("no rows: says so and downloads nothing", async () => {
  const { p, toasts, saved } = panel({ result: { filename: "x.csv", content: "\ufeffdate\r\n", rows: 0 } });
  await p._doExportCsv();
  assert.deepEqual(saved, []);
  assert.deepEqual(toasts, [["err", "panel.export_empty"]]);
});

test("a refusal shows the server's reason and downloads nothing", async () => {
  const { p, toasts, saved } = panel({ fail: "The From date is after the To date." });
  await p._doExportCsv();
  assert.deepEqual(saved, []);
  assert.deepEqual(toasts, [["err", "The From date is after the To date."]]);
});

test("a changed field is remembered across a re-render", () => {
  const { p } = panel();
  p._paintUnsavedBar = () => {};
  p._onChange({ target: { dataset: { export: "kind" }, value: "payouts" } });
  assert.match(p._renderExportData(), /<option value="payouts" selected>/);
});

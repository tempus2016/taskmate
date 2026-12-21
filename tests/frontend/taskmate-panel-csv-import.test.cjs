const assert = require("node:assert/strict");
const { readFileSync, readdirSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { loadCard, WWW } = require("./harness.cjs");

// Settings → Backup & restore → Import chores and rewards: reading the file in
// the browser, the check the server answers with, and the import itself.

const PLAN = {
  kind: "chores",
  headers: ["Name", "Points", "Who", "How often", "<b>Icon</b>"],
  mapping: { name: 0, points: 1, who: 2, how_often: 3, icon: 4 },
  add: 3, changed: 1, skipped: 1, max_rows: 500,
  rows: [
    { row: 2, name: "Feed the dog", status: "ok", cells: { points: "5", who: "Mia", how_often: "Daily", icon: "" }, reasons: [] },
    { row: 3, name: "<img src=x onerror=alert(1)>", status: "ok", cells: { points: "15", who: "Leo", how_often: "Sat", icon: "" }, reasons: [] },
    { row: 4, name: "Wash the car", status: "changed", cells: { points: "20", who: "Sam", how_often: "Weekly", icon: "" }, reasons: [{ code: "no_child_unassigned", name: "Sam" }] },
    { row: 5, name: "Feed the cat", status: "skipped", cells: { points: "5", who: "Leo", how_often: "Daily", icon: "" }, reasons: [{ code: "exists" }] },
  ],
};

function panel({ preview = PLAN, result = { ...PLAN, added: 3 }, fail = "" } = {}) {
  const saved = [];
  const blobs = [];
  class FakeBlob {
    constructor(parts, opts) { this.parts = parts; this.type = opts.type; blobs.push(this); }
  }
  const link = { click() { saved.push({ href: this.href, download: this.download }); } };
  const loaded = loadCard("taskmate-panel.js", {
    sandbox: { Blob: FakeBlob, URL: { createObjectURL: () => "blob:x", revokeObjectURL() {} } },
  });
  loaded.window.document.createElement = () => link;
  const TaskMatePanel = loaded.get("taskmate-panel");
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => `${key}${Object.keys(params).length ? ":" + JSON.stringify(params) : ""}`;
  p._fmtNum = (n) => String(n);
  p._state = { children: [], chores: [], rewards: [] };
  const sent = [];
  const toasts = [];
  let renders = 0;
  let fetched = 0;
  p._callWS = async (msg) => {
    sent.push(JSON.parse(JSON.stringify(msg)));
    if (fail) return { ok: false, err: fail };
    return { ok: true, res: JSON.parse(JSON.stringify(msg.type === "taskmate/import/csv" ? result : preview)) };
  };
  p._showToast = (kind, text) => toasts.push([kind, text]);
  p._render = () => { renders++; };
  p._fetchState = async () => { fetched++; };
  p._mayLeaveDialog = () => true;
  p._csvImportOpen();
  return { p, d: p._dialog.data, sent, toasts, saved, blobs, renders: () => renders, fetched: () => fetched };
}

// The stand-in _t prints its parameters as JSON; in markup that is escaped.
const q = (text) => text.replace(/"/g, "&quot;");

// ── Reading the file in the browser ──────────────────────────────────────────

test("the parser strips the byte-order mark and counts the rows", () => {
  const { p } = panel();
  const out = p._csvParse("\ufeffname,points\r\nA,1\r\nB,2\r\n");
  assert.deepEqual(JSON.parse(JSON.stringify(out)), { headers: ["name", "points"], count: 2 });
});

test("the parser accepts semicolons and quoted fields", () => {
  const { p } = panel();
  assert.deepEqual([...p._csvParse('name;"how; often"\n"Tidy; then ""dust""";daily\n').headers], ["name", "how; often"]);
  assert.equal(p._csvParse('name,points\n"Two\nlines, one row",5\n\n,\n').count, 1);
});

test("the parser turns away empty, over-long and oversized text", () => {
  const { p } = panel();
  assert.equal(p._csvParse("").problem, "empty");
  assert.equal(p._csvParse("name,points\n").problem, "empty");
  const many = p._csvParse("name\n" + "x\n".repeat(501));
  assert.deepEqual(JSON.parse(JSON.stringify(many)), { problem: "too_many_rows", count: 501, max: 500 });
  assert.equal(p._csvParse("name\n" + "x\n".repeat(500)).count, 500);
  assert.equal(p._csvParse("name\n" + "x".repeat(256 * 1024)).problem, "too_big");
});

// ── The Settings box and step 1 ──────────────────────────────────────────────

test("the Settings box has one button that opens the dialog", () => {
  const { p } = panel();
  const html = p._renderImportData();
  assert.ok(html.includes("panel.import_title") && html.includes("panel.import_hint"));
  assert.match(html, /data-act="csvi-open"/);
});

test("step 1 offers chores or rewards, a file, a template and a paste box", () => {
  const { p, d } = panel();
  d.text = "name\n</textarea><script>x</script>";
  const html = p._renderCsvImportDialog();
  assert.ok(html.includes(q('panel.import_step:{"n":1,"total":2}')));
  assert.match(html, /data-act="csvi-kind" data-id="chores"/);
  assert.match(html, /data-act="csvi-kind" data-id="rewards"/);
  assert.match(html, /data-act="csvi-file"/);
  assert.match(html, /data-act="csvi-template"/);
  assert.match(html, /type="file" accept="\.csv,text\/csv,text\/plain" data-role="csv-import-file"/);
  assert.match(html, /<textarea[^>]*data-field="text"/);
  assert.ok(html.includes("panel.import_columns_chores"));
  assert.ok(!html.includes("<script>"), "pasted text is escaped");
  assert.match(html, /data-act="csvi-next"/);
});

test("nothing is sent for text the browser can already see is unusable", async () => {
  const { p, d, sent } = panel();
  d.text = "name\n";
  await p._csvImportCheck();
  assert.deepEqual(sent, []);
  assert.equal(d.err, 'panel.import_err_empty:{"count":"0","max":"0"}');
  assert.equal(d.step, 1);
});

test("Check sends the text and kind, and shows the server's answer", async () => {
  const { p, d, sent } = panel();
  d.text = "Name,Points\nFeed the dog,5\n";
  await p._csvImportCheck();
  assert.deepEqual(sent, [{ type: "taskmate/import/csv_preview", kind: "chores", content: d.text }]);
  assert.equal(d.step, 2);
  assert.equal(d.plan.add, 3);
});

test("a refusal from the server is shown and the dialog stays on step 1", async () => {
  const { p, d } = panel({ preview: { kind: "chores", problem: "too_many_rows", count: 900, max: 500, rows: [] } });
  d.text = "name\nA\n";
  await p._csvImportCheck();
  assert.equal(d.step, 1);
  assert.equal(d.err, 'panel.import_err_too_many_rows:{"count":"900","max":"500"}');
});

test("a failed call shows the error", async () => {
  const { p, d } = panel({ fail: "Only an admin can do this." });
  d.text = "name\nA\n";
  await p._csvImportCheck();
  assert.equal(d.err, "Only an admin can do this.");
  assert.equal(d.busy, false);
});

// ── Step 2: the check ────────────────────────────────────────────────────────

test("step 2 shows each row as OK, changed or skipped, with the reason", async () => {
  const { p, d } = panel();
  d.text = "name\nA\n";
  await p._csvImportCheck();
  const html = p._renderCsvImportDialog();
  assert.ok(html.includes(q('panel.import_step:{"n":2,"total":2}')));
  assert.ok(html.includes(q('panel.import_summary:{"add":"3","changed":"1","skipped":"1"}')));
  assert.match(html, /tm-pill-success">panel\.import_tag_ok</);
  assert.ok(html.includes('tm-pill-warn">panel.import_reason_no_child_unassigned:{&quot;value&quot;:&quot;&quot;,&quot;name&quot;:&quot;Sam&quot;'));
  assert.ok(html.includes("tm-pill-danger\">panel.import_tag_skipped:{&quot;reason&quot;:&quot;panel.import_reason_exists"));
  assert.ok(html.includes("&lt;img src=x onerror=alert(1)&gt;") && !html.includes("<img"), "names are escaped");
  assert.ok(html.includes("&lt;b&gt;Icon&lt;/b&gt;") && !html.includes("<b>Icon"), "column names are escaped");
  assert.ok(html.includes(q('panel.import_run_chores:{"count":"3"}')));
  assert.doesNotMatch(html, /data-act="csvi-run" disabled/);
});

test("step 2 has a column picker for every field, set to the server's match", async () => {
  const { p, d } = panel();
  d.text = "name\nA\n";
  await p._csvImportCheck();
  const html = p._renderCsvImportDialog();
  for (const field of ["name", "points", "who", "how_often", "icon"]) assert.ok(html.includes(`data-csvi-map="${field}"`), field);
  assert.ok(html.includes('<option value="-1">panel.import_map_none</option>'));
  assert.ok(html.includes('<option value="2" selected>Who</option>'));
});

test("changing a column asks for the check again with every choice", async () => {
  const { p, d, sent } = panel();
  d.text = "name\nA\n";
  await p._csvImportCheck();
  p._onChange({ target: { dataset: { csviMap: "who" }, value: "-1" } });
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(sent[1], {
    type: "taskmate/import/csv_preview", kind: "chores", content: d.text,
    mapping: { name: 0, points: 1, who: -1, how_often: 3, icon: 4 },
  });
});

test("a file whose name column was not found asks for it and cannot be imported", async () => {
  const { p, d, sent } = panel({ preview: { kind: "chores", headers: ["Aufgabe", "Punkte"], mapping: { name: -1, points: -1, who: -1, how_often: -1, icon: -1 }, problem: "no_name_column", rows: [], add: 0, changed: 0, skipped: 0 } });
  d.text = "Aufgabe,Punkte\nA,1\n";
  await p._csvImportCheck();
  assert.equal(d.step, 2);
  const html = p._renderCsvImportDialog();
  assert.ok(html.includes("panel.import_err_no_name_column"));
  assert.ok(html.includes('<option value="0" >Aufgabe</option>'));
  assert.match(html, /data-act="csvi-run" disabled/);
  await p._csvImportRun();
  assert.equal(sent.length, 1, "nothing is imported");
});

test("nothing to add: Import is disabled", async () => {
  const { p, d } = panel({ preview: { ...PLAN, add: 0, changed: 0, skipped: 4 } });
  d.text = "name\nA\n";
  await p._csvImportCheck();
  assert.match(p._renderCsvImportDialog(), /data-act="csvi-run" disabled/);
});

test("Back returns to the file with its text kept", async () => {
  const { p, d } = panel();
  d.text = "name\nA\n";
  await p._csvImportCheck();
  p._csvImportClick("csvi-back", { dataset: {} });
  assert.equal(d.step, 1);
  assert.equal(d.plan, null);
  assert.equal(d.text, "name\nA\n");
});

// ── The import ───────────────────────────────────────────────────────────────

test("nothing is imported until Import is pressed", async () => {
  const { p, d, sent, fetched } = panel();
  d.text = "name\nA\n";
  await p._csvImportCheck();
  assert.ok(sent.every((m) => m.type === "taskmate/import/csv_preview"));
  assert.equal(fetched(), 0);
});

test("Import sends the same text and columns, reloads and says what happened", async () => {
  const { p, d, sent, fetched } = panel({ result: { ...PLAN, added: 3 } });
  d.text = "name\nA\n";
  await p._csvImportCheck();
  await p._csvImportRun();
  assert.deepEqual(sent[1], { type: "taskmate/import/csv", kind: "chores", content: d.text, mapping: PLAN.mapping });
  assert.equal(fetched(), 1);
  assert.equal(d.step, 3);
  const html = p._renderCsvImportDialog();
  assert.ok(html.includes(q('panel.import_done_chores:{"added":"3","skipped":"1"}')));
  assert.match(html, /tm-pill-success">panel\.import_tag_added</);
  assert.ok(html.includes("panel.import_reason_exists"), "skipped rows keep their reason");
  assert.match(html, /data-act="close-dialog"/);
  assert.doesNotMatch(html, /csvi-run/);
});

test("a second press while the import is running sends nothing more", async () => {
  const { p, d, sent } = panel();
  d.text = "name\nA\n";
  await p._csvImportCheck();
  await Promise.all([p._csvImportRun(), p._csvImportRun()]);
  assert.equal(sent.filter((m) => m.type === "taskmate/import/csv").length, 1);
});

test("a failed import stays on the check and shows why", async () => {
  const ctx = panel();
  ctx.d.text = "name\nA\n";
  await ctx.p._csvImportCheck();
  ctx.p._callWS = async () => ({ ok: false, err: "Only an admin can do this." });
  await ctx.p._csvImportRun();
  assert.equal(ctx.d.step, 2);
  assert.equal(ctx.d.err, "Only an admin can do this.");
  assert.equal(ctx.fetched(), 0);
});

test("rewards: two columns, and the cost shown as sent back", async () => {
  const plan = { kind: "rewards", headers: ["name", "cost"], mapping: { name: 0, cost: 1 }, add: 1, changed: 0, skipped: 1,
    rows: [
      { row: 2, name: "Cinema", status: "ok", cells: { cost: "120" }, reasons: [] },
      { row: 3, name: "Park", status: "skipped", cells: { cost: "lots" }, reasons: [{ code: "bad_cost", value: "lots", max: 1000000 }] },
    ] };
  const { p, d, sent } = panel({ preview: plan });
  p._csvImportClick("csvi-kind", { dataset: { id: "rewards" } });
  d.text = "name,cost\nCinema,120\nPark,lots\n";
  await p._csvImportCheck();
  assert.equal(sent[0].kind, "rewards");
  const html = p._renderCsvImportDialog();
  assert.ok(html.includes('data-csvi-map="cost"') && !html.includes('data-csvi-map="who"'));
  assert.ok(html.includes('<td class="tm-csvi-num">120</td>'));
  assert.ok(html.includes("panel.import_reason_bad_cost"));
  assert.ok(html.includes(q('panel.import_run_rewards:{"count":"1"}')));
});

test("a reason or problem the panel does not know is not looked up", () => {
  const { p } = panel();
  assert.equal(p._csvImportReason({ code: "__proto__" }), "");
  assert.equal(p._csvImportReason({ code: "exists" }).startsWith("panel.import_reason_exists"), true);
  assert.equal(p._csvImportProblem({ problem: "constructor" }), "");
});

// ── File and template ────────────────────────────────────────────────────────

test("a chosen file fills the paste box", async () => {
  const { p, d } = panel();
  await p._csvImportFile({ name: "chores.csv", size: 20, text: async () => "name\nA\n" });
  assert.equal(d.text, "name\nA\n");
  assert.equal(d.file, "chores.csv");
  assert.ok(p._renderCsvImportDialog().includes("chores.csv"));
});

test("a file far over the limit is refused without being read", async () => {
  const { p, d } = panel();
  let read = false;
  await p._csvImportFile({ name: "big.csv", size: 5 * 1024 * 1024, text: async () => { read = true; return ""; } });
  assert.equal(read, false);
  assert.ok(d.err.startsWith("panel.import_err_too_big"));
  assert.equal(d.text, "");
});

test("the template is a CSV the import reads on its own", () => {
  for (const kind of ["chores", "rewards"]) {
    const { p, saved, blobs } = panel();
    p._csvImportTemplate(kind);
    assert.deepEqual(saved, [{ href: "blob:x", download: `taskmate-${kind}-template.csv` }]);
    const text = blobs[0].parts[0];
    assert.equal(text.charCodeAt(0), 0xfeff);
    const parsed = p._csvParse(text);
    assert.deepEqual([...parsed.headers], kind === "chores" ? ["name", "points", "who", "how often", "icon"] : ["name", "cost"]);
    assert.ok(parsed.count >= 2);
  }
});

// ── Strings ──────────────────────────────────────────────────────────────────

test("every string the import uses is in every language, translated", () => {
  const src = readFileSync(path.join(WWW, "taskmate-panel.js"), "utf8");
  const used = new Set((src.match(/panel\.import_[a-z_]+(?=["`])/g) || []));
  for (const code of ["empty", "too_big", "too_many_rows", "unreadable", "no_name_column", "no_cost_column"]) used.add(`panel.import_err_${code}`);
  for (const code of ["no_name", "exists", "duplicate", "no_cost", "bad_cost", "name_cut", "points_changed", "no_child", "no_child_unassigned", "bad_how_often", "bad_icon"]) used.add(`panel.import_reason_${code}`);
  for (const kind of ["chores", "rewards"]) for (const k of ["columns", "run", "done"]) used.add(`panel.import_${k}_${kind}`);
  const dir = path.join(WWW, "locales");
  const en = JSON.parse(readFileSync(path.join(dir, "en.json"), "utf8"));
  const defined = Object.keys(en).filter((k) => k.startsWith("panel.import_"));
  assert.deepEqual([...used].filter((k) => !k.endsWith("_")).sort().filter((k) => !(k in en)), [], "used but not defined");
  assert.deepEqual(defined.filter((k) => !used.has(k)), [], "defined but not used");
  for (const file of readdirSync(dir).filter((f) => f.endsWith(".json"))) {
    const d = JSON.parse(readFileSync(path.join(dir, file), "utf8"));
    for (const key of defined) {
      assert.ok(d[key] && d[key].trim(), `${file} lacks ${key}`);
      if (!file.startsWith("en") && key !== "panel.import_tag_ok") assert.notEqual(d[key], en[key], `${file} ${key} left in English`);
    }
  }
});

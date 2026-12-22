const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

const { get } = loadCard("taskmate-panel.js");
const TaskMatePanel = get("taskmate-panel");

// Skill tracks in the admin panel: Settings → Skills (name, icon, a level set
// by hand), and the chore editor's "Skill" and "Needs level".

const plain = (o) => JSON.parse(JSON.stringify(o));
// The stand-in _t puts its params in the text as JSON, which the panel escapes.
const unquote = (html) => html.replace(/&quot;/g, '"');
const KIDS = [
  { id: "kid1", name: "Mia" },
  { id: "kid2", name: "Leo" },
];
const SKILLS = [
  { id: "kit", name: "Kitchen", icon: "mdi:silverware-fork-knife" },
  { id: "pet", name: "Pets", icon: "" },
];

function panel({ skills = SKILLS, chores, progress = { kid1: { kit: 24 } } } = {}) {
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params) => (params ? `${key}|${JSON.stringify(params)}` : key);
  p._hass = null;
  p._state = {
    children: KIDS,
    chores: chores || [{ id: "c1", name: "Wash up", skill_id: "kit" }, { id: "c2", name: "Feed the cat" }],
    task_groups: [],
    settings: {},
    skills,
    skill_progress: progress,
  };
  return p;
}

function editor(data = {}, opts = {}) {
  const p = panel(opts);
  p._dialog = {
    kind: "chore",
    mode: "edit",
    data: { id: "c1", name: "Wash up", assignment_mode: "everyone", schedule_mode: "specific_days",
      assigned_to: [], due_days: [], points: 5, daily_limit: 1, ...data },
    _openAdvanced: new Set(),
  };
  return p._renderChoreDialog();
}

test("the chore editor shows nothing until a skill exists", () => {
  const html = editor({}, { skills: [] });
  assert.doesNotMatch(html, /data-field="skill_id"/);
  assert.doesNotMatch(html, /data-field="skill_level"/);
  assert.ok(!html.includes("panel.chore_skill_label"));
});

test("with skills it offers the picker, and Needs level only once a skill is chosen", () => {
  const off = editor();
  assert.match(off, /data-field="skill_id"/);
  assert.ok(off.includes("Kitchen") && off.includes("Pets") && off.includes("panel.chore_skill_none"));
  assert.doesNotMatch(off, /data-field="skill_level"/);
  assert.ok(off.indexOf("panel.chore_skill_label") > off.indexOf("panel.chore_sec_basics"));
  assert.ok(off.indexOf("panel.chore_skill_label") < off.indexOf("panel.chore_sec_who"));
  const on = editor({ skill_id: "kit", skill_level: 2 });
  assert.match(on, /data-field="skill_level"/);
  assert.ok(on.includes("panel.chore_skill_level_none"));
  assert.match(on, /<option value="2" selected>/);
});

test("what the editor saves: a skill that exists, a level only with one, 0 to 5", () => {
  const p = panel();
  assert.deepEqual(plain(p._choreSkillFields({ skill_id: "kit", skill_level: "3" })), { skill_id: "kit", skill_level: 3 });
  assert.deepEqual(plain(p._choreSkillFields({ skill_id: "kit", skill_level: 99 })), { skill_id: "kit", skill_level: 5 });
  assert.deepEqual(plain(p._choreSkillFields({ skill_id: "", skill_level: 4 })), { skill_id: "", skill_level: 0 });
  assert.deepEqual(plain(p._choreSkillFields({ skill_id: "gone", skill_level: 4 })), { skill_id: "", skill_level: 0 });
  assert.deepEqual(plain(p._choreSkillFields({})), { skill_id: "", skill_level: 0 });
});

test("levels come at 5, 15, 30, 60 and 100", () => {
  const p = panel();
  assert.deepEqual([0, 4, 5, 15, 29, 30, 60, 100, 250].map(n => p._skillLevel(n)), [0, 0, 1, 2, 2, 3, 4, 5, 5]);
});

test("Settings lists each skill with its chore count and an Add button", () => {
  const html = unquote(panel()._renderSkillSettings());
  assert.ok(html.includes("panel.skills_title") && html.includes("panel.skills_hint"));
  assert.ok(html.includes("Kitchen") && html.includes("Pets"));
  assert.ok(html.includes('panel.skills_chores|{"count":"1"}'));
  assert.ok(html.includes('panel.skills_chores|{"count":"0"}'));
  assert.match(html, /data-act="skill-edit" data-id="kit"/);
  assert.match(html, /data-act="skill-add"/);
  assert.match(html, /class="tm-section"/);
});

test("Settings says so when there are none, and stops offering Add at twelve", () => {
  const none = panel({ skills: [] })._renderSkillSettings();
  assert.ok(none.includes("panel.skills_empty"));
  assert.match(none, /data-act="skill-add"/);
  const full = panel({ skills: Array.from({ length: 12 }, (_, i) => ({ id: `s${i}`, name: `S${i}`, icon: "" })) })._renderSkillSettings();
  assert.doesNotMatch(full, /data-act="skill-add"/);
  assert.ok(full.includes("panel.skills_limit"));
});

test("a skill's name is escaped", () => {
  const html = panel({ skills: [{ id: "x", name: "<img src=x onerror=1>", icon: '"><b>' }] })._renderSkillSettings();
  assert.ok(!html.includes("<img src=x"));
  assert.ok(!html.includes('"><b>'));
});

test("the edit dialog shows where each child is, with a level to set by hand", () => {
  const p = panel();
  assert.deepEqual(plain(p._skillChildRows("kit")), [
    { id: "kid1", name: "Mia", count: 24, level: 2 },
    { id: "kid2", name: "Leo", count: 0, level: 0 },
  ]);
  p._dialogShell = (title, body, footer) => `${title}##${body}##${footer}`;
  p._dialog = { kind: "skill", data: { skill_id: "kit", name: "Kitchen", icon: "mdi:x" } };
  const html = unquote(p._renderSkillDialog());
  assert.ok(html.startsWith("panel.skills_edit"));
  assert.match(html, /data-field="lvl:kid1"/);
  assert.match(html, /data-field="lvl:kid2"/);
  assert.ok(html.includes('panel.skills_level_count|{"count":"24"}'));
  assert.match(html, /data-act="skill-delete"/);
  p._dialog = { kind: "skill", data: { skill_id: "", name: "", icon: "" } };
  const add = p._renderSkillDialog();
  assert.ok(add.startsWith("panel.skills_add"));
  assert.doesNotMatch(add, /data-field="lvl:/);
  assert.doesNotMatch(add, /data-act="skill-delete"/);
});

test("the name box stops at the server's 30 characters instead of cutting the name on save", () => {
  const p = panel();
  p._dialogShell = (title, body) => body;
  p._dialog = { kind: "skill", data: { skill_id: "", name: "", icon: "" } };
  assert.match(p._renderSkillDialog(), /<input[^>]*data-field="name"[^>]*maxlength="30"/);
});

test("only a changed level is sent", () => {
  const p = panel();
  assert.deepEqual(plain(p._skillLevelChanges({ skill_id: "kit" })), []);
  assert.deepEqual(plain(p._skillLevelChanges({ skill_id: "kit", "lvl:kid1": "2", "lvl:kid2": "0" })), []);
  assert.deepEqual(plain(p._skillLevelChanges({ skill_id: "kit", "lvl:kid1": "4", "lvl:kid2": "1" })), [
    { child_id: "kid1", level: 4 },
    { child_id: "kid2", level: 1 },
  ]);
  assert.deepEqual(plain(p._skillLevelChanges({ skill_id: "", "lvl:kid1": "4" })), []);
});

function saving(d) {
  const p = panel();
  const calls = [];
  const toasts = [];
  p._callWS = async (payload) => { calls.push(payload); return { ok: true }; };
  p._showToast = (kind, text) => toasts.push([kind, text]);
  p._syncIconPickers = () => {};
  p._closeDialog = () => {};
  p._fetchState = async () => {};
  p._dialog = { kind: "skill", data: d };
  return { p, calls, toasts };
}

test("saving a new skill sends its name and icon", async () => {
  const { p, calls, toasts } = saving({ skill_id: "", name: "  Garden  ", icon: "mdi:flower" });
  await p._saveSkill(p._dialog.data);
  assert.deepEqual(plain(calls), [{ type: "taskmate/skills/save", name: "Garden", icon: "mdi:flower" }]);
  assert.deepEqual(toasts, [["ok", "panel.skills_saved"]]);
});

test("saving an edit also sets the levels that were changed", async () => {
  const { p, calls } = saving({ skill_id: "kit", name: "Kitchen", icon: "", "lvl:kid2": "3" });
  await p._saveSkill(p._dialog.data);
  assert.deepEqual(plain(calls), [
    { type: "taskmate/skills/save", name: "Kitchen", icon: "", skill_id: "kit" },
    { type: "taskmate/skills/set_level", skill_id: "kit", child_id: "kid2", level: 3 },
  ]);
});

test("a skill with no name is refused before anything is sent", async () => {
  const { p, calls, toasts } = saving({ skill_id: "", name: "   ", icon: "" });
  await p._saveSkill(p._dialog.data);
  assert.equal(calls.length, 0);
  assert.deepEqual(toasts, [["err", "panel.toast_name_required"]]);
});

test("the settings page and the click handler know about skills", () => {
  const src = require("node:fs").readFileSync(require("node:path").join(__dirname, "../../custom_components/taskmate/www/taskmate-panel.js"), "utf8");
  assert.match(src, /\$\{this\._renderSkillSettings\(\)\}/);
  assert.match(src, /act\.startsWith\("skill-"\) && this\._skillClick\(act, t\)/);
  assert.match(src, /this\._dialog\.kind === "skill"\)\s+return this\._renderSkillDialog\(\)/);
  assert.match(src, /\.\.\.this\._choreSkillFields\(d\),/);
});

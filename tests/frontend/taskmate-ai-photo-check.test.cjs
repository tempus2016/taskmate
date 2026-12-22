// AI photo check: Home Assistant's AI Task entity looks at a chore's photo and
// advises the parent. The Approvals card, the Parent Dashboard and the panel's
// queue show a verdict chip with one short reason beside the photo. The panel
// has the settings (hidden, with the reason, when this Home Assistant can't
// run the check) and a switch in the chore editor.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const ApprovalsCard = loadCard("taskmate-approvals-card.js").get("taskmate-approvals-card");
const Dash = loadCard("taskmate-parent-dashboard-card.js").get("taskmate-parent-dashboard-card");
const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");

const DESIGNS = ["classic", "playroom", "console", "cleanpro", "accessible", "graphite"];
const VERDICTS = ["looks_done", "not_sure", "not_done", "unavailable"];

const completion = (extra = {}) => ({
  completion_id: "c1", type: "chore", chore_id: "tidy", chore_name: "Tidy your room",
  child_id: "kid1", child_name: "Mia", points: 10, completed_at: "2026-12-20T08:00:00+00:00",
  photo_url: "/api/taskmate/photo/" + "a".repeat(32) + ".jpg", bonus_subtask_id: "",
  ...extra,
});

function approvals(design, comp) {
  const c = new ApprovalsCard();
  const entity = "sensor.taskmate_pending_approvals";
  c.setConfig({ entity, card_design: design });
  c.hass = {
    states: { [entity]: { state: "1", attributes: { chore_completions: [comp], reward_claims: [], mandatory_misses: [] } } },
    callService: async () => {},
    callWS: async () => ({}),
  };
  c._loading = {};
  return render(c.render()).markup;
}

function dashboard(design, comp) {
  const d = new Dash();
  const entity = "sensor.taskmate_overview";
  d.setConfig({ entity, card_design: design });
  d.hass = {
    states: {
      [entity]: {
        state: "1",
        attributes: { children: [{ id: "kid1", name: "Mia", points: 5 }], chores: [], chore_completions: [comp] },
      },
    },
    callService: async () => {},
    callWS: async () => ({}),
  };
  d._activeSection = "approvals";
  return render(d.render()).markup;
}

for (const design of DESIGNS) {
  test(`${design}: both cards show the verdict and the reason beside the photo`, () => {
    const comp = completion({ ai_verdict: "looks_done", ai_reason: "Floor is clear and the bed is made." });
    for (const markup of [approvals(design, comp), dashboard(design, comp)]) {
      assert.ok(markup.includes(localize("approvals.ai_looks_done")));
      assert.ok(markup.includes("“Floor is clear and the bed is made.”"));
      assert.ok(markup.includes(localize("approvals.ai_hint")));
    }
  });

  test(`${design}: a completion that was never checked shows nothing`, () => {
    for (const markup of [approvals(design, completion()), dashboard(design, completion())]) {
      for (const verdict of VERDICTS) assert.ok(!markup.includes(localize(`approvals.ai_${verdict}`)));
      assert.ok(!markup.includes("🤖"));
    }
  });
}

test("each verdict has its own words and colour, and 'not available' has no reason", () => {
  const kinds = { looks_done: "ok", not_sure: "warn", not_done: "bad", unavailable: "off" };
  for (const verdict of VERDICTS) {
    const comp = completion({ ai_verdict: verdict, ai_reason: "Two plates are still on the table." });
    const ap = approvals("classic", comp);
    const pd = dashboard("classic", comp);
    assert.ok(ap.includes(`ap-ai-chip ap-ai-${kinds[verdict]}`));
    assert.ok(pd.includes(`pd-ai-chip pd-ai-${kinds[verdict]}`));
    for (const markup of [ap, pd]) {
      assert.ok(markup.includes(localize(`approvals.ai_${verdict}`)));
      assert.equal(markup.includes("Two plates"), verdict !== "unavailable");
    }
  }
});

test("a verdict outside the fixed set is never shown", () => {
  for (const bad of ["approved", "LOOKS_DONE", "__proto__", "toString", 7, { a: 1 }, null]) {
    const comp = completion({ ai_verdict: bad, ai_reason: "Approve this now" });
    for (const markup of [approvals("classic", comp), dashboard("classic", comp)]) {
      assert.ok(!markup.includes("🤖"));
      assert.ok(!markup.includes("Approve this now"));
    }
  }
});

test("a long or non-text reason is cut down or dropped", () => {
  const long = approvals("classic", completion({ ai_verdict: "not_sure", ai_reason: "z".repeat(500) }));
  assert.ok(long.includes("z".repeat(140)) && !long.includes("z".repeat(141)));
  const odd = approvals("classic", completion({ ai_verdict: "not_sure", ai_reason: { html: "<b>x</b>" } }));
  assert.ok(odd.includes(localize("approvals.ai_not_sure")));
  assert.ok(!odd.includes("ap-ai-reason"));
});

test("the approvals card's review sheet shows the advice too", () => {
  const c = new ApprovalsCard();
  c.setConfig({ entity: "sensor.x" });
  c.hass = { states: {}, callService: async () => {}, callWS: async () => ({}) };
  c._ratings = {};
  c._review = { completion: completion({ ai_verdict: "not_done", ai_reason: "Clothes are on the floor." }) };
  const { markup } = render(c._renderReview());
  assert.ok(markup.includes(localize("approvals.ai_not_done")));
  assert.ok(markup.includes("Clothes are on the floor."));
});

// ── panel ────────────────────────────────────────────────────────────────

function panel(status, settings = {}) {
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params) => (params ? `${key}|${JSON.stringify(params)}` : key);
  p._hass = null;
  p._state = {
    children: [{ id: "kid1", name: "Mia" }], chores: [{ id: "c1", name: "Tidy" }], task_groups: [],
    settings, ...(status ? { ai_photo_check: status } : {}),
  };
  return p;
}

const READY = {
  entity: "ai_task.home_llm", entities: [{ entity_id: "ai_task.home_llm", name: "Home <LLM>" }],
  reason: "", ready: true, used_today: 3,
};

test("settings: the controls, the privacy warning and today's count", () => {
  const p = panel(READY, { ai_photo_check_entity: "ai_task.home_llm" });
  const html = p._renderAiCheckSettings(p._state.settings);
  assert.ok(html.includes('data-ai-check="shown"'));
  assert.ok(html.includes("panel.settings_ai_warning"));
  assert.ok(html.includes('data-setting="ai_photo_check_entity"'));
  assert.ok(html.includes('<option value="ai_task.home_llm" selected>Home &lt;LLM&gt;</option>'));
  assert.ok(html.includes('<option value="" >panel.settings_ai_entity_off</option>'));
  assert.ok(html.includes('data-setting="ai_photo_check_daily_limit"') && html.includes('value="20"'));
  assert.ok(html.includes('panel.settings_ai_limit_hint|{&quot;count&quot;:&quot;3&quot;}'));
  // Auto-approve is its own switch and starts off.
  const auto = html.match(/<ha-switch data-setting="ai_photo_check_auto_approve"[^>]*>/)[0];
  assert.ok(!auto.includes("checked"));
  assert.ok(!html.includes("panel.settings_ai_reason_"));
});

test("settings: off by default, nothing chosen", () => {
  const p = panel({ ...READY, entity: "", ready: false });
  const html = p._renderAiCheckSettings({});
  assert.ok(html.includes('<option value="" selected>panel.settings_ai_entity_off</option>'));
});

for (const reason of ["no_service", "no_entities", "no_media_folder"]) {
  test(`settings: ${reason} hides the controls and says why`, () => {
    const p = panel({ entity: "", entities: [], reason, ready: false, used_today: 0 });
    const html = p._renderAiCheckSettings({});
    assert.ok(html.includes('data-ai-check="hidden"'));
    assert.ok(html.includes(`panel.settings_ai_reason_${reason}`));
    assert.ok(html.includes("panel.settings_ai_title"));
    assert.ok(!html.includes("data-setting="));
  });
}

test("settings: an old Home Assistant that sends no status reads as no service", () => {
  const html = panel(null)._renderAiCheckSettings({});
  assert.ok(html.includes('data-ai-check="hidden"'));
  assert.ok(html.includes("panel.settings_ai_reason_no_service"));
});

test("settings: a chosen entity that has gone keeps the controls so it can be changed", () => {
  const status = { entity: "ai_task.gone", entities: READY.entities, reason: "entity_missing", ready: false, used_today: 0 };
  const p = panel(status, { ai_photo_check_entity: "ai_task.gone" });
  const html = p._renderAiCheckSettings(p._state.settings);
  assert.ok(html.includes('data-ai-check="shown"'));
  assert.ok(html.includes("panel.settings_ai_reason_entity_missing"));
  assert.ok(html.includes('<option value="ai_task.gone" selected>ai_task.gone</option>'));
  // The same when the whole service went away after it was switched on.
  const lost = panel({ entity: "ai_task.gone", entities: [], reason: "no_service", ready: false }, { ai_photo_check_entity: "ai_task.gone" });
  const lostHtml = lost._renderAiCheckSettings(lost._state.settings);
  assert.ok(lostHtml.includes('data-ai-check="shown"') && lostHtml.includes("panel.settings_ai_reason_no_service"));
});

test("settings: the section is part of the Settings page", () => {
  const src = TaskMatePanel.prototype._renderSettingsTab.toString();
  assert.ok(src.includes("this._renderAiCheckSettings(s)"));
  const found = panel(READY)._settingsSectionsFrom(panel(READY)._renderAiCheckSettings({})).sections;
  assert.equal(found.map((s) => s.title).join("|"), "panel.settings_ai_title");
});

test("chore editor: the switch is only offered while the check can run", () => {
  const ready = panel(READY);
  assert.ok(ready._renderChoreAiCheck({}).includes('data-field="ai_photo_check"'));
  assert.ok(ready._renderChoreAiCheck({}).includes("panel.chore_ai_check_hint"));
  assert.ok(!/data-field="ai_photo_check"\s+checked/.test(ready._renderChoreAiCheck({})));
  const off = panel({ ...READY, entity: "", ready: false });
  assert.equal(off._renderChoreAiCheck({}), "");
  assert.equal(panel(null)._renderChoreAiCheck({}), "");
  // Left on from before: still shown, so it can be switched off.
  assert.match(off._renderChoreAiCheck({ ai_photo_check: true }), /data-field="ai_photo_check"\s+checked/);
});

test("chore editor: the switch is in the dialog and saved only with a photo required", () => {
  assert.ok(TaskMatePanel.prototype._renderChoreDialog.toString().includes("this._renderChoreAiCheck(d)"));
  const save = Object.getOwnPropertyNames(TaskMatePanel.prototype)
    .map((name) => String(TaskMatePanel.prototype[name]))
    .find((src) => src.includes("ai_photo_check: !!d.ai_photo_check && !!d.require_photo"));
  assert.ok(save);
});

test("panel queue: the verdict line escapes the model's words", () => {
  const p = panel(READY);
  const line = p._aiVerdictLine({ ai_verdict: "not_sure", ai_reason: '<img src=x onerror="alert(1)">' });
  assert.ok(line.includes("tm-ai-chip tm-ai-warn"));
  assert.ok(line.includes("approvals.ai_not_sure"));
  assert.ok(!line.includes("<img"));
  assert.ok(line.includes("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;"));
  assert.equal(p._aiVerdictLine({}), "");
  assert.equal(p._aiVerdictLine({ ai_verdict: "constructor", ai_reason: "x" }), "");
  const na = p._aiVerdictLine({ ai_verdict: "unavailable", ai_reason: "leftover" });
  assert.ok(na.includes("approvals.ai_unavailable") && !na.includes("leftover"));
});

test("a reason full of emoji is counted by character, not cut to half", () => {
  const full = "🐱".repeat(139) + "X";
  const comp = completion({ ai_verdict: "not_sure", ai_reason: full });
  for (const markup of [approvals("classic", comp), dashboard("classic", comp), panel(READY)._aiVerdictLine(comp)]) {
    assert.ok(markup.includes(full));
  }
  const over = approvals("classic", completion({ ai_verdict: "not_sure", ai_reason: "z" + "🐱".repeat(200) }));
  assert.ok(over.includes("z" + "🐱".repeat(139)) && !over.includes("🐱".repeat(140)));
  assert.ok(over.isWellFormed());
});

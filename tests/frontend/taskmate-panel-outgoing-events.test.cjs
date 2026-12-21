const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

// Settings → Outgoing events: the form, what Save sends, and that a typed
// secret never stays on the page or comes back from the server.

const SAVED = {
  mqtt_enabled: false,
  mqtt_prefix: "taskmate",
  webhook_enabled: true,
  webhook_url: "https://example.invalid/hook",
  events: ["chore_approved"],
  secret_set: true,
  mqtt_available: true,
  event_types: ["chore_completed", "chore_approved", "chore_rejected", "reward_claimed", "points_changed"],
};

function panel({ outgoing = SAVED, reply = null, fail = "" } = {}) {
  const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => `${key}${Object.keys(params).length ? ":" + JSON.stringify(params) : ""}`;
  p._state = { children: [{ id: "kid1", name: "<Mia>" }] };
  p._activeTab = "settings";
  p._outgoing = outgoing;
  const sent = [];
  const toasts = [];
  let renders = 0;
  p._callWS = async (msg) => {
    sent.push(msg);
    return fail ? { ok: false, err: fail } : { ok: true, res: typeof reply === "function" ? reply(msg) : reply };
  };
  p._showToast = (kind, text) => toasts.push([kind, text]);
  p._render = () => { renders += 1; };
  p._paintUnsavedBar = () => {};
  return { p, sent, toasts, renders: () => renders };
}

const plain = (v) => JSON.parse(JSON.stringify(v));

test("the section loads its own config the first time it is drawn, once", async () => {
  const { p, sent } = panel({ outgoing: null, reply: SAVED });
  const first = p._renderOutgoingSection();
  assert.match(first, /panel\.outgoing_title/);
  assert.doesNotMatch(first, /data-outgoing=/, "no form until the config is in");
  p._renderOutgoingSection();
  assert.deepEqual(plain(sent), [{ type: "taskmate/outgoing_events/get" }]);
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(p._renderOutgoingSection(), /data-outgoing="webhook_url"/);
});

test("a refused load shows the server's reason and no form", () => {
  const { p } = panel({ outgoing: { error: "Only an admin can do that <b>", events: [], event_types: [] } });
  const html = p._renderOutgoingSection();
  assert.ok(html.includes("Only an admin can do that &lt;b&gt;"));
  assert.doesNotMatch(html, /data-act="outgoing-save"/);
});

test("the form shows both channels, the five events and the buttons", () => {
  const { p } = panel();
  const html = p._renderOutgoingSection();
  assert.match(html, /<ha-switch data-outgoing="mqtt_enabled"\s+><\/ha-switch>/);
  assert.match(html, /<ha-switch data-outgoing="webhook_enabled" checked><\/ha-switch>/);
  assert.ok(html.includes('value="https://example.invalid/hook"'));
  for (const kind of SAVED.event_types) {
    assert.ok(html.includes(`data-act="outgoing-event" data-id="${kind}"`), kind);
    assert.ok(html.includes(`panel.outgoing_event_${kind}`), kind);
  }
  assert.match(html, /tm-chip-on" aria-pressed="true" data-act="outgoing-event" data-id="chore_approved"/);
  assert.match(html, /aria-pressed="false" data-act="outgoing-event" data-id="points_changed"/);
  assert.match(html, /data-act="outgoing-save"/);
  assert.match(html, /data-act="outgoing-test"/);
  assert.ok(html.includes("taskmate/chore_approved"), "the example names the topic");
  assert.ok(html.includes("&lt;Mia&gt;"), "the example escapes the child's name");
});

test("a saved secret is never drawn: only that one is set, with a way to remove it", () => {
  const { p } = panel();
  const html = p._renderOutgoingSection();
  assert.match(html, /type="password"[^>]*data-outgoing="secret"[^>]*value=""/);
  assert.match(html, /autocomplete="new-password"/);
  assert.ok(html.includes("panel.outgoing_secret_set"));
  assert.match(html, /data-act="outgoing-clear-secret"/);

  const none = panel({ outgoing: { ...SAVED, secret_set: false } }).p._renderOutgoingSection();
  assert.ok(none.includes("panel.outgoing_secret_hint"));
  assert.doesNotMatch(none, /data-act="outgoing-clear-secret"/);
});

test("without Home Assistant's MQTT the switch is disabled and says why", () => {
  const { p } = panel({ outgoing: { ...SAVED, mqtt_available: false } });
  const html = p._renderOutgoingSection();
  assert.match(html, /<ha-switch data-outgoing="mqtt_enabled"\s+disabled><\/ha-switch>/);
  assert.ok(html.includes("panel.outgoing_mqtt_missing"));
  assert.doesNotMatch(html, /panel\.outgoing_mqtt_hint/);
});

test("MQTT that is on but no longer available can still be switched off", () => {
  const { p } = panel({ outgoing: { ...SAVED, mqtt_enabled: true, mqtt_available: false } });
  const html = p._renderOutgoingSection();
  assert.match(html, /<ha-switch data-outgoing="mqtt_enabled" checked\s*><\/ha-switch>/);
  assert.ok(html.includes("panel.outgoing_mqtt_missing"));
});

test("Save sends the form; an untouched secret is left out so the saved one is kept", async () => {
  const { p, sent, toasts } = panel({ reply: { ...SAVED, mqtt_prefix: "home/tm" } });
  p._onChange({ target: { dataset: { outgoing: "mqtt_prefix" }, value: " home/tm " } });
  p._outgoingToggleEvent("points_changed");
  assert.equal(await p._doSaveOutgoing(), true);
  assert.deepEqual(plain(sent), [{
    type: "taskmate/outgoing_events/set",
    mqtt_enabled: false,
    mqtt_prefix: "home/tm",
    webhook_enabled: true,
    webhook_url: "https://example.invalid/hook",
    events: ["chore_approved", "points_changed"],
  }]);
  assert.deepEqual(toasts, [["ok", "panel.outgoing_saved"]]);
});

test("a typed secret is sent once, then gone from the page", async () => {
  const { p, sent } = panel({ reply: SAVED });
  p._onInput({ target: { dataset: { outgoing: "secret" }, value: "hunter2-long-secret" } });
  assert.ok(p._renderOutgoingSection().includes('value="hunter2-long-secret"'));
  await p._doSaveOutgoing();
  assert.equal(sent[0].webhook_secret, "hunter2-long-secret");
  assert.equal("clear_secret" in sent[0], false);
  assert.equal(p._outgoingDraft, null);
  assert.ok(!p._renderOutgoingSection().includes("hunter2"));
  assert.ok(!JSON.stringify(p._outgoing).includes("hunter2"));
});

test("Remove secret asks the server to clear it; typing a new one instead wins", async () => {
  const a = panel({ reply: { ...SAVED, secret_set: false } });
  a.p._outgoingClearSecret();
  assert.ok(a.p._renderOutgoingSection().includes("panel.outgoing_secret_removing"));
  await a.p._doSaveOutgoing();
  assert.equal(a.sent[0].clear_secret, true);
  assert.equal("webhook_secret" in a.sent[0], false);

  const b = panel({ reply: SAVED });
  b.p._outgoingClearSecret();
  b.p._onChange({ target: { dataset: { outgoing: "secret" }, value: "new-one" } });
  await b.p._doSaveOutgoing();
  assert.equal(b.sent[0].webhook_secret, "new-one");
  assert.equal("clear_secret" in b.sent[0], false);
});

test("a refused save shows the server's reason and keeps the draft", async () => {
  const { p, toasts } = panel({ fail: "The webhook address must start with http:// or https:// and name a host." });
  p._onChange({ target: { dataset: { outgoing: "webhook_url" }, value: "ftp://x" } });
  assert.equal(await p._doSaveOutgoing(), false);
  assert.deepEqual(toasts, [["err", "The webhook address must start with http:// or https:// and name a host."]]);
  assert.equal(p._outgoingDraft.webhook_url, "ftp://x");
});

test("switches and chips change the draft, not the saved state", () => {
  const { p } = panel();
  p._onChange({ target: { dataset: { outgoing: "webhook_enabled" }, checked: false } });
  p._outgoingToggleEvent("chore_approved");
  assert.equal(p._outgoingDraft.webhook_enabled, false);
  assert.deepEqual(plain(p._outgoingDraft.events), []);
  assert.equal(SAVED.webhook_enabled, true);
  assert.deepEqual(SAVED.events, ["chore_approved"]);
});

test("Send test reports each channel", async () => {
  const ok = panel({ reply: { topic: "taskmate/test", mqtt: true, webhook: { ok: true, status: 204 } } });
  await ok.p._doTestOutgoing();
  assert.deepEqual(plain(ok.sent), [{ type: "taskmate/outgoing_events/test" }]);
  assert.deepEqual(ok.toasts, [["ok", 'panel.outgoing_test_mqtt_ok:{"topic":"taskmate/test"} · panel.outgoing_test_webhook_ok:{"status":204}']]);

  const bad = panel({ reply: { topic: "", mqtt: null, webhook: { ok: false, status: 500 } } });
  await bad.p._doTestOutgoing();
  assert.deepEqual(bad.toasts, [["err", 'panel.outgoing_test_webhook_status:{"status":500}']]);

  const dead = panel({ reply: { topic: "taskmate/test", mqtt: false, webhook: { ok: false, status: 0 } } });
  await dead.p._doTestOutgoing();
  assert.deepEqual(dead.toasts, [["err", 'panel.outgoing_test_mqtt_failed:{"topic":"taskmate/test"} · panel.outgoing_test_webhook_failed:{"status":0}']]);

  const refused = panel({ fail: "Switch on MQTT or the webhook and save before sending a test." });
  await refused.p._doTestOutgoing();
  assert.deepEqual(refused.toasts, [["err", "Switch on MQTT or the webhook and save before sending a test."]]);
});

test("listing the Settings sections for search does not start the load", () => {
  const { p, sent } = panel({ outgoing: null });
  p._renderSettingsTab = () => p._renderOutgoingSection();
  p._setSecCache = null;
  const titles = p._settingsSections().map(s => s.title);
  assert.deepEqual(plain(titles), ["panel.outgoing_title"]);
  assert.deepEqual(sent, []);
  assert.equal(p._outgoingLoading, undefined);
});

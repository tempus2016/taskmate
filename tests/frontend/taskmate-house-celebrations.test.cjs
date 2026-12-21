const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, localize } = require("./harness.cjs");

// "Around the house" in the panel's Settings: lights flash and a speaker says
// well done. Everything here saves at once, so "Try it" runs what is on screen.

const plain = (v) => JSON.parse(JSON.stringify(v));
const EVENTS = ["approved", "badge", "reward", "family_goal"];
const DEFAULTS = {
  approved: { on: true, color: "#2ecc71" },
  badge: { on: true, color: "#f1c40f" },
  reward: { on: true, color: "#9b59b6" },
  family_goal: { on: true, color: "#3498db" },
};

function panel(house, wsResult = {}) {
  const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => `${key}${Object.keys(params).length ? ":" + JSON.stringify(params) : ""}`;
  p._state = { children: [{ id: "kid1", name: "Mia" }], settings: house === undefined ? {} : { house_celebrations: house } };
  const sent = [];
  p._callWS = async (msg) => { sent.push(msg); return { ok: true, res: wsResult }; };
  p._fetchState = async () => {};
  p._renders = 0;
  p._render = () => { p._renders++; };
  p._showToast = (kind, msg) => sent.push({ toast: kind, msg });
  p._sent = sent;
  return p;
}

test("house: an install that never touched it shows everything off and empty", () => {
  const p = panel();
  const html = p._renderHouseSettings();
  assert.match(html, /<h3>panel\.house_title<\/h3>/);
  assert.match(html, /data-house-switch="enabled" ><\/ha-switch>/);
  assert.match(html, /panel\.house_no_lights/);
  assert.match(html, /data-ep-field="_list:house_lights" data-ep-domains="light"/);
  assert.match(html, /data-ep-field="_list:house_speaker" data-ep-domains="media_player"/);
  assert.match(html, /data-house-switch="quiet_hours" checked/);
  assert.match(html, /data-house-switch="child_colors" ></);
  for (const k of EVENTS) {
    assert.match(html, new RegExp(`data-house-color="${k}" value="${DEFAULTS[k].color}"`));
    assert.match(html, new RegExp(`data-house-event="${k}" checked`));
    assert.ok(html.includes(`panel.house_event_${k}_hint`));
  }
  assert.match(html, /data-act="house-try"/);
  // Nothing here is collected by the page's Save button.
  assert.doesNotMatch(html, /data-setting=/);
});

test("house: the saved lights, speaker, colours and switches are shown", () => {
  const p = panel({
    enabled: true, lights: ["light.kitchen", "light.hall"], speaker: "media_player.kitchen", quiet_hours: false, child_colors: true,
    events: { badge: { on: false, color: "#112233" } },
  });
  const html = p._renderHouseSettings();
  assert.match(html, /data-house-switch="enabled" checked/);
  assert.match(html, /data-act="st-list-remove" data-field="_list:house_lights" data-id="light\.kitchen"/);
  assert.match(html, /data-act="st-list-remove" data-field="_list:house_lights" data-id="light\.hall"/);
  assert.match(html, /data-act="st-list-remove" data-field="_list:house_speaker" data-id="media_player\.kitchen"/);
  assert.doesNotMatch(html, /data-ep-field="_list:house_speaker"/, "one speaker: the picker goes once it is chosen");
  assert.match(html, /data-house-color="badge" value="#112233"/);
  assert.match(html, /data-house-event="badge" ></);
  assert.match(html, /data-house-switch="quiet_hours" ></);
  assert.match(html, /data-house-switch="child_colors" checked/);
});

test("house: stored junk never reaches the page", () => {
  const p = panel({ lights: ["switch.kettle", "light.ok", 7], speaker: "switch.siren", events: { approved: { color: "red\" onload=\"x" } } });
  const c = p._houseConfig();
  assert.deepEqual(plain(c.lights), ["light.ok"]);
  assert.equal(c.speaker, "");
  assert.equal(c.events.approved.color, "#2ecc71");
});

test("house: a switch saves the whole setting at once, without a re-render", async () => {
  const p = panel();
  await p._houseChanged({ dataset: { houseSwitch: "enabled" }, checked: true });
  assert.deepEqual(plain(p._sent), [{
    type: "taskmate/update_settings",
    house_celebrations: { enabled: true, lights: [], speaker: "", quiet_hours: true, child_colors: false, events: DEFAULTS },
  }]);
  assert.equal(p._renders, 0, "unsaved edits elsewhere on the page survive");
  assert.equal(p._state.settings.house_celebrations.enabled, true);
});

test("house: an event's switch and colour save only that event", async () => {
  const p = panel({ enabled: true });
  await p._houseChanged({ dataset: { houseEvent: "badge" }, checked: false });
  await p._houseChanged({ dataset: { houseColor: "reward" }, value: "#AA00FF" });
  await p._houseChanged({ dataset: { houseColor: "reward" }, value: "purple" });
  const saved = plain(p._state.settings.house_celebrations.events);
  assert.deepEqual(saved.badge, { on: false, color: "#f1c40f" });
  assert.deepEqual(saved.reward, { on: true, color: "#aa00ff" }, "a colour that is not a hex code is not saved");
  assert.deepEqual(saved.approved, DEFAULTS.approved);
});

test("house: picking and removing lights and the speaker go through the list picker", async () => {
  const p = panel({ lights: ["light.kitchen"] });
  await p._editListSetting("_list:house_lights", "light.hall", true);
  await p._editListSetting("_list:house_lights", "light.hall", true);
  assert.deepEqual(plain(p._state.settings.house_celebrations.lights), ["light.kitchen", "light.hall"]);
  await p._editListSetting("_list:house_lights", "light.kitchen", false);
  assert.deepEqual(plain(p._state.settings.house_celebrations.lights), ["light.hall"]);
  await p._editListSetting("_list:house_speaker", "media_player.kitchen", true);
  assert.equal(p._state.settings.house_celebrations.speaker, "media_player.kitchen");
  await p._editListSetting("_list:house_speaker", "media_player.kitchen", false);
  assert.equal(p._state.settings.house_celebrations.speaker, "");
  assert.equal(p._renders, 5, "the chips are redrawn after each pick");
  assert.ok(p._sent.every(m => m.type === "taskmate/update_settings"));
});

test("house: a refused save says why and keeps what is really saved", async () => {
  const p = panel({ lights: ["light.kitchen"] });
  p._callWS = async () => ({ ok: false, err: "'switch.kettle' is not a light" });
  await p._editListSetting("_list:house_lights", "switch.kettle", true);
  assert.deepEqual(plain(p._sent), [{ toast: "err", msg: 'panel.toast_save_failed:{"error":"\'switch.kettle\' is not a light"}' }]);
  assert.deepEqual(plain(p._state.settings.house_celebrations.lights), ["light.kitchen"]);
  assert.equal(p._renders, 1);
});

test("house: Try it asks the server and reports what happened", async () => {
  const cases = [
    [{ lights: 2, spoke: true, speech_error: "", reason: "" }, "ok", "panel.house_try_ok"],
    [{ lights: 0, spoke: false, speech_error: "", reason: "nothing_chosen" }, "err", "panel.house_try_nothing"],
    [{ lights: 0, spoke: false, speech_error: "", reason: "busy" }, "err", "panel.house_try_busy"],
    [{ lights: 2, spoke: false, speech_error: "No TTS", reason: "" }, "err", 'panel.house_try_speech_failed:{"error":"No TTS"}'],
    [{ lights: 0, spoke: false, speech_error: "", reason: "" }, "err", "panel.house_try_none"],
  ];
  for (const [res, kind, msg] of cases) {
    const p = panel({ enabled: true }, res);
    const btn = { disabled: false };
    await p._houseTry(btn);
    assert.deepEqual(plain(p._sent), [{ type: "taskmate/house_celebrations/try" }, { toast: kind, msg }]);
    assert.equal(btn.disabled, false);
  }
});

test("house: every string the section uses exists in English", () => {
  const keys = [
    "house_title", "house_hint", "house_enabled", "house_lights", "house_lights_hint", "house_no_lights", "house_add_light",
    "house_speaker", "house_speaker_hint", "house_add_speaker", "house_when", "house_color", "house_child_colors",
    "house_child_colors_hint", "house_quiet", "house_quiet_hint", "house_try", "house_try_ok", "house_try_nothing",
    "house_try_busy", "house_try_none", "house_try_speech_failed",
    ...EVENTS.flatMap(k => [`house_event_${k}`, `house_event_${k}_hint`]),
  ];
  for (const k of keys) assert.notEqual(localize(`panel.${k}`, { error: "x" }), `panel.${k}`, k);
});

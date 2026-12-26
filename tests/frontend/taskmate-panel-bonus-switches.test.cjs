"use strict";
// Streak milestones and perfect week are on until someone turns them off
// (#1413). get_state leaves a setting out until it is saved, so the panel must
// draw a missing value as on: drawn as off, the next save would store it as off.

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

const P = loadCard("taskmate-panel.js");

function settingsHtml(settings) {
  const p = Object.create(P.get("taskmate-panel").prototype);
  p._t = (key) => key;
  p._hass = null;
  p._state = { children: [], chores: [], rewards: [], task_groups: [], settings };
  return p._renderSettingsTab();
}

function isChecked(html, key) {
  const tag = html.match(new RegExp(`<ha-switch data-setting="${key}"([^>]*)>`));
  assert.ok(tag, `${key} switch is on the page`);
  return /\bchecked\b/.test(tag[1]);
}

for (const key of ["streak_milestones_enabled", "perfect_week_enabled"]) {
  test(`${key}: never saved is drawn as on`, () => {
    assert.equal(isChecked(settingsHtml({}), key), true);
  });

  for (const [value, on] of [[true, true], ["true", true], [false, false], ["false", false]]) {
    test(`${key}: stored ${JSON.stringify(value)} is drawn as ${on ? "on" : "off"}`, () => {
      assert.equal(isChecked(settingsHtml({ [key]: value }), key), on);
    });
  }
}

test("perfect week needing all chores is still off until saved", () => {
  assert.equal(isChecked(settingsHtml({}), "perfect_week_requires_all_chores"), false);
});

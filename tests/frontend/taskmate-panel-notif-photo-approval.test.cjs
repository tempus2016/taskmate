const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { WWW, localize } = require("./harness.cjs");

// Notifications tab: the "proof photo and quick buttons" switch sits under the
// Pending chore approval type and saves through its own admin-only command.

const SRC = readFileSync(path.join(WWW, "taskmate-panel.js"), "utf8");

test("the switch is drawn under the pending chore approval type only", () => {
  const m = SRC.match(/\$\{t\.id === "pending_chore_approval" \? `([\s\S]*?)` : ""\}/);
  assert.ok(m, "no pending_chore_approval block in the notification matrix row");
  assert.match(m[1], /data-act="notif-set-photo-approval"/);
  assert.match(m[1], /class="tm-notif-switch"/, "must use the finger-sized switch");
  assert.match(m[1], /panel\.notif_photo_approval_label/);
});

test("it reads as on unless the setting is exactly false", () => {
  assert.match(SRC, /settings\.notification_photo_approval === false \? "" : "checked"/);
});

test("a click saves through the photo approval command", () => {
  assert.match(SRC, /act === "notif-set-photo-approval"\) \{ this\._notifSetPhotoApproval\(t\.checked\); return; \}/);
  assert.match(SRC, /type: "taskmate\/notifications\/set_photo_approval", enabled: !!enabled/);
});

test("the label is translated", () => {
  const label = localize("panel.notif_photo_approval_label");
  assert.ok(label && label !== "panel.notif_photo_approval_label");
});

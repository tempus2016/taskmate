const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { WWW } = require("./harness.cjs");

// In a one-third desktop column the Points card squeezed each name to
// "Aleks…" beside the buttons, and the balance ran under the −1 button. The
// layout now follows the card's own width (a container query), not the
// screen's, so a narrow card puts the buttons under the name.

const src = readFileSync(path.join(WWW, "taskmate-points-card.js"), "utf8");
const narrow = (src.split("@container (max-width: 420px)")[1] || "").split("\n    `;")[0];

test("the child list is the container, never ha-card (it would trap the fixed dialog)", () => {
  assert.match(src, /\.card-content, \.pc-grid \{ container-type: inline-size; \}/);
  assert.doesNotMatch(src, /^\s*ha-card \{[^}]*container-type/m);
});

test("a narrow card wraps the row: name and balance on top, buttons underneath", () => {
  assert.match(narrow, /\.child-row \{ flex-wrap: wrap;/);
  assert.match(narrow, /\.child-info \{ flex-basis: 100%; \}/);
  assert.match(narrow, /\.quick-buttons \{ flex-basis: 100%; \}/);
  // Designed styles too (two-render-paths rule).
  assert.match(narrow, /\.pc-row \{ flex-wrap: wrap;/);
  assert.match(narrow, /\.pc-actions \{ flex-basis: 100%;/);
});

test("the narrow rules come after the rules they override", () => {
  // Same specificity, so the container block must be last or .pc-actions /
  // .pc-qrow keep their right-aligned base values.
  const at = src.indexOf("@container (max-width: 420px)");
  for (const rule of [".pc-actions {", ".pc-qrow {", ".quick-buttons-row {", ".quick-row-label {"]) {
    assert.ok(src.indexOf(rule) < at, `${rule} is defined before the container block`);
  }
});

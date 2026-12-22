const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync } = require("node:fs");
const path = require("node:path");

const { WWW } = require("./harness.cjs");

test("a long verdict wraps inside its chip instead of running under the buttons", () => {
  for (const [file, cls] of [["taskmate-approvals-card.js", "ap-ai-chip"], ["taskmate-parent-dashboard-card.js", "pd-ai-chip"], ["taskmate-panel.js", "tm-ai-chip"]]) {
    const rule = readFileSync(path.join(WWW, file), "utf8").match(new RegExp(`\\.${cls} \\{[^}]*\\}`))[0];
    assert.match(rule, /max-width: 100%/);
    assert.doesNotMatch(rule, /nowrap/);
  }
});

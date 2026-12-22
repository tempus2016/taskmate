const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync } = require("node:fs");
const path = require("node:path");

const { WWW } = require("./harness.cjs");

test("rewards card: a long child name wraps clear of the spendable chip", () => {
  const css = readFileSync(path.join(WWW, "taskmate-rewards-card.js"), "utf8");
  assert.match(css, /\.rw-sel \{[^}]*flex-wrap: wrap; \}/);
  assert.match(css, /\.rw-sel-name \{[^}]*min-width: 0;[^}]*overflow-wrap: anywhere; \}/);
});

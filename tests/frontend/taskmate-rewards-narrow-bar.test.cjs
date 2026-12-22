const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync } = require("node:fs");
const path = require("node:path");

const { WWW } = require("./harness.cjs");

test("rewards card: the count wraps under the progress bar before the bar is squeezed", () => {
  const css = readFileSync(path.join(WWW, "taskmate-rewards-card.js"), "utf8");
  assert.match(css, /\.progress-bar-container \{[^}]*flex-wrap: wrap;/);
  assert.match(css, /\.progress-bar \{\s*flex: 1 1 80px;/);
  assert.match(css, /\.jackpot-progress-bar \{\s*flex: 1 1 80px;/);
});

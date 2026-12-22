const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync } = require("node:fs");
const path = require("node:path");

const { WWW } = require("./harness.cjs");

test("graphite progress bars are filled in ink, which shows on the dark track", () => {
  const src = readFileSync(path.join(WWW, "taskmate-design.js"), "utf8");
  assert.match(src, /\n\.bar>i\{[^}]*background:var\(--tmd-bar,var\(--tmd-accent\)\)\}/);
  assert.match(src, /:host\(\[data-tm-design="graphite"\]\) \.bar\{--tmd-bar:var\(--tmd-text\)\}/);
  // The child card keeps the child's own colour first.
  const child = readFileSync(path.join(WWW, "taskmate-child-card.js"), "utf8");
  assert.match(child, /\.tmd \.bar > i \{ background: var\(--tm-child, var\(--tmd-bar, var\(--tmd-accent\)\)\); \}/);
});

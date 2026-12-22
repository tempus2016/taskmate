"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync, readdirSync } = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { loadCard, render, WWW } = require("./harness.cjs");

// An avatar with no picture shows the child's initial. charAt(0) / w[0] took
// half of an emoji's surrogate pair, so "🦄 Mia" drew "�". Every card now asks
// the shared helper in taskmate-design.js for whole graphemes.

function helper({ segmenter = true } = {}) {
  const win = { matchMedia: () => ({ matches: false }) };
  const el = () => ({ style: {}, setAttribute() {}, appendChild() {} });
  const intl = segmenter ? Intl : { ...Intl, Segmenter: undefined };
  vm.runInNewContext(readFileSync(path.join(WWW, "taskmate-design.js"), "utf8"), {
    window: win,
    document: { documentElement: { getAttribute: () => "" }, getElementById: () => ({}), createElement: el, head: { appendChild() {} }, body: { appendChild() {} }, addEventListener() {} },
    customElements: { get: () => undefined },
    Intl: intl,
  });
  return win.__taskmate_initials;
}

test("initials keep emoji, flags and accents whole", () => {
  const ini = helper();
  assert.equal(ini("🦄 Mia"), "🦄");
  assert.equal(ini("🦄 Mia", 2), "🦄M");
  assert.equal(ini("🇬🇧 Sam"), "🇬🇧");
  assert.equal(ini("👨‍👩‍👧 Family"), "👨‍👩‍👧");
  assert.equal(ini("Éowyn"), "É");
  assert.equal(ini("aleksandra wiśniewska-kowalczyk", 2), "AW");
  assert.equal(ini("李小龍"), "李");
  assert.equal(ini("  Jo   Lee  ", 2), "JL");
  assert.equal(ini(""), "?");
  assert.equal(ini(null), "?");
  assert.equal(ini(undefined, 2), "?");
});

test("without Intl.Segmenter the code-point fallback still keeps emoji whole", () => {
  const ini = helper({ segmenter: false });
  assert.equal(ini("🦄 Mia"), "🦄");
  assert.equal(ini("🦄 Mia", 2), "🦄M");
  assert.equal(ini("Mia"), "M");
});

test("no card builds an initial from charAt(0), slice(0, 1) or w[0]", () => {
  const bad = /\.charAt\(0\)|\.slice\(0, ?1\)\.toUpperCase|\.map\(\(?w\)? => w\[0\]\)/;
  const offenders = readdirSync(WWW)
    .filter((f) => /^taskmate-.*\.js$/.test(f))
    .flatMap((f) => readFileSync(path.join(WWW, f), "utf8").split("\n")
      .map((line, i) => (bad.test(line) ? `${f}:${i + 1}` : null))
      .filter(Boolean));
  assert.deepEqual(offenders, []);
});

test("the boss card draws the unicorn, not a broken half", () => {
  const Boss = loadCard("taskmate-boss-card.js").get("taskmate-boss-card");
  const card = new Boss();
  card.setConfig({ entity: "sensor.taskmate_overview" });
  card.hass = { states: { "sensor.taskmate_overview": { state: "ok", attributes: { children: [{ id: "k1", name: "🦄 Mia" }] } } } };
  const out = render(card._avatar("k1")).markup;
  assert.match(out, /🦄/);
  assert.doesNotMatch(out, /\uFFFD|[\uD800-\uDBFF](?![\uDC00-\uDFFF])/);
});

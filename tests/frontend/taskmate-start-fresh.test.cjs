const assert = require("node:assert/strict");
const { readdirSync, readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");

const { loadCard, localize } = require("./harness.cjs");

const Panel = loadCard("taskmate-panel.js").get("taskmate-panel");
const LOCALES = join(__dirname, "../../custom_components/taskmate/www/locales");

function panel({ backup = true, ws = { ok: true } } = {}) {
  const el = Object.create(Panel.prototype);
  const log = { calls: [], toasts: [] };
  el._t = (key, params) => localize(key, params);
  el._render = () => {};
  el.querySelector = () => null;
  el._fetchState = async () => {};
  el._showToast = (kind, text) => log.toasts.push([kind, text]);
  el._doExportConfig = async () => backup;
  el._callWS = async (payload) => { log.calls.push(payload); return ws; };
  el._freshOpen();
  return { el, log };
}

const goDisabled = (el) => / disabled>/.test(el._renderDialog().match(/<button[^>]*data-act="fresh-go"[^>]*>/)[0]);

test("the button needs both the backup and the word", async () => {
  const { el, log } = panel();
  assert.ok(goDisabled(el));
  el._freshWordInput({ value: "RESET" });
  assert.ok(goDisabled(el), "word alone is not enough");
  await el._doStartFresh();
  assert.equal(log.calls.length, 0);
  await el._freshBackup();
  assert.ok(!goDisabled(el));
  el._freshWordInput({ value: "RESE" });
  assert.ok(goDisabled(el), "backup alone is not enough");
});

test("a backup that failed doesn't count", async () => {
  const { el } = panel({ backup: false });
  el._freshWordInput({ value: "reset" });
  await el._freshBackup();
  assert.ok(goDisabled(el));
});

test("it clears, closes and says so", async () => {
  const { el, log } = panel();
  await el._freshBackup();
  el._freshWordInput({ value: " reset " });
  await el._doStartFresh();
  assert.deepEqual(JSON.parse(JSON.stringify(log.calls)), [{ type: "taskmate/start_fresh", confirm: true }]);
  assert.equal(el._dialog, null);
  assert.deepEqual(log.toasts, [["ok", localize("panel.fresh_done")]]);
});

test("a failure is shown and the dialog stays for another go", async () => {
  const { el, log } = panel({ ws: { ok: false, err: "nope" } });
  await el._freshBackup();
  el._freshWordInput({ value: "RESET" });
  await el._doStartFresh();
  assert.match(log.toasts[0][1], /nope/);
  assert.ok(el._dialog);
  assert.ok(!goDisabled(el));
});

test("cancelling after typing asks nothing", () => {
  const { el } = panel();
  el._freshWordInput({ value: "RESET" });
  assert.equal(el._mayLeaveDialog(), true);
});

test("the word can be typed in lower case in every language", async () => {
  for (const file of readdirSync(LOCALES).filter((f) => f.endsWith(".json"))) {
    const word = JSON.parse(readFileSync(join(LOCALES, file), "utf8"))["panel.fresh_word"];
    const { el } = panel();
    el._t = (key) => (key === "panel.fresh_word" ? word : key);
    await el._freshBackup();
    for (const typed of [word, word.toLowerCase(), word.toLocaleLowerCase(file.slice(0, 2))]) {
      el._freshWordInput({ value: typed });
      assert.ok(el._freshReady(), `${file}: ${typed}`);
    }
  }
});

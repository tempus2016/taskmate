const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const { WWW } = require("./harness.cjs");

// The backend names the day of a refused past-day log in English ("Monday").
// __taskmate_error_text puts it in the language of the message.

const TRANSLATIONS = path.join(WWW, "..", "translations");

const window = {};
vm.runInNewContext(
  readFileSync(path.join(WWW, "taskmate-localize.js"), "utf8")
    .replaceAll("import.meta.url", JSON.stringify("http://localhost/taskmate-localize.js?v=test")),
  { window, fetch: async () => ({ ok: false }), document: {}, CustomEvent: class {}, console },
);

/** A hass that fills {placeholders} in the shipped messages, as HA does. */
function hassFor(language, file = language) {
  const { exceptions } = JSON.parse(readFileSync(path.join(TRANSLATIONS, `${file}.json`), "utf8"));
  return {
    language,
    localize: (key, values) => exceptions[key.split(".")[3]].message
      .replace(/\{(\w+)\}/g, (_m, name) => String(values[name])),
  };
}

const refusal = (key, placeholders) => ({
  translation_domain: "taskmate",
  translation_key: key,
  translation_placeholders: placeholders,
  message: "Validation error: sent text",
});
const text = (hass, key, placeholders) => window.__taskmate_error_text(hass, refusal(key, placeholders));
const NOT_DUE = { name: "Dishes", weekday: "Monday" };

test("the day is written in the message's language", () => {
  assert.equal(text(hassFor("fr"), "backdate_not_due", NOT_DUE), "«\u00a0Dishes\u00a0» n’était pas prévue ce lundi-là.");
  assert.equal(text(hassFor("de"), "backdate_not_due", NOT_DUE), "„Dishes“ war am Montag nicht fällig.");
  assert.equal(text(hassFor("da"), "backdate_not_due", NOT_DUE), "»Dishes« skulle ikke laves i mandags.");
  assert.equal(text(hassFor("pt"), "backdate_not_due", NOT_DUE), "“Dishes” não estava prevista nesse dia (segunda-feira).");
  assert.equal(text(hassFor("en"), "backdate_not_due", NOT_DUE), "“Dishes” wasn't due on Monday.");
});

test("every day of the week maps to the right name", () => {
  const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const french = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"];
  const hass = { language: "fr", localize: (_key, values) => `le ${values.weekday}` };
  assert.deepEqual(days.map(weekday => text(hass, "backdate_not_due", { weekday })), french.map(d => `le ${d}`));
});

test("the minimum gap message shows a translated day too", () => {
  const values = { name: "Dishes", days: 3, weekday: "Sunday" };
  assert.match(text(hassFor("fr"), "backdate_min_days_between", values), /faite le dimanche\.$/);
  assert.match(text(hassFor("ru"), "backdate_min_days_between", values), /в другой день \(воскресенье\)\.$/);
});

test("a day that starts the sentence gets a capital, and nothing else does", () => {
  assert.match(text(hassFor("it"), "backdate_holiday", { weekday: "Monday" }), /^Lunedì era vacanza/);
  assert.match(text(hassFor("fr"), "backdate_sick_day", { child: "ada", weekday: "Monday" }), /^ada était malade ce lundi-là/);
});

test("the profile's date format does not change the language of the day", () => {
  const hass = { ...hassFor("fr"), locale: { language: "fr", date_format: "system" } };
  assert.match(text(hass, "backdate_not_due", NOT_DUE), /ce lundi-là\.$/);
});

test("a language Intl can't write keeps the English day", () => {
  for (const language of ["xx", "not a language", "", undefined]) {
    assert.match(text(hassFor(language, "fr"), "backdate_not_due", NOT_DUE), /ce Monday-là\.$/);
  }
});

test("other weekday values and messages without a day are left alone", () => {
  for (const weekday of ["monday", "Someday", "constructor", 1]) {
    assert.match(text(hassFor("fr"), "backdate_not_due", { name: "Dishes", weekday }), new RegExp(`ce ${weekday}-là`));
  }
  assert.equal(text(hassFor("fr"), "backdate_switched_off", { name: "Monday" }),
    hassFor("fr").localize("a.b.c.backdate_switched_off", { name: "Monday" }));
  assert.equal(window.__taskmate_error_text(hassFor("fr"), { message: "Validation error: plain" }), "plain");
});

test("the error is not changed", () => {
  const err = refusal("backdate_not_due", Object.freeze({ ...NOT_DUE }));
  window.__taskmate_error_text(hassFor("fr"), Object.freeze(err));
  assert.deepEqual(err.translation_placeholders, NOT_DUE);
});

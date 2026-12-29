// The points card's custom amount dialog. Its fields are the card's own: they
// were ha-textfield, which Home Assistant removed, so the dialog came up with
// nowhere to type.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

const PointsCard = loadCard("taskmate-points-card.js").get("taskmate-points-card");
const WWW = path.join(__dirname, "../../custom_components/taskmate/www");
const LEO = { id: "leo", name: "Leo", points: 90 };

function dialog(action, { points = "1", reason = "" } = {}) {
  const calls = [];
  const card = new PointsCard();
  card.setConfig({ entity: "sensor.taskmate_overview" });
  card.hass = { states: {}, callService: async (domain, service, data) => calls.push({ service, data }) };
  card._loading = {};
  card._dialog = { child: LEO, action, pointsName: "Stars" };
  const fields = { "#points-input": { value: points }, "#reason-input": { value: reason } };
  card.shadowRoot = { querySelector: (s) => fields[s] || null };
  const notes = [];
  card._showNotification = (text, type) => notes.push([type, text]);
  return { card, calls, notes };
}

for (const action of ["add", "remove"]) {
  test(`${action}: the amount and the reason are plain, labelled inputs`, () => {
    const { markup } = render(dialog(action).card._renderDialog());
    assert.match(markup, /<label for="points-input">[^<]+<\/label>\s*<input\s+id="points-input"\s+type="number"/);
    assert.match(markup, /<label for="reason-input">[^<]+<\/label>\s*<input\s+id="reason-input"\s+type="text"/);
  });

  test(`${action}: sends the amount and the reason typed`, async () => {
    const { card, calls } = dialog(action, { points: "25", reason: "  Helped Mia " });
    await card._confirmAction(LEO, action);
    assert.deepEqual(JSON.parse(JSON.stringify(calls)), [
      { service: `${action}_points`, data: { child_id: "leo", points: 25, reason: "Helped Mia" } },
    ]);
  });
}

test("an empty or out-of-range amount is refused, never turned into 1", async () => {
  for (const points of ["", "0", "-3", "101", "2.5", undefined]) {
    const { card, calls, notes } = dialog("add", { points });
    if (points === undefined) card.shadowRoot = { querySelector: () => ({}) };
    await card._confirmAction(LEO, "add");
    assert.deepEqual(calls, [], `sent for ${points}`);
    assert.deepEqual(notes, [["error", localize("points_card.validation_range")]]);
  }
});

test("no card or panel uses the text field Home Assistant removed", () => {
  const files = fs.readdirSync(WWW, { recursive: true }).filter((f) => f.endsWith(".js") && !f.startsWith("manual"));
  assert.ok(files.length > 30);
  for (const f of files) {
    assert.doesNotMatch(fs.readFileSync(path.join(WWW, f), "utf8"), /<ha-textfield|(get|whenDefined)\("ha-textfield"\)/, f);
  }
});

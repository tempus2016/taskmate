// Real-money ledger in the admin panel (Settings → Allowance).

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard } = require("./harness.cjs");

const TaskMatePanel = loadCard("taskmate-panel.js").get("taskmate-panel");

const LEDGER = {
  currency: "£",
  balances: { kid1: 1250, kid2: 0 },
  entries: [
    { id: "e3", child_id: "kid1", child_name: "Mia", type: "payout", amount: 750, balance: 1250, currency: "£", date: "2026-12-14" },
    { id: "e2", child_id: "kid2", child_name: "Leo", type: "paid", method: "cash", amount: -600, balance: 0, currency: "£", date: "2026-12-10", note: "<b>half term</b>" },
    { id: "e1", child_id: "gone", child_name: "Old name", type: "add", amount: 500, balance: 500, currency: "£", date: "2026-12-07" },
  ],
};

function panel(state = {}) {
  const p = Object.create(TaskMatePanel.prototype);
  p._t = (key, params = {}) => (key === "panel.allowance_money"
    ? `${params.currency}${params.amount}`
    : `${key}${Object.keys(params).length ? "|" + Object.values(params).join(",") : ""}`);
  p._hass = { locale: { language: "en" }, config: { time_zone: "UTC" } };
  p._state = { children: [{ id: "kid1", name: "Mia", points: 40 }, { id: "kid2", name: "Leo", points: 0 }], settings: {}, ...state };
  const calls = [];
  const toasts = [];
  p._callService = async (service, data) => { calls.push({ service, data }); return { ok: true }; };
  p._fetchState = async () => {};
  p._closeDialog = () => { p._dialog = null; };
  p._showToast = (kind, text) => toasts.push([kind, text]);
  p._openDialog = (dialog) => { p._dialog = dialog; };
  return { p, calls, toasts };
}

test("ledger off: the section adds nothing", () => {
  const { p } = panel();
  assert.equal(p._renderMoneyLedger(), "");
});

test("ledger on: an owed tile per child and the entries, newest first", () => {
  const { p } = panel({ money_ledger: LEDGER });
  const html = p._renderMoneyLedger();
  assert.match(html, /tm-stat-value">£12\.50<\/div><div class="tm-stat-label">panel\.money_owed_to\|Mia</);
  assert.match(html, /tm-stat-value">£0\.00<\/div><div class="tm-stat-label">panel\.money_owed_to\|Leo</);
  assert.ok(html.includes('data-act="money-open" data-mode="paid"'));
  assert.ok(html.includes('data-act="money-open" data-mode="adjust"'));
  assert.ok(html.includes("+£7.50"));
  assert.ok(html.includes("\u2212£6.00"));
  assert.ok(html.includes("panel.money_what_payout"));
  assert.ok(html.includes("panel.money_what_paid|panel.money_method_cash"));
  assert.ok(html.includes("panel.money_what_add"));
  // A deleted child keeps the name stored with the entry; notes are escaped.
  assert.ok(html.includes("Old name"));
  assert.ok(html.includes("&lt;b&gt;half term&lt;/b&gt;"));
  assert.ok(html.indexOf("+£7.50") < html.indexOf("\u2212£6.00"));
});

test("a long note wraps in its own cell instead of widening the table", () => {
  const { p } = panel({ money_ledger: LEDGER });
  const html = p._renderMoneyLedger();
  assert.match(html, /<td class="tm-cell-wrap tm-cell-note">panel\.money_what_paid[^<]*<div class="tm-meta">&lt;b&gt;half term/);
  const css = require("node:fs").readFileSync(require("node:path").join(__dirname, "../../custom_components/taskmate/www/taskmate-panel.js"), "utf8");
  assert.match(css, /\.tm-table td\.tm-cell-note \{[^}]*max-width: 40ch/);
});

test("ledger on with nothing recorded says so", () => {
  const { p } = panel({ money_ledger: { currency: "", balances: {}, entries: [] } });
  const html = p._renderMoneyLedger();
  assert.ok(html.includes("panel.money_empty"));
  assert.ok(!html.includes("<table"));
});

test("amounts are read as text, with a comma or a point", () => {
  const { p } = panel();
  assert.equal(p._moneyAmountText("7.50"), "7.50");
  assert.equal(p._moneyAmountText(" 7,5 "), "7.5");
  assert.equal(p._moneyAmountText("12"), "12");
  for (const bad of ["", "0", "0.00", "-5", "1.234", "abc", "1e3", "12345678", null]) {
    assert.equal(p._moneyAmountText(bad), "", String(bad));
  }
});

test("Record payment sends the amount as typed, the method, the date and the note", async () => {
  const { p, calls, toasts } = panel({ money_ledger: LEDGER });
  p._openMoneyDialog("paid");
  assert.equal(p._dialog.kind, "money");
  assert.match(p._dialog.data.date, /^\d{4}-\d{2}-\d{2}$/);
  Object.assign(p._dialog.data, { child_id: "kid1", amount: "6,00", method: "bank", date: "2026-12-10", note: " thanks " });
  await p._saveMoneyDialog();
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [{
    service: "record_money_entry",
    data: { child_id: "kid1", type: "paid", amount: "6.00", method: "bank", date: "2026-12-10", note: "thanks" },
  }]);
  assert.deepEqual(toasts, [["ok", "panel.money_saved"]]);
});

test("an adjustment sends add or subtract and no method", async () => {
  const { p, calls } = panel({ money_ledger: LEDGER });
  p._openMoneyDialog("adjust");
  Object.assign(p._dialog.data, { child_id: "kid2", type: "subtract", amount: "1.05", date: "" });
  await p._saveMoneyDialog();
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [{
    service: "record_money_entry", data: { child_id: "kid2", type: "subtract", amount: "1.05" },
  }]);
});

test("no child or a bad amount is stopped before any call", async () => {
  const { p, calls, toasts } = panel({ money_ledger: LEDGER });
  p._openMoneyDialog("paid");
  Object.assign(p._dialog.data, { child_id: "", amount: "5" });
  await p._saveMoneyDialog();
  Object.assign(p._dialog.data, { child_id: "kid1", amount: "1.999" });
  await p._saveMoneyDialog();
  assert.deepEqual(calls, []);
  assert.deepEqual(toasts, [["err", "panel.payout_pick_child"], ["err", "panel.money_err_amount"]]);
});

test("the export form offers the ledger only while it is on", () => {
  const off = panel().p._renderExportData();
  assert.ok(!off.includes('value="ledger"'));
  const on = panel({ money_ledger: LEDGER }).p._renderExportData();
  assert.ok(on.includes('<option value="ledger"'));
  assert.ok(on.includes("panel.export_kind_ledger"));
});

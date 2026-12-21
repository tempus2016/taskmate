# Allowance

Allowance turns saved-up points into a real-money pocket-money payout. When a child cashes in their points, you record the payout: TaskMate deducts the points and writes a cash entry — in your currency — into a payout ledger you can review later. It is **parent-controlled** and uses a **fixed conversion rate** (no variable or "smart" pricing): a point is always worth the same amount.

![The Children tab](images/panel-children.png)

Allowance is **opt-in** and configured in the **TaskMate** panel → **Settings**, in the **Allowance** section of the Admin Panel.

---

## Settings

| Setting | Key | Default | Description |
|---------|-----|---------|-------------|
| **Enable allowance payouts** | `allowance_enabled` | `off` | Master toggle. While off, the payout service is rejected |
| **Points per unit** | `allowance_rate` | `10` | How many points equal one unit of currency. With `10`, 50 points pays out 5 units (e.g. £5.00) |
| **Currency symbol** | `allowance_currency` | *(blank)* | A short symbol shown against the cash amount, e.g. `£` or `$` (up to 8 characters) |
| **Keep a real-money ledger** | `money_ledger_enabled` | `off` | Keeps count of money still owed to each child. See [Real-money ledger](#real-money-ledger) |

The rate is a whole number from 1 to 100,000. Leave the toggle off and no payouts can be recorded.

---

## Setting it up

1. Open the **Admin Panel** and scroll to the **Allowance** section
2. Switch **Enable allowance payouts** on
3. Set **Points per unit** — the conversion rate. For example, `10` means every 10 points is worth one unit of your currency
4. Type a **Currency symbol** such as `£` or `$`

The rate is fixed: 50 points is always the same payout. TaskMate never adjusts the conversion based on demand, timing, or balance.

---

## Recording a payout

### From the admin panel

The quickest way: hand the money over, then record it in the **TaskMate** panel.

1. Open a child's drawer (tap their name in the child chips at the top of the panel) and press **Pay out**, or press **Record a payout** in **Settings** → **Allowance**
2. Pick the child if asked. **Points to pay out** starts at their whole balance — lower it for a part payout
3. Check the cash line underneath (for example `50 points = £5`) and press **Record payout**

The buttons only appear once **Enable allowance payouts** is switched on and saved.

### From an automation or a dashboard button

When a child wants to cash in points — say a weekly Friday pocket-money — record the payout from an automation or a dashboard button using the `record_allowance_payout` service.

```yaml
# Pay out 50 points as allowance for one child
service: taskmate.record_allowance_payout
data:
  child_id: <child id>
  points: 50
```

| Parameter | Required | Description |
|-----------|----------|-------------|
| `child_id` | ✅ | ID of the child being paid |
| `points` | ✅ | Points to convert to cash and deduct (1–100,000) |

What happens when it runs:

- The points are **deducted** from the child's balance (logged as `Allowance payout`)
- A cash amount of `points ÷ rate` (rounded to 2 decimal places) is recorded in the configured currency. With a rate of `10`, paying out `50` points records a payout of `5.00`
- A ledger entry is stored capturing the child, the points, the cash amount, the currency, and the date
- A `taskmate_allowance_paid` event is fired — handy for triggering a notification or logging the cash you handed over

The service is **admin-gated** and recorded in the [Admin Audit Log](Admin-Audit-Log.md). It is rejected if allowance is disabled, the child is unknown, `points` is below 1, or `points` is more than the child's balance.

### Paying out the whole balance from a button

A dashboard button's `tap_action` does **not** render templates: a `points:` template there reaches TaskMate as text and fails with `expected int at 'points'`. Put the template in a script, which does render it, and point the button at the script:

```yaml
script:
  emily_allowance_payout:
    alias: Emily allowance payout
    sequence:
      - condition: template
        value_template: "{{ states('sensor.taskmate_emily_points') | int(0) > 0 }}"
      - action: taskmate.record_allowance_payout
        data:
          child_id: <child id>
          points: "{{ states('sensor.taskmate_emily_points') | int(0) }}"
```

```yaml
type: button
entity: sensor.taskmate_emily_points
tap_action:
  action: perform-action
  perform_action: script.emily_allowance_payout
```

Your points sensor's entity id may carry an area prefix (for example `sensor.office_taskmate_emily_points`) — use the id shown in Home Assistant.

### A weekly payout

To pay out a fixed allowance every Friday, trigger the service on a schedule:

```yaml
alias: Friday allowance
triggers:
  - trigger: time
    at: "17:00:00"
    # add a weekday condition for Fridays
actions:
  - service: taskmate.record_allowance_payout
    data:
      child_id: <child id>
      points: 50
```

---

## The payout ledger

Every recorded payout is appended to a ledger stored as `allowance_payouts` (capped at the most recent 500 entries). The **Allowance** section of the Admin Panel lists the most recent payouts — child, cash amount, and date — so you have a running record of what has been paid out. There is no separate ledger sensor; the history is surfaced in the panel. This list is a record of payouts only. To keep count of money still to hand over, switch on the [real-money ledger](#real-money-ledger) below.

---

## Real-money ledger

A payout turns points into money, but the money is not always handed over that minute. The real-money ledger keeps count of what you still owe each child, and what you have given them.

It is **off by default**. Switch on **Keep a real-money ledger** in the **Allowance** section of **Settings** and save.

- **Each payout adds to "owed".** Record a payout when the points are cashed in, and its cash amount goes onto what that child is owed. You no longer need to hand the money over first.
- **Record payment** takes it down when you hand the money over. Give the amount, the date, how it was paid (cash, bank transfer or other) and a note if you want one.
- **Adjust what is owed** adds or takes off an amount by hand, for putting a mistake right or for money that did not come from a payout.

Entries are never edited or deleted. To correct one, add another entry that puts it right, so the list always shows what happened.

**Money only.** Nothing in the ledger changes points. Only a payout moves points, exactly as it did before.

**It counts from when you switch it on.** Payouts recorded before that, or while the ledger is off, are not counted, so nobody suddenly owes for old payouts. Switching the ledger off hides it; what was owed is kept and carries on if you switch it on again.

A child can be owed less than nothing. If you hand over more than is owed, the figure goes below zero, which means they have been paid ahead.

Amounts use the **Currency symbol** from the settings above, always with two decimal places.

### Who can do and see what

| | Who |
|---|---|
| Record a payment or an adjustment | Home Assistant **admins** only (and automations) |
| See the ledger in the panel | Home Assistant admins only |
| See the **Owed** line on the [Parent Dashboard card](Dashboard-Cards.md) | Admins and TaskMate parents. Hide it on a card with `show_money_owed: false` |
| Read the `money_owed` sensor attribute | Anyone signed in to Home Assistant, like all TaskMate sensor data |

Children's cards never show it.

### From an automation

```yaml
# Mia was given £5 in cash
action: taskmate.record_money_entry
data:
  child_id: <child id>
  type: paid
  amount: "5.00"
  method: cash
  note: Saturday pocket money
```

`type` is `paid`, `add` (owe more) or `subtract` (owe less). See [Services](Services.md).

### A reminder when money is owed

While the ledger is on, each child's points sensor carries `money_owed` (a number, for example `12.5`) and `money_currency`:

```yaml
alias: Pocket money reminder
triggers:
  - trigger: time
    at: "18:00:00"
conditions:
  - condition: template
    value_template: "{{ state_attr('sensor.taskmate_mia_points', 'money_owed') | float(0) > 0 }}"
actions:
  - action: notify.notify
    data:
      message: "Mia is owed {{ state_attr('sensor.taskmate_mia_points', 'money_currency') }}{{ '%.2f' | format(state_attr('sensor.taskmate_mia_points', 'money_owed') | float(0)) }}"
```

The ledger keeps its newest 1,000 entries; what is owed stays right however many there have been. Download it as a spreadsheet file with [CSV Export](CSV-Export.md).

---

## Related

- [Points Economy](Points-Economy.md) — interest, decay, and the negative-balance policy
- [Rewards](Rewards.md) — spending points on in-app rewards instead of cash
- [Admin Audit Log](Admin-Audit-Log.md) — who recorded which payout
- [Services](Services.md) — full service-call reference

# Points Loans

A child wants a reward and is a few points short. With points loans they can ask to borrow the difference. You say yes or no. If you say yes, the points go on their balance, and a share of every chore they do from then on pays the loan back.

A loan never changes what a reward costs. The child still claims the reward the usual way, at its usual price.

Points loans are **off** until you switch them on.

---

## Setting It Up

**TaskMate panel → Settings → History & streaks**, with the other points settings, just below Savings Interest:

| Setting | Key | Default | Description |
|---------|-----|---------|-------------|
| **Points loans** | `loans_enabled` | off | Master switch |
| **Largest loan** | `loan_max` | `50` | The most a child can ask to borrow, 1–100000 |
| **Repayment share %** | `loan_repay_percent` | `50` | How much of each chore's points goes to the loan, 1–100 |

There is no interest. A child pays back exactly what they borrowed.

---

## How It Works

1. **The child asks.** On the [Rewards card](Rewards.md), a reward the child cannot afford shows **Borrow 60**. Tapping it asks "Ask to borrow 60 stars? 50% of every chore's points pays it back." and then sends the request.
2. **You answer.** The request appears in the [Approvals card](Approvals-Card.md) under **Loan requests**, with a tick and a cross. It counts in the pending-approvals number.
3. **The points arrive.** When you approve, the borrowed points are added to the child's balance and the Rewards card shows **Loan: 60 stars · owes 60**.
4. **The child claims the reward** like any other. It still needs your approval if rewards normally do.
5. **Chores pay it back.** Each time a chore is approved, the loan's share comes off the points it paid. A 10-point chore at 50% gives the child 5 and pays back 5. The card shows "Last chore: +10, 5 kept, 5 paid back".
6. **It clears.** The last repayment takes only what is left. After that, chores pay in full again.

The parents' [Points card](Dashboard-Cards.md) shows **Owes 35** under the child's balance until the loan is cleared.

---

## The Rules

- **The amount is worked out for the child.** It is always the reward's price minus what the child can spend right now. Points already held by a reward claim that is waiting for approval do not count as spendable.
- **One loan at a time.** A child who has asked, or who still owes points, cannot ask again.
- **Not more than the largest loan.** If the reward is further away than that, there is no Borrow button.
- **Children only.** [Adult profiles](Adult-Profiles.md) cannot borrow.
- **Not for savings jars or jackpots.** Those are paid for from their own pool, not from the balance. See [Pool Mode](Pool-Mode-(Savings-Jars).md).
- **The balance and the debt are separate.** What the child owes is its own number. The loan itself never takes the balance below zero: a repayment only takes points that are there.
- **Borrowed points are not earned points.** A loan does not move the child's level, career score, streak, leaderboard place, weekly progress or the family goal. A chore still counts in full as earned, even when part of it went to the loan.
- **Only chores pay it back.** Bonuses, the weekend and streak bonuses' own lines, savings interest, gifts and manual adjustments are left alone. Bonus sub-tasks and timed tasks count as chores.
- **Penalties never reduce a loan.** A penalty comes off the balance as always. What is owed stays the same.
- **No gifting while in debt.** A child who still owes points cannot [gift points](Gifting-Points.md) to a sibling, or buy a sibling a reward. They can still receive a gift.
- **The share can change.** If you change the repayment share, the next chore uses the new share.

---

## Saying No, and Letting It Go

- **Decline** a request with the cross in the Approvals card. Nothing changes hands and the child can ask again.
- **Forgive** an open loan from the Points card: tap **Forgive**, then tap again to confirm. What is still owed is written off. The child keeps their balance. The history shows **Loan forgiven (35)**.

To end a loan early, forgive it. To take the borrowed points back as well, forgive it and then remove the points by hand.

---

## When a Chore Is Taken Back

If a chore that paid part of a loan stops counting (the child [undoes](Child-Undo-Window.md) it, you reject it, or you undo the approval), its repayment is handed back and the same amount goes back on the loan. The child ends up exactly where they were before the chore.

- If that chore's repayment had just cleared the loan, the loan opens again for that amount.
- If you have forgiven the loan since, it stays forgiven.
- If that loan was paid off and the child has asked for a new one since, the repayment stays paid: only the chore's own points come off. If the new loan is already open, the repayment is handed back and the amount goes on the new loan instead.
- A child can undo a chore as long as they still have the part of its points they kept.

The history shows **Loan repayment returned: Tidy room**.

---

## In the History

Every loan step is its own line in the activity feed:

| Line | Points |
|------|--------|
| **Loan: Cinema trip** | +60 |
| **Loan repayment: Tidy room** | −5 |
| **Loan repayment returned: Tidy room** | +5 |
| **Loan forgiven (35)** | 0 |

Loan lines cannot be undone on their own from the panel or the Activity card. Forgive the loan, or undo the chore, instead.

---

## Good to Know

- **Switching loans off freezes them.** Nothing is repaid and nothing is shown while the setting is off. Switch it back on and an open loan carries on from where it stopped.
- **Deleting a child deletes their loan.**
- **[Savings interest](Points-Economy.md) and [points decay](Points-Economy.md)** work on the balance, borrowed points included. Neither changes what is owed.
- **[Points expiry](Points-Expiry.md):** borrowed points start their clock on the day you approve the loan.
- **[Allowance](Allowance.md):** a payout takes points off the balance and does not touch what is owed. Whether to pay out while a child owes points is up to you.

---

## Services

All four are in [Services](Services.md#points-loans).

| Service | Who | What it does |
|---------|-----|--------------|
| `taskmate.request_loan` | The child, or a parent | Ask to borrow what a reward is short by |
| `taskmate.approve_loan` | Parent | Say yes: credit the points and open the loan |
| `taskmate.decline_loan` | Parent | Say no |
| `taskmate.forgive_loan` | Parent | Write off what is still owed |

---

## For Automations and Dashboards

Events, each with `child_id`, `child_name`, `amount`, `owed`, `reward_id` and `timestamp`:

| Event | When |
|-------|------|
| `taskmate_loan_requested` | A child asks (also carries `reward_name`). Use it to send yourself a notification |
| `taskmate_loan_approved` | You approve |
| `taskmate_loan_declined` | You decline |
| `taskmate_loan_repaid` | The last repayment clears the loan |
| `taskmate_loan_forgiven` | You forgive it (also carries `forgiven`) |

Sensor attributes, all absent while loans are off:

- Each child in `sensor.taskmate_overview` → `children` carries `loan` while they have asked for one or owe points: `status` (`pending` or `open`), `amount`, `reward_id`, `reward_name`, and on an open loan `owed`, plus `last_points` / `last_repaid` after a repayment.
- `sensor.taskmate_rewards` carries `loans` (`max`, `share`).
- `sensor.taskmate_pending_approvals` carries `loan_requests` and `pending_loan_requests` while a request is waiting.

Example: tell a parent when a child asks.

```yaml
automation:
  - alias: "Loan request"
    triggers:
      - trigger: event
        event_type: taskmate_loan_requested
    actions:
      - action: notify.mobile_app_parent_phone
        data:
          message: >-
            {{ trigger.event.data.child_name }} asks to borrow
            {{ trigger.event.data.amount }} for {{ trigger.event.data.reward_name }}.
```

---

## Related

- [Rewards](Rewards.md)
- [Approvals Card](Approvals-Card.md)
- [Points Economy](Points-Economy.md)
- [Gifting Points](Gifting-Points.md)

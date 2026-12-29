# Mandatory Chores

Mandatory chores are chores a child is expected to do — not optional, not just "nice to have". When a mandatory chore isn't completed in time, TaskMate doesn't silently take points away. Instead it raises a **review item** for the parent, who decides what happens next.

Mandatory is set **per chore** — there is no global on/off switch.

## Marking a chore mandatory

Open the chore editor (**Admin Panel → Chores → Edit chore**). Turn on the **"Mandatory chore"** toggle. A **"Penalty points if missed"** number field appears below it — set the points a parent can choose to deduct if the chore is missed. Leave it at `0` for no penalty option.

![Mandatory chore toggle and penalty field in the chore editor](images/admin-chore-editor.png)

In YAML / storage this is two chore fields:

| Field | Type | Description |
| --- | --- | --- |
| `mandatory` | bool | Whether the chore is mandatory |
| `mandatory_penalty_points` | int | Points a parent may deduct if missed (`0` = no penalty option) |

## How a miss is detected

If a mandatory chore isn't completed by the time its time-of-day period and its [claim allowance](Chores.md#claim-allowance) have both passed, TaskMate records a per-child **miss** and raises a review item for the parent. **Points are never auto-deducted** — the parent always chooses what to do.

Detection runs at the end of each period. A midnight pass handles **Anytime** chores (which have no period boundary during the day), and a catch-up scan runs after Home Assistant restarts — so a restart across a period boundary won't cause a miss to be skipped. A chore with a [weekly target](Weekly-Targets.md) is the exception: it's checked once a week, at the end of Sunday, against that week's count.

A chore with a claim allowance is checked once the allowance runs out (within about 5 minutes), not at the period end. If the allowance runs past midnight, the midnight pass checks it. Completing the chore within the allowance clears a miss that was already recorded for that day.

A [first-come](Chore-Scheduling.md#first-come-first-served) chore is owed by the group, not by each child: one completion by anyone in the group (or a parent's "done for everyone") covers the whole group, so nobody is recorded as missing it. If nobody does it, each child in the group gets a miss.

A chore that is hidden by its [visibility entity](Dynamic-Chore-Visibility.md) or weather setting is never recorded as missed while it's hidden, because it isn't on the child's list *(v7.5.0)*.

The same goes for a child who is away *(v7.6.0)*: on a family vacation, while the vacation calendar has an event, on a sick day, on a scheduled [away day](Home-and-Away.md), or while their own availability sensor says they're away with **Pause streak while away** turned on. Their chores are hidden then, so nothing is recorded as missed.

See [Chore Scheduling](Chore-Scheduling.md) for how time-of-day periods work.

## Escalating a miss

An open miss can also step up its reminders over time so it doesn't sit unnoticed until you review it. The [Reminder Escalation](Reminder-Escalation.md) ladder nudges the child first, reminds them again after a configurable delay, and finally alerts a parent if the chore is still not done. The escalation notifications are off by default — see [Reminder Escalation](Reminder-Escalation.md) to enable and tune them.

## Reviewing a miss

The review item appears on the [Approvals Card](Approvals-Card.md) under a section titled **"Mandatory — needs review"**, at the top of the card.

![Mandatory review section on the Approvals card](images/approvals-mandatory.png)

**Settings → Parents → Review missed chores in** can move the review to the admin panel's **Today** page instead, or show it in both places. Resolving a miss in one place clears it in the other. The same setting covers missed [choice sets](Choice-Sets.md).

Each miss offers three parent actions, and the Approvals card can dismiss them all at once, each backed by a [service](Services.md):

| Action | Service | Effect |
| --- | --- | --- |
| **Apply Penalty** | `taskmate.apply_mandatory_penalty` | Deducts the configured penalty points and clears the review item. The Apply-penalty button only appears when the chore's penalty points are greater than 0. |
| **Postpone** | `taskmate.postpone_mandatory_chore` | Gives the chore the next period today. With no period left, puts it on the child's list for the next day, even when it isn't normally scheduled then. Repeatable, and applies no penalty. A [set time](Set-Times.md) has already closed, so postponing one just clears it with no penalty. |
| **Dismiss** | `taskmate.dismiss_mandatory_chore` | Clears the review item with no penalty. |
| **Dismiss all** | `taskmate.dismiss_all_mandatory_chores` | Clears every review item with no penalty. On the [Approvals card](Approvals-Card.md), when there are two or more. |

When **Postpone** moves a chore to another day, it adds a one-day copy of the chore to that child's list:

- A miss from today goes on tomorrow's list. A miss from an earlier day goes on today's list if the chore's period is still open, and on tomorrow's if it isn't.
- The copy is mandatory too, with the same points and penalty. If it is missed as well, you can postpone it again.
- No copy is added when the chore is already on the child's list that day, so a daily chore never appears twice. Two misses of the same chore postponed to the same day share one copy.
- A term-time or holidays-only chore still goes on the list, whether or not that day is in term.
- The chore's regular schedule doesn't change.
- A postponed [first-come](Chore-Scheduling.md#first-come-first-served) chore is still one shared job: the children you postpone it for get one copy between them.

Once you've applied a penalty to a miss, dismissed it, or postponed a set time, that miss is never raised again — not on the next check, and not after Home Assistant restarts *(v7.6.0)*. Before v7.6.0 a set-time miss came back within five minutes.

`dismiss_all_mandatory_chores` takes an optional `miss_ids` list; leave it out to dismiss everything. The other services take a single parameter:

| Parameter | Type | Description |
| --- | --- | --- |
| `miss_id` | string | The ID of the mandatory-miss review item |

The penalty deducted by **Apply Penalty** is fixed — see [Penalties](Penalties.md) for how penalties show up in the activity log.

## On the child card

A mandatory chore is shown distinctly on the child card so kids can see at a glance what's non-negotiable: a red left stripe, a light-red tint, and a **"⚠ Mandatory"** badge.

![Mandatory chore on the child card](images/child-card-mandatory.png)

## Sensor exposure

`sensor.taskmate_pending_approvals` carries the open misses:

| Attribute | Type | Description |
| --- | --- | --- |
| `mandatory_misses` | list | Open mandatory-miss review items |
| `pending_mandatory_misses` | int | Count of open misses |

Each entry in `mandatory_misses` has these fields:

| Field | Description |
| --- | --- |
| `id` | Miss ID — pass this as `miss_id` to the services above |
| `chore_id` | ID of the missed chore |
| `child_id` | ID of the child who missed it |
| `chore_name` | Display name of the chore |
| `child_name` | Display name of the child |
| `due_date` | ISO date the chore was missed |
| `period_id` | The time period that closed (`anytime` for all-day chores) |
| `penalty_points` | Points snapshotted at creation (so later chore edits don't change an open miss) |
| `postpone_count` | How many times the miss has been postponed |
| `created_at` | When the miss was raised |

## Related

- [Penalties](Penalties.md) — fixed, named point deductions
- [Reminder Escalation](Reminder-Escalation.md) — nudge → reminder → parent-alert ladder for overdue misses
- [Approvals Card](Approvals-Card.md) — where misses are reviewed
- [Chores](Chores.md) — the chore editor and chore fields
- [Chore Scheduling](Chore-Scheduling.md) — time-of-day periods and recurrence
- [Services](Services.md) — `apply_mandatory_penalty`, `postpone_mandatory_chore`, `dismiss_mandatory_chore`

# Early-Bird Bonus

Extra points for finishing a chore before a set time of day. "Make your bed before 08:00 and get 3 more." The chore's own points stay the same whenever it is done; the bonus is a separate extra for doing it early.

---

## Setting It Up

**TaskMate panel → Chores → edit a chore → Basics**, next to the points:

| Field | Default | Description |
|-------|---------|-------------|
| **Early-bird bonus: done before** | empty | A time of day (`HH:MM`). Empty = no bonus |
| **Early-bird bonus points** | `0` | The fixed bonus, 0–1000. `0` = no bonus |

Both must be set for the bonus to be on. It is off on every chore until you set it.

The fields are not shown for a [timed task](Timed-Tasks.md) or a chore with [set times](Set-Times.md), and the bonus does not apply to them. A timed task pays by the minute and each set time already has its own window.

---

## The Rules

- **The time is Home Assistant's local time**, not the phone's or the tablet's.
- **Before means before.** With `08:00`, a chore marked done at 07:59 earns the bonus and one marked done at 08:00 does not.
- **What counts is when the child marks it done**, not when you approve it. A chore ticked at 07:40 and approved after school still earns the bonus. A chore ticked at 09:00 never does, whenever it is approved.
- **Paid on approval, as its own line.** The child's history shows **Early-bird bonus: Make your bed** beside the chore's own points. A chore that needs no approval pays both at once.
- **A fixed amount.** The streak, weekend, birthday, difficulty, quality-rating and [boost](Boost-Windows.md) multipliers apply to the chore's points, not to the bonus. If you set the chore's points yourself when approving, the bonus is still paid beside them.
- **Once a day.** On a chore that can be done several times a day, only the first early completion earns it.
- **The amount is fixed when the chore is ticked.** Changing the bonus afterwards does not change what a waiting completion pays.

It is not earned by:

- a job you [log afterwards for an earlier day](Logging-Past-Jobs.md),
- a chore the child [won at auction](Chore-Auctions.md) (that pays exactly the bid),
- a redo after a [surprise inspection](Surprise-Inspections.md) sent it back,
- a chore a parent marks as done for the whole family from the panel.

---

## What the Child Sees

While the bonus can still be had, the chore carries a tag on the **child card** and the **kiosk**:

> 🐦 +3 before 08:00

In the last hour the tag also counts down: **🐦 +3 before 08:00 · 42 min left**. When the time passes, the tag goes. It also goes once the child has ticked the chore.

The **chore board** shows a small **🐦 +3** next to the chore's name, with the full words in its tooltip.

Times follow your Home Assistant time format (12 or 24 hour).

---

## When It's Taken Back

The bonus belongs to its completion. If that completion stops counting, the bonus goes with it:

- the child [undoes](Child-Undo-Window.md) the chore,
- you reject it after it was approved,
- you undo the approval. The completion goes back to waiting, and approving it again pays the bonus again.

It shows in the history as **Early-bird bonus taken back: Make your bed**. A child can only undo a chore while they still have the points to give back, bonus included.

The bonus line can't be undone on its own from the panel or the activity card. Undo or reject the chore instead.

---

## Early-Bird Bonus or Due Time?

A chore also has an older **Due time** with an **Early bonus** and **Late penalty** (under **When**, see [Chores](Chores.md#early-bonus--late-penalty)). They are separate and can be used together.

| | Early-bird bonus | Due time + early bonus |
|---|---|---|
| Shown to the child | A tag until the time passes | Not shown |
| How it is paid | Its own line in the history | Folded into the chore's points |
| Multipliers | Never multiplied | Multiplied with the chore's points |
| Can take points away | No | Yes, with a late penalty |
| At the set time exactly | Too late | Still early |

---

## For Automations and Dashboards

Each chore in `sensor.taskmate_chores` carries `early_bird_time` and `early_bird_points`, only when the bonus is on. See [Sensor Reference](Sensor-Reference.md).

The fields are set in the panel. They are not on the `taskmate.add_chore` or `taskmate.update_chore` services.

# Combo Chain

A bonus for getting through several chores close together. "Do three chores inside half an hour and get 5 more." A counter on the child card and the kiosk shows the chain building, so the child can see that one more chore soon is worth something.

It is one setting for the whole family and it is **off until you switch it on**.

---

## Setting It Up

**TaskMate panel → Settings → Bonuses**:

| Setting | Default | Range | Description |
|---------|---------|-------|-------------|
| **Combo chain** | off | on / off | Switches the whole thing on |
| **Chores** | `3` | 2–10 | How many chores make a chain |
| **Within (minutes)** | `30` | 1–240 | How long the child has, counted from the first chore of the chain |
| **Bonus** | `5` | 1–1000 | The fixed bonus for a finished chain |
| **Most per day** | `2` | 1–20 | The most bonuses one child can earn in a day |

---

## The Rules

- **The first chore starts the chain and the clock.** With the defaults, a chore ticked at 16:00 starts a chain that has until 16:30.
- **Each different chore ticked before the clock runs out adds a link.** The clock does not start again with each chore.
- **The chore that makes the chain long enough finishes it.** That earns the bonus, once. The next chore starts a new chain with a new clock.
- **If the clock runs out first, the chain is gone.** The next chore starts a new one.
- **Each chore counts once in a chain.** A chore that can be done several times a day fills one link, not the whole chain. Doing it again neither adds a link nor breaks the chain.
- **What counts is when the child marks a chore done**, not when you approve it.
- **Paid when the last chore in the chain is approved, as its own line.** The history shows **Combo bonus: 3 in a row**. Chores that need no approval count as approved at once, so a chain of those pays the moment it is finished. If some chores in the chain wait for approval, the bonus waits with them and is paid when the last one is approved, in whatever order you approve them.
- **A fixed amount.** The streak, weekend, birthday, difficulty, quality-rating and [boost](Boost-Windows.md) multipliers apply to a chore's own points, never to the combo bonus. It does not change what any chore pays, and it sits beside an [early-bird bonus](Early-Bird-Bonus.md), a speed bonus on a [timed task](Timed-Tasks.md) or a streak milestone without touching them.
- **A daily limit.** Once a child has finished the day's number of chains, no new chain starts and the counter is not shown until tomorrow. The day is Home Assistant's local day and rolls over at midnight. A chain that runs across midnight counts on the day it is finished.
- **The amount is fixed when the chain is finished.** Changing the settings, or switching the feature off, does not change what a chain already finished pays.
- **Each child has their own chain.**

### What counts as a link

| | Counts? |
|---|---|
| A chore the child marks done on their card, the kiosk, a button entity or an NFC tag | Yes |
| A chore that needs no approval | Yes, and it counts as approved at once |
| The child's share of a [teamwork chore](Teamwork-Chores.md) | Yes, for each child in the team |
| A chore with [set times](Set-Times.md) | Yes, once per chain, whichever time was ticked |
| The same chore a second time in the same chain | No |
| A [bonus sub-task](Bonus-Subtasks.md) or a step of a [multipart chore](Multipart-Chores.md) | No. Only the finished chore counts |
| A chore a parent ticks on the child's behalf | No. It does not break the chain either |
| **Parent did it** from the panel, for one child or for everyone | No |
| A job you [log afterwards for an earlier day](Logging-Past-Jobs.md) | No |
| A redo after a [surprise inspection](Surprise-Inspections.md) sent it back | No |

---

## What the Child Sees

While a chain is running, the **child card** and the child's screen on the **kiosk** show a strip above the chores:

> **Combo: 2 of 3 🔥**
> One more in 18 min for +5

with a row of numbered circles, lit for the chores already in the chain.

The minutes count down on their own. When the clock runs out, the strip goes. It also goes when the chain is finished, and it is not shown at all once the day's limit is reached or while the feature is off.

Nothing in the strip moves or flashes, so it is safe on old tablets.

---

## When It's Taken Back

The bonus belongs to the whole chain. If any chore in a paid chain stops counting, the bonus goes back, once:

- the child [undoes](Child-Undo-Window.md) one of the chores,
- you reject one of them after it was approved,
- you undo the approval of one of them. When every chore in the chain is approved again, the bonus is paid again.

It shows in the history as **Combo bonus taken back (3 in a row)**. A child can only undo a chore while they still have the points to give back, the combo bonus included.

A chain that has lost a chore is one short. If its clock is still running, the child can finish it again with another chore. If not, it is over and does not count towards the daily limit.

If you reject a chore that was still waiting for approval, the chain never pays: there was never a full chain of approved chores.

The bonus line can't be undone on its own from the panel or the activity card. Undo or reject one of the chores instead.

---

## For Automations and Dashboards

While at least one child has a chain running, `sensor.taskmate_overview` carries a `combo_chains` attribute, keyed by child id:

```yaml
combo_chains:
  a1b2c3d4:
    count: 2        # chores in the chain so far
    length: 3       # chores needed
    bonus: 5
    ends_at: "2026-12-21T16:30:00+00:00"
```

The attribute is absent while the feature is off and when no chain is running. A child with no chain has no entry. See [Sensor Reference](Sensor-Reference.md).

The settings are in the panel. There is no service for them.

---

## Related

- [Bonus Points](Bonus-Points.md) for the weekend multiplier, streak milestones and the perfect week
- [Early-Bird Bonus](Early-Bird-Bonus.md) for a bonus tied to a time of day
- [Boost Windows](Boost-Windows.md) for a time-limited multiplier

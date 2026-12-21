# Home and Away

For a child who lives in two homes. You set a repeating pattern of the days they are here and the days they are away. On an away day their chores are hidden, nothing is marked missed, no mandatory chore is owed and their streak is held. Rotating and first-come chores skip them, so a brother or sister gets the turn instead.

It is off for every child until you set a schedule for them.

---

## Setting the Schedule

**TaskMate panel → Children**: each child's card has a **Home and away** button. It opens the schedule for that child.

1. Turn on **Use a home and away schedule**.
2. Pick the **Weeks in the pattern**: 1 to 4. A week-on, week-off arrangement is 2 weeks; "every other weekend" is also 2.
3. Pick the date **Week 1 starts**. It moves to the Monday of that week, so each week of the pattern runs Monday to Sunday. The pattern does nothing before this date.
4. Tap each day to switch it between **Here** (a house) and **Away** (a suitcase). Every day starts as Here.
5. **Save**.

The pattern then repeats for as long as it is switched on. The button on the child's card is outlined while a schedule is on, and the card shows an **Away** pill on an away day.

The day buttons work with a keyboard too: Tab to a day, then Enter or Space to switch it. Each one says its day, week and state to a screen reader, and here and away differ by icon as well as colour.

Days follow Home Assistant's own time zone, and a day runs from midnight to midnight.

### One-off swaps

Plans change. Under **One-off swaps**, pick a date and tap **Add swap**. That one day flips: an away day becomes a day here, or a day here becomes an away day. The pattern itself is not touched. Tap the × beside a swap to remove it.

A swap can be set for any day from a week ago to a year ahead. Up to 60 are kept per child, and swaps older than 120 days are dropped on the next save.

### Switching it off

Turn the switch off and save. The pattern is kept, so it is there if you turn it back on. While it is off nothing in this page applies.

---

## What an Away Day Does

For that child, on that day:

| | |
|---|---|
| **Chores** | Hidden. Their card says **Away today** and the day they are back, for example "Back on Friday" |
| **Missed chores** | Nothing is recorded as missed |
| **Mandatory chores** | Nothing is owed, so no missed-mandatory review item and no penalty. See [Mandatory Chores](Mandatory-Chores.md) |
| **Streak** | Held. The day never counts as missed, and the streak carries on when they are back. [Per-chore streaks](Per-Chore-Streaks.md) are kept the same way |
| **Rotating chores** | The turn goes to the next child in the rotation who is home. If everyone in the rotation is away, nobody gets it that day |
| **First-come chores** | The child is left out of the pool for the day |
| **Perfect week** | Away days are not required. A week counts as perfect when every day at home was kept. A week spent entirely away earns no bonus |
| **Week progress** | The points the child can earn this week leave the away days out |
| **Reminders** | None are sent for chores that are hidden |
| **Virtual pet** | Doesn't get sleepy (see [Virtual Pets](Virtual-Pets.md#moods)) |
| **Calendar** | The child's TaskMate [calendar](Calendar.md) shows the days as **Away** |
| **Logging past jobs** | A job can't be [logged for that day](Logging-Past-Jobs.md) afterwards |

This is the same handling as a [sick day](Sick-Days.md) or [vacation](Vacation-Mode.md), with the days known in advance. Other children aren't affected.

Chores assigned only to the away child simply wait: they are not handed to anyone else.

---

## Where Else It Shows

- **Child card** — an **Away today** strip with "Back tomorrow", "Back on Friday", or a date when it is more than a week off. Anything already ticked that day stays listed so it can still be undone.
- **Week planner** — each away child is struck through at the foot of the day, and chores only that child could do are dimmed. When the child you are viewing (or every child) is away, the whole day is hatched and labelled **Away**. See [Week Planner](Week-Planner.md).
- **Today page** — an **Away** pill on the child's card.
- **Fairness insight** — a child's fair share follows their days at home. A child who is away half the time is expected to do half as much, and is not flagged as doing too little.

---

## Automations

`taskmate.set_away_day` swaps a single day, the same as a one-off swap in the panel. It is a parent action.

```yaml
action: taskmate.set_away_day
data:
  child_id: 8e16ad66b23f404e
  date: "2026-12-23"
  away: true
```

| Field | Required | Default | Description |
| --- | --- | --- | --- |
| `child_id` | ✅ | — | The child the day is for |
| `date` |  | today | The day, from a week ago to a year ahead |
| `away` |  | `true` | `true` for away, `false` for here |
| `clear` |  | `false` | `true` removes the swap, so the day follows the pattern again |

Calling it for a child with no schedule yet turns a schedule on for them with every day set to Here, plus that one swap.

Each child's entry in `sensor.taskmate_overview`'s `children` attribute carries `away_today` on a scheduled away day: the date they are next home (`"2026-12-25"`), or `true` when that is more than two months off. It is not there on other days.

---

## Related

- [Sick Days](Sick-Days.md) — an unplanned day off for one child
- [Vacation Mode](Vacation-Mode.md) — time off for the whole family, or driven by a sensor or calendar
- [Children](Children.md) — availability sensors and "Pause streak while away"
- [Chore Scheduling](Chore-Scheduling.md) — rotating and first-come chores

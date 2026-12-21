# Recaps

A **recap** is a "Wrapped"-style story of a child's week, month or year: how many chores they did, the points they earned, their favourite chore, their longest streak, their best day, the badges and rewards they picked up, and how it compares with last time. Children tap through it like a story on their phone, and can save the last slide as a picture to share.

![A recap on the Recap card: the intro and the chores-done slide](images/recap-card.png)

> **New in v6.0.0.** Recaps are **off by default**. Nothing is built or sent until you choose how often you want them.

---

## Turning Recaps On

**TaskMate panel → Settings → Recaps**

![The Recaps section in Settings](images/panel-settings-recaps.png)

| Setting | Default | Description |
|---------|---------|-------------|
| **Family default** | none ticked | Tick any mix of **Weekly**, **Monthly**, **Every 3 months**, **Every 6 months**, **Every 9 months** and **Yearly**. None ticked means recaps are off. The next date for each appears underneath |
| **Per child** | Family default | Switch a child to **Custom** to give them their own mix. Younger children often enjoy weekly; teenagers may only want yearly |
| **Notify when ready** | on / on | Whether the *Recap ready* notification goes to the child's device, to parents (as one grouped message), or both |
| **Send at** | `08:00` | Recaps are built just after midnight; the notification waits until this time so nobody is woken up |
| **Keep recaps for** | Forever | 1 year, 2 years or forever. Older recaps are deleted automatically |
| **Compare with previous period** | on | Adds a "vs last time" slide |
| **Preview** | — | Pick a child and build a throw-away recap of their last 30 days, to see what they'll get. It shows on their Recap card for a day, is never announced, and never counts as a "last time" to compare with |

The first time you turn recaps on, the *Recap ready* notification is switched on and routed to every child and parent. After that, your own routing in **Notifications** wins: switch it off and it stays off.

### When recaps are built

- **Periods follow the calendar.** Monthly is a calendar month; every 3 and 6 months follow quarters and halves of the year; yearly is the calendar year. Weekly starts on the first day of the week for the country set in Home Assistant (Monday, Sunday or Saturday). Every 9 months counts from 1 January 2026.
- **No back-filling.** Switching a frequency on never builds old recaps. The first one covers the period you switched it on in.
- **Missed boundaries are caught up.** If Home Assistant was off at midnight, the recap is built when it starts again.
- **Several at once.** When a month, a quarter and a year all end on the same day, all three arrive together and the longest one plays first.

---

## Watching a Recap

Add the **Recap** card to each child's dashboard. The newest unwatched recap opens first.

- **Tap** the right two-thirds of the story to go forward, the left third to go back. Arrow buttons and keyboard arrows work too.
- **Older ▾** lists every recap that has been kept, filterable by frequency. Ones not yet watched on this device carry a **NEW** badge, and the next upcoming recap is shown locked.
- The final slide has **Save as image**, which makes a picture with the child's name on it (using the share sheet where the device supports it), and **Again** to replay.

Slides with nothing to show are skipped, so a quiet week doesn't end up with an empty "badges" slide.

| Slide | Shows |
|-------|-------|
| Intro | The child's name and the period |
| Chores done | The total, with a bar per day, week or month |
| Points earned | From chores and bonuses |
| Top chore | The one they did most |
| Longest streak | Their best run of days in the period |
| Best day | The day with the most chores, and a weekday chart |
| Badges and rewards | What they earned and redeemed |
| Compared with last time | Up or down on the previous period of the same length |
| Finale | Save as image and Again |

---

## Year in Review

The **year in review** puts a whole calendar year on one page: chores done, points earned, the best streak, the favourite chore, badges earned, rewards claimed and the busiest month. There is one for each child and one for the family, which adds the children together (adult profiles are left out of the family page).

It needs no switch in Settings. Set `view: both` on the Recap card to add a **Year** button to the header, or `view: year` to make a card that only shows the year in review. On a card with a child picked, two buttons swap between that child and **Family**; a `view: year` card with no child shows the family.

- **This year** is counted up to today and says **So far this year**.
- **Past years** appear as buttons whenever there is more than one year to show. Tap one to open it.
- **Print** opens a plain page with the same figures, ready for the printer or "Save as PDF". Printing works in a browser; the Home Assistant app on a phone may not offer it.

### What it can count

TaskMate keeps a small daily tally of each child's chores and points. It began when recaps arrived (v6.0.0), starting from the oldest chore history still kept at that moment, or on the day TaskMate was installed if that was later. It holds a little over two years of days. The year in review is built from that tally, so:

- If the tally starts part-way through a year, the page says **Counted since March** (or the exact day). Every figure on the page, badges and rewards included, counts from that day. It is never shown as a whole year.
- When a year ends, its page is saved, so it can still be opened after the daily tally has moved on. A chore done on 31 December and approved in the first week of January is still added.
- A year from before the tally began cannot be shown, because the numbers no longer exist.
- **Keep recaps for** in Settings applies here too: with 1 year or 2 years, older year pages are deleted.
- Badges and rewards are counted from what is still stored. A badge or reward you have since deleted is not counted.

### The 1 January message

If recaps are switched on for your family, each child gets one message on 1 January, at the recap **Send at** time: "Your 2026 year in review is ready, Malia! Tap to see it." Parents get one message for the family. It uses the *Recap ready* notification, so its switches, routing and [quiet hours](Quiet-Hours.md) all apply, and a family with recaps switched off gets nothing. A child whose recaps include **Yearly** is not sent it, because their yearly recap is announced that morning anyway. If Home Assistant was off on 1 January, the message is sent on the first day it is back, up to 7 January.

---

## The Card

```yaml
type: custom:taskmate-recap-card
entity: sensor.taskmate_overview
child_id: 8e16ad66b23f404e
```

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `entity` | string | `sensor.taskmate_overview` | The TaskMate overview sensor |
| `child_id` | string | **required** (optional with `view: year`) | Whose recaps the card shows. Find IDs in the panel with **Show IDs** switched on |
| `title` | string | `<name>'s Recap` | Card header title |
| `view` | string | `story` | `story` shows the recaps. `both` adds a **Year** button for the [year in review](#year-in-review). `year` shows only the year in review, and then `child_id` is optional: without it the card shows the family |
| `default_frequency` | string | newest | Which recap opens when there's nothing new: `weekly`, `monthly`, `every_3_months`, `every_6_months`, `every_9_months` or `yearly`. Leave it out for the newest |
| `autoplay` | boolean | `false` | Move to the next slide every few seconds. Off: children tap at their own pace |
| `card_design` | string | global default | `classic`, `playroom`, `console`, `cleanpro`, `accessible` or `graphite` |
| `header_color` | string | `#9b59b6` | Header banner colour |

A child only ever sees their own recaps and their own year in review, unless the dashboard's account is allowed to act for other children too. See [Parent Access](Parent-Access.md). The family's year in review holds totals only and is open to everyone in the household.

---

## Notification and Event

- **Recap ready** — one push per child ("Your August recap is ready, Malia! Tap to watch it.") and one grouped message for parents, at the send time. The push carries no stats and no picture. Child [quiet hours](Quiet-Hours.md) are respected.
- **`taskmate_recap_ready`** fires once per child whenever new recaps are ready, even if the notification is switched off. It carries `child_id`, `child_name`, `count` and the list of `recaps`.
- **Year in review** — the [1 January message](#the-1-january-message) uses the same notification and fires the same event, with one entry in `recaps` whose `frequency` is `year`. It is only sent, and the event only fires, for a family with recaps switched on.

---

## Related

- [Insights](Insights.md) — the parent-facing reports: fairness, friction and the week ahead
- [Weekly Digest](Weekly-Digest.md) — a weekly summary notification for parents
- [Achievement Badges](Achievement-Badges.md) — what shows up on the badges slide
- [Notifications](Notifications.md) — routing the *Recap ready* notification

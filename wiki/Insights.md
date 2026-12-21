# Insights

**TaskMate panel → Insights.** Reports that answer the questions the raw numbers don't.

| Report | Question it answers |
|--------|--------------------|
| [Fairness](#fairness--who-is-actually-doing-the-work) | Am I dumping everything on the eldest? |
| [Friction](#friction--what-isnt-working) | Which chores are quietly never getting done? |
| [Needs attention](#needs-attention--which-chores-to-fix) | Which chores should I change, pause or drop? |
| [Week ahead](#week-ahead--whats-coming-up) | What points are actually available in the next seven days? |
| [Health](#health--is-anything-broken) | Is anything misconfigured? |
| [Moods](#moods--how-the-days-felt) | *(v7.0.0)* How have the children's days felt lately? |
| [Economy](#economy--are-rewards-too-cheap) | Are points piling up because rewards have got too cheap? |
| [Simulator](#simulator--how-long-does-each-reward-take) | How long does each reward take each child to earn, and what if I changed the numbers? |
| [Calendar](#calendar--which-days-got-done) | Which days did each child actually get chores done? |

All of them are computed **on demand and never cached**. A stale report is worse than a slow one.

---

## Fairness — who is actually doing the work

![The Fairness report](images/insights-fairness.png)

For a chosen window (7, 14 or 30 days) it shows each child's completed chores, points earned, share of the family total, and how many distinct days they were active — with a marker showing where an even split would sit.

**Judged on chore count, not points.** A pricier chore shouldn't be able to hide an uneven split. Points are shown alongside because the two can genuinely disagree: three quick jobs versus one hard one is balanced by points and lopsided by count, and only you can say which you meant.

A child is flagged as **doing more** or **doing less** when they are more than **15 percentage points** off an even share — wide enough that normal week-to-week variation doesn't nag, narrow enough to catch a real imbalance.

**Minutes too (v7.0.0).** When chores have [estimated minutes](Estimated-Minutes.md), each child's row also shows the time their approved chores took and their share of it, e.g. "85 min (40% of the time)". A 30-minute job and a 2-minute one are each "one chore", so time is a third view of effort. Only chores with an estimate count towards it, and the line is hidden when none have one.

**Days away count.** For a child on a [home and away](Home-and-Away.md) schedule, an even share follows the days they were home in the window: a child who was away half the time is expected to do half as much, and their marker moves to match.

**Only approved, non-bonus completions count.** Unapproved work isn't yet work you've agreed happened, and bonus sub-tasks hang off a chore that is already counted.

### Suggestions — evening out the week ahead

Everything above looks back. Press **Suggest a fairer split** at the bottom of the Fairness view to look forward: it adds the **next 7 days**, and offers chores to move. Nothing is worked out until you press it, and nothing moves until you press **Apply**.

**What it adds up.** The [estimated minutes](Estimated-Minutes.md) of every active chore scheduled in the next 7 days. A chore with no estimate doesn't count, so give your chores minutes first.

| Kind of chore | Whose minutes |
|---------------|---------------|
| Assigned to named children, everyone does it | Each of those children, in full |
| Left to everyone (nobody named) | Every child, in full |
| First come, first served | Shared equally across the children who may take it |
| Rotating (alternating, random, balanced) | Whoever the rotation picks each day |
| Unassigned | Nobody |

A chore done several times a day counts once for each time.

**Fair share follows each child's stage.** A five-year-old isn't given a teenager's load. The week's minutes are shared out by [stage](Child-Stages.md):

| Stage | Weight |
|-------|--------|
| Joining in | 0.4 |
| Doing my part | 0.6 |
| Contributing | 0.8 |
| Taking ownership | 1 |
| Not set, or a grown-up's profile | 1 |

So with a child who is Taking ownership and one who is Joining in, 140 minutes is fair at 100 and 40. If nobody has a stage, it is an even split.

Each child's row shows their minutes, their fair share, a marker where the fair share sits, and how far off they are: **+34% over** or **31% under**. A child is flagged when they are more than **20%** off their own fair share.

**The suggestions.** When someone is flagged, up to **three** moves are listed, the one that helps most first:

> Move "Water the plants" from Mia to Leo
> 5 min, 7× in the next 7 days · gap goes from 43% to 14%

The gap is the furthest any child is from their fair share. Each suggestion is worked out on its own against the week as it stands now. **Apply** changes who the chore is assigned to (the same change as editing the chore and swapping the child), then the report is worked out again.

A move is only suggested when it:

- takes one chore from a child who is over their share and gives it to one who is under;
- makes the gap smaller;
- is a chore assigned to named children that each of them does. Rotating and first-come chores already share themselves out, a chore left to everyone has nobody to move it from, and teamwork chores are left alone;
- is **not marked Later** for the child it would go to. Mark a chore [Later](Child-Stages.md#can-do-practising-later) for a child who is too young for it and it will never be suggested for them.

The same profiles as the report above are counted. A guest whose stay has ended is left out.

**What it can't know.** It reads the schedule only: weather, holidays, availability and chores that unlock other chores are not replayed.

---

## Friction — what isn't working

![The Friction report](images/insights-friction.png)

The second view judges each **chore** rather than each child: how often it actually gets done versus how often it came up, over 14, 30 or 90 days.

| Verdict | Meaning | Suggestion |
|---------|---------|------------|
| **Never done** | No completion on record, ever | Retire it |
| **Stalling** | Done under 20% of the time it came up | Retire if long dead, otherwise raise the points or reassign |
| **Patchy** | Done 20–60% of the time | Raise the points |
| **Fine** | Done 60%+ of the time | Leave it alone |

Chores with outstanding mandatory misses show a ⚠ count. The report leads with a **suggestion** rather than just a diagnosis — a stalling chore that already pays well doesn't need more points, it needs a different child.

**What it can't tell you.** TaskMate deletes a completion when you reject it, and removes a mandatory miss once you resolve it, so neither rejection counts nor historical miss counts exist to be reported. The report says so rather than quietly omitting them. Expected counts are approximate — they don't replay rotation, dependencies, weather or vacations.

---

## Needs attention — which chores to fix

**Insights → Needs attention** is a short list of the chores that are not working, with the buttons to fix each one. It always looks at the **last 30 days**.

A chore is listed when any of these is true:

| Tag | When |
|-----|------|
| **Never done** | It was due 5 times or more and nobody did it once |
| **Missed 87%** | It was due 5 times or more and was left undone more than 80% of the time |
| **Sent back 60%** | It was handed in at least 3 times and you rejected more than half of them. The most common reason you gave is shown |

Each row names the children the chore is for and has four buttons:

- **Edit** opens the chore, the same as on the Chores page.
- **Pause** switches the chore off. Switch it back on from the Chores page.
- **Ignore** hides the chore from this list for 30 days. Ignored chores are listed underneath with a **Show again** button.
- **Delete** asks first, then moves the chore to [Recently Deleted](Recently-Deleted.md), where it can be restored for 7 days.

Opening the list changes nothing. It is worked out when you open it, and nothing is saved until you press a button.

**How it counts**

- Today only counts once the chore is done, so a chore still open this morning is not a miss.
- Holidays are left out. On a chore every child does, each child's sick days and birthday day off are left out too.
- A chore every child does comes up once for each child on each due day. A turn-taking or first-come chore comes up once a day.
- A chore added during the 30 days is judged from the day it was added. Chores that existed before this report was installed are judged over the whole 30 days.
- A chore done on a different day still counts as done once.
- Paused chores are not listed. A chore with a weekly target has no fixed due days, so it can only be listed for being sent back.
- A child undoing their own chore is not a rejection.

**Sent-back counts start when you install the update that added this list.** TaskMate deletes a completion when you reject it, so from that update on it keeps a small note of each rejection (chore, child, day and reason) for 30 days. Rejections from before the update cannot be counted.

Friction and Needs attention overlap on purpose: Friction shows every chore with a rate and a suggestion; Needs attention shows only the ones past a clear line and lets you act on them.

For developers: the panel uses the admin-only WebSocket commands `taskmate/reports/needs_attention` and `taskmate/reports/needs_attention/ignore` (`chore_id`, `ignore` true or false). The report is not on any sensor.

---

## Week ahead — what's coming up

![The Week ahead projection](images/insights-week-ahead.png)

The Week ahead view projects the next 7, 14 or 28 days from each chore's schedule: how many chores and points are heading each child's way, what balance they'd reach, and a day-by-day grid.

Rotation is projected using the **same daily-assignment computation the integration itself uses**, so alternating, random and balanced picks match what will really happen rather than an independent guess that could drift.

**It's a ceiling, not a forecast.** A chore open to everyone is counted for *each* eligible child, because the schedule cannot know who will get there first. Weather, dependencies and availability aren't projected either — they depend on the day. Points that aren't assigned to anyone are called out separately.

---

## Health — is anything broken?

![The Health check](images/insights-health.png)

The Health view checks the setup itself and reports storage size and entity counts.

| Check | Severity |
|-------|----------|
| A chore depends on a chore that no longer exists, so it can never unlock | **Error** |
| A chore or reward is assigned to a deleted child | Warning |
| A chore references a visibility or weather entity that doesn't exist | Warning |
| A reward unlocks an entity no longer on the allowlist, so nothing will happen | Warning |
| A child has no chores; completion records for deleted chores; a very large history | Note |

Every issue carries a plain sentence and a **Show me** button that jumps to where it lives — a diagnostic that only says "3 problems" isn't one you can act on.

**Notes alone still count as healthy.**

---

## Moods — how the days felt

> **New in v7.0.0**

Once a child's chores are done for the day, the child card asks "How was your day?" with five faces: great, good, OK, sad and cross. **Insights → Moods** lays out each child's answers day by day, with how many days they logged and how many were tough (sad or cross). A run of tough days is worth a chat.

Moods are kept for 90 days. A sad or cross day can also send you a gentle push (the **Tough day** notification, off by default). See [Mood Check-In](Mood-Check-In.md).

---

## Economy — are rewards too cheap?

**Insights → Economy** draws two lines over the last 8 weeks (each week is 7 days, the latest ending today):

- **Earned** — points from approved chores, plus bonus awards from the points log (gifts between children and refunds are left out: they move points around rather than earn them).
- **Spent** — what approved reward claims cost (the price at the time, where it was recorded).

Adult profiles aren't counted.

**The warning.** When, over the last 4 weeks, the children earned **at least 1.5 times** what they spent on rewards, and at least 50 points in all, balances are piling up faster than they come down. The view then says so, says how much earning has grown on the 4 weeks before, and names the **most-claimed rewards** (up to three) as the first candidates for a price review. Below 50 points it never warns, so a quiet month or a new install stays quiet.

Bonus awards come from the points log, which keeps the latest 200 entries, so on a busy family's install the oldest weeks can under-count them.

---

## Simulator — how long does each reward take?

**Insights → Simulator** shows how many days or weeks each child needs to earn each reward with the chores set up now, and lets you try other numbers before you change anything.

**Weekly income.** For each child:

> points their scheduled chores are worth in a week × how often they really did their chores

- **Scheduled points** are the same figures as [Week ahead](#week-ahead--whats-coming-up) for the next 7 days, so the two views always agree.
- **How often** is the child's approved chores over the last 30 days, against the number scheduled for them in that time. It can't go above 100%. A child whose first chore was less than 30 days ago is judged on the days since then.
- A child with **no chores done in the last 30 days** has nothing to measure, so **80%** is assumed. The view names those children.

Because a chore open to everyone is scheduled for each child but only one of them does it, the measured rate for those children comes out lower. That is what keeps the income honest.

**The sliders.**

| Slider | What it tries |
|--------|---------------|
| **Chore points** | Every chore's points multiplied by ×0.5 to ×2 |
| **Chores actually done** | One completion rate for every child, from 0% to 100%, in place of the measured ones |

The numbers update as you drag. **Reset** goes back to ×1.0 and the measured rates.

**The table.** One row per reward, cheapest first, with its cost and a column per child: the time to earn it starting from nothing (the child's current balance isn't counted).

| Tag | Meaning |
|-----|---------|
| **quick** | Under 2 days. The reward may be too cheap. |
| **slow** | Over 12 weeks, or never if the income is zero. The reward may be out of reach. |
| **shared** | A jackpot reward. Everyone it is for saves together, so their incomes are added up. |

A dash means the reward isn't offered to that child. Expired rewards and adult profiles are left out. On a phone each reward becomes its own card with a line per child.

**It is only a calculator.** Nothing is saved, no chore or reward is changed, and reward costs are shown exactly as you set them. TaskMate never changes a reward's price for you. If the table tells you something is off, change the chore points or the reward cost yourself on the Chores or Rewards page.

**What it can't know.** Bonus points, streak and weekly bonuses, interest, penalties and gifts aren't in the income, and neither are weather, dependencies or availability. Treat it as a guide to whether your prices are in the right range, not a promise.

---

## Calendar — which days got done

One grid per child, a square a day in Monday-first weeks, darker green for busier days, over the last 4, 6 or 12 weeks. Hover a square for the date and count. The same grid is available as a dashboard card. See [Completion Heatmap](Completion-Heatmap.md).

---

## Related

- [Admin Panel](Admin-Panel.md) — where Insights lives
- [Recaps](Recaps.md) — a Wrapped-style story of each child's week, month or year
- [Chores](Chores.md) — fixing what friction finds
- [Recently Deleted](Recently-Deleted.md) — where a chore deleted from Needs attention goes
- [Chore Dependencies](Chore-Dependencies.md) — the broken-dependency error
- [Timed Unlock Rewards](Timed-Unlock-Rewards.md) — the allowlist warning
- [Mandatory Chores](Mandatory-Chores.md) — the ⚠ miss counts
- [Mood Check-In](Mood-Check-In.md) — the end-of-day check-in behind the Moods view
- [Estimated Minutes](Estimated-Minutes.md) — the minutes in the fairness report

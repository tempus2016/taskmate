# Give Jar

Most pocket-money systems have three jars: spend, save and give. TaskMate already has the first two. The **give jar** is the third. Your family picks one or more causes (the dog shelter, planting a tree, a school fundraiser), a child moves some of their points into a cause, and you can match what they give. When the total is worth it, you make the real donation and mark the cause as donated.

The give jar is **off by default**. Until you switch it on, nothing changes anywhere.

---

## How It Works

1. **You switch it on** and add the causes your family cares about.
2. **A child gives** on the Give jar card: they pick a cause, pick an amount and confirm. The card shows what it will cost before they do: "You give 20 · parents add 10 · you keep 100".
3. **The points leave their balance** and are added to the cause. If you set a match rate, your share is added to the cause at the same moment.
4. **You make the real donation** when you are ready, then press **Mark as donated**. The cause's total goes back to 0 and the donation is kept in a list.

---

## Setting It Up

**TaskMate panel → Settings → Give jar**

| Setting | Default | Description |
|---------|---------|-------------|
| **Turn on the give jar** | off | Master switch. While off, the card shows a short "switched off" note and `taskmate.give_points` is refused |
| **Parents match (%)** | `0` | One fixed number from 0 to 200. With 50, a gift of 20 gets 10 more from you. With 0 there is no match. Rounded down to a whole point |

The switch and the match rate save with the rest of the Settings page (**Save settings**). Causes save straight away.

### Causes

Press **Add cause** and fill in:

| Field | Description |
|-------|-------------|
| **Name** | What the cause is called, e.g. "Dog shelter". Up to 60 characters |
| **Emoji or icon** | An emoji such as 🐶, or an icon name such as `mdi:tree`. Left empty, a heart-in-hand icon is used |
| **Target** | Optional. The points the family is aiming for. With a target the card's bar shows progress towards it. With 0 the bars compare the causes with each other |

You can have up to 12 causes. Each row shows the cause's total, how much of it came from the children and how much was matched, and who gave what.

A cause that still holds points can't be removed: mark it as donated first, so the points are not lost without a record.

### Mark as donated

Points in the jar are only a promise until an adult does something with them. When you have made the real donation (money to the shelter, an hour of litter picking, whatever your family agreed a point is worth), press **Mark as donated** on the cause. That:

- resets the cause's total to 0, so the children can start filling it again
- adds a line to **Donations made** with the date, the total and how much of it was matched (the latest 50 are kept)
- fires a `taskmate_give_jar_donated` event
- is recorded in the [Admin Audit Log](Admin-Audit-Log.md)

The "Family has given" figure on the card is the running total since you switched the jar on. Marking a cause as donated does not reset it.

---

## The Rules

- **Given points leave the balance for good.** A child can't take a gift back, and the card says so before they confirm.
- **Matched points never touch the child's balance.** They go straight to the cause. The child's balance, earned total, XP and career score do not change because of a match.
- **Giving earns nothing.** A gift lowers the spendable balance only. It is not a penalty and does not count as earned points, so it can't be used to climb the leaderboard.
- **A gift is not spending.** It is not a reward claim, so it does not count towards the [spending cap](Rewards.md#per-period-spending-cap-v400) or the "spent" side of the [Economy report](Insights.md#economy-are-rewards-too-cheap).
- **[Savings interest](Points-Economy.md#savings-interest)** is paid on what is in the balance when interest is due. Points a child has given away are no longer there, so they earn no interest, but giving does not reduce or cancel interest in any other way.
- **Points promised elsewhere can't be given.** Points set aside for a reward or pet-shop item that is waiting for your approval are held back, the same as for raffle tickets.
- **A child gives only for themselves.** Giving goes through the same linked-child check as completing a chore. A parent or an automation can give on a child's behalf.
- With [points expiry](Points-Expiry.md) on, a gift uses up the points closest to expiring first.

### What a child is told when a gift is refused

| Reason | Message |
|--------|---------|
| The give jar is off | "The give jar is switched off." |
| The cause has been removed | "That cause was not found." |
| Not enough points | "Not enough points: Mia has 15 to give, not 20." |
| Less than 1 point | "Give at least 1 point." |
| More than 10,000 in one gift | "You can give at most 10000 points at a time." |

---

## Undoing a Gift

A child can't undo a gift. **A parent can**, in the same way as a gift between children: find the `Give jar: <cause>` row in the activity log (the [Activity card](Dashboard-Cards.md#activity-card) or **TaskMate panel → Activity**) and press **Undo**, or call `taskmate.undo_transaction`.

Undo gives the child their points back and takes the gift, and the match that came with it, off the cause.

Undo stops working once the cause has been **marked as donated**: the donation has really been made, so the points can't come back. You will see "This gift has already been donated, so it can't be undone."

---

## The Give Jar Card

```yaml
type: custom:taskmate-give-jar-card
entity: sensor.taskmate_overview
child_id: a8c8376a            # optional — leave out for the family view (no giving)
```

With a `child_id` it is that child's card: their balance in the header, a **Give** button on each cause, and "You gave 40" under the causes they have given to. Without one it is a family view for a wall tablet: totals and who gave, no buttons. See [Dashboard Cards](Dashboard-Cards.md#give-jar-card) for every option.

---

## Service

```yaml
service: taskmate.give_points
data:
  child_id: a8c8376a
  cause_id: 5b7d9f1e3a2c4b68
  points: 20
```

| Parameter | Required | Description |
|-----------|----------|-------------|
| `child_id` | ✅ | The child giving |
| `cause_id` | ✅ | The cause. Find it in the `give_jar` attribute of [`sensor.taskmate_overview`](Sensor-Attributes.md) |
| `points` | ✅ | How many points to give (1–10000) |

Causes are added, edited, removed and marked as donated from the admin panel; there are no services for those.

## Events

| Event | When | Data |
|-------|------|------|
| `taskmate_points_given` | A child gives | `child_id`, `child_name`, `cause_id`, `cause_name`, `points`, `matched`, `timestamp` |
| `taskmate_give_jar_donated` | A parent marks a cause as donated | `cause_id`, `cause_name`, `points` (from the children), `matched`, `total`, `timestamp` |

`taskmate_points_given` also shows on the child's [activity event entity](Event-Entities.md) as `points_given`.

```yaml
automation:
  - alias: "Tell the family when someone gives"
    triggers:
      - trigger: event
        event_type: taskmate_points_given
    actions:
      - action: notify.family
        data:
          message: "{{ trigger.event.data.child_name }} gave {{ trigger.event.data.points }} points to {{ trigger.event.data.cause_name }}"
```

---

## Related

- [Points Economy](Points-Economy.md) — interest, decay, the spending cap and undo
- [Gifting Points](Gifting-Points.md) — a parent moving points from one child to another
- [Pool Mode (Savings Jars)](Pool-Mode-(Savings-Jars).md) — saving towards a reward
- [Services](Services.md) — full service-call reference

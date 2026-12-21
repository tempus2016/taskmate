# Boss Week

A boss week is a fight the whole family is in together. A parent sets up one "boss" with some health and a last day. Every approved chore takes its points off the boss's health. Beat it before the deadline and everyone gets the prize. If time runs out the boss gets away: no prize, and **nothing is taken away**.

It is off until a parent starts a boss. A family that never starts one sees no change anywhere.

Where a [Family Goal](Family-Goals.md) has no deadline and can't be lost, a boss has both: the clock is what makes it a fight.

---

## Starting a boss

Open the **TaskMate** panel → **Challenges**. The **Boss week** block sits at the top. Press **Start a boss week** and fill in:

| Field | What it does |
|-------|--------------|
| **Boss name** | The name on the card, e.g. *The Mess Monster* (up to 60 characters) |
| **Emoji** | The boss's picture. It is a still picture: nothing on the card moves in a loop |
| **Health** | How many points of approved chores it takes to beat it (1 to 1,000,000) |
| **First day** | The fight starts at midnight at the start of this day. Today by default; pick a later day to announce a boss in advance |
| **Last day** | The boss gets away at midnight at the end of this day. A fight can last up to 28 days |
| **Prize: points each** | Points paid to everyone when the boss is beaten. 0 for none |
| **Or a treat** | A prize you hand over yourselves, e.g. *film night*. You can set both |
| **Count grown-ups' chores** | Shown once the family has an [adult profile](Adult-Profiles.md). See below |

There is **one boss at a time**. While a boss is waiting or being fought you can **Edit** it or **Call it off**; you can't start a second one. Once a boss is beaten or has got away it stays on show until you **Clear** it or start the next one.

A good health to pick is about what the family earns from chores in the time you give them, plus a little.

---

## What hurts the boss

**The points of every chore approved during the fight.** A chore that needs approval counts when the parent approves it, not when the child ticks it, so a chore done on Sunday night and approved on Monday counts on Monday.

- The hit is what the chore actually paid. A [boost](Boost-Windows.md), the weekend multiplier or a birthday multiplier makes the hit bigger, because the child was paid more. Nothing is multiplied a second time.
- On a [teamwork chore](Teamwork-Chores.md) each child's own share is their hit.
- [Bounties](Bounty-Board.md) and bonus sub-tasks count: they are chores that were approved.
- **Undoing or rejecting** a chore while the fight is on gives that health back.

These never hurt the boss, because they are not chores:

- points a parent adds or takes away, and bonuses and penalties
- allowance payouts, gifts between children, loans and savings interest
- other features' payouts: streak milestones, perfect weeks, quests, challenges, weekly goals, the early-bird bonus, badges
- the boss prize itself (it can't be used against the next boss)

Spending points never matters either: the boss counts what is earned, like the family goal.

### Who is in the fight

- Every child. A child **added part-way through** joins in from their first approved chore, and shares the prize.
- A child who is **away, off sick or on holiday** simply lands no hits. The deadline does not move for them, and they still share the prize if the others win. If the family is away for the week, change the **Last day** or call the boss off.
- A child **deleted** during the fight takes their chores with them, so their hits come back off. After the fight has ended the result does not change.
- **Grown-ups** are left out unless **Count grown-ups' chores** is on, the same choice the family goal gives you. Switched on, their chores approved since the first day count, and they share the prize.

---

## How it ends

**Beaten.** As soon as the damage reaches the health the card shows the win. Within a minute TaskMate pays the points prize: once to each child in the fight, as its own line in their activity (*Boss beaten: The Mess Monster*). A treat is yours to hand over. A boss can be beaten early; the fight ends there.

**Got away.** If the health is not down to 0 by midnight after the last day, the boss escapes. Nobody gets the prize. No points are taken, no streak is touched, and no penalty is given.

Once a fight has ended **the result stays**. Undoing a chore afterwards does not un-win it, does not take the prize back, and does not turn an escape into a win. A parent can still undo one child's prize line from the activity log, like a bonus.

**Calling it off** removes the boss without a result: no prize, nothing taken.

**Restarts.** Everything is kept in TaskMate's storage and counted from the approvals themselves, so restarting Home Assistant mid-week loses nothing. If Home Assistant was off at the deadline, the fight is settled when it comes back, from the chores that were approved in time.

---

## The Boss card

Add **TaskMate Boss Week** from the dashboard's card picker, or write the YAML:

```yaml
type: custom:taskmate-boss-card
entity: sensor.taskmate_overview
title: Boss week          # optional — shown while there is no boss
header_color: "#6c3483"
```

| Option | Required | Description |
|--------|----------|-------------|
| `entity` | ✅ | The TaskMate overview sensor (`sensor.taskmate_overview`) |
| `title` | — | The heading while there is no boss. A boss shows its own name |
| `card_design` | — | The [design style](Card-Design-Styles.md); defaults to the global one |
| `header_color` | — | The header colour (default `#6c3483`) |

The card shows the boss's name and emoji, how many days are left, the prize, a health bar and the five biggest hits with who landed them. Before the first day it says when the boss arrives. Afterwards it says whether the boss was beaten or got away. With no boss set up it keeps its header and shows a short note.

The card reads the overview sensor's `boss` attribute, which is only there while a boss exists. See [Sensor Attributes](Sensor-Attributes.md).

---

## Automations

Two events fire once each, when the fight ends:

| Event | Data fields |
|-------|-------------|
| `taskmate_boss_defeated` | `boss_id`, `name`, `health`, `damage`, `prize_points`, `prize_text`, `paid_child_ids`, `timestamp` |
| `taskmate_boss_escaped` | `boss_id`, `name`, `health`, `damage`, `remaining`, `timestamp` |

```yaml
automation:
  - alias: "Announce a beaten boss"
    triggers:
      - trigger: event
        event_type: taskmate_boss_defeated
    actions:
      - action: tts.speak
        target:
          entity_id: tts.home_assistant_cloud
        data:
          media_player_entity_id: media_player.kitchen
          message: "{{ trigger.event.data.name }} is beaten! Well done, everyone."
```

There is no service for starting a boss: it is set up in the panel by an admin.

---

## Related

- [Family Goals](Family-Goals.md) — a shared target with no deadline
- [Challenges](Challenges.md) — daily and weekly targets for each child
- [Boost Windows](Boost-Windows.md) — a boost makes every hit bigger
- [Dashboard Cards](Dashboard-Cards.md) — adding the Boss card

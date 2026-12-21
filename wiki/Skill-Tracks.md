# Skill Tracks

Chores can belong to a **skill**, like Kitchen, Laundry or Pets. Every time a child's chore is approved it counts one towards that skill, and the count turns into a level. A chore can also ask for a level before it appears, so "Cook a simple dinner" stays locked until the child has done enough of the easier kitchen jobs.

It is progress only. A level pays no points and unlocks no rewards: it shows a child how far they have come, and lets you hold a harder job back until they are ready.

Skill tracks are off until you make your first skill. A family that never makes one sees no change anywhere.

---

## Setting It Up

1. **TaskMate panel → Settings → Skills → Add a skill.** Give it a name and an icon. You can have up to 12.
2. **TaskMate panel → Chores → edit a chore → Basics → Skill.** Pick the skill the chore belongs to. A chore can be on one skill, or none.
3. Add the [Skills card](#the-skills-card) to the child's dashboard.

The **Skill** picker only appears in the chore editor once at least one skill exists.

---

## Levels

Levels come at fixed steps, the same for every skill:

| Approved completions | Level |
|---|---|
| 0 to 4 | 0 |
| 5 | 1 |
| 15 | 2 |
| 30 | 3 |
| 60 | 4 |
| 100 | 5 |

Level 5 is the top. The count carries on past 100 but there is nothing further to reach.

What counts:

- **Approved completions only.** A chore waiting for approval counts when you approve it, not before. A chore that needs no approval counts straight away.
- **One completion counts once**, whatever it was worth. A [quantity chore](Quantity-Chores.md) logged as 20 pages is one, and so is a [timed task](Timed-Tasks.md) session.
- **Each child has their own count.** On a [teamwork chore](Teamwork-Chores.md) every child on the team gets one.
- **A parent ticking the chore for a child counts** for that child.
- **A parent's "done for everyone" tick counts for nobody.** No child did it.
- **[Bonus sub-tasks](Bonus-Subtasks.md) and [bounties](Bounty-Board.md) do not count.**
- **[Adult profiles](Adult-Profiles.md) earn levels too**, like their points, streaks and badges.

Skill levels are separate from the child's overall [level and XP](Levels-and-XP.md), which comes from points.

---

## Locking a Chore Behind a Level

**TaskMate panel → Chores → edit a chore → Basics → Needs level**

Once a chore is on a skill you can choose a level from 1 to 5. Until a child reaches that level in the chore's own skill:

- the chore is hidden from their child card, the kiosk and every other card, the same way a chore waiting on a [dependency](Chore-Dependencies.md) is;
- it cannot be completed for them by a service call, a tag scan or a to-do list either;
- it never counts as a missed [mandatory chore](Mandatory-Chores.md);
- the Skills card lists it with a lock and "Unlocks at Kitchen level 4", so the child can see what they are working towards.

The level is checked for each child. Mia at Kitchen level 4 sees the chore; Leo at level 1 does not.

Make sure at least one chore on the skill needs no level, or nobody can ever earn the first one.

---

## Setting a Level by Hand

**TaskMate panel → Settings → Skills → Edit**

Under the name and icon the dialog lists every child with their level in that skill. Choose a different level and press **Save**.

Setting a level puts the child's count at the first completion of that level: level 3 becomes 30, level 0 becomes 0. Counting carries on from there. Leaving a child on the level they already have changes nothing, so the completions they have made towards the next one are kept.

Use it for a child who could already cook before you set this up, or to start a skill again.

---

## When Things Change

| What happens | What it does to skills |
|---|---|
| **You reject a completion that was approved, or undo an approval** | One comes off the skill it counted on. The level is always worked out from the count, so it can drop back, and a chore that needed it locks again |
| **You approve it again** | It counts again |
| **You move a chore to another skill** | What it already earned stays on the old skill. Later approvals count on the new one |
| **You take a chore off its skill** | Nothing is lost. Its "Needs level" is cleared |
| **You delete a chore** | Nothing is lost |
| **You delete a skill** | Everyone's progress in it is removed, and its chores are taken off it and unlocked. This cannot be undone |
| **You delete a child** | Their skill progress goes with them |
| **You put a chore on a skill that was done many times before** | Earlier completions are not counted. Set the level by hand if a child deserves a head start |

---

## The Skills Card

```yaml
type: custom:taskmate-skills-card
entity: sensor.taskmate_overview
child_id: a8c8376a          # optional — leave out to show every child
title: Mia's skills         # optional
header_color: "#16a085"     # optional
```

For each skill the card shows its icon and name, the child's level, a bar for how far they are through the current level, and a line such as "24 of 30 to level 3". Below the skills it lists the child's chores that are still locked behind a level.

- With a `child_id` the card is that child's, titled "Mia's skills".
- Without one it shows every child under their name. Adult profiles are left out unless you set `show_adults: true`.
- Every skill is listed, including ones the child has not started.
- Available in every [design style](Card-Design-Styles.md).

See [Dashboard Cards](Dashboard-Cards.md#skills-card).

---

## In the Sensors

Nothing is published until a skill exists.

| Where | Attribute | What it holds |
|---|---|---|
| `sensor.taskmate_overview` | `skills` | The skills: `[{id, name, icon}]` |
| `sensor.taskmate_overview` → `children[]` | `skills` | `{skill_id: approved completions}`, only for skills the child has started |
| `sensor.taskmate_chores` → `chores[]` | `skill_id` | The chore's skill, only on a chore that has one |
| `sensor.taskmate_chores` → `chores[]` | `skill_level` | The level it needs, only when it needs one |

The level is not published: work it out from the count with the steps above. A template for Mia's Kitchen level:

```jinja
{% set skills = state_attr('sensor.taskmate_overview', 'skills') or [] %}
{% set kitchen = skills | selectattr('name', 'eq', 'Kitchen') | map(attribute='id') | first %}
{% set mia = state_attr('sensor.taskmate_overview', 'children') | selectattr('name', 'eq', 'Mia') | first %}
{% set done = (mia.skills or {}).get(kitchen, 0) %}
{{ [5, 15, 30, 60, 100] | select('le', done) | list | count }}
```

There are no services for skills. They are managed in the panel.

---

## Related

- [Chores](Chores.md) — the chore editor
- [Levels and XP](Levels-and-XP.md) — the child's overall level, from points
- [Achievement Badges](Achievement-Badges.md) and [Personal Bests](Personal-Bests.md) — other ways progress is shown
- [Training Mode](Training-Mode.md) — a child's first few goes at one chore
- [Chore Dependencies](Chore-Dependencies.md) — unlocking a chore by doing another one first

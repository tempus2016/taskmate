# Chores

## Managing Chores

![The Chores tab](images/panel-chores.png)

Managed from the **TaskMate** panel in the Home Assistant sidebar, under **Chores**.

You can add chores one at a time or in bulk (multiple chores with the same settings in one step).

---

## Chore Fields

| Field | Default | Description |
|-------|---------|-------------|
| **Name** | — | Display name shown on the child card |
| **Description** | `""` | Optional subtitle shown below the name when enabled on the card |
| **Picture** | none | Optional icon (`icon`) or **uploaded photograph** (v5.1.0+) for the chore. Classic cards show it in place of the number inside the coloured badge; Playroom, Console, Clean Pro and Accessible show it in place of the guessed emoji. Required for [Pre-Reader Mode](Pre-Reader-Mode.md). Chores without one are unchanged. *(Saved and rendered correctly since v5.0.4.)* |
| **Points** | `10` | Stars earned when the chore is completed and approved. A parent can override this per approval — see [Open-Ended Chores](Open-Ended-Chores.md). |
| **Difficulty** | `medium` | `easy` / `medium` / `hard` — scales the awarded points by the tier multiplier. See [Difficulty Tiers](Difficulty-Tiers.md). |
| **Time of Day** | `anytime` | Groups the chore into a time slot — controls which child card instance shows it |
| **Room** | none | Optional. The room the chore belongs to, such as `Kitchen`. Cards can be set to show only the rooms you choose. See [Room](#room). |
| **Scheduling Mode** | `specific_days` | `specific_days` — appear on selected days. `recurring` — rolling recurrence window (every 2 days to every 6 months, or a custom every N days from v6.2.0). `one_shot` — single-use task, valid for one day only. See [Chore Scheduling](Chore-Scheduling.md). |
| **Due Days** | none | Days of the week this chore is scheduled — see below |
| **Assigned To** | all children | Which children this chore belongs to — leave empty for all |
| **Depends On** | none | Prerequisite chores (`depends_on`); this chore stays locked until they're all approved for the child today. See [Chore Dependencies](Chore-Dependencies.md). |
| **Requires Approval** | `true` | If on, completion is pending until a parent approves it |
| **Require Photo Proof** | `false` | If on, completions always require parent approval; an attached evidence photo shows in approvals. See [Photo Proof](Photo-Proof.md). |
| **Mandatory chore** | `false` | If on (`mandatory`), the chore is flagged as required and a parent can apply a penalty when it's missed. See [Mandatory Chores](Mandatory-Chores.md). |
| **Penalty points if missed** | `0` | Points (`mandatory_penalty_points`) deducted when a parent applies the penalty for a missed mandatory chore |
| **Expiry Date** | none | Optional ISO end date (`expires_on`); the chore auto-disables the day after this date. See [Expiry Date](#expiry-date). |
| **Due Time** | none | Optional `HH:MM` deadline for the early-bonus / late-penalty incentive — see [Early Bonus & Late Penalty](#early-bonus--late-penalty). |
| **Early Bonus** | `0` | Extra points added when completed at/before the due time |
| **Late Penalty** | `0` | Points subtracted when completed after the due time |
| **Early-bird bonus: done before** | none | Optional `HH:MM` time (`early_bird_time`). Marked done before it, the chore earns the early-bird bonus. See [Early-Bird Bonus](Early-Bird-Bonus.md). |
| **Early-bird bonus points** | `0` | The fixed bonus (`early_bird_points`), paid on approval as its own line and shown to the child as a tag until the time passes |
| **Green bonus points** | `0` | The fixed bonus (`green_bonus_points`) for marking the chore done while electricity is green. Only shown once a green source is chosen in Settings. See [Green Bonus](Green-Bonus.md). |
| **Daily Limit** | `1` | How many times per day this chore can be completed |
| **Weekly Target** | `0` | How many times a *week* this must be done, on any of its days. `0` = off — see [Weekly Targets](Weekly-Targets.md) |
| **Weekly Target Bonus** | `0` | *(v6.2.0)* Extra points paid once a week when the weekly target is reached. `0` = no bonus — see [Weekly Target Bonus](Weekly-Targets.md#weekly-target-bonus) |
| **Minimum days between completions** | `0` | After a child does the chore, it rests for them until this many days later. `2` = never two days in a row. `0` = off — see [Minimum Days Between Completions](#minimum-days-between-completions) |
| **Completion Sound** | `coin` | Sound played when ticked off on the child card |
| **Claim Allowance** | `0` min | Grace period (in minutes) after the time window ends during which the chore can still be completed |
| **Assignment Mode** | `everyone` | How the chore is distributed among assigned children — see [Assignment Modes](#assignment-modes) below |
| **Require Availability** | `false` | Skip children whose availability entity indicates they are unavailable |
| **Calendar Entities** | none | HA calendar entities to publish this chore's assignments to — see [Calendar Integration](#calendar-integration) below |
| **Task Type** | `standard` | `standard` (tick-off) or `timed` (duration-based with start/pause/stop) — see [Timed Tasks](Timed-Tasks.md) |
| **Timed Rate Points** | `10` | Points per rate window (timed chores only) |
| **Timed Rate Minutes** | `5` | Rate window size in minutes (timed chores only) |
| **Daily Cap (minutes)** | `0` | Max daily duration for timed chores. `0` = unlimited |
| **Minutes (estimate)** | `0` | *(v7.0.0)* Roughly how long it takes, 0–600. Cards add these up into "About 25 min left". `0` = not set — see [Estimated Minutes](Estimated-Minutes.md) |
| **Reference photo** | none | *(v7.0.0)* A picture of the job done well, shown next to the child's photo when you approve — see [Reference Photos](Reference-Photos.md) |
| **Training mode** | off | The first few goes (1–10, starting at 3) are for learning: a grown-up always checks it and a "not quite" costs nothing — see [Training Mode](Training-Mode.md) |
| **Skill** | none | The skill this chore counts towards. Only shown once a skill exists — see [Skill Tracks](Skill-Tracks.md) |
| **Needs level** | none | Hides the chore from a child until they reach this level (1–5) in its skill — see [Skill Tracks](Skill-Tracks.md) |
| **AI photo check** | off | Home Assistant's AI looks at the photo first and tells you what it sees; you still decide. Only with **Require photo proof**, and only shown once an AI entity is chosen in Settings — see [AI Photo Check](AI-Photo-Check.md) |
| **Count in (unit)** | empty | *(v7.0.0)* Makes it a quantity chore ("pages", "laps"): the child says how many and **Points** become points per unit — see [Quantity Chores](Quantity-Chores.md) |
| **Most per go** | `0` | *(v7.0.0)* Caps how many units one completion counts. `0` = no cap, and a parent approves each one |
| **Steps** | none | Required steps the child ticks off one by one; the points come only once every step is done — see [Multipart Chores](Multipart-Chores.md) |
| **Bonus Subtasks** | none | Optional extra-credit tasks within this chore — see [Bonus Subtasks](Bonus-Subtasks.md) |
| **Weather conditions** | none | Hide the chore in unsuitable weather — see [Weather-Aware Chores](Weather-Aware-Chores.md) |
| **School terms** | Always | Show the chore always, in term time only or in the school holidays only — see [School Terms](School-Terms.md) |
| **Scheduled changes** | none | Queue a field change for a future date — see [Scheduled Config Changes](Scheduled-Config-Changes.md) |
| **Visibility entity / operator / value** | none | Gate the chore on a Home Assistant entity — see [Dynamic Chore Visibility](Dynamic-Chore-Visibility.md) |

---

## Chore Pictures (v5.1.0+)

The **Picture** field takes either an icon from the list or a photograph you upload. A photo of *your* dishwasher beats a generic plate outline, and for a child who can't read yet it's the difference between recognising the task and guessing.

Upload a **JPEG, PNG or WebP**, up to **2 MB** per file and **64 MB** across all chores. The picture then replaces the icon everywhere the chore appears — the child card, the [routine card](Routine-Mode.md), the reorder card and the panel.

**How the files are handled**

- Stored locally in `taskmate_images/` beside your Home Assistant config. Nothing is uploaded anywhere.
- Served over **signed URLs**, so a dashboard renders the picture without the viewer needing a token, while an unsigned request is refused.
- Uploading is **admin-only**, even though chore editing is otherwise open to parents — it writes files to disk.
- Deleted automatically when the chore goes, or when you replace the picture. Nothing sweeps the folder, so nothing is left behind.

**Duplicated chores share one file.** A chore created with **Duplicate** points at the same image as its source. That is intentional and safe: the file is kept until the last chore using it is deleted or re-pictured (fixed in v5.1.0 — before that, removing either copy broke the other).

---

## Time of Day

| Value | When to use |
|-------|------------|
| `morning` | Chores done before school / after waking |
| `afternoon` | After school chores |
| `evening` | Before dinner / homework |
| `night` | Bedtime routine |
| `anytime` | No time restriction — always shown |

The child card can be configured to show only chores matching a specific time category. You can have multiple child cards on the same dashboard for different times of day.

---

## Room

Give a chore a **Room** (`room`) and a dashboard can show just that room's chores, such as a tablet in the bathroom that lists only bathroom chores. It's free text, up to 40 characters. The box suggests rooms you've already used, and there is no separate list to keep: a room exists as long as a chore uses it. These are TaskMate's own names, not Home Assistant areas.

To show chosen rooms, set `rooms` on the [Child](Dashboard-Cards.md#child-card), [Kiosk](Dashboard-Cards.md#kiosk-card) or [Chore Board](Dashboard-Cards.md#chore-board-card) card:

```yaml
rooms:
  - Bathroom
```

Capitals and spaces around the name don't matter, so `kitchen` matches `Kitchen`. While `rooms` is set, chores with no room are hidden on that card. Leave it out, or empty, to show everything.

A room is only a label. It doesn't change who does the chore, when it's due or what it's worth. In the admin panel the chore list shows each chore's room and can be filtered by it.

---

## Due Days

Optionally restrict a chore to specific days of the week. Valid values:

`monday` `tuesday` `wednesday` `thursday` `friday` `saturday` `sunday`

**Example:** A homework chore that only applies Monday–Friday.

How the child card handles chores not due today is controlled by the `due_days_mode` card config:

| Mode | Behaviour |
|------|-----------|
| `hide` | Chores not due today are hidden entirely (default) |
| `dim` | Chores not due today are shown greyed out and non-interactive |
| `show` | All chores shown regardless of schedule |

> Due days are picked in the chore dialog's schedule section when the schedule mode is **specific days**.

---

## Assigned To

By default, chores are assigned to **all children** — including any children you add later. To assign a chore to specific children only, select the child names during chore creation/editing.

When assigned to specific children, only those children will see the chore on their child card. New children added after the chore was created will **not** automatically see it unless you edit the chore to include them.

---

## Requires Approval

When `requires_approval` is on:

1. Child taps the chore on the child card
2. The chore shows as completed (ticked) but grayed out
3. The child's `pending_points` balance increases
4. The parent sees the completion in the Approvals card / Parent Dashboard
5. **Approve** → points move from pending to the child's balance
6. **Reject** → completion removed, no points awarded

When `requires_approval` is off:
- Points are awarded immediately on completion

---

## Daily Limit

Controls how many times a chore can be completed in a single day. Useful for:
- Chores that can be done multiple times (e.g. "Drink a glass of water" × 5)
- Preventing accidental double-completions

The child card shows `(0/5)` style progress when `daily_limit > 1`.

A [weekly target](Weekly-Targets.md) caps this in turn: today's allowance is never more than what is left in the week, so a chore with a daily limit of 5 and one tick left in its quota offers one more, not five.

---

## Weekly Target

Sets a weekly quota instead of leaving the chore owed every day it is scheduled: *"three times this week, any day"*. The chore stops being offered once the count is reached and resets on Monday.

It sits on top of the schedule rather than replacing it, so "3× a week but weekdays only" works — choose the days as usual and add a target. Full detail on [Weekly Targets](Weekly-Targets.md).

---

## Minimum Days Between Completions

Keeps goes apart: after a child completes the chore, it rests for **that child** until the set number of days later, counted in whole days from midnight. `2` means at least one day off in between, so the chore can never be done two days in a row; `3` means two days off, and so on up to `31`. `0` (the default) and `1` switch it off.

It pairs well with a [weekly target](Weekly-Targets.md): *"twice a week, on days the child picks, but not back-to-back"* is a weekly target of 2 with a minimum of 2 days between. It works with chores on set days and recurring chores, but not one-off chores, which are only done once.

- **Child card:** a resting chore is shown dimmed with *Done for now — back Thursday* (or hidden, following the card's `recurrence_done_mode` option).
- **Tomorrow tab:** a chore still resting tomorrow is left out of the preview.
- **Counts pending work:** a completion waiting for approval starts the rest, so a slow approval never opens the chore early.
- **Parents are held to it too** when completing on a child's behalf; the rest between goes is the point of the setting.
- **Logging a past day** is refused if it would sit too close to another go, before or after it.
- A resting day isn't "owed", so it never counts as a missed mandatory chore or breaks a perfect week.

---

## Difficulty Tiers

Each chore has a difficulty tier — `easy`, `medium`, or `hard` — whose multiplier scales the points it awards. Medium is the neutral baseline (×1.0) and the default, so existing chores keep their exact value. With the default multipliers (easy ×0.5, medium ×1.0, hard ×2.0), a hard 10-point chore awards 20.

Set difficulty in the chore dialog's **Difficulty** selector or via the `difficulty` field on `taskmate.add_chore`. The multipliers themselves are editable in Settings. On the child card, easy and hard chores carry an **Easy** / **Hard** badge; medium (the baseline) shows none.

See [Difficulty Tiers](Difficulty-Tiers.md) for the full breakdown.

---

## Require Photo Proof

When **Require Photo Proof** is on, the chore's completions **always** go through parent approval (even if Requires Approval is off), and any photo attached at completion is shown to the parent as a thumbnail in approvals. A photo is attached via the `photo_url` field on `taskmate.complete_chore` — typically a camera snapshot from an automation.

See [Photo Proof](Photo-Proof.md) for the full workflow.

---

## Open-Ended (v5.7.0+)

When **Open-ended (child describes it)** is on, tapping the chore opens a sheet asking the child what they did and how many points they think it was worth, instead of completing straight away. Like photo proof, these completions **always** go to a parent — the child is the one naming the price — and you set the real award when you approve.

Use it as a single standing placeholder ("Something extra") for the helpful things that were never on the list. Leave its points at 0 and raise its daily limit.

See [Open-Ended Chores](Open-Ended-Chores.md) for the full workflow.

---

## Estimated Minutes (v7.0.0)

Give a chore a rough time in **Minutes (estimate)** and the child card shows a small `~10 mins` tag on it, plus "About 25 min left" for everything still to do today. Handy for "can I go out first?" conversations. The [Insights](Insights.md) fairness report also counts these minutes, so you can see who is putting in the time, not just the number of chores. See [Estimated Minutes](Estimated-Minutes.md).

---

## Reference Photo (v7.0.0)

Upload a **Reference photo** of what the job looks like done well (a made bed, a clear table). When the child sends a photo as [proof](Photo-Proof.md), the approval shows the two side by side, so it's easy to compare. Uploaded and stored like a [chore picture](#chore-pictures-v510). See [Reference Photos](Reference-Photos.md).

---

## Quantity Chores (v7.0.0)

For "read 20 pages" or "swim 10 lengths", type the unit in **Count in (unit)**. Tapping the chore then asks the child "How many pages?" and shows what that's worth; **Points** are paid per unit, with the difficulty multiplier on top. **Most per go** caps one completion. A chore with no cap always goes to a parent for approval, because the child picked the number. Quantity chores can't be finished from the kiosk, the chore board, the sticker chart or by voice, since those can't ask how many. See [Quantity Chores](Quantity-Chores.md).

---

## Mandatory Chores

Turn on the **Mandatory chore** toggle (`mandatory`) to mark a chore as required. A **Penalty points if missed** field (`mandatory_penalty_points`) then sets the points a parent may deduct when the chore is missed. When a mandatory chore isn't completed in time, TaskMate raises a review item for the parent rather than auto-deducting — the parent chooses whether to apply the penalty.

See [Mandatory Chores](Mandatory-Chores.md) for the full workflow.

---

## Expiry Date

Any chore can carry an optional expiry date (`expires_on`, an ISO date). The chore stays active **through** the expiry date and is automatically soft-disabled the day after it passes — the midnight maintenance step disables any enabled chore whose `expires_on` is before today.

- Expiry is **inclusive on the day** — a chore with `expires_on` of `2026-07-01` is still available on 1 July and disables on 2 July.
- Soft-disable means the chore is set `enabled = false` (kept in storage for history), exactly like one-shot expiry. Leave the field blank for no expiry.
- Set it via the **Expiry date** picker in the chore dialog.

---

## Early Bonus & Late Penalty

A chore can reward promptness with a time-of-day incentive. Set an optional **Due Time** (`HH:MM`); a completion timestamped **at or before** that time earns the **Early Bonus** added to its award, and one **after** it loses the **Late Penalty**.

- Both adjustments are applied to the award value *after* the difficulty multiplier, on both completion and approval.
- The penalty never drops the award below zero.
- Leave **Due Time** blank to disable the incentive entirely (early bonus / late penalty are ignored).
- Timed chores earn by rate window, so the incentive applies the same way to their computed award.

**Example:** A "Make bed" chore worth 10 points with a due time of `08:00`, early bonus `5`, late penalty `3` — awards 15 if done by 08:00, or 7 if done later.

The child is not shown this incentive, and it is folded into the chore's points. For a bonus the child can see coming, paid as its own line, use the [Early-Bird Bonus](Early-Bird-Bonus.md) instead.

---

## Completing on Behalf of a Child

A parent can complete a chore *for* a child using the `as_parent` flag on `taskmate.complete_chore`. This **auto-approves** the completion and awards points immediately, bypassing approval — even for approval-required or photo-required chores.

```yaml
service: taskmate.complete_chore
data:
  chore_id: b3f9a12c
  child_id: a8c8376a
  as_parent: true
```

This is an admin-only action. The `as_parent` path is gated on the backend (not just hidden in the UI): user-initiated service calls must come from an admin user, and the panel/cards expose the control only to admins. Calls without a user context (automations, scripts, schedules) pass through. Normal child self-completion (with `as_parent` omitted) is unaffected.

The control is also available from the Overview tab of the [Admin Panel](Admin-Panel.md) / Parent Dashboard.

---

## Vacation / Pause Mode

You can mark date ranges as time off. During a vacation, **all chores are paused** and **streaks are frozen** — vacation days never count as missed, so a streak survives a holiday. Vacations are global (all children) and configured in Settings.

See [Vacation Mode](Vacation-Mode.md) for the full feature.

---

## Sibling Swaps

A child can ask to take over today's turn of a rotation chore from a sibling — from their child card or via a service call — subject to parent approval. On approval, today's assignment is reassigned to the requester; the underlying rotation is unchanged. Any rotation chore can be swapped (`alternating` / `random` / `balanced` / `first_come`) — not `everyone` or unassigned chores.

See [Chore Swaps](Chore-Swaps.md) for the full workflow.

---

## Cloning a Chore

Use the **Duplicate** button on a chore row in the [Admin Panel](Admin-Panel.md) to copy a chore's full configuration into a new one. The clone:

- Gets a fresh chore ID and a name suffixed with **(copy)**
- Copies all settings, including bonus subtasks (which get fresh subtask IDs)
- Starts with **clean runtime state** — nothing disabled-for, enabled, no skip/assignment/calendar-publish carry-over
- For one-shot chores, gets today's date as its new `created_date`

The source chore is left untouched. Cloning is admin-only and is recorded in the [Admin Audit Log](Admin-Audit-Log.md).

---

## Bulk Operations

From the [Admin Panel](Admin-Panel.md) Chores tab, use **Select** mode to tick multiple chores and act on them at once via the action bar:

| Action | Effect |
|--------|--------|
| **Delete** | Permanently removes the selected chores |
| **Enable** | Re-enables them and clears any per-child disabled state |
| **Disable** | Soft-disables them (kept in storage) |
| **Reassign to…** | Sets the **Assigned To** list of all selected chores to the chosen children |

To change settings on all of them, choose **Edit selected** and switch on what you want to change: points, children, schedule, time of day, room or approval. Switching on **Change room** and leaving the box empty clears the room.

Bulk actions are admin-only. Deleting asks for confirmation first.

---

## Assignment Modes

Controls how a chore is distributed when assigned to multiple children.

| Mode | Behaviour |
|------|-----------|
| `everyone` | All assigned children see the chore every day (default) |
| `alternating` | Round-robin through assigned children: each time the chore comes up, it passes to the next child. A daily chore moves on every day; a Monday/Wednesday/Friday chore moves on each of those days; a weekly chore moves on each week. Uses the rotation anchor date to determine whose turn it is. |
| `random` | Deterministic per-day random pick from the assigned pool. Stable within a day — refreshing won't change the pick. Each chore rolls independently. |
| `balanced` | Splits today's balanced-mode chores evenly across the pool so no single child gets swamped. |
| `first_come` | Competitive — the chore is shown to the whole pool and the first child to complete it wins; it then locks for everyone else for the day. With a daily limit above 1 the pool shares the limit: it stays open until it has been done that many times in total, by anyone (v7.6.0+). See [First Come First Served](Chore-Scheduling.md#first-come-first-served). |
| `unassigned` | Not auto-assigned to any child. The chore is hidden from child cards — a parent must complete it on behalf of a child via a service call or the admin panel. Use for parent-only or optional tasks. |

For `alternating` and `random` modes, an **Assignment Rotation Anchor** date is used as the starting reference point for the rotation/randomisation algorithm. An alternating chore gets today as its anchor when it is created, or when an existing chore is switched to alternating, so the first child in the list starts today (v7.7.0+). Alternating chores saved before v7.7.0 without an anchor count from a fixed date instead; they used to give the chore to the first child every day.

> **Note:** When a child's availability entity is unavailable and **Require Availability** is on, they are skipped in the rotation.

### Rotation period

*(v7.7.0)* An `alternating` chore normally passes to the next child each time it comes up. **Hand over to the next child** in the chore editor (under **Who**, shown when the assignment mode is Alternating) lets one child keep it for longer:

| Setting | Behaviour |
|---------|-----------|
| **Each time it's due** (default) | The next child each time the chore comes up |
| **Weekly** | One child has it for the whole week, every day it comes up, then it moves on. **Handover day** picks the weekday the new week starts on (Monday by default) |
| **Monthly** | One child has it for the whole month. **Handover day of the month** picks the day it moves on (1st by default; a day past the end of a shorter month means its last day) |

**Weeks per turn** / **Months per turn** stretch a turn further: 2 weeks per turn is fortnightly. The pattern works whatever the chore's own schedule is, so a family can share out daily jobs (feed the dog) and weekly ones (bins) and swap them all on the same day each week. Put them in a [task group](Task-Groups.md) with the **spread** policy and each child gets a different job, all swapping on the same day.

The period that contains the rotation anchor belongs to the first child in the list. **Start rotation with** puts a chosen child on the current period. **Skip** (`taskmate.skip_chore`) and approved swaps only change today. The next day the chore goes back to the child whose period it is.

```yaml
service: taskmate.update_chore
data:
  chore_id: 3f2a9c1b7e5d4a10
  assignment_mode: alternating
  assignment_rotation_period: week
  assignment_rotation_weekday: sunday
```

### Manual Start Override

Use `taskmate.set_chore_manual_start` to force the rotation to start with a specific child:

- **Alternating mode:** Reorders the rotation so the chosen child is first and resets the anchor to today
- **Random/Balanced modes:** Overrides today's assignment only — the deterministic algorithm takes over tomorrow

### Skip Today's Child

Use `taskmate.skip_chore` to skip today's assigned child and move to the next in the rotation:

- Only works for non-`everyone` modes with a pool of 2+ children
- The skip is ephemeral — it applies only today and resets at midnight
- Maximum skips per day = pool size − 1

### Task Groups

Related rotation chores can be coordinated using [Task Groups](Task-Groups.md) with sticky (same child) or spread (different children) policies.

### Real-time reassignment

For chores using `alternating`, `random`, or `balanced` modes with **Require Availability** enabled, TaskMate monitors the availability entity in real time. When a child's availability state changes (e.g. they leave the house and a presence sensor flips to `off`), TaskMate automatically reassigns the chore to the next available child in the pool.

- Reassignment only applies to chores that have **not** already been completed today — a chore a child has already ticked off will not move
- In `everyone` mode, availability is resolved at display time instead — unavailable children simply don't see the chore on their card
- Reassignment happens silently with no notification. The chore will appear on the newly assigned child's dashboard on next refresh (within 30 seconds)

**Recognised "available" states:** `on`, `home`, `available`, `present`, `true`. Any other state is treated as unavailable.

---

## Claim Allowance

The claim allowance is a grace period (in minutes) after the chore's time window ends. For example, if a chore is set to `morning` and the claim allowance is `15`, the child has 15 extra minutes past the morning window to complete it.

A [mandatory chore](Mandatory-Chores.md) is only recorded as missed once its claim allowance has run out too.

Default: `0` (no grace period).

> **Note:** This field is stored in the chore configuration but is not yet enforced by the backend. It is reserved for a future update.

---

## Calendar Integration

Chores can be published to one or more Home Assistant calendar entities. When configured:

- All-day events are created for each assigned child on their scheduled days
- Events are projected ahead by the configured number of days (default: **14 days**, configurable 1–90 in Settings)
- Calendar entries are idempotent — duplicates are prevented automatically
- Old entries are cleaned up before each projection

To configure: select one or more calendar entities in the chore's **Calendar Entities** field. Set the projection horizon in **Settings → Calendar Projection Days**.

---

## Completion Sound

Each chore can have its own sound that plays when it's ticked off on the child card. This overrides the card's `default_sound` setting.

Available sounds: `none`, `coin`, `levelup`, `fanfare`, `chime`, `powerup`, `undo`, `fart1`–`fart10`, `fart_random`

See [Completion Sounds](Dashboard-Cards.md#completion-sounds) for descriptions of each sound.

---

## Bulk Adding Chores

Use **Bulk add** to create several chores at once with the same settings. Enter chore names one per line or comma-separated:

```
Make Bed
Brush Teeth
Tidy Bedroom
Put Shoes Away
```

All created chores will share the same points, time of day, [room](#room), assignment, and other settings. You can edit them individually afterwards.

> **Note:** Bulk add does not support **Assignment Mode**, **Rotation Anchor**, **Require Availability**, or **Calendar Entities**. These must be configured individually after creation by editing each chore.

---

## Chore IDs

Each chore has an auto-generated 8-character ID (e.g. `b3f9a12c`). This ID is used in:
- Service calls (`taskmate.complete_chore`)
- The `assigned_to` field in child records
- Chore order lists

To find a chore's ID: Developer Tools → States → `sensor.taskmate_overview` → expand attributes → look in the `chores` array.
---

## Related

- [Chore Scheduling](Chore-Scheduling.md) — specific days, recurring, one-shot, rotation and first-come modes
- [Chore Dependencies](Chore-Dependencies.md) — lock a chore until its prerequisites are approved
- [Dynamic Chore Visibility](Dynamic-Chore-Visibility.md) — gate a chore on a Home Assistant entity state
- [Weather-Aware Chores](Weather-Aware-Chores.md) — hide outdoor chores when the weather is unsuitable
- [Reactive Chores](Reactive-Chores.md) — automation-raised chores with a deadline and a speed bonus
- [Scheduled Config Changes](Scheduled-Config-Changes.md) — queue an edit to take effect on a future date
- [Chore Roulette](Chore-Roulette.md) — spin for a random outstanding chore with a multiplier
- [Chore Auctions](Chore-Auctions.md) — let children bid the fewest points they'd do an unpopular chore for
- [Bounty Board](Bounty-Board.md) — one-off jobs at a fixed price, first to claim
- [NFC / QR Tag Completion](NFC-Tag-Completion.md) — complete a chore by scanning a tag with the companion app
- [QR Chore Sheet](QR-Chore-Sheet.md) — print a QR code for each chore to stick where it happens
- [Insights](Insights.md) — the friction report, for chores that never get done
- [Estimated Minutes](Estimated-Minutes.md), [Reference Photos](Reference-Photos.md), [Quantity Chores](Quantity-Chores.md), [Auto-Approve](Auto-Approve.md), [Sick Days](Sick-Days.md) — v7.0.0 chore features
- [Training Mode](Training-Mode.md) — the first few goes at a new chore are for learning
- [Skill Tracks](Skill-Tracks.md) — chores grouped into skills with levels, and chores that unlock at a level
- [Services](Services.md) — the full service reference

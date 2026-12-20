# Reactive Chores

A reactive chore is one raised by an automation that must be done *now*: *"the washing machine finished — empty it within 30 minutes."* It carries a deadline, an optional speed bonus, and it disappears when the moment has passed.

![The Chores tab](images/panel-chores.png)

These are created from automations rather than the panel, because the whole point is that something in the house triggered them.

---

## Creating One

Call `taskmate.add_chore` with `expires_in_minutes`:

```yaml
triggers:
  - trigger: state
    entity_id: sensor.washing_machine_status
    to: "finished"
actions:
  - action: taskmate.add_chore
    data:
      name: Empty the washing machine
      points: 10
      assigned_to: ["<child_id>"]
      requires_approval: false
      expires_in_minutes: 30
      speed_bonus_points: 5
```

| Field | Effect |
|-------|--------|
| `expires_in_minutes` | Deadline this many minutes from now. `0` means no deadline — an ordinary chore. Maximum 10080 (one week). |
| `speed_bonus_points` | Extra points awarded if the chore is completed before the deadline. |

---

## Ready-Made: When a Device Finishes

Four blueprints do the common cases for you, with nothing to write. Each one watches a sensor and raises its chore through `taskmate.add_chore`, exactly as the example above does.

| When | Chore that appears | Blueprint | |
|------|--------------------|-----------|---|
| The washing machine finishes | Hang the washing | `washer_finished.yaml` | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftempus2016%2Ftaskmate%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ftaskmate%2Fwasher_finished.yaml){ .md-button } |
| The dishwasher finishes | Unload the dishwasher | `dishwasher_finished.yaml` | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftempus2016%2Ftaskmate%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ftaskmate%2Fdishwasher_finished.yaml){ .md-button } |
| The tumble dryer finishes | Fold the laundry | `dryer_finished.yaml` | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftempus2016%2Ftaskmate%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ftaskmate%2Fdryer_finished.yaml){ .md-button } |
| A bin sensor says the bin is full | Empty the bin | `bin_full.yaml` | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftempus2016%2Ftaskmate%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ftaskmate%2Fbin_full.yaml){ .md-button } |

**Import** opens the blueprint in your own Home Assistant. If the button can't find your Home Assistant, go to **Settings → Automations & scenes → Blueprints → Import blueprint** and paste the address from the [Automations](Automations.md#importing-a-blueprint) page. They need Home Assistant 2024.10 or newer.

Then choose **Create automation** on the imported blueprint and fill it in:

| Setting | What it does |
|---------|--------------|
| **Power sensor**, **Finished when below**, **For** | The device counts as finished when its power stays below so many watts for so many minutes. A smart plug that measures power is enough. If the chore appears during a pause in the middle of a cycle, make **For** longer. |
| **Status sensor**, **Finished state** | For a device that reports what it is doing: the chore appears when the sensor shows the state you name (for example `finished`, or `on` for an on/off sensor). Look the exact state up in **Developer tools → States**. |
| **Chore to show** | The chore's name. Change it to whatever your family calls the job. |
| **Who**, **How it is shared** | The children who can do it, by name; empty means every child. *First come* gives it to the first child who takes it, *Everyone* asks each child. |
| **Points**, **Needs approval** | As for any chore. |
| **Time allowed**, **Speed bonus** | The deadline in minutes and the extra points for beating it. A time of 0 keeps the chore until the end of the day. |
| **Tell them** | Optional. Anything to run once the chore has appeared, such as a phone notification or a speaker announcement. `{{ chore_name }}` holds the chore's name. |

Pick a power sensor or a status sensor; you don't need both. The bin blueprint has a **fill level sensor** (full when above a number) in place of the power sensor.

**No second copy.** If a chore with the same name is still open (switched on, and nobody has done it yet today), the blueprint does nothing, so a sensor that flickers can't fill the card with copies. Once the chore has been done, has run out of time or has been switched off, the next finished cycle raises a fresh one. This also means a regular chore of yours with the very same name holds the blueprint back until it has been done: give the blueprint's chore its own name.

A power sensor that comes back from *unavailable* already below the level is ignored, so restarting a smart plug doesn't raise a chore.

---

## How It Works

- **A chore with a deadline is automatically one-shot.** It exists to be done now and never carries into tomorrow.
- The child card shows a live **countdown badge** — amber, turning red under five minutes — with the speed bonus displayed alongside it.
- **Beat the deadline** and `speed_bonus_points` is added on top of the normal award. This *stacks* with the early-bonus / late-penalty of `due_time` if the chore has one, and with the [Chore Roulette](Chore-Roulette.md) multiplier.
- **Miss it** and the chore disappears and is soft-disabled. The sweep runs on the 30-second poll, so a 30-minute chore doesn't sit on the card until midnight looking live.

---

## Reacting to a Miss

Expiry fires a `taskmate_chore_expired` event so an automation can nag, re-raise the chore, or just log it:

| Field | Meaning |
|-------|---------|
| `chore_id` | The chore that expired |
| `chore_name` | Its name |
| `deadline_at` | When it was due |
| `timestamp` | When the expiry was processed |

```yaml
triggers:
  - trigger: event
    event_type: taskmate_chore_expired
actions:
  - action: notify.mobile_app_phone
    data:
      message: "{{ trigger.event.data.chore_name }} wasn't done in time."
```

---

## Related

- [Chores](Chores.md) — the full list of chore fields
- [Chore Roulette](Chore-Roulette.md) — the multiplier that stacks with a speed bonus
- [Automations](Automations.md) — every TaskMate bus event, and the full blueprint list
- [Services](Services.md) — the full `taskmate.add_chore` signature
- [Routine Mode](Routine-Mode.md) — honours reactive deadlines automatically

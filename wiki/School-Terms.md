# School Terms

Enter the school holidays once. Each chore can then show **always**, in **term time only**, or in the **school holidays only**.

"Pack your school bag" has no place on the list in August, and "Tidy the garden shed" can wait for the summer. School terms let those chores come and go by themselves.

Everything here is off until you enter a holiday or choose a calendar.

---

## Setting It Up

Open the [Admin Panel](Admin-Panel.md) and go to **Settings → School terms**.

### Enter the holidays by hand

Press **Add holiday** and give each one:

| Field | Description |
|-------|-------------|
| **Name** | Optional label, such as "Christmas" |
| **Start** | First day of the holiday |
| **End** | Last day of the holiday |

Both days count as holiday. If the end is before the start, TaskMate swaps them. You can keep up to 50 holidays.

**Any day that is not inside a holiday is term time.** Weekends in a school week are term time too. Use the chore's own days (Monday to Friday) to keep a chore off the weekend.

A day begins and ends at midnight in Home Assistant's time zone.

### Or read them from a calendar

Under **Or read from a calendar**, pick one Home Assistant `calendar.*` entity, for example a school or council holiday calendar.

- Every **all-day event** on that calendar is a school holiday, for each day it covers.
- A timed event only counts for the days it covers from midnight to midnight. A two-hour parents' evening does not turn a school day into a holiday.
- Holidays from the calendar are **added to** the list you entered by hand. Use both if you like: the calendar for the main holidays, the list for an extra training day.

TaskMate reads the calendar in the background: about a minute after Home Assistant starts, then every few hours, and again whenever a holiday starts or ends on it. It keeps a copy of what it read. If the calendar is missing, unavailable or broken, your own list and the dates from the last good read keep working, and the Settings page says the calendar can't be read. Nothing waits for the calendar, and a broken calendar never stops TaskMate.

The Settings page lists the holidays it found on the calendar, so you can check it is the right one.

---

## Choosing When a Chore Shows

Open a chore in **Chores**, go to the **When** section and set **School terms**:

| Choice | The chore is on the list |
|--------|--------------------------|
| **Always** | Every day its schedule says. This is the default |
| **Term time only** | On days that are not a school holiday |
| **School holidays only** | On school holidays |

The choice works together with the chore's schedule. A chore set to Monday to Friday and **Term time only** shows on school days and never in the holidays.

One-off chores do not have this choice. They belong to their own date.

Until you have entered a holiday or chosen a calendar, the choice does nothing and the chore shows every day. This also means that deleting every holiday brings every chore back, instead of hiding the holiday chores for good.

---

## A Hidden Chore Is Not a Missed Chore

School terms use the same check as scheduling, so everything agrees. On a day a chore is hidden by its **School terms** choice:

- it is not on the child's card, the kiosk, the routine, the sticker chart, the overview or the parent dashboard
- it cannot be marked done. A tag, a button, a voice command or the `taskmate.complete_chore` action is refused, and the message (or the log, for a tag or a button) says why: the chore is for term time only, or for the school holidays only
- it is **not due**, so it never counts as missed
- a [mandatory](Mandatory-Chores.md) chore raises no miss and no penalty
- it does not break a [streak](Bonus-Points.md) or a perfect week
- it is left off the [calendar](Calendar.md), the calendar card, the [Week Planner](Week-Planner.md) and the tomorrow preview
- [Insights](Insights.md) does not expect it on those days
- no reminder is sent for it

A chore moved onto a holiday by hand (in the calendar or the planner) stays hidden if it is **Term time only**. Change the chore to **Always** if you want it that day.

This is different from [Vacation Mode](Vacation-Mode.md). A vacation pauses **every** chore and freezes streaks while the family is away. School terms only decide which chores are on the list. The two work side by side.

---

## The School Holiday Sensor

Once school terms are set up, TaskMate adds **`binary_sensor.taskmate_school_holiday`**. It is **on** during a school holiday and **off** in term time, so your own automations can use it. The sensor is only there while the feature is set up. Clear every holiday and the calendar, and it is removed again.

| Attribute | Description |
|-----------|-------------|
| `holiday_name` | Name of today's holiday (empty in term time) |
| `holiday_start` | Its first day |
| `holiday_end` | Its last day |
| `next_holiday_name` | Name of the next holiday still to come (empty if none) |
| `next_holiday_start` | Its first day |
| `next_holiday_end` | Its last day |

```yaml
automation:
  - alias: "School night reminder"
    triggers:
      - trigger: time
        at: "20:30:00"
    conditions:
      - condition: state
        entity_id: binary_sensor.taskmate_school_holiday
        state: "off"
    actions:
      - action: notify.family
        data:
          message: "School tomorrow. Bags packed?"
```

---

## Sensor Attributes

| Where | Attribute | Description |
|-------|-----------|-------------|
| `chores[]` entries | `term_mode` | `term` or `holidays`. Only on chores that have a choice set |
| `sensor.taskmate_chores` | `school_holidays` | The holiday dates as `[[start, end], ...]`, from last month onwards. Only present once school terms are set up and at least one chore uses them |

Cards do not work out today's list from these. They read the availability the backend publishes, as for every other reason a chore can be hidden. The dates are there for the calendar card, which places chores on future days.

---

## Related

- [Chore Scheduling](Chore-Scheduling.md) — the days and repeats a chore runs on
- [Vacation Mode](Vacation-Mode.md) — pause every chore while the family is away
- [Dynamic Chore Visibility](Dynamic-Chore-Visibility.md) — show a chore based on any Home Assistant entity
- [Mandatory Chores](Mandatory-Chores.md) — chores that must be done
- [Week Planner](Week-Planner.md) — plan the week in the admin panel

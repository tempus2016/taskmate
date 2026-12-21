# Green Bonus

Extra points for doing a chore while your home's electricity is "green": cheap, or coming from your own solar panels with power to spare. "Start the dishwasher now and get 4 more." You decide what green means by choosing one sensor; the chore's own points stay the same whenever it is done.

Off until you choose that sensor. With none chosen, nothing about the green bonus shows anywhere.

---

## Setting It Up

Two steps.

### 1. Choose what says "green now"

**TaskMate panel → Settings → Green window.** One source for the whole family:

| Field | Default | Description |
|-------|---------|-------------|
| **Green when** | empty | The entity that decides it. Empty = the green bonus is off |
| **Green while the reading is** | Below | Only for a number sensor: green while the reading is **Below** or **Above** the value |
| **This value** | `0` | Only for a number sensor: the value to compare with |

The source can be:

- **A binary sensor.** On = green. Use this when something else already works it out, such as a "cheap rate" sensor from your energy supplier's integration, or a template binary sensor of your own.
- **A number sensor with a value.** For example `sensor.electricity_price` **below** `0.15`, or `sensor.solar_export_power` **above** `1500`.

Below means below and above means above: a reading exactly on the value is not green.

If the sensor is unavailable, unknown or not a number, it is simply not green. Nothing breaks and no bonus is paid until it reads properly again.

### 2. Give chores a green bonus

**TaskMate panel → Chores → edit a chore → Basics**:

| Field | Default | Description |
|-------|---------|-------------|
| **Green bonus points** | `0` | The fixed bonus, 0–1000. `0` = no bonus on this chore |

The field only appears once a source is chosen in Settings. It is not shown for a [timed task](Timed-Tasks.md) or a chore with [set times](Set-Times.md), and the bonus does not apply to them.

---

## The Rules

- **What counts is when the child marks it done**, not when you approve it. TaskMate reads the sensor at that moment. A chore ticked while green and approved in the evening still earns the bonus. A chore ticked when it was not green never does.
- **Paid on approval, as its own line.** The child's history shows **Green bonus: Start the dishwasher** beside the chore's own points. A chore that needs no approval pays both at once.
- **A fixed amount.** The streak, weekend, birthday, difficulty, quality-rating and [boost](Boost-Windows.md) multipliers apply to the chore's points, not to the bonus. If you set the chore's points yourself when approving, the bonus is still paid beside them.
- **Once a day.** On a chore that can be done several times a day, only the first green completion earns it.
- **The amount is fixed when the chore is ticked.** Changing the bonus, the sensor or the value afterwards does not change what a waiting completion pays.
- **It adds to the [early-bird bonus](Early-Bird-Bonus.md).** A chore can have both; each is its own line.

It is not earned by:

- a job you [log afterwards for an earlier day](Logging-Past-Jobs.md),
- a chore the child [won at auction](Chore-Auctions.md) (that pays exactly the bid),
- a redo after a [surprise inspection](Surprise-Inspections.md) sent it back,
- a chore a parent marks as done for the whole family from the panel.

---

## What the Child Sees

While it is green, a chore with a green bonus carries a tag on the **child card** and the **kiosk**:

> 🌱 +4 now

When it stops being green, the tag goes. It also goes once the child has ticked the chore. The tag appears and goes within a moment of the sensor changing; nobody needs to reload anything.

The **chore board** shows a small **🌱 +4** next to the chore's name, with the full words in its tooltip.

The cards do not say how long the green window will last: TaskMate only knows whether it is green right now.

---

## When It's Taken Back

The bonus belongs to its completion. If that completion stops counting, the bonus goes with it:

- the child [undoes](Child-Undo-Window.md) the chore,
- you reject it after it was approved,
- you undo the approval. The completion goes back to waiting, and approving it again pays the bonus again.

It shows in the history as **Green bonus taken back: Start the dishwasher**. A child can only undo a chore while they still have the points to give back, bonus included.

The bonus line can't be undone on its own from the panel or the activity card. Undo or reject the chore instead.

---

## A Noisy Sensor

Price and power sensors report every few seconds. TaskMate only reacts when the reading crosses from green to not green or back, so a busy sensor costs it nothing.

If your sensor hovers right on the value, the tag will come and go with it. To steady it, make a template binary sensor in Home Assistant with a `delay_on` / `delay_off`, or a [Threshold helper](https://www.home-assistant.io/integrations/threshold/) with hysteresis, and choose that as the source instead.

---

## For Automations and Dashboards

Only while a source is chosen:

- `sensor.taskmate_chores` has a `green_now` attribute: `true` while the source reads green, otherwise `false`.
- Each chore in `sensor.taskmate_chores` that has a bonus carries `green_bonus_points`.

See [Sensor Reference](Sensor-Reference.md).

The bonus is set in the panel. It is not on the `taskmate.add_chore` or `taskmate.update_chore` services.

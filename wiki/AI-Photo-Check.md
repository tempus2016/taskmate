# AI Photo Check

When a chore needs a photo, Home Assistant's own AI can look at the photo first and tell you what it sees: **Looks done**, **Not sure** or **Does not look done**, with one short reason. You still decide.

The AI is an adviser. It never rejects a chore, never takes points away and never tells the child anything. It approves a chore on its own only if you switch on a separate option for that (see [Approving on its own](#approving-on-its-own)).

AI photo check is off until you switch it on, and nothing is sent anywhere until you do.

---

## What You Need

- **Home Assistant 2025.8 or newer.** TaskMate itself runs on older versions; only this feature needs the newer one.
- **An AI Task entity that accepts pictures.** These come from Home Assistant's AI integrations (for example a local model through Ollama, or a cloud one such as Google Gemini or OpenAI; which ones offer it depends on your Home Assistant version). Set one up in Home Assistant under **Settings → Devices & services**, then check it has an entity whose id starts with `ai_task.`.
- **A local media folder** in Home Assistant. Every normal install has one.

If one of these is missing, the settings are hidden and the panel tells you which one.

---

## Privacy

> While AI photo check is on, the child's photo, the chore's name and the chore's [reference photo](Reference-Photos.md) are sent to the service behind the AI entity you choose. If that is a cloud service, the photo leaves your home.

What is sent, and what is not:

| Sent | Not sent |
|------|----------|
| The child's photo | The child's name |
| The chore's name | Anything the child typed (their note or description) |
| The chore's reference photo, if it has one | The chore's description, points or history |

Nothing is sent for a chore you have not switched the check on for. If you want the photos to stay at home, choose an AI entity that runs a local model.

---

## Switching It On

**1. Pick the AI entity.** TaskMate panel → **Settings → Photo proof: AI check** → **AI entity**. Choosing one switches the feature on. **Off** switches it off again.

**2. Switch it on for each chore.** TaskMate panel → **Chores** → edit a chore → **Checking** → **AI photo check**. The chore must also have **Require photo proof** on. The switch only appears once step 1 is done.

Only an admin can change the settings in step 1. A parent who [manages chores](Parent-Access.md) can do step 2.

| Setting | Default | What it does |
|---------|---------|--------------|
| **AI entity** (`ai_photo_check_entity`) | Off | Which AI Task entity looks at the photos |
| **Approve without me when the AI says it looks done** (`ai_photo_check_auto_approve`) | Off | See [Approving on its own](#approving-on-its-own) |
| **Most checks per day** (`ai_photo_check_daily_limit`) | 20 | 1–200. After this many checks in a day, photos wait for you as normal. The settings page shows how many were used today |

---

## What You See

A child sends a photo as usual. Their chore goes to the approvals queue straight away, and you get the usual notification. A few seconds later the AI's verdict appears beside the photo:

| Chip | Meaning |
|------|---------|
| 🤖 **Looks done** | The photo clearly shows the job finished |
| 🤖 **Not sure** | The photo is unclear, shows something else, or the AI cannot tell |
| 🤖 **Does not look done** | The photo clearly shows the job is not finished |
| 🤖 **Check not available** | The check could not run. Decide as you normally would |

The chip and the reason ("Floor is clear and the bed is made.") show in the panel's approvals list, on the [Approvals Card](Approvals-Card.md) and on the [Parent Dashboard](Dashboard-Cards.md#parent-dashboard-card). The reason is written in Home Assistant's language where the AI model can manage it.

Approve and Reject work exactly as before. The chip is only advice.

The AI can be wrong. It can also be fooled: a photo of a tidy corner says nothing about the rest of the room, and an old photo looks the same as a new one.

---

## Approving on Its Own

**Settings → Photo proof: AI check → Approve without me when the AI says it looks done**

Off by default. With it on, a photo the AI calls **Looks done** is approved straight away and the points are paid, with nobody looking at it. A photo of an old photo, or of somebody else's tidy room, can still pass. Think about that before you switch it on, and leave it off for chores worth a lot.

A photo file that is the same as the reference photo, or as one handed in earlier, isn't sent to the AI. It is marked **Not sure** and waits for you.

Even with it on:

- **Not sure**, **Does not look done** and **Check not available** always wait for you;
- nothing is ever rejected;
- a chore a child is still [learning](Training-Mode.md) always waits for you;
- [open-ended chores](Open-Ended-Chores.md) and [quantity chores](Quantity-Chores.md) with no cap always wait for you, because only a parent can put a price on them.

A chore approved this way is marked `auto_approved`, and the `taskmate_chore_auto_approved` event fires with `by: ai_photo_check` (see [Automations](Automations.md)).

---

## When the Check Cannot Run

The check never holds anything up. The child's tap is saved first, and the AI is asked afterwards, in the background. If the AI gives no answer within a minute, gives an answer TaskMate does not understand, or the day's limit is used up, the chore simply waits for you with **Check not available**.

Each photo is checked once. TaskMate does not try again, and it does not check photos that were already waiting when you switched the feature on.

If the AI entity you chose is removed from Home Assistant, the settings page says so and no photos are checked until you pick another.

---

## For the Technically Curious

- The check calls Home Assistant's `ai_task.generate_data` action with the photo as an attachment and a fixed answer structure: a `verdict` that must be one of `looks_done`, `not_sure`, `not_done`, and a `reason`.
- The answer is treated as untrusted. A verdict outside those three becomes "check not available". The reason is cut to one line of at most 140 plain characters and is always shown as text.
- The instructions tell the model that the chore's name is only a label, and that any writing inside the photo is neither an instruction nor proof. This makes it harder, not impossible, for a note held up to the camera to talk the model round. It is one reason "approve on its own" is off by default.
- `ai_task` only accepts attachments from Home Assistant's media sources, so for the length of the call the photo is copied into the local media folder under a hidden folder (`.taskmate_ai_check`) with a random name. Hidden files are not listed in the media browser, and the copy is deleted as soon as the call ends.
- A completion that was checked carries `ai_verdict` and, when there is one, `ai_reason`. They appear on the waiting completion in `sensor.taskmate_pending_approvals` (`chore_completions`) and in `todays_completions`, only when set.

---

## Related

- [Photo Proof](Photo-Proof.md) — requiring a photo for a chore
- [Reference Photos](Reference-Photos.md) — the picture of the job done well, which the AI compares against
- [Auto-Approve](Auto-Approve.md) — approving chores nobody reviewed in time
- [Approvals Card](Approvals-Card.md) — where the verdict shows
- [Settings](Settings.md) — every setting

# Around the House

When a chore is approved or a reward is won, the lights you choose flash twice and a speaker says well done. You set it up in the admin panel. There is no YAML and no automation to write.

It is **off by default**. Until you switch it on, TaskMate does not touch a single light or speaker.

---

## Setting It Up

Open **Admin Panel → Settings → Around the house**. Only a Home Assistant administrator can change it.

| Setting | What it does |
|---------|--------------|
| **Light and speaker celebrations** | The main switch. Off by default. |
| **Lights** | The lights that flash. Pick as many as 20. Only lights can be chosen. |
| **Speaker** | The media player that speaks. Leave it empty if you only want lights. |
| **When** | One row for each moment, with its own switch and flash colour. |
| **Use each child's own colour** | A child who has a colour (set in the child editor) flashes in it, instead of the colour of the moment. Off by default. |
| **Not during quiet hours** | Stays silent and dark while any child is inside their quiet hours. On by default. |
| **Try it** | Runs one celebration now so you can see and hear it. |

Every change in this section saves as soon as you make it. You do not need the Save button for it.

---

## The Four Moments

| Moment | Default colour | What the speaker says |
|--------|----------------|-----------------------|
| **Chore approved** | Green | "Well done, Mia!" |
| **Badge earned** | Gold | "Well done, Mia! You earned the Tidy Star badge." |
| **Reward approved** | Purple | "Well done, Mia! You have earned a reward: Film night." |
| **Family goal reached** | Blue | "Family goal reached. Well done, everyone!" |

"Chore approved" means a parent approved it, or TaskMate approved it for you after the [auto-approve](Auto-Approve.md) time ran out. A chore that needs no approval does not flash anything when a child ticks it off. This is on purpose: a child tapping a card should not be able to set off the lights and the speaker.

If you approve several of one child's chores together, they get one celebration, not one for each chore.

---

## What Happens to the Lights

1. TaskMate asks Home Assistant to remember each light exactly as it is: on or off, brightness, colour or colour temperature, and effect.
2. The lights flash twice in the chosen colour.
3. Home Assistant puts every light back the way it was. A light that was off goes back to off.

Things worth knowing:

- A light that cannot change colour flashes at full brightness instead. A light that can only switch on and off just blinks.
- A light that is unavailable is skipped. The others still flash.
- If Home Assistant cannot remember the lights first, nothing flashes at all. TaskMate never changes a light it could not put back.
- If one step fails part-way, the lights are still put back.
- Only one celebration runs at a time, so two can never fight over the same lights. A few wait their turn. If many arrive together, the extra ones are dropped.
- A light that was off may remember the flash colour the next time you switch it on by hand. That depends on the light, not on TaskMate.

The whole thing takes about two seconds and runs in the background. Approving a chore never waits for it.

---

## What the Speaker Says

The speaker uses the same voice as [Read Aloud](Read-Aloud.md). If you have more than one text-to-speech engine, TaskMate uses the one set for Read Aloud.

The sentences are fixed and come in Home Assistant's language. The only things filled in are the child's name and the name of the badge or reward, and TaskMate reads those from its own records. Nobody can make the speaker say something else through this feature.

If the speaker cannot speak (for example, no text-to-speech engine is installed), the lights still flash. **Try it** tells you what went wrong.

---

## Quiet Hours

With **Not during quiet hours** on, nothing flashes or speaks while **any** child is inside their [quiet hours](Quiet-Hours.md). The lights and the speaker are in shared rooms, so one sleeping child is enough reason to stay quiet, whoever the celebration is for.

A celebration that is skipped is not saved up for later.

**Try it** ignores quiet hours, because you pressed it on purpose. It also works before you switch the feature on, so you can test first.

---

## Related

- [Celebrations](Celebrations.md) — the `taskmate_celebration` event, for building your own automations
- [Read Aloud](Read-Aloud.md) — the voice this feature speaks with
- [Quiet Hours](Quiet-Hours.md) — the per-child do-not-disturb window
- [Completion Sounds](Completion-Sounds.md) — the sound a card plays on a tick-off
- [Settings](Settings.md) — every other setting

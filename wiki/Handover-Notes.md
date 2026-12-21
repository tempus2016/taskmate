# Handover Notes

On a chore that passes between children, the one finishing can leave a short note for whoever has it next: *"Bin bag roll is empty, ask Dad for more."*

It is a switch on each chore, off by default. A chore that never has it switched on works exactly as before.

---

## Switching It On

1. Open the chore in the [admin panel](Admin-Panel.md) (**Chores**, then the chore).
2. Under **Who does it**, pick a way of sharing that passes the chore along: a rotation (alternating, random or balanced) or first come, first served. See [Chore Scheduling](Chore-Scheduling.md).
3. Turn on **Handover notes** and save.

The switch only shows for those ways of sharing. A chore everyone does, an unassigned chore and a [teamwork chore](Teamwork-Chores.md) have nobody "next", so they have no handover notes.

---

## Leaving a Note

When a child taps **Done** on the [child card](Dashboard-Cards.md#child-card), a small sheet asks *"Leave a note?"* with one optional box.

- Type a note and tap **Done**, or leave the box empty and tap **Done**. Either way the chore is completed as usual.
- **Cancel** closes the sheet without completing the chore.
- On an alternating rotation the box says who it is for: *"Note for Mia, who has it next"*. On the other ways of sharing nobody knows yet who is next, so it says *"whoever has it next"*.

A photo, a quantity or a checklist the chore asks for still comes first, in the same order as before.

---

## The Rules

- **One note per chore.** A new note replaces the old one.
- **Up to 140 characters of plain text.** Line breaks become spaces. Longer text is cut, not refused. This is done by TaskMate itself, so it also holds for a note sent by a service call or an automation.
- **Cleared when it has been read.** When a different child completes the chore without writing a note, the old note goes. If the child who wrote it does the chore again first, their note stays for the next child.
- **Taken back with the completion.** If the completion the note came with is undone or rejected, the note goes too.
- A note does not wait for approval. It shows as soon as the chore is ticked.

---

## Reading It

- **Child card:** the next child sees *"📝 From Mia: …"* on that chore's row while it is theirs to do. The child who wrote the note does not see it on their own card.
- **[Kiosk](Kiosk-Mode.md):** the note shows on the chore's row in the same way. The tablet only shows notes. It completes the chore with one tap and never asks for one.
- **[Pre-reader mode](Pre-Reader-Mode.md):** a picture-only card never asks for a note. A chore with a note waiting gets a 📝 on its tile, and the note is written out under the tiles, with the chore's name, for whoever is helping.
- **[Read aloud](Read-Aloud.md):** after the list of chores the speaker adds *"Mia left you a note on Take the bins out."* It says that there is a note, never what the note says: what a speaker in the house says is for parents to choose, not for a child's free text.

---

## For Parents

A note is written by one child for another, so you can always see it and take it down.

- **Activity page:** while any note is waiting, the [admin panel](Admin-Panel.md)'s **Activity** page has a **Handover notes** list: the chore, who wrote the note, the note, and a **Remove** button.
- **History:** the note stays on the completion it was written with. In **Recent activity** and in the approval queue that completion shows *"📝 Note for the next child: …"*, also after the note itself has been replaced or cleared.
- **Service:** `taskmate.clear_handover_note` removes the note on a chore. Parents only.

---

## For Automations

| What | Where |
|------|-------|
| Leave a note | `taskmate.complete_chore` with `handover_note` |
| Remove a note | `taskmate.clear_handover_note` with `chore_id` |
| The note a completion carried | `handover_note` in the `taskmate_chore_completed` event, and on that completion in `sensor.taskmate_activity`'s `recent_completions` |
| The note waiting on a chore | `handover_note` (`text`, `from`) on the chore in the chores sensor. `handover: true` marks a chore with the switch on |

Each of these is only there when there is a note. The note is not put on the [event entities](Event-Entities.md).

```yaml
service: taskmate.complete_chore
data:
  chore_id: 8a3b2c1d4e5f6789
  child_id: ef19c56175c14bd9
  handover_note: "Green bin lid is cracked"
```

---

## Related

- [Chore Scheduling](Chore-Scheduling.md)
- [Praise Notes](Praise-Notes.md)
- [Open-Ended Chores](Open-Ended-Chores.md)
- [Services](Services.md)

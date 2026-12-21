# Training Mode

The first few times a child does a new chore are for learning. Switch on **Training mode** for a chore and, for each child's first few goes:

- the child card shows a **🎓 Learning 1 of 3** tag, the chore's steps in order and the picture of the job done well;
- a grown-up always checks it, whatever the chore's approval setting says;
- a "not quite" costs nothing: no penalty, and no broken streak;
- an approval pays the chore's full points.

After the set number of approved goes, the chore behaves exactly as you set it up.

Training mode is off for every chore until you switch it on.

---

## Switching It On

**TaskMate panel → Chores → edit a chore → Checking → Training mode**

Switch it on and choose **How many times** (1 to 10, starting at 3). Chores with training on show a **🎓 Training** tag in the chore list.

Training works best together with two other chore settings:

- [Multipart chores](Multipart-Chores.md): give the chore steps and the child sees them listed under the chore while learning ("1. Scrape plates 2. Plates at the back 3. Cups on top").
- [Reference photos](Reference-Photos.md): add a picture of the job done well and the child sees it on their card while learning. (Outside training, only the parent sees it, when approving.)

Neither is required. Without them the child still gets the tag and the "A grown-up will check it with you" line.

The setting is in the panel's chore editor only (it's stored as the chore's `training_times`); the `add_chore` and `update_chore` services don't take it.

---

## What Changes While a Child Is Learning

Training is counted **per child, per chore**. Leo can be on go 2 of 3 at "Load the dishwasher" while Mia, who has done it for years, finished long ago. A child is "learning" a chore until they have had the set number of goes **approved**.

| | Normally | While learning |
|---|---|---|
| **Approval** | As the chore is set: straight away, or by a parent | Always by a parent |
| **[Auto-approve](Auto-Approve.md) timeout** | Approves a chore nobody reviewed in time | Leaves it waiting for a parent |
| **[Sibling checks](Sibling-Checks.md)** | An older child can say "looks done" | Not offered: a parent checks it |
| **Rejection of a [mandatory](Mandatory-Chores.md) chore** | Can leave a miss to review, with its penalty | Never raises a miss |
| **Streaks** | A day with nothing approved is a missed day | A day the child had a go is never a missed day, for their daily streak or the chore's [own streak](Per-Chore-Streaks.md) |
| **Points** | The chore's points | The same: full points on approval |

A few details:

- **A rejected go does not count.** Only approvals move the child from "1 of 3" to "2 of 3".
- **A parent ticking the chore for the child counts** as an approved go: you were there.
- **A day the child had a go does not add to a streak by itself.** It only stops that day from breaking one. An approval adds to the streak as usual.
- **If the child takes their own tick back** (see [Child Undo Window](Child-Undo-Window.md)), that day is treated as if they had not tried.
- **Adult profiles are never in training.** A grown-up's own completion never waits for approval.
- **Teamwork chores:** if anyone on the team is still learning, the whole team's go waits for a parent.
- **Undoing an approval** takes that go back off the count.

---

## On the Child Card

While a child is learning a chore, its row shows:

- **🎓 Learning 1 of 3**: which go this is;
- **A grown-up will check it with you**;
- the chore's steps, numbered, if it has any;
- the reference photo, if it has one.

The tag stays on the row while the go waits for approval. The extra lines disappear once the chore is ticked. After the last approved go the row looks like any other chore.

All of this appears in every card design on the child card.

---

## Starting Again

**TaskMate panel → Chores → edit the chore → Training mode → Where each child is**

The editor lists each child with how many goes are approved ("Leo: 2 of 3 approved", "Mia: finished training"). **Start again** next to a child puts them back to the first go. Use it after a long break, or when the job has changed.

Other things that change the count:

- **Raising the number** (3 to 5) puts a child who had finished back into training for the extra goes.
- **Switching training off** forgets every child's count. Switching it on again starts everyone from the first go.
- **Deleting the chore** forgets the counts too, even if you restore it from Recently deleted.

Parents who are allowed to [manage chores](Parent-Access.md) can switch training on and start it again, the same as any other chore setting.

---

## For Automations and Dashboards

The chores sensor carries a `training` attribute on a chore **only while at least one child is still learning it**:

```yaml
training:
  times: 3
  done:
    8e16ad66b23f404e: 1   # child_id: approved goes so far
  reference_image_url: /api/taskmate/image/...   # only when the chore has a reference photo
```

Only children still learning are listed under `done`. See [Sensor Attributes](Sensor-Attributes.md).

Completions made while learning fire the usual events (`taskmate_chore_completed`, `taskmate_chore_approved`, `taskmate_chore_rejected`); there are no extra events.

---

## Related

- [Chores](Chores.md) — every chore field
- [Multipart Chores](Multipart-Chores.md) — steps to tick off
- [Reference Photos](Reference-Photos.md) — a picture of the job done well
- [Auto-Approve](Auto-Approve.md) — approving chores nobody reviewed in time
- [Mandatory Chores](Mandatory-Chores.md) — chores that must be done
- [Per-Chore Streaks](Per-Chore-Streaks.md) — a streak for each chore

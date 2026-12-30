# Backup and Restore

TaskMate can export your entire setup to a single file and restore it later. Use it to keep a safety copy before big changes, to move TaskMate to another Home Assistant instance, or to recover after a mistake.

![The Settings tab](images/panel-settings.png)

Added in v4.0.0.

---

## Where to Find It

Open the **Admin Panel → Settings** tab and scroll to the **Backup & restore** section. It has two buttons:

- **Export backup** — download a backup file.
- **Restore backup** — upload a backup file and restore it.

See [Admin Panel](Admin-Panel.md) for how to open the panel.

The same section also has **Export data**, which downloads points history, chore completions or allowance payouts as a spreadsheet file. That is for reading, not restoring: see [CSV Export](CSV-Export.md).

**Import chores and rewards**, below it, adds chores or rewards from a spreadsheet file. It only adds to what you have and is not a way to restore a backup: see [CSV Import](CSV-Import.md).

---

## Exporting a Backup

Click **Export backup**. TaskMate downloads a JSON file named `taskmate-backup.json` containing a full snapshot of your setup.

### What's included

The export is a complete copy of TaskMate's stored data, including:

- Children
- Chores
- Rewards
- Penalties and bonuses
- Task groups
- Completions and reward claims
- Points transactions and pool allocations
- Badges and awarded badges
- Parent notification recipients and notification config
- Timed sessions
- The [admin audit log](Admin-Audit-Log.md)
- All settings

The file is wrapped with an export version marker (`taskmate_export_version`) and a `data` object. Treat it as private — it contains your family's full TaskMate history.

---

## Restoring a Backup

1. Click **Restore backup**.
2. Choose a previously exported `taskmate-backup.json` file.
3. Confirm the prompt.
4. **Reload the integration** afterwards so per-child entities refresh.

### Important cautions

> **Restore replaces everything.** A restore is a *full replace*, not a merge. All current TaskMate data is overwritten with the contents of the backup. This **cannot be undone** — export a fresh backup of your current setup first if you might want it back.

- Only valid TaskMate backup files are accepted; an unrecognised file is rejected with an error and nothing changes.
- After a restore, per-child entities (sensors, buttons) only refresh fully once the integration is reloaded (Settings → Devices & Services → TaskMate → Reload, or restart Home Assistant).
- Restoring a backup taken on a different Home Assistant instance brings that instance's data wholesale; notify-service names referenced by recipients may need updating to match the new host.
- **Who may do what stays with your instance, not the file.** A restore keeps your current parent list, each child's linked Home Assistant account, the "Require a linked account per child" setting, the unlock allowlist, kiosk PINs and the audit log. A child who isn't already on your instance comes back with no linked account; link them again in **Children**. This means a backup somebody else prepared can't make their account a parent or hand them a device.
- **So does where things are sent and what gets switched.** A restore keeps your parent notification recipients, each known child's notify service and adult flag, the screen-time devices and the boost wake targets. A child new to your instance arrives with no notify service and isn't an adult; set both in **Children**.
- **A backup file carries no secrets.** Kiosk PIN hashes, the calendar feed link's token and any unlock still running are left out. So is the [outgoing events](Outgoing-Events.md) setup (the webhook address and its signing secret): a restore keeps whatever this instance already has, and a new install starts with it off. After a restore, set any PINs again and, if you use the [calendar feed](Calendar.md#the-token-and-regenerating-it), click **Regenerate link** and re-subscribe.
- A record the file holds that TaskMate can't load (say, a word where a number belongs) is skipped and noted in the log; everything else is restored.

---

## Trying TaskMate Out, Then Starting Fresh

Try TaskMate for a week or two, change the chores and rewards as you go, then clear the points and history before you begin for real.

1. Open **Admin Panel → Settings → Backup & restore** and click **Start fresh…**
2. Click **Download backup** in the dialog.
3. Type the word shown and click **Clear points and history**.

Only Home Assistant admins can do this. The button stays off until you have downloaded the backup and typed the word.

### What is cleared and what stays

| Cleared | Kept |
|---|---|
| Points, levels, streaks, streak freezes and personal bests | Children and all their settings |
| Earned badges | Badges themselves |
| Completed chores, points history and missed chores | Chores, who does them and whose turn it is |
| Reward claims, savings jars, loans and money owed | Rewards, bonuses and penalties |
| Quest, challenge, season, skill and training progress | Quests, challenges and skills |
| Bounties, auctions, duels and the boss | Season packs, boost rules and boosts still to come |
| Pets, their wardrobes and screen-time balances | The pet shop and screen-time settings |
| [Recaps](Recaps.md), moods, help requests, appeals and swap requests | Days off, school terms and home/away schedules |
| Donations and points in the give jar | The give jar's causes |
| Which children have seen the [tour](Kid-Onboarding-Tour.md), so they see it again | Notifications, sounds, kiosk PINs and every other setting |

A few things are kept but put back to how they started:

- **One-off chores that were done** are back to not done. A one-off lasts one day, so it is there for the rest of today. One whose deadline or end date has passed stays off, and so do bin-day chores, shopping-list jobs and postponed copies.
- **Limited rewards** get back the stock used by approved claims. If you topped the stock up by hand during the trial, check the number.
- **Wishes** stay, with nothing saved or pledged towards them.
- **Open raffles** stay, with no tickets sold.
- **The family goal** starts again at 0.
- **Recently deleted** items can still be restored, without their old history.

Nothing counts as missed on the day you start fresh, so no child is penalised for a chore they did before you cleared it. A reward unlock that is running still ends on time. The [admin audit log](Admin-Audit-Log.md) is kept, and records who started fresh.

### Changing your mind

Restoring the backup you downloaded is the only way back. Photos children attached to chores are not in the backup file: they are deleted in the nightly tidy-up once nothing uses them.

Don't edit TaskMate's files in `.storage/` by hand. Home Assistant can overwrite the edit, and emptying the history doesn't reset the points, streaks and totals kept on each child.

---

## Tips

- Export a backup before bulk edits, before upgrading across a major version, or before experimenting with new features.
- Backups are plain JSON — keep them somewhere safe and versioned (the filename is always `taskmate-backup.json`, so rename copies you want to keep).

---

## Related

- [Admin Panel](Admin-Panel.md) — where Backup & restore lives
- [Admin Audit Log](Admin-Audit-Log.md) — included in the export
- [CSV Export](CSV-Export.md) — history as a spreadsheet file
- [CSV Import](CSV-Import.md) — chores and rewards from a spreadsheet file
- [Troubleshooting](Troubleshooting.md) — if entities don't refresh after a restore

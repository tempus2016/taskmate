# CSV Export

Download points history, chore completions, allowance payouts or the money ledger as a spreadsheet file, for the dates you choose. Use it for your own records, to add up a month in Excel or Google Sheets, or to keep history for longer than TaskMate does.

Nothing changes in TaskMate when you export. There is no setting to switch on: it is a button you press when you want a file.

---

## Where to Find It

Open the **Admin Panel → Settings** tab and scroll to **Backup & restore**. Below the backup buttons is **Export data**.

Only Home Assistant administrators can export.

---

## Downloading a File

1. **What** — choose the file: **Points history**, **Chore completions** or **Allowance payouts**. **Money ledger** is offered too while the [real-money ledger](Allowance.md#real-money-ledger) is switched on.
2. **From** and **To** — the first and last day to include. Both days are included. The form starts on this month so far. Clear a date to remove that limit.
3. **Who** — **Everyone**, or one child.
4. Click **Download CSV**.

Your browser saves a file named after what you chose, for example `taskmate-transactions-2026-11-01_to_2026-11-30.csv`. If there is nothing for those dates, TaskMate says so and no file is saved.

---

## What Is in Each File

The first line of each file names the columns. Column names, and the words in the `type` and `status` columns, are always in English so a file reads the same whoever exports it. Names of children, chores and rewards are as you typed them.

### Points history (`transactions`)

One line for everything that moved points.

| Column | What it holds |
| --- | --- |
| `date` | When it happened |
| `child` | The child's name |
| `type` | `chore` for an approved chore, `reward` for a bought reward, `wish` for a redeemed wish. For everything else, the kind of change: for example `bonus`, `penalty`, `gift_to`, `allowance_payout`, or `points_added` / `points_removed` for a change with no named kind |
| `item` | The chore or reward name, or the reason given |
| `points` | Points added, or taken away (a minus number) |

```text
date,child,type,item,points
2026-11-03T16:02,Mia,chore,Feed the cat,5
2026-11-03T18:40,Leo,reward,Ice cream,-30
```

A reward shows what it cost. If the child paid for it with points they had already set aside for that reward, setting them aside is its own earlier line, so do not add the two together.

### Chore completions (`completions`)

One line each time a chore was marked done.

| Column | What it holds |
| --- | --- |
| `date` | When the child marked it done |
| `child` | The child's name |
| `chore` | The chore's name (empty if the chore has since been deleted) |
| `status` | `approved`, or `pending` while it waits for a parent |
| `approved_at` | When it was approved |
| `points` | Points given |
| `note` | The child's note, if they wrote one |

### Allowance payouts (`payouts`)

One line per payout recorded with [Allowance](Allowance.md).

| Column | What it holds |
| --- | --- |
| `date` | When it was paid |
| `child` | The child's name |
| `points` | Points converted |
| `amount` | Money paid |
| `currency` | The currency symbol set in Settings |

### Money ledger (`ledger`)

One line per entry in the [real-money ledger](Allowance.md#real-money-ledger). The date is the day only.

| Column | What it holds |
| --- | --- |
| `date` | The day it happened |
| `child` | The child's name |
| `type` | `payout` (an allowance payout added to what is owed), `paid` (money handed over), `add` or `subtract` (a manual change) |
| `method` | `cash`, `bank` or `other`, for `paid` lines |
| `note` | The note, if one was written |
| `amount` | The change to what is owed: above zero adds to it, below zero takes it down |
| `owed` | What the child was owed once the entry was recorded |
| `currency` | The currency symbol at the time |

---

## How Far Back It Goes

The export holds what TaskMate still has stored:

- **Chore completions** are kept for the number of days set under **Settings → History & streaks → Retention** (90 unless you changed it).
- **Point changes** other than chores and rewards: the newest 200.
- **Allowance payouts**: the newest 500.
- **Money ledger**: the newest 1,000 entries.

To keep a longer record, export regularly, for example once a month with the service below.

---

## File Format

- Dates are written as `2026-11-03T16:02`, in your Home Assistant's local time.
- The file is UTF-8 with a byte-order mark, so Excel shows accented letters and other alphabets correctly when you double-click the file.
- **Formula protection.** A spreadsheet treats text that starts with `=`, `+`, `-` or `@` as a formula. So that a chore name or note cannot run as one, TaskMate puts an apostrophe (`'`) in front of any such text, and does the same inside a text where a `;`, a tab or a new line comes right before one of those characters. Numbers in the points and amount columns are left as numbers.

---

## From an Automation

The `taskmate.export_csv` service writes the same file into the `taskmate_exports` folder inside your Home Assistant config folder and gives back its path. See [Services](Services.md#taskmateexport_csv).

```yaml
# On the first of each month, save last month's points history.
automation:
  - alias: "TaskMate monthly export"
    triggers:
      - trigger: time
        at: "06:00:00"
    conditions:
      - condition: template
        value_template: "{{ now().day == 1 }}"
    actions:
      - action: taskmate.export_csv
        data:
          kind: transactions
          start_date: "{{ (now().replace(day=1) - timedelta(days=1)).replace(day=1).date() }}"
          end_date: "{{ (now().replace(day=1) - timedelta(days=1)).date() }}"
        response_variable: export
      - action: persistent_notification.create
        data:
          message: "Saved {{ export.rows }} rows to {{ export.path }}"
```

The folder is not reachable from a web browser. A file with the same name (same kind and dates) is replaced. TaskMate never deletes these files, so remove old ones yourself.

---

## Related

- [Backup and Restore](Backup-and-Restore.md) — a full copy of your setup, for restoring
- [Allowance](Allowance.md) — where payouts come from
- [Points Economy](Points-Economy.md)
- [Services](Services.md#taskmateexport_csv)

# CSV Import

Bring chores or rewards into TaskMate from a spreadsheet or from another chore app, using a CSV file. Use it to move a list you already have instead of typing every chore again.

You check every row before anything is saved. There is no setting to switch on: it is a button you press when you have a file.

---

## Where to Find It

Open the **Admin Panel → Settings** tab and scroll to **Backup & restore**. Below **Export data** is **Import chores and rewards**. Click **Import from CSV**.

Only Home Assistant administrators can import.

---

## Step 1: The File

1. **What** — choose **Chores** or **Rewards**. One file holds one or the other.
2. Click **Choose a CSV file**, or paste the text into the box. A chosen file is shown in the box, so you can correct it there before going on.
3. Click **Check the rows**.

**Download a template** saves a small example file with the right column names. Fill it in with a spreadsheet, save it as CSV, and choose it here. Delete the example rows first.

### What the File Must Look Like

- The first row holds the column names.
- Columns are separated by commas or by semicolons. Excel in many countries saves semicolons; both work.
- A value with a comma in it goes in double quotes: `"sat, sun"`.
- Up to **500 rows** and **256 KB**. Split a bigger list into several files.

A file for chores:

```text
name,points,who,how often,icon
Feed the cat,5,Mia,daily,mdi:cat
Hoover the stairs,15,Leo,"sat, sun",mdi:vacuum
Wash the car,20,,weekly,
```

A file for rewards:

```text
name,cost
Ice cream,30
Cinema trip,120
```

---

## The Columns

### Chores

Only `name` is needed. Leave any other column out, or leave a cell empty, to get the usual setting.

| Column | What to put in it | If it is empty |
| --- | --- | --- |
| `name` | The chore's name, up to 200 characters | The row is skipped |
| `points` | A whole number from 0 to 10000 | 10 points |
| `who` | A child's name as it is in TaskMate. Several children: `Mia, Leo` or `Mia & Leo`. `everyone` for all children | Everyone |
| `how often` | See the table below | Every day |
| `icon` | A Material Design icon name, such as `mdi:broom` | The chore's usual icon |

Words for `how often` (in English, capital letters or not):

| You write | The chore is set to |
| --- | --- |
| `daily`, `every day` | Every day |
| `mon`, `sat, sun`, `monday wednesday friday` | Those days of the week |
| `weekdays` | Monday to Friday |
| `weekends` | Saturday and Sunday |
| `weekly` | Recurring, once a week |
| `every 2 weeks`, `fortnightly` | Recurring, every two weeks |
| `monthly` | Recurring, once a month |
| `every 3 months`, `quarterly` | Recurring, every three months |
| `every 6 months` | Recurring, every six months |
| `every other day`, `every 10 days` | Recurring, every so many days (2 to 365) |
| `once`, `one off` | A one-off chore for today |

See [Chore Scheduling](Chore-Scheduling.md) for what each of these means.

Every imported chore needs approval, like a chore you add by hand. Change that, and anything else, in the chore editor afterwards.

### Rewards

Both columns are needed.

| Column | What to put in it |
| --- | --- |
| `name` | The reward's name, up to 200 characters |
| `cost` | A whole number from 0 to 1000000. This is the reward's fixed cost in points |

A reward with no cost, or a cost that is not a whole number (`2.5`, `1,000`, `free`), is skipped: TaskMate does not guess a price.

### Columns With Other Names

TaskMate finds a column on its own when it has one of the usual English names: for example `name`, `chore`, `task` or `title` for the name, `points` or `value` for the points, `who`, `assigned to` or `child` for the child, `how often`, `frequency` or `schedule` for how often, and `cost` or `price` for a reward's cost.

If your file uses other names, or another language, choose the columns yourself in step 2. Columns TaskMate has no use for are ignored.

---

## Step 2: Check the Rows

At the top, **Which column is which** shows the column TaskMate picked for each field. Change one and the check runs again. Choose **Not in the file** for a field your file does not have.

Below it is every row of the file, with what will happen to it:

| Tag | Meaning |
| --- | --- |
| **OK** (green) | The row will be added as it is |
| A reason (amber) | The row will be added, but something in it was put right. The tag says what |
| **Skipped** (red) | The row will not be added. The tag says why |

What gets put right:

- **Points that are not a whole number from 0 to 10000** are set to the nearest value that is, or to 10 when the cell is not a number at all.
- **A child TaskMate does not know.** If the row names other children it does know, the chore goes to them. If it names nobody TaskMate knows, the chore is added as **Unassigned**, so it does not land on every child's list. Assign it in the chore editor.
- **A "how often" that is not understood** becomes every day.
- **An icon that is not an `mdi:` name** is left off.
- **A name longer than 200 characters** is shortened.

What gets skipped:

- A row with no name.
- A chore or reward whose name **already exists** in TaskMate (capital letters do not matter). The one you have is never changed or replaced.
- A name that is **listed twice** in the file: the first one is added.
- A reward with no usable cost.

Nothing has been saved at this point. **Back** returns to the file, and closing the dialog leaves TaskMate as it was.

---

## Importing

Click **Import chores** (or **Import rewards**); the button shows how many will be added. TaskMate then lists every row again as **Added** or **Skipped** with the reason, and the totals: for example *Chores added: 3. Skipped: 1.*

The new chores and rewards are ordinary ones from then on: edit, reorder or delete them like any other. An import is recorded in the [Admin Audit Log](Admin-Audit-Log.md).

Importing the same file a second time adds nothing, because every name already exists.

---

## Good to Know

- An import only adds. It never changes or deletes a chore, a reward, a child or any points.
- Children are not created. Add your children first, so the `who` column can find them.
- The file is read as plain text. A cell that looks like a spreadsheet formula (`=SUM(...)`) is kept as the text it is and never worked out.
- To undo an import, delete the added items; deleted chores and rewards can be brought back for 7 days from [Recently Deleted](Recently-Deleted.md).
- To move a whole TaskMate setup to another Home Assistant, use [Backup & Restore](Backup-and-Restore.md) instead. To share sets of chores between families, see [Template Packs](Template-Packs.md).

---

## Related

- [CSV Export](CSV-Export.md) — history as a spreadsheet file
- [Backup & Restore](Backup-and-Restore.md) — the whole setup in one file
- [Template Packs](Template-Packs.md) — ready-made and shared sets of chores
- [Chores](Chores.md) and [Rewards](Rewards.md)

# Admin Panel

The Admin Panel is a web-based management dashboard accessible from the Home Assistant sidebar. It provides a single interface for managing all TaskMate configuration without navigating through the standard HA integration settings.

![The Today page, the panel's home since v6.0.0](images/panel-today.png)

---

## Accessing the Panel

After installing TaskMate, a **TaskMate** entry appears in the HA sidebar with the icon `mdi:checkbox-marked-circle-plus-outline`.

Click it to open the panel at `/taskmate-admin`.

> **Note:** The panel requires an **admin** HA user. Non-admin users will not see the sidebar entry.

---

## Today (v6.0.0+)

The panel opens on **Today**, a single page that shows how the day is going and everything that needs you.

- **A card per child** with today's done/total ring, their points and streak, and a **±** button to give or take points. Click a child's card to filter the whole panel to them.
- **Needs you** gathers everything waiting on a parent in one list: chore and bounty approvals, reward claims, swap requests, new wishes and open [surprise inspections](Surprise-Inspections.md). **Approve all** clears the chore approvals in one go. *(v7.3.0)* When more than one kind is waiting, chips (**Chores**, **Rewards**, **Swaps**, **Wishes**) filter the list.
- **Chore board** shows each child's chores for today, grouped by time of day and marked done, awaiting approval, to do or missed. Click a chore to open its editor. The **This week** tab shows each day's done/total.
- **Quick actions** (new chore, new bounty, give a bonus, apply a penalty) and **Recent activity**.
- **Asked for help** *(v7.0.0)* lists each open "I'm stuck" request: who, which chore, their message and when. **On my way** marks it answered, so the child's card stops saying help is on its way. See [Help Requests](Help-Requests.md).
- **Sick day** *(v7.0.0)* — the 🤒 button on each child's card gives them a sick day today (chores hidden, streak safe, no mandatory chore missed); tap it again to take it back. The card shows a **Sick day** pill, and a **Mood** pill with today's face once the child has done the [mood check-in](Mood-Check-In.md). See [Sick Days](Sick-Days.md).

When there are no children yet, Today offers **Start setup** (the [Setup Wizard](Setup-Wizard.md)) or **Add a child myself** instead.

---

## Navigation

*(v7.3.0)* A rail down the left picks a **section**, and the section's pages are tabs along the top:

| Section | Pages |
|---------|-------|
| **Today** | Today |
| **Family** | Children, Groups |
| **Earn** | Chores, [Planner](Week-Planner.md), Bounties, Auctions, Quests, Challenges, [Choice sets](Choice-Sets.md), Templates |
| **Spend** | Rewards, Wishlists, [Raffles](Raffles.md) |
| **Points** | Bonuses, Penalties, Badges |
| **Review** | Activity, Insights, Audit |
| **Settings** (the gear) | Settings, Notifications, [Help & feedback](Help-and-Feedback.md) |
| **Manual** (the book) | This documentation — see [Manual](#manual) |

A section reopens on the page you last used in it. Only **Today** shows a count on the rail: everything waiting on you is gathered there, so nothing is counted twice.

On a **phone**, the bottom bar holds **Today**, **Family**, **Earn**, **Spend** and **More**; More opens the other sections, the Manual included. The tabs row scrolls sideways and keeps the open page in view.

### Manual

*(v7.4.0)* These docs are built into the panel. **Manual** (the book at the bottom of the rail) opens them: the sections down the left, a search box above them, the page in the middle and its headings under **On this page** on wide screens. Links between pages stay in the panel; **Open on website** opens the same page here.

Every page of the panel has a **?** in its top bar. It opens the part of the manual about that page in a side panel, so you can read it next to what it describes; **Open in Manual** takes you to the full page.

The manual that ships with TaskMate matches the version you have installed, and its text works without an internet connection. Screenshots load from this website, so without a connection each one shows a short note instead. On a phone the sections fold away behind **Contents**.

### Editors open beside the page

Opening a child, chore, reward, penalty, bonus, raffle, group, quest, challenge, bounty, auction or badge opens its editor as a **side panel**. On screens 1100px and wider the page moves over to make room and stays usable, so you can click from one item to the next; the item being edited is highlighted. If you have unsaved changes, opening another item or another page asks before dropping them. On a phone the editor fills the screen, and confirmations still appear in the middle.

### Command search (Ctrl K)

Press **Ctrl K** (**⌘ K** on a Mac), or **/**, or click **Search or jump to…** in the top bar. Start typing to jump straight to any section, chore, reward, quest, challenge or child, or to run an action such as *Approve all*, *Give points*, *New chore* or *Run setup wizard*. Use the arrow keys and **Enter** to pick, **Esc** to close.

It finds each part of **Settings** too, by its heading or its description: type *allow* and **Allowance** comes up; pick it and Settings opens scrolled to that part.

![Command search](images/panel-command-search.png)

### Child quick view

Clicking a child's face in the top bar opens a side panel about them right now: points, level and streak, their [screen-time](Screen-Time-Bank.md) balance (when the bank is on), how many approvals are waiting, how many redeemed rewards they are still owed, and today's chores ticked off or pending. From there you can give or take points, filter the panel to them (**Show only …**), see their card (**View as**) or edit them. **Esc** or a click outside closes it.

### View as child

**View as** (in the quick view, or on a child's card on the Children page) shows that child's real child card inside the panel, exactly as their dashboard draws it. Pick another child, or try any [card design](Card-Design-Styles.md) from the drop-down. It is a preview: taps on it do nothing.

### Child filter

The row of faces in the top bar filters the panel to one child: open a child's quick view and choose **Show only …**. With a child picked, Today, Children, Chores, Rewards, Quests, Challenges, Bonuses, Penalties, Activity and Wishlists show only what concerns them. A banner reminds you the filter is on; **Show everyone** (or **All**) clears it.

![The Chores page filtered to one child](images/panel-child-filter.png)

### New menu

The **+ New** button in the top bar creates a chore, bounty, reward, quest, challenge, child or auction from anywhere in the panel.

---

## What You Can Do

The admin panel provides full management for every aspect of TaskMate:

### Child Management
- Add new children with name and avatar
- Edit existing children (name, avatar, availability entities)
- Show a child's **photo** from their person entity instead of an icon (v6.4.0+, see [Children](Children.md#child-photos))
- Mark a profile as an **adult** with the **Adult profile** switch (v6.4.0+, see [Adult Profiles](Adult-Profiles.md))
- **Log a past job** for a job done on an earlier day that nobody ticked (v6.4.0+, see [Logging Past Jobs](Logging-Past-Jobs.md))
- Pick each child's **Colour** (v7.0.0+), which marks their avatar and name around the panel; *Automatic* picks one from their place in the list
- Remove children
- Set a **Kiosk PIN** for the shared wall tablet (v6.0.0+, see [Kiosk Mode](Kiosk-Mode.md))
- View child stats (points, streaks, completions). *(v7.3.0)* Each child's card on the Family page shows their streak
- **Adjust points inline (v5.1.0+)** — each child card carries a row of quick buttons, **−20 −10 −5** and **+5 +10 +20** by default, plus **⋯** for a custom amount with an optional reason. Change the amounts in **Settings → Quick point amounts** (a comma-separated list, e.g. `5, 10, 20`). Every adjustment lands in the activity feed and can be undone from there.

### Chore Management
- Create chores with all configuration options
- *(v7.3.0)* Add chores from the [library](Chore-Library.md) with **📚 Library**: about 200 chores by age and category, and the ready-made packs
- *(v7.3.0)* Make a chore come up at [set times](Set-Times.md) of day, ticked off once per time
- Edit any chore field including assignment mode, scheduling, visibility, and bonus subtasks
- Configure timed task settings (rate, cap)
- Delete chores
- Reorder chores per child

#### Sorting and filtering the chore list (v7.8.0)

Click any heading in the **Earn → Chores** table to sort by it. One click sorts low-to-high (or A–Z), a second click reverses it, and a third goes back to your saved order. Name sorting ignores capitals, so two copies of the same chore end up next to each other, which makes duplicates from the wizard or the library easy to spot.

The row of filters above the table narrows the list by **Assigned** (a child, *All children* or *Unassigned*), **Period**, **Schedule** (daily, specific days, recurring, one-off), **Approval** and **Status**, plus **Room** once a chore has one. They combine, so *Morning* plus *Approval: No* shows only morning chores that don't need checking. A count shows how many chores match, and **Clear filters** resets them all. The table also has separate **Mode** (Everyone, Alternating, First come…) and **Status** (Enabled / Disabled) columns.

On a phone the headings are hidden, so the filter row has a **Sort** menu instead. Sorting and filtering only change what you see in the panel: the saved order, the cards and every child's own order stay exactly as they were.

#### Editing several chores at once (v7.8.0)

Press **Select**, tick the chores you want, and choose **Edit selected**. Each setting has its own switch: **Change points**, **Change who it's for**, **Change schedule**, **Change time of day**, **Change room** and **Change approval**. Switch on only the ones you want to change; everything else on every selected chore stays as it is. **Apply to N chores** saves them all in one go.

- **Change who it's for** replaces the children on every selected chore. Leave every child unticked for all children.
- **Change room** sets the [room](Chores.md#room). Leave the box empty to clear it.
- **Change schedule** sets either specific days of the week (none ticked = every day) or a recurrence. One-off chores need their own date, so they are still set one at a time.
- If a chore can't take the new settings (for example a team chore given a rotation it can't have), it is left unchanged and the message names it.

#### Week planner

**Earn → Planner** lays the week out in seven day columns. Drag a chore to another day to move it, hold **Alt** to copy it, drop it on a child's initial to give it to them, and press **Save week** to save every change at once. Moving a chore on set weekdays or a repeating one asks whether it's this week only or every time. On a phone it shows one day at a time with a **Move to…** menu on each chore. See [Week Planner](Week-Planner.md).

#### The chore editor (v6.0.0+)

Adding or editing a chore opens the editor as a **side panel** on the right, so the list stays visible beside it (see [Editors open beside the page](#editors-open-beside-the-page)). On a phone it fills the screen. The same editor opens from the Chores list, the Today chore board, command search and the **New** menu.

Its fields are grouped under five headings: **Basics**, **Who does it**, **When**, **Checking** and **More options**. More options holds the less-used sections: teamwork, bonus sub-tasks, NFC / QR tags, visibility and calendar, scheduled changes and weather. **Delete** sits in the footer when you're editing an existing chore, and **Esc** closes the panel. Nothing was removed from the old dialog; the fields are just grouped differently.

![The chore editor side panel](images/panel-chore-editor.png)

#### Chore row actions — kebab menu (v4.2.0+)

The **Chores** table collapses each row's per-row actions into a **⋮ kebab menu**. **Edit** stays inline; everything else lives in the menu:

- *Parent did it (no points)*: marks the chore done with no points awarded. On a chore shared by several children (everyone mode), the menu shows *Parent did it for everyone* and a *Parent did it for <child>* entry for each child, so you can clear it for one child and leave it open for the others.
- *Auction an occurrence* (v6.0.0+, see [Chore Auctions](Chore-Auctions.md))
- *Deactivate / Activate chore*
- *Skip* (rotation modes)
- *Swap* (rotation / first-come)
- *Give again…*: give one child an extra go at the chore on a day you choose, without changing its schedule. See [Week Planner](Week-Planner.md#give-again-one-extra-go).
- *Duplicate*
- *Delete*

This also fixed the wide-screen horizontal scrolling the old inline button row caused.

**v4.3.0:** the **Edit** and **⋮** controls now sit inside the pinned task-name column, so they stay reachable next to each chore's title even when a wide table scrolls horizontally — no more scrolling to the far right to reach a row's actions. In bulk-select mode the name column un-pins and the actions scroll with it.

![Chore row actions in the kebab menu](images/admin-chore-kebab.png)

### Reward Management
- Create rewards with cost, icon, and assignment
- Toggle pool mode (savings jar) per reward
- Configure jackpot rewards
- Set quantity limits and expiration dates
- *(v7.3.0)* Each ordinary reward's card shows how close every child is to it, with a tick for who can get it now ([adults](Adult-Profiles.md) are left out)
- *(v7.3.0)* Add rewards from the [library](Chore-Library.md) with **📚 Library**
- Put rewards in your own order: drag a reward card by its ⠿ handle, or use **Reorder** (arrows, for touchscreens). The rewards card then shows them in that order instead of by price
- Delete rewards (kept for 7 days in [Recently Deleted](Recently-Deleted.md))

### Bounties, Wishlists and Auctions (v6.0.0+)
- **Bounties** — post one-off jobs any eligible child can claim, and follow them through Active, Waiting approval and History. See [Bounty Board](Bounty-Board.md)
- **Wishlists** — approve or decline children's wishes, record family pledges and fulfil funded wishes. See [Wishlist](Wishlist.md)
- **Auctions** — put one day of an unpopular chore up for sealed bids. See [Chore Auctions](Chore-Auctions.md)

### Boss week
The **Boss week** block at the top of the **Challenges** tab, under **Earn**, runs the family's co-op boss.
- **Start a boss week** — name, emoji, health, first and last day, and a prize: points each, a treat, or both. One boss at a time
- **Edit** changes a boss that is waiting or being fought. Once the fight has begun its first day is fixed
- **Call it off** removes it with no prize and nothing taken; **Clear** removes a finished one
- The family follows the fight on the [Boss card](Dashboard-Cards.md#boss-card). See [Boss Week](Boss-Week.md)

### Raffles (v7.0.0+)
The **Raffles** tab, under **Spend**, lists every raffle with its ticket price, tickets bought per child and the result.
- **New raffle** — name, prize, a fixed ticket price, the most tickets per child (0 = no limit), when it is drawn, and which children may take part (empty = everyone). Once anyone has bought a ticket the price can't change
- **Draw now** picks the winner straight away instead of waiting for the draw time
- **Call off** cancels an open raffle and refunds every ticket
- Children buy tickets on the [Raffle card](Dashboard-Cards.md#raffle-card). See [Raffles](Raffles.md)

### Penalty & Bonus Management
- Create, edit, and delete penalty/bonus definitions
- *(v7.0.0)* Give a penalty a **Make it right** chore, so the child can earn some or all of it back. See [Make-It-Right Penalties](Make-It-Right-Penalties.md)
- Apply penalties and bonuses to children directly

### Task Group Management
- Create task groups with sticky or spread policy
- Select which chores belong to each group
- Edit and delete groups

### Settings
- A row of section names at the top jumps straight to each part of the page
- Change anything and a bar appears: "2 unsaved changes", with **Discard** and **Save**. Leaving Settings with unsaved changes asks first
- **Recently deleted** lists deleted chores, rewards and quests for 7 days, with **Restore**. See [Recently Deleted](Recently-Deleted.md)
- Configure all global settings:
  - Points currency name and icon
  - Weekend multiplier
  - Streak reset mode and milestones
  - Perfect week bonus
  - Notification service
  - Calendar projection days
  - History retention
  - Time-of-day boundaries (morning/afternoon/evening/night windows)
  - Default card design selector (see [Card Design Styles](Card-Design-Styles.md))
  - **Chore order on cards** (v7.8.0+) — sort every child's chores by time of day, name or date added, or keep each child's own order; plus **Sort everyone's chores once**. See [Settings → Chore Order on Cards](Settings.md#chore-order-on-cards-v780)
  - Show IDs toggle (see below)
  - **Setup wizard** (v6.0.0+) — run the guided setup again to add more. See [Setup Wizard](Setup-Wizard.md)
  - **Ready-made dashboards** (v6.3.0+) — create a Kids, Parents or Wall tablet dashboard filled in with your family. See [Ready-Made Dashboards](Ready-Made-Dashboards.md)
  - **Recaps** (v6.0.0+) — how often each child gets a Wrapped-style recap. See [Recaps](Recaps.md)
  - **Surprise inspections** (v6.0.0+) — the bonus, window and random daily pick. See [Surprise Inspections](Surprise-Inspections.md)
  - **Duels** — let children challenge each other, the largest stake, and whether a parent approves each duel; duels waiting or running are listed there with **Approve** and **Cancel and refund**. See [Sibling Duels](Sibling-Duels.md)
  - **Auto-approve after (hours)** (v7.0.0+) — approve chores nobody reviewed in time. See [Auto-Approve](Auto-Approve.md)
  - **Virtual pets** (v7.0.0+) — switch pets on and tune how they grow. See [Virtual Pets](Virtual-Pets.md)
  - **Personal weekly goals** (v7.0.0+) — let children set their own weekly target, and the bonus for reaching it. See [Weekly Goals](Weekly-Goals.md)

### Badge Management
- View built-in badge catalogue with enable/disable toggles
- Edit built-in badge settings (tier, point bonus, assignment, notify-on-earn)
- Create, edit, and delete custom badges with multi-criterion rules
- View award history with AUTO / MANUAL / SILENT source indicators
- Revoke awarded badges with automatic point bonus reversal

### Insights (v5.0.0+)
- **Fairness** — each child's share of the work over 7 / 14 / 30 days, flagged when someone is more than 15 percentage points off an even split
- **Friction** — which chores actually get done versus how often they come up, with a suggested action per chore
- **Needs attention** — chores from the last 30 days that were never done, mostly missed or mostly sent back, each with Edit, Pause, Ignore and Delete
- **Week ahead** — chores and points projected across the next 7 / 14 / 28 days, including rotation
- **Health** — configuration problems (broken dependencies, deleted children, missing entities) with a **Show me** jump to each
- **Moods** (v7.0.0) — each child's end-of-day mood check-ins, with a count of tough days. The fairness view also shows [estimated minutes](Estimated-Minutes.md) when chores have them
- **Economy** — points earned against points spent over 8 weeks, with a warning when rewards have got too cheap
- **Simulator** — how long each reward takes each child to earn, with sliders to try other chore points and completion rates. A calculator only: it saves nothing
- See [Insights](Insights.md)

### Templates (v4.0.0+)
- Browse built-in chore template packs and create chores from them
- Choose who the chores are for before creating them *(v7.5.0)*: **Assign all chores to** gives every chore in the template to the children you tap, and **Assigned to** inside each chore lets you change single chores. Leave both empty for all children
- Save your own chores as a custom template
- Export custom templates as a shareable pack, and import one somebody else made
- See [Template Packs](Template-Packs.md)

### Notification Management (v3.9.0+)
- Configure per-child notify services
- Add, edit, and delete parent recipients
- Configure the recipient routing matrix (which recipients get which notification types)
- Set per-recipient bedtime times for bedtime reminders
- Set global streak-at-risk cutoff time
- Create, edit, and delete custom scheduled notifications with day masks and recipient selection
- Send a test notification per type to verify routing (see [Notifications](Notifications.md#testing-a-notification))
- Choose how parent approvals are routed — everyone, whoever is home, or round-robin (see [Multi-Parent Approval Routing](Multi-Parent-Approval-Routing.md))

### Audit Log (v4.0.0+)
- View a record of every admin change made through the panel (who, what, when)
- See [Admin Audit Log](Admin-Audit-Log.md)

### Approval Workflows
- Approve or reject pending chore completions
- Approve or reject pending reward claims

---

## Configuration Lives in the Panel (v4.0.0+)

The deprecated **options / configure flow** (Settings → Devices & Services → TaskMate → Configure) was retired in v4.0.0. The admin panel at `/taskmate-admin` is now the sole configuration UI for day-to-day management — children, chores, rewards, task groups, settings, notifications, badges, and templates. Only the **initial setup** (points name and icon) still happens through a config flow when you first add the integration.

No data migration is needed: all TaskMate data lives in the integration's own Store, not in the config entry's options.

---

## Backup & Restore (v4.0.0+)

The **Settings** tab includes a **Backup & restore** section:

- **Export backup** downloads a full JSON snapshot of your TaskMate setup (`taskmate-backup.json`).
- **Restore backup** uploads a backup file and, after a confirmation prompt, **replaces all current data**.
- **Export data** downloads points history, chore completions or allowance payouts as a CSV file for a date range. See [CSV Export](CSV-Export.md).
- **Import chores and rewards** adds chores or rewards from a CSV file made in a spreadsheet or another chore app. You check every row before anything is saved. See [CSV Import](CSV-Import.md).

Further down, the **Outgoing events** section sends chosen events to MQTT or a webhook, for other systems to use. It has its own Save button and only an administrator can change it. See [Outgoing Events](Outgoing-Events.md).

Restoring is destructive and cannot be undone — reload the integration afterwards so per-child entities refresh. See [Backup and Restore](Backup-and-Restore.md) for full details and cautions.

---

## Custom Time-of-Day Periods (v4.0.0+)

The **Settings → Time-of-day boundaries** section lets you define your own day-part periods instead of the fixed four. You can rename the built-in periods, change their hours and icons, add as many of your own as you like (school run, bedtime, …), or reset to defaults.

- Each period needs a **name**, a **start** and **end** time, and an **icon**.
- Periods cannot **overlap**; a start must come before its end.
- A period that is still used by one or more chores **cannot be deleted** until those chores are reassigned — the panel names them.
- **Anytime** is built-in, all-day, and cannot be removed. Gaps between periods fall back to Anytime.
- Up to 24 periods are supported. The default four are Morning (06:00–12:00), Afternoon (12:00–17:00), Evening (17:00–21:00), and Night (21:00–23:59).

The label and time inputs render as native fields (v4.0.0, #397) so they work reliably across all Home Assistant versions. A chore's (or card's) `time_category` accepts any period id, plus `anytime` / `all`.

---

## Show IDs (v3.7.0+)

A toggle in the **Settings** tab that displays internal hex IDs on every entity card and row throughout the admin panel. These IDs are needed when writing automations or service calls (e.g. `taskmate.complete_chore` requires a `chore_id`).

### How to use

1. Go to the **Settings** tab in the admin panel
2. Flip the **Show IDs** toggle
3. ID badges appear immediately on all entity types:

| Tab | Where |
|-----|-------|
| Children | Below child name in card |
| Chores | Below chore name in row |
| Rewards | Below reward name in card |
| Penalties | Below penalty name in card |
| Bonuses | Below bonus name in card |
| Groups | Below group name in card |

Each badge shows the full 16-character hex ID with a copy button. Click the copy icon to copy the ID to your clipboard — a "Copied!" toast confirms.

The toggle is stored in your browser's `localStorage` — it's a per-browser preference with no backend change or restart required.

> **Tip:** You may not need to find IDs at all. Since v3.7.0, the HA automation editor shows entity names in dropdown selectors instead of blank text fields for all TaskMate service calls. See [Services — Dynamic Selectors](Services.md#dynamic-selectors-v370).

---

## Real-Time Updates

The admin panel communicates via WebSocket, so changes are reflected immediately without page refreshes. Any changes made in the panel are instantly visible on dashboard cards.

---

## Internationalisation

The admin panel is fully translated in all supported languages:

| Language | Code |
|----------|------|
| Chinese (Simplified) | `zh-Hans` |
| Danish | `da` |
| Dutch | `nl` |
| English | `en` |
| English (GB) | `en-GB` |
| French | `fr` |
| German | `de` |
| Italian | `it` |
| Japanese | `ja` |
| Korean | `ko` |
| Norwegian Bokmål | `nb` |
| Norwegian Nynorsk | `nn` |
| Polish | `pl` |
| Portuguese | `pt` |
| Portuguese (Brazil) | `pt-BR` |
| Russian | `ru` |
| Spanish | `es` |
| Swedish | `sv` |
| Turkish | `tr` |
| Ukrainian | `uk` |

The panel follows your Home Assistant language setting automatically.

---

## Panel vs Config Flow

> **Changed in v4.0.0:** The options / configure flow has been retired. The admin panel is now the only place to manage TaskMate; only the one-time initial setup uses a config flow. See [Configuration Lives in the Panel](#configuration-lives-in-the-panel-v400) above.

All management — children, chores, rewards, penalties/bonuses, task groups, settings, approvals, timed task config, badge management, notification routing, custom notifications, time-of-day boundaries, audit log, and backup & restore — happens in the admin panel.

---

## Related

- [Getting Started](Getting-Started.md) — initial setup
- [Setup Wizard](Setup-Wizard.md) — the guided setup with chores suggested by age
- [Settings](Settings.md) — all configurable settings
- [Insights](Insights.md) — fairness, friction, week-ahead, health and mood reports
- [Raffles](Raffles.md), [Help Requests](Help-Requests.md), [Sick Days](Sick-Days.md), [Home and Away](Home-and-Away.md), [Make-It-Right Penalties](Make-It-Right-Penalties.md) — v7.0.0 features run from the panel
- [Repairs & Diagnostics](Repairs-and-Diagnostics.md) — setup problems raised in Home Assistant's Settings → Repairs
- [Printable Weekly Chart](Printable-Weekly-Chart.md) — a fridge-ready A4 chore chart
- [QR Chore Sheet](QR-Chore-Sheet.md) — a printed QR code for each chore
- [Week Planner](Week-Planner.md) — drag chores between days and children for the week
- [Chore & Reward Library](Chore-Library.md) — ready-made chores and rewards to add in one go
- [Template Packs](Template-Packs.md) — export and import shareable chore-template packs
- [Admin Audit Log](Admin-Audit-Log.md) — who changed what, and when
- [Backup and Restore](Backup-and-Restore.md) — export / import your setup
- [Services](Services.md) — the WebSocket API the panel uses internally

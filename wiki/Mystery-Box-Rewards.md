# Mystery Box Rewards

A mystery box is a reward with a fixed cost and a surprise inside. You list the prizes and how likely each one is. A child pays the cost, the box opens, and they win one prize.

It is off unless you make a reward a mystery box. Every other reward works as before.

---

## How It Works

1. **The child opens a box.** On the Rewards card the reward is marked **📦 Mystery box**, and its button is the usual claim button.
2. **Home Assistant draws the prize.** The draw is made by TaskMate on your Home Assistant, never in the browser, so it cannot be changed from a tablet.
3. **The child sees what they won** on the card, straight away.
4. **You approve it** like any other reward. Every approval list names the prize, for example *Mystery box: Ice cream*. The cost is taken when you approve.
5. **You hand the prize over**, or TaskMate pays it if the prize is points back.

The cost is the reward's own cost. It is one fixed number that you set, it is the same for every child, and nothing about the draw ever changes it.

---

## Setting It Up

Open a reward in the admin panel (**Rewards**, then add or edit one) and find **📦 Mystery box**. Turn on **Make this a mystery box**, then add the prizes.

Each prize has three fields:

| Field | What it means |
|-------|---------------|
| **Prize** | What the child wins, up to 40 characters. For example *Ice cream* or *60 points back*. |
| **Chances** | A whole number from 1 to 100. A prize with 40 chances comes up eight times as often as one with 5. |
| **Points back** | Points paid to the child when you approve. Leave it at 0 for a treat you hand over yourself. |

A box needs **2 to 10 prizes**. The panel will not save a box with fewer, or with a prize that has no name or no chances, and it tells you which.

Two switches sit under the list:

- **Show children what is inside** — off by default, so the box is a surprise and the card only says how many prizes are inside. Turn it on and the card lists the prizes with **Common**, **Rare** or **Very rare** beside each one. The numbers you typed are never shown to children.
- **No repeats until every prize is won** — each child wins every prize once before any prize comes round again. The count is kept per child.

### How the words are chosen

Each prize is compared with the most likely prize in the same box:

| Compared with the most likely prize | Shown as |
|-------------------------------------|----------|
| At least half as likely | Common |
| Less than half as likely | Rare |
| Less than 15% as likely | Very rare |

So chances of 40, 40, 15 and 5 show as Common, Common, Rare and Very rare.

---

## Fair Play

**A rejected claim cannot be re-rolled.** Points are only taken when you approve, so rejecting a claim costs the child nothing. To stop a child claiming again and again until a better prize comes up, TaskMate keeps the prize it drew for that child. If they open the same box again after a rejection, they get the same prize. A fresh draw only happens once a box has been approved and paid for.

This also applies when you overturn an [appeal](Appeals.md) on a rejected box: the child gets the prize they were first shown.

**The prize is fixed when the box opens.** It is saved with the claim. If you edit the box while a claim is waiting, the child still gets the prize they were shown.

**If you remove a prize a child is holding**, their next box is a fresh draw.

---

## Points Back

A prize with points back is paid when you approve the claim:

- The box's cost is taken as normal.
- The points are added as a separate line in the child's history, *Mystery box prize: 60 points back*.
- The prize is not added to the [owed list](Reward-Fulfilment.md), because there is nothing to hand over.

Points back do not count as earned points, so they do not move levels or badges.

---

## What a Mystery Box Cannot Be

- **A jackpot.** One child opens the box and the prize is theirs. The Jackpot switch is hidden while Mystery box is on.
- **A streak freeze or a screen-time reward.** TaskMate grants those itself, so the Mystery box section is hidden on them.
- **A gift.** A box cannot be bought for a brother or sister.

It can use everything else a reward has: stock, an expiry date, a time lock, a per-child limit and a savings jar.

---

## An Empty Box

A box with no prizes that can be drawn cannot be opened. The card shows *This box is empty. Ask a parent to add prizes.* and a claim made another way (a service call, a button entity) is refused with the same reason.

The panel does not let you save an empty box, so this only happens with data restored from a backup or edited by hand.

---

## For Automations

`taskmate_reward_claimed` and `taskmate_reward_approved` carry two extra fields for a mystery box claim: `prize_name` and `prize_points`. They are absent on every other claim.

The rewards sensor adds a `mystery` field to a mystery box reward, and a `prize` field to its pending claims. See [Sensor Attributes](Sensor-Attributes.md).

---

## See Also

- [Rewards](Rewards.md) — costs, stock, expiry and the claim flow
- [Reward Fulfilment](Reward-Fulfilment.md) — the list of rewards still to hand over
- [Limits, Gifts, Ratings & Vouchers](Reward-Extras.md) — per-child limits work on a mystery box too

# Sibling Duels

One child challenges another: who finishes more chores by the end of today, or by the end of this week. Each puts the same number of points in, and the winner takes both.

Duels are **off** until a parent turns them on.

---

## Setting It Up

**Settings → Duels** in the TaskMate panel:

| Setting | What it does |
|---------|--------------|
| **Let children duel** | The switch for the whole feature. Off by default |
| **Largest stake** | The most each child can put in. 0–1000, default 20. Set it to 0 and every duel is just for fun |
| **A parent must approve each duel** | Off by default. When on, a duel both children agreed to waits for a parent before it starts |

Then add the [Duel card](Dashboard-Cards.md#duel-card) to each child's dashboard.

While any duel is waiting or running, the same section lists it with **Approve** (when it is waiting for you) and **Cancel and refund**.

---

## How a Duel Goes

1. **A child sends a challenge** from their Duel card: who, *today* or *this week*, and the stake. The challenger's stake is taken off their points straight away and held.
2. **The other child answers.** **Accept** holds their stake too and the duel starts. **No thanks** gives the challenger's stake back. The challenger can also take the challenge back while it is unanswered.
3. **If "a parent must approve each duel" is on**, the accepted duel waits for a parent. Either child can still back out while it waits.
4. **The race.** Both cards show the two scores and who is in front.
5. **The end.** At midnight the scores are compared. The winner gets both stakes as one line in their history (*"Duel won: vs Leo"*). A draw gives each child their own stake back.

A finished duel stays on the card for a day.

### When it ends

| Length | Ends |
|--------|------|
| **Today** | Midnight tonight, by Home Assistant's own time zone |
| **This week** | Midnight on Sunday night (weeks run Monday to Sunday) |

A challenge nobody answered by then, or one no parent approved, runs out and the stakes go back.

---

## What Counts

- **Only approved chores.** A chore waiting for a parent does not count until it is approved. A chore that needs no approval counts as soon as it is done.
- **Only chores done after the duel started** and before it ended. What a child did earlier that day does not count, and neither does anything done while the duel was still waiting for an answer or for a parent.
- **The same chore counts once a day.** A chore that can be done over and over (or has a quantity) adds one to the score per day, not one each time. A chore with [set times](Set-Times.md) counts once per time, so morning and evening teeth are two.
- **Bonus sub-tasks do not count.** Chores do.
- **Rejecting a chore, or undoing its approval, takes it off the score** while the duel is still running.

### If a parent has not checked everything by midnight

If either child still has a chore from the duel waiting for approval when the time is up, the result waits for it: the card says *"Time is up. Waiting for 2 chores to be checked."* The duel is settled as soon as they are approved or rejected, or after 24 hours with whatever has been approved by then.

### Once it is settled, it stays settled

Nothing is paid until the end, so there is never a prize to take back while a duel runs. After the end the result is final: undoing a chore's approval the next day changes that chore's points as usual, but not the duel.

---

## Keeping It Fair

Duels count chores, not points, so a child with far more chores on their list has more chances to score. TaskMate does three things about that:

- **The other child has to accept.** Nobody is put in a duel.
- **The same chore counts once a day**, so one easy chore done ten times cannot win a duel.
- **Parents can require approval** for every duel, and can cancel one at any time with both stakes returned.

If your children's lists are very different, a duel *for today* between chores they both have is the fairest kind. Or set the largest stake to 0 and keep duels for fun.

---

## Rules and Limits

- **One duel at a time per child**, counting a challenge that is still waiting for an answer.
- **Children only.** [Grown-up profiles](Adult-Profiles.md) and [guests](Guest-Child-Profiles.md) cannot duel.
- **A child must have the points.** The stake cannot be more than the child can spend: points already promised to a reward waiting for approval are not available.
- **Stakes are not earnings.** A stake, a returned stake and a won pot change the child's balance only. They do not count towards levels, the leaderboard, the family goal or badges.
- **A child who is away ends the duel.** If either child is on [vacation](Vacation-Mode.md) or a [sick day](Sick-Days.md) while a duel runs, it is called off and both stakes go back. A duel cannot start with a child who is away.
- **Deleting a child** calls off their duel and returns the other child's stake.
- **Turning duels off** stops new challenges. A duel already waiting or running carries on to its end.
- **A duel's points lines cannot be undone on their own.** To give the stakes back, cancel the duel.

---

## Safety

`start_duel`, `accept_duel` and `decline_duel` use the same linked-child rule as completing a chore, applied to the child who is acting: a child can only send, accept or turn down their own duel. `approve_duel` and `cancel_duel` are parent actions. See [Parent Access](Parent-Access.md).

---

## For Automations

`taskmate_duel_settled` fires when a duel ends with a result (a win or a draw) — see [Automations](Automations.md). A duel that is called off fires nothing.

The duels themselves are in the `duels` attribute of `sensor.taskmate_rewards` — see [Sensor Reference](Sensor-Reference.md). The attribute is only there while duels are on, or while one is still waiting, running or just finished.

---

## Related

- [Services](Services.md#taskmatestart_duel)
- [Duel card](Dashboard-Cards.md#duel-card)
- [Challenges](Challenges.md) — a target each child chases on their own
- [Teamwork Chores](Teamwork-Chores.md) — working together instead

# Outgoing Events

Send TaskMate events to other systems, without writing an automation. When a chore is done or approved, a reward is claimed or points change, TaskMate can publish a small JSON message over **MQTT**, post it to a **webhook**, or both.

Use it to feed Node-RED, a wall display, a home-made scoreboard, a logging service: anything that can read MQTT or receive an HTTP request.

It is off until you switch it on. Nothing is sent, and nothing is listened to, on an install that never opens this section.

---

## Where to Find It

Open the **Admin Panel → Settings** tab and scroll to **Outgoing events**. Only a Home Assistant administrator can see or change it.

1. Switch on **MQTT**, **Webhook**, or both.
2. Under **Send these**, pick the events you want.
3. Press **Save**.
4. Press **Send test** to check the other end is receiving.

This section has its own **Save** button. It is not part of the **Save settings** button at the bottom of the page.

---

## The Events

| Pick | Sent as | When |
|------|---------|------|
| **Chore done** | `chore_completed` | A child marks a chore as done |
| **Chore approved** | `chore_approved` | A chore is approved, by a parent or automatically |
| **Chore rejected** | `chore_rejected` | A parent sends a chore back |
| **Reward claimed** | `reward_claimed` | A child claims a reward |
| **Points changed** | `points_changed` | Points move for a reason that is not a chore or a reward: a bonus, a penalty, a gift between children, a surprise bonus, interest, decay or expiry |

These are the same moments as the [bus events](Automations.md#bus-events-reference) and [event entities](Event-Entities.md). Outgoing events only passes them on.

---

## MQTT

TaskMate publishes through Home Assistant's own MQTT integration, so there is no broker address or password to type here. If the MQTT integration is not set up, the switch is disabled and says so: add it under **Settings → Devices & services** first. TaskMate works the same without it.

Each event is published to `<prefix>/<event>`. The prefix is `taskmate` unless you change it, so an approved chore goes to:

```
taskmate/chore_approved
```

The prefix can use letters, numbers, `-` and `_`, with `/` between levels (for example `home/taskmate`). Messages are sent with QoS 0 and are not retained.

To watch everything: subscribe to `taskmate/#`.

---

## Webhook

TaskMate sends each event as an HTTP `POST` with a JSON body to the one address you enter.

- The address must start with `http://` or `https://`. Do not put a username or password in it.
- TaskMate waits up to **5 seconds** for an answer.
- Any `2xx` answer counts as received.
- If there is no answer, or the answer is `429` or `5xx`, TaskMate tries again: **3 tries** in all, waiting 1 second and then 4 seconds between them. After that the event is dropped and a warning is written to the Home Assistant log.
- Redirects are not followed. A `3xx` or any other `4xx` answer is final and is not tried again.
- Events are sent one at a time, in order. If the receiver is down, up to 50 events wait in line; more than that are dropped. Sending never slows TaskMate down.

Every request carries these headers:

| Header | Value |
|--------|-------|
| `Content-Type` | `application/json` |
| `User-Agent` | `TaskMate` |
| `X-TaskMate-Event` | The event, for example `chore_approved` |
| `X-TaskMate-Delivery` | A random id for this message. It stays the same across the 3 tries, so a receiver can ignore a repeat |
| `X-TaskMate-Signature` | Only when a signing secret is set. See [Checking the signature](#checking-the-signature) |

---

## What a Message Looks Like

The same JSON goes to MQTT and to the webhook. Every message has `event` and `at` (the time, ISO 8601 with the time zone).

**Chore done, approved or rejected**

```json
{
  "event": "chore_approved",
  "at": "2026-12-20T16:02:11+00:00",
  "child_id": "a1b2c3d4",
  "child": "Mia",
  "chore_id": "e5f6a7b8",
  "chore": "Feed the cat",
  "completion_id": "c9d0e1f2",
  "points": 5
}
```

`points` is what the chore is worth (`chore_completed`) or what was paid (`chore_approved`). `chore_rejected` has no `points`. `completion_id` is left out when the event has none.

**Reward claimed**

```json
{
  "event": "reward_claimed",
  "at": "2026-12-20T17:30:00+00:00",
  "child_id": "a1b2c3d4",
  "child": "Mia",
  "reward_id": "0a1b2c3d",
  "reward": "Ice cream",
  "cost": 30,
  "claim_id": "4e5f6a7b"
}
```

A reward bought as a gift for another child also has `recipient_id` and `recipient`.

**Points changed**

```json
{
  "event": "points_changed",
  "at": "2026-12-20T18:00:00+00:00",
  "child_id": "a1b2c3d4",
  "child": "Mia",
  "points": -4,
  "cause": "penalty",
  "penalty_id": "8c9d0e1f",
  "penalty": "Left the lights on"
}
```

`points` is the change: positive when the child gained points, negative when they lost them.

| `cause` | Meaning | Extra fields |
|---------|---------|--------------|
| `bonus` | A parent gave a bonus | `bonus_id`, `bonus` |
| `penalty` | A parent applied a penalty | `penalty_id`, `penalty` |
| `gift_sent` | The child gave points to a sibling | `other_child_id`, `other_child` |
| `gift_received` | The child was given points by a sibling | `other_child_id`, `other_child` |
| `surprise_bonus` | A surprise bonus landed | |
| `interest` | Savings interest was paid | |
| `decay` | Unspent points decayed | |
| `expired` | Unspent points expired | |

A gift sends two messages, one for each child.

**Test**

```json
{ "event": "test", "at": "2026-12-20T18:05:00+00:00", "test": true }
```

Published to `<prefix>/test`, and posted with `X-TaskMate-Event: test`.

### What is never sent

Messages carry ids, names and numbers only. Notes a child wrote, praise notes, rejection reasons, photos, moods and help-request messages are never included, even though some of them are on the Home Assistant bus event.

New fields may be added to a message in a later version. A receiver should ignore fields it does not know.

---

## The Signing Secret

The secret is optional. When one is set, TaskMate signs every webhook request with it, so the receiver can check the request really came from your TaskMate and was not changed on the way. Use a long random string.

- The secret is saved on your Home Assistant and **never shown again**. The panel only says that one is set.
- To change it, type a new one and press **Save**. To stop signing, press **Remove secret**, then **Save**.
- It is never written to the log, and it is not in the diagnostics download or in a [backup file](Backup-and-Restore.md).

MQTT messages are not signed: the broker's own login protects them.

### Checking the signature

The `X-TaskMate-Signature` header is `sha256=` followed by the HMAC-SHA256 of the **raw request body**, keyed with the secret, as lowercase hex.

To check it, compute the same thing over the body exactly as it arrived (before parsing the JSON) and compare.

Python:

```python
import hashlib
import hmac


def is_from_taskmate(secret: str, body: bytes, header: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header or "")
```

Node.js:

```js
const crypto = require("node:crypto");

function isFromTaskMate(secret, rawBody, header) {
  const expected = "sha256=" + crypto.createHmac("sha256", secret).update(rawBody).digest("hex");
  const a = Buffer.from(expected);
  const b = Buffer.from(header || "");
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}
```

Reject the request if the header is missing or does not match. The signature covers the body only, not the headers. So to stop a captured message being sent to you again:

- Remember the signatures you have accepted and ignore one you have seen before. Do not rely on `X-TaskMate-Delivery` for this: it is not signed, so a copy can carry a new id.
- Reject a message whose `at` is more than 30 minutes old. Keep the window that wide: a message can wait in the queue behind slow deliveries before it is sent.
- Use an `https://` address when the receiver is outside your home network.

---

## Send Test

**Send test** sends one test message to whatever is switched on **and saved**, and tells you how each one went:

- **MQTT: published** — Home Assistant's MQTT integration took the message.
- **Webhook: accepted** — the receiver took the message.
- **Webhook: answered, but did not accept the message** — something answered at the address, but did not take the message. Check the path.
- **Webhook: no answer** — nothing answered within 5 seconds, or the connection failed. Check the address and that Home Assistant can reach it.

The test tries the webhook once, not three times, so the answer comes back quickly.

---

## Privacy and Safety

- The webhook request is made by your Home Assistant server, to the address you typed. Only use an address you trust, and prefer `https://` for anything outside your home network: an `http://` address sends children's names in plain text.
- The webhook address and secret stay on this Home Assistant. A [backup file](Backup-and-Restore.md) does not contain them, and restoring a backup never changes them: after moving to a new install, set outgoing events up again.
- Every save and every test is recorded in the [audit log](Admin-Audit-Log.md), without the address or the secret.

---

## Related

- [Automations](Automations.md) — every TaskMate bus event, for automations inside Home Assistant
- [Event Entities](Event-Entities.md) — the same moments in the automation editor
- [Backup and Restore](Backup-and-Restore.md)

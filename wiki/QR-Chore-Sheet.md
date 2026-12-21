# QR Chore Sheet

Print a sheet of QR codes, one per chore, cut them out and stick each one where its chore happens: on the dishwasher, by the cat's bowl, next to the bins. Scanning a code with a phone's camera opens that chore, ready to mark done.

![A printed sheet of QR codes, one per chore](images/qr-chore-sheet.png)

---

## How It Works

```
Scan the code with the phone's camera → Home Assistant opens on your chores page → the chore is ringed → tap Done
```

Each code is a plain link into **your own** Home Assistant: the address you give, the dashboard page you choose, and the chore to point out. For example:

```
https://your-home-assistant/dashboard-kids/chores?taskmate_chore=1a2b3c4d5e6f7a8b
```

The phone's camera opens the link in the phone's web browser, not in the Home Assistant app. The first time, the browser asks for the Home Assistant login; let it stay logged in and later scans go straight to the chore.

**A scan on its own completes nothing.** Whoever scans has to be logged in to Home Assistant as themselves, and still taps **Done** on the chore. So all the usual rules apply: approval, photo proof, schedules, daily limits and who the chore belongs to.

The codes are drawn in your browser. No outside service is used, nothing about your home is sent anywhere, and the sheet prints the same with no internet.

---

## Printing a Sheet

**TaskMate panel → Chores → QR sheet**

| Field | What to put in |
|-------|----------------|
| **Home Assistant address** | The address the family's phones use to open Home Assistant. It starts out as the address you are using now. If the phones are only ever on your home Wi-Fi, the local address is fine; if they are used away from home, use your outside address. |
| **Dashboard page** | The page that has the [Child card](Dashboard-Cards.md) or the [Kiosk](Kiosk-Mode.md) on it. Open that page, and copy the part of the address after the first single slash, for example `/dashboard-kids/chores`. Your dashboards are offered as suggestions. |
| **Codes per page** | **6** large codes or **12** smaller ones on each A4 page. |
| **Chores to print** | Every enabled chore starts selected. Tap a chore to leave it off, or use **All** and **None**. |

The dialog shows an example of the link the codes will hold, so you can check it before printing. Press **Print**: the sheet opens in a new tab, and you print it from there with your browser's own print command.

The address and page are remembered in that browser for next time. They are not stored in TaskMate.

---

## What Happens on a Scan

- On the **Child card**, the scanned chore gets a coloured ring and the page scrolls to it. On a page with one Child card per child, only the cards that have that chore show the ring.
- On the **Kiosk**, the child picks their face (and types their PIN, if they have one) as usual. The scanned chore is then ringed on their screen.
- If the chore isn't on the list right now (it isn't due today, or it's already done and hidden), nothing is ringed. The page opens as normal.

The ring stays while the page is open from that link. Opening the dashboard the normal way shows it without one.

---

## QR Sheet or NFC Tags?

They work side by side, and a chore can have both.

| | QR chore sheet | [NFC / QR tags](NFC-Tag-Completion.md) |
|---|---|---|
| **A scan** | Opens the chore. The person still taps **Done**. | Completes the chore straight away. |
| **Scanned with** | The phone's ordinary camera | The Home Assistant companion app |
| **Works for** | Every chore, including photo proof, timed and open-ended ones | Chores that need nothing more than a tap |
| **Set up** | Print one sheet for all your chores | Create a tag in Home Assistant and link it to each chore |

---

## Good to Know

- **Changing your address or moving the dashboard breaks old codes.** They are only links. Print a fresh sheet afterwards.
- **Renaming a chore doesn't break its code.** The code holds the chore's ID, not its name. Deleting the chore does.
- **A very long address may not fit.** If the dialog says the link is too long, use a shorter address or page.
- **Anyone can scan a code, but it only opens your Home Assistant's login.** The code holds no password and no token.

---

## Related

- [NFC Tag Completion](NFC-Tag-Completion.md) — complete a chore by scanning a tag with the companion app
- [Kiosk Mode](Kiosk-Mode.md) — the shared wall tablet
- [Dashboard Cards](Dashboard-Cards.md) — the Child card
- [Printable Weekly Chart](Printable-Weekly-Chart.md) — a paper chart for the fridge

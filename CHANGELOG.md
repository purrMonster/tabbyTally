# Changelog

Releases of tabbyTally. Each one is an image, `ghcr.io/purrmonster/tabbytally:<version>`, for amd64 and arm64, published by
`.github/workflows/release.yml` from a `v<version>` tag, with a Compose file that starts it. The reasons behind every
change are in the [runbook](docs/processing/RUNBOOK.md).

## [0.10.1] - unreleased

- **Card statements that ICICI Bank sends by email are read.** They write their amounts in other ways than the ones from the bank's site, so the app
  opened them and then did not know them. One that was refused before is still there under Settings, Statements.
- After a card was replaced, its statement goes to the new card, not sometimes to the old one.
- An Instamart payment is sorted at once. It waited three hours for the shop's own email.

**A new look**

- **Glass panels, one light behind them, and one typeface.** By day the light is the sun and the cat is grey, by night it is a lamp and the cat is
  ginger. It follows the light or dark setting of the device.
- **The month is a cat.** On Today it grows by a day every day, with a stripe for each day that had spending. Point at a stripe, tap it or use the
  arrow keys to see the day and the amount.
- **Today asks one thing at a time**, the most serious first, and payments to sort last. One tap on a likely category answers. "Later" goes to the
  next one, and "Show everything" opens the whole pile.
- **An open payment asks one question: what was this for?** Note, name and split have a button each. The bill, the email and the history are under More.
- **What moved:** the newest payments are only in the Ledger. What is left of every limit is in Ahead, and Today names one that is nearly used up. The
  Ledger's account and category filters, "Look in all months" and the export are behind the button beside the search. Adding an entry is the plus at
  the top of every page. Signing out is under Settings, People and groups.
- The days of the Ledger no longer stay at the top while you scroll, and rows have no category icons.

The database does not change.

## [0.10.0] - 2026-12-29

**Make a copy first.** This version changes the database (migration 012), and 0.9.x does not start on it afterwards. It also has what was prepared as
0.9.1, which was never released.

**Corrections**

- **Two shops behind one hidden address are no longer taken for one.** Card alerts hide most of a UPI address, and payment services give many shops
  the same ending. Names the app gave that way are taken back, and those payments go to To sort. What somebody chose stays.
- **Swiggy Instamart is groceries, not eating out**, also when the bank writes "SWIGGY E COM".
- **Paying a card bill, moving money to yourself, and putting money into funds or a deposit are not spending.** There is a new category, Investments.
- **A loan instalment or fund payment is there every month.** Its alert has the same number each time, and the app took every later month for the first
  one again. The months that were left out are added when the app starts.
- **Today asks when one payment seems to be there twice**, once from the bank and once added by hand. Joining them keeps the bank's reference and your
  name, category and note, and can be undone.

**Your own categories and payees**

- **Bring in a list you already keep**, under Settings, Categories: payees and categories from a JSON file. You see the list first and change it, and
  nothing you chose in the app is replaced. The file is not stored.

**Bank statements**

- Under Settings, Statements, the app opens a card or account statement, checks that its lines add up to the bank's own totals, and shows what it would
  change. Then it confirms the payments it has, adds those no email told of, and fills in the shop's name where the alert hid it.
- Nothing is added twice: not from a statement for the same days, and not from an alert that comes later. A statement can be taken back.
- It reads cards of HDFC Bank, ICICI Bank and Axis Bank, and accounts of HDFC Bank and Axis Bank. Emailed statements wait for their password, which is
  used once and not kept.
- Payments in another currency get their amount in rupees from the statement.

**More emails are read**

- Payments from an Axis Bank account by UPI, and transfers from an HDFC Bank account by NetBanking. Those that wait as questions are read again.
- Receipts from Airtel, Apple and PayU give the payment its shop's name, and a category if you have one that fits.

**Messages through meowGram**

- **A message that fails is tried three more times and then stops.** Settings, Reminders says why, with a button to send it again. Before, the app went on
  for a day, up to half an hour apart, and a test message could not be sent again in all that time.
- A test message is tried again after 15, 30 and 60 seconds, a reminder after 5 minutes, half an hour and two hours.
- **Send a test message** always tries now. One that 0.9.0 left waiting can be sent again too.

## [0.9.0] - unreleased

- **Messages through meowGram come in a private chat** between you and the bot, which meowGram opens by itself. It is for everyone who signs in
  here through the same provider as in meowGram, such as Authelia, and has opened meowGram once. Nothing has to be set up for each person.
- A private message never goes to a shared room instead. If meowGram has no chat for you, Settings says so, and the next
  message is tried again.
- This needs meowGram 3.2.0. An older one refuses these messages, and Settings says that too.
- Others' messages still go to the group in `MEOWGRAM_CHANNEL`, or to the lounge.

There is no migration, so 0.8.x can still start on the same database.

## [0.8.1] - unreleased

- **Messages through meowGram can go to a group** instead of the lounge: set `MEOWGRAM_CHANNEL` to the group's id (meowGram 3.0.0 or
  later) and add the bot to that group. They still name no shop or amount, because a group's members can change. Empty keeps the lounge.

## [0.8.0] - unreleased

- **A note sorts a payment.** Write what it was for, such as "milk", or the name of one of your categories. The app sorts the payment within a
  minute, and remembers the category for that payee, so later payments go there at once and earlier ones still to sort follow.
- Notes you wrote before count too, for payments still to sort. The proposal of categories uses them as well.
- **meowGram does not ask again about a payee you have explained once,** if that was enough to sort the payment. The Reminders page still lists it.
- Fixes "from now on" when it was saved without a category: To sort was remembered as if it had been chosen.

A note that names two things, or something you have no category for, changes nothing. What you chose or put back yourself stays. It uses no
AI model, and there is no migration, so 0.7.0 can still start on the same database.

## [0.7.0] - unreleased

- **Categories from your own payments.** Once, the app proposes categories that fit what is still to sort, with the payees and totals of each.
  Rename them, untick them, add one, or move a payee. Nothing changes until you apply it. It then sorts those payments and remembers the payees.
- Payees whose name says nothing, such as a person, are listed for you to place or to leave in To sort.
- Starting categories from 0.6.1 that nothing uses can be removed at the same time. The choice is on the page.
- It is offered on Today from 5 payments to sort, until you apply it or say no. Settings, Categories opens it again.

It works from the names the bank gives and uses no AI model. What you chose or put back yourself stays. Updating changes nothing by
itself, and there is no migration, so 0.6.1 can still start on the same database.

## [0.6.1] - unreleased

Fixes payments that all stayed in To sort.

- **Everybody starts with categories:** eating out, groceries, getting around, shopping, health, pets, entertainment, travel, bills, and
  loans. Before, somebody who was added had none, so even a payment matched to its order email had nowhere to go.
- **A well-known shop that the bank names is sorted without an email,** 3 hours after the payment, so that its order email is used first
  if there is one. Only clear names count: "COLABA STORES" is not Ola.
- **"Use this name and category for this payee from now on" also sorts that payee's earlier payments** that are still to sort.

Updating gives categories to everybody who has none for spending, alone or through a group, and goes over the payments still to sort.
Somebody who has a category keeps their list as it is. What a person chose, or put back in To sort, stays. There is no migration, so
0.6.0 can still start on the same database.

## [0.6.0] - unreleased

- **Bills by hand:** add photos or PDFs to any payment, write a note, or say there is no bill. All of it is optional.
- **A Reminders page** lists the payments of the last 14 days without a bill or a note, and the limits that are passed. Today says how many.
- **Messages through meowGram,** for a payment without a bill and for a passed limit. They need a bot account on your meowGram server, and each
  person switches them on. Everybody in the lounge reads them, so they have a name and a count, never a shop or an amount.
- **Search in all months** in the ledger, by name, note, amount, account, category or reference.
- **Export** the payments between two days as a CSV file.
- Deleting an account or purging a mailbox says how many of your bills go with it.

Updating changes no payment. Those from the last 14 days without a bill or note are listed on the Reminders page, and no message is sent about
payments from before you switch messages on. The update runs migration 011, after which earlier versions do not start on the same database.

## [0.5.0] - unreleased

The pages are laid out again. The colours, the cat and what the app does stay the same.

- **Today puts what needs you first,** as one list right under the month. The limits, what is coming up and where the money
  went stand beside it. On a phone the limits take half the room they did, and the last seven days come last.
- **“To sort” is a button.** It opens those payments in the ledger. Every category under “Where it went” does the same, on
  Today and in the ledger, and the browser's back button takes the filter off again.
- **Settings is a gear at the top right,** on a phone too, so the menu holds only the pages of money. Its sections are grouped:
  mail, money, access and safety.
- **Ledger and Invoices say their name** and have the month beside it, with arrows on both sides.
- **The close button of a side panel stays in view** while the panel scrolls.
- **Sorting goes from one payment to the next.** Open one from “To sort”, choose its category, and saving opens the next. Skip
  leaves one for later.
- **Senders can be searched,** and a company that writes from several addresses is listed once.
- **Invoices are one list, newest first,** each under its shop's name, with what each shop adds up to beside it.
- **The day stays in sight** while its payments scroll.
- **Quieter type.** Fewer sizes and less bold, dates and times that do not break across lines, and no paise in totals beside the
  main one. Single payments still show them.
- Only a suspicious email or an altered record has a red background. Other warnings have a mark and a red title.

There is no migration, so the version before this one still starts on the same database.

## [0.4.0] - unreleased

- **A payment can be split** with people in your groups and with guests, equally or by exact amounts. Open the payment and
  choose "Split this payment". It can be changed or taken off later.
- **Guests:** type any name for someone without an account. Only you see your guests.
- **A Shared page** shows who owes whom, what each balance is made of, and lets you settle up. What a guest paid for you can be
  added there.
- **Paying back** is recorded by hand for cash, or by choosing the bank payment in the ledger. When both people record the
  same transfer, it counts once.
- **Only your own part of a split payment counts as spending,** in the month, the limits, the briefing and for assistants. The
  bank's amount in the ledger stays as it is. Money that pays you back is not income.
- Someone you split with sees the shop, the date, the total and their share. Your account, note, category, emails, invoice and the
  others in the split stay private.

Your share of a payment that somebody else made is on the Shared page. It enters your own spending when you pay it back.
Updating changes no payment that is already there; each can be split afterwards. The update runs migration 010, after which earlier
versions no longer start on the same database, so make a copy first.

## [0.3.0] - unreleased

- **PDF invoices are read.** When an order email or a bill has its amount only in an attached PDF, the PDF gives it, and the
  payment is matched as before. Several invoices for one payment, such as the food and the delivery, are added up.
- **An Invoices page,** by month and shop. It shows every invoice with its payment, the invoices without a payment, and the
  payments without an invoice. An invoice can be linked to a payment by hand, or marked as not an invoice.
- **The PDF stays with the payment** and can be saved from the payment or from the Invoices page.
- **Bills to pay later** are matched to a payment up to 25 days after the bill, when the bank names the same sender.
- An invoice that follows its order by up to 3 days joins the payment that the order explained.
- A PDF locked with a password, damaged or without a total is still listed, and the page says why it was not read.

Only PDFs from senders on a person's list are read, and only if the mail provider confirmed the sender. A bank's PDFs are not opened.
Updating reads the PDFs of emails that are already stored. Names, categories and links a person chose stay. The update runs
migration 009, after which earlier versions no longer start on the same database, so make a copy first.

## [0.2.0] - unreleased

- **Payments are matched to order and receipt emails by amount and time,** across all of a person's mailboxes, then named and
  sorted. It happens only when one email and one payment fit each other. The payment shows which email was used, and "This
  email is about something else" takes the match off.
- **Transfers between a person's own accounts** are recognised by the bank reference, or by amount and time.
- **Well-known shops are on the sender list** (food, groceries, rides, shopping, medicine, travel, and two payment services).
  Each can be switched off under Settings, Senders. Personal mail is still never opened.
- A shop's category comes from what the person chose for it before, or from their only category that fits, such as "Eating out"
  for Swiggy. If there is none, the payment gets the shop's name and stays in To sort.
- The history of a payment no longer shows a meaningless "category from T to o" where it was added.

Updating adds the shops for people who are already there, fetches those shops' earlier emails back to each mailbox's start
date, and goes over the payments still to sort. Names and categories a person chose stay, and so do senders they switched off.
The update runs migration 008, after which 0.1.1 no longer starts on the same database, so make a copy first.

## [0.1.1] - 2026-12-24

- **A mailbox is tried before it is saved.** "Check connection" signs in, opens the folder without changing it, and shows how
  many emails there are. If the address, server or password is wrong, it says which and saves nothing. A changed password is
  checked the same way.
- **You can see how far the reading is.** Each mailbox shows how many emails were found, checked, kept and processed, how many
  were payments, and how many wait for an answer. The page follows along while mail is being read.
- **A sync icon next to each mailbox:** syncing, failed or latest, with a line that says what it is doing.
- **Delete and purge** removes a mailbox, its password, the emails read from it and the payments that came only from them. It
  says how many first. The real mailbox is not touched.
- **Accounts and cards add themselves** when a checked bank email names one the app does not know. Each can be renamed or
  deleted. A deleted one is not added again unless its number is.
- Clearer messages when the mail server cannot be reached or the mail reader has stopped.

Updating brings all of this to what is already there: existing mailboxes get their counts, and emails that waited for an
unknown account add it. Nothing already recorded is changed. The update runs migration 007, after which 0.1.0 no longer starts
on the same database, so make a copy first.

## [0.1.0] - 2026-12-24

The first release. It has been tested with made-up people and mail only, and has not read a real mailbox yet. Versions stay
at 0.x until a month of real alerts agrees with the bank statements.

### Start it

```bash
mkdir tabbytally && cd tabbytally
curl -LO https://github.com/purrMonster/tabbyTally/releases/download/v0.1.0/compose.yaml
docker compose up -d
docker compose run --rm setup people add
```

Then open `http://localhost:8790`. Only that computer can reach it until you change the settings; `env.example` has them all.

### What it does

- **Reads bank alerts.** Several mailboxes over IMAP. It opens only emails from senders on each person's list, checks what
  the mail provider said about the sender, and reads HDFC, ICICI card and part of Axis with exact templates. Anything else
  that looks like a payment becomes a question. No language model is used.
- **Keeps a double-entry ledger.** Money is counted in whole paise, an entry that does not add up to zero is refused, and
  every change is kept in a history that shows tampering.
- **Looks ahead.** The balance of each account for the coming weeks, planned dates, and limits per week, month or year.
- **Any number of people and groups.** People are added by script. Groups share categories; nobody sees anyone else's
  accounts, payments or emails.
- **Two ways to sign in.** A username and password, Authelia or another OpenID Connect provider, or both.
- **Numbers for a daily briefing.** `GET /api/briefing` gives another program the balance, spending, what is due and the
  limits, with a key that opens nothing else.
- **An AI assistant can read it,** if a person makes a key for that under Settings, Assistants. There is an MCP server at
  `/mcp`, and the same questions as plain HTTP under `/api/v1`. It can only read, a key can be limited to totals, and every
  key ends by itself. What the assistant reads goes to the company that runs it.
- **Copies that are tried out.** `backup.sh` restores each copy in a throwaway database before calling it good. The nightly
  schedule is for a Mac and comes with the source.

### Not there yet

Bills and reminders on the phone, shared costs, statement import, search and export.

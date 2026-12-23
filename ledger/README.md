# Ledger

A mail reader that opens only listed senders, a double-entry ledger built from bank alerts, and a web app. For any number of people, in any groups they make, on one computer for now.

Status: stage 1 and the first part of the next step (balance ahead, dates, limits, nightly copies), built and tested with made-up mail. It has not yet read a real mailbox.

## Start it

You need Docker Desktop.

```bash
./start.sh
```

It opens `http://localhost:8790`. Only this computer can reach that address. `./start.sh seed.json` also loads people, groups, accounts, categories and payee names from a private file; its shape is in `src/tabby_ledger/private_import.py`. Without one, add the first person with `./people.sh add`.

## People and groups

Nobody is built in. People are added on the computer the app runs on, and sign in with a username and password:

```bash
./people.sh                              # who can sign in, and the groups
./people.sh add                          # asks for a username, a name and a password
./people.sh add asha "Asha K" --link     # prints a one-time link, so Asha chooses the password
./people.sh password asha --link         # the same for a forgotten password; without --link you type a new one
./people.sh lock asha                    # stops the sign-in, keeps the records
./people.sh group "Flat 4" asha ravi     # puts people in a group, and makes it if it is new
./people.sh rename-group "Flat 4" "Home"
./people.sh leave-group "Home" ravi
```

- A **group** is a home, a family, a trip: whatever its people call it. Someone can be in several, or in none. Under Settings, People and groups, anyone can make one, rename it, leave it, or invite others by username. An invitation gives no access until it is accepted.
- People in a group share its categories and see each other's names. They never see each other's accounts, payments, emails or limits.
- A category belongs to one group or to one person. Someone who leaves a group keeps their own copy of the categories they used, so no past payment or total changes.
- Before signing in, the app shows no names. A wrong username and a wrong password get the same answer. After five wrong tries each next one has to wait, up to an hour.
- Everyone can change their own name, colour and password in the app. A username stays as it is.

## Copies

On a Mac, `./nightly.sh on` makes a copy every night and `./nightly.sh off` stops it. `./nightly.sh now` makes one at once. The copies are in `~/Library/Application Support/tabbyTally/backups`: the newest 14, and the first of each month for a year. If the Mac was asleep or Docker was closed, the copy is made at the next chance.

Every copy is opened again in a throwaway database without network, and its records are counted against the ledger. The result is shown under Settings, Backups, and Today warns when there has been no good copy for two days. The copies are on the same disk as the ledger, so take one to another disk now and then.

`./backup.sh FOLDER` makes and checks a single copy in any folder.

To restore one, start the app on the new computer, then:

```bash
docker compose stop web worker reader
docker compose exec -T postgres pg_restore -U postgres -d tabbytally --clean --if-exists < COPY.dump
docker compose up -d
```

Mailbox passwords in a copy stay sealed. On another computer they are typed in again.

## Balance ahead, dates and limits

- **Ahead** starts from a balance you type and adds pay, bills, card bills, instalments and everyday spending day by day. The careful line counts bills before money in, uses the higher amount for a bill and the lower for income, and leaves out late income. It warns when an account that pays bills goes under the least you want to keep in it (5,000 rupees until you change it).
- A payment in the ledger within 10 days and 2% of a planned one marks it as paid. Once an account's bank emails are read, the ledger keeps its balance current.
- **Limits** are for a week, a month or a year. A monthly limit is shared out over the weeks that are left, so a costly week makes the next ones smaller. Only the person's own payments count.
- Reminders are shown on the page only.

## How an email becomes an entry

1. **Reader** (`imap-receiver`) looks at the sender and arrival date. It opens the email only if that person's list allows the sender. Senders that look like banks, cards or shops but are not listed are counted and shown to that person; personal addresses are not noted at all.
2. **Worker** checks what the person's own mail provider said about the sender. A failed check is shown as suspicious and can never become an entry.
3. It reads the text with exact templates. No language model is used. Anything it does not know, but which looks like a payment, becomes a question with a first guess filled in.
4. It writes one entry whose lines add up to zero. A second email about the same payment is attached to the first entry. Equal amounts alone never join two payments: the bank reference, or the time to the second, has to match.

Each email is one transaction, so a crash loses nothing and repeats nothing.

## What is read automatically

| Bank | Read automatically | Asked first |
|--|--|--|
| HDFC Bank | Card, UPI in and out, NACH, NetBanking, RTGS, card bill payment | Other wording |
| ICICI Bank | Card purchase, card bill payment | Other wording |
| Axis Bank | UPI in, loan payment and loan closure | Cards, and account debits |
| SBI, Federal, IndusInd, YES | Nothing yet | Everything |

The templates are in `processing/src/tabby_processing/templates.py`. New ones need real samples, which must never be committed.

## Rules the database keeps

- An entry that does not add up to zero is refused.
- Each person sees only their own accounts, entries, emails and settings, and the categories of the groups they are in.
- Reader, worker and web app have separate logins with only the rights they need. The web app cannot read a saved mailbox password; only the reader has the key.
- Changes are kept in a history where every line carries the fingerprint of the one before it, so later tampering shows.

## Compare with a statement

```bash
docker compose run --rm -T setup compare USERNAME < statement.csv
```

The CSV needs `account,date,amount` (money out negative) and may have `reference,description`. It reports found, waiting for an answer, missed, wrong amount, and only in the ledger. It changes nothing.

After adding a template: `docker compose run --rm setup read-again`.

## Tests

```bash
./test.sh
```

`./test.sh older` runs the processing and receiver suites. `./test.sh pictures FOLDER` uses the whole app in a browser on made-up mail, checks contrast, button sizes and sideways scrolling, and saves a picture of every page.

## Not here yet

Bills and pings, reminders on the phone, shared costs, search and export, statements closing the month, and hosting. A foreign-currency purchase is listed without a rupee amount, and is not in the month's total, until there is one.

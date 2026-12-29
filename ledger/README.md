# Ledger

A mail reader that opens only listed senders, a double-entry ledger built from bank alerts, and a web app. For any number of people, in any groups they make, on one computer for now.

Status: stage 1 and the first part of the next step (balance ahead, dates, limits, nightly copies), built and tested with made-up mail. It has not yet read a real mailbox.

## Start it

From a release, with nothing but Docker:

```bash
mkdir tabbytally && cd tabbytally
curl -LO https://github.com/purrMonster/tabbyTally/releases/latest/download/compose.yaml
docker compose up -d                       # downloads the image and starts the app
docker compose run --rm setup people add   # adds the first person
```

Then open `http://localhost:8790`. The release also has `people.sh` and `backup.sh`, which go in the same folder and are used as described below, and `env.example`.

From this repository, on a computer with Docker Desktop:

```bash
./start.sh
```

It opens `http://localhost:8790`. Only this computer can reach that address. `./start.sh seed.json` also loads people, groups, accounts, categories and payee names from a private file; its shape is in `src/tabby_ledger/private_import.py`. Without one, add the first person with `./people.sh add`.

## People and groups

Nobody is built in. People are added on the computer the app runs on, and sign in with a username and password, through Authelia, or either (see [Signing in](#signing-in)):

```bash
./people.sh                              # who can sign in, and the groups
./people.sh add                          # asks for a username, a name and a password
./people.sh add asha "Asha K" --link     # prints a one-time link, so Asha chooses the password
./people.sh password asha --link         # the same for a forgotten password; without --link you type a new one
./people.sh add ravi Ravi --oidc         # no password: Ravi signs in through Authelia, where his username is ravi too
./people.sh oidc asha                    # lets Asha use Authelia as well as her password; --off stops it
./people.sh briefing-key asha            # a key for another program: the briefing numbers only (see below); --off stops it
./people.sh lock asha                    # stops every way in, keeps the records
./people.sh group "Flat 4" asha ravi     # puts people in a group, and makes it if it is new
./people.sh rename-group "Flat 4" "Home"
./people.sh leave-group "Home" ravi
```

- A **group** is a home, a family, a trip: whatever its people call it. Someone can be in several, or in none. Under Settings, People and groups, anyone can make one, rename it, leave it, or invite others by username. An invitation gives no access until it is accepted.
- People in a group share its categories, see each other's names, and can split payments with each other. They never see each other's accounts, emails or limits, and of a payment only what [Shared costs](#shared-costs) says.
- A category belongs to one group or to one person. Someone who leaves a group keeps their own copy of the categories they used, so no past payment or total changes.
- Before signing in, the app shows no names. A wrong username and a wrong password get the same answer. After five wrong tries each next one has to wait, up to an hour.
- Everyone can change their own name and colour in the app, and their password if they have one. A username stays as it is.

## Signing in

There are two ways, and either can be switched off. The settings go in a file called `.env` in this folder; [`.env.example`](.env.example) has them all. Run `docker compose up -d` after a change.

| Setting | What it does | Without it |
|--|--|--|
| `WEB_URL` | The address people open. With `https` the cookies are marked secure | `http://localhost:8790` |
| `PASSWORD_SIGN_IN` | `0` switches off usernames and passwords | On |
| `OIDC_ISSUER` | The address of Authelia, or of another OpenID Connect provider. Switches that way on | Off |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | The app's own login at the provider | `tabbytally`, and no secret |
| `OIDC_NAME` | The name on the button | `Authelia` |
| `OIDC_SIGNUP` | `1` makes an empty account for everyone the provider lets in | Only people added with `people.sh` |

On a server, two more settings of the web service help. They are not in `compose.yaml`; a stack of your own sets them:

| Setting | What it does | Without it |
|--|--|--|
| `ALSO_CALLED` | Other names the app answers to, with spaces between, such as `tabbytally` for a container next to it | Only `WEB_URL`'s name and localhost |
| `BACKUPS_BY` | Who makes the copies there, in words for the page. Today stops asking for `backup.sh`'s own | The app expects `backup.sh` |

The app does not start when both ways are off, or when `OIDC_ISSUER` is set without a secret. Without Compose, the image also takes `OIDC_CLIENT_SECRET_FILE`, the path of a file with the secret.

**The client in Authelia.** Make the secret with `authelia crypto hash generate pbkdf2 --variant sha512 --random --random.length 72`. Authelia keeps the hash, the app gets the secret itself.

```yaml
- client_id: 'tabbytally'
  client_name: 'tabbyTally'
  client_secret: '${TABBYTALLY_OIDC_CLIENT_SECRET_HASH}'
  public: false
  authorization_policy: 'household'
  require_pkce: true
  pkce_challenge_method: 'S256'
  redirect_uris:
    - 'https://tabbytally.${DOMAIN}/api/oidc/callback'
  scopes: ['openid', 'profile']
  response_types: ['code']
  grant_types: ['authorization_code']
  access_token_signed_response_alg: 'none'
  userinfo_signed_response_alg: 'none'
  token_endpoint_auth_method: 'client_secret_basic'
```

Who may use the app is decided twice: Authelia's policy says who gets through, and the app lets in only people it knows, unless `OIDC_SIGNUP` is `1`.

- The first time, a person marked with `--oidc` is found by username. From then on only that account at the provider opens their records, even if a username changes there or is given to someone else.
- A username alone never opens an existing person's records. Someone at the provider with the same username as a person here is turned away until the script connects the two.
- A sign-in through the provider lasts a week, one with a password a month. Removing someone at the provider does not end a sign-in that is already open; `./people.sh lock` does, at once.
- Signing out leaves the app only, not the provider.

## Assistants and programs

An AI assistant, or a program of your own, can read one person's ledger and answer questions such as "why was this month more expensive?". Nothing is open until that person makes a key under Settings, Assistants.

- **It only reads.** Each question runs in a transaction that PostgreSQL itself keeps read-only, as the person who made the key.
- **Two sizes of key.** *Totals only* gives sums, limits, balances and the names of accounts and categories. *Totals and single payments* adds payees, notes and planned dates. Neither gives emails, email addresses, passwords, account numbers or bank references.
- **It ends.** After 30, 90 or 365 days, when it is removed, or when the person changes their password, signs out everywhere or is locked. The app keeps a fingerprint of the key, not the key.
- **What an assistant reads leaves this computer.** It goes to the company that runs the model. A model running on your own machine keeps it at home.
- Payees and notes come from emails, so somebody else can choose their words. The server tells assistants to treat them as information, but no such rule is certain. Be careful with an assistant that can also send or buy things.

For Claude Code, the page shows this command with the key filled in:

```bash
claude mcp add --transport http tabbytally http://localhost:8790/mcp --header "Authorization: Bearer KEY"
```

Other MCP clients need the same address and header. Connectors added on claude.ai are called from Anthropic's servers, so they cannot reach an address that only your own network can, and they usually expect OAuth, which this does not have.

| Question | Answers |
|--|--|
| `overview` | Today's date, this month so far, how complete the records are, and the names to use in the other questions |
| `totals` | Spending or money in, by category, payee, account, month, week, weekday or day |
| `compare` | What changed between two periods, largest first |
| `payments` | Single payments, by words, category, account or amount |
| `repeats` | Payees paid at a steady rhythm, and what they cost in a year |
| `limits` | What is used and left of each limit |
| `balance_ahead` | Where each balance is heading, and when one goes too low |

The same over HTTP, with amounts as text in rupees:

```bash
curl -H "Authorization: Bearer KEY" "http://localhost:8790/api/v1/totals?from_date=2027-01-01&to_date=2027-01-31&by=category"
```

The sums are made by the database, so an assistant does not have to add anything up. Both ways use [`insights.py`](src/tabby_ledger/insights.py).

## The image, updates and releases

`ghcr.io/purrmonster/tabbytally:VERSION` is one image for everything except the database, for amd64 and arm64. There is no `latest`. In this repository, [`compose.override.yaml`](compose.override.yaml) makes Compose build it from the source instead of downloading it.

The services do not run as root, except for the two short steps that make keys and prepare the database, and the ones that keep running need no writable disk apart from `/tmp`. The web app listens on 8790, and `/api/health` answers only when the database does too.

[`compose.yaml`](compose.yaml) opens the port on its own computer only; `LEDGER_ADDRESS` changes that. Elsewhere, put something with `https` in front, such as Traefik, and set `WEB_URL` to that address: requests for any other name are refused. Keep the volumes with the keys: without them saved mailbox passwords cannot be opened.

**To update,** make a copy, put the new release's `compose.yaml` in place of the old one, and run `docker compose up -d`. The database is upgraded on the way. An older version does not start on a newer database, so going back needs that copy.

**To make a release,** set the version in `pyproject.toml` and `compose.yaml`, add its section to `CHANGELOG.md`, and merge. `tests/version.sh VERSION` checks that the three agree. Then push the tag `vVERSION`, or make it on GitHub's releases page: GitHub runs every test, publishes the image, starts it as a new user would, and makes the release with these files.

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
- A passed limit is on the Reminders page, and in a message if you want one: see [Bills and reminders](#bills-and-reminders).

## Bills and reminders

- Open a payment to add a **photo or PDF** of the bill (JPEG, PNG, WebP or PDF, up to 10 MB each and 10 for a payment), to write a **note**, or to say **There is no bill**. None of it is required. An order email that the app matched counts as the bill.
- **Reminders** lists the payments of the last 14 days that have none of these, and the limits that are passed. Today says how many there are.
- Bills are kept in the database, so they are in every copy. Only their owner can open them. The app looks at the first bytes to tell what a file is and never opens it.
- Purging a mailbox or deleting an account also deletes the bills added to its payments. The question before it says how many.

### Messages through meowGram

Off until the app has an address for [meowGram](https://github.com/purrMonster/meowGram), and then until each person switches them on under Settings, Reminders.

- A message comes about 10 minutes after a payment is entered, which leaves time for the shop's email to answer it, again after one day and after three. Payments close together are one message. Small payments can wait for one message at 9 pm.
- A passed limit is told once in its week, month or year.
- Nothing is written between 11 pm and 8 am, Indian time. Payments from before the switch, and older than three days when they are first seen, are never asked about in a message.
- Messages come in a private chat between you and the bot, if you have signed in here through the provider that meowGram uses too, such as Authelia, and have opened meowGram once. Both know you by the provider's id. This needs meowGram 3.2.0. Such a message never goes to a shared room instead: if you have not opened meowGram, or have left the chat, it is not sent, Settings says so, and the next one is tried as usual. After leaving, start a chat with the bot to get them back.
- For somebody who only has a password here, they go to the lounge that everybody reads, or to a group if `MEOWGRAM_CHANNEL` names one (meowGram 3.0.0 or later, after a person has added the bot to that group). `./people.sh oidc asha` and one sign-in through the provider give Asha the private chat.
- A group's members can change, so everywhere a message has the person's name, a count and a link, and never a shop, an amount or a limit's name.
- Once you have written a note for a payee, and their payments are sorted, it does not ask about that payee again.
- If a message does not get through, the app tries three more times and then stops: a reminder after 5 minutes, half an hour and two hours, a test message within two minutes. Settings shows the last messages, what went wrong and a button to send one again. Every try has the same key, so nothing is posted twice.

To connect it, meowGram 2.0.0 or later needs bots switched on, which needs an LLDAP server with `ldaps://`, and an account for this app in its bot group. Then put these in `.env` next to `compose.yaml`, on the server, and run `docker compose up -d`:

```bash
MEOWGRAM_URL=https://meowgram.example.home.arpa
MEOWGRAM_USER=
MEOWGRAM_PASSWORD=
# Optional, meowGram 3.0.0 or later: a group's id. Empty is the lounge.
MEOWGRAM_CHANNEL=
```

For a group: let the app send one test message to the lounge first (that makes its bot account known to meowGram), add the bot to the group in meowGram, then set `MEOWGRAM_CHANNEL` to the group's id. Until the bot is in the group, meowGram refuses the messages and Settings shows them as refused.

`WEB_URL` is used for the link in the message. **Send a test message** in Settings shows whether it works.

## Search and export

- In the ledger, **Look in all months** searches everything by name, note, amount, account, category and bank reference. The totals count every match; the newest 200 are listed.
- **Export** downloads the payments between two days as a CSV file. Amounts are rupees with a minus for money out. Removed entries are left out. A text that a spreadsheet could take for a formula gets a `'` in front.

## Shared costs

- Open a payment and choose **Split this payment**. It can be shared with people in your groups and with guests, equally or by exact amounts.
- A **guest** is any name you type, for someone without an account. Guests belong to the person who typed them and nobody else sees them.
- The **Shared** page shows what each person owes you or you owe them, and what the balance is made of. "A guest paid for me" adds what a guest paid. Someone with an account splits their own payment instead.
- **Paying back:** for a bank payment, open it in the Ledger and choose "Someone paid me back" or "I paid someone back". For cash, use "Settle up" on the Shared page. If both people record the same amount within 3 days, the app takes it as the same money.
- Somebody you split with sees the shop, the date, the total and their share. Not your account, note, category, emails, invoice, or who else is in the split.
- Only your own part is your spending. The rest is filed under "Between people", which is neither spending nor income. Your share of a payment somebody else made is not in your spending until you pay it back.
- What is owed stays when a payment's mailbox or account is deleted, or when somebody leaves the group.

## Numbers for a daily briefing

`GET /api/briefing` gives another program, such as [luwak](https://github.com/purrMonster/luwak), a few numbers for the morning. It only reads.

```bash
./people.sh briefing-key asha
curl -H "Authorization: Bearer KEY" https://tabbytally.example.home.arpa/api/briefing
```

- The key belongs to one person, sees what that person sees, and opens this address only. Everything else answers 401. It is shown once and kept as a fingerprint. A new one replaces it; `--off` or `lock` stops it.
- The answer has the balance now and at its lowest in the next 45 days (the careful line, all accounts with a typed balance together), what was spent yesterday, since Monday and this month, what is due in the next 7 days or already late, each limit with what is spent of it in its own week, month or year, and how many emails need a look.
- Amounts are whole paise. `null` means not known: no balance typed, or no mailbox connected. `mail_fresh` is false when a mailbox was not read in the last 10 minutes, so the numbers can be behind.
- It has the names given to dates and limits, and no payees, account names, email text or references.

## How an email becomes an entry

1. **Reader** (`imap-receiver`) looks at the sender and arrival date. It opens the email only if that person's list allows the sender. Senders that look like banks, cards or shops but are not listed are counted and shown to that person; personal addresses are not noted at all.
2. **Worker** checks what the person's own mail provider said about the sender. A failed check is shown as suspicious and can never become an entry.
3. It reads the text with exact templates. No language model is used. Anything it does not know, but which looks like a payment, becomes a question with a first guess filled in.
4. It writes one entry whose lines add up to zero. A second email about the same payment is attached to the first entry. Equal amounts alone never join two payments: the bank reference, or the time to the second, has to match.

5. Once a person's mail has been read, payments are compared with order and receipt emails by amount and time (`matching.py`). One email and one payment must fit each other and nothing else; then the payment gets the shop's name and category. When the bank names the shop, the email may come up to 3 hours before or 3 days after. When it names somebody else, such as a driver, 20 minutes before to an hour after. The same amount leaving one own account and reaching another, with the same reference or within 10 minutes, is a transfer. Every match can be taken off. What is left is sorted by the person's note, if it names one of their categories or says what it was for (`words.py`); the payee is then remembered. After that by its name: the category the person remembered for that payee, or, 3 hours after the payment, the one that fits a well-known shop the bank names. Everybody starts with one category for each kind of shop (`people.py`). Everything else stays in To sort, and so does what a person puts back there. The page Categories from your payments (`starting.py`) proposes categories for what is there, and writes only when the person applies it. A list the person keeps elsewhere can be brought in the same way (`saved_list.py`).
   Card bills, transfers to an account in the person's own name and money put into funds go to categories that are not spending. `corrections.py` takes back names that an earlier version gave by mistake, and `doubles.py` asks about a payment that was also added by hand.
6. PDFs from listed senders are read after the emails and before the matching (`invoices.py`). Each is read by a separate program with little memory, 12 seconds, 10 pages and no access to the database settings (`pdftext.py`). No password is tried. A bank's PDFs and those of unconfirmed senders are not opened here; statements are for the person to open (see [Statements](#statements)). A bill with a due date may be paid up to 25 days later. The Invoices page lists what was found, and the file is always sent as a download to its owner only.

Each email is one transaction, so a crash loses nothing and repeats nothing.

## What is read automatically

| Bank | Read automatically | Asked first |
|--|--|--|
| HDFC Bank | Card, UPI in and out, NACH, NetBanking, transfers, RTGS, card bill payment | Other wording |
| ICICI Bank | Card purchase, card bill payment | Other wording |
| Axis Bank | UPI in and out, loan payment and loan closure | Cards |
| SBI, Federal, IndusInd, YES | Nothing yet | Everything |

The templates are in `processing/src/tabby_processing/templates.py`. New ones need real samples, which must never be committed.

## Rules the database keeps

- An entry that does not add up to zero is refused.
- Each person sees only their own accounts, entries, emails and settings, and the categories of the groups they are in.
- Reader, worker and web app have separate logins with only the rights they need. The web app cannot read a saved mailbox password; only the reader has the key.
- Changes are kept in a history where every line carries the fingerprint of the one before it, so later tampering shows.

## Bring in a list you keep

Settings, Categories, Bring in a list I already keep. The file is JSON, in the same form as for `import`, or only this:

```json
{"categories": [{"name": "Small things", "kind": "spending"}],
 "payees": [{"name": "Corner Cafe", "category": "Small things", "seen_as": ["corner.cafe@okbank"]}]}
```

`kind` is `spending`, `income` or `move`. `seen_as` is optional: how a bank writes this payee. Accounts in the file are left out.

## Statements

Settings, Statements. Emailed statements wait there for their password, and files from the bank's site can be chosen. Each is opened and shown first, and used only when the person says so.

| Bank | Card | Account |
|--|--|--|
| HDFC Bank | PDF, or the CSV from NetBanking | The text file from NetBanking |
| ICICI Bank | PDF | Not yet |
| Axis Bank | PDF | CSV |

- **Only a statement that adds up is used.** The lines the app reads have to give the bank's own totals, or the balance after every line (`statements.py`).
- A line and a payment belong together if account and amount are the same and the days at most three apart. A bank reference decides first, and two different ones are two payments. Then the day, the name and the time count. Each is used once, so equal payments stay as many as the bank says (`statements_api.py`).
- Payments that are found are confirmed. If the alert hid who was paid, the statement's name is used, also for sorting. What no email told of is added. A payment in another currency gets its rupees. An alert that arrives later joins the payment that is there.
- Payments of those days that the statement does not have are listed and left alone.
- **Take back** undoes a statement: what it added is removed, unless an email or another statement has it too.
- The file and its password are not kept, only the lines. The PDF is opened by the same separate program as invoices.
- Payments that only a statement knows do not ask for a bill.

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

`./test.sh image` builds the image, starts it with `compose.yaml` alone, signs in, and restores a copy on an empty installation. `./test.sh older` runs the processing and receiver suites. `./test.sh pictures FOLDER` uses the whole app in a browser on made-up mail, checks contrast, button sizes and sideways scrolling, and saves a picture of every page. It also signs in through a real Authelia in the same throwaway build.

## Not here yet

Reading the text in a photo of a bill, answering a message in the chat, a weekly list of missing bills, statements closing the month, and hosting. A foreign-currency purchase is listed without a rupee amount, and is not in the month's total, until there is one.

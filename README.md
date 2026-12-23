# TabbyTally 🐾

**From bank alerts to balanced books.**

TabbyTally reads bank alert emails and keeps a double-entry ledger from them, with a web app to look after it. It is self-hosted, works for any number of people in any groups they make, and runs in Docker.

> **Status: early.** The app runs on one computer and has been tested on made-up mail only. It has not read a real mailbox yet, there is no published image, and it is not deployed anywhere else.

## Start it

You need Docker Desktop.

```bash
ledger/start.sh          # builds and starts the app, then opens http://localhost:8790
ledger/people.sh add     # adds the first person
```

The [app's guide](ledger/README.md) covers people and groups, backups, limits, which bank emails are understood, and how to compare the ledger with a statement.

## What it does today

- Reads several mailboxes over IMAP, and opens only emails from senders on each person's list.
- Turns alerts into entries with exact templates. No language model is used. What it does not know becomes a question.
- Shows the month, the ledger, the balance ahead and spending limits.
- Signs people in with a password, through [Authelia](https://www.authelia.com/) or another OpenID Connect provider, or either.
- Lets people make their own groups, which share categories. Nobody sees anyone else's accounts or payments.
- Makes and checks a copy of the ledger every night, on a Mac.

Not there yet: bills and reminders on the phone, shared costs, statement import, search, export and hosting.

## What is in this repository

| Folder | What it is |
|---|---|
| [`ledger/`](ledger/README.md) | The app: database, worker, web pages and scripts |
| [`imap-receiver/`](imap-receiver/README.md) | The mail reader. The app uses it, and it can still run by itself |
| [`processing/`](processing/README.md) | The email templates the app uses, and the earlier path to [Actual Budget](https://actualbudget.org/) with a language model and human review |
| `imap-listener/` | An early JavaScript prototype. Nothing uses it |
| [`docs/`](docs/processing/README.md) | Designs and plans, and the [runbook](docs/processing/RUNBOOK.md) with every decision, newest at the bottom |

The Actual Budget path was the original plan. Its code is kept and still tested, but the app does not use it. This page's earlier text, with the twelve-sprint roadmap, is in the git history.

## Tests

```bash
ledger/test.sh                      # the app
ledger/test.sh older                # the mail reader and processing suites
ledger/test.sh pictures FOLDER      # a full visit in a browser, also through a real Authelia, with a picture of every page
```

They run inside throwaway Docker builds and cannot touch a running app or its data.

## Reliability and data handling

- Money is counted in whole paise, and an entry that does not add up to zero is refused.
- Email content is untrusted data, including any instructions inside a message.
- A payment keeps its identity across retries, so reading an email twice never enters it twice.
- Email alerts are not a complete bank record. Unclear cases stay visible instead of being accepted silently.
- Credentials, real statements and unredacted emails never go into this repository.

## Contributing

Useful contributions are made-up examples of bank emails the app does not understand yet, and cases where the ledger could go wrong.

Please do not include account credentials, OTPs, full account/card numbers or unredacted statements in issues or commits. For a processing defect, provide a synthetic reproduction, the expected result and the relevant component versions.

## License

A license has not yet been selected. A `LICENSE` file will be added before inviting reuse under specific terms.

---

*Every transaction accounted for. Every nap uninterrupted.*

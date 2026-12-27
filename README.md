# TabbyTally 🐾

**From bank alerts to balanced books.**

TabbyTally reads bank alert emails and keeps a double-entry ledger from them, with a web app to look after it. It is self-hosted, works for any number of people in any groups they make, and runs in Docker.

> **Status: early.** 0.1.0 is the first release. It has been tested on made-up mail only and has not read a real mailbox yet. What is in it: [CHANGELOG](CHANGELOG.md).

## Start it

You need Docker with Compose.

```bash
mkdir tabbytally && cd tabbytally
curl -LO https://github.com/purrMonster/tabbyTally/releases/latest/download/compose.yaml
docker compose up -d                       # downloads the image and starts the app
docker compose run --rm setup people add   # adds the first person
```

Then open `http://localhost:8790`. To build it from this repository instead, run `ledger/start.sh` and `ledger/people.sh add`.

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
ledger/test.sh image                # starts the image as a release is started, and restores a copy
ledger/test.sh pictures FOLDER      # a full visit in a browser, also through a real Authelia, with a picture of every page
```

They run in throwaway Docker builds and projects, and cannot touch a running app or its data. GitHub runs all of them on every pull request, and before a release.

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

## How this was built

I wrote the plan and the rules in [AGENTS.md](AGENTS.md); Claude Code and other agents wrote most of the code, and every change went through a pull request that I merged.

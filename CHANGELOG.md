# Changelog

Releases of tabbyTally. Each one is an image, `ghcr.io/purrmonster/tabbytally:<version>`, for amd64 and arm64, published by
`.github/workflows/release.yml` from a `v<version>` tag, with a Compose file that starts it. The reasons behind every
change are in the [runbook](docs/processing/RUNBOOK.md).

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

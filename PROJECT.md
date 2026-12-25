---
project: tabbyTally
status: active
status_reason: "0.6.0 released on 2026-12-24; grinder ran 0.1.0 on 2026-12-24; the fleet pins 0.1.1, and fleet PR 147 moves it to 0.6.0."
resume_trigger: n/a
last_activity: 2026-12-24
last_reviewed: 2026-12-25
repo: https://github.com/purrMonster/tabbyTally
related: ["[[purrbrews-containers]]", "[[meowGram]]", "[[luwak]]"]
tags: [project]
---

# TabbyTally

## What it is
A self-hosted ledger built from bank alert emails, with a web app, for any number of people and groups.
Python 3.14, FastAPI and PostgreSQL 17, with React pages, in Docker. The app is in [`ledger/`](ledger/README.md); it reuses the mail reader in `imap-receiver/` and the email templates in `processing/`.

## Current state
| Area | State | Evidence |
|---|---|---|
| Code | Ledger app complete for its first two steps: mail reading, ledger, balance ahead, limits, people and groups, nightly copies, and briefing numbers for luwak behind their own key. Sign-in by password, by Authelia, or either. | [Runbook 36 to 41](docs/processing/RUNBOOK.md) |
| Assistants | A read-only MCP server and HTTP API, opened by keys each person makes. They come with 0.1.0. | [Runbook 41](docs/processing/RUNBOOK.md) |
| Release | v0.6.0 (2026-12-24), after v0.1.0, v0.1.1 and v0.3.0. Images are private on GHCR | [CHANGELOG](CHANGELOG.md) |
| Deployment | 0.1.0 on grinder since 2026-12-24, still reading its first mailbox then (luwak project's check). The fleet pins 0.1.1; fleet PR 147 pins 0.6.0, whose database change is one-way | [fleet PR 147](https://github.com/purrMonster/purrbrews-containers/pull/147) |
| Tests / CI | 279 tests pass, and full browser visits on made-up mail and through a real Authelia 4.39.28 show no faults (2026-12-24, run locally). The same checks run on GitHub for every pull request, and passed there for 0.1.0. | `ledger/test.sh`, with `older`, `pictures` and `image` |

## Open points
1. No real mailbox has been read. Then compare December's alerts with the statements ([guide](ledger/README.md)).
2. Templates cover HDFC, ICICI card and part of Axis. Everything else becomes a question.
3. Done: the image is published and the stack is in purrbrews-containers. An Authelia client stays optional ([example](ledger/README.md#signing-in)).
4. Bills, reminders, search and export shipped in 0.6.0. Pings through meowGram wait on LDAPS and bots in the fleet; statements are still a later step.
5. The Actual Budget path in `processing/` is kept but unused by the app. Decide whether it stays.

## Branches
- `claude/assistant-access` — keys, the MCP server and the read-only API, from `4e92f49`. Contains `claude/luwak-briefing-endpoint`.
- `claude/ledger-app` — the ledger app, merged on 2026-12-23.
- `codex/imap-receiver-foundation`, `docs/project-card`, `tabbytally/phase-2-wip` — older, already merged into `main`.

## Key decisions
- 2026-10-15 · Python and PostgreSQL own the processing; capture stays independent · [runbook 2][bounds]
- 2026-10-18 · Missing dates and accounts get labelled fallbacks, never a guess by a model · [runbook 21][fallbacks]
- 2026-10-21 · meowGram is polled as a bot, with no inbound callback; chat carries references only · [runbook 30][polling]
- 2026-12-23 · The app keeps its own ledger and web pages, and reads with exact templates instead of a model · [runbook 36](docs/processing/RUNBOOK.md)
- 2026-12-23 · No person, family or group is written into the code. People are added by script and sign in with a username and password for now · [runbook 37](docs/processing/RUNBOOK.md)
- 2026-12-23 · Two ways to sign in, each can be off: the app's own accounts, and Authelia through OpenID Connect. Authelia never opens an existing person's records by username alone · [runbook 38](docs/processing/RUNBOOK.md)
- 2026-12-23 · Released as one image with a version tag, never `latest`, plus a Compose file that names it · [runbook 39](docs/processing/RUNBOOK.md)
- 2026-12-24 · In a split payment only the payer's own part is spending, and the other person sees the shop, date, total and their share · [runbook 45](docs/processing/RUNBOOK.md)
- 2026-12-23 · Assistants read through keys that each person makes, limits and ends; the database refuses every change · [runbook 41](docs/processing/RUNBOOK.md)

## How to resume
1. Read `AGENTS.md`, then sections 36 to 41 at the end of the [runbook](docs/processing/RUNBOOK.md).
2. Run `ledger/test.sh` and `ledger/test.sh older`.
3. Run `ledger/start.sh`, add a person with `ledger/people.sh add`, and connect a mailbox under Settings.

## Decisions to remake
- On the fleet: whether passwords stay on next to Authelia (`PASSWORD_SIGN_IN`), and whether everyone Authelia lets in gets an account (`OIDC_SIGNUP`).
- Where it runs, and how its copies reach another disk.

## Questions for the owner
- None that block the current step.

## Card history
- 2026-12-25 · release, deployment and open points brought up to date by Claude
- 2026-10-23 · created by Codex; checked refreshed remote refs and local implementation history, without changing implementation or deployment.
- 2026-10-23 · updated by Codex after owner answers and Phase 2 publication; replaced local-only citations with remote decision links.
- 2026-12-23 · rewritten by Claude for the ledger app; the earlier card is in the git history.

[confirm]: https://github.com/purrMonster/tabbyTally/blob/0f6635c/docs/processing/RUNBOOK.md#34-publication-authorization-and-project-card-answers--23-october-2026
[bounds]: https://github.com/purrMonster/tabbyTally/blob/0f6635c/docs/processing/RUNBOOK.md#2-decisions-and-phase-boundaries
[fallbacks]: https://github.com/purrMonster/tabbyTally/blob/0f6635c/docs/processing/RUNBOOK.md#21-discussion-decisions-and-practical-fallbacks--18-october-2026
[polling]: https://github.com/purrMonster/tabbyTally/blob/0f6635c/docs/processing/RUNBOOK.md#30-polling-bot-decision-integration-parked--21-october-2026

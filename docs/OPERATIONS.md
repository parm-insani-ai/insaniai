# Mardana — Operator guide

How to run, look after and recover the system. Written for the person
operating it, not for developers.

## What runs

| Piece | What it does | If it stops |
|---|---|---|
| Database (PostgreSQL) | Holds everything | Nothing works |
| API (`uvicorn`) | Serves the console and the buyer / supplier pages | Console shows "Cannot reach the API" |
| Agent worker | Carries out queued agent runs | Runs stay "queued"; an alert appears after 10 minutes |
| Web console (`npm run dev` / `next start`) | The screens | Browser cannot load the page |

Start and update commands are in `README.md`. After pulling new code,
always run `pip install -r requirements.txt`, `alembic upgrade head` and
`npm install` before starting.

## A normal working loop

**Start on the Today page.** It lists what to do next, most valuable
first, and each item has a button. Switch on the daily autopilot in
Settings and most of steps 1 to 4 below happen without you.

The two links that do the work for the other side:

- **Developer's project brief** (Developments → open a project): name
  the developer, copy the link, send it. They tick the packages they
  want quotes on; each tick drafts a request for you.
- **A company's own page** (Companies → open a company → Their page):
  copy the link, send it. They mark projects "interested" or "not for
  us", correct their trades, and can agree to be emailed.


1. **Agents → discovery dev / discovery biz.** Refresh projects and
   companies. Safe to repeat; nothing is duplicated.
2. **Data review.** Merge or dismiss possible duplicates.
3. **Agents → market intelligence.** Work out trade packages and rank
   companies. Tick Materials / Equipment if you want those marketplaces.
4. **Opportunities.** Open one, read the ranking, research the leading
   companies if they are unknown (costs about $0.40 each).
5. **Outreach.** Add a contact, record why you may email it, draft,
   approve, send from your own email, mark as sent, log the reply.
6. **Procurement.** Once a buyer has authorized a request: name the
   buyer, write the request, send them the sign-off link, invite
   interested companies, issue, send each supplier their link.
7. **After closing.** Close bidding, compare bids, record the buyer's
   choice, record the fee agreement and each fee step.

Nothing reaches an outside party unless you send it: the system does not
send email, and links are copied and sent by you.

## Alerts

Shown as a coloured bar at the top of every page.

| Alert | Meaning | What to do |
|---|---|---|
| An agent run has waited N minutes | The worker is not running | Start the worker window |
| N of M agent runs failed (over 5% in 24 h) | A data source or the AI service is failing | Open Agents, read the error on the failed runs |
| An approval has been waiting N hours (over 24) | Something is stuck in Approvals | Approve or reject it |
| N% of buyer and supplier page requests failed | The public pages are broken | Check the API window for errors; tell affected bidders |

Alerts are shown in the console only. Nothing emails or pages you.

## Backups

Two things need backing up: the database, and the `uploads` folder
(`apps/api/uploads`), which holds request and bid documents. The scripts
below cover the database only; copy the folder alongside each backup.

- Linux / macOS: `DATABASE_URL=... scripts/backup.sh backups`
- Windows: `.\scripts\backup.ps1` (asks for the database password)

Each run writes one dated `.dump` file. Keep copies somewhere other than
this computer. Back up before every update.

**Restore** (Linux / macOS): create an empty database, then
`scripts/restore.sh backups/insani-<date>.dump postgresql://user:pass@host:5432/newdb`.
It refuses to run against a database that already has data, prints row
counts when it finishes, and leaves the schema at the version the backup
was taken at. Point `DATABASE_URL` at the restored database and start as
usual.

Tested on Linux: a backup of the full dataset (1,155 companies, 6,440
opportunities, 18,091 audit entries) restored to a fresh database with
identical counts. The Windows script has not been run by the author.

## Putting it on the internet

Buyer sign-off pages, supplier bid pages and one-click unsubscribe links
only work for outside parties when the app is reachable at a public
address. `docker-compose.yml` and the two `Dockerfile`s describe one way
to run it on a server. **They have not been built or run** (no Docker was
available where they were written); expect to fix small things the first
time.

Before exposing it:

- [ ] `ENV=production`, with `JWT_SECRET` set to a random value of 32+
      characters (the API refuses to start otherwise)
- [ ] HTTPS in front of both the API and the web console
- [ ] `API_PUBLIC_URL`, `WEB_PUBLIC_URL` and `CORS_ORIGINS` set to the
      real addresses
- [ ] A strong database password; the database port not exposed
- [ ] Backups scheduled, and one restore rehearsed
- [ ] `EXTERNAL_ACTIONS_ENABLED` left `false` until an email provider is
      chosen and the anti-spam (CASL) review is done
- [ ] Legal review of the outreach wording, the consent bases you rely
      on, and the fee agreement process

## Turning on email sending

Off by default. To have **Approve** on an outreach message send it at
once from your own mailbox, set in `apps/api/.env` and restart:

```
EMAIL_PROVIDER=smtp
SMTP_HOST=<your provider's SMTP server>
SMTP_PORT=587
SMTP_USERNAME=<mailbox>
SMTP_PASSWORD=<app password>
EXTERNAL_ACTIONS_ENABLED=true
```

Settings then shows "Sending: ON". Do this only after the anti-spam
review; every approved message goes out immediately. Tested against a
test mail server only, never a real mailbox: send the first one to
yourself.

## Accounts

Five wrong passwords lock an account for 15 minutes. Settings has a form
to change your own password, and a **Reset password** button beside each
other user (admins only), which also unlocks them. There is no "forgot
password" email; if the only admin is locked out, wait 15 minutes.

## Costs that are not obvious

- Company research: about $0.40 per company on the default model, capped
  at $2 per run (`MAX_AGENT_DOLLARS_PER_RUN`).
- AI-drafted outreach: a few cents per message when a key is set.
- Everything else (discovery, opportunity generation, ranking, bid
  comparison) uses no AI and costs nothing to run.

## What the system will not do

Send email, read a mailbox, invoice or take payment, choose a winning
bid, contact anyone without your approval, or treat an inferred need as
a tender.

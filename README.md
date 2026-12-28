# Wayfinder Kanban

Keeps your GitHub project board up to date by itself.

[Wayfinder](https://github.com/mattpocock/skills) is a way of planning work:
the plan is a GitHub issue called a **map**, and every decision inside the
plan becomes a **ticket** (a sub-issue) under it. This tool keeps a project
board — the kind with columns you drag cards between — matching those
tickets. You never drag cards by hand. The tool reads the tickets and moves
the cards for you.

## Why boards go stale

A board only changes when a person moves a card. Tickets change on their own
all the time: one gets closed, one gets claimed, one turns out to be waiting
on another. The board falls behind the truth. This tool closes that gap. Each
time it runs, it looks at every ticket and puts its card in the column that
matches reality.

## How a ticket picks its column

Every ticket gets exactly one column. The tool checks five rules in order and
stops at the first one that matches:

1. **Is the ticket closed?** → **Done**
2. **Is it open, claimed by nobody, and waiting on another ticket?** →
   **Blocked**
3. **Does it need a person?** (A discussion ticket — one labeled
   `wayfinder:grilling`, `wayfinder:prototype`, or `wayfinder:task` — or any
   ticket labeled `ready-for-human`.) → **Ready for Human**
4. **Has someone claimed it?** → **In progress**
5. **Everything else** → **Ready for Agent**

Two notes for reading these rules:

- **Claimed** means somebody — a person or an agent — has taken the ticket.
  GitHub shows this as an assignee on the issue.
- **Rule 3 comes before rule 4 on purpose.** Once a ticket needs a person,
  being claimed doesn't change that. The only thing that moves a
  "needs a person" ticket out of its column is finishing it.

### The same ticket, over time

Watch one discussion ticket move through its life:

- Open, nobody working on it, waiting on another ticket → **Blocked** (rule 2)
- The ticket it was waiting on gets closed → **Ready for Human** (rule 3)
- A person claims it → still **Ready for Human** (rule 3 again — claiming
  doesn't change what the ticket needs)
- It gets resolved and closed → **Done** (rule 1)

Now a ticket an agent can run on its own (one labeled `wayfinder:research`):

- Open, nobody working on it → **Ready for Agent** (rule 5)
- An agent claims it → **In progress** (rule 4)
- It gets closed → **Done** (rule 1)

See the difference? Claiming a ticket changes an agent ticket's column, but
never changes a "needs a person" ticket's column. That is what rule 3 is for.

### The map itself

The map — the issue that holds the whole plan — follows one extra rule. It
stays in **Blocked** until every ticket under it is closed *and* the
"Not yet specified" list in its description is empty. Then it moves to
**Ready for Human**, because the next step after a clear plan is a person
sitting down with it and writing it up as a spec (a precise build plan).
That is a human job, not a machine job.

## What the tool changes — and what it never touches

One thing: a card's column.

It never edits tickets, labels, comments, board views, filters, or settings.
It never creates or deletes cards. If something looks wrong on the board,
the fix belongs in the ticket, not the board — the board is only a mirror of
the tickets.

Running the tool twice in a row changes nothing the second time. A run that
fails halfway fixes itself on the next run, because every run only moves
cards that are in the wrong column.

## What you need

- **Wayfinder-shaped plans.** A map issue labeled `wayfinder:map`, its
  tickets as GitHub **sub-issues**, and type labels like `wayfinder:research`
  or `wayfinder:grilling`. Matt Pocock's [skills repo](https://github.com/mattpocock/skills)
  explains this shape.
- The [GitHub CLI](https://cli.github.com/) (`gh`), signed in.
- For running it automatically on GitHub: a personal access token (steps
  below).

## Install

### For a human (~5 minutes)

1. **Make your repo from this template.** Use the green **"Use this
   template"** button at the top of this repo, or run:
   `gh repo create my-kanban --template SarahUnbound/wayfinder-kanban`
2. **Clone it and set it up:**
   ```
   git clone https://github.com/<you>/my-kanban && cd my-kanban
   python3 setup.py --title "My Kanban"
   ```
   This creates your board, gives it the six columns below, and writes a
   small file called `wayfinder-kanban.config.json`.
3. **Check it works:**
   ```
   python3 sync_project_status.py --dry-run
   ```
   "--dry-run" prints what the tool would do and changes nothing.
4. **Choose how often it runs** (next section).

### For your AI agent

If you are an agent being asked to install this, say: "read
AGENT-INSTALL.md and follow it."

## Running it automatically

### On your computer (simplest)

Add one line to your computer's scheduler (cron on Linux and macOS) so the
tool runs every five minutes:

```
*/5 * * * * cd /path/to/my-kanban && /usr/bin/env python3 sync_project_status.py
```

It uses your signed-in GitHub account — no token needed. The downside: it
only runs while your computer is on.

### On GitHub (always on)

This repo includes a scheduled workflow that runs the tool every five
minutes on GitHub's servers, even when your computer is off. GitHub's built-in token
cannot touch boards, so you supply your own:

1. Create a classic personal access token with the **`repo`** and
   **`project`** scopes (the board is readable with `project` alone, but
   the issues behind the cards need `repo` — without it every card looks
   empty and nothing syncs):
   <https://github.com/settings/tokens/new?scopes=repo,project&description=wayfinder-kanban>
2. Save it as a repository secret, from your own terminal:
   ```
   gh secret set PROJECT_SYNC_TOKEN --repo <you>/my-kanban
   ```

Until that secret exists, scheduled runs skip quietly (no red errors). The
name must match exactly — `PROJECT_SYNC_TOKEN`, every letter. A typo here
produces the same silent skip, so check it first if runs do nothing.

**What each pace costs.** GitHub bills Actions in runner-minutes. Every
5 minutes ≈ 8,600 minutes a month; every 30 minutes ≈ 1,450; hourly ≈ 720.
The free tier includes 2,000 minutes a month, so on a free plan with a
private repo, every-5-minutes runs out; public repos are unmetered. Pick a
pace that fits your plan — the schedule lives in
`.github/workflows/board-sync.yml`.

**"Wait — the secret lives in one repo. Does the tool only sync that one
repo?"** No. The token proves *who you are*, and the tool syncs *every open
board on your account*. The repo holding the secret is just where the
scheduled runs happen from. One secret in one repo keeps every board you own up to
date. (As with any secret: anyone who can administer that repo can use it,
so keep the repo private or trusted.)

You can also run it by hand any time: in the repo's **Actions** tab, open
"Board sync" and press **Run workflow**. There is a checkbox for dry-run
mode, which prints what would happen without doing it.

## Changing the column names

The six column names live in one file: `wayfinder-kanban.config.json`. Open
it, change the names on the right-hand side, save, then run
`python3 setup.py` again so the board matches your new names. The tool never
renames or creates columns by itself; if a name in the file does not exist on
the board, it skips those cards and tells you.

The defaults:

| What it means | Column name | Color |
|---|---|---|
| Not started yet | Backlog | gray |
| Waiting on another ticket | Blocked | red |
| Needs a person | Ready for Human | pink |
| An agent can take it | Ready for Agent | blue |
| Being worked on | In progress | yellow |
| Finished | Done | orange |

## About fog (questions you have not written down as tickets yet)

Every plan has questions that are not ready to become tickets — too vague,
too early, or waiting on an answer. Wayfinder calls these **fog**, and they
live in exactly one place: the "Not yet specified" list in the map's
description.

This tool deliberately keeps fog off the board. The board's job is tickets;
fog's job is thinking. You still get a signal when the fog clears: the map's
own card moves from Blocked to Ready for Human exactly when the last ticket
closes *and* the fog list empties. That is the moment to sit down and turn
the plan into a spec.

If you really want fog visible on the board, two patterns work, each with a
real cost:

1. **Draft items inside the project.** They do not clutter your issue list —
   but their text duplicates the map's description, so the two drift apart,
   and nothing turns a draft into a real ticket automatically. You maintain
   them by hand.
2. **Real tickets with a `fog` label.** They can be linked and searched —
   but they clutter your issue list and ticket numbers, every one needs
   closing discipline, and again you maintain them by hand.

Both work. Neither is clean. The recommended stance is the default: fog lives
in the map, and the board tells you when it is gone.

## Which boards it syncs

Every open project (board) on your account. On each one, the tool looks for
maps. A project with several maps syncs each map's tickets independently — a
common setup is one board per product, with a separate board *view* per part
of it. Projects without maps are left alone, as are cards that belong to no
map. Closed boards are skipped.

## What it does not do

- It does not recognize plans that are not shaped like Wayfinder plans (map
  label, sub-issue tickets, type labels).
- It does not know about live agent sessions — that is an idea from viewer
  apps. It reads tickets only.
- It does not use more than one column-driving field per board.

## Credits

- **The Wayfinder way of planning:** Matt Pocock —
  [mattpocock/skills](https://github.com/mattpocock/skills). This tool is
  the board layer for that workflow.
- **The board design and this tool:** Sarah Taylor.

## License

[MIT](LICENSE) © 2026 Sarah Taylor

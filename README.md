# Wayfinder Kanban

Keep your GitHub Projects board in sync with your [Wayfinder](https://github.com/mattpocock/skills)
maps — automatically.

Your map's tickets already carry their own state: closed, assigned, blocked
by another ticket, or waiting on a human. Wayfinder Kanban reads that state
and keeps a project board's Status columns matching it, so the board is never
stale and nobody has to drag cards by hand. The board becomes a *view* of the
issues, not a second source of truth.

```
closed                       → Done
unassigned + open blocker    → Blocked
needs a human                → Ready for Human
assigned + agent-runnable    → In progress
otherwise                    → Ready for Agent
```

Rules apply top to bottom; the first match wins.

"Needs a human" (HITL) means the ticket carries a `wayfinder:<type>` label
other than `research` — e.g. `wayfinder:grilling` — or the `ready-for-human`
triage label.

**The map issue itself** follows its own rule: it sits in **Blocked** until
every child issue is closed *and* the map's "Not yet specified" fog section
is empty — then it moves to **Ready for Human**, because a finished map's
next step (collapsing it into a spec) is a human decision, not an agent's.

## The hard rule: write surface

The sync's **only** write operation is setting an item's Status field value.
It never edits issues, labels, comments, views, filters, column settings,
field definitions, or anything unrelated to a map. It is idempotent: each
pass writes only cards whose status differs, so a failed run self-heals on
the next one.

## What you need

- **Wayfinder-style maps** (Matt Pocock's methodology): a map issue labeled
  `wayfinder:map`, its tickets as GitHub **sub-issues**, ticket-type labels
  (`wayfinder:research`, `wayfinder:grilling`, …), and optionally a
  "Not yet specified" section for fog. See
  [mattpocock/skills](https://github.com/mattpocock/skills).
- A GitHub account with a project (the setup script creates one).
- The [GitHub CLI](https://cli.github.com/) (`gh`), authenticated.
- For always-on mode: a personal access token (steps below).

## Install

### For a human (~5 minutes)

1. **Create your repo from this template** — the green
   **"Use this template"** button at the top of this repo, or
   `gh repo create my-kanban --template SarahUnbound/wayfinder-kanban`.
2. **Clone it and run setup:**
   ```
   git clone https://github.com/<you>/my-kanban && cd my-kanban
   python3 setup.py --title "My Kanban"
   ```
   Setup creates the project, configures its Status field with the default
   vocabulary (below), and writes `wayfinder-kanban.config.json`.
3. **Verify:**
   ```
   python3 sync_project_status.py --dry-run
   ```
4. **Pick a run mode** (both are described below): local schedule, or the
   always-on GitHub Action.

### For your AI agent

Point your agent at **[AGENT-INSTALL.md](AGENT-INSTALL.md)** and say
*"install this for me."* It contains verbatim, ordered steps — including the
safety rule that the token step happens in the user's own terminal, never in
chat.

## Run modes

**Local (simplest).** Schedule the script on your machine — it uses your
existing `gh auth`, no token needed:

```
17 * * * * cd /path/to/my-kanban && /usr/bin/env python3 sync_project_status.py
```

Trade-off: it only runs while your machine is on.

**Always-on (GitHub Action).** `.github/workflows/board-sync.yml` runs
hourly on GitHub's infrastructure, plus a manual "Run workflow" button with
a dry-run option. GitHub's built-in `GITHUB_TOKEN` **cannot** access
Projects, so the workflow authenticates with a personal access token:

1. Create a classic PAT with the **`project`** scope only:
   <https://github.com/settings/tokens/new?scopes=project&description=wayfinder-kanban>
2. Store it as a repo secret (in your own terminal):
   ```
   gh secret set PROJECT_SYNC_TOKEN --repo <you>/my-kanban
   ```

Until that secret exists, scheduled runs skip gracefully (no red errors). The
name must match exactly — `PROJECT_SYNC_TOKEN`, every letter; a typo here
produces the same silent skip, so check it first if runs do nothing.

**"Doesn't storing the token as a repo secret mean the sync only applies to
that one repo?"** No. The token authenticates your *account*, and the sync
scans *every open project on that account* — the repo holding the secret is
only where the scheduled workflow runs from, not a scope boundary. One secret
in one repo syncs every board you own. (As with any repo secret: treat it as
readable by anyone with admin rights on that repo.)

## Configuration

`wayfinder-kanban.config.json` holds the status vocabulary. **Keys are
internal state names; values are your board's column names; order is column
order.** The defaults:

| Internal key | Default column | Color |
|---|---|---|
| `backlog` | Backlog | gray |
| `blocked` | Blocked | red |
| `ready_for_human` | Ready for Human | pink |
| `ready_for_agent` | Ready for Agent | blue |
| `in_progress` | In progress | yellow |
| `done` | Done | orange |

To relabel (e.g. use Wayfare's original "Your move" / "Ready"), edit the
values, then re-run `python3 setup.py` — it realigns the project's Status
field to match. The sync never renames or creates options on its own; if a
configured name has no matching option on a board, it skips those cards and
says so.

## Fog: where it lives — and how to put it on the board, if you insist

By default, fog (decisions not yet sharp enough to ticket) lives **only** in
the map issue's "Not yet specified" section. The board never shows fog as
cards. The signal you get instead: the map's own card flips from Blocked to
**Ready for Human** exactly when the last ticket closes *and* the fog
section empties — "the map is clear, collapse it into a spec" — without fog
ever becoming an item.

Why not card the fog? One home for each thought. Fog that exists as issues
*and* as map-body bullets drifts apart within a week, and the sync (whose
write surface is deliberately tiny) would have to start creating and
closing things — a much bigger promise than "keeps your columns honest."

If you still want fog visible on the board, two workable patterns — with
honest costs:

1. **Draft issues** (project-local, invisible to the repo's issue list).
   *Pros:* no issue-tracker noise; they live and die with the project.
   *Cons:* the text still duplicates the map body (drift); nothing
   auto-graduates a draft into a real ticket — you retype it; the sync
   ignores them entirely, so you maintain them by hand.
2. **Real issues with a `fog` label**, added to the project with the
   Backlog status. *Pros:* linkable, searchable, gradatable into tickets
   with history intact. *Cons:* issue-tracker noise and number-space
   pollution; every fog item needs closing discipline; duplicates the map
   body unless you make the map body point *at* the issues instead (a
   bigger workflow change); again, manual — the sync won't create them.

Both are viable; neither is clean, and both put you outside the sync's
guarantees. The recommended stance is the default: fog lives in the map,
the board tells you when it's gone.

## How discovery works

The sync scans **every open project on your account**, looking for items
labeled `wayfinder:map`. A project with one or more maps syncs each map's
children independently — one board can host several maps (each typically
shown in its own filtered board *view*). Projects without maps are left
untouched, as are items unrelated to any map. Closed projects are skipped.

## Limitations

- Assumes Wayfinder conventions (map label, sub-issues, type labels). Maps
  that don't follow them won't be recognized.
- No awareness of live agent sessions (a viewer-app concept); the ladder
  reflects issue state only.
- One Status field per project drives the columns; multi-select fields are
  not used.

## Credits

- **Wayfinder methodology:** Matt Pocock — [mattpocock/skills](https://github.com/mattpocock/skills).
  This tool is the kanban layer for that workflow.
- **Kanban design and this tool:** Sarah Taylor.

## License

[MIT](LICENSE) © 2026 Sarah Taylor

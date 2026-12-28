# Agent install instructions

You are an AI agent installing **wayfinder-kanban** for a user. The user said
"install this for me." Follow these steps in order. Stop only where marked.

> Safety: never ask the user to paste a token into chat. In step 6 the user
> runs a command themselves and types the token at a hidden prompt.

## Steps

1. **Create the repo from the template.**
   ```
   gh repo create <name> --template SarahUnbound/wayfinder-kanban
   ```
   Ask the user for `<name>` (default suggestion: `wayfinder-kanban`) and
   whether they want it public or private (default: private). If
   `--template` is unavailable, create an empty repo and copy the files from
   <https://github.com/SarahUnbound/wayfinder-kanban> instead.

2. **Clone and enter it.**
   ```
   git clone https://github.com/<owner>/<name> && cd <name>
   ```

3. **Run the setup script.** It creates the GitHub project, configures the
   Status field (Backlog / Blocked / Ready for Human / Ready for Agent /
   In progress / Done), and writes `wayfinder-kanban.config.json`.
   ```
   python3 setup.py --title "<User's Kanban>"
   ```
   Optional: `--demo-repo <owner>/<repo>` seeds a throwaway repo with a demo
   map and runs one sync pass, so the user can see it work before charting
   anything real. Ask if they want the demo.

4. **Verify with a dry run.**
   ```
   python3 sync_project_status.py --dry-run
   ```
   Show the user the output. Zero changes is the expected result on a fresh
   install.

5. **Ask the user which run mode they want:**
   - **Local (simplest):** the sync runs from their machine on a schedule.
     Show them this crontab line (adjust the path):
     ```
     */5 * * * * cd /path/to/<name> && /usr/bin/env python3 sync_project_status.py
     ```
     On macOS, a launchd plist works equivalently. No token needed — it uses
     their existing `gh auth`.
   - **Always-on (GitHub Action):** works even when their machine is off.
     Requires a personal access token stored as a repo secret (step 6).

   Whichever mode they pick, also ask **how often the board should refresh**,
   and show them the cost before writing it in: every 5 minutes ≈ 8,600
   runner-minutes a month; every 30 ≈ 1,450; hourly ≈ 720. GitHub's free tier
   includes 2,000 minutes a month; public repos are unmetered. Set the cron
   line in `.github/workflows/board-sync.yml` (Action mode) or the crontab
   line (local mode) to their answer. Suggest every 5 minutes only if they
   are on a paid plan or a public repo; otherwise suggest hourly.

6. **Always-on mode only — walk the user through the token.** They must do
   this part themselves:
   1. Open <https://github.com/settings/tokens/new?scopes=repo,project&description=wayfinder-kanban>
      (classic token, `repo` + `project` scopes, their choice of
      expiration).
   2. Generate, copy the token.
   3. In their own terminal, from the repo directory:
      ```
      gh secret set PROJECT_SYNC_TOKEN --repo <owner>/<name>
      ```
      and paste the token at the hidden prompt.
   Do not ask them to show you the token. Do not run this command for them.

7. **Report back:** what was installed, the verification output, which mode
   is active, and how to change the status vocabulary later (edit
   `wayfinder-kanban.config.json`, then re-run `python3 setup.py` to align
   the project's Status field).

## What this tool does (for your context)

It keeps a GitHub Projects board in sync with [Wayfinder](https://github.com/mattpocock/skills)
map issues: every open project containing a `wayfinder:map` issue gets its
sub-issues' Status set from the issues' own state (closed / assigned /
blockers / ticket type). Its only write operation is setting Status values —
it never edits issues, views, filters, or anything else. See README.md for
the full state ladder and the map-issue rule.

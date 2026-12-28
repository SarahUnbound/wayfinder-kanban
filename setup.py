#!/usr/bin/env python3
"""One-time setup for wayfinder-kanban.

Idempotent — safe to re-run, especially after editing the vocabulary config:

  1. Writes wayfinder-kanban.config.json if absent (default vocabulary).
  2. Creates the GitHub project (--title), or reuses an open project with
     the same title.
  3. Aligns the project's Status field options with the config vocabulary
     (names, order, colors, descriptions). Note: renaming an option that
     cards already use clears those cards' status — GitHub has no
     rename-preserving behavior for options; the script prints the change.
  4. --demo-repo OWNER/NAME seeds that repo with a demo map (one map issue
     plus five child issues in assorted states), adds everything to the
     project, and runs one sync pass so you can see it work.

Then verify with:  python3 sync_project_status.py --dry-run
Run modes (local schedule vs. always-on GitHub Action): see README.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "wayfinder-kanban.config.json")

PALETTE = {
    "backlog": "GRAY",
    "blocked": "RED",
    "ready_for_human": "PINK",
    "ready_for_agent": "BLUE",
    "in_progress": "YELLOW",
    "done": "ORANGE",
}
DESCRIPTIONS = {
    "backlog": "This item has not been started",
    "blocked": "This item is waiting on another ticket",
    "ready_for_human": "Needs a human to pick it up",
    "ready_for_agent": "An agent can pick this up",
    "in_progress": "This is actively being worked on",
    "done": "This has been completed",
}
DEFAULT_VOCAB = {
    "backlog": "Backlog",
    "blocked": "Blocked",
    "ready_for_human": "Ready for Human",
    "ready_for_agent": "Ready for Agent",
    "in_progress": "In progress",
    "done": "Done",
}

MAP_BODY = """## Destination

Exercise wayfinder-kanban end to end: prove the board derives every card
from issue state without anyone dragging anything.

## Notes

Charted by `setup.py --demo-repo`. Delete this repo when done.

## Decisions so far

(none yet)

## Not yet specified

- A fog item not sharp enough to ticket yet
- Another vague area to revisit later

## Out of scope

(none yet)
"""

DEMO_CHILDREN = [
    ("Demo: research — can an agent run this?", ["wayfinder:research"], {}),
    ("Demo: grilling — what should the fog become?", ["wayfinder:grilling"], {}),
    ("Demo: blocked grilling — waits on the one above", ["wayfinder:grilling"], {"blocked_by_index": 0}),
    ("Demo: claimed research — assigned, agent-runnable", ["wayfinder:research"], {"assignee": "@me"}),
    ("Demo: done — already resolved", ["wayfinder:research"], {"close": True}),
]


class SetupError(Exception):
    pass


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def gql(query: str, **variables) -> dict:
    cmd = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        if value is None:
            continue
        cmd += ["-F", f"{key}={value}"]
    result = run(cmd)
    if result.returncode != 0:
        raise SetupError(f"gh failed: {result.stderr.strip()[:400]}")
    payload = json.loads(result.stdout)
    if payload.get("errors"):
        raise SetupError(f"GraphQL errors: {json.dumps(payload['errors'])[:400]}")
    return payload["data"]


def ensure_config(path: str) -> dict:
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"status_names": DEFAULT_VOCAB}, handle, indent=2)
            handle.write("\n")
        print(f"wrote default config: {path}")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle).get("status_names", DEFAULT_VOCAB)


def get_or_create_project(title: str) -> dict:
    viewer = gql("query { viewer { id login projectsV2(first: 100) "
                 "{ nodes { id number title closed } } } }")["viewer"]
    existing = next((p for p in viewer["projectsV2"]["nodes"]
                     if not p["closed"] and p["title"] == title), None)
    if existing:
        print(f"reusing open project '{title}' (#{existing['number']})")
        return existing
    data = gql("""mutation($o: ID!, $t: String!) {
      createProjectV2(input: {ownerId: $o, title: $t}) {
        projectV2 { id number title }
      }
    }""", o=viewer["id"], t=title)
    project = data["createProjectV2"]["projectV2"]
    print(f"created project '{project['title']}' (#{project['number']})")
    return project


def align_status_field(project: dict, vocab: dict) -> None:
    data = gql("""query($id: ID!) { node(id: $id) { ... on ProjectV2 {
      fields(first: 50) { nodes {
        ... on ProjectV2SingleSelectField { id name options { id name } }
      } } } } }""", id=project["id"])
    node = data["node"]
    status = next((f for f in node["fields"]["nodes"]
                   if f.get("name") == "Status"), None)
    if status is None:
        raise SetupError("project has no Status single-select field; "
                         "add one manually and re-run setup")
    current = [o["name"] for o in status["options"]]
    wanted = [(key, name) for key, name in vocab.items()]
    wanted_names = [name for _, name in wanted]
    if current == wanted_names:
        print("Status field already aligned with the config vocabulary")
        return
    existing_by_name = {o["name"]: o["id"] for o in status["options"]}
    options = [{
        "id": existing_by_name.get(name),
        "name": name,
        "color": PALETTE_COLOR(key),
        "description": DESCRIPTIONS.get(key, ""),
    } for key, name in wanted]
    literals = ", ".join(
        "{id: %s, name: %s, color: %s, description: %s}" % (
            json.dumps(o["id"]) if o["id"] else "null",
            json.dumps(o["name"]), o["color"], json.dumps(o["description"]))
        for o in options)
    gql(f"""mutation {{
      updateProjectV2Field(input: {{
        fieldId: {json.dumps(status["id"])},
        singleSelectOptions: [{literals}]
      }}) {{ __typename }}
    }}""")
    print(f"Status field updated: {current} -> {wanted_names}")
    if set(current) & set(wanted_names) != set(current):
        print("note: options removed from the old list; any cards using them "
              "were reset (re-sync will re-place them)")


def PALETTE_COLOR(key: str) -> str:
    return PALETTE.get(key, "GRAY")


def seed_demo(repo: str, project: dict) -> None:
    if not re.fullmatch(r"[^/\s]+/[^/\s]+", repo):
        raise SetupError("--demo-repo must be OWNER/REPO")
    check = run(["gh", "repo", "view", repo, "--json", "nameWithOwner"])
    if check.returncode != 0:
        raise SetupError(f"demo repo not found or not accessible: {repo}")
    existing = run(["gh", "issue", "list", "--repo", repo, "--state", "all",
                    "--search", '"Demo: wayfinder-kanban map" in:title',
                    "--json", "number"])
    if existing.returncode == 0 and existing.stdout.strip() not in ("", "[]"):
        print(f"demo map already exists in {repo} — skipping seed "
              f"(delete those issues to re-seed)")
        return
    help_out = run(["gh", "issue", "create", "--help"]).stdout
    if "--parent" not in help_out:
        raise SetupError("gh is too old for `issue create --parent`; "
                         "upgrade the GitHub CLI (https://cli.github.com)")

    for name, color, desc in [
        ("wayfinder:map", "1a7f37", "Wayfinder map issue"),
        ("wayfinder:research", "0e8a16", "Agent-runnable research ticket"),
        ("wayfinder:grilling", "d93f0b", "Needs a human session"),
    ]:
        run(["gh", "label", "create", name, "--repo", repo,
             "--color", color, "--description", desc])  # tolerate 'exists'

    def issue_number(stdout: str) -> int:
        match = re.search(r"/issues/(\d+)", stdout)
        if not match:
            raise SetupError(f"could not parse issue number from: {stdout[:200]}")
        return int(match.group(1))

    result = run(["gh", "issue", "create", "--repo", repo,
                  "--title", "Demo: wayfinder-kanban map",
                  "--body", MAP_BODY, "--label", "wayfinder:map"])
    if result.returncode != 0:
        raise SetupError(f"map issue creation failed: {result.stderr[:300]}")
    map_number = issue_number(result.stdout)
    print(f"demo map: {repo}#{map_number}")

    numbers: list[int] = []
    for index, (title, labels, opts) in enumerate(DEMO_CHILDREN, start=1):
        cmd = ["gh", "issue", "create", "--repo", repo, "--title", title,
               "--body", f"## Question\n\nDemo ticket {index} — see the map.",
               "--parent", str(map_number)]
        for label in labels:
            cmd += ["--label", label]
        if opts.get("assignee"):
            cmd += ["--assignee", opts["assignee"]]
        result = run(cmd)
        if result.returncode != 0:
            raise SetupError(f"child {index} creation failed: {result.stderr[:300]}")
        number = issue_number(result.stdout)
        numbers.append(number)
        blocker = opts.get("blocked_by_index")
        if blocker is not None:
            fix = run(["gh", "issue", "edit", str(number), "--repo", repo,
                       "--add-blocked-by", str(numbers[blocker])])
            if fix.returncode != 0:
                print(f"warning: could not link blocker on #{number}: "
                      f"{fix.stderr.strip()[:200]}")
        if opts.get("close"):
            run(["gh", "issue", "close", str(number), "--repo", repo,
                 "--comment", "Demo: resolved."])
    print(f"demo children: {', '.join('#' + str(n) for n in numbers)}")

    for number in [map_number] + numbers:
        node_id = run(["gh", "api", f"repos/{repo}/issues/{number}",
                       "--jq", ".node_id"]).stdout.strip()
        gql("""mutation($p: ID!, $c: ID!) {
               addProjectV2ItemById(input: {projectId: $p, contentId: $c}) {
                 item { id }
               }
             }""", p=project["id"], c=node_id)
    print("all demo issues added to the project")


def run_sync_pass() -> None:
    print("\nrunning one sync pass...")
    result = run([sys.executable,
                  os.path.join(HERE, "sync_project_status.py")])
    print(result.stdout)
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        raise SetupError("sync pass failed")
    print("expected: research->Ready for Agent, grilling->Ready for Human, "
          "blocked grilling->Blocked, claimed research->In progress, "
          "closed->Done, map->Blocked (open children + fog present)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--title", default="Wayfinder Kanban",
                        help="project title (default: 'Wayfinder Kanban')")
    parser.add_argument("--config", default=os.path.join(HERE,
                        "wayfinder-kanban.config.json"),
                        help="vocabulary config path")
    parser.add_argument("--demo-repo", default=None,
                        help="OWNER/REPO to seed with a demo map")
    args = parser.parse_args()

    auth = run(["gh", "auth", "status"])
    if auth.returncode != 0:
        print("gh is not authenticated. Run: gh auth login", file=sys.stderr)
        return 1

    vocab = ensure_config(args.config)
    project = get_or_create_project(args.title)
    align_status_field(project, vocab)
    if args.demo_repo:
        seed_demo(args.demo_repo, project)
        run_sync_pass()

    print("\nnext steps:")
    print("  1. verify:   python3 sync_project_status.py --dry-run")
    print("  2. run mode: see README.md — local cron, or the always-on")
    print("     GitHub Action (needs a 'project'-scope PAT stored as the")
    print("     PROJECT_SYNC_TOKEN repo secret; until then runs skip).")
    print("  3. chart real maps with the wayfinder skill and add the map")
    print("     issue + children to this project; the sync picks them up.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SetupError as exc:
        print(f"setup failed: {exc}", file=sys.stderr)
        sys.exit(1)

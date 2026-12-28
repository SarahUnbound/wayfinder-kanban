#!/usr/bin/env python3
"""Keep GitHub Projects boards in sync with Wayfinder map issue states.

For every open project owned by the authenticated user, find items that are
Wayfinder map issues (label `wayfinder:map`) and set the Status of the map's
sub-issue items — and of the map item itself — to the derived state:

    closed                        -> done
    unassigned + open blocker     -> blocked
    needs-a-human                 -> ready_for_human
    assigned + agent-runnable     -> in_progress
    otherwise                     -> ready_for_agent

"Needs a human" (HITL) = the issue carries a `wayfinder:<type>` label (other
than `wayfinder:map`) whose type is not `research`, or the `ready-for-human`
triage label. State keys map to board column names through the config file
(`status_names`), so the vocabulary is yours: the defaults are
Backlog / Blocked / Ready for Human / Ready for Agent / In progress / Done,
but any names work as long as the project's Status field offers them.

Map issues follow their own rule: Blocked until every sub-issue is closed
AND the map body's "Not yet specified" (fog) section is empty, then
ready_for_human — a finished map's next step (collapsing it into a spec) is
a human decision, not an agent's.

Write surface — deliberately minimal and load-bearing: the ONLY mutation
this script issues is `updateProjectV2ItemFieldValue` on the project's Status
field. It never touches views, layouts, filters, column settings, field
definitions, issue content (labels, comments, state), or any item unrelated
to a map. Do not widen this without a deliberate decision.

Authentication: `gh api` (the script shells out to it). In GitHub Actions the
runner needs a PAT with the `project` scope in GH_TOKEN — the built-in
GITHUB_TOKEN cannot access Projects. Locally it uses the operator's gh auth.

Usage:
    python3 sync_project_status.py                   # apply changes
    python3 sync_project_status.py --dry-run        # log intended changes only
    python3 sync_project_status.py --config c.json  # custom vocabulary
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

DEFAULT_STATUS_NAMES = {
    "backlog": "Backlog",
    "blocked": "Blocked",
    "ready_for_human": "Ready for Human",
    "ready_for_agent": "Ready for Agent",
    "in_progress": "In progress",
    "done": "Done",
}

BULLET_RE = re.compile(r"^\s*([-*+]|\d+[.)])\s+\S")

STATUS_NAMES: dict = {}
DRY_RUN = False


class GraphQLError(Exception):
    pass


def gql(query: str, **variables) -> dict:
    """Run a GraphQL query through the gh CLI and return data, raising on errors."""
    cmd = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        if value is None:
            continue  # omit unset variables; queries declare `= null` defaults
        cmd += ["-F", f"{key}={value}"]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise GraphQLError(f"gh failed: {result.stderr.strip()[:500]}")
    payload = json.loads(result.stdout)
    if payload.get("errors"):
        raise GraphQLError(f"GraphQL errors: {json.dumps(payload['errors'])[:500]}")
    return payload["data"]


VIEWER_QUERY = """
query {
  viewer {
    login
    projectsV2(first: 100) { nodes { id number title closed } }
  }
}
"""

PROJECT_FIELDS_QUERY = """
query($id: ID!) {
  node(id: $id) {
    ... on ProjectV2 {
      fields(first: 50) {
        nodes {
          ... on ProjectV2SingleSelectField { id name options { id name } }
        }
      }
    }
  }
}
"""

PROJECT_ITEMS_QUERY = """
query($id: ID!, $after: String = null) {
  node(id: $id) {
    ... on ProjectV2 {
      items(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          content {
            __typename
            ... on Issue {
              id
              number
              labels(first: 15) { nodes { name } }
            }
          }
          fieldValues(first: 25) {
            nodes {
              ... on ProjectV2ItemFieldSingleSelectValue {
                name
                field { ... on ProjectV2SingleSelectField { name } }
              }
            }
          }
        }
      }
    }
  }
}
"""

ISSUE_QUERY = """
query($id: ID!, $after: String = null) {
  node(id: $id) {
    ... on Issue {
      number
      state
      body
      subIssues(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          number
          state
          labels(first: 15) { nodes { name } }
          assignees(first: 5) { nodes { login } }
          blockedBy(first: 30) { nodes { number state } }
        }
      }
    }
  }
}
"""

MUTATION = """
mutation {
  updateProjectV2ItemFieldValue(input: {
    projectId: "%(project)s", itemId: "%(item)s", fieldId: "%(field)s",
    value: { singleSelectOptionId: "%(option)s" }
  }) { __typename }
}
"""


def load_config(explicit_path: str | None) -> dict:
    """Status vocabulary: built-in defaults, overridden by a config file."""
    names = dict(DEFAULT_STATUS_NAMES)
    candidates = []
    if explicit_path:
        candidates.append(explicit_path)
    else:
        candidates.append("wayfinder-kanban.config.json")
        candidates.append(
            os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "wayfinder-kanban.config.json"))
    for path in candidates:
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            names.update(data.get("status_names", {}))
            break
    return names


def fog_items(body: str | None) -> list[str]:
    """Bullets under the map body's 'Not yet specified' section (the fog)."""
    items: list[str] = []
    inside = False
    for raw in (body or "").splitlines():
        stripped = raw.strip()
        if stripped.startswith("#"):
            inside = stripped.lstrip("#").strip().lower() == "not yet specified"
            continue
        if inside and BULLET_RE.match(raw):
            items.append(stripped)
    return items


def is_hitl(labels: list[str]) -> bool:
    """HITL per Wayfare: first non-map wayfinder type label, unless 'research';
    or the ready-for-human triage label."""
    for label in labels:
        if label.startswith("wayfinder:") and label != "wayfinder:map":
            return label.split(":", 1)[1] != "research"
    return "ready-for-human" in labels


def desired_ticket_state(issue: dict) -> str:
    labels = [n["name"] for n in issue["labels"]["nodes"]]
    if issue["state"] == "CLOSED":
        return "done"
    hitl = is_hitl(labels)
    if issue["assignees"]["nodes"]:
        return "ready_for_human" if hitl else "in_progress"
    if any(b["state"] == "OPEN" for b in issue["blockedBy"]["nodes"]):
        return "blocked"
    return "ready_for_human" if hitl else "ready_for_agent"


def desired_map_state(map_issue: dict) -> str:
    if map_issue["state"] == "CLOSED":
        return "done"
    children_closed = all(c["state"] == "CLOSED" for c in map_issue["subIssues_all"])
    fog_empty = not fog_items(map_issue.get("body"))
    if children_closed and fog_empty:
        return "ready_for_human"
    return "blocked"


def current_status(item: dict) -> str | None:
    for value in item["fieldValues"]["nodes"]:
        field = value.get("field") or {}
        if field.get("name") == "Status":
            return value["name"]
    return None


def paginate_items(node_id: str) -> list:
    """Return every item of a project, paginating past the first 100."""
    nodes: list = []
    after = None
    while True:
        node = gql(PROJECT_ITEMS_QUERY, id=node_id, after=after)["node"]
        if node is None:
            raise GraphQLError(f"project {node_id} not found")
        chunk = node["items"]
        nodes.extend(chunk["nodes"])
        if not chunk["pageInfo"]["hasNextPage"]:
            return nodes
        after = chunk["pageInfo"]["endCursor"]


def fetch_issue(issue_node_id: str) -> dict:
    """Fetch an issue plus ALL its sub-issues (paginated)."""
    data = gql(ISSUE_QUERY, id=issue_node_id, after=None)
    node = data["node"]
    if node is None:
        raise GraphQLError(f"issue {issue_node_id} not found")
    sub = node["subIssues"]
    children = list(sub["nodes"])
    while sub["pageInfo"]["hasNextPage"]:
        data = gql(ISSUE_QUERY, id=issue_node_id,
                    after=sub["pageInfo"]["endCursor"])
        sub = data["node"]["subIssues"]
        children.extend(sub["nodes"])
    node["subIssues_all"] = children
    return node


def plan_change(project, field_id, option_ids, item, issue_number,
                state_key) -> bool:
    """Log (and optionally apply) one status change. True if a change was made."""
    desired = STATUS_NAMES[state_key]
    current = current_status(item)
    if current == desired:
        return False
    if desired not in option_ids:
        print(f"  #{issue_number}: desired status '{desired}' has no option in "
              f"project #{project['number']} — skipped (not creating options)")
        return False
    if DRY_RUN:
        print(f"  [dry-run] #{issue_number}: {current or '(none)'} -> {desired}")
        return True
    mutation = MUTATION % {
        "project": project["id"], "item": item["id"],
        "field": field_id, "option": option_ids[desired],
    }
    gql(mutation)
    print(f"  #{issue_number}: {current or '(none)'} -> {desired}")
    return True


def main(argv: list[str] | None = None) -> int:
    global DRY_RUN
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", help="path to a config JSON file "
                        "(default: ./wayfinder-kanban.config.json)")
    parser.add_argument("--dry-run", action="store_true",
                        help="log intended changes without applying them")
    args = parser.parse_args(argv)

    STATUS_NAMES.update(load_config(args.config))
    DRY_RUN = args.dry_run or os.environ.get(
        "DRY_RUN", "").strip() not in ("", "0", "false", "False")

    errors: list[str] = []
    changes = 0
    maps_seen = 0
    off_board = 0

    viewer = gql(VIEWER_QUERY)["viewer"]
    projects = [p for p in viewer["projectsV2"]["nodes"] if not p["closed"]]
    print(f"viewer={viewer['login']} open_projects={len(projects)} "
          f"dry_run={DRY_RUN}")

    for project in projects:
        pid, number, title = project["id"], project["number"], project["title"]
        try:
            fields = gql(PROJECT_FIELDS_QUERY, id=pid)["node"]["fields"]["nodes"]
        except GraphQLError as exc:
            errors.append(f"project #{number}: fields: {exc}")
            continue
        status_field = next((f for f in fields if f.get("name") == "Status"), None)
        if not status_field:
            print(f"project #{number} '{title}': no Status field — skipped")
            continue

        try:
            items = paginate_items(pid)
        except GraphQLError as exc:
            errors.append(f"project #{number}: items: {exc}")
            continue
        dead = [i for i in items if not i["content"]]
        if dead:
            print(f"  {len(dead)} item(s) have unreadable content — skipped "
                  f"(deleted issues, or a token missing the 'repo' scope)")
        issue_items = [i for i in items
                     if i["content"] and i["content"]["__typename"] == "Issue"]
        by_number = {i["content"]["number"]: i for i in issue_items}
        maps = [i for i in issue_items
                if "wayfinder:map" in [l["name"] for l in i["content"]["labels"]["nodes"]]]
        if not maps:
            print(f"project #{number} '{title}': no wayfinder maps — untouched "
                  f"({len(issue_items)} items)")
            continue

        option_ids = {o["name"]: o["id"] for o in status_field["options"]}
        for map_item in maps:
            map_number = map_item["content"]["number"]
            try:
                map_issue = fetch_issue(map_item["content"]["id"])
            except GraphQLError as exc:
                errors.append(f"project #{number}: map #{map_number}: {exc}")
                continue
            children = map_issue["subIssues_all"]
            maps_seen += 1
            print(f"project #{number} '{title}': map #{map_number} "
                  f"({len(children)} sub-issues)")

            # The map issue's own card.
            if plan_change(project, status_field["id"], option_ids, map_item,
                           map_issue["number"], desired_map_state(map_issue)):
                changes += 1

            # Its children's cards.
            on_board = set()
            for child in children:
                item = by_number.get(child["number"])
                if item is None:
                    off_board += 1
                    print(f"  child #{child['number']}: not on board — skipped "
                          f"(add it as a project item to have it synced)")
                    continue
                on_board.add(child["number"])
                if plan_change(project, status_field["id"], option_ids, item,
                               child["number"], desired_ticket_state(child)):
                    changes += 1

            untouched = [i for i in issue_items
                         if i["content"]["number"] != map_number
                         and i["content"]["number"] not in on_board
                         and i["content"]["number"] not in
                         {c["number"] for c in children}]
            if untouched:
                print(f"  {len(untouched)} item(s) unrelated to this map — untouched")

    print(f"summary: maps={maps_seen} changes={'would-be ' if DRY_RUN else ''}"
          f"{changes} children_off_board={off_board} errors={len(errors)}")
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

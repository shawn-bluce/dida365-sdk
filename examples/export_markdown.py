"""Export every undone task in a project to a Markdown checklist file.

Usage:
    python examples/export_markdown.py <project_name> > output.md
"""

from __future__ import annotations

import sys

import dida365


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("usage: export_markdown.py <project_name>")
    name = sys.argv[1]

    with dida365.Client() as client:
        projects = client.list_projects()
        match = next((p for p in projects if p["name"] == name), None)
        if not match:
            sys.exit(f"no project named {name!r}")

        bundle = client.get_project_with_undone_tasks(project_id=match["id"])

    print(f"# {match['name']}\n")
    for t in bundle.get("tasks", []):
        title = t.get("title") or "(untitled)"
        due = t.get("dueDate") or t.get("startDate") or ""
        suffix = f" — {due[:10]}" if due else ""
        print(f"- [ ] {title}{suffix}")
        if content := (t.get("content") or "").strip():
            for line in content.splitlines():
                print(f"      {line}")


if __name__ == "__main__":
    main()

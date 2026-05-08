"""Print every undone task scheduled for today, grouped by project."""

from __future__ import annotations

from collections import defaultdict

import dida365

PRIORITY_ICON = {0: " ", 1: "↓", 3: "→", 5: "↑"}


def main() -> None:
    with dida365.Client() as client:
        projects = {p["id"]: p["name"] for p in client.list_projects()}
        tasks = client.list_undone_tasks_by_time_query(query_command="today")

    grouped: dict[str, list[dict]] = defaultdict(list)
    for t in tasks:
        proj = projects.get(t.get("project_id") or t.get("projectId"), "(unknown)")
        grouped[proj].append(t)

    if not grouped:
        print("no tasks for today 🎉")
        return

    for proj_name, items in grouped.items():
        print(f"\n# {proj_name}")
        for t in items:
            icon = PRIORITY_ICON.get(t.get("priority", 0), " ")
            print(f"  {icon} {t.get('title', '(untitled)')}")


if __name__ == "__main__":
    main()

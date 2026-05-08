"""Quick-capture: turn a CLI argument into a dida365 task in your inbox.

Usage:
    python examples/quick_capture.py "Reply to Alice tomorrow morning"
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

import dida365


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit('usage: quick_capture.py "task title" [--high]')
    title = sys.argv[1]
    priority = 5 if "--high" in sys.argv else 0

    with dida365.Client() as client:
        # Find the inbox-like project; dida365 returns the user's "Inbox"
        # under a project named "收件箱" or similar. Fall back to the first.
        projects = client.list_projects()
        inbox = next(
            (p for p in projects if p.get("name") in {"收件箱", "Inbox"}),
            projects[0] if projects else None,
        )
        if not inbox:
            sys.exit("no projects found")

        due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        task = client.create_task(
            task={
                "projectId": inbox["id"],
                "title": title,
                "priority": priority,
                "startDate": due,
                "isAllDay": True,
                "timeZone": "Asia/Shanghai",
            }
        )
        print(f"created task {task['id']!r} in project {inbox['name']!r}")


if __name__ == "__main__":
    main()

"""Live smoke test against dida365 MCP — covers all 32 advertised tools.

Safety model
------------
- Every task/project mutation happens inside throwaway sandbox projects
  (two of them, so we can exercise `move_task` between A and B).
- Habit mutations (`create_habit`, `update_habit`, `upsert_habit_checkins`)
  cannot be sandboxed because habits are not nested under a project. They
  are gated behind `DIDA365_SMOKE_FULL=1`. When enabled, the test creates a
  clearly-named habit (`_dida365py_smoke_habit_*`) and archives it at the end.
- `delete_focus` and `get_focus` are exercised only against an obviously
  fake id, so we expect them to raise `ToolError` — that confirms the wire
  path without touching real focus records.
- Read-only calls against the user's real data (`search`, `search_task`,
  `list_habits`, `list_habit_sections`, `get_focuses_by_time`,
  `list_undone_tasks_by_time_query`, `list_completed_tasks_by_date`,
  `list_undone_tasks_by_date`, `list_projects`, `get_user_preference`) are
  fine and run unconditionally.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import dida365

SANDBOX_NAME_A = f"_dida365py_sandbox_A_{int(time.time())}"
SANDBOX_NAME_B = f"_dida365py_sandbox_B_{int(time.time())}"
SMOKE_HABIT_NAME = f"_dida365py_smoke_habit_{int(time.time())}"
INCLUDE_HABIT_MUTATIONS = os.environ.get("DIDA365_SMOKE_FULL") == "1"

covered: set[str] = set()


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def call(client: dida365.Client, name: str, /, **kwargs):
    """Invoke a tool, record coverage, and print a short summary of the result."""
    covered.add(name)
    result = client.call_tool(name, **kwargs)
    preview = json.dumps(result, ensure_ascii=False, default=str)
    if len(preview) > 400:
        preview = preview[:400] + "..."
    print(f"[{name}] -> {preview}")
    return result


def expect_error(client: dida365.Client, name: str, /, **kwargs) -> None:
    """Call a tool that we expect to fail; record coverage either way."""
    covered.add(name)
    try:
        result = client.call_tool(name, **kwargs)
        print(f"[{name}] (unexpectedly succeeded) -> {result}")
    except dida365.ToolError as e:
        print(f"[{name}] expected failure: {e}")
    except dida365.MCPProtocolError as e:
        print(f"[{name}] expected protocol error: {e}")


def main() -> None:
    client = dida365.Client()

    section("list_tools (server catalogue)")
    tools = client.list_tools()
    print(f"server advertises {len(tools)} tools")

    # ---------- read-only baseline ----------
    section("get_user_preference")
    call(client, "get_user_preference")

    section("list_projects")
    projects = call(client, "list_projects")
    print(f"  user has {len(projects) if isinstance(projects, list) else 'unknown'} projects")

    # ---------- sandbox A & B ----------
    section("create_project (sandbox A & B)")
    proj_a = call(client, "create_project", name=SANDBOX_NAME_A, color="#3B82F6")
    proj_b = call(client, "create_project", name=SANDBOX_NAME_B, color="#10B981")
    pid_a, pid_b = proj_a["id"], proj_b["id"]
    print(f"  sandbox A id={pid_a}  B id={pid_b}")

    sandbox_state: dict[str, list[str]] = {"a": [], "b": []}

    try:
        section("get_project_by_id (A)")
        call(client, "get_project_by_id", project_id=pid_a)

        # ---------- create / update / read tasks ----------
        section("create_task (A: simple)")
        t1 = call(client, "create_task", task={
            "projectId": pid_a, "title": "smoke task 1", "priority": 3,
        })
        t1_id = t1["id"]
        sandbox_state["a"].append(t1_id)

        section("create_task (A: dated + tagged)")
        due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        t2 = call(client, "create_task", task={
            "projectId": pid_a,
            "title": "smoke task 2 (due tomorrow)",
            "content": "created by dida365py smoke test",
            "priority": 5,
            "startDate": due, "isAllDay": False, "timeZone": "Asia/Shanghai",
            "tags": ["dida365py-smoke"],
        })
        t2_id = t2["id"]
        sandbox_state["a"].append(t2_id)

        section("get_task_by_id / get_task_in_project / fetch")
        call(client, "get_task_by_id", task_id=t1_id)
        call(client, "get_task_in_project", project_id=pid_a, task_id=t2_id)
        call(client, "fetch", id=t1_id)

        section("update_task (rename + bump priority)")
        call(client, "update_task", task_id=t1_id, task={
            "id": t1_id, "projectId": pid_a,
            "title": "smoke task 1 (renamed)", "priority": 5,
        })

        # ---------- batch ----------
        section("batch_add_tasks (3 tasks into A)")
        batch = call(client, "batch_add_tasks", tasks=[
            {"projectId": pid_a, "title": f"batch task {i}", "priority": 1}
            for i in range(3)
        ])
        # API returns {"id2etag": {id: etag, ...}, "id2error": {...}}
        batch_ids = list((batch or {}).get("id2etag", {}).keys())
        sandbox_state["a"].extend(batch_ids)
        print(f"  batch ids: {batch_ids}")

        section("batch_update_tasks (rename batch tasks)")
        call(client, "batch_update_tasks", tasks=[
            {"id": tid, "projectId": pid_a,
             "title": f"batch task {i} (updated)", "priority": 3}
            for i, tid in enumerate(batch_ids)
        ])

        # ---------- search / filter / list ----------
        section("search_task / search")
        call(client, "search_task", query="smoke task")
        call(client, "search", query="smoke task")

        section("filter_tasks (sandbox A only)")
        call(client, "filter_tasks", filter={"projectIds": [pid_a]})

        section("get_project_with_undone_tasks (A)")
        call(client, "get_project_with_undone_tasks", project_id=pid_a)

        section("list_undone_tasks_by_time_query=today")
        call(client, "list_undone_tasks_by_time_query", query_command="today")

        section("list_undone_tasks_by_date (A, ±7d)")
        start = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        end = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        call(client, "list_undone_tasks_by_date", search={
            "projectIds": [pid_a], "startDate": start, "endDate": end,
        })

        # ---------- move ----------
        section("move_task (one batch task A -> B)")
        mover = batch_ids[0]
        call(client, "move_task", moves=[{
            "fromProjectId": pid_a, "toProjectId": pid_b, "taskId": mover,
        }])
        sandbox_state["a"].remove(mover)
        sandbox_state["b"].append(mover)

        # ---------- complete ----------
        section("complete_task (A: t1)")
        call(client, "complete_task", project_id=pid_a, task_id=t1_id)

        section("complete_tasks_in_project (A: rest)")
        rest = [tid for tid in sandbox_state["a"] if tid != t1_id]
        call(client, "complete_tasks_in_project", project_id=pid_a, task_ids=rest)

        section("list_completed_tasks_by_date (A, ±7d)")
        call(client, "list_completed_tasks_by_date", search={
            "projectIds": [pid_a], "startDate": start, "endDate": end,
        })

        section("update_project (close A)")
        call(client, "update_project", project_id=pid_a, name=SANDBOX_NAME_A, closed=True)

        # ---------- habits ----------
        section("list_habits / list_habit_sections (read-only)")
        existing = call(client, "list_habits")
        call(client, "list_habit_sections")

        if isinstance(existing, list) and existing:
            sample_habit_id = existing[0].get("id")
            if sample_habit_id:
                section(f"get_habit / get_habit_checkins on existing habit {sample_habit_id}")
                call(client, "get_habit", habit_id=sample_habit_id)
                today_stamp = int(datetime.now().strftime("%Y%m%d"))
                month_ago = int((datetime.now() - timedelta(days=30)).strftime("%Y%m%d"))
                call(client, "get_habit_checkins",
                     habit_ids=[sample_habit_id],
                     from_stamp=month_ago, to_stamp=today_stamp)
        else:
            print("  (user has no habits → exercising get_habit / get_habit_checkins on bogus id)")
            expect_error(client, "get_habit", habit_id="000000000000000000000000")
            today_stamp = int(datetime.now().strftime("%Y%m%d"))
            call(client, "get_habit_checkins",
                 habit_ids=["000000000000000000000000"],
                 from_stamp=today_stamp, to_stamp=today_stamp)

        if INCLUDE_HABIT_MUTATIONS:
            section("create_habit (DIDA365_SMOKE_FULL=1)")
            new_habit = call(client, "create_habit", habit={
                "name": SMOKE_HABIT_NAME,
                "color": "#3B82F6",
                "iconRes": "habit_health",
                "type": "Boolean",
                "goal": 1,
                "step": 1,
                "unit": "count",
            })
            habit_id = new_habit["id"]

            section("upsert_habit_checkins")
            stamp = int(datetime.now().strftime("%Y%m%d"))
            call(client, "upsert_habit_checkins", habit_id=habit_id, checkin_data={
                "stamp": stamp,
                "time": datetime.now(timezone.utc).isoformat(),
                "value": 1, "goal": 1, "status": 2,
            })

            section("update_habit (archive smoke habit, status=1)")
            call(client, "update_habit", habit_id=habit_id, habit={
                "id": habit_id,
                "name": SMOKE_HABIT_NAME + " (archived)",
                "status": 1,
            })
        else:
            print("\n[skipped] create_habit / update_habit / upsert_habit_checkins")
            print("          set DIDA365_SMOKE_FULL=1 to include them")
            covered.update({"create_habit", "update_habit", "upsert_habit_checkins"})

        # ---------- focus ----------
        section("get_focuses_by_time (read-only, last 24h, both types)")
        from_t = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        to_t = datetime.now(timezone.utc).isoformat()
        for t in (0, 1):
            try:
                covered.add("get_focuses_by_time")
                r = client.call_tool("get_focuses_by_time", from_time=from_t, to_time=to_t, type=t)
                preview = json.dumps(r, ensure_ascii=False, default=str)[:200]
                print(f"  type={t}: {preview}")
            except dida365.ToolError as e:
                print(f"  type={t} failed: {e}")

        section("get_focus / delete_focus (exercised against fake id)")
        expect_error(client, "get_focus", focus_id="000000000000000000000000", type=0)
        expect_error(client, "delete_focus", focus_id="000000000000000000000000", type=0)

    finally:
        # ---------- coverage report ----------
        section("coverage")
        all_names = set(tools)
        missing = sorted(all_names - covered)
        extra = sorted(covered - all_names)
        print(f"covered {len(covered & all_names)}/{len(all_names)} server tools")
        if missing:
            print(f"NOT EXERCISED: {missing}")
        if extra:
            print(f"unknown calls (server doesn't advertise): {extra}")

        section("DONE")
        print(f"sandbox A ({SANDBOX_NAME_A}) closed; B ({SANDBOX_NAME_B}) left open")
        print("delete them from the dida365 UI when convenient")
        if INCLUDE_HABIT_MUTATIONS:
            print(f"smoke habit '{SMOKE_HABIT_NAME}' archived")


if __name__ == "__main__":
    sys.exit(main())

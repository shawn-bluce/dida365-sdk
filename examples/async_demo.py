"""Demonstrate the async client by fetching projects + today concurrently."""

from __future__ import annotations

import asyncio

import dida365


async def main() -> None:
    async with dida365.AsyncClient() as client:
        projects, today = await asyncio.gather(
            client.list_projects(),
            client.list_undone_tasks_by_time_query(query_command="today"),
        )
        print(f"{len(projects)} projects, {len(today)} undone tasks today")
        for p in projects[:5]:
            print(f"  - {p['name']} ({p['id']})")


if __name__ == "__main__":
    asyncio.run(main())

"""Checks the tools and the guardrail without calling Claude (no API key needed).

Run with:  python test_agent.py
"""

import asyncio
import tempfile
from pathlib import Path

import agent
import task_store


def run(coro):
    return asyncio.run(coro)


def text_of(result):
    return result["content"][0]["text"]


def main():
    with tempfile.TemporaryDirectory() as folder:
        # Point storage and the log at a temporary folder, not the real files.
        task_store.TASKS_FILE = Path(folder) / "tasks.json"
        agent.LOG_FILE = Path(folder) / "agent_log.txt"

        # Storage
        assert task_store.load_tasks() == []
        assert task_store.describe([]) == "The list is empty."

        # Tools, called the way the agent calls them
        handler = agent.add_task.handler
        assert text_of(run(handler({"title": "Pay rent", "due": "2026-12-12"}))) == "Added task 1: Pay rent"
        assert text_of(run(handler({"title": "Buy milk"}))) == "Added task 2: Buy milk"

        bad_date = run(handler({"title": "X", "due": "next Friday"}))
        assert bad_date.get("is_error") is True, bad_date
        empty = run(handler({"title": "   "}))
        assert empty.get("is_error") is True and "title" in text_of(empty)

        listing = text_of(run(agent.list_tasks.handler({})))
        assert listing == "1. [ ] Pay rent (due 2026-12-12)\n2. [ ] Buy milk", listing

        done = run(agent.complete_task.handler({"task_id": 2}))
        assert text_of(done) == "Marked task 2 as done: Buy milk"
        assert "2. [x] Buy milk" in text_of(run(agent.list_tasks.handler({})))

        missing = run(agent.complete_task.handler({"task_id": 99}))
        assert missing.get("is_error") is True and "99" in text_of(missing)

        deleted = run(agent.delete_task.handler({"task_id": 1}))
        assert text_of(deleted) == "Deleted task 1: Pay rent", deleted
        assert text_of(run(agent.list_tasks.handler({}))) == "2. [x] Buy milk"
        gone = run(agent.delete_task.handler({"task_id": 1}))
        assert gone.get("is_error") is True and "1" in text_of(gone)

        # Guardrail: our tools are allowed, anything else is denied, all logged
        allowed = run(agent.guard_and_log({"tool_name": "mcp__tasks__list_tasks", "tool_input": {}}, "id1", None))
        assert allowed == {}
        denied = run(agent.guard_and_log({"tool_name": "Bash", "tool_input": {"command": "dir"}}, "id2", None))
        assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
        log = agent.LOG_FILE.read_text(encoding="utf-8")
        assert "mcp__tasks__list_tasks" in log and "Bash" in log

        # Settings
        assert agent.options.tools == []
        assert agent.options.allowed_tools == agent.OUR_TOOLS
        assert set(agent.options.mcp_servers) == {"tasks"}

    print("All checks passed.")


if __name__ == "__main__":
    main()

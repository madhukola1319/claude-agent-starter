"""Plain Python storage for the to-do list. No AI in here.

The agent never touches tasks.json directly. It can only call the
tools in agent.py, and those tools call these functions. Keeping this part
plain Python means you can test it without an API key (see test_task_store.py).
"""

import json
from datetime import date
from pathlib import Path

TASKS_FILE = Path(__file__).with_name("tasks.json")


def load_tasks(path=None):
    path = path or TASKS_FILE
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save_tasks(tasks, path=None):
    path = path or TASKS_FILE
    path.write_text(json.dumps(tasks, indent=2), encoding="utf-8")


def add_task(title, due=None, path=None):
    """Add a task and return it. `due` must be YYYY-MM-DD or None."""
    title = title.strip()
    if not title:
        raise ValueError("The task needs a title.")
    if due:
        date.fromisoformat(due)  # raises ValueError if it isn't YYYY-MM-DD
    tasks = load_tasks(path)
    task = {
        "id": max((t["id"] for t in tasks), default=0) + 1,
        "title": title,
        "due": due or None,
        "done": False,
    }
    tasks.append(task)
    save_tasks(tasks, path)
    return task


def complete_task(task_id, path=None):
    """Mark a task done and return it. Raises KeyError if there's no such task."""
    tasks = load_tasks(path)
    for task in tasks:
        if task["id"] == task_id:
            task["done"] = True
            save_tasks(tasks, path)
            return task
    raise KeyError(f"There is no task number {task_id}.")


def delete_task(task_id, path=None):
    """Remove a task and return it. Raises KeyError if there's no such task."""
    tasks = load_tasks(path)
    for task in tasks:
        if task["id"] == task_id:
            tasks.remove(task)
            save_tasks(tasks, path)
            return task
    raise KeyError(f"There is no task number {task_id}.")


def due_soon(days=3, today=None, path=None):
    """Return unfinished tasks that are overdue or due within `days` days."""
    today = today or date.today()
    soon = []
    for task in load_tasks(path):
        if task["done"] or not task["due"]:
            continue
        if (date.fromisoformat(task["due"]) - today).days <= days:
            soon.append(task)
    return sorted(soon, key=lambda t: t["due"])


def describe(tasks):
    """Turn tasks into short text lines that the model can read."""
    if not tasks:
        return "The list is empty."
    lines = []
    for t in tasks:
        box = "[x]" if t["done"] else "[ ]"
        due = f" (due {t['due']})" if t["due"] else ""
        lines.append(f"{t['id']}. {box} {t['title']}{due}")
    return "\n".join(lines)

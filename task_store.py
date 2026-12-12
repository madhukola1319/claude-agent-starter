"""Plain Python storage for the to-do list. No AI in here.

The agent never touches the stored tasks directly. It can only call the
tools in agent.py, and those tools call these functions. Keeping this part
plain Python means you can test it without an API key (see test_agent.py).

Where the tasks are kept:
  - If DATABASE_URL is set (in .env), in a Postgres table: agent.tasks.
    "agent" is a schema, a separate set of tables inside the database, so the
    to-do list never mixes with other apps that share the database (such as
    flask-hello, whose tables live in the default "public" schema).
  - Otherwise, in tasks.json next to this file. The tests use this.
"""

import contextlib
import json
import os
from datetime import date
from pathlib import Path

TASKS_FILE = Path(__file__).with_name("tasks.json")


def using_database():
    return bool(os.environ.get("DATABASE_URL"))


# --- Postgres ---------------------------------------------------------------

_table_ready = False

CREATE_TABLE = """
CREATE SCHEMA IF NOT EXISTS agent;
CREATE TABLE IF NOT EXISTS agent.tasks (
    id         serial PRIMARY KEY,
    title      text NOT NULL,
    due        date,
    done       boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS agent.handled_emails (
    email_id   text PRIMARY KEY,
    handled_at timestamptz NOT NULL DEFAULT now()
);
"""


def _connect():
    """Open a connection, creating the schema and table the first time."""
    import psycopg  # only needed when a database is in use
    from psycopg.rows import dict_row

    global _table_ready
    # Give up after 10 seconds, so a wrong or unreachable address gives an
    # error instead of freezing the agent.
    conn = psycopg.connect(
        os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=10
    )
    if not _table_ready:
        conn.execute(CREATE_TABLE)
        conn.commit()
        _table_ready = True
    return conn


def _as_task(row):
    """A database row as the same dict shape the JSON file uses."""
    return {
        "id": row["id"],
        "title": row["title"],
        "due": row["due"].isoformat() if row["due"] else None,
        "done": row["done"],
    }


def _db_run(sql, params=()):
    """Run one statement in its own transaction and return the rows as tasks."""
    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_as_task(row) for row in rows]


# --- tasks.json ---------------------------------------------------------------

def _load_file():
    if not TASKS_FILE.exists():
        return []
    return json.loads(TASKS_FILE.read_text(encoding="utf-8"))


def _save_file(tasks):
    TASKS_FILE.write_text(json.dumps(tasks, indent=2), encoding="utf-8")


# --- What the tools call ------------------------------------------------------

def load_tasks():
    """Every task, in the order they were added."""
    if using_database():
        return _db_run("SELECT id, title, due, done FROM agent.tasks ORDER BY id")
    return _load_file()


def add_task(title, due=None):
    """Add a task and return it. `due` must be YYYY-MM-DD or None."""
    title = title.strip()
    if not title:
        raise ValueError("The task needs a title.")
    if due:
        date.fromisoformat(due)  # raises ValueError if it isn't YYYY-MM-DD
    due = due or None

    if using_database():
        return _db_run(
            "INSERT INTO agent.tasks (title, due) VALUES (%s, %s) "
            "RETURNING id, title, due, done",
            (title, due),
        )[0]

    tasks = _load_file()
    task = {
        "id": max((t["id"] for t in tasks), default=0) + 1,
        "title": title,
        "due": due,
        "done": False,
    }
    tasks.append(task)
    _save_file(tasks)
    return task


def complete_task(task_id):
    """Mark a task done and return it. Raises KeyError if there's no such task."""
    if using_database():
        rows = _db_run(
            "UPDATE agent.tasks SET done = true WHERE id = %s "
            "RETURNING id, title, due, done",
            (task_id,),
        )
        if rows:
            return rows[0]
    else:
        tasks = _load_file()
        for task in tasks:
            if task["id"] == task_id:
                task["done"] = True
                _save_file(tasks)
                return task
    raise KeyError(f"There is no task number {task_id}.")


def delete_task(task_id):
    """Remove a task and return it. Raises KeyError if there's no such task."""
    if using_database():
        rows = _db_run(
            "DELETE FROM agent.tasks WHERE id = %s RETURNING id, title, due, done",
            (task_id,),
        )
        if rows:
            return rows[0]
    else:
        tasks = _load_file()
        for task in tasks:
            if task["id"] == task_id:
                tasks.remove(task)
                _save_file(tasks)
                return task
    raise KeyError(f"There is no task number {task_id}.")


def due_soon(days=3, today=None):
    """Return unfinished tasks that are overdue or due within `days` days."""
    today = today or date.today()
    soon = []
    for task in load_tasks():
        if task["done"] or not task["due"]:
            continue
        if (date.fromisoformat(task["due"]) - today).days <= days:
            soon.append(task)
    return sorted(soon, key=lambda t: t["due"])


# --- Emails already handled (used by email_watcher.py) --------------------------

def _emails_file():
    return TASKS_FILE.with_name("handled_emails.json")


def _load_email_ids():
    path = _emails_file()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


@contextlib.contextmanager
def email_lock():
    """Let only one program read the inbox at a time. Gives True if it's our turn.

    Your PC and Render share the inbox and the list, so without this both could
    pick up the same email and add its task twice. The database holds the lock
    and frees it by itself if the program crashes.
    """
    if not using_database():
        yield True
        return
    conn = _connect()
    try:
        # The number is arbitrary; it just has to be the same everywhere.
        row = conn.execute("SELECT pg_try_advisory_lock(5001993) AS ours").fetchone()
        conn.commit()
        yield row["ours"]
    finally:
        conn.close()


def email_seen(email_id):
    """Has this email been handled before?"""
    if using_database():
        with _connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM agent.handled_emails WHERE email_id = %s", (email_id,)
            ).fetchone()
        return row is not None
    return email_id in _load_email_ids()


def remember_email(email_id):
    """Note that an email has been handled. Only its ID is kept, not its text."""
    if using_database():
        with _connect() as conn:
            conn.execute(
                "INSERT INTO agent.handled_emails (email_id) VALUES (%s) "
                "ON CONFLICT DO NOTHING",
                (email_id,),
            )
    else:
        _emails_file().write_text(
            json.dumps(_load_email_ids() + [email_id]), encoding="utf-8"
        )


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

"""Checks the email watcher without Gmail or Claude (no password or key needed).

Run with:  python test_email.py
"""

import asyncio
import os
import re
import tempfile
from email.message import EmailMessage
from pathlib import Path

import email_watcher as watcher
import task_store

ME = "me@example.com"
GENUINE = ("mx.google.com; dkim=pass header.i=@example.com; spf=pass (google.com: domain of "
           "me@example.com) smtp.mailfrom=me@example.com; dmarc=pass (p=NONE) header.from=example.com")


def make(sender=ME, subject="Hi", body="Hello", auth=GENUINE, msg_id="<1@x>", html=False):
    message = EmailMessage()
    if auth:
        message["Authentication-Results"] = auth
    message["From"], message["Subject"], message["Message-ID"] = sender, subject, msg_id
    message.set_content(body, subtype="html" if html else "plain")
    return message


class FakeInbox:
    """Behaves like Gmail's inbox, as far as the watcher needs."""

    def __init__(self, messages):
        self.messages = {str(n): m for n, m in enumerate(messages, 1)}
        self.read = set()

    def uid(self, command, uid, *args):
        if command == "search":
            assert args[0:2] == ("UNSEEN", "FROM")
            assert args[3:] == ("X-GM-RAW", '"-filename:pdf"')  # Gmail leaves out PDFs
            wanted = args[2].strip('"')
            return "OK", [" ".join(
                u for u, m in self.messages.items()
                if u not in self.read and wanted in str(m["From"]).lower()
            ).encode()]
        if command == "fetch":
            assert "PEEK" in args[0]  # looking must not mark it as read
            raw = self.messages[uid].as_bytes()
            if "[HEADER]" in args[0]:
                raw = re.split(rb"\r?\n\r?\n", raw)[0] + b"\r\n\r\n"
            return "OK", [(b"1 (BODY[]", raw), b")"]
        assert command == "store" and args == ("+FLAGS", r"(\Seen)")
        self.read.add(uid)
        return "OK", [None]

    def logout(self):
        pass


def check_senders():
    genuine = lambda auth: watcher.sender_is_genuine(make(auth=auth), ME)
    assert genuine(GENUINE)
    assert not genuine(None)
    assert not genuine(GENUINE.replace("dmarc=pass", "dmarc=fail"))
    assert not genuine(GENUINE.replace("mx.google.com", "mx.evil.com"))
    assert not genuine(GENUINE.replace("header.from=example.com", "header.from=evil.com"))
    # A "pass" hidden in a comment or in quotes doesn't count
    assert not genuine("mx.google.com; spf=pass (x; dmarc=pass header.from=example.com; y) a=b")
    assert not genuine('mx.google.com; spf=pass smtp.mailfrom="; dmarc=pass header.from=example.com; "@evil.com')
    # Nor does a faker's own header below Gmail's
    faked = make(auth=GENUINE.replace("dmarc=pass", "dmarc=fail"))
    faked._headers.append(faked.policy.header_store_parse("Authentication-Results", GENUINE))
    assert not watcher.sender_is_genuine(faked, ME)

    assert watcher.sender_of(make(sender="Me <ME@Example.com>")) == ME
    assert watcher.sender_of(make(sender=f"{ME}, other@evil.com")) is None
    assert watcher.sender_of(make(sender=f'"{ME}" <other@evil.com>')) == "other@evil.com"


def check_pdfs():
    """An email with a PDF is for the invoicing agent: never read by Claude, still unread."""
    async def must_not_ask(*args):
        raise AssertionError("the agent was shown an email with a PDF")

    original, watcher.ask_agent = watcher.ask_agent, must_not_ask
    try:
        for kind, name in [("pdf", "invoice.pdf"), ("octet-stream", "INVOICE.PDF"), ("pdf", None)]:
            message = make(msg_id="<pdf@x>")
            message.add_attachment(b"%PDF-1.4", maintype="application", subtype=kind, filename=name)
            inbox = FakeInbox([message])
            watcher.ignored.clear()
            assert watcher.handle(inbox, "1", {ME}) == 0
            assert inbox.read == set() and watcher.ignored == {"1"}
        photo = make()
        photo.add_attachment(b"x", maintype="image", subtype="png", filename="photo.png")
        assert not watcher.has_pdf(photo) and not watcher.has_pdf(make())
    finally:
        watcher.ask_agent = original
        watcher.ignored.clear()


def check_guard():
    guard = watcher.email_options().hooks["PreToolUse"][0].hooks[0]
    call = lambda name: asyncio.run(guard({"tool_name": name, "tool_input": {}}, "id", None))
    assert call("mcp__tasks__delete_task")["hookSpecificOutput"]["permissionDecision"] == "deny"
    for _ in range(watcher.MAX_TASKS_PER_EMAIL):
        assert call(watcher.ADD_TASK) == {}
    assert call(watcher.ADD_TASK)["hookSpecificOutput"]["permissionDecision"] == "deny"


def check_flow():
    asked = []

    async def fake_agent(sender, subject, sent, body):
        asked.append((subject, body))
        if subject == "Broken":
            raise RuntimeError("no answer")
        return (1 if "task" in body else 0), 0.0001

    inbox = FakeInbox([
        make(subject="Add", body="Please add a task", msg_id="<a@x>"),
        make(subject="Chat", body="<style>x{}</style><p>Lunch?</p>", msg_id="<b@x>", html=True),
        make(sender="stranger@evil.com", subject="Stranger", body="add a task", msg_id="<c@x>"),
        make(subject="Fake", body="add a task", auth=None, msg_id="<d@x>"),
        make(subject="Broken", msg_id="<e@x>"),
        make(subject="Add again", body="Please add a task", msg_id="<a@x>"),  # same ID as the first
    ])
    watcher.ask_agent = fake_agent
    watcher.open_inbox = lambda address, password: inbox

    assert watcher.check_inbox() == (1, 1)
    assert asked == [("Add", "Please add a task"), ("Chat", "Lunch?"), ("Broken", "Hello")], asked
    assert inbox.read == {"1", "2", "6"}  # ignored and failed emails stay unread

    # Later checks only retry the broken one, and then give up on it
    # (forgetting what's only in memory, as a restart would)
    results = []
    for _ in range(4):
        watcher.ignored.clear()
        results.append(watcher.check_inbox())
    assert results == [(0, 1), (0, 1), (0, 0), (0, 0)], results
    assert [subject for subject, _ in asked].count("Broken") == watcher.MAX_ATTEMPTS
    assert len(asked) == 2 + watcher.MAX_ATTEMPTS

    # Even if an email is marked unread again, its task isn't added twice
    inbox.read.discard("1")
    assert watcher.check_inbox() == (0, 0) and "1" in inbox.read


def check_chat():
    list_text = lambda: asyncio.run(watcher.agent.list_tasks.handler({}))["content"][0]["text"]
    calls = []

    def result(value):
        def fake():
            calls.append(value)
            if isinstance(value, Exception):
                raise value
            return value
        watcher.check_inbox = fake
        watcher._last_chat_check = None

    result((2, 0))
    assert list_text().startswith("Note: 2 new task(s) were just added from email.")
    assert list_text() == "The list is empty." and len(calls) == 1  # at most one check a minute
    result((0, 0))
    assert list_text() == "The list is empty."
    result(None)
    assert "another program" in list_text()
    result(OSError("secret detail"))  # the list still works, without the details
    text = list_text()
    assert "couldn't be checked" in text and "The list is empty." in text and "secret" not in text
    result((1, 1))
    due = asyncio.run(watcher.agent.due_soon.handler({}))["content"][0]["text"]
    assert "1 new task(s)" in due and "1 email(s) couldn't be read" in due and "Nothing is overdue" in due


def main():
    # Never touch the real database, inbox or files.
    os.environ.pop("DATABASE_URL", None)
    os.environ.update(EMAIL_ADDRESS="test@example.com", EMAIL_APP_PASSWORD="ab cd",
                      EMAIL_ALLOWED_SENDERS=f" {ME.upper()} ,")
    with tempfile.TemporaryDirectory() as folder:
        task_store.TASKS_FILE = Path(folder) / "tasks.json"
        watcher.agent.LOG_FILE = Path(folder) / "agent_log.txt"
        assert watcher.settings() == ("test@example.com", "abcd", {ME})
        check_senders()
        check_guard()
        check_pdfs()
        check_flow()
        check_chat()

        os.environ["EMAIL_ALLOWED_SENDERS"] = ""
        try:
            watcher.settings()
            raise AssertionError("it should refuse to run without approved senders")
        except watcher.SettingsError:
            pass
    print("All email checks passed.")


if __name__ == "__main__":
    main()

"""Checks the chat page without calling Claude (no API key needed).

Run with:  python test_web.py
"""

import web

LOCAL = {"base_url": f"http://127.0.0.1:{web.PORT}"}


def main():
    client = web.app.test_client()

    # Loading web.py must not start the agent's thread. Render's gunicorn loads
    # the app and then forks, and a thread started before the fork is lost.
    assert web.runner.loop is None

    # A stand-in for the agent, so no real request is made.
    asked = []

    def fake_ask(text):
        asked.append(text)
        return {"reply": "You have **2** tasks.", "tools": [{"name": "list_tasks", "input": {}}],
                "steps": 2, "cost": 0.001}

    web.runner.ask = fake_ask
    web.runner.new_chat = lambda: asked.append("<new chat>")

    # The page loads
    page = client.get("/", **LOCAL)
    assert page.status_code == 200 and b"To-do agent" in page.data

    # A message goes to the agent and the reply comes back as JSON
    reply = client.post("/chat", json={"message": "  what's on my list?  "}, **LOCAL)
    assert reply.status_code == 200, reply.data
    assert reply.get_json()["reply"] == "You have **2** tasks."
    assert asked == ["what's on my list?"]

    # Bad messages are refused before reaching the agent
    assert client.post("/chat", json={"message": "   "}, **LOCAL).status_code == 400
    assert client.post("/chat", json={"message": "x" * 5000}, **LOCAL).status_code == 400
    assert client.post("/chat", data="message=hi", **LOCAL).status_code == 400  # not JSON

    # New chat
    assert client.post("/new", json={}, **LOCAL).status_code == 200
    assert asked[-1] == "<new chat>"

    # Requests addressed to another host name are refused
    evil = client.post("/chat", json={"message": "hi"}, base_url=f"http://evil.example:{web.PORT}")
    assert evil.status_code == 403
    assert len(asked) == 2  # the agent was never asked

    # With a password set (as on Render), nothing works until you log in
    web.APP_PASSWORD = "open sesame"
    web.time.sleep = lambda seconds: None  # skip the wrong-password pause
    locked = web.app.test_client()
    page = locked.get("/", **LOCAL)
    assert page.status_code == 302 and page.headers["Location"].endswith("/login")
    blocked = locked.post("/chat", json={"message": "hi"}, **LOCAL)
    assert blocked.status_code == 401
    wrong = locked.post("/login", data={"password": "guess"}, **LOCAL)
    assert wrong.status_code == 200 and b"That password isn" in wrong.data
    assert locked.get("/", **LOCAL).status_code == 302
    right = locked.post("/login", data={"password": "open sesame"}, **LOCAL)
    assert right.status_code == 302
    page = locked.get("/", **LOCAL)
    assert page.status_code == 200 and b"Log out" in page.data
    assert locked.post("/chat", json={"message": "hi"}, **LOCAL).status_code == 200
    locked.post("/logout", **LOCAL)
    assert locked.post("/chat", json={"message": "hi"}, **LOCAL).status_code == 401
    assert asked.count("hi") == 1  # only the logged-in message reached the agent

    # Without a password (on your computer) there's no login page or Log out button
    web.APP_PASSWORD = ""
    assert b"Log out" not in client.get("/", **LOCAL).data

    print("All web checks passed.")


if __name__ == "__main__":
    main()

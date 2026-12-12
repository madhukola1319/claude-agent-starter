"""Checks the chat page without calling Claude (no API key needed).

Run with:  python test_web.py
"""

import web

LOCAL = {"base_url": f"http://127.0.0.1:{web.PORT}"}


def main():
    client = web.app.test_client()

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

    print("All web checks passed.")


if __name__ == "__main__":
    main()

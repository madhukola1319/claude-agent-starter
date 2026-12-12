"""A chat page for the to-do agent, in your browser.

Run with:  python web.py   then open http://127.0.0.1:5001

It's the same agent as agent.py (same model, instructions, tools and
guardrails); only the way you talk to it changes. The page only works on
this computer: it listens on 127.0.0.1, which other machines can't reach.
"""

import asyncio
import atexit
import threading

from flask import Flask, abort, jsonify, render_template, request

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

import agent  # the agent's settings; importing it also loads .env

HOST = "127.0.0.1"
PORT = 5001  # flask-hello uses 5000, so both can run at once
MAX_MESSAGE_LENGTH = 2000


class AgentRunner:
    """Keeps one conversation with the agent open between web requests.

    Flask runs each request as ordinary code, but the Agent SDK is async.
    So the agent lives in its own event loop on a background thread, and
    each chat message is handed over to that loop. The lock makes messages
    take turns, as they would in the terminal.
    """

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.client = None
        self.lock = threading.Lock()

    def _run(self, coroutine, timeout):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout)

    async def _ask(self, text):
        if self.client is None:
            self.client = ClaudeSDKClient(options=agent.options)
            await self.client.connect()
        await self.client.query(text)

        texts, tools, result = [], [], None
        async for message in self.client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        texts.append(block.text)
                    elif isinstance(block, ToolUseBlock):
                        name = block.name.removeprefix("mcp__tasks__")
                        tools.append({"name": name, "input": block.input})
            elif isinstance(message, ResultMessage):
                result = message

        reply = "\n\n".join(texts)
        if result is not None and result.is_error and not reply:
            # For example the max_turns or max_budget_usd guardrail stopped it.
            reply = f"The agent stopped before finishing ({result.subtype})."
        return {
            "reply": reply or "(no reply)",
            "tools": tools,
            "steps": result.num_turns if result else None,
            "cost": result.total_cost_usd if result else None,
        }

    async def _close(self):
        if self.client is not None:
            client, self.client = self.client, None
            await client.disconnect()

    def ask(self, text):
        with self.lock:
            try:
                return self._run(self._ask(text), timeout=180)
            except Exception:
                # Start a fresh conversation next time rather than reuse a
                # connection that may be half-way through something.
                self._close_quietly()
                raise

    def new_chat(self):
        with self.lock:
            self._close_quietly()

    def _close_quietly(self):
        try:
            self._run(self._close(), timeout=30)
        except Exception:
            self.client = None


runner = AgentRunner()
atexit.register(runner._close_quietly)

app = Flask(__name__)


@app.before_request
def only_this_computer():
    # Refuse requests addressed to any other name. This stops a trick called
    # DNS rebinding, where a web page you visit pretends to be 127.0.0.1.
    if request.host not in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}:
        abort(403)


@app.get("/")
def chat_page():
    return render_template("chat.html", model=agent.MODEL)


@app.post("/chat")
def chat():
    # get_json() only accepts requests sent as JSON. Browsers won't let other
    # websites send JSON here, so only this page can talk to the agent.
    data = request.get_json(silent=True)
    text = (data or {}).get("message", "")
    if not isinstance(text, str) or not text.strip():
        return jsonify(error="Type a message first."), 400
    if len(text) > MAX_MESSAGE_LENGTH:
        return jsonify(error=f"Please keep messages under {MAX_MESSAGE_LENGTH} characters."), 400
    try:
        return jsonify(runner.ask(text.strip()))
    except Exception as error:
        app.logger.exception("The agent failed")
        return jsonify(error=f"Something went wrong: {error}"), 500


@app.post("/new")
def new_chat():
    if request.get_json(silent=True) is None:
        abort(400)
    runner.new_chat()
    return jsonify(ok=True)


if __name__ == "__main__":
    print(f"To-do agent chat: open http://{HOST}:{PORT} (Ctrl+C to stop)")
    # No debug reloader: it would start the app twice, with two agents.
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False, threaded=True)

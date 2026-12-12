"""A chat page for the to-do agent, in your browser.

Run with:  python web.py   then open http://127.0.0.1:5001

It's the same agent as agent.py (same model, instructions, tools and
guardrails); only the way you talk to it changes.

On your computer it listens on 127.0.0.1, which other machines can't reach,
so no password is needed. On Render (or anywhere public) set APP_PASSWORD
and SECRET_KEY, and the page asks for the password before anything else.
"""

import asyncio
import atexit
import dataclasses
import hmac
import os
import threading
import time

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

import agent  # the agent's settings; importing it also loads .env

HOST = "127.0.0.1"
# flask-hello uses 5000, so both can run at once. Render sets PORT itself.
PORT = int(os.environ.get("PORT", 5001))
MAX_MESSAGE_LENGTH = 2000


def log(text):
    """Write a progress line to the server log (on Render: the Logs page)."""
    print(f"[agent] {text}", flush=True)


class AgentRunner:
    """Keeps one conversation with the agent open between web requests.

    Flask runs each request as ordinary code, but the Agent SDK is async.
    So the agent lives in its own event loop on a background thread, and
    each chat message is handed over to that loop. The lock makes messages
    take turns, as they would in the terminal.

    The thread starts with the first message, not when this file is loaded.
    Render runs gunicorn with --preload, which loads the app and then copies
    (forks) the process to make the worker. Threads aren't copied, so one
    started any earlier would be missing and every message would hang.
    """

    def __init__(self):
        self.loop = None
        self.client = None
        self.lock = threading.Lock()

    def _run(self, coroutine, timeout):
        if self.loop is None:
            self.loop = asyncio.new_event_loop()
            threading.Thread(target=self.loop.run_forever, daemon=True).start()
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout)

    async def _ask(self, text):
        # The log shows each step and its time, so a slow or stuck reply can be
        # traced. It never includes what you typed or what the agent said.
        start = time.monotonic()

        def step(what):
            log(f"{time.monotonic() - start:6.1f}s  {what}")

        if self.client is None:
            step("starting the engine")
            options = dataclasses.replace(
                agent.options, stderr=lambda line: log(f"engine: {line}")
            )
            self.client = ClaudeSDKClient(options=options)
            await self.client.connect()
            step("engine ready")
        await self.client.query(text)
        step("message sent")

        texts, tools, result = [], [], None
        async for message in self.client.receive_response():
            step(f"received {type(message).__name__}")
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        texts.append(block.text)
                    elif isinstance(block, ToolUseBlock):
                        name = block.name.removeprefix("mcp__tasks__")
                        tools.append({"name": name, "input": block.input})
                        step(f"using tool {name}")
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
        if self.client is None:
            return  # nothing was started, so there's nothing to close
        try:
            self._run(self._close(), timeout=30)
        except Exception:
            self.client = None


runner = AgentRunner()
atexit.register(runner._close_quietly)

# --- Settings for running in public -------------------------------------------
# Render sets RENDER=true and RENDER_EXTERNAL_HOSTNAME (the site's address)
# by itself. APP_PASSWORD and SECRET_KEY are yours to set in its dashboard.
ON_RENDER = bool(os.environ.get("RENDER"))
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
if ON_RENDER and not APP_PASSWORD:
    # Without a password anyone could use the agent and spend your credit.
    raise RuntimeError("Set APP_PASSWORD before running this on the internet.")

ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
if os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.add(os.environ["RENDER_EXTERNAL_HOSTNAME"])

app = Flask(__name__)
# SECRET_KEY signs the login cookie. A random one each start is fine locally;
# on Render set your own, or every restart would log you out.
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config["SESSION_COOKIE_SECURE"] = ON_RENDER  # cookie only over https
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


@app.before_request
def check_request():
    # Refuse requests addressed to any other name. This stops a trick called
    # DNS rebinding, where a web page you visit pretends to be this site.
    if request.host not in ALLOWED_HOSTS:
        abort(403)
    # With a password set, everything except the login page needs it.
    if APP_PASSWORD and not session.get("logged_in") and request.endpoint != "login":
        if request.method == "GET":
            return redirect(url_for("login"))
        return jsonify(error="Please log in again."), 401


@app.route("/login", methods=["GET", "POST"])
def login():
    if not APP_PASSWORD:
        return redirect(url_for("chat_page"))
    error = None
    if request.method == "POST":
        typed = request.form.get("password", "")
        # compare_digest takes the same time for any wrong password, so the
        # timing doesn't give away how close a guess was.
        if hmac.compare_digest(typed.encode(), APP_PASSWORD.encode()):
            session.clear()
            session["logged_in"] = True
            session.permanent = True
            return redirect(url_for("chat_page"))
        time.sleep(1)  # slows down anyone trying passwords one after another
        error = "That password isn't right."
    return render_template("login.html", error=error)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
def chat_page():
    return render_template("chat.html", model=agent.MODEL, show_logout=bool(APP_PASSWORD))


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
    except TimeoutError:
        app.logger.exception("The agent took too long")
        return jsonify(error="The agent took too long to answer. Please try again."), 504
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

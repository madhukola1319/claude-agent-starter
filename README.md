# Claude Agent Starter: a to-do list agent

A small, complete example of a **custom AI agent** built with the
[Claude Agent SDK for Python](https://github.com/anthropics/claude-agent-sdk-python).

You manage a to-do list in plain English:

```
You: remind me to pay rent on Friday and buy milk
   (using add_task {'title': 'Pay rent', 'due': '2026-12-18'})
   (using add_task {'title': 'Buy milk'})
Agent: Done! I've added "Pay rent" (due Friday 18 December) and "Buy milk".

You: I bought the milk
   (using list_tasks {})
   (using complete_task {'task_id': 2})
Agent: Nice, "Buy milk" is ticked off. Just the rent left.
```

*(An illustration of the flow. The wording you get will vary.)*

Nobody wrote code that says "if the message mentions Friday, work out the date"
or "if they say they bought something, find the matching task". The agent
works out which tools to use, and in what order, by itself. That is what
makes it an agent and not a script.

---

## 1. What a custom agent needs

Every agent, in any framework, is built from the same five parts. Each one
is labelled in [agent.py](agent.py):

| Part | What it is | In this project |
|---|---|---|
| **Model** | The "brain" that reads, reasons and decides | `MODEL = "claude-haiku-5-5"` |
| **Instructions** | Its job description and rules | `SYSTEM_PROMPT` |
| **Tools** | Actions it can take in the real world | `add_task`, `list_tasks`, `complete_task`, `delete_task`, `due_soon` |
| **Loop** | Think, use a tool, read the result, repeat until done | Supplied by the SDK |
| **Guardrails** | Limits on what it may do and spend | `tools=[]`, the `guard_and_log` hook, `max_turns`, `max_budget_usd` |

The tools are plain Python functions. The model never touches the stored
tasks itself; it can only ask your code to run one of its tools. That split
matters: **the AI decides, your code acts.** You stay in control of what
"acting" means.

### Is an agent the right tool?

An agent is worth it when the task is:

- **Hard to script in advance.** People phrase things in many ways, or the
  steps depend on what earlier steps found.
- **Worth the cost.** Each request is several model calls, so it is slower
  and costs more than a normal function.
- **Safe to get slightly wrong.** You can check or undo the result. Ticking
  the wrong task is easy to fix; sending money is not.

If a fixed `if/else` would do the job, write the `if/else`.

---

## 2. Where this fits in the AI landscape

AI applications have moved through roughly four levels:

1. **Chatbot.** You ask, it answers with text. It can't *do* anything.
2. **Assistant with tools** (often called function calling). The model can
   ask your code to run one function, such as "get the weather".
3. **Agent.** The model runs in a loop, choosing tool after tool until the
   goal is reached. *This project is here.*
4. **Multi-agent systems.** Several agents split up a big job, for example
   one researches, one writes and one reviews.

There are three ways to build on Claude. They differ in how much is done for you:

| Option | You write | Good for |
|---|---|---|
| **Claude API** (`anthropic` package) | Everything, including the loop | Single questions and fully custom setups |
| **Claude Agent SDK** (this project) | Tools, instructions and settings; the loop comes ready-made | Agents that run on your own computer or server |
| **Claude Managed Agents** | Configuration only; Anthropic hosts the agent | Long-running or scheduled agents |

The Agent SDK runs the same engine as **Claude Code**, Anthropic's coding
agent. That's why it also comes with built-in tools for files, the shell and
the web. This project switches them off (`tools=[]`) because a to-do agent
doesn't need them.

The tools are packaged as an **MCP server**. MCP (Model Context Protocol) is
an open standard for connecting tools to AI agents, so the same tool server
can be reused by other agents and apps.

Other companies offer similar agent frameworks, but the five parts in the
table above are the same everywhere.

---

## Setup (Windows PowerShell)

You need Python 3.10 or newer and a Claude API key from the
[Claude Console](https://platform.claude.com/). Using the API is paid per
use and billed separately from a claude.ai subscription.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Open `.env` and put your key after `ANTHROPIC_API_KEY=`. Never commit `.env`;
`.gitignore` already keeps it out of git.

### Where the to-do list is stored

- **With `DATABASE_URL` set** in `.env`, tasks go in a Postgres table,
  `agent.tasks`. `agent` is a *schema*: a separate set of tables inside the
  database, so the to-do list can share a database with another app (such as
  a Flask site, whose tables are in the default `public` schema) without
  mixing with its data. The schema and table are created the first time the
  agent runs.
- **Without it**, tasks go in `tasks.json` next to the code.

`test_agent.py` always uses a temporary JSON file, so the tests never change
real data.

## Run

```powershell
python agent.py        # chat with the agent in the terminal; type quit to stop
python web.py          # or chat in your browser at http://127.0.0.1:5001
python test_agent.py   # check the tools and guardrail (no API key needed)
python test_web.py     # check the chat page (no API key needed)
```

The browser version is the same agent with a chat window. It shows the
tools each reply used and what it cost, and **New chat** starts a fresh
conversation (your tasks stay). It only listens on `127.0.0.1`, so other
computers can't reach it. Stop it with Ctrl+C.

These files may appear while it runs. Neither is committed:

- `tasks.json` holds your to-do list when no database is set.
- `agent_log.txt` lists every tool call the agent made, so you can see
  what it did.

## Add tasks by email

Ask the agent what's on your list or what's due, and it checks a Gmail inbox
first (at most once a minute). When an approved sender has asked for a task, it's
added to the list and the email is marked as read. Emails that are already read
are skipped. Emails with a PDF attached are left unread for the
[SAP invoicing agent](https://github.com/madhukola1319/sap-invoicing-custom-agent),
which can share the inbox. Without `EMAIL_ADDRESS` in `.env`, nothing is checked.

1. Use a separate Gmail account, with 2-Step Verification turned on.
2. Create an [app password](https://myaccount.google.com/apppasswords) for it.
3. Fill in `EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD` and `EMAIL_ALLOWED_SENDERS`
   in `.env`.

You can also check without asking the agent:

```powershell
python email_watcher.py          # check every 2 minutes; stop it with Ctrl+C
python email_watcher.py --once   # check once and stop
python test_email.py             # offline tests (no password or API key needed)
```

Anyone can send an email, so only approved senders are read, and only when
Gmail confirms the email really came from them. The agent that reads emails can
add tasks (at most 5 per email) but can't see, complete or delete any. The chat
agent is told how many tasks were added, but never sees the emails.

## Put the chat page on Render

Create a **Web Service** on [Render](https://render.com/) from this GitHub
repository, with:

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn web:app` (settings are in `gunicorn.conf.py`) |

and these environment variables:

| Variable | What to put |
|---|---|
| `ANTHROPIC_API_KEY` | Your Claude API key |
| `APP_PASSWORD` | A password of your choice. The page asks for it before anything else |
| `SECRET_KEY` | Any long random text. It signs the login cookie |
| `DATABASE_URL` | Optional. Your Postgres database's URL; without it, tasks go in a file that Render wipes on every restart |
| `EMAIL_ADDRESS`, `EMAIL_APP_PASSWORD`, `EMAIL_ALLOWED_SENDERS` | Optional. See "Add tasks by email" above |

`web.py` refuses to start on Render without `APP_PASSWORD`, because
otherwise anyone who found the address could use your API credit.

## Cost and safety

- **Cost:** each request shows its number of steps and its cost.
  `max_budget_usd=0.50` stops any single request from costing more than 50
  cents. The agent uses Haiku, the cheapest model, so most requests cost
  well under one cent. For harder jobs you can change `MODEL` to a Sonnet
  or Opus model, which are more capable but cost more.
- **Safety:** the agent has no access to files, the shell or the web. The
  `guard_and_log` hook also refuses any tool that isn't one of its own
  tools. If you add powerful tools, add matching guardrails.

## Ideas to try next

1. Change `SYSTEM_PROMPT` so the agent replies like a pirate, and watch the
   tools still work.
2. Remove `add_task` from `allowed_tools` and see how the agent reacts when
   it isn't allowed to add tasks.

## Files

| File | What it does |
|---|---|
| [agent.py](agent.py) | The agent: model, instructions, tools, guardrails, chat loop |
| [gunicorn.conf.py](gunicorn.conf.py) | Web server settings for Render (one worker, longer timeout) |
| [templates/login.html](templates/login.html) | The password page, used when `APP_PASSWORD` is set |
| [web.py](web.py) | The chat page: a small Flask app around the same agent |
| [templates/chat.html](templates/chat.html) | The chat window itself (HTML, CSS and a little JavaScript) |
| [test_web.py](test_web.py) | Tests for the chat page, without calling Claude |
| [email_watcher.py](email_watcher.py) | Watches an inbox and adds the tasks that approved senders ask for |
| [test_email.py](test_email.py) | Tests for the email watcher, without Gmail or Claude |
| [task_store.py](task_store.py) | Plain Python that saves the list. No AI in here |
| [test_agent.py](test_agent.py) | Tests for the tools and guardrail, without calling Claude |

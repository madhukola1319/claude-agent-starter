# Settings for gunicorn, the web server Render uses to run the chat page.
# gunicorn reads this file automatically when it starts (start command:
# gunicorn web:app). gunicorn only runs on Linux; on Windows use python web.py.

# One worker process, so there is one agent and one conversation. More
# workers would each start their own agent, and messages would land in
# different conversations at random.
workers = 1

# Threads let the page keep loading while the agent is busy with a message.
threads = 4

# An agent reply can take a while (several model calls and tools), and
# web.py waits up to 180 seconds for one. The default limit is 30 seconds.
timeout = 200

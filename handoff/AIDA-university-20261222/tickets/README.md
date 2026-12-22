# Local ticket queue

This directory is the local handoff queue for Devin sessions. It replaces PR creation as the default handoff because the user processes pull requests personally.


## Click UI

Run either command, then open <http://127.0.0.1:8765>:

```bash
python3 <local-devin-root>/tickets/ticket_ui.py
```

On macOS you can also double-click `start_ticket_ui.command` in Finder. The UI can list tickets, create tickets, update status, and copy PR handoff commands. It stores everything in the Markdown files and does not use Devin Cloud.

## Rule for agents

1. Before non-trivial work, create or update one `LOCAL-XXXX.md` ticket.
2. Keep one ticket per independent unit of work. Do not batch unrelated work.
3. While working, keep `status` current: `backlog`, `in_progress`, `blocked`, `pr_ready`, `done`, or `abandoned`.
4. When the work is ready for a pull request, set `status: pr_ready` and fill in the handoff section with exact branch, commit, validation, push command, and PR intent.
5. Do not push, create, update, merge, close, or comment on pull requests unless the user explicitly asks in the current session. The user processes PRs.
6. When the user says a PR was handled, mark the ticket `done` and record the PR number.

Use `TEMPLATE.md` for new tickets.

#!/usr/bin/env python3
"""Local click UI for the markdown ticket queue.

Runs on localhost only.  Tickets remain plain Markdown files in this directory;
the UI is only a convenience layer and can be stopped without losing data.
"""

from __future__ import annotations

import datetime as dt
import html
import re
import secrets
import urllib.parse
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATUSES = ["backlog", "in_progress", "blocked", "pr_ready", "done", "abandoned"]
STATUS_ORDER = {name: index for index, name in enumerate(["in_progress", "blocked", "pr_ready", "backlog", "done", "abandoned"])}
TOKEN = secrets.token_urlsafe(24)


@dataclass(frozen=True)
class Ticket:
    path: Path
    ticket_id: str
    title: str
    status: str
    owner: str
    repo: str
    branch: str
    updated: str
    body: str

    @property
    def push_command(self) -> str:
        match = re.search(r"^- Push command:[ \t]*(.+)$", self.body, re.MULTILINE)
        if not match:
            return ""
        command = match.group(1).strip()
        return command[1:-1] if command.startswith("`") and command.endswith("`") else command

    @property
    def goal(self) -> str:
        match = re.search(r"^## Goal\s+(.+?)(?:^## |\Z)", self.body, re.MULTILINE | re.DOTALL)
        if not match:
            return ""
        lines = [line.strip() for line in match.group(1).strip().splitlines() if line.strip()]
        return " ".join(lines)


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    fields: dict[str, str] = {}
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
        if ":" in lines[index]:
            key, value = lines[index].split(":", 1)
            fields[key.strip()] = value.strip()
    if end is None:
        return {}, text
    return fields, "\n".join(lines[end + 1 :]).strip() + "\n"


def read_ticket(path: Path) -> Ticket:
    text = path.read_text(encoding="utf-8")
    fields, body = parse_frontmatter(text)
    return Ticket(
        path=path,
        ticket_id=fields.get("id", path.stem),
        title=fields.get("title", path.stem),
        status=fields.get("status", "backlog"),
        owner=fields.get("owner", ""),
        repo=fields.get("repo", ""),
        branch=fields.get("branch", ""),
        updated=fields.get("updated", ""),
        body=body,
    )


def tickets() -> list[Ticket]:
    rows = [read_ticket(path) for path in ROOT.glob("LOCAL-*.md")]
    return sorted(rows, key=lambda row: (STATUS_ORDER.get(row.status, 99), row.ticket_id))


def ticket_path(ticket_id: str) -> Path:
    if not re.fullmatch(r"LOCAL-[0-9]{4}", ticket_id):
        raise ValueError("invalid ticket id")
    matches = list(ROOT.glob(f"{ticket_id}-*.md"))
    if not matches:
        raise FileNotFoundError(ticket_id)
    return matches[0]


def set_status(ticket_id: str, status: str) -> None:
    if status not in STATUSES:
        raise ValueError("invalid status")
    path = ticket_path(ticket_id)
    text = path.read_text(encoding="utf-8")
    today = dt.date.today().isoformat()
    text = re.sub(r"(?m)^status:.*$", f"status: {status}", text, count=1)
    text = re.sub(r"(?m)^updated:.*$", f"updated: {today}", text, count=1)
    path.write_text(text, encoding="utf-8")


def slugify(title: str) -> str:
    ascii_slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return ascii_slug[:48] or "ticket"


def create_ticket(title: str, repo: str, goal: str) -> str:
    title = title.strip()
    repo = repo.strip()
    goal = goal.strip()
    if not title:
        raise ValueError("title is required")
    existing = []
    for path in ROOT.glob("LOCAL-*.md"):
        match = re.match(r"LOCAL-(\d{4})-", path.name)
        if match:
            existing.append(int(match.group(1)))
    ticket_id = f"LOCAL-{max(existing, default=0) + 1:04d}"
    today = dt.date.today().isoformat()
    text = f"""---
id: {ticket_id}
title: {title}
status: backlog
owner: local-devin
repo: {repo}
branch:
base_branch:
created: {today}
updated: {today}
---

## Goal

{goal or title}

## Done when

- [ ] Behavior or artifact exists
- [ ] Validation passes
- [ ] Handoff is complete

## Notes

## PR handoff

- Branch:
- Commits:
- Validation:
- Push command:
- PR intent:
"""
    (ROOT / f"{ticket_id}-{slugify(title)}.md").write_text(text, encoding="utf-8")
    return ticket_id


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def status_badge(status: str) -> str:
    return f'<span class="badge {esc(status)}">{esc(status)}</span>'


def page(title: str, content: str) -> bytes:
    return f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>
:root {{ color-scheme: light dark; --line:#8884; --bg:#00000008; --accent:#2563eb; }}
body {{ font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Hiragino Sans", sans-serif; margin: 0; padding: 24px; max-width: 1120px; margin-inline: auto; }}
a {{ color: inherit; }}
header {{ display:flex; justify-content:space-between; align-items:center; gap:16px; margin-bottom:20px; }}
h1 {{ font-size: 28px; margin: 0; }}
h2 {{ margin-top: 24px; }}
.button, button {{ border: 1px solid var(--line); border-radius: 10px; padding: 9px 13px; background: ButtonFace; color: ButtonText; text-decoration:none; cursor:pointer; font-size:14px; }}
.button.primary, button.primary {{ background: var(--accent); border-color: var(--accent); color: white; }}
.grid {{ display:grid; grid-template-columns: repeat(auto-fill,minmax(280px,1fr)); gap:14px; }}
.card {{ border:1px solid var(--line); border-radius:14px; padding:15px; background:var(--bg); }}
.card h3 {{ margin: 8px 0 8px; font-size:17px; }}
.meta {{ opacity:.72; font-size:13px; line-height:1.5; }}
.badge {{ display:inline-block; border-radius:999px; padding:3px 9px; font-size:12px; font-weight:700; border:1px solid var(--line); }}
.badge.pr_ready {{ background:#dcfce7; color:#166534; border-color:#86efac; }}
.badge.in_progress {{ background:#dbeafe; color:#1d4ed8; border-color:#93c5fd; }}
.badge.blocked {{ background:#fee2e2; color:#b91c1c; border-color:#fca5a5; }}
.badge.done {{ background:#e5e7eb; color:#374151; }}
.actions {{ display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:16px 0; }}
label {{ display:block; margin:12px 0 5px; font-weight:650; }}
input, textarea, select {{ width:100%; box-sizing:border-box; padding:10px; border-radius:9px; border:1px solid var(--line); font:inherit; }}
textarea {{ min-height:110px; }}
pre {{ white-space:pre-wrap; overflow-wrap:anywhere; border:1px solid var(--line); border-radius:12px; padding:14px; background:var(--bg); }}
.command {{ font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:13px; }}
.notice {{ border:1px solid #f59e0b66; background:#f59e0b18; border-radius:12px; padding:12px; margin-bottom:16px; }}
</style>
</head>
<body>
{content}
<script>
document.querySelectorAll('[data-copy]').forEach((button) => {{
  button.addEventListener('click', async () => {{
    await navigator.clipboard.writeText(button.dataset.copy);
    button.textContent = 'copied';
    setTimeout(() => button.textContent = 'copy command', 1200);
  }});
}});
</script>
</body>
</html>""".encode("utf-8")


def index_html() -> bytes:
    cards = []
    for ticket in tickets():
        cards.append(
            f"""<a class="card" href="/ticket/{esc(ticket.ticket_id)}">
{status_badge(ticket.status)}
<h3>{esc(ticket.ticket_id)} · {esc(ticket.title)}</h3>
<div class="meta">{esc(ticket.goal)}</div>
<div class="meta">repo: {esc(ticket.repo)}<br>branch: {esc(ticket.branch)}<br>updated: {esc(ticket.updated)}</div>
</a>"""
        )
    content = f"""<header>
<div><h1>Local Devin Tickets</h1><div class="meta">PR操作はユーザー担当。Devin CloudのBotセッションは使いません。</div></div>
<a class="button primary" href="/new">+ new ticket</a>
</header>
<div class="grid">{''.join(cards)}</div>"""
    return page("Local Devin Tickets", content)


def detail_html(ticket_id: str) -> bytes:
    ticket = read_ticket(ticket_path(ticket_id))
    options = "".join(
        f'<option value="{esc(status)}"{" selected" if status == ticket.status else ""}>{esc(status)}</option>'
        for status in STATUSES
    )
    command = ""
    if ticket.push_command and ticket.push_command != "none":
        command = f"""<h2>PR handoff command</h2>
<pre class="command">{esc(ticket.push_command)}</pre>
<div class="actions"><button type="button" data-copy="{esc(ticket.push_command)}">copy command</button></div>"""
    raw = html.escape(ticket.path.read_text(encoding="utf-8"))
    content = f"""<header>
<div><h1>{esc(ticket.ticket_id)} · {esc(ticket.title)}</h1><div class="meta">{esc(ticket.repo)} / {esc(ticket.branch)} / updated {esc(ticket.updated)}</div></div>
<a class="button" href="/">← tickets</a>
</header>
<div class="actions">{status_badge(ticket.status)}</div>
<form class="actions" method="post" action="/ticket/{esc(ticket.ticket_id)}/status">
<input type="hidden" name="token" value="{TOKEN}">
<select name="status">{options}</select>
<button class="primary" type="submit">update status</button>
</form>
<h2>Goal</h2><p>{esc(ticket.goal)}</p>
{command}
<h2>Raw ticket</h2><pre>{raw}</pre>"""
    return page(f"{ticket.ticket_id} {ticket.title}", content)


def new_html() -> bytes:
    content = f"""<header>
<div><h1>New ticket</h1><div class="meta">実装はローカルDevin。PR処理はユーザー。</div></div>
<a class="button" href="/">← tickets</a>
</header>
<form method="post" action="/new">
<input type="hidden" name="token" value="{TOKEN}">
<label for="title">Title</label><input id="title" name="title" required>
<label for="repo">Repo</label><input id="repo" name="repo" value="ai-shizu/aida-host-robot">
<label for="goal">Goal</label><textarea id="goal" name="goal"></textarea>
<div class="actions"><button class="primary" type="submit">create ticket</button></div>
</form>"""
    return page("New ticket", content)


class TicketHandler(BaseHTTPRequestHandler):
    def send_html(self, body: bytes, status: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, location: str) -> None:
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", location)
        self.end_headers()

    def form(self) -> dict[str, str]:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 20000:
            raise ValueError("form too large")
        data = self.rfile.read(length).decode("utf-8")
        parsed = urllib.parse.parse_qs(data, keep_blank_values=True)
        return {key: values[0] for key, values in parsed.items()}

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            self.send_html(index_html())
        elif path == "/new":
            self.send_html(new_html())
        elif match := re.fullmatch(r"/ticket/(LOCAL-[0-9]{4})", path):
            try:
                self.send_html(detail_html(match.group(1)))
            except (FileNotFoundError, ValueError):
                self.send_error(HTTPStatus.NOT_FOUND)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        try:
            form = self.form()
            if form.get("token") != TOKEN:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            if match := re.fullmatch(r"/ticket/(LOCAL-[0-9]{4})/status", path):
                ticket_id = match.group(1)
                set_status(ticket_id, form.get("status", ""))
                self.redirect(f"/ticket/{ticket_id}")
            elif path == "/new":
                ticket_id = create_ticket(form.get("title", ""), form.get("repo", ""), form.get("goal", ""))
                self.redirect(f"/ticket/{ticket_id}")
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except (FileNotFoundError, ValueError):
            self.send_error(HTTPStatus.BAD_REQUEST)

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 8765), TicketHandler)
    print("Local ticket UI: http://127.0.0.1:8765")
    print("Ctrl+C to stop")
    server.serve_forever()


if __name__ == "__main__":
    main()

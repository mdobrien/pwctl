# pwctl

Drive a persistent Playwright browser session from the shell, one short command at a time.

Built for coding agents (and humans) who need to poke at a web UI without writing a
Playwright script: the browser stays open between commands, pages are read as **text
snapshots with element refs** instead of screenshots, and command sequences can be
saved as plain `.txt` scripts.

```bash
pwctl start --headless
pwctl goto https://example.com
pwctl snap
# Page title: Example Domain
# LINKS (1):
#   - link[0]: "Learn more"
pwctl click-ref link[0]
pwctl assert no-errors
pwctl close
```

## How it works

```
pwctl (CLI, pwctl.py)  --HTTP-->  server (api.py, FastAPI)  -->  Playwright  -->  Chrome
```

- `api.py` — REST server holding one or more browser sessions.
- `pwctl.py` — stateless CLI client; the session ID is kept in `/tmp/pwctl_session`.
- `pwctl` — wrapper script that runs the CLI with the repo's `.venv`.

## Install

```bash
git clone <this repo> && cd pwctl
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium   # skipped if Google Chrome is installed
ln -s "$PWD/pwctl" ~/bin/pwctl          # optional: put it on PATH
```

## Use

```bash
.venv/bin/python run.py          # start the server (127.0.0.1:8001)
pwctl run examples/smoke.txt     # in another terminal
```

| Command | What it does |
|---------|--------------|
| `start [--headless]` / `close [--all]` / `health` | Session lifecycle |
| `goto [url]` | Navigate |
| `snap` / `shot [file]` | Text snapshot with refs / PNG screenshot |
| `click "Text"` / `click '.css'` / `click-ref button[0]` | Click |
| `type textbox[0] "text"` / `fill '{"field":"value"}'` | Input |
| `wait text\|text_gone\|selector\|url\|load\|time <value>` | Wait |
| `assert text\|no-errors\|url\|element\|view <value>` | Checks; exit code 1 on failure |
| `eval "<js>"` / `console` / `trace [name]` | Debugging |
| `idb-list` / `idb-schema` / `idb-get` / `idb-clear` | IndexedDB inspection |
| `run script.txt` / `run -c "start; goto; snap; close"` | Batch |

Full reference: [GUIDE.md](GUIDE.md).

## Per-project config

Drop a `pwctl.json` next to your project to add named `goto` shortcuts, an auto-login
hook, and an IndexedDB name. See [pwctl.example.json](pwctl.example.json) and the
"Project Config" section of the guide. Without it, pwctl is fully app-agnostic.

## Claude Code skill

`skill/SKILL.md` teaches Claude Code the commands:

```bash
mkdir -p ~/.claude/skills/pwctl
cp skill/SKILL.md GUIDE.md ~/.claude/skills/pwctl/
```

## Notes

- The server binds to `127.0.0.1` and has **no authentication**. It can run arbitrary
  JavaScript in the browser (`/evaluate`); do not expose it on a network.
- The browser launches as regular desktop Chrome (no automation banner, normal
  user agent in headless mode) so apps behave as they do for real users. Use it on
  sites you own or are permitted to automate.

---
name: pwctl
description: pwctl browser automation reference — use when driving a web app from the shell via pwctl commands (start, goto, snap, click, shot, fill, assert), debugging its UI, or validating form state.
---

# pwctl

Shell CLI for a persistent Playwright browser session. Full reference: `GUIDE.md` in the pwctl repo.

## Essentials

```bash
python run.py --port 8001      # start the server if `pwctl health` fails
pwctl start --headed           # session (ID persists in /tmp/pwctl_session)
pwctl goto https://example.com # or `goto` alone for the configured app_url
pwctl snap                     # text element list with refs; shot = PNG
pwctl click "Text"             # or click-ref button[0], type textbox[0] "x"
pwctl fill '{"k":"v"}'         # fill by data-question-id; get-fields to discover
pwctl assert-state '{"k":"v"}' # validate without screenshots
pwctl close
```

Prefer `snap` over `shot`: text is cheaper to read than an image.

Debug: `--console`, `--shot f.png`, `--verbose` on any command; `pwctl trace debug` captures everything.
Batch: `pwctl run -c "start; goto; snap; close"` or `pwctl run script.txt`. End scripts with `assert no-errors`, `console`, `close`.

Env: `PW_API` (default :8001), `PW_APP` (default :3000). Per-project shortcuts (flows, auto-login, IndexedDB name) live in `pwctl.json`.

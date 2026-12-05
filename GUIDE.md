# pwctl - Command Reference

**Purpose**: Simple CLI for browser automation, replacing verbose curl with easy commands.

---

## Quick Start

```bash
# 1. Start the REST API server (if not running)
python run.py --port 8001

# 2. Use the CLI
pwctl start --headed
pwctl goto
pwctl snap
pwctl shot screenshot.png
pwctl close
```

---

## Command Reference

### Session Management

| Command | Description |
|---------|-------------|
| `pwctl start` | Start browser (headed by default) |
| `pwctl start --headless` | Start without visible browser |
| `pwctl close` | Close browser session |
| `pwctl health` | Check API status |

### Navigation

| Command | Description |
|---------|-------------|
| `pwctl goto` | Navigate to app (+ auto-login if configured) |
| `pwctl goto <url>` | Navigate to a URL |
| `pwctl goto <flow>` | Navigate to app + click a configured flow |
| `pwctl goto --no-login` | Navigate without auto-login |

`goto` with no argument opens `app_url` (`PW_APP`). Flow shortcuts and auto-login
are opt-in, defined per project in `pwctl.json` — see [Project Config](#project-config).
`pwctl flows` lists the configured shortcuts.

### Page Inspection

| Command | Description |
|---------|-------------|
| `pwctl snap` | Print page elements with refs |
| `pwctl console` | Show browser console logs |
| `pwctl console --clear` | Show and clear console |
| `pwctl eval "<script>"` | Run JavaScript in browser |

**Snapshot vs Screenshot:**
- `snap` = TEXT list of elements (button[0], textbox[1], etc.)
- `shot` = IMAGE file (PNG)

### Interaction

| Command | Description |
|---------|-------------|
| `pwctl click "Text"` | Click by visible text |
| `pwctl click '[selector]'` | Click by CSS selector |
| `pwctl click-text "Text"` | Click by text (explicit) |
| `pwctl click-ref button[0]` | Click by element ref |
| `pwctl type textbox[0] "text"` | Type into field |

### Screenshots

| Command | Description |
|---------|-------------|
| `pwctl shot` | Save screenshot.png |
| `pwctl shot name.png` | Save with custom name |
| `pwctl shot name.png --full-page` | Capture entire page |

### Waiting

| Command | Description |
|---------|-------------|
| `pwctl wait text "Dashboard"` | Wait for text to appear |
| `pwctl wait text_gone "Loading"` | Wait for text to disappear |
| `pwctl wait selector ".class"` | Wait for element visible |
| `pwctl wait url "dashboard"` | Wait for URL to contain |
| `pwctl wait load networkidle` | Wait for network idle |
| `pwctl wait time 2000` | Wait N milliseconds |

Add `--timeout 10000` to customize timeout (default: 30000ms).

### Validation (No Screenshots)

| Command | Description |
|---------|-------------|
| `pwctl assert-selected "text"` | Check if button/chip with text is selected |
| `pwctl assert-state '{"k":"v"}'` | Check form selections match JSON |
| `pwctl get-selections` | Get current selections as JSON |
| `pwctl get-selections --raw` | Get raw list of selected values |

### Dynamic Form Filling

| Command | Description |
|---------|-------------|
| `pwctl get-fields` | Discover available fields on current page |
| `pwctl fill '{"k":"v"}'` | Fill fields by `data-question-id` (or input `name`) |

---

## Debugging Helpers

### Global Flags

Add to any command:

| Flag | Description |
|------|-------------|
| `--shot <file>` | Auto-screenshot after action |
| `--console` | Show console after action |
| `--verbose` | Show REST calls being made |

```bash
pwctl click "Submit" --shot after.png --console
pwctl --verbose goto
```

### trace - Capture Everything

```bash
pwctl trace              # snap + console + screenshot to stdout
pwctl trace debug        # save debug.png + debug.txt
```

### assert - Quick Validation

```bash
pwctl assert text "Welcome back"    # fail if text not visible
pwctl assert no-errors              # fail if console errors
pwctl assert view dashboard         # fail unless #dashboard has class "active"
pwctl assert url "/settings"         # fail unless URL contains string
pwctl assert element ".toast"       # fail unless selector matches
```

Exit code: 0 = pass, 1 = fail

### Form State Validation (No Screenshots Needed)

These commands let you validate form state programmatically without taking screenshots:

```bash
# Check if a specific button/chip is selected
pwctl assert-selected "email"       # ✓ 'email' is selected
pwctl assert-selected "a lot"       # ✓ 'a lot' is selected

# Check multiple selections match expected state
pwctl assert-state '{"behind": "a lot", "urgent": "yes"}'
# ✓ State matches: {"behind": "a lot", "urgent": "yes"}

# Get current selections as JSON (uses data-question-id attributes)
pwctl get-selections
# {
#   "behind": "a lot",
#   "urgent": "yes",
#   "channel": "email"
# }

# Get raw list of selected values
pwctl get-selections --raw
# ["a lot", "yes", "email"]
```

**Use cases:**
- Validate form state without screenshots
- Chain validation in test scripts
- Debug what's actually selected vs expected

### Dynamic Form Filling

Discover and fill form fields dynamically without hardcoding selectors:

```bash
# Discover what fields exist on current page
pwctl get-fields
# {
#   "behind": { "type": "select", "options": ["a few", "a lot", "drowning"] },
#   "urgent": { "type": "select", "options": ["yes", "no", "not sure"] },
#   "channel": { "type": "select", "options": ["email", "slack/teams", "texts"] }
# }

# Fill multiple fields in one command
pwctl fill '{"behind": "a lot", "urgent": "yes", "channel": "email"}'
# ✓ Filled: behind=a lot, urgent=yes, channel=email

# Works with text inputs too
pwctl fill '{"channel": "email", "from": "Bob", "need": "response"}'
# ✓ Filled: channel=email, from=Bob, need=response
```

**One-shot workflow example:**
```bash
pwctl start
pwctl goto
pwctl click "Continue"
pwctl fill '{"behind": "a lot", "urgent": "yes", "channel": "email"}'
pwctl assert-state '{"behind": "a lot", "urgent": "yes", "channel": "email"}'
pwctl close
```

### run - Execute Scripts or Inline Commands

**Inline commands with `-c` (semicolon-separated, quote-aware):**
```bash
pwctl run -c "start; goto; snap; close"
```

**With semicolons inside quotes (properly handled):**
```bash
pwctl run -c 'start; goto; eval "var x=1; return x"; close'
pwctl run -c "start; goto; click '[data-action=\"submit\"]'; close"
```

**From script file:**
```bash
pwctl run script.txt
```

**From stdin:**
```bash
echo "start; goto; snap" | pwctl run -
```

Example `script.txt`:
```
# Lines starting with # are comments
start --headed
goto
type textbox[0] "organize desk"
click-text "Generate"
wait text "Option" --timeout 30000
shot result.png
assert no-errors
close
```

---

## Common Workflows

### Explore a Workflow

```bash
pwctl start --headed
pwctl goto
pwctl snap                           # see available elements
pwctl click '[data-card-id="emails"]'
pwctl shot step1.png
pwctl snap                           # see new elements
pwctl close
```

### Debug an Error

```bash
pwctl start --headed
pwctl goto
pwctl click "Generate" --console     # check for errors
pwctl trace debug                    # capture everything
pwctl close
```

### Validate a Flow Works

```bash
pwctl start
pwctl goto
pwctl assert text "Find a task"
pwctl type textbox[0] "test task"
pwctl click "Generate"
pwctl wait text "Option" --timeout 30000
pwctl assert no-errors
pwctl close
```

### Using Element Refs

```bash
pwctl snap
# Output:
# BUTTONS (5):
#   - button[0]: "🌙"
#   - button[1]: "Submit"
#   - button[2]: "← Back"

pwctl click-ref button[1] "Submit"   # click by ref
```

### Check Page State

```bash
pwctl eval "document.title"
pwctl eval "document.querySelector('.view.active')?.id"
pwctl eval "localStorage.getItem('theme')"
```

---

## IndexedDB

| Command | Description |
|---------|-------------|
| `pwctl idb-list` | Stores with record counts |
| `pwctl idb-schema` | Key paths and indexes per store |
| `pwctl idb-get <store> [id]` | All records, or one by key |
| `pwctl idb-clear` | Delete the database |

The database is auto-detected when the page's origin has exactly one; otherwise set
`idb_name` in the config or `PW_IDB`.

---

## Project Config

Optional `pwctl.json` in the directory you run `pwctl` from (or `$PWCTL_CONFIG`).
Every key is optional. See `pwctl.example.json`.

```json
{
  "app_url": "http://localhost:3000",
  "flows": { "settings": "Settings" },
  "views": { "home": "home-view" },
  "idb_name": "MyAppDB",
  "login": {
    "detect": ["sign in"],
    "email": "test@example.com",
    "session_endpoint": "/auth/test-session",
    "wait_text": "Welcome"
  }
}
```

| Key | Effect |
|-----|--------|
| `app_url` | Default target for `goto` (overridden by `PW_APP`) |
| `flows` | `goto <name>` opens the app, then clicks the mapped visible text |
| `views` | `assert view <name>` checks the mapped element id has class `active` |
| `idb_name` | Database used by `idb-*` commands |
| `login` | Auto-login on `goto` when the page text contains any `detect` string |

**Auto-login** targets apps on Supabase auth with a dev-only endpoint: pwctl POSTs
`{"email"}` to `session_endpoint`, expects `{access_token, refresh_token, user, expires_at}`,
and writes it to the `sb-{ref}-auth-token` localStorage key. The project ref comes from
`login.supabase_ref`, or is parsed from `login.supabase_url_page` (default `/config.js`).
Never expose such an endpoint outside local development.

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `PW_API` | `http://localhost:8001` | REST API URL |
| `PW_APP` | `http://localhost:3000` | App URL (`goto` with no argument) |
| `PW_IDB` | auto-detect | IndexedDB database name for `idb-*` |
| `PWCTL_CONFIG` | `pwctlctl.json` | Project config file |
| `PWCTL_SESSION_FILE` | `/tmp/pwctl_session` | Where the session ID is kept |

```bash
PW_API=http://localhost:9000 pwctl start
```

---

## Session Persistence

Session ID stored in `/tmp/pwctl_session` between commands. This allows:

```bash
pwctl start --headed     # stores session ID
pwctl goto               # uses stored session
pwctl click "X"          # uses stored session
pwctl close              # clears session
```

---

## Comparison: curl vs pwctl

**Before (curl):**
```bash
curl -X POST http://127.0.0.1:8001/session/start \
  -H "Content-Type: application/json" \
  -d '{"headed": true}'

curl -X POST http://127.0.0.1:8001/navigate \
  -H "Content-Type: application/json" \
  -d '{"url": "http://localhost:3000"}'

curl -X POST http://127.0.0.1:8001/click-text \
  -H "Content-Type: application/json" \
  -d '{"text": "Sign up"}'
```

**After (pwctl):**
```bash
pwctl start --headed
pwctl goto
pwctl click "Sign up"
```

---

## Troubleshooting

### "No session" error
```bash
pwctl start              # start a session first
```

### Element not found
```bash
pwctl snap               # see what elements exist
pwctl shot debug.png     # see what page looks like
```

### Action didn't work
```bash
pwctl click "X" --console   # check for JS errors
pwctl trace debug           # capture everything
```

### API not responding
```bash
pwctl health             # check API status
# If down, restart: python run.py --port 8001
```

#!/usr/bin/env python3
"""
pwctl - drive a persistent Playwright browser session from the shell.

Usage: pwctl <command> [args]

Thin CLI client for the pwctl REST server (api.py). See GUIDE.md.
"""

import argparse
import json
import os
import sys
import time as _time

import requests

# Configuration ---------------------------------------------------------------
# Optional project config: ./pwctl.json, or the file named by $PWCTL_CONFIG.
# Every key is optional; see pwctl.example.json.
CONFIG_PATH = os.environ.get("PWCTL_CONFIG", "pwctl.json")


def load_config():
    """Load the optional project config; a missing file means no app-specific shortcuts"""
    if not os.path.exists(CONFIG_PATH):
        return {}
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"Error: cannot read config {CONFIG_PATH}: {e}", file=sys.stderr)
        sys.exit(1)


CONFIG = load_config()

API_BASE = os.environ.get("PW_API", CONFIG.get("api_url", "http://localhost:8001"))
APP_URL = os.environ.get("PW_APP", CONFIG.get("app_url", "http://localhost:3000"))
SESSION_FILE = os.environ.get("PWCTL_SESSION_FILE", "/tmp/pwctl_session")

# goto shortcuts: {"name": "visible text to click after navigating to the app"}
FLOWS = CONFIG.get("flows", {})
# assert view shortcuts: {"name": "element id expected to carry the .active class"}
VIEWS = CONFIG.get("views", {})
# IndexedDB database for idb-* commands; auto-detected when the page has exactly one
IDB_NAME = os.environ.get("PW_IDB", CONFIG.get("idb_name"))
# Optional auto-login, see test_login()
LOGIN = CONFIG.get("login")

# Verbose mode (set by --verbose flag)
VERBOSE = False


def log_verbose(method, endpoint, data=None):
    """Log REST call if verbose mode is on"""
    if VERBOSE:
        if data:
            print(f"→ {method} {endpoint} {json.dumps(data)}", file=sys.stderr)
        else:
            print(f"→ {method} {endpoint}", file=sys.stderr)


def get_session_id():
    """Read session_id from temp file"""
    if os.path.exists(SESSION_FILE):
        return open(SESSION_FILE).read().strip()
    return None


def save_session_id(sid):
    """Save session_id to temp file"""
    open(SESSION_FILE, 'w').write(sid)


def clear_session_id():
    """Remove session file"""
    if os.path.exists(SESSION_FILE):
        os.remove(SESSION_FILE)


def needs_login(snapshot_text):
    """True when auto-login is configured and the page looks like the login screen"""
    if not LOGIN:
        return False
    text = snapshot_text.lower()
    return any(marker.lower() in text for marker in LOGIN.get("detect", []))


def test_login():
    """
    Auto-login for apps using Supabase auth that expose a dev-only test-session endpoint.

    POSTs {"email": ...} to login.session_endpoint, expects
    {"access_token", "refresh_token", "user", "expires_at"} back, and stores it
    under the localStorage key supabase-js reads (sb-{project ref}-auth-token).
    """
    import urllib.request

    req = urllib.request.Request(
        f"{APP_URL}{LOGIN.get('session_endpoint', '/auth/test-session')}",
        data=json.dumps({"email": LOGIN["email"]}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    tokens = json.loads(urllib.request.urlopen(req, timeout=10).read())

    if "error" in tokens:
        print(f"Test auth failed: {tokens['error']}", file=sys.stderr)
        sys.exit(1)

    # The project ref comes from config, or is parsed out of a page that embeds
    # the Supabase URL ("https://{ref}.supabase.co")
    ref = LOGIN.get("supabase_ref")
    if not ref:
        config_url = f"{APP_URL}{LOGIN.get('supabase_url_page', '/config.js')}"
        body = urllib.request.urlopen(config_url, timeout=5).read().decode()
        ref = body.split('.supabase.co')[0].split('//')[-1]
    storage_key = f"sb-{ref}-auth-token"

    session_data = json.dumps({
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "expires_at": tokens.get("expires_at", 0),
        "token_type": "bearer",
        "user": tokens["user"]
    })

    script = f"localStorage.setItem({json.dumps(storage_key)}, {json.dumps(session_data)}); window.location.reload();"
    api_post("/evaluate", {"script": script})
    _time.sleep(2)
    if LOGIN.get("wait_text"):
        api_post("/wait", {"mode": "text", "value": LOGIN["wait_text"], "timeout": 10000})
    return True


def require_session():
    """Check that we have a session, exit if not"""
    sid = get_session_id()
    if not sid:
        print("Error: No session. Run 'pwctl start' first.", file=sys.stderr)
        sys.exit(1)
    return sid


def api_get(endpoint, **params):
    """Make GET request to API"""
    sid = get_session_id()
    if sid:
        params['session_id'] = sid
    log_verbose("GET", endpoint, params if params else None)
    try:
        r = requests.get(f"{API_BASE}{endpoint}", params=params, timeout=60)
        return r.json()
    except requests.exceptions.ConnectionError:
        print(f"Error: Cannot connect to API at {API_BASE}", file=sys.stderr)
        print("Is the server running? Start with: python run.py --port 8001", file=sys.stderr)
        sys.exit(1)


def api_post(endpoint, data=None):
    """Make POST request to API"""
    sid = get_session_id()
    url = f"{API_BASE}{endpoint}"
    if sid:
        url += f"?session_id={sid}"
    log_verbose("POST", endpoint, data)
    try:
        r = requests.post(url, json=data or {}, timeout=60)
        result = r.json()
        if not r.ok:
            detail = result.get("detail", f"HTTP {r.status_code}")
            print(f"Error: {detail}", file=sys.stderr)
            sys.exit(1)
        return result
    except requests.exceptions.ConnectionError:
        print(f"Error: Cannot connect to API at {API_BASE}", file=sys.stderr)
        sys.exit(1)


def api_delete(endpoint):
    """Make DELETE request to API"""
    sid = get_session_id()
    url = f"{API_BASE}{endpoint}"
    if sid:
        url += f"?session_id={sid}"
    log_verbose("DELETE", endpoint)
    try:
        r = requests.delete(url, timeout=60)
        return r.json()
    except requests.exceptions.ConnectionError:
        print(f"Error: Cannot connect to API at {API_BASE}", file=sys.stderr)
        sys.exit(1)


def do_screenshot(filename):
    """Take a screenshot"""
    r = api_get("/screenshot", filename=filename)
    if "path" in r:
        print(f"Screenshot: {r['path']}")
    return r


def do_console():
    """Print console messages"""
    r = api_get("/console")
    messages = r.get("messages", [])
    for msg in messages:
        prefix = f"[{msg.get('type', 'log')}]"
        print(f"{prefix} {msg.get('text', '')}")
    return messages


def handle_global_flags(args):
    """Handle --shot and --console flags after command"""
    if hasattr(args, 'shot') and args.shot:
        do_screenshot(args.shot)
    if hasattr(args, 'console_flag') and args.console_flag:
        do_console()


# =============================================================================
# COMMANDS
# =============================================================================

def cmd_start(args):
    """Start browser session"""
    r = api_post("/session/start", {"headed": args.headed})
    if "error" in r:
        print(f"Error: {r['error']}", file=sys.stderr)
        sys.exit(1)
    save_session_id(r["session_id"])
    print(f"Session: {r['session_id']}")
    handle_global_flags(args)


def cmd_close(args):
    """Close browser session(s)"""
    if getattr(args, 'all', False):
        # Close all sessions
        r = api_get("/health")
        ids = r.get('session_ids', [])
        if not ids:
            print("No sessions to close")
            return
        for sid in ids:
            try:
                resp = requests.delete(f"{API_BASE}/session", params={"session_id": sid})
                resp.raise_for_status()
                print(f"Closed {sid}")
            except Exception as e:
                print(f"Failed to close {sid}: {e}", file=sys.stderr)
        clear_session_id()
        print(f"Closed {len(ids)} session(s)")
    elif getattr(args, 'session_id', None):
        # Close specific session by ID
        sid = args.session_id
        try:
            resp = requests.delete(f"{API_BASE}/session", params={"session_id": sid})
            resp.raise_for_status()
            clear_session_id()
            print(f"Closed {sid}")
        except Exception as e:
            print(f"Failed to close {sid}: {e}", file=sys.stderr)
            sys.exit(1)
    else:
        # Close current session
        require_session()
        api_delete("/session")
        clear_session_id()
        print("Session closed")


def cmd_health(args):
    """Check API health"""
    r = api_get("/health")
    print(f"Status: {r.get('status', 'unknown')}")
    print(f"Sessions: {r.get('sessions', 0)}")
    if r.get('session_ids'):
        print(f"IDs: {r['session_ids']}")


def cmd_goto(args):
    """Navigate to URL, optionally start a workflow"""
    require_session()

    # Determine URL and flow
    url = APP_URL
    flow = None

    if args.target:
        if args.target.startswith("http"):
            url = args.target
        elif args.target in FLOWS:
            flow = args.target
        else:
            # Try as URL
            url = args.target

    # Navigate
    api_post("/navigate", {"url": url})

    # Auto-login if needed
    if args.login:
        r = api_get("/snapshot")
        snap = r.get("snapshot", "")
        if needs_login(snap):
            test_login()
            print("Logged in")

    # Click workflow if specified
    if flow:
        flow_text = FLOWS[flow]
        api_post("/click-text", {"text": flow_text})
        print(f"Navigated to {flow}")
    else:
        print(f"Navigated to {url}")

    handle_global_flags(args)


def cmd_login(args):
    """Alias for goto with login"""
    args.login = True
    cmd_goto(args)


def cmd_snap(args):
    """Get page snapshot"""
    require_session()
    r = api_get("/snapshot")
    print(r.get("snapshot", ""))
    handle_global_flags(args)


def cmd_click(args):
    """Smart click - auto-detect text vs selector"""
    require_session()
    target = args.target

    if target.startswith('[') or target.startswith('.') or target.startswith('#'):
        # CSS selector - use evaluate
        script = f"document.querySelector('{target}')?.click()"
        r = api_post("/evaluate", {"script": script})
        print(f"Clicked selector: {target}")
    else:
        # Text click
        r = api_post("/click-text", {"text": target})
        print(r.get("message", f"Clicked: {target}"))

    handle_global_flags(args)


def cmd_click_text(args):
    """Click by visible text"""
    require_session()
    r = api_post("/click-text", {"text": args.text})
    print(r.get("message", f"Clicked: {args.text}"))
    handle_global_flags(args)


def cmd_click_ref(args):
    """Click by element ref"""
    require_session()
    data = {"ref": args.ref}
    if args.element:
        data["element"] = args.element
    r = api_post("/click", data)
    print(r.get("message", f"Clicked: {args.ref}"))
    handle_global_flags(args)


def cmd_type(args):
    """Type into input field"""
    require_session()
    data = {"ref": args.target, "text": args.text}
    if args.element:
        data["element"] = args.element
    r = api_post("/type", data)
    print(r.get("message", f"Typed into {args.target}"))
    handle_global_flags(args)


def cmd_shot(args):
    """Take screenshot"""
    require_session()
    # Convert relative paths to absolute (relative to cwd, not api server location)
    filename = args.filename
    if not os.path.isabs(filename):
        filename = os.path.abspath(filename)
    params = {"filename": filename}
    if args.full_page:
        params["full_page"] = "true"
    r = api_get("/screenshot", **params)
    print(f"Screenshot: {r.get('path', args.filename)}")


def cmd_wait(args):
    """Wait for condition"""
    require_session()
    data = {
        "mode": args.mode,
        "value": args.value,
        "timeout": args.timeout
    }
    r = api_post("/wait", data)
    if r.get("status") == "success":
        print(f"Wait complete: {args.mode} '{args.value}'")
    else:
        print(f"Wait result: {r.get('message', r)}")
    handle_global_flags(args)


def cmd_sleep(args):
    """Sleep for milliseconds"""
    require_session()
    r = api_post("/wait", {"mode": "time", "value": str(args.ms), "timeout": args.ms + 5000})
    print(f"Slept {args.ms}ms")


def cmd_flows(args):
    """List available workflow shortcuts for goto"""
    if not FLOWS:
        print(f"No flows configured. Add a \"flows\" map to {CONFIG_PATH}.")
        return
    print("Available workflows for 'goto <name>':")
    for key, text in FLOWS.items():
        print(f"  {key:20} -> {text}")


def cmd_eval(args):
    """Execute JavaScript"""
    require_session()
    r = api_post("/evaluate", {"script": args.script})
    result = r.get("result")
    if result is not None:
        print(result)
    else:
        print(r)
    handle_global_flags(args)


def cmd_console(args):
    """Get console messages"""
    require_session()
    params = {}
    if args.clear:
        params["clear"] = "true"
    r = api_get("/console", **params)
    messages = r.get("messages", [])
    if not messages:
        print("(no console messages)")
    for msg in messages:
        prefix = f"[{msg.get('type', 'log')}]"
        print(f"{prefix} {msg.get('text', '')}")


def cmd_trace(args):
    """Capture snapshot + console + screenshot"""
    require_session()

    # Get URL
    r = api_post("/evaluate", {"script": "window.location.href"})
    url = r.get("result", "unknown")

    # Get snapshot
    r = api_get("/snapshot")
    snapshot = r.get("snapshot", "")

    # Get console
    r = api_get("/console")
    messages = r.get("messages", [])

    # Take screenshot
    filename = f"{args.name}.png" if args.name else "trace.png"
    api_get("/screenshot", filename=filename)

    # Output
    print(f"=== TRACE {'=' * 50}")
    print(f"URL: {url}")
    print(f"\n--- Snapshot ---")
    print(snapshot)
    print(f"\n--- Console ({len(messages)} messages) ---")
    for msg in messages:
        prefix = f"[{msg.get('type', 'log')}]"
        print(f"{prefix} {msg.get('text', '')}")
    print(f"\n--- Screenshot ---")
    print(f"Saved: {filename}")
    print(f"{'=' * 60}")

    # Save to file if name provided
    if args.name:
        txt_file = f"{args.name}.txt"
        with open(txt_file, 'w') as f:
            f.write(f"URL: {url}\n\n")
            f.write("=== SNAPSHOT ===\n")
            f.write(snapshot)
            f.write("\n\n=== CONSOLE ===\n")
            for msg in messages:
                f.write(f"[{msg.get('type', 'log')}] {msg.get('text', '')}\n")
        print(f"Saved: {txt_file}")


def cmd_assert(args):
    """Quick validation checks"""
    require_session()

    mode = args.mode
    value = args.value

    if mode == "text":
        # Check if text is visible in page body
        r = api_post("/evaluate", {"script": "document.body.innerText"})
        page_text = r.get("result", "")
        if value in page_text:
            print(f"✓ Text found: '{value}'")
            sys.exit(0)
        else:
            print(f"✗ Text not found: '{value}'", file=sys.stderr)
            sys.exit(1)

    elif mode == "no-errors":
        # Check for console errors
        r = api_get("/console")
        messages = r.get("messages", [])
        errors = [m for m in messages if m.get("type") == "error"]
        if not errors:
            print("✓ No console errors")
            sys.exit(0)
        else:
            print(f"✗ Found {len(errors)} console error(s):", file=sys.stderr)
            for e in errors:
                print(f"  - {e.get('text', '')}", file=sys.stderr)
            sys.exit(1)

    elif mode == "view":
        # Check if view is active
        view_id = VIEWS.get(value, value)
        r = api_post("/evaluate", {"script": f"document.querySelector('#{view_id}')?.classList.contains('active')"})
        if r.get("result") == True:
            print(f"✓ View active: {value}")
            sys.exit(0)
        else:
            print(f"✗ View not active: {value}", file=sys.stderr)
            sys.exit(1)

    elif mode == "url":
        # Check URL contains string
        r = api_post("/evaluate", {"script": "window.location.href"})
        url = r.get("result", "")
        if value in url:
            print(f"✓ URL contains: '{value}'")
            sys.exit(0)
        else:
            print(f"✗ URL '{url}' does not contain '{value}'", file=sys.stderr)
            sys.exit(1)

    elif mode == "element":
        # Check element is visible
        r = api_post("/evaluate", {"script": f"document.querySelector('{value}') !== null"})
        if r.get("result") == True:
            print(f"✓ Element exists: {value}")
            sys.exit(0)
        else:
            print(f"✗ Element not found: {value}", file=sys.stderr)
            sys.exit(1)

    else:
        print(f"Unknown assert mode: {mode}", file=sys.stderr)
        sys.exit(1)


def cmd_assert_selected(args):
    """Assert that a button/chip with given text has .selected class"""
    require_session()
    text = args.text

    # JS to check if any button with this text has 'selected' class
    script = f"""
    (function() {{
        const buttons = document.querySelectorAll('button, .option-btn, .chip');
        for (const b of buttons) {{
            if (b.textContent.trim() === '{text}') {{
                return b.classList.contains('selected');
            }}
        }}
        return null;  // not found
    }})()
    """
    r = api_post("/evaluate", {"script": script})
    result = r.get("result")

    if result is True:
        print(f"✓ '{text}' is selected")
        sys.exit(0)
    elif result is False:
        print(f"✗ '{text}' exists but is NOT selected", file=sys.stderr)
        sys.exit(1)
    else:
        print(f"✗ '{text}' not found on page", file=sys.stderr)
        sys.exit(1)


def cmd_assert_state(args):
    """Assert that form selections match expected state"""
    require_session()

    try:
        expected = json.loads(args.state)
    except json.JSONDecodeError as e:
        print(f"Error: Invalid JSON: {e}", file=sys.stderr)
        sys.exit(1)

    # Get current selections using data-question-id
    script = """
    (function() {
        const selections = {};
        const selected = document.querySelectorAll('.option-btn.selected, button.selected, .chip.selected');
        selected.forEach(el => {
            const questionId = el.dataset.questionId;
            if (questionId) {
                selections[questionId] = el.dataset.value || el.textContent.trim();
            }
        });
        return selections;
    })()
    """
    r = api_post("/evaluate", {"script": script})
    actual = r.get("result", {})

    # Compare expected vs actual
    mismatches = []
    for key, expected_val in expected.items():
        actual_val = actual.get(key)
        if actual_val != expected_val:
            mismatches.append(f"  {key}: expected '{expected_val}', got '{actual_val}'")

    if not mismatches:
        print(f"✓ State matches: {json.dumps(expected)}")
        sys.exit(0)
    else:
        print(f"✗ State mismatch:", file=sys.stderr)
        for m in mismatches:
            print(m, file=sys.stderr)
        print(f"  Actual: {json.dumps(actual)}", file=sys.stderr)
        sys.exit(1)


def cmd_get_fields(args):
    """Discover available form fields on current page"""
    require_session()

    script = """
    (function() {
        const fields = {};

        // Find all chip/button groups by question-id
        const buttons = document.querySelectorAll('button[data-question-id], .chip[data-question-id]');
        buttons.forEach(btn => {
            const qid = btn.dataset.questionId;
            const value = btn.dataset.value || btn.textContent.trim();
            if (!fields[qid]) {
                fields[qid] = { type: 'select', options: [] };
            }
            fields[qid].options.push(value);
        });

        // Find text inputs
        const inputs = document.querySelectorAll('input[type="text"], textarea');
        inputs.forEach(input => {
            const qid = input.dataset.questionId || input.name || input.placeholder?.toLowerCase().replace(/[^a-z0-9]+/g, '_') || 'text_input';
            fields[qid] = { type: 'text', placeholder: input.placeholder || '' };
        });

        return fields;
    })()
    """
    r = api_post("/evaluate", {"script": script})
    result = r.get("result", {})
    print(json.dumps(result, indent=2))


def cmd_fill(args):
    """Fill form fields by matching data-question-id"""
    require_session()

    try:
        data = json.loads(args.data)
    except json.JSONDecodeError as e:
        print(f"Error: Invalid JSON: {e}", file=sys.stderr)
        sys.exit(1)

    # Build JS to fill each field
    filled = []
    errors = []

    for key, value in data.items():
        # Try to click a button with matching question-id and value
        script = f"""
        (function() {{
            // Try buttons/chips first
            const buttons = document.querySelectorAll('button[data-question-id="{key}"], .chip[data-question-id="{key}"]');
            for (const btn of buttons) {{
                const btnValue = btn.dataset.value || btn.textContent.trim();
                if (btnValue === '{value}') {{
                    btn.click();
                    return {{ filled: true, type: 'button' }};
                }}
            }}

            // Try text input
            const input = document.querySelector('input[data-question-id="{key}"], textarea[data-question-id="{key}"], input[name="{key}"]');
            if (input) {{
                input.value = '{value}';
                input.dispatchEvent(new Event('input', {{ bubbles: true }}));
                return {{ filled: true, type: 'input' }};
            }}

            return {{ filled: false }};
        }})()
        """
        r = api_post("/evaluate", {"script": script})
        result = r.get("result", {})

        if result.get("filled"):
            filled.append(f"{key}={value}")
        else:
            errors.append(key)

    # Report results
    if filled:
        print(f"✓ Filled: {', '.join(filled)}")
    if errors:
        print(f"✗ Not found: {', '.join(errors)}", file=sys.stderr)
        sys.exit(1)

    handle_global_flags(args)


def cmd_get_selections(args):
    """Get current form selections as JSON"""
    require_session()

    # Get all selected buttons/chips and their values
    script = """
    (function() {
        const selections = {};
        const selected = document.querySelectorAll('.option-btn.selected, button.selected, .chip.selected');
        const values = [];
        selected.forEach(el => {
            const text = el.textContent.trim();
            values.push(text);

            // Use data-question-id if available (most reliable)
            const questionId = el.dataset.questionId;
            if (questionId) {
                selections[questionId] = el.dataset.value || text;
            } else {
                // Fallback: try to find the question/label
                const parent = el.closest('.question-group, .chip-group, .form-group, .level1-question');
                if (parent) {
                    const label = parent.querySelector('label, .question-text, p');
                    if (label) {
                        const key = label.textContent.replace('?', '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '_');
                        if (key && key.length > 0) {
                            selections[key] = text;
                        }
                    }
                }
            }
        });

        // Also get text input values
        const inputs = document.querySelectorAll('input[type="text"], textarea');
        inputs.forEach(input => {
            if (input.value && input.value.trim()) {
                const name = input.dataset.questionId || input.name || input.placeholder || 'input';
                const key = name.toLowerCase().replace(/[^a-z0-9]+/g, '_');
                selections[key] = input.value.trim();
            }
        });

        return { selections, selected_values: values };
    })()
    """
    r = api_post("/evaluate", {"script": script})
    result = r.get("result", {})

    if args.raw:
        print(json.dumps(result.get("selected_values", [])))
    else:
        print(json.dumps(result.get("selections", {}), indent=2))


# =============================================================================
# INDEXEDDB COMMANDS
# =============================================================================

# Shared JS: open the target database without ever creating one.
# indexedDB.open() on an unknown name would create an empty v1 database and
# break the app's own upgrade path, so the name is checked against databases().
IDB_OPEN_JS = '''
    const openDb = async (name) => {
        const known = (await indexedDB.databases()).map(d => d.name);
        if (!name) {
            if (known.length === 0) return { error: 'No IndexedDB databases on this origin' };
            if (known.length > 1) return { error: 'Several databases found; set idb_name or PW_IDB', databases: known };
            name = known[0];
        } else if (!known.includes(name)) {
            return { error: `Database '${name}' not found`, databases: known };
        }
        return new Promise((resolve) => {
            const req = indexedDB.open(name);
            req.onsuccess = () => resolve({ db: req.result, name });
            req.onerror = (e) => resolve({ error: e.target.error?.message || 'Failed to open database' });
        });
    };
'''


def run_idb(body, *js_args):
    """Run an async JS body that receives (db, name, ...js_args); the db is closed afterwards"""
    require_session()
    extra = "".join(f", {json.dumps(a)}" for a in js_args)
    script = f"""
        (async () => {{
            {IDB_OPEN_JS}
            const opened = await openDb({json.dumps(IDB_NAME)});
            if (opened.error) return opened;
            try {{
                return await (async (db, name, ...args) => {{ {body} }})(opened.db, opened.name{extra});
            }} finally {{
                opened.db.close();
            }}
        }})()
    """
    r = api_post("/evaluate", {"script": script})
    print(json.dumps(r.get("result", {}), indent=2))


def cmd_idb_clear(args):
    """Delete the entire IndexedDB database"""
    require_session()
    script = f"""
        (async () => {{
            {IDB_OPEN_JS}
            const opened = await openDb({json.dumps(IDB_NAME)});
            if (opened.error) return opened;
            opened.db.close();
            return new Promise((resolve) => {{
                const req = indexedDB.deleteDatabase(opened.name);
                req.onsuccess = () => resolve({{ success: true, message: `Database '${{opened.name}}' cleared` }});
                req.onerror = (e) => resolve({{ success: false, error: e.target.error?.message || 'Failed to clear' }});
                // Blocked = the app still holds a connection; deletion completes once it lets go
                req.onblocked = () => resolve({{ success: true, message: `Database '${{opened.name}}' clear pending (app holds a connection; reload the page)` }});
            }});
        }})()
    """
    r = api_post("/evaluate", {"script": script})
    print(json.dumps(r.get("result", {}), indent=2))


def cmd_idb_list(args):
    """List all stores with record counts"""
    run_idb('''
        const counts = {};
        for (const storeName of Array.from(db.objectStoreNames)) {
            const countReq = db.transaction(storeName, 'readonly').objectStore(storeName).count();
            counts[storeName] = await new Promise((resolve) => {
                countReq.onsuccess = () => resolve(countReq.result);
                countReq.onerror = () => resolve('error');
            });
        }
        return { database: name, version: db.version, stores: counts };
    ''')


def cmd_idb_get(args):
    """Get records from a store, optionally by ID"""
    run_idb('''
        const [storeName, recordId] = args;
        if (!db.objectStoreNames.contains(storeName)) {
            return { error: `Store '${storeName}' not found` };
        }
        const store = db.transaction(storeName, 'readonly').objectStore(storeName);
        return new Promise((resolve) => {
            const req = recordId !== null ? store.get(recordId) : store.getAll();
            req.onsuccess = () => resolve({
                store: storeName,
                id: recordId || 'all',
                count: Array.isArray(req.result) ? req.result.length : (req.result ? 1 : 0),
                data: req.result
            });
            req.onerror = () => resolve({ error: `Failed to get from ${storeName}` });
        });
    ''', args.store, args.id)


def cmd_idb_schema(args):
    """Show database schema info"""
    run_idb('''
        const schema = {};
        for (const storeName of Array.from(db.objectStoreNames)) {
            const store = db.transaction(storeName, 'readonly').objectStore(storeName);
            schema[storeName] = {
                keyPath: store.keyPath,
                autoIncrement: store.autoIncrement,
                indexes: Array.from(store.indexNames)
            };
        }
        return { database: name, version: db.version, stores: schema };
    ''')


def parse_commands(text):
    """
    Parse semicolon-separated commands, respecting quotes.

    Examples:
        'start; goto https://example.com' -> ['start', 'goto https://example.com']
        'type textbox[0] "hello; world"; click Submit' -> ['type textbox[0] "hello; world"', 'click Submit']
        'eval "var x=1; return x"; snap' -> ['eval "var x=1; return x"', 'snap']
    """
    commands = []
    current = []
    in_single_quote = False
    in_double_quote = False
    escape_next = False

    for char in text:
        if escape_next:
            current.append(char)
            escape_next = False
            continue

        if char == '\\':
            escape_next = True
            current.append(char)
            continue

        if char == '"' and not in_single_quote:
            in_double_quote = not in_double_quote
            current.append(char)
            continue

        if char == "'" and not in_double_quote:
            in_single_quote = not in_single_quote
            current.append(char)
            continue

        if char == ';' and not in_single_quote and not in_double_quote:
            cmd = ''.join(current).strip()
            if cmd:
                commands.append(cmd)
            current = []
            continue

        current.append(char)

    # Don't forget the last command
    cmd = ''.join(current).strip()
    if cmd:
        commands.append(cmd)

    return commands


def run_command_line(line):
    """Run a single command line using our own CLI"""
    import shlex
    try:
        # Parse the command respecting quotes
        parts = shlex.split(line)
        if not parts:
            return 0

        # Build new argv and re-parse
        old_argv = sys.argv
        sys.argv = [sys.argv[0]] + parts

        try:
            main()
            return 0
        except SystemExit as e:
            return e.code if e.code else 0
        finally:
            sys.argv = old_argv

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cmd_run(args):
    """Execute script of commands"""
    lines = []

    # Handle -c inline commands
    if args.commands:
        # Parse semicolon-separated commands
        for cmd_str in args.commands:
            lines.extend(parse_commands(cmd_str))
    elif args.script:
        if args.script == '-':
            # Read from stdin
            lines = [l.strip() for l in sys.stdin.readlines()]
        elif not os.path.exists(args.script):
            print(f"Error: Script not found: {args.script}", file=sys.stderr)
            sys.exit(1)
        else:
            with open(args.script) as f:
                lines = [l.strip() for l in f.readlines()]
    else:
        print("Error: Provide a script file or use -c for inline commands", file=sys.stderr)
        sys.exit(1)

    for i, line in enumerate(lines, 1):
        # Skip empty lines and comments
        if not line or line.startswith("#"):
            continue

        print(f"[{i}] {line}")

        result = run_command_line(line)
        if result != 0 and not args.continue_on_error:
            print(f"Script stopped at line {i}", file=sys.stderr)
            sys.exit(1)

    print(f"\nComplete ({len([l for l in lines if l and not l.startswith('#')])} commands)")


# =============================================================================
# MAIN
# =============================================================================

def add_global_flags(parser):
    """Add global flags to a subparser"""
    parser.add_argument('--shot', metavar='FILE', help='Screenshot after action')
    parser.add_argument('--console', dest='console_flag', action='store_true', help='Show console after action')


def main():
    global VERBOSE

    parser = argparse.ArgumentParser(
        prog='pwctl',
        description='Drive a persistent Playwright browser session from the shell',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  pwctl start --headed
  pwctl goto https://example.com
  pwctl click "Submit"
  pwctl shot result.png
  pwctl close

See GUIDE.md for full documentation.
"""
    )
    parser.add_argument('--verbose', '-v', action='store_true', help='Show REST calls')

    sub = parser.add_subparsers(dest='command', required=True)

    # start
    p = sub.add_parser('start', help='Start browser session')
    p.add_argument('--headed', action='store_true', help='Headed mode (default)')
    p.add_argument('--headless', action='store_false', dest='headed', help='Headless mode')
    p.set_defaults(headed=True)
    add_global_flags(p)
    p.set_defaults(func=cmd_start)

    # close
    p = sub.add_parser('close', help='Close browser session')
    p.add_argument('session_id', nargs='?', help='Close specific session by ID')
    p.add_argument('--all', action='store_true', help='Close all sessions')
    p.set_defaults(func=cmd_close)

    # health
    p = sub.add_parser('health', help='Check API status')
    p.set_defaults(func=cmd_health)

    # goto
    p = sub.add_parser('goto', help='Navigate to URL or workflow')
    p.add_argument('target', nargs='?', help='URL or configured flow name')
    p.add_argument('--no-login', action='store_false', dest='login', help='Skip auto-login')
    p.set_defaults(login=True)
    add_global_flags(p)
    p.set_defaults(func=cmd_goto)

    # login (alias for goto)
    p = sub.add_parser('login', help='Navigate and login (alias for goto)')
    p.add_argument('target', nargs='?', help='URL or flow name')
    add_global_flags(p)
    p.set_defaults(func=cmd_login)

    # snap
    p = sub.add_parser('snap', help='Print page elements')
    add_global_flags(p)
    p.set_defaults(func=cmd_snap)

    # click (smart)
    p = sub.add_parser('click', help='Click element (text or selector)')
    p.add_argument('target', help='Text or CSS selector ([...], #id, .class)')
    add_global_flags(p)
    p.set_defaults(func=cmd_click)

    # click-text
    p = sub.add_parser('click-text', help='Click by visible text')
    p.add_argument('text', help='Text to click')
    add_global_flags(p)
    p.set_defaults(func=cmd_click_text)

    # click-ref
    p = sub.add_parser('click-ref', help='Click by element ref')
    p.add_argument('ref', help='Element ref (e.g., button[0])')
    p.add_argument('element', nargs='?', help='Element name for logging')
    add_global_flags(p)
    p.set_defaults(func=cmd_click_ref)

    # type
    p = sub.add_parser('type', help='Type into input field')
    p.add_argument('target', help='Element ref (e.g., textbox[0])')
    p.add_argument('text', help='Text to type')
    p.add_argument('element', nargs='?', help='Element name for logging')
    add_global_flags(p)
    p.set_defaults(func=cmd_type)

    # shot
    p = sub.add_parser('shot', help='Take screenshot')
    p.add_argument('filename', nargs='?', default='screenshot.png', help='Filename')
    p.add_argument('--full-page', action='store_true', help='Capture entire page')
    p.set_defaults(func=cmd_shot)

    # wait
    p = sub.add_parser('wait', help='Wait for condition')
    p.add_argument('mode', choices=['text', 'text_gone', 'url', 'selector', 'load', 'time'], help='Wait mode')
    p.add_argument('value', help='Value to wait for')
    p.add_argument('--timeout', type=int, default=30000, help='Timeout in ms (default: 30000)')
    add_global_flags(p)
    p.set_defaults(func=cmd_wait)

    # sleep (simple alias for wait time)
    p = sub.add_parser('sleep', help='Sleep for milliseconds')
    p.add_argument('ms', type=int, help='Milliseconds to sleep')
    p.set_defaults(func=cmd_sleep)

    # flows
    p = sub.add_parser('flows', help='List available workflow shortcuts')
    p.set_defaults(func=cmd_flows)

    # eval
    p = sub.add_parser('eval', help='Execute JavaScript')
    p.add_argument('script', help='JavaScript to execute')
    add_global_flags(p)
    p.set_defaults(func=cmd_eval)

    # console
    p = sub.add_parser('console', help='Get console messages')
    p.add_argument('--clear', action='store_true', help='Clear messages after reading')
    p.set_defaults(func=cmd_console)

    # trace
    p = sub.add_parser('trace', help='Capture snapshot + console + screenshot')
    p.add_argument('name', nargs='?', help='Base name for output files')
    p.set_defaults(func=cmd_trace)

    # assert
    p = sub.add_parser('assert', help='Quick validation checks')
    p.add_argument('mode', choices=['text', 'no-errors', 'view', 'url', 'element'], help='Assert mode')
    p.add_argument('value', nargs='?', help='Value to check')
    p.set_defaults(func=cmd_assert)

    # assert-selected
    p = sub.add_parser('assert-selected', help='Assert button/chip is selected')
    p.add_argument('text', help='Button text to check')
    p.set_defaults(func=cmd_assert_selected)

    # assert-state
    p = sub.add_parser('assert-state', help='Assert form state matches JSON')
    p.add_argument('state', help='Expected state as JSON (e.g., \'{"behind": "a lot"}\')')
    p.set_defaults(func=cmd_assert_state)

    # get-selections
    p = sub.add_parser('get-selections', help='Get current form selections as JSON')
    p.add_argument('--raw', action='store_true', help='Output raw list of selected values')
    p.set_defaults(func=cmd_get_selections)

    # get-fields
    p = sub.add_parser('get-fields', help='Discover available form fields on page')
    p.set_defaults(func=cmd_get_fields)

    # fill
    p = sub.add_parser('fill', help='Fill form fields by data-question-id')
    p.add_argument('data', help='JSON object of field:value pairs')
    add_global_flags(p)
    p.set_defaults(func=cmd_fill)

    # run
    p = sub.add_parser('run', help='Execute script of commands')
    p.add_argument('script', nargs='?', help='Script file to run (use - for stdin)')
    p.add_argument('-c', dest='commands', action='append', metavar='CMD',
                   help='Inline commands (semicolon-separated, quote-aware)')
    p.add_argument('--continue', dest='continue_on_error', action='store_true', help='Continue past errors')
    p.set_defaults(func=cmd_run)

    # idb-clear
    p = sub.add_parser('idb-clear', help='Clear entire IndexedDB database')
    p.set_defaults(func=cmd_idb_clear)

    # idb-list
    p = sub.add_parser('idb-list', help='List all stores with record counts')
    p.set_defaults(func=cmd_idb_list)

    # idb-get
    p = sub.add_parser('idb-get', help='Get records from a store')
    p.add_argument('store', help='Store name')
    p.add_argument('id', nargs='?', help='Optional record ID')
    p.set_defaults(func=cmd_idb_get)

    # idb-schema
    p = sub.add_parser('idb-schema', help='Show database schema info')
    p.set_defaults(func=cmd_idb_schema)

    args = parser.parse_args()
    VERBOSE = args.verbose
    args.func(args)


if __name__ == "__main__":
    main()

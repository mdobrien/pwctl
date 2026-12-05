#!/usr/bin/env python3
"""
FastAPI REST wrapper around Playwright.

Provides HTTP endpoints for browser automation with persistent browser state.
Supports multiple concurrent sessions using async Playwright.
"""

import re
import uuid
from typing import Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from playwright.async_api import async_playwright, Page


# Sessions storage: {session_id: {playwright, browser, context, page, headed, console_messages}}
_sessions = {}


# Request/Response models
class SessionStartRequest(BaseModel):
    headed: bool = False


class NavigateRequest(BaseModel):
    url: str


class ClickRequest(BaseModel):
    ref: str
    element: str = ""


class TypeRequest(BaseModel):
    ref: str
    element: Optional[str] = None
    text: str
    submit: bool = False


class StatusResponse(BaseModel):
    status: str
    message: Optional[str] = None
    session_id: Optional[str] = None


class ClickTextRequest(BaseModel):
    text: str


class WaitRequest(BaseModel):
    mode: str
    value: str = ""
    timeout: int = 30000


class EvaluateRequest(BaseModel):
    script: str


async def cleanup_session(session_id: str):
    """Cleanup a specific browser session."""
    if session_id not in _sessions:
        return

    session = _sessions[session_id]
    if session.get("page"):
        try:
            await session["page"].close()
        except:
            pass
    if session.get("context"):
        try:
            await session["context"].close()
        except:
            pass
    if session.get("browser"):
        try:
            await session["browser"].close()
        except:
            pass
    if session.get("playwright"):
        try:
            await session["playwright"].stop()
        except:
            pass

    del _sessions[session_id]


async def cleanup_all_sessions():
    """Cleanup all browser sessions."""
    for session_id in list(_sessions.keys()):
        await cleanup_session(session_id)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await cleanup_all_sessions()


app = FastAPI(
    title="pwctl",
    description="REST API wrapper for Playwright browser automation (multi-session)",
    lifespan=lifespan
)


def get_session(session_id: Optional[str]) -> dict:
    """Get session by ID, or the only session if just one exists."""
    if session_id and session_id in _sessions:
        return _sessions[session_id]

    if not session_id and len(_sessions) == 1:
        return next(iter(_sessions.values()))

    if not session_id:
        raise HTTPException(status_code=400, detail="session_id required (multiple sessions active)")

    raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")


def get_page(session_id: Optional[str] = None) -> Page:
    """Get the browser page for a session."""
    session = get_session(session_id)
    if session.get("page") is None:
        raise HTTPException(status_code=400, detail="Browser session not started")
    return session["page"]


async def build_accessibility_tree(page: Page) -> str:
    """Build accessibility tree with refs for elements."""
    lines = []
    title = await page.title()
    lines.append(f"Page title: {title}")
    lines.append("")

    roles = [
        ("button", "button, [role='button'], input[type='button'], input[type='submit']"),
        ("link", "a[href]"),
        ("textbox", "input[type='text'], input[type='email'], input[type='password'], input:not([type]), textarea"),
        ("heading", "h1, h2, h3, h4, h5, h6"),
        ("checkbox", "input[type='checkbox']"),
        ("radio", "input[type='radio']"),
    ]

    for role_name, selector in roles:
        elements = await page.query_selector_all(selector)
        if elements:
            lines.append(f"{role_name.upper()}S ({len(elements)}):")
            for i, el in enumerate(elements):
                text = ""
                try:
                    if role_name == "textbox":
                        text = await el.input_value() or await el.get_attribute("placeholder") or ""
                    else:
                        text = await el.inner_text() or await el.get_attribute("aria-label") or await el.get_attribute("title") or ""
                    text = text.strip()[:60]
                except:
                    pass
                ref = f"{role_name}[{i}]"
                lines.append(f"  - {ref}: \"{text}\"")
            lines.append("")

    return "\n".join(lines)


ROLE_SELECTORS = {
    "button": "button, [role='button'], input[type='button'], input[type='submit']",
    "textbox": "input[type='text'], input[type='email'], input[type='password'], input:not([type]), textarea, [role='textbox']",
    "link": "a, [role='link']",
    "checkbox": "input[type='checkbox'], [role='checkbox']",
    "radio": "input[type='radio'], [role='radio']",
    "combobox": "select, [role='combobox']",
    "heading": "h1, h2, h3, h4, h5, h6, [role='heading']",
}


def parse_ref(ref: str) -> tuple[str, int]:
    """Parse ref pattern like button[0] into (selector, index)."""
    match = re.match(r"(\w+)\[(\d+)\]", ref)
    if not match:
        raise HTTPException(status_code=400, detail=f"Invalid ref format: {ref}")

    role = match.group(1)
    index = int(match.group(2))

    selector = ROLE_SELECTORS.get(role)
    if not selector:
        selector = f"[role='{role}']"

    return selector, index


def get_locator_by_ref(page: Page, ref: str):
    """Get a Locator for a ref pattern. Locators properly trigger events."""
    selector, index = parse_ref(ref)
    return page.locator(selector).nth(index)


async def find_element_by_ref(page: Page, ref: str):
    """Find element by ref pattern like button[0], textbox[1], etc.
    Returns ElementHandle. For click actions, prefer get_locator_by_ref.
    """
    selector, index = parse_ref(ref)

    elements = await page.query_selector_all(selector)
    if index >= len(elements):
        raise HTTPException(
            status_code=404,
            detail=f"Element {ref} not found. Only {len(elements)} elements exist."
        )

    return elements[index]


# --- Browser launch ---

# Hide automation signals so sites (e.g. X/Twitter login) treat the session like normal Chrome:
# - AutomationControlled off => navigator.webdriver === false
# - drop --enable-automation => no "controlled by automated software" infobar
STEALTH_LAUNCH_ARGS = ["--disable-blink-features=AutomationControlled"]
STEALTH_IGNORED_DEFAULT_ARGS = ["--enable-automation"]


async def launch_browser(pw, headless: bool):
    """Launch installed Google Chrome (real UA + 'Google Chrome' brand); fall back to bundled Chromium."""
    launch_options = {
        "headless": headless,
        "args": STEALTH_LAUNCH_ARGS,
        "ignore_default_args": STEALTH_IGNORED_DEFAULT_ARGS,
    }
    try:
        return await pw.chromium.launch(channel="chrome", **launch_options)
    except Exception as e:
        print(f"[launch_browser] Google Chrome unavailable ({e}); using bundled Chromium")
        return await pw.chromium.launch(**launch_options)


def desktop_chrome_user_agent(browser_version: str) -> str:
    """Chrome's reduced UA string for macOS, e.g. Chrome/157.0.0.0."""
    major = browser_version.split(".")[0]
    return (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"
    )


# --- Endpoints ---

@app.post("/session/start", response_model=StatusResponse)
async def start_session(request: SessionStartRequest):
    """Start a new browser session. Returns session_id for multi-session use."""
    session_id = str(uuid.uuid4())[:8]

    try:
        pw = await async_playwright().start()
        browser = await launch_browser(pw, headless=not request.headed)
        context_options = {"viewport": {"width": 1280, "height": 800}}
        if not request.headed:
            # Headless advertises "HeadlessChrome" in the UA; present as regular desktop Chrome
            context_options["user_agent"] = desktop_chrome_user_agent(browser.version)
        context = await browser.new_context(**context_options)
        page = await context.new_page()

        console_messages = []
        def on_console(msg):
            console_messages.append({
                "type": msg.type,
                "text": msg.text,
                "location": str(msg.location) if msg.location else None
            })
        page.on("console", on_console)

        _sessions[session_id] = {
            "playwright": pw,
            "browser": browser,
            "context": context,
            "page": page,
            "headed": request.headed,
            "console_messages": console_messages
        }

        return StatusResponse(
            status="started",
            message=f"Browser session started (headed={request.headed})",
            session_id=session_id
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to start browser: {str(e)}")


@app.delete("/session", response_model=StatusResponse)
async def close_session(session_id: Optional[str] = None):
    """Close a browser session."""
    if session_id:
        if session_id not in _sessions:
            raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")
        await cleanup_session(session_id)
    elif len(_sessions) == 1:
        await cleanup_session(next(iter(_sessions.keys())))
    elif len(_sessions) == 0:
        return StatusResponse(status="ok", message="No sessions to close")
    else:
        raise HTTPException(status_code=400, detail="session_id required (multiple sessions active)")

    return StatusResponse(status="closed", message="Browser session closed")


@app.get("/health")
def health_check():
    """Health check endpoint."""
    return {
        "status": "ok",
        "sessions": len(_sessions),
        "session_ids": list(_sessions.keys())
    }


@app.post("/navigate", response_model=StatusResponse)
async def navigate(request: NavigateRequest, session_id: Optional[str] = None):
    """Navigate to a URL."""
    page = get_page(session_id)
    try:
        await page.goto(request.url, wait_until="networkidle")
        return StatusResponse(status="ok", message=f"Navigated to {request.url}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Navigation failed: {str(e)}")


@app.get("/snapshot")
async def get_snapshot(session_id: Optional[str] = None):
    """Get the accessibility snapshot of the current page."""
    page = get_page(session_id)
    try:
        tree = await build_accessibility_tree(page)
        return {"status": "ok", "snapshot": tree}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Snapshot failed: {str(e)}")


@app.post("/click", response_model=StatusResponse)
async def click(request: ClickRequest, session_id: Optional[str] = None):
    """Click on an element by ref using JS click for proper event dispatch."""
    page = get_page(session_id)
    try:
        selector, index = parse_ref(request.ref)
        # Use JS click() which properly triggers onclick handlers
        # Pass selector as argument to avoid quote escaping issues
        result = await page.evaluate(
            """(args) => {
                const elements = document.querySelectorAll(args.selector);
                if (args.index >= elements.length) {
                    return { error: 'Element not found', count: elements.length };
                }
                elements[args.index].click();
                return { success: true, text: elements[args.index].textContent.trim().substring(0, 30) };
            }""",
            {"selector": selector, "index": index}
        )
        if result.get("error"):
            raise HTTPException(status_code=404, detail=f"{request.ref} not found. Only {result['count']} elements exist.")
        await page.wait_for_timeout(500)
        return StatusResponse(status="clicked", message=f"Clicked on {request.element}")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Click failed: {str(e)}")


def is_css_selector(ref: str) -> bool:
    """Check if ref is a CSS selector vs a role ref like button[0]."""
    # Role refs match pattern: word[number]
    role_pattern = re.match(r"^(\w+)\[(\d+)\]$", ref)
    if role_pattern:
        return False
    # Everything else is treated as CSS selector
    return True


@app.post("/type", response_model=StatusResponse)
async def type_text(request: TypeRequest, session_id: Optional[str] = None):
    """Type text into an element. Supports both refs (button[0]) and CSS selectors (#id, .class, input[attr])."""
    page = get_page(session_id)
    try:
        ref = request.ref
        if is_css_selector(ref):
            locator = page.locator(ref)
            await locator.fill(request.text)
            if request.submit:
                await locator.press("Enter")
        else:
            element = await find_element_by_ref(page, ref)
            await element.fill(request.text)
            if request.submit:
                await element.press("Enter")
        return StatusResponse(status="typed", message=f"Typed text into {request.ref}")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Type failed: {str(e)}")


@app.get("/screenshot")
async def take_screenshot(filename: Optional[str] = None, full_page: bool = False, session_id: Optional[str] = None):
    """Take a screenshot of the current page."""
    page = get_page(session_id)
    try:
        path = filename or f"screenshot.png"
        await page.screenshot(path=path, full_page=full_page)
        return {"status": "ok", "path": path}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Screenshot failed: {str(e)}")


@app.post("/click-text", response_model=StatusResponse)
async def click_text(request: ClickTextRequest, session_id: Optional[str] = None):
    """Click on an element containing the given text.

    Prefers interactive elements (buttons, links) over static text like headings.
    """
    page = get_page(session_id)
    try:
        # Try button first, then link, then any text
        button = page.get_by_role("button", name=request.text)
        if await button.count() > 0:
            await button.first.click()
            await page.wait_for_timeout(500)
            return StatusResponse(status="clicked", message=f"Clicked button: {request.text}")

        link = page.get_by_role("link", name=request.text)
        if await link.count() > 0:
            await link.first.click()
            await page.wait_for_timeout(500)
            return StatusResponse(status="clicked", message=f"Clicked link: {request.text}")

        # Fallback to any text
        locator = page.get_by_text(request.text, exact=False).first
        await locator.click()
        await page.wait_for_timeout(500)
        return StatusResponse(status="clicked", message=f"Clicked on element with text: {request.text}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Click failed: {str(e)}")


@app.post("/wait", response_model=StatusResponse)
async def wait_for(request: WaitRequest, session_id: Optional[str] = None):
    """Deterministic wait for conditions."""
    page = get_page(session_id)
    try:
        if request.mode == "text":
            await page.get_by_text(request.value).first.wait_for(state="visible", timeout=request.timeout)
            return StatusResponse(status="ok", message=f"Text '{request.value}' appeared")
        elif request.mode == "text_gone":
            await page.get_by_text(request.value).first.wait_for(state="hidden", timeout=request.timeout)
            return StatusResponse(status="ok", message=f"Text '{request.value}' disappeared")
        elif request.mode == "url":
            await page.wait_for_url(f"*{request.value}*", timeout=request.timeout)
            return StatusResponse(status="ok", message=f"URL contains '{request.value}'")
        elif request.mode == "load":
            state = request.value or "networkidle"
            await page.wait_for_load_state(state, timeout=request.timeout)
            return StatusResponse(status="ok", message=f"Load state '{state}' reached")
        elif request.mode == "selector":
            await page.wait_for_selector(request.value, state="visible", timeout=request.timeout)
            return StatusResponse(status="ok", message=f"Selector '{request.value}' visible")
        elif request.mode == "time":
            ms = int(request.value) if request.value else 1000
            await page.wait_for_timeout(ms)
            return StatusResponse(status="ok", message=f"Waited {ms}ms")
        else:
            raise HTTPException(status_code=400, detail=f"Unknown wait mode: {request.mode}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Wait failed: {str(e)}")


@app.post("/evaluate")
async def evaluate_js(request: EvaluateRequest, session_id: Optional[str] = None):
    """Evaluate JavaScript in the browser context."""
    page = get_page(session_id)
    try:
        result = await page.evaluate(request.script)
        return {"status": "ok", "result": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Evaluate failed: {str(e)}")


@app.get("/console")
def get_console(clear: bool = False, session_id: Optional[str] = None):
    """Get console messages from the browser."""
    session = get_session(session_id)
    messages = list(session.get("console_messages", []))
    if clear:
        session["console_messages"].clear()
    return {
        "status": "ok",
        "count": len(messages),
        "messages": messages
    }

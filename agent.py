"""
Computer Use Gym — Vision Agent
Takes screenshots, sends to Claude Sonnet via OpenAI-compatible API,
parses action responses, and executes them via Playwright.
"""
import asyncio
import base64
import json
import os
import re
import sys
import time
import httpx
from pathlib import Path

# ===== Configuration =====
API_BASE_URL = os.environ.get("LLM_API_URL", "http://localhost:3456/v1")
MODEL = os.environ.get("LLM_MODEL", "claude-sonnet-4-6")
SERVER_URL = os.environ.get("SERVER_URL", "http://localhost:8080")
MAX_STEPS = int(os.environ.get("MAX_STEPS", "20"))
VIEWPORT_W, VIEWPORT_H = 1024, 768

SYSTEM_PROMPT = """You are an AI agent operating a web-based Order Management admin panel.
You can ONLY interact with the page through these actions:

CLICK x y — Click at pixel coordinates (x, y)
TYPE text — Type text into the currently focused input field
KEY name — Press a keyboard key (Enter, Tab, Backspace, Escape)
SCROLL up/down — Scroll the page up or down
DONE — Task is complete

Rules:
1. Look at the screenshot carefully before each action.
2. To select a table row, CLICK on any cell in that row.
3. Radio buttons: CLICK directly on the radio button circle or its label text.
4. To fill an input: CLICK on it first, then use KEY Backspace multiple times to clear, then TYPE the new value.
5. Buttons are colored rectangles with white text — CLICK on the button text.
6. The status bar at the bottom shows success/error messages after each action.
7. Say DONE only when the task instruction is fully completed and verified via the status bar.
8. Output EXACTLY ONE action per turn. No explanations before or after.

Example turn:
CLICK 450 320
"""


async def run_episode(task_description: str, save_dir: str = None, headless: bool = True, server_url: str = None):
    """Run one episode: agent interacts with browser to complete a task.

    Returns dict with trace, steps, and pass/fail info.
    """
    from playwright.async_api import async_playwright

    url = server_url or SERVER_URL

    if save_dir:
        os.makedirs(save_dir, exist_ok=True)

    trace = []

    video_path = os.path.join(save_dir, "video") if save_dir and not headless else None

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        context_opts = {"viewport": {"width": VIEWPORT_W, "height": VIEWPORT_H}}
        if video_path:
            os.makedirs(video_path, exist_ok=True)
            context_opts["record_video_dir"] = video_path
            context_opts["record_video_size"] = {"width": VIEWPORT_W, "height": VIEWPORT_H}
        context = await browser.new_context(**context_opts)
        page = await context.new_page()
        await page.goto(url)
        await page.wait_for_timeout(1000)  # Let page load

        # Inject visible cursor overlay
        await _inject_cursor(page)

        messages = [{"role": "system", "content": SYSTEM_PROMPT}]

        for step in range(MAX_STEPS):
            # Take screenshot
            screenshot_bytes = await page.screenshot(type="png")
            screenshot_b64 = base64.b64encode(screenshot_bytes).decode()

            if save_dir:
                with open(os.path.join(save_dir, f"step_{step:02d}.png"), "wb") as f:
                    f.write(screenshot_bytes)

            # Build message with current screenshot
            if step == 0:
                text = f"TASK: {task_description}\n\nHere is the current screenshot. What is your first action?"
            else:
                text = "Here is the updated screenshot after your action. What is your next action?"

            user_content = [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{screenshot_b64}"}}
            ]
            messages.append({"role": "user", "content": user_content})

            # Strip images from older messages to keep payload small
            send_messages = _strip_old_images(messages)

            # Call Claude via proxy
            action_text = await call_llm(send_messages)
            messages.append({"role": "assistant", "content": action_text})

            # Parse and execute action
            action = parse_action(action_text)
            trace.append({"step": step, "action_raw": action_text, "action": action})

            if action["type"] == "DONE":
                break

            if action["type"] == "UNKNOWN":
                # Skip unknown actions, agent will see same screenshot and retry
                await page.wait_for_timeout(300)
                continue

            # Animate cursor to click target BEFORE clicking
            if action["type"] == "CLICK":
                await _move_cursor(page, action["x"], action["y"])

            try:
                await execute_action(page, action)
            except Exception as e:
                trace[-1]["error"] = str(e)

            await page.wait_for_timeout(800)  # Wait for UI update

        # Get final state
        final_state = None
        try:
            resp = httpx.get(f"{url}/api/state", timeout=5)
            final_state = resp.json()
        except Exception:
            pass

        # Final screenshot
        if save_dir:
            final_bytes = await page.screenshot(type="png")
            with open(os.path.join(save_dir, f"step_{step+1:02d}_final.png"), "wb") as f:
                f.write(final_bytes)

        # Close context to finalize video recording
        await context.close()
        await browser.close()

        # Report video path
        if video_path and os.path.exists(video_path):
            videos = [f for f in os.listdir(video_path) if f.endswith(".webm")]
            if videos:
                vpath = os.path.join(video_path, videos[0])
                print(f"Video saved: {vpath}")

    return {
        "task": task_description,
        "steps": len(trace),
        "trace": trace,
        "final_state": final_state,
        "done": any(t["action"]["type"] == "DONE" for t in trace),
    }


async def call_llm(messages: list, retries: int = 3) -> str:
    """Call Claude via OpenAI-compatible proxy with retry."""
    for attempt in range(retries):
        try:
            async with httpx.AsyncClient(timeout=180) as client:
                resp = await client.post(
                    f"{API_BASE_URL}/chat/completions",
                    json={
                        "model": MODEL,
                        "max_tokens": 256,
                        "messages": messages,
                    },
                    headers={"Authorization": "Bearer dummy"},
                )
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"].strip()
        except (httpx.ReadTimeout, httpx.ConnectError) as e:
            if attempt < retries - 1:
                await asyncio.sleep(2)
                continue
            raise


def _strip_old_images(messages: list) -> list:
    """Keep full conversation but strip images from all but the latest user message.
    This preserves context (text actions/responses) while keeping payload small.
    """
    import copy
    result = []
    for i, msg in enumerate(messages):
        if msg["role"] == "user" and isinstance(msg.get("content"), list):
            # Check if this is the last user message
            is_last_user = all(
                m["role"] != "user" for m in messages[i+1:]
            )
            if is_last_user:
                result.append(msg)  # Keep latest with image
            else:
                # Strip image, keep text only
                text_parts = [p for p in msg["content"] if p.get("type") == "text"]
                text = " ".join(p["text"] for p in text_parts) if text_parts else "[screenshot]"
                result.append({"role": "user", "content": text})
        else:
            result.append(msg)
    return result


def parse_action(text: str) -> dict:
    """Parse agent's action text into structured action."""
    text = text.strip()
    # Handle multi-line — take first action line
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue

        upper = line.upper()
        if upper.startswith("DONE"):
            return {"type": "DONE"}

        if upper.startswith("CLICK"):
            match = re.search(r"CLICK\s+(\d+)\s+(\d+)", line, re.IGNORECASE)
            if match:
                return {"type": "CLICK", "x": int(match.group(1)), "y": int(match.group(2))}

        if upper.startswith("TYPE"):
            text_val = line[4:].strip()
            # Remove quotes if present
            if (text_val.startswith('"') and text_val.endswith('"')) or \
               (text_val.startswith("'") and text_val.endswith("'")):
                text_val = text_val[1:-1]
            return {"type": "TYPE", "text": text_val}

        if upper.startswith("KEY"):
            key_name = line[3:].strip()
            return {"type": "KEY", "key": key_name}

        if upper.startswith("SCROLL"):
            direction = "down" if "down" in line.lower() else "up"
            return {"type": "SCROLL", "direction": direction}

    # Fallback: try to find action anywhere in text
    if "DONE" in text.upper():
        return {"type": "DONE"}

    return {"type": "UNKNOWN", "raw": text}


async def _inject_cursor(page):
    """Inject a visible cursor (arrow pointer SVG) into the page."""
    await page.evaluate("""() => {
        // Hide real cursor on page
        document.body.style.cursor = 'none';
        document.querySelectorAll('*').forEach(el => el.style.cursor = 'none');

        const cursor = document.createElement('div');
        cursor.id = '__agent_cursor__';
        cursor.innerHTML = `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
            <path d="M5 3L19 12L12 13L9 20L5 3Z" fill="white" stroke="black" stroke-width="1.5"/>
        </svg>`;
        cursor.style.cssText = `
            position: fixed; z-index: 999999; pointer-events: none;
            transition: left 0.35s ease-out, top 0.35s ease-out;
            left: -50px; top: -50px;
            filter: drop-shadow(1px 2px 2px rgba(0,0,0,0.4));
        `;
        document.body.appendChild(cursor);

        // Also override cursor for dynamically added elements
        new MutationObserver(() => {
            document.querySelectorAll('*').forEach(el => el.style.cursor = 'none');
        }).observe(document.body, {childList: true, subtree: true});
    }""")


async def _move_cursor(page, x, y):
    """Animate cursor arrow to target position with click ripple effect."""
    await page.evaluate(f"""() => {{
        const c = document.getElementById('__agent_cursor__');
        if (!c) return;
        c.style.left = '{x}px';
        c.style.top = '{y}px';

        // Click ripple effect
        const ripple = document.createElement('div');
        ripple.style.cssText = `
            position: fixed; z-index: 999998; pointer-events: none;
            left: {x}px; top: {y}px;
            width: 8px; height: 8px; border-radius: 50%;
            background: rgba(255, 80, 80, 0.6);
            transform: translate(-50%, -50%) scale(1);
            transition: transform 0.4s ease-out, opacity 0.4s ease-out;
        `;
        document.body.appendChild(ripple);
        requestAnimationFrame(() => {{
            ripple.style.transform = 'translate(-50%, -50%) scale(4)';
            ripple.style.opacity = '0';
        }});
        setTimeout(() => ripple.remove(), 500);
    }}""")
    await page.wait_for_timeout(500)  # Let animation complete


async def execute_action(page, action: dict):
    """Execute a parsed action on the Playwright page."""
    atype = action["type"]

    if atype == "CLICK":
        await page.mouse.click(action["x"], action["y"])

    elif atype == "TYPE":
        await page.keyboard.type(action["text"], delay=30)

    elif atype == "KEY":
        key = action["key"]
        # Handle compound keys like "ctrl+a", "Shift+Tab"
        key_map = {
            "enter": "Enter", "tab": "Tab", "backspace": "Backspace",
            "escape": "Escape", "delete": "Delete", "space": " ",
            "arrowup": "ArrowUp", "arrowdown": "ArrowDown",
            "arrowleft": "ArrowLeft", "arrowright": "ArrowRight",
            "ctrl": "Control", "control": "Control",
            "shift": "Shift", "alt": "Alt", "meta": "Meta",
        }
        if "+" in key:
            parts = [key_map.get(p.strip().lower(), p.strip()) for p in key.split("+")]
            combo = "+".join(parts)
            await page.keyboard.press(combo)
        else:
            mapped = key_map.get(key.lower(), key)
            await page.keyboard.press(mapped)

    elif atype == "SCROLL":
        delta = -300 if action["direction"] == "up" else 300
        await page.mouse.wheel(0, delta)


# ===== CLI =====
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python agent.py 'task description' [save_dir] [--headful]")
        sys.exit(1)

    task = sys.argv[1]
    save_dir = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("-") else None
    headless = "--headful" not in sys.argv

    result = asyncio.run(run_episode(task, save_dir=save_dir, headless=headless))
    print(f"\nSteps: {result['steps']}, Done: {result['done']}")
    for t in result["trace"]:
        print(f"  Step {t['step']}: {t['action_raw'][:60]}")

"""
penzu_export.py (Enhanced Edition)
----------------------------------
Resilient, pauseable, and crash-proof exporter for Penzu journals.

Key Enhancements:
- Auto-Browser Launch: Automatically opens Chrome with a dedicated, persistent
  profile so you don't need to manually configure debugging ports or kill your
  running Chrome tabs.
- CDP Support: Can also connect to an existing Chrome instance on port 9222 if preferred.
- Direct In-Page API Fetching: 10x faster and uses minimal RAM;
  falls back automatically to page navigation if necessary.
- Crash-Proof & Incremental: Every entry is instantly flushed to disk (posts.jsonl).
  Zero data loss even on power failure or crashes.
- Pause & Resume: Press Ctrl+C anytime to pause. Re-running the script
  automatically resumes from the exact entry where you left off.
- Timeout & Error Resilience: Retries network timeouts with exponential backoff;
  detects HTTP 429 rate limits and cools down automatically without quitting.
- Windows Sleep Prevention: Prevents Windows from going to sleep during the
  multi-hour export.
- Progress & ETA Tracking: Real-time progress percentage, entry counter, and ETA.
- Rich Data: Captures both plaintext and rich text (HTML) for perfect Google Docs formatting.

Usage:
    python penzu_export.py -j YOUR_JOURNAL_ID -p YOUR_POST_ID -t 500
"""

import argparse
import asyncio
import ctypes
import json
import os
import random
import signal
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from playwright.async_api import async_playwright

# ─── CONFIGURATION ────────────────────────────────────────────────────────────
# Set your journal info from penzu.com here (or pass via CLI arguments):
JOURNAL_ID = ""               # e.g. "1234567" (from penzu.com/journals/{JOURNAL_ID}/...)
MOST_RECENT_POST_ID = ""      # e.g. "89012345" (newest entry ID)
TARGET_TOTAL_ENTRIES = 0      # Optional: estimated total entries for progress & ETA (e.g. 500)

OUTPUT_FILE = "posts.json"          # Standard JSON export file
CHECKPOINT_FILE = "posts.jsonl"     # Append-only instant flush file
STATE_FILE = "export_state.json"    # Metadata & checkpoint state
CHROME_PROFILE_DIR = "chrome_session" # Dedicated Chrome profile for saving login session

# Penzu Rate Limiting Delay (seconds between requests).
# Penzu will return HTTP 429 if you go below 10 seconds.
MIN_DELAY_SECONDS = 10.0
MAX_EXTRA_DELAY_SECONDS = 3.0

# Network & Retry Settings
MAX_RETRIES = 5
RETRY_BASE_WAIT = 5.0
RATE_LIMIT_COOLDOWN = 60.0          # Seconds to wait if HTTP 429 is encountered
# ──────────────────────────────────────────────────────────────────────────────

stop_requested = False


def signal_handler(signum, frame):
    """Handle Ctrl+C / SIGINT cleanly."""
    global stop_requested
    if not stop_requested:
        stop_requested = True
        print("\n\n" + "=" * 65)
        print(">>> PAUSE REQUESTED! Finishing current entry and saving safely... <<<")
        print("=" * 65)
    else:
        print("\n>>> Forced exit requested. Terminating immediately. <<<")
        sys.exit(1)


signal.signal(signal.SIGINT, signal_handler)
if hasattr(signal, "SIGTERM"):
    signal.signal(signal.SIGTERM, signal_handler)


class WindowsSleepManager:
    """Prevents Windows from entering sleep or standby during long exports."""
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    ES_AWAYMODE_REQUIRED = 0x00000040

    def __enter__(self):
        if sys.platform == "win32":
            try:
                ctypes.windll.kernel32.SetThreadExecutionState(
                    self.ES_CONTINUOUS | self.ES_SYSTEM_REQUIRED | self.ES_AWAYMODE_REQUIRED
                )
                print("[Power] Windows sleep prevention active: system will remain awake while exporting.")
            except Exception:
                pass
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if sys.platform == "win32":
            try:
                ctypes.windll.kernel32.SetThreadExecutionState(self.ES_CONTINUOUS)
                print("[Power] Windows sleep settings restored.")
            except Exception:
                pass


async def cancellable_sleep(seconds: float):
    """Sleeps for the given duration, but wakes up immediately if Ctrl+C was pressed."""
    start = time.time()
    while time.time() - start < seconds:
        if stop_requested:
            break
        await asyncio.sleep(min(0.25, max(0.05, seconds - (time.time() - start))))


def is_port_listening(host: str = "127.0.0.1", port: int = 9222, timeout: float = 1.0) -> bool:
    """Checks if a local TCP port is listening."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex((host, port)) == 0


def get_ws_endpoint(cdp_url: str = "http://127.0.0.1:9222/json/version") -> str | None:
    """Connect to Chrome remote debugging endpoint if active."""
    try:
        req = urllib.request.Request(cdp_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))
        return data.get("webSocketDebuggerUrl")
    except Exception:
        return None


class StorageManager:
    """Manages incremental saving, checkpointing, and resume detection."""
    def __init__(self, output_file: str, checkpoint_file: str, state_file: str):
        self.output_path = Path(output_file)
        self.checkpoint_path = Path(checkpoint_file)
        self.state_path = Path(state_file)
        self.posts: list[dict] = []
        self.processed_ids: set[str] = set()

    def load_existing(self, target_journal_id: str) -> tuple[list[dict], set[str], str | None]:
        """
        Loads existing progress from posts.jsonl or posts.json.
        Returns: (posts_list, processed_ids_set, next_entry_id_to_fetch)
        """
        posts_by_id = {}
        ordered_ids = []

        # 1. Try loading from jsonl first (most complete and up-to-date)
        if self.checkpoint_path.exists():
            try:
                with open(self.checkpoint_path, "r", encoding="utf-8") as f:
                    for line_num, line in enumerate(f, 1):
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            item = json.loads(line)
                            item_id = str(item.get("id"))
                            if item_id not in posts_by_id:
                                ordered_ids.append(item_id)
                            posts_by_id[item_id] = item
                        except json.JSONDecodeError:
                            print(f"[Warning] Skipped corrupt line {line_num} in {self.checkpoint_path}")
            except Exception as e:
                print(f"[Warning] Could not read {self.checkpoint_path}: {e}")

        # 2. If jsonl didn't exist or was empty, check posts.json
        if not posts_by_id and self.output_path.exists():
            try:
                with open(self.output_path, "r", encoding="utf-8") as f:
                    items = json.load(f)
                    for item in items:
                        item_id = str(item.get("id"))
                        if item_id not in posts_by_id:
                            ordered_ids.append(item_id)
                        posts_by_id[item_id] = item
            except Exception as e:
                print(f"[Warning] Could not read {self.output_path}: {e}")

        self.posts = [posts_by_id[i] for i in ordered_ids]
        self.processed_ids = set(posts_by_id.keys())

        # Determine next ID to resume from
        next_id = None
        if self.posts:
            # Check the oldest saved post (last in timeline)
            last_saved = self.posts[-1]
            next_id = last_saved.get("next_id")

            # Fallback to state file if needed
            if not next_id and self.state_path.exists():
                try:
                    with open(self.state_path, "r", encoding="utf-8") as f:
                        state_data = json.load(f)
                        if str(state_data.get("journal_id")) == str(target_journal_id):
                            next_id = state_data.get("next_id_to_fetch")
                except Exception:
                    pass

        return self.posts, self.processed_ids, (str(next_id) if next_id else None)

    def save_entry(self, post: dict, target_total: int, journal_id: str):
        """Immediately flushes entry to jsonl and updates posts.json and state."""
        post_id = str(post["id"])
        if post_id not in self.processed_ids:
            self.posts.append(post)
            self.processed_ids.add(post_id)

        # 1. Append immediately to JSONL with hard flush
        with open(self.checkpoint_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(post, ensure_ascii=False) + "\n")
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass

        # 2. Write state file atomically
        state = {
            "journal_id": str(journal_id),
            "last_saved_id": post_id,
            "next_id_to_fetch": post.get("next_id"),
            "total_captured": len(self.posts),
            "target_total": target_total,
            "updated_at": datetime.now().isoformat(),
        }
        tmp_state = self.state_path.with_suffix(".tmp")
        with open(tmp_state, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        tmp_state.replace(self.state_path)

        # 3. Periodically flush posts.json (every 5 entries or when complete)
        if len(self.posts) % 5 == 0 or post.get("next_id") is None:
            self.flush_json()

    def flush_json(self):
        """Atomically saves all posts to posts.json."""
        tmp_output = self.output_path.with_suffix(".tmp")
        with open(tmp_output, "w", encoding="utf-8") as f:
            json.dump(self.posts, f, ensure_ascii=False, indent=2)
        tmp_output.replace(self.output_path)


async def fetch_entry_via_eval(page, journal_id: str, entry_id: str):
    """
    Direct in-page API fetch via JavaScript fetch().
    Avoids full page navigations, drastically reducing RAM and CPU usage.
    Returns: (data_dict, error_str, is_rate_limit)
    """
    script = """async (args) => {
        const [journalId, entryId] = args;
        const url = `https://penzu.com/api/journals/${journalId}/entries/${entryId}`;
        try {
            const res = await window.fetch(url, {
                method: 'GET',
                headers: {
                    'Accept': 'application/json, text/plain, */*',
                    'X-Requested-With': 'XMLHttpRequest'
                },
                credentials: 'include'
            });
            if (res.status === 429) {
                return { status: 429, error: 'HTTP 429 Rate Limit' };
            }
            if (!res.ok) {
                return { status: res.status, error: `HTTP ${res.status}: ${res.statusText}` };
            }
            const data = await res.json();
            return { status: 200, data: data };
        } catch (e) {
            return { status: -1, error: e.message || String(e) };
        }
    }"""
    try:
        result = await page.evaluate(script, [str(journal_id), str(entry_id)])
        status = result.get("status", -1)
        if status == 200:
            return result.get("data"), None, False
        elif status == 429:
            return None, "HTTP 429 Rate Limit", True
        else:
            return None, result.get("error", f"Status {status}"), False
    except Exception as e:
        return None, str(e), False


async def fetch_entry_via_navigation(page, journal_id: str, entry_id: str, timeout_sec: int = 30):
    """
    Fallback method: navigates the browser page to the entry URL and intercepts the API response.
    Uses expect_response to eliminate race conditions.
    """
    entries_prefix = f"https://penzu.com/api/journals/{journal_id}/entries/{entry_id}"
    page_url = f"https://penzu.com/journals/{journal_id}/{entry_id}"

    try:
        async with page.expect_response(
            lambda r: r.url.startswith(entries_prefix) and not r.url.endswith("/photos"),
            timeout=timeout_sec * 1000
        ) as response_info:
            await page.goto(page_url, timeout=timeout_sec * 1000, wait_until="domcontentloaded")

        response = await response_info.value
        if response.status == 429:
            return None, "HTTP 429 Rate Limit", True
        if response.status != 200:
            return None, f"HTTP {response.status}", False

        data = await response.json()
        return data, None, False
    except Exception as e:
        return None, str(e), False


async def fetch_with_retries(page, journal_id: str, entry_id: str, max_retries: int = MAX_RETRIES):
    """
    Tries in-page fetch first, falls back to navigation, and retries on errors or 429s.
    """
    for attempt in range(1, max_retries + 1):
        if stop_requested:
            return None, "Interrupted"

        # 1. Try in-page fetch
        data, err, is_rate_limit = await fetch_entry_via_eval(page, journal_id, entry_id)

        # Handle rate limiting
        if is_rate_limit:
            print(f"\n[RATE LIMIT] HTTP 429 received from Penzu. Cooling down for {RATE_LIMIT_COOLDOWN}s...")
            await cancellable_sleep(RATE_LIMIT_COOLDOWN)
            continue

        if data and isinstance(data, dict) and data.get("entry"):
            return data, None

        # 2. Try page navigation fallback if eval didn't yield entry
        print(f"  [Fallback] Direct fetch returned '{err}'. Navigating page...")
        data, err, is_rate_limit = await fetch_entry_via_navigation(page, journal_id, entry_id)

        if is_rate_limit:
            print(f"\n[RATE LIMIT] HTTP 429 received from Penzu. Cooling down for {RATE_LIMIT_COOLDOWN}s...")
            await cancellable_sleep(RATE_LIMIT_COOLDOWN)
            continue

        if data and isinstance(data, dict) and data.get("entry"):
            return data, None

        # Network or timeout retry
        if attempt < max_retries:
            wait_time = RETRY_BASE_WAIT * (2 ** (attempt - 1))
            print(f"  [Retry {attempt}/{max_retries}] Fetch failed ({err}). Retrying in {wait_time:.1f}s...")
            await cancellable_sleep(wait_time)
        else:
            return None, f"Failed after {max_retries} attempts ({err})"

    return None, "Max retries exceeded"


def format_eta(remaining_count: int, sec_per_entry: float) -> str:
    """Format remaining time into human readable string."""
    if remaining_count <= 0 or sec_per_entry <= 0:
        return "Complete"
    total_sec = int(remaining_count * sec_per_entry)
    hours, remainder = divmod(total_sec, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours > 0:
        return f"{hours}h {minutes}m"
    if minutes > 0:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


async def setup_browser(playwright_instance, force_cdp: bool = False):
    """
    Sets up browser connection:
    - If port 9222 is active (or force_cdp is set), attaches via CDP.
    - Otherwise, automatically launches Chrome with a dedicated, persistent session.
    """
    has_port_9222 = is_port_listening("127.0.0.1", 9222)

    if has_port_9222 or force_cdp:
        ws_url = get_ws_endpoint()
        if ws_url:
            print(f"[Browser] Connected to existing Chrome session on port 9222.")
            browser = await playwright_instance.chromium.connect_over_cdp(ws_url)
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else await context.new_page()
            return browser, context, page, True

    # Auto-Launch Mode: Launches Chrome with a dedicated user data profile
    profile_dir = Path(CHROME_PROFILE_DIR).resolve()
    profile_dir.mkdir(exist_ok=True)
    print(f"[Browser] Launching Chrome with dedicated profile in '{CHROME_PROFILE_DIR}/'...")

    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check"
    ]

    try:
        context = await playwright_instance.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel="chrome",
            headless=False,
            viewport={"width": 1280, "height": 800},
            args=launch_args
        )
    except Exception:
        # Fallback to default bundled chromium if Google Chrome channel is not found
        context = await playwright_instance.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1280, "height": 800},
            args=launch_args
        )

    page = context.pages[0] if context.pages else await context.new_page()
    return None, context, page, False


async def ensure_logged_in(page, journal_id: str, post_id: str):
    """Checks if the user is logged into Penzu; waits if login is required."""
    target_url = f"https://penzu.com/journals/{journal_id}/{post_id}"
    await page.goto(target_url, wait_until="domcontentloaded")
    await asyncio.sleep(2)

    current_url = page.url.lower()
    if "login" in current_url or "signin" in current_url:
        print("\n" + "=" * 65)
        print("ACTION REQUIRED:")
        print("Please log in to your Penzu account in the opened Chrome window.")
        print("Once you log in, the export will begin automatically!")
        print("=" * 65 + "\n")

        # Wait until the user finishes logging in
        while "login" in page.url.lower() or "signin" in page.url.lower():
            if stop_requested:
                return False
            await asyncio.sleep(1.5)

        print("\n[Auth] Login detected! Proceeding to journal...")
        await page.goto(target_url, wait_until="domcontentloaded")
        await asyncio.sleep(2)

    return True


async def export_journal(
    journal_id: str,
    most_recent_post_id: str,
    target_total: int,
    start_fresh: bool = False,
    force_cdp: bool = False
):
    storage = StorageManager(OUTPUT_FILE, CHECKPOINT_FILE, STATE_FILE)

    if start_fresh:
        print("[Notice] Starting fresh export as requested. Clearing old checkpoint files...")
        for p in [storage.output_path, storage.checkpoint_path, storage.state_path]:
            if p.exists():
                p.unlink()

    existing_posts, processed_ids, resume_next_id = storage.load_existing(journal_id)
    initial_count = len(existing_posts)

    if initial_count > 0:
        print("=" * 65)
        print(f"EXISTING PROGRESS DETECTED!")
        print(f"Journal ID:        {journal_id}")
        print(f"Already exported:  {initial_count} entries")
        if target_total:
            pct = (initial_count / target_total) * 100
            print(f"Progress:          {pct:.1f}% of {target_total} entries")
        if resume_next_id:
            print(f"Resuming from ID:  {resume_next_id}")
        else:
            print(f"Resuming from end of saved history.")
        print("=" * 65 + "\n")
    else:
        print("=" * 65)
        print(f"STARTING NEW EXPORT")
        print(f"Journal ID:        {journal_id}")
        print(f"Starting Post ID:  {most_recent_post_id}")
        if target_total:
            print(f"Target Total:      {target_total} entries")
        print("=" * 65 + "\n")

    with WindowsSleepManager():
        async with async_playwright() as p:
            browser, context, penzu_page, is_cdp = await setup_browser(p, force_cdp=force_cdp)

            # Ensure user is logged in
            is_authed = await ensure_logged_in(penzu_page, journal_id, most_recent_post_id)
            if not is_authed or stop_requested:
                print("Export stopped.")
                return

            # Determine where to start
            if resume_next_id and resume_next_id not in processed_ids:
                current_id = resume_next_id
            elif initial_count > 0 and existing_posts:
                last_saved_id = str(existing_posts[-1]["id"])
                print(f"Checking history for last saved entry {last_saved_id}...")
                data, err = await fetch_with_retries(penzu_page, journal_id, last_saved_id)
                if data:
                    history = data.get("previous", [])
                    found_next = None
                    for item in history:
                        c_id = str(item.get("entry", {}).get("id") or item.get("id", ""))
                        if c_id and c_id not in processed_ids:
                            found_next = c_id
                            break
                    if found_next:
                        current_id = found_next
                    else:
                        print("No older entries found. Export may already be complete!")
                        return
                else:
                    print(f"Could not inspect history: {err}. Starting from config.")
                    current_id = most_recent_post_id
            else:
                current_id = most_recent_post_id

            session_start_time = time.time()
            entries_fetched_this_session = 0

            # Main export loop
            while current_id and not stop_requested:
                if current_id in processed_ids:
                    print(f"[Skip] Entry {current_id} already captured.")
                    break

                # Fetch entry data
                body, err = await fetch_with_retries(penzu_page, journal_id, current_id)
                if stop_requested:
                    break

                if not body:
                    print(f"\n[Error] Unable to fetch entry {current_id}: {err}")
                    print("Progress saved. You can rerun the script anytime to resume.")
                    break

                entry = body.get("entry")
                history = body.get("previous", [])

                if not entry:
                    print(f"\n[Warning] No entry field in response for {current_id}. Stopping.")
                    break

                post_id = str(entry.get("id"))
                created_at = entry.get("created_at") or ""
                date_display = created_at[:10] if created_at else "No Date"
                title_display = (entry.get("title") or "Untitled").strip()
                if len(title_display) > 30:
                    title_display = title_display[:27] + "..."

                # Find candidate for next entry
                next_id = None
                for item in history:
                    candidate = item.get("entry", {}) if isinstance(item, dict) else {}
                    candidate_id = str(candidate.get("id") or (item.get("id") if isinstance(item, dict) else "") or "")
                    if candidate_id and candidate_id not in processed_ids and candidate_id != post_id:
                        next_id = candidate_id
                        break

                # Structure entry record (captures both plaintext and richtext for Google Docs!)
                post = {
                    "id": post_id,
                    "created_at": created_at,
                    "updated_at": entry.get("updated_at"),
                    "title": entry.get("title") or "Untitled",
                    "plaintext": entry.get("plaintext_body") or "",
                    "richtext": entry.get("richtext_body") or entry.get("body") or "",
                    "tags": [t["name"] if isinstance(t, dict) and "name" in t else str(t) for t in entry.get("tags", [])],
                    "next_id": next_id,
                }

                # Save immediately
                storage.save_entry(post, target_total, journal_id)
                entries_fetched_this_session += 1

                # Calculate progress and ETA
                total_captured = len(storage.posts)
                elapsed = time.time() - session_start_time
                sec_per_entry = elapsed / entries_fetched_this_session if entries_fetched_this_session > 0 else 0

                if target_total and target_total > 0:
                    pct = (total_captured / target_total) * 100
                    remaining = target_total - total_captured
                    eta_str = format_eta(remaining, sec_per_entry)
                    status_line = f"[{total_captured}/{target_total} | {pct:5.1f}%] ETA: {eta_str:>7} | {date_display} | {title_display}"
                else:
                    status_line = f"[{total_captured}] {date_display} | {title_display}"

                print(status_line)

                # Check if we reached the end of the journal
                if not next_id:
                    print("\n" + "=" * 65)
                    print("Reached the very first entry of the journal! Export complete.")
                    print("=" * 65)
                    break

                current_id = next_id

                # Rate limiting wait with polite random jitter
                delay = MIN_DELAY_SECONDS + random.uniform(0, MAX_EXTRA_DELAY_SECONDS)
                await cancellable_sleep(delay)

            # Finalize posts.json
            storage.flush_json()

            if is_cdp and browser:
                await browser.close()
            elif context:
                await context.close()

    print("\n" + "=" * 65)
    if stop_requested:
        print("EXPORT PAUSED CLEANLY.")
        print(f"Total entries safely saved to date: {len(storage.posts)}")
        print("To resume right where you left off, simply run:")
        print("    python penzu_export.py")
    else:
        print(f"EXPORT FINISHED!")
        print(f"Total entries saved: {len(storage.posts)} in '{OUTPUT_FILE}' and '{CHECKPOINT_FILE}'")
        print("\nNext step: Convert to Google Docs format using:")
        print("    python penzu_to_gdocs.py")
    print("=" * 65 + "\n")


def parse_args():
    parser = argparse.ArgumentParser(description="Penzu Journal Exporter (Enhanced)")
    parser.add_argument("-j", "--journal-id", default=JOURNAL_ID, help="Penzu Journal ID")
    parser.add_argument("-p", "--post-id", default=MOST_RECENT_POST_ID, help="Most recent post ID")
    parser.add_argument("-t", "--total", type=int, default=TARGET_TOTAL_ENTRIES, help="Target total entries (for ETA)")
    parser.add_argument("--fresh", action="store_true", help="Start fresh, clearing existing checkpoint files")
    parser.add_argument("--cdp", action="store_true", help="Force connecting via Chrome remote debugging port (9222)")
    return parser.parse_args()


def main():
    args = parse_args()
    journal_id = str(args.journal_id).strip()
    post_id = str(args.post_id).strip()
    total = args.total

    # Prompt user if configuration values are not set
    if not journal_id or journal_id == "your_journal_id":
        print("\n--- Penzu Exporter Configuration ---")
        journal_id = input("Enter your Penzu Journal ID (from penzu.com/journals/{ID}/...): ").strip()
    if not post_id or post_id == "your_most_recent_post_id":
        post_id = input("Enter your Most Recent Post ID (from penzu.com/journals/.../{ID}): ").strip()

    if not journal_id or not post_id:
        print("Error: Both JOURNAL_ID and MOST_RECENT_POST_ID are required to start.")
        sys.exit(1)

    asyncio.run(export_journal(journal_id, post_id, total, start_fresh=args.fresh, force_cdp=args.cdp))


if __name__ == "__main__":
    main()

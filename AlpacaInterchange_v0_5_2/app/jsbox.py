"""Supervisor for the script sandbox.

One long-lived child process runs every card script; this module owns it. The
child is cheap to talk to and expensive to start, so it is kept alive between
turns and only replaced when it stops answering - which is exactly what a
script with an endless loop looks like from out here.

Nothing in this module trusts the child. A job that does not come back inside
its deadline gets the process killed and the turn continues without that
script, rather than the application hanging on a card someone downloaded.
"""

import json
import queue
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# A script is meant to append a line or two to the personality. Anything still
# running after this is looping, not thinking.
TIMEOUT_SECONDS = 3.0

# Scripts are not trusted with unbounded output either: a script that appends
# in a loop could otherwise push the whole conversation out of context.
MAX_ADDITION_CHARS = 8000

_lock = threading.Lock()
_process: subprocess.Popen | None = None
_replies: "queue.Queue[str]" = queue.Queue()
_available: bool | None = None


def available() -> bool:
    """Whether a JavaScript engine is installed at all.

    Lore works without one. Scripts do not, and the interface says so plainly
    rather than silently doing nothing.
    """
    global _available
    if _available is None:
        try:
            import dukpy  # noqa: F401
            _available = True
        except Exception:
            _available = False
    return _available


def _pump(stream, sink: "queue.Queue[str]") -> None:
    """Carry the child's replies onto a queue the caller can wait on."""
    try:
        for line in stream:
            sink.put(line)
    except Exception:
        pass
    finally:
        sink.put("")


def _start() -> subprocess.Popen | None:
    global _process, _replies

    flags = 0
    if sys.platform == "win32":
        # Without this the child opens its own console window every time the
        # supervisor restarts it, which would flash over the user's screen.
        flags = subprocess.CREATE_NO_WINDOW

    try:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "app.jsworker"],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            creationflags=flags,
        )
    except Exception:
        return None

    _replies = queue.Queue()
    threading.Thread(target=_pump, args=(process.stdout, _replies),
                     daemon=True).start()
    _process = process
    return process


def _stop() -> None:
    global _process
    if _process is None:
        return
    try:
        _process.kill()
        _process.wait(timeout=2)
    except Exception:
        pass
    _process = None


def shutdown() -> None:
    """Drop the sandbox. Called when the application is closing."""
    with _lock:
        _stop()


def evaluate(source: str, context: dict,
             timeout: float = TIMEOUT_SECONDS) -> dict:
    """Run one script and return what it left in personality and scenario.

    Always returns a dictionary. A script that fails, hangs or was never
    runnable reports the reason in `error` and the character is generated
    without it - a broken script must never cost you a reply.
    """
    if not available():
        return {"ok": False, "error": "No JavaScript engine installed.",
                "logs": []}

    job = json.dumps({"source": source, "context": context},
                     ensure_ascii=False)

    with _lock:
        process = _process
        if process is None or process.poll() is not None:
            process = _start()
        if process is None:
            return {"ok": False, "error": "Could not start the script sandbox.",
                    "logs": []}

        # Anything left over from a previous job that timed out and then
        # answered anyway would otherwise be read as this job's reply.
        while not _replies.empty():
            try:
                _replies.get_nowait()
            except queue.Empty:
                break

        try:
            process.stdin.write(job + "\n")
            process.stdin.flush()
        except Exception as exc:
            _stop()
            return {"ok": False, "error": f"Script sandbox went away: {exc}",
                    "logs": []}

        try:
            line = _replies.get(timeout=timeout)
        except queue.Empty:
            _stop()
            return {
                "ok": False,
                "error": (f"The script ran for more than {timeout:g} seconds "
                          f"and was stopped. Check it for an endless loop."),
                "logs": [],
            }

        if not line:
            _stop()
            return {"ok": False, "error": "The script sandbox stopped.",
                    "logs": []}

    try:
        return json.loads(line)
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"Unreadable sandbox reply: {exc}",
                "logs": []}


def addition(before: str, after: str) -> tuple[str, bool]:
    """What a script added, and whether it replaced rather than appended.

    JanitorAI scripts are documented as only ever adding to these two fields,
    and every one in the wild does so with `+=`. Taking the difference lets the
    addition be injected on its own, which is what keeps the cached prefix of
    the prompt intact from one turn to the next. A script that overwrites the
    field instead is honoured, and flagged, so its author can see what it did.
    """
    before = before or ""
    after = after or ""
    if after == before:
        return "", False
    if after.startswith(before):
        return after[len(before):].strip()[:MAX_ADDITION_CHARS], False
    return after.strip()[:MAX_ADDITION_CHARS], True

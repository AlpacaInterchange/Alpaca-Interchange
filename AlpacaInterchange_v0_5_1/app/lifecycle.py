"""Client tracking and shutdown.

The application exists to serve one browser tab. When that tab closes there is
nothing left to serve, so the process ends rather than sitting in the
background holding a port and a loaded model.

Knowing the tab has gone is the interesting part. Polling cannot do it: a
browser throttles timers in a hidden tab to roughly once a minute, so a
heartbeat and a short timeout would shut the application down every time the
window was minimised. Instead the page holds one connection open for its
lifetime. Network connections are not throttled, so a hidden tab stays
connected - and closing the tab drops the connection at once, which is the
signal.

Two guards stop the obvious accidents: nothing shuts down while a reply is
being generated, and nothing shuts down before a browser has ever connected,
which would otherwise turn a slow browser launch into a failed one.
"""

import asyncio
import contextlib
import os

from . import console

# How long to wait after the last connection goes away. A refresh reconnects
# within a couple of hundred milliseconds, so this only has to outlast that.
GRACE_SECONDS = 5.0

# Set by run.py so a shutdown can be asked for politely.
server = None

_clients: set[int] = set()
_next_token = 0
_generating = 0
_ever_connected = False
_watchdog: asyncio.Task | None = None


def connect() -> int:
    """Register a page. Returns a token to hand back on disconnect."""
    global _next_token, _ever_connected, _watchdog
    _next_token += 1
    _clients.add(_next_token)
    _ever_connected = True
    # A tab arriving cancels any pending shutdown - this is what makes a
    # refresh safe.
    if _watchdog and not _watchdog.done():
        _watchdog.cancel()
        _watchdog = None
    return _next_token


def disconnect(token: int) -> None:
    global _watchdog
    _clients.discard(token)
    if _clients:
        return
    if _watchdog and not _watchdog.done():
        return
    _watchdog = asyncio.create_task(_wait_then_quit())


def client_count() -> int:
    return len(_clients)


@contextlib.contextmanager
def generating():
    """Mark a generation in flight so a disconnect cannot cut it short."""
    global _generating
    _generating += 1
    try:
        yield
    finally:
        _generating -= 1


async def _wait_then_quit() -> None:
    try:
        await asyncio.sleep(GRACE_SECONDS)
        # A reply still streaming outlives the tab that asked for it: it is
        # written to the transcript when it finishes, and throwing it away
        # would lose work the model has already done.
        while _generating > 0:
            await asyncio.sleep(1.0)
            if _clients:
                return
        if _clients or not _ever_connected:
            return
        shutdown()
    except asyncio.CancelledError:
        pass


def shutdown(reason: str = "the browser tab was closed") -> None:
    """Stop the server.

    The write-ahead log is folded back into the database first. Without that
    the newest messages are left sitting in alpaca.db-wal, and anyone copying
    alpaca.db on its own for a backup would quietly get a file missing their
    last few exchanges.
    """
    try:
        from . import db

        conn = db.connect()
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
    except Exception:
        pass

    print(f"\n  Shutting down - {reason}.")

    if server is not None:
        server.should_exit = True
        return
    # No handle on the server: leave the hard way rather than hang.
    os._exit(0)


def fatal(message: str) -> None:
    """Bring the console back before dying, so the reason is readable."""
    console.show()
    print(f"\n  {message}\n")

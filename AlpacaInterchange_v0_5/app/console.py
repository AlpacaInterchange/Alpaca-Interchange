"""Show and hide the launcher's console window.

The window is hidden rather than never created. A process started with
pythonw.exe has no console at all, which means no log to look at when
something goes wrong and no way to bring one back. Hiding leaves the window
intact underneath - everything printed while it was hidden is still there when
it is shown again.

Windows only. Everywhere else these are no-ops that report False, and the
setting simply has no effect.
"""

import sys

SW_HIDE = 0
SW_SHOW = 5

_visible = True


def available() -> bool:
    """True when this process owns a console window that can be toggled."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.kernel32.GetConsoleWindow())
    except Exception:
        return False


def set_visible(visible: bool) -> bool:
    """Show or hide the console. Returns True if the call did something."""
    global _visible
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        handle = ctypes.windll.kernel32.GetConsoleWindow()
        if not handle:
            return False
        ctypes.windll.user32.ShowWindow(handle, SW_SHOW if visible else SW_HIDE)
        _visible = visible
        return True
    except Exception:
        # Never let a cosmetic call take the application down with it.
        return False


def is_visible() -> bool:
    return _visible


def show() -> bool:
    return set_visible(True)


def hide() -> bool:
    return set_visible(False)

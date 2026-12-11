"""Launcher.

Starting the server is not quite as simple as calling uvicorn, because the
interesting failure is a port that is already taken. Left unhandled, uvicorn
runs the application's startup work, fails to bind, and exits - while the
browser opens onto whatever stale process is holding the port. Everything then
looks broken in confusing ways: old interface, missing cards, wrong icon.

So the port is checked first, the browser is opened only once the server is
actually listening, and a conflict is explained rather than dumped as an
errno.
"""

import socket
import sys
import threading
import time
import webbrowser

import httpx
import uvicorn

from . import branding, config, console, lifecycle

MAX_PORT_ATTEMPTS = 20


def port_is_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
            return True
        except OSError:
            return False


def identify_occupant(host: str, port: int) -> str:
    """Work out what is holding the port: this application, or something else."""
    try:
        response = httpx.get(f"http://{host}:{port}/api/ping", timeout=2.0)
        if (response.status_code == 200
                and response.json().get("app") == branding.APP_NAME):
            return "self"
    except Exception:
        pass
    # Versions before 0.5.1 have no /api/ping. Their /api/health also asks the
    # model server, so it is given longer to answer.
    try:
        response = httpx.get(f"http://{host}:{port}/api/health", timeout=8.0)
        if response.status_code == 200 and "settings" in response.json():
            return "self"
    except Exception:
        pass
    return "other"


def find_free_port(host: str, start: int) -> int | None:
    for port in range(start + 1, start + 1 + MAX_PORT_ATTEMPTS):
        if port_is_free(host, port):
            return port
    return None


def open_when_ready(url: str, timeout: float = 30.0) -> None:
    """Open the browser only after the server answers, never before.

    Waits on /api/ping, which answers as soon as the application is up. It
    used to wait on /api/health, which also looks for the model servers; once
    that took longer than the one second allowed here, the browser never
    opened, and the console - which hides when a browser connects - stayed.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            response = httpx.get(f"{url}/api/ping", timeout=2.0)
            if response.status_code == 200:
                webbrowser.open(url)
                return
        except Exception:
            pass
        time.sleep(0.3)
    print(f"  The server did not answer within {timeout:.0f} seconds.")
    print(f"  Open {url} in your browser yourself.")


def main() -> int:
    values = config.load()
    host = values.get("host", "127.0.0.1")
    port = int(values.get("port", 8787))

    if not port_is_free(host, port):
        occupant = identify_occupant(host, port)

        if occupant == "self":
            print()
            print(f"  {branding.APP_NAME} is already running on port {port}.")
            print("  Opening the window that is already open.")
            print()
            print("  If you meant to restart it, close the other console")
            print("  window first, then run this again.")
            print()
            webbrowser.open(f"http://{host}:{port}")
            return 0

        fallback = find_free_port(host, port)
        if fallback is None:
            print()
            print(f"  Port {port} is in use by another program, and no nearby")
            print("  port is free either. Change \"port\" in config.json.")
            print()
            return 1

        print()
        print(f"  Port {port} is in use by another program.")
        print(f"  Starting on port {fallback} instead.")
        print(f"  To make that permanent, set \"port\" to {fallback} in config.json.")
        print()
        port = fallback

    url = f"http://{host}:{port}"
    threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()

    print(f"  {branding.APP_NAME} v{branding.VERSION} - {url}")
    print("  Closing the browser tab stops it. This window will hide itself")
    print("  once the browser has connected and the model server has answered.")
    print()

    # Built rather than uvicorn.run() so the application can ask for its own
    # shutdown when the browser tab closes. Without a handle on the server
    # the only way out is os._exit, which skips the shutdown work.
    #
    # Named server_config, not config: binding the name `config` anywhere in
    # this function makes it local for the whole of it, and config.load() on
    # the first line then reads a variable that does not exist yet.
    server_config = uvicorn.Config("app.main:app", host=host, port=port,
                                   log_level="info")
    server = uvicorn.Server(server_config)
    lifecycle.server = server

    try:
        server.run()
    except Exception as exc:
        # A failure after the window has hidden itself would otherwise vanish
        # with it, so the console comes back to carry the reason.
        lifecycle.fatal(f"Stopped: {exc}")
        return 1

    # A normal exit is the browser tab closing. Nothing to read and nothing to
    # acknowledge, so the window is left hidden and the process simply ends.
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""
740 Misfits Race Manager — Desktop Launcher
Starts the Flask server in a background thread, waits until it's ready,
then opens the browser automatically. Works both in dev and as a
PyInstaller-packaged .exe.
"""

import os
import sys
import time
import socket
import threading
import webbrowser

# ── Path resolution ───────────────────────────────────────────────────────────
# When running as a PyInstaller bundle, temporary extracted files live in
# sys._MEIPASS. When running normally, use the script's own directory.

def resource_path(relative: str) -> str:
    """Absolute path to a bundled resource (templates, etc.)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)

def data_path(relative: str) -> str:
    """
    Absolute path for read/write data (the SQLite database).
    Always sits next to the .exe / script so data persists between runs.
    """
    if getattr(sys, "frozen", False):
        # Running as .exe — put data next to the executable
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, relative)


# ── Patch Flask app before importing it ──────────────────────────────────────
# Point Flask at the bundled templates folder and the persistent DB location.

os.environ["RACE_TEMPLATE_FOLDER"] = resource_path("templates")
os.environ["RACE_DATABASE"]        = data_path("rc.sqlite")


# ── Import the app (after env vars are set) ───────────────────────────────────
# app.py reads these env vars if present (see the patched version).

from app import app   # noqa: E402  (import after sys.path setup)


def find_open_port(start_port: int, max_retries: int = 100) -> int:
    """Find an available port starting from start_port."""
    for port in range(start_port, start_port + max_retries):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("0.0.0.0", port))
                return port
        except OSError:
            continue
    raise RuntimeError(f"Could not find an open port after {max_retries} attempts.")


def get_lan_ip() -> str:
    """Return the machine's LAN IP address (e.g. 192.168.x.x)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


BIND_HOST    = "0.0.0.0"   # listen on all interfaces (LAN + localhost)
CONNECT_HOST = "127.0.0.1" # used for health-check and local browser URL
try:
    PORT = find_open_port(5000)
except RuntimeError as e:
    print(f"Error: {e}")
    sys.exit(1)

URL  = f"http://{CONNECT_HOST}:{PORT}"


# ── Wait for server to be accepting connections ───────────────────────────────

def wait_for_server(timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((CONNECT_HOST, PORT), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


# ── Flask thread ──────────────────────────────────────────────────────────────

def run_flask():
    # use_reloader=False is required when running in a thread
    app.run(host=BIND_HOST, port=PORT, debug=False, use_reloader=False)


# ── Main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()

    if wait_for_server():
        lan_ip  = get_lan_ip()
        lan_url = f"http://{lan_ip}:{PORT}"
        print(f"\n{'='*52}")
        print(f"  740 Misfits Race Manager")
        print(f"  Local:   {URL}")
        print(f"  Network: {lan_url}  ← open on any phone/tablet")
        print(f"{'='*52}\n")
        webbrowser.open(URL)
    else:
        print(f"Server didn't start in time. Try opening {URL} manually.")

    # Keep the main thread alive (the daemon Flask thread needs it)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass

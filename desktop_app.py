"""VOX Studio — Native Windows desktop app wrapper (pywebview + Edge WebView2).
Manages openai-edge-tts (port 5050) and RPGM TTS Router (port 5055) automatically,
with zero console windows and a dark monochrome title bar."""

import ctypes
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import webview

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import router  # noqa: E402

EDGE_PORT = 5050
ROUTER_PORT = 5055


def is_port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.35)
        return s.connect_ex(("127.0.0.1", port)) == 0


def start_edge_backend() -> subprocess.Popen | None:
    if is_port_open(EDGE_PORT):
        return None
    py = BASE_DIR / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = Path(sys.executable)
    creation_flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    proc = subprocess.Popen(
        [str(py), "server.py"],
        cwd=str(BASE_DIR / "openai-edge-tts" / "app"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creation_flags,
    )
    return proc


def start_router_in_thread() -> None:
    if is_port_open(ROUTER_PORT):
        return
    if router.config.get("settings", {}).get("tts_engine", "silero") == "silero":
        router.silero_engine.warmup_async()
    threading.Thread(target=router.watcher_loop, daemon=True).start()
    threading.Thread(target=router.clipboard_watcher_loop, daemon=True).start()
    router.start_wolf_memory_watcher()
    threading.Thread(target=router.prefetch_worker_loop, daemon=True).start()

    def _serve():
        router.app.run(
            host="127.0.0.1",
            port=ROUTER_PORT,
            threaded=True,
            use_reloader=False,
        )

    t = threading.Thread(target=_serve, daemon=True)
    t.start()


def apply_dark_titlebar(window_title: str) -> None:
    """Enable Windows 10/11 immersive dark title bar on our desktop window."""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        for _ in range(30):
            hwnd = user32.FindWindowW(None, window_title)
            if hwnd:
                val = ctypes.c_int(1)
                # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (Win11 / Win10 20H1+), 19 = older Win10
                dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
                dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
                break
            time.sleep(0.15)
    except Exception:
        pass


class DesktopApi:
    def __init__(self):
        self._window = None

    def bind(self, window):
        self._window = window

    def pick_game_folder(self) -> str | None:
        if not self._window:
            return None
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if res and len(res) > 0:
            return str(res[0])
        return None


def main() -> None:
    # Allow WebView2 to play local TTS audio (WOLF RPG / Clipboard mode) without requiring an initial click
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--autoplay-policy=no-user-gesture-required")
    edge_proc = start_edge_backend()
    start_router_in_thread()

    # Wait briefly for router to bind
    for _ in range(40):
        if is_port_open(ROUTER_PORT):
            break
        time.sleep(0.1)

    title = "VOX Studio — Game TTS"
    api = DesktopApi()
    window = webview.create_window(
        title=title,
        url=f"http://127.0.0.1:{ROUTER_PORT}/",
        width=1140,
        height=760,
        min_size=(860, 600),
        background_color="#09090b",
        js_api=api,
    )
    api.bind(window)

    def on_shown():
        threading.Thread(target=apply_dark_titlebar, args=(title,), daemon=True).start()

    window.events.shown += on_shown

    try:
        webview.start(gui="edgechromium")
    finally:
        if edge_proc and edge_proc.poll() is None:
            try:
                edge_proc.terminate()
                edge_proc.wait(timeout=3)
            except Exception:
                edge_proc.kill()


if __name__ == "__main__":
    main()

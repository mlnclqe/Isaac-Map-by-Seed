"""``python -m IMbS.app``: start the desktop app.

The window is a web page (app/web) in the system's WebView2, shown by pywebview; the page talks to the controller
through a local server (app/server.py). Started without a console window (pythonw), so a crash is written to
``output/crash.log`` and shown in a message box instead of disappearing.
"""

from __future__ import annotations

import os
import traceback

WINDOW_SIZE = (1360, 1000)
SCREEN_MARGIN = 90  # px left free below and above the window on a small screen (taskbar, title bar)
MIN_SIZE = (1100, 700)


def run() -> None:
    import webview

    from .controller import MapController
    from .server import AppServer
    from .theme import TITLE
    from ..paths import FROZEN

    if FROZEN:
        from assets import install_bundled_wiki_icons

        install_bundled_wiki_icons()

    window: list = []

    def pick_file(title: str, types: tuple[str, ...]) -> str | None:
        picked = window[0].create_file_dialog(webview.FileDialog.OPEN, file_types=types)
        return picked[0] if picked else None

    def pick_folder(title: str) -> str | None:
        picked = window[0].create_file_dialog(webview.FileDialog.FOLDER)
        return picked[0] if picked else None

    server = AppServer(MapController(pick_file=pick_file, pick_folder=pick_folder))
    server.start()
    width, height = WINDOW_SIZE
    try:  # as tall as the screen allows (the floor card fits without scrolling), minus the taskbar
        screen = webview.screens[0]
        width, height = min(width, screen.width - 40), min(height, screen.height - SCREEN_MARGIN)
    except (IndexError, AttributeError):
        pass
    window.append(webview.create_window(TITLE, server.url, width=width, height=height,
                                        min_size=MIN_SIZE, background_color="#0c0c0e"))
    try:
        webview.start()
    finally:
        server.stop()


def main() -> int:
    os.environ.setdefault("ISAAC_MAP_GENERATION_PROFILE", "RATE_5_3")  # a progressed save, like in-game checks
    from .theme import OUTPUT_DIR, TITLE

    try:
        run()
        return 0
    except Exception:
        details = traceback.format_exc()
        try:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            (OUTPUT_DIR / "crash.log").write_text(details, encoding="utf-8")
        except OSError:
            pass
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None, f"The app stopped because of an error.\nDetails: {OUTPUT_DIR / 'crash.log'}\n\n{details[-1500:]}",
                TITLE, 0x10)
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

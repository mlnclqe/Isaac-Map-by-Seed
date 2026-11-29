"""The local web server between the app window (a web page, app/web) and the controller.

It listens on 127.0.0.1 only. Calls (POST /api/<name>) must carry the token the page got with index.html, so no other
web page open on the computer can drive the app. ``python -m IMbS.app.server`` serves it without a window, to open in
a browser while working on the page.
"""

from __future__ import annotations

import hmac
import json
import mimetypes
import secrets
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from ..render.sprites import ASSETS
from .controller import ICON_DIR, MapController

WEB_DIR = Path(__file__).with_name("web")
# Page calls: name -> (method, the argument names it takes from the JSON body).
API = {
    "state": ("state", ()), "constants": ("constants", ()), "startup": ("startup", ()),
    "set_mode": ("set_mode", ("mode",)), "set_seed": ("set_seed", ("seed",)),
    "set_difficulty": ("set_difficulty", ("difficulty",)), "set_floor": ("set_floor", ("label",)),
    "setup": ("setup", ("next_floor",)), "accept_setup": ("accept_setup", ("answer",)),
    "auto_start": ("auto_start", ()), "auto_next": ("auto_next", ()), "new_run": ("new_run", ()),
    "show_floor": ("show_floor", ("key",)), "room": ("room", ("index",)), "reroll_floor": ("reroll_floor", ("step",)),
    "export_json": ("export_json", ()), "export_png": ("export_png", ()),
    "open_output_folder": ("open_output_folder", ()),
    "prepare_game": ("prepare_game", ()), "pick_game": ("pick_game", ()), "auto_game": ("auto_game", ()),
    "pick_saves": ("pick_saves", ("force_path",)), "auto_saves": ("auto_saves", ()),
    "settings_info": ("settings_info", ()),
    "set_show_version_warning": ("set_show_version_warning", ("enabled",)),
    "set_language": ("set_language", ("language",)),
}
# URL prefix -> folder of files served as they are.
STATIC = {"/web/": WEB_DIR, "/assets/": ASSETS, "/icons/": ICON_DIR}


class AppServer:
    def __init__(self, controller: MapController, port: int = 0) -> None:
        self.controller = controller
        self.token = secrets.token_urlsafe(24)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self.httpd.daemon_threads = True

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}/"

    def start(self) -> None:
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()  # free the port: the window may be opened again in the same process

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            # Left on HTTP/1.0 with the default socket options on purpose: measured on loopback, keep-alive plus
            # TCP_NODELAY saved nothing here (0.9 ms per request either way), and the page's slow start had another
            # cause entirely -- the room files being parsed in the background while it loaded (see
            # ``MapController._start_warm_up``).
            def log_message(self, *_args) -> None:  # quiet: no console under pythonw
                pass

            def _send(self, status: int, body: bytes, content_type: str, cache: bool = False) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                url = urlparse(self.path)
                if url.path in ("/", "/index.html"):
                    page = (WEB_DIR / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", server.token)
                    self._send(HTTPStatus.OK, page.encode("utf-8"), "text/html; charset=utf-8")
                    return
                if url.path == "/room.png":
                    query = parse_qs(url.query)
                    try:
                        index = int(query["index"][0])
                        view = int(query["view"][0]) if query.get("view", [""])[0] not in ("", "null") else None
                        tile = query.get("tile", ["0"])[0] == "1"  # the small copy the map is built out of
                    except (KeyError, ValueError):
                        self._send(HTTPStatus.BAD_REQUEST, b"", "text/plain")
                        return
                    try:
                        data = server.controller.room_image(index, view, tile)
                    except Exception as error:  # a room that cannot be drawn: the page says so
                        self._send(HTTPStatus.INTERNAL_SERVER_ERROR, str(error).encode("utf-8"), "text/plain; charset=utf-8")
                        return
                    if data is None:
                        self._send(HTTPStatus.NOT_FOUND, b"", "text/plain")
                    else:
                        self._send(HTTPStatus.OK, data, "image/png")
                    return
                for prefix, folder in STATIC.items():
                    if url.path.startswith(prefix):
                        self._file(folder, unquote(url.path[len(prefix):]))
                        return
                self._send(HTTPStatus.NOT_FOUND, b"", "text/plain")

            def _file(self, folder: Path, relative: str) -> None:
                root = folder.resolve()
                path = (root / relative).resolve()
                if root not in path.parents or not path.is_file():
                    self._send(HTTPStatus.NOT_FOUND, b"", "text/plain")
                    return
                content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
                if path.suffix == ".js":
                    content_type = "text/javascript"
                self._send(HTTPStatus.OK, path.read_bytes(), content_type, cache=path.suffix in (".png", ".woff2"))

            def do_POST(self) -> None:
                url = urlparse(self.path)
                name = url.path.removeprefix("/api/")
                token = self.headers.get("X-Token") or ""
                if not hmac.compare_digest(token, server.token) or name not in API:
                    self._send(HTTPStatus.FORBIDDEN, b"", "text/plain")
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                    method, arguments = API[name]
                    result = getattr(server.controller, method)(*(body.get(argument) for argument in arguments))
                    payload, status = json.dumps(result, ensure_ascii=False), HTTPStatus.OK
                except Exception as error:  # the page shows the error instead of hanging
                    payload = json.dumps({"error": f"{type(error).__name__}: {error}"}, ensure_ascii=False)
                    status = HTTPStatus.INTERNAL_SERVER_ERROR
                self._send(status, payload.encode("utf-8"), "application/json; charset=utf-8")

        return Handler


def _tk_file(title: str, types: tuple[str, ...]) -> str | None:
    """File dialogs without the app window (the page opened in a browser): Tk's."""

    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return filedialog.askopenfilename(parent=root, title=title) or None
    finally:
        root.destroy()


def _tk_folder(title: str) -> str | None:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return filedialog.askdirectory(parent=root, title=title, mustexist=True) or None
    finally:
        root.destroy()


def main() -> None:
    import argparse
    import os

    parser = argparse.ArgumentParser(description="Serve the app page without a window (for a browser).")
    parser.add_argument("--port", type=int, default=8765)
    arguments = parser.parse_args()
    os.environ.setdefault("ISAAC_MAP_GENERATION_PROFILE", "RATE_5_3")
    server = AppServer(MapController(pick_file=_tk_file, pick_folder=_tk_folder), arguments.port)
    print(server.url, flush=True)
    server.httpd.serve_forever()


if __name__ == "__main__":
    main()

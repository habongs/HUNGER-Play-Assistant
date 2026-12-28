"""Own the loopback dashboard for one desktop session, independently of Tk."""

from __future__ import annotations

from contextlib import ExitStack, closing
import errno
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
from threading import Thread
import webbrowser

from core.api_service import AssistantAPIService
from core.app_log import get_logger
from core.game_spec import get_active_game_spec
from local_api import create_local_api_server
from store import Store


_LOG = get_logger("companion")
_HOST = "127.0.0.1"
DEFAULT_PORT = 39421


def running_url(port: int = DEFAULT_PORT) -> str | None:
    """Recognize only this game's desktop-managed server. Never follow redirects."""
    if type(port) is not int or not 1 <= port <= 65535:
        return None
    try:
        with closing(HTTPConnection(_HOST, port, timeout=0.5)) as conn:
            conn.request("GET", "/api/health", headers={"Connection": "close"})
            with conn.getresponse() as reply:
                if reply.status != 200:
                    return None
                info = json.loads(reply.read(65536))
    except (OSError, HTTPException, ValueError, RecursionError):
        return None
    if not isinstance(info, dict) or info.get("status") != "ok" or info.get("integrated") is not True:
        return None
    game = info.get("game")
    if isinstance(game, dict) and game.get("game_id") == get_active_game_spec().game_id:
        return f"http://{_HOST}:{port}"
    return None


def open_browser(url: str) -> bool:
    """Prefer the Windows browser app window. Keep the user's browser independent."""
    match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})(?:/(?:\?(?:hub|ai)=1)?)?", url)
    if not match or int(match[1]) > 65535:
        return False
    if os.name == "nt":
        for executable in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
            for env_name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
                root = os.getenv(env_name)
                if not root:
                    continue
                browser = Path(root) / executable
                if browser.is_file():
                    try:
                        os.startfile(browser, arguments=f"--app={url}")
                        return True
                    except OSError:
                        _LOG.warning("Could not open %s app window", browser.name)
    try:
        return webbrowser.open(url)
    except (OSError, webbrowser.Error):
        _LOG.exception("Could not open the default browser")
        return False


class CompanionRuntime:
    """Start and close on the desktop thread. The API has its own SQLite connection."""

    def __init__(self, db_path: str | Path, port: int = DEFAULT_PORT, *, on_shutdown_request=None):
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("웹 대시보드 포트는 0~65535 사이 정수여야 합니다.")
        self.db_path = db_path
        self.port = port
        self.url = ""
        self.service: AssistantAPIService | None = None
        self._on_shutdown_request = on_shutdown_request
        self._resources = ExitStack()

    def start(self) -> CompanionRuntime:
        if self.url:
            return self
        # A partial start must not retain a DB handle, collector or bound socket.
        with ExitStack() as cleanup:
            store = Store(self.db_path, check_same_thread=False)
            cleanup.callback(store.db.close)
            service = AssistantAPIService(store)
            if self._on_shutdown_request is not None:
                service.set_shutdown_callback(self._on_shutdown_request)
            cleanup.callback(service.close)
            try:
                server = create_local_api_server(service, host=_HOST, port=self.port, integrated=True)
            except OSError as exc:
                # Windows can report an exclusively held socket as WSAEACCES.
                if not self.port or exc.errno not in (errno.EADDRINUSE, errno.EACCES, 10048, 10013):
                    raise
                _LOG.info("Port %d unavailable, requesting a free loopback port", self.port)
                server = create_local_api_server(service, host=_HOST, port=0, integrated=True)
            cleanup.callback(server.server_close)
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                            name="CompanionHTTP", daemon=True)
            thread.start()
            cleanup.callback(thread.join)
            cleanup.callback(server.shutdown)
            self.url = f"http://{_HOST}:{server.server_port}"
            self.service = service
            self._resources = cleanup.pop_all()
        _LOG.info("Desktop companion listening on %s", self.url)
        return self

    def open_browser(self, query: str = "") -> bool:
        if not self.url:
            return False
        suffix = f"/?{query.lstrip('?')}" if query else ""
        return open_browser(f"{self.url}{suffix}")

    def close(self) -> None:
        self.url = ""
        self.service = None
        # shutdown -> join -> server_close (drain requests) -> collectors -> DB.
        self._resources.close()

    def __enter__(self) -> CompanionRuntime:
        return self.start()

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

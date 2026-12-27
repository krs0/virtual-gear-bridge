"""The app window: a local web page, shown by Edge without any browser controls.

Knows nothing about trainers. It shows whatever `state` returns and hands what the
user changes to `on_change`. Only pages served from here may talk to it.
"""

import asyncio
import html
import json
import logging
import os
import re
import tempfile
import webbrowser
from collections.abc import Awaitable, Callable, Iterable
from importlib import resources
from pathlib import Path

from .apps import TrainingApp

LOG = logging.getLogger(__name__)

UPDATE_SECONDS = 0.25
REQUEST_SECONDS = 5
MAX_BODY = 1024
WINDOW_SIZE = "460,640"
_SECURITY_HEADERS = (
    "Cache-Control: no-store\r\n"
    "X-Content-Type-Options: nosniff\r\n"
    "Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'\r\n"
)


def render_page(
    app: TrainingApp, choices: Iterable[TrainingApp], shown: Iterable[str] | None = None
) -> bytes:
    """The page, with the {{marks}} filled in for this training app.

    `shown` has the keys of the choices that are turned on, all of them by default.
    """
    choices = list(choices)
    on = {choice.key for choice in choices} if shown is None else set(shown)
    values = {
        "app": app.name,
        "key": app.key,
        "choices": "".join(
            f'<button data-app="{choice.key}" style="--brand: {choice.color}" '
            f'aria-pressed="{str(choice is app).lower()}"{"" if choice.key in on else " hidden"}>'
            f"{html.escape(choice.name)}</button>"
            for choice in choices
        ),
        "switches": "".join(
            f'<label style="--brand: {choice.color}">{html.escape(choice.name)}'
            f'<input type="checkbox" role="switch" data-show="{choice.key}"'
            f'{" checked" if choice.key in on else ""}></label>'
            for choice in choices
        ),
        "role": app.role,
        "role_hint": app.role_hint,
        "setup_help": app.setup_help,
        "clicks_help": app.clicks_help,
        "version_help": app.version_help,
    }
    page = resources.files(__package__).joinpath("window.html").read_text("utf-8")
    return re.sub(r"{{(\w+)}}", lambda mark: values[mark[1]], page).encode()


class Window:
    def __init__(
        self,
        page: Callable[[], bytes],
        state: Callable[[], dict],
        on_change: Callable[[dict], Awaitable[None]],
    ):
        self._page = page
        self._state = state
        self._on_change = on_change  # raises ValueError for a value it does not accept
        self._server: asyncio.Server | None = None
        self._clients: set[asyncio.Task] = set()
        self.url = ""

    async def __aenter__(self) -> "Window":
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0, limit=8192)
        self.url = f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *_) -> None:
        self._server.close()
        for task in self._clients:
            task.cancel()
        await asyncio.gather(*self._clients, return_exceptions=True)
        await self._server.wait_closed()

    async def show(self) -> None:
        """Open the window and return once the user has closed it."""
        edge = _find_edge()
        if edge is None:
            LOG.info("Open %s in a browser. Ctrl+C stops.", self.url)
            webbrowser.open(self.url)
            await asyncio.Event().wait()
        # The installer passes a compatibility setting on to the app it starts. With it, Edge
        # restarts itself and the process below ends while the window is still open.
        environment = {k: v for k, v in os.environ.items() if k.upper() != "__COMPAT_LAYER"}
        # A profile of its own makes this process live exactly as long as the window.
        with tempfile.TemporaryDirectory(
            prefix="virtual-gear-bridge-", ignore_cleanup_errors=True
        ) as profile:
            process = await asyncio.create_subprocess_exec(
                edge,
                f"--app={self.url}",
                f"--user-data-dir={profile}",
                f"--window-size={WINDOW_SIZE}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-mode",
                "--disable-sync",
                env=environment,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await process.wait()
            finally:
                if process.returncode is None:
                    process.terminate()
                    await process.wait()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        self._clients.add(task)
        try:
            async with asyncio.timeout(REQUEST_SECONDS):
                method, path, headers, body = await _read_request(reader)
            await self._respond(writer, method, path, headers, body)
        except (OSError, ValueError, TimeoutError, asyncio.IncompleteReadError):
            pass  # the page went away, or this was not our page
        finally:
            self._clients.discard(task)
            writer.close()

    async def _respond(
        self, writer: asyncio.StreamWriter, method: str, path: str, headers: dict, body: bytes
    ) -> None:
        # Another website could point its own name at this address, or post to it.
        ours = headers.get("host") == self.url.removeprefix("http://")
        if not ours or (method == "POST" and headers.get("origin") != self.url):
            await _send(writer, "403 Forbidden", "text/plain", b"")
        elif (method, path) == ("GET", "/"):
            await _send(writer, "200 OK", "text/html; charset=utf-8", self._page())
        elif (method, path) == ("GET", "/state"):
            await self._stream_state(writer)
        elif (method, path) == ("POST", "/change"):
            try:
                change = json.loads(body)
                if not isinstance(change, dict):
                    raise ValueError("expected an object")
                await self._on_change(change)
            except (ValueError, OSError) as error:
                LOG.warning("Change refused: %r", error)
                await _send(writer, "400 Bad Request", "text/plain", b"")
            else:
                await _send(writer, "204 No Content", "text/plain", b"")
        else:
            await _send(writer, "404 Not Found", "text/plain", b"")

    async def _stream_state(self, writer: asyncio.StreamWriter) -> None:
        writer.write(
            f"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n{_SECURITY_HEADERS}\r\n".encode()
        )
        while True:
            writer.write(f"data: {json.dumps(self._state())}\n\n".encode())
            await writer.drain()
            await asyncio.sleep(UPDATE_SECONDS)


async def _read_request(reader: asyncio.StreamReader) -> tuple[str, str, dict[str, str], bytes]:
    head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
    first, *lines = head.strip().split("\r\n")
    method, path, _ = first.split(" ")
    headers = {}
    for line in lines:
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    length = int(headers.get("content-length", 0))
    if not 0 <= length <= MAX_BODY:
        raise ValueError("request too large")
    return method, path, headers, await reader.readexactly(length)


async def _send(writer: asyncio.StreamWriter, status: str, content_type: str, body: bytes) -> None:
    writer.write(
        f"HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
        f"Connection: close\r\n{_SECURITY_HEADERS}\r\n".encode()
        + body
    )
    await writer.drain()


def _find_edge() -> str | None:
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
        if folder := os.environ.get(variable):
            path = Path(folder, "Microsoft", "Edge", "Application", "msedge.exe")
            if path.exists():
                return str(path)
    return None

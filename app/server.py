"""Local HTTP server: static panel plus the JSON API it talks to."""

from __future__ import annotations

import json
import mimetypes
import os
import socket
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Tuple

from . import engine

WEB_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")

NO_STORE = {"Cache-Control": "no-store, max-age=0"}
STATIC_CACHE = {"Cache-Control": "no-cache"}


class Handler(BaseHTTPRequestHandler):
    server_version = "Volatol"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    quiet = True

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if not self.quiet:
            super().log_message(fmt, *args)

    # -- helpers ----------------------------------------------------------

    def _send(self, status: int, body: bytes, content_type: str,
              headers: Dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", NO_STORE)

    def _static(self, path: str) -> None:
        relative = path.lstrip("/") or "index.html"
        target = os.path.normpath(os.path.join(WEB_ROOT, relative))
        if not target.startswith(WEB_ROOT) or not os.path.isfile(target):
            self._send(404, b"not found", "text/plain; charset=utf-8", NO_STORE)
            return
        guessed, _ = mimetypes.guess_type(target)
        content_type = guessed or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "text/javascript"):
            content_type += "; charset=utf-8"
        with open(target, "rb") as handle:
            self._send(200, handle.read(), content_type, STATIC_CACHE)

    # -- routes -----------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        parsed = urllib.parse.urlsplit(self.path)
        route = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        def first(name: str, default: str) -> str:
            values = query.get(name)
            return values[0] if values else default

        try:
            if route in ("/api/health", "/api/health/"):
                self._json(200, {"ok": True})
                return

            if route in ("/api/config", "/api/config/"):
                self._json(200, engine.config())
                return

            if route in ("/api/snapshot", "/api/snapshot/"):
                try:
                    limit = int(first("limit", "28"))
                except ValueError:
                    limit = 28
                params = engine.resolve(
                    market=first("market", "crypto"),
                    candle=first("candle", "1h"),
                    window=first("window", "24h"),
                    metric=first("metric", "atr14"),
                    quote=first("quote", "USD"),
                    limit=limit,
                    sizing=first("sizing", "weighted"),
                )
                self._json(200, engine.build(params))
                return

            if route == "/":
                self._static("index.html")
                return

            self._static(route)
        except Exception as exc:  # noqa: BLE001 - surface the failure to the panel
            if route.startswith("/api/"):
                self._json(502, {"error": str(exc)})
                if not Handler.quiet:
                    traceback.print_exc()
            else:
                self._send(500, b"internal error", "text/plain; charset=utf-8", NO_STORE)


def _free_port(preferred: int, host: str) -> int:
    for candidate in [preferred] + [preferred + offset for offset in range(1, 20)]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, candidate))
                return candidate
            except OSError:
                continue
    raise RuntimeError(f"nenhuma porta livre a partir de {preferred}")


def create(host: str = "127.0.0.1", port: int = 8756,
           verbose: bool = False) -> Tuple[ThreadingHTTPServer, int]:
    Handler.quiet = not verbose
    resolved = _free_port(port, host)
    httpd = ThreadingHTTPServer((host, resolved), Handler)
    httpd.daemon_threads = True
    return httpd, resolved


def serve_forever(host: str = "127.0.0.1", port: int = 8756, verbose: bool = False) -> None:
    httpd, resolved = create(host, port, verbose)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    thread.join()

"""Small pooled HTTP client built on the standard library.

The panel fires dozens of requests every refresh, so connections are kept alive
per host and per thread. No third-party dependency is involved anywhere.
"""

from __future__ import annotations

import gzip
import http.client
import json
import socket
import ssl
import threading
import time
import urllib.parse
import zlib
from typing import Any, Dict, Optional

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
}


class HttpError(RuntimeError):
    def __init__(self, status: int, url: str, body: str = "") -> None:
        super().__init__(f"HTTP {status} for {url}")
        self.status = status
        self.url = url
        self.body = body


class _ConnectionPool:
    """One live connection per (thread, host). Cheap and good enough."""

    def __init__(self) -> None:
        self._local = threading.local()
        self._context = ssl.create_default_context()

    def _store(self) -> Dict[str, Any]:
        store = getattr(self._local, "connections", None)
        if store is None:
            store = {}
            self._local.connections = store
        return store

    def acquire(self, scheme: str, host: str, port: Optional[int], timeout: float):
        key = f"{scheme}://{host}:{port or ''}"
        store = self._store()
        conn = store.get(key)
        if conn is not None:
            conn.timeout = timeout
            return conn
        if scheme == "https":
            conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=self._context)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
        store[key] = conn
        return conn

    def drop(self, scheme: str, host: str, port: Optional[int]) -> None:
        key = f"{scheme}://{host}:{port or ''}"
        store = self._store()
        conn = store.pop(key, None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


_POOL = _ConnectionPool()


def _decode(raw: bytes, encoding: str) -> bytes:
    encoding = (encoding or "").lower()
    if "gzip" in encoding:
        try:
            return gzip.decompress(raw)
        except Exception:
            return raw
    if "deflate" in encoding:
        try:
            return zlib.decompress(raw)
        except zlib.error:
            try:
                return zlib.decompress(raw, -zlib.MAX_WBITS)
            except Exception:
                return raw
    return raw


def request(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 12.0,
    retries: int = 2,
    backoff: float = 0.45,
    max_redirects: int = 4,
) -> str:
    merged = dict(DEFAULT_HEADERS)
    if headers:
        merged.update(headers)

    last_error: Optional[Exception] = None
    target = url

    for attempt in range(retries + 1):
        redirects = 0
        current = target
        try:
            while True:
                parts = urllib.parse.urlsplit(current)
                scheme = parts.scheme or "https"
                host = parts.hostname or ""
                path = parts.path or "/"
                if parts.query:
                    path += "?" + parts.query

                request_headers = dict(merged)
                request_headers["Host"] = parts.netloc

                conn = _POOL.acquire(scheme, host, parts.port, timeout)
                try:
                    conn.request("GET", path, headers=request_headers)
                    response = conn.getresponse()
                    raw = response.read()
                except (http.client.HTTPException, socket.timeout, socket.error, ssl.SSLError):
                    _POOL.drop(scheme, host, parts.port)
                    raise

                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location or redirects >= max_redirects:
                        raise HttpError(response.status, current)
                    current = urllib.parse.urljoin(current, location)
                    redirects += 1
                    continue

                body = _decode(raw, response.getheader("Content-Encoding") or "")
                text = body.decode("utf-8", errors="replace")

                if response.status >= 400:
                    _POOL.drop(scheme, host, parts.port)
                    raise HttpError(response.status, current, text[:400])

                if response.getheader("Connection", "").lower() == "close":
                    _POOL.drop(scheme, host, parts.port)

                return text
        except HttpError as exc:
            last_error = exc
            if exc.status in (400, 401, 403, 404, 451):
                raise
        except Exception as exc:  # noqa: BLE001 - network layer, retry anything transient
            last_error = exc

        if attempt < retries:
            time.sleep(backoff * (2 ** attempt))

    raise last_error if last_error else RuntimeError(f"request failed: {url}")


def get_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 12.0,
             retries: int = 2) -> Any:
    text = request(url, headers=headers, timeout=timeout, retries=retries)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"resposta não-JSON de {url}: {text[:160]}") from exc


def get_text(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 12.0,
             retries: int = 2) -> str:
    return request(url, headers=headers, timeout=timeout, retries=retries)

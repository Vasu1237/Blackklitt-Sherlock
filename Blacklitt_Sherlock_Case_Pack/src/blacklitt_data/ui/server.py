"""Standard-library HTTP server for the Blacklitt UI.

Binds to localhost by default. All ``GET /api/...`` routes are read-only; the
single ``POST`` route records a reviewer decision in the separate ``ui_store``.
"""

from __future__ import annotations

import json
import mimetypes
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from .data import NotFound, Workspace

STATIC = Path(__file__).with_name("static")
MAX_BODY = 64 * 1024

Route = tuple[str, re.Pattern[str], Callable[..., Any]]


def _routes(ws: Workspace) -> list[Route]:
    def q(params: dict[str, list[str]], key: str, default: str | None = None) -> str | None:
        values = params.get(key)
        return values[0] if values and values[0] != "" else default

    return [
        ("GET", re.compile(r"^/api/overview$"), lambda p: ws.overview()),
        ("GET", re.compile(r"^/api/collection/(?P<run>[^/]+)/coverage$"), lambda p, run: ws.coverage(run)),
        ("GET", re.compile(r"^/api/analysis/(?P<run>[^/]+)/companies$"), lambda p, run: ws.analysis_companies(run)),
        ("GET", re.compile(r"^/api/analysis/(?P<run>[^/]+)/company/(?P<symbol>[^/]+)/(?P<period>[^/]+)$"),
         lambda p, run, symbol, period: ws.company_year(run, symbol, period)),
        ("GET", re.compile(r"^/api/analysis/(?P<run>[^/]+)/page/(?P<symbol>[^/]+)/(?P<period>[^/]+)/(?P<page>\d+)$"),
         lambda p, run, symbol, period, page: ws.page(run, symbol, period, int(page))),
        ("GET", re.compile(r"^/api/analysis/(?P<run>[^/]+)/paragraphs/(?P<symbol>[^/]+)/(?P<name>[^/]+)$"),
         lambda p, run, symbol, name: ws.paragraph_comparison(run, symbol, name)),
        ("GET", re.compile(r"^/api/parameters/(?P<run>[^/]+)/summary$"), lambda p, run: ws.parameter_summary(run)),
        ("GET", re.compile(r"^/api/parameters/(?P<run>[^/]+)/definition/(?P<pid>[^/]+)$"),
         lambda p, run, pid: ws.definition(run, pid)),
        ("GET", re.compile(r"^/api/parameters/(?P<run>[^/]+)/observations$"),
         lambda p, run: ws.observations(run, symbol=q(p, "symbol"), parameter_id=q(p, "parameter"),
                                        status=q(p, "status"), period=q(p, "period"))),
        ("GET", re.compile(r"^/api/parameters/(?P<run>[^/]+)/card/(?P<card>[^/]+)$"),
         lambda p, run, card: ws.card(run, card)),
        ("GET", re.compile(r"^/api/parameters/(?P<run>[^/]+)/matrix/(?P<pid>[^/]+)$"),
         lambda p, run, pid: ws.peer_matrix(run, pid, scope=q(p, "scope"))),
        ("GET", re.compile(r"^/api/parameters/(?P<run>[^/]+)/comparisons/(?P<kind>time|peers|norms)$"),
         lambda p, run, kind: ws.comparisons(run, kind, symbol=q(p, "symbol"), parameter_id=q(p, "parameter"))),
        ("GET", re.compile(r"^/api/parameters/(?P<run>[^/]+)/leads$"), lambda p, run: ws.leads(run)),
        ("GET", re.compile(r"^/api/parameters/(?P<run>[^/]+)/engine$"), lambda p, run: ws.engine(run)),
        ("GET", re.compile(r"^/api/parameters/(?P<run>[^/]+)/review$"), lambda p, run: ws.review_queue(run)),
    ]


def make_handler(ws: Workspace) -> type[BaseHTTPRequestHandler]:
    routes = _routes(ws)

    class Handler(BaseHTTPRequestHandler):
        server_version = "BlacklittUI/0.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            # Log only errors; successful API polling would drown the console.
            status = str(args[1]) if len(args) > 1 else ""
            if status[:1] in ("4", "5"):
                super().log_message(fmt, *args)

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: Any) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"),
                       "application/json; charset=utf-8")

        def do_GET(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            path = unquote(url.path)
            if path.startswith("/api/"):
                params = parse_qs(url.query)
                for method, pattern, fn in routes:
                    match = pattern.match(path)
                    if method == "GET" and match:
                        try:
                            return self._json(200, fn(params, **match.groupdict()))
                        except NotFound as exc:
                            return self._json(404, {"error": str(exc)})
                        except (ValueError, KeyError) as exc:
                            return self._json(400, {"error": str(exc)})
                return self._json(404, {"error": "Unknown API route"})
            return self._static(path)

        def do_POST(self) -> None:  # noqa: N802
            path = unquote(urlparse(self.path).path)
            match = re.match(r"^/api/parameters/(?P<run>[^/]+)/review/(?P<queue>[^/]+)$", path)
            if not match:
                return self._json(404, {"error": "Unknown API route"})
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._json(415, {"error": "Send application/json"})
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._json(413, {"error": "Body too large"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                record = ws.record_decision(match["run"], match["queue"], decision=str(body.get("decision", "")),
                                            code=body.get("code") or None, note=str(body.get("note", "")),
                                            reviewer=str(body.get("reviewer", "")))
            except NotFound as exc:
                return self._json(404, {"error": str(exc)})
            except (ValueError, json.JSONDecodeError) as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(201, record)

        def _static(self, path: str) -> None:
            name = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (STATIC / name).resolve()
            if STATIC.resolve() not in target.parents or not target.is_file():
                target = STATIC / "index.html"  # client-side routes fall back to the app shell
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript",):
                ctype += "; charset=utf-8"
            self._send(HTTPStatus.OK, target.read_bytes(), ctype)

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self) -> None:
        # HTTPServer.server_bind does a reverse-DNS lookup (getfqdn) that can stall
        # for tens of seconds on some networks; the name is unused here.
        import socketserver
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), int(self.server_address[1])


def serve(ws: Workspace, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return _Server((host, port), make_handler(ws))

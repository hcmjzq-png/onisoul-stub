"""HTTP 接入层：路由分发 + 会话解析。

路由：
    GET  /client/status      健康检查（不经过业务注册表）
    POST /api/<api>          业务接口：解析 params → 校验 token → registry.dispatch
                             无会话时按 app/auth.py 的放行名单判定，非名单内一律拒绝
                             （strict；AUTH_MODE=observe 时只计数放行）
    GET  其余 PC 路径        WebPlayer / app.unity3d / AssetBundle / crossdomain

只绑定 127.0.0.1；对外由 tools/proxy80.py 在 80 端口转发，本层不直接暴露公网。
"""
from __future__ import annotations

import json
import hashlib
import logging
import os
import sys
from time import monotonic
from datetime import timezone
from email.utils import formatdate, parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from app import auth, db, sessions, environment
from app.business.registry import Registry
from app.protocol import envelope
from app.protocol.legacy_msgpack import NativeMsgpackResponse, pack as pack_msgpack
from app.transport.static import StaticFiles, StaticPathError, StaticResource
from app.transport import login_page

LOGGER = logging.getLogger(__name__)


def _json_response(
    handler: BaseHTTPRequestHandler,
    status: int,
    body: dict[str, Any],
    *,
    head_only: bool = False,
) -> None:
    native = (isinstance(body, NativeMsgpackResponse)
              and handler.headers.get("Content-Type", "").split(";", 1)[0].strip()
              == "application/x-www-form-urlencoded")
    payload = (pack_msgpack(body.native_payload()) if native
               else json.dumps(body, ensure_ascii=False).encode("utf-8"))
    handler.send_response(status)
    handler.send_header("Content-Type", "application/msgpack" if native else "application/json; charset=utf-8")
    # The PC uses a bodyless WWW GET for getRevisions. Its launcher otherwise
    # serves stale configuration across client restarts without contacting us.
    handler.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
    handler.send_header("Pragma", "no-cache")
    if status == 503 and body.get("retryable") is True:
        handler.send_header("Retry-After", "1")
    handler.send_header("Content-Length", str(len(payload)))
    handler.send_header("Connection", "close")
    handler.end_headers()
    if not head_only:
        handler.wfile.write(payload)


def _html_response(
    handler: BaseHTTPRequestHandler,
    status: int,
    body: bytes,
    *,
    head_only: bool = False,
    location: str | None = None,
) -> None:
    body = environment.mark_html(body)
    handler.send_response(status)
    if location:
        handler.send_header("Location", location)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
    handler.send_header("Connection", "close")
    handler.end_headers()
    if not head_only and body:
        handler.wfile.write(body)


def _not_modified(value: str, last_modified: float | None) -> bool:
    if not value or last_modified is None:
        return False
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(last_modified) <= int(parsed.timestamp())


def _byte_range(value: str, length: int) -> tuple[int, int] | None:
    if not value:
        return None
    if not value.lower().startswith("bytes="):
        raise ValueError("unsupported range")
    if "," in value:
        return None
    spec = value[6:].strip()
    start_text, separator, end_text = spec.partition("-")
    if not separator:
        raise ValueError("invalid range")
    try:
        if not start_text:
            suffix = int(end_text)
            if suffix <= 0:
                raise ValueError("invalid suffix range")
            start = max(0, length - suffix)
            end = length - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else length - 1
    except ValueError as exc:
        raise ValueError("invalid range") from exc
    if start < 0 or start >= length or end < start:
        raise ValueError("range not satisfiable")
    return start, min(end, length - 1)


def _static_response(
    handler: BaseHTTPRequestHandler,
    resource: StaticResource,
    *,
    head_only: bool = False,
) -> bool:
    started = monotonic()
    source = None
    length = resource.length
    last_modified = resource.last_modified
    etag = None
    stage = "source_open"
    response_length = None
    written = 0
    status = 500
    try:
        if resource.path is not None:
            try:
                source = open(resource.path, "rb")
            except (FileNotFoundError, NotADirectoryError):
                return False
            stat = os.fstat(source.fileno())
            length = stat.st_size
            last_modified = stat.st_mtime
            etag = '"' + hashlib.sha256(repr((resource.cache_key, stat.st_mtime_ns,
                stat.st_ctime_ns, stat.st_ino, length)).encode()).hexdigest()[:32] + '"'

        match = handler.headers.get("If-None-Match")
        unchanged = (etag is not None and any(tag.strip().removeprefix("W/") in (etag, "*")
                     for tag in match.split(","))) if match is not None else _not_modified(
                         handler.headers.get("If-Modified-Since", ""), last_modified)
        if unchanged:
            stage, status = "downstream_headers", 304
            handler.send_response(status)
            handler.send_header("Cache-Control", resource.cache_control)
            if etag is not None:
                handler.send_header("ETag", etag)
            if last_modified is not None:
                handler.send_header("Last-Modified", formatdate(last_modified, usegmt=True))
            handler.send_header("Connection", "close")
            handler.end_headers()
            return True

        start, end = 0, length - 1
        status = 200
        try:
            requested = _byte_range(handler.headers.get("Range", ""), length)
        except ValueError:
            stage, status = "downstream_headers", 416
            handler.send_response(status)
            handler.send_header("Content-Range", f"bytes */{length}")
            handler.send_header("Connection", "close")
            handler.end_headers()
            return True
        if requested is not None:
            start, end = requested
            status = 206

        response_length = end - start + 1 if length else 0
        if source is not None and not head_only and response_length:
            stage = "source_seek"
            source.seek(start)
        stage = "downstream_headers"
        handler.send_response(status)
        handler.send_header("Content-Type", resource.content_type)
        handler.send_header("Content-Length", str(response_length))
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header("Cache-Control", resource.cache_control)
        if etag is not None:
            handler.send_header("ETag", etag)
        if last_modified is not None:
            handler.send_header("Last-Modified", formatdate(last_modified, usegmt=True))
        if status == 206:
            handler.send_header("Content-Range", f"bytes {start}-{end}/{length}")
        if resource.cache_control.startswith("no-store"):
            handler.send_header("Pragma", "no-cache")
        handler.send_header("Connection", "close")
        handler.end_headers()
        if head_only or response_length == 0:
            return True

        while written < response_length:
            stage = "source_body"
            offset = start + written
            chunk = (source.read(min(64 * 1024, response_length - written)) if source is not None
                     else (resource.body or b"")[offset : start + response_length])
            if not chunk:
                raise EOFError
            stage = "downstream_body"
            count = handler.wfile.write(chunk)
            written += count
            if count != len(chunk):
                raise OSError("short write")
    except (EOFError, OSError) as exc:
        handler.close_connection = True
        if stage.startswith("downstream_") and isinstance(
            exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
        ):
            return True
        if stage in ("source_open", "source_seek"):
            status = 500
            try:
                handler.send_error(status, "Static asset unavailable")
            except OSError:
                pass
        reason = ("unexpected_eof" if isinstance(exc, EOFError) else
                  "timeout" if isinstance(exc, TimeoutError) else type(exc).__name__)
        LOGGER.warning(
            "static_response_failed stage=%s reason=%s status=%s declared_length=%s "
            "downstream_written_bytes=%s ms=%s",
            stage, reason, status, response_length, written, round((monotonic() - started) * 1000),
        )
    finally:
        if source is not None:
            source.close()
    return True


def _static_not_found(handler: BaseHTTPRequestHandler, *, head_only: bool) -> None:
    _json_response(
        handler,
        404,
        envelope.error(envelope.ERR_NOT_FOUND, "stub has no assets"),
        head_only=head_only,
    )


def make_handler(
    registry: Registry, static_files: StaticFiles | None = None
) -> type[BaseHTTPRequestHandler]:
    static = static_files or StaticFiles()

    class StubHandler(BaseHTTPRequestHandler):
        server_version = "OniSoulStub/0.1"
        timeout = 15
        disable_nagle_algorithm = True

        def end_headers(self) -> None:
            info = environment.identity()
            if info:
                self.send_header('X-OniSoul-Environment', info['environment'])
                self.send_header('X-OniSoul-Instance', info['instance_id'])
            super().end_headers()

        def _read_body(self) -> bytes | None:
            if self.headers.get("Transfer-Encoding"):
                self.send_error(501, "Transfer-Encoding is unsupported")
                return None
            lengths = self.headers.get_all("Content-Length", [])
            raw_length = lengths[0] if lengths else "0"
            if len(lengths) > 1 or not raw_length.isascii() or not raw_length.isdecimal():
                self.send_error(400, "Invalid Content-Length")
                return None
            length = int(raw_length)
            if length > 2 * 1024 * 1024:
                self.send_error(413, "Request body too large")
                return None
            try:
                raw = self.rfile.read(length) if length else b""
            except TimeoutError:
                self.send_error(408)
                return None
            if len(raw) != length:
                self.send_error(400, "Incomplete request body")
                return None
            return raw

        def log_message(self, fmt: str, *args: Any) -> None:  # 静默默认访问日志
            return

        def _serve_get(self, *, head_only: bool) -> None:
            if self.path.split("?")[0] == "/client/status":
                _json_response(
                    self,
                    200,
                    envelope.ok({"service": "onisoul-stub", "status": "up", **environment.identity()}),
                    head_only=head_only,
                )
                return
            # 站点入口：客户端偶尔从根路径进入，根下只有原版 app.html，
            # 而它的 js/img 全在 /client/ 下，根下逐个 404，窗口就是一片白。
            # 这里直接 302 到重建的登录页，任何入口都落到同一个页面。
            if self.path.split("?")[0] == "/":
                _html_response(
                    self,
                    302,
                    b"",
                    head_only=head_only,
                    location="/index.php/gwz/client/login/",
                )
                return
            # 客户端部分子系统（社会信息、任务、商店轮询）走 GET 打业务接口，
            # 原先一路落到静态层，返回 404 "stub has no assets"。
            # 这里把 /api/ 的 GET 也接进注册表，参数从 query string 取。
            if self.path.split("?")[0].startswith("/api/"):
                if head_only:
                    self.send_error(405, "HEAD is unsupported for business APIs")
                    return
                query = self.path.split("?", 1)[1] if "?" in self.path else ""
                params = envelope.parse_params(query.encode("utf-8"), "application/x-www-form-urlencoded")
                self._serve_api(
                    self.path.split("?")[0], params, head_only=head_only
                )
                return
            if login_page.matches(self.path):
                query = self.path.split("?", 1)[1] if "?" in self.path else ""
                result = login_page.handle_get(query, head_only=head_only, user_agent=self.headers.get("User-Agent", ""))
                _html_response(
                    self, result.status, result.body, head_only=head_only,
                    location=result.location,
                )
                return
            try:
                resource = static.resolve(self.path)
            except StaticPathError as exc:
                _json_response(
                    self,
                    400,
                    envelope.error(envelope.ERR_BAD_REQUEST, str(exc)),
                    head_only=head_only,
                )
                return
            if resource is not None and _static_response(
                self, resource, head_only=head_only
            ):
                return
            _static_not_found(self, head_only=head_only)

        def _serve_api(
            self, path: str, params: dict[str, Any], *, head_only: bool = False
        ) -> None:
            """业务接口统一入口：POST 与 GET 共用。"""
            api = path[len("/api/"):].strip("/")
            if api not in registry.known():
                _json_response(
                    self,
                    404,
                    envelope.error(envelope.ERR_NOT_FOUND, f"no stub response: {api}"),
                    head_only=head_only,
                )
                return

            token = str(params.get("token") or "").strip()
            try:
                session = sessions.resolve(token) if token else None
            except db.ConnectionPoolTimeout:
                _json_response(self, 503, envelope.retryable_unavailable(), head_only=head_only)
                return
            except Exception as exc:
                print(
                    f"[stub][auth] 会话解析失败 {api}: {type(exc).__name__}; code={exc.args[0] if exc.args and isinstance(exc.args[0], int) else 'unknown'}",
                    file=sys.stderr,
                )
                _json_response(self, 503, auth.unavailable_body(api), head_only=head_only)
                return

            denial = auth.check(api, session, has_token=bool(token))
            if denial is not None:
                _json_response(self, 200, denial, head_only=head_only)
                return

            status, body = registry.dispatch(api, params, session)
            _json_response(self, status, body, head_only=head_only)

        def do_GET(self) -> None:
            self._serve_get(head_only=False)

        def do_HEAD(self) -> None:
            self._serve_get(head_only=True)

        def do_POST(self) -> None:
            path = self.path.split("?")[0]
            raw = self._read_body()
            if raw is None:
                return
            if login_page.matches(path):
                form = login_page.parse_form(raw, self.headers.get("Content-Type", ""))
                query = self.path.split("?", 1)[1] if "?" in self.path else ""
                result = login_page.handle_post(form, login_page.page_of(query))
                _html_response(
                    self, result.status, result.body, location=result.location
                )
                return
            if not path.startswith("/api/"):
                _json_response(self, 404, envelope.error(envelope.ERR_NOT_FOUND))
                return

            ctype = self.headers.get("Content-Type", "")
            params = envelope.parse_params(raw, ctype)
            self._serve_api(path, params, head_only=False)

    return StubHandler


def serve(
    host: str,
    port: int,
    registry: Registry,
    static_files: StaticFiles | None = None,
) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), make_handler(registry, static_files))
    httpd.daemon_threads = True
    return httpd

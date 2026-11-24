"""Website HTTP navigation redirects around the unchanged game proxy handler.

Set ONI_PORTAL_REDIRECT_ORIGIN to the HTTPS website origin. Without it, this
entry point behaves like tools.proxy80. Game hosts and POST requests retain
the original forwarding implementation, capture redaction, and connection flags.
"""
from __future__ import annotations

import argparse
import os
from urllib.parse import urlsplit

from tools import proxy80


def validate_origin(value: str) -> str:
    if not value:
        return ""
    if any(char.isspace() for char in value):
        raise ValueError("Website origin must not contain whitespace")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid website origin") from exc
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
        or parsed.password is not None or parsed.path not in {"", "/"}
        or parsed.query or parsed.fragment or port not in {None, 443}):
        raise ValueError("Website origin must be an HTTPS origin without credentials or a path")
    return "https://" + parsed.netloc.lower().rstrip(".")


def redirect_target(host_header: str, request_target: str, origin: str) -> str | None:
    if not origin:
        return None
    if any(char.isspace() for char in host_header):
        return None
    try:
        incoming = urlsplit("http://" + host_header)
        website = urlsplit(origin)
        if (incoming.username is not None or incoming.password is not None
            or incoming.path or incoming.query or incoming.fragment
            or incoming.port not in {None, 80}
            or (incoming.hostname or "").lower().rstrip(".") != (website.hostname or "").lower().rstrip(".")):
            return None
        if any(char in request_target for char in "\r\n\x00"):
            raise ValueError("Invalid request target")
        target = urlsplit(request_target)
    except ValueError:
        return None
    path = target.path or "/"
    public = path in {"/", "/admin", "/news"} or path.startswith(("/admin/", "/news/"))
    if not public:
        # A browser may already be on the old login or app page. Discard that
        # route and its game credentials rather than copying them into a URL.
        return origin + "/"
    return origin + path + ("?" + target.query if target.query else "")


class WebsiteProxyHandler(proxy80.Handler):
    website_origin = ""

    def _navigate(self) -> None:
        hosts = self.headers.get_all("Host", [])
        location = redirect_target(hosts[0], self.path, self.website_origin) if len(hosts) == 1 else None
        if location:
            self.close_connection = True
            self.send_response(308)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            return
        self._forward()

    do_GET = _navigate
    do_HEAD = _navigate


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", type=int, default=80)
    parser.add_argument("--upstream", type=int, default=18080)
    parser.add_argument("--upstream-host", default="127.0.0.1")
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()
    try:
        WebsiteProxyHandler.website_origin = validate_origin(os.getenv("ONI_PORTAL_REDIRECT_ORIGIN", ""))
    except ValueError as exc:
        parser.error(str(exc))
    WebsiteProxyHandler.upstream_host = args.upstream_host
    WebsiteProxyHandler.upstream_port = args.upstream
    with proxy80.Server((args.host, args.listen), WebsiteProxyHandler) as server:
        print(f"[proxy80] {args.host}:{args.listen} -> {args.upstream_host}:{args.upstream}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Run separately: python -m portal.server --preview (loopback only)."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import getpass
import hashlib
import hmac
import ipaddress
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from portal.parcel_admin import CloudParcelAdmin, LocalParcelAdmin
from portal.gigantic_admin import LocalGiganticAdmin
from portal.store import ContentStore

ROOT = Path(__file__).resolve().parents[1]
COOKIE = "oni_portal_session"
SESSION_SECONDS = 8 * 60 * 60


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/portal-api/"):
            await self.app(scope, receive, send)
            return
        consumed = 0

        async def limited_receive() -> Message:
            nonlocal consumed
            message = await receive()
            consumed += len(message.get("body", b""))
            if consumed > 128 * 1024:
                raise HTTPException(413, "请求正文过大")
            return message

        await self.app(scope, limited_receive, send)


def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600_000).hex()
    return f"pbkdf2_sha256$600000${salt}${digest}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        name, rounds, salt, expected = encoded.split("$")
        if name != "pbkdf2_sha256" or not 100_000 <= int(rounds) <= 2_000_000:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)).hex()
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class PortalConfig:
    preview: bool = False
    content_path: Path = field(default_factory=lambda: ROOT / "data" / "portal" / "content.sqlite3")
    static_dir: Path = field(default_factory=lambda: ROOT / "portal" / "web" / "dist")
    admin_user: str = "admin"
    admin_hash: str = ""
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1", "[::1]")
    local_parcels: bool = False
    parcel_cloud_instance: str = ""
    local_gigantic: bool = False

    @classmethod
    def environment(cls, *, preview: bool, local_parcels: bool = False,
                    local_gigantic: bool = False) -> "PortalConfig":
        return cls(
            preview=preview,
            local_parcels=local_parcels,
            local_gigantic=local_gigantic,
            parcel_cloud_instance=os.getenv("ONI_PORTAL_PARCEL_CLOUD_INSTANCE", "") if not preview else "",
            content_path=Path(os.getenv("ONI_PORTAL_CONTENT_DB", str(ROOT / "data" / "portal" /
                              ("preview.sqlite3" if preview else "content.sqlite3")))),
            admin_user=os.getenv("ONI_PORTAL_ADMIN_USER", "admin"),
            admin_hash=os.getenv("ONI_PORTAL_ADMIN_PASSWORD_HASH", ""),
            allowed_hosts=tuple(x.strip() for x in os.getenv("ONI_PORTAL_ALLOWED_HOSTS",
                                "localhost,127.0.0.1,[::1]").split(",") if x.strip()),
        )


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class NewsBody(BaseModel):
    title: str = Field(min_length=1, max_length=90)
    excerpt: str = Field(min_length=1, max_length=240)
    body: str = Field(min_length=1, max_length=20_000)
    category: Literal["项目动态", "更新公告", "维护通知", "开发日志"]
    status: Literal["draft", "published", "archived"] = "draft"
    pinned: bool = False


class ParcelItem(BaseModel):
    itemId: str = Field(min_length=1, max_length=48)
    quantity: int = Field(strict=True, ge=1, le=2147483647)


class ParcelDraft(BaseModel):
    playerId: str = Field(pattern=r"^[a-z0-9_:-]{1,64}$")
    items: list[ParcelItem] = Field(min_length=1, max_length=100)


class ParcelConfirmation(BaseModel):
    previewId: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")


class GiganticCommand(BaseModel):
    model_config = {"extra": "forbid"}
    action: Literal["start", "end", "switch", "clear"]
    operationId: str = Field(pattern=r"^[0-9a-f]{32}$")
    expectedEventId: str | None = Field(max_length=80)
    boss: str | None = Field(default=None, max_length=80)
    durationSeconds: int = Field(default=1800, strict=True, ge=11, le=86400)


def direct_loopback(request: Request) -> bool:
    try:
        return bool(
            request.client and ipaddress.ip_address(request.client.host).is_loopback
            and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
            and not any(key in request.headers for key in (
                "forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip"))
        )
    except ValueError:
        return False


def create_app(cfg: PortalConfig | None = None) -> FastAPI:
    cfg = cfg or PortalConfig.environment(preview=False)
    if cfg.local_parcels and not cfg.preview:
        raise RuntimeError("发包面板仅供本机预览模式使用")
    if cfg.local_gigantic and not cfg.preview:
        raise RuntimeError("巨恶热控仅供本机 local-test 预览模式使用")
    if cfg.local_gigantic and os.getenv("ONI_ENVIRONMENT", "") not in ("", "local-test"):
        raise RuntimeError("非 local-test 环境不注册巨恶管理入口")
    if cfg.parcel_cloud_instance and (cfg.preview or not re.fullmatch(r"[A-Za-z0-9_.-]{8,80}", cfg.parcel_cloud_instance)):
        raise RuntimeError("云端发包需要有效的正式服实例 ID")
    if not cfg.preview and not re.fullmatch(r"pbkdf2_sha256\$600000\$[0-9a-f]{32}\$[0-9a-f]{64}", cfg.admin_hash):
        raise RuntimeError("Set ONI_PORTAL_ADMIN_PASSWORD_HASH before starting production mode")
    if not cfg.allowed_hosts or "*" in cfg.allowed_hosts:
        raise RuntimeError("ONI_PORTAL_ALLOWED_HOSTS must explicitly list this website's hosts")
    parcels = None
    if cfg.local_parcels:
        parcels = LocalParcelAdmin.from_profile()
    elif cfg.parcel_cloud_instance:
        parcels = CloudParcelAdmin(cfg.parcel_cloud_instance)
    gigantic = LocalGiganticAdmin.from_profile() if cfg.local_gigantic else None
    from portal.metrics import Telemetry, player_page

    store = ContentStore(cfg.content_path, preview=cfg.preview)
    telemetry = Telemetry(cfg.content_path.parent, preview=cfg.preview)
    sessions: dict[str, dict[str, Any]] = {}
    attempts: dict[str, list[float]] = {}
    auth_lock = threading.Lock()
    app = FastAPI(title="OniSoul Portal", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(cfg.allowed_hosts))
    app.state.store, app.state.telemetry = store, telemetry

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path.startswith("/portal-api/"):
            try:
                if int(request.headers.get("content-length", "0")) > 128 * 1024:
                    return Response("Request too large", status_code=413)
            except ValueError:
                return Response(status_code=400)
            if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                origin = urlsplit(request.headers.get("origin", ""))
                if (origin.scheme not in {"http", "https"} or
                    origin.netloc != request.headers.get("host") or
                    request.headers.get("sec-fetch-site") == "cross-site"):
                    return Response("Cross-origin request rejected", status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.url.path.startswith("/portal-api/") or request.url.path.startswith("/admin"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def authenticated(request: Request) -> dict[str, Any]:
        token = request.cookies.get(COOKIE, "")
        with auth_lock:
            session = sessions.get(token)
            if not session or session["expires"] <= time.time():
                sessions.pop(token, None)
                raise HTTPException(401, "请先登录管理后台")
            if request.method not in {"GET", "HEAD"} and not hmac.compare_digest(
                request.headers.get("x-csrf-token", ""), session["csrf"]
            ):
                raise HTTPException(403, "会话校验失败，请刷新页面")
            return dict(session)

    def issue_session(response: Response) -> dict[str, Any]:
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        with auth_lock:
            expired = [key for key, item in sessions.items() if item["expires"] <= time.time()]
            for key in expired:
                sessions.pop(key, None)
            if len(sessions) >= 32:
                raise HTTPException(429, "管理员会话过多，请稍后重试")
            sessions[token] = {"username": cfg.admin_user, "csrf": csrf,
                               "expires": time.time() + SESSION_SECONDS}
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                            secure=not cfg.preview, samesite="strict", path="/")
        return {"username": cfg.admin_user, "csrf": csrf}

    @app.get("/portal-api/public/config")
    def public_config():
        return {"preview": cfg.preview, "local_parcels": cfg.local_parcels,
                "local_gigantic": gigantic is not None,
                "cloud_parcels": bool(cfg.parcel_cloud_instance),
                "download_url": os.getenv("ONI_PORTAL_DOWNLOAD_URL", "")}

    @app.get("/portal-api/public/announcements")
    def public_news(page: int = Query(1, ge=1, le=10_000), size: int = Query(6, ge=1, le=20),
                    category: str = Query("", max_length=20)):
        return store.list(public=True, page=page, size=size, category=category)

    @app.get("/portal-api/public/announcements/{ident}")
    def public_article(ident: int):
        article = store.get(ident, public=True)
        if not article:
            raise HTTPException(404, "公告不存在或尚未发布")
        return article

    @app.get("/portal-api/auth/session")
    def session_info(session=Depends(authenticated)):
        return {"username": session["username"], "csrf": session["csrf"]}

    @app.post("/portal-api/auth/login")
    def login(body: LoginBody, request: Request, response: Response):
        address = request.client.host if request.client else "unknown"
        with auth_lock:
            recent = [stamp for stamp in attempts.get(address, []) if stamp > time.monotonic() - 60]
            if len(recent) >= 8:
                raise HTTPException(429, "尝试过于频繁，请一分钟后再试")
            if address not in attempts and len(attempts) >= 128:
                attempts.pop(next(iter(attempts)))
            attempts[address] = [*recent, time.monotonic()]
        valid_password = verify_password(body.password, cfg.admin_hash) if cfg.admin_hash else False
        if not hmac.compare_digest(body.username.encode(), cfg.admin_user.encode()) or not valid_password:
            raise HTTPException(401, "账号或密码不正确")
        return issue_session(response)

    @app.post("/portal-api/auth/preview")
    def preview_login(request: Request, response: Response):
        if not cfg.preview or not direct_loopback(request):
            raise HTTPException(403, "仅允许本机预览登录")
        return issue_session(response)

    @app.post("/portal-api/auth/logout")
    def logout(request: Request, response: Response, session=Depends(authenticated)):
        with auth_lock:
            sessions.pop(request.cookies.get(COOKIE, ""), None)
        response.delete_cookie(COOKIE, path="/", secure=not cfg.preview, httponly=True, samesite="strict")
        return {"ok": True}

    @app.get("/portal-api/admin/overview")
    def overview(session=Depends(authenticated)):
        return telemetry.snapshot()

    @app.get("/portal-api/admin/players")
    def players(search: str = Query("", max_length=64), page: int = Query(1, ge=1, le=10_000),
                session=Depends(authenticated)):
        try:
            return player_page(search.strip(), page)
        except Exception:
            raise HTTPException(503, "游戏数据库暂不可用，未读取到玩家数据") from None

    if parcels is not None:
        def parcel_session(request: Request):
            if cfg.local_parcels and not direct_loopback(request):
                raise HTTPException(403, "请从本机地址访问发包面板")
            return authenticated(request)

        @app.get("/portal-api/admin/parcels/players")
        def parcel_players(search: str = Query("", max_length=64), session=Depends(parcel_session)):
            try:
                return parcels.players(search)
            except Exception:
                raise HTTPException(503, "发包目标服务或数据库暂不可用") from None

        @app.get("/portal-api/admin/parcels/catalog")
        def parcel_catalog(session=Depends(parcel_session)):
            return parcels.catalog()

        @app.get("/portal-api/admin/parcels/icons/{item}")
        def parcel_icon(item: str, session=Depends(parcel_session)):
            path = parcels.icons.get(item)
            if path is None or not path.is_file():
                raise HTTPException(404, "道具图标缺失")
            return FileResponse(path, media_type="image/png")

        @app.post("/portal-api/admin/parcels/preview")
        def parcel_preview(body: ParcelDraft, request: Request, session=Depends(parcel_session)):
            try:
                preview = parcels.preview(body.playerId, [item.model_dump() for item in body.items])
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            except Exception:
                raise HTTPException(503, "暂时无法核对角色或道具") from None
            with auth_lock:
                active = sessions.get(request.cookies.get(COOKIE, ""))
                if active is None or active["expires"] <= time.time():
                    raise HTTPException(401, "请重新登录管理后台")
                active["parcel_preview"] = preview
            return preview

        @app.post("/portal-api/admin/parcels/send", status_code=201)
        def parcel_send(body: ParcelConfirmation, session=Depends(parcel_session)):
            preview = session.get("parcel_preview")
            if not preview or not hmac.compare_digest(body.previewId, preview["id"]):
                raise HTTPException(409, "预览已失效，请重新预览")
            try:
                return parcels.send(preview, session["username"])
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            except Exception:
                raise HTTPException(503, "暂未确认发放结果，可重试同一份预览") from None

    if gigantic is not None:
        def gigantic_session(request: Request):
            if not direct_loopback(request):
                raise HTTPException(403, "请从本机回环地址访问巨恶热控")
            return authenticated(request)

        @app.get("/portal-api/admin/gigantic")
        def gigantic_status(session=Depends(gigantic_session)):
            try:
                return gigantic.read()
            except Exception:
                raise HTTPException(503, "本地测试服身份或数据库不可用，未读取场次") from None

        @app.post("/portal-api/admin/gigantic")
        def gigantic_control(body: GiganticCommand, session=Depends(gigantic_session)):
            try:
                return gigantic.execute(body.model_dump(), session["username"])
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
            except Exception:
                raise HTTPException(503, "未确认操作结果，请保留操作编号重试") from None

    @app.get("/portal-api/admin/announcements")
    def admin_news(page: int = Query(1, ge=1, le=10_000), session=Depends(authenticated)):
        return store.list(page=page, size=20)

    @app.post("/portal-api/admin/announcements", status_code=201)
    def create_news(body: NewsBody, session=Depends(authenticated)):
        values = body.model_dump()
        if any(not values[key].strip() for key in ("title", "excerpt", "body")):
            raise HTTPException(422, "标题、摘要和正文不能为空")
        return store.save(values)

    @app.put("/portal-api/admin/announcements/{ident}")
    def update_news(ident: int, body: NewsBody, session=Depends(authenticated)):
        values = body.model_dump()
        if any(not values[key].strip() for key in ("title", "excerpt", "body")):
            raise HTTPException(422, "标题、摘要和正文不能为空")
        item = store.save(values, ident)
        if not item:
            raise HTTPException(404, "公告不存在")
        return item

    if cfg.static_dir.is_dir():
        assets = cfg.static_dir / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

    admin_paths = {"admin", "admin/", "admin/login", "admin/announcements", "admin/players", "admin/services"}
    if parcels is not None:
        admin_paths.add("admin/parcels")
    if gigantic is not None:
        admin_paths.add("admin/gigantic")

    @app.get("/{path:path}")
    def frontend(path: str):
        if path.startswith("portal-api/"):
            raise HTTPException(404, "网页接口不存在")
        if path in {"favicon.svg", "robots.txt"}:
            target = cfg.static_dir / path
            if target.is_file():
                return FileResponse(target)
        if path and path not in admin_paths:
            if not re.fullmatch(r"news/[0-9]+", path) and path != "news":
                raise HTTPException(404, "页面不存在")
        index = cfg.static_dir / "index.html"
        if not index.is_file():
            raise HTTPException(503, "请先构建 portal/web 前端")
        return FileResponse(index)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="Local-only preview login; separate content database")
    parser.add_argument("--local-parcels", action="store_true", help="Enable local test parcel issuance")
    parser.add_argument("--local-gigantic", action="store_true", help="Enable local-test giant schedule control")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18100)
    parser.add_argument("--hash-password", action="store_true")
    args = parser.parse_args()
    if args.hash_password:
        password = getpass.getpass("Admin password (at least 12 characters): ")
        if len(password) < 12:
            parser.error("Use at least 12 characters")
        print(password_hash(password))
        return
    if args.preview and args.host not in {"127.0.0.1", "::1", "localhost"}:
        parser.error("--preview can only bind to loopback")
    if args.local_parcels and not args.preview:
        parser.error("--local-parcels requires --preview")
    if args.local_gigantic and (not args.preview or args.host not in {"127.0.0.1", "::1", "localhost"}):
        parser.error("--local-gigantic requires --preview and loopback binding")
    import uvicorn
    uvicorn.run(create_app(PortalConfig.environment(preview=args.preview, local_parcels=args.local_parcels,
                                                  local_gigantic=args.local_gigantic)), host=args.host,
                port=args.port, workers=1, proxy_headers=False, access_log=False,
                limit_concurrency=24, backlog=32)


if __name__ == "__main__":
    main()

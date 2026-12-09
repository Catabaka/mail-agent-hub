"""应用入口：``python -m backend.main``（只监听 127.0.0.1）。"""

from __future__ import annotations

import contextlib
import logging
import os
from pathlib import Path
from typing import AsyncIterator, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match, Mount
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.agent import lifecycle, llm, pipeline
from backend.agent.router import router as agent_router
from backend.db import APP_ROOT, active_workspace, use_workspace
from backend.mail import hooks
from backend.mail.router import router as mail_router
from backend.schemas import CONTRACT_VERSION, ApiError, ErrorCode, Health

logger = logging.getLogger(__name__)

VERSION = "0.1.0"
HOST = "127.0.0.1"
ENV_PORT = "MAILAGENT_API_PORT"
DEFAULT_PORT = 8000
DEV_PORT = 5173  # 前端开发服务器
LOCAL_HOSTS = ("127.0.0.1", "localhost")
ENV_FRONTEND_DIST = "MAILAGENT_FRONTEND_DIST"  # 测试/自定义部署：指向另一份前端构建目录
FRONTEND_DIST = APP_ROOT / "frontend" / "dist"

def resolve_frontend_dist() -> Path:
    override = os.environ.get(ENV_FRONTEND_DIST, "").strip()
    return Path(override) if override else FRONTEND_DIST
SHUTDOWN_TIMEOUT = 10

def api_port() -> int:
    try:
        port = int(os.environ.get(ENV_PORT, ""))
    except ValueError:
        return DEFAULT_PORT
    return port if 0 < port < 65536 else DEFAULT_PORT

def _origins(ports: set[int]) -> set[str]:
    return {f"http://{host}:{port}" for host in LOCAL_HOSTS for port in ports}

def _error(error: ApiError) -> JSONResponse:
    return JSONResponse(error.to_response().model_dump(mode="json"), status_code=error.status_code)

class LocalOnlyMiddleware:
    """校验 Host 与 Origin（SPEC §3.5）：挡住 DNS rebinding 和网页对本地接口的跨站请求。"""

    def __init__(self, app: ASGIApp, port: int):
        self.app = app
        self.port = port

    def _allowed(self, scope: Scope) -> bool:
        headers = Headers(scope=scope)
        hosts, origins = headers.getlist("host"), headers.getlist("origin")
        if len(hosts) != 1 or len(origins) > 1:
            return False
        try:
            host = urlsplit("//" + hosts[0])
            if host.hostname not in LOCAL_HOSTS or host.username is not None or host.path or host.query or host.fragment:
                return False
            _ = host.port  # Reject malformed port syntax.
        except ValueError:
            return False
        if not origins:
            return True
        server = scope.get("server")
        ports = {self.port, DEV_PORT}
        if server and server[1]:
            ports.add(server[1])  # 实际监听端口
        return origins[0] in _origins(ports)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
        elif scope["type"] == "http" and self._allowed(scope):
            with use_workspace(active_workspace()):
                await self.app(scope, receive, send)
        elif scope["type"] == "http":
            await _error(ApiError(ErrorCode.FORBIDDEN_ORIGIN, "只接受来自本机界面的请求"))(scope, receive, send)
        else:  # 没有 websocket 接口
            await send({"type": "websocket.close", "code": 1008})

def _install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return _error(exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errors = [  # 不回显输入值：请求里可能有授权码或 API Key
            {"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": str(e.get("type", ""))}
            for e in exc.errors()
        ]
        return _error(ApiError(ErrorCode.VALIDATION_ERROR, "请求参数不合法", {"errors": errors}))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            return _error(ApiError(ErrorCode.NOT_FOUND, "接口不存在"))
        if exc.status_code == 405:
            response = _error(ApiError(ErrorCode.METHOD_NOT_ALLOWED, "不支持该请求方法"))
            response.headers.update(exc.headers or {})
            return response
        if exc.status_code < 500:
            return _error(ApiError(ErrorCode.VALIDATION_ERROR, "请求无法解析", {"errors": []}))
        return _error(ApiError(ErrorCode.INTERNAL_ERROR, "服务内部错误"))

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logger.error("未处理的异常: %s %s", request.method, request.url.path, exc_info=exc)
        return _error(ApiError(ErrorCode.INTERNAL_ERROR, "服务内部错误"))

class _FrontendFiles(StaticFiles):
    """单页应用：不带扩展名的未知路径回落到 index.html。"""

    async def get_response(self, path: str, scope: Scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or Path(path).suffix:
                raise
            return await super().get_response("index.html", scope)

class _FrontendMount(Mount):
    """不接管 /api 下的任何路径，让它们照常返回 404 / 405 错误体。"""

    def matches(self, scope: Scope):
        path = scope.get("path", "")
        if path == "/api" or path.startswith("/api/"):
            return Match.NONE, {}
        return super().matches(scope)

@contextlib.asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    await lifecycle.startup()
    hooks.set_post_ingest_hook(pipeline.classify_emails)  # 新邮件入库后自动分类
    try:
        yield
    finally:
        hooks.set_post_ingest_hook(None)
        await lifecycle.shutdown()

def create_app(frontend_dist: Optional[Path] = None) -> FastAPI:
    port = api_port()
    app = FastAPI(title="MailAgent Hub", version=VERSION, lifespan=_lifespan, docs_url=None, redoc_url=None)
    _install_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(_origins({port, DEV_PORT})),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
        expose_headers=["Content-Disposition"],
    )
    app.add_middleware(LocalOnlyMiddleware, port=port)  # 后添加者在最外层

    @app.get("/api/health", response_model=Health)
    def health():
        return Health(
            status="ok",
            version=VERSION,
            contract_version=CONTRACT_VERSION,
            workspace=active_workspace(),
            llm_configured=llm.load_config().configured,
        )

    app.include_router(mail_router)
    app.include_router(agent_router)

    dist = frontend_dist or resolve_frontend_dist()
    if (dist / "index.html").is_file():
        app.router.routes.append(_FrontendMount("/", app=_FrontendFiles(directory=dist, html=True), name="frontend"))
    return app

app = create_app()

def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore"):  # 它们会把完整请求 URL 写进日志：远程 MCP 的 URL 里可能带令牌
        logging.getLogger(noisy).setLevel(logging.WARNING)
    uvicorn.run(app, host=HOST, port=api_port(), timeout_graceful_shutdown=SHUTDOWN_TIMEOUT)

if __name__ == "__main__":
    main()

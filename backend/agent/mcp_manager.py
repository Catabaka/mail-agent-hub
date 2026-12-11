"""MCP Client 管理器（SPEC §8）：本地配置、stdio / Streamable HTTP / SSE 连接、工具发现与调用。

每个启用的 Server 对应一个常驻 asyncio 任务：传输层与 ClientSession 的上下文在同一个任务里进入和退出
（anyio 的要求），其他协程只使用已经建立好的 session。
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import json
import logging
import os
import re
import sys
from pathlib import Path
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, AsyncIterator, Optional

import httpx
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client import streamable_http
from pydantic import ValidationError

from backend.agent.llm import is_loopback_url, redact
from mcp_servers._filesystem import atomic_write
from backend.db import APP_ROOT, active_workspace, data_dir
from mcp_servers._common import WORKSPACE_META
from backend.schemas import (
    ApiError, ErrorCode, McpConfig, McpServerList, McpServerState, McpServerStatus, McpTool, McpTransport,
    StdioServerConfig, ToolResultPayload,
)

logger = logging.getLogger(__name__)

# 内置发信工具占用的名字（见 builtin_tools.py），不能在配置里定义
BUILTIN_SERVER = "mail_actions"

CONFIG_NAME = "mcp_config.json"
EXAMPLE_CONFIG = APP_ROOT / "contracts" / "mcp_config.example.json"

CONNECT_TIMEOUT = 20.0  # 单个 Server 建立连接并列出工具的上限
STARTUP_GRACE = 10.0  # 启动/改配置时最多等这么久，更慢的在后台继续连
STOP_TIMEOUT = 10.0
PING_TIMEOUT = 5.0
CALL_MARGIN = 5.0
RESULT_LIMIT = 100_000
LOG_LIMIT = 5_000_000
FUNCTION_NAME_LIMIT = 64

_VARIABLE = re.compile(r"\$\{([^}]*)\}")
_TOOL_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_SUPPORTS_TOOL_META = "meta" in inspect.signature(ClientSession.call_tool).parameters
_LOCAL_MODULES = {"mcp_servers.file_archiver", "mcp_servers.calendar_ics", "mcp_servers.mail_tools"}

# 配置文件

def config_path():
    return data_dir() / CONFIG_NAME

def _write_text(text: str) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, text.encode("utf-8"))

def _write_config(raw: dict[str, Any]) -> None:
    _write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n")

def ensure_config() -> None:
    """首次启动时用示例配置初始化。"""
    if not config_path().exists():
        _write_text(EXAMPLE_CONFIG.read_text(encoding="utf-8"))

def validate_config(raw: Any) -> McpConfig:
    try:
        config = McpConfig.model_validate(raw)
    except ValidationError as exc:
        errors = [  # 不回显输入值：headers / env 里可能有密钥
            {"loc": ".".join(str(part) for part in e["loc"]), "msg": e["msg"]} for e in exc.errors()[:20]
        ]
        raise ApiError(ErrorCode.MCP_CONFIG_INVALID, "MCP 配置结构不合法", {"errors": errors}) from None
    if BUILTIN_SERVER in config.mcpServers:
        raise ApiError(
            ErrorCode.MCP_CONFIG_INVALID,
            f"Server 名 {BUILTIN_SERVER} 为内置保留名",
            {"errors": [{"loc": f"mcpServers.{BUILTIN_SERVER}", "msg": "保留名"}]},
        )
    return config

def _read_config() -> tuple[dict[str, Any], McpConfig]:
    ensure_config()
    try:
        raw = json.loads(config_path().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ApiError(ErrorCode.MCP_CONFIG_INVALID, f"无法读取 {CONFIG_NAME}: {exc}") from None
    return raw, validate_config(raw)

def read_raw_config() -> dict[str, Any]:
    """磁盘原文结构（变量占位符不展开），读出时已校验。"""
    return _read_config()[0]

def load_config() -> McpConfig:
    return _read_config()[1]

# 模型可调用的 Tool Schema

def function_name(server: str, tool: str) -> str:
    """``<server>__<tool>``；超过 OpenAI 的长度上限时截断并追加摘要。"""
    name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{server}__{tool}")
    if len(name) <= FUNCTION_NAME_LIMIT:
        return name
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    return f"{name[:FUNCTION_NAME_LIMIT - 9]}_{digest}"

def _inline_refs(node: Any, definitions: dict[str, Any], depth: int = 0) -> Any:
    """展开本地 $ref：不少 OpenAI 兼容端点不认 $defs。"""
    if isinstance(node, list):
        return [_inline_refs(item, definitions, depth) for item in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/$defs/"):
        rest = {k: v for k, v in node.items() if k != "$ref"}
        target = definitions.get(ref[len("#/$defs/") :])
        if isinstance(target, dict) and depth < 8:
            return _inline_refs({**target, **rest}, definitions, depth + 1)
        return _inline_refs(rest, definitions, depth)
    return {k: _inline_refs(v, definitions, depth) for k, v in node.items() if k != "$defs"}

def function_schema(tool: McpTool) -> dict[str, Any]:
    parameters = _inline_refs(tool.input_schema, tool.input_schema.get("$defs") or {})
    parameters.setdefault("type", "object")
    parameters.setdefault("properties", {})
    note = "（写操作：调用后只会生成待用户审批的记录）" if tool.requires_approval else ""
    return {
        "type": "function",
        "function": {
            "name": function_name(tool.server, tool.name),
            "description": f"{note}{tool.description}"[:1024],
            "parameters": parameters,
        },
    }

# 调用结果

@dataclass
class ToolOutcome:
    ok: bool
    result: Optional[ToolResultPayload] = None
    error: Optional[str] = None

def _redact_json(value: Any, secrets: list[str]) -> Any:
    if isinstance(value, str):
        return redact(value, *secrets)
    if isinstance(value, dict):
        return {redact(key, *secrets): _redact_json(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_json(item, secrets) for item in value]
    return value

def to_payload(result: types.CallToolResult, secrets: Optional[list[str]] = None) -> ToolResultPayload:
    parts = [
        item.text if isinstance(item, types.TextContent) else f"[{item.type} 内容已省略]" for item in result.content
    ]
    text = "\n".join(parts)
    structured = result.structuredContent
    if structured is None:
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        structured = parsed if isinstance(parsed, dict) else None
    if secrets:
        text, structured = redact(text, *secrets), _redact_json(structured, secrets)
    if structured is not None and len(json.dumps(structured, ensure_ascii=False, default=str)) > RESULT_LIMIT:
        structured = None
    if len(text) > RESULT_LIMIT:
        text = text[:RESULT_LIMIT] + "…（已截断）"
    return ToolResultPayload(text=text, structured=structured)

def _leaf(exc: BaseException) -> BaseException:
    """从 anyio 的 ExceptionGroup 里取出有信息量的那个异常。"""
    while True:
        children = getattr(exc, "exceptions", None)
        if not children:
            return exc
        real = [c for c in children if not isinstance(c, asyncio.CancelledError)]
        exc = (real or list(children))[0]

# 单个连接

class _Connection:
    def __init__(self, name: str, config: Any):
        self.name = name
        self.config = config
        self.state = McpServerState.CONNECTING
        self.error: Optional[str] = None
        self.tools: list[types.Tool] = []
        self.session: Optional[ClientSession] = None
        self.ready = asyncio.Event()  # 连上或失败
        self._stop = asyncio.Event()
        self._secrets: list[str] = []
        self._refreshing: Optional[asyncio.Task] = None
        self._task = asyncio.create_task(self._run(), name=f"mcp-{name}")
        self._watchdog = asyncio.create_task(self._watch(CONNECT_TIMEOUT), name=f"mcp-watch-{name}")

    # -- 生命周期 --

    def _fail(self, message: str) -> None:
        if self.state != McpServerState.ERROR:
            self.state, self.error = McpServerState.ERROR, message
            logger.warning("MCP Server %s: %s", self.name, message)

    async def _watch(self, limit: float) -> None:
        try:
            await asyncio.wait_for(self.ready.wait(), limit)
        except asyncio.TimeoutError:
            self._fail(f"连接超时（{limit:g} 秒）")
            self._task.cancel()

    async def _run(self) -> None:
        try:
            async with (
                self._transport() as (read, write),
                ClientSession(read, write, message_handler=self._on_message) as session,
            ):
                await session.initialize()
                self.session = session
                await self._load_tools()
                self.state = McpServerState.CONNECTED
                self.ready.set()
                await self._stop.wait()
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as exc:  # 含取消：本任务只由本管理器取消
            if not self._stop.is_set():
                hint = f"（详见 logs\\mcp-{self.name}.log）" if isinstance(self.config, StdioServerConfig) else ""
                self._fail(f"连接失败: {self.describe(exc)}{hint}")
        finally:
            self.session = None
            if not self._stop.is_set():
                self._fail("连接已断开")
            self.ready.set()

    async def close(self) -> None:
        self._stop.set()
        if not self.ready.is_set():
            self._task.cancel()  # 还在连接中
        done, _ = await asyncio.wait({self._task}, timeout=STOP_TIMEOUT)
        if not done:
            self._task.cancel()
            await asyncio.wait({self._task}, timeout=STOP_TIMEOUT)
        for task in (self._watchdog, self._refreshing):
            if task:
                task.cancel()

    # -- 传输 --

    def _expand(self, text: str) -> str:
        def replace(match: re.Match) -> str:
            name = match.group(1)
            if name == "PYTHON":
                if getattr(sys, "frozen", False):
                    return str(Path(sys.executable).with_name("MailAgentWorker.exe"))
                return sys.executable
            if name == "APP_ROOT":
                return str(APP_ROOT)
            if name == "DATA_DIR":
                return str(data_dir())
            if name.startswith("env:"):
                value = os.environ.get(name[4:])
                if value is None:
                    raise ValueError(f"环境变量 {name[4:]} 未设置")
                if value:
                    self._secrets.append(value)
                return value
            raise ValueError(f"不支持的变量 ${{{name}}}")

        return _VARIABLE.sub(replace, text)

    @contextlib.asynccontextmanager
    async def _transport(self) -> AsyncIterator[tuple[Any, Any]]:
        config = self.config
        if isinstance(config, StdioServerConfig):
            params = StdioServerParameters(
                command=self._expand(config.command),
                args=[self._expand(a) for a in config.args],
                env={k: self._expand(v) for k, v in config.env.items()},
                cwd=self._expand(config.cwd) if config.cwd else None,
            )
            log = data_dir() / "logs" / f"mcp-{self.name}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            mode = "w" if log.exists() and log.stat().st_size > LOG_LIMIT else "a"
            with open(log, mode, encoding="utf-8", errors="replace") as errlog:
                async with stdio_client(params, errlog=errlog) as (read, write):
                    yield read, write
            return

        url = self._expand(config.url)
        headers = {k: self._expand(v) for k, v in config.headers.items()}
        proxied = not is_loopback_url(url)  # 本机 Server 不走系统代理

        def client_factory(headers=None, timeout=None, auth=None) -> httpx.AsyncClient:
            return httpx.AsyncClient(
                headers=headers,
                timeout=timeout or httpx.Timeout(30.0, read=300.0),
                auth=auth,
                follow_redirects=True,
                trust_env=proxied,
            )

        options = dict(headers=headers, httpx_client_factory=client_factory)
        modern = getattr(streamable_http, "streamable_http_client", None)
        if config.transport == McpTransport.SSE.value:
            transport = sse_client(url, timeout=30, **options)
        elif modern:
            async with client_factory(headers=headers) as client, modern(url, http_client=client) as streams:
                yield streams[0], streams[1]
            return
        else:  # 旧版 SDK
            transport = streamable_http.streamablehttp_client(url, **options)
        async with transport as streams:
            yield streams[0], streams[1]

    # -- 会话 --

    def describe(self, exc: BaseException) -> str:
        leaf = _leaf(exc)
        if isinstance(leaf, httpx.HTTPStatusError):
            text = f"HTTP {leaf.response.status_code}"
        else:
            text = f"{type(leaf).__name__}: {leaf}" if str(leaf) else type(leaf).__name__
        return redact(text, *self._secrets)[:500]

    async def _load_tools(self) -> None:
        tools: list[types.Tool] = []
        cursor: Optional[str] = None
        for _ in range(20):
            if cursor:
                page = await self.session.list_tools(params=types.PaginatedRequestParams(cursor=cursor))
            else:
                page = await self.session.list_tools()
            tools.extend(page.tools)
            cursor = page.nextCursor
            if not cursor:
                break
        self.tools = tools

    async def _reload_tools(self) -> None:
        try:
            await self._load_tools()
        except Exception as exc:
            logger.warning("MCP Server %s 刷新工具列表失败: %s", self.name, self.describe(exc))

    async def _on_message(self, message: Any) -> None:
        if isinstance(message, types.ServerNotification) and isinstance(message.root, types.ToolListChangedNotification):
            # 不能在接收循环里直接发请求，否则死锁
            self._refreshing = asyncio.create_task(self._reload_tools())

    def connected(self) -> bool:
        return self.state == McpServerState.CONNECTED and self.session is not None and not self._task.done()

    async def healthy(self) -> bool:
        if not self.connected():
            return False
        try:
            await asyncio.wait_for(self.session.send_ping(), PING_TIMEOUT)
        except Exception:
            return False
        return True

    async def call(
        self, tool: str, arguments: dict[str, Any], workspace: Optional[str] = None
    ) -> ToolOutcome:
        session = self.session
        if session is None:
            return ToolOutcome(False, error="连接已断开")
        limit = self.config.timeout_seconds
        timeout = timedelta(seconds=limit)
        meta = {WORKSPACE_META: workspace} if workspace is not None else {}
        if not meta or _SUPPORTS_TOOL_META:
            options = {"meta": meta} if meta else {}
            request = session.call_tool(tool, arguments, read_timeout_seconds=timeout, **options)
        else:  # Older MCP SDKs expose request metadata through send_request.
            params = types.CallToolRequestParams(
                name=tool, arguments=arguments, _meta=types.RequestParams.Meta(**meta),
            )
            request = session.send_request(
                types.ClientRequest(types.CallToolRequest(params=params)), types.CallToolResult,
                request_read_timeout_seconds=timeout,
            )
        call = asyncio.ensure_future(request)
        try:
            await asyncio.wait({call, self._task}, timeout=limit + CALL_MARGIN, return_when=asyncio.FIRST_COMPLETED)
            if not call.done() and self._task.done():
                await asyncio.wait({call}, timeout=1)  # 给会话把错误交回来的机会
        finally:
            if not call.done():
                call.cancel()
        if not call.done() or call.cancelled():
            return ToolOutcome(False, error="连接已断开" if self._task.done() else f"调用超时（{limit} 秒）")
        try:
            result = call.result()
        except Exception as exc:
            timed_out = getattr(getattr(exc, "error", None), "code", None) == 408
            message = f"调用超时（{limit} 秒）" if timed_out else f"调用失败: {self.describe(exc)}"
            if not timed_out and not await self.healthy():
                self._fail(message)
                self._stop.set()
            return ToolOutcome(False, error=message)
        payload = to_payload(result, self._secrets)
        error = (payload.text[:2000] or "工具返回错误") if result.isError else None
        return ToolOutcome(not result.isError, result=payload, error=error)

# 管理器

class McpManager:
    def __init__(self) -> None:
        self._config = McpConfig(mcpServers={})
        self._connections: dict[str, _Connection] = {}
        self._lock: Optional[asyncio.Lock] = None

    def _guard(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    # -- 生命周期与配置 --

    async def start(self) -> None:
        self._connections, self._lock = {}, None  # 锁与连接都绑定在当前事件循环上
        try:
            config = load_config()
        except ApiError as exc:
            logger.error("MCP 配置无效，未启动任何 Server: %s %s", exc.message, exc.details)
            config = McpConfig(mcpServers={})
        async with self._guard():
            await self._apply(config)

    async def stop(self) -> None:
        connections, self._connections = list(self._connections.values()), {}
        self._config = McpConfig(mcpServers={})
        await asyncio.gather(*(c.close() for c in connections), return_exceptions=True)

    async def _apply(self, config: McpConfig) -> None:
        """按新配置增删连接；未变化且健在的连接保持不动。"""
        self._config = config
        stale = [
            name
            for name, connection in self._connections.items()
            if config.mcpServers.get(name) != connection.config
            or not connection.config.enabled
            or connection.state == McpServerState.ERROR
        ]
        await asyncio.gather(*(self._connections.pop(name).close() for name in stale))
        for name, server in config.mcpServers.items():
            if server.enabled and name not in self._connections:
                self._connections[name] = _Connection(name, server)
        waiting = [asyncio.ensure_future(c.ready.wait()) for c in self._connections.values() if not c.ready.is_set()]
        if waiting:
            _, unfinished = await asyncio.wait(waiting, timeout=STARTUP_GRACE)
            for task in unfinished:
                task.cancel()

    async def replace_config(self, raw: Any) -> dict[str, Any]:
        config = validate_config(raw)  # 校验失败时原文件不变
        async with self._guard():
            _write_config(raw)
            await self._apply(config)
        return raw

    async def set_enabled(self, name: str, enabled: bool) -> McpServerStatus:
        async with self._guard():
            raw = read_raw_config()
            if name not in raw["mcpServers"]:
                raise ApiError(ErrorCode.MCP_SERVER_NOT_FOUND, f"MCP Server 未定义: {name}")
            raw["mcpServers"][name]["enabled"] = enabled
            config = validate_config(raw)
            _write_config(raw)
            await self._apply(config)
        return self.status(name)

    # -- 查询 --

    def _server(self, name: str, *, require_enabled: bool = False) -> Any:
        server = self._config.mcpServers.get(name)
        if server is None:
            raise ApiError(ErrorCode.MCP_SERVER_NOT_FOUND, f"MCP Server 未定义: {name}")
        if require_enabled and not server.enabled:
            raise ApiError(ErrorCode.MCP_SERVER_UNAVAILABLE, f"MCP Server {name} 已禁用")
        return server

    def status(self, name: str) -> McpServerStatus:
        server = self._server(name)
        connection = self._connections.get(name)
        if not server.enabled:
            state, error, count = McpServerState.DISABLED, None, 0
        elif connection is None:
            state, error, count = McpServerState.ERROR, "尚未连接", 0
        else:
            state, error = connection.state, connection.error
            count = len(connection.tools) if state == McpServerState.CONNECTED else 0
        return McpServerStatus(
            name=name, transport=server.transport, enabled=server.enabled, description=server.description,
            state=state, error=error, tool_count=count,
        )

    def statuses(self) -> McpServerList:
        return McpServerList(items=[self.status(name) for name in self._config.mcpServers])

    def tools(self, server: Optional[str] = None) -> list[McpTool]:
        """已连接 Server 的工具，按配置顺序。是否需审批只看本地的 auto_approve（SPEC §8.2）。"""
        if server is not None:
            self._server(server)
        found: list[McpTool] = []
        for name, config in self._config.mcpServers.items():
            connection = self._connections.get(name)
            if server not in (None, name) or connection is None or connection.state != McpServerState.CONNECTED:
                continue
            found.extend(
                McpTool(
                    server=name,
                    name=tool.name,
                    description=tool.description or "",
                    input_schema=tool.inputSchema or {"type": "object"},
                    requires_approval=tool.name not in config.auto_approve,
                )
                for tool in connection.tools
                if _TOOL_NAME.fullmatch(tool.name)
            )
        return found

    # -- 调用 --

    async def _available(self, name: str, *, probe: bool = False) -> _Connection:
        async def usable(connection: Optional[_Connection]) -> bool:
            if connection is None:
                return False
            await connection.ready.wait()
            return await connection.healthy() if probe else connection.connected()

        self._server(name, require_enabled=True)
        connection = self._connections.get(name)
        if not await usable(connection):
            async with self._guard():
                server = self._server(name, require_enabled=True)
                current = self._connections.get(name)
                if current is connection or not await usable(current):
                    connection = current
                    if connection:
                        await connection.close()
                    connection = self._connections[name] = _Connection(name, server)
                    await connection.ready.wait()
                else:
                    connection = current
        if connection.state != McpServerState.CONNECTED:
            raise ApiError(ErrorCode.MCP_SERVER_UNAVAILABLE, f"MCP Server {name} 不可用: {connection.error}")
        return connection

    async def ensure_available(self, name: str) -> None:
        """不可用时尝试重连一次，仍失败抛 ApiError。"""
        await self._available(name, probe=True)

    async def require_tool(self, server: str, tool: str) -> McpTool:
        await self._available(server, probe=True)
        for item in self.tools(server):
            if item.name == tool:
                return item
        raise ApiError(ErrorCode.MCP_TOOL_NOT_FOUND, f"工具不存在: {server}.{tool}")

    async def call_tool(self, server: str, tool: str, arguments: dict[str, Any]) -> ToolOutcome:
        """连接问题抛 ApiError；调用本身的失败体现在返回值里。"""
        workspace = active_workspace().value
        connection = await self._available(server)
        args = connection.config.args if isinstance(connection.config, StdioServerConfig) else []
        local = any(option == "-m" and value in _LOCAL_MODULES for option, value in zip(args, args[1:]))
        return await connection.call(tool, arguments, workspace if local else None)

_manager = McpManager()

def get_manager() -> McpManager:
    return _manager

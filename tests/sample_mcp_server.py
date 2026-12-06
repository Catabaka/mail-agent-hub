"""测试用 MCP Server：可用 stdio、Streamable HTTP 或 SSE 启动。

设置环境变量 SAMPLE_TOKEN 后，HTTP/SSE 传输要求匹配的 Bearer 头。
"""

from __future__ import annotations

import argparse
import asyncio
import os

from mcp.server.fastmcp import FastMCP


def build(port: int) -> FastMCP:
    server = FastMCP("sample", host="127.0.0.1", port=port, log_level="ERROR")

    @server.tool()
    def echo(text: str) -> dict:
        """原样返回文本"""
        return {"echo": text, "pid": os.getpid()}

    @server.tool()
    async def slow(seconds: float) -> dict:
        """睡一会儿再返回"""
        await asyncio.sleep(seconds)
        return {"slept": seconds}

    @server.tool()
    def boom() -> dict:
        """总是报错"""
        raise ValueError("样例工具故意失败")

    @server.tool()
    def die() -> dict:
        """进程直接退出"""
        os._exit(7)

    return server


def _require_token(app, token: str):
    expected = f"Bearer {token}".encode()

    async def guarded(scope, receive, send):
        if scope["type"] == "http" and dict(scope["headers"]).get(b"authorization") != expected:
            await send({"type": "http.response.start", "status": 401, "headers": []})
            await send({"type": "http.response.body", "body": b"unauthorized"})
            return
        await app(scope, receive, send)

    return guarded


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--transport", choices=("stdio", "http", "sse"), default="stdio")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    server = build(args.port)
    if args.transport == "stdio":
        server.run()
        return
    import uvicorn

    app = server.streamable_http_app() if args.transport == "http" else server.sse_app()
    token = os.environ.get("SAMPLE_TOKEN")
    uvicorn.run(
        _require_token(app, token) if token else app,
        host="127.0.0.1",
        port=args.port,
        log_level="error",
        timeout_graceful_shutdown=1,
    )


if __name__ == "__main__":
    main()

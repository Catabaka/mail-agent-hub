"""本地假的 OpenAI 兼容端点：按测试给定的脚本回复（含 SSE 流式、推理片段、tool_calls、错误码）。"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional, Union


@dataclass
class Reply:
    content: str = ""
    reasoning: str = ""
    tool_calls: list[tuple[str, Union[dict, str]]] = field(default_factory=list)  # (函数名, 参数)
    status: int = 200
    error: str = ""


Handler = Callable[[dict[str, Any]], Reply]


def _pieces(text: str, count: int = 3) -> list[str]:
    size = max(1, -(-len(text) // count))
    return [text[i : i + size] for i in range(0, len(text), size)]


class FakeLLM:
    def __init__(self, handler: Optional[Handler] = None):
        self.handler = handler
        self.script: list[Reply] = []
        self.requests: list[dict[str, Any]] = []
        self.authorizations: list[str] = []
        self._lock = threading.Lock()
        owner = self

        class _Request(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                reply = owner._next(body, self.headers.get("Authorization", ""))
                try:
                    if reply.status != 200:
                        self._json(reply.status, {"error": {"message": reply.error or "error"}})
                    elif body.get("stream"):
                        self._stream(reply)
                    else:
                        message = {"role": "assistant", "content": reply.content}
                        choice = {"index": 0, "message": message, "finish_reason": "stop"}
                        self._json(200, {"id": "x", "object": "chat.completion", "created": 0,
                                         "model": body["model"], "choices": [choice]})
                except (BrokenPipeError, ConnectionError):
                    pass

            def _json(self, status: int, payload: dict) -> None:
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _chunk(self, delta: dict, finish: Optional[str] = None) -> None:
                chunk = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "mock-model",
                         "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()

            def _stream(self, reply: Reply) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self._chunk({"role": "assistant"})
                for piece in _pieces(reply.reasoning):
                    self._chunk({"reasoning_content": piece})
                for piece in _pieces(reply.content):
                    self._chunk({"content": piece})
                for index, (name, arguments) in enumerate(reply.tool_calls):
                    raw = arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)
                    head = {"index": index, "id": f"tc_{len(owner.requests)}_{index}", "type": "function",
                            "function": {"name": name, "arguments": ""}}
                    self._chunk({"tool_calls": [head]})
                    for piece in _pieces(raw):
                        self._chunk({"tool_calls": [{"index": index, "function": {"arguments": piece}}]})
                self._chunk({}, "tool_calls" if reply.tool_calls else "stop")
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                self.close_connection = True

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Request)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"

    def _next(self, body: dict, authorization: str) -> Reply:
        with self._lock:
            self.requests.append(body)
            self.authorizations.append(authorization)
            if self.script:
                return self.script.pop(0)
        if self.handler:
            return self.handler(body)
        return Reply(status=500, error="脚本已用完")

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

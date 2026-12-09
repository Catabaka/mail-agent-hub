"""OpenAI-compatible 端点封装：配置读取、超时、重试与 JSON 容错（SPEC §3.2、§3.4、§5.1）。

配置来源（逐字段，环境变量优先）：
- 环境变量 ``MAILAGENT_LLM_BASE_URL`` / ``MAILAGENT_LLM_API_KEY`` / ``MAILAGENT_LLM_MODEL``
- ``<DATA_DIR>\\settings.json`` 的 ``llm`` 段。手工写入的明文 ``api_key`` 会在首次读取时
  用 DPAPI 加密并改写为 ``api_key_dpapi``。
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional, TypeVar, Union
from urllib.parse import urlsplit

import httpx
import openai
from pydantic import SecretStr
from mcp_servers._filesystem import atomic_write

from backend.db import data_dir, dpapi
from backend.schemas import ApiError, ErrorCode, LLMConfigSource, LLMModel, LLMSettings, LLMSettingsUpdate, LLMTestResult

logger = logging.getLogger(__name__)

ENV_BASE_URL = "MAILAGENT_LLM_BASE_URL"
ENV_API_KEY = "MAILAGENT_LLM_API_KEY"
ENV_MODEL = "MAILAGENT_LLM_MODEL"
ENV_TIMEOUT = "MAILAGENT_LLM_TIMEOUT"

DEFAULT_TIMEOUT = 60.0
MAX_ATTEMPTS = 3
RETRY_DELAYS = (0.5, 1.5)
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_settings_lock = threading.Lock()

T = TypeVar("T")

class LLMError(Exception):
    """调用 LLM 失败。消息可展示给用户，不包含凭证。"""

    def __init__(self, message: str, *, fatal: bool = False, unreachable: bool = False):
        super().__init__(message)
        self.fatal = fatal  # 鉴权或地址错误：同一批次内再试也没有意义
        self.unreachable = unreachable  # 连不上或超时

# 配置

@dataclass(frozen=True)
class LLMConfig:
    base_url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = field(default=None, repr=False)
    send_attachment_text: bool = False
    source: LLMConfigSource = LLMConfigSource.NONE
    timeout: float = DEFAULT_TIMEOUT

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model and self.api_key)

    def public(self) -> LLMSettings:
        return LLMSettings(
            base_url=self.base_url,
            model=self.model,
            api_key_set=bool(self.api_key),
            configured=self.configured,
            source=self.source,
            send_attachment_text=self.send_attachment_text,
        )

def settings_path() -> Path:
    return data_dir() / "settings.json"

def _read_document() -> dict[str, Any]:
    try:
        document = json.loads(settings_path().read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.warning("settings.json 无法解析，按未配置处理: %s", settings_path())
        return {}
    return document if isinstance(document, dict) else {}

def _write_document(document: dict[str, Any]) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

def _encrypt(secret: str) -> str:
    return base64.b64encode(dpapi.protect(secret)).decode("ascii")

def _decrypt(blob: str) -> Optional[str]:
    try:
        return dpapi.unprotect(base64.b64decode(blob))
    except (OSError, ValueError, RuntimeError):
        logger.warning("无法解密已保存的 LLM API Key，请在设置中重新填写")
        return None

def _file_section() -> dict[str, Any]:
    with _settings_lock:
        document = _read_document()
        section = document.get("llm")
        if not isinstance(section, dict):
            return {}
        if "api_key" in section:  # 手工填写的明文密钥：立即加密落盘
            plain = section.pop("api_key")
            if isinstance(plain, str) and plain.strip():
                section["api_key_dpapi"] = _encrypt(plain.strip())
            _write_document(document)
        return dict(section)

def _text(value: Any) -> Optional[str]:
    return value.strip() if isinstance(value, str) and value.strip() else None

def _timeout() -> float:
    try:
        value = float(os.environ.get(ENV_TIMEOUT, ""))
    except ValueError:
        return DEFAULT_TIMEOUT
    return value if value > 0 else DEFAULT_TIMEOUT

def load_config() -> LLMConfig:
    section = _file_section()
    env = {
        "base_url": _text(os.environ.get(ENV_BASE_URL)),
        "model": _text(os.environ.get(ENV_MODEL)),
        "api_key": _text(os.environ.get(ENV_API_KEY)),
    }
    stored_key = _decrypt(section["api_key_dpapi"]) if section.get("api_key_dpapi") else None
    stored = {"base_url": _text(section.get("base_url")), "model": _text(section.get("model")), "api_key": stored_key}
    if any(env.values()):
        source = LLMConfigSource.ENV
    elif any(stored.values()):
        source = LLMConfigSource.FILE
    else:
        source = LLMConfigSource.NONE
    return LLMConfig(
        base_url=env["base_url"] or stored["base_url"],
        model=env["model"] or stored["model"],
        api_key=env["api_key"] or stored["api_key"],
        send_attachment_text=section.get("send_attachment_text") is True,
        source=source,
        timeout=_timeout(),
    )

def update_settings(update: LLMSettingsUpdate) -> LLMSettings:
    """整体替换；api_key 为 None 表示保留，空字符串表示清除。"""
    with _settings_lock:
        document = _read_document()
        previous = document.get("llm") if isinstance(document.get("llm"), dict) else {}
        section: dict[str, Any] = {
            "base_url": update.base_url,
            "model": _text(update.model),
            "send_attachment_text": update.send_attachment_text,
        }
        if update.api_key is None:
            if previous.get("api_key_dpapi"):
                section["api_key_dpapi"] = previous["api_key_dpapi"]
            elif _text(previous.get("api_key")):
                section["api_key_dpapi"] = _encrypt(previous["api_key"].strip())
        elif update.api_key.get_secret_value().strip():
            section["api_key_dpapi"] = _encrypt(update.api_key.get_secret_value().strip())
        document["llm"] = section
        _write_document(document)
    return load_config().public()

# 调用

def is_loopback_url(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host in _LOOPBACK or host.endswith(".localhost")

# 可用模型列表

MODELS_TIMEOUT = 15.0
MAX_MODELS_BYTES = 4 * 1024 * 1024
MAX_MODELS = 1000
_CHAT_PATH = re.compile(r"/chat/completions/?$", re.I)

def _endpoint(url: str) -> str:
    return _CHAT_PATH.sub("", url.strip()).rstrip("/")

def resolve_probe_credentials(base_url: Optional[str], api_key: Optional[SecretStr]) -> tuple[str, str]:
    """决定用哪个地址和 Key 去查模型列表。

    界面从不拿到已保存的 Key，所以留空表示沿用已保存的；但只在地址没变时才沿用，
    避免把旧服务商的 Key 发给用户刚换上的另一个地址。
    """
    saved = load_config()
    url = _endpoint(base_url or saved.base_url or "")
    if not url:
        raise ApiError(ErrorCode.LLM_NOT_CONFIGURED, "请先填写 Base URL")
    typed = (api_key.get_secret_value() if api_key else "").strip()
    if typed:
        return url, typed
    if saved.api_key:
        if _endpoint(saved.base_url or "").lower() == url.lower():
            return url, saved.api_key
        raise ApiError(ErrorCode.LLM_NOT_CONFIGURED, "Base URL 与已保存的不同，请重新填写这个服务商的 API Key")
    if is_loopback_url(url):  # 本机的 Ollama / vLLM 等通常不校验 Key
        return url, ""
    raise ApiError(ErrorCode.LLM_NOT_CONFIGURED, "请先填写 API Key")

def redact(text: str, *secrets: Optional[str]) -> str:
    for secret in sorted({value for value in secrets if value}, key=len, reverse=True):
        text = text.replace(secret, "***")
    return text

def _model_entries(payload: Any, api_key: str = "") -> list[LLMModel]:
    items = payload
    if isinstance(payload, dict):
        items = payload.get("data")
        if items is None:
            items = payload.get("models")
    if not isinstance(items, list):
        raise ApiError(ErrorCode.LLM_REQUEST_FAILED, "返回内容里没有可识别的模型列表，请检查 Base URL 是否填到 /v1 为止")
    models: dict[str, LLMModel] = {}
    for item in items:
        raw_id, owner = (item, None) if isinstance(item, str) else (None, None)
        if isinstance(item, dict):
            raw_id = next((item[k] for k in ("id", "model", "name") if isinstance(item.get(k), str)), None)
            owner = item.get("owned_by") if isinstance(item.get("owned_by"), str) else None
        model_id = redact(raw_id or "", api_key).strip()
        owner = redact(owner or "", api_key).strip()
        if model_id and len(model_id) <= 200 and model_id not in models:
            models[model_id] = LLMModel(id=model_id, owned_by=owner[:100] or None)
        if len(models) >= MAX_MODELS:
            break
    return sorted(models.values(), key=lambda m: (m.id.lower(), m.id))

def list_models(base_url: str, api_key: str, *, timeout: float = MODELS_TIMEOUT) -> list[LLMModel]:
    """GET {base_url}/models，兼容 OpenAI 协议及常见变体（data / models / 纯数组）。

    不跟随重定向（避免 Key 被带去别处）；错误信息里不含 Key。
    """
    url = f"{_endpoint(base_url)}/models"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    def failure(message: str) -> ApiError:
        return ApiError(ErrorCode.LLM_REQUEST_FAILED, redact(message, api_key))

    try:
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=not is_loopback_url(url)) as client:
            with client.stream("GET", url, headers=headers) as response:
                status = response.status_code
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > MAX_MODELS_BYTES:
                        raise failure("返回的数据过大，已放弃解析")
    except httpx.TimeoutException:
        raise failure(f"获取模型列表超时（{timeout:g} 秒）") from None
    except httpx.InvalidURL:
        raise failure("Base URL 格式不正确") from None
    except httpx.HTTPError:
        raise failure("无法连接该服务，请检查 Base URL 与网络") from None

    if status in (401, 403):
        raise failure(f"鉴权失败（HTTP {status}），请检查 API Key")
    if status in (404, 405, 501):
        raise failure(f"该服务没有提供模型列表接口（HTTP {status}），请手动填写模型名称")
    if 300 <= status < 400:
        raise failure(f"服务返回了重定向（HTTP {status}），请检查 Base URL 是否填写完整")
    if status >= 400:
        detail = " ".join(redact(body.decode("utf-8", "replace"), api_key).split())
        raise failure(f"服务返回 HTTP {status}" + (f": {detail[:160]}" if detail else ""))
    try:
        payload = json.loads(bytes(body).decode("utf-8-sig"))
    except ValueError:
        raise failure("返回的内容不是 JSON，请检查 Base URL 是否填到 /v1 为止") from None
    return _model_entries(payload, api_key)

# 工具调用检测
# 有些中转端点 / 模型会直接忽略 tools 参数（只当聊天回复），Agent 就读不到邮件。
# 这里用一个假工具发一次最小请求，看模型会不会真的发起调用。

TEST_TIMEOUT = 40.0
TEST_EXCERPT = 200
_TEST_TEXT_LIMIT = 400  # 模型已经说了这么多还没调用工具，就不必再等了
_TEST_TOOL = {
    "type": "function",
    "function": {
        "name": "mail_tools__search_emails",
        "description": "检索邮件，返回匹配的邮件列表。",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "关键词，可为空"}},
            "required": [],
        },
    },
}
_TEST_MESSAGES = [
    {"role": "system", "content": "你是邮件助手。需要邮件内容时必须先调用工具。"},
    {"role": "user", "content": "帮我整理一下所有邮件，并把重要的概括一下"},
]

def _probe_tool_call(client: openai.OpenAI, model: str, tool_choice: Optional[str]) -> tuple[bool, str]:
    """流式请求一次；看到工具调用就立刻收手。返回 (是否调用了工具, 模型说的话)。"""
    request: dict[str, Any] = {"model": model, "messages": _TEST_MESSAGES, "tools": [_TEST_TOOL], "stream": True}
    if tool_choice:
        request["tool_choice"] = tool_choice
    stream = client.chat.completions.create(**request)
    names: dict[int, str] = {}
    text = ""
    try:
        for chunk in stream:
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            if delta is not None:
                for part in delta.tool_calls or []:
                    if part.function and part.function.name:
                        names[part.index] = names.get(part.index, "") + part.function.name
                text += delta.content or ""
            if choice.finish_reason or len(text) >= _TEST_TEXT_LIMIT:
                break
    finally:
        stream.close()
    return _TEST_TOOL["function"]["name"] in names.values(), text

def test_tool_calling(base_url: str, api_key: str, model: str, *, timeout: float = TEST_TIMEOUT) -> LLMTestResult:
    config = LLMConfig(base_url=base_url, model=model, api_key=api_key or "EMPTY", timeout=timeout)
    options = _client_options(config)
    started = time.monotonic()
    try:
        with openai.OpenAI(**options) as client:
            try:
                called, text = _probe_tool_call(client, model, "required")
            except openai.BadRequestError:  # 部分端点不接受 tool_choice：退回让模型自己决定
                called, text = _probe_tool_call(client, model, None)
    except openai.OpenAIError as exc:
        message = str(_translate(exc, config)[0])
        raise ApiError(ErrorCode.LLM_REQUEST_FAILED, redact(message, api_key)) from None
    except Exception as exc:  # 流中途断开等传输层错误
        raise ApiError(ErrorCode.LLM_REQUEST_FAILED, f"LLM 响应中断: {type(exc).__name__}") from None
    excerpt = " ".join(redact(text, api_key).split())[:TEST_EXCERPT]
    return LLMTestResult(
        model=model,
        tool_calls_supported=called,
        latency_ms=int((time.monotonic() - started) * 1000),
        reply_excerpt=None if called else (excerpt or None),
    )

def _client_options(config: LLMConfig, *, asynchronous: bool = False) -> dict[str, Any]:
    if not config.configured:
        raise LLMError("尚未配置 LLM", fatal=True)
    options = dict(base_url=config.base_url, api_key=config.api_key, timeout=config.timeout, max_retries=0)
    if is_loopback_url(config.base_url or ""):
        factory = openai.DefaultAsyncHttpxClient if asynchronous else openai.DefaultHttpxClient
        options["http_client"] = factory(trust_env=False)
    return options

def _translate(exc: Exception, config: LLMConfig) -> tuple[LLMError, bool]:
    """返回 (对外错误, 是否值得重试)。"""
    if isinstance(exc, openai.APITimeoutError):
        return LLMError(f"LLM 请求超时（{config.timeout:g} 秒）", unreachable=True), True
    if isinstance(exc, openai.APIConnectionError):
        return LLMError("无法连接 LLM 端点，请检查 base_url 与网络", unreachable=True), True
    if isinstance(exc, openai.APIStatusError):
        status = exc.status_code
        if status in (401, 403):
            return LLMError(f"LLM 鉴权失败（HTTP {status}），请检查 API Key", fatal=True), False
        detail = " ".join(redact(str(exc.message), config.api_key).split())
        error = LLMError(f"LLM 返回 HTTP {status}: {detail[:200]}", fatal=status == 404)
        return error, status in (408, 409, 429) or status >= 500
    return LLMError(f"LLM 调用失败: {type(exc).__name__}"), False

def _retry_delay(exc: openai.OpenAIError, config: LLMConfig, failures: int) -> float:
    error, retryable = _translate(exc, config)
    if not retryable or failures >= MAX_ATTEMPTS:
        raise error from None
    return RETRY_DELAYS[min(failures - 1, len(RETRY_DELAYS) - 1)]

class LLMClient:
    """同步客户端，供分类与规则解析使用。可在多线程间共享。"""

    def __init__(self, config: LLMConfig, *, sleep: Callable[[float], None] = time.sleep):
        self.config = config
        self._client = openai.OpenAI(**_client_options(config))
        self._sleep = sleep

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def complete(self, messages: list[dict[str, Any]], *, json_mode: bool = False, temperature: float = 0.1) -> str:
        extras: dict[str, Any] = {"temperature": temperature}
        if json_mode:
            extras["response_format"] = {"type": "json_object"}
        attempt = 0
        while True:
            try:
                response = self._client.chat.completions.create(model=self.config.model, messages=messages, **extras)
                break
            except openai.OpenAIError as exc:
                if extras and isinstance(exc, openai.BadRequestError):
                    extras.clear()  # 部分端点或模型不接受 response_format / temperature
                    continue
                attempt += 1
                self._sleep(_retry_delay(exc, self.config, attempt))
        choices = getattr(response, "choices", None)
        if not choices or not choices[0].message or not choices[0].message.content:
            raise LLMError("LLM 返回了空内容")
        return redact(choices[0].message.content, self.config.api_key)

_THINK_BLOCK = re.compile(r"^\s*<think>.*?</think>", re.S | re.I)
_CODE_FENCE = re.compile(r"```(?:json|JSON)?[ \t]*\n?(.*?)```", re.S)
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")

def parse_json_object(text: str) -> dict[str, Any]:
    """从模型输出中取出 JSON 对象：容忍推理块、代码围栏、前后说明文字与尾逗号。"""
    try:
        parsed = json.loads(text)
    except ValueError:
        pass
    else:
        if isinstance(parsed, dict):
            return parsed
    cleaned = _THINK_BLOCK.sub("", text, count=1)
    prefix = cleaned.split("{", 1)[0]
    if "</think>" in prefix:
        cleaned = cleaned.split("</think>", 1)[1]
    candidates = [match.group(1) for match in _CODE_FENCE.finditer(cleaned)] + [cleaned]
    variants = [v for c in candidates for v in (c, _TRAILING_COMMA.sub(r"\1", c))]
    decoder = json.JSONDecoder(strict=False)
    for only_outermost in (True, False):
        for variant in variants:
            positions = [m.start() for m in re.finditer(r"\{", variant)]
            for position in positions[:1] if only_outermost else positions[1:]:
                try:
                    value, _ = decoder.raw_decode(variant, position)
                except ValueError:
                    continue
                if isinstance(value, dict):
                    return value
    raise ValueError("输出中没有可解析的 JSON 对象")

def _problem(exc: Exception) -> str:
    errors = getattr(exc, "errors", None)
    if callable(errors):  # pydantic：只报位置和原因，不回显内容
        return "; ".join(f"{'.'.join(map(str, e['loc'])) or '对象'}: {e['msg']}" for e in errors()[:6])
    return str(exc)[:300]

def prompt_messages(system: str, payload: dict[str, Any], *, indent: Optional[int] = None) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=indent)},
    ]

def complete_structured(client: LLMClient, messages: list[dict[str, Any]], parse: Callable[[dict[str, Any]], T]) -> T:
    """要求模型返回 JSON 对象并用 ``parse`` 校验；校验失败时带着原因重试 1 次。"""
    conversation = list(messages)
    problem = ""
    for _ in range(2):
        text = client.complete(conversation, json_mode=True)
        try:
            return parse(parse_json_object(text))
        except ValueError as exc:
            problem = _problem(exc)
            conversation += [
                {"role": "assistant", "content": text[:4000]},
                {"role": "user", "content": f"上面的输出无法通过校验：{problem}\n请只输出修正后的完整 JSON 对象。"},
            ]
    raise LLMError(f"LLM 输出无法通过校验: {problem}")

# 流式对话

@dataclass
class Delta:
    kind: str  # "text" | "thinking"
    text: str

@dataclass
class ToolRequest:
    id: str
    name: str
    arguments: str

@dataclass
class Completion:
    text: str
    tool_calls: list[ToolRequest]

def _split_token_prefix(text: str, token: str) -> tuple[str, str]:
    """Hold the longest suffix that could complete a token in the next chunk."""
    for size in range(min(len(text), len(token) - 1), 0, -1):
        if token.startswith(text[-size:]):
            return text[:-size], text[-size:]
    return text, ""

class _ThinkSplitter:
    """部分端点把推理过程用 <think> 标签混在正文里，这里拆成 thinking 片段。"""

    def __init__(self) -> None:
        self._buffer = ""
        self._inside = False

    def feed(self, text: str) -> list[Delta]:
        self._buffer += text
        out: list[Delta] = []
        while True:
            tag = "</think>" if self._inside else "<think>"
            kind = "thinking" if self._inside else "text"
            ready, found, rest = self._buffer.partition(tag)
            if not found:
                ready, rest = _split_token_prefix(ready, tag)
            self._buffer = rest
            if ready:
                out.append(Delta(kind, ready))
            if not found:
                return out
            self._inside = not self._inside

    def flush(self) -> list[Delta]:
        rest, self._buffer = self._buffer, ""
        return [Delta("thinking" if self._inside else "text", rest)] if rest else []

@dataclass
class _StreamRedactor:
    secret: str = field(repr=False)
    pending: str = field(default="", repr=False)

    def feed(self, value: str, *, final: bool = False) -> str:
        if not self.secret:
            return value
        parts = (self.pending + value).split(self.secret)
        parts[-1], self.pending = (parts[-1], "") if final else _split_token_prefix(parts[-1], self.secret)
        return "***".join(parts)

class AsyncLLM:
    """流式客户端，供内置 Agent 使用。"""

    def __init__(self, config: LLMConfig):
        self.config = config
        self._client = openai.AsyncOpenAI(**_client_options(config, asynchronous=True))

    async def close(self) -> None:
        await self._client.close()

    async def _open(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]):
        request: dict[str, Any] = {"model": self.config.model, "messages": messages, "stream": True}
        if tools:
            request["tools"] = tools
        extras: dict[str, Any] = {"temperature": 0.3}
        attempt = 0
        while True:
            try:
                return await self._client.chat.completions.create(**request, **extras)
            except openai.OpenAIError as exc:
                if extras and isinstance(exc, openai.BadRequestError):
                    extras.clear()
                    continue
                attempt += 1
                await asyncio.sleep(_retry_delay(exc, self.config, attempt))

    async def stream(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> AsyncIterator[Union[Delta, Completion]]:
        """依次产出增量片段，最后产出一个 ``Completion``。开始输出后出错不再重试。"""
        stream = await self._open(messages, tools)
        splitter = _ThinkSplitter()
        key = self.config.api_key or ""
        content_redactor = _StreamRedactor(key)
        reasoning_redactor = _StreamRedactor(key)
        text: list[str] = []
        calls: dict[int, dict[str, str]] = {}
        received = False

        def collect(deltas: list[Delta]) -> list[Delta]:
            text.extend(d.text for d in deltas if d.kind == "text")
            return deltas

        try:
            async with stream:
                async for chunk in stream:
                    if not chunk.choices:
                        continue
                    received = True
                    delta = chunk.choices[0].delta
                    if delta is None:
                        continue
                    extra = delta.model_extra or {}
                    reasoning = extra.get("reasoning_content") or extra.get("reasoning")
                    if isinstance(reasoning, str) and reasoning:
                        ready = reasoning_redactor.feed(reasoning)
                        if ready:
                            yield Delta("thinking", ready)
                    if delta.content:
                        for item in collect(splitter.feed(content_redactor.feed(delta.content))):
                            yield item
                    for part in delta.tool_calls or []:
                        index = part.index if part.index is not None else len(calls)
                        call = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                        call["id"] = part.id or call["id"]
                        if part.function:
                            call["name"] += part.function.name or ""
                            call["arguments"] += part.function.arguments or ""
        except openai.OpenAIError as exc:
            raise _translate(exc, self.config)[0] from None
        except Exception as exc:  # 流中途断开等传输层错误
            raise LLMError(f"LLM 响应中断: {type(exc).__name__}") from None
        tail = reasoning_redactor.feed("", final=True)
        if tail:
            yield Delta("thinking", tail)
        for item in collect(splitter.feed(content_redactor.feed("", final=True)) + splitter.flush()):
            yield item
        if not received:
            raise LLMError("LLM 返回了空响应")
        requests = [
            ToolRequest(id=redact(c["id"], key) or f"call_{index}",
                        name=redact(c["name"], key), arguments=redact(c["arguments"], key))
            for index, c in sorted(calls.items())
            if c["name"]
        ]
        yield Completion(text="".join(text), tool_calls=requests)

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

import openai

from backend.db import data_dir, dpapi
from backend.schemas import LLMConfigSource, LLMSettings, LLMSettingsUpdate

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


# --- 配置 -------------------------------------------------------------------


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
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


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


# --- 调用 -------------------------------------------------------------------


def is_loopback_url(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host in _LOOPBACK or host.endswith(".localhost")


def _client_options(config: LLMConfig) -> dict[str, Any]:
    if not config.configured:
        raise LLMError("尚未配置 LLM", fatal=True)
    return {"base_url": config.base_url, "api_key": config.api_key, "timeout": config.timeout, "max_retries": 0}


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
        detail = " ".join(str(exc.message).split())
        if config.api_key:
            detail = detail.replace(config.api_key, "***")
        error = LLMError(f"LLM 返回 HTTP {status}: {detail[:200]}", fatal=status == 404)
        return error, status in (408, 409, 429) or status >= 500
    return LLMError(f"LLM 调用失败: {type(exc).__name__}"), False


class LLMClient:
    """同步客户端，供分类与规则解析使用。可在多线程间共享。"""

    def __init__(self, config: LLMConfig, *, sleep: Callable[[float], None] = time.sleep):
        options = _client_options(config)
        if is_loopback_url(config.base_url or ""):  # 本机端点不走系统代理
            options["http_client"] = openai.DefaultHttpxClient(trust_env=False)
        self.config = config
        self._client = openai.OpenAI(**options)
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
            except openai.BadRequestError as exc:
                if not extras:
                    raise _translate(exc, self.config)[0] from None
                extras = {}  # 部分端点或模型不接受 response_format / temperature
            except openai.OpenAIError as exc:
                error, retryable = _translate(exc, self.config)
                attempt += 1
                if not retryable or attempt >= MAX_ATTEMPTS:
                    raise error from None
                self._sleep(RETRY_DELAYS[min(attempt - 1, len(RETRY_DELAYS) - 1)])
        choices = getattr(response, "choices", None)
        if not choices or not choices[0].message or not choices[0].message.content:
            raise LLMError("LLM 返回了空内容")
        return choices[0].message.content


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.S | re.I)
_CODE_FENCE = re.compile(r"```(?:json|JSON)?[ \t]*\n?(.*?)```", re.S)
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")


def parse_json_object(text: str) -> dict[str, Any]:
    """从模型输出中取出 JSON 对象：容忍推理块、代码围栏、前后说明文字与尾逗号。"""
    cleaned = _THINK_BLOCK.sub("", text or "")
    if "</think>" in cleaned:
        cleaned = cleaned.rsplit("</think>", 1)[1]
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


# --- 流式对话 ----------------------------------------------------------------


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
            index = self._buffer.find(tag)
            if index >= 0:
                if index:
                    out.append(Delta(kind, self._buffer[:index]))
                self._buffer = self._buffer[index + len(tag) :]
                self._inside = not self._inside
                continue
            held = next(
                (n for n in range(min(len(tag) - 1, len(self._buffer)), 0, -1) if tag.startswith(self._buffer[-n:])), 0
            )
            ready = self._buffer[: len(self._buffer) - held]
            if ready:
                out.append(Delta(kind, ready))
                self._buffer = self._buffer[len(ready) :]
            return out

    def flush(self) -> list[Delta]:
        rest, self._buffer = self._buffer, ""
        return [Delta("thinking" if self._inside else "text", rest)] if rest else []


class AsyncLLM:
    """流式客户端，供内置 Agent 使用。"""

    def __init__(self, config: LLMConfig):
        options = _client_options(config)
        if is_loopback_url(config.base_url or ""):
            options["http_client"] = openai.DefaultAsyncHttpxClient(trust_env=False)
        self.config = config
        self._client = openai.AsyncOpenAI(**options)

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
            except openai.BadRequestError as exc:
                if not extras:
                    raise _translate(exc, self.config)[0] from None
                extras = {}
            except openai.OpenAIError as exc:
                error, retryable = _translate(exc, self.config)
                attempt += 1
                if not retryable or attempt >= MAX_ATTEMPTS:
                    raise error from None
                await asyncio.sleep(RETRY_DELAYS[min(attempt - 1, len(RETRY_DELAYS) - 1)])

    async def stream(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> AsyncIterator[Union[Delta, Completion]]:
        """依次产出增量片段，最后产出一个 ``Completion``。开始输出后出错不再重试。"""
        stream = await self._open(messages, tools)
        splitter = _ThinkSplitter()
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
                        yield Delta("thinking", reasoning)
                    if delta.content:
                        for item in collect(splitter.feed(delta.content)):
                            yield item
                    for part in delta.tool_calls or []:
                        index = part.index if part.index is not None else len(calls)
                        call = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                        call["id"] = part.id or call["id"]
                        if part.function:
                            call["name"] = part.function.name or call["name"]
                            call["arguments"] += part.function.arguments or ""
        except openai.OpenAIError as exc:
            raise _translate(exc, self.config)[0] from None
        except Exception as exc:  # 流中途断开等传输层错误
            raise LLMError(f"LLM 响应中断: {type(exc).__name__}") from None
        for item in collect(splitter.flush()):
            yield item
        if not received:
            raise LLMError("LLM 返回了空响应")
        requests = [
            ToolRequest(id=c["id"] or f"call_{index}", name=c["name"], arguments=c["arguments"])
            for index, c in sorted(calls.items())
            if c["name"]
        ]
        yield Completion(text="".join(text), tool_calls=requests)

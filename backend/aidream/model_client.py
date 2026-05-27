from __future__ import annotations

import http.client
import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from .config import Settings
from .safety import SafetyDecision
from .utils import elapsed_ms


@dataclass(frozen=True)
class ModelResult:
    content: str
    provider: str
    model: str
    latency_ms: int
    token_usage: dict[str, int]
    is_stub: bool
    raw_response: dict


@dataclass(frozen=True)
class OpenAIChatConfig:
    provider: str
    model: str
    base_url: str
    api_key: str
    timeout_seconds: int
    wire_api: str = "chat_completions"
    reasoning_effort: str = "medium"
    disable_response_storage: bool = False


class ModelClient(Protocol):
    def complete(self, messages: list[dict[str, str]], safety: SafetyDecision) -> ModelResult:
        ...


class LocalStubModelClient:
    """Development-only model stub. It is explicit and never enabled in production."""

    def __init__(self, model: str = "local-v1-stub") -> None:
        self.model = model

    def complete(self, messages: list[dict[str, str]], safety: SafetyDecision) -> ModelResult:
        start = time.perf_counter()
        user_text = next((msg["content"] for msg in reversed(messages) if msg["role"] == "user"), "")
        if safety.risk_level == "high":
            content = (
                "这个我不能直接替你下确定结论。"
                "我可以帮你整理需要确认的信息，但涉及医疗、法律或金融风险时，最好让专业人士结合真实材料判断。"
                f"\n\n你刚才问的是：{user_text}"
            )
        else:
            content = (
                "我先按 V1.0 的基础人设和记忆来回答："
                f"{user_text}\n\n"
                "这是本地开发 stub 生成的回复，已写入 Trace 和 Observation Log，配置真实 LLM 后会切换为模型调用。"
            )
        return ModelResult(
            content=content,
            provider="local_stub",
            model=self.model,
            latency_ms=elapsed_ms(start),
            token_usage={
                "prompt_tokens": sum(len(msg["content"]) for msg in messages) // 4,
                "completion_tokens": len(content) // 4,
            },
            is_stub=True,
            raw_response={"stub": True, "safety": safety.__dict__},
        )


class OpenAICompatibleClient:
    _retryable_http_statuses = {502, 503, 504}
    _max_attempts = 3

    def __init__(self, config: OpenAIChatConfig) -> None:
        self.config = config

    def complete(self, messages: list[dict[str, str]], safety: SafetyDecision) -> ModelResult:
        if not self.config.api_key:
            raise RuntimeError("模型配置缺少 API Key")
        if not self.config.base_url:
            raise RuntimeError("模型配置缺少 Base URL")
        if not self.config.model:
            raise RuntimeError("模型配置缺少模型名称")
        if self.config.wire_api == "responses":
            return self._complete_responses(messages)
        return self._complete_chat_completions(messages)

    def _complete_chat_completions(self, messages: list[dict[str, str]]) -> ModelResult:
        start = time.perf_counter()
        request_url = normalize_chat_completions_url(self.config.base_url)
        body = json.dumps(
            {
                "model": self.config.model,
                "messages": messages,
                "temperature": 0.4,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            request_url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        raw = self._request_json(request)
        content = raw["choices"][0]["message"]["content"]
        usage = raw.get("usage") or {}
        return ModelResult(
            content=content,
            provider=self.config.provider,
            model=self.config.model,
            latency_ms=elapsed_ms(start),
            token_usage={
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
            },
            is_stub=False,
            raw_response=raw,
        )

    def _complete_responses(self, messages: list[dict[str, str]]) -> ModelResult:
        start = time.perf_counter()
        request_url = normalize_responses_url(self.config.base_url)
        instructions = "\n\n".join(
            msg["content"].strip()
            for msg in messages
            if msg["role"] in {"system", "developer"} and msg.get("content", "").strip()
        )
        input_messages = [
            {"role": msg["role"], "content": msg["content"]}
            for msg in messages
            if msg["role"] in {"user", "assistant"} and msg.get("content", "").strip()
        ]
        if not input_messages:
            user_text = "\n\n".join(msg.get("content", "") for msg in messages if msg.get("content"))
            input_messages = [{"role": "user", "content": user_text}]
        body_payload: dict[str, object] = {
            "model": self.config.model,
            "input": input_messages,
            "store": not self.config.disable_response_storage,
        }
        if instructions:
            body_payload["instructions"] = instructions
        if self.config.reasoning_effort:
            body_payload["reasoning"] = {"effort": self.config.reasoning_effort}
        body = json.dumps(body_payload).encode("utf-8")
        request = urllib.request.Request(
            request_url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        raw = self._request_json(request)
        content = extract_responses_text(raw)
        usage = raw.get("usage") or {}
        return ModelResult(
            content=content,
            provider=self.config.provider,
            model=self.config.model,
            latency_ms=elapsed_ms(start),
            token_usage={
                "prompt_tokens": int(usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0),
                "completion_tokens": int(usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0),
            },
            is_stub=False,
            raw_response=raw,
        )

    def _request_json(self, request: urllib.request.Request) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.config.timeout_seconds) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")
                if exc.code in self._retryable_http_statuses and attempt < self._max_attempts:
                    last_error = RuntimeError(f"LLM HTTP {exc.code}: {detail}")
                    time.sleep(self._retry_delay_seconds(attempt))
                    continue
                raise RuntimeError(f"LLM HTTP {exc.code}: {detail}") from exc
            except http.client.RemoteDisconnected as exc:
                if attempt < self._max_attempts:
                    last_error = exc
                    time.sleep(self._retry_delay_seconds(attempt))
                    continue
                raise RuntimeError("模型服务连接中断：中转站在返回结果前关闭了连接。") from exc
            except urllib.error.URLError as exc:
                if isinstance(exc.reason, http.client.RemoteDisconnected) and attempt < self._max_attempts:
                    last_error = exc
                    time.sleep(self._retry_delay_seconds(attempt))
                    continue
                raise RuntimeError(f"LLM request failed: {exc.reason}") from exc
            except (TimeoutError, socket.timeout, ssl.SSLError) as exc:
                if "timed out" not in str(exc).lower() and not isinstance(exc, (TimeoutError, socket.timeout)):
                    raise
                raise RuntimeError(f"模型响应超时：超过 {self.config.timeout_seconds} 秒仍未返回。") from exc
        if last_error is not None:
            raise RuntimeError("模型服务连接中断：中转站在返回结果前关闭了连接。") from last_error
        raise RuntimeError("模型请求失败")

    @staticmethod
    def _retry_delay_seconds(attempt: int) -> float:
        return min(0.8 * (2 ** max(0, attempt - 1)), 2.5)


def normalize_chat_completions_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if not url:
        return url
    if url.endswith("/chat/completions"):
        return url
    return f"{url}/chat/completions"


def normalize_responses_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if not url:
        return url
    if url.endswith("/responses"):
        return url
    if url.endswith("/v1"):
        return f"{url}/responses"
    return f"{url}/v1/responses"


def extract_responses_text(raw: dict) -> str:
    if isinstance(raw.get("output_text"), str):
        return raw["output_text"]
    parts: list[str] = []
    for item in raw.get("output") or []:
        if not isinstance(item, dict):
            continue
        for content in item.get("content") or []:
            if not isinstance(content, dict):
                continue
            text = content.get("text")
            if isinstance(text, str):
                parts.append(text)
    if parts:
        return "\n".join(parts)
    raise RuntimeError("Responses API 未返回可读取的文本内容")


def build_model_client(settings: Settings) -> ModelClient:
    if settings.use_llm_stub:
        return LocalStubModelClient()
    return OpenAICompatibleClient(
        OpenAIChatConfig(
            provider="env_openai_compatible",
            model=settings.llm_model,
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    )

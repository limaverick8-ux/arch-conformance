"""
extractor.llm_client
====================
封装 DeepSeek-V3 (OpenAI 兼容) 的 HTTP 调用。

本模块的边界：
  * 只关心"发请求-收响应-提取 content"；
  * 不解析业务 JSON 合法性（交给 validator）；
  * 不感知 prompt 构造（交给 prompt_builder）。

主要对外接口：
  * ``DeepSeekClient.chat(messages)``       → 返回 assistant content 字符串
  * ``DeepSeekClient.chat_for_json(messages)`` → 解析为 dict（仅做最浅的
    ``json.loads``；schema 校验由上层完成）

异常：
  * ``LLMConfigError``   配置/环境变量问题（无 API Key、URL 缺失等）
  * ``LLMHTTPError``     非可重试错误（4xx 中非限流类）或重试用尽
  * ``LLMResponseError`` 服务端返回 200 但响应结构异常（缺 choices 等）
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

import requests
import yaml

logger = logging.getLogger(__name__)


# ============================================================
# 异常体系
# ============================================================
class LLMError(Exception):
    """LLM 客户端基类异常。"""


class LLMConfigError(LLMError):
    """配置或环境变量问题。"""


class LLMHTTPError(LLMError):
    """HTTP 层错误（含重试用尽）。"""

    def __init__(self, message: str, *, status_code: Optional[int] = None,
                 response_text: Optional[str] = None):
        super().__init__(message)
        self.status_code = status_code
        self.response_text = response_text


class LLMResponseError(LLMError):
    """200 响应但结构异常。"""


# ============================================================
# 配置
# ============================================================
_DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "deepseek_config.yaml"
)


@dataclass
class DeepSeekConfig:
    """运行时配置（从 deepseek_config.yaml + 环境变量合并而来）。"""

    # --- api ---
    base_url: str = "https://api.deepseek.com/v1"
    chat_endpoint: str = "/chat/completions"
    api_key_env: str = "DEEPSEEK_API_KEY"
    api_base_env: str = "DEEPSEEK_API_BASE"

    # --- model ---
    model_name: str = "deepseek-chat"
    response_format: Optional[str] = "json_object"  # 设为 None 则不发送该字段
    max_context_tokens: int = 128_000

    # --- sampling ---
    temperature: float = 0.0
    top_p: float = 1.0
    max_tokens: int = 4096
    stream: bool = False

    # --- network ---
    connect_timeout: float = 10.0
    read_timeout: float = 120.0
    max_retries: int = 3
    backoff_factor: float = 2.0
    retry_on_status: Sequence[int] = field(
        default_factory=lambda: (429, 500, 502, 503, 504)
    )

    # --- 凭据（运行时填充，不持久化）---
    api_key: Optional[str] = None

    # ---- 工厂方法 ----
    @classmethod
    def from_file(
        cls,
        path: Optional[Union[str, Path]] = None,
        *,
        load_env: bool = True,
    ) -> "DeepSeekConfig":
        """
        从 YAML 加载并合并环境变量。

        优先级：环境变量 > 配置文件 > 类默认值
        """
        if load_env:
            _safe_load_dotenv()

        cfg_path = Path(path) if path else _DEFAULT_CONFIG_PATH
        raw: Dict[str, Any] = {}
        if cfg_path.exists():
            with cfg_path.open("r", encoding="utf-8") as fp:
                raw = yaml.safe_load(fp) or {}
        else:
            logger.warning("deepseek_config.yaml not found at %s; using defaults.", cfg_path)

        api = raw.get("api", {}) or {}
        model = raw.get("model", {}) or {}
        sampling = raw.get("sampling", {}) or {}
        network = raw.get("network", {}) or {}

        cfg = cls(
            base_url=api.get("base_url", cls.base_url),
            chat_endpoint=api.get("chat_endpoint", cls.chat_endpoint),
            api_key_env=api.get("api_key_env", cls.api_key_env),
            model_name=model.get("name", cls.model_name),
            response_format=model.get("response_format", cls.response_format),
            max_context_tokens=int(model.get("max_context_tokens", cls.max_context_tokens)),
            temperature=float(sampling.get("temperature", cls.temperature)),
            top_p=float(sampling.get("top_p", cls.top_p)),
            max_tokens=int(sampling.get("max_tokens", cls.max_tokens)),
            stream=bool(sampling.get("stream", cls.stream)),
            connect_timeout=float(network.get("connect_timeout", cls.connect_timeout)),
            read_timeout=float(network.get("read_timeout", cls.read_timeout)),
            max_retries=int(network.get("max_retries", cls.max_retries)),
            backoff_factor=float(network.get("backoff_factor", cls.backoff_factor)),
            retry_on_status=tuple(network.get("retry_on_status", cls.retry_on_status)),
        )

        # 环境变量覆盖
        env_base = os.environ.get(cfg.api_base_env)
        if env_base:
            cfg.base_url = env_base
        cfg.api_key = os.environ.get(cfg.api_key_env)
        return cfg

    # ---- 校验 ----
    def assert_ready(self) -> None:
        if not self.api_key:
            raise LLMConfigError(
                f"Missing API key. Set environment variable {self.api_key_env}"
                f" (or place it in .env)."
            )
        if not self.base_url:
            raise LLMConfigError("base_url is empty in DeepSeek configuration.")


# FIX #10: 模块级 guard，避免 .env 在每次 DeepSeekConfig.from_file 都被重新加载。
_DOTENV_LOADED: bool = False


def _safe_load_dotenv() -> None:
    """如果安装了 python-dotenv，则尝试加载 .env；否则静默跳过。

    对同一进程内重复调用幂等：仅首次实际读盘。
    """
    global _DOTENV_LOADED
    if _DOTENV_LOADED:
        return
    try:
        from dotenv import load_dotenv  # type: ignore
    except ImportError:  # pragma: no cover
        _DOTENV_LOADED = True
        return
    # 1) 当前工作目录的 .env
    load_dotenv(override=False)
    # 2) 项目根目录的 .env（相对当前文件）
    candidate = Path(__file__).resolve().parent.parent / ".env"
    if candidate.exists():
        load_dotenv(candidate, override=False)
    _DOTENV_LOADED = True


# ============================================================
# 客户端
# ============================================================
class DeepSeekClient:
    """
    DeepSeek (OpenAI 兼容) 客户端。

    用法::

        cfg = DeepSeekConfig.from_file()
        client = DeepSeekClient(cfg)
        content = client.chat(messages)
        # 或：
        obj = client.chat_for_json(messages)
    """

    def __init__(
        self,
        config: Optional[DeepSeekConfig] = None,
        *,
        session: Optional[requests.Session] = None,
    ):
        self.cfg = config or DeepSeekConfig.from_file()
        self._session = session or requests.Session()

    # ---- URL & Headers ----
    def _chat_url(self) -> str:
        base = self.cfg.base_url.rstrip("/")
        endpoint = self.cfg.chat_endpoint
        if not endpoint.startswith("/"):
            endpoint = "/" + endpoint
        return base + endpoint

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.cfg.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "dongsql-arch-conformance/0.1 (+requests)",
        }

    # ---- payload 组装 ----
    def _build_payload(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": self.cfg.model_name,
            "messages": messages,
            "temperature": self.cfg.temperature if temperature is None else temperature,
            "top_p": self.cfg.top_p,
            "max_tokens": self.cfg.max_tokens if max_tokens is None else max_tokens,
            "stream": self.cfg.stream,
        }
        if self.cfg.response_format:
            payload["response_format"] = {"type": self.cfg.response_format}
        if extra:
            payload.update(extra)
        return payload

    # ---- 重试与退避 ----
    def _sleep_for_retry(self, attempt: int, retry_after: Optional[str]) -> None:
        """
        计算退避时间：
          * 若服务端给了 Retry-After，则尊重之；
          * 否则使用指数退避：base * (factor ** attempt)，再 ±20% 抖动。
        """
        if retry_after:
            try:
                delay = float(retry_after)
            except ValueError:
                delay = self.cfg.backoff_factor ** attempt
        else:
            delay = (self.cfg.backoff_factor ** attempt)
        jitter = delay * 0.2 * (random.random() * 2 - 1)
        delay = max(0.5, delay + jitter)
        logger.info("Retry attempt %d: sleeping %.2fs", attempt, delay)
        time.sleep(delay)

    # ---- 真正的 HTTP 调用 ----
    def _post_chat(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.cfg.assert_ready()
        url = self._chat_url()
        timeout = (self.cfg.connect_timeout, self.cfg.read_timeout)
        last_exc: Optional[BaseException] = None

        # attempt 0..max_retries（含首次）
        for attempt in range(self.cfg.max_retries + 1):
            try:
                resp = self._session.post(
                    url,
                    headers=self._headers(),
                    json=payload,
                    timeout=timeout,
                )
            # FIX #4: 改为捕获 RequestException 基类，覆盖 SSLError /
            # ChunkedEncodingError / ProxyError 等所有可重试网络异常。
            except requests.RequestException as e:
                last_exc = e
                logger.warning(
                    "DeepSeek HTTP error (attempt %d/%d): %s",
                    attempt + 1, self.cfg.max_retries + 1, e,
                )
                if attempt >= self.cfg.max_retries:
                    raise LLMHTTPError(f"Network error: {e}") from e
                self._sleep_for_retry(attempt + 1, retry_after=None)
                continue

            status = resp.status_code
            # 成功
            if 200 <= status < 300:
                try:
                    return resp.json()
                except ValueError as e:
                    raise LLMResponseError(
                        f"Failed to decode JSON response: {e}; raw={resp.text[:500]!r}"
                    ) from e

            # 可重试
            if status in self.cfg.retry_on_status and attempt < self.cfg.max_retries:
                logger.warning(
                    "DeepSeek returned status %d (attempt %d/%d); will retry.",
                    status, attempt + 1, self.cfg.max_retries + 1,
                )
                self._sleep_for_retry(attempt + 1, resp.headers.get("Retry-After"))
                continue

            # 不可重试 / 重试用尽
            snippet = resp.text[:1000] if resp.text else ""
            raise LLMHTTPError(
                f"DeepSeek HTTP {status}: {snippet}",
                status_code=status,
                response_text=resp.text,
            )

        # 理论不可达
        raise LLMHTTPError(
            f"Exhausted retries without response. last_exc={last_exc!r}"
        )

    # ---- 解析响应：提取 content ----
    @staticmethod
    def _extract_content(resp: Dict[str, Any]) -> str:
        try:
            choices = resp["choices"]
            if not choices:
                raise LLMResponseError("Response 'choices' is empty.")
            msg = choices[0].get("message") or {}
            content = msg.get("content")
            if content is None:
                raise LLMResponseError("Response message has no 'content'.")
            if not isinstance(content, str):
                # 个别兼容实现可能把 content 设成 list/dict，统一序列化
                content = json.dumps(content, ensure_ascii=False)
            return content
        except KeyError as e:
            raise LLMResponseError(f"Malformed response: missing key {e}") from e

    # ============================================================
    # 对外接口
    # ============================================================
    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        extra_payload: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        发起一次对话并返回 assistant content 字符串。
        """
        if not messages:
            raise ValueError("messages cannot be empty.")
        payload = self._build_payload(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            extra=extra_payload,
        )
        logger.debug(
            "POST %s model=%s messages=%d response_format=%s",
            self._chat_url(),
            self.cfg.model_name,
            len(messages),
            self.cfg.response_format,
        )
        raw = self._post_chat(payload)
        content = self._extract_content(raw)
        logger.debug("LLM raw content (first 200 chars): %s", content[:200])
        return content

    def chat_for_json(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        语义化方法：要求 LLM 返回 JSON，并把 content 解析为 dict 返回。

        - 仅做 ``json.loads``；不做 schema 校验。
        - 容忍极少数情况下模型在 JSON 前后输出空白（不输出 markdown fence）。
        """
        content = self.chat(messages, temperature=temperature, max_tokens=max_tokens)
        text = content.strip()
        # 退一步容错：剥离可能的 ```json ... ``` 包裹
        if text.startswith("```"):
            text = _strip_code_fence(text)
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMResponseError(
                f"LLM did not return valid JSON: {e}; content={content[:500]!r}"
            ) from e

    # ---- 资源释放 ----
    def close(self) -> None:
        try:
            self._session.close()
        except Exception:  # pragma: no cover
            pass

    def __enter__(self) -> "DeepSeekClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


# ============================================================
# 工具函数
# ============================================================
def _strip_code_fence(text: str) -> str:
    """
    去除形如 ```json\n...\n``` 的外层 fence；非 fence 内容原样返回。
    """
    lines = text.splitlines()
    if not lines or not lines[0].startswith("```"):
        return text
    # 去掉首行 ``` 或 ```json
    body = lines[1:]
    if body and body[-1].strip().startswith("```"):
        body = body[:-1]
    return "\n".join(body).strip()


__all__ = [
    "DeepSeekConfig",
    "DeepSeekClient",
    "LLMError",
    "LLMConfigError",
    "LLMHTTPError",
    "LLMResponseError",
]


# ============================================================
# CLI 自检：
#   python -m extractor.llm_client "你好，请用 JSON 回复 {\"ping\":\"pong\"}"
# 需要事先设置 DEEPSEEK_API_KEY 环境变量。
# ============================================================
if __name__ == "__main__":  # pragma: no cover
    import sys

    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )
    prompt = sys.argv[1] if len(sys.argv) >= 2 else (
        '请仅输出 JSON：{"ping":"pong","ts":<当前unix秒>}'
    )
    cfg = DeepSeekConfig.from_file()
    with DeepSeekClient(cfg) as client:
        messages = [
            {"role": "system", "content": "You are a strict JSON emitter."},
            {"role": "user", "content": prompt},
        ]
        obj = client.chat_for_json(messages)
        print(json.dumps(obj, ensure_ascii=False, indent=2))
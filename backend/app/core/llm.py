"""LLM 呼叫統一入口。

- `LLMClient.complete(system, user) -> str`
- 逾時可設；失敗統一轉成 LLM_ERROR（逾時為其子類 LLMTimeoutError，S6 可轉成 ANALYSIS_TIMEOUT）
- 暫時性錯誤（連線、429、5xx）重試一次；逾時不重試（否則會超過總時限）
- 不記錄輸入輸出；例外訊息不含任何內容
- 供應商由 LLM_PROVIDER 決定（預設 gemini），模型名稱取自 GEMINI_MODEL（或 anthropic 時的 CLAUDE_MODEL）
"""
from __future__ import annotations

import time
from typing import Any, Callable, Protocol

import httpx
from fastapi import Request

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode


class LLMError(AppError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.LLM_ERROR)


class LLMTimeoutError(LLMError):
    pass


class LLMClient(Protocol):
    def complete(self, system: str, user: str) -> str: ...


class AnthropicLLMClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float = 90.0,
        max_tokens: int = 8192,
        *,
        client: Any = None,
        retries: int = 1,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        import anthropic

        self._anthropic = anthropic
        self._client = client or anthropic.Anthropic(api_key=api_key, timeout=timeout_seconds, max_retries=0)
        self._model = model
        self._max_tokens = max_tokens
        self._retries = retries
        self._sleep = sleep

    @classmethod
    def from_settings(cls, settings: Settings) -> "AnthropicLLMClient":
        return cls(settings.anthropic_api_key or "", settings.claude_model or "",
                   settings.llm_timeout_seconds, settings.llm_max_tokens)

    def complete(self, system: str, user: str) -> str:
        a = self._anthropic
        transient = (a.RateLimitError, a.InternalServerError, a.APIConnectionError)
        attempt = 0
        while True:
            try:
                resp = self._client.messages.create(
                    model=self._model,
                    max_tokens=self._max_tokens,
                    system=system,
                    messages=[{"role": "user", "content": user}],
                )
                break
            except a.APITimeoutError:
                raise LLMTimeoutError() from None
            except transient:
                if attempt < self._retries:
                    attempt += 1
                    self._sleep(1.0)
                    continue
                raise LLMError() from None
            except Exception:  # noqa: BLE001 - 一律轉成 LLM_ERROR，不帶原始訊息
                raise LLMError() from None
        text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", None) == "text")
        if not text.strip():
            raise LLMError()
        return text


class GeminiLLMClient:
    """Google Gemini（REST generateContent）。金鑰放標頭，不放網址，避免被任何網址日誌記到。"""

    BASE_URL = "https://generativelanguage.googleapis.com"
    _TRANSIENT_STATUS = {429, 500, 502, 503, 504}

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float = 90.0,
        max_tokens: int = 8192,
        thinking_budget: int | None = None,
        *,
        http: httpx.Client | None = None,
        retries: int = 1,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._key = api_key
        self._model = model
        self._max_tokens = max_tokens
        self._thinking_budget = thinking_budget
        self._http = http or httpx.Client(base_url=self.BASE_URL, timeout=timeout_seconds)
        self._retries = retries
        self._sleep = sleep

    @classmethod
    def from_settings(cls, settings: Settings) -> "GeminiLLMClient":
        return cls(settings.gemini_api_key or "", settings.gemini_model or "", settings.llm_timeout_seconds,
                   settings.llm_max_tokens, settings.gemini_thinking_budget)

    def complete(self, system: str, user: str) -> str:
        gen_config: dict[str, Any] = {"maxOutputTokens": self._max_tokens}
        if self._thinking_budget is not None:
            gen_config["thinkingConfig"] = {"thinkingBudget": self._thinking_budget}
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": gen_config,
        }
        url = f"/v1beta/models/{self._model}:generateContent"
        attempt = 0
        while True:
            try:
                resp = self._http.post(url, headers={"x-goog-api-key": self._key}, json=body)
            except httpx.TimeoutException:
                raise LLMTimeoutError() from None
            except httpx.TransportError:
                resp = None
            except Exception:  # noqa: BLE001
                raise LLMError() from None
            if resp is not None and resp.status_code not in self._TRANSIENT_STATUS:
                break
            if attempt < self._retries:
                attempt += 1
                self._sleep(1.0)
                continue
            raise LLMError()
        if not resp.is_success:
            raise LLMError()
        try:
            parts = resp.json()["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LLMError() from None  # 含被安全機制擋下、沒有候選內容的情況
        if not text.strip():
            raise LLMError()
        return text


def build_llm_client(settings: Settings) -> LLMClient:
    if settings.llm_provider == "anthropic":
        return AnthropicLLMClient.from_settings(settings)
    return GeminiLLMClient.from_settings(settings)


class FakeLLMClient:
    """測試用：依序回傳預先設定的字串；放入 Exception 實例則會 raise。"""

    def __init__(self, responses: list[str | Exception] | None = None) -> None:
        self._responses = list(responses or [])
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if not self._responses:
            raise LLMError()
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def get_llm(request: Request) -> LLMClient:
    """FastAPI 依賴：`llm: LLMClient = Depends(get_llm)`。"""
    return request.app.state.llm

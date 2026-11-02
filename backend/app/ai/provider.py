"""OpenAI-compatible chat completions adapter.

The platform only ever asks this adapter for *text*. Tool execution authority
lives in the backend policy engine, never in the model's output format, so a
provider that supports native function calling gains nothing from it here.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import httpx


class AIError(RuntimeError):
    def __init__(self, message: str, *, status: int = 502, code: str = "ai_unavailable") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass
class Completion:
    """Answer text plus the token count the provider reported for it.

    Gateways differ: some return `usage`, some return nothing. When it is missing the
    call is measured by a character estimate and flagged, so the dashboard can show
    an honest number without presenting an estimate as something that was billed.
    """

    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated: bool = False
    model: str = ""

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class AIProvider:
    def __init__(self, client: httpx.AsyncClient, config: dict[str, Any]) -> None:
        self._client = client
        self._base = (config["ai_base_url"] or "").rstrip("/")
        self._key = config["ai_api_key"] or ""
        self._model = config["ai_model"]
        self._timeout = float(config["ai_timeout"])
        self._max_tokens = int(config["ai_max_tokens"])
        self._temperature = float(config["ai_temperature"])
        self._json_mode = bool(config.get("ai_json_mode"))
        self._label = str(config.get("ai_label") or config["ai_model"])

    @property
    def configured(self) -> bool:
        return bool(self._base and self._key)

    @property
    def model(self) -> str:
        return self._model

    @property
    def label(self) -> str:
        """The name an admin gave this model, so the UI never shows a raw id."""
        return self._label

    async def complete(self, messages: list[dict[str, str]]) -> Completion:
        if not self.configured:
            raise AIError("Chưa cấu hình AI API (thiếu AI_BASE_URL hoặc AI_API_KEY).")
        if not self._base.startswith(("https://", "http://")):
            raise AIError("AI_BASE_URL không hợp lệ.")
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "stream": False,
        }
        if self._json_mode:
            payload["response_format"] = {"type": "json_object"}

        url = f"{self._base}/chat/completions"
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = await self._client.post(url, json=payload, headers=headers,
                                                   timeout=self._timeout)
            except httpx.TimeoutException as exc:
                last_error = exc
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            except httpx.HTTPError as exc:
                last_error = exc
                await asyncio.sleep(1.0 * (attempt + 1))
                continue

            if response.status_code == 429:
                last_error = AIError("AI API giới hạn số yêu cầu, hãy thử lại sau.")
                await asyncio.sleep(2.0 * (attempt + 1))
                continue
            if response.status_code >= 500:
                last_error = AIError("AI API gặp lỗi tạm thời.")
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            if response.status_code >= 400:
                raise AIError(f"AI API từ chối yêu cầu (HTTP {response.status_code}).",
                              status=502)
            try:
                body = response.json()
            except ValueError as exc:
                raise AIError("AI API trả về dữ liệu không hợp lệ.") from exc
            text = _extract_text(body)
            if text is None:
                raise AIError("AI API không trả về nội dung.")
            return _completion(text, body, messages, self._model)

        raise AIError(f"Không kết nối được AI API: {last_error.__class__.__name__ if last_error else 'unknown'}")


def _extract_text(body: dict[str, Any]) -> str | None:
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message")
    if isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, str):
            return content
        # Some gateways return a content-part list.
        if isinstance(content, list):
            parts = [p.get("text", "") for p in content if isinstance(p, dict)]
            joined = "".join(part for part in parts if isinstance(part, str))
            return joined or None
    text = first.get("text")
    return text if isinstance(text, str) else None


def _completion(text: str, body: dict[str, Any], messages: list[dict[str, str]],
                model: str) -> Completion:
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    prompt = _int(usage.get("prompt_tokens"))
    done = _int(usage.get("completion_tokens"))
    if prompt or done:
        return Completion(text=text, prompt_tokens=prompt, completion_tokens=done,
                          model=str(body.get("model") or model))
    # No usage block: estimate so the dashboard still shows a trend, marked as such.
    sent = sum(len(m.get("content", "")) for m in messages)
    return Completion(text=text, prompt_tokens=_approx(sent), completion_tokens=_approx(len(text)),
                      estimated=True, model=str(body.get("model") or model))


def _int(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _approx(chars: int) -> int:
    """Chars to tokens for Vietnamese-heavy text: roughly 3.5 characters per token."""
    return max(1, round(chars / 3.5)) if chars > 2 else chars


def describe_error(exc: Exception) -> dict[str, str]:
    return {"code": getattr(exc, "code", "ai_unavailable"), "message": str(exc)[:500]}


def health_payload(config: dict[str, Any]) -> dict[str, Any]:
    """Non-secret description of the AI configuration, for the admin dashboard."""
    base = config.get("ai_base_url", "")
    return {
        "configured": bool(config.get("ai_base_url") and config.get("ai_api_key")),
        "base_url_host": _host(base),
        "model": config.get("ai_model", ""),
        "key_present": bool(config.get("ai_api_key")),
        "json_mode": bool(config.get("ai_json_mode")),
        "payload_preview": json.dumps({"model": config.get("ai_model", "")})[:200],
    }


def _host(base: str) -> str:
    for scheme in ("https://", "http://"):
        if base.startswith(scheme):
            rest = base[len(scheme):]
            return rest.split("/")[0][:120]
    return ""

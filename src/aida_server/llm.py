"""LLM接続層。

Jev本体はLLMがなくても縮退運転できるようにし、APIキーがある場合だけ
OpenAI互換エンドポイントへ接続する。通信は短いタイムアウトで行い、
失敗時は判断を止めず deterministic fallback に戻す。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any, Protocol

import httpx


class LLMError(RuntimeError):
    pass


class LLMTimeout(LLMError):
    pass


class LLMClient(Protocol):
    async def complete_text(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int = 220,
    ) -> str: ...

    async def complete_json(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int = 220,
    ) -> dict[str, Any]: ...


class OpenAICompatibleClient:
    """OpenAI互換 `/chat/completions` への最小クライアント。"""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        organization: str | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.organization = organization
        self._client: httpx.AsyncClient | None = None

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _headers(self) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        if self.organization:
            headers["OpenAI-Organization"] = self.organization
        return headers

    async def _complete(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int,
        json_mode: bool,
    ) -> str:
        body: dict[str, Any] = {
            "model": self.model,
            "temperature": 0.4,
            "max_tokens": max_tokens,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "あなたはAIDAの高速判断LLM Jev。初対面の二人の間に入る静音ホストロボットの"
                        "判断だけを行う。ゲーム要素は使わない。返答は簡潔で、指定された形式を厳守する。"
                    ),
                },
                {
                    "role": "user",
                    "content": f"task: {task}\ninstructions: {instructions}\ninput: {json.dumps(payload, ensure_ascii=False)}",
                },
            ],
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        try:
            if self._client is None:
                self._client = httpx.AsyncClient()
            response = await self._client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=body,
                timeout=timeout_seconds,
            )
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise LLMTimeout(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise LLMError(str(exc)) from exc

        if response.status_code >= 400:
            raise LLMError(f"LLM API error {response.status_code}: {response.text[:200]}")
        try:
            content = response.json()["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty message content")
            return content.strip()
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError("LLM API response did not contain message content") from exc

    async def complete_text(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int = 220,
    ) -> str:
        return await self._complete(task, instructions, payload, timeout_seconds, max_tokens, json_mode=False)

    async def complete_json(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int = 220,
    ) -> dict[str, Any]:
        content = await self._complete(task, instructions, payload, timeout_seconds, max_tokens, json_mode=True)
        return parse_json_object(content)


class MockLLMClient:
    """テスト・ベンチ用の決定的なLLM代替。"""

    def __init__(self, latency_ms: float = 25.0) -> None:
        self.latency_ms = latency_ms
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def _sleep(self) -> None:
        if self.latency_ms > 0:
            await asyncio.sleep(self.latency_ms / 1000)

    async def complete_text(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int = 220,
    ) -> str:
        self.calls.append((task, payload))
        await self._sleep()
        if task == "compose_speech":
            topic_prompt = str(payload.get("topic_prompt") or payload.get("topic") or "").strip()
            common_term = str(payload.get("common_term") or "").strip()
            mode = str(payload.get("mode") or "")
            if common_term:
                return f"ふたりとも{common_term}が好きみたいです。いちばん好きなところは何ですか？"
            if topic_prompt:
                return topic_prompt
            if mode == "retreat":
                return ""
            return "少しだけ、話の種を置いていきますね。"
        return "OK"

    async def complete_json(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int = 220,
    ) -> dict[str, Any]:
        self.calls.append((task, payload))
        await self._sleep()
        if task == "judge_intervention":
            silence = float(payload.get("silence_seconds", 0.0))
            engagement = float(payload.get("engagement", 0.0))
            intervention_age = float(payload.get("intervention_age_seconds", 9999.0))
            common_terms = payload.get("common_terms") or []
            if engagement >= 0.72 and silence < 5.0 and not payload.get("already_retreated"):
                mode = "retreat"
                reason = "二人の会話が自立している"
            elif intervention_age < 12.0 and not payload.get("force"):
                mode = "observe"
                reason = "直前に介入している"
            elif silence >= 7.0 or payload.get("force"):
                mode = "common_ground" if common_terms else "topic_supply"
                reason = "沈黙への低負荷な介入"
            elif silence >= 3.5:
                mode = "low_pressure"
                reason = "短い沈黙"
            else:
                mode = "observe"
                reason = "介入不要"
            top_topics = payload.get("top_topics") or []
            topic_id = top_topics[0].get("topic_id") if top_topics else ""
            return {"mode": mode, "confidence": 0.82, "reason": reason, "topic_id": topic_id}
        return {"ok": True, "task": task}


class DisabledLLMClient:
    async def complete_text(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int = 220,
    ) -> str:
        raise LLMError("LLM client is not configured")

    async def complete_json(
        self,
        task: str,
        instructions: str,
        payload: dict[str, Any],
        timeout_seconds: float,
        max_tokens: int = 220,
    ) -> dict[str, Any]:
        raise LLMError("LLM client is not configured")


_JSON_BLOCK = re.compile(r"```(?:json)?\s*(?P<body>\{.*?\})\s*```", re.DOTALL)


def parse_json_object(content: str) -> dict[str, Any]:
    text = content.strip()
    match = _JSON_BLOCK.search(text)
    if match:
        text = match.group("body")
    elif not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError(f"LLM returned invalid JSON: {content[:160]}") from exc
    if not isinstance(value, dict):
        raise LLMError("LLM JSON response was not an object")
    return value


def client_from_env() -> LLMClient:
    """環境変数からLLMクライアントを作る。未設定なら縮退運転。"""

    api_key = os.getenv("AIDA_LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        return DisabledLLMClient()
    return OpenAICompatibleClient(
        api_key=api_key,
        base_url=os.getenv("AIDA_LLM_BASE_URL", "https://api.openai.com/v1"),
        model=os.getenv("AIDA_LLM_MODEL", "gpt-4o-mini"),
        organization=os.getenv("AIDA_LLM_ORGANIZATION") or None,
    )


def llm_is_configured() -> bool:
    return bool(os.getenv("AIDA_LLM_API_KEY") or os.getenv("OPENAI_API_KEY"))

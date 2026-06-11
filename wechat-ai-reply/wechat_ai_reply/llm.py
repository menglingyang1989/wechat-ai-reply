from __future__ import annotations

import logging
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

import requests

from .config import AiConfig


LOG = logging.getLogger("wechat_ai_reply.llm")


class LLMError(RuntimeError):
    """Raised when the language model cannot produce a reply."""


@dataclass(frozen=True)
class ChatTurn:
    role: str
    content: str


class ConversationMemory:
    def __init__(self, max_messages: int) -> None:
        self._max_messages = max(0, max_messages)
        self._items: dict[str, deque[ChatTurn]] = defaultdict(lambda: deque(maxlen=self._max_messages))

    def history(self, conversation_id: str) -> list[ChatTurn]:
        return list(self._items[conversation_id])

    def append(self, conversation_id: str, role: str, content: str) -> None:
        if self._max_messages <= 0:
            return
        self._items[conversation_id].append(ChatTurn(role=role, content=content))


class ChatClient:
    def __init__(self, config: AiConfig) -> None:
        self.config = config

    def create_reply(
        self,
        *,
        conversation_id: str,
        incoming_text: str,
        history: list[ChatTurn],
        context: dict[str, Any],
    ) -> str:
        if self.config.provider == "echo":
            return f"收到：{incoming_text}"
        if self.config.provider != "openai_compatible":
            raise LLMError(f"Unsupported ai.provider: {self.config.provider}")
        return self._create_openai_compatible_reply(
            conversation_id=conversation_id,
            incoming_text=incoming_text,
            history=history,
            context=context,
        )

    def _create_openai_compatible_reply(
        self,
        *,
        conversation_id: str,
        incoming_text: str,
        history: list[ChatTurn],
        context: dict[str, Any],
    ) -> str:
        if not self.config.api_key and not _looks_local(self.config.base_url):
            raise LLMError("OPENAI_API_KEY is empty. Fill .env or set ai.provider: echo for local testing.")

        messages = [{"role": "system", "content": self._system_prompt(context)}]
        messages.extend({"role": item.role, "content": item.content} for item in history)
        messages.append({"role": "user", "content": incoming_text})

        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        url = f"{self.config.base_url}/chat/completions"
        try:
            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=self.config.timeout_seconds,
            )
        except requests.RequestException as exc:
            raise LLMError(f"AI request failed: {exc}") from exc

        if response.status_code >= 400:
            raise LLMError(f"AI request returned HTTP {response.status_code}: {response.text[:500]}")

        data = response.json()
        try:
            reply = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected AI response shape: {data}") from exc

        reply = _clean_reply(reply)
        if not reply:
            raise LLMError("AI returned an empty reply")
        LOG.debug("AI reply generated for %s", conversation_id)
        return reply

    def _system_prompt(self, context: dict[str, Any]) -> str:
        chat_type = "群聊" if context.get("is_group") else "私聊"
        knowledge = str(context.get("knowledge_context") or "").strip()
        knowledge_section = ""
        if knowledge:
            knowledge_section = (
                "\n\n可用业务资料如下。优先依据这些资料回答；资料没有覆盖时，不要编造库存、价格、承诺或政策。\n"
                f"{knowledge}"
            )

        return (
            f"{self.config.system_prompt.strip()}\n\n"
            f"当前场景：{chat_type}。\n"
            f"当前会话 ID：{context.get('conversation_id', '')}。\n"
            "只输出要发给对方的回复正文，不要输出分析过程。"
            f"{knowledge_section}"
        )


def _clean_reply(reply: str) -> str:
    return reply.replace("\r\n", "\n").strip().strip('"').strip()


def _looks_local(base_url: str) -> bool:
    lowered = base_url.lower()
    return "localhost" in lowered or "127.0.0.1" in lowered or "0.0.0.0" in lowered

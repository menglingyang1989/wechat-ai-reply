from __future__ import annotations

import logging
import threading
import time
from collections import deque
from queue import Empty
from typing import Any

from .config import AppConfig
from .knowledge import KnowledgeBase
from .llm import ChatClient, ConversationMemory, LLMError
from .records import EventRecorder


LOG = logging.getLogger("wechat_ai_reply.bot")
BURST_COLLECT_SECONDS = 2.5
BURST_EXTEND_SECONDS = 1.0
BURST_MAX_SECONDS = 5.0


class AutoReplyBot:
    def __init__(
        self,
        config: AppConfig,
        *,
        stop_event: threading.Event | None = None,
        recorder: EventRecorder | None = None,
        knowledge: KnowledgeBase | None = None,
    ) -> None:
        self.config = config
        self.chat = ChatClient(config.ai)
        self.memory = ConversationMemory(config.bot.max_history_messages)
        self.stop_event = stop_event or threading.Event()
        self.recorder = recorder or EventRecorder()
        self.knowledge = knowledge or KnowledgeBase(config.knowledge.file)
        self.self_wxid = ""
        self._last_reply_at: dict[str, float] = {}
        self._seen_ids: set[str] = set()
        self._seen_order: deque[str] = deque(maxlen=2048)
        self._pending_messages: deque[Any] = deque()

    def run(self) -> None:
        wcf = self._create_adapter()
        try:
            if not wcf.is_login():
                raise RuntimeError("WeChat is not logged in. Log in on the PC client first.")

            self.self_wxid = wcf.get_self_wxid()
            LOG.info("Logged in as wxid=%s", self.self_wxid)
            self.recorder.append("service", "WeChat logged in", wxid=self.self_wxid)

            if not wcf.enable_receiving_msg(pyq=False):
                raise RuntimeError("Failed to enable WeChat message receiving.")

            mode = "DRY-RUN" if self.config.bot.dry_run else "SEND"
            LOG.info("Bot is running in %s mode. Press Ctrl+C to stop.", mode)
            self.recorder.append("service", f"Bot running in {mode} mode")
            while not self.stop_event.is_set():
                try:
                    msg = self._next_message(wcf)
                    if msg is None:
                        time.sleep(0.3)
                        continue
                except Empty:
                    time.sleep(0.3)
                    continue
                msg = self._collect_burst(wcf, msg)
                self.handle_message(wcf, msg)
        finally:
            try:
                wcf.cleanup()
            except Exception:
                LOG.exception("Failed to clean up WeChatFerry")
            self.recorder.append("service", "Bot stopped")

    def _create_adapter(self) -> Any:
        adapter = self.config.bot.adapter
        if adapter == "weixin-qt":
            from .adapters import WeixinQtAdapter

            LOG.info("Starting Weixin Qt UI automation adapter...")
            self.recorder.append("service", "Starting Weixin Qt UI automation adapter")
            return WeixinQtAdapter(debug=self.config.wcf.debug)
        if adapter == "wxauto":
            from .adapters import WeixinQtAdapter, WxAutoAdapter

            LOG.info("Starting wxauto UI automation adapter...")
            self.recorder.append("service", "Starting wxauto UI automation adapter")
            try:
                return WxAutoAdapter(debug=self.config.wcf.debug)
            except Exception as exc:
                LOG.warning("Classic wxauto adapter failed, falling back to Weixin Qt adapter: %s", exc)
                self.recorder.append("service", "Falling back to Weixin Qt adapter", error=str(exc))
                return WeixinQtAdapter(debug=self.config.wcf.debug)
        if adapter == "wcferry":
            from wcferry import Wcf

            LOG.info("Starting WeChatFerry client...")
            self.recorder.append("service", "Starting WeChatFerry client")
            return Wcf(
                host=self.config.wcf.host,
                port=self.config.wcf.port,
                debug=self.config.wcf.debug,
                block=self.config.wcf.block_login,
            )
        raise RuntimeError(f"Unsupported bot.adapter: {adapter}")

    def _next_message(self, wcf: Any) -> Any:
        if self._pending_messages:
            return self._pending_messages.popleft()
        return self._poll_adapter_message(wcf)

    def _poll_adapter_message(self, wcf: Any) -> Any:
        try:
            return wcf.get_msg(block=False)
        except TypeError:
            return wcf.get_msg()

    def _collect_burst(self, wcf: Any, first: Any) -> Any:
        if not self._can_merge_burst(first):
            return first

        conversation_id = self._conversation_id(first)
        collected = [first]
        started_at = time.monotonic()
        deadline = started_at + BURST_COLLECT_SECONDS
        max_deadline = started_at + BURST_MAX_SECONDS

        while not self.stop_event.is_set() and time.monotonic() < deadline:
            try:
                msg = self._poll_adapter_message(wcf)
            except Empty:
                time.sleep(0.2)
                continue
            if msg is None:
                time.sleep(0.2)
                continue
            if self._can_merge_burst(msg) and self._conversation_id(msg) == conversation_id:
                collected.append(msg)
                deadline = min(max_deadline, time.monotonic() + BURST_EXTEND_SECONDS)
                continue
            self._pending_messages.append(msg)

        if len(collected) <= 1:
            return first
        return self._merge_burst_messages(collected)

    def _can_merge_burst(self, msg: Any) -> bool:
        try:
            if msg.from_self() or not msg.is_text():
                return False
        except Exception:
            return False
        return bool(self._conversation_id(msg) and self._incoming_text(msg))

    def _merge_burst_messages(self, messages: list[Any]) -> Any:
        first = messages[0]
        texts = [self._incoming_text(msg) for msg in messages if self._incoming_text(msg)]
        ids = [str(getattr(msg, "id", "")) for msg in messages if str(getattr(msg, "id", ""))]
        merged_text = "\n".join(f"客户第{idx}条消息：{text}" for idx, text in enumerate(texts, start=1))
        try:
            setattr(first, "content", merged_text)
            if ids:
                setattr(first, "id", "batch:" + "|".join(ids))
        except Exception:
            LOG.debug("Message object does not allow burst merge mutation")
        return first

    def handle_message(self, wcf: Any, msg: Any) -> None:
        decision, reason = self._should_reply(msg)
        if not decision:
            LOG.debug("Skip message %s: %s", getattr(msg, "id", ""), reason)
            self.recorder.append(
                "skip",
                reason,
                conversation_id=self._conversation_id(msg),
                msg_id=str(getattr(msg, "id", "")),
            )
            return

        conversation_id = self._conversation_id(msg)
        incoming_text = self._incoming_text(msg)
        preview = incoming_text if self.config.bot.log_message_content else _redact(incoming_text)
        LOG.info("Incoming text from %s: %s", conversation_id, preview)
        self.recorder.append("incoming", "Incoming text", conversation_id=conversation_id, text=preview)

        risk_reply = self._risk_reply(incoming_text)
        if risk_reply:
            reply = risk_reply
        else:
            knowledge_context = self.knowledge.retrieve(
                incoming_text,
                max_chars=self.config.knowledge.max_chars,
                top_k=self.config.knowledge.top_k,
            )
            try:
                reply = self.chat.create_reply(
                    conversation_id=conversation_id,
                    incoming_text=incoming_text,
                    history=self.memory.history(conversation_id),
                    context={
                        "conversation_id": conversation_id,
                        "sender": getattr(msg, "sender", ""),
                        "roomid": getattr(msg, "roomid", ""),
                        "is_group": bool(msg.from_group()),
                        "knowledge_context": knowledge_context,
                    },
                )
            except LLMError:
                LOG.exception("AI generation failed for %s", conversation_id)
                self.recorder.append("error", "AI generation failed", conversation_id=conversation_id)
                return

        reply = self._format_reply(reply)
        reply_preview = reply if self.config.bot.log_message_content else _redact(reply)
        if self.config.bot.dry_run:
            LOG.info("[dry-run] Would send to %s: %s", conversation_id, reply_preview)
            self.recorder.append("reply_dry_run", "Reply generated", conversation_id=conversation_id, text=reply_preview)
        else:
            at_sender = getattr(msg, "sender", "") if msg.from_group() and self.config.bot.reply_group_at_sender else ""
            try:
                status = wcf.send_text(reply, conversation_id, aters=at_sender)
            except Exception as exc:
                LOG.exception("send_text raised for %s", conversation_id)
                self.recorder.append("error", f"send_text raised: {exc}", conversation_id=conversation_id)
                return
            if status != 0:
                LOG.error("send_text failed for %s, status=%s", conversation_id, status)
                self.recorder.append("error", "send_text failed", conversation_id=conversation_id, status=status)
                return
            LOG.info("Sent reply to %s: %s", conversation_id, reply_preview)
            self.recorder.append("reply_sent", "Reply sent", conversation_id=conversation_id, text=reply_preview)

        now = time.monotonic()
        self._last_reply_at[conversation_id] = now
        self.memory.append(conversation_id, "user", incoming_text)
        self.memory.append(conversation_id, "assistant", reply)

    def _should_reply(self, msg: Any) -> tuple[bool, str]:
        msg_id = str(getattr(msg, "id", ""))
        if msg_id:
            if msg_id in self._seen_ids:
                return False, "duplicate"
            self._remember_seen(msg_id)

        if msg.from_self():
            return False, "from self"
        if self.config.bot.manual_takeover:
            return False, "manual takeover"
        if not msg.is_text():
            return False, f"unsupported type={getattr(msg, 'type', '')}"

        conversation_id = self._conversation_id(msg)
        sender = str(getattr(msg, "sender", ""))
        if not conversation_id:
            return False, "empty conversation id"
        if self._is_ignored(conversation_id) or self._is_ignored(sender):
            return False, "ignored wxid"
        if self._is_blocked(conversation_id, sender):
            return False, "blocked"
        if not self._is_allowed(conversation_id, sender):
            return False, "not allowed"

        if msg.from_group():
            if not self.config.bot.reply_group:
                return False, "group disabled"
            if self.config.bot.reply_group_only_when_at and not msg.is_at(self.self_wxid):
                return False, "group message without @"
        elif not self.config.bot.reply_private:
            return False, "private disabled"

        text = self._incoming_text(msg)
        if not text:
            return False, "empty text"

        last_reply = self._last_reply_at.get(conversation_id, 0)
        elapsed = time.monotonic() - last_reply
        if elapsed < self.config.bot.cooldown_seconds:
            return False, f"cooldown {elapsed:.1f}s"

        return True, "ok"

    def _risk_reply(self, text: str) -> str:
        if not self.config.bot.handoff_on_risk:
            return ""
        return self.config.bot.handoff_reply if self._has_risk_keyword(text) else ""

    def _has_risk_keyword(self, text: str) -> bool:
        return any(keyword and keyword in text for keyword in self.config.bot.risk_keywords)

    def _conversation_id(self, msg: Any) -> str:
        if msg.from_group():
            return str(getattr(msg, "roomid", ""))
        return str(getattr(msg, "sender", ""))

    def _incoming_text(self, msg: Any) -> str:
        return str(getattr(msg, "content", "")).strip()

    def _format_reply(self, reply: str) -> str:
        text = f"{self.config.bot.reply_prefix}{reply.strip()}{self.config.bot.reply_suffix}".strip()
        max_chars = self.config.bot.max_reply_chars
        if max_chars > 0 and len(text) > max_chars:
            return text[: max_chars - 3].rstrip() + "..."
        return text

    def _remember_seen(self, msg_id: str) -> None:
        if len(self._seen_order) == self._seen_order.maxlen:
            old = self._seen_order.popleft()
            self._seen_ids.discard(old)
        self._seen_order.append(msg_id)
        self._seen_ids.add(msg_id)

    def _is_ignored(self, wxid: str) -> bool:
        if not wxid:
            return False
        if wxid in self.config.bot.ignored_wxids:
            return True
        return any(wxid.startswith(prefix) for prefix in self.config.bot.ignored_prefixes)

    def _is_blocked(self, conversation_id: str, sender: str) -> bool:
        blocked = set(self.config.bot.blocklist)
        return conversation_id in blocked or sender in blocked

    def _is_allowed(self, conversation_id: str, sender: str) -> bool:
        allowed = set(self.config.bot.allowlist)
        if not allowed:
            return True
        return conversation_id in allowed or sender in allowed


def _redact(text: str, max_len: int = 60) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_len:
        return f"<{len(collapsed)} chars>"
    return f"<{len(collapsed)} chars, starts with {collapsed[:12]!r}>"

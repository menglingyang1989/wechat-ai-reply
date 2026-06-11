from __future__ import annotations

import platform
import shutil
import sys
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .bot import AutoReplyBot
from .config import AppConfig, load_config, save_config
from .knowledge import KnowledgeBase, read_knowledge_file
from .llm import ChatClient, LLMError
from .records import EventRecorder


class ControlCenter:
    def __init__(self, config_path: str | Path = "config.yaml") -> None:
        self.config_path = Path(config_path)
        self.config = load_config(self.config_path)
        self.recorder = EventRecorder()
        self.knowledge = KnowledgeBase(self.config.knowledge.file)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop_event: threading.Event | None = None
        self._last_error = ""

    def state(self) -> dict[str, Any]:
        running = self.is_running()
        return {
            "running": running,
            "last_error": self._last_error,
            "today_replies": self.recorder.count_today("reply_sent") + self.recorder.count_today("reply_dry_run"),
            "today_sent": self.recorder.count_today("reply_sent"),
            "today_dry_run": self.recorder.count_today("reply_dry_run"),
            "config": self.public_config(),
            "knowledge": self.knowledge.read(),
            "events": self.recorder.recent(80),
        }

    def public_config(self) -> dict[str, Any]:
        data = asdict(self.config)
        data["ai"]["api_key_configured"] = bool(self.config.ai.api_key)
        data["ai"]["api_key"] = ""
        return data

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        with self._lock:
            if self.is_running():
                return
            self._last_error = ""
            self._stop_event = threading.Event()
            bot = AutoReplyBot(
                self.config,
                stop_event=self._stop_event,
                recorder=self.recorder,
                knowledge=self.knowledge,
            )
            self._thread = threading.Thread(target=self._run_bot, args=(bot,), daemon=True, name="WechatAutoReplyBot")
            self._thread.start()
            self.recorder.append("service", "Start requested from console")

    def stop(self) -> None:
        with self._lock:
            if self._stop_event:
                self._stop_event.set()
            self.recorder.append("service", "Stop requested from console")

    def _run_bot(self, bot: AutoReplyBot) -> None:
        try:
            bot.run()
        except Exception as exc:
            self._last_error = str(exc)
            self.recorder.append("error", f"Bot crashed: {exc}")

    def update_config(self, patch: dict[str, Any]) -> None:
        with self._lock:
            _deep_update_dataclass(self.config, patch)
            self.knowledge = KnowledgeBase(self.config.knowledge.file)
            save_config(self.config, self.config_path)
            self.recorder.append("config", "Configuration saved")

    def save_knowledge(self, text: str) -> None:
        self.knowledge.save(text)
        self.recorder.append("knowledge", "Knowledge base saved", chars=len(text))

    def import_knowledge_bytes(self, filename: str, content: bytes) -> str:
        suffix = Path(filename).suffix
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(content)
            temp_path = Path(handle.name)
        try:
            imported = read_knowledge_file(temp_path)
            current = self.knowledge.read().strip()
            merged = f"{current}\n\n{imported}".strip() if current else imported.strip()
            self.knowledge.save(merged)
            self.recorder.append("knowledge", "Knowledge file imported", filename=filename, chars=len(imported))
            return imported
        finally:
            try:
                temp_path.unlink()
            except OSError:
                pass

    def test_ai(self, text: str) -> str:
        knowledge_context = self.knowledge.retrieve(
            text,
            max_chars=self.config.knowledge.max_chars,
            top_k=self.config.knowledge.top_k,
        )
        client = ChatClient(self.config.ai)
        try:
            reply = client.create_reply(
                conversation_id="console-test",
                incoming_text=text,
                history=[],
                context={
                    "conversation_id": "console-test",
                    "is_group": False,
                    "knowledge_context": knowledge_context,
                },
            )
        except LLMError as exc:
            self.recorder.append("error", f"AI test failed: {exc}")
            raise
        self.recorder.append("ai_test", "AI test completed")
        return reply

    def check_environment(self) -> dict[str, Any]:
        checks = {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "deepseek_model": self.config.ai.model,
            "deepseek_base_url": self.config.ai.base_url,
            "api_key": bool(self.config.ai.api_key),
            "wcferry": False,
            "wxauto": False,
            "wechat_adapter": self.config.bot.adapter,
            "knowledge_file": str(Path(self.config.knowledge.file).resolve()),
        }
        try:
            import wxauto  # noqa: F401

            checks["wxauto"] = True
        except Exception as exc:
            checks["wxauto_error"] = str(exc)
        try:
            import wcferry  # noqa: F401

            checks["wcferry"] = True
        except Exception as exc:
            checks["wcferry_error"] = str(exc)
        self.recorder.append("check", "Environment checked", **checks)
        return checks

    def export_csv(self) -> str:
        target = self.recorder.export_csv()
        self.recorder.append("export", "CSV exported", path=str(target))
        return str(target.resolve())

    def backup(self) -> str:
        events_backup = self.recorder.backup()
        target_dir = events_backup.parent
        knowledge_target = target_dir / f"knowledge-{events_backup.stem.replace('events-', '')}.txt"
        if self.knowledge.path.exists():
            shutil.copy2(self.knowledge.path, knowledge_target)
        else:
            knowledge_target.write_text("", encoding="utf-8")
        self.recorder.append("backup", "Backup completed", path=str(target_dir))
        return str(target_dir.resolve())


def _deep_update_dataclass(target: Any, patch: dict[str, Any]) -> None:
    for key, value in patch.items():
        if not hasattr(target, key):
            continue
        current = getattr(target, key)
        if hasattr(current, "__dataclass_fields__") and isinstance(value, dict):
            _deep_update_dataclass(current, value)
        else:
            setattr(target, key, value)

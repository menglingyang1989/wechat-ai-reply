from __future__ import annotations

import hashlib
import logging
import time
import re
from collections import deque
from dataclasses import dataclass
from queue import Empty, Queue
from typing import Any


LOG = logging.getLogger("wechat_ai_reply.adapters")


@dataclass
class WxAutoMessage:
    id: str
    sender: str
    roomid: str
    content: str
    type: int = 1
    _from_self: bool = False
    _from_group: bool = False

    def from_self(self) -> bool:
        return self._from_self

    def from_group(self) -> bool:
        return self._from_group

    def is_text(self) -> bool:
        return self.type == 1

    def is_at(self, wxid: str) -> bool:
        return f"@{wxid}" in self.content or "@我" in self.content


class WxAutoAdapter:
    def __init__(self, *, debug: bool = False) -> None:
        from wxauto import WeChat

        self.wx = WeChat(debug=debug)
        self._queue: Queue[WxAutoMessage] = Queue()
        self._seen: set[str] = set()
        self._seen_order: deque[str] = deque(maxlen=4096)

    def is_login(self) -> bool:
        return True

    def get_self_wxid(self) -> str:
        return "我"

    def enable_receiving_msg(self, pyq: bool = False) -> bool:
        return True

    def get_msg(self, block: bool = True) -> WxAutoMessage:
        while True:
            self._poll()
            try:
                return self._queue.get(block=False)
            except Empty:
                if not block:
                    raise
                time.sleep(1)

    def send_text(self, msg: str, receiver: str, aters: str = "") -> int:
        at = None
        if aters:
            at = [item.strip() for item in aters.split(",") if item.strip()]
        self.wx.SendMsg(msg, who=receiver, at=at)
        return 0

    def cleanup(self) -> None:
        return None

    def _poll(self) -> None:
        messages = self.wx.GetAllNewMessage()
        for session, items in messages.items():
            for item in items:
                converted = self._convert(session, item)
                if not converted:
                    continue
                if converted.id in self._seen:
                    continue
                self._remember(converted.id)
                self._queue.put(converted)

    def _convert(self, session: str, item: Any) -> WxAutoMessage | None:
        msg_type = getattr(item, "type", "")
        content = str(getattr(item, "content", "") or "").strip()
        if not content:
            return None
        if msg_type not in {"friend", "self"}:
            return None

        sender = str(getattr(item, "sender_remark", "") or getattr(item, "sender", "") or session)
        msg_id = str(getattr(item, "id", "") or f"{session}:{sender}:{content}:{time.time_ns()}")
        from_self = msg_type == "self"
        from_group = bool(session and sender and sender != session and not from_self)
        return WxAutoMessage(
            id=msg_id,
            sender=sender,
            roomid=session if from_group else "",
            content=content,
            _from_self=from_self,
            _from_group=from_group,
        )

    def _remember(self, msg_id: str) -> None:
        if len(self._seen_order) == self._seen_order.maxlen:
            old = self._seen_order.popleft()
            self._seen.discard(old)
        self._seen_order.append(msg_id)
        self._seen.add(msg_id)


class WeixinQtAdapter:
    """Adapter for newer PC WeChat/Weixin Qt UI windows.

    It drives the visible Weixin main window: watch the session list, open the
    changed session, read the latest chat message item, then send through the
    real input box. This avoids DLL injection and works with the newer
    `mmui::MainWindow` UI tree.
    """

    def __init__(self, *, debug: bool = False) -> None:
        from wxauto import uiautomation as uia
        import win32gui

        self.uia = uia
        self.win32gui = win32gui
        self.hwnd = self._find_weixin_hwnd()
        if not self.hwnd:
            raise RuntimeError("没有找到已登录并显示的微信窗口。请先打开 PC 微信并保持主窗口可见。")
        self._show()
        time.sleep(0.5)
        self._queue: Queue[WxAutoMessage] = Queue()
        self._seen: set[str] = set()
        self._seen_order: deque[str] = deque(maxlen=4096)
        self._session_fingerprints: dict[str, str] = {}
        self._active_session_name = ""
        self._active_session_at = 0.0
        self._baseline_sessions()

    def is_login(self) -> bool:
        return bool(self.hwnd)

    def get_self_wxid(self) -> str:
        return "我"

    def enable_receiving_msg(self, pyq: bool = False) -> bool:
        return True

    def get_msg(self, block: bool = True) -> WxAutoMessage:
        while True:
            self._poll()
            try:
                return self._queue.get(block=False)
            except Empty:
                if not block:
                    raise
                time.sleep(1.2)

    def send_text(self, msg: str, receiver: str, aters: str = "") -> int:
        import pyperclip

        self._ensure_main_window()
        edit = self._chat_input_for(receiver, timeout=1.0, allow_active=True)
        selected = True
        if edit is None:
            selected = self._select_session(receiver)
            edit = self._chat_input_for(receiver, timeout=2.5, allow_active=selected)
        if edit is None and not selected:
            raise RuntimeError(f"没有在当前微信会话列表中找到：{receiver}")
        if not edit:
            raise RuntimeError("没有找到微信输入框，请确认微信聊天窗口已打开。")
        edit.Click(simulateMove=False)
        edit.SendKeys("{Ctrl}a{Delete}", waitTime=0.05)
        pyperclip.copy(msg)
        edit.SendKeys("{Ctrl}v", waitTime=0.1)
        send_button = self._find_first(control_type="ButtonControl", name="发送", max_depth=26)
        if send_button:
            send_button.Click(simulateMove=False)
        else:
            edit.SendKeys("{Enter}", waitTime=0.1)
        return 0

    def cleanup(self) -> None:
        return None

    def _baseline_sessions(self) -> None:
        for session in self._read_sessions():
            self._session_fingerprints[session["name"]] = session["fingerprint"]

    def _poll(self) -> None:
        for session in self._read_sessions():
            name = session["name"]
            old_fingerprint = self._session_fingerprints.get(name)
            self._session_fingerprints[name] = session["fingerprint"]
            if old_fingerprint == session["fingerprint"]:
                continue
            if old_fingerprint is None and not session["unread"]:
                continue
            if not session["preview"] or self._looks_like_self_preview(session["preview"]):
                continue
            _, preview_content, _ = self._parse_preview_sender(name, session["preview"])
            is_voice = _looks_like_voice_preview(preview_content)
            if not is_voice and not _looks_like_chat_text(preview_content):
                continue
            if not self._select_session(name, preferred=session.get("control")):
                continue
            self._mark_active_session(name)
            time.sleep(0.45)
            msg = self._message_from_selected_session(session)
            if not msg or msg.id in self._seen:
                continue
            self._remember(msg.id)
            self._queue.put(msg)
            return

    def _read_sessions(self) -> list[dict[str, Any]]:
        self._ensure_main_window()
        sessions = []
        for item in self._find_all(class_name="mmui::ChatSessionCell", max_depth=28):
            parsed = self._parse_session_cell(getattr(item, "Name", ""))
            if parsed:
                parsed["control"] = item
                sessions.append(parsed)
        if not sessions:
            self.hwnd = self._find_weixin_hwnd()
            if self.hwnd:
                self._show()
                time.sleep(0.5)
                for item in self._find_all(class_name="mmui::ChatSessionCell", max_depth=28):
                    parsed = self._parse_session_cell(getattr(item, "Name", ""))
                    if parsed:
                        parsed["control"] = item
                        sessions.append(parsed)
        return sessions

    def _parse_session_cell(self, raw: str) -> dict[str, Any] | None:
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        if len(lines) < 2:
            return None
        name = lines[0]
        unread = any(re.fullmatch(r"\[\d+条\]", line) for line in lines[1:])
        rest = [
            line
            for line in lines[1:]
            if line != "已置顶"
            and not re.fullmatch(r"\[\d+条\]", line)
            and not _looks_like_time_or_date(line)
        ]
        preview = rest[-1] if rest else ""
        if not preview:
            return None
        return {
            "name": name,
            "preview": preview,
            "unread": unread,
            "raw": raw,
            "fingerprint": _fingerprint(raw),
        }

    def _message_from_selected_session(self, session: dict[str, Any]) -> WxAutoMessage | None:
        sender, preview_content, from_group = self._parse_preview_sender(session["name"], session["preview"])
        is_voice = _looks_like_voice_preview(preview_content)
        latest = self._latest_voice_transcript() if is_voice else self._latest_chat_text()
        if is_voice and not latest:
            LOG.info("Voice message detected in %s, but transcript was not produced", session["name"])
            return None
        content = (latest["text"] if latest else preview_content).strip()
        if not _looks_like_chat_text(content) or self._looks_like_self_preview(content):
            return None
        identity = latest["identity"] if latest else session["fingerprint"]
        msg_id = f"weixin-qt:{session['name']}:{sender}:{identity}:{_fingerprint(content)}"
        return WxAutoMessage(
            id=msg_id,
            sender=sender,
            roomid=session["name"] if from_group else "",
            content=content,
            _from_self=False,
            _from_group=from_group,
        )

    def _latest_chat_text(self) -> dict[str, str] | None:
        items = self._find_all(class_name="mmui::ChatTextItemView", limit=120, max_depth=30)
        for item in reversed(items):
            text = str(getattr(item, "Name", "") or "").strip()
            if not _looks_like_chat_text(text):
                continue
            return {"text": text, "identity": self._control_identity(item)}
        return None

    def _latest_voice_transcript(self) -> dict[str, str] | None:
        existing = self._latest_voice_transcript_from_item()
        if existing:
            return existing

        if not self._right_click_latest_voice_to_text():
            return None

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            transcript = self._latest_voice_transcript_from_item()
            if transcript:
                return transcript
            time.sleep(0.3)
        return None

    def _latest_voice_transcript_from_item(self) -> dict[str, str] | None:
        voices = self._find_all(class_name="mmui::ChatVoiceItemView", limit=20, max_depth=35)
        if not voices:
            return None
        voice = voices[-1]
        text = _parse_voice_transcript(str(getattr(voice, "Name", "") or ""))
        if not text:
            return None
        return {"text": text, "identity": self._control_identity(voice)}

    def _right_click_latest_voice_to_text(self) -> bool:
        voices = self._find_all(class_name="mmui::ChatVoiceItemView", limit=20, max_depth=35)
        if not voices:
            return False
        voice = voices[-1]
        for ratio in (0.24, 0.28, 0.32):
            try:
                point = voice.MoveCursorToInnerPos(ratioX=ratio, ratioY=0.5, simulateMove=True)
                if not point:
                    continue
                x, y = point
                time.sleep(0.15)
                self.uia.RightClick(x, y, waitTime=0.2)
                time.sleep(0.2)
                if self._click_voice_to_text_menu_item():
                    return True
                self.uia.Click(x + 180, y + 50, waitTime=0.2)
                return True
            except Exception:
                continue
        return False

    def _click_voice_to_text_menu_item(self) -> bool:
        names = ("语音转文字", "转文字", "转成文字")
        for name in names:
            try:
                item = self.uia.MenuItemControl(Name=name)
                if item.Exists(maxSearchSeconds=0.5, searchIntervalSeconds=0.05):
                    item.Click(simulateMove=False)
                    return True
            except Exception:
                continue
        return False

    def _parse_preview_sender(self, session_name: str, preview: str) -> tuple[str, str, bool]:
        for sep in (":", "："):
            if sep not in preview:
                continue
            prefix, content = preview.split(sep, 1)
            prefix = prefix.strip()
            content = content.strip()
            if prefix and content and _looks_like_group_sender(prefix, session_name):
                return prefix, content, True
        return session_name, preview.strip(), _looks_like_group_name(session_name)

    def _select_session(self, receiver: str, preferred: Any | None = None) -> bool:
        self._ensure_main_window()
        if preferred is not None:
            try:
                preferred.Click(simulateMove=False)
                if self._wait_for_chat_input(timeout=1.2):
                    self._mark_active_session(receiver)
                    return True
            except Exception:
                pass
        for item in self._find_all(class_name="mmui::ChatSessionCell", max_depth=28):
            first = getattr(item, "Name", "").splitlines()[0].strip()
            if first == receiver:
                item.Click(simulateMove=False)
                if self._wait_for_chat_input(timeout=1.8):
                    self._mark_active_session(receiver)
                    return True
                return False
        return self._search_and_select(receiver)

    def _search_and_select(self, receiver: str) -> bool:
        import pyperclip

        search = self._find_first(class_name="mmui::XValidatorTextEdit", name="搜索", max_depth=24)
        if not search:
            return False
        search.Click(simulateMove=False)
        search.SendKeys("{Ctrl}a", waitTime=0.05)
        pyperclip.copy(receiver)
        search.SendKeys("{Ctrl}v", waitTime=0.2)
        time.sleep(0.8)
        for item in self._find_all(control_type="ListItemControl", max_depth=30):
            if receiver in getattr(item, "Name", ""):
                item.Click(simulateMove=False)
                if self._wait_for_chat_input(timeout=1.8):
                    self._mark_active_session(receiver)
                    return True
                return False
        return False

    def _mark_active_session(self, receiver: str) -> None:
        self._active_session_name = receiver
        self._active_session_at = time.monotonic()

    def _is_active_session(self, receiver: str) -> bool:
        if not receiver or receiver != self._active_session_name:
            return False
        return time.monotonic() - self._active_session_at < 180

    def _wait_for_chat_input(self, timeout: float = 2.0) -> Any:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            edit = self._find_first(class_name="mmui::ChatInputField", max_depth=30)
            if edit:
                return edit
            time.sleep(0.15)
        return None

    def _chat_input_for(self, receiver: str, *, timeout: float, allow_active: bool = False) -> Any:
        edit = self._wait_for_chat_input(timeout=timeout)
        if not edit:
            return None
        input_name = str(getattr(edit, "Name", "") or "").strip()
        if input_name == receiver:
            self._mark_active_session(receiver)
            return edit
        if allow_active and self._is_active_session(receiver):
            return edit
        return None

    def _ensure_main_window(self) -> None:
        if self.hwnd and self._is_main_window(self.hwnd):
            self._show()
            return
        self.hwnd = self._find_weixin_hwnd()
        if not self.hwnd:
            raise RuntimeError("没有找到微信主界面。请打开 PC 微信，并停留在微信主窗口。")
        self._show()

    def _show(self) -> None:
        import win32con

        if self.hwnd:
            self.win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
            try:
                self.win32gui.SetForegroundWindow(self.hwnd)
            except Exception:
                pass

    def _root(self) -> Any:
        return self.uia.ControlFromHandle(self.hwnd)

    def _find_first(
        self,
        *,
        class_name: str | None = None,
        control_type: str | None = None,
        name: str | None = None,
        max_depth: int = 30,
    ) -> Any:
        found = self._find_all(
            class_name=class_name,
            control_type=control_type,
            name=name,
            limit=1,
            max_depth=max_depth,
        )
        return found[0] if found else None

    def _find_all(
        self,
        *,
        class_name: str | None = None,
        control_type: str | None = None,
        name: str | None = None,
        limit: int = 500,
        max_depth: int = 30,
    ) -> list[Any]:
        matches = []

        def walk(node: Any, depth: int) -> None:
            if len(matches) >= limit:
                return
            if depth > max_depth:
                return
            try:
                ok = True
                if class_name is not None:
                    ok = ok and node.ClassName == class_name
                if control_type is not None:
                    ok = ok and node.ControlTypeName == control_type
                if name is not None:
                    ok = ok and node.Name == name
                if ok:
                    matches.append(node)
                for child in node.GetChildren():
                    walk(child, depth + 1)
            except Exception:
                return

        walk(self._root(), 0)
        return matches

    def _find_weixin_hwnd(self) -> int:
        visible_candidates = []
        hidden_candidates = []
        main_candidates = []

        def callback(hwnd: int, _: Any) -> None:
            try:
                title = self.win32gui.GetWindowText(hwnd)
                class_name = self.win32gui.GetClassName(hwnd)
                visible = self.win32gui.IsWindowVisible(hwnd)
            except Exception:
                return
            if class_name == "Qt51514QWindowIcon" and title in {"微信", "Weixin"}:
                if self._is_main_window(hwnd):
                    main_candidates.append(hwnd)
                    return
                if visible:
                    visible_candidates.append(hwnd)
                else:
                    hidden_candidates.append(hwnd)

        self.win32gui.EnumWindows(callback, None)
        candidates = main_candidates or visible_candidates or hidden_candidates
        return candidates[0] if candidates else 0

    def _is_main_window(self, hwnd: int) -> bool:
        try:
            root = self.uia.ControlFromHandle(hwnd)
            if getattr(root, "ClassName", "") == "mmui::MainWindow":
                return True
        except Exception:
            return False
        return False

    def _control_identity(self, control: Any) -> str:
        parts = [str(getattr(control, "Name", "")), str(getattr(control, "ClassName", ""))]
        try:
            parts.append(str(control.GetRuntimeId()))
        except Exception:
            try:
                parts.append(str(control.BoundingRectangle))
            except Exception:
                pass
        return _fingerprint("|".join(parts))

    def _looks_like_self_preview(self, text: str) -> bool:
        return text.startswith(("你:", "你：", "我:", "我：", "你撤回", "我撤回"))

    def _remember(self, msg_id: str) -> None:
        if len(self._seen_order) == self._seen_order.maxlen:
            old = self._seen_order.popleft()
            self._seen.discard(old)
        self._seen_order.append(msg_id)
        self._seen.add(msg_id)


def _looks_like_time_or_date(text: str) -> bool:
    return bool(
        re.fullmatch(r"\d{1,2}:\d{2}", text)
        or re.fullmatch(r"\d{1,2}/\d{1,2}", text)
        or re.fullmatch(r"\d{4}[/-]\d{1,2}[/-]\d{1,2}", text)
        or re.fullmatch(r"(昨天|前天|星期[一二三四五六日天])\s+\d{1,2}:\d{2}", text)
        or text in {"昨天", "前天", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日", "星期天"}
    )


def _looks_like_chat_text(text: str) -> bool:
    if not text or _looks_like_time_or_date(text):
        return False
    if _looks_like_voice_preview(text):
        return False
    if text in {"[图片]", "[视频]", "[语音]", "[表情]", "[动画表情]", "[文件]", "[链接]", "[位置]", "[聊天记录]"}:
        return False
    if text.startswith(("以下为新消息", "以上是打招呼的内容", "你撤回", "对方撤回")):
        return False
    return True


def _looks_like_voice_preview(text: str) -> bool:
    cleaned = "".join((text or "").split())
    return (
        cleaned in {"[语音]", "语音", "未播放", "已播放"}
        or cleaned.startswith("[语音")
        or bool(re.fullmatch(r"语音\d*[\"”″]?秒?", cleaned))
    )


def _parse_voice_transcript(text: str) -> str:
    cleaned = "".join(text.split())
    if not cleaned.startswith("语音"):
        return ""
    rest = cleaned.removeprefix("语音")
    rest = re.sub(r"^\d+", "", rest)
    rest = rest.lstrip('"”″')
    if rest.startswith("秒"):
        rest = rest.removeprefix("秒")
    transcript = rest.strip()
    if not transcript:
        return ""
    return transcript if _looks_like_chat_text(transcript) else ""


def _looks_like_group_name(name: str) -> bool:
    return any(token in name for token in ("群", "班级", "会员群", "交流群", "工作群"))


def _looks_like_group_sender(prefix: str, session_name: str) -> bool:
    if not prefix or prefix in {"你", "我"}:
        return False
    if prefix.lower() in {"http", "https"}:
        return False
    if len(prefix) > 24 or any(ch.isspace() for ch in prefix):
        return False
    return _looks_like_group_name(session_name) or bool(re.search(r"[\u4e00-\u9fffA-Za-z]", prefix))


def _fingerprint(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", errors="ignore")).hexdigest()[:16]

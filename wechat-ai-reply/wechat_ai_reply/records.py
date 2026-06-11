from __future__ import annotations

import csv
import json
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any


class EventRecorder:
    def __init__(self, path: str | Path = "data/events.jsonl") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._recent: list[dict[str, Any]] = []

    def append(self, kind: str, message: str, **meta: Any) -> dict[str, Any]:
        event = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "kind": kind,
            "message": message,
            "meta": meta,
        }
        line = json.dumps(event, ensure_ascii=False)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            self._recent.append(event)
            self._recent = self._recent[-200:]
        return event

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            if self._recent:
                return list(self._recent[-limit:])

        events = self._read_all()
        return events[-limit:]

    def count_today(self, kind: str | None = None) -> int:
        today = datetime.now().date().isoformat()
        count = 0
        for event in self._read_all():
            if not event.get("ts", "").startswith(today):
                continue
            if kind and event.get("kind") != kind:
                continue
            count += 1
        return count

    def export_csv(self, path: str | Path = "data/events.csv") -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        events = self._read_all()
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["ts", "kind", "message", "meta"])
            for event in events:
                writer.writerow([
                    event.get("ts", ""),
                    event.get("kind", ""),
                    event.get("message", ""),
                    json.dumps(event.get("meta", {}), ensure_ascii=False),
                ])
        return target

    def backup(self, directory: str | Path = "data/backups") -> Path:
        target_dir = Path(directory)
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = target_dir / f"events-{stamp}.jsonl"
        if self.path.exists():
            shutil.copy2(self.path, target)
        else:
            target.write_text("", encoding="utf-8")
        return target

    def _read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        events = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return events


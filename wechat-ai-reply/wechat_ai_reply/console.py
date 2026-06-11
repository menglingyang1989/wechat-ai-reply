from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .config import load_config
from .manager import ControlCenter


LOG = logging.getLogger("wechat_ai_reply.console")
WEB_ROOT = Path(__file__).with_name("web")


def run_console(config_path: str = "config.yaml", host: str | None = None, port: int | None = None) -> None:
    center = ControlCenter(config_path)
    host = host or center.config.console.host
    port = port or center.config.console.port
    setup_logging(center.config.logging.level, center.config.logging.file)

    class Handler(ControlPanelHandler):
        control_center = center

    server = ThreadingHTTPServer((host, port), Handler)
    LOG.info("Control console is running at http://%s:%s", host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOG.info("Console stopped by user")
    finally:
        center.stop()
        server.server_close()


class ControlPanelHandler(BaseHTTPRequestHandler):
    control_center: ControlCenter

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path in {"/", "/index.html"}:
            self._serve_file(WEB_ROOT / "index.html", "text/html; charset=utf-8")
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path.startswith("/static/"):
            target = WEB_ROOT / path.removeprefix("/static/")
            self._serve_file(target)
            return
        if path == "/api/status":
            self._send_json(self.control_center.state())
            return
        self.send_error(404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/start":
                self.control_center.start()
                self._send_json({"ok": True, "state": self.control_center.state()})
            elif path == "/api/stop":
                self.control_center.stop()
                self._send_json({"ok": True, "state": self.control_center.state()})
            elif path == "/api/config":
                payload = self._read_json()
                self.control_center.update_config(payload)
                self._send_json({"ok": True, "state": self.control_center.state()})
            elif path == "/api/knowledge":
                payload = self._read_json()
                self.control_center.save_knowledge(str(payload.get("text", "")))
                self._send_json({"ok": True, "state": self.control_center.state()})
            elif path == "/api/import":
                imported = self._read_import()
                self._send_json({"ok": True, "imported_chars": len(imported), "state": self.control_center.state()})
            elif path == "/api/test-ai":
                payload = self._read_json()
                reply = self.control_center.test_ai(str(payload.get("text", "")))
                self._send_json({"ok": True, "reply": reply, "state": self.control_center.state()})
            elif path == "/api/check":
                self._send_json({"ok": True, "checks": self.control_center.check_environment()})
            elif path == "/api/export":
                self._send_json({"ok": True, "path": self.control_center.export_csv()})
            elif path == "/api/backup":
                self._send_json({"ok": True, "path": self.control_center.backup()})
            else:
                self.send_error(404)
        except Exception as exc:
            LOG.exception("API error")
            self._send_json({"ok": False, "error": str(exc)}, status=500)

    def log_message(self, fmt: str, *args) -> None:
        LOG.debug("%s - %s", self.client_address[0], fmt % args)

    def _serve_file(self, path: Path, content_type: str | None = None) -> None:
        try:
            resolved = path.resolve()
            root = WEB_ROOT.resolve()
            if root not in resolved.parents and resolved != root:
                self.send_error(403)
                return
            if not resolved.exists() or not resolved.is_file():
                self.send_error(404)
                return
            data = resolved.read_bytes()
            content_type = content_type or mimetypes.guess_type(str(resolved))[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            self.send_error(404)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        return json.loads(raw or "{}")

    def _read_import(self) -> str:
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            payload = self._read_json()
            filename = str(payload.get("filename", "knowledge.txt"))
            content = str(payload.get("content", "")).encode("utf-8")
            return self.control_center.import_knowledge_bytes(filename, content)

        filename, content = self._read_multipart_file(content_type)
        return self.control_center.import_knowledge_bytes(filename, content)

    def _read_multipart_file(self, content_type: str) -> tuple[str, bytes]:
        boundary_match = re.search(r"boundary=(?P<boundary>[^;]+)", content_type)
        if not boundary_match:
            raise ValueError("Missing multipart boundary")
        boundary = boundary_match.group("boundary").strip('"').encode("utf-8")
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        marker = b"--" + boundary
        for part in body.split(marker):
            if b'name="file"' not in part:
                continue
            header_blob, _, data = part.partition(b"\r\n\r\n")
            if not data:
                continue
            data = data.rstrip(b"\r\n-")
            header_text = header_blob.decode("utf-8", errors="ignore")
            filename_match = re.search(r'filename="(?P<filename>[^"]*)"', header_text)
            filename = Path(filename_match.group("filename") if filename_match else "knowledge.txt").name
            return filename, data
        raise ValueError("No uploaded file field named 'file'")

    def _send_json(self, payload: dict, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def setup_logging(level: str, log_file: str) -> None:
    Path(log_file).parent.mkdir(parents=True, exist_ok=True)
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root = logging.getLogger()
    root.setLevel(numeric_level)
    root.handlers.clear()

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)


def main() -> int:
    parser = argparse.ArgumentParser(description="WeChat AI control console")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()

    cfg = load_config(args.config)
    setup_logging(cfg.logging.level, cfg.logging.file)
    run_console(args.config, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from .bot import AutoReplyBot
from .config import ConfigError, load_config
from .llm import ChatClient, LLMError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="WeChat AI auto-reply bot")
    parser.add_argument("--config", default="config.yaml", help="Path to YAML config file")
    parser.add_argument("--dry-run", action="store_true", help="Log replies without sending")
    parser.add_argument("--send", action="store_true", help="Actually send replies to WeChat")
    parser.add_argument("--test-ai", metavar="TEXT", help="Call the AI provider once and print the reply")
    parser.add_argument("--console", action="store_true", help="Start the local web control console")
    args = parser.parse_args(argv)

    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        cfg.bot.dry_run = True
    if args.send:
        cfg.bot.dry_run = False

    setup_logging(cfg.logging.level, cfg.logging.file)

    if args.console:
        from .console import run_console

        if args.dry_run:
            os.environ["DRY_RUN"] = "true"
        if args.send:
            os.environ["DRY_RUN"] = "false"
        run_console(args.config)
        return 0

    if args.test_ai:
        return test_ai(cfg, args.test_ai)

    try:
        AutoReplyBot(cfg).run()
    except KeyboardInterrupt:
        logging.getLogger("wechat_ai_reply").info("Stopped by user.")
        return 0
    except Exception:
        logging.getLogger("wechat_ai_reply").exception("Bot stopped because of an error")
        return 1


def setup_logging(level: str, log_file: str) -> None:
    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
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

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)


def test_ai(cfg, text: str) -> int:
    client = ChatClient(cfg.ai)
    try:
        reply = client.create_reply(
            conversation_id="test",
            incoming_text=text,
            history=[],
            context={"conversation_id": "test", "is_group": False},
        )
    except LLMError as exc:
        logging.getLogger("wechat_ai_reply").error("AI test failed: %s", exc)
        return 1

    print(reply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

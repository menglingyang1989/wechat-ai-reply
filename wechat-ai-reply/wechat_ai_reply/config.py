from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Optional

try:
    import yaml
except ImportError:  # pragma: no cover - handled at runtime with a clear error.
    yaml = None

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dependency is listed in requirements.
    load_dotenv = None


_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")


@dataclass
class WcfConfig:
    host: Optional[str] = None
    port: int = 10086
    debug: bool = False
    block_login: bool = True


@dataclass
class ConsoleConfig:
    host: str = "127.0.0.1"
    port: int = 8876


@dataclass
class KnowledgeConfig:
    file: str = "data/knowledge.txt"
    max_chars: int = 2400
    top_k: int = 5


@dataclass
class BotConfig:
    adapter: str = "weixin-qt"
    dry_run: bool = True
    manual_takeover: bool = False
    reply_private: bool = True
    reply_group: bool = False
    reply_group_only_when_at: bool = True
    reply_group_at_sender: bool = False
    cooldown_seconds: float = 8.0
    max_reply_chars: int = 900
    max_history_messages: int = 8
    log_message_content: bool = False
    reply_prefix: str = ""
    reply_suffix: str = ""
    allowlist: list[str] = field(default_factory=list)
    blocklist: list[str] = field(default_factory=list)
    ignored_wxids: list[str] = field(default_factory=lambda: ["filehelper"])
    ignored_prefixes: list[str] = field(default_factory=lambda: ["gh_"])
    handoff_on_risk: bool = True
    handoff_reply: str = "这个我先帮你记录，稍后让本人确认后回复你。"
    risk_keywords: list[str] = field(
        default_factory=lambda: ["转账", "验证码", "密码", "银行卡", "借钱", "合同", "退款", "发票", "定金"]
    )


@dataclass
class AiConfig:
    provider: str = "openai_compatible"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    temperature: float = 0.6
    timeout_seconds: int = 60
    max_tokens: int = 512
    system_prompt: str = (
        "你正在替用户回复微信消息。请自然、简洁、可靠地回复；"
        "高风险内容不要替用户做承诺或决定。"
    )


@dataclass
class LoggingConfig:
    level: str = "INFO"
    file: str = "logs/wechat-ai-reply.log"


@dataclass
class AppConfig:
    console: ConsoleConfig = field(default_factory=ConsoleConfig)
    wcf: WcfConfig = field(default_factory=WcfConfig)
    knowledge: KnowledgeConfig = field(default_factory=KnowledgeConfig)
    bot: BotConfig = field(default_factory=BotConfig)
    ai: AiConfig = field(default_factory=AiConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)


class ConfigError(RuntimeError):
    """Raised when the bot configuration cannot be loaded."""


def load_config(path: str | Path = "config.yaml") -> AppConfig:
    config_path = Path(path)
    if load_dotenv:
        load_dotenv(config_path.parent / ".env")
        load_dotenv()

    raw: dict[str, Any] = {}
    if config_path.exists():
        if yaml is None:
            raise ConfigError("PyYAML is not installed. Run: pip install -r requirements.txt")
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        if loaded:
            if not isinstance(loaded, dict):
                raise ConfigError(f"Config file must be a YAML mapping: {config_path}")
            raw = loaded

    raw = _expand_env(raw)
    cfg = AppConfig(
        console=_build_dataclass(ConsoleConfig, raw.get("console", {})),
        wcf=_build_dataclass(WcfConfig, raw.get("wcf", {})),
        knowledge=_build_dataclass(KnowledgeConfig, raw.get("knowledge", {})),
        bot=_build_dataclass(BotConfig, raw.get("bot", {})),
        ai=_build_dataclass(AiConfig, raw.get("ai", {})),
        logging=_build_dataclass(LoggingConfig, raw.get("logging", {})),
    )
    _apply_env_overrides(cfg)
    _normalize_config(cfg)
    return cfg


def _expand_env(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _expand_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env(item) for item in value]
    if not isinstance(value, str):
        return value

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        default = match.group(2) or ""
        return os.getenv(name, default)

    return _ENV_PATTERN.sub(replace, value)


def _build_dataclass(cls, data: Any):
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"{cls.__name__} must be a mapping")

    allowed = {field.name for field in fields(cls)}
    kwargs = {key: value for key, value in data.items() if key in allowed}
    return cls(**kwargs)


def _apply_env_overrides(cfg: AppConfig) -> None:
    if "DRY_RUN" in os.environ:
        cfg.bot.dry_run = _to_bool(os.environ["DRY_RUN"])
    if os.getenv("OPENAI_BASE_URL"):
        cfg.ai.base_url = os.environ["OPENAI_BASE_URL"]
    if os.getenv("DEEPSEEK_BASE_URL"):
        cfg.ai.base_url = os.environ["DEEPSEEK_BASE_URL"]
    if os.getenv("OPENAI_API_KEY"):
        cfg.ai.api_key = os.environ["OPENAI_API_KEY"]
    if os.getenv("DEEPSEEK_API_KEY"):
        cfg.ai.api_key = os.environ["DEEPSEEK_API_KEY"]
    if os.getenv("OPENAI_MODEL"):
        cfg.ai.model = os.environ["OPENAI_MODEL"]
    if os.getenv("DEEPSEEK_MODEL"):
        cfg.ai.model = os.environ["DEEPSEEK_MODEL"]


def _normalize_config(cfg: AppConfig) -> None:
    if cfg.wcf.host in ("", "null", "None"):
        cfg.wcf.host = None

    cfg.ai.provider = cfg.ai.provider.strip().lower()
    cfg.ai.base_url = (cfg.ai.base_url or "https://api.openai.com/v1").rstrip("/")
    cfg.ai.model = cfg.ai.model or "deepseek-chat"

    cfg.bot.adapter = cfg.bot.adapter.strip().lower() or "wcferry"
    cfg.bot.allowlist = _normalize_list(cfg.bot.allowlist)
    cfg.bot.blocklist = _normalize_list(cfg.bot.blocklist)
    cfg.bot.ignored_wxids = _normalize_list(cfg.bot.ignored_wxids)
    cfg.bot.ignored_prefixes = _normalize_list(cfg.bot.ignored_prefixes)
    cfg.bot.risk_keywords = _normalize_list(cfg.bot.risk_keywords)
    cfg.logging.level = cfg.logging.level.upper()


def _normalize_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return [str(item).strip() for item in value if str(item).strip()]


def _to_bool(value: str | bool) -> bool:
    if isinstance(value, bool):
        return value
    return value.strip().lower() in {"1", "true", "yes", "on", "y"}


def config_to_dict(cfg: AppConfig) -> dict[str, Any]:
    return asdict(cfg)


def save_config(cfg: AppConfig, path: str | Path = "config.yaml", *, include_secrets: bool = False) -> None:
    if yaml is None:
        raise ConfigError("PyYAML is not installed. Run: pip install -r requirements.txt")
    data = config_to_dict(cfg)
    if not include_secrets:
        data["ai"]["api_key"] = "${DEEPSEEK_API_KEY:-}"
    Path(path).write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120),
        encoding="utf-8",
    )

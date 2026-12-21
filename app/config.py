"""赛事配置读取。

所有路径都相对项目根目录解析（app/config.py 的上一级），不硬编码绝对路径。
配置本体只有一份：config/tournament.yaml，改配置不改代码。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

# ---------------------------------------------------------------- 路径

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config" / "tournament.yaml"


def _resolve(raw: str | Path) -> Path:
    """相对路径按项目根解析。"""
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (PROJECT_ROOT / path)


# ---------------------------------------------------------------- YAML


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """读取 tournament.yaml，返回 dict。文件缺失时返回空 dict（页面仍可打开）。"""
    target = _resolve(path) if path else CONFIG_PATH
    try:
        with target.open("r", encoding="utf-8") as fp:
            data = yaml.safe_load(fp)
    except FileNotFoundError:
        return {}
    return data if isinstance(data, dict) else {}


CONFIG: dict[str, Any] = load_config()


def cfg(*keys: str, default: Any = None) -> Any:
    """按层级取配置：cfg("tournament", "periods", default=4)。"""
    node: Any = CONFIG
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node if node is not None else default


# ---------------------------------------------------------------- 数据库

_db_env = os.environ.get("DB_PATH", "").strip()
DB_PATH: Path = (
    _resolve(_db_env) if _db_env else (PROJECT_ROOT / "db" / "weipenguin.db")
)


INVITE_CODE = os.getenv("INVITE_CODE", "").strip()
STAGE_LABELS = {
    "signup": "报名中",
    "score_public": "分数公示",
    "score_locked": "分数已锁定",
    "captain_vote": "话事人投票",
    "captains_set": "话事人已选出",
    "ongoing": "赛季进行中",
    "finished": "赛季结束",
    "ended_early": "提前结束",
}


def agent_config() -> dict[str, Any]:
    """Only the server environment can select a model or destination."""
    provider = os.getenv("FISH_PROVIDER", "chat").strip().lower()
    prefix = "FISH_"
    if provider == "responses" and (
        os.getenv("FISH_RESPONSES_BASE_URL") or os.getenv("FISH_RESPONSES_MODEL")
    ):
        # Never mix a partial protocol-specific pair with another destination.
        prefix = "FISH_RESPONSES_"
    return {
        "display_name": cfg("agent", "display_name", default="万能的大肥鱼"),
        "provider": provider,
        "base_url": os.getenv(prefix + "BASE_URL", "").strip(),
        "model": os.getenv(prefix + "MODEL", "").strip(),
        "temperature": cfg("agent", "temperature", default=0.7),
        "max_tokens": cfg("agent", "max_tokens", default=1200),
        "api_key": os.getenv("FISH_API_KEY", "").strip(),
    }

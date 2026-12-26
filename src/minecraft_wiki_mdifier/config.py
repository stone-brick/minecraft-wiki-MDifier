"""
配置文件管理

优先级（低→高）：代码默认值 < 配置文件 < 环境变量 MDIFFER_* < 显式传参
"""

from __future__ import annotations

import json
import os
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from minecraft_wiki_mdifier.exceptions import ConfigError

CONFIG_PATH = (
    Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config")) / "mdifier" / "config.toml"
)

# 可配置项及类型（用于验证与转换）
CONFIG_KEYS: dict[str, type] = {
    "lang": str,
    "variant": str,
    "workers": int,
    "output_dir": str,
    "marker_format": str,
    "no_markers": bool,
    "keep_table_images": bool,
}

# 代码默认值
DEFAULT_CONFIG: dict[str, Any] = {
    "lang": "zh",
    "variant": None,  # None 表示使用 lang 对应的内置默认值
    "workers": 4,
    "output_dir": None,
    "marker_format": None,  # None 表示使用 converter 默认
    "no_markers": False,
    "keep_table_images": False,  # 默认将表格图片移到表后引用
}


def _coerce_value(key: str, value: Any) -> Any:
    """按字段声明的类型转换；字符串字段绝不猜成数字或布尔。"""
    expected = CONFIG_KEYS[key]
    if expected is bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"true", "yes", "1", "on"}:
                return True
            if normalized in {"false", "no", "0", "off"}:
                return False
        raise ConfigError(f"配置项 {key} 需要布尔值，收到: {value!r}")
    if expected is int:
        if isinstance(value, bool):
            raise ConfigError(f"配置项 {key} 需要整数，收到: {value!r}")
        if isinstance(value, int):
            return value
        try:
            return int(str(value).strip())
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"配置项 {key} 需要整数，收到: {value!r}") from exc
    if not isinstance(value, str):
        raise ConfigError(f"配置项 {key} 需要字符串，收到: {value!r}")
    return value


def _load_config_with_sources() -> tuple[dict[str, Any], dict[str, str]]:
    config = DEFAULT_CONFIG.copy()
    sources = {key: "default" for key in CONFIG_KEYS}

    # 1. 读配置文件
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "rb") as handle:
                file_config = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"读取配置文件失败 ({CONFIG_PATH}): {exc}") from exc
        defaults = file_config.get("defaults")
        if defaults is not None and not isinstance(defaults, dict):
            raise ConfigError("配置文件中的 defaults 必须是表")
        for key, value in (defaults or {}).items():
            if key in CONFIG_KEYS:
                config[key] = _coerce_value(key, value)
                sources[key] = "file"

    # 2. 环境变量覆盖（仅已定义的 key）
    for key in CONFIG_KEYS:
        env_val = os.getenv(f"MDIFFER_{key.upper()}")
        if env_val is not None:
            config[key] = _coerce_value(key, env_val)
            sources[key] = "env"

    return config, sources


def load_config() -> dict[str, Any]:
    """
    加载配置，合并三层：
    默认值 < 配置文件 < 环境变量 MDIFFER_*
    """
    return _load_config_with_sources()[0]


def load_config_with_sources() -> tuple[dict[str, Any], dict[str, str]]:
    """一次读取同时返回配置值与每个 key 的来源。"""
    return _load_config_with_sources()


def get_config_source() -> dict[str, str]:
    """
    返回每个 key 的实际来源：'default' | 'file' | 'env'
    """
    return _load_config_with_sources()[1]


def _write_config_file(content: str) -> None:
    tmp_path: str | None = None
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=CONFIG_PATH.parent, prefix=f"{CONFIG_PATH.name}.", suffix=".tmp"
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_path, CONFIG_PATH)
    except OSError as exc:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise ConfigError(f"写入配置文件失败 ({CONFIG_PATH}): {exc}") from exc


def save_config(key: str, value: Any) -> None:
    """
    保存配置项到文件（按 CONFIG_KEYS 声明的类型转换）。
    key 必须是 CONFIG_KEYS 中定义的项。
    """
    if key not in CONFIG_KEYS:
        raise ConfigError(f"未知的配置项: {key}")
    value = _coerce_value(key, value)

    # 读出现有配置
    existing: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "rb") as handle:
                existing = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"读取配置文件失败 ({CONFIG_PATH}): {exc}") from exc

    defaults = existing.setdefault("defaults", {})
    if not isinstance(defaults, dict):
        raise ConfigError("配置文件中的 defaults 必须是表")
    defaults[key] = value

    # 手动写 TOML，字符串使用 JSON 基本字符串转义（同时兼容 TOML）。
    lines = ["[defaults]\n"]
    for name, item in defaults.items():
        if isinstance(item, bool):
            lines.append(f"{name} = {'true' if item else 'false'}\n")
        elif isinstance(item, int):
            lines.append(f"{name} = {item}\n")
        elif isinstance(item, str):
            lines.append(f"{name} = {json.dumps(item, ensure_ascii=False)}\n")
        else:
            raise ConfigError(f"配置项 {name} 的值类型不支持写入: {type(item).__name__}")
    _write_config_file("".join(lines))

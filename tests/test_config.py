"""配置类型、环境变量、TOML 转义与错误映射测试。"""

import pytest

from minecraft_wiki_mdifier import config as config_mod
from minecraft_wiki_mdifier.config import (
    load_config,
    load_config_with_sources,
    save_config,
)
from minecraft_wiki_mdifier.exceptions import ConfigError


def test_string_fields_are_never_guessed_as_other_types():
    save_config("output_dir", "2026")
    save_config("lang", "1")
    save_config("marker_format", "true")
    cfg = load_config()
    assert cfg["output_dir"] == "2026"
    assert cfg["lang"] == "1"
    assert cfg["marker_format"] == "true"


def test_workers_and_boolean_fields_use_declared_types():
    save_config("workers", "8")
    save_config("no_markers", "true")
    cfg = load_config()
    assert cfg["workers"] == 8
    assert cfg["no_markers"] is True
    with pytest.raises(ConfigError):
        save_config("workers", "many")
    with pytest.raises(ConfigError):
        save_config("no_markers", "maybe")


def test_windows_path_with_backslashes_roundtrips():
    value = r"D:\Projects\out a"
    save_config("output_dir", value)
    assert load_config()["output_dir"] == value
    assert load_config_with_sources()[1]["output_dir"] == "file"


def test_env_variables_are_typed_per_field(monkeypatch):
    monkeypatch.setenv("MDIFFER_WORKERS", "6")
    monkeypatch.setenv("MDIFFER_NO_MARKERS", "false")
    monkeypatch.setenv("MDIFFER_OUTPUT_DIR", "2026")
    cfg, sources = load_config_with_sources()
    assert cfg["workers"] == 6
    assert cfg["no_markers"] is False
    assert cfg["output_dir"] == "2026"
    assert sources["workers"] == sources["no_markers"] == sources["output_dir"] == "env"


def test_invalid_toml_raises_config_error():
    path = config_mod.CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[defaults]\nworkers = [\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config()

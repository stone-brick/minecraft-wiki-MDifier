"""共享 fixtures"""

from unittest.mock import MagicMock

import pytest

from minecraft_wiki_mdifier.wiki import WikiPage


@pytest.fixture(autouse=True)
def isolate_runtime_paths(tmp_path, monkeypatch):
    """每个测试使用独立缓存/配置，禁止触碰开发者真实用户目录。"""
    from minecraft_wiki_mdifier import cache as cache_mod
    from minecraft_wiki_mdifier import config as config_mod
    from minecraft_wiki_mdifier import lib as lib_mod

    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(cache_mod, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(cache_mod, "CACHE_FILE", cache_dir / "templates.json")
    monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "config.toml")
    monkeypatch.setattr(lib_mod, "_config", config_mod.DEFAULT_CONFIG.copy())
    cache_mod.reset_persistent_cache()
    yield
    cache_mod.reset_persistent_cache()


@pytest.fixture
def wiki_page_factory():
    """构造测试 WikiPage"""

    def _make(
        title: str = "测试页面", content: str = "{{Hatnote|test}}", source: str = "api"
    ) -> WikiPage:
        return WikiPage(title=title, content=content, source=source)

    return _make


@pytest.fixture
def expander_mock():
    """TemplateExpander mock，返回标准展开结果"""
    mock = MagicMock()
    mock.expand.return_value = {
        "html": "<div class='hatnote'>test</div>",
        "class": "hatnote",
        "text": "test",
        "format": "text",
        "table": None,
    }
    return mock


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    """把缓存目录临时重定向到 tmp_path"""
    from minecraft_wiki_mdifier import cache as cache_mod

    monkeypatch.setattr(cache_mod, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(cache_mod, "CACHE_FILE", tmp_path / "templates.json")
    return tmp_path

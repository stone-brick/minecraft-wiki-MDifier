"""
模板展开服务

负责 MediaWiki API 请求、模板缓存、single-flight 与页面上下文；
展开 HTML 的纯解析逻辑位于 rendering.html_extraction.TemplateHtmlParser。
"""

from __future__ import annotations

import base64
import logging
import re
import threading
from concurrent.futures import Future

import requests

from minecraft_wiki_mdifier._session import create_session
from minecraft_wiki_mdifier._validators import validate_lang
from minecraft_wiki_mdifier.exceptions import WikiAPIError
from minecraft_wiki_mdifier.rendering.html_extraction import TemplateHtmlParser
from minecraft_wiki_mdifier.wiki import LANG_CONFIG

_logger = logging.getLogger(__name__)

# 展开结果包含已解析的 table 矩阵；提取规则变化时必须换命名空间，
# 否则持久缓存会让旧结果继续生效。
TEMPLATE_RESULT_CACHE_VERSION = "v5"


def _encode_cache_value(v: str) -> str:
    """URL-safe base64 编码，避免分隔符冲突。"""
    return base64.urlsafe_b64encode(v.encode("utf-8")).decode("ascii")


class TemplateExpander:
    """模板展开服务：网络、缓存与并发协调。"""

    def __init__(
        self,
        lang: str = "zh",
        variant: str | None = None,
        template_cache: dict | None = None,
        cache_lock: threading.Lock | None = None,
        parser: TemplateHtmlParser | None = None,
    ):
        validate_lang(lang)
        self.lang = lang
        self.variant = variant if variant is not None else LANG_CONFIG[lang]["variant"]
        self.api_url = LANG_CONFIG[lang]["api"]
        self.session = create_session()
        self.parser = parser or TemplateHtmlParser()
        self._template_cache = template_cache if template_cache is not None else {}
        self._cache_lock = cache_lock if cache_lock is not None else threading.Lock()
        # 正在展开的缓存键 -> Future；同 key 并发只发一次请求。
        self._in_flight: dict[str, Future] = {}
        # 本实例实际使用（命中或新展开）的缓存键，供 convert_detailed 筛选。
        self._used_cache_keys: set[str] = set()

    def expand(self, template_call: str, page_title: str | None = None) -> dict:
        """展开模板调用，按 lang/variant/页面标题/调用文本隔离缓存。"""
        page_context = page_title or ""
        cache_key = _encode_cache_value(
            f"{TEMPLATE_RESULT_CACHE_VERSION}:"
            f"{int(getattr(self.parser, 'keep_table_images', False))}:"
            f"{self.lang}:{self.variant}:{page_context}:{template_call}"
        )
        with self._cache_lock:
            if cache_key in self._template_cache:
                self._used_cache_keys.add(cache_key)
                return self._template_cache[cache_key]
            future = self._in_flight.get(cache_key)
            if future is None:
                future = Future()
                self._in_flight[cache_key] = future
                owner = True
            else:
                owner = False

        if not owner:
            return future.result()

        try:
            result = self._expand_via_parse(template_call, page_title)
        except BaseException as exc:
            with self._cache_lock:
                self._in_flight.pop(cache_key, None)
                self._used_cache_keys.add(cache_key)
            future.set_exception(exc)
            raise

        with self._cache_lock:
            self._template_cache[cache_key] = result
            self._used_cache_keys.add(cache_key)
            self._in_flight.pop(cache_key, None)
            future.set_result(result)
        return result

    def get_used_cache(self) -> dict:
        """返回本实例实际使用过的模板缓存条目（浅拷贝）。"""
        with self._cache_lock:
            return {
                key: self._template_cache[key]
                for key in self._used_cache_keys
                if key in self._template_cache
            }

    def _expand_via_parse(self, template_call: str, page_title: str | None = None) -> dict:
        """通过 action=parse 展开模板并交给纯 HTML 解析器处理。"""
        params = {
            "action": "parse",
            "text": template_call,
            "format": "json",
            "prop": "text",
            "variant": self.variant,
        }
        if page_title:
            params["title"] = page_title
        resp = self.session.post(self.api_url, data=params, timeout=30)
        try:
            resp.raise_for_status()
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise WikiAPIError(f"模板展开请求失败: {exc}") from exc

        if data.get("error"):
            raise WikiAPIError(f"模板展开 API 错误: {data['error']}")
        try:
            html = data["parse"]["text"]["*"]
        except (KeyError, TypeError) as exc:
            raise WikiAPIError(f"模板展开响应缺少 parse.text: {template_call}") from exc

        return self.parser.parse_expanded_html(html, template_call)

    def expand_wikitext_batch(
        self, template_calls: list[str], page_title: str | None = None
    ) -> dict[str, str]:
        """一次 expandtemplates 请求展开多个生成表格行的模板为 wikitext。"""
        unique_calls = list(dict.fromkeys(template_calls))
        if not unique_calls:
            return {}
        chunks = []
        for index, call in enumerate(unique_calls):
            chunks.append(f"MDIFIEREXPAND{index:04d}START\n{call}\nMDIFIEREXPAND{index:04d}END")
        params = {
            "action": "expandtemplates",
            "text": "\n".join(chunks),
            "prop": "wikitext",
            "format": "json",
            "variant": self.variant,
        }
        if page_title:
            params["title"] = page_title
        resp = self.session.post(self.api_url, data=params, timeout=60)
        try:
            resp.raise_for_status()
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise WikiAPIError(f"展开表格模板请求失败: {exc}") from exc
        if data.get("error"):
            raise WikiAPIError(f"展开表格模板 API 错误: {data['error']}")
        expanded = data.get("expandtemplates", {}).get("wikitext")
        if not isinstance(expanded, str):
            raise WikiAPIError("展开表格模板响应缺少 expandtemplates.wikitext")
        result: dict[str, str] = {}
        for index, call in enumerate(unique_calls):
            pattern = rf"MDIFIEREXPAND{index:04d}START\s*(.*?)\s*MDIFIEREXPAND{index:04d}END"
            match = re.search(pattern, expanded, re.DOTALL)
            if match:
                result[call] = match.group(1)
        return result

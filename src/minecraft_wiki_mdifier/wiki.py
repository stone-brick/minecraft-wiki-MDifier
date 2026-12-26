"""
Wiki页面获取模块

支持两种获取方式：
1. MediaWiki API - 优先使用，获取解析后的内容
2. HTML抓取 - 降级方案
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, unquote, urlsplit

import requests
from bs4 import BeautifulSoup

from minecraft_wiki_mdifier._session import create_session
from minecraft_wiki_mdifier._validators import validate_lang
from minecraft_wiki_mdifier.documents import DocumentKind, DocumentOrigin
from minecraft_wiki_mdifier.exceptions import (
    InvalidInputError,
    NetworkError,
    PageNotFoundError,
    WikiAPIError,
)

_logger = logging.getLogger(__name__)

# 语言配置：集中管理 URL 和解析模式
LANG_CONFIG: dict[str, dict[str, str | bool]] = {
    "zh": {
        "api": "https://zh.minecraft.wiki/api.php",
        "base": "https://zh.minecraft.wiki",
        "static_base": "https://zh.minecraft.wiki",
        "variant": "zh-cn",  # action=parse 的 variant 参数
    },
    "en": {
        "api": "https://minecraft.wiki/api.php",
        "base": "https://minecraft.wiki",
        "static_base": "https://minecraft.wiki",
        "variant": "en",
    },
    "ja": {
        "api": "https://ja.minecraft.wiki/api.php",
        "base": "https://ja.minecraft.wiki",
        "static_base": "https://ja.minecraft.wiki",
        "variant": "ja",
    },
}

SITE_LANGS = {
    "zh.minecraft.wiki": "zh",
    "ja.minecraft.wiki": "ja",
    "minecraft.wiki": "en",
    "en.minecraft.wiki": "en",
}


@dataclass
class WikiPage:
    """Wiki页面数据类"""

    title: str
    content: str  # 解析后的wikitext或HTML
    source: str  # "api" 或 "html"
    origin: DocumentOrigin | None = None
    revid: int | None = None

    def __post_init__(self) -> None:
        if self.origin is None:
            # 兼容手工构造的旧调用方；内部抓取方法都会显式填 origin。
            self.origin = (
                DocumentOrigin.API_WIKITEXT
                if self.source == "api"
                else DocumentOrigin.HTML_FALLBACK
            )

    @property
    def kind(self) -> DocumentKind:
        return (
            DocumentKind.WIKITEXT
            if self.origin is DocumentOrigin.API_WIKITEXT
            else DocumentKind.RENDERED_HTML
        )


@dataclass(frozen=True)
class RevisionInfo:
    """页面历史中的一个 revision（列表接口不返回正文）。"""

    revid: int
    parentid: int | None
    timestamp: str
    user: str
    comment: str
    size: int
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class HistoryResult:
    title: str
    pageid: int | None
    revisions: tuple[RevisionInfo, ...]


@dataclass(frozen=True)
class ParsedWikiURL:
    lang: str
    title: str
    oldid: int | None = None


def _validate_oldid(oldid: int | None) -> int | None:
    if oldid is None:
        return None
    if isinstance(oldid, bool) or not isinstance(oldid, int) or oldid < 1:
        raise InvalidInputError(f"oldid 必须是正整数: {oldid!r}")
    return oldid


class WikiFetcher:
    """Wiki页面获取器"""

    def __init__(self, lang: str = "zh", variant: str | None = None):
        validate_lang(lang)
        self.lang = lang
        self.variant = variant
        self.api_url = LANG_CONFIG[lang]["api"]
        self.base_url = LANG_CONFIG[lang]["base"]
        self.session = create_session()

    def _rendered_variant(self) -> str | None:
        """中文非默认地区变体需要取 MediaWiki 渲染后已转换的 HTML。"""
        if self.lang != "zh":
            return None
        variant = str(self.variant or LANG_CONFIG["zh"]["variant"]).lower()
        return None if variant in ("zh", "zh-cn") else variant

    def search(self, query: str, limit: int = 10) -> list[dict]:
        """
        搜索Wiki页面

        Args:
            query: 搜索关键词

        Returns:
            搜索结果列表
        """
        params = {
            "action": "opensearch",
            "search": query,
            "limit": str(max(1, min(limit, 50))),
            "namespace": "0",
            "format": "json",
        }
        try:
            response = self.session.get(self.api_url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise NetworkError(f"搜索失败: {exc}") from exc
        except ValueError as exc:
            raise WikiAPIError(f"搜索返回非 JSON 数据: {exc}") from exc

        # 返回格式: [query, [titles], [descriptions], [urls]]
        if len(data) >= 4:
            titles = data[1]
            descriptions = data[2]
            urls = data[3]
            return [
                {"title": t, "description": d, "url": u}
                for t, d, u in zip(titles, descriptions, urls, strict=False)
            ]
        return []

    def fetch_via_api(self, title: str, oldid: int | None = None) -> WikiPage:
        """
        通过MediaWiki API获取页面内容

        Args:
            title: 页面标题

        Returns:
            WikiPage对象

        Raises:
            NetworkError: 网络连接失败
            PageNotFoundError: 页面不存在（API 404）
            WikiAPIError: API 返回异常结构
        """
        oldid = _validate_oldid(oldid)
        params = {
            "action": "parse",
            "format": "json",
            "prop": "wikitext",
        }
        if oldid is None:
            params.update(page=title, redirects="1")
        else:
            params["oldid"] = str(oldid)
        try:
            response = self.session.get(self.api_url, params=params, timeout=10)
        except requests.RequestException as e:
            raise NetworkError(f"无法连接 {self.api_url}: {e}") from e

        if response.status_code == 404:
            raise PageNotFoundError(f"页面不存在（API 404）: {title}")
        if response.status_code != 200:
            raise WikiAPIError(f"API 返回 {response.status_code}: {title}")

        try:
            data = response.json()
        except ValueError as e:
            raise WikiAPIError(f"API 返回非 JSON 数据: {title}") from e

        if "parse" not in data:
            raise WikiAPIError(f"API 返回无 parse 字段: {title}")

        parse_result = data["parse"]
        page_title = parse_result.get("title", title)
        wikitext = parse_result.get("wikitext", {}).get("*", "")

        return WikiPage(
            title=page_title,
            content=wikitext,
            source="api",
            origin=DocumentOrigin.API_WIKITEXT,
            revid=parse_result.get("revid"),
        )

    def fetch_via_html(self, title: str) -> WikiPage:
        """
        通过HTML抓取获取页面内容（降级方案）

        Args:
            title: 页面标题

        Returns:
            WikiPage对象

        Raises:
            NetworkError: 网络连接失败
            PageNotFoundError: 页面不存在（HTTP 404）
            WikiAPIError: HTML 解析失败
        """
        # 将标题转换为URL路径
        url_title = quote(title.replace(" ", "_"), safe="/:")
        url = f"{self.base_url}/w/{url_title}"

        try:
            response = self.session.get(url, timeout=10)
        except requests.RequestException as e:
            raise NetworkError(f"无法连接 {url}: {e}") from e

        if response.status_code == 404:
            raise PageNotFoundError(f"页面不存在（HTTP 404）: {title}")
        if response.status_code != 200:
            raise WikiAPIError(f"HTML 返回 {response.status_code}: {title}")

        soup = BeautifulSoup(response.text, "html.parser")

        # 获取页面标题
        title_elem = soup.find("h1", id="firstHeading")
        page_title = title_elem.get_text(strip=True) if title_elem else title

        # 获取主要内容区域
        content_div = soup.find("div", id="mw-content-text")
        if not content_div:
            raise WikiAPIError(f"HTML 无 mw-content-text 区域: {title}")

        # 移除不需要的元素
        for elem in content_div.find_all(["script", "style", "noscript"]):
            elem.decompose()

        # 获取编辑按钮等无关元素
        for elem in content_div.find_all(class_=["navbox", "toc", "printfooter"]):
            elem.decompose()

        html_content = str(content_div)

        return WikiPage(
            title=page_title,
            content=html_content,
            source="html",
            origin=DocumentOrigin.HTML_FALLBACK,
        )

    def fetch_rendered_variant(
        self, title: str, variant: str | None = None, oldid: int | None = None
    ) -> WikiPage:
        """从 MediaWiki 已渲染 HTML 获取完整 variant 转换结果。

        raw wikitext 不经过 LanguageConverter；只有解析后的 HTML 才会按 variant
        转换正文、标题、链接标签和模板。该路径不混入未转换的 wikitext 输出。
        """
        variant = variant or self._rendered_variant()
        if self.lang != "zh" or not variant:
            raise InvalidInputError("渲染变体路径仅用于中文非默认变体")
        oldid = _validate_oldid(oldid)
        params = {
            "action": "parse",
            "prop": "text",
            "format": "json",
            "variant": variant,
            "disablelimitreport": "1",
            "disableeditsection": "1",
            "disabletoc": "1",
        }
        if oldid is None:
            params.update(page=title, redirects="1")
        else:
            params["oldid"] = str(oldid)
        try:
            response = self.session.get(self.api_url, params=params, timeout=30)
        except requests.RequestException as exc:
            raise NetworkError(f"无法连接 {self.api_url}: {exc}") from exc
        if response.status_code == 404:
            raise PageNotFoundError(f"页面不存在（API 404）: {title}")
        if response.status_code != 200:
            raise WikiAPIError(f"API 返回 {response.status_code}: {title}")
        try:
            data = response.json()
        except ValueError as exc:
            raise WikiAPIError(f"API 返回非 JSON 数据: {title}") from exc
        parse_result = data.get("parse") if isinstance(data, dict) else None
        if not isinstance(parse_result, dict):
            error = data.get("error") if isinstance(data, dict) else None
            detail = error.get("info") if isinstance(error, dict) else error
            raise WikiAPIError(f"API 返回无 parse 字段: {title}: {detail}")
        html = parse_result.get("text", {}).get("*", "")
        if not html.strip():
            raise WikiAPIError(f"API 渲染结果为空: {title}")
        return WikiPage(
            title=parse_result.get("title", title),
            content=html,
            source="html",
            origin=DocumentOrigin.OFFICIAL_VARIANT,
            revid=parse_result.get("revid"),
        )

    def fetch_history(self, title: str, limit: int = 50) -> HistoryResult:
        """读取页面历史元数据（新到旧），不返回 revision 正文。"""
        if limit < 1:
            raise InvalidInputError("history limit 必须 >= 1")
        limit = min(limit, 500)
        revisions: list[RevisionInfo] = []
        continuation: dict[str, str] = {}
        page_title = title
        pageid: int | None = None
        while len(revisions) < limit:
            params: dict[str, str] = {
                "action": "query",
                "prop": "revisions",
                "titles": title,
                "rvprop": "ids|timestamp|user|comment|size|tags",
                "rvlimit": str(min(500, limit - len(revisions))),
                "rvdir": "older",
                "format": "json",
                "formatversion": "2",
                **continuation,
            }
            try:
                response = self.session.get(self.api_url, params=params, timeout=30)
            except requests.RequestException as exc:
                raise NetworkError(f"无法连接 {self.api_url}: {exc}") from exc
            if response.status_code == 404:
                raise PageNotFoundError(f"页面不存在（API 404）: {title}")
            if response.status_code != 200:
                raise WikiAPIError(f"API 返回 {response.status_code}: {title}")
            try:
                data = response.json()
            except ValueError as exc:
                raise WikiAPIError(f"API 返回非 JSON 数据: {title}") from exc
            if isinstance(data, dict) and data.get("error"):
                raise WikiAPIError(f"历史查询 API 错误: {title}: {data['error']}")
            pages = data.get("query", {}).get("pages", []) if isinstance(data, dict) else []
            if not pages:
                raise WikiAPIError(f"历史查询返回无页面: {title}")
            page = pages[0]
            if page.get("missing"):
                raise PageNotFoundError(f"页面不存在: {title}")
            page_title = page.get("title", page_title)
            pageid = page.get("pageid", pageid)
            for revision in page.get("revisions", []):
                revisions.append(
                    RevisionInfo(
                        revid=int(revision["revid"]),
                        parentid=int(revision["parentid"]) if "parentid" in revision else None,
                        timestamp=str(revision.get("timestamp", "")),
                        user=str(revision.get("user", "")),
                        comment=str(revision.get("comment", "")),
                        size=int(revision.get("size", 0)),
                        tags=tuple(str(tag) for tag in revision.get("tags", [])),
                    )
                )
                if len(revisions) >= limit:
                    break
            api_continue = data.get("continue") if isinstance(data, dict) else None
            if len(revisions) >= limit or not isinstance(api_continue, dict):
                break
            rvcontinue = api_continue.get("rvcontinue")
            if not rvcontinue:
                break
            continuation = {"rvcontinue": str(rvcontinue)}
        return HistoryResult(title=page_title, pageid=pageid, revisions=tuple(revisions))

    def fetch(self, title: str, oldid: int | None = None) -> WikiPage:
        """
        获取Wiki页面，优先使用API

        Args:
            title: 页面标题

        Returns:
            WikiPage对象

        Raises:
            NetworkError: 网络层失败
            PageNotFoundError: API 和 HTML 都返回 404
            WikiAPIError: API 和 HTML 都返回异常
        """
        oldid = _validate_oldid(oldid)
        rendered_variant = self._rendered_variant()
        if rendered_variant:
            return self.fetch_rendered_variant(title, rendered_variant, oldid=oldid)
        if oldid is not None:
            # 历史版本查询失败时不能降级到最新版 HTML，否则会静默返回错版本。
            return self.fetch_via_api(title, oldid=oldid)

        # 优先尝试 API
        try:
            page = self.fetch_via_api(title)
            if page and page.content.strip():
                return page
        except PageNotFoundError:
            # 404 时降级到 HTML 抓取
            pass
        except NetworkError:
            # 网络错误不重试
            raise
        except requests.RequestException as e:
            # 兜底：未预期的 requests 异常 → 包装为 NetworkError
            raise NetworkError(f"网络请求失败: {e}") from e
        except WikiAPIError:
            # API 异常，降级到 HTML
            pass

        # API 失败或返回空，降级到 HTML 抓取
        try:
            page = self.fetch_via_html(title)
            if page and page.content.strip():
                return page
        except NetworkError:
            raise
        except WikiAPIError as e:
            raise WikiAPIError(f"API 和 HTML 都异常: {title}: {e}") from e
        except PageNotFoundError:
            # requests.RequestException 是 FetchError 的基类；必须先保留缺页分类。
            raise
        except requests.RequestException as e:
            raise NetworkError(f"网络请求失败: {e}") from e

        # HTML 也没拿到内容
        raise PageNotFoundError(f"页面不存在或内容为空: {title}")

    def fetch_many(
        self,
        titles: list[str],
        max_workers: int = 4,
        on_progress: Callable[[str, WikiPage | Exception | None], None] | None = None,
        oldids: list[int | None] | None = None,
    ) -> list[WikiPage | Exception | None]:
        """
        并发获取多个页面；保持输入顺序；失败位置保留原始异常对象

        Args:
            titles: 页面标题列表
            max_workers: 并发抓取数
            on_progress: 进度回调 (title, page_or_exception)

        Returns:
            与输入等长的列表，失败位置为原始异常对象
        """
        if oldids is not None and len(oldids) != len(titles):
            raise InvalidInputError("oldids 长度必须与 titles 相同")
        results: list[WikiPage | Exception | None] = [None] * len(titles)
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            future_to_idx = {}
            for i, title in enumerate(titles):
                if oldids is None:
                    future_to_idx[ex.submit(self.fetch, title)] = i
                else:
                    future_to_idx[ex.submit(self.fetch, title, oldids[i])] = i
            for future in as_completed(future_to_idx):
                i = future_to_idx[future]
                try:
                    results[i] = future.result()
                except Exception as e:
                    _logger.debug("fetch_many: page %s failed with %s", titles[i], e)
                    results[i] = e
                if on_progress:
                    on_progress(titles[i], results[i])
        return results


def parse_url_info(url: str) -> ParsedWikiURL:
    """
    从 URL 解析语言、页面标题和可选 oldid（query 中 ``oldid=...``）。

    Args:
        url: Wiki页面URL

    Returns:
        ParsedWikiURL

    Raises:
        InvalidInputError: URL 不被识别
    """
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise InvalidInputError(f"Unrecognized URL: {url}") from exc
    if parts.scheme not in ("http", "https"):
        raise InvalidInputError(f"Unrecognized URL: {url}")
    lang = SITE_LANGS.get((parts.hostname or "").lower().rstrip("."))
    if lang is None:
        raise InvalidInputError(f"Unrecognized URL: {url}")
    path = unquote(parts.path)
    for prefix in ("/w/", "/wiki/"):
        if path.startswith(prefix):
            title = path[len(prefix) :]
            break
    else:
        # 兼容历史文档中的根路径格式；API 等非页面端点不作为标题。
        if not path.startswith("/") or path in ("", "/") or path.lower().endswith(".php"):
            raise InvalidInputError(f"Unrecognized URL: {url}")
        title = path.lstrip("/")
    if not title.strip():
        raise InvalidInputError(f"Unrecognized URL: {url}")
    oldid_values = parse_qs(parts.query, keep_blank_values=True).get("oldid")
    oldid = None
    if oldid_values:
        raw_oldid = oldid_values[-1].strip()
        if len(oldid_values) != 1 or not raw_oldid.isdigit() or int(raw_oldid) < 1:
            raise InvalidInputError(f"URL 中的 oldid 必须是单个正整数: {url}")
        oldid = int(raw_oldid)
    return ParsedWikiURL(lang=lang, title=title, oldid=oldid)


def parse_url(url: str) -> tuple[str, str]:
    """兼容入口：返回 (lang, title)；需要 oldid 时使用 parse_url_info。"""
    parsed = parse_url_info(url)
    return parsed.lang, parsed.title

"""
库模式API

提供Python库方式使用的接口
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from itertools import count

from minecraft_wiki_mdifier._validators import validate_lang
from minecraft_wiki_mdifier.cache import get_or_load_persistent_cache, save_cache
from minecraft_wiki_mdifier.config import load_config
from minecraft_wiki_mdifier.converter import MarkdownConverter
from minecraft_wiki_mdifier.documents import DocumentKind
from minecraft_wiki_mdifier.exceptions import InvalidInputError
from minecraft_wiki_mdifier.wiki import WikiFetcher, WikiPage, parse_url

# 模块级配置（进程生命周期内缓存一次）
_config = load_config()


@dataclass
class ConvertResult:
    """转换结果"""

    title: str  # 页面标题
    markdown: str  # Markdown内容
    source: str  # 数据来源 "api" 或 "html"
    templates: dict  # 提取的模板数据


def _resolve_and_fetch(
    title_or_url: str, lang: str | None, variant: str | None = None
) -> tuple[WikiPage, str]:
    """共享的 lang 验证 + URL 解析 + fetch。返回 (page, resolved_lang)。"""
    if title_or_url.startswith("http"):
        parsed_lang, title = parse_url(title_or_url)
        resolved_lang = lang if lang is not None else parsed_lang
    else:
        title = title_or_url
        resolved_lang = lang if lang is not None else _config.get("lang", "zh")
    validate_lang(resolved_lang)
    fetcher = WikiFetcher(lang=resolved_lang, variant=variant)
    page = fetcher.fetch(title)
    return page, resolved_lang


def convert(
    title_or_url: str,
    lang: str | None = None,
    template_cache: dict | None = None,
    variant: str | None = None,
) -> str:
    """
    将Minecraft Wiki页面转换为Markdown

    注意：批量转换请用 convert_many（共享模板缓存 + 并发优化）。

    Args:
        title_or_url: 页面标题或完整URL
        lang: 语言，'zh'或'en'，None 时 URL 使用链接语言、标题使用配置默认值
        template_cache: 跨调用共享的内存缓存；注入时默认不写盘，
            None 则使用跨进程持久缓存
        variant: 语言变体（None 则使用配置文件默认值）

    Returns:
        Markdown格式字符串

    Example:
        >>> from minecraft_wiki_mdifier import convert
        >>> md = convert("铁锭")
        >>> print(md)

        >>> # 跨调用共享缓存
        >>> shared = {}
        >>> convert("钻石", template_cache=shared)
        >>> convert("铁锭", template_cache=shared)  # 共享
    """
    resolved_variant = variant if variant is not None else _config.get("variant")
    page, resolved_lang = _resolve_and_fetch(title_or_url, lang, resolved_variant)
    use_persistent = template_cache is None and page.kind is DocumentKind.WIKITEXT
    if use_persistent:
        cache = get_or_load_persistent_cache()
    else:
        cache = template_cache if template_cache is not None else {}
    converter = MarkdownConverter(
        lang=resolved_lang,
        variant=resolved_variant,
        template_cache=cache,
        use_persistent_cache=use_persistent,
    )
    result = converter.convert_wiki(page)
    if use_persistent:
        converter.flush_cache()
    return result


def convert_detailed(
    title_or_url: str,
    lang: str | None = None,
    variant: str | None = None,
) -> ConvertResult:
    """
    将Minecraft Wiki页面转换为Markdown，并返回详细信息

    Args:
        title_or_url: 页面标题或完整URL
        lang: 语言，'zh'或'en'，None 时 URL 使用链接语言、标题使用配置默认值
        variant: 语言变体（None 则使用配置文件默认值）

    Returns:
        ConvertResult对象，包含标题、Markdown、来源和模板数据

    Example:
        >>> from minecraft_wiki_mdifier import convert_detailed
        >>> result = convert_detailed("铁锭")
        >>> print(result.title)
        >>> print(result.markdown)
        >>> print(result.templates)
    """
    resolved_variant = variant if variant is not None else _config.get("variant")
    page, resolved_lang = _resolve_and_fetch(title_or_url, lang, resolved_variant)
    converter = MarkdownConverter(
        lang=resolved_lang,
        variant=resolved_variant,
        template_cache=get_or_load_persistent_cache(),
        use_persistent_cache=False,
    )
    markdown = converter.convert_wiki(page)
    return ConvertResult(
        title=page.title,
        markdown=markdown,
        source=page.source,
        templates=converter.expander.get_used_cache(),
    )


@dataclass
class BatchConvertResult:
    """批量转换结果"""

    results: list[ConvertResult]  # 仅成功项，保持输入中的相对顺序
    failed: list[tuple[str, str]]  # (title, error_message)
    unresolved: list[str] = field(default_factory=list)  # 未展开的模板名（驼峰缺失）


def _convert_one(
    converter: MarkdownConverter, page: WikiPage | Exception | None, title: str
) -> ConvertResult:
    """单页转换辅助函数（供 ThreadPoolExecutor 调用）"""
    if isinstance(page, BaseException):
        raise page
    if page is None:
        raise InvalidInputError(f"无法获取页面: {title}")
    return ConvertResult(
        title=page.title,
        markdown=converter.convert_wiki(page),
        source=page.source,
        templates={},
    )


def convert_many(
    items: list[str],
    lang: str | None = None,
    variant: str | None = None,
    max_workers: int | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    template_cache: dict | None = None,
    converter_factory: Callable[[str, str | None, dict | None], MarkdownConverter] | None = None,
) -> BatchConvertResult:
    """
    批量转换 Wiki 页面

    Args:
        items: 标题或 URL 列表（可混合）
        lang: 默认语言；None 时 URL 使用链接语言、普通标题使用配置文件默认值
        variant: 语言变体，None 则使用配置文件默认值
        max_workers: 跨页并发抓取数，None 则使用配置文件默认值
        on_progress: 进度回调 (done, total, title)
        template_cache: 跨批次共享的内存缓存（None 则使用持久缓存）
        converter_factory: 自定义 converter 工厂 (lang, variant, cache) -> MarkdownConverter
            用于获得 converter 引用（如想从外部调用 cancel()）

    Returns:
        BatchConvertResult，含 results 和 failed 列表

    Example:
        >>> from minecraft_wiki_mdifier import convert_many
        >>> result = convert_many(["钻石", "铁锭", "附魔台"])
        >>> for r in result.results:
        ...     print(f"=== {r.title} ===")

        >>> # 外部引用 converter 实现取消
        >>> import threading
        >>> from minecraft_wiki_mdifier.converter import MarkdownConverter
        >>> c = MarkdownConverter(lang='zh')
        >>> threading.Timer(0.5, c.cancel).start()
        >>> convert_many(['钻石'], converter_factory=lambda l, v, cache: c)
    """
    resolved_lang = lang if lang is not None else _config.get("lang", "zh")
    resolved_variant = variant if variant is not None else _config.get("variant")
    resolved_workers = max_workers if max_workers is not None else _config.get("workers", 4)
    validate_lang(resolved_lang)
    if not items:
        return BatchConvertResult(results=[], failed=[], unresolved=[])

    # 1. 归一化输入：URL → (lang, title)
    parsed: list[tuple[str, str]] = []
    for item in items:
        if item.startswith("http"):
            parsed_lang, title = parse_url(item)
            # 显式语言优先；未显式传 lang 时由 URL 决定站点。
            parsed.append((lang if lang is not None else parsed_lang, title))
        else:
            parsed.append((resolved_lang, item))

    # 2. 按 lang 分组
    by_lang: dict[str, list[tuple[int, str]]] = {}
    for idx, (item_lang, title) in enumerate(parsed):
        by_lang.setdefault(item_lang, []).append((idx, title))

    # 默认 converter 工厂
    def default_factory(
        item_lang: str, item_variant: str | None, cache: dict | None
    ) -> MarkdownConverter:
        return MarkdownConverter(
            lang=item_lang,
            variant=item_variant,
            template_cache=cache,
            use_persistent_cache=False,
        )

    factory = converter_factory or default_factory

    # 3. 每 lang 一次会话
    final_results: list[ConvertResult | None] = [None] * len(items)
    final_failed: list[tuple[str, str]] = []
    all_unresolved: dict[str, int] = {}  # {模板名: 首次出现索引}
    used_template_cache = False
    done_counter = count(1)

    for group_lang, group in by_lang.items():
        fetcher = WikiFetcher(lang=group_lang, variant=resolved_variant)
        # 用用户工厂或默认工厂创建 converter
        cache = template_cache if template_cache is not None else get_or_load_persistent_cache()
        converter = factory(group_lang, resolved_variant, cache)
        titles = [t for _, t in group]

        # 跨页并发抓取
        pages = fetcher.fetch_many(titles, max_workers=resolved_workers)
        used_template_cache = used_template_cache or any(
            isinstance(page, WikiPage) and page.kind is DocumentKind.WIKITEXT for page in pages
        )

        # 跨页并发转换（每页 1 线程，模板展开内部有 10 workers）
        with ThreadPoolExecutor(max_workers=2) as ex:
            future_map = {
                ex.submit(_convert_one, converter, page, t): (i, t)
                for (i, t), page in zip(group, pages, strict=True)
            }
            for future in as_completed(future_map):
                if converter._cancelled:
                    # 取消：取消剩余 futures
                    for remaining in future_map:
                        remaining.cancel()
                    break
                idx, t = future_map[future]
                try:
                    final_results[idx] = future.result()
                except Exception as e:
                    # 含异常类型名，方便用户定位问题
                    final_failed.append((t, f"{type(e).__name__}: {e}"))
                done = next(done_counter)
                if on_progress:
                    on_progress(done, len(items), t)
        # 收集 unresolved（property 自己加锁，保持插入序/首现优先）
        for tmpl in converter.unresolved_templates:
            if tmpl not in all_unresolved:
                all_unresolved[tmpl] = 0

    # 批量结束只 flush 一次（用户没传 cache 时）
    if template_cache is None and used_template_cache:
        save_cache(cache)

    return BatchConvertResult(
        results=[r for r in final_results if r is not None],
        failed=final_failed,
        unresolved=list(all_unresolved),
    )


def search(query: str, lang: str | None = None, limit: int = 10) -> list[dict]:
    """
    搜索Minecraft Wiki页面

    Args:
        query: 搜索关键词
        lang: 语言，None 则使用配置文件默认值
        limit: 返回结果上限（1–50）

    Returns:
        搜索结果列表，每项包含title、description、url

    Example:
        >>> from minecraft_wiki_mdifier import search
        >>> results = search("diamond")
        >>> for r in results:
        >>>     print(r['title'])
    """
    resolved_lang = lang if lang is not None else _config.get("lang", "zh")
    fetcher = WikiFetcher(lang=resolved_lang)
    return fetcher.search(query, limit=limit)


__all__ = [
    "BatchConvertResult",
    "ConvertResult",
    "convert",
    "convert_detailed",
    "convert_many",
    "search",
]

"""
命令行接口

用法:
    mdifier convert "页面标题"            # 转换页面
    mdifier convert "页面标题" -o x.md    # 输出到文件
    mdifier convert "https://zh.minecraft.wiki/页面"  # URL方式
    mdifier search "关键词"              # 搜索页面
    mdifier history "页面"               # 查看历史版本
    mdifier compare "页面" OLDID NEWID   # 比较历史版本
"""

import re
import sys
from pathlib import Path

import click

from minecraft_wiki_mdifier.config import (
    CONFIG_KEYS,
    CONFIG_PATH,
    load_config_with_sources,
    save_config,
)
from minecraft_wiki_mdifier.converter import MarkdownConverter
from minecraft_wiki_mdifier.exceptions import (
    CacheError,
    ConfigError,
    FetchError,
    InvalidInputError,
    PageNotFoundError,
)
from minecraft_wiki_mdifier.lib import (
    compare_revisions,
    convert,
    convert_detailed,
    convert_many,
    history,
    search,
)
from minecraft_wiki_mdifier.wiki import LANG_CONFIG

from . import __version__

# BSD sysexits.h 退出码（Python 3.13+ 统一支持）
EXIT_OK = 0
EXIT_USAGE = 64  # 命令行参数错
EXIT_DATAERR = 65  # 数据错
EXIT_SOFTWARE = 70  # 内部软件错
EXIT_IOERR = 74  # 本地 I/O 错
EXIT_TEMPFAIL = 75  # 网络临时失败
EXIT_NOPERM = 77  # 权限错
EXIT_CONFIG = 78  # 配置错

LANGUAGES = list(LANG_CONFIG.keys())


def _read_config_or_exit() -> tuple[dict, dict]:
    """读取配置并把配置格式/类型错误映射为 EXIT_CONFIG。"""
    try:
        return load_config_with_sources()
    except ConfigError as exc:
        click.secho(f"配置错误: {exc}", fg="red", err=True)
        raise click.exceptions.Exit(EXIT_CONFIG) from exc


def _split_marker_format(value: str) -> tuple[str, str]:
    """解析标记模板；推荐 HTML 标记用 '||' 分隔，也兼容旧的单个 '/'。"""
    if "||" in value:
        return tuple(value.split("||", 1))  # type: ignore[return-value]
    # 旧格式：HTML 标签内部的 '/' 不作为分隔符，只接受 '>/' 后紧跟 '<' 的位置。
    for index, char in enumerate(value):
        if (
            char == "/"
            and index > 0
            and value[index - 1] in "}>"
            and value[index + 1 : index + 2] == "<"
        ):
            return value[:index], value[index + 1 :]
    open_, close = value.split("/", 1)
    return open_, close


@click.group()
@click.version_option(version=__version__, prog_name="mdifier")
def main():
    """
    Minecraft Wiki MDifier

    将Minecraft Wiki页面转换为AI助手易读的Markdown格式

    子命令：convert / search / batch / cache
    """
    pass


@main.command()
@click.argument("title_or_url", type=str, metavar="TITLE_OR_URL")
@click.option(
    "-o", "--output", type=click.Path(), default=None, help="输出文件路径，默认为标准输出"
)
@click.option(
    "-l",
    "--lang",
    type=click.Choice(LANGUAGES, case_sensitive=False),
    default=None,
    help="语言（默认：URL 用链接语言，标题用配置值；显式传参优先）",
)
@click.option(
    "--detail",
    is_flag=True,
    help="输出完整 JSON（包含 title、markdown、source、templates）",
)
@click.option(
    "--variant",
    type=str,
    default=None,
    help="语言变体（如 zh-cn、zh-tw、zh-hk；None 则使用配置文件默认值）",
)
@click.option(
    "--oldid",
    type=click.IntRange(min=1),
    default=None,
    help="历史 revision id（也可直接在 URL 中传 ?oldid=...）",
)
@click.option(
    "--keep-table-images/--no-keep-table-images",
    default=None,
    help="保留表格单元格中的图片（默认按配置；默认配置为转换为表后引用）",
)
def convert_cmd(
    title_or_url: str,
    output: str | None,
    lang: str | None,
    detail: bool,
    variant: str | None,
    oldid: int | None,
    keep_table_images: bool | None,
):
    """
    转换Wiki页面为Markdown

    支持纯标题或自动识别 URL（zh.minecraft.wiki / minecraft.wiki / en.minecraft.wiki）

    示例:
        mdifier convert "铁锭"
        mdifier convert "铁锭" -o iron_ingot.md
        mdifier convert "铁锭" --detail     # 完整 JSON 输出
        mdifier convert "https://zh.minecraft.wiki/铁锭"
    """
    cfg = _read_config_or_exit()[0]
    resolved_variant = variant if variant is not None else cfg.get("variant")
    resolved_keep_images = (
        keep_table_images
        if keep_table_images is not None
        else bool(cfg.get("keep_table_images", False))
    )
    try:
        if detail:
            import json

            result = convert_detailed(
                title_or_url,
                lang=lang,
                variant=resolved_variant,
                oldid=oldid,
                keep_table_images=resolved_keep_images,
            )
            content = json.dumps(
                {
                    "title": result.title,
                    "markdown": result.markdown,
                    "source": result.source,
                    "templates": result.templates,
                    "revid": getattr(result, "revid", None),
                },
                ensure_ascii=False,
                indent=2,
            )
        else:
            content = convert(
                title_or_url,
                lang=lang,
                variant=resolved_variant,
                oldid=oldid,
                keep_table_images=resolved_keep_images,
            )

        if output:
            try:
                # 解析为绝对路径：避免 Git Bash 的 MSYS 路径翻译
                # 相对路径基于 cwd；绝对路径不变
                out_path = Path(output).resolve()
                if out_path.parent and not out_path.parent.exists():
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(content, encoding="utf-8")
                click.echo(f"已保存到: {out_path}")
            except FileNotFoundError as e:
                click.secho(f"错误: 路径无效 ({output}): {e}", fg="red", err=True)
                sys.exit(EXIT_IOERR)
            except PermissionError as e:
                click.secho(f"错误: 无写权限 ({output}): {e}", fg="red", err=True)
                sys.exit(EXIT_NOPERM)
            except OSError as e:
                click.secho(f"错误: 写入文件失败 ({output}): {e}", fg="red", err=True)
                sys.exit(EXIT_IOERR)
        else:
            click.echo(content)

    except InvalidInputError as e:
        click.secho(f"错误: {e}", fg="red", err=True)
        sys.exit(EXIT_USAGE)
    except PageNotFoundError as e:
        click.secho(f"页面未找到: {e}", fg="red", err=True)
        sys.exit(EXIT_DATAERR)
    except FetchError as e:
        click.secho(f"网络错误: {e}", fg="red", err=True)
        sys.exit(EXIT_TEMPFAIL)
    except Exception as e:
        click.secho(f"未知错误: {type(e).__name__}: {e}", fg="red", err=True)
        sys.exit(EXIT_SOFTWARE)


@main.command()
@click.argument("query", type=str)
@click.option(
    "-l",
    "--lang",
    type=click.Choice(LANGUAGES, case_sensitive=False),
    default=None,
    help="语言（None 则使用配置文件默认值）",
)
@click.option(
    "-n", "--num", type=click.IntRange(1, 50), default=10, help="返回结果数量（1–50，默认 10）"
)
def search_cmd(query: str, lang: str | None, num: int):
    """
    搜索Wiki页面

    示例:
        mdifier search "钻石"
    """
    cfg = _read_config_or_exit()[0]
    resolved_lang = lang if lang is not None else cfg.get("lang", "zh")
    try:
        results = search(query, lang=resolved_lang, limit=num)[:num]

        if not results:
            click.echo("未找到结果")
            return

        for i, result in enumerate(results, 1):
            title = result.get("title", "")
            if not title:
                continue
            desc = result.get("description", "")
            url = result.get("url", "")

            click.echo(f"{i}. {title}")
            if desc:
                click.echo(f"   {desc}")
            if url:
                click.echo(f"   {url}")
            if i < len(results):
                click.echo()

    except FetchError as e:
        click.secho(f"网络错误: {e}", fg="red", err=True)
        sys.exit(EXIT_TEMPFAIL)
    except Exception as e:
        click.secho(f"错误: {e}", fg="red", err=True)
        sys.exit(EXIT_SOFTWARE)


@main.command(name="history")
@click.argument("title_or_url", type=str)
@click.option(
    "-l",
    "--lang",
    type=click.Choice(LANGUAGES, case_sensitive=False),
    default=None,
    help="语言（None 则 URL 用链接语言、普通标题用配置默认值）",
)
@click.option(
    "-n",
    "--limit",
    type=click.IntRange(1, 500),
    default=20,
    help="返回最近的历史版本数量（1–500，默认 20）",
)
@click.option("--json", "as_json", is_flag=True, help="输出 JSON（适合程序/MCP 使用）")
def history_cmd(title_or_url: str, lang: str | None, limit: int, as_json: bool):
    """读取页面历史版本列表（新到旧）。"""
    try:
        result = history(title_or_url, lang=lang, limit=limit)
        if as_json:
            import json
            from dataclasses import asdict

            click.echo(
                json.dumps(
                    {
                        "title": result.title,
                        "pageid": result.pageid,
                        "revisions": [asdict(revision) for revision in result.revisions],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return
        click.echo(f"{result.title} (pageid={result.pageid})")
        for revision in result.revisions:
            comment = " ".join(revision.comment.split())
            click.echo(
                f"{revision.revid}\t{revision.timestamp}\t{revision.user}\t"
                f"{revision.size}\t{comment}"
            )
    except InvalidInputError as exc:
        click.secho(f"错误: {exc}", fg="red", err=True)
        sys.exit(EXIT_USAGE)
    except PageNotFoundError as exc:
        click.secho(f"页面未找到: {exc}", fg="red", err=True)
        sys.exit(EXIT_DATAERR)
    except FetchError as exc:
        click.secho(f"网络错误: {exc}", fg="red", err=True)
        sys.exit(EXIT_TEMPFAIL)
    except Exception as exc:
        click.secho(f"未知错误: {type(exc).__name__}: {exc}", fg="red", err=True)
        sys.exit(EXIT_SOFTWARE)


@main.command(name="compare")
@click.argument("title_or_url", type=str)
@click.argument("from_revid", type=click.IntRange(min=1))
@click.argument("to_revid", type=click.IntRange(min=1))
@click.option(
    "-l",
    "--lang",
    type=click.Choice(LANGUAGES, case_sensitive=False),
    default=None,
    help="语言（None 则 URL 用链接语言、普通标题用配置默认值）",
)
@click.option(
    "--variant",
    type=str,
    default=None,
    help="语言变体（如 zh-cn、zh-tw、zh-hk；None 则使用配置文件默认值）",
)
@click.option("-o", "--output", type=click.Path(), default=None, help="diff 输出文件")
def compare_cmd(
    title_or_url: str,
    from_revid: int,
    to_revid: int,
    lang: str | None,
    variant: str | None,
    output: str | None,
):
    """比较同一页面的两个历史版本（分别转换为 Markdown 后 unified diff）。"""
    try:
        result = compare_revisions(
            title_or_url,
            from_revid,
            to_revid,
            lang=lang,
            variant=variant,
        )
        if output:
            path = Path(output).resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(result.diff, encoding="utf-8")
            click.echo(f"已保存到: {path}")
        elif result.diff:
            click.echo(result.diff)
        else:
            click.echo("两个版本转换后的 Markdown 无差异")
    except InvalidInputError as exc:
        click.secho(f"错误: {exc}", fg="red", err=True)
        sys.exit(EXIT_USAGE)
    except PageNotFoundError as exc:
        click.secho(f"页面未找到: {exc}", fg="red", err=True)
        sys.exit(EXIT_DATAERR)
    except FetchError as exc:
        click.secho(f"网络错误: {exc}", fg="red", err=True)
        sys.exit(EXIT_TEMPFAIL)
    except Exception as exc:
        click.secho(f"未知错误: {type(exc).__name__}: {exc}", fg="red", err=True)
        sys.exit(EXIT_SOFTWARE)


@main.command(name="batch")
@click.option("titles", "-t", "--title", multiple=True, help="页面标题（可多次使用）")
@click.option(
    "-i",
    "--input-file",
    type=click.Path(exists=True),
    default=None,
    help="标题列表文件（每行一个；# 开头为注释）",
)
@click.option("--from-search", default=None, help="通过搜索获取标题")
@click.option("--search-limit", type=int, default=20, help="--from-search 时返回的最大结果数")
@click.option(
    "-l",
    "--lang",
    type=click.Choice(LANGUAGES, case_sensitive=False),
    default=None,
    help="默认语言（None 则使用配置文件默认值）",
)
@click.option(
    "--variant",
    type=str,
    default=None,
    help="语言变体（如 zh-cn、zh-tw、zh-hk；None 则使用配置文件默认值）",
)
@click.option(
    "-o",
    "--output-dir",
    type=click.Path(file_okay=False),
    default=None,
    help="输出目录；None 则打印到 stdout",
)
@click.option(
    "--workers", type=int, default=None, help="跨页并发抓取数（None 则使用配置文件默认值）"
)
@click.option("--no-progress", is_flag=True, default=False, help="禁用进度条")
@click.option(
    "--marker-format", default=None, help="自定义模板标记，格式 'open/close'，如 ':::{name}:::/:::'"
)
@click.option("--no-markers", is_flag=True, help="禁用模板起讫标记（:::name）")
@click.option(
    "--keep-table-images/--no-keep-table-images",
    default=None,
    help="保留表格单元格中的图片（默认按配置；默认配置为转换为表后引用）",
)
def batch_cmd(
    titles,
    input_file,
    from_search,
    search_limit,
    lang,
    variant,
    output_dir,
    workers,
    no_progress,
    marker_format,
    no_markers,
    keep_table_images,
):
    """
    批量转换 Wiki 页面

    示例:
        mdifier batch -t 钻石 -t 铁锭 -o ./out
        mdifier batch -i pages.txt -o ./out --workers 8
        mdifier batch --from-search "红石" --search-limit 30 -o ./out
    """
    cfg = _read_config_or_exit()[0]
    resolved_lang = lang if lang is not None else cfg.get("lang", "zh")
    resolved_variant = variant if variant is not None else cfg.get("variant")
    resolved_workers = workers if workers is not None else cfg.get("workers", 4)
    resolved_output_dir = output_dir if output_dir is not None else cfg.get("output_dir")
    resolved_marker_format = (
        marker_format if marker_format is not None else cfg.get("marker_format")
    )
    resolved_no_markers = bool(no_markers or cfg.get("no_markers", False))
    resolved_keep_images = (
        keep_table_images
        if keep_table_images is not None
        else bool(cfg.get("keep_table_images", False))
    )
    try:
        items: list[str] = list(titles)
        if input_file:
            items.extend(_read_titles_file(input_file))
        if from_search:
            items.extend(
                r["title"]
                for r in search(from_search, lang=resolved_lang, limit=search_limit)[:search_limit]
            )
        if not items:
            click.secho("错误: 没有提供任何标题（用 -t / -i / --from-search）", fg="red", err=True)
            sys.exit(EXIT_USAGE)

        # 去重保留顺序
        seen, deduped = set(), []
        for title in items:
            if title not in seen:
                seen.add(title)
                deduped.append(title)

        progress = _make_progress(len(deduped), enabled=not no_progress)
        # 解析 --marker-format / --no-markers（显式 CLI 参数优先于配置）。
        converter_factory = None
        marker_to_use = resolved_marker_format
        if marker_format is not None:
            resolved_no_markers = False
        if resolved_no_markers:
            marker_to_use = ""
        if resolved_no_markers or marker_to_use:
            try:
                open_, close_ = (
                    ("", "") if resolved_no_markers else _split_marker_format(marker_to_use)
                )
            except ValueError:
                click.secho(
                    "错误: --marker-format 格式为 'open/close'，必须包含 '/'", fg="red", err=True
                )
                sys.exit(EXIT_USAGE)

            def _make_converter(item_lang: str, item_variant: str | None, cache: dict | None):
                c = MarkdownConverter(
                    lang=item_lang,
                    variant=item_variant,
                    template_cache=cache,
                    use_persistent_cache=False,
                    keep_table_images=resolved_keep_images,
                )
                c.template_marker_open = open_
                c.template_marker_close = close_
                return c

            converter_factory = _make_converter
        try:
            result = convert_many(
                deduped,
                lang=lang,
                variant=resolved_variant,
                max_workers=resolved_workers,
                on_progress=progress,
                converter_factory=converter_factory,
                keep_table_images=resolved_keep_images,
            )
        finally:
            progress.close()
        write_errors = _emit_results(result, resolved_output_dir)

        # 报告未展开的模板
        if result.unresolved:
            click.secho(
                f"\n⚠️  警告：{len(result.unresolved)} 个模板未展开（模板不存在或返回空）：",
                fg="yellow",
                err=True,
            )
            for name in result.unresolved:
                click.secho(f"  - {name}", fg="yellow", err=True)

        if result.failed:
            for t, err in result.failed:
                click.echo(f"  - {t}: {err}", err=True)
        if result.failed or write_errors:
            click.echo(
                f"\n完成: {len(result.results) - len(write_errors)} 成功, "
                f"{len(result.failed) + len(write_errors)} 失败",
                err=True,
            )
            if write_errors:
                code = (
                    EXIT_NOPERM
                    if any(isinstance(error, PermissionError) for error in write_errors)
                    else EXIT_IOERR
                )
                sys.exit(code)
            sys.exit(EXIT_DATAERR)
        click.echo(f"完成: {len(result.results)} 成功", err=True)
    except Exception as e:
        click.secho(f"未知错误: {e}", fg="red", err=True)
        sys.exit(EXIT_SOFTWARE)


@main.group()
def config():
    """查看和管理持久化配置"""


@config.command(name="list")
def config_list_cmd():
    """列出所有配置项及来源（default / file / env）"""
    cfg, sources = _read_config_or_exit()
    for key in CONFIG_KEYS:
        val = cfg.get(key)
        src = sources.get(key, "default")
        src_label = {"default": "默认值", "file": "文件", "env": "环境变量"}[src]
        if val is None:
            display = "<未设置>"
        elif isinstance(val, bool):
            display = str(val)
        else:
            display = str(val)
        click.echo(f"{key:<20} {display:<30} # {src_label}")


@config.command(name="get")
@click.argument("key", type=click.Choice(list(CONFIG_KEYS.keys()), case_sensitive=False))
def config_get_cmd(key: str):
    """读取指定配置项的值"""
    cfg, sources = _read_config_or_exit()
    val = cfg.get(key)
    if val is None:
        click.echo("<未设置>")
    else:
        click.echo(val)
    # 同时显示来源，方便调试
    src = sources.get(key, "default")
    src_label = {"default": "默认值", "file": "文件", "env": "环境变量"}[src]
    click.echo(f"# 来源: {src_label}", err=True)


@config.command(name="set")
@click.argument("key", type=click.Choice(list(CONFIG_KEYS.keys()), case_sensitive=False))
@click.argument("value", type=str)
def config_set_cmd(key: str, value: str):
    """设置配置项（按字段声明类型：workers 为整数，no_markers 为布尔，其余为字符串）"""
    try:
        save_config(key, value)
        cfg = _read_config_or_exit()[0]
        click.secho(f"✓ {key} = {cfg.get(key)}", fg="green")
    except ConfigError as e:
        click.secho(f"设置失败: {e}", fg="red", err=True)
        sys.exit(EXIT_CONFIG)
    except OSError as e:
        click.secho(f"设置失败: {e}", fg="red", err=True)
        sys.exit(EXIT_IOERR)


@config.command(name="path")
def config_path_cmd():
    """显示配置文件路径"""
    click.echo(CONFIG_PATH)


@config.command(name="edit")
def config_edit_cmd():
    """用默认编辑器打开配置文件"""
    import os
    import subprocess

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text("[defaults]\n", encoding="utf-8")
    editor = os.getenv("EDITOR") or os.getenv("VISUAL")
    if not editor:
        # 尝试常见的编辑器
        for candidate in ("code", "vim", "nano", "notepad"):
            if subprocess.call(f"where {candidate} >NUL 2>&1", shell=True) == 0:
                editor = candidate
                break
    if not editor:
        click.secho("未设置 EDITOR/VISUAL 环境变量，请手动编辑:", fg="yellow", err=True)
        click.echo(CONFIG_PATH, err=True)
        sys.exit(EXIT_CONFIG)
    try:
        subprocess.run([editor, str(CONFIG_PATH)], check=True)
    except subprocess.CalledProcessError as e:
        click.secho(f"编辑器启动失败: {e}", fg="red", err=True)
        sys.exit(EXIT_IOERR)


@main.group()
def cache():
    """管理模板展开缓存"""


@cache.command(name="info")
def cache_info_cmd():
    """显示缓存统计信息（路径、大小、条目、时间戳）"""
    from minecraft_wiki_mdifier.cache import cache_info

    info = cache_info()
    click.echo(f"路径:    {info['path']}")
    click.echo(f"存在:    {info['exists']}")
    if info["exists"]:
        click.echo(f"大小:    {info['size_bytes']:,} 字节 ({info['size_mb']} MB)")
        click.echo(f"总条目:  {info['entries']}")
        click.echo(f"  未过期: {info['fresh_entries']}")
        click.echo(f"  已过期: {info['expired_entries']}")
        if info["oldest_ts"]:
            click.echo(f"最早:    {info['oldest_ts']}")
            click.echo(f"最新:    {info['newest_ts']}")


@cache.command(name="clear")
@click.option("-y", "--yes", is_flag=True, help="跳过确认提示")
def cache_clear_cmd(yes):
    """清空整个缓存文件（强制下次重新请求）"""
    from minecraft_wiki_mdifier.cache import cache_info, clear_cache

    info = cache_info()
    if not info["exists"]:
        click.echo("缓存不存在，无需清理", err=True)
        return

    if not yes:
        click.confirm(
            f"确定删除 {info['size_mb']} MB、{info['entries']} 条目的缓存？",
            abort=True,
        )
    if clear_cache():
        click.secho(
            f"✓ 已清空缓存：{info['size_mb']} MB、{info['entries']} 条目", fg="green", err=True
        )
    else:
        click.echo("缓存不存在", err=True)


@cache.command(name="prune")
def cache_prune_cmd():
    """清理已过期条目（保留 < 7 天的 fresh 条目）"""
    from minecraft_wiki_mdifier.cache import cache_info, prune_cache

    info = cache_info()
    if not info["exists"]:
        click.echo("缓存不存在", err=True)
        return
    if info["expired_entries"] == 0:
        click.echo(f"无过期条目（共 {info['entries']} 条目，全部未过期）", err=True)
        return
    try:
        removed, remaining = prune_cache()
    except CacheError as exc:
        click.secho(f"清理失败: {exc}", fg="red", err=True)
        sys.exit(EXIT_IOERR)
    click.secho(f"✓ 清理完成：移除 {removed} 条过期，保留 {remaining} 条", fg="green", err=True)


def _read_titles_file(path: str) -> list[str]:
    """从文件读取标题列表"""
    titles: list[str] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            titles.append(line)
    return titles


class _ProgressReporter:
    """批量进度回调；tqdm 随运行依赖安装，缺失时仍可降级为 stderr 文本。"""

    def __init__(self, total: int, enabled: bool):
        self._enabled = enabled
        self._bar = None
        self._last_emitted = 0
        self._threshold = max(1, total // 20)
        if enabled:
            try:
                from tqdm import tqdm
            except ImportError:
                pass
            else:
                self._bar = tqdm(total=total, unit="page", dynamic_ncols=True)

    def __call__(self, done: int, total: int, title: str) -> None:
        if not self._enabled:
            return
        if self._bar is not None:
            self._bar.update(1)
            self._bar.set_postfix_str(title[:30])
            return
        if done == total or done - self._last_emitted >= self._threshold:
            click.echo(f"\r进度: {done}/{total}", nl=False, err=True)
            self._last_emitted = done

    def close(self) -> None:
        if self._bar is not None:
            self._bar.close()
            self._bar = None


def _make_progress(total: int, enabled: bool) -> _ProgressReporter:
    """构造可调用、可关闭的进度报告器。"""
    return _ProgressReporter(total, enabled)


def _emit_results(result, output_dir: str | None) -> list[OSError]:
    """输出结果到 stdout 或文件目录"""
    if not output_dir:
        for i, r in enumerate(result.results):
            if i > 0:
                click.echo("\n---\n")
            click.echo(f"# {r.title}\n")
            click.echo(r.markdown)
        return []

    # 解析为绝对路径：避免 Git Bash 的 MSYS 路径翻译
    out_dir = Path(output_dir).resolve()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except PermissionError as e:
        click.secho(f"错误: 无写权限创建目录 ({out_dir}): {e}", fg="red", err=True)
        return [e]
    except OSError as e:
        click.secho(f"错误: 创建目录失败 ({out_dir}): {e}", fg="red", err=True)
        return [e]
    used_names: set[str] = set()
    errors: list[OSError] = []
    for r in result.results:
        path = _unique_path(out_dir, _slug(r.title) + ".md", used_names)
        try:
            path.write_text(r.markdown, encoding="utf-8")
        except (FileNotFoundError, PermissionError, OSError) as e:
            click.secho(f"警告: 写入失败 ({path}): {e}", fg="yellow", err=True)
            errors.append(e)
            continue
        used_names.add(path.name)
    return errors


def _slug(title: str) -> str:
    """标题转文件名安全字符串"""
    s = re.sub(r'[\\/:*?"<>|]', "_", title)
    s = re.sub(r"\s+", "_", s.strip())
    # 移除非BMP字符（emoji等在U+10000以上平面，不含CJK汉字）
    s = "".join(ch for ch in s if ord(ch) <= 0xFFFF)
    return s or "untitled"


def _unique_path(out_dir, name: str, used: set[str]):
    """生成唯一文件路径（冲突加 -2、-3 后缀）"""
    p = out_dir / name
    if p.name not in used and not p.exists():
        return p
    stem, suffix = p.stem, p.suffix
    for i in range(2, 1000):
        cand = out_dir / f"{stem}-{i}{suffix}"
        if cand.name not in used and not cand.exists():
            return cand
    import uuid

    return out_dir / f"{stem}-{uuid.uuid4().hex[:6]}{suffix}"


if __name__ == "__main__":
    main()

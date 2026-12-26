# 架构说明

本文描述当前实现。安装、CLI、Python API 及面向用户的行为见 [README.md](../README.md)；输出中哪些是原文、哪些是转换约定见[转换结果约定](output-conventions.md)。模块路径均相对于 `src/minecraft_wiki_mdifier/`。

## 转换链路

```text
标题或 URL
  → lib：语言解析（显式语言 > URL 语言 > 配置默认值只用于纯标题）
  → WikiFetcher.fetch()：按 variant 取得文档
      ├─ zh-cn / en / ja：wikitext（失败可降级 HTML）
      └─ zh-tw / zh-hk 等：官方按 variant 渲染的整页 HTML
  → WikiPage(document)
      origin = API_WIKITEXT | OFFICIAL_VARIANT | HTML_FALLBACK
      kind   = WIKITEXT | RENDERED_HTML
  → MarkdownConverter.render_document()：只按 page.kind 选择 pipeline
      ├─ WikitextPipeline.render()
      │    → pandoc_trimmer.wikitext_to_format()
      │    → pypandoc → 模板块/行内模板替换 → TemplateExpander.expand()
      │    → rendering.template_renderers 分发专用渲染器
      └─ RenderedHtmlPipeline.render()
           → rendering.html_page.html_to_markdown()
           → rendering.html_extraction.TemplateHtmlParser（mcui/表格）
           → 清洗噪声 → Markdown
  → Markdown
```

- `wikitext_to_format` 接受可选的 `marker_open`/`marker_close`（`{name}` 占位符）和 `on_unresolved` 回调；默认块级标记是 `:::{name}`，两参数均为空时禁用标记。标记设置通过线程安全的 contextvar 传给所有渲染器；行内 raw inline 永远不加块标记、返回纯内联文本。Pandoc 把行内模板提升为列表项内的 fenced raw block 时，`_is_embedded_raw_block` 根据 fence 同一行前后的非空容器内容识别内嵌上下文，也按内联渲染；真正独占一行的块仍保留标记，不依赖模板名白名单。
- `rendering.html_extraction.TemplateHtmlParser` 是纯 HTML 提取器，无网络、缓存或线程状态；`TemplateExpander` 只负责请求、缓存与 single-flight，展开后调用解析器。解析以完整 parser output 为根，保留 hatnote 与其他兄弟节点；它移除 style/script 和内部 history-json。Infobox 优先读新版 `.infobox-rows` 的干净 HTML，旧 `.infobox-row` 次之，history-json 只作清理后的最后降级。
- 通用表格转矩阵时展开 `rowspan`/`colspan`；`_render_template_table` 对任意不齐的行补齐到最大列宽。`_render_table_grid` 保留数据行中的 `th` 行标题并只遍历本层 `tr`。表头网格支持任意行数和 span；数据行 colspan 只消费空闲列。单元格富文本由 `extract_cell_markdown()` 提取：加粗、斜体、链接、行内代码等保留为 Markdown，仅真实 `<br>`、块级边界产生换行；`extract_cell_text()` 保留为无格式纯文本辅助。解析展开 HTML 时同时删除隐藏的 `pre.chest-json` 机器载荷。
- `TableReferenceContext` 解析 `ol.references` 中的引用定义；表格单元格里的 `<sup class="reference">` 变为带稳定哈希标签的 `[^table-ref-…]`，定义追加在对应表格后（`render_markdown_table(..., footnotes=...)` / `_render_table_grid`）。标签带表格指纹、引用 ID 与文本哈希，避免与页面全局 `[^n]` 冲突；多张表复用同一引用时最终布局去重定义。仅承载引用的 `.infobox-footer` Notes 行不再作为表格内容。
- 表格图片默认（`keep_table_images=false`）不嵌入单元格：转换为 `table-img-<表格指纹>-<图片哈希>` 的表后脚注，定义含 alt 文本和图片 URL；同表格重复图片共用定义。`keep_table_images=true` 时保留为单元格内 Markdown 图片，缺失 img alt 时回退到父级 title 或文件名。该选项通过 `RenderOptions`/`TemplateHtmlParser`、`MarkdownConverter`、Python API 与 CLI 全链路传递；模板缓存键含标志位。
- `mcui` 有专用 `_render_mcui`，把结构化网格文本放进 fenced `text` 代码块；`_parse_grid_input` 忽略隐藏的 `searchaux` 间隔，只计 `invslot`，不会再把 3 列变成 6 列。
- mcui 物品标题从 DOM 来源分流：`data-minetip-title` 明确标记的字段解析为带颜色标签的标题；旧式合并的 `title` 仅在包含可信 `&/` 分隔结构时取标题行并保留样式；普通 `<a title>`、纯文本和没有结构标记的 title 永远不猜测 `&`，因此 `R&D`、`AT&T` 与 URL 不会被误改。
- URL 相对目标通过 `rendering.markdown_utils.rewrite_wiki_urls` 仅补全 `/w/`、`/images/` 相对路径，保留绝对 URL 与 `%20/%28` 等 ASCII 编码，只解码非 ASCII UTF-8 百分号序列。
- `_replace_mediawiki_blocks` 在单个模板展开/渲染异常或返回 `[[:Template:…]]` 时保留原始占位符，并通过 `rendering.template_context.notify_unresolved` 把模板名记入当前 `WikitextPipeline`；因此 `unresolved_templates`/`BatchConvertResult.unresolved` 可用于诊断，`failed` 只表示整页任务异常。
- 进入 Pandoc 前，表格单元格里的模板会改为安全占位符并在转换后还原渲染；`{{tc|class|content}}` 会还原为原生单元格内容。这样避免 Pandoc 丢弃单元格模板，也避免“属性后跟模板”的 MediaWiki 写法触发解析失败。
- 进入 Pandoc 前还会精确替换 `{{!}}`、`{{=}}`、`{{\'}}`、`{{-}}` 等魔术模板（保护 comment/nowiki/code/pre）；表格内独占行首的整行模板先通过一次 `action=expandtemplates` 批量展开为 wikitext，再解析结果里的简繁转换标记。所有行首顶层块模板先整体占位、展开后再交给模板渲染器，避免 Pandoc 截断含 `{{#if:…}}` 的大 Infobox，并覆盖 `{{/ED}}` 这类符号开头模板名。

### 中文地区变体

- `zh-cn`（以及 `en`/`ja`）继续走 wikitext → Pandoc → 模板展开的默认路径。
- `zh-tw`、`zh-hk` 等中文非默认变体走官方渲染 HTML 路径：`WikiFetcher.fetch()` 调用 `fetch_rendered_variant()`，请求 `action=parse&prop=text&variant=<variant>&redirects=1`，返回 `WikiPage(source="html", origin=OFFICIAL_VARIANT, kind=RENDERED_HTML)`。MediaWiki 在这一步统一转换正文、标题、链接标签与模板，避免 raw wikitext 未转换导致简体正文与繁体模板混杂。
- `MarkdownConverter.render_document()` 按 `page.kind` 交给 `RenderedHtmlPipeline`，其 `rendering.html_page.html_to_markdown()` 接受纯 `TemplateHtmlParser`，不再依赖 Expander 实例或把 HTML 当 wikitext 送进 Pandoc。该渲染器移除编辑控件、图标、导航框等噪声，输出 Markdown 表格/标题；表格先展开 span 为矩形矩阵再渲染，表格内配方用全角 `│` 避免破坏列。官方页面链接标签已转换，但目标 URL 保留 Wiki 的规范简体标题路径。
- 该 HTML 变体路径不经过模板缓存，`convert_detailed()` 的 `templates` 为空且 `source` 为 `html`；不产生模板标记或 `unresolved`。这是为避免混入未转换 wikitext 的有意取舍。

### 历史版本

- `parse_url_info()` 从 URL query 提取单个正整数 `oldid`；兼容入口 `parse_url()` 仍返回 `(lang, title)`。`convert` / `convert_detailed` / `_resolve_target()` 的显式 `oldid` 参数优先于 URL。
- 默认路径用 `action=parse&oldid=<id>&prop=wikitext`，中文非默认 variant 用 `action=parse&oldid=<id>&prop=text&variant=<variant>`；`WikiPage.revid` 记录 API 返回的实际 revision，并传入 `ConvertResult.revid`。历史抓取失败直接抛错，不降级到最新版 HTML。
- `fetch_history()` 使用 `action=query&prop=revisions` 的 `rvprop=ids|timestamp|user|comment|size|tags`，按 `rvcontinue` 分页；`history()` 暴露 `HistoryResult`/`RevisionInfo`。`compare_revisions()` 分别转换两个同页 oldid，校验标题相同后生成 Markdown unified diff。
- `convert_many()` 可从每个 URL 的 `oldid` 得到逐项 revision 并交给 `fetch_many(..., oldids=...)`。模板缓存是当前模板结果，不是历史模板快照。
- Pandoc 前的 `_repair_table_openings()` 对历史页面中缺结束引号的表格起始行补引号，兼容 MediaWiki 旧语法宽容性。

### 最终布局

- `pandoc_trimmer.wikitext_to_format()` 给 Pandoc 传 `--wrap=none`，避免窗口宽度造成软换行。
- `MarkdownConverter.render_document()` 在 pipeline 输出后调用 `rendering.markdown_layout.normalize_markdown_layout()`：保护 fenced/inline code，解析简单语言转换标记并去掉空标记，删除空模板围栏，压缩多余空行，去除标题/表格/普通行尾部空白（保留 Markdown 硬换行）。该步骤同时作用于 wikitext 与 HTML 两条 pipeline。
- `normalize_markdown_links()` 把当前站点（`SITE_LANGS.get(host) == lang`）的正文超链接从 `/w/`、`/wiki/` 或绝对 URL 规范为相对标题，保留查询和 fragment；站外链接保持绝对，协议相对外链补为 `https:`。图片 URL 不做正文相对化：`rewrite_wiki_urls()` 先把站内 `/images/…` 补成绝对 URL。
- `Navbox` 模板渲染直接返回空；展开/HTML 路径删除 `.navbox`、`.navbox-inner`、`.toc`、`.catlinks`、`.printfooter` 大块导航内容，保留其兄弟正文。

## 入口与模块

公共 Python API 和 CLI 都汇聚到 `lib.py`。

| 文件 | 职责 |
| --- | --- |
| `cli.py` | Click CLI 入口 `mdifier`，包含 convert、batch、search、cache、config 子命令 |
| `lib.py` | 公共 API：`convert`、`convert_detailed`、`convert_many`、`search`、`history`、`compare_revisions`；数据类；语言/URL 解析 |
| `documents.py` | `DocumentKind`/`DocumentOrigin`、`RenderOptions`、`RenderOutput`；显式区分 wikitext、官方变体 HTML、降级 HTML |
| `converter.py` | `MarkdownConverter` 兼容门面：组装 Expander、模板缓存和两条 pipeline；按 `page.kind` 分发 |
| `pandoc_trimmer.py` | WikitextPipeline 的 Pandoc 预处理、块/内联模板占位符替换、unresolved 回调编排 |
| `rendering/wikitext_pipeline.py` | wikitext pipeline：记录未展开模板并返回 `RenderOutput` |
| `rendering/html_pipeline.py` | 渲染 HTML pipeline：调用 html_page，不读取模板缓存 |
| `rendering/html_page.py` | 整页 MediaWiki HTML 清洗为 Markdown |
| `rendering/html_extraction.py` | 无状态的模板 HTML 解析、表格矩阵、mcui、minetip 标题提取 |
| `rendering/template_renderers.py` | 模板专用渲染器、格式分发与通用 HTML 模板输出 |
| `rendering/template_context.py` | wikitext 模板渲染的 contextvar 标记/unresolved 上下文 |
| `rendering/markdown_utils.py` | GFM 表格、Wiki URL 补全与 MediaWiki 残留清理 |
| `rendering/raw_html_cleanup.py` | wikitext 输出后处理：把 Pandoc/模板产生的块级 HTML 表格、figure 归一化为 Markdown，保护 fenced/inline code |
| `rendering/markdown_layout.py` | 最终 Markdown 布局归一化：保护代码区、语言转换标记、空模板围栏、空行和行尾空白 |
| `template_expander.py` | 模板请求、缓存与 single-flight；调用纯 HTML 解析器 |
| `wiki.py` | `LANG_CONFIG`、URL/oldid 解析、`WikiFetcher`；默认 wikitext、中文变体官方渲染 HTML、oldid 历史抓取、历史列表、重定向解析、HTML 降级、opensearch 搜索 |
| `cache.py` | 模板结果持久缓存：原时间戳 TTL、原子替换、合并写入、prune、统计 |
| `config.py` | 按字段类型处理配置/环境变量、TOML 转义与原子保存 |
| `exceptions.py` | 异常层级（含 ConfigError） |
| `formatters.py` | `MinecraftColorFormatter`：仅把可信 minetip 字段解析为 `FormattedRun(text,tags)` 结构化文本运行；普通文本的 `clean` 只规范化空白，不解释 `&` 或 `/` |
| `_session.py` | HTTP Session 工厂：统一 UA、GET/POST 的只读重试和适配器 |
| `_validators.py` | `validate_lang` 等输入验证 |

旧版栈式 `parser.py` 及对应测试因无生产引用且不属于当前转换链，已从源码和测试中移除。

## 模板缓存

- 键为 URL-safe Base64 编码的 `TEMPLATE_RESULT_CACHE_VERSION:keep_table_images:lang:variant:page_title:template_call`（当前版本前缀 `v5`，解析规则变化时递增以隔离旧缓存结果；图片模式也分区）。`expand` 会把页面标题传入 API 的 `title=`；缺标题时用空上下文。`convert_many` 的每页调用都传 `WikiPage.title`。
- `TemplateExpander` 在同一缓存锁下查询缓存/登记 in-flight `Future`。同一键并发只有 owner 发请求，其他线程等待同一结果；失败也会通知等待者。`get_used_cache()` 返回本实例命中/新增过的条目。
- `MarkdownConverter(template_cache=..., use_persistent_cache=None)`：注入字典时默认只做内存共享、不写盘；未注入默认 `load_cache()`。显式 `use_persistent_cache=True/False` 可覆盖。`flush_cache()` 仅在启用持久化时写盘。
- `convert()` 未传 `template_cache` 时仅对 wikitext 文档使用模块级 `get_or_load_persistent_cache()` 并在末尾 flush；HTML 变体不加载也不 flush 模板缓存；传入字典时不写盘。`convert_many()` 未传时使用同一单例，只有批次中出现 wikitext 页面才在整批末尾 save；传入字典时不写盘。
- `convert_detailed()` 使用持久缓存读取但 `use_persistent_cache=False`，只返回本页 `get_used_cache()`；不主动 flush。返回值的键仍是不透明缓存键，值是内部展开字典，不是按 `trade` 等语义名整理的数据契约。
- 磁盘默认 `~/.cache/mdifier/templates.json`，目录可在导入 `cache` 前用 `MDIFFER_CACHE_DIR` 覆盖。`ts` 只存在磁盘原始条目中，`load_cache` 不把它返回给调用方。缓存时间从条目首次抓取起算，重写不清除旧条目时间；缺失/非法 ts 在 load、info、prune 一律视为过期。`save_cache` 合并磁盘上的新鲜条目，并通过同目录临时文件 + `os.replace` 原子替换。
- 缓存的 load/save/prune/clear/info 都在同一目录 `templates.json.lock` 的排他文件锁内执行（Windows `msvcrt.locking`，POSIX `fcntl.flock`，进程内再用 `RLock` 串行化）；`save_cache` 的读盘→合并→替换是完整临界区，多进程并发新增不会互相覆盖。锁文件保留不删除，进程异常退出时由操作系统释放锁；进程退出或异常都不会遗留半截缓存 JSON。

## 批量与并发

1. 归一化输入：**显式 `lang` 优先于 URL 语言**；未显式传 `lang` 时 URL 使用链接语言，普通标题使用 `lib._config` 的配置默认值。三个单页入口使用相同的解析规则。
2. 空输入在分组前返回空结果，不触碰缓存。
3. 按语言分组，每组新建 `WikiFetcher`；`fetch_many` 并发数来自 `max_workers` 或配置 `workers`（默认 4）。它保持输入位置，失败位置放原始异常对象。
4. 每组共享一个 converter（可用 `converter_factory(lang, variant, cache)` 注入），用 `ThreadPoolExecutor(max_workers=2)` 并发转换；`_convert_one` 重抛原始抓页异常，批量 failed 记录原始类型/消息 `(title, "异常类型: 消息")`。`results` 只含成功项，保持相对顺序；失败项在 `failed`。
5. 汇总 `unresolved_templates` 到只读结果；默认持久缓存整批只 save 一次。

`MarkdownConverter.cancel()` 设置协作式取消标志，主循环发现后取消尚未开始的转换任务；已运行任务不强制中断。`max_workers` 只控制抓页，模板展开在转换线程内同步执行，没有独立并发池；`MarkdownConverter` 不再保有无作用的 `max_workers` 参数。

## 配置与语言

- 配置优先级从低到高：代码默认值、`CONFIG_PATH` 文件、`MDIFFER_*` 环境变量、显式参数。`CONFIG_PATH` 为 `$XDG_CONFIG_HOME/mdifier/config.toml`，未设置时才是 `~/.config/mdifier/config.toml`；与缓存一样在导入时定路径。
- `CONFIG_KEYS` 声明字段类型并实际用于转换：`lang/variant/output_dir/marker_format` 保持字符串（`"2026"` 不会变 int），`workers` 为整数，`no_markers`/`keep_table_images` 为布尔。非法值/损坏 TOML/读取失败抛 `ConfigError`，CLI 映射为退出 78。
- 配置写入用 JSON 基本字符串转义 TOML 字符串，并通过临时文件原子替换；支持反斜杠、引号、换行。
- `lib.py` 在导入时缓存一次配置；运行期间修改文件或环境变量不会热更新已加载模块。`load_config_with_sources` 可一次取得值与来源。
- `wiki.LANG_CONFIG` 定义 `zh`（zh.minecraft.wiki，默认 variant `zh-cn`）、`en`（minecraft.wiki，`en`）、`ja`（ja.minecraft.wiki，`ja`）。`parse_url` 支持 `/w/`、`/wiki/` 及历史根路径，忽略 query/fragment，拒绝非页面端点；HTML 降级使用 `/w/` 且对路径编码。
- CLI `batch --marker-format` 推荐 `open||close`，兼容简单 `open/close`；`--no-markers` 和配置 `marker_format`/`no_markers` 实际传入 converter。批量的显式 CLI 标记选项优先于配置。
- CLI 退出码：Click 用法错为 2；进入命令后的输入错 64、数据/部分失败 65、软件错 70、I/O/缓存写错 74、网络临时失败 75、权限错 77、配置错 78。`batch` 输出目录创建或写文件失败计入失败并以非零退出，不再报告成功。

## 异常层级

```text
MdifierError
├── InvalidInputError (ValueError)
├── ConfigError (ValueError)
├── FetchError (requests.RequestException)
│   ├── NetworkError
│   ├── WikiAPIError（含模板展开 HTTP/API/响应结构错误）
│   └── PageNotFoundError（HTTP 404，不在 HTML 降级阶段被改写成 NetworkError）
└── CacheError (OSError)
```

`NetworkError` 不降级 HTML；API 缺页或异常可降级，HTML 404 保持 `PageNotFoundError`，最终缺页为退出 65。异常类均可从包根导入。

API 详情、参数及语言变体支持范围见 [MediaWiki API 参考](mediawiki-api.md)。

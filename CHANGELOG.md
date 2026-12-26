# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [Unreleased]

## [0.3.0] - 2026-12-27

### Added

- 历史版本支持：`convert` / `convert_detailed` 接受 `oldid=`，URL query `?oldid=...` 自动识别；`WikiPage` / `ConvertResult` 返回实际 `revid`。中文非默认 variant 也支持历史 HTML 渲染，历史抓取失败不会回退到最新版。
- 新增 `history()` / `mdifier history --json` 分页历史列表（revid、parentid、timestamp、user、comment、size、tags），以及 `compare_revisions()` / `mdifier compare`，分别转换两个同页 revision 后生成 unified diff。
- 新增 `keep_table_images` 配置/环境变量/CLI 开关（默认 `false`）：表格图标默认转为带 alt 和绝对图片 URL 的表后脚注引用，按表格内图片去重；设为 `true` 时保留为单元格内 Markdown 图片。图片仍保持绝对 URL。

### Fixed

- 兼容旧历史页面中缺少结束引号的表格起始行（`{| class="wikitable`），避免 Pandoc 因 MediaWiki 旧语法宽容差异退出 64。
- 可读性：Pandoc 使用 `--wrap=none` 并增加最终 Markdown 布局归一化，英文/日文正文不再被窗口宽度拆碎；压缩多余空行、删除空模板围栏与 `-{}-` 等空语言转换标记（保护 fenced/inline code 与 Markdown 硬换行）。
- 表格单元格只把真实 `<br>`、块级边界当作换行，inline 链接/上标不再变成 `<br/>`；移除新版 `LootChestItem` 展开 HTML 里隐藏的 `chest-json` 调试载荷。
- 链接策略统一：当前站点正文超链接使用相对标题（保留 `#fragment` 与查询），站外链接保持/补为绝对 URL；图片资源 URL 保持绝对。
- 删除 `Navbox` 导航框、`.toc`、`.catlinks`、`.printfooter` 等大体积导航/外围内容，保留相邻正文。
- 表格富文本保留加粗、斜体、链接、行内代码等可读修饰；`sup.reference` 转为表内脚注标记，从展开 HTML 的 `ol.references` 提取引用文本放在表格后，并去掉仅承载引用的 Infobox Notes 页脚行。

### Changed

- 模板展开结果缓存键加入 `TEMPLATE_RESULT_CACHE_VERSION`（当前 `v5`）及 `keep_table_images` 标志位，升级或切换图片模式后不会复用另一种解析结果。
- 新增面向用户与 AI 的[转换结果约定](docs/output-conventions.md)，说明模板围栏、链接目标、表格脚注/图片、删减策略、缓存新鲜度与历史 oldid 语义并附示例；三语 README 增加入口和摘要。
- 重写 `scripts/benchmark.py`：隔离临时缓存/配置、按轮次测量、区分持久缓存冷启动/热磁盘/同进程内存热，并将 incomplete 结果视为失败；新增 HTTP 请求埋点、网络在途占比、`--assumed-latency-ms` 请求耗时投影及 [性能实测](docs/benchmarks.md) 与原始报告 JSON（无埋点 3 个有效轮次 + HTTP 埋点 4 个有效轮次）。

## [0.2.0] - 2026-12-26

### Fixed

- URL `/w/`、query/fragment 与中文/英文/日文入口的语言优先级；CLI 不再用默认 `zh` 覆盖链接语言或配置。
- 模板展开传递页面标题并按语言/variant/标题/模板调用隔离缓存；同 key 并发只请求一次。
- 保留完整模板 HTML（hatnote 不再遮挡成就表）；支持新版 `.infobox-rows`、跨行列矩阵和清理 history-json 标签。
- 合成网格忽略隐藏 `searchaux` 间隔；`mcui` 使用专用代码块渲染；行内模板不加块标记。
- Pandoc 把行内模板提升为列表内 raw block 时，按嵌在同行容器中的上下文渲染，不再依赖模板名白名单。
- 颜色样式从 DOM 的 minetip 字段进入结构化 `FormattedRun`；普通标题不再猜测 `&` 格式码，`R&D`、`AT&T`、URL 等文本原样保留。
- 修复表格补齐、表头 span、rowspan/colspan 数据放置、混合 `th/td` 行标题、脚注精确匹配和绝对 URL 被重写。
- 缓存保留原始时间戳、区分过期规则、原子替换并合并写入；注入 `template_cache` 不再覆盖磁盘缓存。
- 模板失败会实际填充 `unresolved_templates` / `unresolved`；批量保留原始抓页异常；修复空批量。
- 配置按字段类型解析、TOML 转义 Windows 路径、配置错误映射退出 78；CLI 写盘失败不再报告成功。
- `--no-markers`、`--marker-format`（推荐 `open||close`）及对应配置实际生效；修复超时/API 错误传递和 HTML 404 分类。
- CI 与 Release 质量门禁安装 Pandoc，确保真实表格模板回归测试在 Ubuntu runner 上可执行。

### Changed

- `tqdm` 移入运行时依赖，普通安装的批量转换默认获得进度条；批处理在成功或异常结束时显式关闭进度条。
- 缓存 load/save/prune/clear/info 增加跨进程排他文件锁，`save_cache` 的读盘、合并与原子替换在同一临界区内，避免并发新增条目互相覆盖。
- 新增可独立运行的 `scripts/cache_lock_probe.py` 真实多进程实测，并修复 Windows 首次创建零长度锁文件时并发初始化写入的竞态。
- 中文非默认变体（`zh-tw`、`zh-hk` 等）改用 MediaWiki 官方按 variant 渲染的整页 HTML 与专用清理管线，正文、标题、链接标签和模板保持一致；默认 `zh-cn` 的 wikitext 路径不变。
- 重构渲染层：新增显式 `DocumentKind`/`DocumentOrigin` 与 `RenderOutput`，拆分 wikitext 与整页 HTML 两条 pipeline；纯模板 HTML 解析移入 `rendering/html_extraction.py`，模板渲染器、上下文和 Markdown 工具独立成模块。HTML 变体不再无意义地加载或写模板缓存。
- 修复 Pandoc 无法解析含 `{{tc|…}}` 的表格单元格导致英文/日文 `Enchanting` 整页失败的问题；表格内模板改用占位符保护，避免被 Pandoc 静默丢弃。
- 新增 Pandoc 输出后的块级 HTML 归一化：带属性/跨行列的 HTML 表格转为 GFM 表格，`figure/img` 转为 Markdown 图片，布局 `div/section` 去除；保留代码示例和 `<br/>` 等行内标签。
- 修复魔术模板与多行表格模板残留：精确处理 `{{!}}`/`{{=}}`/`{{\'}}`/`{{-}}`，批量展开 `CommandRow` 等行首表格行模板及语言转换标记，整块保护含嵌套 `{{#if:…}}` 的多行 Infobox，并覆盖 `{{/ED}}` 单行块模板。

### Removed

- 删除未使用的遗留 `parser.py` 及测试、重复缓存编码器和不可达渲染代码。
- 删除 `_render_only` 依赖生产不存在的 `params` 的结构化死分支，`Only` 仅渲染真实的本地化 `text`。
- 移除未经验证、混淆变量的旧性能数据；基准只使用临时缓存并隔离并发/缓存变量。

## [0.1.3] - 2026-06-18

### Fixed

- 完善 release workflow（质量门禁、构建验证、版本校验）
- 修复并发测试中假设线程执行顺序的 flakiness

## [0.1.2] - 2026-06-16

### Changed

- Python version requirement lowered from >=3.13 to >=3.11 (code only requires 3.11)

## [0.1.1] - 2026-06-16

## [0.1.0] - 2026-06-15

### Added

- Initial release
- Multi-language support (zh, en, ja)
- MediaWiki API fetching with HTML fallback
- Template expansion via action=bucket and action=parse
- Bucket API support for Trade uses, Trade sources, Crafting usage, Mob spawn table
- 30+ common templates auto-expanded
- mcui parsing for crafting table/furnace/loom/smithing table
- Color code conversion
- CLI and Python library API
- Persistent template cache
- Batch conversion with concurrency
- Cross-language batch processing

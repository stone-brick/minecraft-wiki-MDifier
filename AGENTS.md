# 项目协作指南

本文件是本仓库的代理协作入口，供 DSH 及其他编码代理使用。用户文档从 [README.md](README.md) 开始，全部文档见 [文档索引](docs/README.md)。

## 项目概览

Minecraft Wiki MDifier 发布为命令 `mdifier`、Python 包 `minecraft_wiki_mdifier`，将 Minecraft Wiki 页面转换为适合 AI 阅读的 Markdown。要求 Python >= 3.11；代码位于 [src/minecraft_wiki_mdifier](src/minecraft_wiki_mdifier/)，测试位于 [tests](tests/)。

## 开工前

按修改范围阅读维护资料：

- 转换链路、模板渲染、缓存和批量并发：[架构说明](docs/architecture.md)。
- 页面抓取、模板展开参数和语言变体：[MediaWiki API 参考](docs/mediawiki-api.md)。
- 输出语义与面向用户/AI 的阅读约定：[转换结果约定](docs/output-conventions.md)。
- 环境、检查、测试及样本获取：[开发指南](docs/development.md)。
- 安装、CLI、Python API 和用户可见行为：[README.md](README.md)（另有[英文版](README-en.md)和[日文版](README-ja.md)）。

## 常用命令

```bash
# 安装（含开发依赖）
pip install -e ".[dev]"

# 代码检查；需要自动格式化时运行 ruff format .
ruff check .
ruff format --check .

# 全量测试 / 单文件测试
pytest tests/ -q
pytest tests/test_template_expander.py -v

# pre-commit
pre-commit run --all-files
```

## 修改时注意

- 转换链路是 `WikiFetcher → WikiPage(kind/origin) → MarkdownConverter → WikitextPipeline | RenderedHtmlPipeline → rendering.markdown_layout`；旧版 `parser.py` 已移除。wikitext 走 `pandoc_trimmer → TemplateExpander → rendering.template_renderers → rendering.raw_html_cleanup`，中文非默认变体走 `rendering.html_page → rendering.html_extraction`。
- 模板统一通过 `TemplateExpander` 经 `action=parse` 展开并复用缓存；HTML 提取/表格富文本与表内脚注在 `rendering/html_extraction.py`，不得在渲染器中另建抓取或缓存路径。新增来源先明确 `DocumentKind`/`DocumentOrigin` 并增加 pipeline，新增模板渲染器放入 `rendering/template_renderers.py`；最终链接/布局规范化放在 `rendering/markdown_layout.py`。
- 用户可见的命令、参数和行为变化同步更新各语言 README 与 [CHANGELOG](CHANGELOG.md)；内部机制变化同步更新 `docs/architecture.md` 或对应专题文档。
- 项目级代理说明统一维护在本文件，不新增工具专用的配置目录。

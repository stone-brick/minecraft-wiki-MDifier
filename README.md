<div align="center">

# ⚡ Minecraft Wiki MDifier

专为 AI 工具打造：将 Minecraft Wiki 完美转换为纯净、结构化的 Markdown 格式。

[![PyPI version](https://img.shields.io/pypi/v/minecraft-wiki-mdifier.svg)](https://pypi.org/project/minecraft-wiki-mdifier/)

**[English](./README-en.md)** · **[日本語](./README-ja.md)**

</div>

## 起源

用了 AI 助手之后就再也回不去了——我不想再纯手搓数据包。
但获取 Minecraft Wiki 内容时，纯 HTML 夹杂样式碎片，纯 wikitext 通用解析器又处理不了。

于是自己写了一个。GitHub 上搜了一圈没有找到现成的，后来发现了 @L3-N0X 的 Minecraft-Wiki-MCP 需要更好的解析支持（现在已重构），我意识到大家可能需要这个工具。

## 问题与解决

在处理 Minecraft Wiki 时会遇到以下难题：

1. **模板展开慢** — Wiki 页面中的模板引用需要逐个展开，逐一请求耗时巨大。
2. **清理不全** — 渲染后的 HTML 包含大量无用的 class、style、data 属性和冗余标签。
3. **Wikitext 语法混乱** — Bold/Italic 标签嵌套、`{{end-bold}}` 等 MediaWiki 特有语法，通用解析器容易误判。
4. **HTML 占用上下文且干扰语义** — 纯 HTML 包含大量无关标签，浪费 token 且影响 LLM 理解。
5. **模板信息省略** — Wikitext 中的模板只是占位符，AI 无法得到结构化数据。

### 解决方案

- **并发 + 缓存**：解决模板展开慢的问题
- **统一 `action=parse`**：所有模板统一走 API 展开，无需 Lua Bucket 数据库
- **Pandoc 预处理**：`pypandoc` 将 wikitext 转为 Markdown，无法处理的模板保留为 `{=mediawiki}` 块再单独展开
- **HTML 清理**：BeautifulSoup + markdownify 清理冗余属性
- **模板标记 `:::name`**：解决模板信息省略的问题

> **性能参照（2026-12-27）**：在 Windows 11 / Python 3.13.14 / Pandoc 3.10 上用 5 个中文页面测量。按“单次完整 HTTP 请求平均耗时 **250ms**（含服务端处理，不是纯 RTT）”的统一假设，4 轮带 HTTP 埋点数据的中位投影为：
>
> | 场景 | 估计耗时 |
> | --- | ---: |
> | 串行（批内共享缓存） | 53.8s |
> | 并发4（批内共享缓存） | 52.2s |
> | 持久缓存（冷启动） | 51.4s |
> | 持久缓存（热磁盘） | 1.9s |
> | 持久缓存（同进程内存热） | 1.8s |
>
> 250ms 是参照模型的假设输入，不是本机实测延时；模型保留实测非网络时间与有效 HTTP 并发。4 轮埋点实测中，完整 HTTP 请求平均耗时约 468–477ms（冷启动）/ 845–853ms（热缓存页面 GET），冷启动约 99% 墙钟至少有一个 HTTP 请求在途。用 `--assumed-latency-ms` 可按其他假设重算；详细口径、轮次范围、排除的网络异常轮次和复现方式见[性能实测](docs/benchmarks.md)。这是单机单时段参照，不是跨机器或稳定性保证。

## 安装

**需要 Python >= 3.11，并单独安装 Pandoc 可执行文件**（`pypandoc` 不捆绑 Pandoc）。

```bash
# 从 PyPI 安装（推荐）
pip install minecraft-wiki-mdifier

# 本地开发模式
pip install -e .

# 按平台安装 Pandoc，例如 Windows: winget install --id JohnMacFarlane.Pandoc
# 或安装自带二进制的 Python 包: pip install pypandoc_binary（替代 pypandoc）
```

安装后验证：

```bash
mdifier --version
# 找不到命令？用 python -m minecraft_wiki_mdifier.cli --version
```

## 快速入门

```bash
# 转换单页（中文 wiki 默认）
mdifier convert "铁锭"

# 保存到文件
mdifier convert "铁锭" -o iron.md

# 英文 wiki
mdifier convert "Iron Ingot" --lang en -o iron.md

# 从 URL 自动识别语言
mdifier convert "https://zh.minecraft.wiki/铁锭"
mdifier convert "https://minecraft.wiki/wiki/Iron_Ingot"

# 搜索页面
mdifier search "钻石"
mdifier search "diamond" --lang en

# 语言变体（繁体/简体）
mdifier convert "铁锭" --variant zh-tw    # 繁体
mdifier convert "铁锭" --variant zh-cn    # 简体（默认）

# 持久化配置
mdifier config list             # 查看所有配置项
mdifier config set variant zh-tw  # 设置默认变体
mdifier config path             # 配置文件路径

# 批量转换
mdifier batch -t 钻石 -t 铁锭 -o ./out
mdifier batch -i pages.txt -o ./out --workers 8
mdifier batch -t Diamond --lang en --no-markers  # 禁用模板标记

# 缓存管理
mdifier cache info
mdifier cache clear -y   # 清空缓存
mdifier cache prune       # 清理过期条目
```

## 输出约定（AI / 用户请读）

转换结果有几条有意为之的规则，详细说明和示例见 [转换结果约定](docs/output-conventions.md)。最常见的是：

- **模板围栏** `:::模板名 … :::` 是结构边界，不是页面原文；`unresolved` 记录未展开模板，代码示例里的 `{{...}}` 是原文。
- **链接**：站内超链接是相对 Wiki 标题（不是本地文件，按目标站点 `/w/<标题>` 解析），站外链接和图片 URL 是绝对地址。
- **表格脚注**：表格引用 `[^table-ref-…]` 和表格图片 `[^table-img-…]` 的定义紧跟对应表格；页面级脚注是 `[^1]` 等。
- **表格图片**：默认把图标转成表后脚注；`keep_table_images=true`（或 `--keep-table-images`）可保留在单元格中。
- **刻意删减**：`Navbox`、目录、编辑控件、分类尾栏等噪声被移除；`zh-tw`/`zh-hk` 走官方 HTML variant 路径，没有模板标记/`templates`，旧 revision 仍用当前模板展开。

## 应用场景

**MCP / Skills / Agent 构建**
为 AI 助手提供 Minecraft Wiki 数据源，构建可以回答游戏问题的 Agent。

```python
from minecraft_wiki_mdifier import convert_many

pages = ["钻石", "铁锭", "金锭", "绿宝石", "青金石"]
result = convert_many(pages)
# 输出干净 Markdown，可直接用于上下文注入
```

**RAG 知识库**
将 Wiki 内容向量化，构建本地知识库：

```python
result = convert_detailed("Iron Ingot")
print(result.markdown)  # 干净文本，可直接用于分块和向量化
```

**检查详细展开信息**
`convert_detailed` 的 `templates` 是本次页面实际使用的内部展开缓存；键为不透明缓存键，值包含 `html/text/format/table` 等字段，不是按 `trade` 等语义名索引的公开结构化数据：

```python
from minecraft_wiki_mdifier import convert_detailed

result = convert_detailed("铁锭")
for entries in result.templates.values():
    print(entries.get("template_name"), entries.get("text", "")[:120])
```

## CLI 参考

### convert

```bash
mdifier convert "TITLE_OR_URL" [-o OUTPUT] [--lang {zh|en|ja}] [--detail] [--keep-table-images]
```

| 选项             | 说明                                           |
| -------------- | -------------------------------------------- |
| `-o, --output` | 输出文件路径                                       |
| `-l, --lang`   | 语言；不传时 URL 用链接语言，普通标题用配置默认值；显式传参优先 |
| `--detail`     | 输出完整 JSON（含 title、markdown、source、templates） |
| `--variant`    | 语言变体（如 zh-cn、zh-tw、zh-hk）                     |
| `--keep-table-images / --no-keep-table-images` | 是否保留表格单元格中的图片；默认按配置（默认配置为转表后脚注） |

### search

```bash
mdifier search "QUERY" [-l {zh|en|ja}] [-n NUM]
```

| 选项           | 说明                |
| ------------ | ----------------- |
| `-l, --lang` | 语言（None 则使用配置文件默认值） |
| `-n NUM`     | 返回结果数（1–50，默认 10） |

### batch

```bash
mdifier batch [-t TITLE] [-i FILE] [--from-search QUERY] [-o DIR] [--workers N] [--no-progress] [--marker-format FORMAT] [--keep-table-images]
```

| 选项                 | 说明                                         |
| ------------------ | ------------------------------------------ |
| `-t, --title`      | 页面标题（可多次使用）                                |
| `-i, --input-file` | 标题列表文件（每行一个，`#` 开头为注释）                     |
| `--from-search`    | 通过搜索获取标题                                   |
| `--search-limit`   | `--from-search` 时返回的最大结果数                  |
| `-l, --lang`       | 默认语言（None 则使用配置文件默认值）                     |
| `--variant`        | 语言变体（None 则使用配置文件默认值）                   |
| `-o, --output-dir` | 输出目录（None 则使用配置文件默认值；为 None 则打印到 stdout） |
| `--workers`        | 跨页并发抓取数（None 则使用配置文件默认值）                |
| `--no-progress`    | 禁用进度条（`tqdm` 随运行时依赖安装）                     |
| `--marker-format`  | 自定义块级标记，推荐 `open||close`（`{name}` 为模板名占位符；也兼容简单 `open/close`） |
| `--no-markers`     | 禁用模板起讫标记（`:::name`）                        |
| `--keep-table-images / --no-keep-table-images` | 是否保留表格图片；默认按配置，默认配置为转表后脚注引用 |

### cache

```bash
mdifier cache info|clear|prune
```

- `info` — 显示统计（路径、大小、条目数、过期数、时间戳）
- `clear` — 清空整个缓存（加 `-y` 跳过确认）
- `prune` — 仅清理已过期条目

### config

```bash
mdifier config list              # 列出所有配置项及来源
mdifier config get <key>        # 读取配置项
mdifier config set <key> <value> # 设置配置项（按字段类型：workers=int，no_markers=bool，其余=string）
mdifier config path             # 显示配置文件路径
mdifier config edit             # 用默认编辑器打开
```

- **配置文件**：`~/.config/mdifier/config.toml`（XDG 标准）
- **支持的 key**：`lang`、`variant`、`workers`、`output_dir`、`marker_format`、`no_markers`、`keep_table_images`
- **类型按字段声明**：字符串字段即使写成 `"2026"`/`"true"` 也保持字符串；`workers` 转整数，`no_markers` / `keep_table_images` 接受 true/false/yes/no/1/0
- **表格图片**：默认 `keep_table_images = false`，调用 `mdifier config set keep_table_images true` 可将图标/图片保留在单元格中；默认则把每张图片作为带 alt 的表后脚注引用，图片 URL 保持绝对。
- **优先级**：`默认值 < 配置文件 < 环境变量 MDIFFER_* < CLI 参数`

## Python API

```python
from minecraft_wiki_mdifier import convert, convert_detailed, convert_many, search

# 简单转换
md = convert("铁锭")

# 指定语言变体
md = convert("铁锭", variant="zh-tw")  # 繁体

# 详细模式
result = convert_detailed("铁锭")
print(result.title)  # 页面标题
print(result.source)  # "api" 或 "html"
print(result.templates)  # 模板数据 dict

# 批量转换
result = convert_many(["钻石", "铁锭", "附魔台"], max_workers=4)
for r in result.results:
    print(f"=== {r.title} ===")
if result.failed:
    print(f"失败: {result.failed}")
if result.unresolved:
    print(f"未展开模板: {result.unresolved}")

# 搜索
results = search("diamond", lang="en")
for r in results[:5]:
    print(f"{r['title']}: {r['description']}")
```

> `lang`、`variant`、`max_workers`、`limit` 可省略；普通标题的默认语言来自配置或环境变量。`output_dir` 只属于 CLI 配置，不是 Python API 参数。不传 `lang` 时 URL 使用链接语言，显式 `lang` 优先于链接语言。

### URL 自动识别

| 输入                                       | 识别语言                |
| ---------------------------------------- | ------------------- |
| `https://zh.minecraft.wiki/wiki/铁锭`      | zh                  |
| `https://minecraft.wiki/wiki/Iron_Ingot` | en                  |
| `https://ja.minecraft.wiki/wiki/鉄`       | ja                  |
| `https://minecraft.wiki/w/Iron_Ingot`    | en（实际短链接；忽略 query/fragment） |
| 纯标题                                      | 使用 `lang` 参数或配置（默认 zh） |

### 跨语言批量

```python
items = [
    "钻石",  # zh
    "https://minecraft.wiki/wiki/Diamond",  # en（不传 lang 时使用链接语言）
    "https://ja.minecraft.wiki/wiki/ダイヤモンド",  # ja
]
result = convert_many(items)  # 显式传 lang 会优先于 URL 语言
```

### 历史版本

```python
from minecraft_wiki_mdifier import compare_revisions, convert_detailed, history

# 最近 20 条历史（新到旧）
entries = history("Java Edition protocol/Packets", lang="en", limit=20)
print(entries.revisions[0].revid, entries.revisions[0].timestamp)

# URL oldid 自动识别；也可显式传 oldid（显式参数优先于 URL）
old = convert_detailed(
    "https://minecraft.wiki/w/Java_Edition_protocol/Packets?oldid=3447129"
)
print(old.revid, old.markdown)
same = convert_detailed("Java Edition protocol/Packets", lang="en", oldid=3447129)

# 两个同页 revision 分别转换后比较
diff = compare_revisions("Java Edition protocol/Packets", 3445844, 3447129, lang="en")
print(diff.diff)
```

CLI：

```bash
mdifier history "Java Edition protocol/Packets" -l en -n 20 --json
mdifier convert "https://minecraft.wiki/w/Java_Edition_protocol/Packets?oldid=3447129" --detail
mdifier convert "Java Edition protocol/Packets" -l en --oldid 3447129
mdifier compare "Java Edition protocol/Packets" 3445844 3447129 -l en -o change.diff
```

`history` 返回 `HistoryResult(title, pageid, revisions)`，每条 `RevisionInfo` 含 `revid`、`parentid`、`timestamp`、`user`、`comment`、`size`、`tags`。`compare_revisions()` 返回同页两个 oldid 的 unified diff 与两边 Markdown。旧页面使用当前模板展开，不能保证复现当年的完整渲染；revision 与站点绑定，zh/en/ja 的 ID 不能混用。

## 高级用法

### 模板标记自定义

```python
from minecraft_wiki_mdifier.converter import MarkdownConverter

c = MarkdownConverter()
c.template_marker_open = "<details><summary>{name}</summary>\n"
c.template_marker_close = "\n</details>\n"
```

CLI 端用 `--marker-format`：

```bash
mdifier batch -t 钻石 --marker-format '<details><summary>{name}</summary>||</details>'
# 推荐 open||close；也兼容不含 '/' 歧义的简单 open/close。行内模板不会加块标记。
```

### 批量取消

```python
import threading
from minecraft_wiki_mdifier.converter import MarkdownConverter

c = MarkdownConverter(lang="zh")
threading.Timer(0.5, c.cancel).start()  # 0.5 秒后取消

convert_many(["钻石", "铁锭", "附魔台"], converter_factory=lambda l, v, cache: c)

print(c.is_cancelled())  # True
print(c.unresolved_templates)  # frozenset({'HistoryTable', ...})
```

### 跨调用共享缓存

```python
shared = {}
convert("钻石", template_cache=shared)
convert("铁锭", template_cache=shared)  # 复用上一调用展开的模板
```

`template_cache` 是一个字典，用于多次调用间复用模板结果。注入该字典时默认只做内存共享，不写盘也不覆盖磁盘缓存；不传时 `convert` 使用跨进程磁盘缓存。缓存条目按语言、variant、页面标题和模板调用共同隔离。

### 颜色代码

```python
from minecraft_wiki_mdifier.formatters import MinecraftColorFormatter

f = MinecraftColorFormatter()
# 仅用于已确认来自 Minecraft minetip 的格式化字段
runs = f.parse_formatted("&e黄色&r重置")
assert f.render_formatted(runs) == "[yellow]黄色[reset]重置"
# 普通文本不猜测 & 码；R&D、AT&T、URL 等原样保留
assert f.clean("R&D") == "R&D"
```

## 模板处理

模板被包裹在 `:::{name}` 标记中，内容按格式分发渲染：

| 模板                     | 输出                                    |
| ---------------------- | ------------------------------------- |
| `Infobox`（物品信息框）       | 两列 Markdown 表格                        |
| `Crafting` 等 `mcui`（合成/熔炼/锻造配方） | fenced `text` 网格与产物说明，不再把网格内部 `|` 转义为坏表格 |
| `DropTable`（掉落表）      | Markdown 表格 + 掉落注释脚注（`[^A]` 等）       |
| `Hatnote`、`Quote`      | markdownify 转为 Markdown               |
| 其他未识别模板                | 通用 markdownify 转换                     |
| 展开/渲染失败              | 保留原始占位符，并把模板名记入 `unresolved_templates` / `unresolved` |

所有模板统一通过 `action=parse` API 展开，缓存命中时无需网络请求。

## 缓存机制

- **位置**：`~/.cache/mdifier/templates.json`
- **TTL**：7 天
- **共享**：跨进程、跨运行；注入的 `template_cache` 字典不写盘
- **并发安全**：load/save/prune/clear/info 通过缓存目录的 `templates.json.lock` 跨进程串行化，`save_cache` 的读盘合并不会因并发丢条目
- **TTL**：从条目首次抓取时间起 7 天；写入不会重置旧条目时间戳，加载、`cache info` 与 `prune` 对缺失时间戳统一视为过期

Python API：

```python
from minecraft_wiki_mdifier.cache import cache_info, clear_cache

info = cache_info()
if info["size_mb"] > 100:
    clear_cache()
```

## 错误处理

### Python 异常

```python
from minecraft_wiki_mdifier import convert, PageNotFoundError

try:
    md = convert("nonexistent_xyz_123")
except PageNotFoundError as e:
    print(f"失败: {e}")
```

**异常层级**：

```
MdifierError
├── InvalidInputError (ValueError)
├── FetchError (requests.RequestException)
│   ├── NetworkError
│   ├── WikiAPIError
│   └── PageNotFoundError
├── CacheError (OSError)
└── ConfigError (ValueError)
```

### CLI 退出码

| 退出码 | 名称            | 含义                |
| --- | ------------- | ----------------- |
| 0   | 成功            | 全部 OK             |
| 2   | Click         | 命令行参数/用法解析错误（Click 默认） |
| 64  | `EX_USAGE`    | 进入命令后的输入/用法错误 |
| 65  | `EX_DATAERR`  | 数据错（页面不存在、批量部分失败） |
| 70  | `EX_SOFTWARE` | 内部软件错（含 search 的未预期异常） |
| 74  | `EX_IOERR`    | 本地 I/O/缓存写入失败      |
| 75  | `EX_TEMPFAIL` | 网络/搜索临时失败          |
| 77  | `EX_NOPERM`   | 权限错               |
| 78  | `EXIT_CONFIG` | 配置错              |

## 多语言支持

内置 `zh`（zh.minecraft.wiki）、`en`（minecraft.wiki）和 `ja`（ja.minecraft.wiki）。
中文 wiki 默认变体 `zh-cn`，可通过 `--variant` 或 `config set variant` 切换为 `zh-tw` / `zh-hk` 等。
`zh-tw` / `zh-hk` 等中文非默认变体使用 MediaWiki 官方按 variant 渲染后的页面 HTML，再清洗为 Markdown，以保证正文、标题和模板使用一致的地区变体；Wiki 链接目标仍保留站点的规范简体标题。该路径没有模板标记，`--detail` 的 `templates` 为空、`source` 为 `html`。

## 项目结构

```
src/minecraft_wiki_mdifier/
├── __init__.py           # 导出公共 API
├── lib.py                # convert / convert_many / search
├── cli.py                # CLI 入口（click）
├── wiki.py               # MediaWiki API 获取 + HTML 降级
├── pandoc_trimmer.py     # 核心转换：Pandoc 预处理 + 模板渲染
├── template_expander.py  # 模板展开（action=parse 统一）
├── formatters.py         # Minecraft 颜色代码格式化
├── converter.py          # Markdown 生成
├── cache.py              # 模板缓存持久化
├── config.py             # 持久化配置文件管理
├── exceptions.py         # 异常层级
├── _session.py           # HTTP Session 工厂
└── _validators.py        # 语言验证器
```

**数据流**：

```
Wikitext
    │
    ▼
pypandoc(commonmark_x+raw_attribute)
    │
    ▼
遍历输出，识别 {=mediawiki} 块和内联模板
    │
    ▼
TemplateExpander.expand() — 统一 action=parse（config.py 在 lib.py 加载时被读取一次，进程内常驻）
    │
    ▼
pandoc_trimmer 渲染器分发 — 专用渲染器 > 通用 markdownify
    │
    ▼
Markdown
```

## 参与贡献

欢迎任何形式的贡献：

- 🐛 发现 Bug？请 [提交 Issue](https://github.com/stone-brick/minecraft-wiki-MDifier/issues)
- 💡 有好想法？欢迎 [讨论](https://github.com/stone-brick/minecraft-wiki-MDifier/discussions)
- 📖 或许你有更好的实现？直接发 PR 吧

### 开发环境

```bash
git clone https://github.com/stone-brick/minecraft-wiki-MDifier
cd minecraft-wiki-MDifier
pip install -e ".[dev]"
pytest
```

代码检查、覆盖率、样本获取等完整流程见[开发指南](./docs/development.md)；内部架构见[架构说明](./docs/architecture.md)，全部文档见[文档索引](./docs/README.md)。

## License

MIT

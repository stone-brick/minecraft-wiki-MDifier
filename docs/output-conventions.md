# 转换结果约定（用户与 AI 阅读指南）

本文说明 mdifier 输出里哪些是**页面原文**，哪些是**有意的转换约定**。它面向直接阅读 Markdown 的用户、集成方和把 Markdown 注入上下文的 AI 助手。模块实现细节见[架构说明](architecture.md)。

> 约定随实现演进而扩充；本文中的标签示例以当前解析器缓存版本（`TEMPLATE_RESULT_CACHE_VERSION`）为准。脚注标签和表格指纹是机器标识符，**不要解析其具体值**，也不要跨页面复用。

## 1. 两条渲染路径

| 请求 | 抓取/渲染路径 | `source` | 模板标记 `:::name` | `templates` | 模板缓存 |
| --- | --- | --- | --- | --- | --- |
| `lang=zh, variant=zh-cn`、`en`、`ja` | wikitext → Pandoc → 模板展开 → 清理 | 通常 `api`；API 异常时可能降级为 `html` | 有 | 有（除 HTML 降级） | 使用 |
| `lang=zh, variant=zh-tw`、`zh-hk` 等非默认中文变体 | MediaWiki 官方按 variant 渲染的整页 HTML → 清洗 | `html` | 无 | `{}` | 不使用 |

因此同一个中文页面在 `zh-cn` 与 `zh-tw` 的 Markdown 结构不保证逐字相同：前者保留模板边界标记，后者以 MediaWiki 官方的繁体渲染结果为源，正文、标题、模板用词和链接标签一致，但不再提供模板展开调试信息。HTML variant 路径的站内链接目标仍可能是站点的规范简体标题（例如标签已转成 `鐵礦`，目标仍是 `铁矿石`）。

`source="html"` 还可能是 wikitext API 不可用后的 HTML 降级结果；这时同样没有模板标记和 `templates`。可用 `origin`（`API_WIKITEXT` / `OFFICIAL_VARIANT` / `HTML_FALLBACK`）区分内部来源。

```python
from minecraft_wiki_mdifier import convert_detailed

a = convert_detailed("铁锭", lang="zh", variant="zh-cn")
b = convert_detailed("铁锭", lang="zh", variant="zh-tw")
assert a.source == "api" and a.templates
assert b.source == "html" and b.templates == {}
```

## 2. 模板围栏 `:::name` 怎么读

wikitext 路径中的块级展开模板用行首 `:::模板名` 开头、独占一行的 `:::` 结尾：

````markdown
:::Infobox item
| Rarity tier | Common |
| --- | --- |
:::

:::Crafting
```text
[Iron Nugget|...|Iron Nugget] -> Iron Ingot
```
:::
````

- 这是 **mdifier 的模板边界标记**，不是页面原文，也不是 GFM 标准语法。它告诉调用方/模型：块内内容来自哪个 Wiki 模板。渲染普通 Markdown 时可以按需剥离围栏，但不要把模板名当正文事实。
- 只有可独立分块的模板才有标记；行内模板（例如链接标签中的模板）永远不会产生 `:::name`。
- 页面里的 `Navbox` 导航框会被移除（见第 5 节），所以某些“本应出现”的模板不会出现在输出里。
- 批量 `--no-markers`、`--marker-format` 或配置 `no_markers` / `marker_format` 可改变/关闭标记；自定义格式本身不是页面内容。
- `unresolved_templates` / `BatchConvertResult.unresolved` 列出展开失败的模板名；对应位置会保留原始 `{{...}}` 占位符，避免静默丢失。**代码块、行内代码中的 `{{...}}` 是保留的示例，不等于 unresolved。**

```python
from minecraft_wiki_mdifier import convert_many

result = convert_many(["铁锭"])
if result.unresolved:
    print("未展开模板:", result.unresolved)
```

## 3. 链接约定

- **站内超链接保持相对形式**，目标是 Wiki 页面标题，不是本地文件路径：

  ```markdown
  [铁矿石](铁矿石)
  [深层铁矿石](深层铁矿石)
  [合成](合成)
  ```

  如果要还原 URL，把它当作目标 Wiki 的页面路径：在 zh.minecraft.wiki 上是 `https://zh.minecraft.wiki/w/铁矿石`，在 minecraft.wiki 上是 `https://minecraft.wiki/w/<target>`。带 `#` 的相对链接保留章节锚点，例如 `[合适挖掘工具](挖掘#合适挖掘工具)`。

- **站外链接保持绝对 URL**；协议相对的外链会补成 `https:`。例如：

  ```markdown
  [Minecraft](https://www.minecraft.net/)
  ```

- 站内绝对链接会被规范成相对标题；历史上模板渲染产生的 `/w/Title` 也会被规范化。
- 同一链接在 HTML variant 中的标签可能是繁体，而目标仍是规范简体标题：`[鐵礦](铁矿石)`。这不是错误。
- 图片资源 URL 保持绝对 URL（便于 Markdown 阅读器直接加载），不受正文链接相对化影响。

## 4. 表格、引用和表格图片

### 4.1 表格内容

数据表和 Infobox 转为 Markdown 表格（GFM）：

- 单元格保留文本修饰：`**加粗**`、`*斜体*`、`~~删除~~`、行内代码 `` `code` ``、链接；
- 真正的换行编码为 `<br/>`，例如多行列表或同一格中的不同平台；
- `|` 会转义为 `\|` 以保持列数；
- 合成/熔炼/etc 的 `mcui` 网格放入 ```` ```text ```` 代码块，内部 `|`/`->` 不作为 Markdown 表格列分隔符；
- 跨行/跨列的复杂 HTML 表会展开为矩形 GFM 表；嵌套结构可能被简化，但行/列内容保留。

### 4.2 页面级脚注与表格脚注

页面正文的脚注沿用 Markdown 脚注形式，例如 `[^1]`、`[^2]`，定义通常位于页面 `## References` 附近。

表格内部的引用采用**表格局部脚注**：

```markdown
| Written in | [Java](https://en.wikipedia.org/wiki/Java_(programming_language))[^table-ref-f916c462-java-1-5d941d7e] |
| --- | --- |

[^table-ref-f916c462-java-1-5d941d7e]: <https://java.com/en/download/help/minecraft.html>
```

- `table-ref-<表格指纹>-<引用 ID>-<文本哈希>`：引用来自展开 HTML 的 `<sup class="reference">`；脚注文本来自 `ol.references`。
- **定义紧跟对应表格**，不依赖页面底部 References 章；`[^table-ref-…]` 不要与页面级 `[^1]` 混淆。
- 标签含表格指纹、引用 ID 和文本哈希，**是不透明稳定标识符，不要解析/手写/跨页面复用**。
- 同一引用在一个表格中多次出现共用定义；同一张表多次出现时可能使用相同标签，最终布局会去重定义。
- 仅承载引用列表的 Infobox `Notes` 页脚行会被移除，引用内容仍在表后脚注中，不是丢数据。

### 4.3 表格图片：默认转脚注，可配置保留

默认 `keep_table_images = false`：表格内的图标/图片不放进单元格，而是转成表后脚注引用。图片 URL 是绝对 URL，alt 来自 img 的 alt/title、父级 title 或文件名：

```markdown
| Mob | Chance |
| --- | --- |
| [^table-img-55310be2-c8aa756344] | 0.83% |

[^table-img-55310be2-c8aa756344]: ![Zombie](https://minecraft.wiki/images/EntitySprite_zombie.png?ce11f)
```

- `table-img-<表格指纹>-<图片哈希>` 定义紧跟对应表格；同一表格的重复图片共用定义。
- 设置 `keep_table_images = true` 时，图片保留在单元格内：

  ```markdown
  | [![Zombie](https://minecraft.wiki/images/EntitySprite_zombie.png?ce11f)](Zombie) |
  ```

- 默认丢弃单元格内图片但保留表格脚注形式的图片信息；只有开启配置才真正“原地保留图片”。普通正文/HTML variant 的页面级配图策略不由此选项控制。

配置和开关：

```bash
mdifier config set keep_table_images true   # 默认 false
mdifier config get keep_table_images
mdifier convert "Iron Ingot" -l en --keep-table-images
mdifier convert "Iron Ingot" -l en --no-keep-table-images
```

```python
from minecraft_wiki_mdifier import convert

md = convert("Iron Ingot", lang="en", template_cache={}, keep_table_images=True)
```

环境变量为 `MDIFFER_KEEP_TABLE_IMAGES`；优先级为默认值 < 配置 < 环境变量 < 显式 CLI/API 参数。模板缓存键包含该选项，切换后不会读到另一模式的旧结果。

## 5. 有意的删减和清理

以下内容**不会出现在最终 Markdown**（除非它们出现在你显式保留的代码示例中）：

- `Navbox`、`Navbox items` 等导航框和导航模板输出；
- `.toc` 目录、`.catlinks` 分类尾栏、`.printfooter`；
- 编辑控件、隐藏元素、`.mw-editsection`、`.mw-indicators`；
- 装饰性 sprite 图标（默认转为表格图片脚注，见上）；
- 展开 HTML 中的 `history-json`、`chest-json` 等机器/调试载荷；
- 空模板围栏、多余空行、空语言转换标记 `-{}-`、标题/表格行尾部空白。

这意味着输出的篇幅小于页面的导航性外壳；被移除的导航框**不是抓取失败**。没有出现在输出中的 `.navbox` 链接不代表页面不存在。HTML variant 路径额外会移除正文的普通页面图片/图注（清洗策略的一部分），而主 wikitext 路径保留普通图片链接并对表格图标应用上述开关。

文本颜色仅在已确认来自 Minecraft minetip 的字段中保留为 `[yellow]…[reset]` 等方括号标记；普通文本中的 `&`（例如 `R&D`、`AT&T`）不会当作颜色代码。`[yellow]` 是 mdifier 的颜色表示，不是 Wiki 原文；解析颜色时只看已有标记，不要对普通 `&` 猜格式。

## 6. 缓存与新鲜度

- **页面正文每次转换都会重新抓取**（按标题/URL/oldid 对应的当前 Wiki 页面）；标题解析和模板展开结果可复用。
- **模板结果**持久缓存在 `~/.cache/mdifier/templates.json`（可由 `MDIFFER_CACHE_DIR` 重定向），TTL 7 天；键包含语言、variant、页面标题、模板调用、解析器版本和 `keep_table_images`。升级解析器或切换图片模式后会使用新命名空间重新请求。
- 注入 `template_cache={...}` 仅共享内存，不读取/覆盖磁盘；HTML variant 路径完全不使用模板缓存。
- 页面正文的最新性与模板缓存的新鲜度是两件事：同一页面可能使用 6 天前的模板渲染结果，但页面 wikitext 是实时的。需要强制刷新时运行 `mdifier cache clear -y` 或换 `MDIFFER_CACHE_DIR`。

## 7. 历史版本 (`oldid`)

```python
from minecraft_wiki_mdifier import convert_detailed, history, compare_revisions

entries = history("Java Edition protocol/Packets", lang="en", limit=10)
old = convert_detailed("Java Edition protocol/Packets", lang="en", oldid=3447129)
print(old.revid, old.source)

diff = compare_revisions("Java Edition protocol/Packets", 3445844, 3447129, lang="en")
print(diff.diff)
```

- `oldid` 从 `action=parse&oldid=...` 读取指定 revision；URL `?oldid=...` 自动识别；显式 `--oldid`/`oldid=` 优先于 URL。
- `revid` 是实际抓取/渲染的 revision；`revid` 只在对应站点有效，不能把 en 的 oldid 传给 zh/ja。
- **旧页面仍用当前模板展开/渲染**，不是历史模板快照；因此 `compare_revisions` 的 Markdown diff 可能包含模板版本变化造成的差异。需要纯内容分析时，应结合 revision comment/timestamp 人工复核或只看页面正文。
- 历史抓取失败不会退回最新版；`oldid` 与页面标题不匹配时也会按 API 的结果返回/失败，不应假定永远匹配传入标题。
- `history()` 返回元数据（`revid`、`parentid`、`timestamp`、`user`、`comment`、`size`、`tags`），按新到旧排列，不返回正文；当前只提供最近 N 条与内部 `rvcontinue` 翻页（单次 API 上限 500）。
- `compare_revisions()` 是**整页 Markdown 的统一 diff**，不是分章节摘要或官方 Wikitext diff。

## 8. 给 AI 助手的使用提示

1. 把 `:::name … :::` 当模板来源边界；不要把 `:::Infobox` 等当作页面标题或正文事实。
2. 站内相对链接按目标 Wiki 的 `/w/<target>` 解析，不要当本地文件路径；站外链接和图片 URL 已是绝对地址。
3. 保留表格脚注与引用关系：`[^table-ref-…]` 是引用，`[^table-img-…]` 是表格图片；定义在表后，标签不要自行重编号。
4. 表格是结构化数据；`<br/>` 是单元格内的有意换行，不应误判为 HTML 残留。
5. 缺失的导航框、目录、编辑按钮和表格图片（默认转脚注）是有意清洗；不要据此断言页面没有这些信息。
6. 需要区分版本时使用 `oldid`/`revid`，记录 `revid`；不要把不同站点的 revision 混用。
7. 需要刷新模板结果时清缓存或换 `MDIFFER_CACHE_DIR`；仅注入共享字典不会写盘。
8. `unresolved` 为空不代表输出中没有字面 `{{...}}`：代码示例中的模板语法是原文；真正未展开的模板会同时出现在 `unresolved` 并保留在对应位置。

## 9. 最小示例：收到一段输出怎么定位

```markdown
:::Infobox item
| [Rarity tier](Rarity) | Common |
:::

An **iron ingot** is a [metal](metal) ingot.

[^1]: Site-wide reference.
```

- `:::Infobox item … :::` → 来自 Infobox item 模板的结构化表格；
- `[Rarity](Rarity)` → 站内相对链接，目标页面是 `Rarity`；
- `**iron ingot**` → 保留下来的文本修饰；
- `[^1]` → 页面级通用脚注（不是表格脚注）；
- 页面底部的 `[^table-ref-…]` / `[^table-img-…]` 定义只属于其前面的表格。

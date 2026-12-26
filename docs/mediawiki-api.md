# MediaWiki API 参考

项目从 Minecraft Wiki 的 MediaWiki API 获取页面和展开模板。本文记录开发时常用的文档入口、当前实际调用和语言变体约定；实现细节见[架构说明](architecture.md)。

## 文档入口

官方 API 说明：<https://minecraft.wiki/api.php>

查询指定 action 的参数文档：

```text
https://zh.minecraft.wiki/api.php?action=help&modules=<action>
https://minecraft.wiki/api.php?action=help&modules=<action>
https://ja.minecraft.wiki/api.php?action=help&modules=<action>
```

例如：

- `https://zh.minecraft.wiki/api.php?action=help&modules=parse`
- `https://zh.minecraft.wiki/api.php?action=help&modules=expandtemplates`
- `https://zh.minecraft.wiki/api.php?action=help&modules=main`：全局参数，如 `uselang`、`variant`

## 当前代码使用的 action

| action | 调用位置 | 用途 |
| --- | --- | --- |
| `parse` | `wiki.WikiFetcher.fetch_via_api` | `page=<标题>` 或 `oldid=<id>`、`prop=wikitext` 获取页面源码；历史 oldid 失败时不降级到最新版 |
| `parse` | `wiki.WikiFetcher.fetch_rendered_variant` | `page=<标题>` 或 `oldid=<id>`、`prop=text&variant=...` 获取中文非默认 variant HTML |
| `parse` | `template_expander.TemplateExpander._expand_via_parse` | `text=<模板调用>`、`prop=text` 展开模板并取得渲染后的 HTML |
| `expandtemplates` | `template_expander.TemplateExpander.expand_wikitext_batch` | 批量展开表格行首的整行模板为 wikitext |
| `query` | `wiki.WikiFetcher.fetch_history` | `prop=revisions`、`rvprop`（ids、timestamp、user、comment、size、tags），按 `rvcontinue` 分页读取历史 |
| `query` | `pandoc_trimmer._get_english_title` | `prop=langlinks`、`lllang=en`；中文页面的 `Trade uses` 表格为空时查询英文标题后重试 |
| `opensearch` | `wiki.WikiFetcher.search` | 按关键词搜索页面标题、描述和 URL |

以下用于查阅和调试，当前 `src/` 没有调用：

- `templatedata`：查询模板的参数定义。请求形如 `action=templatedata&titles=Template:<模板名>`，返回 `label`、`description`、`required`、`type` 等字段。
- `action=help&modules=main`：查看所有 action 共用的全局参数。

排查时可以显式传入的全局参数包括 `uselang`（消息翻译语言）、`variant`（语言变体）、`errorformat=plaintext`（纯文本错误信息）和 `maxlag`（避免服务端高负载时请求）。

## 语言与 variant

`wiki.LANG_CONFIG` 定义 API 地址和默认 `variant`。raw wikitext 不经过 LanguageConverter（同一页对任何 variant 都返回同一份源码），只有解析后的 HTML 才会转换。因此默认 `zh-cn` 路径把 variant 透传给模板展开请求；`zh-tw`/`zh-hk` 等中文非默认变体由 `WikiFetcher.fetch_rendered_variant` 使用 `action=parse&prop=text&variant=<variant>&redirects=1` 获取官方已转换的整页 HTML，再由 HTML→Markdown 路径渲染，避免正文未转换而模板已转换的混杂。

| Wiki | 代码中的默认 variant | 有实际意义的变体 |
| --- | --- | --- |
| zh.minecraft.wiki | `zh-cn` | `zh-cn`、`zh-tw`、`zh-hk` |
| minecraft.wiki（en） | `en` | 不支持中文式的语言变体转换 |
| ja.minecraft.wiki | `ja` | 不支持中文式的语言变体转换 |

支持的语言固定为 `zh`、`en`、`ja`。新增语言需要同时检查 `wiki.py` 的站点配置与 URL 规则、`_validators.py` 的验证，以及 `pandoc_trimmer.py` 中依赖语言的处理。

## 请求约定

- `_session.create_session()` 统一设置 User-Agent，显式允许只读 POST，并对 GET/POST 的 429、500、502、503、504 重试最多 3 次（指数退避，实际等待受 urllib3/Retry-After 影响）。模板展开、英文标题 query 和搜索均走该 session；模板展开还检查最终 HTTP 状态和 API error。
- 默认路径的页面查询（`prop=wikitext`）和模板展开（`prop=text`）是不同的 `parse` 请求：前者带 `redirects=1`，后者通过 `text` 与页面 `title` 上下文返回展开后的 HTML。解析器缓存键包含语言、variant、页面标题与模板调用。中文非默认变体的整页查询使用 `prop=text&variant=...`，结果直接作为 variant 渲染路径的 HTML 来源。
- 模板调用结果由 `TemplateExpander` 缓存；排查某个模板时先确认缓存是否命中，必要时用 `mdifier cache info` / `mdifier cache clear` 或隔离缓存目录复现。

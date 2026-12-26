<div align="center">

# ⚡ Minecraft Wiki MDifier

Built specifically for AI tools: Seamlessly convert Minecraft Wiki into clean, structured Markdown.

[![PyPI version](https://img.shields.io/pypi/v/minecraft-wiki-mdifier.svg)](https://pypi.org/project/minecraft-wiki-mdifier/)

**[中文](./README.md)** · **[日本語](./README-ja.md)**

</div>

## Origin

Once you start using AI assistants for coding, there's no going back to writing data packs by hand.
But getting Minecraft Wiki content is painful: plain HTML comes with style clutter,
and plain wikitext has template syntax that generic parsers can't handle.

So I built my own tool. Searched GitHub — nothing specialized for this existed.
Then found @L3-N0X's Minecraft-Wiki-MCP, which really needed better parsing (now rewritten).
Realized there was demand, so I rushed to get it out.

Hit a lot of walls along the way, kept looking for better approaches,
and ended up with Pandoc preprocessing + unified `action=parse` for all templates.

## Pain Points & Solutions

Processing Minecraft Wiki falls into two categories of problems:

### Converting to Markdown

**1. Template fetching is slow**
Wiki pages contain many template references that need to be expanded one by one, making requests extremely time-consuming.

**2. Templates can't be expanded**
`{{Crafting}}`, `{{Trade}}` and similar templates depend on Lua modules and databases — pure parsers can't get the rendered result.

**3. Incomplete cleaning**
Rendered HTML contains lots of useless class, style, data attributes and redundant tags.

**4. Wikitext syntax is messy**
Bold/Italic tag nesting, `{{end-bold}}` and other MediaWiki-specific syntax confuse generic parsers.

### For AI Assistant Use

**5. HTML wastes context and pollutes semantics**
Plain HTML contains a lot of irrelevant tags and extra information, wasting tokens and affecting LLM understanding.

**6. Wikitext templates omit information**
Templates in Wikitext are just placeholders — the raw text doesn't contain the actual expanded content, so AI can't learn structured data from it.

mdifier's approach:
- Unified `action=parse` for all template expansion
- Pandoc preprocessing: wikitext → Markdown, templates left as `{=mediawiki}` blocks
- Clean HTML redundant attributes while preserving semantic structure
- Cache template expansion results to reduce API calls

> **Performance reference (2026-12-27)**: measured with five Chinese pages on Windows 11 / Python 3.13.14 / Pandoc 3.10. Using the common assumption that one complete HTTP request averages **250ms** (including server processing, not pure RTT), median projections from four HTTP-instrumented rounds are:
>
> | Scenario | Estimated time |
> | --- | ---: |
> | Serial (per-batch shared cache) | 53.8s |
> | 4 fetch workers (per-batch shared cache) | 52.2s |
> | Persistent cache (cold start) | 51.4s |
> | Persistent cache (warm disk) | 1.9s |
> | Persistent cache (same-process memory warm) | 1.8s |
>
> The 250ms value is an assumption for this reference, not a measured network latency. The model keeps measured non-network time and effective HTTP concurrency. In the four instrumented rounds the average complete HTTP request took about 468–477ms for cold runs and 845–853ms for warm page GETs; about 99% of cold wall time had an HTTP request in flight. Recalculate with `--assumed-latency-ms`; see [benchmark measurements](docs/benchmarks.md) for method, ranges, the excluded incomplete network round, and data. This is a single-machine, single-time reference, not a cross-machine guarantee.

## Installation

**Requires Python >= 3.11 and a separately installed Pandoc executable** (`pypandoc` does not bundle Pandoc).

```bash
# Install from PyPI (recommended)
pip install minecraft-wiki-mdifier

# Local development
pip install -e .

# Install Pandoc for your platform, e.g. Windows: winget install --id JohnMacFarlane.Pandoc
# Or use the Python package that bundles the binary: pip install pypandoc_binary
```

Verify:

```bash
mdifier --version
# Or: python -m minecraft_wiki_mdifier.cli --version
```

## Quick Start

```bash
# Convert page (default config language is zh; specify en for English titles)
mdifier convert "Iron Ingot" --lang en

# Save to file
mdifier convert "Iron Ingot" --lang en -o iron.md

# Chinese wiki
mdifier convert "铁锭" --lang zh -o iron.md

# Auto-detect language from URL
mdifier convert "https://minecraft.wiki/wiki/Iron_Ingot"
mdifier convert "https://zh.minecraft.wiki/铁锭"

# Search
mdifier search "diamond" --lang en
mdifier search "钻石" --lang zh

# Batch convert
mdifier batch -t Diamond -t Iron_Ingot --lang en -o ./out
mdifier batch -i pages.txt -o ./out --workers 8
mdifier batch -t Diamond --lang en --no-markers  # Disable template markers

# Language variant (e.g. Traditional Chinese)
mdifier convert "铁锭" --variant zh-tw    # Traditional Chinese
mdifier convert "铁锭" --variant zh-cn    # Simplified Chinese (default)

# Persistent config
mdifier config list              # Show all config keys
mdifier config set variant zh-tw  # Set default variant
mdifier config path            # Show config file path

# Cache management
mdifier cache info
mdifier cache clear -y   # Clear cache
mdifier cache prune       # Remove expired entries
```

## Output Conventions (AI / User Guide)

The output intentionally follows several conventions; see [Conversion output conventions](docs/output-conventions.md) for details and examples (documentation is in Chinese). The most important rules:

- **Template fences** `:::name … :::` are structural boundaries, not page text; `unresolved` reports failed template expansions, while literal `{{...}}` in code examples is preserved.
- **Links**: same-site hyperlinks use relative wiki titles (resolve against the target site's `/w/<title>`, not local files); off-site links and image URLs are absolute.
- **Table footnotes**: `[^table-ref-…]` citations and `[^table-img-…]` image references have definitions immediately after their table; page-level footnotes remain `[^1]`, etc.
- **Table images**: by default icons become table-after footnote references; `keep_table_images=true` (or `--keep-table-images`) keeps them inside cells.
- **Intentional omissions**: `Navbox`, table of contents, edit controls, category footers, and debug payloads are removed. `zh-tw`/`zh-hk` use the official HTML variant path with no template markers/`templates`; old revisions are rendered with current templates.

## Use Cases

**MCP / Skills / Agent Building**
Provide Minecraft Wiki data for AI assistants to build agents that can answer game questions.

```python
from minecraft_wiki_mdifier import convert_many

pages = ["Diamond", "Iron Ingot", "Gold Ingot", "Emerald", "Lapis Lazuli"]
result = convert_many(pages)
# Clean Markdown output, ready for context injection
```

**RAG Knowledge Base**
Vectorize Wiki content to build a local knowledge base:

```python
result = convert_detailed("Iron Ingot")
print(result.markdown)  # Clean text, ready for chunking and embedding
```

**Inspect detailed expansion data**
`convert_detailed.templates` contains internal expansion entries used by this page, keyed by opaque cache keys (not semantic keys such as `trade`):

```python
from minecraft_wiki_mdifier import convert_detailed

result = convert_detailed("Iron Ingot", lang="en")
for entry in result.templates.values():
    print(entry.get("template_name"), entry.get("text", "")[:120])
```

## CLI Reference

### convert

```bash
mdifier convert "TITLE_OR_URL" [-o OUTPUT] [--lang {zh|en|ja}] [--detail] [--keep-table-images]
```

| Option | Description |
|--------|-------------|
| `-o, --output` | Output file path |
| `-l, --lang` | Language (None → config default) |
| `--detail` | Full JSON output (title, markdown, source, templates) |
| `--variant` | Language variant (e.g. zh-cn, zh-tw, zh-hk) |
| `--keep-table-images / --no-keep-table-images` | Keep images inside table cells; None → config default (default config converts them to table footnotes) |

### search

```bash
mdifier search "QUERY" [-l {zh|en|ja}] [-n NUM]
```

| Option | Description |
|--------|-------------|
| `-l, --lang` | Language (None → config default) |
| `-n NUM` | Number of results (default 10) |

### batch

```bash
mdifier batch [-t TITLE] [-i FILE] [--from-search QUERY] [-o DIR] [--workers N] [--no-progress] [--marker-format FORMAT] [--keep-table-images]
```

| Option | Description |
|--------|-------------|
| `-t, --title` | Page title (can be used multiple times) |
| `-i, --input-file` | Title list file (one per line, `#` for comments) |
| `--from-search` | Get titles from search |
| `--search-limit` | Max results for `--from-search` |
| `-l, --lang` | Default language (None → config default) |
| `--variant` | Language variant (None → config default) |
| `-o, --output-dir` | Output directory (None → config default; None → stdout) |
| `--workers` | Concurrent page fetches (None → config default) |
| `--no-progress` | Disable progress bar (`tqdm` is a runtime dependency) |
| `--marker-format` | Custom block marker; recommended `open||close` (`{name}` = template name; simple `open/close` also accepted) |
| `--no-markers` | Disable template markers (`:::name`) |
| `--keep-table-images / --no-keep-table-images` | Keep table cell images; None → config default (converts them to table footnotes by default) |

### cache

```bash
mdifier cache info|clear|prune
```

- `info` — Stats (path, size, entries, expired count, timestamps)
- `clear` — Clear entire cache (`-y` skips confirmation)
- `prune` — Remove expired entries only

### config

```bash
mdifier config list              # List all config keys and sources
mdifier config get <key>     # Get a config value
mdifier config set <key> <value> # Set a config value (auto-type inferred)
mdifier config path          # Show config file path
mdifier config edit           # Open config file in default editor
```

- **Config file**: `~/.config/mdifier/config.toml` (XDG standard)
- **Supported keys**: `lang`, `variant`, `workers`, `output_dir`, `marker_format`, `no_markers`, `keep_table_images`
- **Auto-type**: `"4"` → int, `"true"` → bool, other → string
- **Priority**: `default < config file < env var MDIFFER_* < CLI arg`
- **Table images**: `keep_table_images` defaults to `false`: table icons/images become table-after footnote references with alt text and absolute URLs. Run `mdifier config set keep_table_images true` (or pass `--keep-table-images`) to keep them inside cells.

## Python API

```python
from minecraft_wiki_mdifier import convert, convert_detailed, convert_many, search

# Simple convert
md = convert("Iron Ingot")

# Specify language variant
md = convert("Iron Ingot", variant="zh-tw")  # Traditional Chinese

# Detailed mode
result = convert_detailed("Iron Ingot")
print(result.title)  # Page title
print(result.source)  # "api" or "html"
print(result.templates)  # Template data dict

# Batch convert
result = convert_many(["Diamond", "Iron Ingot", "Enchantment Table"], max_workers=4)
for r in result.results:
    print(f"=== {r.title} ===")
if result.failed:
    print(f"Failed: {result.failed}")
if result.unresolved:
    print(f"Unexpanded templates: {result.unresolved}")

# Search
results = search("diamond", lang="en")
for r in results[:5]:
    print(f"{r['title']}: {r['description']}")
```

> `lang`, `variant`, `max_workers`, and `limit` are optional. `output_dir` is a CLI-only config key, not a Python API parameter. With no explicit `lang`, URLs use their link language and plain titles use config.
> Defaults come from `~/.config/mdifier/config.toml` or environment variables `MDIFFER_*`.

### URL Auto-Detection

| Input | Detected as |
|-------|-------------|
| `https://minecraft.wiki/wiki/Iron_Ingot` | en |
| `https://zh.minecraft.wiki/wiki/铁锭` | zh |
| `https://ja.minecraft.wiki/wiki/鉄インゴット` | ja |
| Plain title | Uses `lang` param (default en) |

### Cross-Language Batch

```python
items = [
    "Diamond",  # en
    "https://zh.minecraft.wiki/wiki/钻石",  # zh (URL detected)
    "Iron Ingot",  # uses default lang
]
result = convert_many(items, lang="en")
```

### Historical revisions

```python
from minecraft_wiki_mdifier import compare_revisions, convert_detailed, history

entries = history("Java Edition protocol/Packets", lang="en", limit=20)
print(entries.revisions[0].revid, entries.revisions[0].timestamp)

old = convert_detailed(
    "https://minecraft.wiki/w/Java_Edition_protocol/Packets?oldid=3447129"
)
same = convert_detailed("Java Edition protocol/Packets", lang="en", oldid=3447129)
diff = compare_revisions("Java Edition protocol/Packets", 3445844, 3447129, lang="en")
```

```bash
mdifier history "Java Edition protocol/Packets" -l en --json
mdifier convert "Java Edition protocol/Packets" -l en --oldid 3447129 --detail
mdifier compare "Java Edition protocol/Packets" 3445844 3447129 -l en -o change.diff
```

`history()` returns `HistoryResult(title, pageid, revisions)`; each `RevisionInfo` has `revid`, `parentid`, `timestamp`, `user`, `comment`, `size`, and `tags`. `convert(..., oldid=...)` and `?oldid=` URLs return the requested revision and expose its actual `revid`. Historical HTML variants are supported. Old pages are expanded with current templates, so exact historical rendering is not guaranteed.

## Advanced Usage

### Custom Template Markers

```python
from minecraft_wiki_mdifier.converter import MarkdownConverter

c = MarkdownConverter()
c.template_marker_open = "<details><summary>{name}</summary>"
c.template_marker_close = "</details>"
```

CLI: `--marker-format`:

```bash
mdifier batch -t Diamond --lang en --marker-format '<details><summary>{name}</summary>||</details>'
```

### Batch Cancellation

```python
import threading
from minecraft_wiki_mdifier.converter import MarkdownConverter

c = MarkdownConverter(lang="en")
threading.Timer(0.5, c.cancel).start()  # Cancel after 0.5s

convert_many(
    ["Diamond", "Iron Ingot", "Enchantment Table"], converter_factory=lambda l, v, cache: c
)

print(c.is_cancelled())  # True
print(c.unresolved_templates)  # frozenset({'HistoryTable', ...})
```

### Shared Cache Across Calls

```python
shared = {}
convert("Diamond", template_cache=shared)
convert("Iron Ingot", template_cache=shared)  # reuse template expansions from earlier calls
```

`template_cache` is an injected in-memory dictionary for reuse across calls; injecting it does not write or overwrite the persistent cache. Without it, `convert` uses the cross-process disk cache (`~/.cache/mdifier/`). Entries are partitioned by site language, variant, page title, and template call.

### Color Codes

```python
from minecraft_wiki_mdifier.formatters import MinecraftColorFormatter

f = MinecraftColorFormatter()
# Only for fields known to be Minecraft minetip-formatted
runs = f.parse_formatted("&eYellow&rReset")
assert f.render_formatted(runs) == "[yellow]Yellow[reset]Reset"
# Plain text is not guessed as markup; R&D, AT&T and URLs stay unchanged
assert f.clean("R&D") == "R&D"
```

## Template Processing

Templates are wrapped in `:::{name}` markers, content type determines rendering:

| Template | Output |
|---------|--------|
| `Infobox` | Two-column Markdown table |
| `Crafting` | Three columns: Materials / Recipe / Description |
| `LootChest` | Six columns: Item / Source / Quantity / Chance etc. |
| `mcui` (crafting/furnace/loom/smithing) | 3x3 grid text + item descriptions |
| `Hatnote`, `Quote` | Converted via markdownify |
| Unrecognized | Generic markdownify conversion |
| Expansion failed | Fallback `[template: k=v]`, marked `class="error"` |

All templates are expanded via `action=parse`, cached for reuse.

## Cache

- **Location**: `~/.cache/mdifier/templates.json`
- **TTL**: 7 days
- **Shared**: Cross-process, cross-run
- **Concurrency-safe**: load/save/prune/clear/info serialize across processes using `templates.json.lock` in the cache directory; concurrent `save_cache` merges do not lose entries
- **Speedup**: First run ~6s, second ~1s (**5.4x**)

Python API:

```python
from minecraft_wiki_mdifier.cache import cache_info, clear_cache

info = cache_info()
if info["size_mb"] > 100:
    clear_cache()
```

## Error Handling

### Python Exceptions

```python
from minecraft_wiki_mdifier import convert, PageNotFoundError

try:
    md = convert("nonexistent_page")
except PageNotFoundError as e:
    print(f"Failed: {e}")
```

**Exception hierarchy**:

```
MdifierError
├── InvalidInputError (ValueError)
├── FetchError (requests.RequestException)
│   ├── NetworkError
│   ├── WikiAPIError
│   └── PageNotFoundError
└── CacheError (OSError)
```

### CLI Exit Codes

| Code | Name | Meaning |
|------|------|---------|
| 0 | Success | All OK |
| 64 | `EX_USAGE` | Command error |
| 65 | `EX_DATAERR` | Data error (page not found, partial batch failure) |
| 70 | `EX_SOFTWARE` | Software error |
| 74 | `EX_IOERR` | I/O error |
| 75 | `EX_TEMPFAIL` | Network temp failure |
| 77 | `EX_NOPERM` | Permission error |
| 78 | `EXIT_CONFIG` | Config error |

## Multi-Language

Built-in `zh` (zh.minecraft.wiki), `en` (minecraft.wiki), and `ja` (ja.minecraft.wiki).
zh wiki defaults to `zh-cn` variant; switch via `--variant` or `config set variant` to `zh-tw` / `zh-hk`.
Non-default Chinese variants such as `zh-tw` / `zh-hk` use MediaWiki's officially rendered variant HTML and clean it into Markdown, so prose, headings, and templates consistently use the requested regional variant. Link targets keep the wiki's canonical Simplified titles. This path emits no template markers; `--detail` reports `source="html"` and empty `templates`.

**Note**: ja wiki's content may contain Chinese annotations; the program converts Japanese pages as-is and does not translate them into English.

## Project Structure

```
src/minecraft_wiki_mdifier/
├── __init__.py           # Public API exports
├── lib.py                # convert / convert_many / search
├── cli.py                # CLI entry (click)
├── wiki.py               # MediaWiki API fetch + HTML fallback
├── pandoc_trimmer.py     # Core: Pandoc preprocessing + template rendering
├── template_expander.py  # Template expansion (action=parse unified)
├── formatters.py         # Minecraft color code formatter
├── converter.py          # Markdown generation
├── cache.py              # Template cache persistence
├── config.py             # Persistent config file management
├── exceptions.py         # Exception hierarchy
├── _session.py           # HTTP Session factory
└── _validators.py        # Language validator
```

**Data flow**:

1. `WikiFetcher` → MediaWiki API fetches wikitext
2. `pypandoc(commonmark_x+raw_attribute)` → Preprocess wikitext to Markdown
3. Walk output, identify `{=mediawiki}` blocks and inline templates
4. `TemplateExpander.expand()` → Unified `action=parse` for all templates
5. `pandoc_trimmer` renderer dispatch → Specialized renderer > generic markdownify
6. `MarkdownConverter` → Final Markdown output

## Contributing

All contributions are welcome:

- 🐛 Found a bug? [Open an Issue](https://github.com/stone-brick/minecraft-wiki-MDifier/issues)
- 💡 Have an idea? Start a [Discussion](https://github.com/stone-brick/minecraft-wiki-MDifier/discussions)
- 📖 Documentation can be better? Send a PR

### Development Setup

```bash
git clone https://github.com/stone-brick/minecraft-wiki-MDifier
cd minecraft-wiki-MDifier
pip install -e ".[dev]"
pytest
```

See the [documentation index](./docs/README.md) for the development guide, architecture notes, and MediaWiki API reference (in Chinese).

## License

MIT

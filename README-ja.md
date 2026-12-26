<div align="center">

# ⚡ Minecraft Wiki MDifier

AI ツール向けに特別に設計：Minecraft Wiki をクリーンかつ構造化された Markdown 形式へ完璧に変換。

[![PyPI version](https://img.shields.io/pypi/v/minecraft-wiki-mdifier.svg)](https://pypi.org/project/minecraft-wiki-mdifier/)

**[中文](./README.md)** · **[English](./README-en.md)**

</div>

## 起源

AI 助手を使い始めると、もう手作業には戻れません——データパックの自作も然り。
Minecraft Wiki の取得時、プレー HTML はスタイルノイズだらけ、
プレー wikitext は汎用パーサーが処理できないテンプレート構文があります。

だったら自分でツールを作ろう。GitHub で検索しましたが、専念ツールは存在しませんでした。
@minecraft-wiki-MCP を見つけ、もっと良いパースが必要だと気づき（すでにリライト済み）、
需要があると気づいて、急いで作りました。

開発中は何度も壁にぶつかり、より良い方法を模索し、
現在の Pandoc プリプロセス + `action=parse` 統一架构に辿り着きました。

## 問題と解決

Minecraft Wiki 処理には二大类の難題があります：

### Markdown への変換について

**1. テンプレート取得が遅い**
Wiki ページのテンプレート参照を展開するには多数のリクエストが必要で、時間が膨大にかかります。

**2. テンプレートが展開できない**
`{{Crafting}}`、`{{Trade}}` などのテンプレートは Lua モジュールとデータベースに依存しており、純パーサーでは描画結果を取得できません。

**3. クリーニングが不十分**
描画後の HTML には無用な class、style、data 属性や余分なタグが含まれています。

**4. Wikitext 構文が曖昧**
Bold/Italic タグのネスト、`{{end-bold}}` などの MediaWiki 固有構文は、汎用パーサーが誤判断しやすいです。

### AI 助手での使用について

**5. HTML がコンテキストを占有し、セマンティクスを乱す**
プレー HTML には無関係なタグや追加情報がたくさんあり、トークンを浪費し LLM の理解に影響します。

**6. Wikitext テンプレートの情報が省略される**
Wikitext のテンプレートはただのプレースホルダーで、原文にはテンプレート展開後の実際の 내용이含まれておらず、AI は構造化データをここから學べません。

mdifier の解決策：
- `action=parse` 統一で全テンプレートを展開
- Pandoc プリプロセス：wikitext → Markdown、`{=mediawiki}` ブロックは单独展開
- HTML の冗長属性をクリーニングし、セマンティック構造を保持
- テンプレートの展開結果をキャッシュして API 呼び出しを削減

> **性能参照（2026-12-27）**：Windows 11 / Python 3.13.14 / Pandoc 3.10 で中国語 5 ページを測定。完全な 1 HTTP リクエストの平均時間が **250ms**（サーバー処理を含み、純粋な RTT ではない）という共通仮定で、HTTP 計測付き 4 ラウンドのデータから算出した中央値相当の見積もりは次のとおりです：
>
> | シナリオ | 推定時間 |
> | --- | ---: |
> | 直列（バッチ内共有キャッシュ） | 53.8s |
> | ページ取得並列4（バッチ内共有キャッシュ） | 52.2s |
> | 永続キャッシュ（冷起動） | 51.4s |
> | 永続キャッシュ（ディスク温キャッシュ） | 1.9s |
> | 永続キャッシュ（同一プロセス内メモリ温） | 1.8s |
>
> 250ms は参照モデルの仮定値で、実測の通信遅延ではありません。モデルは実測した非ネットワーク時間と有効 HTTP 並列度を保持します。4 ラウンドの埋め込み実測では完全な HTTP リクエストの平均時間は冷起動で約 468–477ms、温キャッシュのページ GET で約 845–853ms でした。冷起動壁時計の約 99% で HTTP リクエストが進行中でした。`--assumed-latency-ms` で別の仮定により再計算できます。方法・範囲・除外した不完全なネットワーク実行・データは[性能実測](docs/benchmarks.md)を参照してください。単一マシン・単一時点の参照であり、性能保証ではありません。

## インストール

**Python >= 3.11** と、別途インストールした Pandoc 実行ファイルが必要です（`pypandoc` は同梱しません）。Windows では例えば `winget install --id JohnMacFarlane.Pandoc`、または `pip install pypandoc_binary` を利用できます。

```bash
# PyPI からインストール（推奨）
pip install minecraft-wiki-mdifier

# ローカル開発用
pip install -e .
```

確認：

```bash
mdifier --version
# または: python -m minecraft_wiki_mdifier.cli --version
```

## クイックスタート

```bash
# ページを変換（中国語 wiki デフォルト）
mdifier convert "Iron Ingot" --lang en

# ファイルに保存
mdifier convert "Iron Ingot" --lang en -o iron.md

# 中国語 wiki
mdifier convert "铁锭" --lang zh -o iron.md

# URL から言語を自動検出
mdifier convert "https://minecraft.wiki/wiki/Iron_Ingot"
mdifier convert "https://ja.minecraft.wiki/wiki/鉄インゴット"

# 検索
mdifier search "diamond" --lang en
mdifier search "ダイヤモンド" --lang ja

# バッチ変換
mdifier batch -t Diamond -t Iron_Ingot --lang en -o ./out
mdifier batch -i pages.txt -o ./out --workers 8
mdifier batch -t Diamond --no-markers  # テンプレートマーカー無効化

# 言語バリアント（中国語繁体字/簡体字）
mdifier convert "铁锭" --variant zh-tw    # 繁体字
mdifier convert "铁锭" --variant zh-cn    # 簡体字（デフォルト）

# 永続化設定
mdifier config list              # 全設定キーを表示
mdifier config set variant zh-tw  # デフォルトバリアントを設定
mdifier config path            # 設定ファイルのパスを表示

# キャッシュ管理
mdifier cache info
mdifier cache clear -y   # キャッシュをクリア
mdifier cache prune       # 期限切れエントリを削除
```

## 出力の約束（AI・ユーザー向け）

出力には意図的な規則があります。詳細と例は[変換結果の約束](docs/output-conventions.md)（中国語）を参照してください。主な規則：

- **テンプレート囲み** `:::name … :::` は構造の境界でページ原文ではありません。`unresolved` は展開失敗を報告し、コード例の `{{...}}` は原文として保持されます。
- **リンク**: 同一サイトの通常リンクは相対的な Wiki タイトルです（ローカルファイルではなく、対象サイトの `/w/<タイトル>` として解決）。外部リンクと画像 URL は絶対 URL です。
- **テーブル脚注**: `[^table-ref-…]` の引用と `[^table-img-…]` の画像参照は、それぞれの表の直後に定義されます。ページ全体の脚注は `[^1]` などのままです。
- **テーブル画像**: 既定ではアイコンを表後の脚注参照に変換します。`keep_table_images=true`（または `--keep-table-images`）でセル内に保持できます。
- **意図的な削除**: `Navbox`、目次、編集ボタン、カテゴリフッター、デバッグ情報は削除されます。`zh-tw`/`zh-hk` は公式 HTML variant 経路を使い、テンプレートマーカー/`templates` はありません。過去 revision も現在のテンプレートで展開されます。

## ユースケース

**MCP / Skills / Agent 構築**
AI 助手に Minecraft Wiki データを提供し、ゲームの質問に答えられる Agent を構築します。

```python
from minecraft_wiki_mdifier import convert_many

pages = ["Diamond", "Iron Ingot", "Gold Ingot", "Emerald", "Lapis Lazuli"]
result = convert_many(pages)
# クリーンな Markdown 出力、直接コンテキスト注入に使用可能
```

**RAG ナレッジベース**
Wiki コンテンツをベクトル化し、ローカルナレッジベースを構築：

```python
result = convert_detailed("Iron Ingot")
print(result.markdown)  # クリーンなテキスト、チャンク化和ベクトル化に直接使用可能
```

**MOD 開発データクエリ**
村人の交易やモブのドロップなどの構造化データを取得：

```python
from minecraft_wiki_mdifier import convert_detailed

result = convert_detailed("Armorer")
for entry in result.templates.values():
    print(entry.get("template_name"), entry.get("text", "")[:120])  # 内部展開エントリ
```

## CLI リファレンス

### convert

```bash
mdifier convert "TITLE_OR_URL" [-o OUTPUT] [--lang {zh|en|ja}] [--detail] [--keep-table-images]
```

| オプション | 説明 |
|-----------|------|
| `-o, --output` | 出力ファイルパス |
| `-l, --lang` | 言語（None → 設定ファイルデフォルト） |
| `--detail` | 完全な JSON 出力（title, markdown, source, templates） |
| `--variant` | 言語バリアント（例: zh-cn、zh-tw、zh-hk） |
| `--keep-table-images / --no-keep-table-images` | テーブルセル内の画像を保持（None → 設定、デフォルトは表後脚注へ変換） |

### search

```bash
mdifier search "QUERY" [-l {zh|en|ja}] [-n NUM]
```

| オプション | 説明 |
|-----------|------|
| `-l, --lang` | 言語（None → 設定ファイルデフォルト） |
| `-n NUM` | 結果数（デフォルト 10） |

### batch

```bash
mdifier batch [-t TITLE] [-i FILE] [--from-search QUERY] [-o DIR] [--workers N] [--no-progress] [--marker-format FORMAT] [--keep-table-images]
```

| オプション | 説明 |
|-----------|------|
| `-t, --title` | ページタイトル（複数可） |
| `-i, --input-file` | タイトルリストファイル（1 行 1 タイトル、`#` はコメント） |
| `--from-search` | 検索からタイトルを取得 |
| `--search-limit` | `--from-search` の最大結果数 |
| `-l, --lang` | デフォルト言語（None → 設定ファイルデフォルト） |
| `--variant` | 言語バリアント（None → 設定ファイルデフォルト） |
| `-o, --output-dir` | 出力ディレクトリ（None → 設定ファイルデフォルト；None → stdout） |
| `--workers` | 並発ページフェッチ数（None → 設定ファイルデフォルト） |
| `--no-progress` | 進捗バーを無効化（`tqdm` は実行時依存に含まれます） |
| `--marker-format` | カスタムブロックマーカー。`open||close` を推奨（`{name}` = テンプレート名、単純な `open/close` も可） |
| `--no-markers` | テンプレートマーカー（`:::name`）を無効化 |
| `--keep-table-images / --no-keep-table-images` | テーブルセル内の画像を保持（None → 設定、デフォルトは表後脚注へ変換） |

### cache

```bash
mdifier cache info|clear|prune
```

- `info` — 統計（パス、サイズ、エントリ数、期限切れ数、タイムスタンプ）
- `clear` — キャッシュ全体をクリア（`-y` で確認をスキップ）
- `prune` — 期限切れエントリのみ削除

### config

```bash
mdifier config list              # 全設定キーとソースを表示
mdifier config get <key>     # 設定値を取得
mdifier config set <key> <value> # 設定値を設定（自動型推論）
mdifier config path          # 設定ファイルのパスを表示
mdifier config edit           # デフォルトエディタで設定ファイルを開く
```

- **設定ファイル**: `~/.config/mdifier/config.toml`（XDG 標準）
- **サポートキー**: `lang`, `variant`, `workers`, `output_dir`, `marker_format`, `no_markers`, `keep_table_images`
- **自動型推論**: `"4"` → int、`"true"` → bool、他 → string
- **優先度**: `デフォルト < 設定ファイル < 環境変数 MDIFFER_* < CLI 引数`
- **テーブル画像**: `keep_table_images` のデフォルトは `false`。テーブル内のアイコン/画像は alt と絶対 URL を含む表後脚注参照になります。セル内に保持する場合は `mdifier config set keep_table_images true` または `--keep-table-images` を指定します。

## Python API

```python
from minecraft_wiki_mdifier import convert, convert_detailed, convert_many, search

# 简单変換
md = convert("Iron Ingot")

# 言語バリアントを指定
md = convert("Iron Ingot", variant="zh-tw")  # 中国語繁体字

# 詳細モード
result = convert_detailed("Iron Ingot")
print(result.title)  # ページタイトル
print(result.source)  # "api" または "html"
print(result.templates)  # テンプレートデータ dict

# バッチ変換
result = convert_many(["Diamond", "Iron Ingot", "Enchantment Table"], max_workers=4)
for r in result.results:
    print(f"=== {r.title} ===")
if result.failed:
    print(f"失敗: {result.failed}")
if result.unresolved:
    print(f"未展開テンプレート: {result.unresolved}")

# 検索
results = search("diamond", lang="en")
for r in results[:5]:
    print(f"{r['title']}: {r['description']}")
```

### URL 自動検出

| 入力 | 検出結果 |
|------|----------|
| `https://minecraft.wiki/wiki/Iron_Ingot` | en |
| `https://zh.minecraft.wiki/wiki/铁锭` | zh |
| `https://ja.minecraft.wiki/wiki/鉄インゴット` | ja |
| プレーンタイトル | `lang` パラメータを使用（デフォルト zh） |

### 言語横断バッチ

```python
items = [
    "Diamond",  # en
    "https://zh.minecraft.wiki/wiki/钻石",  # zh（URL 検出）
    "Iron Ingot",  # デフォルト lang を使用
]
result = convert_many(items, lang="en")
```

### 過去のリビジョン

```python
from minecraft_wiki_mdifier import compare_revisions, convert_detailed, history

entries = history("Java Edition protocol/Packets", lang="en", limit=20)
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

`history()` は `HistoryResult(title, pageid, revisions)` を返し、各 `RevisionInfo` に `revid`、`parentid`、`timestamp`、`user`、`comment`、`size`、`tags` が入ります。`convert(..., oldid=...)` と `?oldid=` URL は指定 revision を取得し、実際の `revid` を返します。中国語の非デフォルト variant でも歴史 HTML に対応します。過去ページは現在のテンプレートで展開されるため、当時の完全なレンダリングは保証されません。

## 上級用法

### カスタムテンプレートマーカー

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

### バッチキャンセル

```python
import threading
from minecraft_wiki_mdifier.converter import MarkdownConverter

c = MarkdownConverter(lang="en")
threading.Timer(0.5, c.cancel).start()  # 0.5 秒後にキャンセル

convert_many(
    ["Diamond", "Iron Ingot", "Enchantment Table"], converter_factory=lambda l, v, cache: c
)

print(c.is_cancelled())  # True
print(c.unresolved_templates)  # frozenset({'HistoryTable', ...})
```

### 呼び出し間共有キャッシュ

```python
shared = {}
convert("Diamond", template_cache=shared)
convert("Iron Ingot", template_cache=shared)  # 前の呼び出しのテンプレート展開を再利用
```

`template_cache` は呼び出し間でテンプレート結果を再利用するためのメモリ内辞書です。渡した場合は永続キャッシュを書き込まず、既存のディスクキャッシュも上書きしません。渡さない場合はプロセス間のディスクキャッシュ（`~/.cache/mdifier/`）を使用します。エントリはサイト言語・variant・ページ名・テンプレート呼び出しで分離されます。

### カラーコード

```python
from minecraft_wiki_mdifier.formatters import MinecraftColorFormatter

f = MinecraftColorFormatter()
# Minecraft minetip 由来と確認できているフィールド専用
runs = f.parse_formatted("&e黄色&rリセット")
assert f.render_formatted(runs) == "[yellow]黄色[reset]リセット"
# 通常テキストは推測しない（R&D、AT&T、URL などはそのまま）
assert f.clean("R&D") == "R&D"
```

## テンプレート処理

テンプレートは `:::{name}` マーカーでラップされ、内容タイプが描画方法を決定：

| テンプレート | 出力 |
|------------|------|
| `Infobox` | 2列 Markdown テーブル |
| `Crafting` | 3列: 材料 / レシピ / 説明 |
| `LootChest` | 6列: アイテム / ソース / 量 / 確率など |
| `mcui`（作業台/炉/織機/鍛造台） | 3x3 グリッドテキスト + アイテム説明 |
| `Hatnote`, `Quote` | markdownify で変換 |
| 未認識 | 汎用 markdownify 変換 |
| 展開失敗 | フォールバック `[template: k=v]`、`class="error"` でマーク |

全テンプレートは `action=parse` で展開され、キャッシュ再利用される。

## キャッシュ

- **場所**: `~/.cache/mdifier/templates.json`
- **TTL**: 7 日間
- **共有**: プロセス間、実行間
- **並行安全**: load/save/prune/clear/info はキャッシュディレクトリの `templates.json.lock` でプロセス間排他し、`save_cache` の読み込み・マージが競合してもエントリを失わない
- **高速化**: 初回約 6 秒、2 回目約 1 秒（**5.4x**）

Python API：

```python
from minecraft_wiki_mdifier.cache import cache_info, clear_cache

info = cache_info()
if info["size_mb"] > 100:
    clear_cache()
```

## エラーハンドリング

### Python 例外

```python
from minecraft_wiki_mdifier import convert, PageNotFoundError

try:
    md = convert("nonexistent_page")
except PageNotFoundError as e:
    print(f"失敗: {e}")
```

**例外階層**：

```
MdifierError
├── InvalidInputError (ValueError)
├── FetchError (requests.RequestException)
│   ├── NetworkError
│   ├── WikiAPIError
│   └── PageNotFoundError
└── CacheError (OSError)
```

### CLI 終了コード

| コード | 名前 | 意味 |
|------|------|------|
| 0 | Success | 正常終了 |
| 64 | `EX_USAGE` | コマンドエラー |
| 65 | `EX_DATAERR` | データエラー（ページなし、バッチ一部失敗） |
| 70 | `EX_SOFTWARE` | ソフトウェアエラー |
| 74 | `EX_IOERR` | I/O エラー |
| 75 | `EX_TEMPFAIL` | ネットワーク一時エラー |
| 77 | `EX_NOPERM` | 権限エラー |
| 78 | `EXIT_CONFIG` | 設定エラー |

## 多言語対応

組み込みの `zh`（zh.minecraft.wiki）、`en`（minecraft.wiki）、`ja`（ja.minecraft.wiki）。
中文 wiki のデフォルトバリアントは `zh-cn`，`--variant` または `config set variant` で `zh-tw` / `zh-hk` に切り替え可能。
`zh-tw` / `zh-hk` など中国語の非デフォルト variant は、MediaWiki が variant に従ってレンダリングした公式 HTML を Markdown に整形します。本文・見出し・テンプレートが同じ地域 variant に揃い、リンク先は Wiki の正規の簡体字タイトルを保持します。この経路ではテンプレートマーカーを出力せず、`--detail` の `source` は `html`、`templates` は空です。

**注意**: ja wiki のコンテンツには中国語の注釈が含まれる場合がある。プログラムは日本語ページをそのまま変換し、英語には翻訳しない。

## プロジェクト構造

```
src/minecraft_wiki_mdifier/
├── __init__.py           # 公開 API エクスポート
├── lib.py                # convert / convert_many / search
├── cli.py                # CLI エントリ（click）
├── wiki.py               # MediaWiki API 取得 + HTML フォールバック
├── pandoc_trimmer.py     # コア: Pandoc プリプロセス + テンプレート描画
├── template_expander.py  # テンプレート展開（action=parse 統一）
├── formatters.py         # Minecraft カラーコードフォーマッタ
├── converter.py          # Markdown 生成
├── cache.py              # テンプレートキャッシュ永続化
├── config.py             # 永続化設定ファイル管理
├── exceptions.py         # 例外階層
├── _session.py           # HTTP Session ファクトリ
└── _validators.py        # 言語バリデータ
```

**データフロー**：

1. `WikiFetcher` → MediaWiki API が wikitext を取得
2. `pypandoc(commonmark_x+raw_attribute)` → wikitext を Markdown にプリプロセス
3. 出力walking、'{=mediawiki}' ブロックとインラインテンプレートを識別
4. `TemplateExpander.expand()` → 全テンプレート統一 `action=parse`
5. `pandoc_trimmer` renderer ディスパッチ → 專門 renderer > 汎用 markdownify
6. `MarkdownConverter` → 最終 Markdown を出力

## 貢献

あらゆる形態の貢献を歓迎します：

- 🐛 バグを発見しましたか？[Issue を開く](https://github.com/stone-brick/minecraft-wiki-MDifier/issues)
- 💡 アイデアはありますか？[Discussion](https://github.com/stone-brick/minecraft-wiki-MDifier/discussions) で話す
- 📖 ドキュメントを改善できますか？PR を送ってください

### 開発環境

```bash
git clone https://github.com/stone-brick/minecraft-wiki-MDifier
cd minecraft-wiki-MDifier
pip install -e ".[dev]"
pytest
```

開発手順・アーキテクチャ・MediaWiki API リファレンスは[ドキュメント一覧](./docs/README.md)（中国語）をご覧ください。

## ライセンス

MIT

# 开发指南

本页面向需要修改代码或排查转换行为的贡献者。安装、CLI 和 Python API 用法见 [README.md](../README.md)，内部实现见[架构说明](architecture.md)。

## 环境

项目要求 Python >= 3.11。

```bash
pip install -e ".[dev]"

# 安装后验证
mdifier --version
# 找不到命令时：
python -m minecraft_wiki_mdifier.cli --version
```

运行时依赖包含 tqdm（批量进度条）；开发依赖包括 pytest、ruff 和 pre-commit。

## 代码检查

```bash
# 检查
ruff check .
ruff format --check .

# 应用格式化
ruff format .
```

CI 使用 `ruff check .` 和 `ruff format --check .`，不会自动修改文件。

## 测试

```bash
# 全部测试
pytest tests/ -q

# 单文件测试
pytest tests/test_template_expander.py -v

# 覆盖率（需另装 pytest-cov）
pytest tests/ -v --cov=src/minecraft_wiki_mdifier
```

## pre-commit

```bash
pre-commit install           # 安装 Git 钩子
pre-commit run --all-files   # 手动运行全部钩子
```

当前钩子由 `.pre-commit-config.yaml` 配置：ruff 自动修复与 ruff-format。

## 样本数据

`wikitext-samples/` 保存各页面的 wikitext 文本样本，可减少探索和手工复现时的重复网络请求。获取新样本需要联网：

```bash
python wikitext-samples/fetch_sample.py 铁锭          # 中文，默认
python wikitext-samples/fetch_sample.py Apple -l en   # 英文
```

输出为 `wikitext-samples/<lang>_<title>.txt`。脚本使用 `WikiFetcher.fetch_via_api` 获取源码，不经过 Markdown 转换。

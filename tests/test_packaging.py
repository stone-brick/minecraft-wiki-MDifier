"""打包元数据回归：CLI 默认使用的进度条必须随普通安装提供。"""

import tomllib
from pathlib import Path


def test_tqdm_is_runtime_dependency_not_dev_only():
    project = tomllib.loads(
        (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    runtime_names = [req.split(">", 1)[0] for req in project["dependencies"]]
    dev_names = [req.split(">", 1)[0] for req in project["optional-dependencies"]["dev"]]
    assert "tqdm" in runtime_names
    assert "tqdm" not in dev_names

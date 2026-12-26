# 文档索引

用户文档与维护资料分开存放，避免安装、CLI 和 API 用法在多处重复。

| 文档 | 面向 | 内容 |
| --- | --- | --- |
| [README.md](../README.md) | 用户、集成方 | 安装、CLI、Python API、配置、缓存及错误处理；另有[英文版](../README-en.md)、[日文版](../README-ja.md) |
| [转换结果约定](output-conventions.md) | 用户、AI 助手、集成方 | 模板围栏、链接、表后引用/脚注、表格图片、删除策略、缓存新鲜度与历史 oldid 语义，含示例 |
| [性能实测](benchmarks.md) | 用户、集成方 | 当前源码的真实页面冷/热缓存与并发测量口径、结果、异常样本和限制；原始数据见 [JSON](benchmark-results-2026-12-27.json) |
| [AGENTS.md](../AGENTS.md) | 编码代理 | 仓库入口、常用命令、修改约束 |
| [开发指南](development.md) | 贡献者 | 开发环境、代码检查、测试、样本获取 |
| [架构说明](architecture.md) | 维护者 | 转换链路、模块职责、缓存、批量并发、异常层级 |
| [MediaWiki API 参考](mediawiki-api.md) | 维护者 | API 文档入口、项目实际调用的 action、语言变体 |
| [CHANGELOG.md](../CHANGELOG.md) | 用户、贡献者 | 版本变更记录 |

维护资料详细说明当前实现，用户可见行为以各语言 README 为准。修改代码时同步更新对应文档。

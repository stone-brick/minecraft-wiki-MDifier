"""
Minecraft Wiki MDifier

将Minecraft Wiki页面转换为AI助手易读的Markdown格式。
"""

__version__ = "0.3.0"

from minecraft_wiki_mdifier.exceptions import (
    CacheError,
    ConfigError,
    FetchError,
    InvalidInputError,
    MdifierError,
    NetworkError,
    PageNotFoundError,
    WikiAPIError,
)
from minecraft_wiki_mdifier.lib import (
    BatchConvertResult,
    CompareResult,
    ConvertResult,
    HistoryResult,
    RevisionInfo,
    compare_revisions,
    convert,
    convert_detailed,
    convert_many,
    history,
    search,
)

__all__ = [
    "BatchConvertResult",
    "CompareResult",
    "CacheError",
    "ConfigError",
    "ConvertResult",
    "FetchError",
    "InvalidInputError",
    "HistoryResult",
    "MdifierError",
    "NetworkError",
    "PageNotFoundError",
    "RevisionInfo",
    "WikiAPIError",
    "compare_revisions",
    "convert",
    "convert_detailed",
    "convert_many",
    "history",
    "search",
    "__version__",
]

"""
Minecraft Wiki MDifier

将Minecraft Wiki页面转换为AI助手易读的Markdown格式。
"""

__version__ = "0.1.3"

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
    ConvertResult,
    convert,
    convert_detailed,
    convert_many,
    search,
)

__all__ = [
    "BatchConvertResult",
    "CacheError",
    "ConfigError",
    "ConvertResult",
    "FetchError",
    "InvalidInputError",
    "MdifierError",
    "NetworkError",
    "PageNotFoundError",
    "WikiAPIError",
    "convert",
    "convert_detailed",
    "convert_many",
    "search",
    "__version__",
]

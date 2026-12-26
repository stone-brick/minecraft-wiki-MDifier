"""wikitext 模板渲染期间的线程安全上下文与标记包装。"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar

_WRAP_CONFIG: ContextVar[tuple[str, str]] = ContextVar(
    "mdifier_wrap_config", default=(":::{name}\n", "\n:::\n")
)
_INLINE_MODE: ContextVar[bool] = ContextVar("mdifier_inline_mode", default=False)
_UNRESOLVED_RECORDER: ContextVar[Callable[[str], None] | None] = ContextVar(
    "mdifier_unresolved_recorder", default=None
)


def notify_unresolved(template_content: str) -> None:
    """把未展开/渲染失败的模板名报告给当前转换器。"""
    recorder = _UNRESOLVED_RECORDER.get()
    if recorder is None:
        return
    name_part = template_content.lstrip("{").rstrip("}").split("|", 1)[0].strip()
    if ":" in name_part:
        name_part = name_part.split(":", 1)[1].strip()
    if name_part:
        recorder(name_part)


def wrap_template(class_name: str | None, body: str) -> str:
    """用当前转换器配置的模板标记包裹内容（class_name 为 None 时直接返回）。"""
    if not class_name or _INLINE_MODE.get():
        return body
    if not body.strip():
        return ""
    marker_open, marker_close = _WRAP_CONFIG.get()
    if not marker_open and not marker_close:
        return body
    name = str(class_name)
    return f"{marker_open.replace('{name}', name)}{body}{marker_close.replace('{name}', name)}"

"""
颜色/格式化规范

将 Minecraft minetip 已知格式字段中的颜色代码拆成结构化文本运行，
再按需渲染为语义标签。普通文本不进行颜色码猜测。
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class FormattedRun:
    """一段具有相同前置格式标签的文本；tags 按原始出现顺序保存。"""

    text: str
    tags: tuple[str, ...] = ()


class MinecraftColorFormatter:
    """Minecraft & 格式代码 → 结构化 TextRun / 语义标签。"""

    COLORS = {
        "0": "black",
        "1": "dark_blue",
        "2": "dark_green",
        "3": "dark_aqua",
        "4": "dark_red",
        "5": "dark_purple",
        "6": "gold",
        "7": "gray",
        "8": "dark_gray",
        "9": "blue",
        "a": "green",
        "b": "aqua",
        "c": "red",
        "d": "light_purple",
        "e": "yellow",
        "f": "white",
        "g": "minecoin_gold",
        "h": "material_quartz",
        "i": "material_iron",
        "p": "material_gold",
        "q": "material_diamond",
        "s": "material_redstone",
        "t": "material_lapis",
        "u": "material_amethyst",
        "v": "material_copper",
        "x": "material_netherite",
        "y": "material_emerald",
        "z": "material_resin",
    }
    FORMATS = {
        "k": "obfuscated",
        "l": "bold",
        "m": "strikethrough",
        "n": "underlined",
        "o": "italic",
        "r": "reset",
    }

    def parse_formatted(self, text: str) -> list[FormattedRun]:
        """解析**可信的** Minecraft minetip 字段为带标签的文本运行。

        仅用于 Wiki 明确生成为 minetip/格式化字段的属性值（如
        ``data-minetip-title`` 或 mcui 的 ``title``）。普通标题不要调用此方法；
        本协议没有通用转义，无法区分文本中的 ``R&D`` 与 ``R`` + 颜色码 ``&D``。
        """
        if not text:
            return []

        runs: list[FormattedRun] = []
        tags: list[str] = []
        buffer: list[str] = []

        def flush() -> None:
            if buffer or tags:
                runs.append(FormattedRun("".join(buffer), tuple(tags)))
                buffer.clear()
                tags.clear()

        index = 0
        while index < len(text):
            if text.startswith("&/", index):
                flush()
                runs.append(FormattedRun("\n"))
                index += 2
                continue
            if text.startswith("//", index):
                flush()
                while index < len(text) and text[index] == "/":
                    index += 1
                runs.append(FormattedRun(" "))
                continue
            if text[index] == "&" and index + 1 < len(text):
                code = text[index + 1].lower()
                tag = self.COLORS.get(code) or self.FORMATS.get(code)
                if tag:
                    # 连续格式码叠加到下一段文本，不产生空的无标签运行。
                    if buffer:
                        flush()
                    tags.append(tag)
                    index += 2
                    continue
            buffer.append(text[index])
            index += 1
        flush()
        return runs

    @staticmethod
    def render_formatted(runs: list[FormattedRun]) -> str:
        """将结构化运行渲染为 ``[tag]text`` 形式。"""
        return "".join("".join(f"[{tag}]" for tag in run.tags) + run.text for run in runs)

    def format_trusted_title(self, text: str) -> str:
        """仅取可信 minetip 文本的标题行并渲染样式标签。"""
        title_runs: list[FormattedRun] = []
        for run in self.parse_formatted(text):
            if "\n" in run.text:
                head = run.text.split("\n", 1)[0]
                if head:
                    title_runs.append(FormattedRun(head, run.tags))
                break
            title_runs.append(run)
        return self.render_formatted(title_runs).strip()

    def clean(self, text: str) -> str:
        """规范化普通文本空白；不解释 ``&`` 编码和斜杠约定。

        旧版本会猜测颜色码并合并斜杠，容易误改 ``R&D``、``AT&T`` 与 URL。
        需要保留 Minecraft 样式时，仅在可信来源字段上调用
        :meth:`parse_formatted` / :meth:`render_formatted`。
        """
        if not text:
            return text
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r" *\n *", "\n", text).strip()
        return text

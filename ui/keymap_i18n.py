"""键名本地化（P20）。

放在独立模块里：ui.keymap 被 ui.theme 间接引用，直接 import theme 会成环。
"""
from __future__ import annotations

from core.i18n import tr


def key_label(name: str) -> str:
    """空格/回车的本地化显示名；缺词条时退回英文。"""
    if name == "space":
        return tr("key.space") or "Space"
    if name == "return":
        return tr("key.return") or "Enter"
    return name

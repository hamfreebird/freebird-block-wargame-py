#!/usr/bin/env python3
"""只读导出 v3（及更早）回放为文本时间线（v3.6 WP-2）。

v3.6 起回放格式 v4 生效，v3 及更早回放**不可播放**（加载会报明确错误）。
本工具不播放、不改写文件，只把旧回放的元信息与命令按回合打印成文本，
便于信息留存或人工对照。需要真正观看旧回放请使用 v3.5.11。

用法：
    python tools/replay_v3_dump.py old.bwrep
"""
from __future__ import annotations

import json
import os
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def dump(path: str) -> int:
    if not os.path.isfile(path):
        print(f"文件不存在：{path}")
        return 1
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"无法读取回放：{exc}")
        return 1
    if not isinstance(data, dict):
        print("回放格式错误：顶层应为对象")
        return 1
    version = data.get("version")
    print(f"回放：{os.path.basename(path)}")
    print(f"  格式版本：v{version}（v3.6 已停用，仅只读导出）")
    print(f"  想定：{data.get('scenario', '')}  种子：{data.get('seed', '')}"
          f"  阵营：{data.get('player_side', '')}")
    if data.get("note"):
        print(f"  备注：{data.get('note')}")
    cmds = data.get("commands") or []
    if not isinstance(cmds, list):
        print("  commands 字段不是数组，无法导出命令。")
        return 0
    by_turn: dict[int, list[dict]] = {}
    bad_turns = 0
    for c in cmds:
        if not isinstance(c, dict):
            bad_turns += 1
            continue
        try:
            turn = int(c.get("turn", 0) or 0)
        except (TypeError, ValueError):
            turn = 0
            bad_turns += 1
        by_turn.setdefault(turn, []).append(c)
    print(f"  命令总数：{len(cmds)}" + (f"（{bad_turns} 条格式异常）" if bad_turns else ""))
    for turn in sorted(by_turn):
        print(f"  -- 第 {turn} 回合 --")
        for c in by_turn[turn]:
            args = c.get("args") or {}
            if isinstance(args, dict):
                bits = " ".join(f"{k}={v}" for k, v in args.items())
            else:
                bits = f"<args 格式异常：{type(args).__name__}>"
            print(f"    {c.get('kind', '?')} {bits}".rstrip())
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    return dump(sys.argv[1])


if __name__ == "__main__":
    raise SystemExit(main())

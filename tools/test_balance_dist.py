#!/usr/bin/env python3
"""多种子胜率分布闸门（第十一轮 B5）。

**为什么需要**：前十轮所有对局回归都用 seed=1234 单局。第十一轮跑
4 图 × 20 种子后发现 3 张图接近固定胜负（strait/shield 红 20/20、
steppe 蓝 19/20），单种子完全看不到。本工具把"多种子分布"变成可复现
的自检：任一图在 N 个种子下胜率 >= 阈值就报 warning（默认 85%）。

v3.6 WP-7：加 ``--gate`` 后任一图胜率 ≥ 阈值返回非零（CI 硬门禁）；
不加 ``--gate`` 仍只报 warning。``--write-baseline`` 写入基线摘要。

用法：
    python tools/test_balance_dist.py                         # 默认 8 种子，仅提示
    python tools/test_balance_dist.py --seeds 20 --turns 20 --gate
    python tools/test_balance_dist.py --seeds 20 --write-baseline tools/balance_baseline.json
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

# Windows CI stdout 默认 cp1252，中文会炸
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("BLOCKWARGAME_USER_DIR", tempfile.mkdtemp())

from core import loader as L, paths as P  # noqa: E402
from core.engine import GameState  # noqa: E402
from core.enums import Side  # noqa: E402
from core.ai import AIPlanner  # noqa: E402

MAPS = ("steppe_thunder", "strait_confrontation",
        "strait_shield", "training_ground")


def one(mapname: str, seed: int, turns: int):
    sc = L.load_scenario(os.path.join(P.maps_dir(), f"{mapname}.json"),
                         P.armory_path())
    st = GameState(sc, Side.BLUE, seed=seed)
    actions: dict[str, int] = {}

    def play(side):
        pl = AIPlanner(st, side)
        guard = 0
        while pl.pending() and guard < 800 and not st.over:
            guard += 1
            act = pl.step(st)
            if act is None:
                break
            actions[act.kind] = actions.get(act.kind, 0) + 1
            st.apply_ai_action(act)

    for _ in range(turns):
        if st.over:
            break
        st.phase = "player"
        play(Side.BLUE)
        st.resolve_missiles()
        st.refresh_detection()
        st.phase = "ai"
        play(Side.RED)
        st.resolve_missiles()
        st.refresh_detection()
        st._advance_turn()
    return st.vp[Side.BLUE], st.vp[Side.RED], actions


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--threshold", type=float, default=0.85)
    ap.add_argument("--turns", type=int, default=20)
    ap.add_argument("--gate", action="store_true",
                    help="硬门禁：任一图胜率 ≥ 阈值时返回非零")
    ap.add_argument("--write-baseline", default="",
                    help="把本次统计摘要写入基线 JSON 文件")
    args = ap.parse_args()

    warnings: list[str] = []
    summary: dict[str, dict] = {}
    t0 = time.perf_counter()
    for m in MAPS:
        wins = {"B": 0, "R": 0, "D": 0}
        fire = 0
        for seed in range(1, args.seeds + 1):
            b, r, acts = one(m, seed, args.turns)
            wins["B" if b > r else ("R" if r > b else "D")] += 1
            fire += acts.get("fire", 0)
        top, count = max(wins.items(), key=lambda x: x[1])
        rate = count / args.seeds
        flag = ""
        if rate >= args.threshold:
            flag = "  ← 偏斜"
            warnings.append(f"{m}：{top} 方 {count}/{args.seeds} 胜（{rate:.0%}）")
        print(f"{m:22} 蓝{wins['B']:2} 红{wins['R']:2} 平{wins['D']:2}"
              f"  fire={fire:4}{flag}")
        summary[m] = {
            "seeds": args.seeds, "turns": args.turns,
            "blue": wins["B"], "red": wins["R"], "draw": wins["D"],
            "fire": fire, "top_side": top, "top_rate": round(rate, 3),
        }

    print(f"\n{len(warnings)} 张图达到 {args.threshold:.0%} 胜率阈值"
          f"（耗时 {time.perf_counter() - t0:.0f}s）")
    for w in warnings:
        print("  [提示]", w)
    if args.write_baseline:
        import json
        payload = {
            "version": 1,
            "threshold": args.threshold,
            "seeds": args.seeds,
            "turns": args.turns,
            "maps": summary,
        }
        with open(args.write_baseline, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
        print(f"基线已写入 {args.write_baseline}")
    if args.gate and warnings:
        print("✗ --gate 失败：存在达到阈值的偏斜地图")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

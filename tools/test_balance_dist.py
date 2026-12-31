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
from core.enums import Side  # noqa: E402
from core.sim import run_match  # noqa: E402

MAPS = ("steppe_thunder", "strait_confrontation",
        "strait_shield", "training_ground")


def one(mapname: str, seed: int, turns: int):
    """跑一局并返回 (蓝VP, 红VP, 动作计数, 实际推进回合数)。"""
    sc = L.load_scenario(os.path.join(P.maps_dir(), f"{mapname}.json"),
                         P.armory_path())
    actions: dict[str, int] = {}
    st = run_match(sc, seed=seed, turns=turns, player_side=Side.BLUE,
                   actions=actions)
    played = int(getattr(st, "sim_turns", turns))
    return st.vp[Side.BLUE], st.vp[Side.RED], actions, played


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--threshold", type=float, default=0.85)
    ap.add_argument("--turns", type=int, default=20)
    ap.add_argument("--gate", action="store_true",
                    help="硬门禁：任一图胜率 ≥ 阈值时返回非零")
    ap.add_argument("--write-baseline", default="",
                    help="把本次统计摘要写入基线 JSON 文件")
    ap.add_argument("--baseline", default="",
                    help="与已有基线 JSON 对比；某图最高胜率上升超阈值则失败（v3.6.1 M9）")
    ap.add_argument("--drift-threshold", type=float, default=0.15,
                    help="与 --baseline 对比时允许的最高胜率上升幅度（默认 0.15）")
    args = ap.parse_args()

    warnings: list[str] = []
    drift_bad: list[str] = []
    summary: dict[str, dict] = {}
    t0 = time.perf_counter()
    for m in MAPS:
        wins = {"B": 0, "R": 0, "D": 0}
        fire = 0
        played = 0
        for seed in range(1, args.seeds + 1):
            b, r, acts, pl = one(m, seed, args.turns)
            wins["B" if b > r else ("R" if r > b else "D")] += 1
            fire += acts.get("fire", 0)
            played = max(played, pl)
        # v3.6.1 M9：偏斜只看蓝/红胜率，平局单列不当作“偏斜方”
        if wins["B"] >= wins["R"]:
            top, count = "B", wins["B"]
        else:
            top, count = "R", wins["R"]
        rate = count / args.seeds if args.seeds else 0.0
        flag = ""
        if rate >= args.threshold:
            flag = "  ← 偏斜"
            warnings.append(f"{m}：{top} 方 {count}/{args.seeds} 胜（{rate:.0%}）")
        print(f"{m:22} 蓝{wins['B']:2} 红{wins['R']:2} 平{wins['D']:2}"
              f"  fire={fire:4}  回合{played}{flag}")
        summary[m] = {
            "seeds": args.seeds, "turns_requested": args.turns,
            "turns_played": played,
            "blue": wins["B"], "red": wins["R"], "draw": wins["D"],
            "draw_rate": round(wins["D"] / args.seeds, 3) if args.seeds else 0.0,
            "fire": fire, "top_side": top, "top_rate": round(rate, 3),
        }

    if args.baseline and os.path.isfile(args.baseline):
        import json
        try:
            old = json.load(open(args.baseline, encoding="utf-8"))
            old_maps = old.get("maps", {}) if isinstance(old, dict) else {}
            for m in MAPS:
                om = old_maps.get(m)
                if not isinstance(om, dict):
                    continue
                try:
                    old_rate = float(om.get("top_rate", 0.0) or 0.0)
                except (TypeError, ValueError):
                    continue
                delta = summary[m]["top_rate"] - old_rate
                print(f"  基线对比 {m:20} 胜率 {old_rate:.0%} → "
                      f"{summary[m]['top_rate']:.0%}（{delta:+.0%}）")
                if delta > args.drift_threshold + 1e-9:
                    drift_bad.append(
                        f"{m}：最高胜率较基线上升 {delta:+.0%}"
                        f"（{old_rate:.0%} → {summary[m]['top_rate']:.0%}，"
                        f"阈值 +{args.drift_threshold:.0%}）")
        except (OSError, json.JSONDecodeError) as exc:
            print(f"  [提示] 读取基线失败：{exc}")

    print(f"\n{len(warnings)} 张图达到 {args.threshold:.0%} 胜率阈值"
          f"（耗时 {time.perf_counter() - t0:.0f}s）")
    for w in warnings:
        print("  [提示]", w)
    for w in drift_bad:
        print("  [漂移]", w)
    if args.write_baseline:
        import json
        payload = {
            "version": 2,
            "threshold": args.threshold,
            "seeds": args.seeds,
            "turns": args.turns,
            "maps": summary,
        }
        with open(args.write_baseline, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
        print(f"基线已写入 {args.write_baseline}")
    if args.gate and (warnings or drift_bad):
        print("✗ --gate 失败：存在偏斜或漂移超阈值的地图")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

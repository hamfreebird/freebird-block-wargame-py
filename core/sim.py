"""无界面推演驱动（v3.6.1 M8）。

此前 ``main.py --sim``、``tools/simcheck.py``、``tools/test_balance_dist.py``、
``tools/test_replay.py`` 各自复制了一份“手动设 phase、resolve_missiles、
refresh_detection、_advance_turn”的循环，绕过了 ``end_player_turn`` /
``begin_ai_phase`` / ``finish_ai_turn``——实机相位逻辑一改，推演与平衡
闸门不会跟着变。这里统一成一个入口，按与 UI 相同的相位函数推进：

* 玩家方（无头推演时由 AI 代打）动作 → :meth:`GameState.end_player_turn`
* AI 方 → :meth:`GameState.begin_ai_phase` → :meth:`GameState.ai_step` →
  :meth:`GameState.finish_ai_turn`

同一个种子 + 同一想定，推演结果与实机逐一一致。
"""
from __future__ import annotations

from .ai import AIPlanner
from .engine import GameState
from .enums import Side


def run_ai_phase(state: GameState, guard_limit: int = 4000,
                 actions: dict[str, int] | None = None) -> int:
    """跑完 AI 相位（不结束回合、不推进回合），返回执行的动作数。

    供 :func:`run_match` 与 :func:`core.replay.run_ai_turn` 共用，保证
    无头推演、回放与 UI 的相位动作顺序完全一致。
    """
    state.begin_ai_phase()
    n = 0
    while True:
        info = state.ai_step()
        if info is None:
            break
        n += 1
        if actions is not None:
            kind = str(info.get("kind", "") or "")
            if kind:
                actions[kind] = actions.get(kind, 0) + 1
        if n > guard_limit:      # 防御性上限：AI 不应死循环
            break
    return n


def run_match(scenario, seed: int = 1234, turns: int = 20,
              player_side: Side = Side.BLUE,
              actions: dict[str, int] | None = None) -> GameState:
    """无界面双 AI 推演 ``turns`` 个回合，返回终局/当前 ``GameState``。

    ``actions``（可选）：传入字典则累计双方动作种类计数（与旧驱动一致，
    用于 ``fire`` 等统计）。返回的状态带 ``sim_turns`` 属性表示实际推进回合数。
    """
    st = GameState(scenario, player_side, seed=seed)
    played = 0
    for _ in range(turns):
        if st.over:
            break
        played += 1
        # 玩家方：由 AI 代打（与旧 --sim / 平衡统计一致）
        planner = AIPlanner(st, st.player_side)
        guard = 0
        while planner.pending() and guard < 800 and not st.over:
            guard += 1
            act = planner.step(st)
            if act is None:
                break
            if actions is not None:
                actions[act.kind] = actions.get(act.kind, 0) + 1
            st.apply_ai_action(act)
        st.end_player_turn()
        if st.over:
            break
        # AI 方：与实机同一套相位推进
        run_ai_phase(st, actions=actions)
        st.finish_ai_turn()
    # 供调用方记录“实际推进的回合数”（想定回合上限可能小于请求回合数）
    setattr(st, "sim_turns", played)
    return st


__all__ = ["run_match", "run_ai_phase"]

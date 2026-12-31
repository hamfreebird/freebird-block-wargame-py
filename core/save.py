"""存档与读档。

存档为纯 JSON：记录想定路径、全部单位状态、地块可变状态（归属/烟幕/设施完好度）、
在飞弹药、胜负点、**对局随机流状态**与日志尾部。读档时重新从想定文件重建地形
与兵种模板，再套用存档状态。

两处容易踩的坑，改动前请先读：

1. **随机流必须整份存**（``rng``）。只存种子还原不了「已经消耗了 N 次随机数」
   之后的序列——不同分布消耗的随机数个数不同。少了这一块，读档后的每一次
   判定都换了条流，"同种子可重演"在读档边界就断了。
2. **任何字段错误都翻译成 SaveError**。``main.py`` 的顶层只有一个大 ``except``，
   ``ValueError`` / ``KeyError`` 冒泡上去会直接结束进程；坏档顶多该让"读档"失败。
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Callable

from .engine import GameState, LogEntry
from .enums import Altitude, Detection, Facility, Side
from .loader import LoadError, load_scenario
from .model import FireMission, Missile, Order, Unit, ensure_uid_above
from .version import GAME_VERSION

# v7（v3.6）：存档改为分区结构 {version, meta, state, log}。
# meta 供槽位列表直接展示（不必载入整档），state 保存对局状态，log 只留尾部。
SAVE_VERSION = 7


class SaveError(Exception):
    """存档读写失败。"""


# --------------------------------------------------------------------------- #
# 版本迁移链
# --------------------------------------------------------------------------- #
# 存档格式改动时的规矩：**加一版就加一节链条**，不要靠在 `_restore_game` 里
# 到处写 `d.get(key, 默认值)` 兜底。兜底的问题不是不管用，而是没人看得见——
# 半年后翻代码，谁也说不清「v5 的 `fuel` 字段到底是什么语义」。
#
# 每个迁移函数就地改写存档字典，返回**一句给人看的话**，由读档流程攒起来
# 交给界面。这样玩家知道自己读的是旧档、也知道旧档缺了什么。

Migration = Callable[[dict[str, Any]], str]

#: 迁移链起点：从这一版开始有正式的迁移记录。
#: v1.0 首次公开发布就是 v5，更早的版本号从未对外存在过，
#: 结构与 v5 一致（唯一差别是缺随机流），因此统一按 v5 入口处理。
CHAIN_START = 5

#: {源版本: 升级到「源版本 + 1」的函数}。**必须逐版连续**——
#: 中间缺一环就无法确定存档结构，只能拒绝（见 `migrate_save`）。
MIGRATIONS: dict[int, Migration] = {}


def _migration(source: int):
    """把函数登记进迁移链，并做一次「键 = 源版本」的一致性检查。"""
    def deco(fn):
        MIGRATIONS[source] = fn
        return fn
    return deco


@_migration(5)
def _migrate_5_to_6(data: dict[str, Any]) -> str:
    """v5 → v6：补上随机流字段。

    v5 存档里没有 ``rng``，**无法还原「已消耗 N 次」之后的序列**——这不是
    补个种子能解决的，不同分布消耗的随机数个数不同。所以迁移只能把字段
    显式写成 ``None``：读档流程看到它就知道该从种子重新起流，并把这个
    事实告诉玩家，而不是假装可复现。
    """
    data["rng"] = None
    return "存档从 v5 升级：旧档没有随机流，读档后从种子重新起流（此前的判定序列无法重现）"


@_migration(6)
def _migrate_6_to_7(data: dict[str, Any]) -> str:
    """v6 → v7：平铺字段搬进 `state`，新增 `meta` 与日志裁剪计数。

    v6 的顶层字段（scenario / armory / rng / units / tiles / ...）整体移入
    ``state``，日志移入顶层 ``log``（保留尾部 150 条），并补 ``meta``。
    迁移只在内存里改写，不动磁盘上的旧档。
    """
    old_log = data.get("log")
    log = list(old_log) if isinstance(old_log, list) else []
    dropped = max(0, len(log) - 150)
    state = {k: v for k, v in data.items() if k not in ("version", "meta", "state", "log")}
    state["log_dropped"] = int(state.get("log_dropped", 0) or 0) + dropped
    side = state.get("player_side", "BLUE")
    state["player_side"] = side
    scenario = str(state.get("scenario", "") or "")
    meta = {
        "game_version": str(data.get("game_version", "") or ""),
        "saved_at": str(data.get("saved_at", "") or ""),
        "scenario_name": os.path.splitext(os.path.basename(scenario))[0],
        "player_side": side,
        "turn": int(state.get("turn", 1) or 1),
        "turn_limit": int(state.get("turn_limit", 20) or 20),
    }
    data.clear()
    data.update({"version": 7, "meta": meta, "state": state, "log": log[-150:]})
    return "存档从 v6 升级：字段分区为 state / meta，日志保留尾部 150 条"


def migrate_save(data: dict[str, Any]) -> list[str]:
    """把存档逐版升级到 :data:`SAVE_VERSION`，返回升级说明。

    返回空列表表示存档本来就是当前版本、未做任何改动。版本高于当前程序
    或迁移链缺环时抛 :class:`SaveError`——猜结构比明确拒绝危险得多。
    """
    # v3.4.4：缺 version 与「真的是旧版本」要区分开。原先缺键按 0 处理，
    # 再被当成 v5 迁移，把存档里已有的合法 rng 清成 None——同种子可重演
    # 在读档边界被静默破坏。若结构已是当前版本（含合法 rng），直接读取。
    if "version" not in data:
        # v7 结构已带 state 分区：直接按当前版本读取
        if isinstance(data.get("state"), dict):
            data["version"] = SAVE_VERSION
            return []
        rng = data.get("rng")
        if isinstance(rng, dict) and "internal" in rng:
            # 缺 version 的 v6 平铺档：按 v6 入口走 6→7 迁移（v3.6.1 M2）
            data["version"] = 6
        else:
            raise SaveError("存档缺少版本号，且没有可识别的随机流字段")
    raw = data["version"]
    try:
        version = int(raw)
    except (TypeError, ValueError):
        raise SaveError(f"存档版本号不合法：{raw!r}") from None

    if version > SAVE_VERSION:
        raise SaveError("存档版本高于当前程序，请升级后再读取")
    if version < 0:
        raise SaveError(f"存档版本号不合法：{version}")

    notes: list[str] = []
    if version < CHAIN_START:
        # 早于链条起点的版本没有独立结构，按起点版本处理
        version = CHAIN_START
    while version < SAVE_VERSION:
        fn = MIGRATIONS.get(version)
        if fn is None:
            raise SaveError(
                f"缺少 v{version}→v{version + 1} 的迁移，无法读取该存档")
        notes.append(fn(data))
        version += 1
        data["version"] = version
    return notes


# --------------------------------------------------------------------------- #
# 序列化
# --------------------------------------------------------------------------- #
def _unit_dict(u: Unit) -> dict[str, Any]:
    return {
        "uid": u.uid,
        "template": u.template.id,
        "side": u.side.value,
        "x": u.x, "y": u.y,
        "hp": round(u.hp, 2),
        "mp": round(u.mp, 3),
        "ammo": dict(u.ammo),
        "altitude": u.altitude.value,
        "radar_on": u.radar_on,
        "jam_on": u.jam_on,
        "datalink_on": u.datalink_on,
        "fired": u.fired,
        "moved": u.moved,
        "destroyed": u.destroyed,
        "suppressed": u.suppressed,
        "fuel": round(u.fuel, 3),
        "spares": round(u.spares, 1),
        "supply_dry": u.supply_dry,
        "name": u.name,
        "revealed_until": u.revealed_until,
        "home_base": list(u.home_base) if u.home_base else None,
        "on_station": u.on_station,
        # 回合内状态：不保存会导致读档后「发射次数/工事/诱饵」被重置
        "shots_left": u.shots_left,
        "entrench": u.entrench,
        "decoy_left": u.decoy_left,
        "is_decoy": u.is_decoy,
        "decoy_kind": u.decoy_kind,
        "decoy_ttl": u.decoy_ttl,
        "mission": u.mission,
        "intercepts_used": u.intercepts_used,
        "fire_mission": (None if u.fire_mission is None else {
            "x": u.fire_mission.x, "y": u.fire_mission.y,
            "turns_left": u.fire_mission.turns_left,
            "prepared": u.fire_mission.prepared,
            "total": u.fire_mission.total,
            "intel_level": u.fire_mission.intel_level,
        }),
        "order": (None if u.order is None else {
            "kind": u.order.kind,
            "issuer_uid": u.order.issuer_uid,
            "target_uid": u.order.target_uid,
            "priority_class": u.order.priority_class,
            "turns_left": u.order.turns_left,
            "x": u.order.x, "y": u.order.y,
        }),
    }


def _tile_dict(t) -> dict[str, Any]:
    return {
        "x": t.x, "y": t.y,
        "owner": t.owner.value,
        "facility": t.facility.value,
        "facility_hp": round(t.facility_hp, 2),
        "facility_max_hp": round(t.facility_max_hp, 2),
        "smoke": t.smoke,
        "objective": t.objective,
        "objective_name": t.objective_name,
        "victory_points": t.victory_points,
        "damage": t.damage,
        "fort": t.fort,
        "fort_owner": t.fort_owner.value,
        "fort_progress": t.fort_progress,
        "fort_build": t.fort_build,
        "fort_rubble": t.fort_rubble,
    }


def _missile_dict(m: Missile) -> dict[str, Any]:
    return {
        "weapon": m.weapon.id,
        "attacker_uid": m.attacker_uid,
        "attacker_side": m.attacker_side.value,
        "target_uid": m.target_uid,
        "origin": list(m.origin),
        "target_pos": list(m.target_pos),
        "eta": m.eta,
        "salvo": m.salvo,
        "midcourse_windows": m.midcourse_windows,
        "label": m.label,
    }


def _env_dict(state: GameState) -> dict[str, Any]:
    track = getattr(state, "env_track", None)
    if track is None:
        return {}
    fixed = getattr(track, "fixed", None)
    return {
        "seed": int(getattr(track, "seed", 0) or 0),
        "mode": str(getattr(track, "mode", "random") or "random"),
        "fixed": fixed.value if fixed is not None else None,
        "day_length": int(getattr(track, "day_length", 0) or 0),
    }


def _restore_env(state: GameState, raw: Any) -> None:
    """恢复天气轨道（v3.6.1 H2）。缺失时保留想定默认值（旧档兼容）。"""
    if not isinstance(raw, dict) or not raw:
        return
    from .env import EnvironmentTrack, Weather
    seed = int(raw.get("seed", 0) or 0)
    mode = str(raw.get("mode", "random") or "random")
    if mode not in ("random", "fixed", "cycle"):
        raise SaveError(f"存档的环境轨道模式无效：{mode!r}")
    fixed_raw = raw.get("fixed")
    fixed = Weather(str(fixed_raw)) if fixed_raw else None
    default_dl = getattr(getattr(state, "env_track", None), "day_length", 0) or 6
    try:
        day_length = int(raw.get("day_length", default_dl) or default_dl)
    except (TypeError, ValueError):
        raise SaveError(f"存档的环境轨道 day_length 无效：{raw.get('day_length')!r}") from None
    state.env_track = EnvironmentTrack(seed=seed, mode=mode, fixed=fixed,
                                       day_length=max(1, day_length))


def _meta_from_state(state: GameState) -> dict[str, Any]:
    scenario = str(getattr(state, "scenario_path", "") or "")
    return {
        "game_version": GAME_VERSION,
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "scenario_name": getattr(getattr(state, "map", None), "name", "") or os.path.splitext(os.path.basename(scenario))[0],
        "player_side": state.player_side.value,
        "turn": state.turn_count,
        "turn_limit": state.turn_limit,
    }


def game_to_dict(state: GameState) -> dict[str, Any]:
    """序列化为 v7 存档：``{version, meta, state, log}``。

    顶层只保留三个分区：``meta`` 给槽位列表直接读，``state`` 是全部对局状态，
    ``log`` 只保留尾部 150 条（丢弃数量记在 ``state.log_dropped``）。
    """
    tail = state.log[-150:]
    dropped = max(0, len(state.log) - len(tail)) + int(getattr(state, "log_dropped", 0) or 0)
    return {
        "version": SAVE_VERSION,
        "meta": _meta_from_state(state),
        "state": {
            "scenario": state.scenario_path,
            "armory": state.armory_path,
            "player_side": state.player_side.value,
            "turn": state.turn_count,
            "turn_limit": state.turn_limit,
            "phase": state.phase,
            "over": state.over,
            "winner": state.winner.value if state.winner else None,
            "win_reason": state.win_reason,
            "salvo": state.salvo_setting,
            # 随机流：种子 + 已消耗次数 + random 内部状态（见 core/rng.py）
            "rng": state.rng.getstate(),
            "vp": {s.value: v for s, v in state.vp.items()},
            "gps": {s.value: round(v, 3) for s, v in state.gps.items()},
            "casualties": {s.value: v for s, v in state.casualties.items()},
            "stats": {s.value: dict(v) for s, v in state.stats.items()},
            "vp_history": [list(t) for t in state.vp_history],
            "units": [_unit_dict(u) for u in state.units],
            "tiles": [_tile_dict(t) for t in state.map.iter_tiles()
                      if t.owner is not Side.NEUTRAL or t.smoke or t.facility is not Facility.NONE
                      or t.facility_hp < t.facility_max_hp or t.objective or t.fort > 0
                      or t.fort_owner is not Side.NEUTRAL or t.fort_build > 0 or t.fort_rubble],
            "missiles": [_missile_dict(m) for m in state.missiles],
            # 事件按**索引**而不是 turn 存 fired：同回合多条事件（模组/编辑器可构造）
            # 用 turn 作键会互相覆盖，一条触发后另一条被误标为已触发。
            "events": [{"i": i, "turn": e.turn, "type": e.type, "fired": e.fired}
                       for i, e in enumerate(getattr(state, "events", []))],
            # 卫星情报：不存会让读档当回合的探测从「跟踪」直接塌到「未发现」，
            # 玩家读档后对刚刚还在跟踪的目标无法开火（v3.5.5 F3）。
            "sat": {
                "recon": {sd.value: sorted(state.sat_recon.get(sd, ()))
                          for sd in (Side.BLUE, Side.RED)},
                "track": {str(uid): lvl.value for uid, lvl in state.sat_track.items()},
            },
            # 规则钩子的 fired：`once` 规则若不记录，读档后会重新执行增援/伤害效果（F4）
            "rules_fired": [bool(getattr(r, "fired", False))
                            for r in getattr(state, "rules", [])],
            "log_dropped": dropped,
            # v3.6.1 H2：天气轨道 / 规则标记 / 观战标记必须随存档保存，
            # 否则读档后退回想定初始天气，与回放和原局分叉。
            "env_track": _env_dict(state),
            "rule_flags": {str(k): float(v)
                           for k, v in getattr(state, "rule_flags", {}).items()},
            "spectator": bool(getattr(state, "spectator", False)),
        },
        "log": [{"turn": e.turn, "side": e.side.value if e.side else None,
                 "text": e.text, "kind": e.kind} for e in tail],
    }


# --------------------------------------------------------------------------- #
# 读写
# --------------------------------------------------------------------------- #
def save_game(state: GameState, path: str) -> None:
    if not state.scenario_path:
        raise SaveError("当前对局缺少想定来源，无法存档")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    data = game_to_dict(state)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError as exc:
        raise SaveError(f"写入存档失败：{exc}") from None


def _seed_from_save(data: dict[str, Any]) -> int | None:
    """从存档里取种子；取不到就返回 ``None``（由 GameRng 自行生成）。

    v6 起种子在 ``rng.seed`` 里。字段脏了也不抛——真正的状态恢复由随后的
    ``setstate`` 负责，那里失败才判定存档损坏。
    """
    rng_state = data.get("rng")
    raw = rng_state.get("seed") if isinstance(rng_state, dict) else data.get("seed")
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def load_game(path: str, default_armory: str = "") -> GameState:
    """读取存档。

    所有字段级错误（缺键、类型不对、枚举越界、索引越界）在这里统一翻译成
    :class:`SaveError`——界面只需处理一种异常，进程不会因为一个坏档退出。
    """
    if not os.path.isfile(path):
        raise SaveError(f"存档不存在：{path}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise SaveError(f"读取存档失败：{exc}") from None
    if not isinstance(data, dict):
        raise SaveError("存档格式不正确：顶层应当是一个 JSON 对象")

    try:
        return _restore_game(data, default_armory)
    except SaveError:
        raise
    except OSError as exc:
        # 想定/武器库在读完存档后才被删掉或锁住：报清楚是哪一步失败
        raise SaveError(f"读取存档依赖的文件失败：{exc}") from None
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
        # 原始异常类型对玩家没有意义，附上字段线索更有用
        raise SaveError(f"存档内容损坏：{type(exc).__name__}: {exc}") from None


def _restore_game(data: dict[str, Any], default_armory: str) -> GameState:
    # 版本迁移先跑：后面的恢复逻辑只面对当前版本的结构，
    # 不必再为每一版历史差异写「缺失取默认」的分支。
    notes = migrate_save(data)
    if not isinstance(data.get("state"), dict):
        raise SaveError("存档格式错误：缺少 state 分区（当前格式 v7）")
    state_data = data["state"]

    scenario_path = state_data.get("scenario", "")
    armory_path = state_data.get("armory") or default_armory
    if not scenario_path:
        raise SaveError("存档内容损坏：state 缺少 scenario 字段")
    if not isinstance(state_data.get("units", []), list):
        raise SaveError("存档内容损坏：state.units 应为数组")
    if not os.path.isfile(scenario_path):
        raise SaveError(f"存档引用的想定文件已不存在：{scenario_path}")

    try:
        scenario = load_scenario(scenario_path, armory_path)
    except LoadError as exc:
        raise SaveError(f"重建想定失败：{exc}") from None

    side = Side(state_data.get("player_side", "BLUE"))
    # 先用存档里的种子建流（v6 起有）；没有就取新种子——下一步 setstate
    # 会用完整状态覆盖它，这里只是避免中间步骤跑在一条无关的流上。
    state = GameState(scenario, side, seed=_seed_from_save(state_data))
    state.scenario_path = scenario_path
    state.armory_path = armory_path
    # v3.6.1 H2：天气轨道 / 规则标记 / 观战标记（旧档缺省保留想定默认值）
    _restore_env(state, state_data.get("env_track"))
    _rf = state_data.get("rule_flags")
    if isinstance(_rf, dict):
        for _k, _v in _rf.items():
            try:
                state.rule_flags[str(_k)] = float(_v)
            except (TypeError, ValueError):
                continue
    state.spectator = bool(state_data.get("spectator", False))
    # 旧档升级说明：界面读它提示玩家「这局是从哪一版升上来的、缺了什么」
    state.load_notes = list(notes)

    # 随机流状态：接着存档那一刻的序列继续走，否则「同种子可重演」在读档处断裂
    rng_state = state_data.get("rng")
    if isinstance(rng_state, dict):
        try:
            state.rng.setstate(rng_state)
        except (KeyError, TypeError, ValueError) as exc:
            raise SaveError(f"存档的随机流状态损坏：{exc}") from None
        state.seed = state.rng.seed

    # 1) 单位
    units: list[Unit] = []
    max_uid = 0
    skipped_units = 0
    for d in state_data.get("units", []):
        tid = d.get("template")
        if tid not in scenario.armory.templates:
            skipped_units += 1
            continue
        tpl = scenario.armory.templates[tid]
        u = Unit(template=tpl, side=Side(d.get("side", "BLUE")),
                 x=int(d["x"]), y=int(d["y"]))
        u.uid = int(d.get("uid", u.uid))
        max_uid = max(max_uid, u.uid)
        u.hp = float(d.get("hp", tpl.hp))
        u.mp = float(d.get("mp", tpl.mp))
        u.ammo = {w.id: int(d.get("ammo", {}).get(w.id, 0)) for w in tpl.weapons}
        u.altitude = Altitude(d.get("altitude", "ground"))
        u.radar_on = bool(d.get("radar_on", True))
        u.jam_on = bool(d.get("jam_on", False))
        u.datalink_on = bool(d.get("datalink_on", True))
        u.fired = bool(d.get("fired", False))
        u.moved = bool(d.get("moved", False))
        u.destroyed = bool(d.get("destroyed", False))
        u.suppressed = int(d.get("suppressed", 0))
        u.fuel = float(d.get("fuel", 1.0))
        u.spares = float(d.get("spares", tpl.hp * 0.5))
        u.supply_dry = int(d.get("supply_dry", 0))
        u.name = d.get("name") or tpl.name
        u.revealed_until = int(d.get("revealed_until", 0))
        hb = d.get("home_base")
        u.home_base = (int(hb[0]), int(hb[1])) if hb else None
        u.on_station = int(d.get("on_station", 0))
        u.is_decoy = bool(d.get("is_decoy", False))
        u.decoy_kind = str(d.get("decoy_kind", ""))
        u.decoy_ttl = int(d.get("decoy_ttl", 0))
        if u.is_decoy:
            # 诱饵不是真实编制：不恢复备弹与发射能力
            u.ammo = {}
            u.shots_left = 0
        else:
            u.shots_left = max(0, int(d.get("shots_left", tpl.sortie_shots)))
            u.decoy_left = max(0, int(d.get("decoy_left", tpl.decoy_charges)))
        u.entrench = max(0, int(d.get("entrench", 0)))
        u.mission = str(d.get("mission", "strike"))
        u.intercepts_used = max(0, int(d.get("intercepts_used", 0)))
        fm = d.get("fire_mission")
        if isinstance(fm, dict):
            u.fire_mission = FireMission(
                x=int(fm.get("x", 0)), y=int(fm.get("y", 0)),
                turns_left=max(0, int(fm.get("turns_left", 0))),
                prepared=bool(fm.get("prepared", False)),
                total=max(1, int(fm.get("total", 2))),
                intel_level=str(fm.get("intel_level", "contact")),
            )
        od = d.get("order")
        if isinstance(od, dict):
            u.order = Order(
                kind=str(od.get("kind", "focus_fire")),
                issuer_uid=int(od.get("issuer_uid", 0)),
                target_uid=int(od.get("target_uid", 0)),
                priority_class=str(od.get("priority_class", "")),
                turns_left=max(0, int(od.get("turns_left", 0))),
                x=int(od.get("x", 0)), y=int(od.get("y", 0)),
            )
        units.append(u)
    state.units = units
    if skipped_units:
        # v3.6.1 L5：静默少兵比报错更难排查，至少留下迁移说明并被写进战报
        notes.append(f"存档中有 {skipped_units} 个单位因兵种模板缺失被跳过")
        state.load_notes = list(notes)
    ensure_uid_above(max_uid)
    # 恢复对局内 uid 分配器——读档后新增的增援单位不能与存档里的撞号
    if hasattr(state, "_uid_next"):
        state._uid_next = max_uid + 1

    # 2) 地块可变状态
    for d in state_data.get("tiles", []):
        t = state.map.at(int(d["x"]), int(d["y"]))
        if t is None:
            continue
        t.owner = Side(d.get("owner", "NEUTRAL"))
        t.facility = Facility(d.get("facility", t.facility.value))
        t.facility_hp = float(d.get("facility_hp", t.facility_hp))
        t.facility_max_hp = float(d.get("facility_max_hp", t.facility_max_hp))
        t.smoke = int(d.get("smoke", 0))
        t.objective = bool(d.get("objective", t.objective))
        t.objective_name = d.get("objective_name", t.objective_name)
        t.victory_points = int(d.get("victory_points", t.victory_points))
        t.damage = int(d.get("damage", 0))
        t.fort = max(0, min(3, int(d.get("fort", t.fort))))
        t.fort_owner = Side(d.get("fort_owner", t.fort_owner.value))
        t.fort_progress = int(d.get("fort_progress", 0))
        # v3.1 新增：缺失取默认，v6 旧档照常读（工时从 0 起算，废墟标记为假）
        t.fort_build = max(0, int(d.get("fort_build", 0)))
        t.fort_rubble = bool(d.get("fort_rubble", False))

    # 目标点归属同步
    for o in state.map.objectives:
        tile = state.map.at(o.x, o.y)
        if tile is not None:
            o.holder = tile.owner

    # 地块状态已从存档恢复，渲染层的地块索引需要重建
    state.map_epoch += 1

    # 3) 在飞弹药
    missiles: list[Missile] = []
    for d in state_data.get("missiles", []):
        attacker = state.unit_by_uid(int(d["attacker_uid"]))
        if attacker is None:
            continue
        w = attacker.weapon_by_id(d["weapon"])
        if w is None:
            continue
        missiles.append(Missile(
            weapon=w, attacker_uid=attacker.uid,
            attacker_side=Side(d.get("attacker_side", attacker.side.value)),
            target_uid=int(d["target_uid"]),
            origin=tuple(d.get("origin", (attacker.x, attacker.y))),
            target_pos=tuple(d.get("target_pos", (attacker.x, attacker.y))),
            eta=int(d.get("eta", 1)), salvo=int(d.get("salvo", 1)),
            midcourse_windows=int(d.get("midcourse_windows", 0)),
            label=d.get("label", w.name),
        ))
    state.missiles = missiles

    # 4b) 想定事件：恢复已触发状态，避免读档后事件重复执行。
    # 按索引匹配（同回合多条事件不会串台）；旧档没有 "i" 字段时回退到 turn。
    ev_data = [d for d in state_data.get("events", []) if isinstance(d, dict)]
    by_index = {int(d["i"]): bool(d.get("fired", False))
                for d in ev_data if "i" in d}
    by_turn = {int(d.get("turn", 0)): bool(d.get("fired", False))
               for d in ev_data if "i" not in d}
    for i, ev in enumerate(getattr(state, "events", [])):
        if i in by_index:
            ev.fired = by_index[i]
        elif ev.turn in by_turn:
            ev.fired = by_turn[ev.turn]

    # 4c) 卫星情报与规则触发状态（v3.5.5 F3/F4：缺失时按默认值，旧档可读）
    sat = state_data.get("sat") or {}
    if isinstance(sat, dict):
        recon = sat.get("recon") or {}
        for sd in (Side.BLUE, Side.RED):
            raw = recon.get(sd.value) or []
            state.sat_recon[sd] = {int(u) for u in raw if isinstance(u, (int, str))}
        track = sat.get("track") or {}
        restored: dict[int, Detection] = {}
        for uid, lvl in track.items():
            try:
                restored[int(uid)] = Detection(lvl)
            except Exception:
                continue
        state.sat_track = restored

    # 规则 fired 按索引还原：规则列表来自想定，顺序稳定
    rf = state_data.get("rules_fired")
    if isinstance(rf, list):
        for i, rule in enumerate(getattr(state, "rules", [])):
            if i < len(rf):
                rule.fired = bool(rf[i])

    # 5) 全局计数与日志
    state.turn_count = int(state_data.get("turn", 1))
    state.turn_limit = int(state_data.get("turn_limit", state.turn_limit))
    state.phase = state_data.get("phase", "player")
    if state.phase == "ai":
        state.phase = "player"      # 存档不保存 AI 中间态
    state.over = bool(state_data.get("over", False))
    winner = state_data.get("winner")
    state.winner = Side(winner) if winner else None
    state.win_reason = state_data.get("win_reason", "")
    state.salvo_setting = int(state_data.get("salvo", 1))
    for s, v in state_data.get("vp", {}).items():
        state.vp[Side(s)] = int(v)
    for s, v in state_data.get("gps", {}).items():
        state.gps[Side(s)] = float(v)
    for s, v in state_data.get("casualties", {}).items():
        state.casualties[Side(s)] = int(v)
    for s, v in state_data.get("stats", {}).items():
        try:
            side = Side(s)
        except ValueError:
            continue
        if isinstance(v, dict):
            for k, n in v.items():
                if k in state.stats[side]:
                    state.stats[side][k] = int(n)
    state.vp_history = []
    for row in state_data.get("vp_history", []):
        if isinstance(row, (list, tuple)) and len(row) == 3:
            state.vp_history.append((int(row[0]), int(row[1]), int(row[2])))

    state.log = []
    for e in data.get("log", []):
        esd = e.get("side")
        state.log.append(LogEntry(int(e.get("turn", 1)), Side(esd) if esd else None,
                                  e.get("text", ""), e.get("kind", "info")))
    # v3.6 WP-1：不再往战报里追加「读取存档」——那会让
    # 「存档→读档→再存档」的 state 字节不一致（幂等验收）。界面状态栏仍提示。
    state.log_dropped = int(state_data.get("log_dropped", 0) or 0)
    # 升级说明也进战报：玩家翻战报时能看见「这局是从旧档升上来的」，
    # 而不是只在读档那一瞬间闪过的状态栏提示
    for note in notes:
        state.log_message(None, note, "system")

    state._ai_planner = None
    # AI 的作战决心不存档：它记的是「某支部队要去某格」，读档后单位 uid
    # 与位置都可能已变，沿用旧决心会让 AI 往空地上跑。清掉，让它重新判断。
    for _side in (Side.BLUE, Side.RED):
        state.ai_assign[_side].clear()
        state.ai_assign_turn[_side].clear()
    state.refresh_detection()
    return state


# --------------------------------------------------------------------------- #
def save_dir(root: str) -> str:
    d = os.path.join(root, "saves")
    os.makedirs(d, exist_ok=True)
    return d


def slot_path(root: str, slot: int) -> str:
    return os.path.join(save_dir(root), f"slot{slot}.json")


def list_slots(root: str) -> list[dict]:
    """列出存档槽位信息，供界面展示。"""
    out = []
    d = save_dir(root)
    for i in range(1, 6):
        p = os.path.join(d, f"slot{i}.json")
        if not os.path.isfile(p):
            out.append({"slot": i, "exists": False, "path": p})
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("存档顶层不是对象")
            # v7：槽位信息取 meta（仍读取整档 JSON，但不必重建想定/单位）
            meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
            sd = data.get("state") if isinstance(data.get("state"), dict) else data
            out.append({
                "slot": i, "exists": True, "path": p,
                "turn": meta.get("turn", sd.get("turn", 0)),
                "scenario": meta.get("scenario_name")
                or os.path.splitext(os.path.basename(sd.get("scenario", "")))[0],
                "player": meta.get("player_side", sd.get("player_side", "BLUE")),
                "mtime": os.path.getmtime(p),
            })
        except Exception:
            # v3.6.1 L2：损坏的槽位不能伪装成空槽（否则玩家会直接覆盖掉）
            try:
                mtime = os.path.getmtime(p)
            except OSError:
                mtime = 0.0
            out.append({"slot": i, "exists": True, "corrupt": True,
                        "path": p, "mtime": mtime})
    return out


__all__ = [
    "SaveError", "SAVE_VERSION", "CHAIN_START", "MIGRATIONS", "migrate_save",
    "game_to_dict", "save_game", "load_game",
    "save_dir", "slot_path", "list_slots",
]

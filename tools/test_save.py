"""v3.0 专项自检：存档层的两条硬约束。

项目把「可复现」当作核心承诺，而存档读档是它最容易悄悄破功的边界：

1. **随机流必须整份往返**。只存种子不够——存档前已经消耗掉的随机数
   没法只靠种子还原。这里用 ``GameRng.clone()`` 取一份存档瞬间的基准流，
   逐项比对读档后的序列，而不是只看种子相同。
2. **坏档只能让「读档」失败**。``main.py`` 顶层只有一个 ``except Exception``，
   任何 ``ValueError`` / ``KeyError`` 冒泡上去都会直接结束进程。本脚本用
   各种残缺 JSON 逐一验证它们都被翻译成 ``SaveError``。

用法：python tools/test_save.py
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Windows CI 的 stdout 默认 cp1252，中文断言信息会直接把脚本打崩
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

from core.engine import GameState  # noqa: E402
from core.enums import Side  # noqa: E402
from core.loader import load_scenario  # noqa: E402
from core import save as save_mod  # noqa: E402
from core.save import (  # noqa: E402
    SAVE_VERSION, SaveError, game_to_dict, load_game, save_game,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP_DIR = os.path.join(ROOT, "data", "maps")
ARMORY = os.path.join(ROOT, "data", "units", "armory.json")

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(f"  [{'OK' if cond else 'FAIL'}] {msg}")
    if not cond:
        FAILS.append(msg)


def _first_scenario():
    """取第一个能加载的想定（地图目录里的文件顺序不保证都可用）。"""
    for path in sorted(glob.glob(os.path.join(MAP_DIR, "*.json"))):
        try:
            return os.path.abspath(path), load_scenario(os.path.abspath(path), ARMORY)
        except Exception:
            continue
    return "", None


def _base_payload(scenario_path: str) -> dict:
    return {
        "version": SAVE_VERSION,
        "meta": {"player_side": "BLUE", "turn": 1},
        "state": {
            "scenario": scenario_path,
            "armory": ARMORY,
            "player_side": "BLUE",
            "units": [],
            "tiles": [],
        },
        "log": [],
    }


def _flatten_v6(raw: dict) -> dict:
    """把 v7 存档拆回 v6 平铺结构（用于迁移链测试）。"""
    flat = dict(raw["state"])
    flat["version"] = 6
    flat["log"] = raw.get("log", [])
    flat.pop("log_dropped", None)
    return flat


def _write(tmpdir: str, name: str, payload) -> str:
    path = os.path.join(tmpdir, name + ".json")
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(payload, str):
            f.write(payload)
        else:
            json.dump(payload, f, ensure_ascii=False)
    return path


def _expect_save_error(path: str, label: str) -> None:
    try:
        load_game(path, ARMORY)
    except SaveError:
        check(True, f"坏档拒绝并返回 SaveError：{label}")
    except Exception as exc:      # noqa: BLE001 - 这里就是要抓住任何漏网异常
        check(False, f"坏档泄漏了 {type(exc).__name__}（应为 SaveError）：{label} → {exc}")
    else:
        check(False, f"坏档被静默接受：{label}")


def main() -> int:
    scenario_path, scenario = _first_scenario()
    if scenario is None:
        print("✗ 找不到可用的想定文件，无法自检")
        return 1
    template_id = next(iter(scenario.armory.templates))
    tmpdir = tempfile.mkdtemp(prefix="bw_save_")

    # ------------------------------------------------------------------ #
    print("[1] 随机流整份往返")
    seed = 20261105
    st = GameState(scenario, Side.BLUE, seed=seed)
    st.scenario_path = scenario_path
    st.armory_path = ARMORY
    for _ in range(37):                 # 模拟打到一半：已经消耗了一批随机数
        st.rng.random()
    calls_at_save = st.rng.calls

    save_path = os.path.join(tmpdir, "roundtrip.json")
    save_game(st, save_path)
    with open(save_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    check("state" in raw and "meta" in raw and "log" in raw,
          "v7 存档为分区结构（meta / state / log）")
    check("rng" in raw["state"], "存档 state 包含 rng 随机流字段")
    check(raw.get("version") == SAVE_VERSION,
          f"存档版本为 SAVE_VERSION（{SAVE_VERSION}）")
    check(isinstance(raw["state"].get("rng"), dict) and "internal" in raw["state"]["rng"],
          "rng 字段含完整的 random 内部状态（不只是种子）")
    check(raw.get("meta", {}).get("scenario_name"),
          "meta 带想定名（槽位列表无需载入整档）")

    # v3.4.3：期望流必须从存档 dict **独立构造**，不能用 st.rng.clone()——
    # 变异 clone 为 return self 时旧测试照样通过（期望与实测同源，自证）。
    from core.rng import GameRng
    ref = GameRng(0)
    ref.setstate(raw["state"]["rng"])
    expect = [ref.random() for _ in range(5)]

    st2 = load_game(save_path, ARMORY)
    got = [st2.rng.random() for _ in range(5)]
    check(expect == got, "读档后 5 次取数与存档瞬间的序列逐项一致")
    check(st2.seed == seed, f"读档恢复种子（{st2.seed}）")
    check(st2.rng.calls == calls_at_save + 5,
          f"读档恢复已消耗次数（{calls_at_save} → {st2.rng.calls}，含本次 5 次）")
    if expect != got:
        print(f"      期望 {[round(v, 6) for v in expect]}")
        print(f"      实得 {[round(v, 6) for v in got]}")

    # ------------------------------------------------------------------ #
    print("[2] 版本迁移链：旧档自动升级")
    old = _flatten_v6(raw)
    old.pop("rng", None)
    old["version"] = 5
    old_path = _write(tmpdir, "legacy_v5", old)
    try:
        st_old = load_game(old_path, ARMORY)
        check(True, "缺少 rng 的旧档不报错")
        check(isinstance(st_old.seed, int) and st_old.seed > 0,
              "旧档读入后仍有可用的种子")
        check(st_old.rng.calls == 0, "旧档的随机流从零开始（无状态可恢复）")
        check(len(st_old.load_notes) == 2,
              f"记录了迁移说明（5→6→7，共 {len(st_old.load_notes)} 条）")
        check(any("v5" in n and "随机流" in n for n in st_old.load_notes),
              "说明里点明「v5 旧档缺随机流」")
        check(any("v6" in n for n in st_old.load_notes),
              "说明里点明「v6→v7 分区迁移」")
        check(any("升级" in e.text for e in st_old.log),
              "升级说明写进了战报，不只是弹一次提示")
    except Exception as exc:          # noqa: BLE001
        check(False, f"旧档读取失败：{type(exc).__name__}: {exc}")

    with open(old_path, "r", encoding="utf-8") as f:
        check(json.load(f).get("version") == 5,
              "迁移只发生在内存里，不擅自改写磁盘上的旧档")

    check(st2.load_notes == [], "当前版本的存档不产生迁移说明")

    # 比链条起点更老的版本号（v1–v4 从未对外存在）按起点版本处理
    ancient = dict(old)
    ancient["version"] = 2
    try:
        st_ancient = load_game(_write(tmpdir, "legacy_v2", ancient), ARMORY)
        check(any("v5" in n for n in st_ancient.load_notes),
              "v2 旧档走同一条链（结构上等同于 v5）")
    except Exception as exc:          # noqa: BLE001
        check(False, f"v2 旧档读取失败：{type(exc).__name__}: {exc}")

    # 链条结构不变量：从现在到 SAVE_VERSION 之间不能缺环。
    # 这条会在有人把 SAVE_VERSION 改成 7 却忘了写迁移时立刻失败。
    missing = [v for v in range(save_mod.CHAIN_START, SAVE_VERSION)
               if v not in save_mod.MIGRATIONS]
    check(not missing, f"迁移链逐版连续（缺 {missing}）" if missing
          else "迁移链逐版连续")
    check(all(v < SAVE_VERSION for v in save_mod.MIGRATIONS),
          "没有指向当前版本之外的迁移")

    # 缺环时必须明确拒绝，而不是猜结构往下走
    saved_migrations = dict(save_mod.MIGRATIONS)
    save_mod.MIGRATIONS.clear()
    try:
        load_game(old_path, ARMORY)
    except SaveError as exc:
        check("迁移" in str(exc), f"缺迁移时明确拒绝（{exc}）")
    except Exception as exc:          # noqa: BLE001
        check(False, f"缺迁移时泄漏了 {type(exc).__name__}")
    else:
        check(False, "缺迁移时被静默接受")
    finally:
        save_mod.MIGRATIONS.update(saved_migrations)

    # ------------------------------------------------------------------ #
    print("[3] 状态完整性：存档往返不丢关键字段")
    check(len(st2.units) == len(st.units),
          f"单位数量一致（{len(st.units)}）")
    check(st2.turn_count == st.turn_count, f"回合数一致（{st2.turn_count}）")
    check(st2.player_side is st.player_side, "玩家阵营一致")
    check(st2.map.name == st.map.name, "地图一致")

    # ------------------------------------------------------------------ #
    print("[4] 坏档一律翻译成 SaveError（不得冒泡到主循环）")
    base = _base_payload(scenario_path)

    def variant(name: str, patch: dict | None = None) -> str:
        payload = json.loads(json.dumps(base))
        if patch:
            for k, v in patch.items():
                if k in ("version", "meta", "state", "log"):
                    payload[k] = v
                else:
                    payload["state"][k] = v
        return _write(tmpdir, name, payload)

    _expect_save_error(variant("bad_side", {"player_side": "PURPLE"}), "非法阵营")
    _expect_save_error(variant("bad_version", {"version": "abc"}), "版本号不是数字")
    _expect_save_error(variant("null_version", {"version": None}), "版本号为 null")
    _expect_save_error(variant("future", {"version": SAVE_VERSION + 1}), "版本高于当前程序")
    _expect_save_error(
        variant("unit_no_x", {"units": [{"template": template_id, "side": "BLUE", "y": 1}]}),
        "单位缺少 x 坐标")
    _expect_save_error(
        variant("unit_bad_x", {"units": [{"template": template_id, "side": "BLUE",
                                          "x": "a", "y": 1}]}),
        "单位坐标不是数字")
    _expect_save_error(
        variant("unit_bad_alt", {"units": [{"template": template_id, "side": "BLUE",
                                            "x": 1, "y": 1, "altitude": "orbit"}]}),
        "非法高度枚举")
    _expect_save_error(
        variant("tile_no_y", {"tiles": [{"x": 0}]}), "地块缺少 y 坐标")
    _expect_save_error(
        variant("bad_vp", {"vp": [1, 2]}), "vp 不是对象")
    _expect_save_error(
        variant("bad_rng", {"rng": {"seed": 1, "calls": 0, "version": 3,
                                    "internal": [1, 2], "gauss_next": None}}),
        "rng 内部状态尺寸不对")
    _expect_save_error(_write(tmpdir, "top_array", "[1,2,3]"), "顶层是数组")
    _expect_save_error(_write(tmpdir, "broken_json", "{broken"), "不是合法 JSON")
    _expect_save_error(os.path.join(tmpdir, "no_such.json"), "文件不存在")

    _expect_save_error(_write(tmpdir, "missing_state", {"version": 7, "meta": {}, "log": []}),
                        "v7 缺少 state 分区")
    _expect_save_error(variant("state_missing_scenario", {"state": {"units": [], "tiles": []}}),
                        "state 缺少 scenario 字段")

    # WP-1 验收 3：存档 → 读档 → 再存档 → 再读档，state/log 幂等
    p_a = os.path.join(tmpdir, "idem_a.json")
    p_b = os.path.join(tmpdir, "idem_b.json")
    p_c = os.path.join(tmpdir, "idem_c.json")
    base_st = GameState(scenario, Side.BLUE, seed=99)
    base_st.scenario_path = scenario_path
    base_st.armory_path = ARMORY
    save_game(base_st, p_a)
    save_game(load_game(p_a, ARMORY), p_b)
    save_game(load_game(p_b, ARMORY), p_c)
    da = json.load(open(p_a, encoding="utf-8"))
    db = json.load(open(p_b, encoding="utf-8"))
    dc = json.load(open(p_c, encoding="utf-8"))
    check(da["state"] == db["state"] == dc["state"],
          "两次往返后 state 字节级一致（幂等）")
    check(da["log"] == db["log"] == dc["log"], "两次往返后 log 一致")

    v5_path = os.path.join(ROOT, "tools", "fixtures", "save_v5.json")
    if os.path.isfile(v5_path):
        st_v5 = load_game(v5_path, ARMORY)
        check(any("v5" in n for n in st_v5.load_notes)
              and any("v6" in n for n in st_v5.load_notes),
              "v5 fixture 经 5→6→7 链可读")
        check(st_v5.rng.calls == 0, "v5 fixture 随机流从零起流")

    # v6 样本迁移：rng 逐位一致
    v6_path = os.path.join(ROOT, "tools", "fixtures", "save_v6.json")
    if os.path.isfile(v6_path):
        raw_v6 = json.load(open(v6_path, encoding="utf-8"))
        st_v6 = load_game(v6_path, ARMORY)
        check(st_v6.rng.getstate() == raw_v6["rng"], "v6 fixture 迁移后 rng 逐位一致")
        check(any("v6" in n for n in st_v6.load_notes), "v6 fixture 带迁移说明")

    # v3.6.1 H2：天气轨道 / 规则标记 / 观战标记往返
    from core.env import Weather, environment_for
    stw = GameState(scenario, Side.BLUE, seed=11)
    stw.scenario_path = scenario_path
    stw.armory_path = ARMORY
    stw.env_track.mode = "fixed"
    stw.env_track.fixed = Weather.FOG
    stw.rule_flags["crit"] = 2.0
    stw.spectator = True
    pw = os.path.join(tmpdir, "env.json")
    save_game(stw, pw)
    bw = load_game(pw, ARMORY)
    check(environment_for(bw).weather is Weather.FOG,
          "Fixed 天候随存档往返（fog）")
    check(abs(float(bw.rule_flags.get("crit", 0.0)) - 2.0) < 1e-9,
          "规则标记 rule_flags 随存档往返")
    check(bw.spectator is True, "观战标记 spectator 随存档往返")

    # v3.6.1 M2：缺 version 的平铺 v6 档仍可走 6→7；v5 携带的 seed 不丢
    flat6 = _flatten_v6(raw)
    flat6.pop("version", None)
    p6 = _write(tmpdir, "v6_no_version", flat6)
    try:
        st_nv = load_game(p6, ARMORY)
        check(any("v6" in n for n in st_nv.load_notes),
              "缺 version 的平铺 v6 档按 v6 入口迁移")
    except Exception as exc:          # noqa: BLE001
        check(False, f"缺 version 的 v6 档读取失败：{type(exc).__name__}: {exc}")

    v5s = _flatten_v6(raw)
    v5s["version"] = 5
    v5s.pop("rng", None)
    v5s["seed"] = 424242
    p5s = _write(tmpdir, "v5_with_seed", v5s)
    try:
        st_5s = load_game(p5s, ARMORY)
        check(st_5s.seed == 424242,
              f"v5 旧档顶层的 seed 被保留（{st_5s.seed}）")
    except Exception as exc:          # noqa: BLE001
        check(False, f"v5 带 seed 档读取失败：{type(exc).__name__}: {exc}")

    v7p = os.path.join(ROOT, "tools", "fixtures", "save_v7.json")
    if os.path.isfile(v7p):
        try:
            st_v7 = load_game(v7p, ARMORY)
            check(st_v7.load_notes == [] and st_v7.turn_count >= 1,
                  "v7 fixture 可直接读取（无迁移说明）")
        except Exception as exc:      # noqa: BLE001
            check(False, f"v7 fixture 读取失败：{type(exc).__name__}: {exc}")
    # v3.6.0 生成的 v7 档没有 env_track/rule_flags/spectator：按默认值读取
    legacy7 = json.loads(json.dumps(raw))
    for k in ("env_track", "rule_flags", "spectator"):
        legacy7["state"].pop(k, None)
    try:
        st_l7 = load_game(_write(tmpdir, "v7_legacy_fields", legacy7), ARMORY)
        check(st_l7.turn_count >= 1, "缺新字段的旧 v7 档按默认值读取")
    except Exception as exc:          # noqa: BLE001
        check(False, f"缺新字段的旧 v7 档读取失败：{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------ #
    print("[5] 无法存档时给出 SaveError")
    naked = GameState(scenario, Side.BLUE, seed=1)   # 故意不设 scenario_path
    try:
        save_game(naked, os.path.join(tmpdir, "naked.json"))
    except SaveError:
        check(True, "缺少想定来源时存档返回 SaveError")
    except Exception as exc:          # noqa: BLE001
        check(False, f"存档失败泄漏了 {type(exc).__name__}: {exc}")
    else:
        check(False, "缺少想定来源时竟然存档成功")

    # ------------------------------------------------------------------ #
    print("[7] 情报与规则状态往返（v3.5.5 F3/F4/F11）")
    st2 = GameState(scenario, Side.BLUE, seed=7)
    st2.scenario_path = scenario_path
    st2.armory_path = ARMORY
    st2.refresh_detection()
    foe = next((u for u in st2.units if u.side is not Side.BLUE and u.alive), None)
    if foe is not None:
        from core.enums import Detection
        st2.sat_recon[Side.BLUE].add(foe.uid)
        st2.sat_track[foe.uid] = Detection.TRACKED
        pth = os.path.join(tmpdir, "sat.json")
        save_game(st2, pth)
        back = load_game(pth)
        if isinstance(back, tuple):
            back = back[0]
        check(foe.uid in back.sat_recon[Side.BLUE], "卫星侦察集合往返（F3）")
        check(back.sat_track.get(foe.uid) is Detection.TRACKED,
              "卫星跟踪等级往返（F3）")
    else:
        check(False, "该想定没有敌方单位，无法验证卫星情报往返")

    # 规则 fired：官方想定无规则，这里直接验证字段与还原逻辑
    raw2 = game_to_dict(st2)
    check("rules_fired" in raw2["state"], "存档包含规则触发状态（F4）")
    check(all("i" in e for e in raw2["state"].get("events", [])),
          "事件按索引存档（F11，同回合多事件不串台）")

    print()
    shutil.rmtree(tmpdir, ignore_errors=True)
    if FAILS:
        print(f"✗ 存档自检失败 {len(FAILS)} 项：")
        for msg in FAILS:
            print(f"    - {msg}")
        return 1
    print("✓ 存档自检全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

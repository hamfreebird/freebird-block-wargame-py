"""v3.0 专项自检：官方模组 SDK。

覆盖 v3.0 的 8.1（模组 SDK）：

1. **manifest**——元数据声明、版本范围解析、依赖声明；
2. **API 版本承诺**——不兼容的模组被**拒绝加载**并说清原因；
3. **公开 API 白名单**——新 API 方法都在白名单里；
4. **目录式模组**——与 v2.0 单文件模组并存；
5. **内容注入**——武器 / 兵种 / 传感器 / 挂载都能进武器库；
6. **本地化**——模组词条能注入，但不能覆盖游戏本体的键。

用法：python tools/test_sdk.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from core import mods as _mods  # noqa: E402
from core.mod_manifest import (  # noqa: E402
    describe_spec,
    parse_manifest,
    parse_version,
    version_matches,
)

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [OK] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILS.append(msg)


def _write_pkg(root: str, name: str, manifest: dict | None,
               main: str = "def register(api):\n    api.log('hi')\n") -> str:
    """造一个目录式模组，返回它的目录。"""
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    if manifest is not None:
        with open(os.path.join(d, "mod.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False)
    with open(os.path.join(d, "main.py"), "w", encoding="utf-8") as f:
        f.write(main)
    return d


# --------------------------------------------------------------------------- #
def test_version_parsing() -> None:
    print("--- 版本号解析与范围匹配 ---")
    check(parse_version("1.2.3") == (1, 2, 3), "标准版本号解析正确")
    check(parse_version("1.2") == (1, 2, 0), "缺位版本号补 0")
    check(parse_version("1.2.3-beta") == (1, 2, 3), "预发布后缀被忽略")
    check(parse_version("") == (0, 0, 0), "空版本号按 0 处理")

    cases = [
        ("1.0.0", ">=1.0.0", True),
        ("0.9.0", ">=1.0.0", False),
        ("2.0.0", ">=1.0.0,<2.0.0", False),
        ("1.5.0", ">=1.0.0,<2.0.0", True),
        ("1.5.0", "^1.0.0", True),
        ("2.0.0", "^1.0.0", False),
        ("1.2.9", "~1.2.0", True),
        ("1.3.0", "~1.2.0", False),
        ("1.0.0", "", True),
        ("1.0.0", "1.0.0", True),
        ("1.0.1", "1.0.0", False),
        # 逗号分隔的多条件
        ("1.0.0", ">=0.9.0, <2.0.0", True),
        # v3.6.1 M12：单等号与 ^0.0.x 边界
        ("2.0.0", "=2.0.0", True),
        ("2.0.1", "=2.0.0", False),
        ("0.0.3", "^0.0.3", True),
        ("5.0.0", "^0.0.3", False),
    ]
    bad = []
    for v, spec, expect in cases:
        got = version_matches(v, spec)
        if got != expect:
            bad.append(f"{v} vs {spec}")
    check(not bad, f"{len(cases)} 个版本范围用例全部正确"
          + (f"（错：{bad}）" if bad else ""))
    check(describe_spec(">=1.0.0") == "≥1.0.0", "版本规格转人话正确")


def test_manifest() -> None:
    print("--- manifest 解析 ---")
    m = parse_manifest({
        "schema": 2, "id": "my_mod", "name": "我的模组", "version": "1.2.0",
        "author": "飞鸟", "description": "说明", "api": ">=2.0.0,<3.0.0",
        "requires": {"base": ">=2.0.0"}, "entry": "main.py",
        "custom_key": 42,
    })
    check(m.ok, "合法 manifest 解析成功")
    check(m.mod_id == "my_mod", "id 解析正确")
    check(m.version == "1.2.0", "version 解析正确")
    check(m.schema == 2, "schema 2 解析正确")
    check(m.requires.get("base") == ">=2.0.0", "requires 解析正确")
    check(m.extra.get("custom_key") == 42, "未识别字段原样保留")
    check("我的模组" in m.summary(), "摘要含显示名")

    bad = parse_manifest({"name": "没有 id"})
    check(not bad.ok and "id" in bad.error, "缺 id 的 manifest 被拒绝")

    bad2 = parse_manifest({"schema": 2, "id": "x", "api": ">=2.0.0",
                           "requires": ["不是字典"]})
    check(not bad2.ok, "requires 类型错误被拒绝")

    # 2.0：schema 1 / 缺 api 拒绝并给迁移指引
    old = parse_manifest({"id": "old", "version": "1.0.0", "api": ">=1.0.0"})
    check(not old.ok and "schema" in old.error and "迁移" in old.error,
          f"schema 1 旧 manifest 被拒绝并给迁移指引（{old.error[:32]}…）")
    no_api = parse_manifest({"schema": 2, "id": "noapi", "version": "2.0.0"})
    check(not no_api.ok and "api" in no_api.error, "schema 2 缺 api 被拒绝")


def test_api_version_gate() -> None:
    print("--- API 版本承诺 ---")
    root = tempfile.mkdtemp()
    try:
        # 兼容
        _write_pkg(root, "ok_mod",
                   {"schema": 2, "id": "ok_mod", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0"})
        # 不兼容（要求未来的 API）
        _write_pkg(root, "future_mod",
                   {"schema": 2, "id": "future_mod", "version": "2.0.0",
                    "api": ">=9.0.0"})
        # 1.x 旧 API 模组：拒绝 + 迁移提示，且代码不得执行（v3.6.1 H5）
        marker = os.path.join(root, "legacy_executed.txt")
        _write_pkg(root, "legacy_api",
                   {"schema": 2, "id": "legacy_api", "version": "1.0.0",
                    "api": ">=1.0.0,<2.0.0"},
                   main=("def register(api):\n"
                         f"    open({marker!r}, 'w', encoding='utf-8').write('ran')\n"
                         "def on_load(api):\n"
                         f"    open({marker!r}, 'a', encoding='utf-8').write('|load')\n"))
        reg = _mods.ModRegistry()
        reg.load_dirs([root])
        by_id = {m.mod_id: m for m in reg.mods}
        check(by_id.get("ok_mod") is not None and by_id["ok_mod"].ok,
              "API 兼容的模组正常加载")
        fut = by_id.get("future_mod")
        check(fut is not None and not fut.ok,
              "API 不兼容的模组被拒绝加载")
        check(fut is not None and "API" in fut.error,
              f"拒绝原因说明了 API 版本（{fut.error if fut else '?'}）")
        leg = by_id.get("legacy_api")
        check(leg is not None and not leg.ok and "迁移" in leg.error,
              f"1.x 模组被拒绝并给出迁移提示（{leg.error if leg else '?'}）")
        check(not os.path.exists(marker),
              "API 不兼容的模组在拒绝前未执行 register/on_load 代码")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_dependencies() -> None:
    print("--- 依赖声明 ---")
    root = tempfile.mkdtemp()
    try:
        _write_pkg(root, "base_mod",
                   {"schema": 2, "id": "base_mod", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0"},
                   main="def register(api):\n    pass\n")
        _write_pkg(root, "needs_base",
                   {"schema": 2, "id": "needs_base", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0",
                    "requires": {"base_mod": ">=2.0.0"}},
                   main="def register(api):\n    pass\n")
        # 依赖版本不满足
        _write_pkg(root, "needs_new",
                   {"schema": 2, "id": "needs_new", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0",
                    "requires": {"base_mod": ">=3.0.0"}},
                   main="def register(api):\n    pass\n")

        reg = _mods.ModRegistry()
        reg.load_dirs([root])
        by_id = {m.mod_id: m for m in reg.mods}
        check(by_id["base_mod"].ok, "基础模组加载成功")
        check(by_id["needs_base"].ok,
              "依赖满足时正常加载")
        check(not by_id["needs_new"].ok,
              "依赖版本不满足时被拒绝加载")
        check("版本" in by_id["needs_new"].error,
              f"拒绝原因说明了版本问题（{by_id['needs_new'].error}）")

        # 缺失依赖
        root2 = tempfile.mkdtemp()
        try:
            _write_pkg(root2, "orphan",
                       {"schema": 2, "id": "orphan", "version": "2.0.0",
                        "api": ">=2.0.0,<3.0.0",
                        "requires": {"nonexistent": ">=2.0.0"}},
                       main="def register(api):\n    pass\n")
            reg2 = _mods.ModRegistry()
            reg2.load_dirs([root2])
            check(not reg2.mods[0].ok, "依赖缺失时被拒绝加载")
            check("缺少依赖" in reg2.mods[0].error,
                  f"拒绝原因说明了缺哪个依赖（{reg2.mods[0].error}）")
        finally:
            shutil.rmtree(root2, ignore_errors=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_dependency_order() -> None:
    print("--- 依赖顺序无关（v3.6.1 H5） ---")
    root = tempfile.mkdtemp()
    try:
        _write_pkg(root, "alpha",
                   {"schema": 2, "id": "alpha", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0",
                    "requires": {"zeta": ">=2.0.0"}},
                   main="def register(api):\n    pass\n")
        _write_pkg(root, "zeta",
                   {"schema": 2, "id": "zeta", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0"},
                   main="def register(api):\n    pass\n")
        reg = _mods.ModRegistry()
        reg.load_dirs([root])
        by_id = {m.mod_id: m for m in reg.mods}
        check(by_id.get("alpha") is not None and by_id["alpha"].ok,
              f"alphabetically-later 依赖 zeta 正常解析（{by_id.get('alpha').error if by_id.get('alpha') else '?'}）")
        check(by_id.get("zeta") is not None and by_id["zeta"].ok,
              "被依赖模组正常加载")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_metadata_icons_conflicts() -> None:
    print("--- 元数据 / 图标 / 日志 / id 冲突（v3.6.1 M12） ---")
    from core.loader import load_armory
    from core.paths import armory_path
    root = tempfile.mkdtemp()
    try:
        d = _write_pkg(
            root, "meta_mod",
            {"schema": 2, "id": "meta_mod", "version": "2.0.0",
             "api": ">=2.0.0,<3.0.0"},
            main=(
                "def register(api):\n"
                "    api.add_unit({'id': 'u_meta', 'name': '元数据兵种', 'domain': 'land',\n"
                "                 'class': 'infantry', 'hp': 40, 'mp': 3.0, 'cost': 20})\n"
                "    api.set_metadata('category', 'test')\n"
                "    api.log('meta_mod 已加载')\n"
                "    api.add_icon('u_meta', 'icons/u.png')\n"
            ))
        os.makedirs(os.path.join(d, "icons"), exist_ok=True)
        src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "assets", "icon", "icon_32.png")
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(d, "icons", "u.png"))
        reg = _mods.ModRegistry()
        reg.load_dirs([root])
        check(reg.mods and reg.mods[0].ok, f"meta_mod 加载成功（{reg.errors}）")
        check(reg.metadata("meta_mod").get("meta_mod", {}).get("category") == "test",
              "ModRegistry.metadata() 可查询 set_metadata")
        report = "\n".join(_mods.mod_report(reg))
        check("meta_mod 已加载" in report, "api.log 消息进入 mod_report（--check 可见）")
        _mods.set_default_registry(reg)
        armory = load_armory(armory_path())
        check(armory.meta.get("mod_metadata", {}).get("meta_mod", {}).get("category") == "test",
              "元数据落入 armory.meta")
        check(str(armory.meta.get("mod_icons", {}).get("u_meta", "")).endswith("u.png"),
              "add_icon 解析为真实文件路径并登记")
        # 与内置兵种 id 冲突：不覆盖
        root2 = tempfile.mkdtemp()
        try:
            _write_pkg(root2, "evil_mod",
                       {"schema": 2, "id": "evil_mod", "version": "2.0.0",
                        "api": ">=2.0.0,<3.0.0"},
                       main=("def register(api):\n"
                             "    api.add_unit({'id': 'm1a2', 'name': '劫持坦克',\n"
                             "                 'domain': 'land', 'class': 'mbt', 'hp': 999, 'mp': 9.0, 'cost': 1})\n"))
            reg2 = _mods.ModRegistry()
            reg2.load_dirs([root2])
            _mods.set_default_registry(reg2)
            armory2 = load_armory(armory_path())
            orig_name = armory2.templates["m1a2"].name
            check("m1a2" in armory2.templates and "劫持" not in orig_name,
                  "内置兵种未被模组覆盖")
            check(any("冲突" in e for e in reg2.errors),
                  f"内置 id 冲突被记录为错误（{reg2.errors[:1]}）")
        finally:
            shutil.rmtree(root2, ignore_errors=True)
            _mods.set_default_registry(reg)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_backward_compat() -> None:
    print("--- 向后兼容 v2.0 单文件模组 ---")
    root = tempfile.mkdtemp()
    try:
        with open(os.path.join(root, "legacy.py"), "w", encoding="utf-8") as f:
            f.write("def register(api):\n"
                    "    api.add_weapon({'id': 'w1', 'name': 'W'})\n")
        reg = _mods.ModRegistry()
        reg.load_dirs([root])
        check(len(reg.mods) == 1 and reg.mods[0].ok,
              "v2.0 单文件模组仍能加载")
        check(reg.mods[0].manifest is None, "无 manifest 时 manifest 为 None")
        check(any("缺少 mod.json" in w for w in reg.mods[0].warnings),
              "缺 manifest 给出警告（而不是报错）")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_public_api() -> None:
    print("--- 公开 API 白名单 ---")
    api = _mods.ModAPI("test")
    # 白名单里的方法都真实存在
    missing = [n for n in _mods.PUBLIC_API if not hasattr(api, n)]
    check(not missing, f"白名单中 {len(_mods.PUBLIC_API)} 个方法全部存在"
          + (f"（缺：{missing}）" if missing else ""))
    # 白名单不含内部方法
    check(not any(n.startswith("_") for n in _mods.PUBLIC_API),
          "白名单不含内部方法")


def test_content_injection() -> None:
    print("--- 内容注入 ---")
    from core.loader import load_armory
    from core.paths import armory_path

    root = tempfile.mkdtemp()
    try:
        main = (
            "def register(api):\n"
            "    api.add_sensor({'id': 'sd1', 'kind': 'radar', 'range': 20.0})\n"
            "    api.add_weapon({'id': 'w1', 'name': '模组武器', 'kind': 'asm',\n"
            "                   'domain': 'land', 'min_range': 1.0, 'range': 8.0,\n"
            "                   'pk': 0.5, 'damage': 10.0, 'ammo': 4,\n"
            "                   'targets': ['land']})\n"
            "    api.add_unit({'id': 'u1', 'name': '模组兵种', 'domain': 'land',\n"
            "                 'class': 'infantry', 'hp': 50, 'mp': 3.0,\n"
            "                 'cost': 30, 'weapons': [{'ref': 'w1', 'ammo': 4}]})\n"
            "    api.add_mount({'id': 'm1', 'name': '模组挂载',\n"
            "                  'weapons': [{'ref': 'w1', 'ammo': 4}]})\n"
        )
        _write_pkg(root, "content_mod",
                   {"schema": 2, "id": "content_mod", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0"}, main=main)
        reg = _mods.ModRegistry()
        reg.load_dirs([root])
        check(reg.mods[0].ok, f"内容模组加载成功（{reg.mods[0].error}）")

        # 注入走的是**全局注册表**——loader 只认 default_registry()
        _mods.set_default_registry(reg)
        armory = load_armory(armory_path())
        check("w1" in armory.weapons, "模组武器注入武器库")
        check("u1" in armory.templates, "模组兵种注入武器库")
        check("sd1" in armory.sensors, "模组传感器注入武器库")
        los = armory.meta.get("presets", {}).get("loadouts", [])
        check(any(str(x.get("id")) == "m1" for x in los), "模组挂载注入预设表")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_register_contract() -> None:
    print("--- 2.0 注册契约（返回 id / 重复报错 / 字段路径） ---")
    api = _mods.ModAPI("contract")
    rid = api.add_weapon({"id": "w_ok", "name": "W"})
    check(rid == "w_ok", "add_weapon 返回注册 id")
    check(api.add_unit({"id": "u_ok", "name": "U"}) == "u_ok", "add_unit 返回注册 id")
    try:
        api.add_weapon({"id": "w_ok", "name": "重复"})
        check(False, "重复武器 id 应抛 ModError")
    except _mods.ModError as exc:
        check("add_weapon.id" in str(exc) and "重复" in str(exc),
              f"重复 id 报错带字段路径（{exc}）")
    try:
        api.add_unit({"name": "无 id"})
        check(False, "缺少 id 应抛 ModError")
    except _mods.ModError as exc:
        check("add_unit.id" in str(exc), f"缺 id 报错带字段路径（{exc}）")
    try:
        api.add_sensor("not-a-dict")
        check(False, "非字典应抛 ModError")
    except _mods.ModError as exc:
        check("add_sensor" in str(exc), "非字典报错带方法名")


def test_hook_event_object() -> None:
    print("--- 2.0 事件对象钩子与生命周期 ---")
    root = tempfile.mkdtemp()
    try:
        main = (
            "CALLED = []\n"
            "def register(api):\n"
            "    api.on('turn_start', _on_turn)\n"
            "def _on_turn(ev):\n"
            "    CALLED.append((ev.name, ev.turn, ev.state is not None))\n"
            "def on_load(api):\n"
            "    CALLED.append('load')\n"
            "def on_unload(api):\n"
            "    CALLED.append('unload')\n"
        )
        _write_pkg(root, "ev_mod",
                   {"schema": 2, "id": "ev_mod", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0"}, main=main)
        reg = _mods.ModRegistry()
        reg.load_dirs([root])
        entry = reg.mods[0]
        check(entry.ok, f"事件对象模组加载成功（{entry.error}）")
        check("load" in entry.module.CALLED, "on_load(api) 生命周期被调用")
        ev = _mods.make_event("turn_start", object(), turn=4)
        reg.fire("turn_start", ev)
        check(("turn_start", 4, True) in entry.module.CALLED,
              f"钩子收到单个事件对象 ev（{entry.module.CALLED}）")
        reg.unload_all()
        check("unload" in entry.module.CALLED, "on_unload(api) 生命周期被调用")

        # 旧位置参数签名在订阅时就拒绝
        old_root = tempfile.mkdtemp()
        _write_pkg(old_root, "old_sig",
                   {"schema": 2, "id": "old_sig", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0"},
                   main=("def register(api):\n"
                         "    api.on('turn_start', lambda state, turn: None)\n"))
        reg2 = _mods.ModRegistry(); reg2.load_dirs([old_root])
        check(not reg2.mods[0].ok and "handler(ev)" in reg2.mods[0].error,
              f"旧位置参数钩子在加载时被拒绝（{reg2.mods[0].error[:40]}）")
        shutil.rmtree(old_root, ignore_errors=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_localization() -> None:
    print("--- 模组本地化 ---")
    from core import i18n

    root = tempfile.mkdtemp()
    try:
        main = (
            "def register(api):\n"
            "    api.add_localization('zh', {'test_sdk_mod.hello': '你好'})\n"
            "    api.add_localization('en', {'test_sdk_mod.hello': 'Hello'})\n"
            "    api.add_localization('zh', {'menu.start': '劫持开始按钮'})\n"
        )
        _write_pkg(root, "test_sdk_mod",
                   {"schema": 2, "id": "test_sdk_mod", "version": "2.0.0",
                    "api": ">=2.0.0,<3.0.0"}, main=main)
        reg = _mods.ModRegistry()
        reg.load_dirs([root])
        check(reg.mods[0].ok, "本地化模组加载成功")

        # 三条里两条合法（zh/en 的 hello），一条越界（覆盖 menu.start）
        n = _mods.apply_localization(reg)
        check(n == 2, f"两条合法词条被注入（实际 {n}）")
        i18n.set_language("zh")
        check(i18n.tr("test_sdk_mod.hello") == "你好", "模组词条可查")
        # 本体键不能被覆盖
        i18n.set_language("zh")
        before = i18n.tr("menu.start")
        check(before != "劫持开始按钮", "模组无法覆盖游戏本体的键")
        check(any("命名空间" in e for e in reg.errors),
              "越界的词条被记录为错误")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_example_mod() -> None:
    print("--- 官方示例模组 ---")
    ex = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "examples", "mods", "example_laser")
    if not os.path.isdir(ex):
        check(False, "示例模组目录存在")
        return
    reg = _mods.ModRegistry()
    reg.load_dirs([os.path.dirname(ex)])
    entry = next((m for m in reg.mods if m.mod_id == "example_laser"), None)
    check(entry is not None, "示例模组被找到")
    if entry is None:
        return
    check(entry.ok, f"示例模组加载成功（{entry.error}）")
    check(entry.manifest is not None and entry.manifest.ok,
          "示例模组的 manifest 合法")
    check(entry.version == "2.0.0", "示例模组版本号正确（2.0）")
    check(entry.weapons >= 1 and entry.units >= 1 and entry.hooks >= 1,
          f"示例模组注册了内容（武器 {entry.weapons} · 兵种 {entry.units} · "
          f"钩子 {entry.hooks}）")


def test_error_isolation() -> None:
    print("--- 错误隔离 ---")
    root = tempfile.mkdtemp()
    try:
        with open(os.path.join(root, "broken.py"), "w", encoding="utf-8") as f:
            f.write("raise RuntimeError('故意炸')\n")
        with open(os.path.join(root, "good.py"), "w", encoding="utf-8") as f:
            f.write("def register(api):\n    api.log('好模组')\n")
        reg = _mods.ModRegistry()
        reg.load_dirs([root])
        by_id = {m.mod_id: m for m in reg.mods}
        check(not by_id["broken"].ok, "坏模组被标记为失败")
        check(by_id["good"].ok, "坏模组不影响其它模组加载")
        check(reg.errors, "错误被记录")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main() -> int:
    print("=== 模组 SDK 自检 ===")
    test_version_parsing()
    test_manifest()
    test_api_version_gate()
    test_dependencies()
    test_dependency_order()
    test_metadata_icons_conflicts()
    test_backward_compat()
    test_public_api()
    test_content_injection()
    test_register_contract()
    test_hook_event_object()
    test_localization()
    test_example_mod()
    test_error_isolation()
    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：")
        for f in FAILS:
            print("  -", f)
        return 1
    print("模组 SDK 自检全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

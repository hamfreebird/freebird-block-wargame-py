# 方块兵棋 · 第十二轮审计报告（v3.6.0）

> 编写：2026-12-31 · 审计基线：**v3.6.0**（commit `7e6ceac`，tag `v3.6.0`）
> **v3.6.1 状态**：本报告所列 H1–H5 / M1–M13 / L1–L6 已在 v3.6.1 处理完毕
> （M11 的编辑器/战役编辑器硬编码中文按建议留给 v3.7 WP-14，其余玩家高频界面已词条化），
> 见 §8 实施结果。
> 范围：以 v3.5.11 → v3.6.0 的 44 个改动文件为主，外加全仓回归；同时对照上一版
> `AUDIT.md` 的 WP-1 … WP-10 逐条验收。
> 方法：35 个 `tools/test_*.py` / `check_*.py` 全部复跑；`test_balance_dist.py --seeds 20
> --turns 20 --gate`；`main.py --sim 20 --map strait_confrontation` 计时；`tools/perf.py
> big256`；对 v3.6 新代码逐段走查，每个疑点写最小复现脚本（结论直接写在条目里）。
> 结论：**门禁全绿、性能与协议迁移目标基本达成，但“绿”不等于守住了**——本轮在
> v3.6 新代码里发现 **5 项高、13 项中、6 项低**问题，其中 6 项已用可重复的最小脚本
> 复现（H1–H5、M5 等）。最要紧的是距离场缓存、存档天气状态、回放待机命令、
> 想定包落盘顺序、模组加载生命周期五处。

## 当前基线（v3.6.1 · 未发版）

> 审计基线为 v3.6.0（判断与证据见 §1–§7）；§8 为 v3.6.1 的实施结果与发版基线。

| 维度 | 本次实测（v3.6.1） |
|---|---|
| 版本 | `core/version.py` = `3.6.1`；tag `v3.6.1` |
| 规模 | core 43 文件 18,204 行 · ui 16 文件 12,934 行 · tools 51 文件 16,196 行 |
| 数据 | 4 想定：海峡对决 128×128/20 回合/13 目标点（蓝47/红58）；草原雷霆 36×36/16（16/14）；海峡屏障 40×40/18（23/20）；新兵训练场 20×14/8（9/5）；65 兵种 / 71 武器 / 28 传感器 / 15 挂载预设 / 11 编队预设 / 2 战役 |
| 协议常量 | `SAVE_VERSION=7` · `REPLAY_VERSION=4` · `API_VERSION=2.0.0` · `PACKAGE_VERSION=3` · `MANIFEST_SCHEMA=2` |
| 自检 | 35 个 test/check 脚本全部 exit 0；`ruff check .` 0 告警；`check_docs` / `check_sdk` / `check_workflows` 通过；`main.py --check` 0 错误（24 条 `[警告]` + 13 条 `[信息]`）；`diag 20` 0 错误；`smoke_test` 通过 |
| 平衡（20 种子） | 草原 5:12:3（fire 1404）· 海峡 4:16（fire 561）· 屏障 5:12:3（fire 460）· 训练场 11:9（fire 691）；最高胜率 80%，`--gate` rc=0，基线已写入 `tools/balance_baseline.json` |
| 性能 | 海峡 20 回合双 AI 21.8 s（目标 ≤60 s，部署微调后量级不变）；`big256` 整帧 6.6 ms（预算 16.7 ms） |
| 已核实通过 | v5/v6/v7 存档迁移可读、v6 的 rng 逐位一致、v7 往返与新增字段往返幂等；v3 回放可读拒绝；schema 1 / 缺 `api` 的 manifest 拒绝且不执行代码；两个示例模组按 2.0 加载；v4 篡改 `commands` 与 `turn_offsets` 均被拦截 |

---

## 0. 结论与速览

### 0.1 一句话结论

v3.6 的“协议与地基”交付面很大，**主线是成立的**：存档分区迁移、回放 v4 结构、
SDK 2.0 事件对象、想定包 v3、距离场性能与跨海 AI、20 种子闸门都确实落地并过检。
问题集中在同一类模式：**新契约只修了“写”和“拒绝”的一半，没修“读”和“消费”的另一半**——
数据写进文件没人读（v4 回放字段、包清单字段、`log_dropped`），能力开了口没人调用
（`on_unload`、`add_icon`、`set_metadata`、`log`），校验规则只覆盖了部分入口
（包导入只校验了地图；`--check` 的模组检查根本跑不起来），缓存键少了一维（阵营）。

### 0.2 发现速览

| 编号 | 级别 | 主题 | 主要位置 |
|---|---|---|---|
| H1 | 高 | 距离场通行代价缓存漏了阵营，敌/我工事代价双方串用 | `core/pathfind.py:387,434,457` |
| H2 | 高 | 存档漏存 `env_track`（天气/风）与 `rule_flags`；读档后天气回退 | `core/save.py:262-301`、`core/engine.py:220`、`core/hooks.py:522-527` |
| H3 | 高 | 回放 `CMD_HOLD` 不还原 `u.mp=0`，实机与回放分叉 | `ui/app.py:4039-4044`、`core/replay.py:152-154` |
| H4 | 高 | 想定包先写地图后校验 armory/replay；坏清单抛 ValueError 可终止进程 | `core/pkg.py:100,356-396`、`ui/app.py:1101-1112` |
| H5 | 高 | 模组加载生命周期：API 校验晚于执行、依赖按文件名排序、`on_unload` 从不调用 | `core/mods.py:541-556,590,739-754`、`ui/app.py:4718-4722` |
| M1 | 中 | `--check` 的模组检查恒失败（`load_all` 不存在）且查错目录 | `main.py:97-112`、`core/mods.py:797-809` |
| M2 | 中 | 缺 `version` 的旧档兼容路径回归；`_seed_from_save` 取顶层数据导致恒为 None | `core/save.py:118-123,324-335,391/398` |
| M3 | 中 | 规则 K5 遗留：`enabled` 收进白名单却未解析；`set_flag` 无读取方且不入档 | `core/hooks.py:61,313-319,422-424` |
| M4 | 中 | 回放 v4 元数据只写不读；`turn_offsets` 不校验；命令流重复存 +109% | `core/replay.py:274-306`、`SDK.md:915` |
| M5 | 中 | 港口校验以“邻水”代替“可停靠”：10 港 8 个不可停船，漏报/误报各一 | `core/validate.py:150-166`、`core/facility.py:139-141` |
| M6 | 中 | 想定包残项：UI 丢弃 `notes`/`replaced`；`min_game_version` 不校验；包内清单/武器库无大小上限 | `ui/app.py:1101-1112`、`core/pkg.py:66-70,307-308,364-367` |
| M7 | 中 | 门禁盲区：K8 变异断言自证；回放快照不含地块/天气/卫星；v7 fixture 未读；距离场无参考对照 | `tools/test_bus.py:135-145`、`core/replay.py:578-611`、`tools/test_save.py:292-306` |
| M8 | 中 | 推演驱动四份拷贝，且绕过 `end_player_turn/begin_ai_phase/finish_ai_turn` | `main.py:182-204` 等四处 |
| M9 | 中 | 平衡基线只写不读；`turns` 记请求值非实际；平局可被当成偏斜方 | `tools/test_balance_dist.py:96-130`、`ci.yml:176` |
| M10 | 中 | 文档与实现不符：SDK §5.5/5.6/5.7、GAME_GUIDE §6.8/§20.7、MIGRATION 回放预览、示例 1.x 文档 | 见条目 |
| M11 | 中 | 8 语言未覆盖 UI 硬编码中文（回放/导入浮层、设置消息、编辑器等） | `ui/replaydlg.py:154,219,235-236` 等 |
| M12 | 中 | 模组 SDK 2.0 其余偏差：3 个公开 API 空转；跨模组/内置 id 可静默覆盖；版本比较缺口 | `core/mods.py:262-286,321-323,611-665`、`core/mod_manifest.py:149-168` |
| M13 | 中 | CI / 发布 / 校验输出：macOS 45 步复制；Release 正文硬编码 v3.6.0；`--check` 把 warn 显示为提示 | `.github/workflows/*.yml:109-115`、`main.py:71-75` |
| L1 | 低 | 死代码 / 重复语句 / 未用变量（ruff 宽规则 97 条） | `core/pathfind.py:139-140,188-189` 等 |
| L2 | 低 | `list_slots` 把损坏槽显示为空槽；v7 仍整档 `json.load` | `core/save.py:637-652` |
| L3 | 低 | `replay_v3_dump.py` 遇到坏 `turn`/`args` 抛未捕获异常 | `tools/replay_v3_dump.py:53,58-59` |
| L4 | 低 | `field_to_goal(limit=...)` 语义变窄未文档化；缓存注释仍写 `map_epoch` | `core/pathfind.py:335-345`、`core/engine.py:153` |
| L5 | 低 | 读档只显示第一条迁移说明；缺失模板单位/未知统计键静默跳过 | `ui/app.py:1822-1825`、`core/save.py:409-412,585-588` |
| L6 | 低 | 数据债与旧基线误差：31 条 `--check` 提示；旧 AUDIT 的 6 目标点/9 编队/行数均不准 | `data/maps/*.json` 等 |

---

## 1. 高优先级

### H1 · 距离场通行代价缓存漏了阵营：工事代价被双方串用 · 高

**位置**：`core/pathfind.py:386-387`（`_field_cache` 键）、`:434`（`_field_trav` 键）、
`:457-458`（工事归属分支）。

**证据**：预计算通行代价表 `trav` 的键是 `(movement_profile(unit), epoch)`，但表里
的工事附加代价按 `t.fort_owner is not unit.side` 计算；`_field_cache` 的键
`(goal, movement_profile(unit), tier, epoch)` 同样不含 `side`。两个阵营只要机动剖面
相同（同为陆地非两栖），就共用同一张表——先算的那一方决定另一方看到的是“敌人工事”
还是“己方工事”。

最小复现（训练场，`(2,5)` 设为红方 Lv3 工事、目标 `(2,3)`、双方单位同起点 `(2,6)`）：

| 顺序 | 参考值（`tile_move_cost` Dijkstra） | 距离场返回 |
|---|---:|---:|
| 蓝先算 → 红再查（红走自家工事） | 3.000 | **3.828**（被当成敌施工事） |
| 红先算 → 蓝再查（蓝走敌工事） | 3.828 | **3.000**（被当成自家工事） |

**影响**：AI 的机动梯度（`core/ai.py:727` 的 `field_to_goal`）与 `ai_tactics.evaluate_reach`
/ `path_cost_to` 的代价判断会在有工事的图上系统性偏向/避开错误目标；影响强度取决于
谁先查询，属于隐蔽的“评估顺序依赖”。`find_path` / `flood_reachable` 未受影响，因此
UI 路径与 AI 梯度会给出不同的成本口径。

**建议**：`tkey` 与 `ck` 都加入 `unit.side`（或拆出“纯地形”与“工事归属”两张表，后者按
`(profile, epoch, side)` 键）；在 `test_ai_tactics` 增加一条与 `tile_move_cost` 参考
Dijkstra 的逐格对照断言（含红/蓝两种工事归属与两种查询顺序）。

### H2 · 存档漏存天气轨道（`env_track`）与 `rule_flags` · 高

**位置**：`core/save.py:262-301`（`state` 写入字段清单没有 `env_track` / `rule_flags` /
`spectator`）；`core/engine.py:220`（每次开局/读档都从想定重建）；`core/hooks.py:522-527`
与 `core/events.py:328-329`（规则/事件把 `track.mode="fixed"`）。

**证据**：v3.6 顺手修好了训练场示例规则的 `weather` 字段（原误写 `value`，规则从未生效），
现在该规则与第 3 回合的天气事件都会真正改天候。但读档会重新执行
`EnvironmentTrack.from_scenario(scenario)`，把 `mode/fixed` 丢掉：

```
训练场，seed=5，推进到第 5 回合：存档前 weather=fog
load_game 后：weather=clear（env_track.mode 回到 fixed:clear）
```

**影响**：任何经历天候事件/规则改天候的对局，读档后探测距离、烟幕漂移、`weather_is`
条件全部回到初始值；同一局在“读档线”和“不读档线”、回放与原局之间分叉。`rule_flags`
则既没有条件读取方（见 M3），又完全不进存档，属于双重悬空。

**建议**：在 `state` 中序列化 `env_track` 的最小可恢复状态（`seed/mode/fixed/day_length`
以及 `random` 链可重建则不需要 `_chain`）；`rule_flags` 若保留则一并入档；补
`spectator` 布尔值（观战存档读回会退回有雾视角）。同时在 `test_save` 加
“天气事件后存档→读档天气不变”的断言。

### H3 · 回放 `CMD_HOLD` 不还原 `u.mp=0` · 高

**位置**：`ui/app.py:4039-4044`（`_standby` 现场把 `u.mp = 0.0` 再记 `CMD_HOLD`）；
`core/replay.py:152-154`（`apply_command` 只 `return True`）。

**证据**：`core/replay.py` 开头承诺“玩家点的与回放跑的是同一行代码”。但实机待机是
UI 直接改单位状态，回放执行器什么都没做：

```
训练场：蓝色单位 mp=3.4；apply_command(CMD_HOLD) 后 mp 仍为 3.4（实机为 0.0）
```

**影响**：只要玩家使用过“待机”，回放中该单位仍保有剩余机动点。后续若同一回合再有
涉及该单位的命令/判定（或规则、快照比较 `mp`），回放与原局分叉；`snapshot` 确实把
`mp` 放进比对（`core/replay.py:599`），只是现有测试从未从 UI 路径产生过待机命令。

**建议**：在 `apply_command` 的 `CMD_HOLD` 分支里查找单位并置 `u.mp = 0.0`（并校验
uid 存在）；补一条测试：用 `App` 走 `_standby` 后再导出/重演，与实机快照全等。

### H4 · 想定包先落盘后校验；坏清单 `ValueError` 可终止进程 · 高

**位置**：`core/pkg.py:356-362`（先写地图）→ `:364-376`（才读 `armory.json` 并合并）→
`:381-396`（才读回放）；`:100`（`int(d.get("version", 0))`）；`ui/app.py:1101-1112`
（只捕获 `PackageError`）。

**证据**：

1. **落盘顺序**：构造一个含坏 `armory.json`、无校验和的包导入，抛出
   `PackageError: 包内 armory.json 不是合法 JSON`，但目标目录里已经留下了
   `training_ground.json`——同名想定已被覆盖。回放超限/校验失败同样发生在
   地图写入之后。
2. **异常类型**：把 `package.json` 的 `version` 改成 `"abc"`，`inspect_package` /
   `import_package` 直接抛 `ValueError: invalid literal for int() with base 10: 'abc'`。
   `import_package` 的 `except` 只接 `PackageError/BadZipFile/OSError/JSONDecodeError`，
   UI `_import_package` 又只接 `PackageError`，异常会一路上抛到 `App.run` 之外：`main.py:236-238`
   直接调用 `App().run()`，而 `ui/app.py:4725-4732` 的 `main()` 只打印栈并返回 1，进程退出。

**影响**：与 `GAME_GUIDE.md:1295`“全部通过才写进用户目录”“坏包不会留下半份想定”
直接矛盾；一个坏包能在拒绝前覆盖玩家已有想定。清单字段脏则从“报错”升级为“崩游戏”，
违背“坏档只让读取失败”的既有约束。

**建议**：先完成三部分校验（地图、armory、replay、校验和）与全部解析，再统一落盘；
落盘与 `_merge_armory` 放在校验之后；`from_dict` 的 `int()` 包进 `try` 并翻译为
`PackageError`；`inspect_package` 同样兜底；UI 捕获 `Exception` 或至少
`PackageError` + `ValueError`。

### H5 · 模组加载生命周期：校验晚于执行、依赖按文件名排序、`on_unload` 从不调用 · 高

**位置**：`core/mods.py:536-556`（先 `exec_module`/`register`/`on_load`，后
`_check_api_version` / `_check_requirements`）；`:590`（依赖只查已加载的 `self.mods`）；
`:739-754`（`unload_all`）；`ui/app.py:4718-4722`（`run()` 的 `finally` 没有卸载）。

**证据**：

1. **API 不兼容仍在执行代码**：schema 2、`api: ">=1.0.0,<2.0.0"` 的 `legacy_mod`，加载结果
   `ok=False`、错误给了迁移提示，但模组自己的 `register()` 与 `on_load()` 都执行了
   （现场生成了 `register ran|on_load ran` 标记文件）。`SDK.md:719` 写的是“拒绝加载……
   **不执行模组代码**”；只有 schema 1/缺 `api` 在 `load_package:494-501` 做到了先拒绝。
2. **依赖判定依赖文件名顺序**：同目录 `alpha` 依赖 `zeta`（`requires: {"zeta": ">=2.0.0"}`，
   二者 manifest 均合法），因 `load_dir` 按 `sorted(os.listdir)`（`:458`）先加载 `alpha`，
   `_check_requirements` 的 `loaded` 里没有 `zeta` → `alpha` 被拒“缺少依赖模组 'zeta'”，
   而后面的 `zeta` 正常加载。测试里依赖对恰好是 `base_mod` < `needs_base`，永远踩不到。
3. **`on_unload` 生产路径为死代码**：`grep unload_all` 只命中 `core/mods.py:739` 与
   `tools/test_sdk.py:333`；`App.run()` 的 `finally` 只存配置、停 LLM、`pygame.quit()`。
   两个官方示例都定义了 `on_unload(api)`，但真实运行永远不会触发。

**影响**：1.x 模组的 `register`/`on_load` 会在被拒绝前产生副作用（写文件、改全局状态）；
合法模组的依赖能否加载取决于目录字母序；模组清理逻辑永不执行。三者都与 SDK 2.0
“明确的 2.0 契约”的宣传不符。

**建议**：把 `_check_api_version` 移到 `exec_module` 之前（manifest 已给出 api 范围，
无需先跑代码）；依赖检查改为两阶段（先全部加载/登记，再统一校验依赖，或按需递归解析
并检测环）；在 `App.run()` 的 `finally` 调用 `self.mods.unload_all()` 并把 `errors`
并入报告；`_check_api_version` 的错误文案按“低于/高于当前 API”分别措辞。

---

## 2. 中优先级

### M1 · `--check` 的模组检查恒失败，且查错目录 · 中

**位置**：`main.py:97-112`；`core/mods.py:797-809`。

**证据**：`_check_mods` 用 `reg = ModRegistry(); reg.load_all(mod_dir)`，但
`ModRegistry` 只有 `load_dir(s)`，没有 `load_all`（`load_all` 是模块级函数）。异常被
`except Exception` 吞成一行 `[模组检查失败] 'ModRegistry' object has no attribute
'load_all'`（用临时 `data_root` + 一个 `mods/hello.py` 复现）。另外它查的是
`data_root()/mods`，而 app 实际从 `default_mod_dirs()`（`user_writable_dir()/mods` +
`data_root()/data/mods`）加载——用户装在用户目录的模组根本不会被 `--check` 看到。

**影响**：WP-3 验收第 4 条“`--check` 显示模组注册结果（含错误）”在真实带模组环境
必然失败；K9 的修复形同虚设。

**建议**：`_check_mods` 用 `core.mods.load_all()`（或 `ModRegistry().load_dirs(default_mod_dirs())`），
输出 `mods.mod_report(reg)` 以带出警告与 `api.log` 消息；补一个 `--check` fixtures 测试。

### M2 · 缺 `version` 的旧档兼容路径回归；`_seed_from_save` 取错层级 · 中

**位置**：`core/save.py:118-123`（缺 `version` 的 rng 兜底）、`:324-335`（`_seed_from_save`）、
`:391` 与 `:398`（调用处传 `data`，rng 实际在 `state_data`）。

**证据**：

1. 把 v6 fixture（平铺结构）删掉 `version` 后 `load_game` 报
   `SaveError: 存档格式错误：缺少 state 分区（当前格式 v7）`：`migrate_save` 看到顶层
   `rng` 就把 `version` 直接标成 7，却没把平铺字段搬进 `state`，随后被 v7 结构检查拒绝。
   v3.4.4 专门修过“缺 version 但有合法 rng 的旧档”这条路径，v3.6 改结构时回归了。
2. `_seed_from_save(data)` 读的是 `data["rng"]` / `data["seed"]`（v7 顶层没有这些键），
   而 `state_data` 里的 `rng` 还没被用于建流；因此它**永远返回 None**。v7/v6 的 rng 随后被
   `setstate` 覆盖所以看不出来；但 v5（`rng=None`）即便旧档里带了 `seed` 也会被丢弃，
   用新随机种子起流，与 `_migrate_5_to_6` 的说明“从种子重新起流”不符。

**建议**：缺 `version` 时按结构判定：有 `state` 字典 → 当前版本；有平铺 `rng` → 按 v6
走迁移链；都不满足才报错。`_seed_from_save` 改为接收 `state_data`（同时兼容顶层旧字段），
补一条“v6 平铺档缺 version 可读”“v5 带 seed 的档读后 seed 不变”的断言。

### M3 · 规则 K5 遗留：`enabled` 收进白名单未解析；`set_flag` 无读取方 · 中

**位置**：`core/hooks.py:61`（`_RULE_KEYS` 含 `"enabled"`）、`:313-319`（`Rule.parse`
不读 `enabled`）、`:422-424`（`set_flag` 写入 `state.rule_flags`）；`core/engine.py:198`
（初始化为空）；`SDK.md:506`（称“供后续条件读取”）。

**证据**：`parse_rules([{"id":"off","enabled":False,...}])[0].enabled` 实测为 `True`。
`rule_flags` 全仓只有 `engine` 初始化与 `hooks` 写入、以及 `test_hooks` 断言写入，没有
任何条件/效果/UI/存档读取它；`_CONDITION_KEYS` 也没有 `flag` 类条件。K5 的目标是
“未知字段不再静默”，但把 `enabled` 列为已知字段却忽略其值，比拼错字段更隐蔽——作者写
`"enabled": false` 会以为规则被停用，实际照跑，且 `--check` 不告警。

**建议**：`Rule.parse` 读取 `enabled=bool(raw.get("enabled", True))`；`set_flag` 要么补
一个读取它的条件类型（如 `flag_is`）并纳入存档，要么从 `EFFECT_TYPES`/SDK/GAME_GUIDE
移除；`--check` 对 `enabled=false` 的规则至少不误报。

### M4 · 回放 v4 元数据只写不读；`turn_offsets` 不校验；命令流重复存 · 中

**位置**：`core/replay.py:274-285`（`verify_integrity`）、`:300-303`（`to_dict` 同时写
`commands` 与 `turns`）；`ui/replaydlg.py:23-37` 与 `ui/replayplayer.py`（无 `turns` /
`turn_offsets` / `result` 引用）；`SDK.md:915`、`MIGRATION_v3.6.md:102-104`（承诺回放条
按回合定位、结果摘要供列表预览）。

**证据**：

1. **只写不读**：`grep turn_offsets|turn_hashes|\.result` 在 `ui/`、`main.py` 无命中；
   `ReplayItem` 没有 `result` 字段，回放列表不显示胜负/VP，播放器 `seek()` 仍按命令下标
   而非回合。`turns`/`turn_offsets` 的唯一用途是 `verify_integrity` 的完整性检查。
2. **偏移没校验**：手工把 `turn_offsets` 改为 `[999, 999]` 后 `ReplayFile.load` 仍成功
   （只校验了长度/类型/哈希与 `flat == commands`），偏移是纯装饰数据。
3. **体积翻倍**：10,000 条合成命令的回放，v4 完整 JSON 1,731,985 字节，仅 `commands`
   的版本 829,169 字节，**多出 109%**——`turns` 是 `commands` 的完整副本。

**建议**：二选一——要么把 v4 字段接到 UI（回放列表读 `result`、进度条按 `turn_offsets`
跳转）并在 `verify_integrity` 校验偏移合法性（如 `turn_offsets[0]==0`、严格递增、
与 `turns` 长度一致）；要么只保留 `turns` 为唯一命令存储、加载时重建 `commands`，
把文件体积降下来。文档在实现前不宜先写成“已支持”。

### M5 · 港口校验用“邻接水域”代替“可停靠地块” · 中

**位置**：`core/validate.py:150-166`；`core/facility.py:139-141`（舰艇补给要求单位所在格
`facility is PORT`）；`core/model.py:245-246`（`passable_sea = WATER/COAST`）。

**证据**：`_check_facilities` 只检查四邻是否有 `WATER`，但舰艇实际只能停在
`terrain in (WATER, COAST)` 的格上。逐港核对：

| 想定 | 港口 | 地形 | 可停船 | 邻水 | `--check` 是否报 `port_inland` |
|---|---|---|---|---|---|
| 海峡屏障 | (8,19) | urban | 否 | 否 | 报 |
| 海峡屏障 | (31,21) | urban | 否 | 是 | **不报（漏报）** |
| 海峡对决 | (10,40)/(55,29)/(61,54) | mountain | 否 | 否 | 报 |
| 海峡对决 | (78,52)/(76,88) | forest | 否 | 否 | 报 |
| 海峡对决 | (88,96) | desert | 否 | 否 | 报 |
| 海峡对决 | (6,74) | coast | **是** | 否 | **报（误报）** |
| 海峡对决 | (9,55) | coast | 是 | 是 | 不报 |

即 10 个港口中 **8 个无法被舰艇停靠**（`strait_shield` 的 2 个全部失效，`strait_confrontation`
只有 2 个可用）；校验器报出的 8 条里 1 条误报、另漏 1 条。

**影响**：港口仍可作为补给源半径覆盖海域，但舰艇无法在港口格 `service_tile` 完成
加油/挂弹/维修；对海峡两张海空图是实质性的设计缺陷，且校验器给出了错误清单。

**建议**：校验改为检查 `t.passable_sea`（或 `tile_move_cost` 对海/潜是否可入），对
“邻水但非 passable_sea”的港口给专门提示；数据修正建议把港口挪到 `COAST` 且邻水的格，
或把格地形改为 coast。修数据后需重跑 20 种子基线。

### M6 · 想定包残项：UI 丢弃提示、`min_game_version` 不校验、包内文件无大小上限 · 中

**位置**：`ui/app.py:1101-1112`；`core/pkg.py:66-70,132-137,203-205,307-308,364-367`。

**证据**：

- `_import_package` 只使用 `res.added_maps/manifest.name/added_templates`，**`res.notes`、
  `res.replaced`、`res.replay_version` 全被丢弃**。`pkg.py:393-396` 精心写出的“包内回放
  旧格式不可播”、`:404-410` 的版本兼容说明/覆盖同名想定提示，在 GUI 里一个字都看不到；
  `GAME_GUIDE.md:1285` 的“导入时会提示，想定照常导入”在 UI 上不成立。
- `PackageManifest.min_game_version` / `created_by` 写入后在导入、校验、UI 均无读取方；
  声明 `min_game_version: "3.7.0"` 的包在 3.6 里静默导入。`compat_note()` 只看
  `game_version`。
- K7（单文件 32MB 上限）只覆盖了 `maps/*` 与 `replay.bwrep`；`package.json`（`:307-308`）
  与 `armory.json`（`:365-366`）仍是 `f.read()` 无上限，一个高压缩比恶意包可在这两处
  撑爆内存。

**建议**：UI 把 `res.notes` 拼进状态栏（至少显示前两条，含覆盖提示）；导入前检查
`min_game_version`（超过当前版本时警告或要求确认）；`inspect_package`/`armory.json`
统一走 `MAX_ENTRY_BYTES` 限读。

### M7 · 门禁盲区：K8 变异断言自证、回放快照窄、v7 fixture 未读、距离场无参考对照 · 中

**位置**：`tools/test_bus.py:135-145`；`core/replay.py:578-611`；`tools/test_save.py:292-306`；
`tools/test_ai_tactics.py:191-209`。

**证据**：

- **K8 的“变异断言”是同义反复**：`bad_cat = dict(cat); bad_cat["ghost_event"]=...;
  ghost = [e for e in bad_cat if e not in HOOK_EVENTS]`——它对自己刚造出来的拷贝做一次
  孤立的列表推导，并没有调用“实际的检查逻辑”，也没有临时改真模块后确认测试会红。
  真把 `CATALOGUE` 或 `HOOK_SIGNATURES` 改坏时，这两行仍然打印 `[OK]`。正确做法是
  临时 patch 真模块（或抽一个 `_check_catalogue()` 函数）再断言失败。
- **回放一致性只比 `snapshot`**：快照只含 `turn_count/vp/over/winner/units(部分字段)/
  casualties/log`（`replay.py:584-611`），不含地块归属/设施血量/工事/烟幕、天气轨道、
  卫星情报、规则 fired/flags；而测试是“同一套 `apply_command` 跑两遍”的自洽比较，
  没有“UI 实机操作 → 导出 → 重演”的对照。H3 这类实机/回放分叉天然漏检。
- **v7 fixture 是摆设**：`tools/fixtures/save_v7.json` 存在，但 `test_save` 只读 v5/v6；
  v7 fixture 的 `meta.game_version` 还是 `"3.5.11"`（从 v6 迁移后再落盘的残留）。
- **距离场测试仅验证缓存身份**：`test_ai_tactics:196-209` 只断言“同参数同对象”“不同
  剖面条目增加”，没有任何数值对照（见 H1），因此阵营维缺失完全测不出来。

**建议**：K8 改为真 patch/真失败的变异断言；`snapshot` 增补地块、天气、规则、卫星摘要；
增加一条 `App` 操作路径导出回放再与实机快照比对的端到端用例；`test_save` 读 v7 fixture；
距离场加参考 Dijkstra 对照与两侧查询顺序用例。

### M8 · 推演驱动四份拷贝，且绕过实机相位函数 · 中

**位置**：`main.py:182-204`、`tools/simcheck.py:44-60`、`tools/test_balance_dist.py:53-75`、
`tools/test_replay.py:66-85`（另有 `core/replay.run_ai_turn` 第五种写法）。

**证据**：四处都手写 `st.phase="player"; play(BLUE); resolve_missiles(); refresh_detection();
st.phase="ai"; play(RED); resolve_missiles(); refresh_detection(); st._advance_turn()`，
跳过 `end_player_turn()`（含 `_check_end`）、`begin_ai_phase()`（含 `pending_directive`
消费/日志/中性决心处理）、`finish_ai_turn()`。本次用 `training_ground`/`steppe_thunder`
seed 1–3 对比“裸驱动 vs 实机流程”10 回合结果一致（VP 与回合数相同），说明当前无行为差；
但任何对相位函数的后续修正都不会自动进入推演/平衡闸门/回放测试。

**建议**：抽出唯一的无界面驱动（如 `core/sim.py: run_match(scenario, seed, turns)`，
内部调用 `end_player_turn/begin_ai_phase/ai_step/finish_ai_turn`），四处统一引用；
`run_ai_turn` 也复用它。

### M9 · 平衡基线只写不读；`turns` 记请求值；平局算偏斜 · 中

**位置**：`tools/test_balance_dist.py:96-130`；`.github/workflows/ci.yml:176`。

**证据**：全仓没有任何代码读取 `tools/balance_baseline.json`（只有文档和 `--write-baseline`
写入）；CI 在 main 上把基线重写到临时 runner 后随 job 消失，**没有“与基线对比/回归”
这一步**。基线里 `turns` 记录的是 `args.turns`（20），但训练场实际回合上限 8、海峡屏障 18，
`summary` 的回合数并非实际值。`top, count = max(wins.items())` 把平局 `D` 也作为候选：
若 20 局里 17 平、2 蓝、1 红，会被报成“D 方 17/20 胜（85%）偏斜”。

**建议**：加 `--baseline <path>` 读取并与本次比较（胜率/ fire 变化超阈值告警或失败）；
按实际 `st.turn_count-1` 记录回合；`top` 只在 B/R 中取，平局率单独报告；CI 不再把
tracked 基线当临时文件写。

### M10 · 文档与实现不符（SDK / GAME_GUIDE / MIGRATION / 示例 / README） · 中

| 位置 | 文档说法 | 实际 |
|---|---|---|
| `SDK.md:719` | api 1.x / 不兼容 manifest“不执行模组代码” | schema 2 的 api 1.x 会先执行 `register`/`on_load`（H5） |
| `SDK.md:710` | 版本范围支持 `=` | `version_matches("2.0.0","=2.0.0")` → **False**（只处理 `==`） |
| `SDK.md:697` | 本地化“键随便起，只要不覆盖本体键” | `apply_localization` 要求 `mod_id.` 或 `mod.` 前缀，否则跳过并记错 |
| `SDK.md:915`、`MIGRATION_v3.6.md:102-104` | 回放条按 `turns/turn_offsets` 定位、`result` 供列表预览 | UI 无任何消费者（M4） |
| `GAME_GUIDE.md:1295` | 包“全部通过才写进用户目录” | armory/replay 出错时地图已写入（H4） |
| `GAME_GUIDE.md:3231` | “回放格式升到 **v3** 的原因” | 当前已是 v4，应为 v4 |
| `examples/mods/example_orbital.py:28-32` | 钩子仍写 `(state, attacker, ...)` 1.x 签名、“只需导出 register” | 代码已是 `handler(ev)` + `on_load`/`on_unload`；官方模板会误导新作者 |
| `README.md:271-297` | 已发布列表从 v3.5.10 直接跳到 v3.6.0 | 缺 v3.5.11（v3.5 系列终版） |

另 `SDK.md:719` 同一行的错误文案把任何不匹配（包括 `>=9.0.0` 未来 API）都说成
“1.x 模组需迁移”，见 `core/mods.py:578-581`。

### M11 · 8 语言未覆盖 UI 硬编码中文 · 中

**位置**（AST 扫描，未包 `tr()` 的中文字符串常量）：
`ui/replaydlg.py:154,219,235-236`（8 处）、`ui/importdlg.py:171,232,244-245`（5 处）、
`ui/settings.py:221,256,257,286`（10 处）、`ui/editor.py`（98 处）、
`ui/campaign_editor.py`（41 处）、`ui/app.py`（11 处）、`ui/mapview.py`（2 处）。

**证据**：`lang_check.py` 报 795 词条 × 8 语言 100% 覆盖，但它只检查 `data/lang/*_ui.json`
与 `tr()` 调用；`ReplayDialog` 的“播放 / 取消 [Esc] / AI 对战 · 种子 / 无法读取”、
`ImportDialog` 的“导入 / 取消 [Esc] / 张想定”以及设置面板的操作反馈 `self.message`
都不走词条表。英文界面打开回放/导入浮层仍是中文按钮，与 README“8 种语言界面”不严格相符。

**建议**：把浮层/设置消息补进词条表并接 `tr()`；`lang_check` 增加 AST 硬编码扫描
（至少对 `ui/*.py` 中的 CJK 字面量计数并把新增数作为回归门禁）；编辑器可整体排期
（已知体量大），先处理玩家高频的回放/导入/设置。

### M12 · 模组 SDK 2.0 其余偏差：3 个公开 API 空转、跨模组覆盖、版本比较 · 中

**位置**：`core/mods.py:262-269`（`add_icon`）、`:284-286`（`set_metadata`）、`:321-323`
（`log`）、`:611-665`（`apply_to_armory`）、`:213-236`（`_register_id`）；
`core/mod_manifest.py:149-168`（`version_matches`）；`core/mods.py:517-523`（`load_file`）、
`core/mod_manifest.py:271-287`（`find_manifest`）；`core/mods.py:633-638`（重复 except）。

**证据**：

- `PUBLIC_API` 10 个方法里，`add_icon` / `set_metadata` / `log` 的写入值
  （`entry.api.icons` / `metadata` / `messages`）在全仓没有任何读取方：图标系统只认
  `icon_packs`，`mod_report` 也不打印 `messages`。SDK §5.3 仍把它们列在正式契约内，
  两个官方示例都调用了 `api.log` 与 `add_icon`。
- **跨模组 / 与内置 id 冲突不报错**：`_register_id` 的 `_used_ids` 是每个 `ModAPI` 实例
  私有的；`apply_to_armory` 直接 `armory.templates[t.id] = t` / `weapons[w.id] = w`。
  实测模组注册 `{"id":"m1a2","name":"劫持坦克","hp":999,...}` → 注入 1 条、errors 为空，
  内置 `m1a2` 被覆盖；两个模组注册同一 `w_dup` → 都“成功”，后加载者覆盖前者且无报错。
  与“重复 id 直接 `ModError`”的 2.0 契约只在同一模组内部成立。
- `version_matches("5.0.0","^0.0.3")` 返回 **True**（`base[0]==0 且 base[1]==0` 时无上界分支）。
- `load_file` 用 `find_manifest` 向上找 3 层（`:521`）；实测 `mods/` 根目录放一个
  `mod.json` 后，同目录 `solo.py` 会继承该 manifest 的 `api`，被以“API 不匹配”拒绝，
  且错误文案仍说“1.x 模组需迁移”。
- `apply_to_armory` 传感器注入处有两个连续相同的 `except Exception`（`:633-638`），
  第二个永不执行（ruff B025 会报，但项目只开了 6 条规则）。

**建议**：`add_icon` 接到图标系统或从 `PUBLIC_API`/SDK 移除；`set_metadata` 提供查询
入口（如 `reg.metadata(mod_id)`）或移除；`log` 汇入 `mod_report`/`--check`/启动日志；
跨模组与内置 id 冲突在 `apply_to_armory` 里检测并记入 `errors`（不覆盖，或按显式
“覆盖”字段放行）；`version_matches` 支持 `=` 并修 `^0.0.x`；`load_file` 只在同目录
或明确声明的 manifest 中查找；删重复 `except`。

### M13 · CI / 发布 / 校验输出的小账 · 中

**位置**：`.github/workflows/ci.yml`（`verify` 46 步 vs `verify_macos` 45 步）；
`.github/workflows/release.yml:109-115`；`main.py:71-75`。

**证据**：

- `verify_macos` 复制了 `verify` 的 45 个步骤（除 20 种子闸门外的全部），两份 200 多行
  的 YAML 只靠人工同步——下次往 `verify` 加检查步骤，macOS job 不会获得，除非记得改两处。
- `release.yml` 的 `body:` 把“v3.6.0 是破坏性更新 / v3.5.11 观看旧回放 / SDK 2.0”写死，
  下一个 tag（v3.6.1 或 v3.7.0）的 Release 说明仍会重复这些过期文字。
- `--check` 把 validator 的 `warn` 映射成 `[提示]`、不汇总警告数、exit 0：
  当前 **0 错误 / 0 警告显示 / 31 条提示 / 14 条信息**（19 `objective-cover-one-sided`、
  8 `port_inland`、2 `high-ground-red`、1 `objective-water`、1 `air-defense-none`）。
  数据债没有数字出口，长期挂账（见 M5、L6）。

**建议**：把公共步骤抽成 composite action 或 reusable workflow；发布说明改为读取
`MIGRATION_v3.6.md`/版本化 notes 文件或按 tag 条件选择；`--check` 保留 `[警告]` 级别并
在末尾打印 `错误/警告/提示` 计数（可让 `--strict` 在警告存在时失败）。

---

## 3. 低优先级 / 卫生

### L1 · 死代码、重复语句、未用变量 · 低

- `core/pathfind.py:139-140`：连续两个 `return base`；`:188-189`：连续两个 `continue`。
- `main.py:14-15`：`import os` 重复两次。
- `core/validate.py:493`（`armory = scenario.armory` 未用）、`core/campaign.py:345`
  （`md = state.map` 未用）、`core/engine.py:1774`（`t` 未用）。
- `core/mods.py:633-638` 重复 `except`（见 M12）。
- 官方门禁 `ruff.toml` 只选 6 条规则；按 `--select F,E,B` 跑全仓有 97 条（E501 32、
  E402 21、F841 19、E741 7、B905 7 等），其中 F841/B025 值得纳入常规门禁。

### L2 · `list_slots` 细节 · 低

`core/save.py:637-652`：任何异常（JSON 损坏、权限、字段类型）都走
`{"exists": False}`，玩家在槽位列表里看到的是“空槽”而不是“存档损坏”，可能直接
覆盖掉还有救的文件。另外注释说“槽位信息直接读 meta，不必载入整档”，但 `:639`
仍对整个存档做 `json.load`（与 v6 相比只省了重建想定，没省解析）。

### L3 · `replay_v3_dump.py` 健壮性 · 低

`tools/replay_v3_dump.py:53` 对 `c.get("turn")` 直接 `int()`（`"abc"` → `ValueError`）；
`:58-59` 假定 `args` 一定是字典（列表/字符串时 `.items()` → `AttributeError`）。坏旧回放
应打印“无法导出该条命令”并继续，而不是栈追踪。

### L4 · `field_to_goal(limit=...)` 语义与注释 · 低

`core/pathfind.py:337-345`：带 `limit` 调用时现在返回“档位场再截断”，若调用方期望
“以 limit 为半径的完整场”且起点在近场（56）内而 limit > 56，会少了 56..limit 的格子；
仓库内目前只有测试和 `path_cost_to`（只读起点成本）调用，故属潜在契约变化。
同时 docstring `:335` 与 `core/engine.py:153` 注释仍写缓存键含 `map_epoch`，实际是
`_move_epoch`——两处应同步，避免下一个改缓存的人照旧注释判断失效条件。

### L5 · 读档提示与静默跳过 · 低

- `ui/app.py:1822-1825` 只拼 `load_notes[0]`；v5 经 `5→6→7` 有两条说明，第二条只进
  战报；状态栏可考虑显示“+1 条（详见战报）”。
- `core/save.py:409-412` 模板不存在的单位静默 `continue`（卸载模组后的存档会无声少兵）；
  `:580-588` 未知统计键静默忽略。建议至少在 `load_notes` 或战报提示“N 个单位因模板缺失
  被跳过”。

### L6 · 数据债与旧基线误差 · 低

- 当前 `--check` 的 31 条提示见 M13；`high-ground-red`：海峡对决红方占制高点 2488/3101
  （81%）、海峡屏障 50/50（100%）；`air-defense-gap` 海峡两图各 10/10 目标点不在防空伞内；
  19 条 `objective-cover-one-sided` 说明多数目标点只有一方初始够得着。
- 上一版 `AUDIT.md` 的“当前基线”表里有几处数字与仓库不符：海峡对决写“6 个目标点”，
  实际 **13**；编队预设写 9，实际 **11**（v3.6 拆出 `us_air_b`/`ru_air_b`）；core 行数
  写 17,183，实际 17,830；`test_perf` 的 big256 单位数写 412，`perf.py` 实测 416。
  本报告已按实测重写。

---

## 4. v3.6 工作包验收回顾（对照上一版计划 §6.2）

| WP | 计划验收 | 本轮核实 | 结论 |
|---|---|---|---|
| WP-1 存档 v7 | v6 迁移 rng 逐位一致、v5 可读、往返幂等、坏档 SaveError | 前四项测试通过；但缺 `version` 旧档回归（M2）、`env_track`/`rule_flags` 未入档（H2） | 条件通过 |
| WP-2 回放 v4 | v4 字段齐全/篡改可定位、v3 可读拒绝、重演与实时一致 | 字段/哈希/拒绝通过；但 HOLD 分叉（H3）、`turn_offsets` 未校验、UI 无消费者（M4） | 部分通过 |
| WP-3 模组 SDK 2.0 | 1.x 拒绝并给迁移、两示例可加载、`--check` 显示注册、`check_sdk` 绿 | 示例/测试/文档通过；但 H5（执行时机/依赖顺序/卸载）、`--check` 恒失败（M1）、3 个公开 API 空转（M12） | 部分通过 |
| WP-4 想定包 v3 | 往返一致、v2 可导入、旧回放提示 | 往返与 v3 回放内嵌通过；但 H4（落盘顺序/异常）、UI 丢弃提示、`min_game_version` 未校验（M6） | 部分通过 |
| WP-5 内核与性能 | 单步 p95 ≤60ms、单局 ≤60s、结论不变 | 单局 **21.8s**、`big256` **6.6ms** 达标；但 H1 距离场阵营键错误是正确性缺陷 | 性能达标、正确性待修 |
| WP-6 AI 跨海 | 海峡 20 种子 fire>0、胜率 ≤80%、其余不退化 | 海峡 13:7、fire 264；四图最高 65%，通过 | 通过 |
| WP-7 平衡闸门 | PR 3 种子 / main 20 种子 `--gate`、基线入库、草原 ≤90% | 闸门通过、基线入库；但基线只写不读、`turns` 失实（M9） | 通过（对比未实现） |
| WP-8 审计遗留 | C10/D10/K5/K8 | C10 已接线、D10 拆队（11 pack）、K5 警告已接；K8 变异断言自证（M7）、`enabled`/`set_flag` 遗留（M3） | 部分通过 |
| WP-9 CI | macOS 移出 PR、gate 接入、`check_workflows` 绿 | macOS 独立 job 生效、main 20 种子 gate 生效；但 job 复制 45 步（M13） | 通过 |
| WP-10 文档 | 迁移文档、SDK 2.0、README/指南/历史更新 | 文档齐全、check_docs/check_sdk 绿；但 M10 的 8 处口径不符、M11 硬编码未覆盖 | 部分通过 |

---

## 5. 没有问题的部分（已核实）

- **协议常量与版本四处一致**：`core/version.py`、README 徽章、`AUDIT` 基线、git tag
  均为 `v3.6.0`（`check_docs` 通过）。
- **存档迁移**：`save_v5` 经 `5→6→7` 可读并带两条迁移说明；`save_v6` 迁移后
  `rng.getstate()` 与原始 JSON 逐位一致；`存档→读档→再存档→再读档` 的 `state`/`log`
  字节一致；坏档（非法阵营/版本/坐标/枚举/坏 JSON/缺分区）均只得 `SaveError`。
- **回放 v4**：`format:"bwreplay"`、`turns/turn_offsets/turn_hashes/result` 齐全；
  改 `commands` 被哈希/一致性检查拒绝并指出损坏；v3/v2/v1 回放加载抛可读
  `ReplayError`（含“v3.5.11”指引）；观战回放 `ai_vs_ai` 无命令流仍可重演。
- **模组 SDK 2.0 基础面**：schema 1 / 缺 `api` 的 manifest 在 `exec_module` 前被拒；
  `HOOK_EVENTS` / `HOOK_SIGNATURES` / `MOD_ARGS` / `SDK.md` 四表一致；事件对象
  `ModEvent` 的属性/下标/`get`/`in` 可用；`modify_damage` 返回值链、异常隔离、依赖
  版本不匹配拒绝（同序时）均通过；两个示例 2.0 可加载。
- **规则钩子**：未知字段收集为 warning 并进 `--check`（`rule-field`）；未知条件/效果
  类型仍报 error；训练场 `weather` 字段已从误写的 `value` 修正。
- **门禁与实测**：35 个自检全部通过；`ruff` 0；`check_docs`/`check_sdk` 通过；
  `main.py --check` 0 错误；`diag 20` 0 错误；`smoke_test` 通过；20 种子平衡分布
  6:12:2 / 13:7 / 5:12:3 / 11:9，`--gate` rc=0；海峡 20 回合 21.8s；`big256` 6.6ms。

---

## 6. 建议的修复顺序（v3.6.1 候选）

1. **热修正确性**：H1（距离场键加 `side`）→ H2（存档补 `env_track`/`rule_flags`/`spectator`）
   → H3（HOLD 还原 mp）→ H4（包校验先行 + ValueError 翻译）→ H5（API 检查前置、依赖两阶段、
   退出调用 `unload_all`）。每条各补一条能失败的回归测试（先红后绿）。
2. **门禁与诊断**：M1（`--check` 模组）、M2（缺 version/seed）、M7（K8 真变异、snapshot
   扩展、v7 fixture、距离场参考对照）、M12（SDK 公开 API 与冲突检测）。
3. **文档与数据**：M10（SDK/指南/示例/README 口径）、M5（港口数据 + 校验口径）、
   M6（UI 提示与包限额）、M11（回放/导入/设置先词条化）、M13（CI 复用与 Release notes）。
4. 随后再做 M8/M9（统一推演驱动、基线对比）并接回 v3.7 的内容计划（WP-11 … WP-15）。

## 7. 遗留台账（v3.7 范围，沿用）

| 编号 | 来源 | 事项 | 状态 |
|---|---|---|---|
| WP-11 | 计划 | 新想定 2 张（两栖登陆 / 城巷）、战役 1 条、兵种 8–12 项 | 未开始 |
| WP-12 | 计划 | C5 近防炮参与、C6 频段对抗选频、C8 火箭筒 `anti_fort` | 未开始 |
| WP-13 | 计划 | 视觉 A9–A13（雷达扫掠/声呐圈/数据链/目标点标记/战报图标） | 未开始 |
| WP-14 | 计划 | T5 教学词条化、U3 静默失败、U5 帮助动态化、P26 侧栏键盘、P39 编辑器字号、D14 `ls6`/卫星传感器 | 未开始 |
| WP-15 | 计划 | 六图 20 种子校准与基线定稿 | 未开始 |

本轮新增的 H1–H5 / M1–M13 建议在 v3.7 启动前先发一个 v3.6.1 补丁版本收口，避免
距离场、天气存档与模组加载的问题带进新想定与战役。

---

## 8. v3.6.1 实施结果（2026-12）

> 协议版本全部不变：存档 v7 / 回放 v4 / 模组 SDK 2.0.0 / 想定包 v3 /
> manifest schema 2。以下按 §1–§3 编号逐条给出落点与回归测试。

### 8.1 高优先级（5/5）

| 编号 | 状态 | 落点 | 回归测试 |
|---|---|---|---|
| H1 | 已修 | `core/pathfind.py`：`_field_cache` 键加 `unit.side`，`_field_trav` 键加 `unit.side`；`field_to_goal` 注释写明键含阵营 | `tools/test_ai_tactics.py`：参考 Dijkstra 逐格对照（先蓝后红 / 先红后蓝、红蓝参考成本确实不同） |
| H2 | 已修 | `core/save.py`：v7 `state` 增 `env_track` / `rule_flags` / `spectator`；`_env_dict` / `_restore_env`；旧 v7 缺字段按默认值读取；`fixtures/save_v7.json` 重生成 | `tools/test_save.py`：Fixed 天候往返、规则标记与观战标记往返、缺新字段旧 v7 默认值 |
| H3 | 已修 | `core/replay.py`：`apply_command(CMD_HOLD)` 将 `unit.mp = 0.0`（与 `ui/app.py:_standby` 一致） | `tools/test_replay.py::test_hold_and_offsets` |
| H4 | 已修 | `core/pkg.py`：`import_package` 先把地图/武器库/回放全部读入并校验，确认后才合并与落盘；新增 `_read_entry` 对 `package.json` / `armory.json` 同样限额；`version` 非整数译为 `PackageError`；`tags` 类型校验 | `tools/test_share.py`：坏 `armory.json` 不写地图、非数字 `version`、`min_game_version` 过高拒绝 |
| H5 | 已修 | `core/mods.py`：`_check_api_version` 前置于 `exec_module`/`register`/`on_load`；依赖在目录全部登记后由 `_validate_requirements` 两阶段统一校验（与文件名排序无关）；`App.run` 的 `finally` 调 `unload_all()`；单文件模组只认指向自身的同目录 manifest | `tools/test_sdk.py`：API 不兼容模组不执行任何代码、`test_dependency_order`（`alpha` 依赖 `zeta`） |

### 8.2 中优先级（13/13；M11 部分）

| 编号 | 状态 | 落点与说明 |
|---|---|---|
| M1 | 已修 | `main._check_mods()` 改用 `core.mods.load_all()` 与 `mod_report()`；临时用户目录实测能读出 `mods/hello.py` 与 `api.log` 输出 |
| M2 | 已修 | 缺 `version` 且是平铺结构（含 `rng.internal`）的旧档按 v6 入口走 6→7；`_seed_from_save(state_data)` 取 `state` 分区；v5 顶层 `seed` 保留；v7 fixture 读取无迁移提示 |
| M3 | 已修 | `core/hooks.py`：`Rule` 解析 `enabled` 且执行时停用；新增 `flag_at_least` 条件读取 `state.rule_flags`（`set_flag` 的效果终于有读取方）；`test_hooks` 补断言 |
| M4 | 已修（方案一） | `core/replay.py`：`verify_integrity` 校验 `turn_offsets` 逐回合偏移与总数；`ui/replaydlg.py` 读取 `turns` 与 `result` 并在列表显示胜负/VP；文档改为「播放器按命令下标跳转」；体积翻倍见 §8.6 |
| M5 | 已修 | `core/validate.py` 港口判定改为 `t.passable_sea`；两张海峡图 8 个失效港口迁到可停靠海岸（海峡对决 6 个、海峡屏障 2 个），`--check` 不再出现 `port_inland` |
| M6 | 已修 | `ui/app.py` 导入成功状态栏拼接 `res.notes`（最多两条）；`core/pkg.py` 导入前校验 `min_game_version > GAME_VERSION` 并拒绝；包内文件统一走 `_read_entry` 上限 |
| M7 | 已修 | `tools/test_bus.py` 提取共享检查函数做真变异断言；`core/replay.py` 快照扩展至地块（工事/烟幕/设施）、环境、规则触发与标记、卫星、GPS、统计；`test_save` 读 v7 fixture；`test_ai_tactics` 增距离场参考对照 |
| M8 | 已修 | 新增 `core/sim.py`（`run_ai_phase` / `run_match`）；`main.run_sim`、`tools/simcheck.py`、`tools/test_balance_dist.py`、`tools/test_replay.py`、`core/replay.run_ai_turn` 统一按实机相位函数推进 |
| M9 | 已修 | `tools/test_balance_dist.py`：偏斜只看蓝/红胜率（平局单列）、记录 `turns_played` 与实际回合、新增 `--baseline` / `--drift-threshold` 漂移对比；CI main 门禁带 `--baseline tools/balance_baseline.json` |
| M10 | 已修 | `SDK.md` / `GAME_GUIDE.md` / `MIGRATION_v3.6.md` / `README.md` / `examples/mods/example_orbital.py` 口径对齐；`check_docs`、`check_sdk` 通过 |
| M11 | 部分 | 回放列表、想定包导入、设置浮层、地图射界标注已词条化并补齐 8 种语言；`app.py` 残留 6 个中文串是相克通道的查表键（非显示文案）。编辑器 / 战役编辑器与主题名仍硬编码，按报告建议留 v3.7 WP-14 |
| M12 | 已修 | `add_icon` 接入地图绘制与单位卡片（`core/icons.unit_icon_bitmap`，路径越界/缺文件记错）；`set_metadata` 落入 `armory.meta["mod_metadata"]` 且 `ModRegistry.metadata()` 可查；`api.log` 进入 `mod_report`；跨模组/内置 id 冲突拒绝；`version_matches` 修正 `=x` 与 `^0.0.x`；`test_sdk` 覆盖 |
| M13 | 已修 | `ci.yml`：`verify_macos` 用 YAML 锚点复用 `verify` 的步骤（`*verify_steps`）且仅非 PR 运行；`release.yml` 正文去掉版本硬编码；`check_workflows.py` 通过 |

### 8.3 低优先级（6/6）

| 编号 | 状态 | 落点 |
|---|---|---|
| L1 | 已修 | `core/pathfind.py` 清理重复语句；`validate.py` / `campaign.py` / `engine.py` 清理未用变量；`ruff check .` 0 告警 |
| L2 | 已修 | `core/save.py:list_slots` 对损坏槽位返回 `corrupt: True`；`ui/app.py` 显示「存档损坏」并禁用读取 |
| L3 | 已修 | `tools/replay_v3_dump.py` 对非整数 `turn`、非字典 `args` 容错并计数 |
| L4 | 已修 | `core/pathfind.py:field_to_goal` 文档注明 `limit` 只作查询端截断、缓存键固定档位 |
| L5 | 已修 | `core/save.py` 统计模板缺失而被跳过的单位并写入 `load_notes`；界面显示「另有 N 条见战报」 |
| L6 | 已修 | 港口数据修正；平衡基线按新驱动与数据重算并入库（§8.5） |

### 8.4 新增 / 扩展的回归测试

- `test_ai_tactics`：距离场 vs 参考 Dijkstra（含工事归属与查询顺序）
- `test_save`：天气轨道 / 规则标记 / 观战标记往返；缺 `version` 平铺 v6；v5 顶层 seed；v7 fixture；旧 v7 缺新字段
- `test_replay`：`CMD_HOLD` 还原 `mp=0`；`turn_offsets` 篡改拒绝
- `test_share`：坏 `armory.json` 不落盘；非数字 `version`；`min_game_version`；回放列表 `result`
- `test_sdk`：不兼容模组不执行代码；依赖顺序无关；元数据 / 图标 / 日志 / 内置 id 冲突；版本匹配边界
- `test_bus`：K8 变异断言改用与主检查相同的函数
- `test_hooks`：`enabled=false` 不执行；`flag_at_least` 读写
- `test_balance_dist`：`--baseline` 漂移对比、`turns_played`、平局不计偏斜

### 8.5 验证与基线

| 项 | 结果 |
|---|---|
| 自检 | 35 个 `test_*` / `check_*` 脚本全部 exit 0 |
| 静态 | `ruff check .` 0 告警；`compileall` 通过；`check_workflows.py` 通过 |
| 文档 | `check_docs.py`、`check_sdk.py` 通过（版本号自洽：README / GAME_GUIDE / AUDIT 均为 v3.6.1） |
| 数据 | `main.py --check`：0 错误 / 24 警告 / 13 信息（不再有 `port_inland`） |
| 推演 | `tools/diag.py 20` 全部不变量通过；`smoke_test.py` 通过 |
| 平衡（20 种子） | 草原 5:12:3（fire 1404）· 海峡 4:16（fire 561）· 屏障 5:12:3（fire 460）· 训练场 11:9（fire 691）；最高胜率 80% < 85%，`--gate` rc=0 |

平衡说明：统一推演驱动改为与实机相同的相位函数后，海峡对决由旧的 13:7
变为 17:3（蓝 85%，恰好触线）；修正港口与数据、并在中央岛锚地增派红方海军步兵连
`(51,31)` 后测得 4:16（红 80%），四张图全部低于 85% 阈值；基线写入
`tools/balance_baseline.json`（`version: 2`，含 `turns_played` 与 `draw_rate`）。

### 8.6 已知遗留（未在本轮处理）

1. 回放 v4 的 `turns` 是 `commands` 的完整副本（10k 命令合成样本 +109% 体积）：
   本轮取 M4 的「方案一」（接通 UI + 校验偏移 + 改正文档口径），未改存储结构。
2. 海峡对决胜率 4:16（红 80%）位于门禁线内但偏斜；更高粒度的公平性校准留给
   v3.7 WP-15（六图 20 种子校准）。
3. 编辑器 / 战役编辑器与主题展示名的硬编码中文（M11 余项）按报告建议归入
   v3.7 WP-14。
4. v3.7 台账 WP-11 … WP-15 未动（见 §7）。

---

## 附录 A：本轮最小复现清单

在仓库根目录用 `python`（CI 同款 3.12）执行；输出为摘要：

| 编号 | 构造 | 实测输出 |
|---|---|---|
| H1 | 训练场 `(2,5)` 红 Lv3 工事、目标 `(2,3)`、红蓝同起点 `(2,6)`；先蓝后红 / 先红后蓝 | 红参考 3.000→缓存 3.828；蓝参考 3.828→缓存 3.000 |
| H2 | 训练场 seed=5 推进到第 5 回合（第 3 回合天气事件）→ `save_game` → `load_game` | 存档前 `fog`，读档后 `clear`；`rule_flags` 从 `{'x':1.0}` 变 `{}` |
| H3 | 蓝色单位 `mp=3.4`，执行 `apply_command(CMD_HOLD)` | `mp` 仍为 `3.4`（`App._standby` 为 `0.0`） |
| H4 | 伪造含坏 `armory.json` 的 `.bwscn` 导入；把 `version` 改为 `"abc"` | 前者留下已写入的 `training_ground.json`；后者抛出未翻译的 `ValueError` |
| H5 | `api: ">=1.0.0,<2.0.0"` 的 schema-2 模组；`alpha` 依赖 `zeta` | 前者在 `register`/`on_load` 都执行后才报错；后者 `alpha` 报缺少 `zeta` |
| M1 | 临时 `data_root` 下放 `mods/hello.py`，调用 `main._check_mods()` | `[模组检查失败] 'ModRegistry' object has no attribute 'load_all'` |
| M2 | v6 fixture 去掉 `version` 后 `load_game` | `SaveError: 缺少 state 分区（当前格式 v7）` |
| M3 | `parse_rules([{"id":"off","enabled":false,...}])` | `rule.enabled` 为 `True` |
| M4 | 手工改 `turn_offsets=[999,999]` 后 `ReplayFile.load`；10k 命令对比体积 | 加载成功；1,731,985 vs 829,169 字节（+109%） |
| M5 | 遍历两海峡图港口，比对 `terrain ∈ {w,c}` 与四邻水域 | 10 港 8 个不可停船；`(31,21)` 漏报、`(6,74)` 误报 |
| M12 | 模组注册 `id="m1a2"` 覆盖内置兵种；两模组注册同 `w_dup`；`version_matches` 边界 | 均无 errors 或返回 `True`（`=2.0.0` 返回 `False`） |

> 另：`main.py --sim 20 --map strait_confrontation` 实测 21.8 s（VP 784:736）；
> `tools/perf.py big256` 整帧 6.6 ms、探测全量 10.0 ms；`--check` 输出计数为
> 0 错误 / 31 提示 / 14 信息。

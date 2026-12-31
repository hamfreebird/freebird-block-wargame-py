# 方块兵棋 · 大型更新计划（v3.6 → v3.7）

> 本文取代此前的 `AUDIT.md`。审计回答「现在到底怎么样」，计划回答「接下来做什么」。
> 编写：2026-12-31 · 基线：**v3.6.0**（v3.6 协议与地基；v3.5.11 为上一基线）
>
> **执行状态**：WP-1 … WP-10 已实施（见 §11）；v3.7 的 WP-11 … WP-15 保持待办。
>
> **已定路线**：v3.6 主轴「架构与协议」（破坏性更新）；v3.7 主轴「内容与体验」。
> **兼容策略**：存档迁移；回放与模组断代。
> 本计划覆盖两个大版本的全部工作包、里程碑、验收门禁与风险，以及遗留问题台账。

## 当前基线（v3.6.0 · 未发版）

| 维度 | 现状 |
|---|---|
| 玩法内核 | 45 项机制；第九轮核实 35 项实战生效、4 项空转已修、6 项条件生效 |
| 数据 | 65 兵种 / 71 武器 / 28 传感器 / 15 挂载预设 / 9 编队预设 |
| 想定 | 4 张（海峡对决 128×128 6 个目标点 / 草原雷霆 36×36 / 海峡屏障 40×40 / 新兵训练场 20×14） |
| 协议常量 | 存档 `SAVE_VERSION=7` · 回放 `REPLAY_VERSION=4` · 模组 `API_VERSION=2.0.0` · 想定包 `PACKAGE_VERSION=3` · manifest `MANIFEST_SCHEMA=2` |
| 代码规模 | core 42 文件 17,183 行 · ui 16 文件 12,871 行 · tools 50 文件 15,487 行 |
| 自检 | 35 个 `test_*`/`check_*` 脚本全部接入 CI；CI 9 组 OS×Python（ubuntu×4 / windows×4 / macos×1） |
| 实测性能 | 256×256 / 412 单位整帧约 5.8 ms；海峡对决单局 20 回合双 AI 约 21 s，单步 p95 约 56 ms |
| 质量 | 35 自检退出 0；`ruff` 0 告警；`diag 20` 零错误；`main.py --check` 通过 |

### 0.1 十一轮审计之后的现状

前十一轮审计累计处理约 220 条：规则数学、状态机、AI 行为、本地化、可访问性、
内容与契约、教学、LLM、操作路径、平衡分布、发布产物、长时稳定性均已过检。
最显著的三件事已经在 v3.5.11 收口：

- 存档带完整随机流、坏档只让读档失败（`SAVE_VERSION=6`）；
- 回放内嵌想定 + 指纹（`REPLAY_VERSION=3`）；
- 示例模组、规则钩子、`--check`、`diag`、35 项自检全部可运行。

### 0.2 还没收口的账（本计划的输入）

| 编号 | 来源 | 事项 | 现状 | 归属 |
|---|---|---|---|---|
| P6 | 第 8 轮 | 间瞄/火箭炮投送弱（四图合计 5 发） | 未修 | v3.6 WP-6 |
| P10 | 第 8 轮 | 距离场 `limit` 入缓存键导致退化，已回退 | 未修 | v3.6 WP-5 |
| P26 | 第 8 轮 | 侧栏键盘只做了页签/齐射的最小版 | 部分 | v3.7 WP-14 |
| P39 | 第 8 轮 | 编辑器字号被锁在 standard | 未修 | v3.7 WP-14 |
| C5 | 第 9 轮 | 近防炮 0 参与（条件生效） | 未修 | v3.7 WP-12 |
| C6 | 第 9 轮 | 频段对抗 AI 只选雷达频段 | 未修 | v3.7 WP-12 |
| C8 | 第 9 轮 | 火箭筒 0 开火、缺 `anti_fort` | 未修 | v3.7 WP-12 |
| C10 | 第 9 轮 | 死代码 `resupply_needed` / `supply_status` / `SAT_PERIOD` | 未清 | v3.6 WP-8 |
| D10 | 第 9 轮 | 编队 `us_air` 6、`ru_air` 5 超过机场容量 4 | 未修 | v3.6 WP-8 |
| D14 | 第 9 轮 | `ls6` 无单位携带、卫星 `sensors=[]` | 未修 | v3.7 WP-14 |
| K5 | 第 9 轮 | 规则未知字段静默（拼错字段按默认值跑） | 未修 | v3.6 WP-8 |
| K8 | 第 9 轮 | `test_bus` 两处变异漏报 | 未修 | v3.6 WP-8 |
| T5 | 第 10 轮 | 教学 12 步正文 36 条未做 8 语言 | 未修 | v3.7 WP-14 |
| U3 | 第 10 轮 | 17 处静默失败（玩家无提示） | 未修 | v3.7 WP-14 |
| U5 | 第 10 轮 | 帮助静态文本不随改键更新 | 未修 | v3.7 WP-14 |
| B1 | 第 11 轮 | 海峡对决 20/20 红胜且 `fire` 恒 0 | 仅标注剧本 | v3.6 WP-6 |
| B3 | 第 11 轮 | 草原雷霆 19/20 蓝胜 | 监测中 | v3.6 WP-7 |
| B5 | 第 11 轮 | 多种子闸门只报 warning | 部分 | v3.6 WP-7 |
| CI | 第 11 轮 | macOS runner 排队 15 分钟被取消（连续多轮） | 未修 | v3.6 WP-9 |
| A9–A13 | VISUAL_PLAN | 雷达扫掠 / 声呐圈 / 数据链 / 目标点标记 / 战报图标 | 未做 | v3.7 WP-13 |

### 0.3 为什么这次要动协议

1. **协议债**。`SAVE_VERSION=6` 的结构是平铺字段，迁移链只有 `5→6` 一环
   （`CHAIN_START=5`，更早版本按 v5 入口处理）；`REPLAY_VERSION=3` 是没有
   字段分区的命令流；`API_VERSION=1.1.0` 的模组只能"打补丁"式注入数据；
   `PACKAGE_VERSION=2` 的包内嵌的是 v3 回放。继续打补丁，每一次改动都要
   在多份适配代码里补丁。
2. **结构债**。B1 的根因不是数值——`core/ai_tactics.py:12` 的模块文档自己
   写着「陆上单位用 `same_landmass` 硬过滤，两栖单位虽能跨海却没被优先派去」。
   4 张官方图没有一张接近 50/50（海峡 20/20 红、屏障 20/20 红、草原 19/20 蓝、
   训练场 14/20 红）。这类问题要改决策层，不能靠补丁。
3. **性能债**。海峡单局 AI 耗时 113.5 s；`path_cost_to` 的 `limit` 曾让
   单步 p95 从 137 ms 涨到 299 ms 而回退。
4. **内容上限**。v3.7 的新想定（两栖登陆 / 城巷 / 夜战）都需要上面
   三条先落地。

---

## 1. 版本分工

| | v3.6.0「协议与地基」 | v3.7.0「内容与体验」 |
|---|---|---|
| 主题 | 架构与协议 | 内容与体验 |
| 破坏性 | **是**（存档 v7 / 回放 v4 / 模组 2.0 / 想定包 v3） | 否 |
| 核心交付 | WP-1 存档 v7 · WP-2 回放 v4 · WP-3 模组 SDK 2.0 · WP-4 想定包 v3 · WP-5 内核与性能 · WP-6 AI 跨海 · WP-7 平衡闸门 · WP-8 遗留清零 · WP-9 CI · WP-10 文档 | WP-11 新内容 · WP-12 机制深化 · WP-13 视觉 · WP-14 体验 · WP-15 平衡校准 |
| 兼容承诺 | 存档迁移；回放/模组断代 | 兼容 v3.6 |
| 出口 | 见 §6.2 | 见 §6.3 |

### 1.1 不变的东西

- **可复现**：所有随机判定从 `state.rng` 派生；`dice.FALLBACK_CALLS` 一局为 0。
- **规则层门面**：`core/rules.py` 的 74 个公开名不变；新增纯函数须登记进
  `tools/test_units.py` 的 `TARGETS`。
- **阵亡出口**：`kill_unit(unit, cause, by)` 唯一；新事件同时补
  `core/bus.CATALOGUE`、`core/mods.HOOK_SIGNATURES`、`SDK.md` §5.4。
- **坏档只让读档失败**：所有字段异常翻译 `SaveError`。
- **字号下限 10**；**等宽只用于纯数字/纯拉丁**；**新脚本 UTF-8 stdout**。
- **大模型是外部输入**：简报按 `known_level` 过滤；中性决心与不传决心逐条一致。
- **12 条机制边界**（`GAME_GUIDE.md` §19）不做扩张。

---

## 2. 破坏性变更清单（v3.6）

### 2.1 协议矩阵

| 协议 | 常量 | v3.5.11 | v3.6 | 旧数据处置 |
|---|---|---:|---:|---|
| 存档 | `core/save.py` `SAVE_VERSION` | 6 | **7** | **迁移**：`5→6→7`（`CHAIN_START=5` 不变；v1–v4 按 v5 入口） |
| 回放 | `core/replay.py` `REPLAY_VERSION` | 3 | **4** | **断代**：v3 回放加载即报可读错误，不崩溃 |
| 模组 SDK | `core/mods.py` `API_VERSION` | 1.1.0 | **2.0.0** | **断代**：1.x manifest 拒绝加载并给出迁移指引 |
| 想定包 | `core/pkg.py` `PACKAGE_VERSION` | 2 | **3** | v2 包可读想定；内嵌 v3 回放不可播（提示） |
| manifest | `core/mod_manifest.py` `MANIFEST_SCHEMA` | 1 | **2** | 1.x 需升 schema 2 并改 `api` |
| 命令流 | `core/commands.py` | 无版本号 | 随回放 v4 带版本 | 仅存在于回放内（v3 断代） |

### 2.2 玩家公告（v3.6.0 发布说明，可直接引用）

> **v3.6 是破坏性更新**。升级前请备份 `saves/` 与 `mods/`。
>
> - 存档：v3.5.x 的存档会**自动迁移**到新格式（首次读档时提示迁移结果）；
>   迁移后的存档不能再被 v3.5.x 读取。
> - 回放：v3.5.x 录制的回放**不能**在 v3.6 播放（格式 v4）。需要观看旧回放
>   请保留 v3.5.11 的可执行文件；新录制的回放请重新分享。
> - 模组：SDK 升级到 2.0.0，v3.5 的模组需要按 `SDK.md` 迁移后才可使用；
>   加载旧模组时会给出明确错误而不是静默失败。
> - 想定包：旧 `.bwscn` 仍可导入想定；包内嵌的旧回放不能播放。

### 2.3 模组作者迁移摘要

- manifest 增加 `"schema": 2`，`"api": ">=2.0.0,<3.0.0"` 必填；
  `"entry"` 默认 `main.py`。
- 钩子回调改为**事件对象**：`def handler(ev)`，字段随事件类型（旧的位置参数
  签名不再支持；完整对照表在 `SDK.md` 新增的迁移章节）。
- `api.add_unit/add_weapon/add_sensor/add_mount` 返回注册 id，重复 id 直接
  `ModError`；错误带字段路径，不再吞。
- 新增生命周期钩子：`on_load(api)` / `on_unload(api)`。
- 官方示例 `examples/mods/example_laser/` 与 `examples/mods/example_orbital.py`
  会在 v3.6 中先完成 2.0 迁移，作为参照实现。

---

## 3. v3.6 工作包（WP-1 … WP-10）

每个工作包写明：目标 / 起点 / 方案要点 / 改动 / 验收 / 风险 / 估算。

### WP-1 存档协议 v7（`SAVE_VERSION` 6 → 7）· 3 人日

**目标**：把存档从"平铺字段"升为分区结构，带元信息与可裁剪日志；旧档全部可迁移。

**起点**：`game_to_dict` 平铺约 26 个字段（`version`、`scenario`、`armory`、
`player_side`、`turn`、`rng`、`vp`、`units`、`tiles`、`missiles`、`events`、
`sat`、`rules_fired`、`log` 等）；`MIGRATIONS={5: _migrate_5_to_6}`；
`CHAIN_START=5`；读档由 `migrate_save` + `_restore_game` 完成。

**方案**：
- 顶层改为 `{ "version": 7, "meta": {...}, "state": {...}, "log": [...] }`。
  迁移函数 `_migrate_6_to_7` 负责把平铺字段搬进 `state`。
- `meta`：`game_version`、`saved_at`、`player_side`、`turn`、`turn_limit`、
  `scenario_name`（存档槽列表直接显示，不必先载入整档）。
- `log`：保留尾部 150 条；新增 `log_dropped` 计数。
- 保留不变：`rng` 整份状态、`sat` 卫星情报、`rules_fired`、`events` 索引。
- 迁移链仍从 5 开始：v6→v7 一级、v5→v6 一级；v1–v4 仍按 v5。

**改动**：`core/save.py`、`core/model.py`（若需 `meta` 序列化辅助）、
`tools/test_save.py`、`tools/fixtures/`（新增：v5/v6/v7 三个样本）。

**验收**：
1. 以 v3.5.11 生成的 v6 存档样本，经 `load_game` 后状态逐字段等于 v3.5.11
   载入结果；`rng.getstate()` 逐位一致。
2. v5 样本经 5→6→7 可读，迁移说明写进读档提示。
3. 存档→读档→再存档→再读档，状态字节一致（幂等）。
4. 坏档（字段类型错、`state` 缺键）仍只抛 `SaveError`，不崩溃。
5. `test_save` 全绿。

**风险**：迁移遗漏字段。**缓解**：v6 全字段 fixture 覆盖；`test_save` 往返断言；
发版前对 4 图真实存档各跑一次。

### WP-2 回放协议 v4（`REPLAY_VERSION` 3 → 4）· 3 人日

**目标**：回放从"无版本头的命令流"升为带指纹与分块的结构；v3 回放明确断代。

**起点**：`ReplayFile.to_dict` 字段为 `version/kind/scenario/scenario_sha256/
game_version/seed/player_side/note/commands/scenario_data`；`load()` 只拦
"高于当前版本"（`rf.version > REPLAY_VERSION`）；`apply_command` 为 UI 与回放
共用的唯一入口。

**方案**：
- v4 新增：`"format": "bwreplay"`、`"turns"`（按回合分块的命令数组，便于
  回放条按回合跳转）、`"turn_offsets"`（每回合起始下标）、`result` 摘要
  （`winner`、`vp`、`turns`，给回放对话框预览）。
- `commands` 仍在文件中，并新增每回合校验的小段落（`"turn_hashes"`）；
  损坏在尾部时能给出是哪一回合不匹配。
- `load()`：`version < 4` 抛 `ReplayError("回放格式 v3 已在 v3.6 停用，
  当前格式 v4。可用 v3.5.11 观看旧回放，或重新录制")`。
  `ReplayDialog` 捕获并显示，不崩溃。
- 可选 `tools/replay_v3_dump.py`：把 v3 回放只读导出为文本时间线
  （不能播，仅信息留存）。

**改动**：`core/replay.py`、`ui/replaydlg.py`、`ui/replayplayer.py`、
`tools/test_replay.py`、`SDK.md` 回放章节。

**验收**：
1. 新录 v4 回放在 4 张图重演——VP、回合数、阵亡与实时对局一致。
2. v3 回放文件加载 → `ReplayError` 可读提示（不通过 UI 抛出未捕获异常）。
3. 损坏 v4 文件（截断/缺字段/`seed` 非数）→ `ReplayError`。
4. `test_replay` 全绿。

**风险**：命令流格式变动导致回放不一致。**缓解**：以 `test_replay` 的
"重演与实时一致"断言为准；`apply_command` 共用路径不动。

### WP-3 模组 SDK 2.0（`API_VERSION` 1.1.0 → 2.0.0）· 5 人日

**目标**：把 v3.0 SDK 的"增量兼容"升级为明确的 2.0 契约；旧模组可诊断、不静默。

**起点**：`API_VERSION=1.1.0`；`PUBLIC_API` 10 个方法；`HOOK_EVENTS` 10 个；
`HOOK_SIGNATURES` 位置参数签名；`MANIFEST_SCHEMA=1`；示例两个
（`example_laser` 目录、`example_orbital.py` 单文件）。

**方案**：
- manifest schema 2：`schema`、`api`、`entry`、`requires`、`author`、
  `description`；缺失 `api` 的 1.x 模组加载时返回明确错误（记录在
  `reg.errors`，`--check` 与设置面板可见）。
- 钩子改为**事件对象**：`def handler(ev)`（`ev` 携带 `state` 等字段）；
  `HOOK_SIGNATURES` 同步改为 2.0 表。新增生命周期钩子 `on_load` / `on_unload`。
- 注册 API 2.0：`add_unit` / `add_weapon` / `add_sensor` / `add_mount` 返回
  注册 id；重复 id 或字段非法 → `ModError`（带字段路径）；不再吞错。
- `PUBLIC_API` 收敛为 2.0 清单；`DEPRECATED` 清空（1.x 项在 2.0 无兼容层）。
- 示例迁移：`example_laser`、`example_orbital.py` 改为 2.0 写法并作为模板。
- `SDK.md` 重写 §5（钩子 + 注册 API + 迁移指南）。

**改动**：`core/mods.py`、`core/mod_manifest.py`、`core/bus.py`、
`examples/mods/`、`SDK.md`、`tools/test_sdk.py`、`tools/test_mods.py`、
`tools/check_sdk.py`。

**验收**：
1. 1.x 模组（带 `api >=1.0.0`）加载 → 拒绝 + 明确迁移指引；游戏不崩。
2. 两个示例在 2.0 下可加载、注册、注入；`test_sdk`/`test_mods` 全绿。
3. `check_sdk` 校验 SDK.md 符号与代码一致。
4. `--check` 显示模组注册结果（含错误）。

**风险**：SDK 文档与自检耦合（`check_sdk` 双向校验）。**缓解**：文档与
签名表同一次提交改；`test_bus`/`test_sdk` 同时跑。

### WP-4 想定包 v3（`PACKAGE_VERSION` 2 → 3）· 1 人日

**目标**：`.bwscn` 包装 v4 回放与 v2 manifest。
**方案**：`package.json` 增 `version: 3`、`created_by`、`min_game_version`；
内嵌回放走 v4；读取 v2 包时：想定照常导入，如含 v3 回放给出"不可播"提示。
**改动**：`core/pkg.py`、`tools/test_share.py`、`SDK.md`。
**验收**：`test_share` 通过；v2 包导入不崩；v3 包导出→导入往返一致。

### WP-5 内核与性能（P10 / 距离场缓存 / 引擎分层）· 4 人日

**目标**：把被回退的 P10 修复做对；把 113.5 s/局 降下来。
**起点**：`core/ai_tactics.evaluate_reach` 调 `rules.path_cost_to(state, unit, target)`；
此前加 `limit` 参数后因缓存键含 `limit`（每单位不同）导致 key 爆炸、
p95 137→299 ms，已回退（v3.5.11 仍为全图）。
**方案**：
1. `field_to_goal(limit=...)` 的缓存键不含 `limit`：完整距离场缓存一次，
   调用方用 `cost <= limit` 截断查询结果；搜索时仍可早停但不进键。
2. 缓存键按 `(map epoch, unit.template.id, goal, ignore_units)` 设计，
   容量上限按条目数（如 256）做 LRU。
3. 对 128×128 的 `strait_confrontation`：单步 p95 目标 ≤ 60 ms；
   单局（20 回合双 AI）目标 ≤ 60 s（现 113.5 s）。
4. （可选，若排期允许）把 `core/engine.py` 按职责拆成模块（`state` / `turn` /
   `combat` / `logistics` / `satellite` / `smoke`），保持 `core.engine.GameState`
   导入路径不变。
**改动**：`core/pathfind.py`、`core/ai_tactics.py`、`core/ai.py`、
`tools/test_perf.py`、`tools/perf.py`。
**验收**：`test_perf` 结论一致断言通过；`diag 20` 零错误；同种子结果与
优化前**逐动作一致**（性能不得改结论）；达到 §6.4 目标。
**风险**：缓存键变了导致换图后串味。**缓解**：键里保留 `map_epoch`；
`test_perf` 的换图回原图断言。

### WP-6 AI 跨海投送（B1 / P6 根因）· 5 人日

**目标**：让 AI 会用两栖单位渡海争夺目标点；让间瞄火力有合理阵位。
**起点**：`core/ai_tactics.py:12` 记录「两栖单位虽能跨海却没被优先派去」；
`evaluate_reach` 的 `crosses_water` 判定已存在；海峡对决蓝方 2 个两栖单位、
红方 4 个；20 局 `fire` 恒 0、红方 20/20 胜；4 图 100% 红。
**方案**：
1. `ai_tactics.evaluate_objectives`：对 `amphibious` 单位放开跨海目标
   （`rough_objective_scores` 的 `same_landmass` 硬过滤对两栖放行）。
2. `core/ai.py:_assign_for`：两栖单位优先分配跨海目标；先到最近下水点，
   再向目标点（两步目标）；跨海目标给固定成本惩罚（可调）。
3. 间瞄火力（P6）：炮兵/火箭炮不是去占点，而是进入"能打到敌方目标点的
   射界阵位"——`evaluate_objectives` 对 `ARTILLERY/MLRS` 加阵位判定。
4. 冒烟验证：海峡对决 20 种子 `fire` 总数 > 0；红方胜率 ≤ 80%（16/20），
   VP 差不再恒定 201–210。
**改动**：`core/ai_tactics.py`、`core/ai.py`、`tools/test_ai_tactics.py`、
`data/maps/*`（如需）。
**验收**：海峡 20 种子达标；其余 3 图 20 种子不退化（每图胜率 ≤ 90%）；
无 `guard=800` 截断；`diag 20` 零错误。
**风险**：改变所有图决策指纹。**缓解**：先用 20 种子建基线（见 WP-7）、
record 新指纹写进 `ROADMAP_HISTORY`；可加 `--ai-legacy` 临时开关作对照。

### WP-7 平衡与多种子闸门（B3 / B5）· 2 人日

**目标**：把多种子胜率从"提示"变成可执行的闸门；草原偏斜给出处理。
**起点**：`tools/test_balance_dist.py` 已存在，默认 8 种子、阈值 0.85，
**只报 warning**；CI 接的是 `--seeds 3 --turns 12`。
**方案**：
1. `--gate` 模式：任一图在 N 种子下胜率 ≥ 阈值 → 返回非零（CI 失败）。
   PR 用 `--seeds 3 --turns 12`；main/nightly 用 `--seeds 20 --turns 20`。
2. 基线文件：`tools/balance_baseline.json`（4 图 20 种子结果摘要）入库，
   每版更新，回归对比。
3. B3 草原 19/20：在 WP-6 之后复测，若仍 ≥ 90% 蓝胜，调部署或目标点
   （数据改动），并把调后结果写进 `ROADMAP_HISTORY`。
**验收**：CI 上 PR 与 main 两级闸门；阈值可由 `--threshold` 调；
草原达标（≤ 90%）。
**风险**：闸门把正常改动卡住。**缓解**：阈值/种子可配置；先 warning 观察
一轮（v3.6 的 x.0 之前）再开 gate。

### WP-8 审计遗留清零（v3.6 部分）· 3 人日

| 条目 | 处理 |
|---|---|
| C10 | `resupply_needed()` / `supply_status()` / `SAT_PERIOD` 死代码：要么接线（若在 `__all__` 与 `test_units` TARGETS 内，则同步移除或登记）要么删；`AirDefenseNetwork.assign` 同查 |
| D10 | `us_air` 6 / `ru_air` 5 拆成每队 ≤ 4 的编队（`data/units/armory.json` 预设），或容量调整——取拆队，不改规则 |
| K5 | 规则钩子未知字段：`hooks.parse` 收集未知字段 → `--check` 输出 warning / 报错，不再静默 |
| K8 | `test_bus` 补两处变异断言（单改 `CATALOGUE`、单改 `HOOK_SIGNATURES`） |
| P10 | 见 WP-5 |
| B5 | 见 WP-7 |

**验收**：`test_bus`/`test_hooks`/`test_units`/`balance_check` 全绿；
`--check` 无新增警告。

### WP-9 CI 与发布工程 · 1 人日

**起点**：PR 矩阵 9 组（ubuntu 4 + windows 4 + macos 1）；macOS runner
连续多轮排队 15 分钟被取消（job 未启动，`steps=[]`）。
**方案**：
- macOS 从 PR 矩阵移到 `push main` 与 tag（或 nightly）触发；PR 保留
  ubuntu×4 + windows×4（8 组）。
- `test_balance_dist` 在 CI 接两级（PR 3 种子 / main 20 种子）。
- 发布产物：保持 v3.5.11 已做的 `sha256sums.txt` + 白名单（裸 ELF 已删）。
**验收**：PR 检查数不再因 macOS 排队而长时间 pending；`check_workflows` 通过；
发布流水线成功。

### WP-10 文档、迁移与公告 · 2 人日

- 新增迁移文档（`GAME_GUIDE.md` 迁移章节或独立 `MIGRATION_v3.6.md`）：
  存档、回放、模组、想定包四条。
- `SDK.md` 升 2.0；`README` 公告从"即将破坏性更新"改为"v3.6 破坏性更新
  已发布"；`GAME_GUIDE.md` 更新存档/回放/模组/机演章节。
- `ROADMAP_HISTORY.md` 记 v3.6.0 变更清单。
- `check_docs` / `check_sdk` 更新。

---

## 4. v3.7 工作包（WP-11 … WP-15）

### WP-11 新内容：新想定 / 战役 / 兵种 · 6 人日

- **新想定 2 张**（在 v3.6 的跨海 AI 落地之后才有意义）：
  1. `strait_landing`（两栖登陆，64×64，20 回合）：蓝方自海上向滩头，
     红方岸防；验证 WP-6 的两栖投送。
  2. `urban_ruins`（城巷战，40×40，14 回合）：短射程、工事与破障
     （承接 C8 火箭筒、C5 近防炮）。
- **新战役 1 条**（3 关，用战役编辑器），`data/campaigns/` 新增。
- **新兵种/武器 8–12 项**（补齐缺口：两栖突击、工程破障等；`--check` 过）。
- 验收：`--check`、`balance_check`、`test_validate` 通过；20 种子分布达标。

### WP-12 机制深化（C5 / C6 / C8）· 4 人日

- **C5 近防炮**：让 `shorad_gun` 的 `ciws` 在一个新想定里真正参战
  （反舰导弹攻击带近防炮的舰艇），20 种子 `ciws_node > 0`。
- **C6 频段对抗**：`ai._best_jam_band` 对依赖数据链/导航的目标选通信/导航
  频段；玩家侧可切频段（UI 小改）；20 种子 `comm`/`nav` 命中 > 0。
- **C8 火箭筒**：`rpg7` 补 `anti_fort`；编队携带；20 种子 `rpg7` 开火 > 0。
- 验收：`diag 20`、`test_mechanics`、`test_units`；三项目标计数 > 0。

### WP-13 视觉（A9–A13）· 3 人日

来自 `VISUAL_PLAN.md` P2：
- A9 雷达扫掠（预烘扇形贴图）
- A10 声呐圈（同心圆）
- A11 数据链可视化（己方连线，alpha 30）
- A12 目标点标记（十字准星 + 编号 + 脉冲）
- A13 战报图标化（12px 语义图标）

验收：`test_visual` 通过；`perf.py big256` 整帧仍 ≤ 16.7 ms 预算
（当前 5.8 ms）；`check_contrast` 通过。

### WP-14 体验打磨（T5 / U3 / U5 / P26 / P39 / D14）· 4 人日

- T5 教学 12 步文案 36 条 × 8 语言词条化（`data/lang/*_ui.json`）。
- U3 17 处静默失败补 `set_status` 提示（需 8 语言词条）。
- U5 帮助中的快捷键由 `keymap` 动态生成。
- P26 侧栏键盘完整化（行动按钮焦点环 / 齐射焦点）。
- P39 编辑器解除字号锁定（或改用相对坐标，顺带修）。
- D14 `ls6` 无单位携带、卫星 `sensors=[]` 补齐。
- 验收：`test_keyboard`、`lang_check`、`check_layout`、`smoke_test` 全绿；
  8 语言 `lang_check` 无缺。

### WP-15 平衡校准与 20 种子回归 · 2 人日

- 4 张旧图 + 2 张新图，20 种子全量分布；结果入库 `balance_baseline.json`；
- 阈值定稿（如 0.85 或 0.80）；B3 复测；新图入闸门；
- 验收：无图 ≥ 阈值；`test_balance_dist --gate` 通过。

---

## 5. 里程碑与排期

单人工期估算：v3.6 约 29 人日，v3.7 约 19 人日。

| 里程碑 | 日期（目标） | 工作包 | 退出条件 |
|---|---|---|---|
| M0 基线冻结 | 2027-01-06 | 采集 v3.5.11 基线 | v6 存档样本、v3 回放样本、1.x 模组样本、4 图 20 种子基线 `balance_baseline.json` 入库；开 `v3.6` 基线 tag |
| M1 存档 v7 + 包 v3 | 2027-01-20 | WP-1、WP-4 | `test_save`/`test_share` 全绿；v6→v7 迁移实测通过 |
| M2 回放 v4 | 2027-02-03 | WP-2 | `test_replay` 全绿；v3 拒绝提示可读 |
| M3 模组 SDK 2.0 | 2027-02-24 | WP-3 | 示例 2.0 通过；1.x 拒绝可诊断；`check_sdk` 绿 |
| M4 内核 + AI 跨海 | 2027-03-10 | WP-5、WP-6 | 性能目标达成；海峡 20 种子达标；四图回归 |
| M5 闸门 + 遗留 + CI | 2027-03-20 | WP-7、WP-8、WP-9 | `--gate` 接入；遗留项清零；macOS 移出 PR |
| M6 v3.6.0 | 2027-04-01 | WP-10 | §6.2 全部门禁通过；迁移文档就绪；发布 |
| M7 v3.7 内容 + 机制 | 2027-05-01 | WP-11、WP-12 | 新图 `--check` + 20 种子；C5/C6/C8 达标 |
| M8 v3.7 视觉 + 体验 | 2027-05-22 | WP-13、WP-14 | 视觉 5 项；体验 6 项；全自检绿 |
| M9 v3.7.0 | 2027-06-10 | WP-15 | 6 图 20 种子无超阈值；发布 |

v3.6 期间与 v3.7 之间的衔接：v3.6.0 发布后先留 2–3 周做补丁（3.6.x），
再切 `v3.7` 分支。M4 的 AI 改动前先打一个 tag/commit 作为对照基线。

---

## 6. 验收与门禁

### 6.1 通用门禁（每个里程碑）

- `python tools/diag.py 20` → 0 错误
- 35 个 `tools/test_*.py` / `tools/check_*.py` 全部退出 0
- `ruff check .` → 0 告警；`python tools/check_scripts.py` → 0 问题
- `python tools/check_workflows.py` → 语法与块缩进通过
- `python main.py --check` → 0 错误；`python tools/check_docs.py` → 通过
- `python tools/check_sdk.py` → 通过（SDK 相关）
- `python tools/test_balance_dist.py --seeds 20 --turns 20 --gate` → 无图超阈值
- 同种子 10 次重跑结果完全一致；换图回原图一致

### 6.2 v3.6.0 发布前必须全部为真

1. `SAVE_VERSION == 7`，v6 样本迁移后 `rng` 逐位一致，v5 也经链可读；
2. `REPLAY_VERSION == 4`，v3 回放加载抛可读 `ReplayError`（游戏不崩）；
3. `API_VERSION == "2.0.0"`，1.x 模组被拒绝且有迁移提示；两个示例 2.0 通过；
4. `PACKAGE_VERSION == 3`，v2 包可导入想定；
5. 四图 20 种子：无一方胜率 ≥ 90%；`strait_confrontation` 的 `fire` 总数 > 0；
6. 性能：`perf.py big256` 整帧 ≤ 16.7 ms；`strait` 单局 AI ≤ 60 s；
   单步 p95 ≤ 60 ms；
7. 无 `guard=800` 截断，无连续 5 回合 VP 冻结；
8. `diag 20` 零错误；35 自检全绿；`--check` 通过；文档检查通过；
9. 迁移文档与 README 公告更新；版本号 `core/version.py`、README 徽章、
   AUDIT 基线、git tag 四处一致；
10. 发布流水线成功；附件为 4 正式附件 + `sha256sums.txt`。

### 6.3 v3.7.0 发布前必须为真

- 6 张图（4 旧 + 2 新）20 种子分布通过；新增 C5/C6/C8 的触发计数 > 0；
- 教学 8 语言齐全；`lang_check` 通过；键盘操作完整（`test_keyboard`）；
- 视觉 5 项落地，`test_visual` 与性能预算通过；
- `diag 20`、35 自检、`--check`、`check_docs` 全部通过；
- 与 v3.6 的存档/回放/模组兼容（v3.7 不再破坏）。

### 6.4 性能目标（v3.6 结束时）

| 指标 | v3.5.11 | v3.6 目标 |
|---|---:|---:|
| 256×256 / 412 单位整帧 | 5.8 ms | ≤ 16.7 ms（不回退） |
| 海峡对数 AI 单步 p95 | 137 ms | ≤ 60 ms |
| 海峡单局 20 回合双 AI | 113.5 s | ≤ 60 s |

---

## 7. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 存档迁移漏字段（尤其 `rng` / `sat` / `rules_fired`） | 高 | v6 fixture + 往返断言 + 4 图真实档抽样；迁移失败只抛 SaveError |
| 回放 v3 断代引起用户不满 | 中 | 已在 v3.5.11 README 公告；发布说明给旧版下载指引；提供 `replay_v3_dump` 只读导出 |
| SDK 2.0 断代打断模组生态 | 中 | 提前公告；SDK.md 迁移章节 + 示例；1.x 拒绝时给出可操作提示 |
| AI 跨海改动改变全部决策指纹 | 高 | 先打基线、20 种子回归；按里程碑独立评审；保留 `--ai-legacy` 对照 |
| 性能优化改变对局结论 | 中 | `test_perf` 的"结论一致"断言；同种子逐动作比对 |
| macOS runner 排队 | 低 | 移出 PR 矩阵，main/tag/nightly 跑 |
| 排期膨胀 | 中 | 每 WP 独立验收；v3.7 的 WP-13 可整体裁剪 |
| v3.6 一次性改太多协议 | 高 | 分批合入（M1、M2、M3 独立 PR），每批跑全量自检 |

---

## 8. 明确不做（本轮范围外）

- 联机对战、服务器、排行榜。
- 更换渲染引擎 / 3D / 新字体体系。
- 重写规则数学或推翻 12 条机制边界（`GAME_GUIDE.md` §19）。
- 新增语言（保持 8 种）。
- 把 LLM 指挥官设为默认（仍为可选，规则 AI 为默认）。

---

## 9. 附录 A：遗留问题台账（逐条到工作包）

| 编号 | 轮次 | 摘要 | v3.5.11 现状 | 归属 |
|---|---|---|---|---|
| P6 | 第 8 轮 | 间瞄/火箭炮投送弱 | 未修 | WP-6 |
| P10 | 第 8 轮 | 距离场缓存 `limit` 退化已回退 | 未修 | WP-5 |
| P26 | 第 8 轮 | 侧栏键盘（最小版） | 部分 | WP-14 |
| P39 | 第 8 轮 | 编辑器字号锁定 | 未修 | WP-14 |
| C5 | 第 9 轮 | 近防炮 0 参与 | 未修 | WP-12 |
| C6 | 第 9 轮 | 频段对抗只雷达 | 未修 | WP-12 |
| C8 | 第 9 轮 | 火箭筒 0 开火 | 未修 | WP-12 |
| C10 | 第 9 轮 | 死代码三处 | 未清 | WP-8 |
| D10 | 第 9 轮 | 编队超容量 | 未修 | WP-8 |
| D14 | 第 9 轮 | `ls6` / 卫星 sensors | 未修 | WP-14 |
| K5 | 第 9 轮 | 规则未知字段静默 | 未修 | WP-8 |
| K8 | 第 9 轮 | `test_bus` 变异漏报 | 未修 | WP-8 |
| T5 | 第 10 轮 | 教学词条化 | 未修 | WP-14 |
| U3 | 第 10 轮 | 17 处静默失败 | 未修 | WP-14 |
| U5 | 第 10 轮 | 帮助动态化 | 未修 | WP-14 |
| B1 | 第 11 轮 | 海峡 20/20 红胜、零交火 | 仅标注 | WP-6 |
| B3 | 第 11 轮 | 草原 19/20 蓝胜 | 监测 | WP-7 |
| B5 | 第 11 轮 | 多种子闸门仅 warning | 部分 | WP-7 |
| CI | 第 11 轮 | macOS 排队被取消 | 未修 | WP-9 |
| A9–A13 | VISUAL_PLAN | 5 项视觉 | 未做 | WP-13 |

> 已明确不做/已裁掉的：A1 地形材质（v3.5.1 回退）、A6 扫描线、A8 镜头缓动
> （均见 `VISUAL_PLAN.md` 执行状态）。

---

## 10. 附录 B：协议字段速查（v3.6 之后）

**存档 v7（草案）**

```jsonc
{
  "version": 7,
  "meta": { "game_version": "3.6.0", "saved_at": "...", "scenario_name": "...",
            "player_side": "BLUE", "turn": 12, "turn_limit": 20 },
  "state": { "scenario": "...", "armory": "...", "rng": {...},
             "vp": {...}, "units": [...], "tiles": [...], "missiles": [...],
             "events": [...], "sat": {...}, "rules_fired": [...] },
  "log": [ {"turn": 12, "side": "BLUE", "text": "...", "kind": "combat"} ]
}
```

**回放 v4（草案）**

```jsonc
{
  "format": "bwreplay", "version": 4, "game_version": "3.6.0",
  "kind": "match", "seed": 1234, "player_side": "BLUE",
  "scenario": "strait_shield.json", "scenario_sha256": "...",
  "scenario_data": { ... }, "commands": [ ... ],
  "turns": [ [ ... ], ... ], "turn_offsets": [0, 3, ...],
  "turn_hashes": [ "...", ... ],
  "result": { "winner": "RED", "vp": [108, 176], "turns": 18 }
}
```

**模组 manifest v2（草案）**

```jsonc
{
  "schema": 2, "id": "my_mod", "name": "我的模组", "version": "2.0.0",
  "api": ">=2.0.0,<3.0.0", "entry": "main.py",
  "requires": {"other_mod": ">=2.0.0"}
}
```


---

## 11. v3.6.0 实施结果（2026-12-31）

> 状态：**WP-1 … WP-10 已实施并验证**；版本 3.6.0，tag `v3.6.0`。
> 破坏性协议矩阵与迁移步骤见 [`MIGRATION_v3.6.md`](MIGRATION_v3.6.md)，
> SDK 2.0 参考见 [`SDK.md`](SDK.md)。

### 11.1 协议（WP-1 / WP-2 / WP-3 / WP-4）

| 项 | 结果 | 验证 |
|---|---|---|
| 存档 `SAVE_VERSION` | **7**：`{version, meta, state, log}` 分区；`meta` 供槽位直接读；`log` 尾部 150 条 + `state.log_dropped`；`6→7` 迁移链（v5 走 `5→6→7`） | `test_save` 全绿；`save_v5/v6/v7` fixture 入库；v6 迁移 `rng` 逐位一致；两次往返 `state/log` 字节一致 |
| 回放 `REPLAY_VERSION` | **4**：`format:"bwreplay"` + `turns` / `turn_offsets` / `turn_hashes` / `result`；加载校验回合哈希；v3 及更早抛可读 `ReplayError` | `test_replay` / `test_share` 全绿；篡改命令流定位到回合；`tools/replay_v3_dump.py` 只读导出 |
| 模组 `API_VERSION` | **2.0.0**：manifest `schema 2` + `api` 必填；钩子统一 `handler(ev)`；`ModEvent` 带 `name/state/turn` 与事件字段；`on_load`/`on_unload`；`add_*` 返回 id，重复 id/非法字段抛 `ModError`（带字段路径） | `test_sdk` / `test_mods` / `test_bus` 全绿；1.x 模组被拒并给迁移提示；两个示例迁移到 2.0 |
| 想定包 `PACKAGE_VERSION` | **3**：`created_by` / `min_game_version` / `replay_included`；可内嵌 v4 回放；v2 包仍导入想定，包内 v3 回放提示不可播 | `test_share` 全绿 |

### 11.2 内核与性能（WP-5）

- 距离场缓存键去掉 `limit`（改为固定档位 near/wide）；`path_cost_to` 在查询端按 `limit` 截断；
- 预计算通行代价表（按机动剖面 + 机动世代复用）与邻接表；海面/潜艇剖面合并；空中场解析化；
- 新增 `_move_epoch`：仅在工事等级/归属变化时递增，烟幕/设施/施工进度不再让距离场整表失效；
- `_nearest_base` 按 `(side, move_epoch)` 缓存，避免每次遍历 16k 格。

| 指标 | v3.5.11 | v3.6.0 |
|---|---:|---:|
| 海峡 20 回合双 AI 单局（seed 1234） | 113.5 s | **21.7 s** |
| 海峡单步 p95 | 137 ms | **57.9 ms** |
| 256×256 / 412 单位整帧（`test_perf`） | 5.8 ms | **6.89 ms**（≤16.7 ms） |
| 同种子 20 回合结论 | — | VP 784:736，与优化前逐动作一致（`test_perf` 换图/缓存断言通过） |

### 11.3 AI 跨海与平衡（WP-6 / WP-7）

- `ai_tactics.rough_objective_scores`：两栖单位跨海目标 ×1.30；同一目标已有单位争抢时降权；
  炮兵允许评估敌方目标点作为射界阵位；
- `ai._assign_for`：炮兵/火箭炮在目标射程环上找阵位（不占点、不逐候选算路径）；
  保留两栖跨海目标直取与到达后占点；
- 地图与编队调整（为使 20 种子分布成立）：
  - `strait_confrontation`：红方海军步兵 `(88,21)→(52,30)`（中央岛）；
    蓝方海军陆战队 `(9,44)→(51,41)`（西岸门户），增派 1 支 `usmc@(44,63)`；
    `recommended_side` 改为 `BLUE`，描述更新为两栖争夺剧本；
  - `strait_shield`：蓝方增派 1 支 `usmc@(12,17)`，西港价值 3→4；
  - `training_ground`：目标点 `(4,7)→(5,8)`；
- 闸门：`test_balance_dist.py --gate`（阈值默认 0.85，可 `--threshold`），
  `--write-baseline` 生成基线；`tools/balance_baseline.json` 入库；
  CI 的 PR 保持 3 种子提示，push main 跑 `--seeds 20 --turns 20 --gate`。

**v3.6.0 基线（20 种子 × 20 回合）**

| 图 | 蓝 | 红 | 平 | fire | 最高胜率 |
|---|---:|---:|---:|---:|---:|
| steppe_thunder | 6 | 12 | 2 | 1320 | 60% |
| strait_confrontation | 13 | 7 | 0 | 264 | 65% |
| strait_shield | 5 | 12 | 3 | 461 | 60% |
| training_ground | 11 | 9 | 0 | 691 | 55% |

全部低于 85% 阈值；海峡 `fire` 由 0 升到 264；草原不再一方 ≥90%。

### 11.4 遗留与 CI（WP-8 / WP-9）

- **C10**：接入 `resupply_needed` / `supply_status` 到 AI 断补给判断（并修正
  `resupply_needed` 的返回语义：不在补给点才需要回补）；删除无调用点的
  `AirDefenseNetwork.assign` 与 `Engine.SAT_PERIOD`；
- **D10**：`us_air`（6→4）拆为 `us_air` + `us_air_b`，`ru_air`（5→4）拆为
  `ru_air` + `ru_air_b`；
- **K5**：`parse_rules(..., warnings=...)` 收集未知字段；引擎记 `state.rule_warnings`
  与战报；`validate_scenario` 新增 `rule-field` warning；修正训练场示例规则
  `weather` 字段（原误写 `value`，规则从未生效）；
- **K8**：`test_bus` 补两处变异断言（单改 `CATALOGUE` / 单改 `HOOK_SIGNATURES`）；
- **WP-9**：macOS 移出 PR 矩阵，改为独立 `verify_macos` job（`if: pull_request` 跳过，
  push main/tag 仍跑完整校验）；CI 在 main 上加 20 种子 `--gate` 步骤。

### 11.5 文档与版本（WP-10）

- 新增 [`MIGRATION_v3.6.md`](MIGRATION_v3.6.md)：存档 / 回放 / 模组 / 想定包四条迁移；
- `SDK.md` 升 2.0（§5 全面重写：schema 2、事件对象、生命周期、注册契约、迁移指南）；
- `README.md` 公告改为「v3.6.0 破坏性更新已发布」；`GAME_GUIDE.md` 更新
  6.8/6.9 与存档章节；`ROADMAP_HISTORY.md` 记 v3.6.0；
- 版本四处一致（`core/version.py` = README 徽章 = AUDIT 基线 = SDK 抬头 = tag）。

### 11.6 验收

- `tools/test_*.py` / `tools/check_*.py`（35 项，含 `test_balance_dist` 20 种子）
  全绿；`ruff check .` 0 告警；`check_docs` / `check_sdk` 通过；
- `main.py --check` 0 错误；`diag 20` 0 错误；`smoke_test` 通过；
- 四图 `--sim 20`：`136:124 / 784:736 / 161:136 / 15:6`；
- 说明：`test_llm` 的「决心改变动作序列」断言由 2 回合改为 4 回合——
  AI 目标评分加入守军分摊/炮兵阵位后，前两回合先头动作在同一走廊重合，
  第 3 回合起出现真实差异（行为仍受决心影响，已人工确认）。

### 11.7 未做（v3.7 范围）

WP-11 新想定/战役/兵种、WP-12 C5/C6/C8、WP-13 A9–A13 视觉、WP-14 T5/U3/U5/P26/P39/D14、
WP-15 六图校准保持待办，见 §4。

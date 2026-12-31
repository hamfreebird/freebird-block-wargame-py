# v3.6.x 迁移指南（破坏性更新）

> 适用版本：**v3.6.0 / v3.6.1**（2026-12）· 基线：v3.5.11
> （v3.6.1 为协议不变的补丁版，v7 存档新增的可选字段缺失时按默认值读取）
>
> v3.6.0 是一次**破坏性更新**。升级前请先备份 `saves/` 与 `mods/`。
> 本文说明四类旧数据的处置：**存档迁移**、**回放断代**、**模组 SDK 2.0 断代**、
> **想定包 v3**，以及想定 JSON 的两处细节变化。

---

## 1. 总览

| 数据 | v3.5.11 | v3.6.0 | 旧数据处置 |
|---|---:|---:|---|
| 存档 `SAVE_VERSION` | 6 | **7** | **自动迁移** `5→6→7`；v1–v4 按 v5 入口 |
| 回放 `REPLAY_VERSION` | 3 | **4** | **断代**：v3 及更早加载即报可读错误 |
| 模组 SDK `API_VERSION` | 1.1.0 | **2.0.0** | **断代**：1.x manifest 拒绝加载并提示迁移 |
| `mod.json` schema | 1 | **2** | 必填 `schema: 2` 与 `api`（`>=2.0.0,<3.0.0`） |
| 想定包 `PACKAGE_VERSION` | 2 | **3** | v2 包仍可导入想定；包内旧回放不可播 |
| 命令流 | 无版本号（随回放 v3） | 随回放 v4 带 `format`/版本 | 仅存在于回放内（v3 已断代） |

**不变的东西**：`core.rules` 的 74 个公开名、`kill_unit` 唯一阵亡出口、
坏档只让读档失败、8 种语言、规则 AI 默认、可复现（随机流整份随存档）。

---

## 2. 存档：v6 → v7（自动迁移）

### 2.1 结构

v7 从平铺字段改为四个顶层分区：

```jsonc
{
  "version": 7,
  "meta": {
    "game_version": "3.6.0", "saved_at": "2026-12-31T22:00:00",
    "scenario_name": "海峡对决", "player_side": "BLUE",
    "turn": 12, "turn_limit": 20
  },
  "state": {
    "scenario": "data/maps/strait_confrontation.json",
    "armory": "data/units/armory.json",
    "player_side": "BLUE", "turn": 12, "turn_limit": 20,
    "phase": "player", "over": false, "winner": null, "win_reason": "",
    "salvo": 1, "rng": { /* 整份随机流状态 */ },
    "vp": {}, "gps": {}, "casualties": {}, "stats": {}, "vp_history": [],
    "units": [], "tiles": [], "missiles": [], "events": [],
    "sat": {}, "rules_fired": [], "log_dropped": 0,
    "env_track": { "seed": 0, "mode": "random", "fixed": null, "day_length": 6 },
    "rule_flags": {}, "spectator": false
  },
  "log": [ {"turn": 12, "side": "BLUE", "text": "…", "kind": "combat"} ]
}
```

### 2.2 迁移行为

- 读取 v6 存档时，`core.save.migrate_save` 自动执行 `6→7`：
  平铺字段搬进 `state`，补 `meta`，日志移入顶层 `log` 并只保留尾部 150 条，
  被丢弃的条数记在 `state.log_dropped`。
- v5 存档先经 `5→6`（补 `rng: null`，从种子重新起流，随机序列无法重现），
  再经 `6→7`。v1–v4 结构等同于 v5，同走这条链。
- **迁移只在内存里进行**，不会改写磁盘上的旧文件；读档说明写入
  `state.load_notes` 与战报，界面状态栏会提示。
- 迁移后的存档**不能再被 v3.5.x 读取**（旧程序会因版本高于自身而拒绝）。
- 坏档（缺 `state` 分区、缺 `scenario`、字段类型错、`rng` 内部状态损坏）
  一律只抛 `SaveError`，不终止进程。
- 幂等性：`存档 → 读档 → 再存档` 的 `state` 与 `log` 字节一致
  （读档不再往战报追加「读取存档」，界面状态栏仍有提示）。

### 2.3 兼容性检查

```bash
python tools/test_save.py          # 含 v5/v6/v7 fixture 迁移与幂等断言
```

---

## 3. 回放：v4，v3 及更早断代

### 3.1 新格式

```jsonc
{
  "format": "bwreplay",
  "version": 4,
  "game_version": "3.6.0",
  "kind": "match",
  "seed": 1234,
  "player_side": "BLUE",
  "scenario": "strait_shield.json",
  "scenario_sha256": "…",
  "scenario_data": { /* 内嵌想定 */ },
  "commands": [ /* 命令流 */ ],
  "turns": [ [ /* 回合 1 命令 */ ], [ /* 回合 2 命令 */ ] ],
  "turn_offsets": [0, 3, 7],
  "turn_hashes": [ "…", "…", "…" ],
  "result": { "winner": "RED", "vp": [108, 176], "turns": 18 },
  "note": ""
}
```

- `turns` / `turn_offsets` / `turn_hashes` 随文件保存，用于校验分块、偏移与
  回合内容哈希（尾部损坏可指出「第 N 回合不匹配」）；回放列表显示 `result` 摘要，
  当前播放器按命令下标跳转；
- 观战回放（`ai_vs_ai`）无命令流，仍由「想定 + 种子」唯一决定。

### 3.2 旧回放

- v3 及更早回放**不可在 v3.6 播放**。`ReplayFile.load()` 会抛可读错误：
  「回放格式 v3 已在 v3.6 停用，当前格式 v4。可用 v3.5.11 观看旧回放，或重新录制」。
  UI 回放列表会显示为不可读并展示原因，不崩溃。
- 需要观看旧回放：保留 v3.5.11 可执行文件。
- 只需留存内容：使用只读导出工具，不播放、不改文件：

```bash
python tools/replay_v3_dump.py old.bwrep   # 打印元信息与按回合命令时间线
```

- 想定包中内嵌的旧回放：导入 v2/v3 包时想定照常导入，回放给出「旧格式不可播」提示。

---

## 4. 模组 SDK 2.0

### 4.1 manifest（schema 2）

```json
{
  "schema": 2,
  "id": "hello",
  "name": "问候模组",
  "version": "2.0.0",
  "api": ">=2.0.0,<3.0.0",
  "entry": "main.py",
  "author": "someone",
  "description": "一句话说明",
  "requires": { "other_mod": ">=2.0.0" }
}
```

| 字段 | v3.6 要求 |
|---|---|
| `schema` | **必填 `2`**。缺省视为 1，拒绝加载并提示迁移 |
| `api` | **必填**，如 `">=2.0.0,<3.0.0"`。范围不包含 2.0.0 时拒绝 |
| `id` / `version` / `entry` / `requires` | 同 v3.5；`entry` 默认 `main.py` |

1.x 模组（`schema` 缺省或为 1、`api >=1.0.0`）**不再加载**，但错误会明确写进
启动日志、`--check` 与设置面板，并指向本节迁移说明。不会静默失败。

### 4.2 钩子回调改为事件对象

**v3.5（旧）**：

```python
def boost(state, attacker, target, weapon, damage):
    if weapon.id == "hello_gun":
        return damage * 1.5
    return None
```

**v3.6（新）**：

```python
def boost(ev):
    # ev.name / ev.state / ev.turn，其余字段按事件类型取
    if ev.weapon.id == "hello_gun":
        return ev.damage * 1.5
    return None
```

v3.6 中旧的位置参数签名**在 `api.on()` 订阅时就会被拒绝**（`ModError`，
提示改为 `handler(ev)`），不会等到开火时才炸。

事件对象 `core.mods.ModEvent` 的通用字段：`ev.name`（事件名）、
`ev.state`（对局 `GameState`）、`ev.turn`（回合号，若事件无 `turn` 则取
`state.turn_count`）。支持属性访问、`ev["字段"]`、`ev.get(字段, 默认)` 与 `in`。

| 事件 | v3.6 回调签名 | 事件对象字段 |
|---|---|---|
| `before_fire` | `handler(ev)` | `attacker`, `target`, `weapon` |
| `after_fire` | `handler(ev)` | `attacker`, `target`, `weapon`, `result` |
| `modify_damage` | `handler(ev)` | `attacker`, `target`, `weapon`, `damage` |
| `turn_start` / `turn_end` | `handler(ev)` | `turn` |
| `unit_destroyed` | `handler(ev)` | `unit`（另带 `cause`, `by`） |
| `unit_damaged` | `handler(ev)` | `unit`, `damage`, `by` |
| `facility_struck` | `handler(ev)` | `tile`, `damage`, `by` |
| `facility_captured` / `objective_captured` | `handler(ev)` | `side`, `x`, `y`, `by` |

`core.mods.HOOK_SIGNATURES` 全部为 `"(ev)"`，`core.mods.HOOK_FIELDS` 登记字段表。

### 4.3 生命周期钩子

模块可导出（不是 `api.on` 事件）：

```python
def on_load(api): ...    # register(api) 之后调用
def on_unload(api): ...  # 模组卸载（ModRegistry.unload_all()）时调用
```

### 4.4 注册 API 2.0

- `api.add_weapon/add_unit/add_sensor/add_mount` **返回注册 id**；
- 重复 id（同一模组内）或字段非法 → **立即 `ModError`**，错误带字段路径
  （如 `add_weapon.id 重复：'hello_gun'`）；
- 公开 API 白名单仍为 10 个方法（`core.mods.PUBLIC_API`）；
- `core.mods.DEPRECATED` 清空（1.x 兼容层在 2.0 不存在）。

### 4.5 示例

`examples/mods/example_laser/` 与 `examples/mods/example_orbital.py`
已迁移至 SDK 2.0，可直接作为模板。

---

## 5. 想定包 v3

- `package.json` 增 `version: 3`、`created_by`、`min_game_version`（3.6.0），
  可选 `replay_included`；`files[]` 记录 `replay.bwrep` 的 sha256。
- `export_package(..., replay_path=...)` 可内嵌 **v4 回放**；
  传旧版回放会拒绝打入。
- **v2 包仍可导入**：想定与武器覆盖照常；若包内含 v3 回放，
  导入提示「旧格式不可播，请用 v3.5.11 或重新录制」。
- v1 包（无校验和/版本）仍可导入，行为不变。

---

## 6. 想定 JSON 两处细节（v3.6）

1. **规则未知字段**：`rules` 中的未知字段不再静默忽略——
   `--check` 与 `validate_scenario` 列为 warning（`rule-field`），
   引擎读取时记入 `state.rule_warnings` 并写入战报提示，规则仍生效。
   严格模式下（直接调用 `parse_rules(raw)`）遇到坏规则仍抛 `RuleError`。
2. **训练场示例规则**：天候效果字段修正为 `{"type": "weather", "weather": "fog"}`
   （旧示例误写成 `"value": "fog"`，实际未生效）。

---

## 7. 兼容性测试命令

```bash
python tools/test_save.py      # 存档 v7 / v5→v6→v7 / 幂等
python tools/test_replay.py    # 回放 v4 / 重演一致
python tools/test_share.py     # 想定包 v3 / 回放断代提示
python tools/test_sdk.py       # SDK 2.0 / 1.x 拒绝 / 生命周期
python tools/test_mods.py      # 模组加载 / 事件对象钩子 / 错误隔离
python tools/test_bus.py       # 事件目录与钩子签名一致 / 变异断言
python tools/test_hooks.py     # 规则未知字段 warning
```



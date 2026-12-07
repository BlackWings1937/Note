# 5.4 技能与Buff配置

> 三张表描述"技能做什么、Buff 是什么、技能挂哪些 Buff"，运行时只认归一化后的 Lua 结构。

## 背景

技能与 Buff 的配置被拆成三张表，而不是一张大表。原因在于两者是多对多关系：一个 Buff（灼烧、减速、眩晕）可以被多个技能复用；一个技能可以挂多个 Buff，并且每个技能对同一个 Buff 可能需要不同参数（例如同一个减速，某个技能只持续 1.5 秒）。如果压成一张表，要么产生大量重复行，要么无法表达"技能级参数覆盖"。

三张表的分工：

- `BuffCfg`：Buff 的全局默认定义，主键 `BuffID`。
- `UnitSkillCfg`：技能基础属性，主键 `SkillID`。
- `SkillBuffCfg`：技能与 Buff 的关联子表，复合键 `SkillID + Seq`，可覆盖 Buff 默认参数。

运行时，导表工具把 Excel 转成 `.bin`，Lua 侧分别解析成 `BattleBuffConfig`、`BattleSkillConfig`，再按 `SkillID` 聚合出 `buffList`。

## 核心原理

### 三张表的关系

```mermaid
erDiagram
    BUFF_CFG {
        int BuffID PK
        string Name
        float Duration
        string EffectType
        int DamagePerTick
        int ShieldHp
        string AttachVFX
    }

    UNIT_SKILL_CFG {
        int SkillID PK
        string Name
        int TargetType
        float PreDelay
        float PostDelay
        float Cooldown
        float DamageRate
        string AnimKey
        string CastVFX
    }

    SKILL_BUFF_CFG {
        int SkillID PK
        int Seq PK
        int BuffID FK
        float OverrideDuration
        int OverrideDamagePerTick
        int OverrideShieldHp
    }

    UNIT_SKILL_CFG ||--o{ SKILL_BUFF_CFG : "SkillID 聚合"
    BUFF_CFG ||--o{ SKILL_BUFF_CFG : "BuffID 引用"
```

聚合规则：`SkillBuffCfg` 中同一 `SkillID` 的多行按 `Seq` 升序排列，生成技能的 `buffList`。每行携带"BuffID + 覆盖参数"，运行时先取 `BuffCfg` 默认值，再用非零覆盖值替换。

### Excel 表结构约定

| 行 | 内容 | 是否可改 |
|----|------|----------|
| 第 1 行 | 中文字段名，供人阅读 | 可改 |
| 第 2 行 | proto 字段名，导表工具按此匹配列 | **不可改、不可删、不可重命名** |
| 第 3 行起 | 实际数据 | 按需填写 |

第 2 行是导表工具的"钥匙"。这一行错位，轻则字段为空，重则整表数据错列。新增字段时必须同时改 proto、Excel 第 2 行、Lua 解析三处，缺一不可。

### BuffCfg 字段

生命周期与叠加：

| 字段 | 类型 | 说明 |
|------|------|------|
| `BuffID` | int | 主键，全局唯一 |
| `Name` | string | 可读名称，用于调试 |
| `Duration` | float | 持续秒数；`0` 表示永久，直到手动移除 |
| `TickInterval` | float | 周期效果间隔；`0` 表示只在添加/移除时各触发一次 |
| `Stackable` | bool | 是否可叠加 |
| `MaxStack` | int | 最大层数，`Stackable=true` 时生效 |
| `RefreshOnAdd` | bool | 重复添加是否重置持续时间 |

效果参数：

| 字段 | 类型 | 生效条件 |
|------|------|----------|
| `EffectType` | string | 核心分发字段，见下表 |
| `DamagePerTick` | int | `dot` |
| `HealPerTick` | int | `hot` |
| `PhysAtk` | float | `attr_mod`，`0.3` 表示 +30% |
| `PhysDef` | float | `attr_mod`，`-0.2` 表示 -20% |
| `ShieldHp` | int | `shield` |
| `MoveSpeedRate` | float | `slow/speed_up`，`0.4` 表示移速乘 0.4 |

粒子表现：

| 字段 | 类型 | 说明 |
|------|------|------|
| `AttachVFX` | string | 持续阶段循环特效路径，空=无 |
| `AttachSocket` | string | 三阶段共用挂点，空=默认 `FX_BodySocket` |
| `AttachVFXDelay` | float | 持续特效延迟挂载秒数，`0`=立即 |
| `AddVFX` | string | 添加瞬间一次性特效 |
| `AddVFXDuration` | float | 添加特效时长，`0`=使用资产默认 |
| `RemoveVFX` | string | 移除瞬间一次性特效 |
| `RemoveVFXDuration` | float | 移除特效时长，`0`=使用资产默认 |

### EffectType 分发

| 填值 | 含义 | 生效参数 | 分类 |
|------|------|----------|------|
| `dot` | 持续伤害 | `DamagePerTick` | 减益 |
| `hot` | 持续治疗 | `HealPerTick` | 增益 |
| `attr_mod` | 属性修改 | `PhysAtk / PhysDef` | 可增可减 |
| `shield` | 护盾 | `ShieldHp` | 增益 |
| `stun` | 眩晕，无法行动 | 无额外参数 | 减益 |
| `slow` | 减速 | `MoveSpeedRate` | 减益 |
| `speed_up` | 加速 | `MoveSpeedRate` | 增益 |

每种类型只读自己的参数，无关字段留空。`stun` 的持续时间完全由 `Duration` 决定；`shield` 通常在添加时加盾、移除时扣盾，因此 `TickInterval=0` 是常见配置。

### Buff 粒子三阶段

```mermaid
flowchart LR
    A["Buff 添加"] --> B["AddVFX<br/>一次性"]
    B --> C["等待 AttachVFXDelay"]
    C --> D["AttachVFX<br/>循环挂载"]
    D --> E["Buff 到期/被移除"]
    E --> F["RemoveVFX<br/>一次性"]
    E --> G["卸载 AttachVFX 组件"]
```

| 阶段 | 字段 | 播放方式 | 时长控制 |
|------|------|----------|----------|
| 添加 | `AddVFX` | 一次性 | `AddVFXDuration`，0=资产默认 |
| 持续 | `AttachVFX` | 循环挂载在角色 Socket | 跟随 `Duration`，可延迟 `AttachVFXDelay` |
| 移除 | `RemoveVFX` | 一次性 | `RemoveVFXDuration`，0=资产默认 |

三个字段相互独立，可以只配持续阶段，也可以三阶段都配。护盾类通常三阶段齐全：激活光效 → 循环护盾 → 破碎消散；DOT 类通常只配持续循环。

### UnitSkillCfg 字段

基础属性：

| 字段 | 类型 | 说明 |
|------|------|------|
| `SkillID` | int | 主键，全局唯一 |
| `Name` | string | 可读名称 |
| `TargetType` | int | `1`=自己，`2`=敌人 |
| `SeekType` | int | `1`=需索敌，`2`=无索敌 |
| `CastRange` | float | 索敌距离；`0`=使用单位 `atkRange` |
| `AoeRadius` | float | AOE 半径；`0`=单体 |
| `AoeShape` | int | `1`=圆，`2`=扇形 |
| `SectorAngle` | float | 扇形角度（度），`AoeShape=2` 时生效 |
| `HitCount` | int | 命中次数，默认 1 |
| `HitInterval` | float | 多次命中间隔；`HitCount=1` 时无意义 |
| `PreDelay` | float | 起手到第一次命中的时间 |
| `PostDelay` | float | 最后一次命中到技能结束的时间 |
| `Cooldown` | float | 上一次技能结束到下一次可释放的间隔 |
| `DamageRate` | float | 伤害系数，`1.0`=1 倍攻击力 |

表现字段：

| 字段 | 说明 |
|------|------|
| `AnimKey` | 动画 key 或完整资产路径；空=默认 `attack` |
| `CastVFX` | 前摇时挂在施法者身上的特效 |
| `ProjectileVFX` | 飞向目标的弹道特效；空=无投射物 |
| `HitVFX` | 命中时播放的特效 |
| `AoePersistVFX` | AOE 命中阶段全程循环的范围特效 |
| `AoeVFXScale` | AOE 持续特效缩放，默认 `1.0` |

### 技能释放时间线

```text
|<-- PreDelay -->|<-- HitCount × HitInterval -->|<-- PostDelay -->|<-- Cooldown -->|
   起手动画/施法特效      逐次伤害 + Buff           收招动画           CD 计时
                        ↑ 首次命中在 PreDelay 结束当帧
                        ↑ 总施法 = PreDelay + (HitCount-1)×HitInterval + PostDelay
```

技能没有"总持续时间"字段，这是有意的设计。总时长无法推导阶段比例：3 秒里前摇占多少、后摇占多少、多段伤害如何分布，都需要独立字段。阶段驱动还能让策划只调前摇而不影响命中节奏。代码侧的总时长公式只是派生值，不参与状态机。

### SkillBuffCfg 与覆盖语义

| 字段 | 说明 |
|------|------|
| `SkillID` | 复合键之一，关联 `UnitSkillCfg.SkillID` |
| `Seq` | 复合键之一，从 1 递增，决定挂载顺序 |
| `BuffID` | 关联 `BuffCfg.BuffID` |
| `OverrideDuration` | 覆盖持续时间 |
| `OverrideDamagePerTick` | 覆盖每次 Tick 伤害 |
| `OverrideHealPerTick` | 覆盖每次 Tick 治疗 |
| `OverrideShieldHp` | 覆盖护盾血量 |
| `OverrideMoveSpeedRate` | 覆盖移速比例 |
| `OverridePhysAtk` | 覆盖攻击力系数 |
| `OverridePhysDef` | 覆盖防御力系数 |

覆盖约定：**`0` 或留空 = 不覆盖**，使用 `BuffCfg` 默认值。这意味着无法用覆盖把参数显式改成 0；如果需要 0 值，应改 `BuffCfg` 或拆独立 Buff。这是配置层一个必须记住的语义陷阱。

## 实现与调用链

### 解析与聚合

```mermaid
flowchart TD
    A["Excel: BuffCfg"] --> B["导表工具"]
    C["Excel: UnitSkillCfg"] --> B
    D["Excel: SkillBuffCfg"] --> B
    B --> E[".bin"]
    E --> F["BattleBuffConfig<br/>BuffID -> buffCfg"]
    E --> G["BattleSkillConfig<br/>_BuildSkillFromRow + buffList"]
    F --> H["BattleBuffManager:AddBuff"]
    G --> I["BattleSkillManager:RegisterUnit"]
    I --> J["_DoHit 时遍历 buffList"]
    J --> H
```

`BattleSkillConfig` 的解析分两步：先解析技能主表得到基础字段，再按 `SkillID` 聚合子表得到 `buffList`。归一化后的字段名是 camelCase，导表产物里是 PascalCase（如 `HitCount` → `hitCount`），调试时不要混用。

### 施加 Buff

技能每次命中时：

1. 判断 `damageRate > 0`，计算并扣除伤害；为 0 时跳过伤害但仍处理 Buff。
2. 遍历 `buffList`，把 `overrideParams` 合并到 `BuffCfg` 的副本上。
3. 调用 `BattleBuffManager:AddBuff(target, buffId, source, overrides)`。
4. 由 BuffManager 处理叠加、刷新、持续计时与粒子挂载。

`AddBuff` 的 `target` 当前就是命中目标；技能系统没有"给自己/给友军"的分支。实现自我增益只能依赖 `TargetType=1`，此时目标是施法者本身。

### 单位与技能的关联

技能表定义的是"技能本身"，单位还需要引用技能：

- 怪物/建筑：`MonsterAttrCfg` / `BattleBuildingCfg` 的 `SkillID1`、`SkillID2`。
- 英雄/领主：由 `BattleUnitConfig` 构建单位配置时写入技能槽。

单位生成后 `_RegisterUnitSkills(actor, unitId)` 读取这两个槽位并注册。技能槽上限为 2，技能循环是槽位轮流释放，没有优先级。

## 配置案例

### 案例 1：纯伤害单体技能

需求：3 倍攻击力、CD 6 秒。

```text
UnitSkillCfg:
SkillID=1000030, TargetType=2, SeekType=1, AoeRadius=0,
HitCount=1, PreDelay=0.6, PostDelay=0.4, Cooldown=6.0, DamageRate=3.0
```

`SkillBuffCfg` 不填。

### 案例 2：圆形 AOE + 减速

需求：半径 350cm、1.5 倍伤害、CD 10 秒、命中后减速 2 秒（移速 30%）。

```text
BuffCfg:
BuffID=100010, Duration=3.0, TickInterval=0, EffectType=slow,
MoveSpeedRate=0.3, AttachVFX=/Game/VFX/Ice_Slow.Ice_Slow

UnitSkillCfg:
SkillID=1000040, TargetType=2, SeekType=1, AoeRadius=350, AoeShape=1,
HitCount=1, PreDelay=0.5, PostDelay=0.3, Cooldown=10.0, DamageRate=1.5

SkillBuffCfg:
SkillID=1000040, Seq=1, BuffID=100010, OverrideDuration=2.0
```

注意：当前 `TargetType=2` 时，Buff 施加给被命中的敌人；给自身加护盾需要独立的 `TargetType=1` 技能。

### 案例 3：纯 Buff 自我增益

需求：战吼，自身攻击 +30%，持续 10 秒，CD 12 秒，无伤害。

```text
BuffCfg:
BuffID=100020, Duration=10.0, TickInterval=0, EffectType=attr_mod, PhysAtk=0.3

UnitSkillCfg:
SkillID=1000050, TargetType=1, SeekType=2, AoeRadius=0,
HitCount=1, PreDelay=0.3, PostDelay=0.2, Cooldown=12.0,
DamageRate=0, AnimKey=cheer

SkillBuffCfg:
SkillID=1000050, Seq=1, BuffID=100020
```

`SeekType=2` 表示不索敌，CD 好直接释放；`DamageRate=0` 不造成伤害但仍会施加 Buff。

多段技能会多次施加同一个 Buff，是否叠加/刷新由 `BuffCfg` 的 `Stackable/MaxStack/RefreshOnAdd` 决定，而不是由技能表决定；DOT 的每次 Tick 伤害可用 `OverrideDamagePerTick` 按技能覆盖。

## ID 编制规范

BuffID 为 6 位、SkillID 为 7 位，首段 `1` 表示战斗系统预留，第二段 `0` 表示类别，其余为流水：

| 类型 | 范围 | 用途 |
|------|------|------|
| BuffID | `100001~100999` | 常规 Buff（dot/hot/stun/slow/speed_up） |
| BuffID | `101001~101999` | 属性 Buff（attr_mod） |
| BuffID | `102001~102999` | 护盾 Buff（shield） |
| SkillID | `1000010~1009999` | 怪物技能 |
| SkillID | `1010000~1019999` | 建筑技能 |
| SkillID | `1020000~1029999` | 领主/英雄技能 |
| 两者 | `103...~109...` | 扩展预留 |

## 踩坑排查

| 现象 | 原因 | 处理 |
|------|------|------|
| 配置不生效 | 没跑导表工具，只改了 Excel | 走完整"Excel → bin → Lua"流程 |
| 字段整列错位 | Excel 第 2 行 proto 名被改/删 | 恢复第 2 行 |
| 技能 ID 冲突 | 主键重复 | 按 ID 规范重新分配 |
| 技能放了没效果 | 单位未引用 `SkillID1/SkillID2` | 检查单位配置 |
| Buff 没挂上 | 子表 `SkillID/BuffID` 拼错 | 对照主表与 Buff 表 |
| 想覆盖成 0 但无效 | `0` 被约定为"不覆盖" | 改 BuffCfg 或拆独立 Buff |
| 永久 Buff 不消失 | `Duration=0` | 明确需要手动移除 |
| Buff 不周期生效 | `TickInterval=0` | 填正数才周期 Tick |
| AOE 技能投射物不出现 | AOE 走范围结算，跳过投射物 | 远程单体才配 `projectileVFX` |
| VFX 报 Warning | 路径不存在或格式错误 | 使用 `/Game/.../资产名.资产名` |

## 检查清单

- [ ] 新增字段是否同步修改 proto、Excel 第 2 行、Lua 解析三处？
- [ ] `EffectType` 与参数字段是否匹配？
- [ ] `Duration=0` / `TickInterval=0` 的语义是否符合预期？
- [ ] 覆盖参数是否误用了 `0`？
- [ ] 技能是否已挂到具体单位的技能槽？
- [ ] 多段技能的 Buff 叠加/刷新策略是否在 `BuffCfg` 中明确？
- [ ] 粒子路径是否存在，Socket 是否存在于目标骨骼？
- [ ] AOE 技能是否误配了投射物字段？

## 相关章节

- [战斗系统架构与数据模型](01-战斗系统架构与数据模型.md)
- [技能系统实现](03-技能系统实现.md)
- [技能动画与表现](05-技能动画与表现.md)
- [技能特效挂点与 AOE 插槽](06-技能特效挂点与AOE插槽.md)
- [Niagara 粒子控制](../09-特效与渲染/02-Niagara粒子控制.md)

## 来源

- `Projs/GoldenCity/doc/Battle/策划配置指南_战斗技能与Buff.md` — 1、系统概览；2、配置流程；3、Buff 配置表；4、技能配置表（含释放时间线）；5、技能 Buff 子表；6、配置实战案例；7、ID 编制规范；8、FAQ；9、枚举速查
- `Projs/GoldenCity/doc/Battle/战斗模块技能.md` — 一、现有技能系统能配什么
- `Projs/GoldenCity/doc/Battle/新增AOE特效插槽.md` — 弹幕雨配置与时间线

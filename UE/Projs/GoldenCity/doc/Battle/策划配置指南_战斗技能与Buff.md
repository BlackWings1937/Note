# 策划配置指南：战斗技能与 Buff

> **适用版本**：当前版本  
> **更新时间**：2026-06-16  
> **适用人群**：战斗策划、数值策划  
> **前置知识**：了解 Excel 基本操作、表格上对应的三张 Sheet

---

## 目录

1. [系统概览](#1-系统概览)
2. [配置流程速查](#2-配置流程速查)
3. [Buff配置表（BBuff配置.xlsx）](#3-buff配置表bbuff配置xlsx)
4. [技能配置表（F战斗技能表.xlsx → 技能配置）](#4-技能配置表f战斗技能表xlsx--技能配置)
5. [技能Buff子表（F战斗技能表.xlsx → 技能Buff子表）](#5-技能buff子表f战斗技能表xlsx--技能buff子表)
6. [配置实战案例](#6-配置实战案例)
7. [ID 编制规范](#7-id-编制规范)
8. [常见问题（FAQ）](#8-常见问题faq)
9. [附录：枚举速查表](#9-附录枚举速查表)

---

## 1. 系统概览

### 三张表的关系

```
┌─────────────────────┐
│   BuffCfg (BBuff配置)  │  ← 定义所有 Buff 的基础效果
│   主键: BuffID        │
└─────────┬───────────┘
          │ 被引用
          ▼
┌─────────────────────┐
│  SkillBuffCfg (子表)  │  ← 把 Buff 挂到技能上 + 覆盖参数
│  复合键: SkillID+Seq  │
└─────────┬───────────┘
          │ 按SkillID聚合
          ▼
┌─────────────────────┐
│ UnitSkillCfg (主表)   │  ← 定义技能的伤害/CD/AOE等基础属性
│  主键: SkillID        │
└─────────────────────┘
```

### 文件与 Excel 对应

| 表名 | Excel 文件 | Sheet 名 | 用途 |
|------|-----------|----------|------|
| BuffCfg | `BBuff配置.xlsx` | `Buff配置` | Buff 基础定义 |
| UnitSkillCfg | `F战斗技能表.xlsx` | `技能配置` | 技能主表 |
| SkillBuffCfg | `F战斗技能表.xlsx` | `技能Buff子表` | 技能→Buff 关联 |

### Excel 表格结构约定

- **第 1 行**：中文字段名（策划可读的列标题）
- **第 2 行**：proto 字段名（导表工具识别，**请勿修改本行**）
- **第 3 行起**：实际数据，从第 3 行第 1 列开始填写

> ⚠️ **重要**：第 2 行是导表工具用来匹配列的"钥匙"，**请勿修改、删除或重命名**，否则导表会失败或数据错位。

---

## 2. 配置流程速查

```
① BuffCfg：先定义你要用的 Buff（如灼烧、减速、眩晕）并分配 BuffID
        ↓
② UnitSkillCfg：再定义技能本身（ID、伤害系数、CD、AOE形状等）
        ↓
③ SkillBuffCfg：最后把 Buff 挂到技能上（可覆盖 Buff 的默认参数）
        ↓
④ 运行导表工具 → 产生 .bin → Lua 自动生效
```

---

## 3. Buff配置表（BBuff配置.xlsx）

### 字段说明

| 序号 | 中文字段名 | 字段名 | 类型 | 说明 |
|------|-----------|--------|------|------|
| 1 | BuffID | BuffID | 整数 | **主键**，全局唯一。建议 6 位，见 [ID 规范](#7-id-编制规范) |
| 2 | Buff名称 | Name | 字符串 | 策划可读名称，用于日志和调试 |
| 3 | 持续时间(秒) | Duration | 小数 | Buff 存活时长。填 `0` 表示永久，直到手动移除 |
| 4 | Tick间隔(秒) | TickInterval | 小数 | Tick 间隔。填 `0` 表示添加/移除时各触发一次 |
| 5 | 是否可叠加 | Stackable | 布尔 | `true`/`false`。为 true 时同一技能可叠加多层 |
| 6 | 最大叠加层数 | MaxStack | 整数 | Stackable=true 时生效，如填 `3` 最多叠 3 层 |
| 7 | 重复添加是否刷新 | RefreshOnAdd | 布尔 | `true`/`false`。true 时重复添加会重置 Duration 倒计时 |
| 8 | 效果类型 | EffectType | 字符串 | **核心字段**。决定Buff行为，详见下表 |
| 9 | 每次Tick伤害 | DamagePerTick | 整数 | Dot 类型时生效 |
| 10 | 每次Tick治疗 | HealPerTick | 整数 | Hot 类型时生效 |
| 11 | 攻击力修正系数 | PhysAtk | 小数 | AttrMod 类型时生效。`0.3` = +30% |
| 12 | 防御力修正系数 | PhysDef | 小数 | AttrMod 类型时生效。`-0.2` = -20% |
| 13 | 护盾血量 | ShieldHp | 整数 | Shield 类型时生效 |
| 14 | 移速变化比例 | MoveSpeedRate | 小数 | Slow/SpeedUp 时生效。`0.4` = 移速×0.4（减速60%） |
| 15 | 挂载特效路径 | AttachVFX | 字符串 | **持续阶段**：Buff持续期间角色身上循环播放的粒子特效，空=无 |
| 16 | 特效挂载Socket | AttachSocket | 字符串 | **三阶段共用**挂点名称，空=默认 `FX_BodySocket`（见[Socket速查](#socket挂点速查)） |
| 17 | 持续特效延迟(s) | AttachVFXDelay | 小数 | AttachVFX 延迟多少秒后再挂载。`0`/空 = 立即挂载 |
| 18 | 添加特效路径 | AddVFX | 字符串 | **添加阶段**：Buff添加瞬间播放的一次性粒子特效，空=无 |
| 19 | 添加特效持续(s) | AddVFXDuration | 小数 | AddVFX 持续时长。`0`=使用特效默认时长 |
| 20 | 移除特效路径 | RemoveVFX | 字符串 | **移除阶段**：Buff移除瞬间播放的一次性粒子特效，空=无 |
| 21 | 移除特效持续(s) | RemoveVFXDuration | 小数 | RemoveVFX 持续时长。`0`=使用特效默认时长 |

### EffectType 效果类型

| 填值 | 含义 | 生效参数字段 | Buff归类 |
|------|------|-------------|---------|
| `dot` | 持续伤害 | DamagePerTick | 减益（debuff） |
| `hot` | 持续治疗 | HealPerTick | 增益（buff） |
| `attr_mod` | 属性修改 | PhysAtk / PhysDef | 可增益也可减益 |
| `shield` | 护盾 | ShieldHp | 增益（buff） |
| `stun` | 眩晕（无法行动） | 无额外参数 | 减益（debuff） |
| `slow` | 减速 | MoveSpeedRate | 减益（debuff） |
| `speed_up` | 加速 | MoveSpeedRate | 增益（buff） |

> **注意**：每种 EffectType 只需要填其对应的参数字段，无关字段留空即可。  
> 例如 `stun` 类型：Duration 决定了眩晕时长，不需要填 DamagePerTick 等字段。

### Buff粒子特效三阶段

每个 Buff 可以在**三个时间点**播放粒子特效，所有特效统一挂载到 `AttachSocket` 指定的骨骼挂点：

```
Buff添加瞬间               Buff持续期间                 Buff移除瞬间
    │                          │                           │
    ▼                          ▼                           ▼
┌────────┐   delay后   ┌──────────────┐   Buff到期   ┌──────────┐
│ AddVFX  │ ────────→ │  AttachVFX   │ ───────────→ │RemoveVFX │
│ (一次性) │            │ (循环播放)    │              │ (一次性)  │
└────────┘            └──────────────┘              └──────────┘
```

| 阶段 | 对应字段 | 播放行为 | 持续时长控制 |
|------|---------|---------|-------------|
| 添加 | `AddVFX` | 一次性播放 | `AddVFXDuration`（0=自带时长） |
| 持续 | `AttachVFX` | **循环**挂载在角色身上 | 跟随 Buff Duration。可通过 `AttachVFXDelay` 延迟挂载 |
| 移除 | `RemoveVFX` | 一次性播放 | `RemoveVFXDuration`（0=自带时长） |

> 💡 **使用建议**：
> - 护盾/增益 Buff → 配 `AddVFX`（激活光效）+ `AttachVFX`（护盾光环循环）+ `RemoveVFX`（破碎消散）
> - DOT/减益 Buff → 配 `AttachVFX`（持续灼烧/毒雾循环），`AttachVFXDelay` 可做延迟起效
> - 简单 Buff → 只配 `AttachVFX` 即可，其余留空
> - 所有字段均可留空，不留空才播放，无强制依赖关系

### Buff配置示例

| BuffID | Name | Duration | TickInterval | Stackable | MaxStack | RefreshOnAdd | EffectType | DamagePerTick | ShieldHp | MoveSpeedRate | AttachVFX | AttachVFXDelay | AddVFX | AddVFXDuration | RemoveVFX | RemoveVFXDuration |
|--------|------|----------|--------------|-----------|----------|--------------|------------|---------------|----------|---------------|-----------|----------------|--------|----------------|-----------|-------------------|
| 100001 | 灼烧 | 5.0 | 1.0 | true | 3 | true | dot | 50 | | | /Game/VFX/Fire_DOT.Fire_DOT | | | | | |
| 100002 | 减速 | 3.0 | 0 | false | 1 | true | slow | | | 0.4 | | | | | | |
| 100005 | 眩晕 | 2.0 | 0 | false | 1 | false | stun | | | | | | | | | |
| 100006 | 护盾 | 6.0 | 0 | false | 1 | true | shield | | 200 | | /Game/VFX/Shield_Aura.Shield_Aura | | /Game/VFX/Shield_Activate.Shield_Activate | | /Game/VFX/Shield_Break.Shield_Break | |

> 注：VFX 路径格式为 `/Game/VFX/子目录/资产名.资产名`，对应 Content Browser 中的 Niagara System 资产。实际路径以美术输出的为准。

---

## 4. 技能配置表（F战斗技能表.xlsx → 技能配置）

### 字段说明

| 序号 | 中文字段名 | 字段名 | 类型 | 说明 |
|------|-----------|--------|------|------|
| 1 | 技能ID | SkillID | 整数 | **主键**，全局唯一。建议 7 位，见 [ID 规范](#7-id-编制规范) |
| 2 | 技能名称 | Name | 字符串 | 策划可读名称 |
| 3 | 目标类型 | TargetType | 整数 | `1`=自己，`2`=敌人 |
| 4 | 索敌类型 | SeekType | 整数 | `1`=需索敌（范围内有敌人才释放），`2`=无索敌（CD好直接放） |
| 5 | 释放距离(cm) | CastRange | 小数 | 索敌距离。填 `0` 表示使用单位自身的攻击范围 |
| 6 | AOE半径(cm) | AoeRadius | 小数 | 范围伤害半径。填 `0` 表示单体技能 |
| 7 | AOE形状 | AoeShape | 整数 | `1`=圆形，`2`=扇形。AoeRadius=0 时此字段无意义 |
| 8 | 扇形角度 | SectorAngle | 小数 | AoeShape=扇形时生效，单位：度 |
| 9 | 命中次数 | HitCount | 整数 | 技能释放期间命中多少次。默认填 `1` |
| 10 | 命中间隔(秒) | HitInterval | 小数 | 多次命中的间隔。HitCount=1 时此字段无意义 |
| 11 | 前摇(秒) | PreDelay | 小数 | 从起手到第一次命中的时间 |
| 12 | 后摇(秒) | PostDelay | 小数 | 最后一次命中到技能完全结束的时间 |
| 13 | 冷却(秒) | Cooldown | 小数 | 上一次技能结束到下一次可释放的间隔 |
| 14 | 伤害系数 | DamageRate | 小数 | 伤害 = 攻击力 × DamageRate - 目标防御。`1.0`=1倍 |
| 15 | 动画Key | AnimKey | 字符串 | 播放的技能动画标识。空=默认使用"attack"动画 |
| 16 | 施法特效路径 | CastVFX | 字符串 | 前摇时在施法者身上播放的粒子特效资源路径，空=无 |
| 17 | 投射物特效路径 | ProjectileVFX | 字符串 | 飞向目标的弹道特效资源路径，空=无投射物（近战） |
| 18 | 击中特效路径 | HitVFX | 字符串 | 命中目标时播放的粒子特效资源路径，空=无 |
| 19 | AoE持续特效路径 | AoePersistVFX | 字符串 | AoE技能命中阶段**全程循环**播放的范围特效，空=无。用于弹幕雨、火焰风暴等持续范围技能 |
| 20 | AoE特效缩放 | AoeVFXScale | 小数 | AoePersistVFX 的缩放系数，默认 `1.0`。填 `2.0` 即放大两倍。不影响 HitVFX |

### 技能释放时间线

```
┌─────────────┬──────────────────────┬─────────────┐
│   前摇       │      命中阶段         │   后摇       │
│  PreDelay   │  HitCount × Interval │  PostDelay  │
│  (播放动画)  │  (逐次触发伤害+Buff)  │  (收招动画)  │
└─────────────┴──────────────────────┴─────────────┘
               ↑ 总施法时长 = PreDelay + (HitCount-1)×HitInterval + PostDelay
               ↑ CD 从后摇结束时开始计时
```

### 为什么没有「总持续时间」字段？

你可能注意到技能表里**没有一个叫"持续时间"的字段**——只有 PreDelay、HitCount、HitInterval、PostDelay 这几项。这不是遗漏，而是**有意为之的设计**。

#### 技能是阶段驱动，而非时长驱动

技能被建模为一个**状态机**，按阶段逐个推进：

```
Idle → Cooldown → PreDelay → Hitting → PostDelay → Cooldown → ...
```

每个阶段由不同字段独立控制，阶段之间边界明确：

| 阶段 | 控制字段 | 做什么 | 代码行为 |
|------|---------|--------|---------|
| **前摇** | `PreDelay` | 播放起手动画、施法特效 | `preTimer ≥ PreDelay` 时进入 Hitting |
| **命中** | `HitCount` × `HitInterval` | 逐段触发伤害和 Buff | `hitsDone ≥ HitCount` 时进入 PostDelay |
| **后摇** | `PostDelay` | 播放收招动画 | `postTimer ≥ PostDelay` 时技能结束，CD 开始计时 |

#### 如果只用一个「总时长」字段会有什么问题？

| 问题 | 说明 |
|------|------|
| **阶段比例无法确定** | 总时长 3 秒，前摇该分多少？后摇分多少？无法推算，状态机无法正确流转 |
| **多段命中无法分布** | HitCount=3 时，3 段伤害需要在命中阶段内均匀触发。一个总时长无法推导出 `HitInterval` |
| **CD 起点模糊** | CD 是从后摇结束开始计算的，不是从技能释放开始。总时长模糊了这个关键边界 |
| **策划调整粒度粗** | 只想调前摇速度而不影响命中节奏 → 做不到。改总时长会等比例影响所有阶段 |

#### 当前设计的优势

将技能拆成三个独立阶段的字段，带来以下好处：

1. **精确控制**：策划可以单独调前摇（让技能出手更快）而不影响命中次数和命中节奏
2. **多段伤害灵活**：3 段伤害间隔 0.3 秒还是 0.5 秒？HitCount + HitInterval 直接配就行
3. **CD 边界清晰**：`Cooldown` 明确从后摇结束开始计算，没有歧义
4. **动画对齐**：前摇 = 起手动画时长，后摇 = 收招动画时长，可以直接和动画师给的时长对齐

#### 如何快速算出总时长？

代码中已提供工具函数，策划无需手算：

```lua
-- 公式（代码自动计算）
总时长 = PreDelay + (HitCount - 1) × HitInterval + PostDelay

-- 示例：PreDelay=0.8, HitCount=3, HitInterval=0.5, PostDelay=0.5
总时长 = 0.8 + (3 - 1) × 0.5 + 0.5 = 2.3 秒
```

#### 配置建议

| 技能类型 | PreDelay | HitCount/HitInterval | PostDelay | Cooldown |
|---------|----------|---------------------|-----------|----------|
| 快速普攻 | 0.2~0.4 | 1 / 0 | 0.2~0.3 | 1.0~2.0 |
| 多段连击 | 0.3~0.5 | 3~5 / 0.2~0.4 | 0.3~0.5 | 4.0~8.0 |
| 重击/蓄力 | 0.8~1.5 | 1 / 0 | 0.4~0.8 | 6.0~12.0 |
| AOE 范围技 | 0.5~1.0 | 1~3 / 0.3~0.5 | 0.3~0.6 | 8.0~15.0 |
| 纯 Buff 技能 | 0.2~0.5 | 1 / 0 | 0.2~0.3 | 10.0~20.0 |

### 技能配置示例

#### 示例 1：单体近战强击（火焰冲击）

| SkillID | Name | TargetType | SeekType | CastRange | AoeRadius | AoeShape | SectorAngle | HitCount | HitInterval | PreDelay | PostDelay | Cooldown | DamageRate | AnimKey |
|---------|------|------------|----------|-----------|-----------|----------|-------------|----------|-------------|----------|-----------|----------|------------|---------|
| 1000010 | 火焰冲击 | 2 | 1 | 0 | 0 | 1 | 0 | 1 | 0 | 0.5 | 0.3 | 5.0 | 2.0 | cheer |

#### 示例 2：圆形 AOE 多段伤害（地震波）

| SkillID | Name | TargetType | SeekType | CastRange | AoeRadius | AoeShape | SectorAngle | HitCount | HitInterval | PreDelay | PostDelay | Cooldown | DamageRate |
|---------|------|------------|----------|-----------|-----------|----------|-------------|----------|-------------|----------|-----------|----------|------------|
| 1000011 | 地震波 | 2 | 1 | 0 | 400 | 1 | 0 | 3 | 0.5 | 0.8 | 0.5 | 8.0 | 1.2 |

#### 示例 3：对自身释放的无索敌技能（自我增益）

| SkillID | Name | TargetType | SeekType | CastRange | AoeRadius | AoeShape | SectorAngle | HitCount | HitInterval | PreDelay | PostDelay | Cooldown | DamageRate |
|---------|------|------------|----------|-----------|-----------|----------|-------------|----------|-------------|----------|-----------|----------|------------|
| 1000020 | 战斗怒吼 | 1 | 2 | 0 | 0 | 1 | 0 | 1 | 0 | 0.3 | 0.2 | 12.0 | 0 |


---

## 5. 技能Buff子表（F战斗技能表.xlsx → 技能Buff子表）

### 核心概念

这张子表用于**将 Buff 挂载到技能上**，并且允许**覆盖 Buff 的默认参数**。

- 一个技能可以挂**多个 Buff**（多行，用 Seq 排序）
- 覆盖参数为 `0`/留空 → 不覆盖，使用 BuffCfg 里的默认值
- 覆盖参数非 `0` → 使用此处的覆盖值

### 字段说明

| 序号 | 中文字段名 | 字段名 | 类型 | 说明 |
|------|-----------|--------|------|------|
| 1 | 技能ID | SkillID | 整数 | **复合键之一**。关联 UnitSkillCfg.SkillID |
| 2 | 序号 | Seq | 整数 | **复合键之一**。从 `1` 开始递增，决定 Buff 挂载顺序 |
| 3 | BuffID | BuffID | 整数 | 关联 BuffCfg.BuffID |
| 4 | 覆盖持续时间 | OverrideDuration | 小数 | 覆盖 BuffCfg.Duration。`0`=不覆盖 |
| 5 | 覆盖每次伤害 | OverrideDamagePerTick | 整数 | 覆盖 BuffCfg.DamagePerTick。`0`=不覆盖 |
| 6 | 覆盖每次治疗 | OverrideHealPerTick | 整数 | 覆盖 BuffCfg.HealPerTick。`0`=不覆盖 |
| 7 | 覆盖护盾血量 | OverrideShieldHp | 整数 | 覆盖 BuffCfg.ShieldHp。`0`=不覆盖 |
| 8 | 覆盖移速比例 | OverrideMoveSpeedRate | 小数 | 覆盖 BuffCfg.MoveSpeedRate。`0`=不覆盖 |
| 9 | 覆盖攻击力系数 | OverridePhysAtk | 小数 | 覆盖 BuffCfg.PhysAtk。`0`=不覆盖 |
| 10 | 覆盖防御力系数 | OverridePhysDef | 小数 | 覆盖 BuffCfg.PhysDef。`0`=不覆盖 |

> ⚠️ **覆盖约定**：`0` 或留空 = **不覆盖**，技能命中时使用 BuffCfg 的默认值。  
> 如果 BuffCfg 里的默认值本身就是 `0`（如 Stun 类型的 DamagePerTick），则覆不覆盖效果一样。

### 配置示例

#### 场景 A：火焰冲击 → 附加灼烧（覆盖每次伤害为 30）

| SkillID | Seq | BuffID | OverrideDamagePerTick | 其余Override |
|---------|-----|--------|----------------------|-------------|
| 1000010 | 1 | 100001 | 30 | 留空 |

- BuffCfg 中灼烧(100001)的全局默认 DamagePerTick=50，这里覆盖为 30

#### 场景 B：地震波 → 减速（用默认）+ 眩晕（覆盖持续时间为 1.5 秒）

| SkillID | Seq | BuffID | OverrideDuration | 其余Override |
|---------|-----|--------|------------------|--------------|
| 1000011 | 1 | 100002 | 0 | 留空 |
| 1000011 | 2 | 100005 | 1.5 | 留空 |

- 减速(100002)：不覆盖任何参数，使用 BuffCfg 默认的 Duration=3.0 和 MoveSpeedRate=0.4
- 眩晕(100005)：覆盖 Duration=1.5 秒（BuffCfg 默认为 2.0 秒）

---

## 6. 配置实战案例

### 案例 1：纯伤害单体技能（无附加Buff）

**需求**：制作一个"重击"技能，对敌人造成 3 倍攻击力伤害，CD 6 秒。

**只需改 UnitSkillCfg 一张表**：

| SkillID | Name | TargetType | SeekType | CastRange | AoeRadius | HitCount | PreDelay | PostDelay | Cooldown | DamageRate |
|---------|------|------------|----------|-----------|-----------|----------|----------|-----------|----------|------------|
| 1000030 | 重击 | 2 | 1 | 0 | 0 | 1 | 0.6 | 0.4 | 6.0 | 3.0 |

SkillBuffCfg 不填（没有附加Buff）。

---

### 案例 2：AOE 圆形伤害 + 减速

**需求**：制作一个"冰霜新星"技能，半径 350cm 圆形范围伤害 1.5 倍，CD 10 秒，对被命中敌人附加 2 秒减速（移速降至 30%），并附加 100 护盾给自己。

**① UnitSkillCfg**：

| SkillID | Name | TargetType | SeekType | CastRange | AoeRadius | AoeShape | HitCount | PreDelay | PostDelay | Cooldown | DamageRate |
|---------|------|------------|----------|-----------|-----------|----------|----------|----------|-----------|----------|------------|
| 1000040 | 冰霜新星 | 2 | 1 | 0 | 350 | 1 | 1 | 0.5 | 0.3 | 10.0 | 1.5 |

**② BuffCfg（如减速 Buff 还没定义）**：

| BuffID | Name | Duration | TickInterval | Stackable | MaxStack | RefreshOnAdd | EffectType | MoveSpeedRate | AttachVFX |
|--------|------|----------|--------------|-----------|----------|--------------|------------|---------------|-----------|
| 100010 | 冰霜减速 | 3.0 | 0 | false | 1 | true | slow | 0.3 | /Game/VFX/Ice_Slow.Ice_Slow |

**③ SkillBuffCfg**：  

| SkillID | Seq | BuffID | OverrideDuration | 说明 |
|---------|-----|--------|------------------|------|
| 1000040 | 1 | 100010 | 2.0 | 减速持续 2 秒（覆盖默认 3.0 秒） |

> 注：当前系统 `TargetType=2(敌人)`，护盾给的是**被命中的敌人**而非自己。给自身加护盾需要 `TargetType=1(自己)` 的独立技能，或等后续扩展。

---

### 案例 3：纯 Buff 技能（无伤害）

**需求**：制作一个"战吼"技能，对自身释放，无伤害，给自己加攻击力+30% 的 Buff 持续 10 秒，CD 12 秒。

**① BuffCfg**：

| BuffID | Name | Duration | TickInterval | Stackable | MaxStack | RefreshOnAdd | EffectType | PhysAtk |
|--------|------|----------|--------------|-----------|----------|--------------|------------|---------|
| 100020 | 攻击强化 | 10.0 | 0 | false | 1 | true | attr_mod | 0.3 |

**② UnitSkillCfg**：

| SkillID | Name | TargetType | SeekType | SeekType | CastRange | AoeRadius | HitCount | PreDelay | PostDelay | Cooldown | DamageRate | AnimKey |
|---------|------|------------|----------|----------|-----------|-----------|----------|----------|-----------|----------|------------|---------|
| 1000050 | 战吼 | 1 | 2 | | 0 | 0 | 1 | 0.3 | 0.2 | 12.0 | 0 | cheer |

- `TargetType=1` → 目标是自身
- `SeekType=2` → 无索敌，CD好直接放
- `DamageRate=0` → 不造成伤害

**③ SkillBuffCfg**：

| SkillID | Seq | BuffID | 其余Override |
|---------|-----|--------|--------------|
| 1000050 | 1 | 100020 | 留空（全部用BuffCfg默认值） |

---

### 案例 4：多段 DOT 技能

**需求**：制作一个"毒液喷射"，3 段伤害，间隔 0.3 秒，每段 1.0 倍攻击力，附带的 DOT 每次 Tick 伤害覆盖为 80。

**① BuffCfg**（如没有 DOT Buff）：

| BuffID | Name | Duration | TickInterval | Stackable | MaxStack | RefreshOnAdd | EffectType | DamagePerTick |
|--------|------|----------|--------------|-----------|----------|--------------|------------|---------------|
| 100030 | 猛毒 | 4.0 | 1.0 | true | 5 | true | dot | 100 |

**② UnitSkillCfg**：

| SkillID | Name | TargetType | SeekType | AoeRadius | HitCount | HitInterval | PreDelay | PostDelay | Cooldown | DamageRate |
|---------|------|------------|----------|-----------|----------|-------------|----------|-----------|----------|------------|
| 1000060 | 毒液喷射 | 2 | 1 | 0 | 3 | 0.3 | 0.4 | 0.3 | 6.0 | 1.0 |

**③ SkillBuffCfg**：

| SkillID | Seq | BuffID | OverrideDamagePerTick |
|---------|-----|--------|----------------------|
| 1000060 | 1 | 100030 | 80 |

---

## 7. ID 编制规范

### BuffID（6 位）

```
格式: 1 0 X X X X
       │ │ └─┬──┘
       │ │    └─ 流水号 (0000~9999)
       │ └─ 0 = Buff类别
       └─ 1 = 战斗系统预留
```

| 范围 | 用途 |
|------|------|
| 100001~100999 | 常规Buff（dot/hot/stun/slow/speed_up） |
| 101001~101999 | 属性Buff（attr_mod） |
| 102001~102999 | 护盾Buff（shield） |
| 103001~109999 | 扩展预留 |

### SkillID（7 位）

```
格式: 1 0 X X X X X
       │ │ └──┬────┘
       │ │    └─ 流水号 (00000~99999)
       │ └─ 0 = 角色技能类别
       └─ 1 = 战斗系统预留
```

| 范围 | 用途 |
|------|------|
| 1000010~1009999 | 怪物技能 |
| 1010000~1019999 | 建筑技能 |
| 1020000~1029999 | 领主/英雄技能 |
| 1030000~1099999 | 扩展预留 |

---

## 8. 常见问题（FAQ）

### Q1：我配了一个技能但游戏里没有生效？

检查清单：
1. Excel 填完后是否**重新跑了导表工具**？  
   配置 → `.bin` → 游戏需要完整的导表流程，不能直接改 Excel 就生效。
2. SkillID 是否和其他技能重复？主键必须唯一。
3. SkillBuffCfg 中的 SkillID 是否与 UnitSkillCfg.SkillID 一致？
4. SkillBuffCfg 中的 BuffID 是否已在 BuffCfg 中定义？
5. 该技能是否已关联到具体单位？  
   在 `MonsterAttrCfg` 或 `BattleBuildingCfg` 的 `SkillID1`/`SkillID2` 字段中填写技能 ID 才能让单位使用。

### Q2：一个技能可以挂几个 Buff？

没有上限。在 SkillBuffCfg 中为同一 SkillID 写多行即可，**Seq 从 1 递增**。行顺序 = 挂载顺序。

### Q3：Buff 的 Duration 填 0 是什么意思？

表示**永久 Buff**，不会自动过期，只能由程序逻辑或重新进入战斗时清除。  
一般用于被动技能或装备附带的常驻 Buff。

### Q4：TickInterval 填 0 是什么意思？

表示**不周期性 Tick**。Buff 只在添加和移除时各触发一次效果。  
适用于护盾（添加时加上盾值，移除时扣掉）、眩晕（添加时锁定，移除时解锁）、属性修改等即时生效的类型。

### Q5：我想让技能命中时附加的 Buff 持续时间不如 BuffCfg 默认的那么长，怎么办？

在 SkillBuffCfg 中填写 `OverrideDuration`，值 > 0 即可覆盖默认持续时间。  
例如 BuffCfg 中的减速默认 3.0 秒，而某个技能只需要减速 1.5 秒 → 在 SkillBuffCfg 填 `OverrideDuration = 1.5`。

### Q6：DamageRate 填 0 会怎么样？

不会造成伤害（伤害计算为 0），但**仍然会触发 Buff 附加**。  
适用于纯 Buff 技能（增益/治疗/控制类）。

### Q7：AoeRadius 为 0 就是单体技能吗？

是的。AoeRadius=0 → 单体技能，只对 `instance.target` 一个目标造成效果。

### Q8：CastRange 填 0 是什么意思？

表示不使用配表写死的距离值，而是读取**单位自身的攻击范围（atkRange）**。  
大多数近战/远程单位直接填 0 即可，由单位属性决定索敌范围。

### Q9：如何让技能没有施法特效、投射物、击中特效？

对应的 CastVFX / ProjectileVFX / HitVFX 列**留空或填空字符串**即可。

### Q10：导表工具找不到我填的 Excel 怎么办？

确认：
1. Excel 文件放在 `DesignConfig/Table/excel/` 目录下
2. 文件名与 `config.xml` 中的 `DataSource` 文件名**完全一致**（含 `.xlsx` 扩展名）
3. Excel 中的 Sheet 名称与 DataSource 中指定的表名一致

### Q11：技能表里为什么没有"技能持续时间"这个字段？只有前摇后摇？

技能采用**阶段驱动**设计，而非单一时长驱动。技能执行分为三个阶段：**前摇**（PreDelay）→ **命中**（HitCount×HitInterval）→ **后摇**（PostDelay），每个阶段由独立字段控制。

这样设计是因为：
- 阶段边界必须明确，状态机才能正确流转（何时开始命中？何时开始后摇？何时结束？）
- 多段伤害（HitCount>1）的命中间隔需要独立控制，一个总时长无法推导
- CD 是从后摇结束时开始计算的，不是从技能总时长的某一刻
- 策划可以单独调整某个阶段（如只改前摇让技能出手更快）而不影响其他

总时长公式：`PreDelay + (HitCount - 1) × HitInterval + PostDelay`，代码会自动计算，无需手算。

详见 [为什么没有「总持续时间」字段？](#为什么没有总持续时间字段)。

### Q12：我想给 Buff 加粒子特效，该填哪些字段？

**简单场景**（只需一个持续光环）：只填 `AttachVFX`（特效路径），其余 VFX 字段留空。

**完整三阶段**（护盾类 Buff 推荐）：
- `AddVFX` → Buff 添加时的激活特效（一次性），配 `AddVFXDuration` 控制时长
- `AttachVFX` → Buff 持续期间循环挂载的光环特效
- `RemoveVFX` → Buff 移除时的消散特效（一次性），配 `RemoveVFXDuration` 控制时长

所有特效统一使用 `AttachSocket` 作为挂点（留空=身体中心 `FX_BodySocket`）。  若希望持续特效延迟出现，可填 `AttachVFXDelay`（秒）。

> ⚠️ VFX 路径必须对应 Content Browser 中实际存在的 Niagara System 资产（`.uasset`），格式为 `/Game/VFX/子目录/资产名.资产名`。路径不存在会导致运行时报 Warning 但不影响游戏逻辑。

---

## 9. 附录：枚举速查表

### TargetType（目标类型）

| 填值 | 含义 |
|------|------|
| `1` | 自己（Self） |
| `2` | 敌人（Enemy） |

### SeekType（索敌类型）

| 填值 | 含义 |
|------|------|
| `1` | 需索敌（SeekEnemy） |
| `2` | 无索敌（NoSeek） |

### AoeShape（AOE形状）

| 填值 | 含义 |
|------|------|
| `1` | 圆形（Circle） |
| `2` | 扇形（Sector） |

### EffectType（Buff效果类型）

| 填值 | 含义 | 生效参数字段 | 分类 |
|------|------|-------------|------|
| `dot` | 持续伤害 | DamagePerTick | 减益 |
| `hot` | 持续治疗 | HealPerTick | 增益 |
| `attr_mod` | 属性修改 | PhysAtk / PhysDef | 可增可减 |
| `shield` | 护盾 | ShieldHp | 增益 |
| `stun` | 眩晕 | 无 | 减益 |
| `slow` | 减速 | MoveSpeedRate | 减益 |
| `speed_up` | 加速 | MoveSpeedRate | 增益 |

### Socket挂点速查

Buff 的 `AttachSocket` 字段指定特效挂载在角色骨骼网格体的哪个 Socket 上。项目当前可用的挂点如下：

| Socket名称 | 位置说明 | 适用场景 |
|-----------|----------|---------|
| `FX_BodySocket` | 身体中心（**默认值**） | Buff光环、护盾、灼烧等全身效果 |
| `socket_back` | 背部 | 翅膀、背包、背部光环 |
| `FX_Gun_RSocket` | 右手枪口 | 武器特效（领主） |
| `FX_Gun_LSocket` | 左手枪口 | 武器特效（领主） |
| `socket_hand_r` | 右手 | 单手武器挂点 |
| `socket_hand_l` | 左手 | 双手武器挂点 |
| `socket_hand_r_2h` | 右手（双手武器） | 斧头、长矛等双手武器 |

> 💡 **Buff特效推荐**：绝大多数 Buff（护盾、灼烧、减速光环等）使用默认的 `FX_BodySocket` 即可，填 `AttachSocket` 留空即自动使用该挂点。

---

> 📝 **文档维护**：如有新增字段、修改枚举定义或发现文档与实现不一致，请联系战斗系统负责人更新本文档。

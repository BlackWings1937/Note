# 战斗测试 GM 命令使用指南

## 目录
1. [创建测试战场（推荐流程）](#1-创建测试战场)
2. [召唤测试单位（木桩/英雄/小兵）](#2-召唤测试单位)
3. [锁定技能槽位](#3-锁定技能槽位)
4. [控制自动施法](#4-控制自动施法)
5. [战场管理辅助命令](#5-战场管理辅助命令)
6. [完整测试流程示例](#6-完整测试流程示例)
7. [命令速查表](#7-命令速查表)

---

## 1. 创建测试战场

### 1.1 空战场模式（推荐）

空战场模式只会生成领主和战斗建筑，**不自动生成小兵/敌人**，方便策划手动搭建测试阵容。

```
empty_battle [levelId]
```

| 参数 | 类型 | 说明 | 默认值 |
|------|------|------|--------|
| levelId | number | 关卡ID，对应 BattleLevelConfig 配置 | 1 |

**示例：**

```
empty_battle          // 使用默认关卡ID=1 创建空战场
empty_battle 2        // 使用关卡ID=2 创建空战场
```

### 1.2 普通战斗模式

完整启动战斗，按关卡配置自动生成所有敌人波次和友方单位。

```
start_battle [levelId]
```

| 参数 | 类型 | 说明 | 默认值 |
|------|------|------|--------|
| levelId | number | 关卡ID | 1 |

---

## 2. 召唤测试单位

### 2.1 命令格式

```
spawn_battle_unit <camp> <unitId> [count] [level] [distance] [customHp] [dummy]
```

### 2.2 参数说明

| 参数 | 类型 | 说明 | 默认值 |
|------|------|------|--------|
| camp | string | 阵营：`enemy`(敌兵) / `ally`(友军) / `hero`(英雄) | 必填 |
| unitId | number | 单位配置ID，根据阵营类型对应不同的配置表 | 必填 |
| count | number | 召唤数量 | 1 |
| level | number | 等级/星级 | 1 |
| distance | number | 与领主的距离 | 600 |
| customHp | number | 自定义血量（不填则使用配表默认值） | 配表默认 |
| dummy | number | 是否木桩模式：`1`=木桩(不攻击不移动) / `0`=正常单位 | 0 |

### 2.3 创建木桩（不攻击不移动的目标）

木桩模式非常适合测试**伤害数值和技能效果**，因为它不会还手也不会移动。

**示例：**

```
// 创建1个敌方木桩，配置ID=10001，血量10000
spawn_battle_unit enemy 10001 1 1 600 10000 1

// 创建3个敌方木桩，配置ID=10001，血量50000
spawn_battle_unit enemy 10001 3 1 600 50000 1

// 创建1个敌方木桩，血量999999（几乎打不死）
spawn_battle_unit enemy 10001 1 1 600 999999 1
```

### 2.4 创建英雄

```
// 创建1个友方英雄，配置ID=20001
spawn_battle_unit hero 20001

// 创建2个友方英雄，配置ID=20001，等级=5
spawn_battle_unit hero 20001 2 5
```

> **注意：** 英雄阵营为 `hero`，配置ID对应 HeroCfg 表。

### 2.5 创建敌兵/小怪

```
// 创建1个敌方小兵，配置ID=10001
spawn_battle_unit enemy 10001

// 创建5个敌方小兵，配置ID=10001，距离800
spawn_battle_unit enemy 10001 5 1 800

// 创建1个敌方小兵，自定义血量500
spawn_battle_unit enemy 10001 1 1 600 500
```

> **注意：** 敌兵配置ID对应 MonsterCfg 表。

### 2.6 创建友军

```
// 创建1个友军单位，配置ID=30001
spawn_battle_unit ally 30001
```

> **注意：** 友军配置ID对应 BuildingLaborerCfg 表。

---

## 3. 锁定技能槽位

锁定后指定阵营的单位**只会循环使用被锁定的技能槽位**，不会轮换释放其他槽位的技能。非常适合测试某个特定技能的表现。

### 3.1 命令格式

```
skill_lock <camp> <slot>
```

### 3.2 参数说明

| 参数 | 类型 | 说明 |
|------|------|------|
| camp | string | 阵营：`friendly`(友方) / `enemy`(敌方) / `all`(全部) |
| slot | string | 槽位：`1` / `2` / `3`（锁定到对应槽位） / `none`（解除限制） |

### 3.3 示例

```
// 锁定友方阵营只使用槽位1技能
skill_lock friendly 1

// 锁定敌方阵营只使用槽位2技能
skill_lock enemy 2

// 锁定全部阵营都只使用槽位3技能
skill_lock all 3

// 解除友方阵营的技能锁定（恢复正常轮换）
skill_lock friendly none

// 解除全部阵营的技能锁定
skill_lock all none
```

> **提示：** 配合 `skill_auto` 命令可以更精细地控制测试环境。比如先关闭敌方自动施法，再锁定友方只使用某个技能。

---

## 4. 控制自动施法

### 4.1 命令格式

```
skill_auto <camp> <action>
```

### 4.2 参数说明

| 参数 | 类型 | 说明 |
|------|------|------|
| camp | string | 阵营：`friendly`(友方) / `enemy`(敌方) / `all`(全部) |
| action | string | `on`(开启自动施法) / `off`(关闭自动施法，只普攻) |

### 4.3 示例

```
// 关闭敌人自动施法（敌人只会普攻）
skill_auto enemy off

// 开启友方自动施法
skill_auto friendly on

// 关闭全部阵营自动施法
skill_auto all off
```

> **典型组合用法：** 先 `skill_lock friendly 2` 锁定友方只放2号技能，再 `skill_auto enemy off` 让敌人不要干扰，然后就可以专注观察2号技能的效果。

---

## 5. 战场管理辅助命令

### 5.1 查看战斗状态

```
battle_status
```

返回当前战斗状态、领主血量、敌我双方存活单位数量。

### 5.2 清空战场单位（保留领主）

```
clear_battle_units
```

清除当前战场上所有生成的战斗单位（小兵、英雄等），**保留领主和战斗建筑**。通常用于快速重置测试阵容。

> **典型用法：** 在 `empty_battle` 模式下召唤过几轮单位后，用此命令清空，再重新召唤。

### 5.3 停止战斗

```
stop_battle
```

完全退出战斗模式，销毁所有战斗单位，恢复经营场景和镜头。

---

## 6. 完整测试流程示例

### 场景A：测试英雄1号技能伤害

```
// 第1步：创建空战场
empty_battle

// 第2步：创建英雄和木桩
spawn_battle_unit hero 20001 1 5          // 创建1个5级英雄
spawn_battle_unit enemy 10001 1 1 600 100000 1  // 创建木桩，血量10万

// 第3步：锁定友方只使用1号技能
skill_lock friendly 1

// 第4步（可选）：关闭敌人自动施法
skill_auto enemy off

// 开始观察1号技能伤害数值...

// 测试完毕：切换测试2号技能
skill_lock friendly 2

// 继续观察...

// 测试完毕：停止战斗
stop_battle
```

### 场景B：对比不同等级英雄技能效果

```
empty_battle

// 创建3个木桩
spawn_battle_unit enemy 10001 3 1 600 50000 1

// 创建1级英雄，测试完再换5级对比
spawn_battle_unit hero 20001 1 1
skill_lock friendly 1
// 观察1级英雄的1号技能效果...

// 清空，换5级英雄
clear_battle_units
spawn_battle_unit hero 20001 1 5
// 观察5级英雄的1号技能效果...

stop_battle
```

### 场景C：多单位混战测试

```
empty_battle

// 创建英雄
spawn_battle_unit hero 20001 1 5

// 创建友军
spawn_battle_unit ally 30001 3 1 800

// 创建敌方单位（正常AI，非木桩）
spawn_battle_unit enemy 10001 5 3 800 0 0
spawn_battle_unit enemy 10002 3 2 900 0 0

// 查看战场状态
battle_status

// 锁定技能只测特定技能效果
skill_lock friendly 3
skill_auto enemy off

stop_battle
```

---

## 7. 命令速查表

| 命令 | 功能 | 参数 | 示例 |
|------|------|------|------|
| `empty_battle` | 创建空战场（无自动生成单位） | `[levelId]` | `empty_battle` |
| `start_battle` | 启动完整战斗 | `[levelId]` | `start_battle 1` |
| `stop_battle` | 停止战斗 | 无 | `stop_battle` |
| `battle_status` | 查看战斗状态 | 无 | `battle_status` |
| `clear_battle_units` | 清空战场单位（保留领主） | 无 | `clear_battle_units` |
| `spawn_battle_unit` | 召唤测试单位 | `camp unitId [count] [level] [distance] [customHp] [dummy]` | `spawn_battle_unit enemy 10001 1 1 600 10000 1` |
| `skill_lock` | 锁定/解锁技能槽位 | `camp slot` | `skill_lock friendly 1` |
| `skill_auto` | 开/关自动施法 | `camp on/off` | `skill_auto enemy off` |
| `add_buff` | 给领主添加Buff | `buffId` | `add_buff 100001` |
| `remove_buff` | 移除领主身上的Buff | `buffId` | `remove_buff 100001` |
| `clear_buffs` | 清除领主所有Buff | 无 | `clear_buffs` |
| `list_buffs` | 查看领主当前Buff | 无 | `list_buffs` |

### 参数速记

| 参数 | 可选值 | 说明 |
|------|------|------|
| camp | `enemy` / `ally` / `hero` | 用于 `spawn_battle_unit` |
| camp | `friendly` / `enemy` / `all` | 用于 `skill_lock` / `skill_auto` |
| slot | `1` / `2` / `3` / `none` | 技能槽位，`none` 为解除限制 |
| dummy | `0` / `1` | `1`=木桩模式（不攻击不移动） |
| on/off | `on` / `off` | 开关自动施法 |

# 通用寻路组件 (NavMoveComponent) 使用指南

> **组件路径**: `Content/Script/Heros/Components/BP_NavMoveComponent.lua`
>
> **蓝图路径**: `Content/Blueprint/Heros/Components/BP_NavMoveComponent`
>
> **功能概述**: 封装了路径计算、路径点插值、路径可视化（路径圆球 + 终点标识）、行程进度检测、按进度销毁路径点、到达终点自动清理等完整寻路流程。任何需要"点击地面寻路移动"能力的角色，只需挂载此组件即可。

---

## 目录

1. [快速接入（3 步完成）](#1-快速接入3-步完成)
2. [蓝图侧配置详解](#2-蓝图侧配置详解)
3. [Lua 侧调用方式](#3-lua-侧调用方式)
4. [事件监听](#4-事件监听)
5. [路径可视化资产配置](#5-路径可视化资产配置)
6. [架构与工作流程](#6-架构与工作流程)
7. [可配置参数一览](#7-可配置参数一览)
8. [常见问题 FAQ](#8-常见问题-faq)
9. [调试日志说明](#9-调试日志说明)

---

## 1. 快速接入（3 步完成）

### Step 1：蓝图中添加组件

1. 打开你的角色蓝图（如 `BP_Hero`）
2. 点击 **Add Component** → 搜索 `BP_NavMoveComponent` → 添加
3. 将其命名为 `NavMoveComponent`（Lua 侧通过此名称访问）

### Step 2：确保角色有 AIController

寻路移动依赖 `AAIController`，请确认你的角色蓝图：

- **Pawn** → **AI Controller Class** 设置为 `AIController` 或你自定义的 AI Controller 子类
- **Auto Possess AI** 设置为 `Placed in World and Spawned`

### Step 3：Lua 中调用移动接口

在你的角色 Lua 脚本中，一行代码即可发起寻路：

```lua
-- 获取组件（属性名需与蓝图中组件名一致）
local navComp = self.NavMoveComponent

-- 发起寻路移动
navComp:RequestMoveTo(ClickLocation)  -- ClickLocation: FVector 世界坐标
```

**完整示例**（参考 `BP_Hero.lua`）：

```lua
--- 命令英雄移动到目标位置（委托给 NavMoveComponent 组件）
---@param TargetLocation FVector 目标世界坐标（鼠标点击的地面坐标）
function BP_Hero:CommandMoveTo(TargetLocation)
    local navComp = self.NavMoveComponent
    if navComp then
        navComp:RequestMoveTo(TargetLocation)
    else
        _GDC.Logger.Log("BP_Hero", "CommandMoveTo", "❌ NavMoveComponent 未找到")
    end
end
```

---

## 2. 蓝图侧配置详解

在蓝图 `BP_NavMoveComponent` 中添加以下变量，并勾选 **Instance Editable**（可在实例上调整）：

| 变量名 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `PathPointSpacing` | Float | `150.0` | 路径点之间的插值间距（cm），值越小路径点越密 |
| `ArrivalRadius` | Float | `100.0` | 到达终点判定半径（cm），角色进入此范围即视为到达 |
| `CheckInterval` | Float | `0.1` | 进度检测定时器间隔（秒），值越小检测越频繁 |
| `KeyMatchTolerance` | Float | `50.0` | 关键点匹配容差（cm），用于将 AI 即时目标匹配到路径关键点 |
| `PathDotBPClass` | Class Reference (Actor) | — | 路径圆球蓝图，指向 `BP_PathDot` |
| `DestMarkerBPClass` | Class Reference (Actor) | — | 终点标识蓝图，指向 `BP_DestinationMarker` |

> **注意**：如果蓝图变量未设置或值为 0，组件会自动使用 Lua 侧的默认值（fallback），所以不配置也能正常运行。

---

## 3. Lua 侧调用方式

### 3.1 公开接口

组件对外仅暴露 **2 个核心接口**：

```lua
-- 请求移动到目标位置（主入口）
-- 如果当前正在移动，会自动取消旧路径再开始新的
navComp:RequestMoveTo(ClickLocation)  -- FVector

-- 取消当前移动
navComp:CancelMoveTo()
```

### 3.2 只读状态

```lua
navComp.bIsMoving       -- boolean: 是否正在移动中
navComp.TargetPoint     -- FVector|nil: 当前移动的目标点
navComp.TotalPathDist   -- number: 总路径距离 (cm)
```

### 3.3 调用链路示例

以鼠标右键点击地面触发移动为例，完整调用链路：

```
BP_PC:MouseRightClick()
  → 射线检测获取 ClickLocation
  → BP_PC:TryCreateOrMoveHero(ClickLocation)
    → BP_Hero:CommandMoveTo(ClickLocation)
      → NavMoveComponent:RequestMoveTo(ClickLocation)
        → C++ UGDCNavMeshLibrary::FindNavPathToClick()  -- 路径计算
        → BuildKeyPathData()                            -- 关键点预计算
        → InterpolatePath()                             -- 路径插值
        → SpawnPathIndicators()                         -- 生成可视化
        → StartAIMoveTo()                               -- 驱动 AI 移动
        → StartCheckTimer()                             -- 启动进度检测
```

---

## 4. 事件监听

组件在关键节点会通过 `_GDC.EventManager` 派发事件，其他系统可以监听：

### HERO_NAV_FAILED — 寻路失败

```lua
_GDC.EventManager:RegisterEvent(
    _GDC.EventEnum.HERO_NAV_FAILED,
    function(hero, clickLocation)
        -- hero: AActor 发起移动的角色
        -- clickLocation: FVector 点击的世界坐标
        print("寻路失败！")
    end
)
```

**触发时机**：路径计算失败（目标点不可达、NavMesh 未覆盖等）

### HERO_NAV_ARRIVED — 到达终点

```lua
_GDC.EventManager:RegisterEvent(
    _GDC.EventEnum.HERO_NAV_ARRIVED,
    function(hero, targetLocation)
        -- hero: AActor 到达的角色
        -- targetLocation: FVector 终点坐标
        print("已到达终点！")
    end
)
```

**触发时机**：角色进入终点 `ArrivalRadius` 范围内，或行程进度 ≥ 98%

---

## 5. 路径可视化资产配置

组件会自动生成两种可视化 Actor：

| Actor | 蓝图路径 | 作用 |
|-------|----------|------|
| `BP_PathDot` | `Content/Blueprint/Heros/Effect/NavEffects/BP_PathDot` | 路径上的小圆球，跟随角色移动逐个消失 |
| `BP_DestinationMarker` | `Content/Blueprint/Heros/Effect/NavEffects/BP_DestinationMarker` | 终点标识，到达后自动消失 |

### 蓝图配置要求

为确保 Spawn 稳定，两个蓝图需要以下设置：

1. **Class Defaults → Spawn Collision Handling Method** → 设为 **`Always Spawn, Ignore Collisions`**
2. **Root Component / Mesh Component → Collision → Collision Presets** → 设为 **`NoCollision`**
3. **Root Component → Rotation** → 确认 Pitch/Yaw/Roll 均为 **0**（避免万向锁导致 Transform 异常）

### 自定义外观

- 打开 `BP_PathDot` 蓝图，找到 Static Mesh Component → **Materials → Element 0** → 赋值自定义材质
- 同理配置 `BP_DestinationMarker`

---

## 6. 架构与工作流程

### 6.1 整体架构

```
┌─────────────────────────────────────────────────────────┐
│                     BP_PC (PlayerController)             │
│  MouseRightClick → 射线检测 → TryCreateOrMoveHero       │
└──────────────────────────┬──────────────────────────────┘
                           │ CommandMoveTo(ClickLocation)
                           ▼
┌─────────────────────────────────────────────────────────┐
│                     BP_Hero (Pawn)                        │
│  角色自身属性和行为，寻路能力委托给组件                     │
└──────────────────────────┬──────────────────────────────┘
                           │ RequestMoveTo(ClickLocation)
                           ▼
┌─────────────────────────────────────────────────────────┐
│               BP_NavMoveComponent (组件)                  │
│                                                           │
│  ┌─────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐  │
│  │路径计算  │→ │关键点预算│→ │路径插值  │→ │生成可视化│  │
│  │(C++ Lib)│  │BuildKey  │  │Interpolate│ │SpawnPath │  │
│  └─────────┘  └──────────┘  └──────────┘  └──────────┘  │
│       │                                                   │
│       ▼                                                   │
│  ┌──────────┐  ┌──────────────────────────────────────┐  │
│  │AI 移动   │  │定时器进度检测                         │  │
│  │MoveToLoc │  │匹配关键点 → 计算进度 → 销毁路径点    │  │
│  └──────────┘  │→ 到达判定 → 派发事件 → 清理          │  │
│                └──────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│           UGDCNavMeshLibrary (C++ 静态库)                 │
│  FindNavPathToClick() — 投影目标点 + 获取完整路径        │
│  ProjectPointToNavMesh() — 单点投影到 NavMesh            │
│  FindNavMeshPath() — 获取路径点数组                      │
└─────────────────────────────────────────────────────────┘
```

### 6.2 进度检测机制

组件使用**定时器 + 关键点匹配**代替 Tick 来检测行程进度：

1. 每 `CheckInterval` 秒触发一次回调
2. 获取 AIController 的**即时移动目标点**（AI 当前正在朝哪个路径点前进）
3. 在关键路径点中匹配，确定角色当前位置在路径上的哪一段
4. 利用预计算的**剩余距离表**快速算出行程进度百分比
5. 销毁进度之前的所有路径圆球 Actor
6. 当到达终点时触发 `OnArrived` 回调

---

## 7. 可配置参数一览

| 参数 | 来源 | 默认值 | 推荐范围 | 影响 |
|------|------|--------|----------|------|
| `PathPointSpacing` | 蓝图变量 | 150 cm | 80~300 | 值越小，路径点越密，视觉越平滑，性能开销越大 |
| `ArrivalRadius` | 蓝图变量 | 100 cm | 50~200 | 到达判定宽松度，值太小可能导致"到不了" |
| `CheckInterval` | 蓝图变量 | 0.1 秒 | 0.05~0.5 | 检测频率，影响路径点消失的及时性 |
| `KeyMatchTolerance` | 蓝图变量 | 50 cm | 20~100 | 关键点匹配精度，过小可能匹配不到 |
| `PathDotBPClass` | 蓝图变量 | BP_PathDot | — | 可替换为自定义路径点蓝图 |
| `DestMarkerBPClass` | 蓝图变量 | BP_DestinationMarker | — | 可替换为自定义终点标识蓝图 |

---

## 8. 常见问题 FAQ

### Q: 如何给新角色添加寻路能力？

**三步即可：**
1. 在角色蓝图中 Add Component → `BP_NavMoveComponent`，命名为 `NavMoveComponent`
2. 确保角色有 AIController（`Auto Possess AI = Placed in World and Spawned`）
3. 在 Lua 中调用 `self.NavMoveComponent:RequestMoveTo(Location)`

### Q: 路径圆球生成失败（控制台出现 "transform is invalid"）？

**检查清单：**
1. `BP_PathDot` 和 `BP_DestinationMarker` 的 **Spawn Collision Handling** 是否设为 `Always Spawn`
2. 两个蓝图的碰撞是否设为 `NoCollision`
3. Root Component 的默认 Rotation 是否为 (0, 0, 0)（Pitch = -90 是常见陷阱）

> 组件已内置兜底机制：先在安全位置（世界原点）Spawn，再 Teleport 到目标位置，大幅降低失败概率。

### Q: 地图中没有 NavMesh，能用吗？

不能。组件依赖 UE 的 NavMesh 系统。请确保：
1. 场景中放置了 **NavMeshBoundsVolume** 并覆盖了行走区域
2. Build → Build Paths 已执行
3. 可以用 **P 键**在编辑器中切换 NavMesh 可视化来确认覆盖范围

### Q: 如何让角色移动时播放动画？

组件不管理动画。请在角色的 **AnimBlueprint** 中根据角色速度（`GetVelocity().Length()`）来切换行走/待机动画，这与组件完全解耦。

### Q: 角色移动到中途卡住不动了？

可能原因：
1. NavMesh 在某处不连通（中间有缝隙或阻挡体）
2. `ArrivalRadius` 设得太小，角色绕圈但达不到判定距离

**排查方法**：按 **P 键**查看 NavMesh 覆盖，观察 Output Log 中 `NavMoveComp` 的日志输出。

### Q: 如何不显示路径点，只做移动？

在蓝图中不设置 `PathDotBPClass` 和 `DestMarkerBPClass` 变量，或将它们设为 `None`，组件会跳过可视化生成，只执行移动逻辑。

---

## 9. 调试日志说明

组件通过 `_GDC.Logger.Log("NavMoveComp", ...)` 输出日志，方便排查问题。

在 Output Log 中搜索 `NavMoveComp` 可以看到完整的运行过程：

| 日志标识 | 含义 |
|----------|------|
| `📐 配置: Spacing=... ` | 组件初始化时读取的配置值 |
| `📍 请求移动到: (x, y, z)` | 收到移动请求 |
| `✅ 寻路成功: N 个原始路径点` | C++ 层路径计算成功 |
| `❌ 寻路失败或路径点不足` | 路径计算失败，检查 NavMesh |
| `🔑 关键路径点: N 个, 总距离: X cm` | 关键点预计算完成 |
| `🔗 插值后密集路径点: N 个` | 路径插值完成 |
| `⚪ 已生成 M/N 个路径圆球` | 可视化生成结果（M=成功数, N=总数） |
| `🔴 已生成终点标识` | 终点标识生成成功 |
| `🚶 AIController 移动到: (x, y, z)` | AI 开始执行移动 |
| `🏁 到达终点!` | 角色到达目标位置 |
| `🛑 取消当前移动` | 移动被主动取消 |

---

## 附录：C++ 导航工具库 API

组件内部调用的 C++ 静态库 `UGDCNavMeshLibrary`，也可在其他地方直接使用：

```lua
-- 一站式接口：投影目标点 + 获取路径
local bSuccess = UE.UGDCNavMeshLibrary.FindNavPathToClick(
    World,              -- UWorld
    StartLocation,      -- FVector 起点
    ClickLocation,      -- FVector 点击坐标
    Pawn,               -- AActor 寻路上下文（通常传 Pawn）
    OutTargetPoint,     -- FVector [out] 投影后的目标点
    OutPathPoints,      -- TArray<FVector> [out] 路径点数组
    QueryExtent         -- FVector 搜索范围，默认 (500, 500, 500)
)

-- 单独投影一个点到 NavMesh
local bSuccess = UE.UGDCNavMeshLibrary.ProjectPointToNavMesh(
    World, Point, OutProjectedPoint, QueryExtent
)

-- 单独获取路径
local bSuccess = UE.UGDCNavMeshLibrary.FindNavMeshPath(
    World, PathStart, PathEnd, Pawn, OutPathPoints
)
```

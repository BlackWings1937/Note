# 8.1 NavMoveComponent 寻路组件

> 一个可复用的点击寻路组件：把 NavMesh 路径计算、路径点插值、可视化、进度检测与到达清理封装成“挂上就能用”的能力，宿主角色只需要一次 `RequestMoveTo`。

## 背景

点击地面让角色走过去，表面上是“调用一次 MoveTo”，实际需要处理一串问题：

- 点击点可能落在 NavMesh 外，需要先投影；
- NavMesh 返回的是稀疏拐点，直接按拐点移动会显得生硬，需要插值成密集路径点；
- 需要显示路径圆球与终点标识，并让圆球随角色前进逐个消失；
- 需要判断行程进度、何时算到达、何时清理；
- 寻路失败、到达终点要通知其他系统。

如果每个角色都自己实现一遍，逻辑会迅速分叉。`BP_NavMoveComponent` 把这些流程收进一个组件，宿主角色只保留“我要去哪”的业务语义。

组件资产：

| 项目 | 路径 |
|---|---|
| Lua | `Content/Script/Heros/Components/BP_NavMoveComponent.lua` |
| 蓝图 | `Content/Blueprint/Heros/Components/BP_NavMoveComponent` |

## 核心原理

### 依赖关系

组件依赖两套引擎能力：

1. **NavMesh**：路径由 `UGDCNavMeshLibrary` 调用 UE 导航系统计算，场景必须有 `NavMeshBoundsVolume` 覆盖行走区域，并已 Build Paths。
2. **AIController**：最终移动由 `AAIController::MoveToLocation` 驱动，因此宿主 Pawn 必须被 AIController 占有。

组件本身不处理动画。行走/待机动画由 AnimBlueprint 根据速度切换，与寻路逻辑解耦。

### 分层结构

```mermaid
flowchart TB
    PC["BP_PC<br/>鼠标右键 + 射线"]
    HERO["BP_Hero<br/>CommandMoveTo"]
    COMP["BP_NavMoveComponent<br/>RequestMoveTo / CancelMoveTo"]
    LIB["UGDCNavMeshLibrary<br/>FindNavPathToClick / ProjectPointToNavMesh / FindNavMeshPath"]
    AI["AAIController<br/>MoveToLocation"]
    VIS["BP_PathDot / BP_DestinationMarker<br/>路径可视化"]

    PC --> HERO --> COMP
    COMP --> LIB
    COMP --> AI
    COMP --> VIS
```

### 一次寻路的完整流程

```mermaid
flowchart TD
    A["RequestMoveTo(ClickLocation)"] --> B{"是否正在移动"}
    B -- "是" --> C["CancelMoveTo 清理旧路径"]
    B -- "否" --> D["FindNavPathToClick<br/>投影目标点 + 取路径点"]
    C --> D
    D --> E{"路径有效且点数足够"}
    E -- "否" --> F["派发 HERO_NAV_FAILED"]
    E -- "是" --> G["BuildKeyPathData<br/>预计算关键点与剩余距离表"]
    G --> H["InterpolatePath<br/>按 PathPointSpacing 插值"]
    H --> I["SpawnPathIndicators<br/>生成路径圆球与终点标识"]
    I --> J["StartAIMoveTo<br/>AIController 移动到首个关键点"]
    J --> K["StartCheckTimer<br/>按 CheckInterval 检测进度"]
    K --> L{"到达判定"}
    L -- "是" --> M["派发 HERO_NAV_ARRIVED<br/>清理路径与标识"]
    L -- "否" --> K
```

### 进度检测：定时器 + 关键点匹配

组件不用 Tick 逐帧计算，而是“定时采样 AI 的即时目标点”：

1. 每 `CheckInterval` 秒触发一次；
2. 读取 AIController 当前正在朝哪个路径点移动；
3. 在关键路径点中按 `KeyMatchTolerance` 匹配，确定角色所在路径段；
4. 用预计算的剩余距离表算出行程百分比；
5. 销毁进度之前的路径圆球；
6. 进入终点 `ArrivalRadius`，或进度 ≥ 98%，触发到达。

这样做的收益是把“进度计算”从每帧降到固定频率，同时用关键点匹配避免逐帧比较全部路径点。

### 关键点与密集点的分工

- **关键点**：NavMesh 返回的拐点，数量少，用于匹配 AI 的移动目标、计算剩余距离。
- **密集点**：按 `PathPointSpacing` 插值后的点，数量多，仅用于生成路径圆球，视觉更平滑。

两者分开后，进度检测的复杂度取决于关键点数量，而不是插值后的点数。

## 用法

### 三步接入

**Step 1：添加组件。** 打开角色蓝图（如 `BP_Hero`），Add Component → `BP_NavMoveComponent`，命名为 `NavMoveComponent`。Lua 侧通过同名属性访问。

**Step 2：配置 AIController。** 在 Pawn 的 Details 中：

- `AI Controller Class` 设为 `AIController` 或自定义子类；
- `Auto Possess AI` 设为 `Placed in World and Spawned`。

**Step 3：调用接口。**

```lua
local navComp = self.NavMoveComponent
if navComp then
    navComp:RequestMoveTo(ClickLocation)
end
```

### 宿主角色封装

```lua
--- 命令英雄移动到目标位置（委托给组件）
---@param TargetLocation FVector 世界坐标
function BP_Hero:CommandMoveTo(TargetLocation)
    local navComp = self.NavMoveComponent
    if navComp then
        navComp:RequestMoveTo(TargetLocation)
    else
        _GDC.Logger.Log("BP_Hero", "CommandMoveTo", "NavMoveComponent 未找到")
    end
end
```

### 鼠标点击链路

```text
BP_PC:MouseRightClick()
  → 射线检测获取 ClickLocation
  → BP_PC:TryCreateOrMoveHero(ClickLocation)
    → BP_Hero:CommandMoveTo(ClickLocation)
      → NavMoveComponent:RequestMoveTo(ClickLocation)
        → UGDCNavMeshLibrary::FindNavPathToClick()
        → BuildKeyPathData()
        → InterpolatePath()
        → SpawnPathIndicators()
        → StartAIMoveTo()
        → StartCheckTimer()
```

### Lua 接口

组件对外只有两个核心接口：

```lua
-- 请求移动；移动中再次调用会先取消旧路径
navComp:RequestMoveTo(ClickLocation)  -- FVector

-- 取消当前移动
navComp:CancelMoveTo()
```

只读状态：

```lua
navComp.bIsMoving       -- boolean：是否移动中
navComp.TargetPoint     -- FVector|nil：当前目标点
navComp.TotalPathDist   -- number：总路径距离（cm）
```

### 事件

组件通过 `_GDC.EventManager` 派发事件：

```lua
-- 寻路失败：目标不可达、NavMesh 未覆盖等
_GDC.EventManager:RegisterEvent(
    _GDC.EventEnum.HERO_NAV_FAILED,
    function(hero, clickLocation)
        -- hero: 发起移动的角色
        -- clickLocation: 点击的世界坐标
    end)

-- 到达终点：进入 ArrivalRadius 或进度 ≥ 98%
_GDC.EventManager:RegisterEvent(
    _GDC.EventEnum.HERO_NAV_ARRIVED,
    function(hero, targetLocation)
        -- hero: 到达的角色
        -- targetLocation: 终点坐标
    end)
```

### 路径可视化资产

| Actor | 蓝图路径 | 作用 |
|---|---|---|
| `BP_PathDot` | `Content/Blueprint/Heros/Effect/NavEffects/BP_PathDot` | 路径上的小圆球，随进度逐个消失 |
| `BP_DestinationMarker` | `Content/Blueprint/Heros/Effect/NavEffects/BP_DestinationMarker` | 终点标识，到达后消失 |

两个蓝图必须满足：

1. Class Defaults → **Spawn Collision Handling Method** = `Always Spawn, Ignore Collisions`；
2. Root / Mesh Component → Collision Presets = `NoCollision`；
3. Root Component 默认 Rotation = `(0, 0, 0)`，避免 Pitch = -90 之类默认值造成 Transform 异常。

外观通过 Static Mesh Component 的 `Materials → Element 0` 替换材质即可。

组件在 Spawn 失败时有一层兜底：先在安全位置（世界原点）Spawn，再 Teleport 到目标位置，降低 “transform is invalid” 的概率。

### 不想显示路径点

不设置 `PathDotBPClass`、`DestMarkerBPClass`，或把它们设为 `None`，组件会跳过可视化生成，只执行移动逻辑。

## 参数

蓝图变量需勾选 **Instance Editable**，以便在实例上覆写。未设置或值为 0 时，组件回退到 Lua 侧默认值。

| 参数 | 默认值 | 推荐范围 | 影响 |
|---|---|---|---|
| `PathPointSpacing` | 150 cm | 80~300 | 越小路径点越密，视觉越平滑，生成与销毁开销越大 |
| `ArrivalRadius` | 100 cm | 50~200 | 到达判定宽松度；过小可能“绕圈到不了” |
| `CheckInterval` | 0.1 s | 0.05~0.5 | 进度检测频率，影响圆球消失的及时性 |
| `KeyMatchTolerance` | 50 cm | 20~100 | 关键点匹配精度；过小可能匹配失败 |
| `PathDotBPClass` | `BP_PathDot` | — | 可替换为自定义路径点 |
| `DestMarkerBPClass` | `BP_DestinationMarker` | — | 可替换为自定义终点标识 |

## C++ 导航工具库

组件内部调用 `UGDCNavMeshLibrary`，也可以在其他 Lua 逻辑中直接使用：

```lua
-- 一站式：投影目标点 + 获取路径
local ok = UE.UGDCNavMeshLibrary.FindNavPathToClick(
    World,             -- UWorld
    StartLocation,     -- 起点
    ClickLocation,     -- 点击坐标
    Pawn,              -- 寻路上下文
    OutTargetPoint,    -- FVector [out] 投影后的目标点
    OutPathPoints,     -- TArray<FVector> [out]
    QueryExtent)       -- FVector 搜索范围，默认 (500, 500, 500)

-- 单点投影到 NavMesh
local ok = UE.UGDCNavMeshLibrary.ProjectPointToNavMesh(
    World, Point, OutProjectedPoint, QueryExtent)

-- 只取路径点
local ok = UE.UGDCNavMeshLibrary.FindNavMeshPath(
    World, PathStart, PathEnd, Pawn, OutPathPoints)
```

几个接口的分工：

- 点击点通常不精确落在 NavMesh 上，先 `ProjectPointToNavMesh` 或使用一站式接口；
- `QueryExtent` 太小会导致目标点投影失败，太大则可能把远处不可达区域纳入搜索；
- `Pawn` 作为寻路上下文，影响 NavMesh 的 Agent 尺寸、区域代价等过滤。

## 踩坑排查

### 路径圆球生成失败

控制台出现 “transform is invalid” 时依次检查：

1. 两个可视化蓝图是否 `Always Spawn, Ignore Collisions`；
2. 碰撞是否 `NoCollision`；
3. Root Component 默认 Rotation 是否为 0；
4. 目标点是否在 NavMesh 上；
5. Spawn 位置是否被其他 Actor 占用。

### 角色中途卡住

可能原因：

- NavMesh 在该处不连通，中间有缝隙或阻挡；
- `ArrivalRadius` 太小，角色绕圈但达不到判定距离；
- 目标点投影到了不可达的 NavMesh 岛。

排查：按 **P** 查看 NavMesh 覆盖，搜索日志中的 `NavMoveComp` 输出，确认路径点数量与总距离是否合理。

### 地图没有 NavMesh

组件无法工作。需要：

1. 放置 `NavMeshBoundsVolume` 覆盖行走区域；
2. 执行 Build → Build Paths；
3. 按 **P** 确认覆盖范围。

### 移动时没有动画

组件不管理动画。在 AnimBlueprint 中根据 `GetVelocity().Length()` 切换行走/待机。

### 新角色接入

1. 蓝图添加 `BP_NavMoveComponent`；
2. 配置 AIController 与 Auto Possess；
3. Lua 调用 `self.NavMoveComponent:RequestMoveTo(Location)`。

## 调试输出

组件日志标签为 `NavMoveComp`，在 Output Log 中搜索可看到完整流程：

| 日志内容 | 含义 |
|---|---|
| `配置: Spacing=...` | 初始化读取的配置 |
| `请求移动到: (x, y, z)` | 收到移动请求 |
| `寻路成功: N 个原始路径点` | C++ 路径计算成功 |
| `寻路失败或路径点不足` | 检查 NavMesh |
| `关键路径点: N 个, 总距离: X cm` | 关键点预计算完成 |
| `插值后密集路径点: N 个` | 插值完成 |
| `已生成 M/N 个路径圆球` | 可视化生成结果 |
| `已生成终点标识` | 终点标识成功 |
| `AIController 移动到: (x, y, z)` | AI 开始移动 |
| `到达终点` | 到达目标 |
| `取消当前移动` | 主动取消 |

## 检查清单

- [ ] 角色蓝图上存在 `NavMoveComponent`，名称与 Lua 访问一致。
- [ ] Pawn 的 AI Controller Class 与 Auto Possess AI 已配置。
- [ ] 场景有 NavMeshBoundsVolume，且已 Build Paths。
- [ ] 可视化蓝图为 `NoCollision`、`Always Spawn`、Rotation 归零。
- [ ] `ArrivalRadius` 与 `KeyMatchTolerance` 符合角色尺寸。
- [ ] 寻路失败与到达事件已接入业务逻辑。
- [ ] 不需要可视化时，两个 Class 引用留空。

## 相关章节

- [8.2 战斗AI行为树与决策](02-战斗AI行为树与决策.md)：NavMove 解决玩家点击移动，行为树解决 AI 自主移动与攻击。
- [8.3 战斗性能热点与对象池优化](03-战斗性能热点与对象池优化.md)：路径圆球与 AI 单位大量生成时的性能考量。
- [6.1 碰撞通道与响应配置](../06-碰撞与物理/01-碰撞通道与响应配置.md)：点击位置的射线检测需要正确的通道配置。
- [9.1 渲染剔除与包围盒](../09-特效与渲染/01-渲染剔除与包围盒.md)：路径点与特效 Actor 的可见性由包围盒参与剔除。

## 来源

- `Projs/GoldenCity/doc/UE.通用寻路指南.md`：第 1~9 节与附录“C++ 导航工具库 API”。
- `Projs/GoldenCity/doc/UE-GM面板开发指南.md`：文件名与内容不符，正文与上一份 NavMoveComponent 指南一致，用于交叉核对。
- `Projs/GoldenCity/doc/寻路组件使用和说明.txt`：同一份指南的文本版本，含“通用寻路组件表现效果”标题；用于核对默认参数、FAQ 与调试日志。

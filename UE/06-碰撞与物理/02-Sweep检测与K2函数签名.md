# 6.2 Sweep 检测与 K2 函数签名

> Sweep 让组件“带着碰撞体形状走过去”，而不是瞬移；本节同时说明 K2_ 蓝图函数在 UnLua 中必须显式传全参数的原因，以及 Relative / World 两套变换接口的坐标空间差异。

## 背景

项目在 `BP_Bio.lua` 中初始化 SkeletalMesh 的 Z 轴旋转时，最初写成：

```lua
self.SkeletalMesh:K2_SetRelativeRotation(UE.FRotator(0, rotZ, 0), false, false)
```

结果第 3 个参数被当成了 `FHitResult` 输出参数，第 4 个参数缺失。运行时表现为调用无效或参数解析异常。修正方式是补一个 `nil` 占位：

```lua
self.SkeletalMesh:K2_SetRelativeRotation(UE.FRotator(0, rotZ, 0), false, nil, false)
```

这个问题同时牵出三块知识：Sweep 是什么、K2_ 版本的函数签名与 C++ 原生版本有何不同、Relative 与 World 函数该选哪一个。

## 核心原理

### Sweep 与直接设置位置

组件移动有两类方式：

| 方式 | 行为 | 是否检测路径碰撞 |
|---|---|---|
| `bSweep = false` | 直接设置到目标变换，路径上的物体被穿透 | 否 |
| `bSweep = true` | 用组件碰撞体沿路径扫掠，遇阻挡停在碰撞点前 | 是 |

Line Trace 是一条无体积的线；Sweep 则是“用自身的碰撞形状扫过去”，因此能考虑物体体积，精度更高。

```mermaid
flowchart TD
    A["SetLocation / SetRotation"] --> B{"bSweep 是否为 true"}
    B -- "否" --> C["直接写入目标变换<br/>不检测碰撞"]
    B -- "是" --> D["以碰撞体形状沿路径扫掠"]
    D --> E{"路径上有 Block 响应物体"}
    E -- "否" --> F["到达目标位置<br/>FHitResult 为空"]
    E -- "是" --> G["停在碰撞点之前<br/>填充 FHitResult"]
    G --> H["读取 Actor / Component / ImpactPoint / ImpactNormal"]
```

Sweep 的判定仍然遵循碰撞通道与响应：目标组件必须对查询通道返回 `Block`，否则会被直接穿过。这解释了为什么“通道配好了但 Sweep 不生效”通常不是 Sweep 本身的问题。

### K2_ 前缀意味着什么

引擎中带 `K2_` 前缀的 `UFUNCTION` 是专门暴露给蓝图和脚本系统的版本，与同名 C++ 原生函数有两点不同：

1. **输出参数用引用**：`FHitResult&`，不是原生版本的 `FHitResult*`。
2. **没有默认参数**：`bSweep`、`SweepHitResult`、`bTeleport` 全部必填。

以 `SceneComponent.h` 的声明为例：

```cpp
// 蓝图 / 脚本版本：4 个参数全部必填
void K2_SetRelativeLocation(FVector NewLocation, bool bSweep,
    FHitResult& SweepHitResult, bool bTeleport);

void K2_SetRelativeRotation(FRotator NewRotation, bool bSweep,
    FHitResult& SweepHitResult, bool bTeleport);

void K2_SetRelativeTransform(const FTransform& NewTransform, bool bSweep,
    FHitResult& SweepHitResult, bool bTeleport);

// C++ 原生版本：有默认值
void SetRelativeLocation(FVector NewLocation, bool bSweep=false,
    FHitResult* OutSweepHitResult=nullptr,
    ETeleportType Teleport=ETeleportType::None);
```

参数含义：

| 参数 | 类型 | 含义 |
|---|---|---|
| `NewLocation` / `NewRotation` / `NewTransform` | `FVector` / `FRotator` / `FTransform` | 目标变换 |
| `bSweep` | `bool` | 是否执行扫掠检测 |
| `SweepHitResult` | `FHitResult&` | 输出碰撞结果，`bSweep=true` 时有效 |
| `bTeleport` | `bool` | 瞬移模式；`true` 时不更新物理速度 |

一个容易忽略的限制：`K2_SetRelativeRotation` 的引擎注释写明旋转 Sweep **currently not supported for rotation**。即使传 `bSweep=true`，旋转也不会真正做扫掠检测。参数仍必须传全，但不要指望旋转 Sweep 有碰撞阻挡效果。

### UnLua 的调用规则

UnLua 绑定的是 K2_ 版本，因此必须遵守：

- **所有参数显式传递**，不能依赖默认值；
- `FHitResult&` 输出参数用 **`nil`** 占位；
- 需要读取结果时，传一个 `UE.FHitResult()` 实例；
- 不要根据 C++ 原生版本的默认参数去推断 K2_ 版本。

```mermaid
flowchart LR
    A["UnLua 调用 K2_ 函数"] --> B["查看引擎头文件中的 K2_ 声明"]
    B --> C["数清完整参数列表"]
    C --> D["逐个显式传参"]
    D --> E["FHitResult& 用 nil 或 FHitResult 实例占位"]
```

错误写法与正确写法的参数对位：

| 位置 | 期望参数 | 错误传入 | 结果 |
|---|---|---|---|
| 1 | `NewRotation` | `FRotator(0, rotZ, 0)` | 正确 |
| 2 | `bSweep` | `false` | 正确 |
| 3 | `SweepHitResult` | `false` | 类型错误 |
| 4 | `bTeleport` | 缺失 | 参数缺失 |

## 用法

### 常用变换函数速查

```lua
-- Location
comp:K2_SetRelativeLocation(UE.FVector(100, 0, 0), false, nil, false)
comp:K2_SetWorldLocation(UE.FVector(0, 0, 100), true, nil, false)

-- Rotation
comp:K2_SetRelativeRotation(UE.FRotator(0, 90, 0), false, nil, false)
comp:K2_SetWorldRotation(UE.FRotator(0, 45, 0), false, nil, false)

-- Transform
comp:K2_SetRelativeTransform(UE.FTransform.Identity, false, nil, false)
comp:K2_SetWorldTransform(UE.FTransform.Identity, false, nil, false)

-- Scale：没有 bSweep 参数
comp:K2_SetRelativeScale3D(UE.FVector(2, 2, 2))
-- comp:K2_SetWorldScale3D(...) 在 UnLua 中不可用（返回 nil）
comp:SetWorldScale3D(UE.FVector(2, 2, 2))  -- 用 C++ 原生版本
```

`K2_SetWorldScale3D` 在 UnLua 中解析不到，这是已知坑。需要设置世界缩放时，改用原生 `SetWorldScale3D`，或通过相对缩放间接实现。

### 需要读取 SweepHitResult 时

```lua
local hit = UE.FHitResult()
self.Mesh:K2_SetRelativeLocation(UE.FVector(100, 0, 0), true, hit, false)

if hit.bBlockingHit then
    _GDC.Logger.Log("Sweep", "Hit",
        "ImpactPoint=" .. tostring(hit.ImpactPoint))
end
```

传 `nil` 表示“不关心结果”；传 `FHitResult` 实例则会回填命中信息。两者都能满足参数数量要求。

### FHitResult 关键字段

| 字段 | 类型 | 含义 |
|---|---|---|
| `bBlockingHit` | `bool` | 是否为阻挡性命中 |
| `bStartPenetrating` | `bool` | 起点已经处于穿透状态 |
| `Time` | `float` | 命中时间比例，0 为起点，1 为终点 |
| `Location` | `FVector` | 命中时移动物体中心的位置 |
| `ImpactPoint` | `FVector` | 碰撞发生的精确世界坐标 |
| `ImpactNormal` | `FVector` | 碰撞表面的法线 |
| `Normal` | `FVector` | 碰撞方向法线 |
| `PhysMaterial` | `FPhysicalMaterialRef` | 命中的物理材质 |
| `Component` | `TWeakObjectPtr` | 命中的组件 |
| `BoneName` | `FName` | 命中的骨骼名（SkeletalMesh 适用） |

`Time` 与 `ImpactPoint` 的差别值得注意：前者是参数空间的比例，适合做插值或判断“是否在起点就卡住”；后者才是可直接用于特效、贴花的世界坐标。

### 更精细的 SweepSingleByChannel

组件自带的 `bSweep` 只能使用组件形状。需要自定义球体、盒体、胶囊体，或指定通道与忽略列表时，直接调用 World 接口：

```cpp
FHitResult Hit;
FVector Start = GetActorLocation();
FVector End = Start + FVector(100, 0, 0);

FCollisionShape Shape;
Shape.SetSphere(50.0f);

bool bHit = GetWorld()->SweepSingleByChannel(
    Hit,
    Start, End,
    FQuat::Identity,      // 不旋转
    ECC_Visibility,       // 查询通道
    Shape);

if (bHit)
{
    UE_LOG(LogTemp, Warning, TEXT("Hit: %s"), *Hit.GetActor()->GetName());
}
```

与植物点击场景对应：把形状设为半径 30 cm 的球，通道换成 `Bio`，即可在不移动组件的前提下做一次“球形射线”。

## Relative 与 World

### 坐标空间差异

`K2_SetRelativeRotation` 与 `K2_SetWorldRotation` 的参数签名完全相同，差别只在语义：

| 对比项 | Relative | World |
|---|---|---|
| 坐标空间 | 父组件 / 父 Actor 的局部空间 | 世界空间 |
| 传入值含义 | 相对父级的偏移 | 最终世界变换 |
| 是否受父级影响 | 是，世界旋转 = 父旋转 ⊕ 相对旋转 | 否，直接得到目标世界值 |
| 内部实现 | 直接存为 `RelativeRotation` | 反算出满足结果的 `RelativeRotation` |

```mermaid
flowchart TD
    subgraph Rel["K2_SetRelativeRotation(R)"]
        R1["R 直接写入 RelativeRotation"]
        R2["最终世界旋转 = 父世界旋转 ⊕ R"]
    end
    subgraph World["K2_SetWorldRotation(W)"]
        W1["传入目标世界旋转 W"]
        W2["反算 RelativeRotation = 父旋转⁻¹ ⊕ W"]
        W3["最终世界旋转 = W"]
    end
    R1 --> R2
    W1 --> W2 --> W3
```

直觉理解：Relative 是“相对身体把头向右转 30 度”，身体朝向变了结果就变；World 是“让头朝正北”，无论身体朝哪，最终结果固定。

### 选择建议

| 场景 | 推荐 |
|---|---|
| 子组件需要跟随父级联动 | Relative |
| 固定本地偏移，如枪口相对角色的角度 | Relative |
| 让组件始终朝向世界中的固定方向 | World |
| LookAt 计算出世界旋转后设置朝向 | World |
| 组件没有父级（根组件或顶层 Actor） | 两者等价 |

获取值时也要成对：

- `K2_SetRelativeRotation` ↔ `GetRelativeRotation()`
- `K2_SetWorldRotation` ↔ `K2_GetComponentRotation()`

`K2_GetComponentRotation()` 返回世界旋转，不是相对值。需要相对值时必须调用 `GetRelativeRotation()`。

### 实际案例

父组件在世界空间 Yaw = 90°：

```lua
-- 最终世界 Yaw = 90 + 45 = 135
comp:K2_SetRelativeRotation(UE.FRotator(0, 45, 0), false, nil, false)

-- 最终世界 Yaw = 45，父级旋转被引擎抵消
comp:K2_SetWorldRotation(UE.FRotator(0, 45, 0), false, nil, false)
```

## 踩坑排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 调用无效或崩溃 | 参数数量不对，缺少 `SweepHitResult` 占位 | 查 K2_ 声明，补 `nil` |
| Sweep 检测不到碰撞 | 目标无碰撞体、通道不匹配、响应为 Ignore | 检查碰撞体与 [6.1 碰撞通道与响应配置](01-碰撞通道与响应配置.md) |
| 旋转 Sweep 无阻挡 | 引擎未实现旋转扫掠 | 旋转场景传 `bSweep=false` |
| 物体仍然穿透 | `bSweep=false`，或响应为 Overlap/Ignore | 确认 `bSweep=true` 且响应为 Block |
| 设置世界缩放无效 | `K2_SetWorldScale3D` 在 UnLua 中不可用 | 改用 `SetWorldScale3D` |
| 子组件旋转结果不符合预期 | 误用 Relative / World | 明确要的是局部偏移还是最终世界朝向 |
| 大量 Sweep 造成卡顿 | 每帧调用次数过多 | 降低频率，或改为一次查询后自行处理 |

### 使用场景判断

适合 Sweep：

- 角色移动、平台/电梯移动，防止穿墙穿地；
- 子弹、投射物等高速物体；
- 门、机关运动时检测路径是否被阻挡。

不需要 Sweep：

- 瞬移、传送；
- UI / HUD；
- 纯旋转（引擎不支持旋转 Sweep）；
- 初始化阶段设置变换，例如 `BP_Bio.lua` 中初始化 SkeletalMesh 旋转；
- 每帧大批量变换操作。

## 检查清单

- [ ] 调用的是 K2_ 版本，参数数量与引擎声明一致。
- [ ] `FHitResult&` 用 `nil` 或 `UE.FHitResult()` 占位。
- [ ] 需要结果时才创建 `FHitResult`，不关心结果时传 `nil`。
- [ ] 旋转场景没有依赖 `bSweep=true` 产生阻挡。
- [ ] Relative / World 的选择与父子层级、目标语义一致。
- [ ] 世界缩放没有调用 UnLua 中不可用的 `K2_SetWorldScale3D`。
- [ ] 高频路径已评估 Sweep 的性能开销。

## 相关章节

- [6.1 碰撞通道与响应配置](01-碰撞通道与响应配置.md)：Sweep 能否命中取决于通道与响应。
- [6.3 SkeletalMesh 碰撞与点击检测](03-SkeletalMesh碰撞与点击检测.md)：Sweep 对骨骼网格为何失效。
- [8.1 NavMoveComponent 寻路组件](../08-寻路、AI与性能优化/01-NavMoveComponent寻路组件.md)：组件级移动与 AI 移动的配合。

## 来源

- `Projs/GoldenCity/doc/Collision/UE_Sweep检测机制与UnLua_K2函数参数签名指南.md`：第一至九节全部内容，包括 Sweep 原理、K2_ 签名对照、UnLua 参数坑点、Relative/World 坐标空间、FHitResult 字段、`SweepSingleByChannel` 与排查清单；附录“BP_Bio.lua 中 SkeletalMesh 旋转参数修复”。

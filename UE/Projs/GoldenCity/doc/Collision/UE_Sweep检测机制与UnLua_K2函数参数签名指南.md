# UE Sweep 检测机制与 UnLua K2_ 函数参数签名指南

> **创建时间**: 2026-06-02  
> **关联文件**: `SceneComponent.h`、`BP_Bio.lua`  
> **标签**: Sweep、碰撞检测、UnLua、K2_函数、参数签名、Relative vs World、坐标空间

---

## 目录

- [一、什么是 Sweep 检测](#一什么是-sweep-检测)
- [二、Sweep 的工作原理](#二sweep-的工作原理)
- [三、K2_ 系列函数中的 Sweep 参数](#三k2_-系列函数中的-sweep-参数)
- [四、UnLua 调用 K2_ 函数的参数签名坑点](#四unlua-调用-k2_-函数的参数签名坑点)
- [五、K2_SetRelativeRotation 与 K2_SetWorldRotation 的坐标空间区别](#五k2_setrelativerotation-与-k2_setworldrotation-的坐标空间区别)
- [六、Sweep 的使用场景判断](#六sweep-的使用场景判断)
- [七、FHitResult 碰撞结果详解](#七fhitresult-碰撞结果详解)
- [八、高级 Sweep：SweepSingleByChannel](#八高级-sweepsweepsinglebychannel)
- [九、常见问题与排查清单](#九常见问题与排查清单)

---

## 一、什么是 Sweep 检测

**Sweep（扫掠检测）** 是 UE 引擎中用于检测物体 **在移动过程中** 是否与其他物体发生碰撞的技术。

### 核心目的

> **防止物体在移动/旋转时穿透其他物体**（如穿墙、穿地板、穿透其他角色）。

### 与直接设置位置的区别

| 方式 | 行为 | 是否检测碰撞 |
|:---:|---|:---:|
| **直接设置** (`bSweep=false`) | 瞬间传送到目标位置，无视路径上的任何障碍物 | ❌ |
| **Sweep 移动** (`bSweep=true`) | 沿移动路径逐步检测碰撞，遇到阻挡物时停止 | ✅ |

### 类比理解

可以把 Sweep 理解为一条"物理探测射线"，但与单纯的 Line Trace 不同：

- **Line Trace**：一条无体积的线检测碰撞
- **Sweep**：用物体自身的碰撞体形状，沿着移动路径"扫过去"检测碰撞，检测精度更高

---

## 二、Sweep 的工作原理

当物体从 A 点移动到 B 点时，Sweep 会沿着整条移动路径检测所有可能的碰撞：

```
A ──────────╳───── B
起点        碰撞点     目标点（未到达）
```

- ✅ 检测到碰撞 → 物体停在碰撞点之前，不会穿透
- ❌ 未检测到碰撞 → 物体正常到达目标位置

### 流程图

```mermaid
flowchart TD
    A[调用 SetLocation/SetRotation] --> B{bSweep 是否为 true?}
    B -- 否 --> C[直接设置到目标位置<br/>不做任何碰撞检测]
    B -- 是 --> D[用碰撞体形状沿路径扫掠]
    D --> E{路径上是否有阻挡物?}
    E -- 否 --> F[到达目标位置<br/>FHitResult 为空]
    E -- 是 --> G[停在碰撞点之前<br/>填充 FHitResult]
    G --> H[可从 FHitResult 获取<br/>碰撞Actor/碰撞点/法线等信息]
```

---

## 三、K2_ 系列函数中的 Sweep 参数

### 背景知识：K2_ 前缀

在 UE 引擎源码中，带 `K2_` 前缀的函数是 **专门暴露给蓝图（Blueprint）和脚本系统调用** 的版本。它们与 C++ 原生版本的主要区别在于：

1. **参数签名不同**：K2_ 版本的 `FHitResult` 是引用参数（`FHitResult&`），而非指针（`FHitResult*`）
2. **默认值不同**：K2_ 版本 **没有默认参数值**，所有参数都是必填的

### SceneComponent 中 K2_ 系列变换函数签名对照

以下是 `SceneComponent.h` 中的核心声明（来源于引擎源码）：

#### K2_SetRelativeLocation

```cpp
// K2_ 蓝图版本 —— 4 个参数，全部必填
void K2_SetRelativeLocation(FVector NewLocation, bool bSweep, FHitResult& SweepHitResult, bool bTeleport);

// C++ 原生版本 —— 有默认值
void SetRelativeLocation(FVector NewLocation, bool bSweep=false, FHitResult* OutSweepHitResult=nullptr, ETeleportType Teleport = ETeleportType::None);
```

#### K2_SetRelativeRotation

```cpp
// K2_ 蓝图版本 —— 4 个参数，全部必填
void K2_SetRelativeRotation(FRotator NewRotation, bool bSweep, FHitResult& SweepHitResult, bool bTeleport);

// C++ 原生版本 —— 有默认值
void SetRelativeRotation(FRotator NewRotation, bool bSweep=false, FHitResult* OutSweepHitResult=nullptr, ETeleportType Teleport = ETeleportType::None);
```

#### K2_SetRelativeTransform

```cpp
// K2_ 蓝图版本 —— 4 个参数，全部必填
void K2_SetRelativeTransform(const FTransform& NewTransform, bool bSweep, FHitResult& SweepHitResult, bool bTeleport);

// C++ 原生版本 —— 有默认值
void SetRelativeTransform(const FTransform& NewTransform, bool bSweep=false, FHitResult* OutSweepHitResult=nullptr, ETeleportType Teleport = ETeleportType::None);
```

### 参数含义速查表

| 参数 | 类型 | 含义 |
|---|---|---|
| `NewRotation`/`NewLocation` | `FRotator`/`FVector` | 目标变换值 |
| `bSweep` | `bool` | 是否启用 Sweep 碰撞检测 |
| `SweepHitResult` | `FHitResult&` | 碰撞结果输出（bSweep=true 时有效） |
| `bTeleport` | `bool` | 是否为瞬移模式（`true` 不更新物理速度） |

> ⚠️ **重要提示**：`K2_SetRelativeRotation` 的注释中明确标注 **"currently not supported for rotation"**，意味着旋转的 Sweep 检测目前 **未实现**。即使传 `bSweep=true`，也不会真正执行扫掠碰撞检测。但参数仍然必须传递完整。

---

## 四、UnLua 调用 K2_ 函数的参数签名坑点

### 踩坑背景

在 `BP_Bio.lua` 中设置 SkeletalMesh 的 Z 轴旋转时，最初写法如下：

```lua
-- ❌ 错误写法：少传了 SweepHitResult 参数
self.SkeletalMesh:K2_SetRelativeRotation(UE.FRotator(0, rotZ, 0), false, false)
```

### 错误原因

K2_ 蓝图版本的函数签名是 **4 个参数**：

```
K2_SetRelativeRotation(NewRotation, bSweep, SweepHitResult, bTeleport)
```

上述错误写法只传了 3 个参数，导致参数错位：

| 位置 | 期望参数 | 实际传入 | 结果 |
|:---:|---|---|---|
| 第1个 | `NewRotation` | `FRotator(0, rotZ, 0)` | ✅ 正确 |
| 第2个 | `bSweep` | `false` | ✅ 正确 |
| 第3个 | `SweepHitResult` | `false` ← 应该是 `nil` | ❌ **类型错误** |
| 第4个 | `bTeleport` | 缺失 | ❌ **参数缺失** |

### 正确写法

```lua
-- ✅ 正确写法：4 个参数全部显式传递，SweepHitResult 用 nil 占位
self.SkeletalMesh:K2_SetRelativeRotation(UE.FRotator(0, rotZ, 0), false, nil, false)
```

### UnLua 调用 K2_ 函数的通用规则

```mermaid
flowchart LR
    A[UnLua 调用 K2_ 函数] --> B[查看引擎 C++ 声明]
    B --> C[确认 K2_ 版本的完整参数列表]
    C --> D[所有参数必须显式传递]
    D --> E[输出型引用参数用 nil 占位]
```

> 🔑 **核心规则**：
> 1. UnLua 调用的是 K2_ 蓝图版本，**没有默认值**，所有参数必须显式传递
> 2. C++ 中 `FHitResult&` 类型的输出参数，在 Lua 中用 **`nil`** 占位
> 3. C++ 中 `bool bTeleport` 对应 Lua 中的 `false`（非瞬移）或 `true`（瞬移）
> 4. 不要参考 C++ 原生版本（`SetRelativeRotation`）的默认参数来推断 K2_ 版本

### 同类函数的 UnLua 正确调用示例

```lua
-- K2_SetRelativeLocation(NewLocation, bSweep, SweepHitResult, bTeleport)
self.Mesh:K2_SetRelativeLocation(UE.FVector(100, 0, 0), false, nil, false)

-- K2_SetRelativeRotation(NewRotation, bSweep, SweepHitResult, bTeleport)
self.Mesh:K2_SetRelativeRotation(UE.FRotator(0, 90, 0), false, nil, false)

-- K2_SetRelativeTransform(NewTransform, bSweep, SweepHitResult, bTeleport)
self.Mesh:K2_SetRelativeTransform(UE.FTransform.Identity, false, nil, false)

-- K2_SetWorldLocation(NewLocation, bSweep, SweepHitResult, bTeleport)
self.Mesh:K2_SetWorldLocation(UE.FVector(0, 0, 100), true, nil, false)

-- K2_SetWorldRotation(NewRotation, bSweep, SweepHitResult, bTeleport)
self.Mesh:K2_SetWorldRotation(UE.FRotator(0, 0, 0), false, nil, false)
```

---

## 五、K2_SetRelativeRotation 与 K2_SetWorldRotation 的坐标空间区别

> K2_ 系列变换函数除了参数签名的坑点之外，还有一个核心概念需要掌握：**Relative（相对空间）** 与 **World（世界空间）** 版本的行为差异。它们的参数签名完全相同，但操控的坐标空间不同，在有父子层级的组件树中行为差异巨大。

### 5.1 引擎源码声明对照

以下声明来自 `SceneComponent.h`：

```cpp
// Relative 版本 —— 蓝图节点名：Set Relative Rotation
UFUNCTION(BlueprintCallable, Category="Transformation",
    meta=(DisplayName="Set Relative Rotation", ScriptName="SetRelativeRotation",
          AdvancedDisplay="bSweep,SweepHitResult,bTeleport"))
ENGINE_API void K2_SetRelativeRotation(FRotator NewRotation, bool bSweep, FHitResult& SweepHitResult, bool bTeleport);

// World 版本 —— 蓝图节点名：Set World Rotation
UFUNCTION(BlueprintCallable, Category="Transformation",
    meta=(DisplayName="Set World Rotation", ScriptName="SetWorldRotation",
          AdvancedDisplay="bSweep,SweepHitResult,bTeleport"))
ENGINE_API void K2_SetWorldRotation(FRotator NewRotation, bool bSweep, FHitResult& SweepHitResult, bool bTeleport);
```

可以看到两者的 **参数签名完全一致**：`(FRotator, bool, FHitResult&, bool)`，在 UnLua 中调用方式也完全一样，区别仅在于语义。

### 5.2 核心区别：坐标空间

| 对比维度 | `K2_SetRelativeRotation` | `K2_SetWorldRotation` |
|---|---|---|
| **坐标空间** | **相对于父组件/父 Actor（Local Space）** | **世界空间（World Space）** |
| **蓝图节点名** | `Set Relative Rotation` | `Set World Rotation` |
| **`NewRotation` 含义** | 相对于父组件的旋转偏移量 | 在世界坐标系中的最终旋转值 |
| **受父组件旋转影响** | ✅ 是，最终世界旋转 = 父旋转 ⊕ 自身相对旋转 | ❌ 否，直接设置最终世界旋转 |
| **内部实现** | 直接将值存储为 `RelativeRotation` | 引擎反推出所需的 `RelativeRotation`，使最终世界旋转等于传入值 |

> 💡 同理适用于 Location/Scale 的 Relative vs World 版本（`K2_SetRelativeLocation` / `K2_SetWorldLocation` 等）。

### 5.3 直觉理解

用一个生活类比来理解两者的区别：

- **Relative（相对旋转）**：相当于说"把头 **向右转 30 度**"。这个 30 度是相对于身体（父组件）的。如果身体面朝北，转完后面朝北偏东 30 度；如果身体面朝东，转完后面朝东偏南 30 度。
- **World（世界旋转）**：相当于说"让你的头 **面朝正北**"。不管身体朝哪个方向，最终头部在世界坐标系里都是面朝北的。引擎内部会帮你计算所需的相对偏移。

### 5.4 坐标空间转换原理

```mermaid
flowchart TD
    subgraph Relative ["K2_SetRelativeRotation(R)"]
        R1["传入值 R 直接存为 RelativeRotation"]
        R2["最终世界旋转 = ParentWorldRotation ⊕ R"]
    end
    subgraph World ["K2_SetWorldRotation(W)"]
        W1["传入目标世界旋转 W"]
        W2["引擎反算: RelativeRotation = ParentWorldRotation⁻¹ ⊕ W"]
        W3["最终世界旋转 = W"]
    end
    R1 --> R2
    W1 --> W2 --> W3
```

### 5.5 UnLua 调用代码示例

```lua
-- ===== Relative：设置组件相对于父组件的旋转 =====
-- 如果父组件本身在世界空间旋转了 90°(Yaw)，
-- 则该组件最终世界旋转 Yaw = 90 + 45 = 135°
comp:K2_SetRelativeRotation(UE.FRotator(0, 45, 0), false, nil, false)

-- ===== World：设置组件在世界空间中的最终旋转 =====
-- 不管父组件旋转了多少，最终世界旋转 Yaw 就是 45°
-- 引擎内部自动计算: RelativeRotation = 45 - ParentYaw
comp:K2_SetWorldRotation(UE.FRotator(0, 45, 0), false, nil, false)
```

### 5.6 获取值的对应关系

| 设置函数 | 对应的获取函数 | 返回空间 |
|---|---|---|
| `K2_SetRelativeRotation` | `GetRelativeRotation()` | 相对于父组件的旋转 |
| `K2_SetWorldRotation` | `K2_GetComponentRotation()` | 世界空间的最终旋转 |

> ⚠️ **注意**：`K2_GetComponentRotation()` 返回的是 **世界空间** 旋转，而非 Relative 值。如果要获取相对旋转需要用 `GetRelativeRotation()`。

### 5.7 选择建议

| 使用场景 | 推荐函数 | 理由 |
|---|---|---|
| 组件是子组件，旋转需跟随父组件联动 | `K2_SetRelativeRotation` | 保持相对偏移，父组件旋转时自动跟随 |
| 固定的本地偏移（如枪口相对角色的角度） | `K2_SetRelativeRotation` | 偏移量不随父组件变化 |
| 让组件朝向世界中某个固定方向（如始终朝北） | `K2_SetWorldRotation` | 不受父组件旋转影响 |
| 根据 LookAt 结果设置面朝目标的世界方向 | `K2_SetWorldRotation` | LookAt 计算出的是世界空间旋转 |
| 组件没有父组件（就是根组件/顶层 Actor） | **两者等价** | 无父组件时 Relative == World |

### 5.8 同类 Relative / World 函数速查

Location 和 Transform 也有同样的 Relative / World 对：

```lua
-- Location
comp:K2_SetRelativeLocation(FVector, bSweep, nil, bTeleport)
comp:K2_SetWorldLocation(FVector, bSweep, nil, bTeleport)

-- Rotation
comp:K2_SetRelativeRotation(FRotator, bSweep, nil, bTeleport)
comp:K2_SetWorldRotation(FRotator, bSweep, nil, bTeleport)

-- Transform
comp:K2_SetRelativeTransform(FTransform, bSweep, nil, bTeleport)
comp:K2_SetWorldTransform(FTransform, bSweep, nil, bTeleport)

-- Scale（⚠️ 特殊：没有 bSweep 等参数）
comp:K2_SetRelativeScale3D(FVector)      -- ✅ 可用
-- comp:K2_SetWorldScale3D(FVector)       -- ❌ 在 UnLua 中为 nil，不可用
comp:SetWorldScale3D(FVector)             -- ✅ C++ 原生版本可用
```

> ⚠️ **Scale 的特殊情况**：`K2_SetWorldScale3D` 在 UnLua 中不可用（返回 nil），设置世界缩放需要使用 `SetWorldScale3D`（C++ 原生版本）或改用 `K2_SetRelativeScale3D`。这也是项目中已经踩过的坑（参见 Memory: 56970673）。

---

## 六、Sweep 的使用场景判断

### ✅ 应该使用 Sweep 的场景

| 场景 | 说明 |
|---|---|
| **角色移动** | 防止角色穿墙、穿地板 |
| **物体运动** | 子弹、投射物等高速运动物体的碰撞检测 |
| **环境交互** | 门开关时检测是否有物体阻挡 |
| **平台/电梯移动** | 确保平台移动时正确推动上方角色 |

### ❌ 不需要使用 Sweep 的场景

| 场景 | 说明 |
|---|---|
| **瞬移/传送** | 角色传送到指定位置，不关心路径上的碰撞 |
| **UI/HUD 元素** | 不涉及物理碰撞 |
| **纯旋转变换** | UE 对旋转的 Sweep **尚未支持**（见源码注释） |
| **性能敏感的批量操作** | Sweep 有额外的性能开销，每帧大量调用要谨慎 |
| **初始化阶段设置位置** | 如 `BP_Bio.lua` 中初始化 SkeletalMesh 旋转，不需要碰撞检测 |

---

## 七、FHitResult 碰撞结果详解

当 Sweep 检测到碰撞时，`FHitResult` 结构体包含以下关键信息：

| 字段 | 类型 | 含义 |
|---|---|---|
| `bBlockingHit` | `bool` | 是否为阻挡性碰撞 |
| `bStartPenetrating` | `bool` | 起始位置就已经穿透 |
| `Time` | `float` | 碰撞发生时间比例（0~1，0=起点碰撞，1=终点碰撞） |
| `Location` | `FVector` | 碰撞时移动物体的中心位置 |
| `ImpactPoint` | `FVector` | 碰撞发生的精确位置（世界坐标） |
| `ImpactNormal` | `FVector` | 碰撞表面的法线方向 |
| `Normal` | `FVector` | 碰撞方向的法线 |
| `PhysMaterial` | `FPhysicalMaterialRef` | 碰到的物理材质 |
| `HitObjectHandle` | `FActorInstanceHandle` | 碰撞到的对象句柄 |
| `Component` | `TWeakObjectPtr` | 碰撞到的组件 |
| `BoneName` | `FName` | 碰撞到的骨骼名（SkeletalMesh 适用） |

### UnLua 中获取碰撞结果

```lua
-- 启用 Sweep 并获取碰撞结果的写法
local hitResult = UE.FHitResult()
self.Mesh:K2_SetRelativeLocation(UE.FVector(100, 0, 0), true, hitResult, false)

-- 检查是否碰撞
if hitResult.bBlockingHit then
    local impactPoint = hitResult.ImpactPoint
    _GDC.Logger.Log("Sweep", "Hit!", "碰撞点: " .. tostring(impactPoint))
end
```

---

## 八、高级 Sweep：SweepSingleByChannel

除了组件自带的 `bSweep` 参数，还可以使用 `World:SweepSingleByChannel` 进行更精细的扫掠检测：

```cpp
FHitResult Hit;
FVector Start = GetActorLocation();
FVector End = Start + FVector(100, 0, 0);

// 定义检测形状（球体，半径50）
FCollisionShape CollisionShape;
CollisionShape.SetSphere(50.0f);

// 使用 Visibility 通道进行 Sweep
bool bHit = GetWorld()->SweepSingleByChannel(
    Hit,
    Start, End,
    FQuat::Identity,       // 不旋转
    ECC_Visibility,        // 碰撞通道
    CollisionShape
);

if (bHit)
{
    UE_LOG(LogTemp, Warning, TEXT("Hit: %s"), *Hit.GetActor()->GetName());
}
```

**优势**：可以自定义碰撞形状（球体/盒体/胶囊体）、指定碰撞通道、忽略特定 Actor 等。

---

## 九、常见问题与排查清单

| 问题 | 可能原因 | 解决方案 |
|---|---|---|
| UnLua 调用 K2_ 函数无效或崩溃 | 参数数量不对，缺少 SweepHitResult 占位 | 查引擎头文件确认 K2_ 版本参数，用 `nil` 占位 |
| Sweep 检测不到碰撞 | 目标物体没有碰撞体或碰撞通道不匹配 | 检查碰撞体设置和碰撞通道配置 |
| 旋转时 Sweep 没效果 | UE 引擎对旋转的 Sweep **尚未实现** | 旋转场景传 `bSweep=false` 即可 |
| 物体仍然穿透 | `bSweep=false` 或碰撞设置为 Overlap/Ignore | 确认 `bSweep=true` 且碰撞响应为 Block |
| 性能问题 | 每帧大量 Sweep 调用 | 减少调用频率，或改用 `bSweep=false` + 自定义碰撞逻辑 |

---

## 附录：实际修复案例

### BP_Bio.lua 中 SkeletalMesh 旋转参数修复

**文件**: `GoldenCity/Content/Script/Bio/BP_Bio.lua`，第 167 行

**修复前**（参数缺失）：
```lua
self.SkeletalMesh:K2_SetRelativeRotation(UE.FRotator(0, rotZ, 0), false, false)
```

**修复后**（补上 SweepHitResult 占位参数）：
```lua
self.SkeletalMesh:K2_SetRelativeRotation(UE.FRotator(0, rotZ, 0), false, nil, false)
```

**修复原因**：K2_ 蓝图版本要求 4 个参数全部传递，`SweepHitResult` 作为输出型引用参数在 Lua 中必须用 `nil` 占位。原写法导致第 3 个 `false` 被错误地当作 `SweepHitResult`，第 4 个 `bTeleport` 参数缺失。

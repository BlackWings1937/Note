# GameInstance × FTickableGameObject CDO 陷阱与 FTSTicker 修复指南

> **创建日期**: 2026-06-01  
> **涉及文件**: `GDCGameInstance.h`, `GDCGameInstance.cpp`  
> **UE 版本**: UE5  
> **关键词**: FTickableGameObject, CDO, FTSTicker, GameInstance, Tick, 崩溃, Steam 首次启动

---

## 目录

- [1. 问题现象](#1-问题现象)
- [2. 背景知识：UE 中的三种 Tick 机制](#2-背景知识ue-中的三种-tick-机制)
  - [2.1 Actor Tick](#21-actor-tick)
  - [2.2 FTickableGameObject](#22-ftickablegameobject)
  - [2.3 FTSTicker (原 FTicker)](#23-ftsticker-原-fticker)
  - [2.4 三者对比表](#24-三者对比表)
- [3. CDO（Class Default Object）机制](#3-cdoclass-default-object机制)
- [4. 根因分析：为什么 GameInstance × FTickableGameObject 会出问题](#4-根因分析为什么-gameinstance--ftickablegameobject-会出问题)
- [5. 关键调用链与时序图](#5-关键调用链与时序图)
  - [5.1 FTickableGameObject 注册与 Tick 时序](#51-ftickablegameobject-注册与-tick-时序)
  - [5.2 FTSTicker 注册与 Tick 时序（修复后）](#52-ftsticker-注册与-tick-时序修复后)
  - [5.3 FEngineLoop::Tick 一帧内各 Tick 触发顺序](#53-fenginelooptick-一帧内各-tick-触发顺序)
- [6. Tick 时机差异详解](#6-tick-时机差异详解)
- [7. 修复方案](#7-修复方案)
  - [7.1 修复思路](#71-修复思路)
  - [7.2 代码改动](#72-代码改动)
  - [7.3 关键 API 说明](#73-关键-api-说明)
- [8. 其他可选方案（不推荐用于 GameInstance）](#8-其他可选方案不推荐用于-gameinstance)
- [9. 经验总结与检查清单](#9-经验总结与检查清单)

---

## 1. 问题现象

**场景**：项目中的 `UGDCGameInstance` 同时继承了 `UGameInstance` 和 `FTickableGameObject`，目的是在 GameInstance 上实现每帧 Tick，从而转发给蓝图/Lua 层的 `ReceiveTick`。

**现象**：
- 在 **Steam 首次下载安装后启动** 游戏时，概率性崩溃
- 普通启动（编辑器/非首次启动）通常不会复现
- 崩溃栈指向 `FTickableGameObject` 的 Tick 注册/调用阶段

**本质原因**：`FTickableGameObject` 在**构造函数阶段**就自动将对象注册到 Tick 系统，而 UE 在加载类时会先创建 **CDO（Class Default Object）**，CDO 构造时就触发了 Tick 注册，在某些特殊启动路径（如 Steam 首次启动、Shader 编译阻塞等）下，CDO 在非预期的时机被 Tick，导致崩溃。

---

## 2. 背景知识：UE 中的三种 Tick 机制

### 2.1 Actor Tick

最常见的 Tick 方式，适用于 `AActor` 及其子类：

```cpp
// 构造函数中开启
PrimaryActorTick.bCanEverTick = true;
PrimaryActorTick.TickGroup = TG_PrePhysics; // 可选

// 重写 Tick
virtual void Tick(float DeltaTime) override;
```

- **生命周期**：与 Actor 相同，Actor 被销毁时自动停止
- **调用位置**：`UWorld::Tick()` 内，按 TickGroup 分组调度

### 2.2 FTickableGameObject

适用于**非 Actor 的 UObject** 需要每帧更新的场景：

```cpp
class UMyObject : public UObject, public FTickableGameObject
{
    virtual void Tick(float DeltaTime) override;
    virtual bool IsTickable() const override { return !IsTemplate(); }
    virtual TStatId GetStatId() const override 
    { 
        RETURN_QUICK_DECLARE_CYCLE_STAT(UMyObject, STATGROUP_Tickables); 
    }
};
```

**⚠️ 核心特性（也是坑点）**：
- 注册发生在 `FTickableGameObject` 的**构造函数**中
- 构造函数内自动调用注册方法，将 `this` 加入全局 `TickableObjects` 集合
- CDO 也会执行构造函数 → CDO 也会被注册 → CDO 也会被 Tick
- `IsTickable()` 返回 `!IsTemplate()` 只是在 Tick 遍历时跳过 CDO，但注册本身已经发生

**调用位置**：
```
FEngineLoop::Tick() → GEngine::Tick() → FTickableGameObject::TickObjects()
```

### 2.3 FTSTicker (原 FTicker)

引擎级别的委托式 Ticker，手动注册/移除：

```cpp
// 注册
FTSTicker::FDelegateHandle Handle = FTSTicker::GetCoreTicker().AddTicker(
    FTickerDelegate::CreateUObject(this, &UMyClass::HandleTick),
    0.0f  // delay，0表示每帧
);

// 移除
FTSTicker::GetCoreTicker().RemoveTicker(Handle);

// 回调签名
bool HandleTick(float DeltaTime)
{
    // 返回 true  → 下一帧继续调用
    // 返回 false → 自动从队列移除，不再调用
    return true;
}
```

**调用位置**：
```
FEngineLoop::Tick() → FTSTicker::GetCoreTicker().Tick()
```

> **注意**：`FTicker` 是旧名，已被废弃（deprecated），现统一使用线程安全版本 `FTSTicker`。头文件为 `#include "Containers/Ticker.h"`。

### 2.4 三者对比表

| 对比项 | Actor Tick | FTickableGameObject | FTSTicker |
|--------|-----------|-------------------|-----------|
| **适用类型** | AActor 及子类 | 任意 UObject | 任意 C++ 对象 |
| **注册方式** | 声明式 (`bCanEverTick`) | 构造函数自动注册 | **手动 `AddTicker`** |
| **移除方式** | Actor 销毁时自动 | 对象析构时 | **手动 `RemoveTicker`** |
| **调用链** | `UWorld::Tick()` | `GEngine::Tick()` | `FEngineLoop::Tick()` |
| **Tick 顺序** | 最晚（World 级） | 中间（Engine 级） | **最早**（EngineLoop 级） |
| **生命周期** | 随 Actor | 随对象 | **随引擎**（最长） |
| **CDO 安全** | ✅（Actor 无 CDO Tick 问题） | ❌ **CDO 会被注册** | ✅ **不涉及构造** |
| **可设延迟** | ✅ TickInterval | ❌ | ✅ delay 参数 |
| **暂停响应** | ✅ 默认暂停时停止 | ❌ 暂停时仍 Tick | ❌ 暂停时仍 Tick |

---

## 3. CDO（Class Default Object）机制

**CDO 是 UE 反射系统的核心概念**，理解它是理解本 Bug 的前提。

### 什么是 CDO？

- UE 在加载每个 `UCLASS()` 时，会在引擎初始化阶段创建一个该类的**默认实例**，称为 Class Default Object (CDO)
- CDO 用于存储属性的默认值，作为后续 `NewObject` 创建实例时的拷贝模板
- CDO 通过 `GetDefaultObject<T>()` 获取
- CDO 的 `HasAnyFlags(RF_ClassDefaultObject)` 返回 `true`
- CDO 的 `IsTemplate()` 返回 `true`

### CDO 的创建时机

```
引擎启动
  └→ UClass 注册
       └→ 调用类的构造函数创建 CDO
            └→ 如果类继承了 FTickableGameObject
                 └→ FTickableGameObject 构造函数被执行
                      └→ 自动注册到 TickableObjects ⚠️
```

### 为什么 CDO 有危险？

CDO 并非真正的游戏对象实例：
- 它没有关联的 `UWorld`
- 它没有经过 `Init()` / `BeginPlay()` 等初始化流程
- 它不应该执行任何游戏逻辑
- 在某些线程/时序下对 CDO 调用游戏逻辑可能访问未初始化的成员，导致崩溃

---

## 4. 根因分析：为什么 GameInstance × FTickableGameObject 会出问题

将因果链条完整展开：

```
1. UGDCGameInstance 同时继承 UGameInstance + FTickableGameObject
                    ↓
2. 引擎加载 UGDCGameInstance 类时创建 CDO
                    ↓
3. CDO 构造函数执行 → FTickableGameObject 构造函数执行
                    ↓
4. FTickableGameObject 构造函数内部将 this (CDO) 注册到全局 TickableObjects
                    ↓
5. 虽然 IsTickable() 返回 !IsTemplate()（跳过 CDO），
   但注册本身已经发生，CDO 已进入遍历列表
                    ↓
6. 在 Steam 首次启动等特殊路径下：
   - Shader 编译阻塞主线程
   - 引擎初始化顺序微妙变化
   - GEngine::Tick() 在 World 尚未就绪时被调用
                    ↓
7. TickObjects() 遍历到 CDO，即使 IsTickable() 返回 false 可以跳过，
   但注册/反注册的时序竞争、TickableObjects 容器的线程安全等
   仍可能在边界情况下导致崩溃
                    ↓
8. 💥 崩溃
```

**核心矛盾**：`FTickableGameObject` 的"构造即注册"设计 与 UE 的"CDO 在极早期就会被构造"机制 不兼容。GameInstance 尤为敏感，因为它是引擎启动链路中很早创建的对象。

---

## 5. 关键调用链与时序图

### 5.1 FTickableGameObject 注册与 Tick 时序

```mermaid
sequenceDiagram
    participant Engine as FEngineLoop
    participant UClass as UClass System
    participant CDO as CDO (UGDCGameInstance)
    participant TickSys as TickableObjects 集合
    participant GEngine as GEngine
    participant RealInst as 真实 GameInstance

    Engine->>UClass: 引擎启动，加载 UGDCGameInstance 类
    UClass->>CDO: 调用构造函数创建 CDO
    CDO->>CDO: FTickableGameObject 构造函数执行
    CDO->>TickSys: 自动注册 this (CDO) ⚠️
    Note over TickSys: CDO 已在 Tick 列表中

    Engine->>GEngine: 引擎循环开始
    GEngine->>TickSys: TickObjects() 遍历
    TickSys->>CDO: IsTickable()? → false (IsTemplate)
    Note over CDO: 正常情况被跳过，但注册仍在

    Engine->>RealInst: 创建真实 GameInstance
    RealInst->>RealInst: FTickableGameObject 构造函数
    RealInst->>TickSys: 自动注册 this (真实实例)
    RealInst->>RealInst: Init() 执行

    loop 每帧
        GEngine->>TickSys: TickObjects()
        TickSys->>RealInst: Tick(DeltaTime) ✅
    end

    Note over CDO,TickSys: Steam 首次启动等边界情况下<br/>CDO 注册/遍历时序异常 → 💥 崩溃
```

### 5.2 FTSTicker 注册与 Tick 时序（修复后）

```mermaid
sequenceDiagram
    participant Engine as FEngineLoop
    participant UClass as UClass System
    participant CDO as CDO (UGDCGameInstance)
    participant CoreTicker as FTSTicker::GetCoreTicker()
    participant RealInst as 真实 GameInstance

    Engine->>UClass: 引擎启动，加载 UGDCGameInstance 类
    UClass->>CDO: 调用构造函数创建 CDO
    Note over CDO: 构造函数中不做任何 Tick 注册 ✅

    Engine->>RealInst: 创建真实 GameInstance
    RealInst->>RealInst: Init() 被调用
    RealInst->>CoreTicker: AddTicker(HandleTick, 0.0f) ✅
    Note over CoreTicker: 仅真实实例被注册，CDO 完全无关

    loop 每帧
        Engine->>CoreTicker: FTSTicker::Tick()
        CoreTicker->>RealInst: HandleTick(DeltaTime) → ReceiveTick
    end

    RealInst->>RealInst: Shutdown() 被调用
    RealInst->>CoreTicker: RemoveTicker(Handle) ✅
    Note over CoreTicker: 干净移除，无悬空回调
```

### 5.3 FEngineLoop::Tick 一帧内各 Tick 触发顺序

```mermaid
graph TD
    A["FEngineLoop::Tick()"] --> B["FTSTicker::GetCoreTicker().Tick()"]
    B --> B1["遍历所有 FTickerDelegate<br/>(Engine 级 Tick，最先执行)"]
    A --> C["GEngine::Tick()"]
    C --> C1["FTickableGameObject::TickObjects()<br/>(遍历所有 FTickableGameObject)"]
    A --> D["UWorld::Tick()"]
    D --> D1["Actor Tick / Component Tick<br/>(按 TickGroup 分组执行)"]
    
    style B1 fill:#4CAF50,color:#fff
    style C1 fill:#FF9800,color:#fff
    style D1 fill:#2196F3,color:#fff
```

**执行顺序**：
```
① FTSTicker (Engine Loop 级) → 最先
② FTickableGameObject (GEngine 级) → 其次  
③ Actor/Component Tick (UWorld 级) → 最后
```

---

## 6. Tick 时机差异详解

| 维度 | FTSTicker | FTickableGameObject | Actor Tick |
|------|-----------|-------------------|------------|
| **触发位置** | `FEngineLoop::Tick()` 直接 | `GEngine::Tick()` 内部 | `UWorld::Tick()` 内部 |
| **相对顺序** | ① 最先 | ② 中间 | ③ 最后 |
| **是否需要 World** | ❌ 不需要 | ❌ 不需要（但实际常需要） | ✅ 需要 |
| **暂停时是否 Tick** | ✅ 仍然 Tick | ✅ 仍然 Tick（需手动处理） | ❌ 默认暂停 |
| **编辑器中是否 Tick** | ✅ 始终 Tick | 取决于 `IsTickableInEditor()` | 取决于配置 |
| **CDO 安全性** | ✅ 手动注册，CDO 不会被注册 | ❌ 构造即注册，CDO 会被注册 | ✅ Actor 无此问题 |

### 对 GameInstance 的影响

- `UGameInstance` 的 CDO 在引擎启动极早期就会创建
- 使用 `FTickableGameObject` → CDO 构造时就注册 Tick → 可能在 World 不存在时被 Tick
- 使用 `FTSTicker` → 在 `Init()` 中手动注册 → 此时引擎环境已就绪，安全

---

## 7. 修复方案

### 7.1 修复思路

**核心思路**：将"构造时自动注册"改为"Init() 时手动注册"，彻底规避 CDO 阶段的 Tick 注册。

| 步骤 | 操作 |
|------|------|
| 1 | 移除 `FTickableGameObject` 继承 |
| 2 | 移除 `Tick()`, `IsTickable()`, `GetStatId()` 三个 override |
| 3 | 新增 `#include "Containers/Ticker.h"` |
| 4 | 新增 `FTSTicker::FDelegateHandle TickDelegateHandle` 成员 |
| 5 | 新增 `bool HandleTick(float DeltaTime)` 私有方法 |
| 6 | 在 `Init()` 中调用 `FTSTicker::GetCoreTicker().AddTicker(...)` 注册 |
| 7 | 在 `Shutdown()` 中调用 `RemoveTicker(...)` 反注册 |

### 7.2 代码改动

#### 头文件 `GDCGameInstance.h`

**修改前**（有问题的版本）：

```cpp
#include "CoreMinimal.h"
#include "Engine/GameInstance.h"
#include "HAL/IConsoleManager.h"
#include "UnLuaDelegates.h"
#include "GDCGameInstance.generated.h"

UCLASS()
class GOLDENCITY_API UGDCGameInstance : public UGameInstance, public FTickableGameObject
{
    GENERATED_BODY()

public:
    UGDCGameInstance(const FObjectInitializer& ObjectInitializer);
    virtual void Init() override;
    virtual void Tick(float DeltaTime) override;
    virtual bool IsTickable() const override { return !IsTemplate(); }
    virtual TStatId GetStatId() const override 
    { 
        RETURN_QUICK_DECLARE_CYCLE_STAT(UGDCGameInstance, STATGROUP_Tickables); 
    }
    virtual void Shutdown() override;
    virtual void OnStart() override;

    UFUNCTION(BlueprintImplementableEvent)
    void ReceiveTick(float DeltaTime);

    UFUNCTION(BlueprintImplementableEvent)
    void ReceiveGameStart();

private:
#if !UE_BUILD_SHIPPING
    IConsoleCommand* DebugPanelCommand = nullptr;
#endif
};
```

**修改后**（修复版本）：

```cpp
#include "CoreMinimal.h"
#include "Containers/Ticker.h"          // ← 新增：FTSTicker 头文件
#include "Engine/GameInstance.h"
#include "HAL/IConsoleManager.h"
#include "UnLuaDelegates.h"
#include "GDCGameInstance.generated.h"

UCLASS()
class GOLDENCITY_API UGDCGameInstance : public UGameInstance  // ← 移除 FTickableGameObject
{
    GENERATED_BODY()

public:
    UGDCGameInstance(const FObjectInitializer& ObjectInitializer);
    virtual void Init() override;
    virtual void Shutdown() override;
    virtual void OnStart() override;

    UFUNCTION(BlueprintImplementableEvent)
    void ReceiveTick(float DeltaTime);

    UFUNCTION(BlueprintImplementableEvent)
    void ReceiveGameStart();

private:
    bool HandleTick(float DeltaTime);             // ← 新增：Ticker 回调
    FTSTicker::FDelegateHandle TickDelegateHandle; // ← 新增：Ticker 句柄

#if !UE_BUILD_SHIPPING
    IConsoleCommand* DebugPanelCommand = nullptr;
#endif
};
```

#### 实现文件 `GDCGameInstance.cpp`

**Init() — 注册 Ticker**：

```cpp
void UGDCGameInstance::Init()
{
    Super::Init();

    // 在 Init() 中注册 CoreTicker，而非构造函数
    // 0.0f 表示每帧触发（无延迟）
    TickDelegateHandle = FTSTicker::GetCoreTicker().AddTicker(
        FTickerDelegate::CreateUObject(this, &UGDCGameInstance::HandleTick),
        0.0f
    );

    // ... 其余初始化逻辑 ...
}
```

**Shutdown() — 反注册 Ticker**：

```cpp
void UGDCGameInstance::Shutdown()
{
    // 先移除 Ticker，避免对象销毁后继续回调
    if (TickDelegateHandle.IsValid())
    {
        FTSTicker::GetCoreTicker().RemoveTicker(TickDelegateHandle);
        TickDelegateHandle.Reset();
    }

    // ... 其余清理逻辑 ...
    Super::Shutdown();
}
```

**HandleTick() — 回调实现**：

```cpp
bool UGDCGameInstance::HandleTick(float DeltaTime)
{
    ReceiveTick(DeltaTime);
    return true;  // 返回 true 保持每帧继续调用
}
```

### 7.3 关键 API 说明

| API | 说明 |
|-----|------|
| `FTSTicker::GetCoreTicker()` | 获取引擎核心 Ticker 单例，生命周期与引擎相同 |
| `AddTicker(Delegate, Delay)` | 注册回调。Delay=0 表示每帧；Delay>0 表示至少间隔 N 秒 |
| `RemoveTicker(Handle)` | 通过句柄移除已注册的回调 |
| `FTickerDelegate::CreateUObject(...)` | 创建绑定到 UObject 的委托，UObject 被 GC 后委托自动失效 |
| `FDelegateHandle::IsValid()` | 检查句柄是否有效 |
| `FDelegateHandle::Reset()` | 重置句柄为无效状态 |

---

## 8. 其他可选方案（不推荐用于 GameInstance）

### 方案 A：重写 GetTickableTickType()（保留 FTickableGameObject）

Epic 官方在引擎内部使用的模式：

```cpp
// .h
virtual ETickableTickType GetTickableTickType() const override;

// .cpp
ETickableTickType UGDCGameInstance::GetTickableTickType() const
{
    return HasAnyFlags(RF_ClassDefaultObject) 
        ? ETickableTickType::Never 
        : ETickableTickType::Always;
}
```

**评价**：可以解决 CDO Tick 问题，但 CDO 的注册行为仍然发生，只是被标记为 Never。在极端启动路径下仍存在隐患。

### 方案 B：TimerManager

```cpp
void UGDCGameInstance::Init()
{
    Super::Init();
    GetTimerManager().SetTimer(TickTimerHandle, this, 
        &UGDCGameInstance::OnTick, 0.0f, true);
}
```

**评价**：TimerManager 依赖 `UWorld`，在 GameInstance 层级使用不够稳定，且 Tick 精度不如直接使用 CoreTicker。

### 最终选择

| 方案 | CDO 安全 | 无隐性注册 | 不依赖 World | 推荐度 |
|------|---------|-----------|-------------|--------|
| **FTSTicker（采用）** | ✅ | ✅ | ✅ | ⭐⭐⭐⭐⭐ |
| GetTickableTickType | ✅ | ❌ | ✅ | ⭐⭐⭐ |
| TimerManager | ✅ | ✅ | ❌ | ⭐⭐ |

---

## 9. 经验总结与检查清单

### 核心教训

1. **永远不要让 GameInstance 继承 FTickableGameObject** — GameInstance 的 CDO 创建时机极早，与 FTickableGameObject 的"构造即注册"机制天然冲突
2. **FTickableGameObject 适合生命周期可控的 UObject**（如 Subsystem），不适合引擎启动链上的关键对象
3. **优先使用 FTSTicker** 替代 FTickableGameObject — 手动注册/移除，完全可控，无 CDO 隐患
4. **FTicker 已废弃**，统一使用 `FTSTicker`，头文件为 `"Containers/Ticker.h"`

### 使用 FTSTicker 的检查清单

- [ ] 是否在正确的初始化函数（如 `Init()`）中调用 `AddTicker`，而非构造函数？
- [ ] 是否保存了 `FDelegateHandle` 成员变量？
- [ ] 是否在对象销毁/关闭函数（如 `Shutdown()`）中调用了 `RemoveTicker`？
- [ ] 回调函数返回值是否正确？（`true` = 继续，`false` = 自动移除）
- [ ] 是否使用了 `CreateUObject`（而非 `CreateRaw`）以确保 GC 安全？

### 使用 FTickableGameObject 的检查清单（如果仍要使用）

- [ ] 是否重写了 `IsTickable()` 返回 `!IsTemplate()` 以跳过 CDO？
- [ ] 是否重写了 `GetTickableTickType()` 对 CDO 返回 `Never`？
- [ ] 该类是否在引擎启动极早期被构造？如果是，建议改用 FTSTicker
- [ ] 是否在 `IsTickable()` 中访问了可能为 null 的成员？

---

## 附录：相关源码位置

| 文件 | 说明 |
|------|------|
| `Engine/Source/Runtime/Engine/Private/TickTaskManager.cpp` | FTickableGameObject::TickObjects() 实现 |
| `Engine/Source/Runtime/Engine/Public/Tickable.h` | FTickableGameObject 定义，构造函数中的注册逻辑 |
| `Engine/Source/Runtime/Core/Public/Containers/Ticker.h` | FTSTicker 定义 |
| `Engine/Source/Runtime/Launch/Private/LaunchEngineLoop.cpp` | FEngineLoop::Tick()，各种 Tick 的调用顺序 |

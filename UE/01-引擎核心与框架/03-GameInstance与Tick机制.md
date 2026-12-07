# 1.3 GameInstance与Tick机制

> 本节对比 Actor Tick、FTickableGameObject 与 FTSTicker 三种每帧驱动方式，分析 GameInstance 继承 FTickableGameObject 后在 CDO 阶段提前注册 Tick 所引发的启动崩溃，并给出基于 FTSTicker 的修复方案。

## 背景

项目需要让 `UGDCGameInstance` 每帧向蓝图/Lua 层转发 `ReceiveTick`。最初的实现让 GameInstance 同时继承 `UGameInstance` 和 `FTickableGameObject`，在构造函数阶段完成 Tick 注册。

问题表现：

- Steam 首次下载安装后启动游戏，概率性崩溃；
- 编辑器启动或非首次启动通常不复现；
- 崩溃栈指向 `FTickableGameObject` 的 Tick 注册或调用阶段。

根因不是 Tick 逻辑本身，而是 **CDO 也会执行构造函数**：`FTickableGameObject` 的构造函数会自动把 `this` 注册进全局 Tick 列表，而 GameInstance 的 CDO 在引擎启动极早期就被构造，导致 CDO 在 World 尚未就绪、初始化流程尚未完成的阶段进入了 Tick 系统。

## 三种 Tick 机制

### Actor Tick

最常见的每帧更新方式，适用于 `AActor` 及其组件：

```cpp
// 构造函数中开启
PrimaryActorTick.bCanEverTick = true;
PrimaryActorTick.TickGroup = TG_PrePhysics;  // 可选

// 重写 Tick
virtual void Tick(float DeltaTime) override;
```

特点：

- 生命周期与 Actor 绑定，Actor 被销毁后自动停止；
- 由 `UWorld::Tick()` 调度，按 TickGroup 分组执行；
- 支持 `TickInterval` 等间隔控制；
- 默认在游戏暂停时停止；
- 只适用于 Actor，不能直接用在 GameInstance、Subsystem 等非 Actor 对象上。

### FTickableGameObject

用于让非 Actor 的 UObject 获得每帧更新能力：

```cpp
class UMyObject : public UObject, public FTickableGameObject
{
public:
    virtual void Tick(float DeltaTime) override;

    virtual bool IsTickable() const override
    {
        return !IsTemplate();
    }

    virtual TStatId GetStatId() const override
    {
        RETURN_QUICK_DECLARE_CYCLE_STAT(UMyObject, STATGROUP_Tickables);
    }
};
```

核心特性：

- 注册发生在 `FTickableGameObject` 的**构造函数**中；
- 构造时会自动把 `this` 加入全局 `TickableObjects` 集合；
- 由于 CDO 也会执行构造函数，CDO 同样会被注册；
- `IsTickable()` 返回 `!IsTemplate()` 只能在 Tick 遍历时跳过 CDO，**不能阻止注册发生**；
- 调用链为 `FEngineLoop::Tick()` → `GEngine::Tick()` → `FTickableGameObject::TickObjects()`；
- 对象析构时自动移除，但注册时机过早是它的固有风险。

### FTSTicker

引擎级的委托式 Ticker，需要手动注册和移除：

```cpp
FTSTicker::FDelegateHandle Handle = FTSTicker::GetCoreTicker().AddTicker(
    FTickerDelegate::CreateUObject(this, &UMyClass::HandleTick),
    0.0f  // delay，0 表示每帧
);

FTSTicker::GetCoreTicker().RemoveTicker(Handle);

bool UMyClass::HandleTick(float DeltaTime)
{
    // 返回 true  → 下一帧继续调用
    // 返回 false → 自动从队列移除，不再调用
    return true;
}
```

调用链为 `FEngineLoop::Tick()` → `FTSTicker::GetCoreTicker().Tick()`。头文件是 `"Containers/Ticker.h"`。

`FTicker` 是旧名，已被废弃，当前应统一使用线程安全版本 `FTSTicker`。

### 三者对比

| 对比项 | Actor Tick | FTickableGameObject | FTSTicker |
|---|---|---|---|
| 适用类型 | AActor 及子类 | 任意 UObject | 任意 C++ 对象 |
| 注册方式 | 声明式 `bCanEverTick` | 构造函数自动注册 | 手动 `AddTicker` |
| 移除方式 | Actor 销毁时自动 | 对象析构时 | 手动 `RemoveTicker` |
| 调用链 | `UWorld::Tick()` | `GEngine::Tick()` | `FEngineLoop::Tick()` |
| Tick 顺序 | 最晚（World 级） | 中间（Engine 级） | 最早（EngineLoop 级） |
| 生命周期 | 随 Actor | 随对象 | 随引擎 |
| CDO 安全 | 是 | 否，CDO 会被注册 | 是，不涉及构造注册 |
| 可设延迟 | 支持 TickInterval | 不支持 | 支持 delay 参数 |
| 暂停响应 | 默认停止 | 暂停时仍 Tick | 暂停时仍 Tick |

### 一帧内的 Tick 顺序

```mermaid
flowchart TD
    A["FEngineLoop::Tick()"] --> B["FTSTicker::GetCoreTicker().Tick()"]
    A --> C["GEngine::Tick()"]
    A --> D["UWorld::Tick()"]

    B --> B1["Ticker 委托<br/>最先执行"]
    C --> C1["FTickableGameObject::TickObjects()<br/>其次执行"]
    D --> D1["Actor / Component Tick<br/>最后执行"]
```

执行顺序可以概括为：

1. **FTSTicker**：EngineLoop 级，最先；
2. **FTickableGameObject**：GEngine 级，其次；
3. **Actor / Component Tick**：UWorld 级，最后。

这也解释了为什么 FTSTicker 适合做“先于 World 更新”的驱动，而 Actor Tick 适合依赖场景对象的逻辑。

## CDO 陷阱的根因

### CDO 是什么

UE 在加载每个 `UCLASS()` 时，会在引擎初始化阶段创建该类的默认实例，即 CDO：

- 保存属性的默认值；
- 作为 `NewObject` 创建实例时的拷贝模板；
- 通过 `GetDefaultObject<T>()` 获取；
- `HasAnyFlags(RF_ClassDefaultObject)` 为 `true`；
- `IsTemplate()` 为 `true`。

CDO 的创建过程会执行类构造函数，因此构造函数中的所有代码都会在 CDO 上执行一次。

### 因果链

因果链可以压缩为四步：

1. 引擎加载 `UGDCGameInstance` 类时创建 CDO，构造函数执行；
2. `FTickableGameObject` 构造函数把 `this`（此时是 CDO）注册进 `TickableObjects`；
3. `IsTickable()` 的 `!IsTemplate()` 只在遍历时跳过 CDO，注册已经发生；
4. Steam 首次启动等路径下，Shader 编译阻塞、初始化顺序变化，`GEngine::Tick()` 在 World 尚未就绪时调用，CDO 注册/遍历时序异常，最终崩溃。

这里的核心矛盾是：

- `FTickableGameObject` 的设计是“构造即注册”；
- UE 的设计是“CDO 在极早期构造”；
- GameInstance 又是启动链路中很早创建的对象；
- 三者叠加，使 CDO 在非预期时机接触 Tick 系统。

### CDO 为什么危险

CDO 不是真正的游戏对象实例：

- 没有关联的 `UWorld`；
- 没有经过 `Init()` / `BeginPlay()`；
- 不应执行任何游戏逻辑；
- 某些成员可能尚未初始化；
- 在特定线程或时序下调用游戏逻辑，可能访问空指针或未初始化内存。

因此，即使 `IsTickable()` 能让 CDO 在正常遍历中被跳过，也不能把“CDO 被注册”视为安全。注册、反注册、容器遍历在极端启动路径下仍可能产生时序问题。

## 修复方案

### 修复思路

把“构造时自动注册”改为“`Init()` 时手动注册”，彻底避开 CDO 阶段：

| 步骤 | 操作 |
|---|---|
| 1 | 移除 `FTickableGameObject` 继承 |
| 2 | 移除 `Tick()`、`IsTickable()`、`GetStatId()` 三个 override |
| 3 | 新增 `#include "Containers/Ticker.h"` |
| 4 | 新增 `FTSTicker::FDelegateHandle TickDelegateHandle` 成员 |
| 5 | 新增 `bool HandleTick(float DeltaTime)` 私有方法 |
| 6 | 在 `Init()` 中调用 `AddTicker` 注册 |
| 7 | 在 `Shutdown()` 中调用 `RemoveTicker` 反注册 |

### 修改前

```cpp
UCLASS()
class GOLDENCITY_API UGDCGameInstance
    : public UGameInstance, public FTickableGameObject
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
};
```

问题点：

- 构造函数链中会执行 `FTickableGameObject` 的构造逻辑；
- CDO 构造时就把 `this` 注册进 Tick 系统；
- `IsTickable()` 的模板判断只是遍历期过滤，不是注册期防护。

### 修改后

```cpp
#include "Containers/Ticker.h"  // 新增：FTSTicker 头文件

UCLASS()
class GOLDENCITY_API UGDCGameInstance : public UGameInstance  // 移除 FTickableGameObject
{
    GENERATED_BODY()

public:
    virtual void Init() override;
    virtual void Shutdown() override;

    UFUNCTION(BlueprintImplementableEvent)
    void ReceiveTick(float DeltaTime);

private:
    bool HandleTick(float DeltaTime);                 // Ticker 回调
    FTSTicker::FDelegateHandle TickDelegateHandle;    // Ticker 句柄
};
```

`Init()` 中注册，`Shutdown()` 中反注册：

```cpp
void UGDCGameInstance::Init()
{
    Super::Init();
    // 0.0f 表示每帧触发（无延迟）
    TickDelegateHandle = FTSTicker::GetCoreTicker().AddTicker(
        FTickerDelegate::CreateUObject(this, &UGDCGameInstance::HandleTick),
        0.0f
    );
}

void UGDCGameInstance::Shutdown()
{
    // 先移除 Ticker，避免对象销毁后继续回调
    if (TickDelegateHandle.IsValid())
    {
        FTSTicker::GetCoreTicker().RemoveTicker(TickDelegateHandle);
        TickDelegateHandle.Reset();
    }
    Super::Shutdown();
}

bool UGDCGameInstance::HandleTick(float DeltaTime)
{
    ReceiveTick(DeltaTime);
    return true;  // 返回 true 保持每帧继续调用
}
```

修复后的时序可以概括为：CDO 构造时不注册；真实实例在 `Init()` 中 `AddTicker`；每帧由 CoreTicker 调用 `HandleTick`；`Shutdown()` 中 `RemoveTicker`，无悬空回调。

### 关键 API

| API | 说明 |
|---|---|
| `FTSTicker::GetCoreTicker()` | 获取引擎核心 Ticker 单例，生命周期与引擎相同 |
| `AddTicker(Delegate, Delay, Rate)` | 注册回调。Delay 为首次触发延迟；Rate 为后续触发间隔，Rate=0 时每帧触发。代码中只传 `0.0f`，即首次立即、之后每帧 |
| `RemoveTicker(Handle)` | 通过句柄移除已注册的回调 |
| `FTickerDelegate::CreateUObject(...)` | 创建绑定到 UObject 的委托，UObject 被 GC 后委托自动失效 |
| `FDelegateHandle::IsValid()` | 检查句柄是否有效 |
| `FDelegateHandle::Reset()` | 将句柄重置为无效状态 |

## 其他可选方案

保留 `FTickableGameObject` 时，可以重写 `GetTickableTickType()`，让 CDO 返回 `ETickableTickType::Never`，真实实例返回 `Always`。这能阻止 CDO 被 Tick，但注册行为仍然发生，极端启动路径下仍有隐患。

另一种方案是在 `Init()` 中用 `GetTimerManager().SetTimer(...)` 驱动。TimerManager 依赖 `UWorld`，在 GameInstance 层级使用不够稳定，Tick 精度也不如 CoreTicker。

| 方案 | CDO 安全 | 无隐性注册 | 不依赖 World | 推荐度 |
|---|---|---|---|---|
| FTSTicker（采用） | 是 | 是 | 是 | 高 |
| GetTickableTickType | 是 | 否 | 是 | 中 |
| TimerManager | 是 | 是 | 否 | 低 |

## 踩坑排查

### 坑一：在构造函数中注册 Ticker 或 Tick

无论使用 `FTickableGameObject` 还是手动 `AddTicker`，都不要把注册放在构造函数。构造函数会在 CDO 阶段执行，注册的对象可能是 CDO 而不是真实实例。注册应放在 `Init()`、`BeginPlay()` 等实例初始化时机。

### 坑二：忘记 RemoveTicker

对象销毁后 Ticker 仍持有回调，可能访问已销毁对象、在 Shutdown 阶段崩溃，或在热重载后出现重复回调。`Shutdown()` 中应先 `RemoveTicker`，再执行其他清理，最后调用 `Super::Shutdown()`。

### 坑三：使用 CreateRaw 而不是 CreateUObject

`CreateRaw` 不绑定 UObject 生命周期，对象被 GC 后委托仍然存在，容易产生悬空调用。这里应使用 `FTickerDelegate::CreateUObject`，让委托在 UObject 失效后自动失效。

### 坑四：误解回调返回值

返回 `true` 表示下一帧继续调用，返回 `false` 表示自动从队列移除。如果希望持续 Tick，必须返回 `true`；一次性任务可以在完成后返回 `false`，避免手动移除。

### 坑五：忽略暂停状态

FTSTicker 和 FTickableGameObject 在游戏暂停时仍然 Tick，而 Actor Tick 默认停止。如果逻辑依赖暂停语义，需要在回调中自行判断 `UGameplayStatics::IsGamePaused` 或项目自己的暂停状态，不能假定 Ticker 会停。

### 坑六：把 FTickableGameObject 用在启动链关键对象上

`FTickableGameObject` 更适合生命周期可控、创建时机较晚的 UObject，例如普通 Subsystem、管理器对象。GameInstance 这类在引擎启动极早期创建的对象，应优先使用 FTSTicker。

### 坑七：继续使用已废弃的 FTicker

`FTicker` 是旧接口，当前应使用 `FTSTicker` 和 `"Containers/Ticker.h"`。混用旧接口会带来线程安全和 API 兼容问题。

## 检查清单

- [ ] GameInstance 没有继承 `FTickableGameObject`。
- [ ] Ticker 在 `Init()` 等实例初始化函数中注册，而不是构造函数。
- [ ] 保存了 `FTSTicker::FDelegateHandle` 成员变量，并在 `Shutdown()` 中 `RemoveTicker` 后 `Reset()`。
- [ ] 回调返回值符合预期：持续 Tick 返回 `true`。
- [ ] 使用 `CreateUObject`，而非 `CreateRaw`。
- [ ] 明确暂停时是否仍需要 Tick，并在回调中处理。
- [ ] 没有在 CDO 构造阶段执行依赖 World 的逻辑，且使用 `FTSTicker` 而非废弃的 `FTicker`。

## 相关章节

- [1.1 UObject、UClass与CDO](01-UObject、UClass与CDO.md)：CDO 的创建机制与构造副作用。
- [1.2 垃圾回收与对象持有](02-垃圾回收与对象持有.md)：`CreateUObject` 绑定与 UObject 生命周期。
- [Widget 生命周期与切场景管理](../03-UMG与Slate基础/02-Widget生命周期与切场景管理.md)：World 切换时对象销毁与回调清理。

## 来源

- `Core/GameInstance_FTickableGameObject_CDO陷阱与FTSTicker修复指南.md`：问题现象、三种 Tick 机制、CDO 机制、根因分析、时序图、修复代码、其他方案、检查清单、源码位置。

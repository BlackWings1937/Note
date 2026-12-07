# UE UI 生命周期与切场景管理详解

## 概述

本文档详细记录 Unreal Engine 中 UMG Widget 的完整生命周期、切场景（`OpenLevel`）时 Widget 被销毁的底层机制、UnLua 中为什么持有的 UObject 会变成 "released object"，以及业界主流项目在切场景时管理 UI 的最佳实践。

---

## 一、UMG Widget 完整生命周期

### 1.1 生命周期总览

UMG Widget 的生命周期可分为五个阶段：

```
Create → AddToViewport → Tick → Remove → Destroy
```

### 1.2 各阶段函数调用顺序

```mermaid
sequenceDiagram
    participant App as 应用层
    participant Widget as UUserWidget
    participant Viewport as UGameViewportClient
    participant GC as UE GC系统

    App->>Widget: CreateWidget()
    Widget->>Widget: Initialize()
    Widget->>Widget: NativeOnInitialized()
    
    App->>Viewport: AddToViewport(ZOrder)
    Viewport->>Widget: AddToScreen(LocalPlayer, ZOrder)
    Widget->>Widget: NativePreConstruct()
    Widget->>Widget: NativeConstruct()
    
    loop 每帧
        Widget->>Widget: NativeTick(DeltaTime)
    end
    
    App->>Widget: RemoveFromParent()
    Widget->>Widget: NativeDestruct()
    
    Note over GC: GC标记对象不可达
    GC->>Widget: BeginDestroy()
    GC->>Widget: FinishDestroy()
```

### 1.3 各生命周期函数详解

| 阶段 | 函数 | 说明 | 调用次数 |
|------|------|------|----------|
| **创建** | `Initialize()` | 最早的初始化点，`BindWidget` 宏在此完成控件绑定；通过 `bInitialized` 防止重复调用 | 1次 |
| **创建** | `NativeOnInitialized()` | 在 `Initialize()` 之后调用；内部触发蓝图 `OnInitialized` 事件；适合绑定按钮事件回调 | 1次 |
| **显示** | `AddToScreen()` | `AddToViewport()` 和 `AddToPlayerScreen()` 底层都调用此函数 | 1次 |
| **显示** | `NativePreConstruct()` | Game 和 Editor 中均调用；用于外观预览（颜色/字体等）| 1次+ |
| **显示** | `NativeConstruct()` | 调用蓝图 `Construct()` → 启动 Tick；**可能被多次调用**（如 Widget 从 Viewport 移除后重新添加） | 1次+ |
| **运行** | `NativeTick(DeltaTime)` | 每帧调用 | N次 |
| **移除** | `RemoveFromParent()` | 从父控件/Viewport 中移除 | 1次 |
| **移除** | `NativeDestruct()` | 停止输入监听，调用蓝图 `Destruct()`；**可能被多次调用** | 1次+ |
| **GC销毁** | `BeginDestroy()` | UObject GC 流程的第一步，时机**不确定** | 1次 |
| **GC销毁** | `FinishDestroy()` | UObject GC 流程的最后一步 | 1次 |

### 1.4 关键区分：逻辑生命周期 vs 内存生命周期

```
┌────────────────────────────────────────────────────────────┐
│  逻辑生命周期（确定性时序）                                    │
│  NativeConstruct ←→ NativeDestruct                         │
│  Widget 可见、可交互、接收 Tick                                │
├────────────────────────────────────────────────────────────┤
│  内存生命周期（非确定性时序，依赖 GC 调度）                      │
│  CreateWidget ←→ BeginDestroy → FinishDestroy              │
│  UObject 在内存中存在                                        │
└────────────────────────────────────────────────────────────┘
```

> **⚠️ 核心认知**：Widget 从 Viewport 移除（`NativeDestruct`）≠ UObject 被 GC 销毁（`BeginDestroy`）。两者之间存在不确定的时间差。

---

## 二、OpenLevel 切场景时 Widget 被销毁的机制

### 2.1 OpenLevel 调用链

```mermaid
flowchart TD
    A["UGameplayStatics::OpenLevel()"] --> B["UEngine::Browse() / ServerTravel()"]
    B --> C["UWorld::CleanupWorld()"]
    C --> D["UGameViewportClient::RemoveAllViewportWidgets()"]
    C --> E["所有 Actor 调用 DestroyActor()"]
    C --> F["PlayerController 被销毁"]
    D --> G["每个Widget调用 RemoveFromParent()"]
    G --> H["触发 NativeDestruct()"]
    E --> I["旧 World 标记待 GC"]
    I --> J["未来某个时刻 GC 回收 → BeginDestroy()"]
    
    style D fill:#ff6b6b,color:#fff
    style H fill:#ff6b6b,color:#fff
```

### 2.2 源码级分析

当 `OpenLevel` 被调用时，引擎的核心执行流程：

```cpp
// 1. UGameplayStatics::OpenLevel 最终调用
UEngine::Browse(FWorldContext& WorldContext, FURL URL, FString& Error);

// 2. Browse 内部清理旧 World
void UWorld::CleanupWorld(bool bSessionEnded, bool bCleanupResources, UWorld* NewWorld)
{
    // 清理所有 Actor
    DestroyWorld(bInformEngineOfWorld);
    
    // 清理 Viewport 上所有 Widget
    if (GameViewportClient)
    {
        GameViewportClient->RemoveAllViewportWidgets();
    }
}

// 3. RemoveAllViewportWidgets 遍历移除
void UGameViewportClient::RemoveAllViewportWidgets()
{
    // 移除所有通过 AddToViewport 添加的 Widget
    // 触发每个 Widget 的 NativeDestruct()
}
```

### 2.3 OpenLevel 时 Widget 的确定行为

| 行为 | 是否发生 | 说明 |
|------|----------|------|
| `RemoveFromParent()` 被调用 | ✅ 确定 | 引擎主动移除 |
| `NativeDestruct()` 被调用 | ✅ 确定 | `RemoveFromParent` 触发 |
| `BeginDestroy()` 被调用 | ⏳ 不确定 | 依赖 GC 调度，可能延迟数帧甚至数十帧 |
| Widget 的 C++ 指针失效 | ⏳ 不确定 | 直到 GC 回收前，内存仍存在但已"逻辑死亡" |
| Lua 侧引用变成 released | ✅ 确定（新版UnLua） | UnLua 2.2+ 会检测并报错 |

### 2.4 为什么定时器回调会崩溃

```
时序图：

Frame N:   OpenLevel() 被调用
           ├── Widget.NativeDestruct() 被触发
           ├── Widget 从 Viewport 移除
           └── 但 Lua 侧的定时器仍在运行（SetTimer 是独立于 Widget 的）

Frame N+1: 定时器回调触发
           ├── 回调中访问 self.xxx（Widget 子控件引用）
           ├── 这些子控件已随 Widget 一起被标记为待 GC
           └── UnLua 2.2+: 检测到 UObject 已释放 → 抛出 "released object" 错误
```

---

## 三、UnLua 中为什么持有的 UObject 会变成 "Released Object"

### 3.1 UnLua 版本演进：引用管理机制的变化

```mermaid
graph LR
    subgraph "旧版 UnLua (< 2.2)"
        A1["Lua获取UObject"] --> B1["UnLua添加强引用<br/>(ObjectReferencer)"]
        B1 --> C1["UObject永远不会被GC"]
        C1 --> D1["❌ 内存泄漏"]
    end
    
    subgraph "新版 UnLua (≥ 2.2)"
        A2["Lua获取UObject"] --> B2["UnLua仅保存弱引用<br/>(WeakObjectPtr)"]
        B2 --> C2["UE GC正常回收UObject"]
        C2 --> D2["Lua访问已回收对象"]
        D2 --> E2["✅ 抛出'released object'错误<br/>（安全失败）"]
    end
```

### 3.2 旧版本问题（< 2.2）

在旧版 UnLua 中：
- Lua 侧获取的每一个 UObject，都会被 UnLua 的 `ObjectReferencer` 添加一个**全局强引用**
- 这意味着只要 Lua 侧的 userdata 还存在，UObject **永远不会被 UE GC 回收**
- 导致严重的**内存泄漏**：大量 UObject 因 Lua 侧仍有引用而无法释放
- 排查 Lua 中 userdata 的引用链非常困难

### 3.3 新版本机制（≥ 2.2）

从 UnLua 2.2 开始，架构发生了**根本性变化**：

```
┌─────────────────────────────────────────────────────┐
│  UE GC 系统                                          │
│  ┌─────────────┐                                    │
│  │   UObject   │ ←── 强引用 (UPROPERTY/AddToRoot)   │
│  └─────────────┘                                    │
│        ↑                                            │
│        │ 弱引用 (TWeakObjectPtr)                     │
│        │ Lua不会阻止GC回收                            │
│  ┌─────────────┐                                    │
│  │  Lua userdata │                                  │
│  └─────────────┘                                    │
└─────────────────────────────────────────────────────┘
```

**核心规则**：
1. Lua 对 UObject 的引用是**弱引用**，不会阻止 UE GC 回收
2. 当 UE GC 回收了某个 UObject 后，Lua 侧再访问对应的 userdata 会触发错误
3. 错误信息为：`attempt to read property on released object`

### 3.4 三种保持 UObject 存活的方式

如果确实需要在 Lua 侧保持 UObject 不被 GC 回收：

| 方式 | 代码示例 | 适用场景 |
|------|----------|----------|
| UPROPERTY 存储 | 在 C++ 或蓝图中声明 `UPROPERTY()` 成员变量持有 | 最常规的做法 |
| AddToRoot() | `obj:AddToRoot()` | 需要永久保持的对象（慎用！需配对 `RemoveFromRoot`） |
| UnLua.Ref() | `local ref = UnLua.Ref(obj)` | Lua 侧临时需要保持对象存活 |

### 3.5 "Released Object" 触发的典型场景

| 场景 | 原因 | 解决方案 |
|------|------|----------|
| 切场景后定时器回调访问 Widget 子控件 | Widget 被引擎移除后 GC 回收，Lua 侧弱引用失效 | 切场景前停止定时器 |
| 异步回调（如网络响应）中访问已关闭的 UI 控件 | UI 已被 `RemoveFromParent` 且 GC 回收 | 回调中先检查有效性 |
| Lua 缓存了 `GetWorld()` 返回的 World 对象 | 切场景后旧 World 被销毁 | 不要长期缓存 World 引用 |
| Actor Component 中引用了其他场景 Actor | Actor 随旧场景销毁 | 使用 `SCENE_WILL_CHANGE` 清理 |

---

## 四、业界主流切场景 UI 管理方案

### 4.1 方案对比总览

| 方案 | 核心思路 | 优点 | 缺点 | 代表引擎/框架 |
|------|----------|------|------|---------------|
| **事件驱动清理** | 切场景前派发事件，各模块自行清理 | 简单直接、解耦 | 需每个模块自行实现 | 本项目 (GoldenCity) |
| **栈式UI管理** | UIManager 维护栈，切场景时 PopAll | 统一管理、有序退出 | 需重构现有UI管理 | Lyra、多数商业项目 |
| **分层持久化** | 常驻UI与场景UI物理隔离 | 跨场景UI无缝 | 架构复杂度高 | 大型MMO |
| **全销毁重建** | 切场景时全部销毁，新场景全部重建 | 最简单、无泄漏风险 | 性能开销、无过渡 | 小型项目 |

### 4.2 方案一：事件驱动清理（本项目采用）

```mermaid
sequenceDiagram
    participant CS as ConnectionService
    participant EM as EventManager
    participant UI as UIManager
    participant W1 as Window_A
    participant W2 as Window_B
    participant UE as UE Engine

    CS->>EM: Dispatch(SCENE_WILL_CHANGE)
    EM->>UI: _OnSceneWillChange()
    UI->>W1: OnClose() [停定时器/清引用]
    UI->>W2: OnClose() [停定时器/清引用]
    UI->>UI: 清空 OpenedWindows / 重置计数器 / Root=nil
    CS->>UE: OpenLevel(LoginScene)
    UE->>UE: CleanupWorld → 销毁所有Widget/Actor
```

**关键点**：
- 在 `OpenLevel` **之前**同步派发事件
- 各窗口的 `OnClose` 负责：停止定时器、取消事件监听、清空控件引用
- **不需要**调用 `RemoveFromParent`（引擎会自动做）
- 只做"逻辑清理"，不做"物理销毁"

### 4.3 方案二：栈式 UI 管理（业界主流推荐）

```mermaid
graph TD
    subgraph "UI栈结构"
        L3["栈顶: 弹窗层 (确认框/Toast)"]
        L2["菜单层 (设置/背包/商店)"]
        L1["HUD层 (血条/小地图/准星)"]
        L0["栈底: PlayingState (常驻底层)"]
    end
    
    subgraph "切场景流程"
        S1["1. PopAllStates()"] --> S2["2. 逐层调用 Exit()"]
        S2 --> S3["3. 隐藏 HUD"]
        S3 --> S4["4. 执行 OpenLevel"]
        S4 --> S5["5. 新场景 BeginPlay"]
        S5 --> S6["6. 重新 Push PlayingState"]
    end
```

**设计要点**：
- 每个UI窗口实现 `IStackState` 接口（Enter/Exit/Update）
- UIManager 是一个 Component，挂在 PlayerController 上
- 切场景时调用 `PopAllStates()` 逐层有序退出
- 常驻 UI（如 Loading 界面）不参与栈管理，单独处理

### 4.4 方案三：分层持久化（大型项目）

```
┌─────────────────────────────────────────────┐
│  持久化层 (GameInstance 管理)                  │
│  ├── Loading UI                              │
│  ├── 全局 Toast/公告                          │
│  └── 跨场景的聊天窗口                          │
├─────────────────────────────────────────────┤
│  场景层 (随 World 销毁)                        │
│  ├── HUD (血条/准星)                          │
│  ├── 功能菜单 (背包/商店)                      │
│  └── 弹窗 (确认框/提示)                        │
└─────────────────────────────────────────────┘
```

**实现方式**：
- 持久化层的 Widget 不通过 `AddToViewport` 添加（或添加到 `GameInstance` 管理的独立 Viewport Overlay）
- 使用 `GameInstance` 子系统持有这些 Widget 的强引用（`UPROPERTY`）
- `GameInstance` 不会随场景切换而销毁，因此其持有的 Widget 也不会被回收

### 4.5 UE 官方推荐的做法（Lyra 示例项目）

Lyra 项目中的 UI 管理策略：

1. **UI 扩展系统（UI Extension）**：通过 `UUIExtensionSubsystem` 管理 UI 的注册/注销
2. **GameFeature 驱动**：每个游戏模式自带自己的 UI 定义，激活 Feature 时注册 UI，停用时注销
3. **明确的 Activation/Deactivation**：
   - 进入模式 → 激活对应 HUD/菜单
   - 离开模式 → 停用对应 UI（而非依赖 GC 销毁）
4. **CommonUI 插件**：使用 `UCommonActivatableWidget` 管理激活/停用生命周期

---

## 五、本项目实际解决方案回顾

### 5.1 问题根源

```
ConnectionService._BackToLoginScene()
  → OpenLevel(LoginScene)
    → UE 销毁所有 Widget
      → 但 Lua 侧的 SetTimer 定时器仍在运行
        → 定时器回调访问已被 GC 回收的 Widget 子控件
          → UnLua 2.2+ 检测到弱引用失效
            → 抛出 "attempt to read property on released object"
```

### 5.2 解决方案

在 `UIManager:OnInit()` 中注册 `SCENE_WILL_CHANGE` 事件：

```lua
function UIManager:OnInit()
    -- ... 其他初始化 ...
    _GDC.EventManager:RegisterEvent(
        _GDC.EventEnum.SCENE_WILL_CHANGE, 
        self, 
        self._OnSceneWillChange
    )
end
```

切场景时统一清理所有窗口：

```lua
function UIManager:CloseAllWindows()
    for name, window in pairs(self.OpenedWindows) do
        if window and window.OnClose then
            local ok, err = pcall(window.OnClose, window)
            if not ok then
                _GDC.Logger.LogError("UIManager", "CloseAllWindows → OnClose 异常, window=" 
                    .. tostring(name) .. " err=" .. tostring(err))
            end
        end
    end
    
    -- 清空所有状态
    self.OpenedWindows = {}
    self._blockingWindowCount = 0
    self._fullScreenWindowCount = 0
    self.Root = nil  -- Root 也将被 UE 销毁，置 nil 让下次 GetOrCreateRoot 重建
end
```

### 5.3 每个窗口的 OnClose 职责

```lua
function SomeWindow:OnClose()
    -- 1. 停止所有定时器
    if self._timer then
        _GDC.TimerManager:ClearTimer(self._timer)
        self._timer = nil
    end
    
    -- 2. 取消事件监听
    _GDC.EventManager:UnregisterEvent(someEvent, self)
    
    -- 3. 清空控件引用（避免后续误访问）
    self._someButton = nil
    self._someText = nil
end
```

---

## 六、最佳实践 Checklist

### 切场景前的 UI 清理

- [ ] 所有打开的窗口是否都实现了 `OnClose` 并停止了定时器？
- [ ] `UIManager` 是否监听了 `SCENE_WILL_CHANGE` 并调用 `CloseAllWindows`？
- [ ] `CloseAllWindows` 中是否用 `pcall` 保护每个 `OnClose`（防止一个窗口异常影响其他窗口清理）？
- [ ] 是否只做逻辑清理而不调用 `RemoveFromParent`（引擎会自动销毁）？
- [ ] 是否将 `Root` 置 nil（让新场景重建 UI 根节点）？

### 避免 "Released Object" 错误

- [ ] 长生命周期的定时器回调中是否访问了 UI 控件？如果是，确保切场景前停止
- [ ] 异步回调（网络/加载）中是否检查了控件有效性再访问？
- [ ] 是否避免长期缓存 `GetWorld()` / `PlayerController` 等场景级对象？
- [ ] 如果确实需要 Lua 侧保持 UObject 存活，是否使用了 `UnLua.Ref()` 并配对释放？

---

## 参考资料

- [UE4 UMG 生命周期](https://www.cnblogs.com/sin998/p/15490311.html) - 详细的生命周期函数调用顺序测试
- [UE Actor Lifecycle 官方文档](https://dev.epicgames.com/documentation/unreal-engine/unreal-engine-actor-lifecycle)
- [UnLua 编程指南 - 引用管理](https://github.com/Tencent/UnLua/blob/master/Docs/CN/UnLua_Programming_Guide.md)
- [UE4 Stack based UI Management](https://www.yuewu.dev/en/posts/ue4-stack-state-based-ui-management)
- [Epic Forums: OpenLevel + UUserWidget 问题](https://forums.unrealengine.com/t/ugameplaystatics-openlevel-uuserwidget-problem/424205)
- 本项目：`Core/场景切换对象池清理指南.md` - 对象池清理的操作指南

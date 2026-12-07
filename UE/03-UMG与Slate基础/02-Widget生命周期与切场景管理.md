# 3.2 Widget 生命周期与切场景管理

> UMG Widget 的“可见生命周期”和“内存生命周期”不是同一条时间线；切场景崩溃和 released object 错误，几乎都来自把两者混为一谈。

## 背景

一个 `UUserWidget` 从 `CreateWidget` 到最终被 GC 回收，会经历创建、上屏、Tick、移除和销毁五个阶段。很多问题只有在切场景时才会暴露：

- `OpenLevel` 之后，旧界面的定时器仍在跑，回调访问子控件时报 `attempt to read property on released object`。
- 界面已经调用 `RemoveFromParent`，但 C++ 或 Lua 仍持有指针，继续访问时行为不可预测。
- `NativeConstruct` 中注册了事件监听，重新打开界面后监听重复注册。
- 切场景时手动逐个 `RemoveFromParent`，结果与引擎的自动清理冲突。

要解决这些问题，需要先明确：哪些调用是确定发生的，哪些只由 GC 调度决定。

## 核心原理

### 生命周期总览

```mermaid
sequenceDiagram
    participant App as 应用层
    participant Widget as UUserWidget
    participant Viewport as UGameViewportClient
    participant GC as UE GC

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

    Note over GC: 对象变为不可达
    GC->>Widget: BeginDestroy()
    GC->>Widget: FinishDestroy()
```

对应的阶段划分：

```text
Create → AddToViewport → Tick → Remove → Destroy
```

### 各阶段函数

| 阶段 | 函数 | 说明 | 调用次数 |
|---|---|---|---|
| 创建 | `Initialize()` | 最早的初始化点，`BindWidget` 在此完成控件绑定；内部用 `bInitialized` 防止重复初始化 | 1 次 |
| 创建 | `NativeOnInitialized()` | 在 `Initialize()` 之后调用，触发蓝图 `OnInitialized`；适合绑定按钮事件 | 1 次 |
| 显示 | `AddToScreen()` | `AddToViewport()` 和 `AddToPlayerScreen()` 的底层入口 | 上屏时 |
| 显示 | `NativePreConstruct()` | Game 和 Editor 都会调用，用于外观预览；可能多次 | 1 次以上 |
| 显示 | `NativeConstruct()` | 调用蓝图 `Construct()`，启动 Tick；Widget 重新上屏时会再次调用 | 1 次以上 |
| 运行 | `NativeTick(DeltaTime)` | 每帧调用，受 Tick 频率和可见性策略影响 | N 次 |
| 移除 | `RemoveFromParent()` | 从父控件或 Viewport 移除 | 每次移除 |
| 移除 | `NativeDestruct()` | 停止输入监听，调用蓝图 `Destruct()`；可能多次 | 1 次以上 |
| GC 销毁 | `BeginDestroy()` | UObject GC 流程第一步，时机不确定 | 1 次 |
| GC 销毁 | `FinishDestroy()` | UObject GC 流程最后一步 | 1 次 |

最关键的一条：**`NativeConstruct` / `NativeDestruct` 是逻辑生命周期，`BeginDestroy` / `FinishDestroy` 是内存生命周期。** 二者之间可能相隔数帧甚至更久。

```text
逻辑生命周期（可预测）
  NativeConstruct  ←──────────────→  NativeDestruct
  可见、可交互、接收 Tick

内存生命周期（依赖 GC）
  CreateWidget  ←──────────────────→  BeginDestroy → FinishDestroy
  UObject 仍可能存在于内存中
```

因此，`NativeDestruct` 之后继续访问控件是危险的：对象可能还没有被 GC，但已经处于“逻辑死亡”状态；等 GC 真正回收后，Lua 侧的弱引用就会失效。

### OpenLevel 的销毁调用链

```mermaid
flowchart TD
    A["UGameplayStatics::OpenLevel()"] --> B["UEngine::Browse() / ServerTravel()"]
    B --> C["UWorld::CleanupWorld()"]
    C --> D["UGameViewportClient::RemoveAllViewportWidgets()"]
    C --> E["销毁所有 Actor"]
    C --> F["销毁 PlayerController"]
    D --> G["逐个 Widget 调用 RemoveFromParent()"]
    G --> H["触发 NativeDestruct()"]
    E --> I["旧 World 标记待 GC"]
    H --> I
    I --> J["未来某个时刻 GC 回收<br/>BeginDestroy()"]
```

源码层面的简化调用链如下（示意）：

```cpp
// 1. OpenLevel 最终进入 UEngine::Browse
UEngine::Browse(FWorldContext& WorldContext, FURL URL, FString& Error);

// 2. Browse 内部清理旧 World
void UWorld::CleanupWorld(bool bSessionEnded, bool bCleanupResources, UWorld* NewWorld)
{
    DestroyWorld(bInformEngineOfWorld);

    if (GameViewportClient)
    {
        GameViewportClient->RemoveAllViewportWidgets();
    }
}

// 3. RemoveAllViewportWidgets 遍历移除
void UGameViewportClient::RemoveAllViewportWidgets()
{
    // 对每个通过 AddToViewport 添加的 Widget 调用 RemoveFromParent，
    // 进而触发 NativeDestruct。
}
```

`OpenLevel` 时各行为的确定性：

| 行为 | 是否发生 | 说明 |
|---|---|---|
| `RemoveFromParent()` | 确定 | 引擎主动移除 Viewport Widget |
| `NativeDestruct()` | 确定 | 由移除流程触发 |
| `BeginDestroy()` | 不确定 | 取决于 GC 调度，可能延迟数帧甚至更久 |
| C++ 指针立即失效 | 不确定 | GC 前内存仍存在，但对象已逻辑死亡 |
| Lua 访问已回收对象时报告 released | 确定（UnLua 2.2+） | 对象被 GC 后，弱引用检测失效并报错 |

### 为什么定时器回调会崩溃

`SetTimer` 的生命周期独立于 Widget。Widget 被移除时，定时器不会自动停止。

```text
Frame N:
  OpenLevel()
    ├─ Widget.NativeDestruct()
    ├─ Widget 从 Viewport 移除
    └─ Lua 定时器仍在运行

Frame N+1:
  定时器回调触发
    ├─ 回调访问 self.xxx（子控件）
    ├─ 子控件已随 Widget 被标记待 GC
    └─ UnLua 2.2+ 检测到 UObject 已释放
         → attempt to read property on released object
```

同类风险还出现在：

- 网络请求的异步回调。
- 资源加载完成回调。
- 延时委托、协程、Promise。
- 缓存的 `World`、`PlayerController`、`GameMode` 等场景级对象。

### UnLua 的引用模型

UnLua 2.2 之前，Lua 持有 UObject 时会通过 `ObjectReferencer` 添加全局强引用，导致 UObject 无法被 GC，容易形成内存泄漏。2.2 之后改为弱引用：

```mermaid
flowchart LR
    subgraph OLD["UnLua 2.2 之前"]
        A1["Lua userdata"] --> B1["ObjectReferencer 强引用"]
        B1 --> C1["UObject 无法回收"]
        C1 --> D1["内存泄漏"]
    end

    subgraph NEW["UnLua 2.2 及以后"]
        A2["Lua userdata"] --> B2["TWeakObjectPtr 弱引用"]
        B2 --> C2["UE GC 正常回收"]
        C2 --> D2["Lua 访问时检测失效"]
        D2 --> E2["抛出 released object"]
    end
```

核心规则：

1. Lua 对 UObject 的引用是弱引用，不会阻止 UE GC。
2. UObject 被回收后，Lua 侧再访问对应 userdata 会触发错误。
3. 错误信息通常为 `attempt to read property on released object`。
4. 这是安全失败，比访问野指针好，但必须在业务层主动避免。

如果确实需要让 UObject 在 Lua 侧保持存活，可选方式：

| 方式 | 示例 | 适用场景 |
|---|---|---|
| `UPROPERTY` 持有 | C++ 或蓝图中声明 `UPROPERTY()` 成员 | 最常规，推荐 |
| `AddToRoot()` | `obj:AddToRoot()` | 需要永久保持的对象，必须配对 `RemoveFromRoot()` |
| `UnLua.Ref()` | `local ref = UnLua.Ref(obj)` | Lua 侧临时保持，需配对释放 |

不能用“缓存引用”解决所有问题。对于 UI，优先做法仍是在切场景前停止定时器、注销事件、清空引用，而不是强行把旧控件留在内存里。

## 用法

### 四种切场景 UI 方案

| 方案 | 核心思路 | 优点 | 缺点 | 典型场景 |
|---|---|---|---|---|
| 事件驱动清理 | 切场景前派发事件，各模块自行清理 | 简单、解耦、改动小 | 依赖每个模块自觉实现 | GoldenCity |
| 栈式 UI 管理 | UIManager 维护栈，切场景时 `PopAll` | 统一管理、有序退出 | 需要重构现有 UI 管理 | Lyra、多数商业项目 |
| 分层持久化 | 常驻 UI 与场景 UI 物理隔离 | 跨场景 UI 无缝 | 架构复杂 | 大型 MMO |
| 全销毁重建 | 切场景时全部销毁，新场景全部重建 | 最简单、无泄漏风险 | 有性能开销、无过渡 | 小型项目 |

#### 方案一：事件驱动清理

```mermaid
sequenceDiagram
    participant CS as ConnectionService
    participant EM as EventManager
    participant UI as UIManager
    participant W as Window
    participant UE as UE Engine

    CS->>EM: Dispatch(SCENE_WILL_CHANGE)
    EM->>UI: _OnSceneWillChange()
    UI->>W: OnClose()
    Note over W: 停定时器 / 注销监听 / 清控件引用
    UI->>UI: 清空 OpenedWindows / 重置计数 / Root = nil
    CS->>UE: OpenLevel(LoginScene)
    UE->>UE: CleanupWorld → 销毁 Widget 与 Actor
```

关键点：

- 在 `OpenLevel` **之前**同步派发事件。
- 每个窗口的 `OnClose` 负责停止定时器、取消事件监听、清空控件引用。
- 不需要主动调用 `RemoveFromParent`，引擎会做。
- 只做逻辑清理，不做物理销毁。
- `Root` 置 `nil`，让新场景重新创建 UI 根节点。

#### 方案二：栈式 UI 管理

```mermaid
flowchart TD
    subgraph STACK["UI 栈"]
        L3["栈顶：弹窗层"]
        L2["菜单层：设置 / 背包 / 商店"]
        L1["HUD 层：血条 / 小地图 / 准星"]
        L0["栈底：PlayingState"]
    end

    S1["PopAllStates()"] --> S2["逐层 Exit()"]
    S2 --> S3["隐藏 HUD"]
    S3 --> S4["OpenLevel"]
    S4 --> S5["新场景 BeginPlay"]
    S5 --> S6["重新 Push PlayingState"]
```

设计要点：

- 每个 UI 窗口实现 `IStackState` 接口，提供 `Enter` / `Exit` / `Update`。
- UIManager 可以是挂在 PlayerController 上的 Component。
- 切场景时逐层有序退出，而不是依赖 GC。
- 常驻 Loading 界面不参与栈管理，单独处理。

#### 方案三：分层持久化

```text
┌─────────────────────────────────────────────┐
│ 持久化层（GameInstance 管理）                 │
│  ├── Loading UI                              │
│  ├── 全局 Toast / 公告                        │
│  └── 跨场景聊天窗口                           │
├─────────────────────────────────────────────┤
│ 场景层（随 World 销毁）                       │
│  ├── HUD（血条 / 准星）                       │
│  ├── 功能菜单（背包 / 商店）                  │
│  └── 弹窗（确认框 / 提示）                    │
└─────────────────────────────────────────────┘
```

实现方式：

- 持久化 Widget 不通过普通 `AddToViewport` 挂到场景 Viewport，或挂到 GameInstance 管理的独立 Overlay。
- GameInstance 用 `UPROPERTY` 强引用这些 Widget。
- GameInstance 不随场景切换销毁，因此其持有的 Widget 也不会被回收。

#### 方案四：全销毁重建

切场景时销毁所有 UI，新场景重新创建。优点是状态简单、泄漏风险低；缺点是首屏开销大，难以做跨场景过渡。适合 UI 数量少、场景切换不频繁的项目。

### GoldenCity 的清理实现

UIManager 在初始化时注册 `SCENE_WILL_CHANGE`：

```lua
function UIManager:OnInit()
    _GDC.EventManager:RegisterEvent(
        _GDC.EventEnum.SCENE_WILL_CHANGE,
        self,
        self._OnSceneWillChange
    )
end
```

切场景时统一关闭所有窗口：

```lua
function UIManager:CloseAllWindows()
    for name, window in pairs(self.OpenedWindows) do
        if window and window.OnClose then
            local ok = pcall(window.OnClose, window)
            if not ok then
                -- 单个窗口清理异常不能阻断其他窗口
            end
        end
    end

    self.OpenedWindows = {}
    self._blockingWindowCount = 0
    self._fullScreenWindowCount = 0
    self.Root = nil
end
```

每个窗口的 `OnClose` 至少负责三件事：

```lua
function SomeWindow:OnClose()
    -- 1. 停止定时器
    if self._timer then
        _GDC.TimerManager:ClearTimer(self._timer)
        self._timer = nil
    end

    -- 2. 注销事件监听
    _GDC.EventManager:UnregisterEvent(someEvent, self)

    -- 3. 清空控件引用
    self._someButton = nil
    self._someText = nil
end
```

`pcall` 的作用是隔离单个窗口的清理异常，避免一个窗口报错导致后续窗口的定时器和监听没有被清理。

## 踩坑排查

### 症状与根因

| 症状 | 根因 | 处理 |
|---|---|---|
| 切场景后报 `released object` | 定时器/异步回调仍在访问旧 Widget | 切场景前停止定时器，回调中校验有效性 |
| 重新打开界面后事件触发两次 | `NativeConstruct` 重复注册监听 | 在 `NativeDestruct` 中注销，或注册前先反注册 |
| 切场景时界面残留 | 手动管理了 Widget，未随 Viewport 清理 | 统一走 UIManager，不保留场景级强引用 |
| 新场景 UI 根节点为空 | 旧 `Root` 仍指向已销毁对象 | 切场景时将 `Root` 置 `nil` |
| 关闭窗口后仍收到网络回调 | 请求回调没有取消 | 关闭时取消请求或设置失效标志 |
| 切场景后旧界面逻辑仍在跑 | 定时器、Ticker、协程未停止 | 在 `OnClose` 中统一清理 |

### 排查顺序

1. 确认报错对象是 Widget 本身，还是 Widget 的子控件。
2. 查该对象的访问路径：Tick、定时器、网络回调、动画回调、委托。
3. 查这些路径是否在 `NativeDestruct` 或 `OnClose` 中被停止。
4. 如果对象是场景级对象（World、PlayerController、GameMode），确认是否被长期缓存。
5. 如果是 UnLua 弱引用问题，确认是否误以为 Lua 引用会阻止 GC。

### 防御性写法

- 异步回调进入业务逻辑前，先判断 UObject 是否有效。
- 不要长期缓存 `GetWorld()` 的返回值；需要时重新获取。
- 定时器句柄必须保存，并在 `OnClose` 中清理。
- 事件监听使用“对象 + 回调”注册时，确保注销使用同一个对象。
- 对可能重复的 `NativeConstruct`，使用幂等初始化或显式的 `bInitialized` 标志。

## 检查清单

- [ ] 所有打开的窗口都实现了 `OnClose` 并停止定时器。
- [ ] UIManager 监听 `SCENE_WILL_CHANGE`，并在 `OpenLevel` 前调用 `CloseAllWindows`。
- [ ] `CloseAllWindows` 使用 `pcall` 隔离单个窗口的清理异常。
- [ ] 切场景时只做逻辑清理，不手动 `RemoveFromParent`。
- [ ] `Root` 在切场景时置 `nil`，新场景可重建。
- [ ] 异步回调和定时器回调访问 UI 前做了有效性检查。
- [ ] 没有长期缓存 World、PlayerController 等场景级对象。
- [ ] 需要 Lua 侧强引用时使用 `UnLua.Ref()` 并配对释放。
- [ ] 多次 `NativeConstruct` 不会造成重复注册或重复创建。
- [ ] 切场景后没有残留的 Ticker、协程或延时委托。

## 相关章节

- [3.1 Slate 与 UMG 框架总览](01-Slate与UMG框架总览.md)：`UObject` 与 `SWidget` 两套生命周期的整体关系。
- [3.3 可见性与输入事件分发](03-可见性与输入事件分发.md)：Widget 已销毁时输入链路会如何表现。
- [3.4 UMG 动画与防闪烁](04-UMG动画与防闪烁.md)：`BP_OnActivated` / `BP_OnDeactivated` 与动画定时器的配合。

## 来源

- `UI_UMG/UE_UI生命周期与切场景管理详解.md`：一、UMG Widget 完整生命周期；二、OpenLevel 切场景时 Widget 被销毁的机制；三、UnLua 中 released object；四、业界主流切场景 UI 管理方案；五、本项目实际解决方案；六、最佳实践 Checklist。
- `test.md`：二、控件生命周期时序图。

# UMG左键拖拽滚动与Slate自定义控件开发指南

在 Unreal Engine (UE) 的 UI 开发中，实现流畅的触控/鼠标左键拖拽滚动（Drag to Scroll）是移动端项目以及类移动端操作习惯的 PC 端项目的核心需求。本文将深入剖析 **UMG 按钮事件拦截机制**、**ScrollBox 与 ListView 左键拖拽原理**、以及 **Slate 与 UMG 的继承扩展架构**，并提供规范的配置指引与技术解析。

---

## 1. 背景知识与核心痛点

### 1.1 默认机制与平台差异
1. **移动端触控**：虚幻引擎原生支持通过手指在屏幕上拖拽（Touch Event）来滚动 `ScrollBox` 和 `ListView`。
2. **PC端鼠标**：在 PC 端，Slate 默认**只支持通过鼠标右键拖拽**或**滚轮**滚动列表，鼠标左键默认仅作为“点击/选择”交互。
3. **老旧规避方案的副作用**：
   * 很多开发者为了在 PC 浏览器或编辑器中测试左键拖拽，会在 **Project Settings -> Input -> Mouse Properties** 中勾选 **`Use Mouse for Touch`（鼠标用于触控）**。
   * **严重副作用**：这会将全局的鼠标左键点击强制转换为触控事件（Touch Event），导致整个项目的 **Hover（悬停）效果失效、Cursor（鼠标指针样式）显示异常、Tooltip（工具提示）无法触发**。因此，在正式 PC/跨平台项目中**严禁开启此全局选项**。
4. **推荐方案（C++ 扩展 Slate 控件）**：
   * 在 Slate 层面直接继承 `SListView` 或 `SScrollBox`，重写其鼠标输入事件处理，在保持鼠标属性完整的同时，将左键拖拽动作直接转化为滚动位移。这就是项目中 `SDragListView` 与 `UDragListView` 的实现原理。

---

## 2. 为什么子 Item 中的所有 Button 必须设置 Touch/Click Method？

在滚动列表中，列表项（Entry Item）通常包含可点击的 Button。默认配置下，**用户只要按在按钮上拖动，列表就无法滚动**。这是由 Slate 的事件分发与拦截机制决定的。

### 2.1 事件拦截机制（Bubbling & Consumption）
Slate 采用冒泡（Bubbling）事件分发机制。当鼠标左键按下时，事件自下而上（自子节点向父节点）传递。
* **默认的 Button 点击行为 (`Down and Up`)**：
  * 当用户在按钮区域**按下**鼠标或手指（Mouse Down / Touch Started）的一瞬间，按钮便立刻认定可能有点击意图，直接**消耗（Consume）**了该事件并返回 `FReply::Handled()`。
  * 由于事件被按钮提前拦截，外层的滚动容器（如 `SDragListView` 或 `SScrollBox`）**完全收不到鼠标按下事件**，因此无法捕获鼠标，拖拽手势彻底失效。

### 2.2 解决方案：精密控制点击与触控方式
为了让拖拽手势能顺利穿透按钮传递给滚动容器，必须修改子 Item 中所有 Button 控件的交互属性：

| 属性名 | 默认值 | 推荐修改值 | 深入原理说明 |
| :--- | :--- | :--- | :--- |
| **Click Method** *(点击方式)* | `Down and Up` | **`Precise Click`** (精确点击) | **按下不拦截**：在按下时（Down）不立即消耗输入事件，而是等待释放（Up）。如果在按下和释放之间发生了移动（MouseMove），事件将被父级滚动容器捕获并触发拖拽滚动；若原地释放则触发按钮 Click。 |
| **Touch Method** *(触控方式)* | `Down and Up` | **`Precise Tap`** (精确轻击) | **移动端/触控板适配**：手指按下时不触发按钮交互，由父级滚动容器优先监测手势。若滑动超出阈值则判定为列表滚动；若没有位移且手指抬起，则判定为轻击（Tap）触发按钮点击。 |

#### 🛠️ 编辑器中逐步操作指南：
1. 打开列表项 Entry Item 对应的 **UMG Widget Blueprint**。
2. 选中界面层级中的 **Button 控件**（确保子条目中的**所有** Button 都经过此设置）。
3. 在右侧 **Details（细节）面板** 中找到 **Interaction（交互）** 分类。
4. 展开高级属性，将 **`Click Method`** 修改为 **`Precise Click`**。
5. 将 **`Touch Method`** 修改为 **`Precise Tap`**。
6. 编译并保存。

```
[UMG Designer]
└─ Widget_ListEntry (UserWidget)
   └─ MyButton (Button)
      └─ Details Panel -> Interaction -> Click Method: Precise Click
                                      -> Touch Method: Precise Tap
```

---

## 3. ScrollBox 与 ListView 如何实现左键拖拽

### 3.1 核心状态机与事件流
无论是 `ScrollBox` 还是 `ListView`，在 Slate 底层要判定并执行拖拽滚动，主要依赖以下五个核心鼠标事件重写：

```
       [ 鼠标左键按下 ]
              │
              ▼
    OnPreviewMouseButtonDown() ───► 记录初始坐标 LeftMouseDownScreenPos
              │                     重置 AmountScrolledWhileLeftMouseDown = 0
              ▼
        [ 鼠标移动 ]
              │
              ▼
          OnMouseMove() ──────────► 计算当前帧移动量 CursorDelta
              │                     若累计位移量 >= DragTriggerDistance：
              │                       1. CaptureMouse() 捕获鼠标
              │                       2. RegisterActiveTimer() 注册惯性滚动定时器
              │                       3. ScrollBy() 移动列表
              ▼
       [ 鼠标左键抬起 ]
              │
              ▼
         OnMouseButtonUp() ───────► 若处于拖拽中：ReleaseMouseCapture()
                                    保持定时器运行，进入惯性衰减阶段
```

### 3.2 核心方法剖析（以 `SDragListView` 为例）

1. **`OnPreviewMouseButtonDown`（预留按下监听）**：
   在子控件（如 Button）开始消费前，父控件可以通过 `Preview` 阶段事件提前获取鼠标状态，并初始化按下坐标及清空累计位移：
   ```cpp
   virtual FReply OnPreviewMouseButtonDown(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
   {
       if (bAllowLeftClickDragScrolling && MouseEvent.GetEffectingButton() == EKeys::LeftMouseButton && !MouseEvent.IsTouchEvent())
       {
           bLeftMouseButtonDownForScroll = true;
           AmountScrolledWhileLeftMouseDown = 0.f;
           LeftMouseDownScreenPos = MouseEvent.GetScreenSpacePosition();
           this->EndInertialScrolling(true); // 停止上一次未结束的惯性滚动
       }
       return SListView<ItemType>::OnPreviewMouseButtonDown(MyGeometry, MouseEvent);
   }
   ```

2. **`OnMouseMove`（移动与拖拽判定）**：
   当按下状态下鼠标移动，若移动距离超过了 Slate 全局定义的触发阈值 `FSlateApplication::Get().GetDragTriggerDistance()`，则判定为拖拽并**捕获鼠标（Capture Mouse）**，阻止事件穿透到外部：
   ```cpp
   virtual FReply OnMouseMove(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
   {
       if (bAllowLeftClickDragScrolling && bLeftMouseButtonDownForScroll && MouseEvent.IsMouseButtonDown(EKeys::LeftMouseButton))
       {
           FTableViewDimensions CursorDeltaDimensions(this->Orientation, MouseEvent.GetCursorDelta());
           CursorDeltaDimensions.LineAxis = 0.f;

           const float ScrollByAmount = CursorDeltaDimensions.ScrollAxis / MyGeometry.Scale;
           AmountScrolledWhileLeftMouseDown += FMath::Abs(ScrollByAmount);

           if (IsLeftClickDragScrolling()) // 位移量超过阈值，开始拖动
           {
               if (!this->bIsScrollingActiveTimerRegistered)
               {
                   this->bIsScrollingActiveTimerRegistered = true;
                   // 注册 ActiveTimer 实现高帧率平滑滚动与惯性
                   this->RegisterActiveTimer(0.f, FWidgetActiveTimerDelegate::CreateSP(this, &SDragListView::UpdateInertialScrollProxy));
               }

               this->TickScrollDelta -= ScrollByAmount;
               this->ScrollBy(MyGeometry, -ScrollByAmount, this->AllowOverscroll); // 执行滚动

               FReply Reply = FReply::Handled();
               if (!this->HasMouseCapture())
               {
                   Reply.CaptureMouse(this->AsShared()); // 捕获鼠标，移出列表外也能继续拖拽
               }
               return Reply;
           }
       }
       return SListView<ItemType>::OnMouseMove(MyGeometry, MouseEvent);
   }
   ```

3. **`OnMouseButtonUp`（释放与惯性激活）**：
   抬起鼠标时，释放捕获，如果此前判定为拖拽，则返回 `FReply::Handled()`，不触发子 Item 的常规点击：
   ```cpp
   virtual FReply OnMouseButtonUp(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
   {
       if (bAllowLeftClickDragScrolling && MouseEvent.GetEffectingButton() == EKeys::LeftMouseButton && bLeftMouseButtonDownForScroll)
       {
           bLeftMouseButtonDownForScroll = false;
           if (IsLeftClickDragScrolling())
           {
               // 释放鼠标捕获，让 ActiveTimer 自动平滑衰减，产生漂亮的物理滑动阻尼感
               FReply Reply = FReply::Handled().ReleaseMouseCapture();
               AmountScrolledWhileLeftMouseDown = 0.f;
               return Reply;
           }
           AmountScrolledWhileLeftMouseDown = 0.f;
       }
       return SListView<ItemType>::OnMouseButtonUp(MyGeometry, MouseEvent);
   }
   ```

---

## 4. Slate 与 UMG 控件之间的架构关系

虚幻引擎的 UI 系统分为两层：
1. **Slate**（C++ UI 框架）：负责底层的实际渲染、窗口管理、输入事件处理，运行在独立于 UObject 的共享指针（Shared Pointer）体系下。
2. **UMG**（Unreal Motion Graphics，蓝图可视层）：是 Slate 的外壳包装（Wrapper），继承自 `UWidget`（即 UObject 体系），方便美术和策划在编辑器中拼装和在蓝图/Lua 中进行逻辑调用。

### 4.1 类层级关系（UWidget 与 SWidget）

```
[UMG 层 (UObject)]                           [Slate 层 (Declarative C++)]
  UWidget (基类)                               SWidget (基类)
    ▲                                            ▲
    │                                            │
  UListView (封装列表通用属性)                   STableViewBase (表格视图基类)
    ▲                                            ▲
    │                                            │
  UDragListView (暴露蓝图配置)                  SListView<T> (支持模板的数据列表)
    │                                            ▲
    │ (通过 RebuildListWidget 实例化并持有)      │
    └────────────────────────────────────────────► SDragListView<T> (自定义左键拖拽)
```

### 4.2 关键生命周期方法与原理

#### 1. `RebuildWidget` 与 `RebuildListWidget`
在 UMG 初始化或者属性重建时，会调用 `RebuildWidget()`。
对于列表控件，`UListView::RebuildWidget()` 内部会调用 `RebuildListWidget()`。我们需要在此处实例化我们自定义的 Slate 控件（`SDragListView`），并将 UMG 层配置的参数同步进去：

```cpp
// UDragListView.cpp
TSharedRef<STableViewBase> UDragListView::RebuildListWidget()
{
    // 实例化底层的自定义 SDragListView，模板参数 UObject* 代表列表项数据类型
    TSharedRef<SDragListView<UObject*>> DragListView = ConstructListView<SDragListView>();
    
    // 将 UMG 面板配置的拖拽开关传递给 Slate
    DragListView->SetLeftClickDragScrollEnabled(bEnableLeftClickDragScroll);
    
    return DragListView;
}
```

#### 2. `MyListView` 指针的作用
`UListView` 基类中声明并维护了底层 Slate 对象的指针：
```cpp
TSharedPtr<SListView<UObject*>> MyListView;
```
由于 `SDragListView<UObject*>` 继承自 `SListView<UObject*>`，所以它能无缝赋值给 `MyListView`。基类 `UListView` 的其他属性设置（如 EntryWidgetClass、Orientation等）和数据驱动函数（如 `SetListItems`）能够直接、安全地应用到我们的 `SDragListView` 上，不需要我们重复编写基础同步代码。

---

## 5. SDragTileView：TileView 的左键拖拽滚动实现（Tunnel 拦截 + 点击回放策略）

### 5.1 背景：为什么 TileView 需要不同于 ListView 的策略

`SDragListView`（第3节）的策略是在 `OnPreviewMouseButtonDown` 中**仅记录状态但不拦截**，让事件继续传递给子控件（`STableRow`），然后在 `OnMouseMove` 中判断是否超过拖拽阈值再 `CaptureMouse`。

**TileView 场景的问题**：当 TileView 中的子 Item（`STableRow`）内部包含 Button 或其他交互控件，且这些控件的 `Click Method` 设为 `Down and Up`（默认值）时，子控件会在 `OnMouseButtonDown` 中立即 `CaptureMouse` 并消耗事件。此时即使外层在 `OnMouseMove` 中想要接管，也已经晚了——**鼠标捕获权已被子控件抢占**。

`SDragTileView` 使用了更激进的策略：**在 Tunnel 阶段（`OnPreviewMouseButtonDown`）就立即 `CaptureMouse`，完全阻止事件到达子控件**。如果最终判定为"普通点击"而非拖拽，则**手动重新路由（Replay）**整个点击事件序列给子控件。

### 5.2 SDragTileView 与 SDragListView 策略对比

| 维度 | SDragListView（延迟捕获） | SDragTileView（Tunnel 立即捕获） |
|:---|:---|:---|
| **拦截时机** | `OnPreviewMouseButtonDown` 仅记录状态，不拦截 | `OnPreviewMouseButtonDown` 立即 `FReply::Handled().CaptureMouse()` |
| **子控件是否接收 Down 事件** | ✅ 子控件正常收到 Down | ❌ 事件被父控件完全阻断 |
| **拖拽判定位置** | `OnMouseMove` 中判定后 CaptureMouse | `OnMouseMove` 中判定（已经持有Capture） |
| **非拖拽点击处理** | 子控件已经收到 Down，松手时正常触发 | 需要手动**重放（Replay）** Down + Up 事件 |
| **对子控件 Click Method 的依赖** | 需要子控件设为 `Precise Click` | **无依赖**，子控件可使用任意 Click Method |
| **适用场景** | 子 Item 交互控件已统一配置 Precise Click | 子 Item 内部控件配置不受控或无法修改 |

### 5.3 完整类继承关系图

```mermaid
classDiagram
    direction LR

    class SWidget {
        <<Slate 所有控件基类>>
        +OnPreviewMouseButtonDown()
        +OnMouseButtonDown()
        +OnMouseMove()
        +OnMouseButtonUp()
        +OnMouseLeave()
        +OnMouseCaptureLost()
        +HasMouseCapture() bool
        +AsShared() TSharedRef
    }

    class STableViewBase {
        <<表格/列表视图基类>>
        #ScrollBy()
        #EndInertialScrolling()
        #UpdateInertialScroll()
        #TickScrollDelta : float
        #AllowOverscroll : EAllowOverscroll
        #bIsScrollingActiveTimerRegistered : bool
        #ScrollBar : TSharedPtr~SScrollBar~
        #Orientation : EOrientation
    }

    class SListView~T~ {
        <<模板化单列列表>>
    }

    class STileView~T~ {
        <<模板化网格瓦片视图>>
        +Construct()
    }

    class SDragTileView~T~ {
        <<自定义：左键拖拽滚动 TileView>>
        -bAllowLeftClickDragScrolling : bool
        -bLeftMouseButtonDownForScroll : bool
        -bDragScrolling : bool
        -bReplayingClick : bool
        -AmountScrolledWhileLeftMouseDown : float
        -CachedMouseDownGeometry : FGeometry
        -CachedMouseDownEvent : FPointerEvent
        +SetLeftClickDragScrollEnabled()
        +IsLeftClickDragScrollEnabled() bool
        -IsLeftClickDragScrolling() bool
        -UpdateInertialScrollProxy()
    }

    SWidget <|-- STableViewBase
    STableViewBase <|-- SListView
    SListView <|-- STileView
    STileView <|-- SDragTileView
```

> **STileView 与 SListView 的区别**：`SListView` 按单列排列 Item，`STileView` 在此基础上沿"行轴"（LineAxis）并排多个 Item 形成网格。但它们共享相同的滚动基础设施（`STableViewBase`），因此拖拽滚动的核心逻辑可以复用。

### 5.4 事件流时序图

```mermaid
sequenceDiagram
    participant User as 用户鼠标操作
    participant Slate as FSlateApplication
    participant DTV as SDragTileView
    participant Row as STableRow / Button

    Note over User,Row: === 场景A：拖拽滚动 ===
    User->>Slate: 鼠标左键按下
    Slate->>DTV: OnPreviewMouseButtonDown (Tunnel)
    DTV->>DTV: 记录状态 + CaptureMouse
    DTV-->>Slate: FReply::Handled() [阻断事件]
    Note over Row: ❌ 子控件未收到任何事件

    User->>Slate: 鼠标移动 (超过阈值)
    Slate->>DTV: OnMouseMove
    DTV->>DTV: bDragScrolling = true
    DTV->>DTV: ScrollBy() 执行滚动
    DTV->>DTV: RegisterActiveTimer (惯性)

    User->>Slate: 鼠标左键抬起
    Slate->>DTV: OnMouseButtonUp
    DTV->>DTV: ReleaseMouseCapture
    Note over DTV: 惯性滚动 ActiveTimer 继续运行

    Note over User,Row: === 场景B：普通点击（未超过阈值）===
    User->>Slate: 鼠标左键按下
    Slate->>DTV: OnPreviewMouseButtonDown (Tunnel)
    DTV->>DTV: 记录状态 + 缓存事件 + CaptureMouse
    DTV-->>Slate: FReply::Handled()

    User->>Slate: 鼠标左键抬起 (几乎没移动)
    Slate->>DTV: OnMouseButtonUp
    DTV->>DTV: ReleaseAllPointerCapture()
    DTV->>Slate: LocateWindowUnderMouse() → FWidgetPath
    DTV->>DTV: bReplayingClick = true
    DTV->>Slate: RoutePointerDownEvent(WidgetPath, CachedEvent)
    Slate->>Row: OnPreviewMouseButtonDown → OnMouseButtonDown
    DTV->>Slate: RoutePointerUpEvent(WidgetPath, MouseEvent)
    Slate->>Row: OnMouseButtonUp → 触发点击/选择
    DTV->>DTV: bReplayingClick = false
```

### 5.5 关键 API 详解

#### 5.5.1 `OnPreviewMouseButtonDown`（Tunnel 阶段事件）

```cpp
virtual FReply OnPreviewMouseButtonDown(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
```

**背景知识**：

Slate 的事件分发采用两阶段模型，借鉴自 W3C DOM 事件模型：

| 阶段 | 名称 | 方向 | 对应方法 |
|:---|:---|:---|:---|
| 第1阶段 | **Tunnel（隧穿/捕获）** | 根 → 叶（从最外层父控件向最内层子控件） | `OnPreviewMouseButtonDown` |
| 第2阶段 | **Bubble（冒泡）** | 叶 → 根（从最内层子控件向最外层父控件） | `OnMouseButtonDown` |

- **Tunnel 阶段先执行**：当鼠标按下时，Slate 先沿 `FWidgetPath` 从根到叶依次调用每个控件的 `OnPreviewMouseButtonDown`。
- **可以提前拦截**：如果某个父控件在 Tunnel 阶段返回 `FReply::Handled()`，事件就不再继续传递，后续子控件的 Tunnel 和 Bubble 阶段都不会执行。
- **SDragTileView 的用法**：在 Tunnel 阶段就返回 `FReply::Handled().CaptureMouse(this->AsShared())`，确保子控件（如 Button、STableRow）完全不知道鼠标按下发生了。

#### 5.5.2 `FReply::Handled().CaptureMouse()`

```cpp
FReply::Handled().CaptureMouse(this->AsShared())
```

**背景知识**：

- `CaptureMouse` 将鼠标事件"锁定"到指定的控件。此后，无论鼠标移动到屏幕任何位置，所有鼠标事件（Move、Up 等）都只会发送给持有捕获权的控件。
- 这是实现"拖拽"操作的基础——按下后即使鼠标移出控件范围，仍能收到 Move 和 Up 事件。
- **只能有一个控件持有捕获权**：如果子控件先 `CaptureMouse`，父控件就无法再抢夺。因此 SDragTileView 必须在 Tunnel 阶段（子控件收到事件之前）抢先捕获。

#### 5.5.3 `FSlateApplication::LocateWindowUnderMouse()`

```cpp
FWidgetPath LocateWindowUnderMouse(
    FVector2D ScreenspaceMouseCoordinate,
    const TArray<TSharedRef<SWindow>>& Windows,
    bool bIgnoreEnabledStatus = false,
    int32 UserIndex = INDEX_NONE
);
```

**背景知识**：

- 根据**屏幕坐标**对所有顶层窗口进行 **hit-test**（空间网格碰撞检测），找到鼠标下方的完整控件链路，返回 `FWidgetPath`。
- `FWidgetPath` 是一个从 `SWindow`（根）到目标叶子控件的有序数组，每个节点都携带了对应的 `FGeometry`（几何变换）信息。
- **为什么不能用 `GeneratePathToWidgetUnchecked`**：该方法只是从指定控件反向爬到根节点构造路径，但**不会填充** `FSlateUser` 中的 `VirtualPointerPositions` 数据。当后续 `RoutePointerDownEvent` 遍历路径节点生成每个节点的局部鼠标坐标时，会访问空的 `VirtualPointerPositions` 数组导致**越界崩溃（Index out of bounds）**。
- `LocateWindowUnderMouse` 内部会正确更新 `FSlateUser` 的 `PointerPosition` 和 `VirtualPointerPositions`，保证后续路由 API 能正常工作。

#### 5.5.4 `FSlateApplication::RoutePointerDownEvent()` / `RoutePointerUpEvent()`

```cpp
FReply RoutePointerDownEvent(const FWidgetPath& WidgetsUnderPointer, const FPointerEvent& PointerEvent);
FReply RoutePointerUpEvent(const FWidgetPath& WidgetsUnderPointer, const FPointerEvent& PointerEvent);
```

**背景知识**：

- 这是 `FSlateApplication` 内部处理鼠标按下/弹起的核心入口函数。正常流程中由 Slate 的 `ProcessMouseButtonDownEvent` 自动调用。
- `RoutePointerDownEvent` 会：
  1. 沿 `FWidgetPath` **从根到叶**执行 Tunnel 阶段（调用每个控件的 `OnPreviewMouseButtonDown`）
  2. 如果 Tunnel 未拦截，沿 `FWidgetPath` **从叶到根**执行 Bubble 阶段（调用 `OnMouseButtonDown`）
  3. 处理 `FReply` 中的 `CaptureMouse`、`SetUserFocus` 等附加指令
- **SDragTileView 中的用途**：当判定为"普通点击"时，手动调用这两个函数重新走完整个事件路由流程，让子控件（Button / STableRow）的选中和点击逻辑正常触发——等效于"模拟了一次完整的鼠标点击"。

#### 5.5.5 `FSlateApplication::GetDragTriggerDistance()`

```cpp
float FSlateApplication::GetDragTriggerDistance() const;
```

**背景知识**：

- 返回 Slate 全局的拖拽触发距离阈值（单位：像素），默认值为 **5 像素**（可通过 `FSlateApplication::SetDragTriggerDistance` 修改）。
- SDragTileView 用 `AmountScrolledWhileLeftMouseDown >= GetDragTriggerDistance()` 来区分"拖拽"和"普通点击"。
- 该阈值过小会导致手指微颤被误判为拖拽（无法点击 Item），过大则会导致滑动响应延迟。

#### 5.5.6 `STableViewBase::ScrollBy()` / `EndInertialScrolling()`

```cpp
float ScrollBy(const FGeometry& MyGeometry, float ScrollByAmountInSlateUnits, EAllowOverscroll InOverscroll);
void EndInertialScrolling(bool bTerminate);
```

**背景知识**：

- `ScrollBy`：以 Slate 单位偏移量滚动列表内容。正值向下/向右，负值向上/向左（与鼠标移动方向相反时产生自然的拖拽感）。
- `EndInertialScrolling(true)`：立即终止当前正在运行的惯性滚动动画。在新的拖拽开始时调用，避免上一次惯性滚动和新拖拽叠加导致列表"抖动"。

#### 5.5.7 `RegisterActiveTimer()` 与惯性滚动

```cpp
this->RegisterActiveTimer(0.f, FWidgetActiveTimerDelegate::CreateSP(this, &SDragTileView::UpdateInertialScrollProxy));
```

**背景知识**：

- `RegisterActiveTimer` 注册一个每帧回调的定时器，即使控件不处于 Visible 或不接收输入时也能持续执行。
- 用于实现**惯性滚动（Inertial Scrolling）**：松手后列表不会立即停止，而是根据最后的速度进行物理衰减，产生类似 iOS 的"弹性滑动"效果。
- `UpdateInertialScroll` 是 `STableViewBase` 的 `protected` 成员函数，`SDragTileView` 通过 `UpdateInertialScrollProxy` 转发调用来绕过访问限制。

#### 5.5.8 `FTableViewDimensions`

```cpp
FTableViewDimensions CursorDeltaDimensions(this->Orientation, MouseEvent.GetCursorDelta());
CursorDeltaDimensions.LineAxis = 0.f;
const float ScrollByAmount = CursorDeltaDimensions.ScrollAxis / MyGeometry.Scale;
```

**背景知识**：

- `FTableViewDimensions` 是引擎的一个辅助结构，将二维向量按照列表的 `Orientation`（方向）拆分为两个分量：
  - `ScrollAxis`：滚动方向上的分量（垂直列表 = Y轴，水平列表 = X轴）
  - `LineAxis`：行排列方向上的分量（TileView 特有——一行中多个 Item 排列的方向）
- 将 `LineAxis` 置零后，只取滚动方向上的移动距离作为滚动偏移量，忽略与滚动方向垂直的手指移动。
- 除以 `MyGeometry.Scale` 将屏幕像素转换为 Slate 逻辑单位，适配 DPI 缩放。

#### 5.5.9 `bReplayingClick` 防递归标志

```cpp
if (bAllowLeftClickDragScrolling && !bReplayingClick && ...)
```

**背景知识**：

- 当通过 `RoutePointerDownEvent` 重放点击时，事件会再次经过 Tunnel 阶段，重新触发 `SDragTileView::OnPreviewMouseButtonDown`。
- 如果没有 `bReplayingClick` 标志保护，就会再次捕获鼠标、缓存事件，进入无限递归。
- 该标志确保重放期间的 Tunnel 回调直接透传给父类，不执行拦截逻辑。

### 5.6 完整源码（带详细注释）

```cpp
// SDragTileView.h - 支持左键拖拽滚动的 STileView 子类
template <typename ItemType>
class SDragTileView : public STileView<ItemType>
{
public:
    using STileView<ItemType>::Construct;

    /** 运行时开关，可动态启用/禁用左键拖拽 */
    void SetLeftClickDragScrollEnabled(bool bEnabled) { bAllowLeftClickDragScrolling = bEnabled; }
    bool IsLeftClickDragScrollEnabled() const { return bAllowLeftClickDragScrolling; }

protected:
    // ======= Tunnel 阶段：立即拦截左键按下 =======
    virtual FReply OnPreviewMouseButtonDown(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
    {
        if (bAllowLeftClickDragScrolling && !bReplayingClick
            && MouseEvent.GetEffectingButton() == EKeys::LeftMouseButton && !MouseEvent.IsTouchEvent())
        {
            bLeftMouseButtonDownForScroll = true;
            bDragScrolling = false;
            AmountScrolledWhileLeftMouseDown = 0.f;

            // 缓存按下事件，松手时可能需要回放
            CachedMouseDownGeometry = MyGeometry;
            CachedMouseDownEvent = MouseEvent;

            // 停止可能还在运行的上一次惯性滚动
            this->EndInertialScrolling(true);

            // Handled + CaptureMouse = 完全阻止事件到达子控件
            return FReply::Handled().CaptureMouse(this->AsShared());
        }
        return STileView<ItemType>::OnPreviewMouseButtonDown(MyGeometry, MouseEvent);
    }

    // ======= Bubble 阶段：左键按下已处理，直接消耗 =======
    virtual FReply OnMouseButtonDown(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
    {
        if (bAllowLeftClickDragScrolling && bLeftMouseButtonDownForScroll && !bReplayingClick
            && MouseEvent.GetEffectingButton() == EKeys::LeftMouseButton && !MouseEvent.IsTouchEvent())
        {
            return FReply::Handled();
        }
        return STileView<ItemType>::OnMouseButtonDown(MyGeometry, MouseEvent);
    }

    // ======= 鼠标移动：累积距离 + 判定拖拽 =======
    virtual FReply OnMouseMove(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
    {
        if (bAllowLeftClickDragScrolling && bLeftMouseButtonDownForScroll
            && MouseEvent.IsMouseButtonDown(EKeys::LeftMouseButton) && !MouseEvent.IsTouchEvent())
        {
            // 将光标增量拆分为滚动轴和行轴
            FTableViewDimensions CursorDeltaDimensions(this->Orientation, MouseEvent.GetCursorDelta());
            CursorDeltaDimensions.LineAxis = 0.f; // 忽略非滚动方向的移动

            const float ScrollByAmount = CursorDeltaDimensions.ScrollAxis / MyGeometry.Scale;
            AmountScrolledWhileLeftMouseDown += FMath::Abs(ScrollByAmount);

            if (IsLeftClickDragScrolling()) // 超过阈值 → 滚动
            {
                bDragScrolling = true;

                // 注册惯性滚动定时器（仅一次）
                if (!this->bIsScrollingActiveTimerRegistered)
                {
                    this->bIsScrollingActiveTimerRegistered = true;
                    this->RegisterActiveTimer(0.f,
                        FWidgetActiveTimerDelegate::CreateSP(this, &SDragTileView::UpdateInertialScrollProxy));
                }

                this->TickScrollDelta -= ScrollByAmount;
                this->ScrollBy(MyGeometry, -ScrollByAmount, this->AllowOverscroll);
                return FReply::Handled();
            }
            return FReply::Handled(); // 未超阈值，继续等待
        }
        return STileView<ItemType>::OnMouseMove(MyGeometry, MouseEvent);
    }

    // ======= 鼠标抬起：拖拽释放 or 回放点击 =======
    virtual FReply OnMouseButtonUp(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
    {
        if (bAllowLeftClickDragScrolling && MouseEvent.GetEffectingButton() == EKeys::LeftMouseButton
            && bLeftMouseButtonDownForScroll)
        {
            bLeftMouseButtonDownForScroll = false;

            if (bDragScrolling)
            {
                // 正在拖拽 → 释放捕获，让惯性继续
                bDragScrolling = false;
                AmountScrolledWhileLeftMouseDown = 0.f;
                return FReply::Handled().ReleaseMouseCapture();
            }

            // 未拖拽 → 回放点击事件
            AmountScrolledWhileLeftMouseDown = 0.f;
            FSlateApplication& SlateApp = FSlateApplication::Get();
            SlateApp.ReleaseAllPointerCapture();

            // 通过 hit-test 获取完整 WidgetPath（而非 GeneratePathToWidgetUnchecked）
            FWidgetPath WidgetPath = SlateApp.LocateWindowUnderMouse(
                CachedMouseDownEvent.GetScreenSpacePosition(),
                SlateApp.GetInteractiveTopLevelWindows(),
                false,
                CachedMouseDownEvent.GetUserIndex());

            if (WidgetPath.IsValid())
            {
                bReplayingClick = true; // 防止 Tunnel 回调递归拦截
                SlateApp.RoutePointerDownEvent(WidgetPath, CachedMouseDownEvent);
                SlateApp.RoutePointerUpEvent(WidgetPath, MouseEvent);
                bReplayingClick = false;
            }
            return FReply::Handled();
        }
        return STileView<ItemType>::OnMouseButtonUp(MyGeometry, MouseEvent);
    }

    // ======= 异常处理：鼠标离开 / 捕获丢失 =======
    virtual void OnMouseLeave(const FPointerEvent& MouseEvent) override { /* 重置状态 */ }
    virtual void OnMouseCaptureLost(const FCaptureLostEvent& CaptureLostEvent) override { /* 重置状态 */ }
};
```

### 5.7 关键坑点：`GeneratePathToWidgetUnchecked` 导致越界崩溃

#### 问题现象
使用 `GeneratePathToWidgetUnchecked` 获取 `FWidgetPath` 后调用 `RoutePointerDownEvent`，在运行时触发 **Array index out of bounds** 崩溃。

#### 根因分析

```
GeneratePathToWidgetUnchecked(this->AsShared(), WidgetPath)
    → 仅通过 Parent 指针链反向构造路径
    → 不执行 hit-test
    → 不更新 FSlateUser::VirtualPointerPositions

RoutePointerDownEvent(WidgetPath, Event)
    → 内部遍历 WidgetPath 的每个节点
    → 对每个节点调用 TranslateMouseCoordinateForCustomHitTestChild
    → 需要访问 VirtualPointerPositions[UserIndex]
    → 数组为空 → 越界崩溃！
```

#### 解决方案

改用 `LocateWindowUnderMouse`，它执行完整的 hit-test 流程：
1. 遍历所有顶层窗口，找到包含目标坐标的窗口
2. 在该窗口的 HitTest Grid 中搜索目标控件
3. 构造从根到叶的完整 `FWidgetPath`
4. **更新 `FSlateUser` 的 `PointerPosition` 和 `VirtualPointerPositions`**

这确保后续 `RoutePointerDownEvent` 能正确为路径中每个节点计算局部坐标。

---

## 6. SDragScrollBox：SScrollBox 的左键拖拽滚动实现

### 6.1 背景：为什么 SScrollBox 需要单独的子类

`SDragListView` / `SDragTileView` 都继承自 `STableViewBase` 体系，可以直接复用基类的 `InertialScrollManager`、`ScrollBy`、`EndInertialScrolling`、`TickScrollDelta` 等成员（在基类中是 `protected`）。

但 `SScrollBox`（普通滚动容器，不带数据驱动的 ListItems）走的是**完全独立的代码路径**：
- `SScrollBox::ScrollBy` 是 `private`，子类**无法直接调用**。
- `SScrollBox::CanUseInertialScroll` 也是 `private`。
- `SScrollBox::DesiredScrollOffset` 同样是 `private`。
- `SScrollBox::BeginInertialScrolling` / `EndInertialScrolling` 虽然存在，但只为右键拖与触摸拖服务。

**结论**：`SDragScrollBox` 在子类里**复刻**了基类的关键私有逻辑（`ScrollByLocal`、`CanUseInertialScrollLocal`、`GetScrollComponentInDirection`），通过公开/protected 成员（`GetScrollOffset`、`SetScrollOffset`、`Overscroll`、`InertialScrollManager`、`ScrollPanel`、`Orientation`）间接达成相同效果。

### 6.2 残余速度 Bug 的根因

在按 `SListView` 的实现思路最初做了一版 `SDragScrollBox` 后，发现一个明显的 bug：
> **拖动到一半，鼠标停下不动一会儿再松手，列表还会按之前的速度继续滚一段。**

复现路径：
1. 用户左键按下 → 开始拖动 → 鼠标累计移动了 200 px。
2. 用户**鼠标停在原地约 50 ms** 不动。
3. 用户松开左键。
4. ❌ 列表竟然继续以拖动时的速度惯性滚动 → 用户感知"延迟"或"鬼滚动"。

根因（对照 `FInertialScrollManager::AddScrollSample`）：
```
样本采样窗口 SampleTimeout = 0.1 秒
  └─ 比这更老的样本会被丢弃
  └─ 速度 = Σ(窗口内所有样本 Delta) / (CurrentTime - OldestSampleTime)

如果在 OnMouseMove 内每次 Move 才采样：
  → 鼠标停下 = 没有 OnMouseMove 触发 = 没有新样本进入
  → 旧样本（窗口内 50ms 之前的）继续被算作有效速度
  → 松手时读到的 ScrollVelocity ≠ 0 → 误触发惯性！
```

### 6.3 修复策略：在 ActiveTimer 中持续喂样本（含 0）

不在 `OnMouseMove` 里采样，而在**每帧的 ActiveTimer 回调**里采样：

```cpp
// SDragScrollBox::OnMouseMove —— 只累加增量，不直接采样
LeftDragScrollDeltaScreen -= ScrollByAmountScreen;

// SDragScrollBox::UpdateInertialScrollProxy —— 每帧持续采样
if (bLeftMouseButtonDownForScroll && IsLeftClickDragScrolling())
{
    // 拖拽中：哪怕 LeftDragScrollDeltaScreen == 0，也要喂样本！
    InertialScrollManager.AddScrollSample(LeftDragScrollDeltaScreen, InCurrentTime);
}
LeftDragScrollDeltaScreen = 0.f; // 喂完清零，下一帧重新累计
```

效果：
- 鼠标停下 → 每帧持续喂入 `Delta = 0`。
- 0.1 秒后所有非零旧样本全部超过 `SampleTimeout` 被丢弃。
- 此时窗口内只剩 0 → 速度自然衰减为 0。
- 松手时 `ScrollVelocity == 0` → 不会有惯性。

> **同样的修复思路也应用到 `SDragListView` / `SDragTileView`**，见它们的 `UpdateInertialScrollProxy`：用 `bLeftMouseButtonDownForScroll && IsLeftClickDragScrolling()`（List）或 `bLeftMouseButtonDownForScroll && bDragScrolling`（Tile）来正确区分"拖拽中"和"已松手"，**不能直接调用 `STableViewBase::UpdateInertialScroll`**——因为它内部用 `IsRightClickScrolling()` 判断状态，对左键永远返回 `false`，导致拖拽期间从未采样、`TickScrollDelta` 被白白清零。

### 6.4 SDragScrollBox 关键代码导览

```cpp
// 头文件：SDragScrollBox.h（位于 List 目录下，纯模板/inline 实现）
class SDragScrollBox : public SScrollBox
{
public:
    void SetLeftClickDragScrollEnabled(bool bEnabled);
    bool IsLeftClickDragScrollEnabled() const;

protected:
    virtual FReply OnPreviewMouseButtonDown(...) override; // 记录状态 + 停止旧惯性
    virtual FReply OnMouseMove(...) override;              // 累加 LeftDragScrollDeltaScreen + 立即 ScrollByLocal
    virtual FReply OnMouseButtonUp(...) override;          // 拖拽过 → ReleaseMouseCapture，让 timer 自然衰减
    virtual void OnMouseLeave(...) override;
    virtual void OnMouseCaptureLost(...) override;
    virtual bool ComputeVolatility() const override;

private:
    EActiveTimerReturnType UpdateInertialScrollProxy(double, float); // 拖拽中喂样本 / 已松手按速度衰减滚动
    bool ScrollByLocal(const FGeometry&, float);                     // 复刻 SScrollBox::ScrollBy 私有逻辑
    bool CanUseInertialScrollLocal(float) const;                     // 复刻 SScrollBox::CanUseInertialScroll
    template<typename V> float GetScrollComponentInDirection(const V&) const; // 拆分 X/Y 方向

    bool bAllowLeftClickDragScrolling = true;
    bool bLeftMouseButtonDownForScroll = false;
    float AmountScrolledWhileLeftMouseDown = 0.f; // 屏幕空间累计，用于阈值判定
    float LeftDragScrollDeltaScreen = 0.f;        // 自上次 timer 以来的增量，喂给 InertialScrollManager
    TSharedPtr<FActiveTimerHandle> LeftDragInertialTimerHandle; // 独立 timer，避免和基类冲突
};
```

### 6.5 SDragScrollBox 与 SDragListView 的对比

| 维度 | SDragListView | SDragScrollBox |
|:---|:---|:---|
| **基类** | `SListView<T>`（→ `STableViewBase`） | `SScrollBox` |
| **核心成员可见性** | `ScrollBy` / `InertialScrollManager` / `TickScrollDelta` 都是 `protected` | `ScrollBy` / `CanUseInertialScroll` / `DesiredScrollOffset` 都是 `private` |
| **滚动调用方式** | 直接 `this->ScrollBy(...)` | **复刻** `ScrollByLocal()`，用公开 `GetScrollOffset` / `SetScrollOffset` 替代 `DesiredScrollOffset` |
| **速度采样状态变量** | 复用基类 `TickScrollDelta` | 自定义 `LeftDragScrollDeltaScreen`（屏幕空间） |
| **Timer 句柄** | 复用基类 `bIsScrollingActiveTimerRegistered` | **独立 `LeftDragInertialTimerHandle`**，避免和基类右键拖/触摸拖 timer 冲突 |
| **方向判定 API** | `FTableViewDimensions(Orientation, Delta)` | `GetScrollComponentInDirection(V)` 模板（自实现） |
| **DPI 缩放处理** | `Delta / MyGeometry.Scale` 转 Slate 单位 | `ScreenSpace` 与 `Local` 双重维度并行处理 |

---

## 7. 惯性滚动深度剖析（FInertialScrollManager 与速度模型）

### 7.1 引擎核心组件 `FInertialScrollManager`

位于 `Engine/Source/Runtime/Slate/Public/Framework/Layout/InertialScrollManager.h`，是 Slate 整个惯性滚动体系的**单点实现**（`SScrollBox` 和 `STableViewBase` 各自持有一个实例）。

```cpp
class FInertialScrollManager
{
public:
    FInertialScrollManager(double SampleTimeout = 0.1f);

    void  AddScrollSample(float Delta, double CurrentTime); // 拖动期间每帧/每次 Move 调用
    void  UpdateScrollVelocity(float InDeltaTime);          // 松手后每帧调用，做摩擦衰减
    void  ClearScrollVelocity(bool bShouldStopNow = false); // 强制清零（如：再次按下）
    float GetScrollVelocity() const;                        // 取当前速度

private:
    struct FScrollSample { double Time; float Delta; };
    TArray<FScrollSample> ScrollSamples; // 滑动窗口
    float                 ScrollVelocity;
    double                SampleTimeout; // 默认 0.1 秒
};
```

### 7.2 速度计算算法（采样窗口平均值）

```cpp
void FInertialScrollManager::AddScrollSample(float Delta, double CurrentTime)
{
    ScrollSamples.Emplace(Delta, CurrentTime); // 1) 加入新样本

    float Total = 0;
    double OldestTime = 0;
    for (int32 i = ScrollSamples.Num() - 1; i >= 0; --i)
    {
        // 2) 丢弃比 SampleTimeout 更老的样本
        if (CurrentTime - ScrollSamples[i].Time > SampleTimeout)
        {
            ScrollSamples.RemoveAt(i);
        }
        else
        {
            // 3) 累加窗口内的 Delta，记录最老的时间戳
            if (ScrollSamples[i].Time < OldestTime || OldestTime == 0)
                OldestTime = ScrollSamples[i].Time;
            Total += ScrollSamples[i].Delta;
        }
    }

    // 4) 速度 = 窗口内 Δ总和 / 窗口实际跨度（pixels per second）
    const double Duration = (OldestTime > 0) ? (CurrentTime - OldestTime) : 0;
    ScrollVelocity = (Duration > 0) ? (Total / Duration) : 0;
}
```

**重点性质**：
- 速度是**窗口内 Δ 总和 ÷ 窗口跨度**，类似最近 100 ms 的"平均速度"。
- 如果用户刚开始按下 → 只有 1 个样本 → `Duration = 0` → 速度被强制置 0（防 NaN）。
- 鼠标停下后只要持续喂入 `Delta = 0`，0.1 秒内所有非零样本就被丢弃，速度自然清零。

### 7.3 摩擦力衰减模型

```cpp
void FInertialScrollManager::UpdateScrollVelocity(float InDeltaTime)
{
    // 双重摩擦：百分比摩擦 + 静态拖曳
    const float VelocityLostPerSecond = ScrollVelocity > 0 ? StaticVelocityDrag : -StaticVelocityDrag;
    const float DeltaVelocity = FrictionCoefficient * ScrollVelocity * InDeltaTime
                              + VelocityLostPerSecond * InDeltaTime;

    if (ScrollVelocity > 0)      ScrollVelocity = FMath::Max<float>(0.f, ScrollVelocity - DeltaVelocity);
    else if (ScrollVelocity < 0) ScrollVelocity = FMath::Min<float>(0.f, ScrollVelocity - DeltaVelocity);
}
```

| 参数 | 默认值 | 单位 | 物理意义 |
|:---|:---:|:---|:---|
| `FrictionCoefficient`（CVar `Slate.InertialScroll.FrictionCoefficient`） | **2.0** | 1/秒 | 速度的**百分比衰减**（高速段主导） |
| `StaticVelocityDrag`（CVar `Slate.InertialScroll.StaticVelocityDrag`） | **100** | 像素/秒² | 速度的**静态拖曳**（低速段主导，确保最终能停下） |

**衰减微分方程（连续形式）**：
$$
\frac{dv}{dt} = -k \cdot v - c \cdot \text{sign}(v) \quad\quad k = 2.0,\ c = 100
$$

- 高速段：`-k·v` 项占主导 → **指数衰减**（避免长尾滚动太久）。
- 低速段：`-c·sign(v)` 项占主导 → **线性衰减到 0**（避免接近 0 时永远滚不停）。
- 这种"百分比+静态"的混合模型是移动端 OS（iOS/Android）滑动手感的标准做法。

**调参方式**（运行时通过控制台）：
```
Slate.InertialScroll.FrictionCoefficient 1.5   ← 减小摩擦：滑得更远更久
Slate.InertialScroll.StaticVelocityDrag 50     ← 减小静态拖曳：低速段更"飘"
```

### 7.4 三个自定义控件的统一框架

无论是 `SDragScrollBox`、`SDragListView`、`SDragTileView`，松手后的惯性都遵循**同一个状态机**：

```mermaid
stateDiagram-v2
    [*] --> Idle: 控件创建

    Idle --> Sampling: OnPreviewMouseButtonDown<br/>(左键, 非触控)
    Sampling --> Sampling: ActiveTimer 每帧:<br/>AddScrollSample(Δ, t)
    note right of Sampling
      只要还按着且超过阈值
      持续每帧喂样本（含 0）
      旧样本 0.1s 后过期
    end note

    Sampling --> Decaying: OnMouseButtonUp<br/>(松手 + bDragScrolling)
    Decaying --> Decaying: ActiveTimer 每帧:<br/>UpdateScrollVelocity(Δt)<br/>ScrollBy(v · Δt)
    note right of Decaying
      v *= (1 − k·Δt)
      v -= c·sign(v)·Δt
      持续到 v == 0
    end note

    Decaying --> Idle: ScrollVelocity == 0<br/>→ Timer 返回 Stop

    Sampling --> Idle: 没超过阈值就松手<br/>→ 不进入惯性
    Decaying --> Sampling: 期间用户再次按下<br/>→ ClearScrollVelocity()
```

**三个控件 `UpdateInertialScrollProxy` 的统一伪代码**：
```cpp
EActiveTimerReturnType UpdateInertialScrollProxy(double T, float Δt)
{
    bool bKeep = false;

    if ( /* 仍处于"拖拽中" */ )
    {
        bKeep = true;
        InertialScrollManager.AddScrollSample(本帧累计 Δ, T); // 含 0 也要喂
    }
    else
    {
        InertialScrollManager.UpdateScrollVelocity(Δt);
        const float v = InertialScrollManager.GetScrollVelocity();
        if (v != 0.f && CanUseInertialScroll(v))
        {
            bKeep = true;
            ScrollBy(geometry, v * Δt, AllowOverscroll);
        }

        // overscroll 回弹动画
        if (AllowOverscroll == Yes && Overscroll.GetOverscroll(geometry) != 0)
        {
            bKeep = true;
            Overscroll.UpdateOverscroll(Δt);
        }
    }

    本帧累计 Δ = 0;
    return bKeep ? Continue : Stop;
}
```

### 7.5 三个控件惯性参数对比

| 维度 | SDragScrollBox | SDragListView | SDragTileView |
|:---|:---|:---|:---|
| **InertialScrollManager 来源** | 基类 `SScrollBox::InertialScrollManager`（protected） | 基类 `STableViewBase::InertialScrollManager`（protected） | 同上 |
| **"拖拽中"判定** | `bLeftMouseButtonDownForScroll && IsLeftClickDragScrolling()` | `bLeftMouseButtonDownForScroll && IsLeftClickDragScrolling()` | `bLeftMouseButtonDownForScroll && bDragScrolling` |
| **每帧采样的 Δ 来源** | `LeftDragScrollDeltaScreen`（屏幕像素） | 基类 `TickScrollDelta`（Slate 单位） | 同 ListView |
| **DPI Scale 处理** | 采样用屏幕空间 → 滚动时除以 `Geo.Scale` | 采样直接用 Slate 单位 | 同 ListView |
| **滚动调用** | `ScrollByLocal(Geo, v·Δt)`（复刻） | `ScrollBy(Geo, v·Δt, AllowOverscroll)`（基类） | 同 ListView |
| **CanUseInertialScroll** | `CanUseInertialScrollLocal()`（复刻） | 基类 `CanUseInertialScroll()`（protected） | 同 ListView |
| **Timer 句柄** | 独立 `LeftDragInertialTimerHandle` | 复用 `bIsScrollingActiveTimerRegistered` | 同 ListView |
| **重复按下时清速度** | ✅ `OnPreviewMouseButtonDown` 调 `ClearScrollVelocity()` + `EndInertialScrolling` | ✅ 调 `EndInertialScrolling(true)` | ✅ 调 `EndInertialScrolling(true)` |

### 7.6 关键方法速查表

| 方法 | 所属类 | 阶段 | 作用 |
|:---|:---|:---|:---|
| `OnPreviewMouseButtonDown` | SWidget | Tunnel（按下） | 提前介入按下事件，进入"待拖拽"状态，停止旧惯性 |
| `OnMouseMove` | SWidget | 移动 | 累计屏幕移动量，超阈值则 `CaptureMouse` 并 `ScrollBy` |
| `OnMouseButtonUp` | SWidget | 松手 | 释放捕获 / 回放点击，让 timer 自然衰减 |
| `OnMouseLeave` | SWidget | 离开 | 没持有 capture 时清状态，防异常残留 |
| `OnMouseCaptureLost` | SWidget | 容错 | 任何原因丢失捕获都清状态 |
| `RegisterActiveTimer` | SWidget | 注册 | 每帧高优先级回调，控件不可见也能跑（实现帧动画） |
| `FSlateApplication::GetDragTriggerDistance()` | 全局 | 阈值 | 默认 5 px，区分"点击"和"拖拽" |
| `FInertialScrollManager::AddScrollSample` | 引擎 | 采样 | 把 Δ 喂入采样窗口 |
| `FInertialScrollManager::UpdateScrollVelocity` | 引擎 | 衰减 | 每帧应用摩擦+静态拖曳 |
| `FInertialScrollManager::ClearScrollVelocity` | 引擎 | 清速度 | 再次按下时强制立刻停止惯性 |
| `STableViewBase::ScrollBy` | 引擎 | 滚动 | List/Tile 体系的实际位移函数（protected） |
| `SScrollBox::ScrollBy` | 引擎 | 滚动 | ScrollBox 体系的位移函数（**private**，需复刻） |
| `STableViewBase::EndInertialScrolling(bTerminate)` | 引擎 | 终止 | 立即停止当前的惯性 timer |
| `Overscroll.UpdateOverscroll` | 引擎 | 回弹 | 拖出边界时的橡皮筋回弹动画 |

### 7.7 关键 Bug 与修复历史

| Bug | 影响控件 | 现象 | 根因 | 修复 |
|:---|:---|:---|:---|:---|
| **残余速度** | SDragScrollBox 早期版本 | 鼠标停下后再松手仍有惯性 | 只在 `OnMouseMove` 采样，停下时不再喂样本，旧样本未过期 | 改为在 ActiveTimer 每帧持续喂样本（含 0） |
| **拖拽中无样本** | SDragListView/TileView 早期版本 | 直接调 `STableViewBase::UpdateInertialScroll` 时松手没惯性 | 基类用 `IsRightClickScrolling()` 判断，对左键永远 `false`，从未走采样分支 | 自定义 `UpdateInertialScrollProxy`，用 `bLeftMouseButtonDownForScroll && IsLeftClickDragScrolling()` 区分状态 |
| **Replay 越界崩溃** | SDragTileView | 普通点击松手时数组越界 | `GeneratePathToWidgetUnchecked` 没填充 `VirtualPointerPositions` | 改用 `LocateWindowUnderMouse` |
| **按下时没清速度** | 所有 | 上次惯性还没停就按下 → 视觉抖动 | 没调 `ClearScrollVelocity` | `OnPreviewMouseButtonDown` 中调用 `EndInertialScrolling(true)` 或 `ClearScrollVelocity()` |

---

## 8. 开发建议与避坑指南

1. **子控件可见性（Visibility）**：
   * 必须确保列表项容器及内部需要交互的控件 Visibility 设为 `Visible`（或 `Self Hit Test Invisible`）。如果是 `Hit Test Invisible`，则无法接收任何点击和拖拽。
2. **重置惯性定时器**：
   * 如果在拖拽期间（没有松开鼠标）直接通过代码强行刷新或排空了 ListItems，必须在 C++ 侧安全重置 `bLeftMouseButtonDownForScroll` 以及释放 MouseCapture，否则会导致底层 Slate 处于捕获丢失状态或滑动判定失效。
3. **复合嵌套列表**：
   * 如果在 `ScrollBox` 内部又嵌套了 `DragListView`，需要注意滑动事件响应的唯一性。一般建议将内部的 `DragListView` 的 `EnableLeftClickDragScroll` 关闭，或者在 Slate 逻辑中只允许一方消费。
4. **SDragTileView 中子控件 Click Method 无需修改**：
   * 由于 Tunnel 阶段已完全阻断事件，子控件的 `Click Method` 和 `Touch Method` 配置**不影响**拖拽功能。但如果项目中同时使用了 `SDragListView`（延迟捕获策略），仍建议统一设为 `Precise Click` / `Precise Tap`。
5. **LocateWindowUnderMouse 的性能考量**：
   * 该函数执行完整的 hit-test，在控件树特别深的情况下有一定开销。但在 `OnMouseButtonUp`（松手）时调用频率极低（每次点击最多调用一次），不构成性能瓶颈。
6. **多用户输入（Split Screen / 手柄）**：
   * `LocateWindowUnderMouse` 的 `UserIndex` 参数确保在分屏或多 Slate User 场景下路由到正确的指针。缓存事件时务必使用 `CachedMouseDownEvent.GetUserIndex()` 而非硬编码 0。

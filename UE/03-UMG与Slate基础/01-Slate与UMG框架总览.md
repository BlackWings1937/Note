# 3.1 Slate 与 UMG 框架总览

> Slate 是负责布局、绘制和输入的 C++ UI 运行时，UMG 是建立在它之上的 UObject 包装层；理解两者的边界，是排查一切 UMG 问题的起点。

## 背景

在编辑器里，UMG 表现为 Widget Blueprint、控件树和 Details 面板；在运行时，真正参与每帧 Prepass、Paint 和事件路由的却是另一套对象：`SWidget`。UMG 的 `UUserWidget`、`UButton`、`UListView` 只是属性容器和逻辑入口，底层总有一个对应的 Slate 控件负责实际工作。

这种双层结构带来两个直接后果：

1. **生命周期不一致**：`UUserWidget` 由 GC 管理，`SWidget` 由共享指针管理，二者的创建和销毁时机不同。
2. **问题分层**：按钮点不到可能是 UMG 的 `Visibility` 配置，也可能是 Slate 的鼠标捕获；自定义绘制盖住子控件则是 `SObjectWidget::OnPaint` 的硬编码顺序。

本节先建立整体模型，后续各节再分别展开生命周期、输入、动画、自定义控件和绘制层级。

## 核心原理

### 两层对象模型

```mermaid
flowchart TB
    subgraph UMG["UMG 层：UObject 体系"]
        UW["UWidget / UUserWidget"]
        BTN["UButton / UListView / UTextBlock"]
        BP["Widget Blueprint 属性与动画"]
        LUA["蓝图或 UnLua 逻辑"]
    end

    subgraph BRIDGE["桥接层"]
        SOW["SObjectWidget<br/>持有 UUserWidget*"]
    end

    subgraph SLATE["Slate 层：TSharedRef 体系"]
        SW["SWidget 控件树"]
        APP["FSlateApplication"]
        REN["FSlateRenderer"]
    end

    BP --> UW
    LUA --> UW
    UW --> BTN
    UW --> SOW
    SOW --> SW
    APP --> SW
    SW --> REN
```

| 维度 | Slate | UMG |
|---|---|---|
| 基类 | `SWidget` | `UWidget` / `UUserWidget` |
| 内存管理 | `TSharedRef` / `TSharedPtr` 引用计数 | UObject GC |
| 声明方式 | C++ 声明式 `SNew` / `SAssignNew` | 蓝图控件树或 C++ `RebuildWidget` |
| 主要职责 | 布局、绘制、输入、窗口 | 属性暴露、蓝图事件、动画、Lua 绑定 |
| 典型使用者 | 引擎编辑器、运行时底层控件 | 策划、美术、业务逻辑 |
| 调试入口 | Slate Debugger、Widget Reflector | UMG 设计器、蓝图调试 |

`SObjectWidget` 是桥接的关键。它既是 `SCompoundWidget`，又持有 `UUserWidget*`，因此 `SWidget` 的 Tick 和 Paint 可以转发到 `UUserWidget::NativeTick` 与 `NativePaint`：

```cpp
int32 SObjectWidget::OnPaint(
    const FPaintArgs& Args,
    const FGeometry& AllottedGeometry,
    const FSlateRect& MyCullingRect,
    FSlateWindowElementList& OutDrawElements,
    int32 LayerId,
    const FWidgetStyle& InWidgetStyle,
    bool bParentEnabled) const
{
    int32 MaxLayer = SCompoundWidget::OnPaint(
        Args, AllottedGeometry, MyCullingRect, OutDrawElements,
        LayerId, InWidgetStyle, bParentEnabled);

    if (CanRoutePaint())
    {
        return WidgetObject->NativePaint(
            Args, AllottedGeometry, MyCullingRect, OutDrawElements,
            MaxLayer, InWidgetStyle, bParentEnabled);
    }

    return MaxLayer;
}
```

`SObjectWidget::Tick` 也遵循同样的桥接方式：先检查 `CanRouteEvent()`，再调用 `WidgetObject->NativeTick`。因此，UMG 的 `NativeTick` 和 `NativePaint` 并不是独立于 Slate 的更新循环，而是由 `SWidget::Paint` 的递归过程驱动。

### 控件继承关系

```mermaid
classDiagram
    direction TB

    class FSlateControlledConstruction
    class TSharedFromThis

    class SWidget {
        +Paint()
        +Tick()
        +OnPaint()*
        +OnArrangeChildren()*
        +ComputeDesiredSize()*
        +GetChildren()*
        +Invalidate()
        +SlatePrepass()
        +OnMouseButtonDown()
        +OnKeyDown()
    }

    class SLeafWidget {
        <<无子节点>>
        +OnPaint()*
        +ComputeDesiredSize()*
    }

    class SCompoundWidget {
        <<单子节点 ChildSlot>>
        +OnPaint()
        +GetChildren()
        +OnArrangeChildren()
    }

    class SPanel {
        <<多子节点>>
        +OnArrangeChildren()*
        +ComputeDesiredSize()*
        +GetChildren()*
        +PaintArrangedChildren()
    }

    FSlateControlledConstruction <|-- SWidget
    TSharedFromThis <|-- SWidget
    SWidget <|-- SLeafWidget
    SWidget <|-- SCompoundWidget
    SWidget <|-- SPanel
    class SButton
    class SBorder
    class SObjectWidget
    class SWindow
    class SBoxPanel
    class SHorizontalBox
    class SVerticalBox
    class SOverlay
    class SCanvas
    class SGridPanel
    class STableViewBase
    class SListView
    class STileView
    class SDragListView
    class SDragTileView
    SCompoundWidget <|-- SBorder
    SCompoundWidget <|-- SButton
    SCompoundWidget <|-- SObjectWidget
    SCompoundWidget <|-- SWindow
    SPanel <|-- SBoxPanel
    SPanel <|-- SOverlay
    SPanel <|-- SCanvas
    SPanel <|-- SGridPanel
    SBoxPanel <|-- SHorizontalBox
    SBoxPanel <|-- SVerticalBox
    SPanel <|-- STableViewBase
    STableViewBase <|-- SListView
    STableViewBase <|-- STileView
    SListView <|-- SDragListView
    STileView <|-- SDragTileView
```

几个容易混淆的点：

- `SListView` 与 `STileView` 都直接继承 `STableViewBase`，二者是兄弟关系，不是 `SListView` 继承 `STileView`。
- `SObjectWidget` 是 `SCompoundWidget`，UMG 蓝图里的控件树由它作为根承载。
- `SWindow` 也是 `SCompoundWidget`，它代表顶层窗口，而不是“窗口里的某个面板”。
- `SPanel` 的子节点布局由 `OnArrangeChildren` 负责，`SCompoundWidget` 只有一个 `ChildSlot`。

### Unity 开发者对照

| UE Slate | Unity UGUI 近似概念 | 差异重点 |
|---|---|---|
| `SWidget` | `Graphic` / `MaskableGraphic` 基类 | Slate 控件同时承担布局、绘制、输入 |
| `SLeafWidget` | `RawImage`、`Text` 等末端渲染元素 | 叶子控件没有子节点 |
| `SCompoundWidget` | 单子节点容器 / `Mask` 包裹器 | 固定一个 `ChildSlot` |
| `SPanel` | `HorizontalLayoutGroup`、`VerticalLayoutGroup` | 多子节点，自行排列 |
| `SWindow` | `Canvas` 顶层渲染根 | Slate 的窗口概念更接近平台窗口 |
| `FGeometry` | `RectTransform` + 最终矩形 | 几何信息在 Paint 时传入 |
| `OnArrangeChildren` | LayoutGroup 的布局计算 | 需要显式安排每个子节点 |
| `Invalidate(Layout/Paint)` | `Canvas.Rebuild` / `SetDirty` | 失效原因分得更细 |

### 创建与挂载链路

`UUserWidget` 不是构造完就直接出现在屏幕上的。它先被创建为 UObject，再通过 `TakeWidget` 生成 Slate 表示，最后挂到 Viewport 或父控件。

```mermaid
sequenceDiagram
    participant Logic as 业务逻辑
    participant UW as UUserWidget
    participant SW as SWidget
    participant SOW as SObjectWidget
    participant VP as Viewport

    Logic->>UW: CreateWidget()
    UW->>UW: Initialize()
    UW->>UW: NativeOnInitialized()
    Logic->>UW: AddToViewport(ZOrder)
    UW->>VP: AddToScreen()
    UW->>UW: TakeWidget()
    UW->>UW: RebuildWidget()
    UW->>SOW: 创建 SObjectWidget(Content)
    UW->>UW: SynchronizeProperties()
    UW->>UW: NativePreConstruct()
    UW->>UW: NativeConstruct()
    SOW->>SW: 挂入 Slate 控件树
    VP->>SW: 进入 Prepass / Paint 循环
```

需要区分两个阶段：

- **UObject 创建阶段**：`CreateWidget`、`Initialize`、`NativeOnInitialized`。此时控件可能还没有 Slate 表示，也不可见。
- **上屏阶段**：`AddToViewport` / `AddToPlayerScreen` 触发 `TakeWidget`、`RebuildWidget`、属性同步、`NativePreConstruct`、`NativeConstruct`。从这里开始，Widget 才真正参与布局、Tick 和绘制。

`RebuildWidget` 是自定义 UMG 控件接入 Slate 的入口。`UListView` 就在这一步实例化 `SListView`，自定义列表控件则实例化自己的 `SDragListView`。这部分在 3.5 展开。

### 帧内执行顺序

```mermaid
flowchart TD
    A["FSlateApplication::Tick"] --> B["TickPlatform<br/>处理平台消息"]
    B --> C["TickAndDrawWidgets"]
    C --> D["DrawPrepass<br/>SlatePrepass"]
    C --> E["DrawWindows<br/>PrivateDrawWindows"]
    D --> D1["遍历窗口与 InvalidationRoot"]
    D1 --> D2["递归 ComputeDesiredSize<br/>缓存 DesiredSize"]
    E --> E1["获取 FSlateDrawBuffer"]
    E1 --> E2["遍历窗口<br/>DrawWindowAndChildren"]
    E2 --> E3["SWindow::PaintWindow<br/>SWidget::Paint"]
    E3 --> E4["递归 OnPaint<br/>填充 FSlateWindowElementList"]
    E4 --> E5["FSlateRenderer::DrawWindows"]
    E5 --> F["渲染线程 / RHI / GPU"]
```

几个关键结论：

1. `SlatePrepass` 只负责计算期望尺寸和布局缓存，不产生最终绘制命令。
2. `Paint` 是深度优先递归，父节点先建立 Layer 基准，再按排列顺序绘制子节点。
3. 所有 Slate 控件树的 Tick 和 Paint 都在游戏线程发起；真正的 GPU 提交由渲染线程完成。
4. `Paint` 只在需要时执行，不是每帧无条件遍历整棵树；是否执行取决于失效状态、可见性和裁剪。

Widget 级方法（`TakeWidget`、`NativePreConstruct`、`NativeTick`、`NativeDestruct`、`BeginDestroy` 等）的完整对照见 3.2。这里只需记住：Slate 的 `Tick`/`Paint` 由控件树驱动，UMG 的 `NativeTick`/`NativePaint` 是 `SObjectWidget` 转发的结果。

源码对线程有明确约束，例如 `FSlateApplication::Tick` 中的 `check(IsInGameThread() || TickType == ESlateTickType::Time)`。因此，访问控件、修改属性、触发绘制默认都按游戏线程处理；渲染线程只接收整理好的绘制数据。

## 用法

### 绘制递归与 LayerId

`SWidget::Paint()` 是非虚入口，负责公共逻辑；真正的绘制由虚函数 `OnPaint()` 完成。`SPanel` 的 `OnPaint` 会先取得子节点排列结果，再调用受保护的 `PaintArrangedChildren` 递归每个子节点。

`LayerId` 是同一窗口绘制列表中的排序基准。子节点通常从父节点返回的最大 Layer 之上继续绘制，因此“父控件先画、子控件后画”是默认顺序。`NativePaint` 的特殊性在于它在整个子控件树绘制完之后执行，这一点在 3.7 详细分析。

### 失效与重绘控制

颜色、透明度、文本变化通常只需要重绘，不需要重新布局；尺寸、内边距、字体大小变化才需要布局。Slate 用 `EInvalidateWidgetReason` 区分失效原因：

```cpp
enum class EInvalidateWidgetReason : uint8
{
    None = 0,
    Layout = 1 << 0,
    Paint = 1 << 1,
    Volatility = 1 << 2,
    ChildOrder = 1 << 3,
    RenderTransform = 1 << 4,
    Visibility = 1 << 5,
    AttributeRegistration = 1 << 6,
    Prepass = 1 << 7,
    PaintAndVolatility = Paint | Volatility,
    LayoutAndVolatility = Layout | Volatility,
};
```

`Layout` 是昂贵失效，源码注释明确要求：只有期望尺寸变化时才用，单纯重绘应使用 `Paint`。

```cpp
SLATECORE_API void Invalidate(EInvalidateWidgetReason InvalidateReason);
```

`ForceVolatile(bForce)` 会改变控件的波动状态，状态变化时触发 `PaintAndVolatility`。

常见优化手段及对应关系：

| 策略 | 方法 | 说明 |
|---|---|---|
| 避免不必要布局 | 只调用 `Invalidate(Paint)` | 修改颜色、材质参数等不影响尺寸的属性 |
| 控制波动 | `ForceVolatile(false)` | 不要无条件让控件每帧重绘 |
| 完全移出布局 | `Visibility = Collapsed` | 不参与布局，也不绘制 |
| 保留布局但隐藏 | `Visibility = Hidden` | 不绘制，仍占位置 |
| 缓存边界 | `SInvalidationPanel` | 将子树布局/绘制缓存隔离 |
| 调整裁剪 | `SetCullingBoundsExtension()` | 处理阴影、描边等超出边界的绘制 |
| 按需 Tick | `RegisterActiveTimer()` | 只在需要时驱动更新，而不是常驻 Tick |
| 关闭 Tick | `SetCanTick(false)` 或 `TickFrequency = Never` | 静态界面无需每帧逻辑 |

裁剪也是性能的一部分。超出 `MyCullingRect` 的控件会被 `IsChildWidgetCulled` 跳过。但阴影、发光、描边等绘制可能超出控件矩形，此时需要扩大 culling bounds，否则会出现边缘被裁掉的问题。

### 输入事件分发

Slate 的输入不是“找到最上层控件直接调用”这么简单。鼠标事件先根据光标位置做 Hit Test，得到从根到叶的 `FWidgetPath`，再分两个阶段路由：

```mermaid
sequenceDiagram
    participant OS as 操作系统
    participant App as FSlateApplication
    participant Grid as FHittestGrid
    participant Router as FEventRouter
    participant Path as Widget 路径

    OS->>App: 鼠标 / 键盘 / 触摸消息
    App->>Grid: LocateWindowUnderMouse
    Grid-->>App: FWidgetPath（根到叶）
    App->>Router: Route(TunnelPolicy)
    Router->>Path: OnPreviewMouseButtonDown（根→叶）
    alt Tunnel 未处理
        App->>Router: Route(BubblePolicy)
        Router->>Path: OnMouseButtonDown（叶→根）
    end
```

- **Tunnel（Preview）**：从根到叶，父控件可以先看到事件并拦截。
- **Bubble**：从叶到根，子控件先处理，未处理再交给父控件。
- **焦点路径**：键盘和手柄事件沿焦点路径传播，不沿鼠标路径。

`FReply` 是控制事件是否继续传播的核心返回值：

| 方法 | 作用 |
|---|---|
| `FReply::Handled()` | 标记事件已处理，停止继续传播 |
| `FReply::Unhandled()` | 不处理，继续传播 |
| `.CaptureMouse(Widget)` | 捕获鼠标，后续鼠标事件直接发给该控件 |
| `.ReleaseMouseCapture()` | 释放鼠标捕获 |
| `.SetUserFocus(Widget)` | 设置键盘焦点 |
| `.DetectDrag(Widget)` | 注册拖拽检测 |
| `.LockMouseToWidget(Widget)` | 将鼠标锁定在控件范围内 |

鼠标捕获是拖拽类交互的基础：一旦某个控件捕获鼠标，后续 Move 和 Up 不再经过 Hit Test，而是直接路由给捕获者。反过来，如果子控件先捕获，父容器就再也收不到移动事件。这是 3.5 和 3.6 中“按在 Item 上不能拖”的根本原因。

### UMG 与 Slate 的桥接点

自定义 UMG 控件通常需要重写 `RebuildWidget`，在其中通过 `SNew` 创建对应的 Slate 控件。对于列表类控件，`UListView::RebuildWidget()` 会进一步调用 `RebuildListWidget()`，由子类决定实例化哪个 `SListView` 派生类。这个扩展点是 `UDragListView` 能够替换底层列表行为的原因，详见 3.5。

## 踩坑排查

### 1. 把 UMG 生命周期当成 Slate 生命周期

`NativeDestruct` 已经被调用，不代表 `SWidget` 立即析构，更不代表 UObject 立即被 GC。切场景后的定时器回调、异步网络回调如果继续访问控件，就可能命中已经逻辑销毁但尚未回收的对象。处理方式见 3.2。

### 2. 用 Layout 失效处理纯视觉变化

修改颜色、透明度、材质参数却调用 `Invalidate(Layout)`，会触发不必要的 Prepass 和排列计算。应优先使用 `Paint`，只有尺寸相关变化才使用 `Layout`。

### 3. 无条件 Volatile

`ForceVolatile(true)` 会让控件持续参与重绘，适合实时变化的图表或调试可视化，不适合静态文本和普通按钮。误用会把局部 UI 变成每帧全量绘制。

### 4. 父节点阻断 Hit Test

只要父链上有一个 `Hit Test Invisible`，子树就收不到鼠标事件。容器通常应设置为 `Self Hit Test Invisible`，让自身不消费事件但允许子节点命中。完整排查流程见 3.3。

### 5. 在 Paint 中做业务逻辑

`NativePaint` 可能被频繁调用，也可能因为失效策略而跳过。把网络请求、状态推进、复杂计算放进 `NativePaint`，既难以预测执行次数，也会拖慢渲染。业务逻辑应放在 Tick、事件回调或 ActiveTimer 中。

### 6. 误以为 LayerId 可以解决一切遮挡

LayerId 只影响同一绘制列表中的先后顺序。`NativePaint` 在子控件之后执行，给 `Super::NativePaint` 传入更大的 LayerId 也无法改变“子控件已经先提交”的事实。正确做法见 3.7。

### 7. 在非游戏线程修改控件

Slate 的 Tick、Paint 和 UMG 属性修改默认都在游戏线程。异步线程回调中直接操作控件会触发断言或竞态。需要跨线程时，应把操作切回游戏线程。

## 检查清单

- [ ] 能说清当前控件对应哪个 `SWidget`，以及 UMG 层负责什么、Slate 层负责什么。
- [ ] 自定义 UMG 控件是否通过 `RebuildWidget` 创建了正确的 Slate 控件。
- [ ] 修改属性时是否选择了正确的失效原因，避免滥用 `Layout`。
- [ ] 是否只在必要时使用 `ForceVolatile`。
- [ ] 是否理解 `Visibility` 对布局、绘制和 Hit Test 的不同影响。
- [ ] 输入问题是否先检查 `FWidgetPath` 和父链，而不是直接怀疑事件函数没绑定。
- [ ] 是否避免在 `NativePaint` 中执行业务逻辑。
- [ ] 是否理解 `NativeConstruct`、`NativeDestruct` 可能多次调用。
- [ ] 是否为自定义绘制预留了足够的 culling bounds。
- [ ] 是否在跨线程回调中切回游戏线程再操作 UI。

## 相关章节

- [3.2 Widget 生命周期与切场景管理](02-Widget生命周期与切场景管理.md)：把创建、构造、销毁和 GC 放到完整时间线上。
- [3.3 可见性与输入事件分发](03-可见性与输入事件分发.md)：Hit Test、`Visibility` 与 UnLua 绑定的实战排查。
- [3.5 左键拖拽滚动与自定义 Slate 控件](05-左键拖拽滚动与自定义Slate控件.md)：`RebuildListWidget`、鼠标捕获与惯性滚动。
- [3.7 绘制层级与 NativePaint](07-绘制层级与NativePaint.md)：`SObjectWidget::OnPaint` 的顺序与兄弟节点方案。

## 来源

- `test.md`：一、Slate 常用控件类继承关系图；二、控件生命周期时序图；三、Slate 绘制流程与性能优化；四、用户输入事件分发机制；总结对照表。
- `UI_UMG/UMG左键拖拽滚动与Slate自定义控件开发指南.md`：4.1 类层级关系、4.2 `RebuildWidget` 与 `RebuildListWidget`。

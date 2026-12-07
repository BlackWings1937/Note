# 3.5 左键拖拽滚动与自定义 Slate 控件

> PC 端 Slate 默认把左键当作点击、右键当作拖拽滚动；要让左键拖列表，必须在 Slate 层扩展 `SListView` / `STileView` / `SScrollBox`，而不是打开全局的 `Use Mouse for Touch`。

## 背景

移动端触控天然支持手指拖拽滚动 `ScrollBox` 和 `ListView`。PC 端的默认映射不同：

- 鼠标滚轮：滚动列表。
- 鼠标右键拖拽：滚动列表。
- 鼠标左键：点击、选择。

很多项目为了在 PC 上获得左键拖拽，会勾选 Project Settings → Input → Mouse Properties → **Use Mouse for Touch**。这个选项会把全局左键按下转换成 Touch 事件，副作用很大：

- Hover 悬停效果失效。
- 鼠标指针样式异常。
- Tooltip 无法正常触发。
- 依赖 `EKeys::LeftMouseButton` 的判断需要改写。

因此，正式 PC/跨平台项目不应开启该全局选项。正确做法是继承 Slate 列表/滚动容器，在控件内部把“左键按下 + 移动超过阈值”解释为滚动。

## 核心原理

### Button 为什么会吞掉拖拽

Slate 的鼠标事件在 Bubble 阶段从叶到根传播。列表 Item 通常由一个铺满的 Button 承载点击，按钮就是事件路径的叶子。

默认 `Click Method = Down and Up` 下，`SButton::OnMouseButtonDown` 在按下瞬间就捕获鼠标：

```cpp
// SButton::OnMouseButtonDown 简化示意
else // ClickMethod = Down and Up
{
    // 需要捕获鼠标以接收 MouseUp
    Reply = FReply::Handled().CaptureMouse(AsShared());
}
```

一旦按钮捕获鼠标，后续 MouseMove 全部直接发给按钮，外层的 `SDragListView::OnMouseMove` 收不到事件。表现就是：

- 按在空白区域能拖，因为叶子是 ListView 自己。
- 按在 Item 上不能拖，因为叶子是 Button。
- 按钮点击本身正常。

解决方式是修改 Item 内 Button 的交互属性：

| 属性 | 默认值 | 推荐值 | 原理 |
|---|---|---|---|
| Click Method | `Down and Up` | `Precise Click` | 按下时不捕获、不消费；移动超过阈值则把手势让给父级滚动容器，原地释放才触发点击 |
| Touch Method | `Down and Up` | `Precise Tap` | 触控平台同理，滑动优先判定为滚动，未位移抬起才判定为 Tap |

Item 内**所有** Button 都要修改。只改其中一个，按到未修改的按钮区域仍然无法拖拽。

### 两种捕获策略

自定义列表控件有两种实现路线：

```mermaid
classDiagram
    direction LR
    class SWidget
    class STableViewBase
    class SListView
    class STileView
    class SDragListView
    class SDragTileView
    SWidget <|-- STableViewBase
    STableViewBase <|-- SListView
    STableViewBase <|-- STileView
    SListView <|-- SDragListView
    STileView <|-- SDragTileView
```

| 维度 | `SDragListView`：延迟捕获 | `SDragTileView`：Tunnel 立即捕获 |
|---|---|---|
| Preview 阶段 | 只记录按下坐标，不拦截 | 立即 `Handled().CaptureMouse()` |
| 子控件收到 Down | 收到 | 收不到 |
| 拖拽判定 | 在 Move 中超过阈值后捕获 | 已持有捕获，在 Move 中判定 |
| 普通点击 | 子控件正常收到 Down/Up | 需要手动重放 Down + Up |
| 对子 Button 配置的依赖 | 依赖 `Precise Click` | 不依赖，任意 Click Method 均可 |
| 适用场景 | Item 内交互控件配置可控 | 子控件配置不可控或无法统一修改 |

### UMG 包装层

UMG 层只负责暴露属性，Slate 层负责行为。对象链为 `UWidget → UListView → UDragListView`，对应的 Slate 链为 `SWidget → STableViewBase → SListView → SDragListView`。`UDragListView` 通过 `RebuildListWidget` 替换底层列表：

```cpp
TSharedRef<STableViewBase> UDragListView::RebuildListWidget()
{
    TSharedRef<SDragListView<UObject*>> DragListView = ConstructListView<SDragListView>();
    DragListView->SetLeftClickDragScrollEnabled(bEnableLeftClickDragScroll);
    return DragListView;
}
```

`UListView` 基类持有 `TSharedPtr<SListView<UObject*>> MyListView`。由于 `SDragListView<UObject*>` 继承自 `SListView<UObject*>`，可以直接赋给 `MyListView`。`UListView` 的 `EntryWidgetClass`、`Orientation`、`SetListItems` 等属性同步逻辑因此可以复用，不需要在子类重复实现。

### SDragListView 的事件流

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Pending: 左键按下 / 记录坐标
    Pending --> Pending: 移动未超过阈值
    Pending --> Dragging: 超过阈值 / CaptureMouse
    Dragging --> Dragging: OnMouseMove / ScrollBy
    Dragging --> Inertial: 松手 / ReleaseMouseCapture
    Pending --> Idle: 未超阈值松手 / 子控件点击
    Inertial --> Idle: 速度衰减到 0
    Inertial --> Pending: 再次按下 / ClearScrollVelocity
```

关键判定条件：

```cpp
bool IsLeftClickDragScrolling() const
{
    return AmountScrolledWhileLeftMouseDown
               >= FSlateApplication::Get().GetDragTriggerDistance()
        && (this->ScrollBar->IsNeeded()
            || this->AllowOverscroll == EAllowOverscroll::Yes);
}
```

两个条件缺一不可：

1. 累计位移超过 Slate 全局拖拽阈值，默认 5 像素。
2. 滚动条确实需要，或允许 overscroll。

第二条是 3.6 中 `Size To Content` 坑的根源：列表没有溢出时 `ScrollBar->IsNeeded()` 为 false，拖拽永远不会触发。

三个阶段的实现可以合并理解（简化示意）：

```cpp
// 1. Preview：记录起点，停止旧惯性
virtual FReply OnPreviewMouseButtonDown(
    const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
{
    if (bAllowLeftClickDragScrolling
        && MouseEvent.GetEffectingButton() == EKeys::LeftMouseButton
        && !MouseEvent.IsTouchEvent())
    {
        bLeftMouseButtonDownForScroll = true;
        AmountScrolledWhileLeftMouseDown = 0.f;
        LeftMouseDownScreenPos = MouseEvent.GetScreenSpacePosition();
        this->EndInertialScrolling(true);
    }
    return SListView<ItemType>::OnPreviewMouseButtonDown(MyGeometry, MouseEvent);
}

// 2. Move：累计位移，超过阈值后捕获并滚动
virtual FReply OnMouseMove(
    const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
{
    if (bAllowLeftClickDragScrolling && bLeftMouseButtonDownForScroll
        && MouseEvent.IsMouseButtonDown(EKeys::LeftMouseButton))
    {
        FTableViewDimensions CursorDeltaDimensions(
            this->Orientation, MouseEvent.GetCursorDelta());
        CursorDeltaDimensions.LineAxis = 0.f;

        const float ScrollByAmount =
            CursorDeltaDimensions.ScrollAxis / MyGeometry.Scale;
        AmountScrolledWhileLeftMouseDown += FMath::Abs(ScrollByAmount);

        if (IsLeftClickDragScrolling())
        {
            if (!this->bIsScrollingActiveTimerRegistered)
            {
                this->bIsScrollingActiveTimerRegistered = true;
                this->RegisterActiveTimer(0.f,
                    FWidgetActiveTimerDelegate::CreateSP(
                        this, &SDragListView::UpdateInertialScrollProxy));
            }

            this->TickScrollDelta -= ScrollByAmount;
            this->ScrollBy(MyGeometry, -ScrollByAmount, this->AllowOverscroll);

            FReply Reply = FReply::Handled();
            if (!this->HasMouseCapture())
            {
                Reply.CaptureMouse(this->AsShared());
            }
            return Reply;
        }
    }
    return SListView<ItemType>::OnMouseMove(MyGeometry, MouseEvent);
}

// 3. Up：拖拽过则释放捕获，让惯性继续
virtual FReply OnMouseButtonUp(
    const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override
{
    if (bAllowLeftClickDragScrolling
        && MouseEvent.GetEffectingButton() == EKeys::LeftMouseButton
        && bLeftMouseButtonDownForScroll)
    {
        bLeftMouseButtonDownForScroll = false;
        if (IsLeftClickDragScrolling())
        {
            FReply Reply = FReply::Handled().ReleaseMouseCapture();
            AmountScrolledWhileLeftMouseDown = 0.f;
            return Reply;
        }
        AmountScrolledWhileLeftMouseDown = 0.f;
    }
    return SListView<ItemType>::OnMouseButtonUp(MyGeometry, MouseEvent);
}
```

`FTableViewDimensions` 按列表方向拆分二维位移：`ScrollAxis` 是滚动方向分量，`LineAxis` 是行排列方向分量。将 `LineAxis` 置零，只保留滚动方向；再除以 `MyGeometry.Scale`，把屏幕像素转换为 Slate 逻辑单位，适配 DPI。

### SDragTileView 的点击重放

TileView 的 Item 往往由更复杂的子控件组成，无法保证所有 Button 都改成 `Precise Click`。因此 `SDragTileView` 在 Tunnel 阶段直接抢走事件：在 `OnPreviewMouseButtonDown` 中记录 `bLeftMouseButtonDownForScroll`、清空累计位移、缓存 `CachedMouseDownGeometry` / `CachedMouseDownEvent`、调用 `EndInertialScrolling(true)`，然后返回：

```cpp
return FReply::Handled().CaptureMouse(this->AsShared());
```

这一步发生在子控件收到按下事件之前，因此 Button 的 `Click Method` 不会影响拖拽。

如果最终没有超过拖拽阈值，就手动把一次完整的点击事件重放给子控件：

```cpp
// 未拖拽，松手时重放一次完整点击
AmountScrolledWhileLeftMouseDown = 0.f;
FSlateApplication& SlateApp = FSlateApplication::Get();
SlateApp.ReleaseAllPointerCapture();

FWidgetPath WidgetPath = SlateApp.LocateWindowUnderMouse(
    CachedMouseDownEvent.GetScreenSpacePosition(),
    SlateApp.GetInteractiveTopLevelWindows(),
    false,
    CachedMouseDownEvent.GetUserIndex());

if (WidgetPath.IsValid())
{
    bReplayingClick = true;
    SlateApp.RoutePointerDownEvent(WidgetPath, CachedMouseDownEvent);
    SlateApp.RoutePointerUpEvent(WidgetPath, MouseEvent);
    bReplayingClick = false;
}
```

`bReplayingClick` 必须保留。重放会再次经过 `OnPreviewMouseButtonDown`，如果没有该标志，父控件会再次捕获鼠标并重放，形成递归。

### 重放路径不能随便构造

`FWidgetPath FSlateApplication::LocateWindowUnderMouse(FVector2D ScreenspaceMouseCoordinate, const TArray<TSharedRef<SWindow>>& Windows, bool bIgnoreEnabledStatus = false, int32 UserIndex = INDEX_NONE)` 会执行完整 Hit Test，构造从窗口根到叶子的 `FWidgetPath`，并更新 `FSlateUser` 的指针位置数据。

不能改用 `GeneratePathToWidgetUnchecked`：

```text
GeneratePathToWidgetUnchecked
  → 只沿 Parent 链反向构造路径
  → 不做 Hit Test
  → 不填充 FSlateUser::VirtualPointerPositions

RoutePointerDownEvent
  → 遍历路径节点计算局部坐标
  → 访问 VirtualPointerPositions[UserIndex]
  → 数组为空 → Index out of bounds 崩溃
```

### SDragScrollBox 的特殊性

`SScrollBox` 与 `STableViewBase` 的滚动基础设施不同：

| 维度 | `SDragListView` | `SDragScrollBox` |
|---|---|---|
| 基类 | `SListView<T>` → `STableViewBase` | `SScrollBox` |
| `ScrollBy` 可见性 | `protected`，子类可调用 | `private`，子类不能直接调用 |
| 速度状态 | 复用基类 `TickScrollDelta` | 自定义 `LeftDragScrollDeltaScreen` |
| Timer | 复用基类标志 | 独立 `LeftDragInertialTimerHandle` |
| 滚动实现 | 直接 `this->ScrollBy(...)` | 复刻 `ScrollByLocal()` |

`SScrollBox` 的 `ScrollBy`、`CanUseInertialScroll`、`DesiredScrollOffset` 都是私有的。`SDragScrollBox` 只能用公开或受保护的 `GetScrollOffset`、`SetScrollOffset`、`Overscroll`、`InertialScrollManager`、`ScrollPanel`、`Orientation` 重新实现同等逻辑。

### 惯性滚动模型

`FInertialScrollManager` 是 Slate 惯性滚动的单点实现，`SScrollBox` 和 `STableViewBase` 各持有一个实例。

其核心接口为 `AddScrollSample(Delta, CurrentTime)`、`UpdateScrollVelocity(InDeltaTime)`、`ClearScrollVelocity(bShouldStopNow)` 和 `GetScrollVelocity()`；构造参数 `SampleTimeout` 默认 0.1 秒。速度是最近采样窗口内的平均速度：

```text
速度 = 窗口内 Δ 总和 / 窗口实际时间跨度
```

采样窗口默认 0.1 秒。刚按下时只有一个样本，跨度为 0，速度被置 0，避免除零。

松手后的衰减由两部分组成：

```text
dv/dt = -k · v - c · sign(v)
```

| 参数 | 默认值 | 单位 | 作用 |
|---|---|---|---|
| `FrictionCoefficient`（`Slate.InertialScroll.FrictionCoefficient`） | 2.0 | 1/秒 | 高速段的百分比衰减 |
| `StaticVelocityDrag`（`Slate.InertialScroll.StaticVelocityDrag`） | 100 | 像素/秒² | 低速段的静态拖曳，保证最终停下 |

高速段以指数衰减为主，低速段以线性衰减为主。这种“百分比 + 静态”的混合模型可以兼顾滑动手感和停止确定性。

```mermaid
stateDiagram-v2
    [*] --> Idle: 控件创建
    Idle --> Sampling: 左键按下
    Sampling --> Sampling: ActiveTimer 每帧<br/>AddScrollSample
    Sampling --> Decaying: 松手 + 已超过阈值
    Sampling --> Idle: 未超阈值松手
    Decaying --> Decaying: UpdateScrollVelocity<br/>ScrollBy(v * dt)
    Decaying --> Idle: 速度归零
    Decaying --> Sampling: 再次按下<br/>ClearScrollVelocity
```

### 残余速度 Bug

早期 `SDragScrollBox` 只在 `OnMouseMove` 中采样。如果用户拖动后停住 50 ms 再松手，由于没有新的 Move 事件，旧样本仍在 0.1 秒窗口内，速度不会归零，列表会继续按之前的速度滚动。

修复方式是把采样移到 ActiveTimer 中，每帧都喂样本，包括 `Delta = 0`：

```cpp
// OnMouseMove：只累加增量，不直接采样
LeftDragScrollDeltaScreen -= ScrollByAmountScreen;

// UpdateInertialScrollProxy：每帧持续采样
if (bLeftMouseButtonDownForScroll && IsLeftClickDragScrolling())
{
    InertialScrollManager.AddScrollSample(
        LeftDragScrollDeltaScreen, InCurrentTime);
}
LeftDragScrollDeltaScreen = 0.f;
```

鼠标停住后持续喂 0，0.1 秒后所有非零旧样本过期，速度自然衰减为 0，松手时不会误触发惯性。

另一个相关坑：不能直接调用 `STableViewBase::UpdateInertialScroll`。它内部用 `IsRightClickScrolling()` 判断状态，对左键拖拽永远返回 false，导致拖拽期间从未采样。自定义控件应自己判断 `bLeftMouseButtonDownForScroll` 和拖拽状态。

## 用法

### 接入步骤

1. 在 UMG 中把原生 `ListView` 替换为 `DragListView`（右键 → Replace With → Drag List View）。
2. 确认 `bEnableLeftClickDragScroll` 为 true。
3. 给列表固定尺寸，确保内容溢出、滚动条 `IsNeeded`。
4. Item 内所有 Button 设置 `Click Method = Precise Click`、`Touch Method = Precise Tap`。
5. 如果使用 `SDragTileView` 的 Tunnel 策略，子控件点击模式可以不改。
6. 用足量数据验证，而不是空列表或少量数据。

### 常用 API

| 方法 | 所属 | 作用 |
|---|---|---|
| `OnPreviewMouseButtonDown` | `SWidget` | Tunnel 阶段提前介入按下 |
| `OnMouseMove` | `SWidget` | 累计位移，超过阈值后滚动 |
| `OnMouseButtonUp` | `SWidget` | 释放捕获或重放点击 |
| `OnMouseCaptureLost` | `SWidget` | 捕获丢失时重置状态 |
| `GetDragTriggerDistance` | `FSlateApplication` | 拖拽阈值，默认 5 像素 |
| `ScrollBy` | `STableViewBase` | 按 Slate 单位滚动 |
| `EndInertialScrolling` | `STableViewBase` | 立即终止当前惯性 |
| `RegisterActiveTimer` | `SWidget` | 注册每帧回调，驱动惯性 |
| `AddScrollSample` / `ClearScrollVelocity` | `FInertialScrollManager` | 喂样本 / 清速度 |
| `LocateWindowUnderMouse` | `FSlateApplication` | Hit Test 构造重放路径 |
| `RoutePointerDownEvent` / `RoutePointerUpEvent` | `FSlateApplication` | 重放按下 / 抬起 |

## 踩坑排查

| 现象 | 根因 | 处理 |
|---|---|---|
| 完全不能拖 | UMG 里仍是原生 ListView | Replace With → Drag List View |
| 完全不能拖，且没有滚动条 | 上级 `SizeBox` 开启 `Size To Content` | 取消勾选，给固定尺寸 |
| 空白能拖，Item 上不能拖 | Button 默认 `Down and Up` 捕获鼠标 | 改 `Precise Click` / `Precise Tap` |
| 重放点击时数组越界 | 用 `GeneratePathToWidgetUnchecked` 构造路径 | 改用 `LocateWindowUnderMouse` |
| 停下后松手仍滚 | 只在 Move 中采样，旧样本未过期 | ActiveTimer 每帧喂样本，包括 0 |
| 左键拖拽没有惯性 | 直接调 `UpdateInertialScroll`，右键判断为 false | 自己判断左键拖拽状态并采样 |
| 再次按下时抖动 | 没有清理上一次惯性速度 | `EndInertialScrolling(true)` 或 `ClearScrollVelocity` |
| 嵌套列表争抢手势 | 内外层同时消费拖拽 | 关闭内层 `EnableLeftClickDragScroll` |
| 分屏/多用户下重放错人 | `UserIndex` 硬编码 0 | 使用 `CachedMouseDownEvent.GetUserIndex()` |

## 检查清单

- [ ] UMG 中列表控件确实是 DragListView，而不是原生 ListView。
- [ ] `bEnableLeftClickDragScroll` 为 true，上级 `SizeBox` 未勾选 `Size To Content`，列表有固定尺寸且内容可溢出。
- [ ] Item 内所有 Button 已设置 `Precise Click` / `Precise Tap`。
- [ ] 列表外层没有 `Visible` 的透明拦截层，拖拽阈值未被随意修改。
- [ ] 松手后惯性可自然停止，鼠标停顿后不会“鬼滚动”；再次按下会清理上一次惯性。
- [ ] 捕获丢失、鼠标离开时会重置状态；重放点击带 `bReplayingClick` 防递归。
- [ ] 嵌套滚动容器只允许一方消费拖拽；多用户场景使用缓存事件的 `UserIndex`。

## 相关章节

- [3.3 可见性与输入事件分发](03-可见性与输入事件分发.md)：Tunnel/Bubble、`FReply` 与鼠标捕获基础。
- [3.6 DragListView 排错与列表接入](06-DragListView排错与列表接入.md)：三个接入坑的排查顺序与 GM 验证。
- [3.1 Slate 与 UMG 框架总览](01-Slate与UMG框架总览.md)：`UWidget` 与 `SWidget` 的桥接关系。

## 来源

- `UI_UMG/UMG左键拖拽滚动与Slate自定义控件开发指南.md`：1. 背景与核心痛点；2. Button Touch/Click Method；3. ScrollBox 与 ListView 左键拖拽；4. Slate 与 UMG 架构关系；5. SDragTileView；6. SDragScrollBox；7. 惯性滚动深度剖析；8. 开发建议与避坑。
- `test.md`：四、用户输入事件分发机制中的鼠标捕获与事件回放示例。

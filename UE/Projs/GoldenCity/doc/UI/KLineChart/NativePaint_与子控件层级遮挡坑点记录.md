# KLineChart NativePaint 与子控件层级遮挡坑点记录

## 背景说明

在开发 `UKLineChartWidget`（K线图自定义组件）的过程中，我们需要在 K线图的顶层显示十字准星及悬浮信息面板（`Canvas_Crosshair`）。
最初，我们尝试将 `Canvas_Crosshair` 作为 `UKLineChartWidget` 的子控件添加在 UMG 中，并试图通过在 C++ 中调用 `Super::NativePaint` 时人为增加传入的 `NextLayerId`（例如 `+10`）来让子控件渲染在 K 线图的自定义绘制内容之上。

**现象**：即使 `LayerId` 传入了足够大的差值，子控件依然会被 `NativePaint` 中自定义绘制的图元（K线实体、网格线等）遮挡。

## 为什么会这样？（原理深度分析）

在 Unreal Engine 的 UMG 与 Slate 渲染架构中，`UUserWidget` 本身并不负责在 `NativePaint` 内部去绘制它的子控件树。
`UUserWidget` 底层对应的 Slate 控件是 `SObjectWidget`。在 Slate 渲染流程中，`SObjectWidget::OnPaint` 的执行顺序有着严格的硬编码机制：

1. **先绘制 UMG 控件树 (WidgetTree)**：
   `SObjectWidget` 首先调用其基类 `SCompoundWidget::OnPaint`（或等效逻辑），这一步会深度遍历并渲染当前 UMG 蓝图里的所有**子控件**（例如挂载在内部的 `Canvas_Crosshair`）。
2. **后执行 NativePaint (自定义覆盖层)**：
   在整个子控件树都已经将对应的 `FSlateDrawElement` 提交（或排队）之后，`SObjectWidget` 才会去调用你重写的 `UUserWidget::NativePaint(...)`。

### Slate 渲染时序图

```mermaid
sequenceDiagram
    participant SObjectWidget
    participant SCompoundWidget
    participant UMG_Children (Canvas_Crosshair)
    participant UUserWidget (UKLineChartWidget)

    SObjectWidget->>SCompoundWidget: 1. 调用 Super::OnPaint()
    activate SCompoundWidget
    SCompoundWidget->>UMG_Children: 递归遍历子控件渲染
    UMG_Children-->>SCompoundWidget: 提交 DrawElements (底层/下层)
    SCompoundWidget-->>SObjectWidget: 返回当前最大 LayerId
    deactivate SCompoundWidget

    SObjectWidget->>UUserWidget: 2. 调用 NativePaint()
    activate UUserWidget
    UUserWidget-->>SObjectWidget: 提交自定义 DrawElements (顶层/覆盖层)
    deactivate UUserWidget
    Note right of UUserWidget: 后提交的元素必然叠加在<br/>原有子控件(UMG_Children)之上
```

由于 Slate 渲染批次（Batching）的处理机制，**后提交的图元数据总是会附着在原有列表的尾部。**
在 Slate 渲染上下文中，`UUserWidget::NativePaint` 设计的初衷就是为了给 Widget 提供一个“后处理绘制”或者说是**顶层覆盖（Overlay）**的能力。因此，无论你在 `Super::NativePaint` 中如何去扭曲 `LayerId`，它本质上是在“子控件已经计算并分配完自己的绘制批次之后”，再把你 `NativePaint` 里的线条和方块硬生生地画在上面。

**核心结论**：**在 `UUserWidget` 内部重写 `NativePaint` 的绘制结果，永远会作为最上层的贴花（Decal/Overlay），覆盖在其包含的所有 UMG 子控件之上。绝对不要试图用 `NativePaint` 来作为子控件的底层背景。**

## 解决方案：提取为同级兄弟节点 (Sibling) 并在外层排列

既然子控件的方案行不通，要将十字准线渲染在 K线图之上，必须利用 UMG 外层的 Slate 排序机制。我们需要将 `Canvas_Crosshair` 提升层级，让它与 `UKLineChartWidget` 成为 **同级的兄弟节点**，并通过 ZOrder 明确指定渲染顺序。

### 操作指南

#### 1. UMG 蓝图结构调整
在 `WBP_KLineChart`（或相关容器）的 UMG 蓝图设计器中，展开左侧的 `Hierarchy`（层级树）。
将 `Canvas_Crosshair` 从 `UKLineChartWidget` 的子级中拖出来，放置在与之同级的 `CanvasPanel` 或 `Overlay` 下。

**正确的层级图示例（基于 CanvasPanel）**：
```text
[Root] CanvasPanel (或者 Overlay)
 ├── UKLineChartWidget    (ZOrder: 0)  <- K线图作为底层
 └── Canvas_Crosshair     (ZOrder: 10) <- 十字准线作为顶层
```

#### 2. ZOrder 配置（关键）
选中 `Canvas_Crosshair`，在右侧的 `Details` 面板中找到 `Slot (Canvas Panel Slot)` 类别。
将 **ZOrder** 属性设置为一个大于 0 的值（推荐为 `10`），而 `UKLineChartWidget` 保持默认的 `0`。

*如果是 Overlay 容器，层级越往下（列表底部），则渲染越在上层，不需要额外调 ZOrder，但设 ZOrder 更为保险。*

#### 3. 锚点(Anchors)同步与尺寸控制
为了让十字线面板与 K线图区域完全对齐且同步响应缩放：
- 在 UMG 中，将两个 Widget 在外层 `CanvasPanel` 中的 **锚点 (Anchors)** 设为完全一致（例如，四角拉伸全覆盖 `Fill`）。
- **(可选) Lua 动态同步方案**：如果你在代码中有动态移动或者调整 K线图尺寸的逻辑，必须在对应的 Lua （如 `WBP_KLineChart.lua`）中让 Crosshair 跟随：

```lua
-- 在蓝图中他们是 Canvas 的兄弟节点，可以通过 Slot 获取布局信息并同步
function WBP_KLineChart:SyncCrosshairLayout()
    local chartSlot = UE.UWidgetLayoutLibrary.SlotAsCanvasSlot(self.KLineChartWidget)
    local crosshairSlot = UE.UWidgetLayoutLibrary.SlotAsCanvasSlot(self.Canvas_Crosshair)
    
    if chartSlot and crosshairSlot then
        -- 同步尺寸
        crosshairSlot:SetSize(chartSlot:GetSize())
        -- 同步位置
        crosshairSlot:SetPosition(chartSlot:GetPosition())
        -- 确保 ZOrder 的绝对统治力
        crosshairSlot:SetZOrder(10)
    end
end
```
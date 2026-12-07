# 3.7 绘制层级与 NativePaint

> `SObjectWidget::OnPaint` 先绘制完整的 UMG 子控件树，再调用 `NativePaint`；因此 `NativePaint` 的产物天然是顶层覆盖，不能拿来当子控件的背景，也不能靠调大 LayerId 把子控件“救”到上面。

## 背景

K 线图组件 `UKLineChartWidget` 需要用 `NativePaint` 绘制 K 线实体、网格线和坐标轴，同时还要显示十字准星与悬浮信息面板 `Canvas_Crosshair`。

最初的层级设计是把 `Canvas_Crosshair` 作为 `UKLineChartWidget` 的子控件：

```text
UKLineChartWidget
 └── Canvas_Crosshair
```

然后在 `NativePaint` 中人为增加传入的 `NextLayerId`（例如 `+10`），希望子控件能渲染在自定义图元之上。

结果无效：无论 LayerId 加多少，十字准星依然被 K 线、网格线等 `NativePaint` 图元遮挡。这不是 LayerId 数值不够大，而是绘制顺序由 `SObjectWidget::OnPaint` 的硬编码结构决定。

## 核心原理

### SObjectWidget 的绘制顺序

`UUserWidget` 本身不负责在 `NativePaint` 中绘制子控件树。底层承载它的是 `SObjectWidget`，其 `OnPaint` 逻辑可以简化为：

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
    // 1. 先绘制 UMG 子控件树
    int32 MaxLayer = SCompoundWidget::OnPaint(
        Args, AllottedGeometry, MyCullingRect, OutDrawElements,
        LayerId, InWidgetStyle, bParentEnabled);

    // 2. 子控件树完成后再执行 NativePaint
    if (CanRoutePaint())
    {
        return WidgetObject->NativePaint(
            Args, AllottedGeometry, MyCullingRect, OutDrawElements,
            MaxLayer, InWidgetStyle, bParentEnabled);
    }

    return MaxLayer;
}
```

```mermaid
sequenceDiagram
    participant SOW as SObjectWidget
    participant SCW as SCompoundWidget
    participant Child as UMG 子控件 Canvas_Crosshair
    participant UW as UUserWidget 子类

    SOW->>SCW: 1. 调用 Super::OnPaint
    activate SCW
    SCW->>Child: 递归遍历并提交子控件 DrawElements
    Child-->>SCW: 返回子控件最大 LayerId
    SCW-->>SOW: 返回 MaxLayer
    deactivate SCW

    SOW->>UW: 2. 调用 NativePaint(MaxLayer)
    activate UW
    UW-->>SOW: 提交自定义 DrawElements
    deactivate UW
    Note over UW: NativePaint 后提交，<br/>位于子控件绘制结果之上
```

### 为什么 LayerId 加多少都没用

Slate 的绘制元素按提交顺序进入 `FSlateWindowElementList`。`SCompoundWidget::OnPaint` 执行时，子控件已经把各自的绘制元素提交完毕；`NativePaint` 是在这之后才执行。

给 `NativePaint` 传入更大的 LayerId，只会让自定义图元在“已经提交的子控件之后”继续往后排，结果是：

- 自定义图元仍然在子控件之上，甚至更高。
- 子控件不会因为 LayerId 变大而被重新排序到前面。
- 试图用 LayerId 让子控件盖住 `NativePaint`，方向本身就是反的。

核心结论：

> **在 `UUserWidget` 内部重写 `NativePaint`，绘制结果永远作为最上层覆盖，盖住其包含的所有 UMG 子控件。绝对不要把 `NativePaint` 当作子控件的底层背景。**

### NativePaint 的适用边界

`NativePaint` 适合：

- 在 Widget 最上层画调试线、选中框、准星。
- 绘制不适合拆成 UMG 控件的动态图元。
- 在子控件之上做后处理式叠加。

`NativePaint` 不适合：

- 作为子控件的背景。
- 需要被子控件遮挡的内容。
- 需要与子控件交错排序的多层内容。

一旦层级需求超出“全部在子控件之下”或“全部在子控件之上”，就应该拆成兄弟节点，用外层容器的排序机制解决。

## 用法

### 兄弟节点 + ZOrder

把 `Canvas_Crosshair` 从 `UKLineChartWidget` 中移出，放到共同的父容器下：

```text
[Root] CanvasPanel
 ├── UKLineChartWidget    ZOrder: 0    ← 底层图表 + NativePaint
 └── Canvas_Crosshair     ZOrder: 10   ← 上层十字准星
```

这样 `UKLineChartWidget` 的 `NativePaint` 只覆盖自己的子树，不会影响同级的 `Canvas_Crosshair`；外层 `CanvasPanel` 按 ZOrder 决定两个兄弟的绘制顺序。

#### CanvasPanel

1. 选中 `Canvas_Crosshair`。
2. 在 Details → Slot (Canvas Panel Slot) 中找到 ZOrder。
3. 设置为大于图表的值，例如 10。
4. 图表保持默认 0。

#### Overlay

`Overlay` 不使用 ZOrder，子节点在层级列表中的顺序决定绘制顺序：

- 列表中越靠下的子节点，越后绘制，显示在越上层。
- ZOrder 主要属于 `CanvasPanelSlot`；容器是 `Overlay` 时不要试图用 ZOrder 调整顺序。

#### 锚点与尺寸

两个 Widget 必须覆盖同一块区域：

- 在父容器中把 Anchors 设为一致，通常使用四角拉伸的 `Fill`。
- Offset 设为 0，或按设计留出相同边距。
- 如果图表尺寸会动态变化，需要在代码中同步十字线容器的尺寸和位置。

Lua 同步示例：

```lua
function WBP_KLineChart:SyncCrosshairLayout()
    local chartSlot = UE.UWidgetLayoutLibrary.SlotAsCanvasSlot(
        self.KLineChartWidget)
    local crosshairSlot = UE.UWidgetLayoutLibrary.SlotAsCanvasSlot(
        self.Canvas_Crosshair)

    if chartSlot and crosshairSlot then
        crosshairSlot:SetSize(chartSlot:GetSize())
        crosshairSlot:SetPosition(chartSlot:GetPosition())
        crosshairSlot:SetZOrder(10)
    end
end
```

如果十字线层只是展示、不接收点击，应把根节点设为 `HitTestInvisible`，避免挡住底层图表的滚轮和拖拽。若内部有可交互子控件，则用 `SelfHitTestInvisible`。详见 3.3。

### 重绘触发条件

`NativePaint` 不是每帧无条件执行。只有在 Widget 需要重绘时，Slate 才会走到 `OnPaint`：

| 条件 | 是否重绘 |
|---|---|
| 控件从未绘制过 | 是 |
| 调用了 `Invalidate(Paint)` | 是 |
| 控件是 Volatile | 是，按波动策略重绘 |
| 布局变化导致几何更新 | 是 |
| 父级缓存命中，且自身无失效 | 否，复用缓存 |
| `Visibility = Collapsed` | 不参与布局和绘制 |
| 超出裁剪矩形 | 被 Culling 跳过 |

因此，动态 K 线数据更新后，如果只改了 C++ 成员变量而没有触发失效，画面不会自动更新。需要：

- 修改影响尺寸的数据时，触发 `Invalidate(Layout)`。
- 只修改绘制内容时，触发 `Invalidate(Paint)`。
- 持续动画或实时图表，按需使用 Volatile，但不要给静态控件无条件开启。

```cpp
Invalidate(EInvalidateWidgetReason::Paint);
```

### 绘制提交与合批

Slate 的绘制分为几个阶段：

```mermaid
flowchart TD
    A["递归 OnPaint"] --> B["收集 FSlateDrawElement"]
    B --> C["FSlateWindowElementList"]
    C --> D["FSlateDrawBuffer"]
    D --> E["FSlateRenderer::DrawWindows"]
    E --> F["转换为顶点/索引数据"]
    F --> G["按渲染状态合批"]
    G --> H["RHI 提交 GPU"]
```

合批的基本条件：

- 相邻绘制元素使用相同的材质、纹理和 Layer。
- 渲染状态连续兼容。
- 中间没有打断批次的元素。

因此：

- 相同材质/纹理的连续元素可以合并为一个 DrawCall。
- Layer 变化会打断连续性，增加批次。
- 大量交替的 ZOrder、材质或纹理切换，会降低合批效率。
- 为了合批而把不同层级的控件强行塞进同一层，可能先破坏绘制正确性。

源文档未明确完整的合批键集合（例如裁剪状态、混合模式等是否全部参与），工程上以“连续且渲染状态兼容”为判断原则。

### LayerId 与 ZOrder 的区别

| 概念 | 所属层 | 作用 |
|---|---|---|
| `LayerId` | Slate 绘制元素 | 控制同一绘制列表中的分层与顺序 |
| `ZOrder` | UMG Slot（如 Canvas Panel Slot） | 控制同一容器内子控件的排列顺序 |
| 子节点顺序 | Overlay / Panel | 后绘制的子节点显示在上层 |

三者都可能影响最终视觉顺序，但作用层级不同。排查遮挡问题时，先确认是 UMG 容器排序问题，还是 `NativePaint` 的提交顺序问题，不要只盯着 LayerId。

## 踩坑排查

### 症状与根因

| 症状 | 根因 | 处理 |
|---|---|---|
| 自定义图元盖住子控件 | `NativePaint` 在子控件之后执行 | 拆成兄弟节点，用 ZOrder 排序 |
| 调大 NativePaint 的 LayerId 仍无效 | 子控件已先提交，LayerId 只能移动自定义图元 | 不要试图用 LayerId 反转顺序 |
| 子控件在设计器中在上层，运行时被盖住 | 设计器层级不等于 `NativePaint` 提交顺序 | 按运行时 `SObjectWidget::OnPaint` 顺序判断 |
| 十字线在图表缩放后错位 | 兄弟节点锚点或尺寸未同步 | 统一 Anchors，代码同步 Slot 尺寸/位置 |
| 十字线挡住图表交互 | 上层节点为 `Visible` | 设为 `HitTestInvisible` 或 `SelfHitTestInvisible` |
| 数据更新但图表不变 | 没有触发 `Invalidate(Paint)` | 修改数据后主动失效 |
| 静态界面持续重绘 | 无条件 Volatile | 只在需要时开启 |
| 边缘发光/阴影被裁掉 | 超出 culling bounds | 使用 `SetCullingBoundsExtension()` |

### 排查顺序

1. 确认遮挡来自 `NativePaint` 还是普通 UMG 兄弟节点。
2. 如果是 `NativePaint` 盖住子控件，不要继续调 LayerId，直接改层级结构。
3. 如果拆成兄弟节点后仍遮挡，检查父容器类型与 ZOrder/子节点顺序。
4. 如果位置不对，检查 Anchors、Offset、Slot 尺寸同步。
5. 如果交互失效，检查上层兄弟节点的 Visibility。
6. 如果画面不更新，检查是否触发 Paint 失效。
7. 如果性能异常，检查 Volatile、绘制元素数量和合批连续性。

### 设计原则

- **NativePaint 只做顶层覆盖。** 需要底层背景时，用单独的兄弟节点放在图表下方。
- **层级关系用容器表达。** 不要用 LayerId 模拟 ZOrder。
- **交互层与展示层分离。** 展示层设为不可命中，交互层保持可命中。
- **尺寸同步只做一处。** 锚点能解决的就用锚点，动态尺寸再写代码同步。
- **先正确，再合批。** 不要为了减少 DrawCall 牺牲层级正确性。

## 检查清单

- [ ] 确认 `NativePaint` 的产物是否必须位于所有子控件之上。
- [ ] 需要被子控件遮挡的内容没有放进 `NativePaint`。
- [ ] 十字线/悬浮层已拆成兄弟节点，而不是图表的子控件。
- [ ] 父容器为 `CanvasPanel` 时设置了正确的 ZOrder。
- [ ] 父容器为 `Overlay` 时确认了子节点顺序。
- [ ] 兄弟节点的 Anchors 一致，尺寸和位置同步。
- [ ] 展示层设置了 `HitTestInvisible` 或 `SelfHitTestInvisible`。
- [ ] 动态数据更新后触发了正确的 `Invalidate`。
- [ ] 静态控件没有无条件开启 Volatile。
- [ ] 自定义绘制超出边界时调整了 culling bounds。
- [ ] 没有为了合批而破坏层级正确性。
- [ ] 理解 LayerId、ZOrder 与子节点顺序的区别。

## 相关章节

- [3.1 Slate 与 UMG 框架总览](01-Slate与UMG框架总览.md)：绘制递归、LayerId、失效与合批的整体流程。
- [3.3 可见性与输入事件分发](03-可见性与输入事件分发.md)：十字线展示层的 Hit Test 配置与平行 Hover。
- [3.4 UMG 动画与防闪烁](04-UMG动画与防闪烁.md)：`RenderOpacity` 的合成与绘制时序。

## 来源

- `UI/KLineChart/NativePaint_与子控件层级遮挡坑点记录.md`：背景说明、`SObjectWidget::OnPaint` 原理、Slate 渲染时序图、兄弟节点 + ZOrder 方案、锚点同步。
- `test.md`：三、Slate 绘制流程与性能优化中的绘制主流程、节点树遍历、合批与 GPU 提交、失效与裁剪条件。

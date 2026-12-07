# UnLua UI层级绑定与平行Hover交互开发记录

## 1. UnLua 子节点访问机制说明

**背景**：
在使用 UnLua 进行 UI 开发时，经常需要在脚本中获取某个蓝图内的子控件并调用其方法。

**规则与坑点**：
在使用 UnLua 时，必须注意：只有**蓝图的根节点**（UserWidget 的自身实例）才具备以 `.xx`（成员名）方式获取内部子节点的特性。
如果将蓝图内的某个具体子容器或子节点（例如一个 CanvasPanel）传递给其他对象绑定，UnLua 无法通过这个子节点引用直接使用 `.xx` 获取同蓝图下的其他平级或下级节点。

**代码示例**：
假设有一个 `WBP_KLineCrosshair` 蓝图，其拥有 `Line_Vertical` 等子节点。
错误的做法（导致找不到成员）：
```lua
-- 试图将自身的一个同名字节点（如一个容器）传出绑定
self.WBP_KLineChart:BindCrosshairWidget(self.WBP_KLineCrosshair)

-- 在 KLineChart 内部接收后，试图通过该节点获取其内部的其他子控件：
-- crosshairWidget 为上述绑定的子容器，访问它的同蓝图成员会得到 nil
local lineV = crosshairWidget.Line_Vertical 
```

正确的做法：
```lua
-- 必须绑定蓝图根节点自身 (self)
self.WBP_KLineChart:BindCrosshairWidget(self)

-- 另一端接收到蓝图根节点实例后，能正确解析其拥有的控件名称
local lineV = crosshairWidget.Line_Vertical
```

## 2. 平行方式实现 Hover (跨节点调用)

**背景**：
在 K线图的设计中，由于渲染遮挡的问题（底层 NativePaint 会强制覆盖自身的 UMG 子控件），需要将负责绘制底层图表的 Widget 与负责展示悬浮十字光标（Hover）的 Widget 拆分为平行的兄弟节点，两者通常均设置为填充满同一片区域（如满屏）。

**结构与类图关系图示**：
```mermaid
graph TD
    ParentCanvas[父容器 Canvas] --> KLineWidget[底层：K线图Widget<br/>负责处理交互与图形NativePaint]
    ParentCanvas --> CrosshairWidget[上层：Hover十字光标Widget<br/>平行兄弟节点,负责悬浮信息展示]
```

**交互实现机制**：
即使分为平行节点，鼠标与触控事件依然由其中的核心逻辑节点（如 `KLineWidget`）接收和计算。
通过跨节点调用传递坐标：底层的 `KLineChart` 捕捉自身范围内的相对坐标/鼠标位置，计算完毕后，调用绑定的平行节点的方法（或直接设置其成员），从而控制平行层内部控件的位置。

**跨节点设置坐标代码示例**：
```lua
-- 在 KLineChart 的交互处理环节，计算出悬浮光标的 X 和 Y 坐标后
-- 跨节点操作平行的 CrosshairWidget：
if self._CrosshairWidget and self._CrosshairWidget.Line_Vertical then
    self._CrosshairWidget.Line_Vertical:SetRenderTranslation(UE.FVector2D(localPos.X, 0))
    self._CrosshairWidget.Line_Horizontal:SetRenderTranslation(UE.FVector2D(0, localPos.Y))
    
    -- 亦可跨节点设置平行节点的文本等
    if self._CrosshairWidget.TextTime then
        self._CrosshairWidget.TextTime:SetText(timeStr)
    end
end
```

## 3. 触碰逻辑 SOP (可见性链路检查)

**背景**：
当我们重构 UI 结构，例如新增了 Canvas 容器或者将组件平行拆分后，经常会遇到“无法点击、无法拖拽”或输入事件丢失的问题。比如：新增的 Canvas 节点和 K 线图节点没有正确设置 `Visibility`（可见性），导致触控失效。

**标准操作流程 (SOP)**：
**“但凡是有触碰逻辑的 UI，都要检查 Visible 链路！”**

1. **确认触发节点自身的可见性**：
   如果当前节点需要接受点击或拖拽等交互事件，其 `Visibility` 必须设置为 `Visible`。
2. **检查外层父级与新增包裹容器**：
   重构时新增的 `CanvasPanel`、`Overlay` 或 `SizeBox` 等包裹层，若其可见性默认变为 `SelfHitTestInvisible` 或 `Hidden`，可能会导致节点自身不响应触碰事件；而如果变为了不恰当的 `Visible`，它自己可能会消费掉底层的事件。必须自顶向下梳理交互意图。
3. **检查同层与上层遮挡节点**：
   如果有一个平行的上层节点（例如满屏的 Hover 展示层）覆盖在交互图表层之上，且该 Hover 层不需要独立处理点击事件，那么它必须被设置为 `HitTestInvisible` 或者 `SelfHitTestInvisible`，以确保其**将触控事件透传给下层的实际交互节点**。
4. **排查方法**：
   在蓝图编辑器中打开 UI 的 Widget Tree，从根节点开始顺着层级链路，逐一选中节点并检查右侧 Detail 面板的 `Visibility` 配置，直至确认为止。

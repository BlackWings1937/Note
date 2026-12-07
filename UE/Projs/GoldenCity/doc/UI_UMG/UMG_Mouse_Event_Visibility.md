# UMG Widget 鼠标事件与 Visibility 属性配置

## 背景知识
在虚幻引擎（UE）的 UMG (Unreal Motion Graphics) 系统中，UI 控件（Widget）能否响应玩家的鼠标点击、拖拽、滚轮缩放等输入事件，严格依赖于控件自身的 `Visibility`（可见性）属性，以及它**所有父级容器**的 `Visibility` 属性配置。

UMG 的事件路由是基于命中测试（Hit Test）的。常见的可见性枚举有：
- **Visible（可见）**：显示，且自身和子节点都能参与命中测试（响应输入）。
- **Hit Test Invisible（自身和子节点不可命中）**：显示，但**自身及其所有子节点**都完全忽略任何输入事件（事件直接穿透）。
- **Self Hit Test Invisible（仅自身不可命中）**：显示，自身忽略输入，但**子节点可以响应**输入。
- **Hidden / Collapsed**：不可见，且不响应任何输入。

**问题痛点**：在开发复杂的 UI（如 K线图 `WBP_KLineChart`）时，如果子节点需要监听鼠标事件，但某一个层级的父节点被错误地设置为了 `Hit Test Invisible`（俗称 nohit），就会阻断命中测试，导致子节点无论怎么设置都无法触发点击或缩放事件。

## 使用案例：K线图（WBP_KLineChart）缩放与点击监听
K线图通常需要支持鼠标左键点击选中数据，以及鼠标滚轮滚动来放大和缩小视图。这就要求捕捉事件的 Widget 必须能够正确接收命中测试。

### 1. 编辑器操作指南
为了确保 `WBP_KLineChart` 能够成功捕捉鼠标事件，需要在 UE 编辑器中进行如下设置：

1. **打开 UI 蓝图**：在 UMG 编辑器中打开 `WBP_KLineChart.lua` 对应的蓝图控件。
2. **选择目标控件**：在 `Hierarchy` (层级树) 中选中需要接收鼠标事件的控件。
3. **设置自身 Visibility**：
   - 在 `Details` (细节) 面板中找到 `Behavior` -> `Visibility`。
   - 将其设置为 **Visible**。
4. **排查父节点层级**：
   - 沿着该控件的树状结构**一路向上检查**所有的母节点（Canvas Panel、Overlay、Size Box 等）。
   - 如果父节点自身也需要处理事件，设置为 **Visible**。
   - 如果父节点只是个容器，不需要处理事件，设置为 **Self Hit Test Invisible**。
   - **绝对不能**将链路上的任何父节点设置为 **Hit Test Invisible**，否则当前控件的事件会被屏蔽！

### 2. 代码调用示例 (Lua 覆盖 UMG 鼠标事件)
在 `WBP_KLineChart.lua` 中，我们可以重写以下生命周期函数来处理输入（前提是 Visibility 设置正确）：

```lua
-- @file: WBP_KLineChart.lua

-- 监听鼠标滚轮事件 (用于 K 线图的缩放)
function WBP_KLineChart:OnMouseWheel(MyGeometry, MouseEvent)
    local WheelDelta = MouseEvent:GetWheelDelta()
    
    if WheelDelta > 0 then
        -- 放大逻辑
        -- self:ZoomIn()
    elseif WheelDelta < 0 then
        -- 缩小逻辑
        -- self:ZoomOut()
    end
    
    -- 返回 Handled() 表示该事件已经被消费，不再向底层传递
    return UE.UWidgetBlueprintLibrary.Handled()
end

-- 监听鼠标按钮按下事件
function WBP_KLineChart:OnMouseButtonDown(MyGeometry, MouseEvent)
    local Key = MouseEvent:GetEffectingButton()
    
    if Key == UE.EKeys.LeftMouseButton then
        -- 鼠标左键点击选中逻辑
    end
    
    return UE.UWidgetBlueprintLibrary.Handled()
end
```

## 结构说明：命中测试 (Hit Test) 传递关系
下图展示了父子节点 Visibility 属性如何影响子节点的事件响应：

```mermaid
graph TD
    Root[Root Canvas Panel]
    Root_SelfHit(Visibility: Self Hit Test Invisible)
    Root_HitInv(Visibility: Hit Test Invisible ❌)
    
    ChildContainer[Middle Overlay]
    ChildContainer_Vis(Visibility: Visible)
    
    TargetWidget[KLineChart Target Widget]
    TargetWidget_Vis(Visibility: Visible ✅)
    
    Root -->|正确配置| Root_SelfHit
    Root_SelfHit --> ChildContainer
    ChildContainer -->|正确配置| ChildContainer_Vis
    ChildContainer_Vis --> TargetWidget
    TargetWidget -->|接收到鼠标事件!| TargetWidget_Vis
    
    Root -.->|错误配置| Root_HitInv
    Root_HitInv -.->|命中测试阻断| TargetWidget
    TargetWidget -.->|无任何反应| NullEvent(事件丢失)
    
    classDef correct fill:#d4edda,stroke:#28a745,stroke-width:2px;
    classDef error fill:#f8d7da,stroke:#dc3545,stroke-width:2px;
    
    class Root_SelfHit,ChildContainer_Vis,TargetWidget_Vis correct;
    class Root_HitInv,NullEvent error;
```

> **补充背景**：UE的底层 Slate 架构在每一帧处理输入时，会从最顶层的 Window 开始向下一层层投射“射线”进行命中测试。如果中途遇到 `Hit Test Invisible`，这条分支的搜索就会立刻终止。这也是为什么“某一个节点被设置成nohit就没触碰了”的底层原因。

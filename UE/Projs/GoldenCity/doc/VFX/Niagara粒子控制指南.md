# UnLua 中 Niagara 粒子系统的控制方法

## 1. 背景知识
在虚幻引擎 (Unreal Engine 5) 中，**Niagara** 是新一代的粒子系统，替代了旧版的 Cascade。在处理游戏逻辑（如选中物体时出现光圈特效，取消选中时光圈消失）时，我们经常需要在 Lua 侧对 Niagara 粒子组件进行精确控制。

与普通的静态网格体 (StaticMesh) 不同，单纯的 `SetVisibility` 只能控制粒子网格或 Sprite 的可见性，但可能无法重置其内部的发射器状态或播放进度。正确的粒子控制通常需要结合显隐 (`SetVisibility`) 与激活动作 (`Activate` / `Deactivate`)，以确保表现逻辑的闭环。

## 2. UE 编辑器配置指南
如果你需要在某个蓝图中（例如 `BP_Bio` 植物蓝图）挂载并控制 Niagara 粒子组件，请遵循以下步骤：
1. 打开对应的蓝图文件（Blueprint）。
2. 在 **Components（组件）** 面板点击 **Add（添加）**，搜索并选择 `NiagaraParticleSystemComponent`。
3. 将其命名为特定的变量名，例如 `NS_PlantCollectionCircle`。
4. 在右侧 **Details（细节）** 面板中进行核心配置：
   - **Niagara System Asset**：选择你想要播放的光圈或特效资产。
   - **Activation（激活）** 分类下：**取消勾选 Auto Activate（自动激活）**。确保粒子生成时不会立刻播放，由代码逻辑接管其初始状态。
   - **Rendering（渲染）** 分类下：如果特效默认需要不可见，可取消勾选 `Visible`。

## 3. UnLua 代码调用示例
在 Lua 脚本中，我们可以通过获取蓝图中声明的组件引用来直接调用其暴露给蓝图的 C++ 接口。

```lua
--- [内部] 设置选中光圈粒子特效的可见性
---@param bVisible boolean true=显示并播放, false=隐藏并停止
function M:_SetCircleEffectVisible(bVisible)
    -- 1. 安全校验：确保组件存在，避免在部分未挂载粒子的蓝图子类上引起空指针异常
    if not self.NS_PlantCollectionCircle then
        _GDC.Logger.LogWarning("BP_Bio", "_SetCircleEffectVisible", "NS_PlantCollectionCircle 组件不存在")
        return
    end
    
    if bVisible then
        -- 2. 显示并激活
        -- 特别注意：UnLua 中 SetVisibility 的重载带有默认参数 (bPropagateToChildren = false)
        -- 在 Lua 中调用时，必须显式传递第二个参数 false，避免 UnLua 将单独的 false 或 true 误判或解析有误
        self.NS_PlantCollectionCircle:SetVisibility(true, false)
        -- Activate 参数传 true 表示 Reset（从头开始播放）
        self.NS_PlantCollectionCircle:Activate(true) 
    else
        -- 3. 停用并隐藏
        self.NS_PlantCollectionCircle:Deactivate()
        self.NS_PlantCollectionCircle:SetVisibility(false, false)
    end
    
    _GDC.Logger.Log("BP_Bio", "_SetCircleEffectVisible", "光圈特效状态: " .. tostring(bVisible))
end
```

## 4. 控制流程说明
以下是控制 Niagara 组件生命周期状态的典型调用时序：

```mermaid
sequenceDiagram
    participant BP_Bio as BP_Bio (Lua)
    participant NS_Comp as NiagaraComponent (C++)

    Note over BP_Bio,NS_Comp: 当选中植物时：开启光圈
    BP_Bio->>NS_Comp: SetVisibility(true, false)
    BP_Bio->>NS_Comp: Activate(true)
    Note right of NS_Comp: 重置发射器并开始播放特效
    
    Note over BP_Bio,NS_Comp: 当取消选中或开始采集时：关闭光圈
    BP_Bio->>NS_Comp: Deactivate()
    Note right of NS_Comp: 停止新粒子的发射
    BP_Bio->>NS_Comp: SetVisibility(false, false)
    Note right of NS_Comp: 强制隐藏画面上残留的正在消亡的粒子
```

## 5. 常见问题解答 (FAQ)

**Q1：只调用 `Deactivate()` 为什么特效没有立刻消失（有残留）？**
> 对于一些拥有较长 LifeTime（生命周期）或 Trail（拖尾）属性的粒子，调用 `Deactivate()` 只会停止新的粒子发射，已经发射出的旧粒子仍会继续存活并在屏幕上渲染，直到自身生命周期结束。如果不希望有任何视觉残留（如快速切换选中目标时），在 `Deactivate()` 后立刻调用 `SetVisibility(false)` 可以直接阻断其渲染。

**Q2：为什么调用了 `Activate(true)` 后粒子完全没反应？**
> 可能有两个原因：
> 1. 蓝图组件名称与 Lua 侧引用变量名拼写不一致。
> 2. 检查对应的 Niagara System 资产内部的 **Loop Behavior** 设置是否正确。如果是只播放一次的 Burst，可能在上一轮生命周期结束后处于彻底死亡的状态；或者是被某些全局遮挡剔除设置给限制了渲染。

**Q3：在 UnLua 中为什么调用 `SetVisibility(false)` 可能会无法正常隐藏或报错？**
> **原因分析**：
> 在虚幻引擎 C++ 接口中，`USceneComponent::SetVisibility` 的定义通常为：
> `void SetVisibility(bool bNewVisibility, bool bPropagateToChildren = false)`
> 
> UnLua 存在某些机制限制（如多重载识别或默认参数占位问题），当你在 Lua 中只传一个布尔值（如 `SetVisibility(false)` 或 `SetVisibility(true)`）时，UnLua 参数转换层可能由于无法确定重载签名，或在对 C++ 默认参数进行退栈处理时，将单独传入的布尔值丢弃或误判为“无有效参数”，进而引发执行无效、或者报错说该方法未正确调用。
> 
> **解决方案**：
> 在 Lua 中调用有默认参数的虚幻引擎接口时，建议**显式地传递所有参数**（即便它们是默认值）。对于 `SetVisibility`，应当始终写为 `SetVisibility(true, false)` 或 `SetVisibility(false, false)`，以向 UnLua 明确指示当前的调用意图，确保参数被正确识别和注入。

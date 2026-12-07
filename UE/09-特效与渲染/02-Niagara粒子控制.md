# 9.2 Niagara粒子控制

> 对 Niagara 组件只调 `SetVisibility` 往往不够：显隐负责“画不画”，`Activate` / `Deactivate` 负责“发射器生不生死”；两者配合，才能让光圈特效应声而现、干净而灭。

## 背景

选中植物时出现光圈、取消选中或开始采集时光圈消失，是典型的“逻辑驱动特效”需求。最初的直觉写法是只切换 `SetVisibility`，但会碰到两类问题：

- 组件被隐藏后再次显示，发射器可能仍停留在上一轮生命周期的状态；
- 只调用 `Deactivate` 时，已经发射的粒子仍会继续存活，画面上留下残影。

Niagara 组件的控制需要把“可见性”和“发射器激活状态”分开理解。

## 核心原理

### SetVisibility 与 Activate / Deactivate

| 接口 | 作用对象 | 效果 |
|---|---|---|
| `SetVisibility(bool, bool)` | 组件渲染 | 控制粒子网格/精灵是否被绘制，不重置发射器 |
| `Activate(bool)` | 发射器 | 激活组件；参数 `true` 表示 Reset，从头播放 |
| `Deactivate()` | 发射器 | 停止新的粒子发射，已存在粒子继续存活至生命结束 |

由此得到两个结论：

1. **只隐藏不停止**：发射器仍在运行，重新显示时可能从中途继续，表现不闭环。
2. **只停止不隐藏**：长生命周期、拖尾粒子会继续渲染，产生残留。

正确顺序：

- 显示：`SetVisibility(true, false)` → `Activate(true)`
- 隐藏：`Deactivate()` → `SetVisibility(false, false)`

```mermaid
sequenceDiagram
    participant Lua as 植物 Lua 逻辑
    participant NS as NiagaraComponent

    Note over Lua,NS: 选中：开启光圈
    Lua->>NS: SetVisibility(true, false)
    Lua->>NS: Activate(true)
    Note right of NS: 重置发射器并从头播放

    Note over Lua,NS: 取消选中 / 开始采集：关闭光圈
    Lua->>NS: Deactivate()
    Note right of NS: 停止新粒子发射
    Lua->>NS: SetVisibility(false, false)
    Note right of NS: 立刻隐藏仍在消亡的旧粒子
```

### 为什么先设可见再激活

如果先 `Activate` 再 `SetVisibility(true)`，在两次调用之间组件仍处于隐藏状态，部分系统可能跳过这一帧的渲染初始化；虽然最终结果通常一致，但“先可见、后激活”语义更清晰：先允许绘制，再让发射器开始产出。

隐藏时则相反：先停发射，再断渲染。这样不会出现“已经隐藏但发射器还在后台跑”的浪费。

### Auto Activate 为什么要关闭

蓝图组件的 **Activation → Auto Activate** 默认可能为开启。若保持开启：

- Actor 生成时粒子立刻播放，无法由代码决定初始状态；
- 首次选中逻辑再调用 `Activate(true)` 会重置一次，造成不必要的闪跳；
- 未选中的植物也会先播一帧再被隐藏。

因此配置时取消勾选 **Auto Activate**，让组件初始为“存在但不播放”，由 Lua 逻辑接管。若特效默认不可见，同时取消 **Rendering → Visible**。

## 用法

### 蓝图配置

1. 打开目标蓝图（例如 `BP_Bio`）。
2. Components 面板 Add → 搜索 `NiagaraParticleSystemComponent`。
3. 命名为明确变量名，例如 `NS_PlantCollectionCircle`。
4. Details 中配置：
   - **Niagara System Asset**：指定光圈/特效资产；
   - **Activation → Auto Activate**：取消勾选；
   - **Rendering → Visible**：按默认可见性需求设置。

```mermaid
flowchart TD
    A["添加 NiagaraParticleSystemComponent"] --> B["指定 Niagara System Asset"]
    B --> C["关闭 Auto Activate"]
    C --> D{"默认是否需要可见"}
    D -- "否" --> E["取消 Visible"]
    D -- "是" --> F["保持 Visible"]
    E --> G["由 Lua 在选中/取消时控制"]
    F --> G
```

### Lua 控制

```lua
--- 设置选中光圈粒子的可见性与播放状态
---@param bVisible boolean true=显示并播放，false=隐藏并停止
function M:_SetCircleEffectVisible(bVisible)
    -- 安全校验：部分子类可能没有挂载该组件
    if not self.NS_PlantCollectionCircle then
        _GDC.Logger.LogWarning("BP_Bio", "_SetCircleEffectVisible",
            "NS_PlantCollectionCircle 组件不存在")
        return
    end

    if bVisible then
        -- UnLua 中必须显式传第二个参数
        self.NS_PlantCollectionCircle:SetVisibility(true, false)
        -- true 表示 Reset，从头播放
        self.NS_PlantCollectionCircle:Activate(true)
    else
        self.NS_PlantCollectionCircle:Deactivate()
        self.NS_PlantCollectionCircle:SetVisibility(false, false)
    end
end
```

### UnLua 显式传参

`USceneComponent::SetVisibility` 的 C++ 声明带有默认参数：

```cpp
void SetVisibility(bool bNewVisibility, bool bPropagateToChildren = false);
```

UnLua 在解析重载与默认参数时，可能对“只传一个布尔值”的调用产生歧义，表现为调用无效或报错。因此项目中统一写成：

```lua
comp:SetVisibility(true, false)   -- 不传给子组件
comp:SetVisibility(false, false)
```

这条规则与 [6.2 Sweep 检测与K2函数签名](../06-碰撞与物理/02-Sweep检测与K2函数签名.md) 中的 K2_ 调用一致：**调用带默认参数的引擎接口时，显式传全所有参数**。

### 池化场景

若 Niagara 组件来自对象池，取出与归还时都要走完整状态机：

- 取出：设置资产、位置、BoundsScale，`Activate(true)`；
- 归还：`Deactivate()` → `SetVisibility(false, false)` → 重置缩放与材质参数。

只做 `SetVisibility(false)` 会把仍在发射的组件还给池子，下一个使用者取出时可能看到上一轮的尾巴。

## 踩坑排查

### 只 Deactivate 后仍有残留

粒子有较长 `LifeTime` 或 `Trail`。`Deactivate` 只停止新粒子，旧粒子会继续渲染到生命周期结束。对快速切换选中目标的场景，必须在 `Deactivate` 后立刻 `SetVisibility(false)` 阻断渲染。

### Activate(true) 没反应

可能原因：

1. 蓝图组件名与 Lua 访问名不一致；
2. Niagara System 的 **Loop Behavior** 配置不适合反复激活，例如一次性 Burst 在结束后进入死亡状态；
3. 组件被隐藏或可见性设置拦截；
4. 资产未正确指定，组件为空。

### SetVisibility 单参数无效

按上一节规则补全 `bPropagateToChildren`，始终传两个参数。

### 粒子被剔除或只显示一部分

检查组件包围盒是否覆盖粒子最大范围，处理方式见 [9.1 渲染剔除与包围盒](01-渲染剔除与包围盒.md)。特效池复用时尤其要重置 BoundsScale。

### 选中状态与特效不同步

把“特效状态”收敛到一个方法（如 `_SetCircleEffectVisible`），所有选中/取消路径都调用它，避免某条分支只改了逻辑没改表现。

## 检查清单

- [ ] 组件已指定 Niagara System 资产。
- [ ] 不需要自动播放时关闭 Auto Activate。
- [ ] 默认不可见时取消 Visible。
- [ ] 显示顺序为 `SetVisibility(true, false)` → `Activate(true)`。
- [ ] 隐藏顺序为 `Deactivate()` → `SetVisibility(false, false)`。
- [ ] 所有 `SetVisibility` 调用都显式传两个参数。
- [ ] 组件缺失时有空值保护。
- [ ] 池化复用时重置 BoundsScale、材质参数与发射器状态。

## 相关章节

- [9.1 渲染剔除与包围盒](01-渲染剔除与包围盒.md)：粒子超出包围盒时被剔除的处理。
- [9.3 3D UI与后处理](03-3D-UI与后处理.md)：3D UI 与场景特效的渲染顺序。
- [8.3 战斗性能热点与对象池优化](../08-寻路、AI与性能优化/03-战斗性能热点与对象池优化.md)：Niagara 特效池的上限、并发与回收策略。
- [6.2 Sweep 检测与 K2 函数签名](../06-碰撞与物理/02-Sweep检测与K2函数签名.md)：UnLua 显式传参规则的同类问题。

## 来源

- `Projs/GoldenCity/doc/VFX/Niagara粒子控制指南.md`：第 1 节背景、第 2 节编辑器配置、第 3 节 UnLua 调用示例、第 4 节控制流程、第 5 节 FAQ。

# 4.6 Spine 与 RetainerBox

> 解决 Spine 动画在 UMG `RetainerBox` 中既要做参数化渐变裁切、又不能出现半透明黑边的问题，核心是同时处理预乘 Alpha、RetainerBox 的二次混合以及材质的混合模式。

## 背景

Spine 动画通常由 `spine-ue` 插件渲染为 UMG 控件。项目里常见的黑边有两个阶段：

1. **导入阶段的原生黑边**：Spine 图集导出了预乘 Alpha（Premultiplied Alpha，PMA），而插件或混合管线按普通 Alpha 处理，半透明边缘被重复乘 Alpha，颜色被压暗。
2. **RetainerBox 阶段的黑边**：原生黑边消除后，把 Spine 放进 `RetainerBox`，再叠加“从上往下渐变消失”的特效材质，半透明边缘再次发黑，甚至原本透明的区域变成整块黑色。

这两个问题的根因不同：前者在资源导出，后者在离屏渲染后的二次混合。只改其中一个环节，另一个阶段仍会复现。

`spine-ue` 的官方说明是**不支持预乘 Alpha 图集**，因此资源源头必须导出非预乘格式。这一点是后续所有材质处理的前提。

## 核心原理

### 直接 Alpha 与预乘 Alpha

- **Straight Alpha（直接 Alpha）**：RGB 与 A 独立存储。50% 透明度的纯白仍是 `[1, 1, 1, 0.5]`，渲染时由引擎计算 `RGB * A`。
- **Premultiplied Alpha（PMA，预乘 Alpha）**：导出时已经把 RGB 乘过 A。同样 50% 透明度的纯白是 `[0.5, 0.5, 0.5, 0.5]`。

如果资源是 PMA，引擎却按 Straight Alpha 再乘一次 A，半透明边缘就会变成 `RGB * A * A`，表现为黑边或脏边。反过来，如果资源是 Straight Alpha，材质却按 PMA 输出而没有手动预乘，边缘也会出现泛白或发黑的残影。

### RetainerBox 的离屏渲染链路

`RetainerBox` 先把内部子控件渲染到一张离屏 Render Target（RT），再把这张 RT 作为纹理交给 `Effect Material`，最后把材质结果画到屏幕。

```mermaid
sequenceDiagram
    participant Child as 子控件（Spine Widget）
    participant RT as 离屏 RenderTarget
    participant Mat as Effect Material
    participant Screen as 屏幕

    Child->>RT: 渲染带透明度的 UI 像素
    Note right of RT: RT 中保存 RGBA<br/>透明区域理论上 A=0
    RT->>Mat: RT 作为 TextureSampler 输入
    Mat->>Screen: 混合后输出到屏幕
```

关键点在最后一步：RT 里的像素已经经历过一次 Alpha 混合。如果 `Effect Material` 仍使用普通 `Translucent` 混合，系统会把整张 RT 再按 Alpha 混合一次，半透明边缘被二次压暗，形成黑色毛边。

### Translucent 与 AlphaComposite

两种混合模式的差异可以用下面的公式表示：

```text
Translucent:
    ScreenColor = MaterialColor * MaterialAlpha
                + BackgroundColor * (1 - MaterialAlpha)

AlphaComposite (Pre-Multiplied Alpha):
    ScreenColor = MaterialColor
                + BackgroundColor * (1 - MaterialAlpha)
```

`AlphaComposite` 不再替材质乘 Alpha。因此材质必须自己完成预乘：

```text
FinalAlpha = TextureSampler.A * GradientMask
FinalColor = TextureSampler.RGB * FinalAlpha
```

只要 `FinalAlpha` 为 0，输出就不会影响背景，透明区域也就不会发黑。这正是 RetainerBox 渐变裁切材质能够“无遮罩贴图、无黑边”的关键。

## 用法

### 第一步：修正 Spine 源资源

在 Spine 编辑器中：

1. 按 `Ctrl+E` 打开导出打包设置。
2. **取消勾选** `Premultiply Alpha`（预乘 Alpha）。
3. **勾选** `Bleed`（溢出/出血），减少线性过滤时周边像素污染造成的白边或黑边。
4. 重新导出并导入 UE。
5. 检查 UE 贴图的 `sRGB` 设置与材质采样方式是否匹配。

这一步解决的是未进入 RetainerBox 时的原生黑边。源资源不正确时，后面的材质技巧只能掩盖问题。

### 第二步：创建 AlphaComposite 材质

新建材质，例如 `M_RetainerBox_SpineGradient`，在 Details 面板设置：

| 设置项 | 值 |
| --- | --- |
| Material Domain | `User Interface` |
| Blend Mode | `AlphaComposite (Pre-Multiplied Alpha)` |

### 第三步：搭建渐变裁切节点

材质需要两类输入：Spine 的 RT 纹理，以及由 UV 的 V 分量生成的渐变遮罩。

```mermaid
flowchart LR
    UV["TextureCoordinate<br/>输出 float2 UV"] --> Mask["ComponentMask<br/>只勾选 G"]
    Start["ScalarParameter<br/>GradientStart"] --> SS["SmoothStep"]
    End["ScalarParameter<br/>GradientEnd"] --> SS
    Mask -->|"Value"| SS
    SS -->|"GradientMask"| OneMinus["OneMinus<br/>按方向选用"]
    OneMinus -->|"FinalAlpha"| MulA["Multiply"]
    Tex["TextureSampleParameter2D<br/>Name = TextureSampler"] -->|"A"| MulA
    MulA -->|"FinalAlpha"| Opacity["Opacity"]
    MulA -->|"FinalAlpha"| MulColor["Multiply"]
    Tex -->|"RGB"| MulColor
    MulColor -->|"FinalColor"| Final["Final Color"]
```

各节点的作用：

- `TextureSampleParameter2D`：必须使用**参数化**纹理采样节点，并命名为 `TextureSampler`。RetainerBox 运行时会把内部 RT 注入这个参数；普通 `TextureSample` 不会被注入。
- `TextureCoordinate`：输出 UV。纵向裁切只使用 V，对应 Green 通道。
- `ComponentMask`：只勾选 `G`，把 float2 抽成 float1。省掉这一步，后面的 `Multiply` 可能出现 `float3 and float2 are undefined` 之类错误。
- `SmoothStep`：把 V 映射为 0 到 1 的平滑渐变，`GradientStart` 与 `GradientEnd` 分别接 `Min`、`Max` 两端。源文档图示为 `GradientStart → Max`、`GradientEnd → Min`，实际方向以预览为准。
- `OneMinus`：翻转渐变方向。方向反了时，原本应为 0 的外部区域会变成 1，透明背景可能显示为黑色。
- 两个 `Multiply`：先算 `FinalAlpha`，再用 `FinalAlpha` 手动预乘 `RGB`。

> 材质输出口在不同 UE 版本中可能显示为 Final Color 或 Emissive Color。这里的目标是把“预乘后的颜色”接到颜色输出，把 `FinalAlpha` 接到 Opacity。

### 第四步：UMG 配置

在 Widget Blueprint 中选中承载 Spine 的 `RetainerBox`：

1. `Effect Material` 设为 `M_RetainerBox_SpineGradient`。
2. `Texture Parameter` 填写 `TextureSampler`，与材质中的参数名完全一致。
3. 确认 RetainerBox 的子控件尺寸和 RT 分辨率能覆盖 Spine 的显示区域。

### 第五步：运行时调节参数

渐变参数可以在 Lua 或蓝图中动态修改，用来制作“从上往下刷出/擦除”的动画。

```lua
-- UnLua：获取 RetainerBox 的动态材质实例并修改标量参数
function UI_Example:UpdateSpineClip(StartRatio, EndRatio)
    local DynMat = self.RetainerBox:GetEffectMaterial()

    if DynMat then
        DynMat:SetScalarParameterValue("GradientStart", StartRatio)
        DynMat:SetScalarParameterValue("GradientEnd", EndRatio)
    end
end

-- 上部 20% 实心，20%~70% 渐变，70% 以下完全透明
self:UpdateSpineClip(0.2, 0.7)
```

蓝图中对应 `GetEffectMaterial` 节点，再调用 `Set Scalar Parameter Value`。如果参数修改没有生效，先确认拿到的是材质实例而不是材质本身。

## 踩坑排查

### 透明背景全黑

**现象**：应用材质后，RetainerBox 背板或 Spine 周围本应透明的区域变成实黑。

**原因**：渐变遮罩方向接反，外部区域的 `FinalAlpha` 为 1；或者材质仍是 `Translucent`，RT 被二次混合。

**处理**：

1. 交换 `SmoothStep` 的 `Min` 和 `Max`，或在后面补 `OneMinus`。
2. 确保遮罩外部区域输出 0。
3. 确认 Blend Mode 是 `AlphaComposite`，不是 `Translucent`。
4. 用材质预览检查 `FinalAlpha`，而不是只看颜色输出。

> 源文档同时写到 RT 背景为全透明 `RGBA=0,0,0,0`，以及“RetainerBox 默认 RT 背景为黑”。不同 UE 版本、RT 清除配置下表现可能不同，排查时应以实际的 RT 内容和 `FinalAlpha` 为准。文档未明确该项目的 RT 清除颜色设置。

### 黑色半透明毛边

**现象**：边缘不是硬黑块，而是一圈发暗的半透明轮廓。

**原因**：使用了 `AlphaComposite`，但没有手动把 `RGB` 与 `FinalAlpha` 相乘；或者源图集仍是 PMA，被重复乘 Alpha。

**处理**：

1. 检查 `TextureSampler.RGB * FinalAlpha → Final Color` 是否存在。
2. 检查 Spine 导出是否关闭 `Premultiply Alpha`。
3. 检查 `FinalAlpha` 是否同时接到 Opacity。
4. 临时把渐变参数调成全覆盖，区分是资源问题还是材质问题。

### float2 与 float3 相乘报错

`TextureCoordinate` 输出 float2，若直接进入 `SmoothStep`，结果仍是多通道。再与 `TextureSampler.RGB`（float3）相乘时类型不匹配。

处理：在 UV 后接 `ComponentMask`，只保留 `G`，得到 float1 后再参与渐变和 Alpha 运算。

### 纹理参数不生效

- 采样节点必须是 `TextureSampleParameter2D`。
- 参数名必须是 `TextureSampler`，并与 RetainerBox 的 `Texture Parameter` 一致。
- 材质必须是 UI Domain。
- 修改参数后确认 RetainerBox 确实在使用该 `Effect Material`。

### 渐变方向随分辨率变化

渐变基于 UV，不是基于像素。若 RetainerBox 的宽高比或 RT 尺寸变化，视觉上的渐变长度会随之变化。需要固定像素范围时，应额外结合控件尺寸计算，而不能只依赖原始 V。源文档未给出这种像素级方案。

## 检查清单

- [ ] Spine 图集导出时关闭 `Premultiply Alpha`，开启 `Bleed`。
- [ ] 材质 Domain 为 `User Interface`。
- [ ] Blend Mode 为 `AlphaComposite (Pre-Multiplied Alpha)`。
- [ ] 使用 `TextureSampleParameter2D`，参数名为 `TextureSampler`。
- [ ] UV 经 `ComponentMask` 只取 `G`。
- [ ] `GradientStart` / `GradientEnd` 的 Min/Max 方向正确。
- [ ] `FinalAlpha = Sampler.A * GradientMask`。
- [ ] `FinalColor = Sampler.RGB * FinalAlpha`。
- [ ] `FinalAlpha` 同时接入 Opacity。
- [ ] RetainerBox 的 `Effect Material` 与 `Texture Parameter` 配置正确。
- [ ] 运行时修改的是动态材质实例。
- [ ] 透明区域实测无黑块、半透明边缘无暗边。

## 相关章节

- [绘制层级与NativePaint](../03-UMG与Slate基础/07-绘制层级与NativePaint.md)：理解 UMG 的绘制顺序、离屏渲染与 NativePaint 的关系。
- 第 9 章“特效与渲染”：材质混合、粒子与后处理相关主题。

## 来源

- `UI_UMG/Spine_RetainerBox半透明黑边与渐变裁切处理.md`
  - 第 2 节：PMA、RetainerBox 渲染机制、Translucent 与 AlphaComposite
  - 第 3 节：Spine 原生黑边处理
  - 第 4 节：材质节点、UMG 配置与避坑
  - 第 5 节：Lua 调用示例

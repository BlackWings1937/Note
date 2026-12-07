**Exploring Widget Rendering**

I'm currently focused on understanding the two distinct rendering spaces for `UWidgetComponent` in Unreal Engine. My current thoughts center on the implications of world space rendering, particularly how it utilizes translucent or masked materials.


**Refining Visual Integration**

I'm currently exploring how to best incorporate the health bar UI into post-processing effects within the scene. My focus is on ensuring a seamless visual integration, rather than just layering it on top.

**Integrating UI Elements**

My current focus is on how to best integrate the health bar UI. I'm investigating rendering it as a 3D translucent mesh via a `UWidgetComponent`, allowing it to be affected by post-processing effects rather than just being layered on screen.

**Adjusting UI Material**

I'm focusing on customizing the `UWidgetComponent`'s material. Specifically, I'm experimenting with setting the Translucency Pass to `Before Post Processing` to ensure the health bar integrates correctly with effects like Bloom and Depth of Field.

**Rendering UI World-Space**

I'm focused on ensuring the health bar is rendered in world space rather than screen space. This is crucial for allowing scene post-processing effects to influence its appearance.

**Confirming World Space**

I've confirmed that the `MaxDrawDistance` property implies world space rendering. This simplifies things, as the UI is already positioned correctly for post-processing.

**Applying Custom Material**

I am now focusing on applying a custom material to the widget component. I've located the engine's default 3D widget materials and will duplicate and modify one to ensure it renders before post-processing effects, specifically disabling "Render After DOF."


在 Unreal Engine 中，默认情况下，在 Viewport 中通过 `AddToViewport` 添加的 2D UI 是完全不会受到场景后处理（如：后处理材质、色调映射 Color Grading、Bloom、景深 Depth of Field、全屏闪红等）影响的，因为它们是在整个 3D 渲染管线结束之后才绘制到屏幕上的。

既然当前的血条是用 **场景 Actor 的 `UWidgetComponent` (World Space)** 来渲染的，那么想要让它被场景后处理效果（比如你前面代码里的 `MI_PostEffectUber` 全屏闪红、虚弱全屏色调变化，或者景深模糊）所包括，需要遵循以下关键步骤：

---

### 第一步：确保 WidgetComponent 的空间设为 World Space（世界空间）

如果组件空间是 `Screen`（屏幕空间），它实际上依然是作为 2D 贴纸直接画在 Viewport 上的，无法参与任何 3D 渲染，自然也无法参与后处理。
- **操作**：在角色/建筑的蓝图（如 `BP_BattleUnit`）中，选中 `HealthBarWidget` 组件，确保 **`Space`（空间）** 属性设置为 **`World`（世界）**。
- *注：根据前一步调查，代码中配置了 `MaxVisibleDistance` 等属性，这说明目前血条已经是 World Space。*

---

### 第二步：修改/自定义 WidgetComponent 的 3D 材质

World Space 的 `WidgetComponent` 在 3D 场景中渲染，本质上是引擎用一个默认的半透明材质（通常是 `Widget3DPassThrough_Translucent`）渲染了一个 3D 面片。
默认情况下，UE 的半透明材质是设置在 **“后处理之后（After Post Processing）”** 进行渲染的，目的是让 UI 保持原色、不被后处理调色或被景深（DOF）弄模糊。

要想让后处理**包括（影响）**血条，我们需要让它在 **“后处理之前（Before Post Processing）”** 渲染。

#### 1. 复制引擎默认材质
1. 在 Content Browser（内容浏览器）中勾选 **Show Engine Content（显示引擎内容）**。
2. 搜索并找到默认材质 **`Widget3DPassThrough_Translucent`**（或者 `Widget3DPassThrough_Translucent_OneSided`）。
3. 将其 **Duplicate（复制）** 一份到你的项目文件夹中，命名为如 **`M_Widget3D_BeforePP`**。

#### 2. 修改材质设置
打开复制出来的材质 `M_Widget3D_BeforePP`，在左侧的 **Details（细节）** 面板中修改以下参数：
* **Translucency Pass（半透明通道）**：从 `After Post Processing` 改为 **`Before Post Processing`（后处理前）**。
* **Render After DOF（在景深后渲染）**：**取消勾选**（如果你希望血条能被相机的景深正常模糊掉）。

#### 3. 应用材质
回到你角色/建筑的蓝图里，选中 `HealthBarWidget` 组件：
* 在 **Rendering（渲染）** 类别下，找到 **`Material`（材质）** 槽位，将默认材质替换为你刚刚创建的 **`M_Widget3D_BeforePP`**。

---

### 第三步：配置后处理材质（Post Process Material）的 Blendable Location

如果你的后处理效果是通过一个 **自定义后处理材质**（比如前面代码中提到的 `MI_PostEffectUber` 屏幕闪红/虚弱效果）来实现的，你需要注意该后处理材质的 **混合位置（Blendable Location）** 属性：

1. 打开你的后处理材质（如 `MI_PostEffectUber` 的父材质）。
2. 在材质属性的 **Post Process Material** 部分，找到 **`Blendable Location`（混合位置）**。
3. 确保它设置为以下之一：
   * **`After Tonemapping`（色调映射后）**：最常用。此时场景颜色已经完成了 3D 绘制和色调调整，血条已经存在于 Scene Color 中，后处理效果会完美覆盖包括血条在内的所有画面。
   * **`Before Tonemapping`（色调映射前）**：也可以，后处理效果会对血条进行调色。
   * *避免使用 `Before Translucency`（半透明前），因为如果混合位置在半透明前，后处理计算时半透明的血条还没画出来，就不会被包括。*

---

### 总结要点

想要后处理影响 3D 血条 UI，秘诀就在于 **“渲染时机的先后顺序”**。通过将 3D UI 材质的半透明通道移到 **`Before Post Processing`（后处理前）**，就能让它写入到场景颜色缓存中，从而像普通的 3D 模型一样被后续的整个后处理管线（Bloom、Vignette、Color Grading、全屏材质特效）所渲染和包裹。
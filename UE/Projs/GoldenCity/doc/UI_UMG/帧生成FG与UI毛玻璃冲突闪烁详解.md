# 帧生成(FG)与 UI 毛玻璃(BackgroundBlur)冲突导致场景闪烁问题详解

> 问题现象：开启帧生成（Frame Generation）后，鼠标悬停熔炉界面第一个槽位弹出的 Tip（UI_Furnace_HoverTips，带毛玻璃效果）下面的 **3D 场景画面出现闪烁和抖动**；不开帧生成一切正常；与画质等级无关。
>
> 结论先行：**这不是 bug 的偶发冲突，而是机制性冲突** —— 毛玻璃控件的实现原理（直接改写 backbuffer 上的场景像素）与帧生成的 UI 处理原理（对比"有 UI / 无 UI"两帧来提取 UI）天然不兼容。两种 FG UI 模式（Slate Redraw / UI Extraction）下毛玻璃都会出问题。

---

## 目录

1. [背景知识](#一背景知识)
2. [项目中的帧生成配置现状](#二项目中的帧生成配置现状)
3. [毛玻璃控件的渲染原理](#三毛玻璃控件的渲染原理)
4. [不开帧生成时的完整渲染时序](#四不开帧生成时的完整渲染时序)
5. [开启帧生成后的完整渲染时序（核心）](#五开启帧生成后的完整渲染时序核心)
6. [为什么偏偏只有"第一个槽位的 Tip"会闪](#六为什么偏偏只有第一个槽位的-tip-会闪)
7. [关键代码索引](#七关键代码索引)
8. [验证方法](#八验证方法)
9. [修复方案对比](#九修复方案对比)
10. [术语表](#十术语表)

---

## 一、背景知识

### 1.1 Backbuffer 与 Present（交换链基础）

显示器上的每一帧画面都来自显存里的一块纹理。Windows 桌面程序使用**交换链（SwapChain）**管理这些纹理：

```
┌─────────────┐   Present   ┌──────────┐
│ Backbuffer  │ ──────────► │  显示器   │
│ (正在绘制)   │  (翻转/拷贝)  │          │
└─────────────┘             └──────────┘
```

- GPU 每一帧把画面画进 **Backbuffer**（后缓冲）；
- 画完后调用 **Present**，把这块纹理交给显示器扫描输出；
- 交换链里通常有 2~3 块 backbuffer 轮转，避免"画到一半被显示"（撕裂）。

**关键点：UE 的 Slate/UMG UI 不走单独的合成器，而是直接画在游戏 backbuffer 上。** 也就是说 backbuffer 的最终内容是：`3D 场景 + UI` 叠加在一起的一张图。

### 1.2 帧生成 / 帧插值（Frame Generation）

帧生成技术（NVIDIA DLSS-FG、AMD FSR3-FI）的思路是：**游戏只渲染一半的真实帧，中间帧由算法"猜"出来**。

```
时间轴 ──────────────────────────────────────────────►

游戏实际渲染:   真实帧T0          真实帧T1          真实帧T2
算法生成:            插值帧T0.5        插值帧T1.5
显示器呈现:   T0    T0.5    T1    T1.5    T2
              │     │       │     │       │
           真实帧  生成帧  真实帧  生成帧  真实帧
```

插值帧的生成依赖**光流（Optical Flow）/ 运动矢量（Motion Vectors）**：算法跟踪每个像素从前一帧到后一帧的移动方向和距离，然后把前一帧的画面"扭"到中间时刻。

**光流的死穴 —— Disocclusion（遮挡暴露区）**：如果某个区域在前一帧被遮挡、后一帧才露出来（或者反过来被盖住），光流拿不到这个区域可靠的运动信息，只能靠周围像素外推填充，会产生**拖影、拉扯、伪影**。

UI 就是典型的遮挡源：Tip 弹出时，它盖住的场景区域在光流眼里就是"突然被盖住"的区域。

### 1.3 帧生成如何处理 UI

FSR3 帧生成明确要求：**插值用的输入画面不能包含 UI**（否则 UI 会被光流当成场景一起"扭"，产生严重伪影）。所以引擎需要向 FG 提供一份 **HUDLess（无 UI 的纯净场景帧）**。

但生成的插值帧上也必须有 UI（否则 UI 会以半帧率闪烁）。FSR UE 插件提供两种方案，由 `r.FidelityFX.FI.UIMode` 控制：

| UIMode | 名称 | 原理 | 特点 |
|--------|------|------|------|
| 0 | **Slate Redraw** | 每个游戏帧把 Slate UI **画两遍**：真实帧上画一遍，插值帧生成后再在插值帧上重画一遍 | UI 质量高，但要求 UI 能安全地一帧渲染两次 |
| 1 | **UI Extraction** | 对比"无 UI 帧"和"有 UI 帧"的**逐像素差值**提取出 UI 层，再把这份 UI 拷贝贴到插值帧上 | UI 只画一遍，但半透明/改写场景像素的 UI 元素提取质量差（官方 tooltip 原话） |

> FSR 插件 cvar 定义见 `Plugins/FSR-570/FSR/Source/FFXFSRSettings/Private/FFXFSRSettings.cpp:370`。

### 1.4 本项目使用哪种帧生成

项目设置界面里的"帧生成"开关，最终走到 `UGDCSettingsLocal::ApplyUpscaleSettings()` 的 FSR 路径（`Source/GoldenCity/UI/SystemSetting/GDCSettingsLocal.cpp:793-801`）：

```cpp
// 7c) FSR Frame Generation
const bool bFIEnabled = bFrameGenerationEnabled && bUpscaleEnabled && IsRunningOnD3D12();
if (bFIEnabled)
{
    SetFSRCVarInt(TEXT("r.FidelityFX.FI.Enabled"), 1);
    SetFSRCVarInt(TEXT("r.FidelityFX.FI.UIMode"), 1);   // ← 注意：项目用的是 UI Extraction 模式
    SetFSRCVarInt(TEXT("r.FidelityFX.FI.UpdateGlobalFrameTime"), 1);
}
```

两个要点：

1. **用的是 FSR3 帧插值，不是 DLSS-FG**。FSR3 FI 不挑显卡，所以 3060 笔记本也能开启 —— 这解释了为什么问题能在 3060 上复现（DLSS-FG 需要 RTX 40 系，3060 根本开不了）。
2. **UIMode 被显式设为 1（UI Extraction）**，不是插件默认值 0。下文第五章以 UIMode=1 为主线讲解，第六章附带说明 UIMode=0 下同样会坏。

---

## 二、项目中的帧生成配置现状

| 配置项 | 值 | 来源 |
|--------|-----|------|
| 帧生成技术 | FSR3 Frame Interpolation | `GDCSettingsLocal.cpp:797` |
| 开关 CVar | `r.FidelityFX.FI.Enabled` | 设置界面"帧生成"开关 → `SetFrameGenerationEnabled()` |
| UI 模式 | `r.FidelityFX.FI.UIMode = 1`（UI Extraction） | `GDCSettingsLocal.cpp:798` |
| 生效条件 | FG 开关打开 **且** 超分开启 **且** D3D12 | `GDCSettingsLocal.cpp:794` |
| 画质等级联动 | 抗锯齿档位为 Low(0) 时强制关闭超分，间接关掉 FG | `GDCSettingsLocal.cpp:618-622` |
| 运行时状态查看 | 控制台 `GDC.DumpUpscaleState`，或 GM 命令 `gfx_info` | `GDCSettingsLocal.cpp:902` |

FG 开关的完整调用链：

```
设置界面 / GM
  └─ UGDCSettingsLocal::SetFrameGenerationEnabled(true)     GDCSettingsLocal.cpp:828
       └─ ApplyUpscaleSettings()                            GDCSettingsLocal.cpp:599
            └─ FSR 路径: r.FidelityFX.FI.Enabled = 1
                         r.FidelityFX.FI.UIMode   = 1       GDCSettingsLocal.cpp:793-801
```

---

## 三、毛玻璃控件的渲染原理

### 3.1 毛玻璃效果的本质

UMG 的 `BackgroundBlur`（Slate 层是 `SBackgroundBlur`）实现"毛玻璃"的方式非常粗暴：**把 backbuffer 上被自己盖住的那块区域拷出来，做高斯模糊，再画回去**。

```
backbuffer 当前内容（场景+底层UI）
        │
        │ ① 按控件矩形拷贝一块区域
        ▼
  临时纹理 ──② 降采样(downsample)──► 更小的纹理
                                        │
                        ③ Kawase/Gaussian 模糊（多pass）
                                        ▼
  backbuffer ◄──④ 放大(upsample)写回原矩形── 模糊后的纹理
```

关键代码链路：

1. `SBackgroundBlur::OnPaint` 生成一个 PostProcess 类型的绘制元素
   （`Engine/Source/Runtime/Slate/Private/Widgets/Layout/SBackgroundBlur.cpp:149`）：

```cpp
FSlateDrawElement::MakePostProcessBlur(OutDrawElements, LayerId, PaintGeometry,
    FVector4f((float)KernelSize, ComputedStrength, (float)RenderTargetWidth, (float)RenderTargetHeight),
    DownsampleAmount, ...);
```

2. Slate 渲染时，该元素走 `ESlateRenderBatchType::PostProcess` 分支。注意此时 **SceneViewportTexture 就是 swapchain 的 backbuffer 本身**（`SlateRHIRenderer.cpp:692-699`：`OutputTextureRHI = SwapChainTextureRHI`），于是 blur 的输入和输出都是 backbuffer
   （`Engine/Source/Runtime/SlateRHIRenderer/Private/SlateRHIRenderingPolicy.cpp:1618-1652`）：

```cpp
case ESlateRenderBatchType::PostProcess:
{
    // ...
    BlurInputs.InputTexture  = Inputs.SceneViewportTexture;   // ← 从 backbuffer 读
    BlurInputs.OutputTexture = Inputs.SceneViewportTexture;   // ← 写回 backbuffer
    BlurInputs.InputRect     = 控件矩形;
    // ...
    AddSlatePostProcessBlurPass(GraphBuilder, BlurInputs);
}
```

3. 具体的模糊 pass（降采样 → Kawase 模糊 → 上采样写回）在
   `Engine/Source/Runtime/SlateRHIRenderer/Private/SlatePostProcessor.cpp:715-788`。

### 3.2 这带来两个重要性质

- **性质 A：毛玻璃会"改写"场景像素。** blur pass 之后，backbuffer 上被控件盖住的区域已经不是原始场景了，而是模糊后的场景。对 FG 来说，这块区域"有 UI 帧"和"无 UI 帧"的差值不是半透明的 UI 图层，而是**一整块被模糊过的场景内容**。
- **性质 B：毛玻璃依赖"读到正确的背景"。** 它采样的必须是"自己下方这一帧的真实画面"。如果采样时刻 backbuffer 里装的是另一帧的内容，模糊出来的就是错位的画面。

正常（无 FG）情况下这两点都没有问题，因为一帧只画一次、Present 一次。开 FG 后整个时序被打乱，两个性质都变成了炸弹。

---

## 四、不开帧生成时的完整渲染时序

```mermaid
sequenceDiagram
    participant Game as 游戏线程
    participant RT as 渲染线程
    participant GPU as GPU
    participant DI as 显示器

    Game->>Game: Tick / Slate 生成绘制元素<br/>(含毛玻璃 PostProcessBlur 元素)
    Game->>RT: 提交渲染命令
    RT->>GPU: ① 渲染3D场景 → backbuffer
    RT->>GPU: ② Slate 绘制 UI → backbuffer
    Note over GPU: 毛玻璃pass：拷贝backbuffer局部<br/>→ 模糊 → 写回backbuffer<br/>（采到的就是本帧场景 ✓）
    RT->>GPU: ③ Present
    GPU->>DI: 显示 (真实帧)
```

每个呈现帧的生命周期：`场景 → UI(含毛玻璃) → Present`，毛玻璃采样的永远是**自己所属这一帧**的场景，完全一致，不会有任何问题。

---

## 五、开启帧生成后的完整渲染时序（核心）

### 5.1 整体时序（UIMode = 1，UI Extraction）

```mermaid
sequenceDiagram
    participant Game as 游戏线程
    participant RT as 渲染线程
    participant FFX as FSR3 FG(FFX交换链)
    participant DI as 显示器

    Note over RT: 帧 N（真实帧）
    RT->>RT: ① 渲染3D场景（不含UI）<br/>= HUDLess 帧
    RT->>FFX: ② 提交 HUDLess 帧（插值输入）
    RT->>RT: ③ Slate 绘制 UI 到 backbuffer<br/>毛玻璃改写场景像素
    RT->>FFX: ④ 提交"场景+UI"完整帧
    Note over FFX: ⑤ 逐像素对比 ②和④，<br/>提取出"UI差分层"并缓存
    FFX->>DI: ⑥ Present 真实帧（场景+UI，毛玻璃正确 ✓）

    Note over FFX: 帧 N+0.5（插值帧，游戏/渲染线程不参与）
    FFX->>FFX: ⑦ 用光流把 HUDLess Tn/Tn+1 插值<br/>生成 Tn+0.5 的纯净场景
    FFX->>FFX: ⑧ 把 ⑤ 缓存的"UI差分层"<br/>原样贴到插值场景上
    FFX->>DI: ⑨ Present 插值帧
```

相关代码位置：

- HUDLess 帧提交给 FG 上下文：`FFXFrameInterpolation.cpp:742`（`ConfigureDesc.HUDLessColor = ...`）
- 完整帧（含 UI）的捕获：`FFXFrameInterpolation.cpp:1182 OnBackBufferReadyToPresentCallback` → `FFXFrameInterpolationCustomPresent::CopyBackBufferRT`
- UIMode=1 时 Present 走 FFX 原生交换链：`FFXD3D12Backend.cpp:1025-1029`（`bUIMode` 为真 → `SetMode(EFFXFrameInterpolationPresentModeNative)`）
- UI 差分提取的参考实现（插件内 shader，逐像素 diff）：`FSR/Shaders/Private/PostProcessFFX_FIAdditionalUI.usf:58-65`

### 5.2 问题出在步骤 ⑤ 和 ⑧

**步骤 ⑤ 的"UI 提取"是逐像素做减法**：`UI差分 = 完整帧 - HUDLess帧`。它假设这个差值是"半透明的 UI 图层"。

但毛玻璃区域满足[性质 A]：blur pass 把场景像素改写成了模糊后的场景。于是提取出来的"UI 差分"里包含的是**一整块真实帧 N 时刻的模糊场景画面**。

**步骤 ⑧ 的"贴 UI"是静态复用**：这份差分层被原样贴到插值帧 Tn+0.5 上。

于是插值帧上出现了时间错位：

```
插值帧 Tn+0.5 的画面构成：

┌────────────────────────────────────┐
│  插值场景（Tn+0.5 时刻，运动补偿过）  │
│        ┌──────────┐                │
│        │ 毛玻璃区域 │                │
│        │ 贴的却是   │  ← 时间错位!    │
│        │ Tn 时刻的  │    比周围画面     │
│        │ 模糊场景   │    "慢了半帧"    │
│        └──────────┘                │
│                                    │
└────────────────────────────────────┘
```

### 5.3 逐帧时间线：为什么看起来是"闪烁 + 抖动"

假设摄像机/场景在持续运动，显示器上实际呈现的帧序列：

```
呈现顺序:   真实Tn        插值Tn+0.5      真实Tn+1       插值Tn+1.5
           ┌─────────┐   ┌─────────┐   ┌─────────┐   ┌─────────┐
场景内容:   │ Tn 场景  │   │Tn+0.5场景│   │Tn+1 场景 │   │Tn+1.5场景│
           │         │   │         │   │         │   │         │
毛玻璃区域: │ 模糊(Tn) │   │ 模糊(Tn) │   │模糊(Tn+1)│   │模糊(Tn+1)│
           │ ←一致→   │   │ ←错位!→  │   │ ←一致→  │   │ ←错位!→ │
           └─────────┘   └─────────┘   └─────────┘   └─────────┘
                              ▲                ▲
                    区域内画面比区域外              再次错位
                    "慢了半帧"，突然回跳
```

- **抖动**：毛玻璃区域内的场景运动速度是外面的 1/2（只在真实帧更新），且每两帧回跳一次 —— 视觉上就是区域里的画面在一卡一卡地"抽搐"；
- **闪烁**：逐像素差分提取没有真正的半透明混合（参考 shader 里就是 `rgb` 直接加减并 clamp），区域边缘和内部会带出提取误差杂色，真实帧/插值帧交替时表现为一明一暗的闪烁。

### 5.4 补充：UIMode = 0（Slate Redraw）时为什么也会坏

如果哪天把 `r.FidelityFX.FI.UIMode` 改回 0，毛玻璃会以另一种方式坏掉（`FFXFrameInterpolation.cpp:1073-1160 OnSlateWindowRendered`）：

1. Slate 正常把 UI 画到 backbuffer（毛玻璃采样真实帧，正确）；
2. 插件把**插值帧拷贝覆盖到 backbuffer**（`:1127 TransitionAndCopyTexture(InterpolatedFrame, BackBuffer)`）；
3. `App.ForceRedrawWindow()` 在同一个 backbuffer 上**第二遍重绘全部 UI**（`:1154`）—— 这次毛玻璃采样到的是**插值帧**的画面。

而插值帧在 Tip 盖住的区域是 disocclusion 区（见 1.2），本身就是光流外推出来的不稳定伪影。于是毛玻璃区域在"真实帧的模糊画面"和"带伪影的插值帧模糊画面"之间交替 → 同样闪烁。

**结论：两种 UIMode 下毛玻璃都会坏，切换 UIMode 不是修复手段。**

---

## 六、为什么偏偏只有"第一个槽位的 Tip"会闪

这是最容易困惑的一点。四个熔炉槽位的 Tip 用的是同一套蓝图、同一个毛玻璃控件，为什么只有第一个槽位闪？

### 6.1 Tip 的弹出位置逻辑

`Content/Script/System/UI/Game/Furnace/Lightweight/UI_Furnace_Main.lua`：

```lua
-- UI_Furnace_Tips 定位：以来源控件顶部中心为基准，优先显示在右侧，空间不足时切到左侧。
local FURNACE_TIPS_OFFSET_X = 70          -- :122
local HOVER_TIPS_PLACEMENT = {
    AUTO_HORIZONTAL = "AutoHorizontal",   -- 优先右侧，越界才切左侧
    ...
}
```

熔炉主界面的布局是：左侧/边缘是 UI 面板（槽位列表），**中间大区域是透明的，直接露出后面的 3D 场景**（大熔炉建筑和场景）。第一个槽位（`UI_Furnace_Item`，最左侧槽位）的 Tip 向右弹出后，**正好悬在中央透明区上方，毛玻璃底下是运动的 3D 场景**；而其他槽位的 Tip 弹出后落在不透明的 UI 面板上。

```
熔炉界面布局示意：

┌─────────────────────────────────────────────┐
│ ┌────┐                                      │
│ │槽位1│→┌─────────┐                         │
│ └────┘ │ Tip(毛玻璃)│ ← 底下是 3D 场景 ✗ 会闪  │
│        └─────────┘      （中央透明区）        │
│ ┌────┐                                      │
│ │槽位2│→┌─────────┐                         │
│ └────┘ │ Tip(毛玻璃)│ ← 底下是不透明UI面板 ✓ 不闪│
│        └─────────┘                         │
│ ...                                        │
└─────────────────────────────────────────────┘
```

### 6.2 为什么"底下是不透明 UI"就不闪

回到 5.2 的提取逻辑：`UI差分 = 完整帧 - HUDLess帧`，然后把差分贴到插值帧上。

- **毛玻璃盖在 3D 场景上**：差分层里是"Tn 时刻的模糊场景"，插值帧周围是"Tn+0.5 的场景"——**内容随时间变化**，每帧都对不上 → 闪；
- **毛玻璃盖在静态 UI 面板上**：差分层里是"模糊后的静态 UI 图案"，真实帧和插值帧上这块区域的内容**完全相同**（面板不动）——静态内容贴到哪一帧都一样，看不出任何异常。

所以"是否闪烁"取决于**毛玻璃底下的内容是否随时间变化**，而不是 Tip 本身有什么区别。这个判据可以推广到全项目：**任何毛玻璃控件，只要它的矩形覆盖到可见的 3D 场景区域，开 FG 后必闪。**

---

## 七、关键代码索引

### 项目侧

| 文件 | 位置 | 作用 |
|------|------|------|
| `Source/GoldenCity/UI/SystemSetting/GDCSettingsLocal.cpp` | :793-801 | 开启 FSR FI，设置 UIMode=1 |
| `Source/GoldenCity/UI/SystemSetting/GDCSettingsLocal.cpp` | :828-836 | `SetFrameGenerationEnabled` 入口 |
| `Source/GoldenCity/UI/SystemSetting/GDCSettingsLocal.cpp` | :902-929 | `GDC.DumpUpscaleState` 调试输出 |
| `Content/Script/System/UI/Game/Furnace/Lightweight/UI_Furnace_Main.lua` | :120-138 | Tip 定位参数（右侧优先、X 偏移 70） |
| `Content/Script/Managers/GraphicsSettingsManager.lua` | — | 画质设置管理器（FG 开关在 C++ 侧） |

### 引擎侧

| 文件 | 位置 | 作用 |
|------|------|------|
| `Engine/Source/Runtime/Slate/Private/Widgets/Layout/SBackgroundBlur.cpp` | :113-170 | OnPaint 生成 PostProcessBlur 元素 |
| `Engine/Source/Runtime/SlateRHIRenderer/Private/SlateRHIRenderer.cpp` | :692-699 | 输出纹理 = swapchain backbuffer |
| `Engine/Source/Runtime/SlateRHIRenderer/Private/SlateRHIRenderingPolicy.cpp` | :1618-1652 | blur 元素采样/写回 backbuffer |
| `Engine/Source/Runtime/SlateRHIRenderer/Private/SlatePostProcessor.cpp` | :715-788 | 降采样→Kawase 模糊→上采样写回 |
| `Engine/Source/Runtime/UMG/Public/Components/BackgroundBlur.h` | :72 | `LowQualityFallbackBrush` 属性 |

### FSR 插件侧（`Plugins/FSR-570/FSR/Source`）

| 文件 | 位置 | 作用 |
|------|------|------|
| `FFXFSRSettings/Private/FFXFSRSettings.cpp` | :370-376 | `r.FidelityFX.FI.UIMode` 定义（两种模式说明） |
| `FFXFrameInterpolation/Private/FFXFrameInterpolation.cpp` | :1073-1160 | Slate Redraw 模式的二次重绘逻辑 |
| `FFXFrameInterpolation/Private/FFXFrameInterpolation.cpp` | :739-746 | HUDLess 帧提交给 FG 上下文 |
| `FFXFrameInterpolation/Private/FFXFrameInterpolationCustomPresent.cpp` | :382-433 | 完整帧（含 UI）的捕获拷贝 |
| `FFXD3D12Backend/Private/FFXD3D12Backend.cpp` | :1025-1029 | UIMode 决定 Present 模式（读取时机：FFX swapchain 创建时） |
| `FSR/Shaders/Private/PostProcessFFX_FIAdditionalUI.usf` | :58-65 | UI 差分提取的逐像素逻辑参考 |

---

## 八、验证方法

在复现机器（3060 笔记本，开 FG）上依次尝试控制台命令：

| 命令 | 预期结果 | 证明什么 |
|------|----------|----------|
| `Slate.AllowBackgroundBlurWidgets 0` | 毛玻璃消失，闪烁立即消失 | 实锤是 blur 采样路径的问题 |
| `r.FidelityFX.FI.Enabled 0` | 闪烁消失，毛玻璃正常 | 实锤与 FG 的因果关系 |
| `r.FidelityFX.FI.ShowDebugView 1` | 可看到 FG 的调试视图（HUDLess/插值过程） | 直观看到插值帧的生成区域 |
| `r.FidelityFX.FI.ShowDebugTearLines 1` | 显示插值帧拼接线 | 确认插值帧在呈现序列中的位置 |
| `GDC.DumpUpscaleState` | 打印 Provider/Mode/FG/UIMode 等状态 | 确认运行时实际生效的配置 |
| `Slate.ForceBackgroundBlurLowQualityOverride 1` | 毛玻璃变 fallback 贴图，闪烁消失 | 验证修复方案 A 的视觉效果 |

> 注意：`Slate.ForceBackgroundBlurLowQualityOverride` 生效后，如果 UMG 里的 BackgroundBlur **没有配置 Low Quality Fallback Brush，该区域会什么都不画**（变成全透明的洞），见 `SBackgroundBlur.cpp:157-166`。

---

## 九、修复方案对比

### 方案 A：FG 开启时毛玻璃全局降级为半透明贴图（推荐）

引擎已内置降级路径：`Slate.ForceBackgroundBlurLowQualityOverride 1` 让所有 `SBackgroundBlur` 不再走 backbuffer 采样，改为绘制一张美术指定的静态笔刷。

- 改动点：`UGDCSettingsLocal::SetFrameGenerationEnabled`（或 `ApplyUpscaleSettings`）里联动设置该 CVar；
- **前置工作**：需要给 UMG 中所有 BackgroundBlur 配置 `Low Quality Background Fallback Brush`（`BackgroundBlur.h:72`），否则降级后背景完全消失；
- 优点：一处改动全局生效，彻底绕开 backbuffer 采样；
- 缺点：毛玻璃视觉效果降级为静态半透明图。

### 方案 B：游戏侧按 FG 状态把 BlurStrength 置 0 + 换替代底图

`SBackgroundBlur::OnPaint` 中 `Strength > 0` 才会走 blur pass（`SBackgroundBlur.cpp:124`）。在 Tip 的 Lua/蓝图里查询 `GetFrameGenerationEnabled()`，开 FG 时 `SetBlurStrength(0)` 并切换一张半透明背景图。

- 优点：只影响指定 UI，可针对不同界面做不同的降级美术效果；
- 缺点：每个带毛玻璃的界面都要改，容易遗漏（项目里 UI_Furnace_HoverTips / UI_Furnace_Tips / UI_Hero_HoverTips / UI_PressureDetails_HoverTips 等都用了 BackgroundBlur）。

### 方案 C：切换 `r.FidelityFX.FI.UIMode = 0`（不可行）

见 5.4：Redraw 模式下毛玻璃会采样到插值帧画面，坏得更直接。官方 tooltip 也明确 UI Extraction 对半透明 UI 有质量问题——毛玻璃属于"改写场景像素的半透明 UI"，两种模式都不兼容。

### 方案 D：引擎/插件层修复（成本最高，长期可考虑）

修改 Slate blur pass，使其在 FG 开启时采样 HUDLess 场景纹理而非 backbuffer，并让 blur 结果作为 HUDLess 的一部分参与插值。需要改引擎 Slate 渲染器与 FSR 插件的资源传递，工作量大且升级引擎时维护成本高。

**建议落地顺序**：短期用方案 A 止血（成本低、全局生效）；视觉要求高的核心界面叠加方案 B 做精细降级。

---

## 十、术语表

| 术语 | 说明 |
|------|------|
| Backbuffer（后缓冲） | 交换链中正在被绘制、等待 Present 的纹理 |
| Present | 把画好的 backbuffer 交给显示器输出的操作 |
| FG / FI | Frame Generation / Frame Interpolation，帧生成/帧插值 |
| 真实帧（Real Frame） | 游戏引擎实际渲染的帧 |
| 插值帧（Interpolated Frame） | FG 算法在两个真实帧之间生成的中间帧 |
| 光流（Optical Flow） | 估计像素在帧间运动方向/距离的算法 |
| Disocclusion（遮挡暴露区） | 因遮挡关系变化导致光流无法跟踪的区域，插值质量差 |
| HUDLess | 不含 UI 的纯净场景帧，FG 插值的标准输入 |
| UIMode | FSR 插件处理"插值帧上的 UI"的模式：0=Slate 重绘，1=UI 差分提取 |
| Kawase Blur | 一种多次迭代降采样的高效模糊算法，Slate 毛玻璃默认使用 |
| `SBackgroundBlur` / `UBackgroundBlur` | Slate 层 / UMG 层的毛玻璃控件 |

# UMG 坐标空间坑：Tip 定位间隙复盘

> 关联文件：`Content/Script/Managers/TipManager.lua`（`_PositionTip` / `GetHoverPosition` / `_GetCanvasScale`）
> 现象：难民头像 `RefugeeHead` 悬停时，Tip 白框和头像之间有一道明显缝隙；邮件奖励 `UI_Mail_Award_Item` 正常贴合。
> 结论：**位置用的是"画布空间"，尺寸用的是"控件本地空间"，两者直接相加。** 只要锚点到画布之间有缩放，结果就会错。

---

## 0. 一句话版本

```lua
tipX = sourceX            +  sourceW
       ↑ 画布空间（已含缩放）   ↑ 控件本地空间（不含缩放）
```

`RefugeeHead` 的祖先链上有 0.85 的缩放：头像在屏幕上只有 `120 × 0.85 = 102` 宽，代码却按 `120` 往右推，Tip 就被多推了 **18 个画布单位**。

---

## 1. 现象与对照组

| 悬停源 | 表现 | `[TipSrc]` 实测 scale |
|---|---|---|
| `RefugeeHead`（任务界面难民头像） | 有缝隙 | **0.85** |
| `UI_Mail_Award_Item_C_0 / C_1` | 正常贴合 | 1.0 |
| `UI_Quest_Award_Item_xx` | 正常 | 1.0 |

几个关键事实：

- 用的是同一个通用物品 Tip（`ShowItemTip`）、同一块画布（`TopWndLayer`）、同一段定位代码。
- 只有锚点控件不同。

所以从一开始就能推出：**差异只可能出在锚点控件这一侧的层级结构上**，跟 Tip 自身、纹理、Tip 内边距都无关。（这个对照组是本次排查最该先用、却被浪费掉的信息，见第 6 节。）

---

## 2. Tip 定位流程（修复前）

```
 sourceWidget (RefugeeHead)
      │
      │ GetCachedGeometry()
      ▼
 ┌──────────────────────────────────────────────────────────────┐
 │ _GetWidgetGeo                                                │
 │   pos  = LocalToAbsolute(geo, (0,0))   → 绝对坐标（含所有缩放） │
 │   size = GetLocalSize(geo)             → 本地尺寸（不含缩放）  │ ← 坑在这里
 └──────────────────────────────────────────────────────────────┘
      │
      ▼
 ┌──────────────────────────────────────────────────────────────┐
 │ _PositionTip                                                 │
 │   sourceLocal = AbsoluteToLocal(canvasGeo, pos)  → 画布空间 ✓ │
 │   sourceX = sourceLocal.X                        → 画布空间 ✓ │
 │   sourceW = size.X                               → 本地空间 ✗ │
 │                                                              │
 │   tipX = sourceX + sourceW + GAP(0)              → 混用！     │
 │   canvasSlot:SetPosition(tipX, tipY)                         │
 └──────────────────────────────────────────────────────────────┘
```

修复前的原始代码：

```lua
-- _GetWidgetGeo
local pos  = UE.USlateBlueprintLibrary.LocalToAbsolute(geo, UE.FVector2D(0, 0))
local size = UE.USlateBlueprintLibrary.GetLocalSize(geo)

-- _PositionTip
local sourceLocal = UE.USlateBlueprintLibrary.AbsoluteToLocal(canvasGeo, viewportPos)
local sourceX = sourceLocal.X or 0     -- 画布空间
local sourceW = sourceSize.X or 0      -- 本地空间（直接拿 GetLocalSize）
-- _ResolveHorizontalSide:
local rightX = sourceX + sourceW + GAP -- 两个不同空间的量相加
```

---

## 3. 根因

### 3.1 Slate 里的三个空间

```
 ┌───────────────────────────────────────────────────────────┐
 │ 绝对空间（Absolute / 桌面像素）                              │
 │   LocalToAbsolute 的输出、AbsoluteToLocal 的输入              │
 └───────────────────────────────────────────────────────────┘
                 ▲  DPI 缩放
 ┌───────────────────────────────────────────────────────────┐
 │ 画布空间（TopWndLayer 本地）                                 │
 │   CanvasSlot:SetPosition / GetPosition 用这个               │
 │   Tip 是画布的直接子控件，tip:GetDesiredSize() 也在这个空间    │
 └───────────────────────────────────────────────────────────┘
                 ▲  中间层：任务界面 → 列表 → UI_Quest_RefugeeFrame
                 ▲  其中某层带 Scale=0.85（RenderTransform / ScaleBox / 动画末帧）
 ┌───────────────────────────────────────────────────────────┐
 │ RefugeeHead 本地空间                                        │
 │   GetLocalSize(geo) = 120 × 120  ← 只在这个空间里成立         │
 └───────────────────────────────────────────────────────────┘
```

各 API 返回值所在的空间：

| API | 返回 | 所在空间 | 是否包含祖先缩放 / RenderTransform |
|---|---|---|---|
| `GetLocalSize(geo)` | 尺寸 | 控件自身本地 | **否** |
| `LocalToAbsolute(geo, p)` | 点 | 绝对 | 是（整条链都算） |
| `AbsoluteToLocal(geo, p)` | 点 | `geo` 所属控件的本地 | 是（逆变换） |
| `widget:GetDesiredSize()` | 尺寸 | 父布局空间 | **否**（RenderTransform 不参与布局） |
| `CanvasSlot:GetPosition()` | 点 | 父画布本地 | — |

**规则：只有同一空间里的量才能相加减。** 点可以借 `LocalToAbsolute → AbsoluteToLocal` 换到别的空间。尺寸不能直接换，要么把"两个角点"分别换过去，要么乘上缩放比例。

### 3.2 为什么 `sourceX` 是对的、`sourceW` 是错的

`LocalToAbsolute(geo, (0,0))` 走的是 `AccumulatedRenderTransform`，祖先的布局缩放和 RenderTransform 全都算进去了。所以拿到的是**渲染后**的左上角，再用 `AbsoluteToLocal` 换到画布空间，结果没问题。

`GetLocalSize(geo)` 只是 `geo.Size`，即控件在**自身坐标系**里分到的大小。祖先怎么缩放，它都返回 120。

### 3.3 图示：缝隙怎么来的

```
画布 X 坐标 →

        340.5                    442.5        460.5
          │                        │            │
          ▼                        ▼            ▼
          ┌────────────────────────┐            ┌──────────────────────────┐
          │                        │            │                          │
          │   RefugeeHead          │◄── 18 ────►│   Tip 白框（修复前）       │
          │   渲染宽度 = 102        │   缝隙      │                          │
          │   (120 × 0.85)         │            │                          │
          └────────────────────────┘            └──────────────────────────┘
          │◄─────────────── 120：GetLocalSize，未缩放 ──────►│

修复后：
          ┌────────────────────────┐┌──────────────────────────┐
          │   RefugeeHead  102     ││   Tip 白框（修复后）       │
          └────────────────────────┘└──────────────────────────┘
                                   ▲
                                 442.5 = 340.5 + 120 × 0.85
```

### 3.4 数值复盘（全部来自日志）

| 量 | 值 | 日志 |
|---|---|---|
| 画布 | `TopWndLayer` 1920.47 × 1080.26 | `[TipCanvas]` |
| `sourceX`（头像左上角，画布空间） | 340.5 | `[TipSide]` |
| `GetLocalSize` | 120 × 120 | `[TipSide] sourceW` / `[TipSrc] localW` |
| 头像到画布的缩放 | 0.85 | `[TipSrc] scale` |
| 头像真实宽度（画布空间） | 102 | `[TipSrc] canvasW` |
| 修复前 tipX | 460.5 | `[TipApply] calc / applied` |
| 修复后 tipX | 442.5 | 340.5 + 102 |
| **缝隙** | **18** | 120 × (1 − 0.85) |

### 3.5 为什么邮件、任务奖励没事

它们的层级里没有缩放，`[TipSrc] scale = 1.0`，`本地尺寸 == 画布尺寸`。混用两个空间也碰巧算对了。**这类 bug 只在带缩放的层级里才会冒出来**，所以测几个普通格子是查不出来的。

### 3.6 两个副特征（以后可用来快速识别同类问题）

1. **只有右侧弹出时才有缝隙。** 左侧分支是 `leftX = sourceX - tipW`，用不到 `sourceW`，不受影响。
2. **缝隙 = 本地宽 × (1 − 缩放)。** 和控件尺寸成正比，不是一个固定像素值。

---

## 4. 修复方案

### 4.1 思路：两角点变换求缩放

不猜缩放从哪来（蓝图 RenderTransform、ScaleBox、动画末帧都可能），直接量：

```
 本地空间                    绝对空间                       画布空间
 (0,0)          ─LocalToAbsolute─►  absTL  ─AbsoluteToLocal(canvas)─►  tl
 (localW,localH) ─LocalToAbsolute─►  absBR  ─AbsoluteToLocal(canvas)─►  br

 scaleX = |br.X - tl.X| / localW
 scaleY = |br.Y - tl.Y| / localH
```

这样中间所有层的缩放都算进去了，DPI 缩放也被 `AbsoluteToLocal(canvas)` 一并抵消，拿到的就是"锚点本地 → 画布本地"的净缩放。

### 4.2 实现代码

**新增工具函数**（`TipManager.lua`，紧跟 `_GetWidgetGeo`）：

```lua
--- 计算 widget 本地空间 → canvas 本地空间的缩放（含祖先 ScaleBox / RenderScale / 动画 RenderTransform）
--- GetLocalSize 是控件自身坐标系尺寸，不含祖先缩放；直接与 canvas 坐标相加会在有缩放的层级里把 Tip 推远
---@param widget UWidget 悬停源控件
---@param canvasGeo FGeometry 宿主画布几何
---@return number|nil scaleX
---@return number|nil scaleY
function TipManager:_GetCanvasScale(widget, canvasGeo)
    if not canvasGeo or not self:_IsWidgetValid(widget) then
        return nil
    end
    local geo = widget:GetCachedGeometry()
    local localSize = UE.USlateBlueprintLibrary.GetLocalSize(geo)
    if not localSize or (localSize.X or 0) <= 0 or (localSize.Y or 0) <= 0 then
        return nil   -- 几何还没布局好（首帧 0×0），交给调用方走旧逻辑
    end
    local absTL = UE.USlateBlueprintLibrary.LocalToAbsolute(geo, UE.FVector2D(0, 0))
    local absBR = UE.USlateBlueprintLibrary.LocalToAbsolute(geo, localSize)
    if not absTL or not absBR then
        return nil
    end
    local tl = UE.USlateBlueprintLibrary.AbsoluteToLocal(canvasGeo, absTL)
    local br = UE.USlateBlueprintLibrary.AbsoluteToLocal(canvasGeo, absBR)
    if not tl or not br then
        return nil
    end
    local sx = math.abs(br.X - tl.X) / localSize.X
    local sy = math.abs(br.Y - tl.Y) / localSize.Y
    if sx <= 0 or sy <= 0 then
        return nil
    end
    return sx, sy
end
```

**`_PositionTip` 中使用：**

```lua
local sourceX = sourceLocal.X or 0
local sourceY = sourceLocal.Y or 0
local sourceW = sourceSize.X or 0
local sourceH = sourceSize.Y or 0

-- sourceSize 是本地尺寸，换算到 canvas 空间后再与 sourceX/Y 相加
local scaleX, scaleY = self:_GetCanvasScale(sourceWidget, canvasGeo)
if scaleX and scaleY then
    if TIP_POS_DEBUG then
        _GDC.Logger.Log("TipManager", "[TipSrc]", "source=", WidgetName(sourceWidget),
            "localW=", sourceW, "localH=", sourceH,
            "scale=", scaleX, scaleY,
            "canvasW=", sourceW * scaleX, "canvasH=", sourceH * scaleY)
    end
    sourceW = sourceW * scaleX
    sourceH = sourceH * scaleY
end
```

**`GetHoverPosition` 同理**（藏品阁 hover 面板用的同一套算法）：

```lua
local sourceW = sourceSize.X or 0
-- sourceSize 是本地尺寸，换算到 canvas 空间后再与 sourceX 相加
local scaleX = self:_GetCanvasScale(sourceWidget, canvasGeo)
if scaleX then
    sourceW = sourceW * scaleX
end
```

### 4.3 设计取舍

| 决策 | 原因 |
|---|---|
| 只修正宽高，不重算 `sourceX/Y` | `sourceX` 本来就是对的（`LocalToAbsolute` 已含缩放）。而且 `ShowTip` 允许调用方传入早先采样的 `viewportPos`，避免拿到失效几何，所以位置保留原来的来源 |
| 返回缩放比例，不直接返回宽高 | 调用点只需乘一下，改动最小。以后别的地方也能直接复用 |
| 取不到时返回 `nil`、走旧逻辑 | 首帧几何是 0×0、控件失效等情况下不会比原来更差 |
| 不用魔数 | 缝隙 = `localW × (1 − scale)`，随控件尺寸和缩放变化，常数补偿必然误伤（见 6.3） |

### 4.4 局限

- 只处理**缩放**。如果锚点带旋转或斜切，两角点相减得到的不是宽度，要改成四角点求包围盒。项目里目前没有这种场景。
- 缩放取的是**悬停那一刻**的几何。如果入场动画还在缩放过程中，Tip 会按当时的瞬时缩放贴边，这是预期行为。

### 4.5 验证结果（修复后日志）

```
[TipSrc] source= RefugeeHead            localW= 120.0 scale= 0.85 canvasW= 102.0
[TipSrc] source= UI_Mail_Award_Item_C_0 localW= 100.0 scale= 1.0  canvasW= 100.0
[TipSrc] source= UI_Mail_Award_Item_C_1 localW= 115.0 scale= 1.0  canvasW= 115.0
[TipSrc] source= UI_Quest_Award_Item_12 localW= 100.0 scale= 1.0  canvasW= 100.0
```

- `RefugeeHead`：缝隙消失。
- scale = 1 的格子：行为和以前完全一样，零回归。

---

## 5. 通用规则（写任何"贴边弹出"逻辑都适用）

### 5.1 Checklist

- [ ] 参与加减运算的每个量，都能说出它属于哪个空间。
- [ ] 锚点的**位置和尺寸都换到目标画布空间**后再计算。
- [ ] 不要假设"锚点到画布之间没有缩放"。ScaleBox、RenderTransform、UMG 动画、DPI 都会引入缩放。
- [ ] 被定位的弹窗应是画布的**直接子控件**。这样 `GetDesiredSize()` 和 `CanvasSlot` 坐标才在同一空间。
- [ ] 验证时用**独立的真值**对照（见 6.4），不要用"代码算的值 == 代码算的值"。
- [ ] 测试用例里至少放一个**带缩放的锚点**。

### 5.2 推荐写法：直接求锚点在画布中的矩形

需要完整矩形的新代码，可以直接用这个模板：

```lua
--- 返回 widget 在 canvas 本地空间中的矩形（左上 x, y, 宽 w, 高 h）
local function GetRectInCanvas(widget, canvas)
    local SBL = UE.USlateBlueprintLibrary
    local geo       = widget:GetCachedGeometry()
    local canvasGeo = canvas:GetCachedGeometry()
    local size      = SBL.GetLocalSize(geo)
    local tl = SBL.AbsoluteToLocal(canvasGeo, SBL.LocalToAbsolute(geo, UE.FVector2D(0, 0)))
    local br = SBL.AbsoluteToLocal(canvasGeo, SBL.LocalToAbsolute(geo, size))
    return tl.X, tl.Y, br.X - tl.X, br.Y - tl.Y
end

-- 用法：右侧贴边
local x, y, w, h = GetRectInCanvas(anchor, hostCanvas)
slot:SetPosition(UE.FVector2D(x + w, y))
```

### 5.3 反面写法

```lua
-- ✗ 位置换了空间，尺寸没换
local pos  = SBL.AbsoluteToLocal(canvasGeo, SBL.LocalToAbsolute(geo, UE.FVector2D(0, 0)))
local size = SBL.GetLocalSize(geo)
slot:SetPosition(UE.FVector2D(pos.X + size.X, pos.Y))

-- ✗ 用 GetDesiredSize 当锚点屏幕尺寸（不含 RenderTransform，也不含祖先缩放）
local size = anchor:GetDesiredSize()

-- ✗ 魔数补偿
slot:SetPosition(UE.FVector2D(pos.X + size.X - 20, pos.Y))
```

---

## 6. 误区复盘：前面为什么查了半天没查对

前一轮排查（DeepSeek）给过几个结论，都不对。这里逐条说清楚错在哪，以及**从哪个信号本可以更早发现**。

### 6.1 误区一："纹理四周有透明边，所以看起来有缝"

**推理：** 头像框贴图 `UI_Mission_RefugeeFrame1` 四周可能有透明像素，所以视觉边缘比控件边缘靠里。

**为什么错：**

1. 单独打开这张 240×240 的贴图，内容是满的，没有透明边，直接被证伪。
2. 即使真有透明边，它也只会让"头像看起来比布局框小"。缝隙会出现在**布局框内部**，大小固定为贴图透明边的比例。而实际偏差是 `120 × (1 − 0.85)`，跟贴图无关。
3. 它没回答最关键的问题：**同一个 Tip，为什么邮件格子不缝？**

**本可以更早发现的信号：** Widget Reflector 里选中头像时，绿框和显示区域不贴合。这说明**控件几何框和实际渲染出的像素区域本身就不一致**，是"有缩放"的信号，不是贴图问题。可惜这条线索被拿去支撑"纹理透明边"了。

### 6.2 误区二："Tip 里 `Top` 的 11.1 内边距造成了缝隙"

**推理：** `[TipFit]` 日志里 `Top` 子控件 `dx = 11.1`，于是认为 Tip 内容向右缩进了 11.1，要在定位时减掉。

**原始日志：**

```
[TipFit] w= Image dx= 0.0  dy= 0.0  size= 394.59 133.01   ← 根控件 SBorder = 白框本身
[TipFit] w= Top   dx= 11.1 dy= 11.1 size= 344.59  83.01   ← 白框里面的内容区
```

**为什么错：**

```
 Tip 根 (dx=0)
 ┌──────────────────────────────────┐ ← 白框就是这一层，左边缘 dx = 0，紧贴 Tip 定位点
 │ 11.1                             │
 │   ┌──────────────────────────┐   │
 │   │ Top（文字、图标等内容）    │   │ ← 11.1 是白框的"内边距"
 │   └──────────────────────────┘   │
 └──────────────────────────────────┘
```

白框是根 `Image`（SBorder），`dx = 0`，它的左边缘就在 Tip 定位点上。11.1 是白框**里面**的 padding，不可能造成白框**外面**的缝隙。把"内容区"误当成了"白框"。

另外顺带一提：`[TipFit]` 的 `dx` 是绝对像素差，`size` 是本地尺寸，这条诊断日志本身也混了空间，只适合判断"是不是 0"，不能拿 11.1 这个数去做补偿运算。

### 6.3 误区三："加一个 `InsetRight = 20` 往回拉"

**为什么错：** 典型的症状补丁。

| 锚点 | 真实偏差 `localW × (1 − scale)` | 减 20 之后 |
|---|---|---|
| `RefugeeHead`（120, 0.85） | 18 | 多拉 2，Tip 压住头像边 |
| 邮件格子（100, 1.0） | 0 | **Tip 盖住格子 20** |
| 未来某个 200 宽、0.5 缩放的控件 | 100 | 仍有 80 的缝 |
| 入场动画播放中 | 每帧不同 | 随机错 |

偏差是一个**函数**，不是常数。用常数补偿只能碰巧对上一种控件，其他全部误伤。用户一眼就判定这是"胡言乱语"，判断是对的。

### 6.4 误区四（最根本）：循环验证

`[TipApply]` 日志：

```
calc= 460.5   applied= 460.5   srcRight= 460.5
```

前一轮把它当成"定位计算完全正确，问题一定在 Tip 内部或资源"的铁证。**这正是整条推理走偏的起点。**

```
           sourceX + sourceW  ──►  calc      ┐
                     │                       ├─ 三者相等，只能说明：
           sourceX + sourceW  ──►  srcRight  │   ① SetPosition 没被布局覆盖
                     │                       │   ② 代码和它自己一致
           SetPosition(calc)  ──►  applied   ┘
                     ▲
                     └── 但 sourceW 本身就是错的，三个值全是"用同一个错误输入算出来的"
```

`srcRight` 和 `calc` 用的是同一个错误的 `sourceW`，相等是必然的。它**排除了"SetPosition 被覆盖"**（这一步是有价值的），但**不能证明 `srcRight` 就是屏幕上头像的右边缘**。

要验证"锚点右边缘是否正确"，必须拿一个**不依赖 `GetLocalSize` 的独立真值**来对照，即本次的两角点变换：

```
srcRight(代码)  = sourceX + GetLocalSize.X        = 460.5
srcRight(真值)  = AbsoluteToLocal(LocalToAbsolute(geo, localSize)).X = 442.5
                                                    ↑ 一对比，18 的偏差立刻暴露
```

### 6.5 被忽略的反证：日志里一开始就有"对不上"的数

早期 `[TipSide]` 里同一排头像：

```
sourceX = 162.0 / 221.5 / 281.0 / 340.5 / 400.0    → 相邻间距 59.5
sourceW = 120 / 120 / 120 / 120 / 120
```

间距 59.5 和宽度 120 放在一起就是不对劲的，说明 `sourceW` 不能直接当屏幕宽度。这个数据从第一份日志就在，但没人追问。

> 补充修正：我在上一轮曾根据"间距 59.5"推测缩放约为 0.5，**这个估计是错的**，实测是 0.85。间距还受列表排布（Entry 间距、重叠排列等）影响，只能作为"数据矛盾"的信号，不能拿来估算缩放。正确做法是像 `[TipSrc]` 那样直接测量。

### 6.6 方法论对照

| 前一轮的做法 | 应该的做法 |
|---|---|
| 先从"看得见的东西"（贴图、Tip 内边距）找原因 | 先用对照组缩小范围：同一 Tip、同一画布，只有锚点不同，问题一定在锚点侧 |
| 用代码自洽（calc == srcRight）证明正确 | 用独立真值验证：把锚点右下角也变换到画布空间，和代码的 `srcRight` 比较 |
| 看到 11.1 就当补偿量 | 先确认这个量在哪个空间、属于哪一层（白框内还是白框外） |
| 用魔数 20 修症状 | 推出偏差公式 `localW × (1 − scale)`，从源头消除 |
| 忽略日志里间距 59.5 vs 宽度 120 的矛盾 | 数据矛盾优先追问，它往往就是根因的入口 |
| 默认"`GetLocalSize` 就是屏幕上的大小" | 每个量标注空间；尺寸跨空间必须变换 |

---

## 7. 诊断日志说明

开关：`TipManager.lua` 顶部附近的 `local TIP_POS_DEBUG = true`。**问题已修复，提交前请改回 `false`。**

| 标签 | 位置 | 含义 | 用法 |
|---|---|---|---|
| `[TipCanvas]` | `DebugTipCanvas` | 本次定位用的宿主画布及尺寸 | 确认坐标基准是不是期望的那块画布 |
| `[TipSide]` | `_ResolveHorizontalSide` | 选边结果、`sourceX/W`、`tipW`、右边缘 | 看选边和输入值 |
| `[TipApply]` | `_PositionTip` | 计算值 / 实际写入值 / `srcRight` | `calc ≠ applied` 说明 SetPosition 被覆盖；**相等不代表锚点正确**（见 6.4） |
| `[TipFit]` | `_PositionTip` | Tip 根和直接子控件相对 Tip 原点的偏移 | 判断白框是否贴着 Tip 原点（dx 为绝对像素，只看是否为 0） |
| `[TipSrc]` | `_PositionTip` | 锚点本地尺寸、到画布的缩放、画布空间尺寸 | `scale ≠ 1` 就是本坑的触发条件 |

以后再遇到"Tip 和格子之间有缝 / 重叠"，先看 `[TipSrc]`：

- `scale ≠ 1`：属于本坑，已自动处理；如果仍有问题，检查是否走了未修复的调用路径。
- `scale = 1` 但视觉仍有缝：锚点的**布局框比可见图标大**，应把内层图标控件作为 `sourceWidget` 传入（参考 `UI_Quest_RefugeeFrame` 传 `self.RefugeeHead`，而不是整个 Entry）。

---

## 8. 改动清单

| 文件 | 改动 |
|---|---|
| `Managers/TipManager.lua` | 新增 `TipManager:_GetCanvasScale(widget, canvasGeo)` |
| `Managers/TipManager.lua` | `_PositionTip`：`sourceW/H` 乘画布缩放；新增 `[TipSrc]` 日志 |
| `Managers/TipManager.lua` | `GetHoverPosition`：`sourceW` 乘画布缩放 |

未改动但确认安全的路径：

- `_ShowCompareTip`：使用主 Tip 的 `CanvasSlot:GetPosition()` + `GetDesiredSize()`。两者都在画布空间（Tip 是画布直接子控件），不受影响。


# 子梳理


1. sourceWidget 取widget的视口坐标(absolute)。

2. 视口坐标+特定Widget的Geo 得出再这个Widget下的坐标
    1. > UE.USlateBlueprintLibrary.AbsoluteToLocal(canvasGeo, viewportPos)

3. 获取sourceWidget的缩放值


## 坐标系

1. 视口坐标系or绝对坐标系
2. 本地空间坐标系

## 有意思的方法

```
    local absBR = UE.USlateBlueprintLibrary.LocalToAbsolute(geo, localSize)
    local br = UE.USlateBlueprintLibrary.AbsoluteToLocal(canvasGeo, absBR)
    // 当前geo下面的控件尺寸
    UE.USlateBlueprintLibrary.GetLocalSize(geo)
```


基本对，但"绝对视口坐标系"这个叫法有点问题。UE 的 Absolute（绝对坐标）不是视口坐标，而是**桌面坐标**。视口坐标是另一套。做 UMG 定位时，常用的其实是下面三类。

## 1. 绝对坐标（Absolute / Desktop Space）

- 原点在**桌面（主显示器）左上角**，不在游戏视口左上角。
- 单位是物理像素，已经包含 DPI 缩放。
- `LocalToAbsolute` 的输出、`AbsoluteToLocal` 的输入、鼠标事件里的 `GetScreenSpacePosition`，都是这个坐标。
- 窗口模式、编辑器 PIE、多显示器下，它会带上窗口在桌面里的偏移。所以**不要直接拿绝对坐标去 `SetPosition`**，它只适合当中转站。

## 2. 视口坐标（Viewport Space）

原点在游戏视口左上角，又分两种单位，很容易混：

| 单位 | 是否除以 DPI 缩放 | 常见来源 |
|---|---|---|
| 像素（Pixel） | 否 | `PlayerController:ProjectWorldLocationToScreen`、`GetViewportSize`、`AbsoluteToViewport` 的 `PixelPosition` |
| Slate 单位（DPI 缩放后） | 是 | `GetMousePositionOnViewport`、`ProjectWorldLocationToWidgetPosition`、`AbsoluteToViewport` 的 `ViewportPosition` |

两者之间差一个 `UWidgetLayoutLibrary.GetViewportScale()`。`AddToViewport` 加到视口的控件，`SetPositionInViewport(pos, bRemoveDPIScale)` 的第二个参数决定传入值按哪种单位解释。

## 3. 控件本地坐标（Local Space）

- **每个控件都有自己的一套**。原点在控件左上角，单位是控件自己的单位。
- 从祖先一路累积下来的布局缩放、RenderTransform、DPI 缩放，都"藏在"这套坐标的变换矩阵里（即 `AccumulatedRenderTransform`）。
- `GetLocalSize(geo)` 返回的就是这套坐标里的尺寸，所以它**不包含任何祖先缩放**。这次的坑就出在这里。
- `CanvasSlot:SetPosition` 用的是**父画布的本地坐标**，不是控件自己的。

## 换算关系

```
            LocalToAbsolute                 AbsoluteToViewport
控件A本地 ─────────────────► 绝对(桌面) ─────────────────────► 视口(像素 / DPI后)
控件B本地 ◄───────────────── 绝对(桌面)
            AbsoluteToLocal(B的geo)
```

两个控件之间互相换算，标准做法是经过绝对坐标中转：`AbsoluteToLocal(geoB, LocalToAbsolute(geoA, p))`。`TipManager` 里锚点到画布的换算就是这样写的。

## 真正要记住的两点

1. **点可以直接换算，尺寸不能。** 上面这些 API 只换算"点"。要把尺寸换到另一套坐标，得把两个角点分别换算后再相减，或者乘缩放比例。这正是 `_GetCanvasScale` 做的事。
2. **布局尺寸和渲染尺寸不是一回事。** `GetDesiredSize` 和 `GetLocalSize` 都是布局层面的值，不含 RenderTransform。`LocalToAbsolute` 得到的则是渲染之后的位置。动画里改了 RenderScale 的控件，这两者一定对不上。

所以更准确的说法是：**一套全局的绝对坐标作中转，每个控件各有一套本地坐标，再加一套视口坐标（分像素和 DPI 两种单位）用来对接世界投影和鼠标。** 平时写 UMG 定位，主要是在"锚点本地 → 绝对 → 目标画布本地"这条链上来回换算。
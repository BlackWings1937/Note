# UMG 子节点槽位（Slot）控件完全详解

> 适用版本：UE4.27 / UE5.x（版本差异在对应章节注明）
> 主题：Unreal Engine 中所有"会为子节点生成特定类型槽位（Slot）"的 UMG 面板控件。
> 阅读提示：初次通读建议先看 **1.6 节的布局总流程**（两遍布局 + 主轴/交叉轴），
> 再逐章看各容器——你会发现每章只是给同一张总流程图换上不同的"尺寸类参数"。

---

## 目录

- [1. 背景知识：什么是槽位（Slot）](#1-背景知识什么是槽位slot)
- [2. CanvasPanel → CanvasPanelSlot](#2-canvaspanel--canvaspanelslot)
- [3. HorizontalBox / VerticalBox → BoxSlot](#3-horizontalbox--verticalbox--boxslot)
- [4. GridPanel → GridSlot](#4-gridpanel--gridslot)
- [5. UniformGridPanel → UniformGridSlot](#5-uniformgridpanel--uniformgridslot)
- [6. Overlay → OverlaySlot](#6-overlay--overlayslot)
- [7. ScrollBox → ScrollBoxSlot](#7-scrollbox--scrollboxslot)
- [8. WrapBox → WrapBoxSlot](#8-wrapbox--wrapboxslot)
- [9. SizeBox → SizeBoxSlot（单子节点）](#9-sizebox--sizeboxslot单子节点)
- [10. Border → BorderSlot（单子节点）](#10-border--borderslot单子节点)
- [11. StackBox → StackBoxSlot（UE5.1+）](#11-stackbox--stackboxslotue51)
- [12. RadialBox → RadialBoxSlot（UE5.1+）](#12-radialbox--radialboxslotue51)
- [13. 使用基类 PanelSlot 的容器（无专属槽位）](#13-使用基类-panelslot-的容器无专属槽位)
- [14. 全参数速查对比表](#14-全参数速查对比表)
- [15. 蓝图 / C++ 中如何访问与修改槽位](#15-蓝图--c-中如何访问与修改槽位)

---

## 1. 背景知识：什么是槽位（Slot）

### 1.1 UMG 与 Slate 的关系

UMG（Unreal Motion Graphics）是 Slate（UE 底层 UI 框架）的可视化封装层：

```
蓝图 / UMG 设计器 (UWidget, UPanelWidget)
        │  RebuildWidget() 时同步
        ▼
Slate 控件 (SWidget, SPanel)
        │  Tick / Paint
        ▼
渲染 (Slate Render → RHI)
```

一个 UMG 控件（`UWidget`）负责在运行时创建并持有对应的 Slate 控件（`SWidget`）。
父控件的"布局逻辑"全部在 Slate 层完成，而**子控件如何被父控件摆放**这件事，
由"槽位"对象来描述。

### 1.2 槽位（Slot）是什么

**槽位 = 子控件贴在父控件上时携带的一组布局参数。**

当你把一个按钮拖进 CanvasPanel，按钮本身并不知道自己在哪；
真正记录"锚点在哪、偏移多少、ZOrder 是多少"的，是父容器为这个按钮**生成的那个槽位对象**。

```
UPanelWidget（父容器）
   │ AddChild(子控件) 时内部调用 BuildSlot()
   ▼
UPanelSlot（槽位对象，每种容器一种类型）
   ├─ Padding            （内边距，所有槽位共有）
   ├─ HorizontalAlignment（水平对齐，所有槽位共有）
   ├─ VerticalAlignment  （垂直对齐，所有槽位共有）
   └─ …各容器特有参数    （锚点 / 行列号 / Fill 权重 …）
```

对应 Slate 层也是同样的结构：

```
SPanel
  └── FSlot（基类）
        ├── SCanvas::FSlot        ← UCanvasPanelSlot
        ├── SHorizontalBox::FSlot ← UHorizontalBoxSlot
        ├── SGridPanel::FSlot     ← UGridSlot
        └── …
```

### 1.3 为什么不同容器要生成不同类型的槽位

因为每种容器的布局规则不同，需要的参数也不同：

- CanvasPanel 用**绝对坐标 + 锚点** → 槽位需要 Anchors / Offsets / Alignment / ZOrder
- 水平/垂直盒子按**顺序排列、按权重分配剩余空间** → 槽位需要 Size(Auto/Fill+权重)
- 网格按**行列索引**摆放 → 槽位需要 Row / Column / RowSpan / ColumnSpan

所以父容器在 `AddChild` 时会调用自己的 `BuildSlot()`（C++）/ UMG 设计器拖拽时自动
创建对应类型的 Slot 对象。**槽位类型由父容器决定，与子控件类型无关**——同一个按钮，
放进 CanvasPanel 得到 CanvasPanelSlot，放进 VerticalBox 得到 VerticalBoxSlot。

### 1.4 所有槽位的公共基类：UPanelSlot

| 参数 | 蓝图显示名 | C++ 字段 | 意义 |
|---|---|---|---|
| 内边距 | Padding | `Padding` (FMargin: Left/Top/Right/Bottom) | 槽位边框与子控件之间的空隙 |
| 水平对齐 | Horizontal Alignment | `HorizontalAlignment` | 子控件在槽位内水平方向如何对齐（见下表） |
| 垂直对齐 | Vertical Alignment | `VerticalAlignment` | 子控件在槽位内垂直方向如何对齐 |

对齐枚举：

```
EHorizontalAlignment : HAlign_Fill / HAlign_Left / HAlign_Center / HAlign_Right
EVerticalAlignment   : VAlign_Fill / VAlign_Top  / VAlign_Center / VAlign_Bottom
```

对齐的直观效果（槽位比子控件大时才有意义；Fill 时子控件拉伸填满槽位）：

```
槽位区域 ┌─────────────────────┐
         │                     │
 Fill →  │ [控件被拉伸填满整个槽位] │
         │                     │
 Left →  │ [控件]              │
 Center→ │       [控件]        │
 Right → │              [控件] │
         └─────────────────────┘
```

### 1.5 覆写槽位生成的 UE 控件全清单

以下控件会生成**专属槽位子类**（本教程逐一详解）：

| 父容器 | 生成槽位类型 | 子节点数 | 布局风格 |
|---|---|---|---|
| CanvasPanel | CanvasPanelSlot | 多 | 绝对坐标 + 锚点 |
| HorizontalBox | HorizontalBoxSlot | 多 | 水平流式 + 权重 |
| VerticalBox | VerticalBoxSlot | 多 | 垂直流式 + 权重 |
| GridPanel | GridSlot | 多 | 自由网格（行列+跨度） |
| UniformGridPanel | UniformGridSlot | 多 | 均分网格 |
| Overlay | OverlaySlot | 多 | 层叠（同区域叠放） |
| ScrollBox | ScrollBoxSlot | 多 | 可滚动流式 |
| WrapBox | WrapBoxSlot | 多 | 自动换行流式 |
| SizeBox | SizeBoxSlot | **单** | 尺寸约束 |
| Border | BorderSlot | **单** | 背景 + 单内容 |
| StackBox (UE5.1+) | StackBoxSlot | 多 | 盒式流式（ScrollBox 简化替代） |
| RadialBox (UE5.1+) | RadialBoxSlot | 多 | 环形/扇形排列 |

以下容器**只使用基类 PanelSlot**（无专属参数），见第 13 节：
WidgetSwitcher、NamedSlot、ScaleBox、SafeZone、ExpandableArea、
WindowTitleBarArea、RetainerBox、InvalidationBox 等。

---

### 1.6 布局的底层流程：Measure 与 Arrange（理解一切槽位的钥匙）

> 本节是整篇教程的"总纲"。所有槽位的参数（锚点、权重、跨度、对齐……）
> 都只是这套总流程里的某一步。先看懂本节，后面各章的"布局流程"小节
> 就都只是在给同一张总流程图填上各容器特有的参数。

#### 1.6.1 两遍布局：先"汇报期望"，再"裁决分配"

Slate 对整棵控件树每一帧都跑两遍：

```
第 1 遍 Measure（自底向上）——子控件向上"汇报我想要多大"
  每个控件调用 ComputeDesiredSize() 算出自己的期望尺寸（Desired Size）
  （文本=排版后的宽高；Image=贴图尺寸；Button=内容+内边距……）
  父容器汇总子项后得到自己的期望尺寸，继续向上汇报
        │
        ▼
第 2 遍 Arrange（自顶向下）——父容器向下"裁决你实际多大"
  根控件（全屏）把屏幕尺寸逐层分给子控件
  每个父容器拿到自己被分配的空间后，按槽位参数切成"槽位矩形"
  矩形分给子控件，子控件再拿着矩形继续向下分配……
```

关键区别——这也是"子控件没有大小"这句话的真正来源：

| | 期望尺寸（Desired Size） | 实际分配尺寸（Layout Size / 槽位矩形） |
|---|---|---|
| 谁决定 | 控件自己（根据内容） | 父容器（根据槽位参数） |
| 传递方向 | 自底向上汇报 | 自顶向下分配 |
| 作用 | 决定 Auto 槽、决定容器"最低需要多少" | 子控件真正占用的最终区域 |
| 如何控制 | 间接（改内容 / WidthOverride 等） | 直接（改槽位参数） |

> 修正一句话：子控件**知道自己的期望尺寸**，但**不知道最终被分配多大**。
> 最终大小由父容器的槽位裁决，且每帧裁决一次。

#### 1.6.2 期望尺寸 vs 分配尺寸：四种关系（含"期望比分配大"）

先给结论：**最终生效的一定是父容器分配的槽位矩形**，不是子控件的期望尺寸。

| 分配 vs 期望 | 结果 | 此时起作用的是 |
|---|---|---|
| 分配 > 期望 | 槽位有富余空间 | Alignment 决定子控件停在哪；Fill 则拉伸填满 |
| 分配 == 期望 | 刚好占满 | 对齐无视觉差别 |
| 分配 < 期望 | 子控件被压缩到分配尺寸 | 内容超出的部分被裁剪 / 文本省略号 / ScaleBox 缩放 |
| 分配 = 0 | 子控件不可见 | 典型：Auto 父容器里的 Fill 槽（见 3.4 坑位说明） |

**期望比分配大，怎么办？** 子控件不会"撑破"槽位——它被压缩到分配尺寸，
绘制时超出部分被裁掉。UI 控件没有"硬碰撞"，压缩不报错、不改父子结构，
只是显示不全。常见表现：
- 文本：换行 / 截断加省略号（受 Text Overflow Policy 控制）
- 图片：按 Image 的 Stretch 属性裁剪或缩放
- 想"完整塞进去"：外面包一层 ScaleBox（等比缩放，见第 13 节）

#### 1.6.3 主轴 vs 交叉轴（两个必须分清的方向）

"主轴/交叉轴"不是 UMG 专有名词，凡是流式布局（一个挨一个排）都有，
CSS flexbox、Unity 的 HorizontalLayoutGroup 同理。定义：**以容器的排列方向为参照**。

```
HorizontalBox（水平排列）            VerticalBox（垂直排列）
  主轴 = 水平 x                       主轴 = 垂直 y
  ┌──┬──┬──┬──┬──┐                  ┌─────────┐
  │A │B │C │D │E │ ← 子项沿主轴排    │ A       │ ← 子项沿主轴排
  └──┴──┴──┴──┴──┘                  ├─────────┤
  交叉轴 = 垂直 y                     │ B       │
  （每个槽位都占满盒子的高）          ├─────────┤
                                     │ C       │
  主轴尺寸 ← 由 Size Rule 决定       └─────────┘
  （Auto=期望 / Fill=权重分配）       交叉轴 = 水平 x
  交叉轴尺寸 ← 固定 = 盒子交叉轴整条  （每个槽位都占满盒子的宽）
```

一句话记忆：
- **主轴**：按"怎么排"算尺寸——Auto 按内容、Fill 按权重瓜分剩余。
- **交叉轴**：不分权重，每个槽位都拿满盒子交叉轴的整条。所以只要子控件
  在交叉轴上比槽位小，**交叉轴的对齐参数就必然生效**——这正是第 3 章 3.5 节
  "槽位分到的区域比子控件大"最常见的情形。

#### 1.6.4 通用布局流程图（所有槽位共用一套骨架）

每个子控件的布局都是下面 4 步，唯一不同的是第 ① 步"尺寸类参数"：

```
┌───────────────────────────────────────────────┐
│ 父容器拿到自己的一块空间（由它的父级分配）         │
└───────────────────┬───────────────────────────┘
                    ▼
  ① 读取"尺寸类"参数，把空间切成一个个槽位矩形
     Box         → Size.Rule(Auto/Fill) + Value(权重)
     Canvas      → Anchors + Offsets + bAutoSize
     Grid        → ColumnFill/RowFill + 行/列期望宽高
     UniformGrid → 总尺寸 ÷ (列数, 行数) 均分
     SizeBox     → Min/Max/Override 约束期望尺寸
     RadialBox   → Diameter + 角度参数
                    ▼
  ② 得到槽位矩形（可能 大于 / 等于 / 小于 子控件期望尺寸）
                    ▼
  ③ 读取"定位类"参数，在槽位矩形内摆放子控件
     └─ Padding   先把矩形四周挖空（矩形内缩）
     └─ H/V Align 再决定子控件停哪（Fill=拉伸，其他=靠边/居中）
                    ▼
  ④ 子控件拿到最终矩形；若它也是容器 → 递归进入它的 ①
```

> 一句话记住：**先读尺寸类参数切矩形（①），再读定位类参数摆控件（③）**。
> 第 3 章 HorizontalBox 的 3.3 节是"① 切矩形"，3.5 节是"③ 摆控件"——
> 它们是一前一后的两步，不是两套并行规则。

#### 1.6.5 对照 Unity / Cocos：为什么 UMG 的概念显得多

概念多不是因为规则复杂，而是因为 UMG 把"期望"和"分配"明确拆成两层，
每类容器又用不同参数实现同一张骨架图：

| UMG | Unity UGUI | Cocos Creator | 含义 |
|---|---|---|---|
| Desired Size（期望尺寸） | preferredWidth/Height | contentSize | 控件"想要"多大 |
| 槽位矩形（分配尺寸） | 布局后的 actualWidth/Height | 被父级 Layout 修改后的尺寸 | 控件"实际"多大 |
| H/V Alignment | childAlignment | alignment + 父级 Layout | 富余空间里停在哪 |
| Fill + Value 权重 | flexibleWidth/Height | —（无直接对应） | 剩余空间按比例瓜分 |

Unity / Cocos 里"期望"和"实际"混在同一个属性上，所以你感觉不到两层；
UMG 把它们拆开，并让每类容器各自实现"切矩形"这一步——于是出现了
锚点、权重、跨度、ColumnFill 等一堆看似无关的参数。它们其实都是
通用骨架图里"① 尺寸类"这一格的不同填写方式。

---

## 2. CanvasPanel → CanvasPanelSlot

### 2.1 背景与常见用法

CanvasPanel（画布面板）是最自由的容器：**绝对坐标 + 锚点（Anchor）**布局。
子控件可以任意摆放、任意重叠，位置可相对于画布四角/四边锚定，随分辨率自适应。

典型用法：

- HUD（血条、准星、小地图等需要精确定位的元素）
- 拖拽式自由排版的界面原型
- 需要 Z 轴叠放次序（ZOrder）精确控制的弹出层

### 2.2 槽位参数详解（UCanvasPanelSlot）

| 参数 | C++ 字段 | 类型 | 意义 |
|---|---|---|---|
| 锚点 (Anchors) | `LayoutData.Anchors` | FAnchors（Minimum, Maximum 各为 0~1 的 FVector2D） | 子控件参考矩形占画布的比例范围（见 2.3） |
| 对齐 (Alignment) | `LayoutData.Alignment` | FVector2D（0~1） | 子控件自身的"轴心点"：(0,0)=左上角对齐锚点，(0.5,0.5)=中心对齐，(1,1)=右下角 |
| 偏移 (Offsets) | `LayoutData.Offsets` | FMargin（Left/Top/Right/Bottom） | 含义随锚点而变：锚点为点时 Left/Top=位置、Right/Bottom=尺寸；锚点为区域时四值=四边内缩距离 |
| 自动尺寸 (Auto Size) | `bAutoSize` | bool | true 时忽略 Offsets 的尺寸分量，使用子控件期望尺寸（Desired Size） |
| 层级 (ZOrder) | `LayoutData.ZOrder` | int32 | 叠放次序，大者在上；同 ZOrder 时后添加者在上 |
| 内边距 | `Padding` | FMargin | 基类参数，槽位边框内缩 |
| 水平/垂直对齐 | `HorizontalAlignment` / `VerticalAlignment` | EHorizontalAlignment / EVerticalAlignment | 基类参数，子控件在槽位矩形内的对齐 |

> 蓝图细节面板中 Anchors/Alignment/Offsets/ZOrder 被合并显示为 **"Layout (Canvas Panel Slot)"** 分组。
> 设计器里直接拖拽控件边框与锚点花纹（四瓣花）即可修改这些值。

### 2.3 锚点（Anchors）字符图

Anchors.Minimum / Anchors.Maximum 定义画布上的一个归一化矩形：

```
画布 (0,0) ────────────────────── (1,0)
   │   锚点矩形:                      │
   │   Min=(0.25,0.25)              │
   │   Max=(0.75,0.75)              │
   │        ┌───────────┐           │
   │        │  锚点矩形  │           │
   │        │ (子控件槽位)│           │
   │        └───────────┘           │
 (0,1) ────────────────────── (1,1)
```

预置锚点（设计器点击锚点花纹弹出的九宫格）：

```
┌─────────────┬─────────────┬─────────────┐
│ Min(0,0)    │ Min(0.5,0)  │ Min(1,0)    │
│ Max(0,0)    │ Max(0.5,0)  │ Max(1,0)    │
│ 左上角点锚   │ 顶边中点锚   │ 右上角点锚   │
├─────────────┼─────────────┼─────────────┤
│ Min(0,0.5)  │ Min(.5,.5)  │ Min(1,0.5)  │
│ Max(0,0.5)  │ Max(.5,.5)  │ Max(1,0.5)  │
│ 左边中点锚   │ 中心点锚     │ 右边中点锚   │
├─────────────┼─────────────┼─────────────┤
│ Min(0,1)    │ Min(0.5,1)  │ Min(1,1)    │
│ Max(0,1)    │ Max(0.5,1)  │ Max(1,1)    │
│ 左下角点锚   │ 底边中点锚   │ 右下角点锚   │
└─────────────┴─────────────┴─────────────┘
   整行拉伸：Min(0,0) Max(1,0)   ← 顶边条
   整列拉伸：Min(0,0) Max(0,1)   ← 左边条
   全屏拉伸：Min(0,0) Max(1,1)   ← 四值均为四边内缩
```

### 2.4 Offsets 的两种语义（重点）

**情况 A：锚点是一个点（Min == Max）**

```
                锚点 (0.5, 0.5)
                     × ←─ Alignment(0.5,0.5) 时控件中心对到这里
        ┌────────────────────┐
        │                    │ ↑
        │      子 控 件       │ Offsets.Bottom = 高
        │                    │ ↓
        └────────────────────┘
        ←─ Offsets.Right ──→
        = 宽

Offsets.Left/Top = 控件左上角相对锚点的位移（受 Alignment 影响）
```

**情况 B：锚点是一个区域（Min != Max，拉伸模式）**

```
锚点矩形 ┌──────────────────────────────┐
         │←Left→┌────────────┐←─Right─→│
         │  Top │            │         │
         │  ↓↑  │  子 控 件   │         │
         │      │            │         │
         │      └────────────┘         │
         │         ↑ Bottom ↑          │
         └──────────────────────────────┘
四个 Offsets 值 = 控件四边相对锚点矩形四边的内缩距离
（控件随画布分辨率变化自动拉伸）
```

### 2.5 ZOrder 示意

```
侧视图（从屏幕侧面看叠放次序）：

  离玩家最近 ──►  Z=2  ┌─────────┐  弹窗
                      │         │
               Z=1 ┌──┼─────────┼──┐  背景图（盖住一部分）
                   │  │         │  │
               Z=0 │  └─────────┘  │  血条
                   │               │
                   └───────────────┘
```

### 2.6 布局流程（读参数的先后顺序）

```
[CanvasPanel 拿到自己的空间（可能是画布的一部分或全屏）]
        │
        ▼
 ① 尺寸/位置类：读取 Anchors
    → 算出锚点参考矩形（Min/Max 两个 0~1 点 → 画布上的归一化矩形）
        │
        ▼
 ② 读取 Offsets
    → 锚点是一个点（Min==Max）：Left/Top=位置、Right/Bottom=尺寸
    → 锚点是一个区域（Min!=Max）：四值 = 相对锚点矩形的内缩距离
        │
        ▼
 ③ 读取 Alignment（轴心）
    → 决定"Offsets 定位的是子控件哪一点"（0,0=左上 / .5,.5=中心 / 1,1=右下）
        │
        ▼
 ④ 读取 bAutoSize
    → true：忽略 Offsets 的尺寸分量（Right/Bottom），改用子控件期望尺寸
        │
        ▼
 ⑤ 得到槽位矩形，读取 Padding + H/V Alignment 摆放子控件
        │
        ▼
 ⑥ ZOrder 不影响几何，只决定与其它槽位的叠放次序（绘制层排序）
```

要点：
- Canvas 与其它面板最大的不同：**槽位矩形完全由 Anchors/Offsets 自己定**，
  不依赖子控件期望尺寸（除非开 AutoSize）。这就是"我想放哪就放哪"。
- 槽位矩形内 H/V Alignment 通常设 Fill（占满 Offsets 给的矩形），
  否则 Offsets 尺寸和控件实际尺寸会不一致（见 1.6.2 的"分配 vs 期望"）。

### 2.7 C++ / 蓝图访问示例

```cpp
// C++：把控件加入 Canvas 并拿到槽位
UCanvasPanelSlot* Slot = Canvas->AddChildToCanvas(MyButton);
Slot->SetAnchors(FAnchors(0.5f, 0.5f));
Slot->SetAlignment(FVector2D(0.5f, 0.5f));
Slot->SetOffsets(FMargin(0, 0, 200, 60));   // 位置0,0 尺寸200x60
Slot->SetZOrder(10);
```

```
蓝图：
  Add Child to Canvas ──► Return Value (Canvas Panel Slot)
       ├─ Set Anchors        ├─ Set Alignment
       ├─ Set Offsets        ├─ Set Auto Size
       └─ Set Z Order
（或对已有控件：Canvas Panel Slot 变量 → Set Layout (Canvas Panel Slot)）
```

---

## 3. HorizontalBox / VerticalBox → BoxSlot

### 3.1 背景与常见用法

水平盒（HorizontalBox）把子控件**从左到右依次排列**；垂直盒（VerticalBox）
**从上到下依次排列**。两者的槽位结构完全一样
（`UHorizontalBoxSlot` 与 `UVerticalBoxSlot` 字段相同，仅 Slate 侧排列方向不同）。

典型用法：

- 按钮栏、工具条（HorizontalBox）
- 菜单列表、设置项列表（VerticalBox）
- "标签 + 数值"成对的属性行（HorizontalBox 套文本）

尺寸分配核心规则（以 HorizontalBox 为例，VerticalBox 把"宽"换成"高"）：

```
第 1 步：所有 Auto（自动尺寸）槽位先按各自期望尺寸占位
第 2 步：剩余空间按 Fill 槽位的"权重值"比例分配

容器总宽 1000：
┌───────────┬──────────────────────┬────────────────────────────┐
│ Auto: 200 │ Fill 权重1 → 267     │ Fill 权重2 → 533           │
│ (期望尺寸) │ (剩余800 × 1/3)      │ (剩余800 × 2/3)            │
└───────────┴──────────────────────┴────────────────────────────┘
```

### 3.2 槽位参数详解

| 参数 | C++ 字段 | 类型 | 意义 |
|---|---|---|---|
| 尺寸规则 | `Size` | FSlateChildSize | 见下表，盒式槽位的核心参数 |
| 内边距 | `Padding` | FMargin | 槽位边框内缩（制造控件间距的常用手段） |
| 水平对齐 | `HorizontalAlignment` | EHorizontalAlignment | 子控件在槽位内水平方向对齐 |
| 垂直对齐 | `VerticalAlignment` | EVerticalAlignment | 子控件在槽位内垂直方向对齐 |

**FSlateChildSize（Size）结构**：

| 子参数 | 值 | 意义 |
|---|---|---|
| Size Rule | `ESlateSizeRule::Automatic`（自动） | 槽位尺寸 = 子控件期望尺寸（Desired Size） |
| | `ESlateSizeRule::Fill`（填充） | 参与剩余空间分配 |
| Value | float（仅 Fill 时有意义） | 填充权重，占比 = 自身Value / 所有Fill槽Value之和 |

### 3.3 字符图：Auto 与 Fill 混合布局

```
HorizontalBox 内 4 个子槽：

┌─────────┬─────────┬─────────────────────┬─────────────────────┐
│ A: Auto │ B: Auto │ C: Fill Value=1     │ D: Fill Value=3     │
│ 固定100  │ 固定100  │ 剩余空间 × 1/4      │ 剩余空间 × 3/4      │
└─────────┴─────────┴─────────────────────┴─────────────────────┘
  ←── 期望尺寸决定 ──→←─────── 剩余空间按权重瓜分 ───────→

VerticalBox 同理，方向换成垂直：
┌───────────────┐
│ A: Auto       │  ← 期望高度
├───────────────┤
│ B: Fill 1     │  ← 剩余 × 1/3
├───────────────┤
│               │
│ C: Fill 2     │  ← 剩余 × 2/3
│               │
└───────────────┘
```

### 3.4 槽位矩形是怎么来的：布局流水线（先切尺寸，再摆控件）

> 3.3 画的是"分配完之后长什么样"，本节画"分配是怎么算出来的"。
> 关键：**槽位矩形不是子控件自己的尺寸，是父容器切给它的**。
> 对应 1.6.4 的通用骨架：① 切矩形（=3.3）→ ③ 摆控件（=3.5）。

HorizontalBox 的每个子槽，一帧内按以下顺序处理：

```
父级分给这个 HorizontalBox 一块空间（宽 W，高 H）
        │
        ▼
 ① 主轴（水平）切宽度：
    · 先算出所有 Auto 槽的期望宽，从 W 中扣除
    · 剩余宽 W' = W − Σ(Auto槽期望宽) − Σ(Padding)
    · 再把剩余宽按权重分给每个 Fill 槽：
      Fill槽宽 = W' × 自身Value / Σ(所有Fill槽.Value)
        │   （Auto 槽宽 = 自己的期望宽，不参与剩余分配）
        ▼
 ② 交叉轴（垂直）定高度：
    每个槽位高 = H − Padding.Top − Padding.Bottom
    → 整条都给，不分权重（这就是"槽位几乎总比子空间大"的来源）
        │
        ▼
 ③ 每个槽位得到一个矩形 = (槽位宽 × 槽位高)
        │
        ▼
 ④ 槽内定位（读取 Padding + Alignment）：
    · 先减 Padding，矩形内缩出空隙
    · 再按 HAlign / VAlign 摆放子控件：
      Fill → 子控件被拉伸到槽位矩形尺寸
      Left/Center/Right、Top/Center/Bottom → 子控件保持期望尺寸，停在槽内某处
```

**所以 3.3 与 3.5 的关系是**：3.3 回答"矩形多大"（①②③），
3.5 回答"控件在矩形里放哪"（④）。只有矩形比控件大时，④ 的对齐才有
可操作空间——这正是交叉轴（几乎总是）和主轴 Fill 槽（经常）的情况。

> 经典坑：如果这个 HorizontalBox 自己被放在一个 **Auto 尺寸的父容器**里，
> 父容器只给盒子"各 Auto 子项期望宽之和"，剩余宽 W' ≈ 0，
> 于是所有 Fill 槽都被压到接近 0 宽（对应 1.6.2 的"分配 = 0"行）。
> Fill 想真正吃到剩余空间，前提是盒子自己拿到一块比"自动和"更大的空间。

#### 简化源码：SHorizontalBox::OnArrangeChildren

`OnArrangeChildren` 就是上述流程的实际 C++ 实现，每帧 Arrange 遍调用一次。
下面是去掉边界判断与简略语的简化版，注意"先切矩形、再摆控件"的顺序：

```cpp
// 简化伪代码：SHorizontalBox::OnArrangeChildren（源码见 UE 的 SHorizontalBox.cpp）
void SHorizontalBox::OnArrangeChildren(
    const FGeometry& AllottedGeometry,   // 父级分给这个盒子的空间（宽高 = W,H）
    FArrangedChildren& ArrangedChildren) const
{
    // ① 主轴：统计所有 Auto 槽的期望宽，算出剩余空间
    float RemainingWidth = AllottedGeometry.GetLocalSize().X; // 盒子总宽 W
    float TotalFillValue = 0.f;
    for (const FSlot& Child : Children)
    {
        if (Child.SizeRule == ESlateSizeRule::Automatic)
            RemainingWidth -= Child.GetWidget()->GetDesiredSize().X; // 扣掉 Auto 期望宽
        else
            TotalFillValue += Child.Size.Value;                     // 累加所有 Fill 权重
    }
    // （真实代码此处还会扣掉各槽 Padding 之和）

    float XOffset = 0.f; // 子控件从左到右累积的 X 坐标
    for (const FSlot& Child : Children)
    {
        // ② 决定槽位矩形的宽度
        float SlotWidth;
        if (Child.SizeRule == ESlateSizeRule::Automatic)
            SlotWidth = Child.GetWidget()->GetDesiredSize().X;            // Auto：矩形 = 期望宽
        else
            SlotWidth = RemainingWidth * Child.Size.Value / TotalFillValue; // Fill：权重瓜分剩余

        // ③ 交叉轴：槽位高度 = 盒子整条高（去掉 Padding）
        const FVector2D SlotSize(SlotWidth, H - Padding.Top - Padding.Bottom);

        // ④ 槽内定位：先默认"期望尺寸"，再按 Alignment 决定拉伸还是偏移
        FVector2D FinalSize   = Child.GetWidget()->GetDesiredSize();
        FVector2D FinalOffset(0.f, 0.f);
        if (Child.HorizontalAlignment == HAlign_Fill)
            FinalSize.X = SlotSize.X;                                 // 主轴拉伸填满矩形
        else if (Child.HorizontalAlignment == HAlign_Center)
            FinalOffset.X = (SlotSize.X - FinalSize.X) * 0.5f;        // 主轴居中
        // … Left/Right，以及 VAlign 的 Top/Center/Bottom 同理

        ArrangedChildren.AddWidget(
            AllottedGeometry.MakeChild(Child.GetWidget(), FinalOffset, FinalSize));
    }
}
```

对照看：`①②③` 是"切矩形"（对应 3.3），`④` 是"摆控件"（对应 3.5）。
其它面板（Grid / Overlay / UniformGrid…）的 `OnArrangeChildren` 结构完全一样，
只是 `②` 那一步切矩形的算法换成了各自的参数——见各章"布局流程"小节。

### 3.5 对齐与内边距示意

当槽位分到的区域比子控件大（常见于 Fill 槽或交叉轴方向），
对齐参数决定子控件停在槽位内的位置；Padding 先在槽位四周挖出空隙：

```
槽位 ┌───────────────────────────┐
     │←Pad.Left→         Pad.Top │
     │        ┌────────┐   ↕     │
     │        │ 子控件  │  VAlign │
     │        └────────┘         │
     │   ←── HAlign 定位 ──→     │
     └───────────────────────────┘
```

### 3.6 C++ / 蓝图访问示例

```cpp
UHorizontalBoxSlot* HSlot = HBox->AddChildToHorizontalBox(MyText);
HSlot->SetSize(FSlateChildSize(ESlateSizeRule::Fill));  // Fill 权重1
HSlot->SetPadding(FMargin(8, 0));                        // 左右各8间距
HSlot->SetVerticalAlignment(VAlign_Center);

UVerticalBoxSlot* VSlot = VBox->AddChildToVerticalBox(MyButton);
VSlot->SetHorizontalAlignment(HAlign_Fill);
```

```
蓝图：
  Add Child to Horizontal Box / Vertical Box ──► Return Value (对应 Slot)
       ├─ Set Size (FSlateChildSize 结构: Size Rule + Value)
       ├─ Set Padding
       └─ Set Horizontal / Vertical Alignment
```

---

## 4. GridPanel → GridSlot

### 4.1 背景与常见用法

GridPanel（网格面板）把子控件放入**指定行列**的单元格中，单元格尺寸由
该行/列中最大的子控件期望尺寸决定，支持跨行跨列。列宽、行高还可通过
面板自身的 `ColumnFill` / `RowFill`（蓝图：Fill Rules）权重数组做比例分配。

典型用法：

- 背包/物品栏网格
- 表格状数据展示（属性名/属性值两列对齐）
- 键盘按键面板、棋盘

### 4.2 槽位参数详解（UGridSlot）

| 参数 | C++ 字段 | 类型 | 意义 |
|---|---|---|---|
| 行 | `Row` | int32 | 子控件所在行号（从 0 开始） |
| 行跨度 | `RowSpan` | int32 | 纵向跨越的行数（1 = 不跨行） |
| 列 | `Column` | int32 | 子控件所在列号（从 0 开始） |
| 列跨度 | `ColumnSpan` | int32 | 横向跨越的列数（1 = 不跨列） |
| 层级 | `Layer` | int32 | 同单元格内叠放次序（UE5.4 新增；旧版本用 Nudge） |
| 微调 | `Nudge` | FVector2D | 像素级位置偏移（旧版叠放/错位手段，UE5.4 起标记废弃，建议用 Layer + Padding） |
| 内边距 | `Padding` | FMargin | 单元格内缩 |
| 水平/垂直对齐 | `HorizontalAlignment` / `VerticalAlignment` | 枚举 | 子控件在单元格内对齐（单元格比控件大时生效） |

面板侧相关参数（不属于槽位，但配合理解）：

- `ColumnFill` / `RowFill`：float 数组，非零的列/行按比例瓜分剩余空间。

### 4.3 字符图：行列索引与跨度

```
            Col 0       Col 1       Col 2
        ┌───────────┬───────────┬───────────┐
Row 0   │ (0,0)     │ (0,1)     │ (0,2)     │
        ├───────────┴───────────┼───────────┤
Row 1   │  ColumnSpan=2         │ (1,2)     │
        │  (1,0)→(1,1)          │           │
        ├───────────┬───────────┤           │
Row 2   │ (2,0)     │ (2,1)     │ RowSpan=2 │
        │           │           │ (1,2)→    │
        ├───────────┼───────────┤  (2,2)    │
Row 3   │ (3,0)     │ (3,1)     │           │
        └───────────┴───────────┴───────────┘
```

### 4.4 列宽/行高的决定过程

```
第 1 步：每列宽 = 该列最宽子控件的期望宽；每行高 = 该行最高子控件的期望高
第 2 步：设置了 ColumnFill[r]/RowFill[r] 权重的列/行，按比例瓜分剩余空间

例：容器宽 900，Col0 期望 100，Col1/Col2 的 ColumnFill = 1 和 2
┌────────┬───────────────────┬───────────────────────────┐
│ 100    │ (900-100)×1/3≈267 │ (900-100)×2/3≈533         │
└────────┴───────────────────┴───────────────────────────┘
```

### 4.5 布局流程（读参数的先后顺序）

```
[GridPanel 拿到空间]
        │
        ▼
 ① 尺寸类（列宽）：
    · 未设 ColumnFill 的列宽 = 该列所有子控件期望宽的最大值
    · 设了 ColumnFill 的列：先扣掉前一类列的总宽，
      剩余空间按权重分给这些列（RowFill 对行同理）
        │
        ▼
 ② 每个单元格得到矩形（列宽 × 行高）
        │
        ▼
 ③ 定位类：按 Row / Column 找到单元格，
    再合并 RowSpan × ColumnSpan 的相邻格为"槽位矩形"
        │
        ▼
 ④ 读取 Padding → 矩形内缩；读取 H/V Alignment → 摆放子控件
        │
        ▼
 ⑤ 同格叠放：旧版 Nudge 微调像素偏移；UE5.4 起用 Layer 决定谁在上
```

要点：
- 单元格尺寸由**行列级**参数（ColumnFill / RowFill 数组）决定，不是槽位级。
- 槽位只在"已经切好的格子里"管 Row / Column / Span / Alignment——
  这正是 Grid 和 UniformGrid 的差别：Grid 行列可配权、可跨格。

### 4.6 C++ / 蓝图访问示例

```cpp
UGridSlot* GSlot = Grid->AddChildToGrid(MyImage, /*Row*/2, /*Column*/1);
GSlot->SetRowSpan(2);
GSlot->SetHorizontalAlignment(HAlign_Center);
GSlot->SetPadding(FMargin(4));
```

```
蓝图：
  Add Child to Grid (Row, Column) ──► Return Value (Grid Slot)
       ├─ Set Row / Set Row Span
       ├─ Set Column / Set Column Span
       ├─ Set Nudge / Set Layer(UE5.4+)
       └─ Set Padding / Set Alignment
```

---

## 5. UniformGridPanel → UniformGridSlot

### 5.1 背景与常见用法

UniformGridPanel（均分网格面板）是 GridPanel 的简化版：**所有单元格等大**，
总尺寸均分给每一行每一列，不支持跨度。它比 GridPanel 更省、更规整，
槽位参数也少（没有 Span、没有 Nudge/Layer）。

典型用法：

- 道具图标墙（每个格子一样大）
- 九宫格数字键盘
- 头像选择网格

### 5.2 槽位参数详解（UUniformGridSlot）

| 参数 | C++ 字段 | 类型 | 意义 |
|---|---|---|---|
| 行 | `Row` | int32 | 所在行号（从 0 开始） |
| 列 | `Column` | int32 | 所在列号（从 0 开始） |
| 水平/垂直对齐 | `HorizontalAlignment` / `VerticalAlignment` | 枚举 | 子控件在等大单元格内的对齐 |
| 内边距 | `Padding` | FMargin | 基类参数（注：面板自身还有 SlotPadding，统一作用于所有格子） |

面板侧参数：`SlotPadding`（所有单元格统一内边距）、`MinDesiredSlotWidth/Height`（单元格最小期望尺寸）。

### 5.3 字符图：均分效果

```
容器 900×600，3列×2行 → 每格固定 300×300，无论子控件实际多大：
┌─────────────┬─────────────┬─────────────┐
│ (0,0)       │ (0,1)       │ (0,2)       │
│ 300×300     │ 300×300     │ 300×300     │
├─────────────┼─────────────┼─────────────┤
│ (1,0)       │ (1,1)       │ (1,2)       │
│ 300×300     │ 300×300     │ 300×300     │
└─────────────┴─────────────┴─────────────┘
子控件小于单元格时由 H/V Alignment 定位：
┌─────────────┐
│             │   VAlign=Top
│   [控件]    │   HAlign=Center
│             │
└─────────────┘
```

### 5.4 布局流程（读参数的先后顺序）

```
[UniformGridPanel 拿到空间]
        │
        ▼
 ① 尺寸类：总宽 ÷ 列数、总高 ÷ 行数 → 每格统一尺寸（所有格等大）
    · MinDesiredSlotWidth / MinDesiredSlotHeight 作为下限，格子不得小于它
        │
        ▼
 ② 每个单元格得到相同矩形
        │
        ▼
 ③ 定位类：按 Row / Column 找到格子（无跨度概念）
        │
        ▼
 ④ 读取 SlotPadding（面板统一）+ Padding（槽位）内缩；
    读取 H/V Alignment → 摆放子控件
```

要点：没有权重、没有跨度，尺寸一律均分，所以槽位参数最少。
子控件比格子小由 Alignment 定位；比格子大则被裁剪/缩放（见 1.6.2）。

### 5.5 C++ / 蓝图访问示例

```cpp
UUniformGridSlot* Slot = UGrid->AddChildToUniformGrid(MyIcon, /*Row*/0, /*Column*/2);
Slot->SetHorizontalAlignment(HAlign_Center);
Slot->SetVerticalAlignment(VAlign_Center);
```

```
蓝图：
  Add Child to Uniform Grid (Row, Column) ──► Return Value (Uniform Grid Slot)
       └─ Set Row / Set Column / Set Alignment / Set Padding
```

---

## 6. Overlay → OverlaySlot

### 6.1 背景与常见用法

Overlay（叠层面板）把所有子控件**叠放在同一块区域**里，每个子控件都
占据整个 Overlay 的可用空间（再按各自槽位的对齐参数定位），后添加者
盖在先添加者之上。与 CanvasPanel 的区别：没有坐标/锚点概念，纯"对齐 + 叠放"。

典型用法：

- 图标 + 角标（背包格子图 + 数量文本对齐右下角）
- 图片 + 半透明遮罩 + 文字
- 血条底图 + 填充图 + 数值文本三层叠放
- 禁用态灰罩覆盖

### 6.2 槽位参数详解（UOverlaySlot）

只有基类参数，无专属字段：

| 参数 | C++ 字段 | 意义 |
|---|---|---|
| 内边距 | `Padding` | 槽位边框内缩 |
| 水平对齐 | `HorizontalAlignment` | 子控件在整个 Overlay 区域内的水平定位 |
| 垂直对齐 | `VerticalAlignment` | 子控件在整个 Overlay 区域内的垂直定位 |

### 6.3 字符图：同区域叠放 + 各自对齐

```
Overlay 区域 ┌───────────────────────────┐
             │ [底图: H/V = Fill]         │
             │                           │
             │      [标题: H=Center      │
             │             V=Top]        │
             │                           │
             │                  [角标:   │
             │            H=Right V=Bot] │
             └───────────────────────────┘

侧视叠放次序（无 ZOrder 参数，纯添加顺序）：
  最上 →  角标 (最后 AddChild)
          标题
  最下 →  底图 (最先 AddChild)
```

### 6.4 布局流程（读参数的先后顺序）

```
[Overlay 拿到空间]
        │
        ▼
 ① 每个槽位的矩形 = 整个 Overlay 区域（减去各自 Padding）
    → 所有子控件共享同一块区域，不存在"排列"
        │
        ▼
 ② 读取 Padding → 各自内缩
        │
        ▼
 ③ 读取 H/V Alignment → 各自定位（Fill = 铺满整个区域）
        │
        ▼
 ④ 叠放次序 = AddChild 先后顺序（后添加者盖在上面；无 ZOrder 参数）
```

要点：Overlay 里没有"尺寸类参数"，**定位类参数（H/V Alignment）是唯一
有效的旋钮**——这就是它槽位参数最少的根本原因。

### 6.5 C++ / 蓝图访问示例

```cpp
UOverlaySlot* OSlot = Overlay->AddChildToOverlay(MyBadgeText);
OSlot->SetHorizontalAlignment(HAlign_Right);
OSlot->SetVerticalAlignment(VAlign_Bottom);
OSlot->SetPadding(FMargin(0, 0, 6, 6));
```

```
蓝图：
  Add Child to Overlay ──► Return Value (Overlay Slot)
       └─ Set Padding / Set Horizontal Alignment / Set Vertical Alignment
```

---

## 7. ScrollBox → ScrollBoxSlot

### 7.1 背景与常见用法

ScrollBox（滚动盒）像 VerticalBox/HorizontalBox 一样按顺序排列子控件，
但内容超出可视区域时**可滚动**。槽位本身只有基类参数（无 Fill 权重——
滚动盒内高度方向无限，Fill 没有意义），滚动行为由**面板自身**参数控制。

典型用法：

- 聊天消息列表、任务列表、服务器列表
- 库存列表（配合 WrapBox/GridPanel 作为唯一子项也可）
- 长文本阅读

面板侧常用参数（非槽位，列出以便对照）：Orientation（滚动方向）、
ScrollBarVisibility、ConsumeMouseWheel、AlwaysShowScrollbar、
ScrollbarThickness、AllowOverscroll 等。

### 7.2 槽位参数详解（UScrollBoxSlot）

只有基类参数：

| 参数 | C++ 字段 | 意义 |
|---|---|---|
| 内边距 | `Padding` | 槽位边框内缩（列表项间距常用它） |
| 水平对齐 | `HorizontalAlignment` | 项在滚动盒宽度内的水平定位（垂直滚动时） |
| 垂直对齐 | `VerticalAlignment` | 项在分配高度内的垂直定位 |

### 7.3 字符图

```
垂直 ScrollBox（可视窗口内只显示一部分）：
┌──可视区域──────┐ ↑
│ ┌──────────┐ │ │ 滚动条
│ │ Item 1   │ │ │
│ ├──────────┤ │ │
│ │ Item 2   │ │ │
│ ├──────────┤ │ │
│ │ Item 3   │ │ │
└│──────────┘│↓
 ────────────  ← 以下被裁剪，滚动后可见
   ┌──────────┐
   │ Item 4   │
   ├──────────┤
   │ Item 5   │
   └──────────┘
```

### 7.4 布局流程（读参数的先后顺序）

```
[ScrollBox 拿到可视区域]
        │
        ▼
 ① 主轴（滚动方向）：长度无限
    槽位尺寸 = 子控件期望尺寸（Auto 语义，没有 Fill 权重）
        │
        ▼
 ② 交叉轴：槽位尺寸 = 可视区域交叉轴整条
        │
        ▼
 ③ 读取 Padding + H/V Alignment → 摆放
        │
        ▼
 ④ 超出可视区域的部分被裁剪；
    靠面板滚动偏移（ScrollOffset）在窗口内移动内容
```

要点：滚动方向上没有"剩余空间"这回事，所以 Fill 权重没有意义（这是它
与 Box 最本质的区别）。槽位在滚动方向永远 = 期望尺寸。

### 7.5 C++ / 蓝图访问示例

```cpp
UScrollBoxSlot* SSlot = ScrollBox->AddChildToScrollBox(MyRowWidget);
SSlot->SetPadding(FMargin(0, 2));
SSlot->SetHorizontalAlignment(HAlign_Fill);
ScrollBox->ScrollToEnd();   // 面板侧：滚到底部
```

```
蓝图：
  Add Child to Scroll Box ──► Return Value (Scroll Box Slot)
       └─ Set Padding / Set Alignment
```

---

## 8. WrapBox → WrapBoxSlot

### 8.1 背景与常见用法

WrapBox（自动换行盒）把子控件从左到右排列，**放满一行后自动换到下一行**
（UE5.2+ 支持垂直换列方向）。槽位参数只有基类参数；换行相关行为在面板侧
（InnerSlotPadding 各项间距、WrapWidth 显式换行宽度、WrapSize 旧版参数等）。

典型用法：

- 标签云（Tag 流）
- 技能图标流、BUFF 图标流
- 不确定数量的道具格子自适应排列

### 8.2 槽位参数详解（UWrapBoxSlot）

| 参数 | C++ 字段 | 意义 |
|---|---|---|
| 内边距 | `Padding` | 该槽位自身的边框内缩（在面板 InnerSlotPadding 之外叠加） |
| 水平对齐 | `HorizontalAlignment` | 子控件在其"行内分配区域"中的水平定位 |
| 垂直对齐 | `VerticalAlignment` | 子控件在"行高"内的垂直定位（一行内高度由最高子控件决定） |

> 注：旧版本曾有 `bFillEmptySpace`、`FillSpanWhenLessThan` 字段，用于让行内
> 最后一个控件拉伸填满剩余宽度；UE5 新版本（5.2+ 重写后）这些字段已被移除，
> 等效做法是把需要拉伸的部分改用 HorizontalBox 组合。

### 8.3 字符图：自动换行

```
容器宽 320，各子控件宽 100：
┌──────────────────────────────┐
│ [A 100] [B 100] [C 100]      │ ← 第 1 行：300 ≤ 320 放得下
│ [D 100] [E 100]              │ ← 第 2 行：D 在新行从头开始
└──────────────────────────────┘

行内对齐（行高 = 该行最高项）：
第 1 行 ┌───────┬───────┬───────┐
        │ [A]   │       │ [C]   │  A/C: VAlign=Top
        │       │ [B高] │       │  B 最高，撑开行高
        │       │       │       │
        └───────┴───────┴───────┘
```

### 8.4 布局流程（读参数的先后顺序）

```
[WrapBox 拿到空间]
        │
        ▼
 ① 主轴依次排列：累积宽度超过"一行容量"就换行
    一行容量 = 面板宽度（或显式 WrapWidth）
        │
        ▼
 ② 行内每个槽位主轴尺寸 = 子控件期望尺寸
    行高 = 该行最高子控件（含内边距）
        │
        ▼
 ③ 槽位矩形 = (期望宽 × 行高)
        │
        ▼
 ④ 读取 InnerSlotPadding（面板，项间距）+ Padding（槽位）内缩；
    读取 H/V Alignment → 在行内定位
```

要点：换行是"排不下就换"的隐式行为，没有 Row / Column 概念。
行高由该行最高项决定，所以矮项靠 VAlign 停在行内不同高度（见 8.3 图）。

### 8.5 C++ / 蓝图访问示例

```cpp
UWrapBoxSlot* WSlot = WrapBox->AddChildToWrapBox(MyTag);
WSlot->SetPadding(FMargin(2));
WSlot->SetVerticalAlignment(VAlign_Center);
```

```
蓝图：
  Add Child to Wrap Box ──► Return Value (Wrap Box Slot)
       └─ Set Padding / Set Alignment
```

---

## 9. SizeBox → SizeBoxSlot（单子节点）

### 9.1 背景与常见用法

SizeBox（尺寸盒）是**单子节点**容器（继承 UContentWidget，通过 `SetContent`
设置唯一子项，`AddChild` 会覆盖旧内容）。它的作用是对子控件施加
**尺寸约束**：最小/最大/期望宽高。约束参数在**面板自身**，槽位只提供
基类的 Padding/Alignment。

典型用法：

- 强制一个区域的最小点击热区（如按钮最小 44×44）
- 限制自适应内容的最大宽度（如提示文本最多 400 宽）
- 固定头像尺寸，不管内部图片多大

### 9.2 面板侧约束参数（理解槽位行为的前提）

| 参数 | 意义 |
|---|---|
| WidthOverride / HeightOverride | 强制期望宽/高（最高优先级） |
| MinDesiredWidth / MinDesiredHeight | 最小期望宽/高 |
| MaxDesiredWidth / MaxDesiredHeight | 最大期望宽/高 |
| MinAspectRatio / MaxAspectRatio | 期望宽高比约束 |

### 9.3 槽位参数详解（USizeBoxSlot）

只有基类参数：

| 参数 | C++ 字段 | 意义 |
|---|---|---|
| 内边距 | `Padding` | 内容边框内缩 |
| 水平/垂直对齐 | `HorizontalAlignment` / `VerticalAlignment` | 内容在约束后区域中的定位 |

### 9.4 字符图：约束效果

```
SizeBox: MinDesiredWidth=200, MaxDesiredWidth=400

子内容期望 100 → 被撑到 200：   子内容期望 600 → 被压到 400：
┌──────────────────┐           ┌────────────────────────┐
│ [内容 被拉伸 200] │           │ [内容 被压缩 → 400 为止]  │
└──────────────────┘           └────────────────────────┘

WidthOverride=300（无视内容期望）：
┌────────────────────┐
│ [内容区域恒为 300]   │
└────────────────────┘
```

### 9.5 布局流程（读参数的先后顺序）

```
[SizeBox 拿到空间]
        │
        ▼
 ① 子控件汇报期望尺寸
        │
        ▼
 ② 读取约束参数（面板侧），修正期望尺寸：
    · 期望 < MinDesired*   → 抬到 Min
    · 期望 > MaxDesired*   → 压到 Max
    · Width/HeightOverride → 直接覆盖（最高优先级）
    · Min/MaxAspectRatio   → 强制宽高比
        │
        ▼
 ③ 修正后的尺寸 = 内容区域尺寸（同时决定 SizeBox 自己的期望尺寸）
        │
        ▼
 ④ 读取 Padding + H/V Alignment → 摆放内容
```

要点：SizeBox 的"切矩形"发生在**期望尺寸上报阶段**（1.6.1 的 Measure 遍），
而不是分配阶段——它修正的是"内容想要多大"，所以约束对 Auto 父级也生效。
这正是它与 Box 的差异：Box 在分配阶段切矩形，SizeBox 在汇报阶段改期望。

### 9.6 C++ / 蓝图访问示例

```cpp
USizeBoxSlot* Slot = Cast<USizeBoxSlot>(SizeBox->SetContent(MyText));
SizeBox->SetMaxDesiredWidth(400.f);
if (Slot) Slot->SetHorizontalAlignment(HAlign_Center);
```

```
蓝图：
  Set Content ──► 返回 Slot（需 Cast to SizeBoxSlot）
  面板侧：Set Width Override / Set Min Desired Width / Set Max Desired Width …
```

---

## 10. Border → BorderSlot（单子节点）

### 10.1 背景与常见用法

Border（边框）是**单子节点**容器（同为 UContentWidget），提供
**背景画刷 + 单内容**。Button 内部实际上就是包装了一个 Border。
槽位同样只有基类参数；外观参数（Brush、Color、Padding 样式）在面板自身。

典型用法：

- 卡片式面板（圆角/描边背景 + 任意单内容）
- 自定义按钮底（Button 的 Style 内部即 Border 画刷）
- 分区色块、提示框

### 10.2 槽位参数详解（UBorderSlot）

只有基类参数：

| 参数 | C++ 字段 | 意义 |
|---|---|---|
| 内边距 | `Padding` | 内容相对 Border 内缘的缩进（视觉上的"内留白"） |
| 水平/垂直对齐 | `HorizontalAlignment` / `VerticalAlignment` | 内容在 Border 内的定位 |

面板侧参数（对照理解）：Brush（SlateBrush 背景图/九宫格）、
BrushColor、ContentColorAndOpacity、OnMouseButtonDown 等事件、
bShowEffectWhenDisabled、DesiredSizeScale。

### 10.3 字符图

```
Border 背景 ┌───────────────────────────┐
            │ ╔═══════════════════════╗ │
            │ ║ ←Padding→             ║ │
            │ ║        ┌────────┐     ║ │
            │ ║        │ 内容    │     ║ │ ← H/V Alignment
            │ ║        └────────┘     ║ │   决定内容位置
            │ ║                       ║ │
            │ ╚═══════════════════════╝ │
            └───────────────────────────┘
   背景 = Brush（可为九宫格 .9 图，内容区只拉伸中间）
```

### 10.4 布局流程（读参数的先后顺序）

```
[Border 拿到空间]
        │
        ▼
 ① 内容汇报期望尺寸 + Border 面板自身 Padding → Border 的期望尺寸
        │
        ▼
 ② Border 被父级按自己的槽位分配空间（外层先切 Border）
        │
        ▼
 ③ 内容槽位矩形 = Border 分配到的区域（减面板 Padding + 槽位 Padding）
        │
        ▼
 ④ 读取 H/V Alignment → 摆放内容
```

要点：Border 是"单内容"容器（用 SetContent 而非 AddChild）。
它自己也是一个普通子控件，还要被外层父容器切成矩形——所以 ①② 是嵌套的
两步：外层先切 Border，Border 再切内容。

### 10.5 C++ / 蓝图访问示例

```cpp
UBorderSlot* Slot = Cast<UBorderSlot>(Border->SetContent(MyContent));
Border->SetBrushFromTexture(BackgroundTexture);
if (Slot) Slot->SetPadding(FMargin(12));
```

```
蓝图：
  Set Content ──► Cast to BorderSlot ──► Set Padding / Set Alignment
  面板侧：Set Brush / Set Brush Color / Set Content Color and Opacity
```

---

## 11. StackBox → StackBoxSlot（UE5.1+）

### 11.1 背景与常见用法

StackBox（堆叠盒）是 UE5.1 引入的轻量流式容器，可理解为"可换方向的
简化版 VerticalBox"：通过面板自身的 `Orientation` 属性切换水平/垂直排列，
子项一律按期望尺寸顺序堆叠（**没有 Box 的 Fill 权重机制**，因此比
HorizontalBox/VerticalBox 更省）。官方定位是"当你不需要 ScrollBox 的滚动、
不需要 Box 的权重分配时的最简选择"。

典型用法：

- 简单按钮列/行（不需要拉伸分配）
- 对话选项列表
- 横向 BUFF 图标条

### 11.2 槽位参数详解（UStackBoxSlot）

只有基类参数：

| 参数 | C++ 字段 | 意义 |
|---|---|---|
| 内边距 | `Padding` | 槽位边框内缩（项间距） |
| 水平对齐 | `HorizontalAlignment` | 项在槽位内水平定位 |
| 垂直对齐 | `VerticalAlignment` | 项在槽位内垂直定位 |

面板侧参数：`Orientation`（Orient_Horizontal / Orient_Vertical）。

### 11.3 字符图

```
Orientation = Vertical（等价于无 Fill 的 VerticalBox）：
┌───────────────┐
│ [Item1 期望高] │
│ [Item2 期望高] │
│ [Item3 期望高] │
│   …           │
└───────────────┘

Orientation = Horizontal：
┌──────┬──────┬──────┬───┐
│Item1 │Item2 │Item3 │ … │
└──────┴──────┴──────┴───┘
所有项均按各自期望尺寸排列，不做剩余空间分配。
```

### 11.4 布局流程（读参数的先后顺序）

```
[StackBox 拿到空间]
        │
        ▼
 ① 主轴：每个槽位尺寸 = 子控件期望尺寸
    （没有 Fill 权重机制，不做剩余空间分配）
        │
        ▼
 ② 交叉轴：槽位尺寸 = 容器交叉轴整条
        │
        ▼
 ③ 读取 Padding + H/V Alignment → 摆放
```

要点：StackBox = "去掉了 Fill 机制的 Box"。主轴永远按期望尺寸堆叠，
不需要计算剩余空间和权重，所以比 Horizontal/VerticalBox 更省。
不需要权重分配时，用它比 Box 更直观。

### 11.5 C++ / 蓝图访问示例

```cpp
UStackBoxSlot* Slot = StackBox->AddChildToStackBox(MyButton);
Slot->SetPadding(FMargin(0, 4));
StackBox->SetOrientation(EOrientation::Orient_Vertical);
```

```
蓝图：
  Add Child to Stack Box ──► Return Value (Stack Box Slot)
  面板侧：Set Orientation
```

---

## 12. RadialBox → RadialBoxSlot（UE5.1+）

### 12.1 背景与常见用法

RadialBox（环形盒）是 UE5.1 引入的容器，把子控件沿**圆弧/圆周**排列，
适合轮盘类界面。槽位只有基类参数；弧形布局的全部几何参数在面板自身
（不同小版本字段略有差异，以所用引擎细节面板为准，常见字段如下）。

典型用法：

- 武器/技能轮盘（Radial Menu）
- 表情轮盘、快捷道具轮盘
- 弧形成就/属性展示

### 12.2 面板侧几何参数（理解槽位行为的前提）

| 参数 | 意义 |
|---|---|
| Diameter | 排列圆的直径 |
| StartingAngle | 第一个子项的起始角度 |
| SectorCentralAngle | 扇区圆心角（360 = 整圆，<360 = 扇形弧） |
| bDistributeItemsEvenlyBetweenAngles | 子项在角度范围内均分（true）或按固定步进（false） |

### 12.3 槽位参数详解（URadialBoxSlot）

只有基类参数：

| 参数 | C++ 字段 | 意义 |
|---|---|---|
| 内边距 | `Padding` | 槽位边框内缩 |
| 水平/垂直对齐 | `HorizontalAlignment` / `VerticalAlignment` | 子控件在其径向分配点上的对齐微调 |

### 12.4 字符图

```
SectorCentralAngle = 360（整圆均分 8 项）：
              [1]
       [8]           [2]

      [7]      ●      [3]      ● = 圆心（面板中心）

       [6]           [4]
              [5]

SectorCentralAngle = 180，StartingAngle = 180（下半圆扇区）：

      ┌─────────────────────┐
      │         ●           │
      │  [1]         [5]    │
      │    [2]     [4]      │
      │       [3]           │
      └─────────────────────┘
```

### 12.5 布局流程（读参数的先后顺序）

```
[RadialBox 拿到空间]
        │
        ▼
 ① 读取 Diameter → 排列圆的直径（半径 = 直径/2）
        │
        ▼
 ② 读取 StartingAngle + SectorCentralAngle → 有效角度范围
        │
        ▼
 ③ 读取 bDistributeItemsEvenlyBetweenAngles：
    · true  → 子项在角度范围内均分（等角度间隔）
    · false → 每个子项按固定步进角度摆放
        │
        ▼
 ④ 按索引把每个子项放到圆周上对应角度点
        │
        ▼
 ⑤ 读取 Padding + H/V Alignment → 以该点为中心做微调
```

要点：RadialBox 的"尺寸"由面板几何参数决定（直径/角度），
槽位参数只剩定位微调。它和 Canvas 一样，槽位矩形由面板自己算，不依赖内容。

### 12.6 C++ / 蓝图访问示例

```cpp
URadialBoxSlot* Slot = RadialBox->AddChildToRadialBox(MyIcon);
Slot->SetPadding(FMargin(2));
// 面板侧：
RadialBox->SetDiameter(400.f);
RadialBox->SetSectorCentralAngle(180.f);
```

```
蓝图：
  Add Child to Radial Box ──► Return Value (Radial Box Slot)
  面板侧：Set Diameter / Set Sector Central Angle / Set Starting Angle …
```

---

## 13. 使用基类 PanelSlot 的容器（无专属槽位）

以下容器也接收子节点，但**不生成专属槽位子类**，子项槽位就是基类
`UPanelSlot`（仅有 Padding / HorizontalAlignment / VerticalAlignment），
布局行为全部由面板自身参数控制：

| 容器 | 子节点数 | 布局行为 | 关键面板参数 |
|---|---|---|---|
| WidgetSwitcher | 多（同时只显示 1 个） | 按索引切换显示哪个子项 | ActiveWidgetIndex |
| NamedSlot | 单（占位） | UserWidget 中暴露的可填充插槽 | — |
| ScaleBox | 单 | 整体缩放子项以适应区域 | Stretch / StretchDirection / UserSpecifiedScale |
| SafeZone | 单 | 避让刘海屏/电视安全区 | PadLeft/Top/Right/Bottom、IsTitleSafe |
| ExpandableArea | 单 | 折叠/展开内容区 | IsExpanded、HeaderContent |
| RetainerBox | 单 | 把子树渲染到离屏纹理（缓存/特效） | EffectMaterial、TextureParameter、RenderOnInvalidation |
| InvalidationBox | 单 | 缓存子树渲染结果 | CacheRelativeTransforms |
| WindowTitleBarArea | 单 | 区域内可拖拽移动窗口 | bWindowButtonsEnabled 等 |
| BackgroundBlur | 单 | 对背景做模糊 | BlurStrength、BlurRadius |
| MenuAnchor | 单 | 弹出菜单锚点 | Placement、OnGetMenuContent |

> 这些容器的布局同样遵循 1.6.4 的通用骨架：① 由**面板自身参数**决定"槽位矩形"
> 怎么切（Switcher 按索引选谁显示、ScaleBox 整体缩放、RetainerBox 离屏渲染…），
> ② 槽位本身只剩 Padding / Alignment 这两个定位类参数。
> 所以它们"没有专属槽位"不是因为特殊，而是因为布局逻辑全在面板身上。

```
典型示例 — WidgetSwitcher：
┌────────────────────────┐
│ Switcher (ActiveIndex) │
│  ┌──────────────────┐  │
│  │ 子页 0  ◄── 显示中 │  │   所有子页占同一区域，
│  └──────────────────┘  │   槽位无位置参数可言，
│  (子页 1、2 隐藏)       │   只由 ActiveIndex 决定谁可见
└────────────────────────┘
```

---

## 14. 全参数速查对比表

● = 该槽位有此参数；— = 无；单 = 单子节点容器

| 槽位类型 | Padding | H/V Align | 专属参数 |
|---|---|---|---|
| CanvasPanelSlot | ● | ● | Anchors、Alignment（轴心）、Offsets、AutoSize、ZOrder |
| HorizontalBoxSlot | ● | ● | Size（Auto / Fill + Value 权重） |
| VerticalBoxSlot | ● | ● | Size（Auto / Fill + Value 权重） |
| GridSlot | ● | ● | Row、Column、RowSpan、ColumnSpan、Nudge（旧）/Layer（UE5.4+） |
| UniformGridSlot | ● | ● | Row、Column |
| OverlaySlot | ● | ● | （仅基类参数） |
| ScrollBoxSlot | ● | ● | （仅基类参数） |
| WrapBoxSlot | ● | ● | （仅基类参数；旧版有 FillEmptySpace 等，已移除） |
| SizeBoxSlot（单） | ● | ● | （仅基类参数；约束在面板侧） |
| BorderSlot（单） | ● | ● | （仅基类参数；外观在面板侧） |
| StackBoxSlot | ● | ● | （仅基类参数；方向在面板侧） |
| RadialBoxSlot | ● | ● | （仅基类参数；几何在面板侧） |
| PanelSlot（基类） | ● | ● | — |

**"专属参数多 ≠ 更好用"**：专属参数越多，布局自由度越高、运行时改布局
成本也越高。经验法则——能用 Box/UniformGrid 表达的规整布局，就不要用
Canvas 绝对定位；需要分辨率自适应的精确定位才上 Canvas 锚点。

---

## 15. 蓝图 / C++ 中如何访问与修改槽位

### 15.1 三种获取槽位的途径

```
途径 1：AddChild 时直接返回（最常用）
  Add Child to Canvas ──► Return Value 就是 CanvasPanelSlot

途径 2：对已在容器里的控件，用 Widget Layout Library
  Get Slot As ──► Canvas Slot / Grid Slot / Horizontal Box Slot / …
  （UWidgetLayoutLibrary::SlotAsCanvasSlot(Widget) 等一组静态函数）

途径 3：C++ 直接取
  UPanelSlot* Raw = ChildWidget->Slot;
  if (UCanvasPanelSlot* S = Cast<UCanvasPanelSlot>(Raw)) { … }
```

### 15.2 槽位对象的生命周期注意点

- 槽位**属于父容器**：把控件从 A 容器移到 B 容器后，旧槽位失效，
  必须重新从 B 容器取新槽位再设置参数。
- 把控件 `RemoveFromParent` 后槽位随父容器关系销毁。
- 设计器里设置的槽位参数，运行时可通过上述途径动态覆盖
  （如做"屏幕边缘吸附"时动态改 CanvasSlot 的 Anchors + Offsets）。

### 15.3 运行时动态布局示例（蓝图伪流程）

```
[创建控件] Create Widget (WBP_Item)
    │
    ▼
[加入容器] Add Child to Vertical Box ──► VerticalBoxSlot
    │
    ├─ Set Size (Fill, Value=1)      ← 让它参与剩余空间分配
    ├─ Set Padding (0, 4, 0, 4)      ← 行间距
    └─ Set Horizontal Alignment (Fill)
```

### 15.4 一个容易混淆的点：Padding 在哪一层

```
CanvasPanelSlot.Padding  → 槽位边框内缩（先算）
CanvasPanelSlot.Offsets  → 相对锚点的几何（后算）
父容器的 ContentScale/RenderTransform → 渲染层变换（与布局无关）

顺序：槽位矩形 → 减 Padding → 应用锚点/偏移 → 控件在结果矩形内按 Alignment 定位
```

---

## 附：版本差异速记

| 版本 | 变化 |
|---|---|
| UE4.x | GridSlot 用 Nudge 做叠放；WrapBoxSlot 有 FillEmptySpace/FillSpanWhenLessThan |
| UE5.1 | 新增 StackBox、RadialBox（及其槽位） |
| UE5.2 | WrapBox 重写，支持垂直换列；移除旧 FillEmptySpace 系字段 |
| UE5.4 | GridSlot 新增 Layer（同格叠放次序），Nudge 标记废弃 |

---

*文档完。如有控件在特定引擎版本行为差异，以对应版本源码 `UMG/Public/Components/` 下的头文件注释为准。*


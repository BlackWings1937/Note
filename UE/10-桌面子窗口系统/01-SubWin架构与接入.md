# 10.1 SubWin 架构与接入

> SubWin 是项目中的桌面式子窗体系统：把业务 `UserWidget` 装进统一的 `UI_SubWindowHost` 外壳，由管理器统一处理标题、关闭、拖拽、聚焦、槽位和图层。

## 10.1.1 背景：为什么需要统一的子窗体外壳

传统 `UIManager:OpenWindow` 打开的界面通常是全屏或固定层级的“页面”，适合主界面、背包、设置等场景。但一类业务需要**同时存在多个、可拖动、可层叠、可复用**的窗口，例如角色详情、工具面板、交易行和确认弹窗。如果每个业务都自己实现标题栏、关闭按钮、拖拽和层级，会产生重复劳动、状态分散（管理器不知道槽位、焦点和前后顺序）和输入冲突（标题栏拖拽与列表滚动、框选、拖放互相干扰）三类问题。

SubWin 把“窗口外壳”和“业务内容”分离：`UI_SubWindowHost` 负责通用外观与交互；业务 `Content` 只负责自己的界面和逻辑；`SubWindowManager` 负责创建、复用、槽位布局、ZOrder、边界限制和关闭清理。

## 10.1.2 核心原理：UIRoot、Layer、Host、Content 四层结构

```mermaid
flowchart TD
    UIRoot["UIRoot<br/>全局 UI 根"] --> SWL["SubWindowWndLayer<br/>CommonActivatableWidgetStack"]
    SWL --> L["UI_SubWindowLayer<br/>全屏透明画布"]
    L --> Canvas["SubWindowCanvas<br/>CanvasPanel"]
    Canvas --> H1["UI_SubWindowHost A"]
    Canvas --> H2["UI_SubWindowHost B"]
    H1 --> C1["业务 Content A"]
    H2 --> C2["业务 Content B"]
```

| 层 | 职责 | 关键约束 |
|---|---|---|
| `UIRoot` | 全局 UI 栈的根控件 | `SubWindowWndLayer` 位于一级窗口层之后、二级窗口层之前 |
| `SubWindowWndLayer` | 承载整个 SubWin 系统的 CommonUI 栈 | 变量名固定，`WindowLayer = 9` |
| `UI_SubWindowLayer` | 所有子窗体共享的全屏透明画布 | 必须暴露 `SubWindowCanvas`，根控件不吞空白点击 |
| `SubWindowCanvas` | 用 CanvasPanelSlot 定位每个 Host | 必须是 `CanvasPanel`，变量名固定 |
| `UI_SubWindowHost` | 单个窗口的外壳 | 必须暴露 `ContentPanel`，建议提供 `DragHandle` |
| 业务 Content | 具体业务界面 | 不重复实现通用标题栏、关闭按钮和聚焦框 |

代码与配置入口：管理器 `Managers/SubWindowManager.lua`，配置 `Core/UI/SubWindowConfig.lua`，通用外壳 `System/UI/Common/SubWindow/UI_SubWindowHost.lua`，承载层 `System/UI/Common/SubWindow/UI_SubWindowLayer.lua`，窗口类路径 `Config/WindowClassPath.lua`，全局 UI 层号 `Core/UI/UILayer.lua`。

`UILayer.LAYER_SUBWINDOW = 9`。这个数字只是为了不打乱既有 `0~8` 的层号，**不代表绘制顺序**；真正的前后关系由 `UIRoot` 控件树的上下顺序决定。

项目中同时存在三个容易混淆的层级概念：

| 概念 | 作用范围 | 用途 |
|---|---|---|
| `WindowClassPath[xxx].WindowLayer` | 普通 `UIManager` 窗口 | 决定普通窗口进入哪个全局 UI 栈；作为 SubWin 打开时**不参与内部排序** |
| `UILayer.LAYER_SUBWINDOW` | 整个 SubWin 系统 | 值为 `9`，对应 `SubWindowWndLayer`，决定所有 SubWin 整体位于哪个全局栈 |
| `options.ZLayer` | SubWin 内部 | 决定不同 Host 之间的前后显示顺序，业务主要使用这一项 |

业务窗口作为 SubWin 打开后，管理器会把 Content 的 `WindowLayer` 注入为 `UILayer.LAYER_SUBWINDOW`。这个字段**不等于**业务传入的 `ZLayer`；业务传入的内部图层保存在 `handle.ZLayer`。

```text
ZLayer 只能比较 SubWin 与 SubWin。
它不能让 SubWin 越过 ModalWndLayer、Tips 或其他全局 UI 层。
```

管理器负责创建 Host、创建 Content、装载内容、槽位布局、聚焦、注入句柄和销毁；Host 负责外观、拖拽、关闭按钮和聚焦表现；业务 Content 负责数据初始化、事件注册、刷新和清理。

## 10.1.3 业务接入三步

### 第一步：创建业务窗口蓝图

创建一个普通 `UserWidget`，例如 `/Game/UI/Game/Example/UI_ExampleSubWin`。业务蓝图只需要制作内容区，不需要通用标题栏和关闭按钮，窗口最终会被铺满到 Host 的 `ContentPanel` 中。建议绑定一个继承 `Core.UI.BaseViewClass` 的 Lua 模块：

```lua
local UI_ExampleSubWin = UnLua.Class("Core.UI.BaseViewClass")

function UI_ExampleSubWin:OnOpen(data)
    UI_ExampleSubWin.Super.OnOpen(self)
    self.Data = data
end

function UI_ExampleSubWin:OnClose()
    -- 注销业务事件、计时器和回调。
    UI_ExampleSubWin.Super.OnClose(self)
end

function UI_ExampleSubWin:OnBusinessCloseClicked()
    self:CloseSelfView()
end

return UI_ExampleSubWin
```

### 第二步：注册业务窗口

保存蓝图后，在 Content Browser 中右键 `/Game/UI`，执行项目的“扫描 UserWidget”操作。确认 `Config/WindowClassPath.lua` 中存在对应项：

```lua
UI_ExampleSubWin = {
    ClassPath = "/Game/UI/Game/Example/UI_ExampleSubWin.UI_ExampleSubWin_C",
    WindowLayer = -1,
}
```

对于 SubWin，配置项中的 `WindowLayer` **不决定子窗体内部前后顺序**。`OpenSubWindow` 只需要通过该配置找到 `ClassPath`；内部顺序由打开参数 `ZLayer` 决定。不要为了让业务窗口成为 SubWin，专门把业务配置的 `WindowLayer` 改成 `9`——`9` 是 `UI_SubWindowLayer` 自身所在的系统层。

### 第三步：打开窗口

推荐使用配置常量，避免业务代码散落槽位名和图层数字：

```lua
local SubWindowConfig = require("Core.UI.SubWindowConfig")

local content, handle = _GDC.SubWindowManager:OpenSubWindow(
    "UI_ExampleSubWin",
    SubWindowConfig.SlotId.Center,
    { RoleId = 1001 },
    {
        Title = "示例窗口",
        Size = { X = 720, Y = 480 },
        ZLayer = SubWindowConfig.ZLayer.Normal,
        AllowMultiple = false,
    }
)

if not content then
    _GDC.Logger.LogError("Example", "打开 UI_ExampleSubWin 失败")
    return
end
```

`content` 是业务窗口实例，`handle` 是 SubWin 管理句柄。需要从外部关闭、聚焦或移动窗口时，应保存 `handle`。

## 10.1.4 `OpenSubWindow` 接口与 `options`

```lua
local content, handle = _GDC.SubWindowManager:OpenSubWindow(
    windowName,
    slotId,
    data,
    options
)
```

| 参数 | 类型 | 必填 | 说明 |
|---|---|:---:|---|
| `windowName` | `string` | 是 | 窗口逻辑名，通常是 `WindowClassPath` 的 key；也用于默认标题、同名索引、唯一键组合和按名称关闭 |
| `slotId` | `string` | 是 | 出生槽位。业务接口没有默认槽位，必须显式传入已注册槽位 |
| `data` | `any` | 否 | 仅在创建新实例时传给业务 `OnOpen(data)` |
| `options` | `table` | 否 | 窗口尺寸、标题、图层、复用方式等配置 |

`options` 字段：

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `Title` | `string` | `windowName` | Host 标题；只有默认 Host 蓝图存在 `TxtTitle` 时才显示 |
| `Size` | `table` | 自适应 | 窗口尺寸，例如 `{ X = 720, Y = 480 }`；宽高都必须大于 `0`，非法尺寸整体忽略 |
| `WindowSize` | `table` | 自适应 | `Size` 的兼容别名，优先读取 `Size` |
| `ZLayer` | `number` | `0` | SubWin 内部图层，数值越大越靠前，允许负数；非法值回退默认层 |
| `UniqueKey` | 可转字符串值 | `nil` | 实例唯一键；相同 `windowName + UniqueKey` 已存在时聚焦复用 |
| `AllowMultiple` | `boolean` | 允许多开 | 传 `false` 时，同名窗口已存在则聚焦复用 |
| `Draggable` | `boolean` | `true` | 传 `false` 禁止用户拖拽 |
| `Closable` | `boolean` | `true` | 传 `false` 隐藏默认 Host 的关闭按钮，仍可通过代码关闭 |
| `DragDetachThreshold` | `number` | `4` | 鼠标移动多少像素后从槽位脱离 |
| `ClassPath` | `string` | 配置路径 | 直接指定业务 Widget 类路径，不从 `WindowClassPath` 读取 |
| `WidgetClass` | `UClass` | `nil` | 直接指定已加载的业务 Widget 类，也兼容字段名 `Class` |
| `HostClassPath` | `string` | 默认 Host 路径 | 使用自定义 Host，普通业务窗口通常不要修改 |

尺寸处理规则：`Size` 有效时使用 `Size`；未指定时使用 Widget 的期望尺寸；仍无法取得有效尺寸时，使用默认 `640 × 480` 参与布局。

返回值：

| 返回值 | 说明 |
|---|---|
| `content` | 业务 Content 实例；打开失败为 `nil` |
| `handle` | SubWin 句柄；打开失败为 `nil`；复用命中时返回已有句柄 |

调用方应首先判断 `content`：

```lua
local content, handle = _GDC.SubWindowManager:OpenSubWindow(...)
if not content then
    return
end
```

### 默认多开、同名单例与按 Key 复用

不传 `UniqueKey` 且不传 `AllowMultiple = false` 时，每次调用都会创建新实例。同名只保留一个：

```lua
_GDC.SubWindowManager:OpenSubWindow(
    "UI_ExampleSubWin", "Center", data, { AllowMultiple = false }
)
```

同类窗口按业务 Key 区分实例：

```lua
_GDC.SubWindowManager:OpenSubWindow(
    "UI_RoleDetailSubWin", "Center", roleData,
    { UniqueKey = roleData.RoleId, Title = roleData.Name }
)
```

不同 `RoleId` 创建不同实例；相同 `RoleId` 复用已有实例。复用命中的行为必须明确：只聚焦已有窗口；不再次调用 `OnOpen(data)`；不更新槽位、标题、尺寸和 `ZLayer`；返回已有句柄。需要刷新数据时，通过返回的 `content` 主动调用业务刷新接口：

```lua
local content = _GDC.SubWindowManager:OpenSubWindow(...)
if content and content.RefreshData then
    content:RefreshData(newData)
end
```

不建议同时使用变化的 `UniqueKey` 和 `AllowMultiple = false`，后者会让同名窗口整体保持单例。

### 直接指定 `ClassPath` / `WidgetClass`

传 `ClassPath = "/Game/UI/Game/Example/UI_ExampleSubWin.UI_ExampleSubWin_C"` 可绕过 `WindowClassPath` 直接打开；也可传 `WidgetClass`。即使如此，`windowName` 仍然必填，因为同名索引、默认标题和按名称关闭都依赖它。

### 自定义 Host 的要求

普通业务不要自定义 Host。若通过 `HostClassPath` 替换，自定义 Host 至少需要实现 `SetSubWindowContent(contentWidget) -> boolean`；为兼容初始化、焦点表现和释放流程，还应实现：

```lua
InitializeSubWindow(handle, options)
SetSubWindowFocused(isFocused)
ReleaseSubWindow()
```

拖拽、点击聚焦、鼠标捕获、关闭按钮以及 Host 被外部销毁时通知管理器等行为，由默认 Host 的 Lua 模块实现，**不是管理器自动注入**。自定义 Host 若要保留完整能力，应继续绑定默认 Host Lua，或自行实现等价逻辑。管理器如何判定自定义 Host 初始化成功，文档未明确。

## 10.1.5 业务窗口要求与生命周期

必要要求：

1. 业务资产必须是能够由 `UWidgetBlueprintLibrary.Create` 创建的 Widget 类。
2. 使用窗口名打开时，必须能在 `Config/WindowClassPath.lua` 中找到对应 `ClassPath`。
3. 业务内容应适合被放入 Host 的 `ContentPanel`；管理器会把内容铺满 Host 内容区。
4. 窗口大小建议通过 `options.Size` 明确指定。

推荐要求：

1. Lua 类继承 `Core.UI.BaseViewClass`，以便直接使用 `CloseSelfView()`。
2. 在 `OnOpen(data)` 中初始化业务数据、注册事件。
3. 在 `OnClose()` 中注销事件、清理计时器、解除回调，并调用父类 `OnClose()`。
4. 不要在业务 Content 中重复实现通用标题栏、通用聚焦框和通用关闭按钮。
5. 不要直接对业务 Content 调用 `RemoveFromParent()`，也不要使用 `UIManager:CloseWindow()` 关闭 SubWin。

打开时的执行顺序：

```text
创建 Host 和 Content → Host 装载 Content → 槽位布局和聚焦
→ Content:ActivateWidget()（如果存在）→ Content:OnOpen(data)（如果存在）
```

关闭时的执行顺序：

```text
从槽位和管理索引移除 → Content:OnClose()（如果存在）
→ Content:DeactivateWidget()（如果存在）→ Host 和 Content 从界面移除
```

管理器打开窗口后会向业务 Content 注入：

| 字段 | 说明 |
|---|---|
| `SubWindowHandle` | 当前 SubWin 句柄 |
| `_SubWindowHandle` | 同一句柄的内部兼容字段 |
| `WindowName` | 打开时传入的 `windowName` |
| `WindowLayer` | 固定为 `UILayer.LAYER_SUBWINDOW` |

窗口关闭后，两个句柄字段会被清空。不要在窗口关闭后继续使用旧句柄中的 `Content`、`Host` 或 `CanvasSlot`。

输入与拖拽注意事项：

- 默认 `Draggable ~= false`，窗口允许拖拽。
- Host 会先在预览事件中聚焦窗口并返回 `Unhandled`；未被业务子控件消费的左键事件才会冒泡到 Host，并可能开始窗口拖拽。
- 拖动距离达到阈值后，窗口立即脱离原槽位，原槽位中的其他窗口补位。
- 松开鼠标后**不会自动吸附**到最近槽位；如需重新吸附，应显式调用 `AttachSubWindowToSlot()`。
- 如果业务窗口有复杂的空白区点击、框选或自定义拖拽交互，建议传 `Draggable = false`。

## 10.1.6 槽位定位与级联

槽位定义在 `Core/UI/SubWindowConfig.lua`，定位公式：

```text
窗口左上角位置
= CanvasSize × Anchor
+ PixelOffset
- WindowSize × Pivot
+ CascadeIndex × CascadeDelta
```

| 槽位 | Anchor | Pivot | 首个窗口中心位置 | 级联方向 |
|---|---|---|---|---|
| `LeftTop` | `(1/6, 0.5)` | `(0.5, 0.5)` | 屏幕宽度 `1/6`、高度 `1/2` | 每个后续窗口左移 `32`、下移 `32` |
| `TopMid` | `(0.5, 0.5)` | `(0.5, 0.5)` | 屏幕正中央 | 每个后续窗口左移 `32`、下移 `32` |
| `RightTop` | `(5/6, 0.5)` | `(0.5, 0.5)` | 屏幕宽度 `5/6`、高度 `1/2` | 每个后续窗口左移 `32`、下移 `32` |
| `Center` | `(0.5, 0.5)` | `(0.5, 0.5)` | 屏幕正中央 | 每个后续窗口左移 `32`、下移 `32` |

`LeftTop`、`TopMid`、`RightTop` 是已有兼容名称。从当前实际配置看，它们的 Y 坐标都是屏幕高度的 `1/2`，并不位于屏幕顶部。现有槽位的 `PixelOffset` 具体数值，文档未逐项列出。

`TopMid` 与 `Center` 当前物理坐标相同，但它们是两个独立的逻辑槽位，分别维护自己的级联队列，可能完全重叠但不会互相占用级联索引。新业务需要表达“屏幕正中央”时，推荐使用语义更明确的 `Center`；`TopMid` 主要用于兼容已有调用。

级联规则：

- 同一槽位内所有 `ZLayer` 的窗口共享一套级联队列。
- 新窗口追加到当前槽位队列末尾。
- 关闭或拖离中间窗口后，后面的窗口立即向前补位。
- 聚焦只改变前后显示顺序，不改变槽位队列。
- 窗口位置会限制在 Canvas 可见范围内；级联超出屏幕时可能在边缘发生重叠。

这种“补位跳动”是刻意设计的行为。使用槽位常量：

```lua
local SubWindowConfig = require("Core.UI.SubWindowConfig")
_GDC.SubWindowManager:OpenSubWindow(
    "UI_ExampleSubWin", SubWindowConfig.SlotId.Center, nil
)
```

新增槽位时，在 `Core/UI/SubWindowConfig.lua` 同时增加 `SlotId` 和 `Slots` 配置。以 `LeftBottom` 为例，`Slots` 项包含 `AnchorX/Y`、`PixelOffsetX/Y`、`PivotX/Y`、`CascadeDeltaX/Y`；示例值为 `(0,1)`、`(40,-40)`、`(0,1)`、`(32,-32)`。管理器初始化时自动注册配置中的槽位，不需要修改蓝图；运行中修改配置后，需要重新初始化管理器或重启流程才会生效。

## 10.1.7 `ZLayer` 排序规则

每个窗口的排序键是：

```text
ZLayer 升序
→ 同层 FocusSerial 升序
→ Handle Id 升序兜底
```

数组越靠后，实际 Canvas ZOrder 越高。最终行为：

1. `ZLayer` 高的窗口永远显示在 `ZLayer` 低的窗口前面。
2. 点击低层窗口时，它会获得逻辑焦点并在自己的层内置顶，但不会盖住更高层窗口。
3. 相同 `ZLayer` 下，最近聚焦的窗口显示在最前面。
4. `ZLayer` 跨槽位全局生效，不是每个槽位单独排序。
5. 拖离或重新吸附槽位不会改变 `ZLayer`。
6. 实际 Canvas ZOrder 会压缩为连续的 `0..N-1`，避免预留图层间距造成跨层穿透。

示例：A（`LeftTop`，`0`）、B（`RightTop`，`0`）、C（`Center`，`100`）。点击 A 后，同层顺序可能变为 `B → A`，但最终显示顺序仍然是 `B → A → C`，A 不会盖住 C。

推荐使用配置常量：

```lua
SubWindowConfig.ZLayer = {
    Background = -100,
    Normal = 0,
    Important = 100,
    AlwaysOnTop = 1000,
}
```

底层仍接受任意有限数字。建议使用整数并预留间隔（如 `0`、`10`、`100`），方便后续插入新层级。当前没有动态修改 `ZLayer` 的公开接口；如果必须改变层级，建议关闭旧实例后以新的 `ZLayer` 重新打开。

## 10.1.8 其他常用接口

| 接口 | 作用 |
|---|---|
| `FocusSubWindow(handle)` | 聚焦并在相同 `ZLayer` 内置顶 |
| `GetSubWindowHandle(content)` | 由 Content、Host 或句柄取句柄；业务也可读 `self.SubWindowHandle` |
| `MoveSubWindow(handle, x, y)` | 移到 Canvas 内左上角像素位置；已吸附时先脱离槽位 |
| `DetachSubWindowFromSlot(handle)` | 脱离槽位并保持当前位置，原槽位其他窗口补位 |
| `AttachSubWindowToSlot(handle, slotId)` | 追加到目标槽位队列末尾，不改变 `ZLayer` |
| `GetSubWindowPosition(handle)` | 返回当前左上角位置 |

## 10.1.9 常见场景与踩坑

单例窗口传 `AllowMultiple = false`，对象详情窗口传 `UniqueKey = RoleId`；需要压在普通 SubWin 上方时用 `ZLayer.Important`（仅限 SubWin 内部）；状态窗口可传 `Draggable = false`、`Closable = false`，流程结束时通过保存的 `handle` 关闭。

| 现象 | 原因与处理 |
|---|---|
| 打开失败返回 `nil` | 依次检查管理器是否初始化、`windowName` 是否为空、槽位是否注册、`WindowClassPath`/`ClassPath` 是否有效、Layer 是否有 `SubWindowCanvas`、Host 是否有 `ContentPanel` |
| 窗口不在预期位置 | 必须显式传槽位；检查尺寸是否有效；`TopMid` 与 `Center` 首窗可能完全重叠；边界限制或已脱离槽位 |
| 点击低层窗口仍被高层盖住 | 预期行为：聚焦只能在相同 `ZLayer` 内置顶 |
| 重复打开数据未刷新 | 复用命中不会再次 `OnOpen(data)`，需通过返回的 `content` 调用业务刷新 |
| 新槽位或 `ZLayer` 不生效 | 复用实例保持创建时的槽位和 `ZLayer`；先关闭旧实例再新建 |
| `Closable = false` 后无法代码关闭 | 该参数只隐藏按钮；`CloseSelfView()` / `CloseSubWindow()` 仍有效 |
| Content 的 `WindowLayer` 变成 `9` | 管理器注入的系统层标识，内部图层看 `handle.ZLayer` |
| 关闭后继续用旧 handle | 无效；关闭后 `IsClosed == true`，`Content`/`Host`/`CanvasSlot` 均为 `nil` |

## 10.1.10 业务接入检查清单

- [ ] 业务 Widget 已创建并绑定正确 Lua 模块；
- [ ] 已执行 UI 扫描，`WindowClassPath` 中存在正确路径；
- [ ] `OnOpen(data)` 正确初始化业务数据；
- [ ] `OnClose()` 正确清理事件和计时器，并调用父类；
- [ ] 打开时显式选择了合适槽位；
- [ ] 明确窗口是默认多开、同名单例还是按 `UniqueKey` 多实例；
- [ ] 使用 `SubWindowConfig.ZLayer` 常量或约定好的业务层级；
- [ ] 需要外部控制时保存了返回的 `handle`；
- [ ] 窗口内部关闭使用 `CloseSelfView()`；
- [ ] 没有直接使用 `RemoveFromParent()` 或 `UIManager:CloseWindow()` 关闭 SubWin；
- [ ] 已验证同槽位级联、同层聚焦、高低层遮挡和窗口关闭行为。

## 相关章节

- [10.2 SubWin 的关闭与生命周期](02-SubWin的关闭与生命周期.md)：关闭路由、清理内容与对象释放时机。
- [10.3 桌面子窗体蓝图搭建](03-桌面子窗体蓝图搭建.md)：UIRoot、Layer、Host 的控件契约与验收。
- 第 02、03 章：Lua 框架、`BaseViewClass`、UMG/CommonUI 基础；第 12、13 章：Steam 平台细节与交易行等业务接入案例。

## 来源

- `Projs/GoldenCity/doc/SubWin业务接入与使用指南.md`
  - 第 1~3 节：SubWin 定义、结构关系、业务接入三步、业务要求与生命周期
  - 第 4 节：`OpenSubWindow` 接口、`options`、多开/单例/`UniqueKey` 复用、自定义 Host
  - 第 5~6 节：槽位定位与级联、三种层级概念、`ZLayer` 排序
  - 第 7~12 节：关闭方法、常用接口、业务场景、常见问题、检查清单
- `Projs/GoldenCity/doc/桌面式子窗体系统开发指南.md`
  - 第 2~4 节：UIRoot、`UI_SubWindowLayer`、`UI_SubWindowHost` 的蓝图契约
  - 第 7 节：槽位与级联布局

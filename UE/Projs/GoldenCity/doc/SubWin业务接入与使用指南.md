# SubWin 业务接入与使用指南

## 1. SubWin 是什么

SubWin 是项目中的桌面式子窗体系统。它会把业务 `UserWidget` 作为内容放进统一的 `UI_SubWindowHost` 外壳，并提供：

- 标题和关闭按钮；
- 窗口聚焦和同层置顶；
- 拖拽、边界限制；
- 预设槽位和同槽位级联布局；
- 子窗体内部图层 `ZLayer`；
- 统一的打开、复用和关闭生命周期。

业务窗口只负责自己的内容和业务逻辑，不需要重复制作通用标题栏、窗口边框和关闭逻辑。

### 1.1 结构关系

```text
UIRoot
└── SubWindowWndLayer                 子窗体系统所在的全局 UI 栈
    └── UI_SubWindowLayer
        └── SubWindowCanvas
            ├── UI_SubWindowHost      通用窗体外壳
            │   └── 业务 Content
            └── UI_SubWindowHost
                └── 业务 Content
```

相关代码：

- 管理器：`Managers/SubWindowManager.lua`
- 配置：`Core/UI/SubWindowConfig.lua`
- 通用外壳：`System/UI/Common/SubWindow/UI_SubWindowHost.lua`
- 承载层：`System/UI/Common/SubWindow/UI_SubWindowLayer.lua`

> 基础蓝图的创建和 UIRoot 配置见 `Doc/桌面式子窗体系统开发指南.md`。本文重点介绍业务侧如何接入和使用。

---

## 2. 快速接入一个业务 SubWin

### 2.1 第一步：创建业务窗口蓝图

创建一个业务 `UserWidget`，例如：

```text
/Game/UI/Game/Example/UI_ExampleSubWin
```

业务蓝图只需要制作内容区，不需要自己再做通用窗体标题栏和通用关闭按钮。窗口最终会被铺满到 Host 的 `ContentPanel` 中。

如果希望业务 Lua 使用 `OnOpen`、`OnClose` 和 `CloseSelfView`，建议绑定一个继承 `Core.UI.BaseViewClass` 的 Lua 模块：

```lua
local UI_ExampleSubWin = UnLua.Class("Core.UI.BaseViewClass")

function UI_ExampleSubWin:OnOpen(data)
    UI_ExampleSubWin.Super.OnOpen(self)
    self.Data = data
end

function UI_ExampleSubWin:OnClose()
    -- 在这里注销业务事件、计时器和回调。
    UI_ExampleSubWin.Super.OnClose(self)
end

function UI_ExampleSubWin:OnBusinessCloseClicked()
    self:CloseSelfView()
end

return UI_ExampleSubWin
```

### 2.2 第二步：注册业务窗口

保存业务蓝图后，在 Content Browser 中右键 `/Game/UI`，执行项目的“扫描 UserWidget”操作。

扫描后确认 `Config/WindowClassPath.lua` 中存在对应项：

```lua
UI_ExampleSubWin = {
    ClassPath = "/Game/UI/Game/Example/UI_ExampleSubWin.UI_ExampleSubWin_C",
    WindowLayer = -1,
}
```

对于 SubWin，配置项中的 `WindowLayer` 不决定子窗体内部前后顺序。`OpenSubWindow` 只需要通过该配置找到 `ClassPath`；内部前后顺序由打开参数 `ZLayer` 决定。

> 不要为了让业务窗口成为 SubWin，专门把业务配置的 `WindowLayer` 改成 `9`。`9` 是 `UI_SubWindowLayer` 自身所在的系统层，不是业务窗口配置要求。

### 2.3 第三步：打开窗口

推荐使用配置常量，避免业务代码散落槽位名和图层数字：

```lua
local SubWindowConfig = require("Core.UI.SubWindowConfig")

local content, handle = _GDC.SubWindowManager:OpenSubWindow(
    "UI_ExampleSubWin",
    SubWindowConfig.SlotId.Center,
    {
        RoleId = 1001,
    },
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

---

## 3. 业务窗口要求

## 3.1 必要要求

1. 业务资产必须是能够由 `UWidgetBlueprintLibrary.Create` 创建的 Widget 类。
2. 使用窗口名打开时，必须能在 `Config/WindowClassPath.lua` 中找到对应 `ClassPath`。
3. 业务内容应适合被放入 Host 的 `ContentPanel`。管理器会把内容铺满 Host 内容区。
4. 窗口大小建议通过 `options.Size` 明确指定；不指定时会使用 Widget 的期望尺寸，并在无法取得有效尺寸时使用默认 `640 × 480` 参与布局。

## 3.2 推荐要求

1. Lua 类继承 `Core.UI.BaseViewClass`，以便直接使用 `CloseSelfView()`。
2. 在 `OnOpen(data)` 中初始化业务数据、注册事件。
3. 在 `OnClose()` 中注销事件、清理计时器、解除回调，并调用父类 `OnClose()`。
4. 不要在业务 Content 中重复实现通用标题栏、通用聚焦框和通用关闭按钮；这些职责默认由 Host 负责。
5. 不要直接对业务 Content 调用 `RemoveFromParent()`，也不要使用 `UIManager:CloseWindow()` 关闭 SubWin，应走 `SubWindowManager` 或 `CloseSelfView()`。

## 3.3 可选生命周期

打开新窗口时，管理器按以下顺序执行：

```text
创建 Host 和 Content
→ Host 装载 Content
→ 槽位布局和聚焦
→ Content:ActivateWidget()（如果存在）
→ Content:OnOpen(data)（如果存在）
```

关闭时按以下顺序执行：

```text
从槽位和管理索引移除
→ Content:OnClose()（如果存在）
→ Content:DeactivateWidget()（如果存在）
→ Host 和 Content 从界面移除
```

管理器打开窗口后会向业务 Content 注入：

| 字段 | 说明 |
|---|---|
| `SubWindowHandle` | 当前 SubWin 句柄 |
| `_SubWindowHandle` | 同一句柄的内部兼容字段 |
| `WindowName` | 打开时传入的 `windowName` |
| `WindowLayer` | 固定为 `UILayer.LAYER_SUBWINDOW` |

窗口关闭后，两个句柄字段会被清空。不要在窗口关闭后继续使用旧句柄中的 `Content`、`Host` 或 `CanvasSlot`。

## 3.4 输入与拖拽注意事项

- 默认 `Draggable ~= false`，窗口允许拖拽。
- Host 会先在预览事件中聚焦窗口并返回 `Unhandled`；随后业务子控件处理鼠标事件，未被子控件消费的左键事件才会冒泡到 Host，并可能开始窗口拖拽。
- 拖动距离达到阈值后，窗口立即脱离原槽位，原槽位中的其他窗口会补位。
- 松开鼠标后不会自动吸附到最近槽位；如需重新吸附，应显式调用 `AttachSubWindowToSlot()`。
- 如果业务窗口有复杂的空白区点击、框选或自定义拖拽交互，建议传 `Draggable = false`，避免与窗口拖拽冲突。

---

## 4. `OpenSubWindow` 接口

### 4.1 接口签名

```lua
local content, handle = _GDC.SubWindowManager:OpenSubWindow(
    windowName,
    slotId,
    data,
    options
)
```

### 4.2 主参数

| 参数 | 类型 | 必填 | 说明 |
|---|---|:---:|---|
| `windowName` | `string` | 是 | 窗口逻辑名。通常是 `WindowClassPath` 的 key，也用于默认标题、同名索引、唯一键组合和按名称关闭。 |
| `slotId` | `string` | 是 | 出生槽位。业务接口没有默认槽位，必须显式传入已注册槽位。 |
| `data` | `any` | 否 | 仅在创建新实例时传给业务 `OnOpen(data)`。 |
| `options` | `table` | 否 | 窗口尺寸、标题、图层、复用方式等配置。 |

### 4.3 `options` 参数

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `Title` | `string` | `windowName` | Host 标题。只有默认 Host 蓝图存在 `TxtTitle` 时才会显示。 |
| `Size` | `table` | 自适应 | 窗口尺寸，例如 `{ X = 720, Y = 480 }`。有效尺寸要求宽高都大于 `0`；非法尺寸会被整体忽略并回退到自适应。 |
| `WindowSize` | `table` | 自适应 | `Size` 的兼容别名。优先读取 `Size`。 |
| `ZLayer` | `number` | `0` | SubWin 内部图层。数值越大越靠前，允许负数。非法值回退到默认层。 |
| `UniqueKey` | 任意可转字符串值 | `nil` | 实例唯一键。相同 `windowName + UniqueKey` 已存在时直接聚焦复用。 |
| `AllowMultiple` | `boolean` | 允许多开 | 传 `false` 时，同名窗口已存在则直接聚焦复用。 |
| `Draggable` | `boolean` | `true` | 传 `false` 禁止用户拖拽。 |
| `Closable` | `boolean` | `true` | 传 `false` 隐藏默认 Host 的关闭按钮；仍然可以通过代码关闭。 |
| `DragDetachThreshold` | `number` | `4` | 鼠标移动多少像素后从槽位脱离。仅影响拖拽脱离阈值。 |
| `ClassPath` | `string` | 配置路径 | 直接指定业务 Widget 类路径，不从 `WindowClassPath` 读取。 |
| `WidgetClass` | `UClass` | `nil` | 直接指定已加载的业务 Widget 类。也兼容字段名 `Class`。 |
| `HostClassPath` | `string` | 默认 Host 路径 | 使用自定义 Host。普通业务窗口通常不要修改。 |

### 4.4 返回值

| 返回值 | 说明 |
|---|---|
| `content` | 业务 Content 实例。打开失败时为 `nil`。 |
| `handle` | SubWin 句柄。打开失败时为 `nil`；复用命中时返回已有句柄。 |

调用方应首先判断 `content`：

```lua
local content, handle = _GDC.SubWindowManager:OpenSubWindow(...)
if not content then
    return
end
```

### 4.5 默认多开、同名单例和按 Key 复用

#### 默认行为：允许多开

```lua
_GDC.SubWindowManager:OpenSubWindow("UI_ExampleSubWin", "Center", data)
```

不传 `UniqueKey` 且不传 `AllowMultiple = false` 时，每次调用都会创建新实例。

#### 同名只保留一个

```lua
_GDC.SubWindowManager:OpenSubWindow(
    "UI_ExampleSubWin",
    "Center",
    data,
    { AllowMultiple = false }
)
```

#### 同类窗口按业务 Key 区分实例

```lua
_GDC.SubWindowManager:OpenSubWindow(
    "UI_RoleDetailSubWin",
    "Center",
    roleData,
    {
        UniqueKey = roleData.RoleId,
        Title = roleData.Name,
    }
)
```

不同 `RoleId` 会创建不同实例；相同 `RoleId` 会复用已有实例。

> 复用命中时只会聚焦已有窗口，不会再次调用 `OnOpen(data)`，也不会更新已有窗口的槽位、标题、尺寸和 `ZLayer`。如果需要刷新复用窗口的数据，应在调用后通过返回的 `content` 主动调用业务刷新接口。

> 不建议同时使用变化的 `UniqueKey` 和 `AllowMultiple = false`。`AllowMultiple = false` 会让同名窗口整体保持单例，从而失去按 Key 多实例的意义。

### 4.6 不经过 `WindowClassPath` 直接打开

```lua
_GDC.SubWindowManager:OpenSubWindow(
    "RuntimeExampleSubWin",
    "Center",
    data,
    {
        ClassPath = "/Game/UI/Game/Example/UI_ExampleSubWin.UI_ExampleSubWin_C",
    }
)
```

即使直接传 `ClassPath` 或 `WidgetClass`，`windowName` 仍然必填。

### 4.7 自定义 Host 的要求

普通业务不要自定义 Host。如果确实需要通过 `HostClassPath` 替换默认 Host，自定义 Host 至少需要实现：

```lua
SetSubWindowContent(contentWidget) -> boolean
```

为了兼容管理器提供的初始化、焦点表现和释放流程，还应实现：

```lua
InitializeSubWindow(handle, options)
SetSubWindowFocused(isFocused)
ReleaseSubWindow()
```

拖拽、点击聚焦、鼠标捕获、关闭按钮以及 Host 被外部销毁时通知管理器等行为，由默认 Host 的 Lua 模块实现，并不是管理器自动注入。自定义 Host 若要保留完整能力，应继续绑定默认 Host Lua，或自行实现等价的鼠标事件、关闭和销毁通知逻辑。

默认 Host 的蓝图契约见 `Doc/桌面式子窗体系统开发指南.md`。

---

## 5. 已有槽位

槽位定义在 `Core/UI/SubWindowConfig.lua` 中。

### 5.1 槽位定位公式

```text
窗口左上角位置
= CanvasSize × Anchor
+ PixelOffset
- WindowSize × Pivot
+ CascadeIndex × CascadeDelta
```

当前所有槽位：

| 槽位 | Anchor | Pivot | 首个窗口中心位置 | 级联方向 |
|---|---|---|---|---|
| `LeftTop` | `(1/6, 0.5)` | `(0.5, 0.5)` | 屏幕宽度 `1/6`、高度 `1/2` | 每个后续窗口左移 `32`、下移 `32` |
| `TopMid` | `(0.5, 0.5)` | `(0.5, 0.5)` | 屏幕正中央 | 每个后续窗口左移 `32`、下移 `32` |
| `RightTop` | `(5/6, 0.5)` | `(0.5, 0.5)` | 屏幕宽度 `5/6`、高度 `1/2` | 每个后续窗口左移 `32`、下移 `32` |
| `Center` | `(0.5, 0.5)` | `(0.5, 0.5)` | 屏幕正中央 | 每个后续窗口左移 `32`、下移 `32` |

> `LeftTop`、`TopMid`、`RightTop` 是已有兼容名称。从当前实际配置看，它们的 Y 坐标都是屏幕高度的 `1/2`，并不位于屏幕顶部。

### 5.2 `TopMid` 与 `Center` 的区别

`TopMid` 和 `Center` 当前物理坐标相同，但它们是两个独立的逻辑槽位，分别维护自己的级联队列。

例如：

```text
TopMid 第 1 个窗口：屏幕正中央
Center 第 1 个窗口：屏幕正中央
```

它们可能完全重叠，但不会互相占用级联索引。新业务需要表达“屏幕正中央”时，推荐使用语义更明确的 `Center`；`TopMid` 主要用于兼容已有调用。

### 5.3 槽位级联规则

- 同一槽位内所有 `ZLayer` 的窗口共享一套级联队列。
- 新窗口追加到当前槽位队列末尾。
- 关闭或拖离中间窗口后，后面的窗口会立即向前补位。
- 聚焦只改变前后显示顺序，不改变槽位队列，因此不会因为点击窗口而改变位置。
- 窗口位置会限制在 Canvas 可见范围内；级联超出屏幕时可能在边缘发生重叠。

### 5.4 使用槽位常量

```lua
local SubWindowConfig = require("Core.UI.SubWindowConfig")

_GDC.SubWindowManager:OpenSubWindow(
    "UI_ExampleSubWin",
    SubWindowConfig.SlotId.Center,
    nil
)
```

### 5.5 新增槽位

需要扩展系统槽位时，在 `Core/UI/SubWindowConfig.lua` 同时增加 `SlotId` 和 `Slots` 配置：

```lua
SlotId = {
    -- 已有槽位……
    LeftBottom = "LeftBottom",
},

Slots = {
    -- 已有槽位……
    LeftBottom = {
        AnchorX = 0,
        AnchorY = 1,
        PixelOffsetX = 40,
        PixelOffsetY = -40,
        PivotX = 0,
        PivotY = 1,
        CascadeDeltaX = 32,
        CascadeDeltaY = -32,
    },
},
```

管理器初始化时会自动注册配置中的槽位，不需要修改蓝图。运行中修改配置后，需要重新初始化管理器或重启流程后才会自动生效。

---

## 6. Layer 和 `ZLayer` 的用法

项目中存在几个容易混淆的“层”概念。

### 6.1 三种层级概念

| 概念 | 作用范围 | 用途 |
|---|---|---|
| `WindowClassPath[xxx].WindowLayer` | 普通 UIManager 窗口 | 决定通过 `UIManager:OpenWindow` 时进入哪个全局 UI 栈。作为 SubWin 打开时，该值不参与内部排序。 |
| `UILayer.LAYER_SUBWINDOW` | 整个 SubWin 系统 | 值为 `9`，映射 UIRoot 的 `SubWindowWndLayer`，决定所有 SubWin 整体处于哪一个 UI 栈。 |
| `options.ZLayer` | SubWin 内部 | 决定不同 SubWin Host 之间的前后显示顺序。业务主要使用这一项。 |

业务窗口作为 SubWin 打开后，管理器会把 Content 的 `WindowLayer` 注入为 `UILayer.LAYER_SUBWINDOW`。这个字段不等于业务传入的 `ZLayer`。

### 6.2 全局 SubWin 层

`UILayer.LAYER_SUBWINDOW = 9` 对应 UIRoot 中的 `SubWindowWndLayer`。所有 SubWin 都在这个全局层内。

SubWin 整体与一级窗口、二级窗口、Modal、Tips 等其他 UI 的前后关系，最终由 UIRoot 蓝图中的控件树顺序决定，不能通过业务 `ZLayer` 跨越到其他全局 UI 栈。

因此：

```text
ZLayer 只能比较 SubWin 与 SubWin
不能让 SubWin 越过 ModalWndLayer、Tips 或其他全局 UI 层
```

### 6.3 `ZLayer` 排序规则

每个窗口的排序键是：

```text
ZLayer 升序
→ 同层 FocusSerial 升序
→ Handle Id 升序兜底
```

数组越靠后，实际 Canvas ZOrder 越高。

最终行为：

1. `ZLayer` 高的窗口永远显示在 `ZLayer` 低的窗口前面。
2. 点击低层窗口时，它会获得逻辑焦点并在自己的层内置顶，但不会盖住更高层窗口。
3. 相同 `ZLayer` 下，最近聚焦的窗口显示在最前面。
4. `ZLayer` 跨槽位全局生效，不是每个槽位单独排序。
5. 拖离或重新吸附槽位不会改变 `ZLayer`。

示例：

| 窗口 | 槽位 | ZLayer |
|---|---|---:|
| A | `LeftTop` | `0` |
| B | `RightTop` | `0` |
| C | `Center` | `100` |

点击 A 后，同层顺序可能变为 `B → A`，但最终显示顺序仍然是：

```text
后：B → A → C：前
```

A 不会盖住 C。

### 6.4 推荐图层常量

配置中提供了常用值：

```lua
SubWindowConfig.ZLayer = {
    Background = -100,
    Normal = 0,
    Important = 100,
    AlwaysOnTop = 1000,
}
```

推荐业务使用常量：

```lua
local SubWindowConfig = require("Core.UI.SubWindowConfig")

_GDC.SubWindowManager:OpenSubWindow(
    "UI_ImportantSubWin",
    SubWindowConfig.SlotId.Center,
    nil,
    {
        ZLayer = SubWindowConfig.ZLayer.Important,
    }
)
```

底层仍接受任意有限数字。建议使用整数并预留间隔，例如 `0`、`10`、`100`，方便后续插入新层级。

### 6.5 复用窗口的图层

`ZLayer` 是窗口实例创建时的固定属性。`UniqueKey` 或 `AllowMultiple = false` 命中已有窗口后：

- 只聚焦已有窗口；
- 保持已有槽位；
- 保持已有标题和尺寸；
- 保持创建时的 `ZLayer`；
- 不再次执行 `OnOpen(data)`。

当前没有动态修改 `ZLayer` 的公开接口。如果必须改变层级，建议关闭旧实例后以新的 `ZLayer` 重新打开。

---

## 7. 窗口关闭方法

## 7.1 业务窗口自己的关闭按钮：统一调用 `CloseSelfView()`

业务 Lua 继承 `BaseViewClass` 后，业务窗口自己的关闭按钮只需要绑定一个点击回调，并在回调中调用：

```lua
function UI_ExampleSubWin:OnBusinessCloseClicked()
    self:CloseSelfView()
end
```

业务侧不需要判断当前窗口是否由 SubWin Host 承载，也不需要获取或保存 Host。`CloseSelfView()` 会识别 `SubWindowHandle`，自动转交给 `SubWindowManager`，统一关闭业务 Content 及其 Host，并执行正常的关闭生命周期。

> 业务窗口自己的所有关闭入口都应统一调用 `self:CloseSelfView()`，不要直接调用 `RemoveFromParent()` 或 `UIManager:CloseWindow()`。

## 7.2 通过句柄或 Content 关闭

```lua
_GDC.SubWindowManager:CloseSubWindow(handle)
```

也可以传业务 Content 实例：

```lua
_GDC.SubWindowManager:CloseSubWindow(content)
```

默认 Host 的关闭按钮内部也是调用 `CloseSubWindow(handle)`。

返回值：

- `true`：成功关闭；
- `false`：句柄无效、已关闭或正在关闭。

## 7.3 按窗口名关闭全部同名实例

```lua
local closedCount = _GDC.SubWindowManager:CloseSubWindowsByName(
    "UI_ExampleSubWin"
)
```

该方法会关闭当前所有同名实例，并返回实际关闭数量。适合默认多开或使用多个 `UniqueKey` 的窗口。

## 7.4 关闭全部 SubWin

```lua
_GDC.SubWindowManager:CloseAllSubWindows(true)
```

该接口通常用于系统清理、调试或场景流程，不建议普通业务按钮随意调用。

## 7.5 隐藏默认关闭按钮

```lua
_GDC.SubWindowManager:OpenSubWindow(
    "UI_ExampleSubWin",
    "Center",
    nil,
    {
        Closable = false,
    }
)
```

`Closable = false` 只会隐藏默认 Host 的关闭按钮，不会禁止代码调用 `CloseSelfView()` 或 `CloseSubWindow()`。

## 7.6 不推荐的关闭方式

不要使用以下方式关闭 SubWin：

```lua
-- 不推荐
self:RemoveFromParent()
_GDC.UIManager:CloseWindow(self.WindowName)
```

原因是 SubWinManager 还需要同步清理：

- 句柄索引；
- 槽位队列；
- 焦点状态；
- ZOrder；
- Host 和 Content 生命周期。

统一走 SubWin 关闭接口才能保证状态完整。

---

## 8. 其他常用接口

### 8.1 聚焦窗口

```lua
_GDC.SubWindowManager:FocusSubWindow(handle)
```

窗口会获得焦点，并在相同 `ZLayer` 内移动到最前。它不会越过更高 `ZLayer` 的窗口。

### 8.2 获取句柄

```lua
local handle = _GDC.SubWindowManager:GetSubWindowHandle(content)
```

可传 Content、Host 或有效句柄。业务 Content 通常也可以直接读取：

```lua
local handle = self.SubWindowHandle
```

### 8.3 移动窗口

```lua
_GDC.SubWindowManager:MoveSubWindow(handle, x, y)
```

坐标是 SubWindow Canvas 内的左上角像素位置。窗口如果仍吸附在槽位中，会先脱离槽位，再移动并执行边界限制。

### 8.4 脱离槽位

```lua
_GDC.SubWindowManager:DetachSubWindowFromSlot(handle)
```

脱离后保持当前位置，不再跟随原槽位布局；原槽位其他窗口会立即补位。

### 8.5 重新吸附槽位

```lua
local SubWindowConfig = require("Core.UI.SubWindowConfig")

_GDC.SubWindowManager:AttachSubWindowToSlot(
    handle,
    SubWindowConfig.SlotId.Center
)
```

窗口会追加到目标槽位队列末尾并重新布局。重新吸附不会改变 `ZLayer`。

### 8.6 获取当前位置

```lua
local position = _GDC.SubWindowManager:GetSubWindowPosition(handle)
if position then
    print(position.X, position.Y)
end
```

---

## 9. 常见业务场景

### 9.1 普通单例工具窗口

```lua
local SubWindowConfig = require("Core.UI.SubWindowConfig")

_GDC.SubWindowManager:OpenSubWindow(
    "UI_ToolSubWin",
    SubWindowConfig.SlotId.Center,
    nil,
    {
        Title = "工具",
        ZLayer = SubWindowConfig.ZLayer.Normal,
        AllowMultiple = false,
    }
)
```

### 9.2 多个对象详情窗口

```lua
_GDC.SubWindowManager:OpenSubWindow(
    "UI_RoleDetailSubWin",
    "RightTop",
    roleData,
    {
        UniqueKey = roleData.RoleId,
        Title = roleData.Name,
        ZLayer = 0,
    }
)
```

### 9.3 始终压在普通 SubWin 上方的窗口

```lua
local SubWindowConfig = require("Core.UI.SubWindowConfig")

_GDC.SubWindowManager:OpenSubWindow(
    "UI_ImportantSubWin",
    SubWindowConfig.SlotId.Center,
    nil,
    {
        ZLayer = SubWindowConfig.ZLayer.Important,
        AllowMultiple = false,
    }
)
```

这里的“始终在上方”只针对 SubWin 系统内部，不会跨越 Modal、Tips 等全局 UI 层。

### 9.4 不允许拖拽和手动关闭的状态窗口

```lua
_GDC.SubWindowManager:OpenSubWindow(
    "UI_StatusSubWin",
    "Center",
    statusData,
    {
        Draggable = false,
        Closable = false,
        AllowMultiple = false,
    }
)
```

业务流程结束时仍可通过保存的 `handle` 主动关闭。

---

## 10. GM 快速验证

打开窗口：

```text
open_subwin <windowName> <slotId> <zLayer> <title>
```

示例：

```text
open_subwin UI_ExampleSubWin Center 0 示例窗口
open_subwin UI_ExampleSubWin LeftTop 100 高层窗口
```

参数默认值：

- `slotId`：`TopMid`
- `zLayer`：`0`
- `title`：窗口名

关闭当前全部 SubWin：

```text
close_subwin
```

该命令会关闭所有 SubWin，包括不是通过 GM 打开的业务窗口，调试时请注意。GM 命令按空白拆分参数，标题不支持包含空格。

---

## 11. 常见问题与易踩坑

### 11.1 打开失败，返回 `nil`

依次检查：

1. `_GDC.SubWindowManager` 是否已经初始化；
2. `windowName` 是否为空；
3. `slotId` 是否为已注册槽位；
4. `WindowClassPath` 是否存在该窗口；
5. `ClassPath` 是否正确且资产可加载；
6. `UI_SubWindowLayer` 是否存在 `SubWindowCanvas`；
7. 默认 Host 是否存在可装载内容的 `ContentPanel`。

### 11.2 窗口没有出现在预期位置

- 业务接口必须显式传槽位；
- 检查窗口实际尺寸是否有效；
- `TopMid` 和 `Center` 坐标相同，两个槽位的首个窗口可能完全重叠；
- 窗口可能因屏幕边界限制而偏离理论位置；
- 拖拽达到阈值后，窗口已经脱离槽位。

### 11.3 点击低层窗口后为什么仍被高层窗口盖住

这是预期行为。低层窗口可以获得逻辑焦点，但聚焦只允许它在相同 `ZLayer` 内置顶，不能突破更高图层。

### 11.4 重复打开后数据没有刷新

如果 `UniqueKey` 命中，或设置了 `AllowMultiple = false`，管理器只聚焦已有窗口，不会再次调用 `OnOpen(data)`。通过返回的 `content` 调用业务刷新方法：

```lua
local content = _GDC.SubWindowManager:OpenSubWindow(...)
if content and content.RefreshData then
    content:RefreshData(newData)
end
```

### 11.5 重复打开时新传的槽位或 ZLayer 没生效

复用实例保持创建时的槽位和 `ZLayer`。需要改变时，先关闭旧实例，再按新参数创建。

### 11.6 设置 `Closable = false` 后无法通过代码关闭

`Closable` 只控制默认关闭按钮的显示，不影响 `CloseSelfView()` 和 `CloseSubWindow()`。

### 11.7 业务 Content 的 `WindowLayer` 为什么变成 `9`

这是管理器注入的 SubWin 系统层标识。业务传入的内部图层保存在 `handle.ZLayer`，两者不是同一个概念。

### 11.8 关闭后还能继续使用 handle 吗

不能用于操作窗口。关闭后：

```lua
handle.IsClosed == true
handle.Content == nil
handle.Host == nil
handle.CanvasSlot == nil
```

业务侧应清理自己保存的句柄引用。

---

## 12. 业务接入检查清单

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

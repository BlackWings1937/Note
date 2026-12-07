# 10.2 SubWin 的关闭与生命周期

> `CloseSelfView()` 能否作为业务统一关闭入口，取决于窗口句柄是否被正确注入；关闭的真正难点不是“从界面移除”，而是管理器索引、槽位队列、焦点顺序与 UObject 生命周期的同步清理。

## 10.2.1 背景：关闭一个子窗体不只是 `RemoveFromParent`

SubWin 的窗口由三部分共同持有：`SubWindowManager` 通过 `HandlesById`、`HandleByHost`、`HandleByContent` 等索引持有句柄；每个槽位维护自己的级联队列 `slot.Handles`；Host 和 Content 互为引用，Content 还持有管理器注入的 `SubWindowHandle`。

如果业务直接调用 `self:RemoveFromParent()`，界面上的确会消失，但管理器仍然持有句柄，槽位队列不会补位，焦点状态和 ZOrder 也不会更新。之后再次打开同名窗口时，可能命中一个已经不在界面树上的“幽灵实例”。因此，SubWin 的关闭必须走管理器提供的统一入口。本节回答三个问题：`CloseSelfView()` 为什么能识别 SubWin 身份、关闭流程清理了什么、对象何时真正释放。

## 10.2.2 核心原理：`CloseSelfView()` 的识别前提

### 前提：窗口确实通过 `OpenSubWindow` 打开

`SubWindowManager` 在业务 Widget 创建后会注入句柄和窗口身份：

```lua
content._SubWindowHandle = handle
content.SubWindowHandle = handle
content.WindowName = windowName
content.WindowLayer = UILayer.LAYER_SUBWINDOW
```

`BaseViewClass:CloseSelfView()` 会优先识别 SubWin 句柄，不会错误地走普通 `UIManager`：

```lua
function BaseViewClass:CloseSelfView()
    _GDC.Logger.Log("BaseViewClass:CloseSelfView====>", self:GetName())
    local SubWindowHandle = self._SubWindowHandle or self.SubWindowHandle
    if SubWindowHandle and _GDC.SubWindowManager then
        _GDC.SubWindowManager:CloseSubWindow(SubWindowHandle)
        return
    end
    if self.WindowName then
        _GDC.UIManager:CloseWindow(self.WindowName)
    else
        _GDC.UIManager:CloseWindowInstance(self)
    end
end
```

路由逻辑可以概括为：

```mermaid
flowchart TD
    A["业务调用 self:CloseSelfView()"] --> B{"存在 _SubWindowHandle<br/>或 SubWindowHandle?"}
    B -- 是 --> C["SubWindowManager:CloseSubWindow(handle)"]
    B -- 否 --> D{"存在 WindowName?"}
    D -- 是 --> E["UIManager:CloseWindow(WindowName)"]
    D -- 否 --> F["UIManager:CloseWindowInstance(self)"]
```

因此对标准 SubWin 业务窗口，可以统一约定：

```lua
self:CloseSelfView()
```

业务侧不需要判断当前窗口是否由 Host 承载，也不需要获取或保存 Host。

### 关闭接口的调用形式

| 调用 | 用途 |
|---|---|
| `CloseSubWindow(handle)` | 通过句柄关闭，返回 `true` 表示成功，`false` 表示句柄无效、已关闭或正在关闭 |
| `CloseSubWindow(content)` | 通过业务 Content 关闭 |
| `CloseSubWindowsByName(windowName)` | 关闭全部同名实例，返回实际关闭数量 |
| `CloseAllSubWindows(true)` | 关闭全部 SubWin，用于系统清理、调试或场景流程 |

默认 Host 的关闭按钮内部也是调用 `CloseSubWindow(handle)`。

## 10.2.3 关闭流程清理了哪些内容

`CloseSubWindow` 当前执行的关闭流程比较完整：

1. 从槽位队列中移除窗口。
2. 从 `HandlesById`、`HandleByHost`、`HandleByContent` 等索引中移除。
3. 调用业务窗口的 `OnClose()`。
4. 调用业务窗口的 `DeactivateWidget()`。
5. 清空业务窗口上的 SubWin 句柄。
6. 调用 Host 的 `ReleaseSubWindow()`。
7. 将整个 Host 从父节点移除。
8. 清空 Handle 对 Host、Content、CanvasSlot 的引用。
9. 重新排列剩余窗口并更新焦点。

关键代码：

```lua
local content = handle.Content
local host = handle.Host

if IsValidWidget(content) and content.OnClose then
    local ok, err = xpcall(content.OnClose, _G.ErrorHandler, content)
    if not ok then
        LogError("CloseSubWindow content OnClose failed:", handle.WindowName, tostring(err))
    end
end

if IsValidWidget(content) and content.DeactivateWidget then
    pcall(content.DeactivateWidget, content)
end

if IsValidWidget(content) then
    content._SubWindowHandle = nil
    content.SubWindowHandle = nil
end

if IsValidWidget(host) then
    host._SubWindowManagerRemoving = true
    if host.ReleaseSubWindow then
        host:ReleaseSubWindow()
    end
    if removeWidget ~= false then
        host:RemoveFromParent()
    end
end

handle.Content = nil
handle.Host = nil
handle.CanvasSlot = nil
handle.IsClosing = false
handle.IsClosed = true
```

实现细节：`OnClose()` 使用 `xpcall` 包裹，业务清理抛错不会中断后续 Host 释放；`DeactivateWidget()` 使用 `pcall` 容错；先清业务句柄再释放 Host，避免业务在 `OnClose` 中反向操作窗口；`handle.IsClosed = true` 之后旧句柄不能再用于窗口操作；`removeWidget ~= false` 说明管理器支持“只析构内容、不移除 Host”的内部场景，业务侧不应依赖。

### 界面树与显示结果

关闭后，业务窗口和 Host 一并消失，SubWindowManager 不再持有二者，槽位正常补位，不会只删除业务内容而留下空 Host。但共享的 `UI_SubWindowLayer` 默认不会关闭，因为配置中 `AutoCloseLayerWhenEmpty = false`。这个空 Layer 是系统共享容器，**不等于残留了业务 Host**，它会在场景切换或系统清理时统一处理。

### 关闭后的句柄状态

业务侧应把旧句柄视为失效：

```lua
handle.IsClosed == true
handle.Content == nil
handle.Host == nil
handle.CanvasSlot == nil
```

如果业务保存了 `content` 引用，也应在 `OnClose()` 或外部流程中清理。

## 10.2.4 对象释放时机：关闭不等于立即释放

`CloseSelfView()` 做的是：

- 执行业务清理；
- 从 UI 树移除；
- 解除 SubWindowManager 持有的引用；
- 让 Host 和 Content 进入“可被 GC 回收”的状态。

它**不会**立即销毁所有 UObject。UE 的 `UUserWidget`、WidgetTree 和内部控件最终由 UE GC 回收。只有在不存在其他强引用的情况下，窗口对象才能在后续 GC 中真正释放。

常见阻止释放的引用包括：

| 引用来源 | 典型问题 |
|---|---|
| Model / EventManager | `OnOpen` 中注册监听，`OnClose` 未注销 |
| TimerManager | 定时器仍持有 `self` 或回调闭包 |
| 全局表 / 管理器 / 缓存 | 保存了 Content、Host 或槽位控件 |
| 外部业务对象 | 长期保存 `content` 或 `handle` |
| 动态委托 | 只绑定未解绑 |
| 父容器 | 仍保存业务 Widget（内部 Popup 场景常见） |
| 异步回调 | 闭包捕获 `self`，回调未取消 |

此外，Widget 使用的蓝图 Class、贴图、材质等资源也可能继续留在 UE 资源缓存中，不会随着窗口关闭立即卸载，这是正常行为。

排查残留时，应区分三类问题：

1. **界面残留**：Host 或 Content 仍在父节点上。通常是绕过了管理器，或内部 Popup 的宿主容器没有同步删除。
2. **管理状态残留**：句柄索引、槽位队列或焦点顺序仍持有窗口。表现为重复打开命中旧实例、槽位不补位。
3. **内存未释放**：界面已消失但对象仍被强引用。需要用引用链定位，而不是继续调用关闭接口。

```mermaid
flowchart LR
    A["CloseSelfView"] --> B["执行 OnClose / Deactivate"]
    B --> C["Host 移除并清引用"]
    C --> D["对象变为可回收"]
    D --> E{"还有其他强引用?"}
    E -- 否 --> F["后续 GC 回收"]
    E -- 是 --> G["继续存活，等待引用解除"]
```

## 10.2.5 `UI_Furnace_Main` 的双模式问题

`UI_Furnace_Main:OnClose()` 当前做得比较完整：

- 注销 `PickupManager` 拖拽目标；
- 删除运行时创建的 HoverTips；
- 注销 Furnace、Accessory、Hero、EnergyPool、Score、Building 等 Model 监听；
- 最后调用父类 `OnClose()` 清理控件委托和数据。

```lua
function UI_Furnace_Main:OnClose()
    -- 注销普通 Widget 拖拽释放目标，避免界面关闭后 PickupManager 还持有槽位引用
    self:_UnregisterPickupDropTargets()

    -- 清理运行时挂到 MainView 父级画布上的所有悬停 Tips
    self:_HideAllHoverTips()
    self:_DestroyAllHoverTips()

    -- ...注销各个 Model 监听...

    -- 调用父类 OnClose，清理父类内容（委托、数据等）
    UI_Furnace_Main.Super.OnClose(self)
end
```

因此，如果它是通过 `OpenSubWindow` 直接作为 Content 加入 Host，那么调用：

```lua
self:CloseSelfView()
```

可以正确执行它的 `OnClose()`，然后移除 Host。

### 双模式问题

`UI_Furnace_Main` 现在的关闭按钮没有调用 `CloseSelfView()`，而是只处理 `_PopupOwner`：

```lua
function UI_Furnace_Main:OnCloseClick()
    if self._PopupOwner then
        self:PlayAnim(-1)

        local timer = _GDC.TimerManager:AddTimer(0.63, self, function(self)
            self._PopupOwner:ClosePopup(self)
        end)
    end
end
```

这意味着：

- 作为 `UI_Furnace_MainView` 的内部 Popup 时，可以关闭；
- 直接作为 SubWin 打开时，`_PopupOwner` 为空，关闭按钮不会执行任何操作。

### 内部 Popup 的持有方式

`UI_Furnace_Main` 当前通常通过 `UI_Furnace_MainView:AddWidget()` 添加，并由 `_PopupOwner._PopupSlots` 持有：

```lua
local widget = self:AddWidget(windowName, self.CanvasPanel_31, Data)
if not widget then
    return nil
end

self._PopupSlots[slotIndex] = { type = popupType, widget = widget }

-- 注入宿主引用，让子弹窗的关闭按钮能调用宿主关闭方法
widget._PopupOwner = self
```

这种内部 Popup 如果直接调用现有 `CloseSelfView()`，它没有 SubWin 句柄，可能会走 `UIManager:CloseWindowInstance(self)`。虽然 Widget 可能从父节点移除，但 `_PopupSlots` 不会同步删除，父窗口仍可能持有该 Widget。

### 各创建方式下的关闭可靠性

| 窗口创建方式 | 现有 `CloseSelfView()` | 说明 |
|---|---|---|
| `SubWindowManager:OpenSubWindow` | 可以 | 正确关闭 Content 和 Host |
| `UIManager:OpenWindow` | 可以 | 正确关闭普通顶层窗口 |
| `BaseViewClass:AddWidget` 添加的内部 Popup | 不完全可靠 | 需要宿主同步管理 `_PopupSlots` |
| `UI_Furnace_MainView:AddPopup` | 当前应走 `_PopupOwner:ClosePopup(self)` | 宿主负责动画、槽位和实例清理 |

## 10.2.6 通用关闭接口方案

### 目标

让 `CloseSelfView()` 成为真正无感的统一入口，按以下优先级路由：

1. SubWin → `SubWindowManager:CloseSubWindow`
2. 内部 Popup → `_PopupOwner:ClosePopup`
3. 普通顶层窗口 → `UIManager`
4. 都不匹配时输出警告

### 建议实现

```lua
function BaseViewClass:CloseSelfView()
    _GDC.Logger.Log("BaseViewClass:CloseSelfView====>", self:GetName())

    local subWindowManager = _GDC.SubWindowManager
    if subWindowManager then
        local handle = subWindowManager:GetSubWindowHandle(self)
            or self._SubWindowHandle
            or self.SubWindowHandle

        if handle then
            return subWindowManager:CloseSubWindow(handle)
        end
    end

    local popupOwner = self._PopupOwner
    if popupOwner and popupOwner.ClosePopup then
        popupOwner:ClosePopup(self)
        return true
    end

    if self.WindowName then
        _GDC.UIManager:CloseWindow(self.WindowName)
        return true
    end

    _GDC.UIManager:CloseWindowInstance(self)
    return true
end
```

设计上有两点值得说明：

- 先通过 `GetSubWindowHandle(self)` 查询管理器索引，再回退到实例字段。这样即使业务侧清掉了字段，只要管理器仍持有内容索引，也能正确识别。
- `_PopupOwner` 路由放在普通窗口之前，因为内部 Popup 通常没有 `WindowName`，但可能被错误地当成普通实例关闭。

### 业务退出动画的写法

如果窗口有退出动画，应把动画与清理分开：

```lua
function UI_Furnace_Main:OnCloseClick()
    self:PlayAnim(-1)

    _GDC.TimerManager:AddTimer(0.63, self, function(self)
        self:CloseSelfView()
    end)
end
```

定时器回调仍应遵守宿主生命周期约定；窗口在动画期间被外部关闭时，回调需要对无效实例做保护。文档未明确该场景的具体保护实现。

### 业务仍需遵守的约束

无论关闭入口如何统一，业务侧都必须：

- 在 `OnClose()` 中注销事件、Timer、外部缓存和异步回调；
- 最后调用 `XXX.Super.OnClose(self)`；
- 不要直接调用 `RemoveFromParent()` 代替正式关闭；
- 不要保存已关闭窗口的 `content` / `handle` 长期引用。

## 10.2.7 最终判断

只面向 SubWin 业务时，现有 `CloseSelfView()` 可以直接使用；要成为所有业务窗口真正无感知的统一接口，还需要补上 `_PopupOwner` 路由，并确保宿主同步清理 `_PopupSlots`。关闭后 Host 和 Content 会从界面及管理器中清理，槽位会补位，但内存由 UE GC 后续释放，不能承诺立即释放所有对象。共享 Layer 因 `AutoCloseLayerWhenEmpty = false` 而保留，是正常行为。

## 10.2.8 踩坑排查

| 现象 | 排查方向 |
|---|---|
| 关闭后窗口还在 | 检查是否绕过管理器调用了 `RemoveFromParent()` 或 `UIManager:CloseWindow()` |
| 关闭后重复打开没有新建实例 | `AllowMultiple = false` / 相同 `UniqueKey` 会复用；检查旧实例是否仍 `IsClosed = false` |
| 关闭后槽位没有补位 | 窗口未从 `slot.Handles` 移除；检查是否走 `CloseSubWindow`，以及指令流是否在中途中断 |
| 关闭后对象没有被 GC | 按 10.2.4 的引用来源排查 Model 监听、Timer、拖放目标和全局缓存 |
| 内部 Popup 关闭后父窗口仍持有 | 检查 `_PopupSlots` 是否同步删除，以及 `_PopupOwner:ClosePopup(self)` 是否调用 |
| 退出动画期间被重复关闭 | `CloseSubWindow` 对正在关闭的窗口返回 `false`，业务应容忍该返回值，不要重试 |

## 10.2.9 检查清单

- [ ] 所有 SubWin 业务关闭入口统一使用 `self:CloseSelfView()`；
- [ ] 没有 `RemoveFromParent()` / `UIManager:CloseWindow()` 关闭 SubWin 的代码；
- [ ] `OnClose()` 中注销了事件、Timer、Model 监听和拖放目标；
- [ ] `OnClose()` 最后调用父类实现；
- [ ] 内部 Popup 走 `_PopupOwner:ClosePopup(self)`，并同步 `_PopupSlots`；
- [ ] 外部保存的 `handle` / `content` 在关闭后清理；
- [ ] 关闭后 `handle.IsClosed == true`，且不再访问 `Content` / `Host` / `CanvasSlot`；
- [ ] 理解“关闭只代表可回收”，内存验证使用引用链排查；
- [ ] 场景切换时所有 SubWin 被清理，共享 Layer 可保留；
- [ ] 重复关闭、动画期间关闭、关闭失败返回值均有容错。

## 相关章节

- [10.1 SubWin 架构与接入](01-SubWin架构与接入.md)：句柄注入、`OpenSubWindow` 参数与复用规则。
- [10.3 桌面子窗体蓝图搭建](03-桌面子窗体蓝图搭建.md)：Host 的关闭按钮、`ReleaseSubWindow` 契约与蓝图验收。
- 第 02 章 资源管理与 Lua 框架：`BaseViewClass`、EventManager、TimerManager 与 UnLua 生命周期。
- 第 13 章 项目业务与架构实战：交易行弹窗从 SubWin 改为静态子控件后的关闭方式变化。

## 来源

- `Projs/GoldenCity/doc/SubWin业务窗口的关闭.md`
  - “结论：作为 SubWin 打开时，`CloseSelfView()` 可以作为业务统一关闭入口”
  - “调用后会清理哪些内容”
  - “‘所有对象都会立刻释放内存吗？’”
  - “`UI_Furnace_Main` 的清理情况”“双模式问题”
  - “`CloseSelfView` 目前还不是完全通用的关闭接口”
  - “推荐方案：把 `CloseSelfView` 升级为真正无感入口”
  - “最终判断”
- `Projs/GoldenCity/doc/SubWin业务接入与使用指南.md`
  - 第 3.3 节“可选生命周期”
  - 第 7 节“窗口关闭方法”
  - 第 11.8 节“关闭后还能继续使用 handle 吗”
- `Projs/GoldenCity/doc/交易行UI蓝图创建指南.md`
  - 第 2.3、2.5 节：静态子控件弹窗与槽位菜单的关闭方式

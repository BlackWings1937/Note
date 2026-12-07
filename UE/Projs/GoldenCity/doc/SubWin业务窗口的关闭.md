## 结论

### 作为 SubWin 打开时，`CloseSelfView()` 可以作为业务统一关闭入口

前提是业务窗口确实通过：

```lua
_GDC.SubWindowManager:OpenSubWindow(...)
```

打开。`SubWindowManager` 会在业务 Widget 创建后注入句柄：

```571:574:f:/UEProj/GDCEditor/GoldenCityEditor/GoldenCity/Content/Script/Managers/SubWindowManager.lua
content._SubWindowHandle = handle
content.SubWindowHandle = handle
content.WindowName = windowName
content.WindowLayer = UILayer.LAYER_SUBWINDOW
```

业务调用 `self:CloseSelfView()` 时，会优先识别 SubWin 句柄，不会错误地走普通 `UIManager`：

```180:191:f:/UEProj/GDCEditor/GoldenCityEditor/GoldenCity/Content/Script/Core/UI/BaseViewClass.lua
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

所以对标准 SubWin 业务窗口，可以统一告诉业务同学：

```lua
self:CloseSelfView()
```

---

## 调用后会清理哪些内容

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

```677:708:f:/UEProj/GDCEditor/GoldenCityEditor/GoldenCity/Content/Script/Managers/SubWindowManager.lua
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

因此从**界面树和显示结果**上看：

- 业务窗口消失；
- Host 一并消失；
- SubWindowManager 不再持有业务窗口和 Host；
- 槽位正常补位；
- 不会只删除业务内容而留下空 Host。

但共享的 `UI_SubWindowLayer` 默认不会关闭，因为：

```17:17:f:/UEProj/GDCEditor/GoldenCityEditor/GoldenCity/Content/Script/Core/UI/SubWindowConfig.lua
AutoCloseLayerWhenEmpty = false,
```

这个空 Layer 是系统共享容器，不等于残留了业务 Host。

---

## “所有对象都会立刻释放内存吗？”

**不能这么保证。**

`CloseSelfView()` 做的是：

- 执行业务清理；
- 从 UI 树移除；
- 解除 SubWindowManager 持有的引用；
- 让 Host 和 Content 进入“可被 GC 回收”的状态。

它不会立即销毁所有 UObject。UE 的 `UUserWidget`、WidgetTree 和内部控件最终由 UE GC 回收。

只有在不存在其他强引用的情况下，窗口对象才能在后续 GC 中真正释放。常见阻止释放的引用包括：

- Model/EventManager 中未注销的监听；
- TimerManager 中未清理的定时器；
- 全局表、管理器或缓存中保存的 Widget；
- 外部对象保存了 `content` 或 `host`；
- 动态委托没有解绑；
- 父容器仍保存业务 Widget；
- 异步回调闭包捕获了 `self`。

另外，Widget 使用的蓝图 Class、贴图、材质等资源也可能继续留在 UE 资源缓存里，不会随着窗口关闭立即卸载，这是正常行为。

---

## `UI_Furnace_Main` 的清理情况

`UI_Furnace_Main:OnClose()` 当前做得比较完整：

- 注销 `PickupManager` 拖拽目标；
- 删除运行时创建的 HoverTips；
- 注销 Furnace、Accessory、Hero、EnergyPool、Score、Building 等 Model 监听；
- 最后调用父类 `OnClose()` 清理控件委托和数据。

```1491:1540:f:/UEProj/GDCEditor/GoldenCityEditor/GoldenCity/Content/Script/System/UI/Game/Furnace/Lightweight/UI_Furnace_Main.lua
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

### 但它当前还有一个双模式问题

`UI_Furnace_Main` 现在的关闭按钮没有调用 `CloseSelfView()`，而是只处理 `_PopupOwner`：

```163:175:f:/UEProj/GDCEditor/GoldenCityEditor/GoldenCity/Content/Script/System/UI/Game/Furnace/Lightweight/UI_Furnace_Main.lua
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

---

## `CloseSelfView` 目前还不是完全通用的关闭接口

`UI_Furnace_Main` 当前通常通过 `UI_Furnace_MainView:AddWidget()` 添加，并由 `_PopupOwner._PopupSlots` 持有：

```187:196:f:/UEProj/GDCEditor/GoldenCityEditor/GoldenCity/Content/Script/System/UI/Game/Furnace/Lightweight/UI_Furnace_MainView.lua
local widget = self:AddWidget(windowName, self.CanvasPanel_31, Data)
if not widget then
    return nil
end

self._PopupSlots[slotIndex] = { type = popupType, widget = widget }

-- 注入宿主引用，让子弹窗的关闭按钮能调用宿主关闭方法
widget._PopupOwner = self
```

这种内部 Popup 如果直接调用现有 `CloseSelfView()`，它没有 SubWin 句柄，可能会走 `UIManager:CloseWindowInstance(self)`。虽然 Widget 可能从父节点移除，但 `_PopupSlots` 不会同步删除，父窗口仍可能持有该 Widget。

所以准确结论是：

| 窗口创建方式 | 现有 `CloseSelfView()` |
|---|---|
| `SubWindowManager:OpenSubWindow` | 可以，正确关闭 Content 和 Host |
| `UIManager:OpenWindow` | 可以，正确关闭普通顶层窗口 |
| `BaseViewClass:AddWidget` 添加的内部 Popup | 目前不完全可靠，需要宿主管理 |
| `UI_Furnace_MainView:AddPopup` | 当前应走 `_PopupOwner:ClosePopup(self)` |

---

## 推荐方案：把 `CloseSelfView` 升级为真正无感入口

建议让 `CloseSelfView()` 按以下优先级路由：

1. SubWin → `SubWindowManager:CloseSubWindow`
2. 内部 Popup → `_PopupOwner:ClosePopup`
3. 普通顶层窗口 → `UIManager`
4. 都不匹配时输出警告

建议实现为：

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

之后所有业务窗口，包括 `UI_Furnace_Main`，都只需要：

```lua
self:CloseSelfView()
```

如果有退出动画：

```lua
function UI_Furnace_Main:OnCloseClick()
    self:PlayAnim(-1)

    _GDC.TimerManager:AddTimer(0.63, self, function(self)
        self:CloseSelfView()
    end)
end
```

同时业务仍需遵守：

- 在 `OnClose()` 中注销事件、Timer、外部缓存和异步回调；
- 最后调用 `XXX.Super.OnClose(self)`；
- 不要直接调用 `RemoveFromParent()` 代替正式关闭。

### 最终判断

- **只面向 SubWin 业务：现有 `CloseSelfView()` 可以用。**
- **要成为所有业务窗口真正无感知的统一接口：还需要补上 `_PopupOwner` 路由。**
- **关闭后 Host 和 Content 会从界面及管理器中清理，但内存由 UE GC 后续释放，不能承诺立即释放所有对象。**

如果要落地这个通用关闭方案，需要切换到 Craft 模式，我可以同时完善 `BaseViewClass`、`UI_Furnace_Main`、Host 内容解绑和 Wiki 约定。
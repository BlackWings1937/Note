# 2.2 GoldenCity的Lua开发框架

> 在 UnLua 提供的“蓝图调用 Lua”能力之上，GoldenCity 用 `_GDC` 全局命名空间搭了一套应用层框架：UI、Manager、Model、Utils、Timer、Event 各司其职，由统一启动流程装配。

## 背景

UnLua 解决的是“UE 对象与 Lua 脚本如何绑定”，并不规定业务代码如何分层。项目在 `Content/Script` 下建立了一套约定：

- 所有核心模块挂到 `_GDC`，业务代码通过 `_GDC.XXX` 访问；
- Manager 管系统级逻辑，Model 管业务数据，Utils 提供无状态函数；
- UI 继承统一基类，生命周期与委托清理由基类兜底；
- 定时器与事件都由管理器统一驱动，避免散落在各处。

这套框架的目标是让新增业务只需要“加文件 + 注册 + 写生命周期”，不需要改动启动代码。

## 核心原理

### 2.2.1 目录分层

```text
Content/Script/
├── Boot/            # 启动流程（BaseApp/ClientApp）
├── Config/          # WindowName、WindowClassPath（Editor 工具生成）
├── Core/            # Class / Event / Log / ModuleConfig / Timer / UI
├── Managers/        # ManagerManager、ModelManager、SceneManager 等
├── Models/          # 业务数据模型
├── System/UI/       # 界面 Lua（Editor 工具生成）
├── Utils/           # 工具类
└── pb/              # Protobuf 与配置资源
```

核心入口都挂在 `_GDC` 下：`_GDC.Class` 是类系统，`_GDC.BaseManager` / `_GDC.BaseModel` 是基类，`_GDC.UIManager`、`_GDC.EventManager`、`_GDC.TimerManager` 是三大运行时管理器，`_GDC.Logger` 负责日志。

### 2.2.2 启动流程

```mermaid
graph TD
    A["LuaBoot.lua"] --> B["ClientApp:Ctor"]
    B --> C1["加载 Declaration<br/>BaseClass / BaseModel"]
    B --> C2["加载 CommonEnum<br/>EventEnum"]
    B --> C3["加载 Utils<br/>GlobalUtils / WorldUtils"]
    B --> C4["加载 Manager<br/>ManagerManager / EventManager / TimerManager / UIManager"]
    B --> C5["加载 Model<br/>ModelManager"]
    C4 --> D["ClientApp:StartUp"]
    D --> E["ManagerManager:Init<br/>各 Manager:OnInit"]
    E --> F["ModelManager:Init<br/>各 Model:OnInit"]
    F --> G["PostInitialize"]
    G --> H["每帧 Update<br/>Manager:Tick / Model:Tick"]
```

启动顺序决定了依赖方向：先有类系统与枚举，再有工具、管理器、数据模型；`OnInit` 阶段可以安全访问其他已注册 Manager，`OnPostInitialize` 用于依赖全部就绪后的补初始化。

### 2.2.3 六大部分的职责

| 部分 | 职责 | 实例化方式 | 注册位置 |
|---|---|---|---|
| UI | 窗口与子界面的显示、事件、生命周期 | `UIManager:OpenWindow` | 蓝图扫描自动生成配置 |
| Manager | 系统级逻辑 | `return XXX.New()` 单例 | `BaseManagerConfig` |
| Model | 业务数据、事件派发、网络消息绑定 | ModelManager 惰性创建 | `BaseModelConfig` |
| Utils | 无状态纯函数 | 纯 table，首次访问 `require` | `BaseUtilConfig` |
| Timer | 定时/定帧/时间戳 | TimerManager 创建 Timer 对象 | 无需注册 |
| Event | 模块间解耦通信 | EventManager 统一注册派发 | `EventEnum` 集中定义事件名 |

## 用法与实现

### 2.2.4 UI：从蓝图到 Lua

项目提供两个编辑器右键工具：

1. **扫描 UserWidget（文件夹右键）**：扫描 `/Game/UI` 下所有 UserWidget，生成 `Config/WindowName.lua` 与 `Config/WindowClassPath.lua`。新增、删除、移动蓝图后都要重新扫描。
2. **生成 Lua 文件（资产右键）**：在 `Content/Script/System/` 下按蓝图目录生成 `.lua`，为蓝图绑定 `UnLuaInterface` 并设置 `GetModuleName`，同时列出所有 `bIsVariable = true` 的控件。

界面 Lua 的标准骨架：

```lua
local FirstWindow = UnLua.Class("Core.UI.BaseViewClass")

function FirstWindow:OnOpen(Data)
    FirstWindow.Super.OnOpen(self)   -- 必须先调父类
    self.Data = Data
    self:InitUIEvent()
    self:InitUI()
    self:InitData()
    self:InitEvent()
end

function FirstWindow:InitUIEvent()
    self:AddClickEvent(self.CUI_Button, function()
        _GDC.Logger.Log("FirstWindow", "按钮被点击了")
    end)
end

function FirstWindow:InitUI()
    self.TextBlock:SetText("Hello World")
end

function FirstWindow:InitData() end
function FirstWindow:InitEvent() end

function FirstWindow:OnClose()
    -- 子类清理：停定时器、取消事件监听等
    FirstWindow.Super.OnClose(self)  -- 最后必须调父类
end

return FirstWindow
```

关键规则：界面继承 `BaseViewClass`；`OnOpen` 第一行调 `Super.OnOpen`（父类初始化委托管理），`OnClose` 最后调 `Super.OnClose`（父类统一清理 Widget 委托与数据）；控件通过 `self.XXX` 访问，前提是蓝图勾了 `bIsVariable = true`。

打开与关闭：`_GDC.UIManager:OpenWindow(WindowName.FirstWindow, data)`、`_GDC.UIManager:CloseWindow(WindowName.FirstWindow)`，界面内部用 `self:CloseSelfView()`。

子界面（Element）用 `self:AddWidget(_GDC.WindowName.XXX, container)` 添加到父界面容器，用 `self:RemoveWidget(child)` 移除。它与 Window 的写法相同，都继承 `BaseViewClass`；区别是 Window 由 `UIManager:OpenWindow` 打开并有独立层级，Element 只存在于父界面的某个容器中。

界面层级共 8 层，蓝图中通过 `WindowLayer` 变量（`E_Window_Layer`）指定，扫描工具读取：

| 枚举 | 值 | 说明 | 管理方式 |
|---|---|---|---|
| `LAYER_SCENE` | 0 | 场景层 | CommonUI Stack |
| `LAYER_FIRSTWINDOW` | 1 | 一级窗口 | CommonUI Stack |
| `LAYER_SECONDWINDOW` | 2 | 二级窗口 | CommonUI Stack |
| `LAYER_THIRDWINDOW` | 3 | 三级窗口 | CommonUI Stack |
| `LAYER_MODAL` | 4 | 模态弹窗 | CommonUI Stack |
| `LAYER_TIPS` | 5 | 提示层 | 普通容器 |
| `LAYER_LOADING` | 6 | 加载层 | 普通容器 |
| `LAYER_DEBUG` | 7 | 调试层 | 普通容器 |

常用 UI API：

```lua
self:AddClickEvent(self.ButtonWidget, function() end)
self:AddLongClickEvent(self.ButtonWidget, onPress, onRelease)
self:AddWidgetDelegate(widgetObj, "OnValueChanged", function(_, value) end)
self:RemoveWidgetDelegate(widgetObj, "OnValueChanged")
```

### 2.2.5 Manager：系统级单例

```lua
local AudioManager = _GDC.Class("AudioManager", _GDC.BaseManager)

function AudioManager:OnInit()
    self.__scope = _GDC.EnumScope.OnlyClient
    self.m_volume = 1.0
end

function AudioManager:OnUpdate(deltaTime) end
function AudioManager:OnClear() end
function AudioManager:OnPostInitialize() end

return AudioManager.New()  -- 必须导出单例
```

注册到 `Core/ModuleConfig/BaseManagerConfig.lua`：

```lua
function BaseManagerConfig.ClientAndServer()
    _GDC.ManagerManager = require("Managers.ManagerManager")
    _GDC.EventManager = require("Core.Event.EventManager")
    _GDC.TimerManager = require("Core.Timer.TimerManager")
    _GDC.UIManager = require("Core.UI.UIManager")
    _GDC.AudioManager = require("Managers.AudioManager")
end
```

要点：

| 要点 | 说明 |
|---|---|
| 继承 `BaseManager` | `_GDC.Class("Name", _GDC.BaseManager)` |
| 导出 `.New()` | 单例实例，不是类表 |
| `__scope` | `OnlyClient` / `OnlyServer` / `BothClientServer` |
| `OnInit` | `ManagerManager:Init()` 时自动调用 |
| `OnUpdate(deltaTime)` | 定义后自动参与每帧 Tick |
| `SetTickInterval(n)` | 每 n 帧执行一次 |
| `OnClear` | 清理资源 |

使用：在任意位置通过 `_GDC.AudioManager` 调用其业务方法。

### 2.2.6 Model：业务数据与事件

```lua
local BagModel = _GDC.Class("BagModel", _GDC.BaseModel)

function BagModel:OnInit()
    self.__scope = _GDC.EnumScope.OnlyClient
    self.m_items = {}
    self.m_capacity = 100
end

function BagModel:AddItem(itemId, count)
    self.m_items[itemId] = (self.m_items[itemId] or 0) + count
    self:DispatchEvent("BagModel_ItemChanged", itemId, self.m_items[itemId])
end

return BagModel  -- 不要 .New()
```

注册到 `BaseModelConfig.lua`：

```lua
function BaseModelConfig.ClientAndServer()
    _GDC.ModelManager = require("Managers.ModelManager")
    _GDC.ModelManager:PreAdd("BagModel", "Models.BagModel")   -- 惰性加载
    -- _GDC.ModelManager:PreLoad("BagModel", "Models.BagModel") -- 启动即创建
end
```

| 要点 | 说明 |
|---|---|
| 导出类表 | `return BagModel`，实例由 ModelManager 管 |
| `PreAdd` | 首次访问 `_GDC.Models.BagModel` 时创建 |
| `PreLoad` | 启动时创建 |
| `DispatchEvent` | 数据变化通知监听者 |
| `AddListener` / `RemoveListener` | UI 等模块监听数据变化 |
| `BindNotify` / `UnbindNotify` | 绑定/解绑服务器推送 |

访问：`local bagModel = _GDC.Models.BagModel`。

### 2.2.7 Utils：无状态工具

```lua
local MathUtils = {}

function MathUtils.Lerp(a, b, t)
    return a + (b - a) * t
end

function MathUtils.Clamp(value, min, max)
    if value < min then return min end
    if value > max then return max end
    return value
end

return MathUtils
```

注册到 `BaseUtilConfig.lua`：

```lua
GlobalUtils:Declare("MathUtils", "Utils.MathUtils")
```

使用：`_GDC.Utils.MathUtils.Lerp(0, 100, 0.5)`。Utils 必须是纯 table、无状态，只提供纯函数。

### 2.2.8 Timer：时间与帧

```lua
-- 基于时间（秒）
local timer = _GDC.TimerManager:AddTimer(delay, self, function(self) end)
local timer = _GDC.TimerManager:AddLoopTimer(delay, self, function(self) end)

-- 基于帧
local timer = _GDC.TimerManager:AddFrame(delay, self, function(self) end)
local timer = _GDC.TimerManager:AddLoopFrame(delay, self, function(self) end)
```

Timer 对象操作：

```lua
timer:Stop()
timer:Pause()
timer:Resume()
local left = timer:GetLeft()
timer:ResetLeft(3.0)
if timer:IsOver() then end
local dt = timer:GetLastDeltaTime()

_GDC.TimerManager:RemoveTimer(timer)
_GDC.TimerManager:ClearRefTimers(self)  -- 清掉某对象注册的所有定时器
```

时间戳事件（基于 `os.time`）：

```lua
local key = _GDC.TimerManager:AddTimeEvent(targetTimestamp, function() end)
_GDC.TimerManager:RemoveTimeEvent(key)
```

倒计时的要点是：循环回调里倒计时到 0 时 `Stop` 自己并置 nil；界面 `OnClose` 里再兜底 `Stop`，不要依赖界面销毁自动清定时器。

### 2.2.9 Event：全局事件与对象事件

```lua
-- 全局事件
local eventId = _GDC.EventManager:RegisterEvent("MyEvent", self, function(self, p1, p2) end)
_GDC.EventManager:DispatchEvent("MyEvent", "hello", 42)
_GDC.EventManager:UnRegisterEvent("MyEvent", self)
_GDC.EventManager:UnRegisterEventsOfRef(self)

-- 对象事件
_GDC.EventManager:RegisterObjectEvent(someObject, "HealthChanged", self, function(self, hp) end)
_GDC.EventManager:DispatchObjectEvent(someObject, "HealthChanged", 80)
_GDC.EventManager:UnRegisterObjectEvent(someObject, "HealthChanged", self)
```

推荐通过 Model 的 `AddListener` / `RemoveListener` 使用事件，让监听与 Model 生命周期关联：

```lua
function MyWindow:InitEvent()
    _GDC.Models.BagModel:AddListener("BagModel_ItemChanged", self, function(self, itemId, count)
        self:RefreshItemUI(itemId, count)
    end)
end

function MyWindow:OnClose()
    _GDC.Models.BagModel:RemoveListener("BagModel_ItemChanged", self)
    MyWindow.Super.OnClose(self)
end
```

事件名集中定义在 `Core/Event/EventEnum.lua`，使用 `_GDC.EventEnum.ON_SCENE_LOADED` 代替裸字符串，便于检索与防拼写错误。

## 踩坑排查

| 现象 | 根因 | 处理 |
|---|---|---|
| 打开界面时父类委托未初始化 | `OnOpen` 没先调 `Super.OnOpen` | 第一行调用父类 |
| 关闭后定时器/事件仍触发 | `OnClose` 没清理或没调 `Super.OnClose` | 先清自身资源，最后调父类 |
| Manager 拿到的是类表不是实例 | 导出时漏了 `.New()` | `return XXX.New()` |
| Model 被重复实例化 | 导出成 `.New()` 或手动创建 | `return XXX`，交给 ModelManager |
| 新增蓝图后 `WindowName` 里没有 | 没重新扫描 UI 文件夹 | 右键文件夹执行“扫描 UserWidget” |
| 控件 `self.XXX` 为 nil | 蓝图控件未勾 `Is Variable`，或名字不一致 | 勾选并重新生成 Lua |
| 日志不打印/报错 | 用了 `_GDC.Logger:Log` | 使用点号 `_GDC.Logger.Log` |
| Timer 在界面关闭后仍回调 | 没在 `OnClose` 里 `Stop` | 保存 timer 引用并在 `OnClose` 停掉 |

## 检查清单

- [ ] 新增 Manager 是否继承 `BaseManager`、导出 `.New()`、注册到 `BaseManagerConfig`？
- [ ] 新增 Model 是否导出类表、用 `PreAdd`/`PreLoad` 注册、通过 `DispatchEvent` 通知？
- [ ] 新增 Utils 是否纯 table、无状态，并通过 `GlobalUtils:Declare` 注册？
- [ ] 界面 `OnOpen` 是否先调 `Super.OnOpen`，`OnClose` 是否最后调 `Super.OnClose`？
- [ ] 所有 Timer、Event、Widget 委托是否在 `OnClose` 中清理？
- [ ] 蓝图增删后是否重新执行“扫描 UserWidget”？
- [ ] 事件名是否定义在 `EventEnum`，而不是散落的裸字符串？

## 相关章节

- [2.1 UI蓝图资源加载与卸载](01-UI蓝图资源加载与卸载.md)：界面打开背后，蓝图类如何被加载与持有。
- [2.3 Lua脚本热替换与出包覆盖](03-Lua脚本热替换与出包覆盖.md)：框架代码在完整包体中的验证方式。
- 第3章 UMG与Slate基础 / 第4章 UI组件与实战：`BaseViewClass` 之上的控件与布局实践。
- 第11章 工具链与编辑器扩展：GM 面板、EUW 等编辑器工具同样使用这套 Lua 组织方式。

## 来源

- `开发指南.md`（一、项目架构总览与启动流程；二、UI 2.1~2.6；三、Manager；四、Model；五、Utils；六、Timer；七、Event；附录：完整创建界面流程、日志系统）

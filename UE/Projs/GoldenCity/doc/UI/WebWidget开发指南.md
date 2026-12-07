# WebWidget 开发指南

> 本文档介绍如何在 GoldenCity 项目中开发内嵌网页控件（WebWidget），涵盖架构设计、通信协议、HTML 模板规范、蓝图配置和开发流程。

---

## 目录

1. [整体架构](#1-整体架构)
2. [通信协议详解](#2-通信协议详解)
3. [HTML 文件规范](#3-html-文件规范)
4. [Lua 通信模块说明](#4-lua-通信模块说明)
5. [新增 WebWidget 完整步骤](#5-新增-webwidget-完整步骤)
6. [蓝图配置说明](#6-蓝图配置说明)
7. [常见问题与注意事项](#7-常见问题与注意事项)

---

## 1. 整体架构

```
┌─────────────────────────────────────────────────────┐
│                     HTML 层                          │
│                                                     │
│  WebTemplate.html          KLineChart.html          │
│  （通用通信框架模板）          （K线图业务页面）          │
│  · UE Bridge 封装对象       · 继承通信框架              │
│  · window.onUEReady        · window.updateChartData │
└──────────────────┬──────────────────────────────────┘
                   │ console.log / ExecuteJavascript
┌──────────────────▼──────────────────────────────────┐
│                    Lua 层                            │
│                                                     │
│  BP_WebWidgetBase.lua       BP_WebBrowser.lua        │
│  （通信 Helper/Mixin 模块）    （K线图，UnLua.Class()）  │
│  · WebWidgetHelper.Setup()  · WebWidgetHelper.Mixin  │
│  · 绑定 OnConsoleMessage    · GetWebBrowser()        │
│  · 解析 UE_CMD 指令          · GetHtmlPath()          │
│  · 动态分发到子类方法          · OnWebLoaded()         │
│  · CallJS() 封装             · PrintMessage()        │
│                              · UpdateChart()         │
└─────────────────────────────────────────────────────┘
                   │
┌──────────────────▼──────────────────────────────────┐
│               UE 蓝图层（BP_WebBrowser）              │
│  · UserWidget 子类蓝图                               │
│  · 包含 WebBrowser 控件（命名 WebBrowser_Chart）      │
│  · Lua 脚本绑定到蓝图                                 │
└─────────────────────────────────────────────────────┘
```

---

## 2. 通信协议详解

### 2.1 JS → UE（网页调用 Lua）

**协议格式：**

```
console.log("UE_CMD:<方法名>:<payload>")
```

| 字段 | 说明 |
|------|------|
| `UE_CMD:` | 固定前缀，用于过滤普通调试日志 |
| `<方法名>` | Lua 子类中对应的成员方法名（区分大小写） |
| `:<payload>` | 可选，任意字符串；建议使用 JSON 格式传递复杂数据 |

**示例：**

```js
// JS 端
UE.call('PrintMessage', 'Hello from Web!');
// 实际发送：console.log("UE_CMD:PrintMessage:Hello from Web!")

UE.call('OnDataSubmit', JSON.stringify({ type: 'buy', amount: 100 }));
// 实际发送：console.log('UE_CMD:OnDataSubmit:{"type":"buy","amount":100}')
```

```lua
-- Lua 子类端，声明同名方法即可被自动触发
function M:PrintMessage(payload)
    print("JS消息: " .. tostring(payload))
end

function M:OnDataSubmit(payload)
    local data = _GDC.Utils.JsonUtils.Decode(payload)
    -- data.type == "buy", data.amount == 100
end
```

**分发原理：**

基类 `BP_WebWidgetBase` 的 `HandleOnConsoleMessage` 在解析出 `funcName` 后，通过以下方式动态调用子类方法：

```lua
local handler = self[funcName]
if handler and type(handler) == "function" then
    handler(self, payload)
end
```

子类只要声明了同名方法，就会自动被路由到，**无需修改基类**。

---

### 2.2 UE → JS（Lua 调用网页函数）

**使用基类 `CallJS` 方法：**

```lua
self:CallJS("funcName", arg1, arg2, ...)
```

实际执行等价于：

```js
window.funcName(arg1, arg2, ...)
```

**参数类型处理规则：**

| Lua 类型 | JS 中的表现 |
|----------|------------|
| `string` | `'...'`（自动转义内部单引号） |
| `number` | 数值字面量 |
| `boolean` | `true` / `false` |
| `table`  | 先 JSON 序列化，再作为字符串传入 |

**示例：**

```lua
-- 推送 JSON 字符串
self:CallJS("updateChartData", jsonString)
-- → window.updateChartData('..json内容..')

-- 传数字参数
self:CallJS("setZoom", 1.5)
-- → window.setZoom(1.5)
```

**HTML 端注册规范：**

所有供 UE 调用的函数必须挂载到 `window` 对象，并在注释中标注 `// Mark: 供UE Lua调用`：

```js
// Mark: 供UE Lua调用
window.updateChartData = function(jsonString) {
    // ...
};
```

---

## 3. HTML 文件规范

所有 HTML 文件存放在 `Content/HtmlRes/` 目录下。

### 3.1 通用模板（WebTemplate.html）

**作用：** 演示标准通信框架，可作为新页面的起始模板。

**核心内容：**

```html
<script>
// UE 通信封装对象
var UE = (function() {
    function sendCmd(funcName, payload) {
        var msg = 'UE_CMD:' + funcName;
        if (payload !== undefined && payload !== null && payload !== '') {
            msg += ':' + payload;
        }
        console.log(msg);  // 通过 console.log 管道传递给 UE
    }
    return {
        call: function(funcName, payload) {
            if (typeof payload === 'object') payload = JSON.stringify(payload);
            sendCmd(funcName, payload);
        }
    };
})();

// 供 UE 调用的接口（必须挂载到 window）
window.onUEReady = function(jsonString) { /* 收到 UE 就绪通知 */ };
</script>
```

### 3.2 各部分说明

| 部分 | 规范 |
|------|------|
| **UE 通信对象 `UE`** | 每个页面自包含，复制模板中的 IIFE 实现即可 |
| **`window` 全局接口** | 供 UE 调用的函数统一挂载 `window`，用注释标注 |
| **`window.onUEReady`** | 通用约定接口，UE 端在网页加载完成后可选调用 |
| **业务逻辑** | 与通信框架区分，放在独立 script 块或模块中 |
| **本地资源** | ECharts 等大型库使用 CDN；如需离线，放 `HtmlRes/libs/` 下用相对路径引用 |

---

## 4. Lua 通信模块说明

### 4.1 BP_WebWidgetBase（Helper / Mixin 模块）

文件：`System/UI/Web/BP_WebWidgetBase.lua`

> **架构说明：** 由于 UnLua 的 `UnLua.Class()` 不支持传入 Lua table 作为基类（仅支持蓝图类层级继承），因此通信框架改用 **Mixin 模式**：`BP_WebWidgetBase` 返回一个纯 Lua 工具表 `WebWidgetHelper`，子类通过 `WebWidgetHelper.Mixin(M)` 将通信方法注入自身。

**模块提供的核心 API：**

| 函数 | 用途 |
|------|------|
| `WebWidgetHelper.Mixin(M)` | 将通信方法注入子类表 M |
| `WebWidgetHelper.Setup(self)` | 初始化：绑定事件、加载 HTML（在 Construct 中调用） |
| `WebWidgetHelper.Teardown(self)` | 清理：解绑事件（在 Destruct 中调用） |

混入后，子类实例自动获得以下方法（通过 `self:` 调用）：

```lua
-- 调用网页全局函数（UE → JS）
self:CallJS("funcName", arg1, arg2, ...)

-- bWebLoaded 标志（bool，只读）
-- true 表示网页已加载完成，CallJS 才会生效
```

**子类必须自行定义的方法：**

```lua
-- 返回 WebBrowser 控件引用
function M:GetWebBrowser()
    return self.WebBrowser_Chart  -- 对应蓝图中 WebBrowser 控件名
end

-- 返回要加载的 HTML 相对路径（相对于 Content 目录）
function M:GetHtmlPath()
    return "HtmlRes/KLineChart.html"
end
```

**可重写的钩子：**

```lua
-- 网页首次加载完成时调用（Mixin 提供空实现，子类按需重写）
function M:OnWebLoaded(url)
    -- 在此推送初始数据或调用 CallJS
end
```

### 4.2 子类开发模板

```lua
local WebWidgetHelper = require("System.UI.Web.BP_WebWidgetBase")

---@class BP_MyWidget_C
local M = UnLua.Class()

-- 混入通信方法（HandleOnUrlChanged / HandleOnConsoleMessage / CallJS 等）
WebWidgetHelper.Mixin(M)

-- 必须重写
function M:GetWebBrowser() return self.WebBrowser_MyWidget end
function M:GetHtmlPath()   return "HtmlRes/MyPage.html" end

-- 网页就绪后初始化
function M:OnWebLoaded(url)
    self:CallJS("onUEReady", "")
    self:CallJS("setTitle", "我的标题")
end

-- 处理 JS 指令：console.log("UE_CMD:OnButtonClick:btnId")
function M:OnButtonClick(payload)
    print("按钮被点击: " .. tostring(payload))
end

-- 生命周期
function M:Construct()
    self.Overridden.Construct(self)
    WebWidgetHelper.Setup(self)    -- 绑定事件、加载 HTML
    -- 额外初始化...
end

function M:Destruct()
    -- 额外清理...
    WebWidgetHelper.Teardown(self) -- 解绑事件
end

return M
```

---

## 5. 新增 WebWidget 完整步骤

以"新增一个显示公告的 WebWidget（BP_Announcement）"为例：

### Step 1：创建 HTML 页面

复制 `WebTemplate.html` 为 `HtmlRes/Announcement.html`，修改业务内容：

```js
// 供 UE 调用：设置公告内容
window.setAnnouncementData = function(jsonString) {
    var data = JSON.parse(jsonString);
    document.getElementById('title').innerText = data.title;
    document.getElementById('content').innerText = data.content;
};

// JS → UE：用户点击关闭按钮
document.getElementById('btnClose').onclick = function() {
    UE.call('OnCloseClicked', '');
};
```

### Step 2：创建 Lua 子类

新建 `System/UI/Web/BP_Announcement.lua`：

```lua
local WebWidgetHelper = require("System.UI.Web.BP_WebWidgetBase")

---@class BP_Announcement_C
local M = UnLua.Class()
WebWidgetHelper.Mixin(M)

function M:GetWebBrowser() return self.WebBrowser_Announce end
function M:GetHtmlPath()   return "HtmlRes/Announcement.html" end

function M:OnWebLoaded(url)
    -- 网页就绪后推送公告数据
    local data = { title = "系统公告", content = "服务器将于今晚维护..." }
    self:CallJS("setAnnouncementData", data)  -- table 自动序列化为 JSON
end

-- 处理 JS 端关闭按钮
function M:OnCloseClicked(payload)
    -- 关闭窗口逻辑...
end

function M:Construct()
    self.Overridden.Construct(self)
    WebWidgetHelper.Setup(self)
end

function M:Destruct()
    WebWidgetHelper.Teardown(self)
end

return M
```

### Step 3：创建蓝图

1. 在 UE 编辑器中创建 `UserWidget` 蓝图，命名 `BP_Announcement`
2. 在 Widget 设计面板中添加 `Web Browser` 控件，**命名为 `WebBrowser_Announce`**（与 `GetWebBrowser` 返回的名字一致）
3. 根据需要添加其他 UI 控件（按钮等）

### Step 4：绑定 Lua 脚本

在蓝图的 `Class Settings` 中：
1. 找到 `UnLua Binding` 分类
2. 在 `Lua Implementation Class` 填写：`System.UI.Web.BP_Announcement`

> 路径分隔符使用 `.`，对应 `System/UI/Web/BP_Announcement.lua`

### Step 5：显示 Widget

```lua
-- 在其他 Lua 脚本中创建并显示
local widget = UE.UWidgetBlueprintLibrary.Create(self, UE.UClass.Load("/Game/UI/BP_Announcement"))
widget:AddToViewport()
```

---

## 6. 蓝图配置说明

### WebBrowser 控件设置

| 属性 | 推荐值 | 说明 |
|------|--------|------|
| `InitialURL` | `about:blank` | 初始页面，Lua 脚本会在 Construct 时加载实际 HTML |
| `SupportsTransparency` | 按需 | 开启后背景透明，需 HTML 也设置透明背景 |
| `ShowControls` | `false` | 隐藏浏览器导航栏 |

### 控件命名约定

Lua 代码通过名字访问控件（`self.WebBrowser_Chart`），蓝图中控件名必须与代码一致：

| 推荐命名 | 说明 |
|----------|------|
| `WebBrowser_XXX` | WebBrowser 控件，XXX 描述业务含义 |
| `BtnRefresh` | 刷新按钮 |
| `BtnClose` | 关闭按钮 |

---

## 7. 常见问题与注意事项

### ⚠️ 关键：`string.find` 的 `plain` 模式与 `^` 不能同时使用

```lua
-- ❌ 错误：plain=true 时 ^ 是字面字符，永远匹配不到
if Message:find("^UE_CMD:", 1, true) then end

-- ✅ 正确方式一：使用模式匹配（推荐）
if Message:find("^UE_CMD:") then end

-- ✅ 正确方式二：plain=true + 检查起始位置
if Message:find("UE_CMD:", 1, true) == 1 then end
```

> 这是本项目踩过的坑：`string.find(s, pattern, init, plain)` 中 `plain=true` 表示禁用模式匹配，此时 `^` 不再是锚定符而是普通字符。

---

### ⚠️ OnConsoleMessage 的 UnLua 事件绑定

`OnConsoleMessage` 使用 `DECLARE_DYNAMIC_MULTICAST_DELEGATE_ThreeParams`，Lua 绑定方式：

```lua
-- ✅ 正确（基类已处理）
browser.OnConsoleMessage:Add(self, self.HandleOnConsoleMessage)
```

如果绑定无效，请检查：
1. 控件 `browser` 不为 nil
2. 绑定在 `Construct` 中执行（不是 `PreConstruct`）
3. 绑定后没有 `RebuildWidget` 导致控件重建

---

### ⚠️ CallJS 必须在 bWebLoaded = true 之后调用

网页加载完成前调用 `CallJS` 无效（基类会打 Warn 日志）。
推荐在 `OnWebLoaded` 钩子中做初始化推送。

---

### ⚠️ HTML 中 payload 含特殊字符

`CallJS` 内部已对字符串参数转义单引号（`'` → `\'`），但以下情况仍需注意：
- **反斜杠**：`\` 在 JS 字符串中需转义，建议 payload 使用 JSON 格式，避免裸反斜杠
- **换行符**：JS 单行字符串不允许换行，多行文本应 JSON 编码后传输

---

### ⚠️ 本地 HTML 使用 CDN 资源

本地 HTML 通过 `file://` 协议加载，ECharts 等 CDN 资源需要网络连接。
如需离线支持：
1. 下载 `echarts.min.js` 放至 `Content/HtmlRes/libs/`
2. HTML 中改为相对路径：`<script src="libs/echarts.min.js"></script>`

---

### ⚠️ UnLua.Class() 不支持传入 Lua table 作为基类

`UnLua.Class(Base)` 中的 `Base` 必须是 **UE 蓝图类**，不能是通过 `require` 得到的 Lua table。  
如果传入 Lua table，`require` 时会立即报错。

**正确做法：使用 Mixin 模式**

```lua
-- ❌ 错误：Base 是 Lua table，UnLua 无法处理
local Base = require("System.UI.Web.BP_WebWidgetBase")
local M = UnLua.Class(Base)  -- 报错！

-- ✅ 正确：先创建独立类，再通过 Mixin 注入辅助方法
local WebWidgetHelper = require("System.UI.Web.BP_WebWidgetBase")
local M = UnLua.Class()
WebWidgetHelper.Mixin(M)
```

---

### ⚠️ UE WebBrowser (CEF) 中避免使用 `100vw` / `100vh`

UE 内嵌的 CEF 浏览器在某些情况下对 `vw` / `vh` 视口单位解析异常（可能为 0），导致 ECharts 等依赖容器尺寸的库无法渲染（图表初始化时宽高为 0，页面一片空白）。

**正确做法：使用百分比，并保证 `html → body → 容器` 高度链完整**

```css
/* ✅ 正确 */
html, body {
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    overflow: hidden;
}
#chart-container {
    width: 100%;
    height: 100%;
}
```

```css
/* ❌ 避免：vw/vh 在 UE CEF 中可能解析为 0 */
#chart-container {
    width: 100vw;
    height: 100vh;
}
```

同时建议在 ECharts 初始化后加入 `resize` 保障，防止容器尺寸延迟生效：

```js
var myChart = echarts.init(document.getElementById('chart-container'));
window.addEventListener('resize', function () { myChart.resize(); });
setTimeout(function () { myChart.resize(); }, 200);
```

> **背景**：UE WebBrowser 使用 Chromium Embedded Framework（CEF），其视口行为与标准浏览器不完全一致，`vw`/`vh` 有时无法正确映射到组件实际宽高。使用百分比 + 高度链可绕过此问题。

---

### 文件路径参考

```
Content/
├── HtmlRes/
│   ├── WebTemplate.html       # 通用通信模板（不含业务）
│   ├── KLineChart.html        # K线图页面
│   └── test.html              # 原始测试文件（保留）
└── Script/
    └── System/UI/Web/
        ├── BP_WebWidgetBase.lua   # 通信基类
        └── BP_WebBrowser.lua      # K线图子类
```

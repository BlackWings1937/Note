# 4.7 WebWidget 跨端通信

> 在 UE 的 `WebBrowser` 控件中嵌入本地 HTML，通过 `console.log` 与 `ExecuteJavascript` 建立 JS 与 UnLua 的双向指令通道，并用 Mixin 把通信能力复用到各业务面板。

## 背景

项目中的 K 线图、公告等界面使用内嵌网页实现。UE 的 `WebBrowser` 基于 Chromium Embedded Framework（CEF），页面可以独立使用 HTML/CSS/JS 和 ECharts，但业务数据、窗口生命周期和协议请求仍在 UE/Lua 侧。

需要解决三件事：

1. **页面加载**：Lua 在 Widget 构造时把 `Content/HtmlRes/` 下的本地 HTML 加载给 `WebBrowser`。
2. **双向通信**：JS 调用 Lua 方法，Lua 调用网页全局函数。
3. **可复用**：新增页面只写 HTML、Lua 子类和蓝图，不复制通信代码。

`UnLua.Class()` 不支持传入 Lua table 作为基类，因此通信框架采用 **Mixin**：`BP_WebWidgetBase.lua` 返回工具表 `WebWidgetHelper`，子类创建自己的 UnLua 类后，再把通信方法注入进去。

## 整体架构

```mermaid
flowchart TB
    subgraph HTML["HTML 层（Content/HtmlRes）"]
        T["WebTemplate.html<br/>通用通信模板"]
        P["业务页面<br/>如 KLineChart.html"]
    end
    subgraph LUA["Lua 层"]
        H["WebWidgetHelper<br/>BP_WebWidgetBase.lua"]
        S["业务子类<br/>如 BP_WebBrowser.lua"]
    end
    subgraph UMG["UMG 层"]
        W["UserWidget 蓝图<br/>如 BP_WebBrowser"]
        B["WebBrowser 控件<br/>如 WebBrowser_Chart"]
    end
    T --> P
    H -->|"Mixin 注入"| S
    S -->|"绑定 Lua 实现类"| W
    W --- B
    B <-->|"console.log / ExecuteJavascript"| P
```

| 层 | 职责 |
| --- | --- |
| HTML | 页面布局、前端渲染、暴露 `window` 函数、发送 `UE_CMD` 指令 |
| Lua Helper | 绑定网页事件、解析指令、动态分发、封装 `CallJS`、管理加载状态 |
| Lua 子类 | 指定 WebBrowser 控件和 HTML 路径、处理业务指令、推送初始数据 |
| UMG 蓝图 | 承载 `WebBrowser` 控件，绑定 UnLua 实现类 |

## 通信协议

### JS → UE

网页通过 `console.log` 发送固定格式：

```text
UE_CMD:<方法名>:<payload>
```

`UE_CMD:` 是固定前缀，用来过滤普通日志；方法名对应 Lua 子类成员，区分大小写；payload 可选，复杂数据建议用 JSON。页面自包含通信对象：

```js
var UE = (function() {
    function sendCmd(funcName, payload) {
        var msg = 'UE_CMD:' + funcName;
        if (payload !== undefined && payload !== null && payload !== '') {
            msg += ':' + payload;
        }
        console.log(msg);
    }
    return {
        call: function(funcName, payload) {
            if (typeof payload === 'object') payload = JSON.stringify(payload);
            sendCmd(funcName, payload);
        }
    };
})();

UE.call('OnDataSubmit', { type: 'buy', amount: 100 });
```

Lua 子类声明同名方法即可被路由：

```lua
function M:PrintMessage(payload)
    print("JS消息: " .. tostring(payload))
end

function M:OnDataSubmit(payload)
    local data = _GDC.Utils.JsonUtils.Decode(payload)
    -- data.type == "buy", data.amount == 100
end
```

Helper 的 `HandleOnConsoleMessage` 解析出 `funcName` 后，直接按名字取方法：

```lua
local handler = self[funcName]
if handler and type(handler) == "function" then
    handler(self, payload)
end
```

新增业务指令不需要改基类，只要子类声明方法；但方法名成为协议的一部分，改名必须同步网页端。

### UE → JS

Lua 通过 `CallJS` 调用网页全局函数：

```lua
self:CallJS("updateChartData", jsonString)
-- 等价于 window.updateChartData('...')
```

| Lua 类型 | JS 中的表现 |
| --- | --- |
| `string` | 单引号字符串，内部单引号自动转义 |
| `number` | 数值字面量 |
| `boolean` | `true` / `false` |
| `table` | 先 JSON 序列化，再作为字符串传入 |

所有供 UE 调用的函数必须挂到 `window` 上，并加 `// Mark: 供UE Lua调用` 注释，便于检索。通用入口 `window.onUEReady` 用于接收 UE 的就绪通知。

## HTML 文件规范

HTML 统一放在 `Content/HtmlRes/`，新增页面复制 `WebTemplate.html`：

- `UE` 通信对象每个页面自包含；供 UE 调用的接口全部挂到 `window`。
- `window.onUEReady` 是通用就绪约定，UE 加载完成后可选调用。
- 业务逻辑与通信框架分开，放在独立 script 或模块中。
- ECharts 等大库可用 CDN；离线时放 `HtmlRes/libs/`，用相对路径引用。
- 需要透明背景时，HTML 背景与 `SupportsTransparency` 同时配置。

CEF 对 `vw` / `vh` 的解析可能与标准浏览器不同，可能得到 0，导致图表初始化宽高为 0、页面空白。使用百分比并保证 `html → body → 容器` 高度链完整：

```css
html, body { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; }
#chart-container { width: 100%; height: 100%; }
```

图表初始化后增加兜底 `resize`：

```js
window.addEventListener('resize', function() { myChart.resize(); });
setTimeout(function() { myChart.resize(); }, 200);
```

## BP_WebWidgetBase

文件：`Content/Script/System/UI/Web/BP_WebWidgetBase.lua`，返回纯 Lua 工具表 `WebWidgetHelper`：

| API | 用途 |
| --- | --- |
| `WebWidgetHelper.Mixin(M)` | 把通信方法注入子类表 |
| `WebWidgetHelper.Setup(self)` | 在 `Construct` 中绑定事件并加载 HTML |
| `WebWidgetHelper.Teardown(self)` | 在 `Destruct` 中解绑事件 |

混入后，实例获得 `self:CallJS(funcName, ...)` 和 `self.bWebLoaded`。只有 `bWebLoaded` 为 `true` 时 `CallJS` 才生效。

子类必须实现两个方法：

```lua
function M:GetWebBrowser() return self.WebBrowser_Chart end   -- 蓝图控件引用
function M:GetHtmlPath()   return "HtmlRes/KLineChart.html" end -- 相对 Content
```

可重写 `OnWebLoaded(url)` 钩子，在网页首次加载完成时推送初始数据。

### 子类模板

```lua
local WebWidgetHelper = require("System.UI.Web.BP_WebWidgetBase")

---@class BP_MyWidget_C
local M = UnLua.Class()
WebWidgetHelper.Mixin(M)

function M:GetWebBrowser() return self.WebBrowser_MyWidget end
function M:GetHtmlPath()   return "HtmlRes/MyPage.html" end

function M:OnWebLoaded(url)
    self:CallJS("onUEReady", "")
end

-- JS: console.log("UE_CMD:OnButtonClick:btnId")
function M:OnButtonClick(payload)
    print("按钮被点击: " .. tostring(payload))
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

## 五步接入流程

以新增公告页 `BP_Announcement` 为例。

### 第一步：创建 HTML

复制 `WebTemplate.html` 为 `Content/HtmlRes/Announcement.html`：

```js
// Mark: 供UE Lua调用
window.setAnnouncementData = function(jsonString) {
    var data = JSON.parse(jsonString);
    document.getElementById('title').innerText = data.title;
    document.getElementById('content').innerText = data.content;
};
document.getElementById('btnClose').onclick = function() {
    UE.call('OnCloseClicked', '');
};
```

### 第二步：创建 Lua 子类

新建 `Content/Script/System/UI/Web/BP_Announcement.lua`，按上一节模板注册，并补充业务方法：

```lua
function M:GetWebBrowser() return self.WebBrowser_Announce end
function M:GetHtmlPath()   return "HtmlRes/Announcement.html" end

function M:OnWebLoaded(url)
    local data = { title = "系统公告", content = "服务器将于今晚维护..." }
    self:CallJS("setAnnouncementData", data)
end

function M:OnCloseClicked(payload)
    -- 关闭窗口
end
```

### 第三步：创建蓝图

1. 创建 `UserWidget` 蓝图 `BP_Announcement`。
2. 添加 `Web Browser` 控件，命名为 `WebBrowser_Announce`。
3. 控件名必须与 `GetWebBrowser()` 返回的成员名一致，否则 Lua 取不到控件。

### 第四步：绑定 UnLua

在蓝图 `Class Settings` 的 `UnLua Binding` 分类中，把 `Lua Implementation Class` 填为 `System.UI.Web.BP_Announcement`。类路径使用 `.` 分隔，对应 `System/UI/Web/BP_Announcement.lua`。

### 第五步：创建并显示

```lua
local widget = UE.UWidgetBlueprintLibrary.Create(
    self,
    UE.UClass.Load("/Game/UI/BP_Announcement")
)
widget:AddToViewport()
```

## 蓝图配置

| 属性 | 推荐值 | 说明 |
| --- | --- | --- |
| `InitialURL` | `about:blank` | Lua 在 `Construct` 时加载实际页面 |
| `SupportsTransparency` | 按需 | 开启后页面背景可透明，HTML 也要配合 |
| `ShowControls` | `false` | 隐藏浏览器导航栏 |
| 控件名 | `WebBrowser_XXX` | 与 Lua `GetWebBrowser()` 保持一致 |

命名建议：`WebBrowser_Chart`、`WebBrowser_Announce` 表示业务；`BtnRefresh`、`BtnClose` 表示按钮。蓝图改名后必须同步 Lua。

## 三个关键坑

### 坑一：`string.find` 的 plain 模式与 `^` 冲突

```lua
-- 错误：plain=true 时，^ 被当成普通字符，永远匹配不到
if Message:find("^UE_CMD:", 1, true) then end

-- 正确：使用模式匹配
if Message:find("^UE_CMD:") then end

-- 正确：plain 模式 + 检查起始位置
if Message:find("UE_CMD:", 1, true) == 1 then end
```

`string.find(s, pattern, init, plain)` 的第四个参数为 `true` 时会禁用模式匹配，`^` 不再是锚定符。协议解析必须统一写法，否则 JS 指令会被当成普通日志丢弃。

### 坑二：`OnConsoleMessage` 绑定无效

`OnConsoleMessage` 是动态多播委托，Lua 绑定方式：

```lua
browser.OnConsoleMessage:Add(self, self.HandleOnConsoleMessage)
```

绑定失败时依次检查：

1. `browser` 是否为 nil，控件名是否拼错。
2. 绑定是否在 `Construct` 中执行，而不是 `PreConstruct`。
3. 绑定后是否发生 `RebuildWidget` 导致控件重建。
4. 是否在 `Destruct` 中正确解绑，避免旧实例继续接收消息。

### 坑三：网页未加载完成就调用 `CallJS`

`CallJS` 依赖 `bWebLoaded`。加载完成前调用不会生效，基类会打 Warning。初始数据应在 `OnWebLoaded` 中推送；业务侧需要提前更新时，先把数据缓存到 Lua，等 `OnWebLoaded` 再发送。不要在 `Construct` 里直接对尚未加载的页面调用业务函数。

## 其他注意事项

**Mixin 不能写成 Lua 继承。** `UnLua.Class(Base)` 的 `Base` 必须是 UE 蓝图类，不能是 `require` 得到的 Lua table，否则 `require` 时立即报错。正确做法是先 `UnLua.Class()` 创建独立类，再 `WebWidgetHelper.Mixin(M)`。

**payload 特殊字符。** `CallJS` 会转义字符串中的单引号，但反斜杠和换行仍容易破坏 JS 字符串。复杂文本统一走 JSON：

```lua
self:CallJS("setText", _GDC.Utils.JsonUtils.Encode({ content = text }))
```

**本地 HTML 与 CDN。** 本地页面通过 `file://` 加载，CDN 资源需要网络。离线环境应把 `echarts.min.js` 放到 `Content/HtmlRes/libs/`，并改为 `<script src="libs/echarts.min.js"></script>`。

**页面尺寸与生命周期。** 页面隐藏或 Widget 销毁时，应停止网页侧的高频定时器；`Teardown` 必须与 `Setup` 成对出现；反复打开关闭的 Widget 避免重复注册全局事件；`SupportsTransparency` 与 HTML 背景透明要同时满足，否则可能出现黑底或白底。

## 检查清单

- [ ] HTML 位于 `Content/HtmlRes/`，从 `WebTemplate.html` 复制。
- [ ] JS → UE 使用 `UE_CMD:<方法名>:<payload>`。
- [ ] Lua 子类方法名与网页发送的方法名完全一致。
- [ ] 所有供 UE 调用的 JS 函数都挂在 `window` 上。
- [ ] `GetWebBrowser()` 返回的控件名与蓝图一致。
- [ ] `GetHtmlPath()` 返回相对 `Content` 的路径。
- [ ] 子类正确调用 `Mixin`、`Setup`、`Teardown`。
- [ ] 初始数据在 `OnWebLoaded` 或 `bWebLoaded` 为 true 后发送。
- [ ] `OnConsoleMessage` 在 `Construct` 中绑定。
- [ ] 协议前缀解析没有混用 plain 模式与 `^`。
- [ ] 页面布局使用百分比，图表初始化后有 `resize` 兜底。
- [ ] 蓝图 `InitialURL`、`ShowControls`、透明选项符合需求。

## 相关章节

- [4.8 K 线图组件](08-KLineChart组件.md)：WebWidget 通信在 K 线业务中的完整落地。
- [绘制层级与NativePaint](../03-UMG与Slate基础/07-绘制层级与NativePaint.md)：UMG 与 Slate 的绘制、失效和层级基础。
- 第 7 章“网络与通信”：业务协议与网络层的分工。

## 来源

- `UI/WebWidget开发指南.md`
  - 第 1 节：整体架构
  - 第 2 节：JS ↔ UE 通信协议
  - 第 3 节：HTML 文件规范
  - 第 4 节：BP_WebWidgetBase 与子类模板
  - 第 5 节：新增 WebWidget 五步流程
  - 第 6 节：蓝图配置
  - 第 7 节：常见问题与注意事项
- `WebWidget开发指南.txt`
  - 与上述 Markdown 内容一致，用于核对协议、模板与排查项

# K线图组件实现与数据更新指南

本文档详细描述了本项目中 K线图（K-Line Chart）基于 `UE WebBrowser` 和 `ECharts` 的实现原理，以及如何从 UE (Lua) 端向 Web 网页推送/更新图表数据。

## 1. 核心架构与文件

K线图功能的实现主要依赖以下两个核心文件：

- **前端展示（HTML/JS）**：`Content/HtmlRes/KLineChart.html`
- **UE逻辑（Lua）**：`Content/Script/System/UI/Web/BP_WebBrowser.lua`

双方通信机制基于项目中统一的 `BP_WebWidgetBase` 方案。

---

## 2. 网页端实现：`KLineChart.html`

该网页利用 `echarts.js` 渲染 K线图，并暴露了一个全局函数 `window.updateChartData` 供 UE 环境调用。

### 关键代码解析

#### 1. 接收 UE 数据的全局接口
为了让 UE 能够推送数据，我们在 `window` 对象上挂载了方法：

```javascript
/**
 * [Mark: 供UE Lua调用] 更新K线图数据
 * @param {string} jsonString - JSON 字符串，格式：二维数组 [[日期,开,收,低,高], ...]
 */
window.updateChartData = function(jsonString) {
    try {
        // 1. 将传入的 JSON 字符串解析为数组
        var rawData = JSON.parse(jsonString);
        
        // 2. 拆分数据（分离 日期 和 OHLC 数值），并重新设置 ECharts 参数
        setChartOption(splitData(rawData));
        
        // 3. 强制重绘，防止尺寸问题
        myChart.resize();
        
        UE._updateStatus('✅ 数据已更新，共 ' + rawData.length + ' 条');
    } catch (e) {
        console.error('[KLineChart] 数据解析失败: ' + e.message);
    }
};
```

#### 2. ECharts 初始化与兜底重绘
为了兼容 UE CEF 的视口加载时序问题，在初始化图表后，增加了 `resize` 保障：

```javascript
var chartDom = document.getElementById('chart-container');
var myChart = echarts.init(chartDom, 'dark');

// 确保 UE WebBrowser 环境下容器尺寸就绪后重绘
window.addEventListener('resize', function() { myChart.resize(); });
setTimeout(function() { myChart.resize(); }, 200);
```

---

## 3. UE 端实现：`BP_WebBrowser.lua`

Lua 端主要负责响应网页加载完毕的回调，以及序列化 K线数据并调用 JS 接口。

### 关键代码解析

#### 1. 生命周期与就绪通知
重写基类的 `OnWebLoaded` 钩子，当网页完成加载时，我们可以向其推送初始数据。

```lua
---@param url string
function M:OnWebLoaded(url)
    -- 通知网页 UE 已经就绪
    self:CallJS("onUEReady", "")
    
    -- 推送初始数据
    self:PushTestData()
end
```

#### 2. 发送数据的核心方法 `UpdateChart`
通过 `self:CallJS()` 将组装好的 Lua Table 编码为 JSON 字符串，并调用 `window.updateChartData`。

```lua
--- 将 K线数据推送给网页 ECharts
---@param rawData table 二维数组，每条 = {日期, 开盘, 收盘, 最低, 最高}
function M:UpdateChart(rawData)
    -- 安全校验：如果网页还没加载完，不可发送数据
    if not self.bWebLoaded then
        return
    end
    
    -- 将 Lua Table 转换为 JSON 字符串
    local JsonUtils = _GDC.Utils.JsonUtils
    local jsonString = JsonUtils.Encode(rawData)
    
    -- 调用前端预留的 updateChartData 接口
    self:CallJS("updateChartData", jsonString)
end
```

---

## 4. 如何更新 K线图数据（实战示例）

如果你想在业务模块中（如某个 Manager、网络协议回调或 UI 事件中）更新这台 K线图的数据，可以按照以下格式构造数据并调用 `UpdateChart`。

### 步骤 1：获取对 UI Widget 的引用
你需要先拿到 `BP_WebBrowser_C` 这个 UserWidget 的实例。

### 步骤 2：构造符合要求的数据格式
数据格式必须是**二维数组**，每一个元素代表一天的 K 线，顺序固定为：
`{ "日期字符串", 开盘价, 收盘价, 最低价, 最高价 }`

### 步骤 3：调用更新
```lua
-- 示例：收到服务器的最新行情数据后更新 K线图
function OnReceiveMarketData()
    -- 1. 假设这是你的目标 WebBrowser Widget 实例
    local webBrowserWidget = self.WebWidget 
    
    -- 2. 构造数据
    -- 注意：顺序严格为 { 日期, Open, Close, Low, High }
    local marketData = {
        {"2027/6/1", 2400.00, 2450.50, 2390.00, 2460.00},
        {"2027/6/2", 2450.50, 2430.00, 2420.00, 2470.00},
        {"2027/6/3", 2430.00, 2480.00, 2410.00, 2490.00},
        -- ... 更多数据
    }
    
    -- 3. 推送更新
    if webBrowserWidget and webBrowserWidget.UpdateChart then
        webBrowserWidget:UpdateChart(marketData)
    end
end
```

### 注意事项
1. **转义问题**：`UpdateChart` 内部使用 `CallJS` 发送数据，底层已经对 JSON 字符串内的单引号（`'`）进行了转义防注入，可以直接安全使用 JSON 序列化传输。
2. **时序问题**：若在网页尚未触发 `OnWebLoaded` 之前调用 `UpdateChart`，请求会被 `if not self.bWebLoaded then return end` 拦截。建议将初始数据缓存起来，等待 `OnWebLoaded` 触发时再一并推送。
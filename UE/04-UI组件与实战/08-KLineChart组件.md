# 4.8 K线图组件

> 项目里存在 WebBrowser + ECharts 与原生 UMG/Slate 两套 K 线实现；理解各自的数据契约、Widget API 和重绘机制，才能在同一业务里选对路径并避免性能与状态问题。

## 背景

K 线图需要处理 OHLC 数据、均线、可视区间、缩放拖拽、十字线和大量样式参数。项目文档记录了两条实现路径：

| 路径 | 核心文件 | 特点 |
| --- | --- | --- |
| Web 方案 | `Content/HtmlRes/KLineChart.html`、`Content/Script/System/UI/Web/BP_WebBrowser.lua` | 使用 ECharts 渲染，复用 WebWidget 通信框架 |
| 原生方案 | `WBP_KLineChart`、`UKLineChartWidget`、`WBP_KLineChart.lua` | UMG 控件 + C++ `NativePaint`，与引擎交互和样式系统结合更紧密 |

两套方案的 Lua API 不同：Web 方案的业务入口是 `UpdateChart(rawData)`，原生方案的业务入口是 `chart:SetKLineData(data)`。业务代码不能把二维数组直接传给原生 Widget，也不能把 `FStockNode` 风格的字段直接交给 ECharts。

## 核心架构

### Web 方案：Lua → JSON → ECharts

```mermaid
sequenceDiagram
    participant BIZ as Lua 业务
    participant W as BP_WebBrowser.lua
    participant WEB as KLineChart.html
    participant EC as ECharts

    BIZ->>W: UpdateChart(rawData)
    W->>W: 检查 bWebLoaded
    W->>W: JsonUtils.Encode(rawData)
    W->>WEB: CallJS("updateChartData", json)
    WEB->>WEB: JSON.parse + splitData
    WEB->>EC: setChartOption(...)
    WEB->>EC: myChart.resize()
```

Lua 侧只负责数据序列化和发送：

```lua
function M:UpdateChart(rawData)
    if not self.bWebLoaded then
        return
    end

    local jsonString = _GDC.Utils.JsonUtils.Encode(rawData)
    self:CallJS("updateChartData", jsonString)
end
```

网页侧暴露 `window.updateChartData`，解析后拆分日期与 OHLC，再更新 ECharts：

```js
// Mark: 供UE Lua调用
window.updateChartData = function(jsonString) {
    try {
        var rawData = JSON.parse(jsonString);
        setChartOption(splitData(rawData));
        myChart.resize();
    } catch (e) {
        console.error('[KLineChart] 数据解析失败: ' + e.message);
    }
};
```

Web 方案的数据格式是**二维数组**，每条固定为：

```text
{ "日期字符串", 开盘, 收盘, 最低, 最高 }
```

例如 `{ "2027/6/1", 2400.00, 2450.50, 2390.00, 2460.00 }` 表示日期、开、收、低、高。注意顺序不是常见的 OHLC。字段顺序错了，ECharts 不会报错，但高低价和颜色判断会整体错位。

网页加载完成前调用会被 `bWebLoaded` 拦截。初始数据应缓存在 Lua，等 `OnWebLoaded` 触发后再推送。

### 原生方案：Lua 控制层 + C++ NativePaint

| 层级 | 文件 | 职责 |
| --- | --- | --- |
| Lua 控制层 | `Content/Script/System/UI/KChart/WBP_KLineChart.lua` | 数据缓存、视口计算、缩放拖拽、十字线、运行时开关 |
| C++ 绘制层 | `Source/GoldenCity/Private/KLineChartWidget.cpp` | 在 `NativePaint` 中绘制网格、文字、K 线、均线、均价线 |
| C++ 数据结构 | `Source/GoldenCity/Public/KLineChartWidget.h` | `FStockNode`、样式参数、蓝图字段和显示开关 |

```mermaid
flowchart LR
    A["业务 Lua<br/>SetKLineData(data)"] --> B["WBP_KLineChart.lua<br/>归一化 + 计算 MA"]
    B --> C["TArray(FStockNode)"]
    C --> D["UKLineChartWidget<br/>SetStockData"]
    D --> E["UpdateView<br/>可视区间 + 价格范围"]
    E --> F["Invalidate<br/>EInvalidateWidgetReason::Paint"]
    F --> G["NativePaint<br/>MakeBox / MakeLines"]
    G --> H["Slate 绘制到屏幕"]
```

核心原则：

- Lua 不直接画 K 线，只计算当前应该显示哪些数据。
- C++ 在 `NativePaint` 中执行实际绘制。
- 绘制刷新使用 `EInvalidateWidgetReason::Paint`，只请求重绘，不请求重新布局。

## 原生 Widget 数据契约

`SetKLineData(data)` 接收 Lua 数组，每项对应一根 K 线：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `Timestamp` / `timestamp` / `Time` / `time` | number | 时间戳或业务时间值 |
| `Open` / `open` | number | 开盘价 |
| `High` / `high` | number | 最高价 |
| `Low` / `low` | number | 最低价 |
| `Close` / `close` | number | 收盘价 |

```lua
local kLineData = {
    { Timestamp = 1715616000, Open = 100.0, High = 108.0, Low = 96.0, Close = 105.0 },
    { Timestamp = 1715702400, Open = 105.0, High = 112.0, Low = 101.0, Close = 109.0 },
    { Timestamp = 1715788800, Open = 109.0, High = 115.0, Low = 106.0, Close = 111.0 },
}

chart:SetKLineData(kLineData)
```

均线不需要业务传入。Lua 层根据 `Close` 自动计算 `MA5`、`MA10`、`MA20`。均价线默认取每根 K 线的 `(High + Low) / 2`，也可切换价格源。

只在数据源变化时调用 `SetKLineData`，例如打开界面、切换标的、收到全量刷新。拖拽、缩放、切换区间不要重复传全量数据。

## Widget API

### 数据与可视区间

| 接口 | 说明 |
| --- | --- |
| `SetKLineData(data)` | 全量设置数据，自动重建均线、刷新并显示最新一段 |
| `SetVisibleIndexRange(startIndex0, endIndex0)` | **0-based**，首尾包含；传反自动交换，越界自动 clamp，返回是否成功 |
| `SetVisibleDayRange(startIndex1, endIndex1)` | **1-based**，与 Lua 数组下标一致，内部转成 0-based |

```lua
-- 第 21 根到第 61 根（0-based）
chart:SetVisibleIndexRange(20, 60)

-- 最近 30 根
local count = #kLineData
if count > 0 then
    local endIndex0 = count - 1
    local startIndex0 = math.max(0, endIndex0 - 30 + 1)
    chart:SetVisibleIndexRange(startIndex0, endIndex0)
end

-- Lua 表第 1 条到第 30 条（1-based）
chart:SetVisibleDayRange(1, 30)
```

区间接口会同步缩放、偏移、价格上下限、十字线和拖拽状态。混用 0-based 与 1-based 是最常见的“少显示一根/多显示一根”原因。

### 均线

只支持周期 `5`、`10`、`20`：

```lua
chart:SetMAVisible(5, true)
chart:SetMAVisible(10, false)
chart:SetMAVisible(20, true)

chart:ShowMA(5)
chart:HideMA(10)
local visible = chart:IsMAVisible(5)
```

开关均线会重新计算当前视口的价格上下限，因此内部走 `SetMovingAverageVisible` 加 `UpdateView`。其他周期返回失败或 `false`；数据量不足时也画不出对应均线。

### 显示开关

| 对象 | 接口 |
| --- | --- |
| K 线柱 | `SetKLineCandleVisible` / `ShowKLineCandle` / `HideKLineCandle` / `IsKLineCandleVisible` |
| 网格与坐标轴文字 | `SetKLineGridVisible` / `ShowKLineGrid` / `HideKLineGrid` / `IsKLineGridVisible` |
| 均价线 | `SetAveragePriceVisible` / `ShowAveragePriceLine` / `HideAveragePriceLine` / `IsAveragePriceLineVisible` |
| 背景图 | `SetBGVisible` / `ShowBG` / `HideBG` / `IsBGVisible` |
| 十字线 | `SetCrosshairEnabled` / `EnableCrosshair` / `DisableCrosshair` / `IsCrosshairEnabled` |

均价线还可以切换价格源：

```lua
chart:SetAveragePriceLineSource("AveragePrice") -- 默认，高低均价
chart:SetAveragePriceLineSource("Open")
chart:SetAveragePriceLineSource("Close")
chart:SetAveragePriceLineSource("High")
chart:SetAveragePriceLineSource("Low")
local source = chart:GetAveragePriceLineSource()
```

各开关的边界：

- 关闭 K 线柱不影响网格、坐标轴文字、均线和均价线。
- 关闭网格不影响 K 线柱和折线。
- 均价线显隐和价格源切换不改变视口价格范围，只触发绘制刷新。
- `BG` 是 UMG `Image`，不是 C++ 绘制项。`SetBGVisible(true)` 设为 `HitTestInvisible`，`false` 设为 `Collapsed`。
- 关闭十字线后，鼠标移动不再显示 `Canvas_Crosshair` 和 `Border_HoverInfo`；再次开启后，下一次有效鼠标移动恢复。

### 内置交互

`WBP_KLineChart` 已内置滚轮缩放、拖拽平移和悬停十字线，业务侧通常只需调用数据、区间、显示开关和均线接口。

## 美术配置

`WBP_KLineChart` 的样式参数位于 Details 的 `Chart Style` 与 `Chart Style | Axis`。修改 Widget 蓝图默认值会影响所有实例；修改父界面中的实例只影响当前实例。

### 颜色与线宽

| 参数 | 分类 | 默认值 | 作用 |
| --- | --- | --- | --- |
| `BullColor` | Chart Style | Green | 阳线，`Close >= Open` |
| `BearColor` | Chart Style | Red | 阴线，`Close < Open` |
| `ColorMA5` | Chart Style | Yellow | MA5 颜色 |
| `ColorMA10` | Chart Style | Cyan | MA10 颜色 |
| `ColorMA20` | Chart Style | Pink / Magenta | MA20 颜色 |
| `ColorAveragePriceLine` | Chart Style | Orange | 均价线颜色 |
| `ShadowLineWidth` | Chart Style | `1.5` | 影线宽度，最小 `0.1` |
| `CandleSpacingRatio` | Chart Style | `0.2` | 柱间距比例，范围 `0.0~0.95` |
| `MALineThickness` | Chart Style | `1.5` | MA 与均价线线宽，最小 `0.1` |

### 坐标轴、网格与文字

| 参数 | 分类 | 默认值 | 作用 |
| --- | --- | --- | --- |
| `AxisFont` | Chart Style \| Axis | 默认字体 | 坐标轴字体与字号 |
| `AxisTextColor` | Chart Style \| Axis | 灰色 | 坐标轴文字颜色 |
| `AxisTextPadding` | Chart Style \| Axis | `5.0` | 文字边距 |
| `GridLineColor` | Chart Style \| Axis | 白色，Alpha `0.08` | 网格线颜色 |
| `GridLineThickness` | Chart Style \| Axis | `1.0` | 网格线宽度 |
| `YAxisTickCount` | Chart Style \| Axis | `5` | Y 轴刻度数，最小 `1` |
| `XAxisTickCount` | Chart Style \| Axis | `5` | X 轴刻度数，最小 `1` |

### 默认开关与背景

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `bShowCandle` | `true` | 默认绘制 K 线柱 |
| `bShowMA5` / `bShowMA10` / `bShowMA20` | `true` | 默认绘制均线 |
| `bShowAveragePriceLine` | `true` | 默认绘制均价线 |
| `bShowGridLine` | `true` | 默认绘制网格和坐标轴文字 |

背景由 UMG `Image` 成员 `BG` 承载。选中 `BG` 后修改 `Brush`、`Color and Opacity` / `Tint`。纯色背景可用白色或纯色贴图配合 Tint。配色时同时检查 `BG`、`GridLineColor`、`AxisTextColor` 三者对比度，并确保阳线、阴线、各条均线和均价线之间有足够区分。

## NativePaint 重绘与性能

### 重绘触发点

| 接口 | 场景 | 说明 |
| --- | --- | --- |
| `SetStockData` | 设置全量数据 | 计算均价和 MA 后刷新 |
| `UpdateView` | 更新可视区间与价格范围 | 缩放、拖拽、设置显示区间都会走这里 |
| `SetMovingAverageVisible` | 开关 MA | 状态变化才刷新，不变时早退 |
| `SetCandleVisible` | 开关 K 线柱 | 状态变化才刷新 |
| `SetAveragePriceLineVisible` | 开关均价线 | 状态变化才刷新 |
| `SetAveragePriceLineSource` | 切换均价线价格源 | 状态变化才刷新 |
| `SetGridLineVisible` | 开关网格与坐标轴文字 | 触发绘制刷新 |

`SetCrosshairEnabled` 和 `SetBGVisible` 走 UMG 自身的可见性刷新，不触发 K 线的 `NativePaint`。

### 单次绘制消耗

一次有效绘制会：

1. 计算画布尺寸、可视数量、柱宽、线宽和字体。
2. 绘制 Y 轴横向网格线与价格文字。
3. 绘制 X 轴竖向网格线与时间文字。
4. 遍历当前可视 K 线，绘制影线和实体柱。
5. 收集 MA5 / MA10 / MA20 与均价线的折线点。
6. 用 `MakeLines` 绘制各条折线。

复杂度近似为 `O(N + XAxisTickCount + YAxisTickCount)`，其中 `N` 是当前可视 K 线数量。它只遍历可视区间，不遍历全部历史数据。

### 主要风险与优化

- **可视根数过大**：`MakeBox` 与 `MakeLines` 的元素数量随 N 增长。控制默认 `ZoomLevel`，限制 `MaxZoomLevel`，超长周期做抽样或分级聚合。
- **频繁全量刷新**：`SetKLineData` 会重建 Lua 表、重算均线、构造 `TArray<FStockNode>`、调用 `SetStockData` 并刷新。只应在数据源变化时调用，不要每帧刷新。
- **拖拽频率**：当前累计拖拽距离 `DragAccumX` 超过半个柱宽才换算成索引偏移，避免每个鼠标像素都重绘。这是重要的性能保护。
- **鼠标移动**：十字线用 UMG 的 `SetRenderTranslation` 更新，hover 文本只在 `hoverIndex0` 变化时更新。不要在 `OnMouseMove` 中加入额外重逻辑或高频日志。
- **重复失效**：多个显隐接口在状态不变时直接返回，避免重复 `Invalidate(Paint)`。新增开关也应保持这个约定。
- **折线开销**：均价线每条数据多一次 `(High + Low) * 0.5`，绘制时按价格源取点。整体仍是 `O(N)`，但需要临时降负载时可隐藏均价线和各条 MA。

适合的场景是中等可视数量、常规缩放拖拽、低频全量刷新和中低频区间切换。不适合每帧 `SetKLineData`、一屏大量 K 线同时打开所有折线、或在鼠标移动中堆业务逻辑。

## 调用顺序与排查

推荐的初始化顺序：

```lua
chart:SetKLineData(kLineData)
chart:SetVisibleDayRange(1, math.min(30, #kLineData))
chart:SetMAVisible(5, true)
chart:SetMAVisible(10, true)
chart:SetMAVisible(20, false)
```

不推荐业务层直接调用底层 `UpdateView` 或 `SetStockData`，否则容易造成 Lua 侧视口状态与 C++ 绘制状态不同步。

| 现象 | 检查点 |
| --- | --- |
| 图表没有显示 | 是否调用 `SetKLineData`，数据是否为空 |
| 区间设置无效 | 是否先设数据再设区间；使用 0-based 还是 1-based |
| 均线不显示 | 周期是否只传 `5/10/20`，数据量是否足够 |
| 显示范围差一根 | 是否混用了 `SetVisibleIndexRange` 与 `SetVisibleDayRange` |
| 缩放卡顿 | 默认可视根数、`MaxZoomLevel` 是否过大 |
| 拖拽卡顿 | 是否在鼠标事件里追加了重逻辑 |
| 网页 K 线空白 | CEF 容器尺寸、`resize` 兜底、HTML 是否加载完成 |
| Web 数据错位 | 二维数组顺序是否为日期、开、收、低、高 |

## 检查清单

- [ ] 明确当前界面使用 Web 方案还是原生 `WBP_KLineChart`。
- [ ] Web 方案的数据顺序为日期、开、收、低、高。
- [ ] Web 方案在 `bWebLoaded` 为 true 后再推送数据。
- [ ] 原生数据字段至少包含时间与 OHLC。
- [ ] 先 `SetKLineData`，再设置可视区间和均线。
- [ ] 区间索引的 0-based / 1-based 语义没有混用。
- [ ] 只支持 MA5、MA10、MA20。
- [ ] 样式参数在正确的 `Chart Style` 分类下修改。
- [ ] 背景 `BG` 与网格、文字颜色有足够对比度。
- [ ] 数据只在源变化时全量刷新。
- [ ] 默认缩放与最大缩放有上限。
- [ ] 鼠标移动事件中没有额外重逻辑。
- [ ] 排查时区分“数据错误”“视口错误”和“绘制未刷新”。

## 相关章节

- [4.7 WebWidget 跨端通信](07-WebWidget跨端通信.md)：Web 方案的 `CallJS`、`bWebLoaded` 与 HTML 规范。
- [绘制层级与NativePaint](../03-UMG与Slate基础/07-绘制层级与NativePaint.md)：`NativePaint` 的绘制时机与失效机制。

## 来源

- `UI/KLineChart/KLineChart开发指南.md`
  - 第 1~3 节：WebBrowser/ECharts 架构、HTML 接口、Lua `UpdateChart`
  - 第 4 节：数据格式、调用示例与注意事项
- `KLineChart开发指南.txt`
  - 与上述 Markdown 基本一致，用于核对 Web 方案数据链路
- `UI/KLineChart/KLineChartWidget使用指南.md`
  - 第 2~9 节：原生 Widget 数据结构、区间、均线、显示开关、调用顺序
  - 第 10 节：排查建议
- `UI/KLineChart/KLineChart美术配置指南.md`
  - 第 2~8 节：蓝图样式、颜色、字体、背景与参数默认值
- `美术同学如何配置k线图颜色.txt`
  - 与美术配置指南重复，用于核对参数表
- `UI/KLineChart/KLineChartSlate重绘机制与性能分析.md`
  - 第 2~5 节：重绘触发点、`NativePaint` 消耗与风险
  - 第 6~8 节：均价线开销、性能结论与优化方向

# K 线图 Widget 使用指南

本文档面向业务开发同事，说明如何在 Lua/UMG 中使用项目内的原生 K 线图 Widget、如何设置当前显示区间，以及如何控制均线显示。

## 1. 相关文件

| 类型 | 路径 | 说明 |
| --- | --- | --- |
| Lua 控制层 | `Content/Script/System/UI/KChart/WBP_KLineChart.lua` | 业务侧主要调用这里的接口 |
| C++ 原生绘制 | `Source/GoldenCity/Public/KLineChartWidget.h` | 定义 `UKLineChartWidget` 和 `FStockNode` |
| C++ 绘制实现 | `Source/GoldenCity/Private/KLineChartWidget.cpp` | 负责实际 K 线、均线、坐标轴绘制 |

业务代码通常只需要拿到 `WBP_KLineChart` 实例，然后调用 Lua 接口，不建议直接调用底层 `UpdateView`，否则容易造成 Lua 侧视口状态不同步。

## 2. 数据结构

调用 `SetKLineData(data)` 时，`data` 是 Lua 数组，每一项代表一根 K 线。

支持字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `Timestamp` / `timestamp` / `Time` / `time` | number | 时间戳或业务时间值 |
| `Open` / `open` | number | 开盘价 |
| `High` / `high` | number | 最高价 |
| `Low` / `low` | number | 最低价 |
| `Close` / `close` | number | 收盘价 |

示例：

```lua
local kLineData = {
    { Timestamp = 1715616000, Open = 100.0, High = 108.0, Low = 96.0, Close = 105.0 },
    { Timestamp = 1715702400, Open = 105.0, High = 112.0, Low = 101.0, Close = 109.0 },
    { Timestamp = 1715788800, Open = 109.0, High = 115.0, Low = 106.0, Close = 111.0 },
}
```

> 均线数据不需要业务侧传入。当前 Lua 层会基于 `Close` 自动计算 `MA5`、`MA10`、`MA20`。

## 3. 初始化/刷新 K 线数据

接口：

```lua
chart:SetKLineData(data)
```

说明：

- 只在数据源变化时调用，例如打开界面、切换股票、收到全量刷新数据。
- 交互过程中不要频繁重复传全量数据。
- 调用后会自动刷新图表，并默认显示最新一段数据。

示例：

```lua
function M:RefreshKLineChart()
    local chart = self.WBP_KLineChart
    if not chart or not chart.SetKLineData then
        return
    end

    local kLineData = {
        { Timestamp = 1715616000, Open = 100, High = 108, Low = 96, Close = 105 },
        { Timestamp = 1715702400, Open = 105, High = 112, Low = 101, Close = 109 },
        { Timestamp = 1715788800, Open = 109, High = 115, Low = 106, Close = 111 },
    }

    chart:SetKLineData(kLineData)
end
```

## 4. 控制当前显示区间

### 4.1 使用 0-based 索引：`SetVisibleIndexRange`

接口：

```lua
local ok = chart:SetVisibleIndexRange(startIndex0, endIndex0)
```

说明：

- `startIndex0`、`endIndex0` 是 **0-based** 索引。
- 区间首尾都包含。
- 传反会自动交换。
- 超出数据范围会自动 clamp。
- 返回 `true` 表示设置成功，返回 `false` 通常表示当前没有数据。
- 调用后会同步缩放、偏移、最高价、最低价、十字线和拖拽状态。

示例：显示第 21 根到第 61 根 K 线：

```lua
local chart = self.WBP_KLineChart
if chart and chart.SetVisibleIndexRange then
    chart:SetVisibleIndexRange(20, 60)
end
```

示例：显示最近 30 根 K 线：

```lua
local chart = self.WBP_KLineChart
local count = #kLineData
if chart and chart.SetVisibleIndexRange and count > 0 then
    local endIndex0 = count - 1
    local startIndex0 = math.max(0, endIndex0 - 30 + 1)
    chart:SetVisibleIndexRange(startIndex0, endIndex0)
end
```

### 4.2 使用 1-based 天索引：`SetVisibleDayRange`

接口：

```lua
local ok = chart:SetVisibleDayRange(startIndex1, endIndex1)
```

说明：

- `startIndex1`、`endIndex1` 是 **1-based** 索引，和 Lua 数组下标一致。
- 区间首尾都包含。
- 内部会转换为 `SetVisibleIndexRange(startIndex1 - 1, endIndex1 - 1)`。

示例：显示 Lua 表里的第 1 条到第 30 条：

```lua
local chart = self.WBP_KLineChart
if chart and chart.SetVisibleDayRange then
    chart:SetVisibleDayRange(1, 30)
end
```

示例：显示最近 7 天：

```lua
local chart = self.WBP_KLineChart
local count = #kLineData
if chart and chart.SetVisibleDayRange and count > 0 then
    local startDay = math.max(1, count - 7 + 1)
    chart:SetVisibleDayRange(startDay, count)
end
```

## 5. 均线显示控制

当前支持的均线周期：`5`、`10`、`20`。

### 5.1 设置指定均线显示状态

```lua
local ok = chart:SetMAVisible(period, visible)
```

示例：

```lua
local chart = self.WBP_KLineChart
if chart and chart.SetMAVisible then
    chart:SetMAVisible(5, true)    -- 显示 MA5
    chart:SetMAVisible(10, false)  -- 隐藏 MA10
    chart:SetMAVisible(20, true)   -- 显示 MA20
end
```

### 5.2 快捷接口

```lua
chart:ShowMA(period)
chart:HideMA(period)
```

示例：

```lua
local chart = self.WBP_KLineChart
if chart then
    chart:ShowMA(5)
    chart:HideMA(10)
    chart:ShowMA(20)
end
```

### 5.3 查询均线是否显示

```lua
local visible = chart:IsMAVisible(period)
```

示例：

```lua
local chart = self.WBP_KLineChart
if chart and chart.IsMAVisible then
    local isMA5Visible = chart:IsMAVisible(5)
    print("MA5 visible:", isMA5Visible)
end
```

注意：

- 只支持 `5`、`10`、`20`，其他周期会返回失败或 `false`。
- 开关均线后会自动刷新当前视口，并重新计算可视范围内价格上下限。

## 6. K 线柱、网格线、均价线、背景和十字线显示控制

### 6.1 K 线柱显示控制

```lua
chart:SetKLineCandleVisible(true)   -- 显示K线柱
chart:SetKLineCandleVisible(false)  -- 隐藏K线柱
chart:ShowKLineCandle()
chart:HideKLineCandle()
local visible = chart:IsKLineCandleVisible()
```

说明：

- 关闭后不绘制每根 K 线的影线和实体柱。
- 关闭 K 线柱不会影响网格、坐标轴文字、MA 均线和均价线绘制。
- 底层对应 C++ 接口为 `SetCandleVisible(bool bVisible)`。

### 6.2 均价线显示和价格源控制

均价线使用和 MA 均线相同的 Slate 折线方式绘制，默认价格源为 `AveragePrice`（每根 K 线的 `(High + Low) / 2`）。也可以切换为 `Open`、`Close`、`High`、`Low`。

```lua
chart:SetAveragePriceVisible(true)   -- 显示均价线
chart:SetAveragePriceVisible(false)  -- 隐藏均价线
chart:ShowAveragePriceLine()
chart:HideAveragePriceLine()
local visible = chart:IsAveragePriceLineVisible()

chart:SetAveragePriceLineSource("AveragePrice") -- 均价
chart:SetAveragePriceLineSource("Open")         -- 开盘价
chart:SetAveragePriceLineSource("Close")        -- 收盘价
chart:SetAveragePriceLineSource("High")         -- 最高价
chart:SetAveragePriceLineSource("Low")          -- 最低价
local source = chart:GetAveragePriceLineSource()
```

说明：

- 均价线颜色可在蓝图编辑器中配置 `ColorAveragePriceLine`。
- 均价线显隐和价格源切换不改变视口价格范围，只触发绘制刷新。
- 底层对应 C++ 接口为 `SetAveragePriceLineVisible(bool bVisible)`、`SetAveragePriceLineSource(EKLineAveragePriceLineSource InSource)` 和 `SetAveragePriceLineSourceByName(const FString& InSourceName)`。

### 6.3 网格线显示控制

网格线颜色由蓝图参数 `GridLineColor` 控制，线宽由 `GridLineThickness` 控制。

```lua
chart:SetKLineGridVisible(true)   -- 显示网格线
chart:SetKLineGridVisible(false)  -- 隐藏网格线
chart:ShowKLineGrid()
chart:HideKLineGrid()
local visible = chart:IsKLineGridVisible()
```

说明：

- 关闭后不绘制横向价格网格线、竖向时间网格线，以及对应的价格/时间坐标轴文字。
- 关闭网格线不会影响 K 线柱、MA 均线和均价线绘制。
- 底层对应 C++ 接口为 `SetGridLineVisible(bool bVisible)`。

### 6.4 背景图显示控制

`WBP_KLineChart` 的背景图成员名为 `BG`，类型是 UMG `Image`。

```lua
chart:SetBGVisible(true)   -- 显示BG
chart:SetBGVisible(false)  -- 隐藏BG
chart:ShowBG()
chart:HideBG()
local visible = chart:IsBGVisible()
```

说明：

- `SetBGVisible(true)` 会把 `BG` 设置为 `HitTestInvisible`。
- `SetBGVisible(false)` 会把 `BG` 设置为 `Collapsed`。
- 背景图颜色、透明度、贴图请在 UMG Designer 中选中 `BG` 后修改。

### 6.5 十字线和 HoverInfo 显示控制

```lua
chart:SetCrosshairEnabled(true)   -- 允许鼠标悬停时显示十字线和 HoverInfo
chart:SetCrosshairEnabled(false)  -- 禁用并立即隐藏十字线和 HoverInfo
chart:EnableCrosshair()
chart:DisableCrosshair()
local enabled = chart:IsCrosshairEnabled()
```

说明：

- 关闭后，鼠标移动不会显示 `Canvas_Crosshair` 和 `Border_HoverInfo`。
- 再次开启后，会在下一次有效鼠标移动时恢复跟随显示。

## 7. 常用组合示例

### 示例 1：打开界面后加载数据，并显示最近 30 天

```lua
function M:OnOpen(Data)
    local chart = self.WBP_KLineChart
    if not chart then
        return
    end

    local kLineData = Data and Data.KLineData or {}
    chart:SetKLineData(kLineData)

    local count = #kLineData
    if count > 0 then
        local startDay = math.max(1, count - 30 + 1)
        chart:SetVisibleDayRange(startDay, count)
    end
end
```

### 示例 2：切换均线组合

```lua
function M:SetKLineMASimpleMode()
    local chart = self.WBP_KLineChart
    if not chart then
        return
    end

    chart:ShowMA(5)
    chart:HideMA(10)
    chart:HideMA(20)
end

function M:SetKLineMAFullMode()
    local chart = self.WBP_KLineChart
    if not chart then
        return
    end

    chart:ShowMA(5)
    chart:ShowMA(10)
    chart:ShowMA(20)
end
```

### 示例 3：根据按钮切换不同显示区间

```lua
function M:ShowRecent7Days()
    self:_ShowRecentDays(7)
end

function M:ShowRecent30Days()
    self:_ShowRecentDays(30)
end

function M:_ShowRecentDays(dayCount)
    local chart = self.WBP_KLineChart
    local data = self.KLineData or {}
    local count = #data
    if not chart or count <= 0 then
        return
    end

    local startDay = math.max(1, count - dayCount + 1)
    chart:SetVisibleDayRange(startDay, count)
end
```

## 8. 内置交互能力

`WBP_KLineChart` 已内置以下交互：

- 鼠标滚轮缩放。
- 鼠标拖拽左右平移。
- 鼠标悬停显示十字线和当前 K 线信息，可通过 `SetCrosshairEnabled(false)` 关闭。

业务侧一般不需要自己处理这些交互，只需要调用数据、区间、显示开关和均线接口。

## 9. 推荐调用顺序

推荐：

```lua
chart:SetKLineData(kLineData)
chart:SetVisibleDayRange(1, math.min(30, #kLineData))
chart:SetMAVisible(5, true)
chart:SetMAVisible(10, true)
chart:SetMAVisible(20, false)
```

不推荐：

```lua
-- 不推荐业务层直接调用底层接口，容易导致 Lua 侧状态不同步
chart:UpdateView(startIndex, endIndex, maxPrice, minPrice)
chart:SetStockData(nativeStockArray)
```

## 10. 排查建议

| 现象 | 检查点 |
| --- | --- |
| 图表没有显示 | 确认已调用 `SetKLineData`，且数据数组不为空 |
| 区间设置无效 | 确认先设置数据，再调用 `SetVisibleIndexRange` / `SetVisibleDayRange` |
| 均线不显示 | 确认周期只传 `5`、`10`、`20`，并且数据量足够计算该周期均线 |
| 显示范围不是预期 | 确认使用的是 `0-based` 的 `SetVisibleIndexRange` 还是 `1-based` 的 `SetVisibleDayRange` |

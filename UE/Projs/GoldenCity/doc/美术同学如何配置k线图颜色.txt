# K 线图美术配置指南

本文面向美术同学，说明如何在蓝图 Editor / UMG Designer 中配置 `WBP_KLineChart` 的颜色、字体、字体颜色、背景图，以及当前所有可在编辑器中配置的 K 线图参数。

## 1. 相关资源

| 对象 | 路径 / 名称 | 说明 |
| --- | --- | --- |
| Widget 蓝图 | `WBP_KLineChart` | K 线图 UI 蓝图 |
| Lua 控制层 | `Content/Script/System/UI/KChart/WBP_KLineChart.lua` | 运行时接口和交互逻辑 |
| 原生绘制类 | `UKLineChartWidget` | 负责绘制 K 线、网格、文字、均线、均价线 |
| 背景图成员 | `BG` | UMG `Image` 类型，负责背景显示 |

## 2. 在蓝图 Editor 中修改 K 线绘制参数

### 2.1 修改 Widget 蓝图默认样式

1. 打开 `WBP_KLineChart`。
2. 进入 `Designer`。
3. 选中 `WBP_KLineChart` 自身，或选中继承自 `UKLineChartWidget` 的 K 线图 Widget 根节点。
4. 在右侧 `Details` 面板中找到：
   - `Chart Style`
   - `Chart Style | Axis`
5. 修改颜色、字体、线宽、刻度数量等参数。
6. 保存蓝图。

### 2.2 修改某个界面里的 Widget 实例样式

如果其他 UMG 界面中放置了一个 `WBP_KLineChart` 实例：

1. 打开包含 K 线图的父级 Widget 蓝图。
2. 在 `Hierarchy` 中选中该 `WBP_KLineChart` 实例。
3. 在 `Details` 面板中修改 `Chart Style` / `Chart Style | Axis` 参数。
4. 该修改只影响当前 Widget 实例。

## 3. K 线图绘制颜色配置

| 参数名 | 所在分类 | 作用 | 建议 |
| --- | --- | --- | --- |
| `BullColor` | `Chart Style` | 阳线颜色，`Close >= Open` 时使用 | 常用绿色或上涨色 |
| `BearColor` | `Chart Style` | 阴线颜色，`Close < Open` 时使用 | 常用红色或下跌色 |
| `ColorMA5` | `Chart Style` | MA5 均线颜色 | 与其他线保持区分 |
| `ColorMA10` | `Chart Style` | MA10 均线颜色 | 与其他线保持区分 |
| `ColorMA20` | `Chart Style` | MA20 均线颜色 | 与其他线保持区分 |
| `ColorAveragePriceLine` | `Chart Style` | 均价线颜色，可用于均价/开盘/收盘/最高/最低价格源折线 | 建议使用和 MA 线不同的高识别度颜色 |
| `GridLineColor` | `Chart Style | Axis` | 背景刻度网格线颜色 | 建议使用低 Alpha，避免抢视觉焦点 |
| `AxisTextColor` | `Chart Style | Axis` | 坐标轴价格、时间文字颜色 | 需要保证在背景上清晰可读 |

## 4. 字体和字体颜色配置

| 参数名 | 所在分类 | 作用 |
| --- | --- | --- |
| `AxisFont` | `Chart Style | Axis` | 坐标轴文字字体，包括字体资源、字号等 |
| `AxisTextColor` | `Chart Style | Axis` | 坐标轴文字颜色 |
| `AxisTextPadding` | `Chart Style | Axis` | 坐标轴文字边距 |

配置建议：

- `AxisFont` 控制价格刻度和时间刻度文字。
- 字号不要过大，否则可能遮挡 K 线区域。
- `AxisTextColor` 需要和 `BG` 背景、`GridLineColor` 区分开。
- 如果背景较亮，建议文字颜色偏深；如果背景较暗，建议文字颜色偏亮。

## 5. 背景颜色和背景图修改

背景不是 C++ 直接绘制的，而是 `WBP_KLineChart` 蓝图中的 UMG 图片控件。

| 成员名 | 类型 | 用途 |
| --- | --- | --- |
| `BG` | `Image` | K 线图背景图 / 背景色 |

修改方式：

1. 打开 `WBP_KLineChart`。
2. 在 `Hierarchy` 中选中 `BG`。
3. 在 `Details` 面板中找到 `Appearance`。
4. 修改：
   - `Brush`：更换背景图资源。
   - `Color and Opacity` / `Tint`：修改背景颜色和透明度。
5. 保存蓝图。

注意：

- 如果只需要纯色背景，可以让 `BG` 使用白色或纯色贴图，再通过 `Color and Opacity` 调整颜色。
- `BG` 是 `Image` 类型，不是 C++ 绘制项。
- 运行时可通过 Lua 接口控制背景显示隐藏：`SetBGVisible`、`ShowBG`、`HideBG`。

## 6. 所有可在蓝图 Editor 中配置的参数

### 6.1 K 线和均线样式

| 参数名 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `BullColor` | `FLinearColor` | Green | 阳线颜色 |
| `BearColor` | `FLinearColor` | Red | 阴线颜色 |
| `ShadowLineWidth` | `float` | `1.5` | K 线影线宽度，最小 `0.1` |
| `CandleSpacingRatio` | `float` | `0.2` | K 线柱间距比例，范围 `0.0` 到 `0.95` |
| `ColorMA5` | `FLinearColor` | Yellow | MA5 均线颜色 |
| `ColorMA10` | `FLinearColor` | Cyan | MA10 均线颜色 |
| `ColorMA20` | `FLinearColor` | Pink / Magenta | MA20 均线颜色 |
| `ColorAveragePriceLine` | `FLinearColor` | Orange | 均价线颜色 |
| `AveragePriceLineSource` | `EKLineAveragePriceLineSource` | `AveragePrice` | 均价线价格源，可选 `AveragePrice` / `Open` / `Close` / `High` / `Low` |
| `MALineThickness` | `float` | `1.5` | MA 均线和均价线线宽，最小 `0.1` |

### 6.2 坐标轴、网格和文字样式

| 参数名 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `AxisFont` | `FSlateFontInfo` | 默认字体 | 坐标轴文字字体 |
| `GridLineColor` | `FLinearColor` | 白色，Alpha `0.08` | 背景刻度网格线颜色 |
| `AxisTextColor` | `FLinearColor` | 灰色 | 坐标轴文字颜色 |
| `YAxisTickCount` | `int32` | `5` | Y 轴价格刻度数量，最小 `1` |
| `XAxisTickCount` | `int32` | `5` | X 轴时间刻度数量，最小 `1` |
| `GridLineThickness` | `float` | `1.0` | 网格线宽度，最小 `0.1` |
| `AxisTextPadding` | `float` | `5.0` | 坐标轴文字边距，最小 `0.0` |

### 6.3 默认显示开关

| 参数名 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `bShowCandle` | `bool` | `true` | 是否默认绘制 K 线柱 |
| `bShowMA5` | `bool` | `true` | 是否默认绘制 MA5 |
| `bShowMA10` | `bool` | `true` | 是否默认绘制 MA10 |
| `bShowMA20` | `bool` | `true` | 是否默认绘制 MA20 |
| `bShowAveragePriceLine` | `bool` | `true` | 是否默认绘制均价线 |
| `bShowGridLine` | `bool` | `true` | 是否默认绘制网格线和坐标轴文字 |

## 7. 运行时开关接口说明

这些接口通常由策划或程序在 Lua 中调用，美术只需要知道它们会影响最终显示效果。

| 接口 | 作用 |
| --- | --- |
| `SetBGVisible(true/false)` | 显示或隐藏背景图 `BG` |
| `ShowBG()` / `HideBG()` | 背景图显示隐藏快捷接口 |
| `SetKLineCandleVisible(true/false)` | 显示或隐藏 K 线柱 |
| `ShowKLineCandle()` / `HideKLineCandle()` | K 线柱显示隐藏快捷接口 |
| `SetKLineGridVisible(true/false)` | 显示或隐藏背景刻度网格线及坐标轴文字 |
| `ShowKLineGrid()` / `HideKLineGrid()` | 背景刻度网格线及坐标轴文字显示隐藏快捷接口 |
| `SetAveragePriceVisible(true/false)` | 显示或隐藏均价线 |
| `ShowAveragePriceLine()` / `HideAveragePriceLine()` | 均价线显示隐藏快捷接口 |
| `SetAveragePriceLineSource(source)` | 切换均价线价格源：`AveragePrice` / `Open` / `Close` / `High` / `Low` |
| `SetCrosshairEnabled(true/false)` | 显示或禁用鼠标跟随十字线和 `Border_HoverInfo` |
| `SetMAVisible(period, true/false)` | 显示或隐藏 MA5 / MA10 / MA20 |

## 8. 配色检查建议

- `BG` 背景、`GridLineColor`、`AxisTextColor` 三者需要同时检查，避免文字或网格看不清。
- `BullColor`、`BearColor`、`ColorAveragePriceLine`、`ColorMA5`、`ColorMA10`、`ColorMA20` 应有足够差异。
-
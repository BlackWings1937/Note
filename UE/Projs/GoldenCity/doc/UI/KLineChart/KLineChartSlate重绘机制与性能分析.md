# K 线图 Slate 重绘机制与性能分析

本文分析当前 `WBP_KLineChart` / `UKLineChartWidget` 的 Slate 重绘触发机制，以及从性能消耗角度需要关注的点。

## 1. 当前实现结构

| 层级 | 文件 | 职责 |
| --- | --- | --- |
| Lua 控制层 | `Content/Script/System/UI/KChart/WBP_KLineChart.lua` | 数据缓存、视口计算、缩放拖拽、十字线、运行时开关 |
| C++ 绘制层 | `Source/GoldenCity/Private/KLineChartWidget.cpp` | `NativePaint` 中绘制网格、文字、K 线柱、MA 均线、均价线 |
| C++ 数据结构 | `Source/GoldenCity/Public/KLineChartWidget.h` | `FStockNode`、样式参数、蓝图可配置字段和绘制开关 |

核心原则：

- Lua 不直接画 K 线，只负责算当前应该显示哪些数据。
- C++ 在 `NativePaint` 中执行 Slate 绘制。
- 刷新绘制通过 `Invalidate(EInvalidateWidgetReason::Paint)` 触发。

## 2. Slate 重绘触发点

当前 C++ 层会在以下接口中触发 `Paint` 级别失效：

| 接口 | 触发场景 | 是否改变布局 | 说明 |
| --- | --- | --- | --- |
| `SetStockData` | 设置全量 K 线数据 | 否 | 计算均价、MA5、MA10、MA20 后触发绘制刷新 |
| `UpdateView` | 更新当前可视区间和价格范围 | 否 | 缩放、拖拽、设置显示区间都会走这里 |
| `SetMovingAverageVisible` | 开关 MA5 / MA10 / MA20 | 否 | 状态变化时触发绘制刷新；状态不变会早退 |
| `SetCandleVisible` | 开关 K 线柱 | 否 | 状态变化时触发绘制刷新；状态不变会早退 |
| `SetAveragePriceLineVisible` | 开关均价线 | 否 | 状态变化时触发绘制刷新；状态不变会早退 |
| `SetAveragePriceLineSource` / `SetAveragePriceLineSourceByName` | 切换均价线价格源 | 否 | 状态变化时触发绘制刷新；状态不变会早退 |

这些接口使用的是 `EInvalidateWidgetReason::Paint`，只表示绘制内容需要刷新，不主动要求重新布局。

## 3. Lua 侧会间接触发重绘的操作

| Lua 操作 | 内部行为 | 重绘来源 |
| --- | --- | --- |
| `SetKLineData(data)` | 归一化数据、重建均线、传给 Native、同步开关、更新视口 | `SetStockData` + `UpdateView`，以及状态变化时的显隐接口 |
| `SetVisibleIndexRange` / `SetVisibleDayRange` | 修改可视区间、重新计算价格范围 | `UpdateView` |
| 鼠标滚轮缩放 | 修改 `ZoomLevel` 和 `ViewOffsetIndex` | `UpdateView` |
| 鼠标拖拽平移 | 当拖拽累计距离超过半个柱宽时更新偏移 | `UpdateView` |
| `SetMAVisible` | 修改 MA 显示状态并重新计算视口价格范围 | `SetMovingAverageVisible` + `UpdateView` |
| `SetKLineCandleVisible` | 修改 K 线柱显示状态 | `SetCandleVisible` |
| `SetAveragePriceVisible` | 修改均价线显示状态 | `SetAveragePriceLineVisible` |
| `SetAveragePriceLineSource` | 修改均价线价格源 | `SetAveragePriceLineSourceByName` |
| `SetKLineGridVisible` | 修改背景刻度网格线及坐标轴文字显示状态 | `SetGridLineVisible` |
| `SetCrosshairEnabled` | 修改鼠标跟随十字线和 HoverInfo 是否可显示 | UMG 自身可见性刷新，不走 K 线 `NativePaint` |
| `SetBGVisible` | 修改 UMG Image `BG` 的可见性 | UMG 自身可见性刷新，不走 K 线 `NativePaint` |

## 4. `NativePaint` 每次绘制的主要消耗

一次有效绘制会按当前可视区间执行以下工作：

1. 计算画布尺寸、可视数量、柱宽、线宽、字体。
2. 如果 `bShowGridLine == true`，绘制 Y 轴横向网格线和价格文字。
3. 如果 `bShowGridLine == true`，绘制 X 轴竖向网格线和时间文字。
4. 遍历当前可视 K 线：
   - 如果 `bShowCandle == true`，绘制影线和实体柱。
   - 收集 MA5 / MA10 / MA20 折线点。
   - 如果 `bShowAveragePriceLine == true`，收集均价线折线点。
5. 用 `MakeLines` 绘制均价线和 MA 均线。

复杂度近似为：

- K 线柱绘制：\(O(N)\)，`N` 是当前可视 K 线数量。
- 均线点收集：\(O(N)\)。
- 坐标轴网格：\(O(XAxisTickCount + YAxisTickCount)\)。
- 总体：\(O(N + XAxisTickCount + YAxisTickCount)\)。

## 5. 主要性能风险点

### 5.1 可视 K 线数量过大

`NativePaint` 只遍历当前可视区间，不遍历全部历史数据。因此性能主要取决于当前 `ZoomLevel` / 可视根数。

风险：

- 可视根数越多，`MakeBox` 和 `MakeLines` 的元素数量越多。
- 如果一次显示几百到上千根 K 线，Slate 绘制元素会明显增加。

建议：

- 控制默认 `ZoomLevel`，避免首屏显示过多根。
- `MaxZoomLevel` 不宜无限制放大。
- 如果需要展示超长周期，优先做数据抽样或分级聚合。

### 5.2 频繁调用 `SetKLineData`

`SetKLineData` 是全量数据刷新接口，会：

- 重建 Lua 数据表。
- 重新计算 MA5 / MA10 / MA20。
- 构造 `UE.TArray(UE.FStockNode)`。
- 调用 Native `SetStockData`。
- 更新视口并触发绘制。

建议：

- 只在数据源变化、切换标的、打开界面时调用。
- 拖拽、缩放、切换可视区间不要重复调用 `SetKLineData`。
- 高频行情增量更新如有需求，建议后续增加增量接口，不要每帧全量刷新。

### 5.3 鼠标拖拽触发频率

当前拖拽不是每个鼠标移动像素都刷新图表，而是：

- 累计拖拽距离 `DragAccumX`。
- 当累计距离超过 `slotWidth * 0.5` 时，才换算成 K 线索引偏移。
- 偏移变化后才调用 `UpdateChartParams` / `UpdateView`。

这个机制可以降低拖拽时的重绘频率，是当前实现中比较重要的性能保护。

### 5.4 鼠标悬停十字线刷新

鼠标移动时会更新十字线和浮层：

- 十字线位置使用 UMG 控件的 `SetRenderTranslation`。
- hover 文本只在 `hoverIndex0` 变化时才更新。
- 十字线大小只在尺寸变化时更新。

这部分通常比 K 线 `NativePaint` 成本低，但鼠标移动事件频率较高，仍需避免在 `OnMouseMove` 中加入额外重逻辑。通过 `SetCrosshairEnabled(false)` 关闭后，会跳过十字线和 HoverInfo 的跟随更新。

### 5.5 多次 `Invalidate(Paint)` 的合并

Slate 通常会在帧级别合并多个失效请求，但重复调用仍会带来状态设置和调度成本。

当前已做的优化：

- `SetMovingAverageVisible`、`SetCandleVisible`、`SetAveragePriceLineVisible`、`SetAveragePriceLineSource` 在状态不变时直接返回，不再重复 `Invalidate(Paint)`。
- `SetKLineCandleVisible` 和 `SetAveragePriceVisible` 不重新计算视口价格范围，因为它们不改变价格上下限。

仍需注意：

- `SetKLineData` 本身是重操作，不建议高频调用。
- 如果将来新增更多开关，建议同样做状态不变早退。

## 6. 均价线及价格源切换的性能影响

均价线带来的额外成本：

- `SetStockData` 中每条数据多一次 `(High + Low) * 0.5` 计算。
- `NativePaint` 中每个可视点根据 `AveragePriceLineSource` 取一次价格源，并进行判断和点收集。
- 最后多一次 `MakeLines` 绘制调用。
- 切换 `AveragePrice` / `Open` / `Close` / `High` / `Low` 只改变取值字段，不重建数据。

整体复杂度仍为 \(O(N)\)。和 K 线柱相比，均价线的额外开销较小。

如果需要临时降低绘制成本，可通过：

```lua
chart:HideAveragePriceLine()
chart:HideMA(5)
chart:HideMA(10)
chart:HideMA(20)
```

减少折线点收集和线段绘制。

## 7. 当前实现的性能结论

当前 K 线图实现适合：

- 中等规模可视 K 线数量。
- 用户拖拽、滚轮缩放的常规交互。
- 低频全量刷新和中低频视口切换。

不适合：

- 每帧调用 `SetKLineData`。
- 一屏展示大量 K 线柱并同时打开所有折线。
- 在 `OnMouseMove` 中追加大量业务逻辑或日志。

## 8. 推荐优化方向

如果后续性能压力增加，建议按优先级考虑：

1. 限制最大可视 K 线数量。
2. 对超长周期数据做抽样或聚合。
3. 增加增量数据更新接口，避免每次重建全量 `TArray`。
4. 进一步减少 `OnMouseMove` 日志输出。
5. 缓存网格线和坐标轴文字的中间结果，只有尺寸、价格范围或刻度数量变化时重算。
6. 如果 K 线非常密集，可在柱宽低于阈值时改成简化绘制模式。

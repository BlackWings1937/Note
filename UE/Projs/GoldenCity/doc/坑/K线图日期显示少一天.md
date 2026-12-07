# K 线图日期显示少一天（UTC+8 与 UTC 时区差）

## 问题现象

K 线图 X 轴下标渲染的日期比实际日期少一天（例如 `12/07` 显示成 `12/06`），而 Lua 侧的悬停提示和滑条日期显示正常。

## 根本原因

Lua 端按本地时区（UTC+8）零点生成 Unix 时间戳，而 C++ 端 `FDateTime::FromUnixTimestamp` 按 UTC（零时区）解析，8 小时时区差导致时间戳倒退回前一天的 `16:00:00`。

1. **Lua 端生成（本地时区 UTC+8）**：
   `Model/MarketModel.lua:198` 中调用 `os.time({ year = y, month = m, day = d, hour = 0 })`，按本地时区 UTC+8 的 `00:00:00` 计算时间戳（例如 `2026-12-07 00:00:00 CST` 对应 `2026-12-06 16:00:00 UTC`）。Lua 侧格式化使用 `os.date`（同样基于本地时区），因此显示正常。
2. **C++ 端解析（UTC+0）**：
   `Source/GoldenCity/UI/KLine/KLineChartWidget.cpp:386-388` 中调用 `FDateTime::FromUnixTimestamp(UnixTimestamp)` 返回的是 UTC 时间（`2026-12-06 16:00:00`），直接 `ToString(TEXT("%m/%d"))` 格式化后跨回前一天（`12/06`）。

## 解决方案

* **方案 A（推荐，仅改 Lua 免重编 C++）**：在 `Model/MarketModel.lua` 的 `_ParseDate` 中将 `hour = 0` 改为 `hour = 12`（或省略 `hour` 使用 Lua `os.time` 默认的 `hour = 12`）。正午 12 点在 UTC+8 与 UTC 均落在同一天（`12:00 CST` = `04:00 UTC`），双端渲染日期一致。
* **方案 B（改 C++）**：在 `KLineChartWidget.cpp:387` 中先通过本地时区偏移或 `localtime_s` 转换为本地时间后再格式化 `%m/%d`。

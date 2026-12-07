# 滚动数字 Text 蓝图创建指南

## 1. 组件与资产约定

Lua 已实现以下模块：

| 文件 | 职责 |
|---|---|
| `System/UI/Common/RollingNumberFormatter.lua` | 七位数字截断、千分位、小数点及字符令牌 |
| `System/UI/Common/DigitSpinAnimator.lua` | 高速匀速滚动及连续减速停靠 |
| `System/UI/Common/WBP_RollingNumberSlot.lua` | 单个数字/符号字符槽 |
| `System/UI/Common/WBP_RollingNumberText.lua` | 字符槽管理及从高位到低位的停靠调度 |

必须在以下位置创建同名 UserWidget：

```text
/Game/UI/Common/WBP_RollingNumberSlot
/Game/UI/Common/WBP_RollingNumberText
```

名称和路径不能修改，否则需要同步修改 `Config/WindowClassPath.lua` 以及父控件中的 `AddWidget("WBP_RollingNumberSlot", ...)`。

---

## 2. 创建 `WBP_RollingNumberSlot`

### 2.1 推荐控件树

```text
SizeBox_Clip                         Is Variable = true
└── VB_Moving (VerticalBox)          Is Variable = true
    ├── SizeBox_Current              Height Override = SlotHeight
    │   └── Text_Current             Is Variable = true
    └── SizeBox_Next                 Height Override = SlotHeight
        └── Text_Next                Is Variable = true
```

关键设置：

1. `SizeBox_Clip`：
   - `Width Override = 28`；运行时 Lua 会根据 `DigitWidth`、`SymbolWidth`、`MinusWidth` 更新。
   - `Height Override = 48`。
   - `Clipping = Clip to Bounds`。
2. `VB_Moving`：顶部对齐，不设置额外 Padding 和 Spacing。
3. `SizeBox_Current`、`SizeBox_Next`：
   - 高度都必须等于 `SlotHeight`。
   - 内容水平、垂直居中。
4. `Text_Current`、`Text_Next`：
   - 使用完全相同的字体、字号、颜色和行高。
   - 文本水平、垂直居中。
   - 不使用自动换行。
5. 蓝图 Class Defaults 中保持 `Tick Frequency = Auto`；子槽不实现 Tick，但父组件会调用其 Lua `Update`。

### 2.2 蓝图变量

创建以下变量：

| 变量 | 类型 | 默认值 | 说明 |
|---|---|---:|---|
| `SlotHeight` | Float | `48` | 必须与裁剪窗口及单行 SizeBox 高度一致 |
| `DigitWidth` | Float | `28` | 数字槽宽度 |
| `SymbolWidth` | Float | `14` | `,` 和 `.` 的槽宽度 |
| `MinusWidth` | Float | `18` | 负号槽宽度 |

`SlotHeight` 必须大于 0。若修改字号，应同步调整 `SlotHeight` 和两个行 SizeBox 的高度。

### 2.3 无需创建蓝图函数

不需要在蓝图中实现 `BPUpdateSlotMode` 或 `BPUpdateStyle`。

`WBP_RollingNumberSlot.lua` 已直接完成：

- 根据字符类型调用 `SizeBox_Clip:SetWidthOverride()`。
- 将 `Font` 应用到 `Text_Current`、`Text_Next`。
- 将 `Color` 转为 `FSlateColor` 后应用到两个 TextBlock。

蓝图只需要暴露本节约定的控件变量和尺寸变量。字体和颜色也可以直接固定配置在两个 TextBlock 上；只有父控件调用 `ApplyStyle()` 时，Lua 才会覆盖它们。

### 2.4 绑定 Lua

不要让“生成 Lua 文件”工具覆盖已实现的 Lua 文件。可采用以下任一方式：

1. 手动给蓝图添加 `UnLuaInterface`，实现 `GetModuleName`，返回：

```text
System.UI.Common.WBP_RollingNumberSlot
```

2. 使用项目“生成 Lua 文件”工具完成接口绑定后，立即从版本管理恢复本指南对应的 Lua 实现，只保留蓝图上的接口和 `GetModuleName`。

---

## 3. 创建 `WBP_RollingNumberText`

### 3.1 推荐控件树

```text
SizeBox_Root
└── HorizontalBox_Content            Is Variable = true
```

关键设置：

1. `SizeBox_Root` 使用固定最大宽度，避免数字长度变化导致外部布局抖动。
2. `HorizontalBox_Content`：
   - 水平对齐设为左对齐。
   - 垂直对齐设为顶部或居中。
   - 不添加子控件；运行时由 Lua 动态创建字符槽。
3. 不要给 `HorizontalBox_Content` 设置居中或右对齐，否则不符合“最高位左对齐”。
4. Class Defaults 中保持 `Tick Frequency = Auto`，父控件依赖 Lua `Tick` 驱动所有字符槽。

最大显示内容可能有 7 个数字、2 个分隔符和 1 个负号，例如：

```text
-1,234,567
-123,456.7
```

建议根宽度至少为：

```text
7 × DigitWidth + 2 × SymbolWidth + MinusWidth
```

按默认宽度计算为 `242`。如业务不显示负数，可减去 `MinusWidth`。

### 3.2 蓝图变量

创建以下变量，Lua 会在 `Setup()` 时读取：

| 变量 | 类型 | 默认值 | 说明 |
|---|---|---:|---|
| `MaxDigits` | Integer | `7` | Lua 最终仍会限制在 `1-7` |
| `CascadeDelay` | Float | `0.2` | 相邻数字位开始停靠的间隔 |
| `FastSpinDuration` | Float | `0.2` | 最高位开始停靠前的统一高速滚动时间 |
| `SettleDuration` | Float | `0.35` | 每个数字位的减速停靠时长 |
| `SpinDigitsPerSecond` | Float | `24` | 高速阶段每秒经过的数字格数 |
| `SettleMinLoops` | Integer | `1` | 每位停靠前至少追加的完整 0-9 循环数 |
| `RollFromHighestChangedDigit` | Boolean | `false` | 开启后，仅滚动最高变化数位及其右侧低位 |
| `Font` | Slate Font Info | 按项目样式 | 可选动态样式参数 |
| `Color` | Linear Color | 按项目样式 | 可选动态样式参数 |

### 3.3 绑定 Lua

给蓝图添加 `UnLuaInterface`，使 `GetModuleName` 返回：

```text
System.UI.Common.WBP_RollingNumberText
```

---

## 4. 更新 UI 配置

当前 Lua 配置已经按上述资产路径加入：

```text
WBP_RollingNumberText
WBP_RollingNumberSlot
```

蓝图创建并保存后，仍建议在 Content Browser 中右键 `/Game/UI`，执行“扫描 UserWidget”，重新生成：

```text
Content/Script/Config/WindowName.lua
Content/Script/Config/WindowClassPath.lua
```

扫描完成后确认 `WindowClassPath.lua` 中仍为：

```text
/Game/UI/Common/WBP_RollingNumberText.WBP_RollingNumberText_C
/Game/UI/Common/WBP_RollingNumberSlot.WBP_RollingNumberSlot_C
```

---

## 5. 业务接入

将 `WBP_RollingNumberText` 作为子控件放入业务蓝图，并勾选 `Is Variable`。静态嵌入的子控件通常不经过 UIManager 的 `OnOpen`，业务父界面初始化时应主动调用 `Setup()`。

### 5.1 初始化和直接显示

```lua
function MyView:InitUI()
    self.RollingNumberText:Setup({
        cascadeDelay = 0.2,
        fastSpinDuration = 0.2,
        settleDuration = 0.35,
        spinDigitsPerSecond = 24,
        settleMinLoops = 1,
        rollFromHighestChangedDigit = true,
    })

    self.RollingNumberText:SetValue("0.00")
end
```

### 5.2 播放到目标值

```lua
self.RollingNumberText:PlayTo("12345.60", nil, function()
    -- 参与动画的数字位全部停止后执行
end)
```

结果显示为 `12,345.60`。数字位从左到右依次开始停靠，逗号和小数点不滚动。

### 5.3 临时覆盖播放参数

```lua
self.RollingNumberText:PlayTo("9876543", {
    cascadeDelay = 0.15,
    fastSpinDuration = 0.25,
    settleDuration = 0.4,
    spinDigitsPerSecond = 30,
    settleMinLoops = 1,
})
```

### 5.4 仅滚动变化后缀

可在蓝图 Class Defaults 中勾选 `RollFromHighestChangedDigit`，也可以通过 `Setup()` 设置默认值。开启后，从最高的变化数位开始，该位和其右侧所有低位一起滚动；更高且未变化的数位保持静止。

例如从 `12,345` 播放到 `12,445` 时，百位首次变化，因此目标中的 `445` 三位参与滚动，前缀 `12` 保持静止。比较基于十进制数位，不受负号、千分位和小数点位置影响。

单次播放可临时覆盖默认值：

```lua
self.RollingNumberText:PlayTo("12445", {
    rollFromHighestChangedDigit = true,
})
```

首次没有旧显示值时会回退为全部数字位滚动；正负号变化时全部目标数字位滚动；当前没有未结束动画且格式化结果完全相同时不播放动画，但仍会立即执行完成回调。

### 5.5 其他接口

```lua
self.RollingNumberText:SetCascadeDelay(0.2)
self.RollingNumberText:SetRollFromHighestChangedDigit(true)
self.RollingNumberText:StopImmediately("123.40")
local playing = self.RollingNumberText:IsPlaying()
local text = self.RollingNumberText:GetFormattedValue()
```

动画中再次调用 `PlayTo()` 时，旧的停靠调度和完成回调会失效；当前逻辑目标作为新一轮的比较基准，上一轮仍在滚动的最高数位也会并入新边界，避免高位突然停止或吸附。最终只触发最新目标的完成回调。

### 5.6 主界面金币测试 GM

确保 `UI_MainPage` 已打开，然后执行：

```text
test_gold_roll 100.5
```

命令会调用 `UI_MainPage:PlayGoldIncreaseRollingAnimation(100.5)`，以 `ScoreModel` 当前真实金币为基数播放增加后的目标值。此命令只测试 `self.TxtRollingNumber` 的表现，不修改 `ScoreModel`，也不会向服务器添加金币。

---

## 6. 格式化规则

1. 最多显示 7 个数字字符。
2. `-`、`,`、`.` 不计入 7 位限制。
3. 整数超过 7 位时保留最高 7 位。
4. 整数未达到 7 位时，剩余容量用于保留输入中的小数位。
5. 超出容量的小数直接截断，不四舍五入。
6. 整数每三位插入逗号。
7. 整体使用固定宽度容器并左对齐最高位。
8. 如需保留小数尾零，必须传字符串；Lua 的 number 无法区分 `12.3` 和 `12.30`。

示例：

| 输入 | 输出 |
|---|---|
| `"12"` | `12` |
| `"1234"` | `1,234` |
| `"1234.50"` | `1,234.50` |
| `"12345.6789"` | `12,345.67` |
| `"12345678"` | `1,234,567` |
| `"1234567.89"` | `1,234,567` |
| `"-1234.56"` | `-1,234.56` |

---

## 7. 验收清单

1. `8 → 9 → 0 → 1` 滚动时，上下两行始终是相邻数字，没有目标数字提前露出。
2. 关闭新模式时，播放开始后所有数字位同时高速滚动。
3. 开启新模式后，`12345 → 12445` 仅目标 `445` 三位同时开始滚动，前缀 `12` 静止。
4. 开启新模式后，`12999 → 13000` 从千位开始滚动目标 `3000`。
5. 开启新模式后，`12.34 → 12.39` 仅百分位滚动；`999 → 1,000` 的全部目标数字位滚动。
6. 参与动画的数字位按从左到右的顺序，每隔 `CascadeDelay` 开始减速。
7. 逗号、小数点、负号全程静止；正负号变化时全部目标数字位滚动。
8. 当前没有未结束动画且格式化结果不变时不播放，并且完成回调立即且仅执行一次。
9. `12345678` 最终显示为 `1,234,567`。
10. `"1234.50"` 保留尾零，number 类型 `1234.50` 不要求保留尾零。
11. 一位数、七位数、负数、小数均保持最高位左对齐。
12. 动画中连续调用两次 `PlayTo()`，只触发最后一次的完成回调。
13. 30 FPS 和 60 FPS 下都能准确停在目标数字。
14. 改变字体后无上下裁切；若发生裁切，统一增大 `SlotHeight` 和两个行 SizeBox 的高度。

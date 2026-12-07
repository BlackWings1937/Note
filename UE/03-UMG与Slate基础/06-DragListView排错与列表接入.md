# 3.6 DragListView 排错与列表接入

> `UDragListView` 的 C++ 实现通常没有问题；左键拖拽失效大多来自 UMG 接入层的三个独立配置，且修好一个才会暴露下一个。

## 背景

邮件界面 `UI_Mail_Main` 的邮件列表使用 `UDragListView`。接入后出现两类症状：

- 完全不能拖，但滚轮可以滚。
- 空白区域能拖，按在邮件 Item 上不能拖。

`SDragListView` 的拖拽链路本身没有回归，问题分别出在控件替换、尺寸约束和 Item 内 Button 的事件消费上。三个坑层层叠加，修好一个才会看到下一个，因此容易误判为“组件坏了”。

本节给出一张症状对照表、三个坑的判定方法，以及可复用的接入清单。

## 症状与根因对照

| 症状 | 根因 | 解决 |
|---|---|---|
| 完全不能拖，滚轮可滚 | UMG 里还是原生 `ListView`，没有替换成 `DragListView` | Replace With → Drag List View |
| 完全不能拖，且列表永远不出滚动条 | 上级 `SizeBox` 勾选了 `Size To Content` | 取消勾选，给列表固定尺寸 |
| 空白区域能拖，按在 Item 上不能拖 | Item 内 Button 的 `Click Method` 是默认的 `Down and Up` | 改为 `Precise Click`，触控改 `Precise Tap` |

这三个根因彼此独立：

```mermaid
flowchart TD
    A["左键拖拽失效"] --> B{"控件类是否正确"}
    B -->|否| C["坑①：仍是 ListView"]
    B -->|是| D{"列表是否可溢出"}
    D -->|否| E["坑②：Size To Content"]
    D -->|是| F{"按在 Item 上是否失效"}
    F -->|是| G["坑③：Button 吞事件"]
    F -->|否| H["检查捕获、状态与嵌套容器"]
```

## 坑①：UMG 控件没有真正替换

原生 `UListView` 只支持右键拖拽和滚轮滚动。左键拖拽能力来自 `UDragListView::RebuildListWidget()` 中用 `SDragListView` 替代默认 `SListView`。如果 UMG 里仍然是 `ListView`，底层根本不会实例化自定义 Slate 控件。

### 判定方法

不打开编辑器也可以确认控件真实类。uasset 二进制名称表会包含引用到的类名：

```bash
grep -c "DragListView" UI_Mail_Main.uasset
# 0  = 没有替换
# ≥1 = 已替换
```

也可以查看 UnLua 自动生成的控件变量注释：

```lua
-- ListView_Mailbox : ListView       ← 原生
-- ListView_95 : DragListView       ← 已替换
```

### 修复

1. 在 UMG 中右键 `ListView`。
2. 选择 **Replace With → Drag List View**。
3. 检查 `Entry Widget Class`、`Orientation`、`Selection Mode` 等属性是否保留。
4. 保存 uasset。

不能仅凭记忆判断是否替换。二进制级验证比记忆可靠。

## 坑②：SizeBox 的 Size To Content

`SDragListView` 触发拖拽有一个硬条件：

```cpp
bool IsLeftClickDragScrolling() const
{
    return AmountScrolledWhileLeftMouseDown
               >= FSlateApplication::Get().GetDragTriggerDistance()
        && (this->ScrollBar->IsNeeded()
            || this->AllowOverscroll == EAllowOverscroll::Yes);
}
```

关键在于 `ScrollBar->IsNeeded()`：只有内容超出可视区时才返回 true。

如果 ListView 上级的 `SizeBox` 勾选了 **Size To Content**，SizeBox 会把 ListView 的高度撑到全部 Item 的总高度。这样一来：

- 列表在 Slate 眼里永远没有溢出。
- 滚动条永远 `IsNeeded = false`。
- 左键拖拽条件不满足，完全不触发。
- 视觉上列表被外层窗口裁剪，看起来“有滚动条但拖不动”。

这是三个坑里最隐蔽的一个，因为控件类、Item 配置都可能完全正确。

### 修复

1. 选中 ListView 上级的 `SizeBox`。
2. 取消勾选 **Size To Content**。
3. 给 ListView 或 SizeBox 设置固定的 `Width Override` / `Height Override`。
4. 确认列表可视区小于内容总高，滚动条真正 Needed。

固定尺寸还有一个附带收益：窗口内其他控件不会随列表项数量抖动。

### 验证

用足量数据验证，而不是空列表或少量数据：

- 数据不足时，列表本来就不需要滚动，拖拽不触发是正常行为。
- 只有滚动条 `IsNeeded` 为 true，才能验证左键拖拽逻辑。

## 坑③：Button 默认点击模式吞掉拖拽

邮件条目 `UI_Mail_Tab` 用一个铺满整项的 `Button_Mail` 做点击选中。按下 Item 区域时，Slate 冒泡事件流的叶子节点就是这个 `SButton`。

默认 `Click Method = Down and Up` 下：

```cpp
// SButton::OnMouseButtonDown 简化示意
else // ClickMethod = Down and Up
{
    // 需要捕获鼠标以接收 MouseUp
    Reply = FReply::Handled().CaptureMouse(AsShared());
}
```

按钮在按下的瞬间就捕获了鼠标，后续 MouseMove 全部路由给按钮。外层的 `SDragListView::OnMouseMove` 收不到事件，拖拽手势无法开始。

这解释了为什么症状是“空白能拖、Item 不能拖”：

- 空白区域：叶子是 ListView 自己，`OnMouseMove` 正常收到。
- Item 区域：叶子是 Button，鼠标被 Button 捕获。

### 修复

选中 Item 蓝图中的 Button，在 Details → Interaction 中修改：

| 属性 | 默认值 | 改为 | 效果 |
|---|---|---|---|
| Click Method | `Down and Up` | `Precise Click` | 按下不捕获；有位移则让渡给父级滚动容器，原地释放才点击 |
| Touch Method | `Down and Up` | `Precise Tap` | 触控平台同理 |

注意：

- Item 内**所有** Button 都要改，包括图标按钮、删除按钮等。
- `Precise Click` 不影响正常点选邮件，只是把“按下即捕获”改为“释放时判定”。
- 如果使用 `SDragTileView` 的 Tunnel 立即捕获策略，子控件点击模式可以不改；但同一项目里如果还有 `SDragListView`，建议统一设置。

## 排查方法论

### 三层过滤

1. **先证伪“组件坏了”**：查看 `SDragListView.h` 的改动历史。如果只有惯性滚动修复，拖拽触发链路未动，就应先排除 C++ 回归。
2. **二进制级验证配置**：用 `grep -c "DragListView" *.uasset` 确认 UMG 中控件的真实类，不依赖记忆。
3. **构造数据隔离变量**：用 GM 命令填充足量假邮件，强制出现滚动条，排除“数据太少没有滚动需求”的干扰。
4. **按命中区域二分**：空白能拖、Item 不能拖，说明问题在 Item 叶子控件的事件消费；两者都不能拖，才继续查控件类和尺寸。

### GM 命令

| 命令 | 作用 |
|---|---|
| `mail_fill [count]` | 填充 N 封本地假邮件，默认 40，纯客户端，不发服务端；用于强制列表溢出 |
| `mail_clear_local` | 清空所有本地邮件，包括填充的测试邮件 |

使用注意：

- 本地测试邮件被查看后会标记为已读。
- 关闭邮箱时可能触发 `ClearReadLocalMails` 清理已读本地邮件。
- 测试过程中不要关闭邮箱；关闭后重新执行 `mail_fill`。

### 快速判定表

| 观察结果 | 结论 |
|---|---|
| `grep` 结果为 0 | 坑①，控件未替换 |
| 替换后仍完全不能拖，且没有滚动条 | 坑②，尺寸约束导致 `IsNeeded` 为 false |
| 有滚动条，空白能拖、Item 不能拖 | 坑③，Button 捕获鼠标 |
| 有滚动条，空白和 Item 都不能拖 | 检查外层遮挡、捕获状态、`bEnableLeftClickDragScroll` |
| 能拖但松手后继续滚 | 惯性采样或速度清理问题，见 3.5 |

## 接入清单

- [ ] UMG 中 ListView 已 **Replace With → Drag List View**。
- [ ] `grep -c "DragListView" xx.uasset` 结果大于等于 1。
- [ ] `bEnableLeftClickDragScroll` 为 true（默认 true）。
- [ ] 上级 `SizeBox` 未勾选 `Size To Content`。
- [ ] 列表有固定尺寸，内容可以溢出，滚动条 `IsNeeded` 为 true。
- [ ] Entry Item 内所有 Button 的 `Click Method = Precise Click`。
- [ ] Entry Item 内所有 Button 的 `Touch Method = Precise Tap`。
- [ ] 列表外层没有 `Visible` 的透明拦截控件。
- [ ] 用足量数据验证，而不是空列表或少量数据。
- [ ] 验证空白区域和 Item 区域都能拖。
- [ ] 验证拖拽结束后还能正常点击 Item。
- [ ] 验证快速按下、拖动、松手不会残留捕获状态。

## 相关章节

- [3.5 左键拖拽滚动与自定义 Slate 控件](05-左键拖拽滚动与自定义Slate控件.md)：`SDragListView` 的完整事件流与惯性实现。
- [3.3 可见性与输入事件分发](03-可见性与输入事件分发.md)：父链命中、事件消费与遮挡层排查。
- [3.2 Widget 生命周期与切场景管理](02-Widget生命周期与切场景管理.md)：列表刷新、界面关闭时的状态清理。

## 来源

- `UI_UMG/DragListView左键拖拽失效排查与邮件列表踩坑记录.md`：症状与根因对照表、三个坑、排查方法论复盘、GM 命令、接入 DragListView 检查清单。
- `UI_UMG/UMG左键拖拽滚动与Slate自定义控件开发指南.md`：2. Button Touch/Click Method；3.1 核心状态机与事件流。

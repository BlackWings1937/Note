# DragListView 左键拖拽失效排查与邮件列表踩坑记录

> 案例来源：邮件界面（UI_Mail_Main）邮件列表左键拖拽滚动失效排查（2026-08-26）。
> 前置阅读：[UMG左键拖拽滚动与Slate自定义控件开发指南](./UMG左键拖拽滚动与Slate自定义控件开发指南.md)（DragListView 实现原理）。

`UDragListView`（对应 Slate 层 `SDragListView`）本身实现没有问题，但在 UMG 中接入时，**三个彼此独立的配置缺失会分别导致"完全不能拖"和"空白能拖、按在 Item 上不能拖"两类症状**。本文按排查顺序记录这三个坑及其底层原理，作为后续接入 DragListView 的检查清单。

---

## 症状与根因对照表

| 症状 | 根因 | 解决 |
| :--- | :--- | :--- |
| 完全不能拖（滚轮可滚） | ① UMG 里还是原生 `ListView`，没替换成 `DragListView` | Replace With → Drag List View |
| 完全不能拖（且列表永远不出滚动条） | ② 上级 `SizeBox` 勾选了 **Size To Content（大小到内容）** | 取消 Size To Content，给列表固定尺寸 |
| 空白区域能拖，按在 Item 上不能拖 | ③ Item 内 Button 的 **Click Method** 是默认的 `Down and Up` | 改为 `Precise Click`（触控改 `Precise Tap`） |

三个坑层层叠加，修好一个才会暴露下一个，排查时极易误判为"DragListView 坏了"。**C++ 实现无需改动**。

---

## 坑①：UMG 控件没有真正替换成 DragListView

原生 `UListView` 只支持右键拖拽和滚轮滚动，左键拖拽能力完全来自 `UDragListView::RebuildListWidget()` 中用 `SDragListView` 替代默认 `SListView`。UMG 里"以为换了但没换上"是最常见的假故障。

**检查方法**（不打开编辑器也能确认）：uasset 二进制名称表会包含引用到的类名，用 grep 直接验证：

```bash
grep -c "DragListView" UI_Mail_Main.uasset   # 0 = 没换上；≥1 = 已替换
```

或者看 Lua 文件头自动生成的控件变量注释（`-- ListView_Mailbox : ListView` vs `-- ListView_95 : DragListView`）。

**修复**：UMG 中右键 ListView → **Replace With → Drag List View**，替换后检查 Entry Widget 等属性是否保留，**保存 uasset**。

---

## 坑②：上级 SizeBox 勾选了 Size To Content，列表永远"不需要滚动"

这是最隐蔽的一个。`SDragListView` 触发左键拖拽有硬条件（`SDragListView.h` 中 `IsLeftClickDragScrolling()`）：

```cpp
bool IsLeftClickDragScrolling() const
{
    return AmountScrolledWhileLeftMouseDown >= FSlateApplication::Get().GetDragTriggerDistance() &&
        (this->ScrollBar->IsNeeded() || this->AllowOverscroll == EAllowOverscroll::Yes);
}
```

关键在于 `ScrollBar->IsNeeded()`：**内容超出可视区才返回 true**。

当 ListView 上级的 `SizeBox` 勾选了 **Size To Content（大小到内容）** 时，SizeBox 会把 ListView 的几何高度撑到"全部 Item 的总高度"——列表在 Slate 眼里**永远没有溢出**，滚动条永远 IsNeeded=false，于是：

- 左键拖拽：条件不满足，完全不触发；
- 视觉上：列表被外层窗口裁剪，看起来像"有滚动条但拖不动"。

**修复**：取消 SizeBox 的 Size To Content，改为给 ListView（或 SizeBox）一个**固定尺寸**（Width/Height Override），让列表可视区小于内容总高，滚动条真正 Needed。

> 附带收益：SizeBox 固定尺寸后，窗口内其它控件的布局也不再随邮件数量抖动。

---

## 坑③：Item 上的 Button 默认 Click Method 吞掉了拖拽手势

邮件条目（UI_Mail_Tab）用 `Button_Mail` 整项覆盖做点击选中。按下 Item 区域时，Slate 冒泡事件流的叶子节点是这个 `SButton`：

```cpp
// SButton::OnMouseButtonDown（引擎源码）
else  // ClickMethod = Down and Up（默认）
{
    //we need to capture the mouse for MouseUp events
    Reply = FReply::Handled().CaptureMouse(AsShared());
}
```

默认 `Down and Up` 模式下，**按钮在按下的瞬间就捕获（CaptureMouse）了鼠标**。后续的 MouseMove 事件全部路由给按钮，按钮判定为"按住状态"继续消费，外层的 `SDragListView::OnMouseMove` 收不到事件流，拖拽手势胎死腹中——这就是"**空白区域能拖（叶子是 ListView 自己），按在 Item 上不能拖（叶子是 Button）**"的原因。

**修复**：选中 Item 蓝图中的 Button → Details → Interaction：

| 属性 | 默认值 | 改为 | 效果 |
| :--- | :--- | :--- | :--- |
| **Click Method** | `Down and Up` | **`Precise Click`** | 按下时不捕获鼠标，仅原地松开才算点击；有位移则手势让渡给父级滚动容器 |
| **Touch Method** | `Down and Up` | **`Precise Tap`** | 触控平台同理 |

注意 Item 内**所有** Button 都要改。`Precise Click` 下点击行为由"按下→移动未超阈值→松开"判定，不影响正常点选邮件。

---

## 排查方法论复盘

本次定位用了三层过滤，后续遇到类似问题可复用：

1. **先证伪"组件坏了"**：`git log` 查 `SDragListView.h` 改动历史——只有惯性滚动修复，拖拽触发链路未动 → 排除 C++ 回归。
2. **二进制级验证配置**：`grep -c "DragListView" *.uasset` 直接确认 UMG 里控件的**真实类**，不信"我记得我改过"。
3. **构造数据隔离变量**：用 GM 命令 `mail_fill 40` 灌 40 封假邮件强制出现滚动条，排除"邮件太少没有滚动需求"的干扰（`IsNeeded()` 条件）。
4. **按命中区域二分**：空白能拖 / Item 不能拖 ⇒ 问题在 Item 叶子控件（Button）的事件消费，而不在 ListView 本身。

### 相关 GM 命令（GM/UIGMCmd.lua）

| 命令 | 作用 |
| :--- | :--- |
| `mail_fill [count]` | 填充 N 封本地假邮件（默认 40，纯客户端不发服务端），用于强制列表溢出出现滚动条 |
| `mail_clear_local` | 清空所有本地邮件（含填充的测试邮件） |

> 注意：本地测试邮件被查看后标为已读，**关闭邮箱时会被 `ClearReadLocalMails` 清掉**，测试中请勿关邮箱，关了重新 `mail_fill` 即可。

---

## 接入 DragListView 检查清单（可直接抄）

- [ ] UMG 中 ListView 已 **Replace With → Drag List View**（`grep -c "DragListView" xx.uasset` ≥ 1）
- [ ] DragListView 的 `bEnableLeftClickDragScroll` 为 true（默认 true）
- [ ] 上级 SizeBox **未勾选 Size To Content**，列表有固定尺寸，内容可溢出
- [ ] Entry Item 内所有 Button 的 `Click Method = Precise Click`、`Touch Method = Precise Tap`
- [ ] 列表外层没有 HitTest 可见的透明拦截控件覆盖
- [ ] 用足量数据（滚动条 IsNeeded）验证拖拽，而非空列表/少量数据

# 交易行 UI 蓝图创建指南

> 面向美术 / UI 同学。交易行（Steam 市场）的 **Lua 脚本已全部完成**，本文指导你在 UE 编辑器中创建 5 个蓝图资产（4 个窗口 + 1 个内嵌槽位控件），让功能跑起来。
> 关联文档：[交易行开发计划](交易行开发计划.md) / [交易行对齐纪要](交易行对齐纪要.md) / [交易行待办事项](交易行待办事项.md)

---

## 0. 前置说明（已就绪，无需你处理）

| 项 | 状态 |
|---|---|
| Lua 脚本 ×3（主面板 / 上架弹窗 WBP_Trade_PopUp / 槽位菜单） | ✅ 已写完，见 `Content/Script/System/UI/Game/TradeHouse/` |
| 窗口注册（`Config/WindowName.lua` / `Config/WindowClassPath.lua`） | ✅ 已含 4 条记录（扫描时间为 2026.08.01 的版本已带） |
| LOC 文案（zh-Hans / en / ru 三语） | ✅ 已入字典 |
| 数据层 / 协议层（SteamSlotModel / SteamSlotManager） | ✅ 已完成 |

你需要做的只有：**建蓝图 → 摆控件并按本文命名 → 勾选 Is Variable → 绑定 Lua → 重新扫描 UI**。

---

## 1. 蓝图资产一览

在 Content Browser 中创建目录 **`/Game/UI/Game/TradeHouse/`**（若不存在），然后按下表创建：

| # | 蓝图名 | 类型 | 资产路径 | WindowLayer | 对应 Lua |
|---|---|---|---|---|---|
| A | `UI_TradeHouse_Main` | UserWidget | `/Game/UI/Game/TradeHouse/` | **1** | `System/UI/Game/TradeHouse/UI_TradeHouse_Main.lua` |
| B | `WBP_Trade_PopUp` | UserWidget | `/Game/UI/Game/Trade/`（美术已建） | 主面板蓝图内静态子控件（变量名 `WBP_Trade_PopUp`，默认 Collapsed），无需设置 | `System/UI/Game/TradeHouse/WBP_Trade_PopUp.lua` |
| D | `UI_TradeHouse_SlotMenu` | UserWidget | 同上 | **3** | `System/UI/Game/TradeHouse/UI_TradeHouse_SlotMenu.lua` |
| E | `WBP_TradeHouse_Slot` | UserWidget | 同上 | 无需设置（-1） | **不绑 Lua**（由主面板脚本驱动） |

> - 创建方式：右键 → **User Interface → Widget Blueprint**，父类保持默认 `UserWidget`。
> - `WindowLayer`：在蓝图的 **Class Defaults** 中添加一个 **Integer 变量 `WindowLayer`** 并设默认值（A=1，B/C/D=3），扫描工具按它写层级。
> - E 是内嵌在 A 里的槽位子控件，**不走 UIManager 打开**，所以不需要 WindowLayer、不需要 Lua 绑定；扫描到它也无所谓（层级 -1）。

---

## 2. 控件命名契约（必须一字不差）

**规则**：Lua 通过 `self.控件名` 访问控件。下表中"必选"控件缺失会丢功能；"可选"控件缺失时脚本自动跳过（静默降级，不报错）。所有需要被 Lua 访问的控件都要**勾选 `Is Variable`**。

### 2.1 A · UI_TradeHouse_Main（主面板）

| 控件名 | 类型 | 必选 | 说明 |
|---|---|---|---|
| `Btn_Close` | Button | ✅ | 关闭按钮 |
| `Btn_Inventory` | Button | ✅ | 「我的库存」→ 拉起 Steam overlay 库存页 |
| `Btn_Market` | Button | ✅ | 「Steam 市场」 |
| `Btn_History` | Button | ✅ | 「交易记录」 |
| `Btn_SellGold` | Button | ✅ | 「卖金币」→ 打开上架弹窗 B（金币模式） |
| `Btn_SellItem` | Button | ✅ | 「卖物品」→ 打开背包进入上架模式 |
| `Slot1` ~ `Slot5` | **WBP_TradeHouse_Slot** | ✅ | 5 个槽位，放 5 个 E 的实例，变量名依次 `Slot1`、`Slot2`、`Slot3`、`Slot4`、`Slot5` |
| `CanvasMenu` | CanvasPanel | ✅ | **填满根布局的 CanvasPanel**，槽位菜单运行时挂载到这里（根节点若是 SizeBox 等布局容器无法挂菜单） |
| `Txt_Title` | TextBlock | 可选 | 标题，存在则自动填「交易行」 |
| `Txt_Inventory` | TextBlock | 可选 | 「我的库存」按钮文字 |
| `Txt_Market` | TextBlock | 可选 | 「Steam 市场」按钮文字 |
| `Txt_History` | TextBlock | 可选 | 「交易记录」按钮文字 |
| `Txt_SellGold` | TextBlock | 可选 | 「卖金币」按钮文字 |
| `Txt_SellItem` | TextBlock | 可选 | 「卖物品」按钮文字 |

> 可选 TextBlock 是独立控件（不是按钮子节点也可），按钮本身的文字直接在蓝图里写死也行——脚本的自动填充只是兜底。

### 2.2 E · WBP_TradeHouse_Slot（槽位子控件，WidgetSwitcher 四态结构）

| 控件名 | 类型 | 必选 | 说明 |
|---|---|---|---|
| `WidgetSwitcher` | WidgetSwitcher | ✅ | 四态切换容器，子页顺序即 ActiveIndex：0=金币冷却结束、1=入库冷却中、2=空槽、3=物品冷却结束 |

**四个状态页蓝图**（类型均为 UserWidget，作为 WidgetSwitcher 的子页，顺序必须与下表一致）：

| 子页蓝图 | Switcher Index | 对应槽位状态 | 说明 |
|---|---|---|---|
| `WBP_Trade_Item_0` | 0 | Occupied 且冷却结束的金币 | Steam 侧道具生效，显示金币上架数量 |
| `WBP_Trade_Item_1` | 1 | Occupied 冷却中 / Equipping / Unequipping | 显示冷却或受理状态 |
| `WBP_Trade_Item_2` | 2 | Empty | 空槽；仍在冷却时显示冷却提示 |
| `WBP_Trade_Item_3` | 3 | Occupied 且冷却结束的物品 | 鼠标悬停时显示下架遮罩和按钮 |

**每个状态页内部成员**（四个页的变量名必须完全一致，均勾选 Is Variable）：

| 控件名 | 类型 | 必选 | 说明 |
|---|---|---|---|
| `Icon_Replace` | Image | ✅ | 物品/金币图标（已占用槽位的激活页显示，脚本动态填充） |
| `TextBlock_226` | TextBlock | ✅ | 冷却倒计时文本（有小时显示 `HH:MM`，否则显示 `MM:SS`；格子冷却独立于物品） |
| `Text` | TextBlock | ✅ | 状态文案（冷却中「上架中」/ 冷却结束「已入库」/ 受理中「上架中…」「取回中…」/ 空槽清空） |
| `Text_Gold` | TextBlock | ✅ | 金币数量角标（仅金币槽 ResID=100001 且 Quantity>0 时显示，单位：金币个） |
| `Button_49` | Button | ✅ | 整格点击/拖放命中热区（替代旧 `Btn_Slot`），铺满格子；**不绑定任何点击事件**，Lua 走 OnPreviewMouseButtonDown 统一拦截 |
| `Overlay_Close` | Overlay | ✅（仅 `WBP_Trade_Item_3`） | 默认 `Collapsed`；鼠标悬停完成冷却的物品槽时显示，层级高于 `Button_49`，建议使用 `SelfHitTestInvisible` |
| `Btn_Close` | Button | ✅（仅 `WBP_Trade_Item_3`） | 位于 `Overlay_Close` 内的下架按钮；点击后发起取回，必须勾选 `Is Variable` |

> 状态切换与文案/图标/倒计时填充全部由脚本控制；脚本只对**当前激活页**填内容。
> 主面板 Slot1~Slot5 内每个槽位实例都通过 `WidgetSwitcher` + 四个状态页变量访问（变量名固定为 `WBP_Trade_Item_0/1/2/3`）。

### 2.3 B · WBP_Trade_PopUp（上架弹窗：物品确认 / 金币上架 二合一）

`WidgetSwitcher` 为模式状态机，子页顺序即 index：**0=物品交易确认 / 1=金币交易确认**。脚本按打开参数 `Data.Mode` 自动切页。

| 控件名 | 类型 | 必选 | 说明 |
|---|---|---|---|
| `WidgetSwitcher` | WidgetSwitcher | ✅ | 模式切换容器（0=物品 / 1=金币） |
| `Btn_Confirm` | 包裹按钮 | ✅ | 物品确认；真实按钮为内层成员 `Btn_Confirm.Btn_Warehouse` |
| `Btn_Cancel` | 包裹按钮 | ✅ | 物品取消；真实按钮 `Btn_Cancel.Btn_Warehouse` |
| `Btn_ConfirmGold` | 包裹按钮 | ✅ | 金币确认；真实按钮 `Btn_ConfirmGold.Btn_Warehouse` |
| `Btn_CancelGold` | 包裹按钮 | ✅ | 金币取消；真实按钮 `Btn_CancelGold.Btn_Warehouse` |
| `TextBlock_0` | TextBlock | ✅ | 物品页标题（自动填「确认入库」） |
| `Text` | TextBlock | ✅ | 物品页物品名（自动填充） |
| `EditText_Value` | EditableText | ✅ | 金币页上架数量（可直接输入，输入/提交时夹到 [0, 最大可出售]；加减按钮同步回写，默认填 1） |
| `Text_GoldValue` | TextBlock | ✅ | 金币页最大可出售金币数（= min(持有整数金币, 单次上限)，打开时填一次） |
| `WBP_Trade_PopUpBtn_Add` | 包裹按钮 | ✅ | 金币 -1；真实按钮 `WBP_Trade_PopUpBtn_Add.Button_77` |
| `WBP_Trade_PopUpBtn_Add_1` | 包裹按钮 | ✅ | 金币 +1；真实按钮 `WBP_Trade_PopUpBtn_Add_1.Button_77` |
| `Img_Icon` | Image | 可选 | 物品页物品图标（自动填充） |
| `CheckBox_87` | CheckBox | ✅ | 物品页“不再询问”；勾选并点击确认后通过 `ClientReportReq` 持久化，后续物品直接上架，金币页不受影响 |

> - 界面无关闭按钮，取消/确认成功即回调父面板隐藏（`_RequestClose`），物品留背包 / 金币无变化。
> - `CheckBox_87` 只有“勾选并确认”才生效；当前服务端协议为单向置位，暂不支持再次取消该偏好。
> - 打开参数：物品模式 `Data = { Mode=0, SlotIdx, InstanceID, ItemID }`；金币模式 `Data = { Mode=1 }`。
> - **挂载方式（2026-09-10 起）**：不再走 SubWindow 打开，而是作为**静态子控件**放进主面板蓝图，变量名固定 `WBP_Trade_PopUp`，默认 `Visibility = Collapsed`，带铺满底罩，置于控件树最末（盖住槽位区/按钮区）。显隐与 `OnOpen/OnClose` 由主面板 `_ShowTradePopup/_HideTradePopup` 驱动；同一时刻只确认一单，重复触发直接替换弹窗内容。
> - 旧蓝图 `UI_TradeHouse_Confirm` / `UI_TradeHouse_SellGold` 已废弃（Lua 保留标注 DEPRECATED），清理后可删。

### 2.5 D · UI_TradeHouse_SlotMenu（槽位操作菜单）

| 控件名 | 类型 | 必选 | 说明 |
|---|---|---|---|
| `Btn_GotoSteam` | Button | ✅ | 「前往 Steam 库存确认标价」→ overlay 跳转并关闭 |
| `Btn_Unequip` | Button | ✅ | 「取消上架（取回物品）」→ 发取回请求并关闭 |
| `Txt_Title` | TextBlock | 可选 | 自动填「槽位 N」 |
| `Txt_GotoSteam` / `Txt_Unequip` | TextBlock | 可选 | 按钮文字 |
| `Txt_ItemName` | TextBlock | 可选 | 槽内物品名 |
| `Img_Icon` | Image | 可选 | 槽内物品图标 |
| `Btn_Close` | Button | 可选 | 右上角 × |

> **打开方式（非窗口）**：D 不再走 UIManager / SubWin 窗口体系。**右键**点击占用槽时，由
> `UI_TradeHouse_Main:OnPreviewMouseButtonDown` 拦截事件，把 D **直接作为子 Widget 挂到主面板的
> `CanvasMenu`（填满根布局的 CanvasPanel）上**，位置在鼠标点击处。因此：
> - **主面板必须有 `CanvasMenu` CanvasPanel**（填满根布局），否则菜单挂不上/无法定位；根节点若是 SizeBox 等布局容器则挂不了；
> - D 的 `CloseSelfView` 直接 `RemoveFromParent`，实例由主面板 `self._slotMenu` 成员统一持有（任何时候仅一个，创建前先移除旧的）；
> - D 蓝图不需要绑定为窗口，但 `WindowClassPath` 中的 ClassPath 仍用于创建实例。

---

## 3. 布局建议（仅供参考，可自由发挥）

- **A 主面板**：标题栏（Txt_Title + Btn_Close）；中部横向 5 个槽位（Slot1~Slot5）；底部两行按钮区：「卖物品 / 卖金币」主按钮 +「我的库存 / Steam 市场 / 交易记录」次按钮。
- **E 槽位**：正方形格子（建议 120×120 左右）。根下为 WidgetSwitcher（含 WBP_Trade_Item_0/1/2/3 四页，顺序即 index 0/1/2/3）；每页内部底层 Icon_Replace（图标）→ 状态文案 Text / 金币角标 Text_Gold / 倒计时 TextBlock_226 → 最上层 Button_49（透明热区铺满，不绑事件）；WBP_Trade_Item_3 额外叠加 Overlay_Close，内部放置 Btn_Close。
- **B 上架弹窗**：居中面板 + WidgetSwitcher 双页（页0 物品确认 / 页1 金币上架）+ 底部确认/取消按钮，风格对齐 `BP_General_ConfirmTips`。
- **D 槽位菜单**：小尺寸上下文菜单（标题 + 两个操作按钮），跟随鼠标弹出在主面板上，宽度自适应内容。

---

## 4. 绑定 Lua 与扫描（关键两步）

### 4.1 绑定 Lua 脚本

项目通过 UnLuaInterface 的 `GetModuleName` 把蓝图绑到 Lua 模块。推荐用工具自动完成：

1. Content Browser 选中 A/B/D 三个蓝图（E 不需要）→ 右键 → **「生成 Lua 文件」**。
2. 工具会：为蓝图绑定 UnLuaInterface、设置 `GetModuleName`、并在 `Content/Script/System/UI/Game/TradeHouse/` 下生成 Lua 模板。
3. ⚠️ **Lua 脚本已由策划/程序写好，工具若提示"文件已存在，是否覆盖"请一律选「否」**；生成后请 `git diff` 确认 3 个脚本未被重置。
4. 验证绑定：打开蓝图 → Class Settings → Interfaces 应看到 `UnLuaInterface`，且 `GetModuleName` 返回值分别为：
   - `System.UI.Game.TradeHouse.UI_TradeHouse_Main`
   - `System.UI.Game.TradeHouse.WBP_Trade_PopUp`
   - `System.UI.Game.TradeHouse.UI_TradeHouse_SlotMenu`

### 4.2 重新扫描 UI

1. Content Browser 右键 `/Game/UI` 文件夹 → **「扫描 UserWidget」**。
2. 扫描后检查 `Config/WindowClassPath.lua` 中以下 3 条记录**仍在**（A=1，D=3；B 为主面板蓝图内静态子控件，不再 SubWin 打开，WindowLayer=-1 正常）：
   ```lua
   UI_TradeHouse_Main     = { ClassPath = "/Game/UI/Game/TradeHouse/UI_TradeHouse_Main.UI_TradeHouse_Main_C",         WindowLayer = 1 },
   WBP_Trade_PopUp        = { ClassPath = "/Game/UI/Game/Trade/WBP_Trade_PopUp.WBP_Trade_PopUp_C",                     WindowLayer = -1 },
   UI_TradeHouse_SlotMenu = { ClassPath = "/Game/UI/Game/TradeHouse/UI_TradeHouse_SlotMenu.UI_TradeHouse_SlotMenu_C", WindowLayer = 3 },
   ```
3. 若层级被扫描改错：检查蓝图里的 `WindowLayer` 变量默认值是否设对，修正后重新扫描。

---

## 5. 联调验证清单

进入游戏后（需大熔炉 3 级解锁交易功能，或 GM 解锁）：

| # | 操作 | 预期 |
|---|---|---|
| 1 | 点主界面交易图标 | 打开主面板 A，5 个槽位全部显示空态「+」 |
| 2 | 点「卖物品」/ 点空槽 | 打开背包；不可交易物品置灰；右键可交易物品弹出上架弹窗 B（物品模式，Switcher 页 0） |
| 3 | 背包里拖一个物品到主面板某空槽 | 同样弹出 B（物品模式） |
| 4 | B 点「确认」（Btn_Confirm.Btn_Warehouse） | toast「上架请求已提交…」，该槽进入「上架中…」受理态 |
| 5 | 等服务端 UpdateNty | 槽位显示物品图标；若处于冷却期，槽位有 🔒 + 倒计时 |
| 6 | 右键点占用槽 | 菜单 D 出现在鼠标位置（挂主面板 CanvasMenu 上）：「前往 Steam 库存确认标价 / 取消上架」；左键不弹菜单，点其它区域菜单收起 |
| 7 | D 点「取消上架」 | toast「取回请求已提交」，槽位进入「取回中…」→ 回空态（冷却继续计时） |
| 8 | 点「卖金币」 | 打开上架弹窗 B（金币模式，Switcher 页 1）：EditText_Value 默认填 1（可出售不足 1 个时为 0），可直接输入（夹到 [0, 最大可出售]），加减按钮步进 1 个并回写输入框；确认后走 Equip 模式 B 发包（ResID=100001 + Quantity=微金币），toast「上架请求已提交…」，槽位进受理中 → 上架中显示金币图标 + 数量角标（金币个） |
| 9 | 物品确认页不勾选 CheckBox_87 并确认 | 正常发送物品上架请求；下一次背包右键/拖放物品仍打开 B 的物品页 |
| 10 | 勾选 CheckBox_87 后取消弹窗 | 不发送 ClientReportReq；下一次物品上架仍打开确认页 |
| 11 | 勾选 CheckBox_87 后确认物品上架 | 发送 `ClientReportReq(Type=ReportType_SteamSlotSkipConfirm)`；当前会话后续背包右键/拖放通过校验后直接上架，不打开 B |
| 12 | 重登后再次上架物品 | `LoginRsp.Status.Flag` 对应 `RoleFlagBit_SteamSlotSkipConfirm` 已置位时，仍直接上架；金币上架始终保留确认页 |
| 13 | 点「我的库存 / Steam 市场 / 交易记录」 | 拉起 Steam overlay 对应页面 |
| 10 | 未登录 Steam 时操作 | toast「请先登录 Steam 账号」 |

> GM 快捷打开主面板（已接入子窗体体系）：`open_subwin UI_TradeHouse_Main LeftTop 0 交易行`

---

## 6. 常见问题（FAQ）

**Q：打开面板没反应 / 报红？**
A：按顺序排查：① 4 条 WindowClassPath 记录是否存在；② 蓝图是否绑定了正确的 Lua 模块（GetModuleName）；③ 控件名是否与本文一致且勾了 Is Variable（Lua 报红会写日志，按日志中的控件名对齐）。

**Q：槽位点了没反应？**
A：检查 `Slot1`~`Slot5` 变量名、每个槽位里 `WidgetSwitcher` 与四个状态页 `WBP_Trade_Item_0/1/2/3` 是否为变量且顺序正确；确认各状态页内 `Button_49` 存在且为变量、铺满格子且没有被其他不透明控件挡住；`WBP_Trade_Item_3` 还需确认 `Overlay_Close` 默认隐藏且内部 `Btn_Close` 为变量。

**Q：扫描后 WindowName.lua 里的 4 条记录没了？**
A：蓝图资产未被保存或不在 `/Game/UI` 扫描范围内。保存蓝图后重新扫描；仍不行则手动补回记录（见 4.2 的代码块）。

**Q：倒计时不动？**
A：倒计时基准是服务器时间（心跳校准），离线/单机环境下 `CooldownEndTime` 为 0 不显示冷却是正常的；用 GM 或等服务端真实数据验证。

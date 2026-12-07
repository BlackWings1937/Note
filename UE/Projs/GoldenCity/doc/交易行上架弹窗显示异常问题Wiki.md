# 【Wiki】交易行上架弹窗显示异常：品质框 / 图标 / 名字 问题排查与修复

> 日期：2026-09-09
> 状态：Lua 侧已修复；蓝图 6/7/8 品质页待美术补（资源已提供）
> 关联：交易行上架弹窗显示修复方案.md、交易行对齐纪要.md

## 一、问题背景

交易行上架流程中，玩家从背包选择物品后弹出上架确认弹窗（WBP_Trade_PopUp），弹窗需展示物品图标、品质框、物品名。玩家反馈：**弹窗中物品的品质框和图标有时与背包中显示的不一致，且物品名字显示成一串数字（物品 ID）**。

涉及界面：

| 界面 | 脚本 | 蓝图 |
|---|---|---|
| 上架确认弹窗 | System/UI/Game/TradeHouse/WBP_Trade_PopUp.lua | Content/UI/Game/Trade/WBP_Trade_PopUp.uasset |
| 交易行槽位（主界面） | System/UI/Game/TradeHouse/UI_TradeHouse_Main.lua | Content/UI/Game/Trade/WBP_Trade_Item.uasset（被槽位复用 4 份） |
| 槽位下架菜单 | System/UI/Game/TradeHouse/UI_TradeHouse_SlotMenu.lua | Content/UI/Game/TradeHouse/UI_TradeHouse_SlotMenu.uasset |

参照基准（显示正确的一侧）：背包格子 System/UI/Game/Furnace/Lightweight/Bag_And_Store/UI_Furnace_BagItem.lua。

## 二、现象与根因

### 现象 2：物品名显示成数字（确定性 bug，必现）

**根因：配置表 Name 字段格式已变迁，交易行仍按旧格式解析。**

- 交易行 `TradeUtils.GetItemDisplayName` 假设配置表 `Name` 是 `LUA__xxx` 格式的 LOC key，直接 `LOC(data.Name)`。
- 实际上配置表的 `Name` 早已改为 **LangTextCfg 的数字文案 ID**（字符串形式），例如：
  - ItemCfg 英雄行 `Name = "3000101"`
  - SmelterCfg `Name = "410001"`
- `LOC()` 未命中时原样返回 key，界面于是直接显示 "410001" 这种数字串——看起来就像"显示了物品 ID"。
- 背包/熔炉侧走的是 SmelterUtils 的 `ResolveNameText`：`tonumber` 命中则 `LocalizationManager:GetLangText(id)` 按 ID 取多语言文本，所以显示正常。
- 附带缺口：交易行查表列表不含 `CollectibleCfg`，藏品名必然取不到。

### 现象 1a：品质框不一致（"有时"= 高品质物品时）

**主因：品质 6/7/8 被压成红框。**

- 配置表实际存在 8 档品质（SmelterCfg / AccessoryCfg 每档 120 行；CollectibleCfg 品质 8）：
  `1=白 2=蓝 3=紫 4=金 5=红 6=蓝紫 7=粉红 8=天蓝`
- 背包 `QUALITY_SWITCHER_INDEX` 支持 8 档映射；而交易行共用的 `ItemQualityUtils.QualityRankToSwitchIndex` 写着 `math.min(qualityRank, 5) - 1`，把 6/7/8 全部压成 4（红）。
- 弹窗/槽位蓝图的 WidgetSwitcher 当时也只有 5 页。
- 所以蓝紫/粉红/天蓝品质物品在弹窗里一律红框——即"有时不一致"。

**次因：类型路由口径错误（隐性，靠运气正确）。**

- 背包按实例 `data.Attr.Type`（字符串枚举）路由子表；
- `ItemQualityUtils` 按 `ItemCfg.Type` 路由，但配置表里 `Type` 是**整数枚举**（EnumDef.common.ItemType：1=熔炉 2=配件 5=英雄 7=藏品），而映射表 key 写的是字符串，路由永远不命中，只能靠 fallback 顺序探测碰巧命中（ID 全局唯一所以结果碰巧对，属脆弱点）。

### 现象 1b：图标不一致 / 残留（"有时"）

**原因一：图标兜底链不完整。** 交易行 `GetItemIconPath` 只查 `ItemCfg.Icon → SmelterCfg.UiIcon → ScoreCfg.Icon`；而背包的兜底链还覆盖：
- 配件 → `AccessoryCfg.UiIcon`
- 熔炉 → 按等级+流派查 `SmelterAppearanceCfg`（注意：等级/流派均读配置表，不依赖服务端实例数据）
- 英雄 → `HeroCfg.HeadIcon/UiIcon/Icon`（背包还回退实例动态 HeadIcon）
- 藏品 → `CollectibleCfg.Icon`

当 `ItemCfg.Icon` 缺失时，背包能找到图标而交易行找不到。

**原因二：取不到图标时不清空，控件复用残留。** 弹窗 `Img_Icon`、槽位 `Icon_Replace`、下架菜单 `Img_Icon` 原来都是"取到才设置、取不到不管"，弹窗/槽位复用时残留上一个物品的图标。

## 三、修复方案（已实施）

### 1. 名字解析对齐背包口径

- `SmelterUtils.ResolveNameText` 由局部函数导出为模块公开函数（逻辑不变：数字 ID → `GetLangText`，历史 LOC key 兜底，过滤 `#` 前缀未命中）。
- `TradeUtils.GetItemDisplayName` 改用它替换 `LOC(data.Name)`，查表列表补 `CollectibleCfg`。
- 一处修复，全链路受益：弹窗、槽位菜单、邮件附件名（MailManager）、GM 面板（UIGMCmd）。

### 2. 品质框支持 6/7/8（ItemQualityUtils）

- `QualityRankToSwitchIndex` 去 clamp：1~8 → 下标 0~7。
- `SUB_TABLE_BY_TYPE` 补整数 key（`[1]/[2]/[5]/[7]`），字符串 key 保留兼容。
- `ApplyQualityToSwitcher` 增加**容量保护**：切页前读 `GetNumChildren()`，目标下标越界则 clamp 到末页——未补页的旧蓝图（任务奖励/主界面提示/邮件附件）自动维持"高压红"旧表现，不会越界空白。

### 3. 图标兜底链对齐 + 防空残留

- `GetItemIconPath` 兜底链补齐为背包同口径：
  `ItemCfg.Icon → SmelterAppearanceCfg({ID} 壳查询) → SmelterCfg.UiIcon → AccessoryCfg.UiIcon → HeroCfg.HeadIcon/UiIcon/Icon → CollectibleCfg.Icon → ScoreCfg.Icon`
- 未新增 Apply 型接口：各类型链路最终收敛为同一串表查询且 ID 全局唯一，调用方继续 `GetItemIconPath + IconUtils:ApplyIconToImage`。
- 三处调用点补"取不到图标则隐藏 Image"：弹窗、槽位、下架菜单。

## 四、相关代码索引

| 文件 | 改动 |
|---|---|
| Utils/TradeUtils.lua | GetItemDisplayName 改用 ResolveNameText + 补 CollectibleCfg；GetItemIconPath 兜底链对齐背包；新增 GetCfgRow 辅助 |
| Utils/SmelterUtils.lua | 导出 ResolveNameText |
| Utils/ItemQualityUtils.lua | 去 clamp（MAX_QUALITY_RANK=8）；补整数 Type 路由；ApplyQualityToSwitcher 容量保护 |
| System/UI/Game/TradeHouse/WBP_Trade_PopUp.lua | Img_Icon 防空残留；注释更新 |
| System/UI/Game/TradeHouse/UI_TradeHouse_Main.lua | Icon_Replace 设置成功才显示；注释更新 |
| System/UI/Game/TradeHouse/UI_TradeHouse_SlotMenu.lua | Img_Icon 防空残留 |

参照实现（未改动）：UI_Furnace_BagItem.lua（背包 8 档品质/图标兜底）、Utils/IconUtils.lua（ApplyAccessoryIcon / ApplySmelterIconByAppearance 等语义接口）、UI_ShrineShop_Item.lua（ADVANCED_QUALITY_MAP 6/7/8 先例）。

## 五、蓝图待办（美术资源已提供，待补页）

| 蓝图 | 控件 | 动作 |
|---|---|---|
| Content/UI/Game/Trade/WBP_Trade_PopUp.uasset | WidgetSwitcher_1 | 补第 5/6/7 页（蓝紫/粉红/天蓝） |
| Content/UI/Game/Trade/WBP_Trade_Item.uasset | WidgetSwitcher | 补 3 页（槽位 4 份复用共用此蓝图） |
| Content/UI/Game/Quest/UI_Quest_Award_Item.uasset | WidgetSwitcher | 补 3 页（美术统一处理） |
| Content/UI/Game/MainPage/UI_MainPage_Tips_Item.uasset | WidgetSwitcher | 同上 |
| Content/UI/Game/Mail/UI_Mail_Award_Item.uasset | WidgetSwitcher + WidgetSwitcher_1 | 同上（两个 switcher） |

补页前 Lua 容量保护保证旧表现不回归；补页后 6/7/8 自动生效，无需再改代码。

## 六、已知差异与遗留

1. **英雄动态头像**：背包最后回退 `HeroModel` 实时 HeadIcon（需 InstanceID 且实例在本地），交易行只到 HeroCfg 静态头像。已入库物品实例不一定在本地，属可接受差异。
2. **UI_TradeHouse_Confirm 已废弃**（逻辑并入 WBP_Trade_PopUp），本次未动；蓝图 `Content/UI/Game/TradeHouse/UI_TradeHouse_Confirm.uasset` 后续可单独清理。
3. 弹窗蓝图补页属于美术操作，需在编辑器中给 WidgetSwitcher 增加子页并放入对应品质框贴图（参照背包 UI_Furnace_BagItem 的 蓝紫/粉红/天蓝 三张图）。

## 七、验证清单

1. **名字**：分别上架熔炉（410001 系）、英雄（3000101 系）、配件、藏品、金币，弹窗/槽位/下架菜单均显示中文名而非数字。
2. **品质框**：GM 刷品质 1~8 的熔炉/配件（参考 木桩关测试技能gm说明.txt），逐一对比背包格子与弹窗/槽位品质框一致；重点验 6/7/8 不再显示红框（蓝图补页后）。
3. **图标**：同批物品对比背包 icon；连续打开"能取到图标"和"取不到图标"的物品，确认弹窗不残留上一个图标。
4. **回归**：任务奖励、主界面提示、邮件附件的品质框表现与改前一致（容量保护生效）。

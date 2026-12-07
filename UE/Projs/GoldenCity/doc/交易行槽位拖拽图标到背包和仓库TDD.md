-
可以复用现有的 `PickupManager` 外部拖放目标体系，但交易行下架不能走普通的“容器移动”协议。

当前 `PickupManager:_PlaceToSlot` 对普通目标会走背包/仓库移动或互换协议：

```269:317:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\Managers\PickupManager.lua
function PickupManager:_PlaceToSlot(targetInfo)
    ...
    -- 源是装配槽（熔炉/英雄槽位）→ 走卸载协议（SendSetSlotPosReq）
    if sourceInfo.panelType == BagUtils.PanelType.AssemblySlot then
        ...
        self:_ExecuteSlotUnload(sourceInfo)
        self:_Cleanup()
        return
    end
    ...
    if targetItem then
        self:_ExecuteSwap(pickedItem, sourceInfo, targetItem, targetInfo)
    else
        self:_ExecuteMove(pickedItem, sourceInfo, targetInfo)
    end
```

交易行槽位不是背包格子，也不是仓库格子，它对应的是 Steam Slot。拖出的下架动作应触发现有的 `SteamSlotManager:RequestUnequip(slotIdx)`，而不是 `SendMoveSlotReq`。

因此建议采用“交易行专用 Pickup 源 + 外部 Drop Target”的方式实现。

## 推荐方案

### 一、交易行新增 Pickup 源类型

给交易行增加一个专用面板类型，例如：

```lua
BagUtils.PanelType.TradeHouse = "TradeHouse"
```

或在 `UI_TradeHouse_Main.lua` 内部约定：

```lua
local TRADE_PICKUP_SOURCE = "TradeHouse"
```

它的 `sourceInfo` 大致为：

```lua
{
    panelType = "TradeHouse",
    slotIndex = slotIdx,
    slotIdx   = slotIdx,
    resID     = slot.ResID,
    quantity  = slot.Quantity,
    sourceView = self,
}
```

这样 `PickupManager` 可以通过 `sourceInfo.panelType == "TradeHouse"` 识别当前拖拽来自交易行。

### 二、从 `WBP_Trade_Item_3.Button_49` 触发拿起

只允许“结束冷却的上架商品”进入拖拽：

```lua
local bCanDrag = slot.Status == SteamSlotModel.SlotStatus.Occupied
    and model:GetSlotCooldownRemain(slotIdx) <= 0
    and tonumber(slot.ResID) ~= GOLD_RES_ID
```

金币槽目前不应该拖拽下架，除非后续策划明确金币也支持这种交互。

拿起的物品数据只需要满足 `PickupManager:_CreateGhost` 和外部目标判断：

```lua
local pickedItem = {
    ID        = slot.ResID,
    ItemID    = slot.ResID,
    Num       = slot.Quantity,
    _iconPath = TradeUtils.GetItemIconPath(slot.ResID),
}
```

因为 `_CreateGhost` 只需要能解析图标：

```399:485:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\Managers\PickupManager.lua
function PickupManager:_CreateGhost(itemData)
    ...
    local iconPath = self:_GetIconPath(itemData)
    if iconPath and iconPath ~= "" then
        if ghostWidget.IconImage then
            IconUtils:ApplyIconToImage(ghostWidget.IconImage, iconPath, "PickupGhost")
        end
    end
```

所以不需要伪装成完整的背包实例数据。

### 三、拖起时暂停交易行 Preview 拦截

现在主面板的 `OnPreviewMouseButtonDown` 会把槽位点击统一返回 `Handled`：

```670:697:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\System\UI\Game\TradeHouse\UI_TradeHouse_Main.lua
    if slot and Status and slot.Status == Status.Occupied then
        -- 占用：右键仅在非冷却时挂槽位菜单；冷却中提示；左键只收起已开菜单
        if isRight then
            ...
        else
            self:_CloseSlotMenu()
        end
    ...
    return UE.UWidgetBlueprintLibrary.Handled()
```

这里需要加一条分支：

- 左键按下；
- 命中 `WBP_Trade_Item_3`；
- 当前槽位“可拖拽下架”；
- 调用 `PickupManager:Pickup(...)`；
- 返回 `Handled`。

即：左键点击不再只是关闭菜单，而是进入“拿起”状态。

### 四、将背包和仓库注册为交易行下架目标

交易行打开时，将“当前已打开的背包/仓库主区域”注册成 `RegisterExternalDropTarget`：

```852:879:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\System\UI\Game\TradeHouse\UI_TradeHouse_Main.lua
function UI_TradeHouse_Main:_RegisterSlotDropTargets()
    local pickupMgr = _GDC.PickupManager
    ...
    pickupMgr:RegisterExternalDropTarget(self, btn, function(owner, pickedItem, sourceInfo)
        return owner:_OnSlotDropReceived(slotIdx, pickedItem, sourceInfo)
    end, "TradeHouseSlot")
```

可以在同一生命周期里额外注册两个目标：

- `UI_Furnace_Bag` 的根区域或列表区域
- `UI_Furnace_Storehouse` 的根区域或列表区域

这两个面板打开时本身已经调用：

```290:293:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\System\UI\Game\Furnace\Lightweight\Bag_And_Store\UI_Furnace_Bag.lua
if _GDC.PickupManager then
    _GDC.PickupManager:EnableDragMode(self, "ContainerType_Bag")
end
```

以及：

```32:35:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\System\UI\Game\Furnace\Lightweight\Bag_And_Store\UI_Furnace_Storehouse.lua
if _GDC.PickupManager then
    _GDC.PickupManager:EnableDragMode(self, "ContainerType_Warehouse")
end
```

但这两套 `EnableDragMode` 是用于“普通物品移动到容器格子”的路径，不能直接处理交易行下架。交易行下架必须在外部 Drop Target 回调中拦截。

### 五、外部 Drop Target 回调只处理交易行来源

推荐回调逻辑：

```lua
local function HandleTradeUnequipDrop(owner, pickedItem, sourceInfo)
    if not sourceInfo or sourceInfo.panelType ~= "TradeHouse" then
        return false
    end

    local slotIdx = tonumber(sourceInfo.slotIdx)
    if not slotIdx or slotIdx <= 0 then
        return false
    end

    return _GDC.SteamSlotManager:RequestUnequip(slotIdx)
end
```

这样无论拖到背包还是仓库，都只触发“原本的下架商品”协议。

之后服务端回包仍然走现有 Steam Slot 状态更新：

```473:475:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\System\UI\Game\TradeHouse\UI_TradeHouse_Main.lua
function UI_TradeHouse_Main:_OnSlotUpdated(slotIdx)
    self:_RefreshSlot(slotIdx)
end
```

## 六、在 PickupManager 中放行交易行外部目标

外部目标本身已经有兜底清理：

```1035:1085:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\Managers\PickupManager.lua
function PickupManager:_TryPlaceExternalDropTargetUnderCursor()
    ...
    if handled ~= false then
        -- 槽位回调通常会调用 DismissGhostIcon；如果没有清理，这里兜底移除幽灵状态
        if self._bActive then
            self:_Cleanup()
        end
        return true
    end
```

所以交易行拖出后，只要 Drop Target 命中背包/仓库并返回 `true`，`PickupManager` 会自动清理幽灵图标和拿起状态。

但需要注意：`PickupManager:_OnPickupDragEnded` 是由 `DragTileView` 拖拽结束触发的，而交易行槽位不是 `DragTileView`。

因此还要补一条“普通 Widget 拖起后的左键松开处理”。

当前 `PickupManager:_CheckLeftClickCancel` 只有装配槽源支持左键抬起触发 `_OnPickupDragEnded`：

```665:680:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\Managers\PickupManager.lua
    if self._isDragPlacing then
        -- 装配槽源（非 DragTileView）由 Lua 检测左键抬起 → 触发松手放置
        local srcInfo = self._sourceInfo
        if srcInfo and srcInfo.panelType == BagUtils.PanelType.AssemblySlot then
            ...
            elseif self._bLeftWasDown then
                self._bLeftWasDown = false
                self:_OnPickupDragEnded()
            end
        end
        return
    end
```

建议把交易行也纳入：

```lua
if srcInfo and (
    srcInfo.panelType == BagUtils.PanelType.AssemblySlot
    or srcInfo.panelType == "TradeHouse"
) then
    ...
end
```

并且交易行拿起后，把 `_isDragPlacing = true` 设置为启用，这样松开左键时才能走 `_OnPickupDragEnded` → 外部目标命中。

## 七、建议的完整交互流程

```mermaid
flowchart TD
    A[鼠标左键按下 WBP_Trade_Item_3.Button_49] --> B{是否可拖拽下架?}
    B -- 否 --> C[保持原有点击逻辑]
    B -- 是 --> D[PickupManager.Pickup]
    D --> E[创建幽灵图标并跟随鼠标]
    E --> F[拖动到背包或仓库区域]
    F --> G[松开左键]
    G --> H[_OnPickupDragEnded]
    H --> I[检测外部 DropTarget]
    I -- 命中背包/仓库 --> J[RequestUnequip slotIdx]
    I -- 未命中 --> K[取消拖拽]
    J --> L[服务端回包更新 SteamSlotModel]
    L --> M[交易行槽位刷新]
```

## 八、建议分两步落地

### 第一阶段：先支持拖到背包

因为 `_OpenBagForListing()` 已经在交易行流程中打开 `UI_Furnace_Bag`：

```903:920:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\System\UI\Game\TradeHouse\UI_TradeHouse_Main.lua
function UI_TradeHouse_Main:_OpenBagForListing()
    ...
    _GDC.SubWindowManager:OpenSubWindow(
        _GDC.WindowName.UI_Furnace_Bag,
        BuildingDetailCfg.ResolveRightTopSlot(),
        ...
    )
```

第一阶段只注册背包外部目标，风险最小。

### 第二阶段：支持拖到仓库

仓库面板是：

```291:291:f:\UEProj\GDCEditor\GoldenCityEditor\GoldenCity\Content\Script\Config\WindowName.lua
    UI_Furnace_Storehouse = "UI_Furnace_Storehouse",
```

需要进一步确认：

- 交易行打开时仓库是否已经打开；
- 仓库是否作为子窗体打开；
- 拖到仓库时是否仍触发“下架到背包”协议，而不是“下架到仓库”。

如果服务端下架协议结果固定回到背包，那么拖到仓库和拖到背包最终调用同一个 `RequestUnequip(slotIdx)` 即可，只是交互目标不同。

## 结论

推荐实现方式是：

1. 在 `UI_TradeHouse_Main` 中允许 `WBP_Trade_Item_3.Button_49` 左键触发 `PickupManager:Pickup`；
2. 为交易行拖拽设置专用 `sourceInfo.panelType = "TradeHouse"`；
3. 在 `PickupManager` 中让交易行源也能通过左键松开触发外部目标放置；
4. 将背包、仓库主区域注册为 `RegisterExternalDropTarget`；
5. Drop 回调只处理交易行来源，并调用 `SteamSlotManager:RequestUnequip(slotIdx)`；
6. 不走 `SendMoveSlotReq`，避免错误调用普通容器移动协议。

当前处于 ASK MODE，我先不修改文件。这个方案确认后，切换到 CRAFT MODE 即可开始实现。
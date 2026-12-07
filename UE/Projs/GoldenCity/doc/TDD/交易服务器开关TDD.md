# 交易服务器开关：实施方案（交给实现方的执行文档）

> 结论先行：**不新增协议位**。服务器已确认 `ClientFlagBit_SteamEnabled`（bit 2）就是交易总开关。
> 客户端把现有的编译期交易屏蔽（Godot `TradeFeatureSwitch` / UE P8 分支 `TradeManager:IsTradeUiEnabled`）
> 改为消费 `LoginRsp.ClientFlags` / `HeartbeatRsp.ClientFlags` 的同一位，实现运营在线开关、无需重登。

---

## 0. 硬性规则（实现时不得违反）

| # | 规则 |
|---|---|
| R1 | 开关**只认** `ClientFlags` 的 `ClientFlagBit_SteamEnabled`（bit 2）。1=交易开放；0=交易关闭。不得新增 bit，不得复用 `ClientReportFlagBit`（上行）。 |
| R2 | 服务器必须在 **LoginRsp 和 HeartbeatRsp 两处都下发该位**。客户端把"收到的心跳里没有该位"按 0 处理（即关闭）。这是本方案的协议契约，上线前必须与服务端联调确认。 |
| R3 | 首次收到服务器 `ClientFlags` 之前，两端默认 **开启**（保护本地编辑器直连、老服、未登录状态）。收到后一律以服务器为准。 |
| R4 | 关闭开关**只屏蔽客户端表现与交互**，不停止金币/金价数据链路。服务端必须同时拒绝 `Trade` / `SteamSlot` 请求，客户端开关不是安全边界。 |
| R5 | 关闭时**允许** `Unequip` / `BringBack` 这类"取回资产"的恢复操作继续走；只拦截新上架、打开交易界面、跳转 Steam 页面。避免账号里已上架的资产无法取回。 |
| R6 | 关闭瞬间必须收口：关闭已打开的交易行/交易详情页，并退出"上架模式"，避免玩家留在半开的界面里继续操作。 |
| R7 | 不得改写用户的右键菜单偏好存档；交易项隐藏期间，其它项的勾选保持原值。 |

---

## 1. 背景事实

### 1.1 协议（已存在，不需要改）

`DesignConfig/protocol/cs/goldencity.proto`：

```proto
enum ClientFlagBit {
  ClientFlagBit_LogWhitelist = 0;
  ClientFlagBit_VersionCheckEnabled = 1;
  ClientFlagBit_SteamEnabled = 2;  // 1=服务端已启用 Steam 链路；0=不走 Steam
}

message LoginRsp {
  ...
  uint32 ClientFlags = 27;   // 登录全量下发
}

message HeartbeatRsp {
  ...
  uint32 ClientFlags = 5;    // 心跳下发；运营改动下个心跳周期实时生效，无需重登
}
```

- UE 生成物：`GoldenCity/Content/Script/pb/EnumDef.lua` 的 `EnumDef.cs.ClientFlagBit.ClientFlagBit_SteamEnabled = 2`。
- Godot 生成物：`GoddotApp/scripts/Protocol/Generated/Goldencity.cs` 的 `ClientFlagBit.SteamEnabled = 2`、`LoginRsp.ClientFlags`、`HeartbeatRsp.ClientFlags`。
- 现有消费方只有 UE 的日志白名单（`Core/Log/ShippingLogControl.lua`），交易开关尚未被任何客户端消费。Godot 侧完全没有消费 `ClientFlags`。

### 1.2 网络链路

- **UE 直连**：UE 自己收 `LoginRsp` / `HeartbeatRsp`，入口是 `ConnectionService.lua` 的 `ApplyServerClientFlags(rsp, source)`。
- **UE 中继（Godot 持会话）**：Godot 的 `NetworkGateway` 会把每一帧服务器下行原样转给 UE，包括 `HeartbeatRsp`；UE 的 `_OnHeartbeatRsp` 照常触发。因此两端各自消费，不需要新增同步通道。
- **最小化场景**：UE 最小化 = 热驻留，UE 窗口隐藏、Godot 伴生窗口显示。Godot 窗口的「交易」按钮是此时唯一的可见入口；UE 隐藏期间仍能收到转发的心跳，玩家点「回到世界」时状态已同步（最多差一个心跳周期，≤5s）。

### 1.3 现有编译期屏蔽

- Godot：`scripts/GameLogic/TradeFeatureSwitch.cs` 的 `static readonly bool Enabled = true`，共 7 处判断（详见第 3 节）。
- UE：P8 分支提交 `f76c027a1` 引入 `TradeManager:IsTradeUiEnabled()`（常量 `TRADE_UI_ENABLED = false`）以及主界面入口/交易船气泡屏蔽。

### 1.4 关于 cherry-pick `f76c027a1`

已实际验证：`git apply --check` 失败（`UI_MainPage.lua:95` 上下文已漂移），**不能直接 cherry-pick**。
改为手工移植它的三处核心改动，并把常量来源换成服务器位图：

| 文件 | 移植内容 |
|---|---|
| `Managers/TradeManager.lua` | `IsTradeUiEnabled()` + `GotoTrade` 门禁；开关来源改为 `ClientFlags` |
| `System/UI/Game/MainPage/UI_MainPage.lua` | 交易图标显隐 + `Button_CoinInfo` 点击门禁 |
| `Config/ResidentBuildingConfig.lua` | 交易船 bubble 的 `isTrade` 标记 + 关闭时返回 nil |

P8 其它提交（K 线图、藏品、工坊等）属于"交易相关内容整体屏蔽"，**不在本方案范围**；本方案只做服务器开关需要的入口/功能门禁。

---

## 2. 开关语义与数据流

```
服务端配置（modules.server.enable_steam）
        │  1/0
        ▼
LoginRsp.ClientFlags ──┐
HeartbeatRsp.ClientFlags ─┤
        │                 │
        ├─ Godot: TradeFeatureManager 解析 bit2 → TradeFeatureSwitch.Enabled
        │                               → GameEvent.TradeFeatureChanged
        │                               → MainUI / HoverTip / MainCityGameMode / SettingsUI
        │
        └─ UE: ConnectionService.ApplyServerClientFlags → TradeManager:ApplyServerClientFlags
                                   → IsTradeUiEnabled()
                                   → TRADE_UI_ENABLED_CHANGED
                                   → UI_MainPage / 交易船气泡 / SteamSlotManager
```

状态迁移：

| 时刻 | 值 |
|---|---|
| 客户端启动 / 未收到任何 ClientFlags | 默认 `true`（开） |
| LoginRsp 到达 | 按 bit2 设定，并派发变化事件 |
| HeartbeatRsp 到达 | 按 bit2 设定；值变化才派发事件 |
| 1 → 0 | 隐藏入口 + 关闭已打开交易界面 + 退出上架模式 |
| 0 → 1 | 恢复入口；不自动重开任何界面 |
| 登出 / 切号（UE `OnClear`） | 清空服务器值，回到默认 `true`，等下一次 LoginRsp |

---

## 3. 入口清单（实现范围）

### 3.1 Godot（最小化伴生 UI）

| 入口 | 文件 | 处理 |
|---|---|---|
| 顶部「交易」按钮 `BtnMarket` | `scenes/MainUI/MainUI.tscn:955`、`scripts/UI/Main/MainUI.cs:546,562` | 显隐 |
| 资源栏「金币价格」块 + 间隔条 | `scripts/UI/Main/MainUI.cs:1688-1695` | 显隐 |
| 底栏金币面板点击 → Steam 市场 | `scripts/BottomBar.cs:269` | 点击拦截 |
| 右键菜单「交易」项 | `scripts/GameLevels/MainCity/MainCityGameMode.cs:2515-2518`、`:2649` | 构建时隐藏 + 点击兜底 |
| 设置页右键菜单「交易」行 | `scripts/UI/Settings/SettingsUI.cs:423-430` | 整行隐藏 |
| 悬浮提示「可交易/不可交易」 | `scripts/UI/HoverTip/HoverTipView.cs:131` | 标签隐藏 |
| 交易行打开统一拦截 | `scripts/GameLevels/MainCity/MainCityGameMode.cs:1055-1065` | 中央门禁 |
| 上架/Steam 外链 | `scripts/GameLogic/SteamSlotManager.cs` | 方法级兜底 |

### 3.2 UE（主界面 + 交易船）

| 入口 | 文件 | 处理 |
|---|---|---|
| 主界面「交易」图标 `UI_MainPage_TradeIcon_50` | `System/UI/Game/MainPage/UI_MainPage.lua:666-669` | 显隐 |
| 金币详情 `Button_CoinInfo` → `UI_Trade_Coin` | `UI_MainPage.lua:498-505` | 点击拦截 |
| 交易船点击 | `Config/BuildingDetailCfg.lua:87-95`、`Buildings/Actor/BP_Building_Trade.lua:47-54` | `TradeManager:GotoTrade` 中央门禁 |
| 交易船头顶气泡 | `Config/ResidentBuildingConfig.lua:45-49` | 关闭时返回 nil |
| 背包「资产交易」「交易记录」 | `System/UI/Game/Backpack/UI_Backpack_MainView.lua:275-276`、`:282-286` | `SteamSlotManager` 外链门禁 |
| 物品 Tips / 熔炉管理入口 | 调用 `TradeManager:GotoTrade` 的各处 | 中央门禁 |
| 背包右键快捷上架 | `System/UI/Game/Furnace/Lightweight/Bag_And_Store/UI_Furnace_Bag.lua:742` | `SteamSlotManager:TryListItem` 门禁 |
| Steam 外链（库存/市场/交易记录） | `Managers/SteamSlotManager.lua:349-360` | 方法级门禁 |
| 上架模式 | `Managers/SteamSlotManager.lua:151` | 进入门禁 + 关闭时退出 |

---

## 4. Godot 侧实施

### G1. 状态容器 `scripts/GameLogic/TradeFeatureSwitch.cs`

把 `static readonly bool Enabled = true` 改为可写运行时状态，保留静态访问以减少调用点改动：

```csharp
public static class TradeFeatureSwitch
{
    private static bool _enabled = true;       // 默认开：首次收到服务器位图前生效
    private static bool _hasServerValue;

    public static bool Enabled => _enabled;
    public static bool HasServerValue => _hasServerValue;

    /// <summary>写入服务器开关；返回是否发生变化。</summary>
    internal static bool Apply(bool enabled)
    {
        _hasServerValue = true;
        if (_enabled == enabled)
        {
            return false;
        }
        _enabled = enabled;
        return true;
    }
}
```

保留原有注释中"只屏蔽客户端显示与交互、数据层照常运行"的原则。

### G2. 新 Manager `scripts/GameLogic/TradeFeatureManager.cs`

```csharp
using Gc.Goldencity.Cs;

/// <summary>
/// 交易功能服务器开关：消费 LoginRsp/HeartbeatRsp.ClientFlags 的 ClientFlagBit_SteamEnabled 位。
/// 1=交易开放；0=关闭。首次收到位图前保持默认开启。
/// </summary>
public sealed class TradeFeatureManager : ManagerBase
{
    public override void Start()
    {
        if (Events != null)
        {
            Events.RegisterEvent(GameEvent.NetLoginRsp, this, OnNetLoginRsp);
            Events.RegisterEvent(GameEvent.NetHeartbeatRsp, this, OnNetHeartbeatRsp);
        }
        GD.Print($"[TradeFeature] Start → Enabled={TradeFeatureSwitch.Enabled}（默认开，等待服务器位图）");
    }

    public override void Dispose()
    {
        Events?.UnRegisterEventsOfRef(this);
    }

    public void DebugSetEnabled(bool enabled)
    {
        if (!TradeFeatureSwitch.Apply(enabled))
        {
            return;
        }
        GD.Print($"[TradeFeature][Debug] 手动切换 → {(enabled ? "开启" : "关闭")}");
        Events?.InvokeEvent(GameEvent.TradeFeatureChanged, enabled);
    }

    private void OnNetLoginRsp(object[] args)
    {
        var rsp = (args != null && args.Length > 0) ? args[0] as LoginRsp : null;
        Apply(rsp?.ClientFlags ?? 0, "LoginRsp");
    }

    private void OnNetHeartbeatRsp(object[] args)
    {
        var rsp = (args != null && args.Length > 0) ? args[0] as HeartbeatRsp : null;
        Apply(rsp?.ClientFlags ?? 0, "HeartbeatRsp");
    }

    private void Apply(uint clientFlags, string source)
    {
        bool enabled = (clientFlags & (1u << (int)ClientFlagBit.SteamEnabled)) != 0;
        if (!TradeFeatureSwitch.Apply(enabled))
        {
            return;
        }
        GD.Print($"[TradeFeature] {source} ClientFlags=0x{clientFlags:X} → 交易 {(enabled ? "开启" : "关闭")}");
        Events?.InvokeEvent(GameEvent.TradeFeatureChanged, enabled);
    }
}
```

注册：`scripts/GameRoot.cs` 的 `RegisterManagers`，放在 `SteamSlotManager` 之前（不依赖其它 Manager）。

### G3. 事件 `scripts/Framework/Event/GameEvent.cs`

在交易行事件段（`SteamSlotListConfirmRequested` 之后）追加：

```csharp
/// <summary>交易功能服务器开关变化。参数：<c>bool enabled</c>。</summary>
TradeFeatureChanged,
```

### G4. `MainUI.cs`

- 新增字段保存 `GoldRate` 块与 `Sep1` 节点引用，`InitResourceBar` 里按当前开关设置显隐（**改为双向设置**，原代码只隐藏不恢复）。
- `_Ready` 中注册 `GameEvent.TradeFeatureChanged`；`_ExitTree` 已有 `UnRegisterEventsOfRef(this)`，无需额外反注册。
- 回调：

```csharp
private void OnTradeFeatureChanged(object[] args)
{
    bool enabled = TradeFeatureSwitch.Enabled;
    if (_btnMarket != null) _btnMarket.Visible = enabled;
    if (_goldRateBox != null) _goldRateBox.Visible = enabled;
    if (_goldRateSeparator != null) _goldRateSeparator.Visible = enabled;
}
```

### G5. `HoverTipView.cs`

Tip 实例是复用的，只在 `_Ready` 设置一次不够。把可交易标签的显隐放到 `BindFooter`（每次显示 Tip 都会走）：

```csharp
if (_tradeableLabel != null)
    _tradeableLabel.Visible = TradeFeatureSwitch.Enabled;
```

### G6. `SettingsUI.cs`

设置面板每次打开重新实例化，不需要监听运行时事件。把 `BindRightClickMenuChecks` 改成：

- **始终绑定**所有项（包括「交易」），不再 `continue` 跳过；
- 绑定后统一设置该行显隐：`tradeRow.Visible = TradeFeatureSwitch.Enabled;`

这样不会读写存档，也不会因为跳绑定导致重新开启后需要重建绑定。

### G7. `MainCityGameMode.cs`

- 事件注册区新增 `Events.RegisterEvent(GameEvent.TradeFeatureChanged, this, OnTradeFeatureChanged);`，对应反注册。
- 回调：

```csharp
private void OnTradeFeatureChanged(object[] args)
{
    if (TradeFeatureSwitch.Enabled)
    {
        return;
    }
    // 关闭瞬间收口：交易面板关闭 → TradeMainPanel._ExitTree 内部退出上架模式并恢复背包布局
    CloseTradePanel();
}
```

- `OnMainUiMarketRequested` / `OpenTradePanel` 继续读 `TradeFeatureSwitch.Enabled`（已有）。

### G8. `SteamSlotManager.cs`（兜底）

在以下方法开头统一判断 `TradeFeatureSwitch.Enabled`，关闭时打日志并返回失败/直接返回：

- `EnterListingMode()`
- `RequestEquip(...)`
- `RequestEquipGold(...)`
- `TryListItem(...)`
- `OpenSteamInventoryPage()` / `OpenSteamMarketPage()` / `OpenTradeHistoryPage()`

**不拦截** `RequestUnequip` / `RequestBringBack`（R5）。

### G9. 测试入口（可选但建议）

`scripts/UI/Test/TestWindowLauncher.cs` 的网络测试区加两个按钮：

- 「交易开关」→ `TradeFeatureManager.DebugSetEnabled(!TradeFeatureSwitch.Enabled)`；
- 「解除覆盖」→ `TradeFeatureManager.DebugClearOverride()`。

**调试覆盖语义**：`DebugSetEnabled` 打开本地覆盖后，LoginRsp / HeartbeatRsp 只缓存最新
`ClientFlags`、不再写状态，避免测试值每 5s 被服务器心跳覆盖；`DebugClearOverride` 解除覆盖，
并立即按最近一次缓存的服务器位图恢复（没有服务器值时等下一次心跳自然收敛）。
覆盖只在进程内有效，不落盘；`OnClear`/重启后自动失效。

---

## 5. UE 侧实施

### U1. `Managers/TradeManager.lua`

替换 P8 的常量开关，改为服务器位图驱动：

```lua
-- 交易 UI 总开关：由服务器 ClientFlags.ClientFlagBit_SteamEnabled 驱动（1=开，0=关）。
-- 首次收到服务器位图前默认开启（本地联调 / 老服兜底）。
local TRADE_UI_DEFAULT_ENABLED = true

local function HasFlagBit(flags, bit)
    flags = tonumber(flags) or 0
    return math.floor(flags / (2 ^ bit)) % 2 == 1
end

function TradeManager:OnInit()
    self.__scope = _GDC.EnumScope.OnlyClient
    self._tradeUiEnabled = nil       -- nil = 尚未收到服务器位图
    self._tradeClientFlags = nil
    _GDC.Logger.Log("TradeManager", "OnInit → 初始化完成")
end

function TradeManager:OnClear()
    self._tradeUiEnabled = nil
    self._tradeClientFlags = nil
end

--- 交易 UI 是否开启（入口显隐和交易跳转统一看这里）
function TradeManager:IsTradeUiEnabled()
    if self._tradeUiEnabled == nil then
        return TRADE_UI_DEFAULT_ENABLED
    end
    return self._tradeUiEnabled
end

--- LoginRsp / HeartbeatRsp 的 ClientFlags → 交易 UI 开关（幂等）
function TradeManager:ApplyServerClientFlags(clientFlags, source)
    local flags = tonumber(clientFlags) or 0
    local enumDef = _GDC.EnumDef and _GDC.EnumDef.cs and _GDC.EnumDef.cs.ClientFlagBit
    local bit = (enumDef and enumDef.ClientFlagBit_SteamEnabled) or 2
    local enabled = HasFlagBit(flags, bit)

    local hadValue = self._tradeUiEnabled ~= nil
    local before = self:IsTradeUiEnabled()
    self._tradeUiEnabled = enabled
    self._tradeClientFlags = flags

    _GDC.Logger.Log("TradeManager", string.format(
        "ApplyServerClientFlags[%s] ClientFlags=0x%X bit%d=%d → 交易UI %s",
        tostring(source), flags, bit, enabled and 1 or 0, enabled and "开启" or "关闭"))

    if not hadValue or before ~= enabled then
        _GDC.EventManager:DispatchEvent(_GDC.EventEnum.TRADE_UI_ENABLED_CHANGED, enabled)
    end
    if not enabled then
        self:CloseTradeUi()
    end
end

--- 关闭所有交易相关界面并退出上架模式
function TradeManager:CloseTradeUi()
    local subMgr = _GDC.SubWindowManager
    if subMgr and subMgr.CloseSubWindowsByName then
        subMgr:CloseSubWindowsByName(_GDC.WindowName.WBP_Trade_Panel)
    end
    local tradeHouse = _GDC.UIManager
        and _GDC.UIManager:GetWindowInstance(_GDC.WindowName.UI_TradeHouse_Main)
    if tradeHouse and tradeHouse.CloseSelfView then
        tradeHouse:CloseSelfView()
    end
    if _GDC.UIManager then
        _GDC.UIManager:CloseWindow(_GDC.WindowName.UI_Trade_Coin)
    end
    local steamSlot = _GDC.SteamSlotManager
    if steamSlot and steamSlot.ExitListingMode then
        steamSlot:ExitListingMode()
    end
    _GDC.Logger.Log("TradeManager", "交易 UI 已关闭并退出上架模式")
end
```

`GotoTrade` 开头保留：

```lua
if not self:IsTradeUiEnabled() then
    _GDC.Logger.Log("TradeManager", "GotoTrade → 交易 UI 已关闭，忽略")
    return
end
```

删除不再使用的 `USE_STEAM_INVENTORY_FALLBACK` 常量及其注释块（与 P8 提交一致）。

### U2. `Managers/NetworkManager/ConnectionService.lua`

`ApplyServerClientFlags` 里追加（与 ShippingLogControl 同风格）：

```lua
if _GDC.TradeManager and _GDC.TradeManager.ApplyServerClientFlags then
    xpcall(function()
        _GDC.TradeManager:ApplyServerClientFlags(rsp.ClientFlags, source)
    end, _G.ErrorHandler)
end
```

### U3. `Core/Event/EventEnum.lua`

交易事件段追加：

```lua
TRADE_UI_ENABLED_CHANGED = "TRADE_UI_ENABLED_CHANGED",  -- 交易 UI 总开关变化，参数：enabled(boolean)
```

### U4. `System/UI/Game/MainPage/UI_MainPage.lua`

1. `InitUIEvent` 的 `Button_CoinInfo` 点击回调开头加：

```lua
if not (_GDC.TradeManager and _GDC.TradeManager:IsTradeUiEnabled()) then
    return
end
```

2. `InitMainPageIcon(self.UI_MainPage_TradeIcon_50, ...)` 之后调用 `self:_RefreshTradeEntryVisibility()`。
3. `InitEvent` 注册 `TRADE_UI_ENABLED_CHANGED`；`OnClose` 反注册。
4. 新增方法：

```lua
function UI_MainPage:_OnTradeUiEnabledChanged(enabled)
    self:_RefreshTradeEntryVisibility()
end

--- 交易入口显隐：缓存蓝图默认 Visibility，恢复时还原，避免把 SelfHitTestInvisible 改成 Visible
function UI_MainPage:_RefreshTradeEntryVisibility()
    local icon = self.UI_MainPage_TradeIcon_50
    if not icon then return end
    if self._tradeIconDefaultVisibility == nil then
        self._tradeIconDefaultVisibility = icon:GetVisibility()
    end
    local enabled = not _GDC.TradeManager or _GDC.TradeManager:IsTradeUiEnabled()
    icon:SetVisibility(enabled and self._tradeIconDefaultVisibility or UE.ESlateVisibility.Collapsed)
end
```

> 说明：金币数量与金价显示保持可见，只关闭"点开交易详情"的入口。P8 分支也是这个口径（仅门禁 `Button_CoinInfo`）。
> 若产品后续要求连金价块一起隐藏，再按 UMG 实际控件确认后追加，不在本方案内扩大范围。

### U5. `Config/ResidentBuildingConfig.lua`

移植 P8 改动：

```lua
[EnumOrFallback("BuildingType_TradeShip", 36)] = {
    name       = "交易船",  --@noloc
    bubbleIcon = "/Game/UI/Materials/Textures/MainUI/UI_Icon_Trade.UI_Icon_Trade",
    isTrade    = true,      -- 交易 UI 关闭时不显示该入口气泡
},

function ResidentBuildingConfig.GetBubbleIcon(buildingType)
    local entry = REGISTRY[buildingType]
    if not entry then return nil end
    if entry.isTrade and _GDC.TradeManager and _GDC.TradeManager.IsTradeUiEnabled
        and not _GDC.TradeManager:IsTradeUiEnabled() then
        return nil
    end
    ...
end
```

开关值变化时还要让已存在的气泡立即消失/恢复：`TradeManager:RefreshResidentTradeBubbles()` 遍历
`BuildingManager:GetAllBuildingActors()`，对每个 actor 调一次幂等的 `_RefreshLockedBubble()`。

### U6. `Managers/SteamSlotManager.lua`

文件顶部加本地辅助：

```lua
local function IsTradeUiEnabled()
    local mgr = _GDC.TradeManager
    return not mgr or not mgr.IsTradeUiEnabled or mgr:IsTradeUiEnabled()
end
```

在以下方法开头拦截（返回 `false`，需要提示的复用 `LOC("LUA__UI_MainPage__f19fa2b0")`「功能暂未开启」）：

- `EnterListingMode()`
- `TryListItem(itemData, slotIdx)`
- `RequestEquip(...)`
- `RequestEquipGold(...)`
- `RefreshSteamInventory()`
- `OpenSteamInventoryPage()` / `OpenSteamMarketPage()` / `OpenTradeHistoryPage()`

**不拦截** `RequestUnequip` / `RequestBringBack`（R5）。

### U7. GM 测试命令 `GM/UIGMCmd.lua`

> 该文件当前有未提交的「幸存者投靠」相关改动，新增命令不要动那段，放在交易 GM 区（`trade_gold_confirm` 附近）。

```lua
["trade_switch"] = {
    formatName = "交易开关",
    desc    = "模拟服务器 ClientFlags.ClientFlagBit_SteamEnabled。trade_switch 1=开，0=关；"
        .. "GM 覆盖生效后心跳不会覆盖测试值，用 trade_switch_reset 恢复",
    params  = {
        { name = "enabled", type = "number", required = false, default = 0, desc = "1=开 0=关" },
    },
    handler = function(_parts, enabled)
        local mgr = _GDC.TradeManager
        if not mgr or not mgr.DebugSetTradeUiEnabled then
            return "TradeManager 未就绪"
        end
        local on = tonumber(enabled) == 1
        mgr:DebugSetTradeUiEnabled(on)
        return (on and "交易 UI 已模拟开启" or "交易 UI 已模拟关闭") .. "（已锁定，不再被心跳覆盖）"
    end,
},

["trade_switch_reset"] = {
    formatName = "恢复交易开关",
    desc    = "解除 GM 交易开关覆盖，立即恢复服务器 ClientFlagBit_SteamEnabled 的值。trade_switch_reset",
    params  = {},
    handler = function(_parts)
        local mgr = _GDC.TradeManager
        if not mgr or not mgr.DebugClearTradeUiOverride then
            return "TradeManager 未就绪"
        end
        mgr:DebugClearTradeUiOverride()
        return "已解除 GM 覆盖，按服务器开关恢复"
    end,
},
```

**GM 覆盖语义**：`DebugSetTradeUiEnabled` 后 `ApplyServerClientFlags` 只缓存 `ClientFlags`、不写入，
心跳（5s）不会覆盖测试值；`DebugClearTradeUiOverride` 解除覆盖并立即用最近一次缓存恢复。
覆盖只在进程内有效，`OnClear`/重启后自动失效。

---

## 6. 测试用例

| # | 场景 | 预期 |
|---|---|---|
| T1 | 登录时 bit=1 | 两端交易入口正常；交易功能可用 |
| T2 | 登录时 bit=0 | Godot 顶部「交易」、金价块、右键「交易」、设置行、HoverTip 标签隐藏；UE 交易图标隐藏、交易船气泡消失、金币详情点不开 |
| T3 | 在线中服务器改 0 | 下一个心跳（≤5s）内入口消失；已打开的交易行/交易面板关闭；上架模式退出 |
| T4 | 在线中恢复 1 | 不重登，入口恢复；不自动重开面板 |
| T5 | UE 最小化（热驻留）期间改 0 | Godot 入口立即隐藏；回到大世界后 UE 入口同为隐藏 |
| T6 | 直接点交易船（bit=0） | 不打开面板；`GotoTrade` 日志显示已忽略 |
| T7 | bit=0 时右键背包物品 | 不进入上架流程；`TryListItem` 拦截 |
| T8 | bit=0 时点「资产交易/交易记录/Steam 市场」 | 不打开外链；toast「功能暂未开启」 |
| T9 | 关闭期间改右键菜单其它项 | 交易项不写存档；恢复后原偏好保留 |
| T10 | 编辑器 UE 直连（无 Godot 代理） | 同样按 LoginRsp/HeartbeatRsp 生效 |
| T11 | 老服/未下发位图 | 默认开启；日志明确显示等待服务器位图 |
| T12 | GM/调试覆盖后等 2 个心跳（≥10s） | 测试值保持不变，不被服务器位图覆盖；日志只提示一次「调试覆盖生效，忽略服务器位图」 |
| T13 | 执行 `trade_switch_reset` / 点「解除覆盖」 | 立即按最近一次服务器位图恢复；无需等下一次心跳 |

---

## 7. 风险与回退

| 风险 | 处理 |
|---|---|
| 服务端只在 LoginRsp 下发、HeartbeatRsp 下发 0 | 客户端会在登录 5s 后把交易关掉。**上线前必须联调确认心跳也携带该位**（R2）。 |
| 服务端配置与运营预期不一致 | 客户端只做表现；以服务端 `modules.server.enable_steam` 为准。 |
| 关闭时玩家正在上架 | 关闭面板 + `ExitListingMode`；已提交的协议请求由服务端处理。Steam 外部页面无法回收。 |
| 已上架资产无法取回 | 明确不拦截 `Unequip` / `BringBack`（R5）；界面关闭后仍可通过重新开启或服务端支持取回。 |
| 旧客户端不认识该位 | 本次改动只消费已有位，旧客户端行为不变（编译期开关默认开）。 |
| `UI_MainPage_OverlapBottom_JiaoYi`（主界面底部金价滚动条里的 `Button_trade`） | 该控件由 UMG 内嵌、Lua 侧未暴露变量，本次只在 `GotoTrade` 中央门禁拦截点击；控件本体仍显示。若产品要求一并隐藏，需要蓝图暴露变量后调用其 `SetLocked(true)`。 |
| Godot 设置页 / 右键菜单在开关切换瞬间仍可见 | 两者都是每次打开重新构建：设置页重新构建时读当前开关，右键菜单构建时强制隐藏 Trade；切换发生在已打开期间时，点击入口仍被中央门禁拦截，下次打开即按新状态显示。 |
| 回退 | 客户端：`TradeFeatureSwitch` / `TRADE_UI_DEFAULT_ENABLED` 可临时改回常量；服务端：把 bit 置 1 即恢复。 |

---

## 8. 变更清单

### Godot（GoddotApp）

- [x] `scripts/GameLogic/TradeFeatureSwitch.cs`：常量 → 可写运行时状态
- [x] 新增 `scripts/GameLogic/TradeFeatureManager.cs`
- [x] `scripts/GameRoot.cs`：注册 Manager
- [x] `scripts/Framework/Event/GameEvent.cs`：`TradeFeatureChanged`
- [x] `scripts/UI/Main/MainUI.cs`：交易按钮 + 金价块双向显隐
- [x] `scripts/UI/HoverTip/HoverTipView.cs`：可交易标签按当前开关显示
- [x] `scripts/UI/Settings/SettingsUI.cs`：始终绑定，按开关隐藏整行
- [x] `scripts/GameLevels/MainCity/MainCityGameMode.cs`：关闭时收口交易面板
- [x] `scripts/GameLogic/SteamSlotManager.cs`：上架/外链兜底门禁
- [x] `scripts/UI/Test/TestWindowLauncher.cs`：调试按钮（交易开关 + 解除覆盖，覆盖期间心跳不写入）

### UE（GoldenCity/Content/Script）

- [x] `Managers/TradeManager.lua`：服务器位图驱动 + `CloseTradeUi`
- [x] `Managers/NetworkManager/ConnectionService.lua`：`ApplyServerClientFlags` 接入
- [x] `Core/Event/EventEnum.lua`：`TRADE_UI_ENABLED_CHANGED`
- [x] `System/UI/Game/MainPage/UI_MainPage.lua`：交易图标显隐 + 金币详情门禁 + 事件
- [x] `Config/ResidentBuildingConfig.lua`：交易船气泡关闭时隐藏
- [x] `Managers/SteamSlotManager.lua`：上架/外链门禁
- [x] `GM/UIGMCmd.lua`：`trade_switch` / `trade_switch_reset` 测试命令（GM 覆盖期间心跳不写入）

### 协议

- 无改动（复用 `ClientFlagBit_SteamEnabled = 2`）。不需要重新生成 pb。

---

## 9. 实施记录（实现后补充）

| 日期 | 实施人 | 内容 | 备注 |
|---|---|---|---|
| 2026-11-16 | Claude Code | 按本 TDD 完成 Godot + UE 两端接入；复用 `ClientFlagBit_SteamEnabled`，未改协议 | Godot `dotnet build` 通过；UE 侧待编辑器/真机联调（重点验证 HeartbeatRsp 是否携带 bit2） |

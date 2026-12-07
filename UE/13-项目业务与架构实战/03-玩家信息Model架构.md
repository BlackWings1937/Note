# 13.3 玩家信息 Model 架构

> 玩家信息架构的核心不是“多建几个 Model”，而是把网络连接、数据缓存和界面展示拆成三层：`ConnectionService` 管连接与登录，Model 管数据与事件，UI 只订阅事件并渲染。

## 13.3.1 背景：UI 直连网络的问题

在改造前，`FirstWindow.lua` 这类界面同时承担了连接、认证、心跳、重连和数据显示。随着界面增多，会出现：

- 每个界面都要理解登录流程和协议字段；
- 网络状态与 UI 生命周期耦合，界面关闭可能影响连接；
- 数据没有唯一来源，多个界面各自缓存，容易不一致；
- 断线重连、心跳校时等逻辑散落在业务代码里，难以复用和测试。

目标结构是：

```mermaid
graph TB
    subgraph "服务端下行"
        LoginRsp["LoginRsp<br/>Base / Score / Building"]
        ScoreRsp["ScoreRsp（推送）"]
        BuildingRsp["BuildingRsp"]
        HeartbeatRsp["HeartbeatRsp"]
    end

    subgraph "Model 层"
        PM["PlayerModel<br/>RoleID, Name"]
        SM["ScoreModel<br/>ScoreType → value"]
        BM["BuildingModel<br/>ID → BuildingData"]
        TM["TimeModel<br/>服务端时间同步"]
    end

    subgraph "UI / 业务层"
        UI1["建筑面板"]
        UI2["资源 HUD"]
        UI3["玩家信息"]
    end

    LoginRsp --> PM
    LoginRsp --> SM
    LoginRsp --> BM
    ScoreRsp --> SM
    BuildingRsp --> BM
    HeartbeatRsp --> TM
    PM --> UI3
    SM --> UI2
    BM --> UI1
```

职责边界：

| 层 | 负责 | 不负责 |
|---|---|---|
| `ConnectionService` | 连接、认证、心跳、重连、登录状态、把 LoginRsp 分发给 Model | 具体业务数据的查询与展示 |
| Model | 持有数据、消费增量推送、派发事件、提供查询接口 | 网络连接、界面控件 |
| UI | 订阅 Model 事件、调用查询接口、刷新控件 | 直接处理协议包、维护全局数据 |

## 13.3.2 运行时 Model 结构

建议目录：

```text
Content/Script/
  Model/
    PlayerModel.lua      -- 角色基础信息
    ScoreModel.lua       -- 积分/资源
    BuildingModel.lua    -- 建筑
```

| Model | 数据 | 更新来源 |
|---|---|---|
| `PlayerModel` | 角色基础信息：`RoleID`、`Name` | `LoginRsp.Base` |
| `ScoreModel` | 积分/资源：`map<ScoreType, value>` | `LoginRsp.Score`、`NET_ON_SCORE_RSP` |
| `BuildingModel` | 建筑：`map<ID, BuildingData>` | `LoginRsp.Building`、`NET_ON_BUILDING_RSP` |
| `TimeModel` | 服务端时间同步 | `HeartbeatRsp` |

每个 Model 统一继承 `_GDC.BaseModel`，并在 `BaseModelConfig` 中预注册：

```lua
function BaseModelConfig.ClientAndServer()
    _GDC.ModelManager = require("Managers.ModelManager")
    _GDC.ModelManager:PreAdd("PlayerModel",   "Model.PlayerModel")
    _GDC.ModelManager:PreAdd("ScoreModel",    "Model.ScoreModel")
    _GDC.ModelManager:PreAdd("BuildingModel", "Model.BuildingModel")
end
```

## 13.3.3 以 `BuildingModel` 为例

```lua
-- BuildingModel.lua
local BuildingModel = _GDC.Class("BuildingModel", _GDC.BaseModel)

BuildingModel.Events = {
    BUILDING_DATA_INIT       = "BuildingModel_DataInit",
    BUILDING_UPGRADED        = "BuildingModel_Upgraded",
    BUILDING_UPDATED         = "BuildingModel_Updated",
    BUILDING_LABORER_CHANGED = "BuildingModel_LaborerChanged",
}

function BuildingModel:OnInit()
    self._BuildingMap = {}  -- map<ID, BuildingData>
end

-- 全量初始化（LoginRsp 下发）
function BuildingModel:InitFromLoginData(buildingData)
    self._BuildingMap = {}
    if buildingData and buildingData.Building then
        for id, data in pairs(buildingData.Building) do
            self._BuildingMap[id] = data
        end
    end
    self:DispatchEvent(self.Events.BUILDING_DATA_INIT)
end

-- 增量更新（BuildingRsp 下发）
function BuildingModel:OnBuildingUpgradeRsp(rsp)
    local id = rsp.ID
    local existing = self._BuildingMap[id] or {}
    existing.Level = rsp.Level
    existing.CurrUpgradeSec = rsp.UpgradeSec
    self._BuildingMap[id] = existing
    self:DispatchEvent(self.Events.BUILDING_UPGRADED, id, existing)
end

-- 查询接口
function BuildingModel:GetBuildingData(id)
    return self._BuildingMap[id]
end

function BuildingModel:GetAllBuildings()
    return self._BuildingMap
end
```

要点：

1. **数据容器私有**：`_BuildingMap` 只在 Model 内维护，外部通过查询接口读取。
2. **全量与增量分离**：`InitFromLoginData` 重建整表并派发初始化事件；`OnBuildingUpgradeRsp` 只改动单条并派发增量事件。
3. **事件常量集中声明**：`BuildingModel.Events` 避免 UI 侧散落字符串。
4. **增量更新复用旧表项**：`existing = self._BuildingMap[id] or {}`，保留未在 Rsp 中出现的字段。
5. **事件携带上下文**：`BUILDING_UPGRADED` 同时传 `id` 和更新后的数据，UI 可以做局部刷新。

增量推送通过 Model 自己监听网络事件：

```lua
function BuildingModel:BindAllNotify()
    self:AddListener(_GDC.EventEnum.NET_ON_BUILDING_RSP, self, self.OnBuildingRsp)
end
```

## 13.3.4 数据流：从登录到 UI

1. `ConnectionService` 收到 `LoginRsp` 后，把数据分发给各 Model：

   ```lua
   function ConnectionService:OnLoginRsp(rsp)
       _GDC.Models.PlayerModel:InitFromLoginData(rsp.Base)
       _GDC.Models.ScoreModel:InitFromLoginData(rsp.Score)
       _GDC.Models.BuildingModel:InitFromLoginData(rsp.Building)
       self._state = State.LoggedIn
       _GDC.EventManager:DispatchEvent("SESSION_LOGGED_IN")
   end
   ```

2. 后续增量推送由各 Model 自己监听并更新。
3. UI 只监听 Model 事件，不直接处理网络协议：

   ```lua
   function BuildingPanel:OnOpen()
       _GDC.Models.BuildingModel:AddListener(
           BuildingModel.Events.BUILDING_UPGRADED, self, self.OnBuildingUpgraded)
       self:RefreshAll(_GDC.Models.BuildingModel:GetAllBuildings())
   end
   ```

```mermaid
sequenceDiagram
    participant S as 服务端
    participant C as ConnectionService
    participant M as BuildingModel
    participant U as BuildingPanel
    S->>C: LoginRsp
    C->>M: InitFromLoginData(rsp.Building)
    M->>M: 重建 _BuildingMap 并派发 DATA_INIT
    M-->>U: BUILDING_DATA_INIT
    U->>M: GetAllBuildings()
    S->>C: BuildingRsp（增量）
    C->>M: NET_ON_BUILDING_RSP
    M->>M: 更新单条并派发 UPGRADED
    M-->>U: BUILDING_UPGRADED(id, data)
    U->>U: 局部刷新
```

这套流向的关键是**单向依赖**：UI 依赖 Model，Model 依赖网络事件，网络连接由 Manager 管理。UI 关闭时只注销自己的监听，不影响数据和连接。

## 13.3.5 以 `FirstWindow.lua` 为例使用 Model

```lua
-- 改造后的 FirstWindow.lua（示意）
local FirstWindow = UnLua.Class("Core.UI.BaseViewClass")

function FirstWindow:OnOpen(Data)
    FirstWindow.Super.OnOpen(self)
    self:InitUI()
end

function FirstWindow:InitUI()
    -- 纯 UI 逻辑：显示、刷新
    self:RefreshPlayerInfo()
    self:RefreshBuildings()

    -- 监听 Model 数据变化
    _GDC.Models.BuildingModel:AddListener(
        "BuildingModel_DataInit", self, self.RefreshBuildings)
    _GDC.Models.ScoreModel:AddListener(
        "ScoreModel_DataInit", self, self.RefreshResources)
end

function FirstWindow:RefreshPlayerInfo()
    local playerData = _GDC.Models.PlayerModel:GetPlayerData()
    if playerData then
        self.TextBlock:SetText("玩家: " .. playerData.Name)
    end
end

-- ... 不再有任何网络连接、心跳、登录的代码
```

改造后的界面只做三件事：调用 Model 查询接口取当前数据、注册 Model 事件、在事件回调中刷新控件。网络连接完全由 `ConnectionService` 管理。

配套约束：

- `OnOpen` 注册监听，`OnClose` 必须用 `RemoveListener` 或等价接口注销，避免窗口关闭后仍被 Model 回调持有。
- 事件回调只做展示层工作，不反向修改 Model；需要改数据时调用 Model 的业务接口。
- 界面首次打开时先主动拉一次全量数据，再监听增量事件，避免“打开前已更新、打开后没刷新”。

## 13.3.6 整体改造清单

```mermaid
graph LR
    subgraph "Step 1 连接管理"
        A1["新建 ConnectionService.lua<br/>继承 BaseManager"]
        A2["迁移连接/认证/心跳/重连"]
        A3["BaseManagerConfig 注册"]
    end
    subgraph "Step 2 数据 Model"
        B1["PlayerModel"]
        B2["ScoreModel"]
        B3["BuildingModel"]
        B4["BaseModelConfig 注册"]
    end
    subgraph "Step 3 打通数据流"
        C1["ConnectionService 分发 LoginRsp"]
        C2["Model 监听增量 Rsp"]
        C3["NetworkManager 补 BindNotify/UnbindNotify"]
    end
    subgraph "Step 4 UI 改造"
        D1["FirstWindow 移除网络代码"]
        D2["新建正式面板，只与 Model 交互"]
    end
    A1 --> A2 --> A3
    B1 --> B4
    B2 --> B4
    B3 --> B4
    A3 --> C1
    B4 --> C2
    C1 --> C3 --> D1 --> D2
```

| 步骤 | 内容 | 验收 |
|---|---|---|
| 1 连接管理 | 新建 `ConnectionService.lua`（继承 `BaseManager`），迁移连接/认证/心跳/重连，并在 `BaseManagerConfig` 注册 | 登录、断线重连、心跳不再依赖任何 UI |
| 2 数据 Model | 新建 `PlayerModel` / `ScoreModel` / `BuildingModel`，在 `BaseModelConfig` 注册 | 登录后各 Model 能拿到全量数据 |
| 3 打通数据流 | `ConnectionService` 监听 `LoginRsp` 并分发；Model 监听增量 Rsp；`NetworkManager` 补 `BindNotify` / `UnbindNotify` | 增量推送能更新 Model 并派发事件 |
| 4 UI 改造 | `FirstWindow` 移除网络代码，改为监听 Model 事件；新建正式面板只与 Model 交互 | 界面关闭不影响连接，重开能恢复显示 |

## 13.3.7 与本地存档的关系

项目原有 `GameInstance.lua` 中基于 `BP_SaveGM` + `SaveGameToSlot` 的本地存档系统。在纯 CS 架构下，推荐“服务端为权威，本地做缓存”：

- `LoginRsp` 数据写入本地缓存（SaveGame 或简单 JSON）；
- 断网时用于展示上次数据，但不可操作；
- 联网后以服务端全量快照覆盖，避免本地缓存与服务器状态冲突。

适合需要离线浏览的场景。文档未明确缓存的具体序列化格式与失效策略，落地时需补充。

## 13.3.8 检查清单

- [ ] `ConnectionService` 独立管理连接、认证、心跳和重连；
- [ ] 每个 Model 有明确的单一数据职责和私有容器；
- [ ] Model 在 `BaseModelConfig` 注册，Manager 在 `BaseManagerConfig` 注册；
- [ ] 登录全量初始化与增量推送分离；
- [ ] Model 事件常量集中声明，事件携带必要上下文；
- [ ] UI 只监听 Model 事件并调用查询接口，不直接消费协议；
- [ ] UI 打开时先拉全量，再监听增量；
- [ ] `OnClose` 注销所有 Model 监听；
- [ ] 断线重登后数据能完整恢复；
- [ ] 本地缓存只用于离线展示，不作为权威数据源。

## 相关章节

- [13.1 交易行系统开发](01-交易行系统开发.md)：`SteamSlotModel` / `SteamSlotManager` 的分层实践。
- [13.2 科技树原型开发](02-科技树原型开发.md)：`TechTreeModel` 的接口契约与事件驱动。
- 第 02 章 资源管理与 Lua 框架：`BaseModel`、`BaseManager`、`ModelManager`、`EventManager` 与 UnLua 类系统。
- 第 07 章 网络与通信：`LoginRsp`、增量 Rsp、心跳与重连的连接层实现。
- 第 10 章 桌面子窗口系统：UI 生命周期与句柄清理，可与 Model 监听注销对照。

## 来源

- `Projs/GoldenCity/doc/玩家信息架构.txt`
  - “玩家数据的运行时 Model 结构”
  - “每个 Model 的职责和结构（以 BuildingModel 为例）”
  - “在 BaseModelConfig 中注册”“数据流向”
  - “与现有本地存档系统的关系”
  - “三、以 FirstWindow.lua 为例子如何使用 Model”
  - “四、整体改造清单”

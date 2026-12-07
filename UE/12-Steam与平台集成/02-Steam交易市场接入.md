# 12.2 Steam 交易市场接入

> 一句话定位：交易行把游戏内道具通过服务端 Grant/Revoke 挂到 Steam 库存，再用 Overlay 引导玩家完成市场操作；客户端必须把「受理」「最终状态」「取回去向」「登录态」四件事分清。

## 背景

旧版交易入口是黄金 K 线页，只提供跳转。新需求要求完整的 Steam 市场交易行：

- 玩家把背包道具上架到 Steam 库存；
- 槽位显示 `Empty / Equipping / Occupied / Unequipping` 等状态；
- 冷却、上架、取回由服务端权威控制；
- 背包满时取回走邮件；
- 购买到货、成交通知通过邮件承接。

协议载体是 `steamslot.proto`。服务端能力已基本就绪，客户端协议层已有发包接口与事件分发。文档盘点时 `OnSteamSlotRsp` 仍只打日志、没有 Model 消费、UI 空白；后续计划中 P0 数据层与 P1 脚本已完成，蓝图待建。本章只讨论 **Steam 市场相关的平台交互与协议边界**；槽位渲染、拖拽、弹窗布局等 UI/数据层实现细节归第 13 章 13-01。

## 核心原理

### 协议能力盘点

| 协议 | 对应功能 | 客户端关注点 |
|:-----|:---------|:-------------|
| `SteamSlotSubMsg_Query` | 打开交易行，拉取槽位快照与未绑定库存 | 首屏数据来源 |
| `SteamSlotSubMsg_Equip` | 上架：背包 InstanceID → Steam 库存并挂槽位 | Rsp 仅表示受理 |
| `SteamSlotSubMsg_Unequip` | 取回：槽位 → 背包 | 背包满可能转邮件 |
| `SteamSlotSubMsg_UpdateNty` | 单槽状态推送 | 最终状态以此为准 |
| `SteamSlotSubMsg_BringBackUnbound` | 未绑定 Steam 库存道具拉回 | 增量未绑定列表 |
| `UnboundNty` | 未绑定库存增量 diff | 同步显示 |
| `SteamSlotData.CooldownEndTime` | 格子冷却结束时间戳 | 服务端权威时间 |
| `LoginRsp.SteamSlot` | 登录全量快照 | 断线重登恢复 |

### 槽位状态机

```mermaid
stateDiagram-v2
    [*] --> Empty
    Empty --> Equipping : EquipReq 受理
    Equipping --> Occupied : UpdateNty 成功
    Equipping --> Empty : 失败/取消
    Occupied --> Unequipping : UnequipReq 受理
    Unequipping --> Empty : UpdateNty 取回完成
    Unequipping --> Occupied : 失败
```

两个关键约束：

1. **受理 ≠ 成功**：`Equip` / `Unequip` 的 Rsp 只表示服务端已入队，最终状态必须等 `UpdateNty`。UI 在受理后应立即锁定槽位，防止双击重复上架。
2. **冷却由服务端时间决定**：`SteamSlotModel` 监听 `NET_ON_HEARTBEAT_RSP`，用 `ServerTime - os.time()` 计算偏移，再对 `CooldownEndTime` 求差。这样修改本地系统时间无法跳过冷却。

### 登录与断线恢复

- 登录回包 `LoginRsp.SteamSlot` 携带全量槽位快照，断线重登后可恢复，不依赖本地缓存。
- 打开交易行时先走 `Query` 拉取最新快照与未绑定库存。
- 心跳同时承担时间校准职责，因此心跳中断会连带影响冷却显示；这与第 7 章的心跳链路直接相关。

## 协议与实现

### Steam Overlay 跳转

三个入口复用 [12.1](01-Steam游戏内覆盖与网页拉起.md) 的封装：

| 按钮 | 目标 | 说明 |
|:-----|:-----|:-----|
| 查看库存 | `SELL_INVENTORY_URL` | 上架后引导玩家到 Steam 库存确认 |
| 查看市场 | `STEAM_MARKET_URL` | 浏览该 AppID 的市场 |
| 交易记录 | `TRADE_HISTORY_URL` | 查看历史交易 |

调用统一收拢在 `SteamSlotManager`，避免每个 UI 各自拼 URL。Overlay 只能“打开页面”，不能告诉游戏玩家是否完成操作，因此交易状态仍以服务端推送为准。

### 上架（Equip）

```mermaid
sequenceDiagram
    participant UI as 交易行 UI
    participant SM as SteamSlotManager
    participant Server as 游戏服务器
    participant Steam as Steam 库存

    UI->>SM: 拖拽/右键上架 InstanceID
    SM->>SM: 可交易性与槽位前置校验
    SM->>Server: SteamSlotEquipReq(InstanceID)
    Server-->>SM: SteamSlotEquipRsp（已受理）
    SM->>UI: 锁槽位，显示 Equipping
    Server->>Steam: Grant 物品
    Steam-->>Server: 结果
    Server-->>SM: UpdateNty（Occupied / 失败）
    SM->>UI: 解锁并刷新最终状态
```

上架前的校验：

| 校验 | 依据 | 状态 |
|:-----|:-----|:-----|
| Steam 侧是否可交易 | `USteamInventoryLuaBinding.IsItemTradable / IsDefinitionTradable` | 已有 |
| 是否装有配件 | 游戏内实例属性 | 字段路径待确认 |
| 槽位是否为空/冷却中 | `SteamSlotData` | 已有 |
| Steam 登录态 | 异步认证事件 / 近似判定 | 同步接口待补 |

`TradeUtils.IsItemListable()` 已搭好“Steam 可交易 + 配件挂载”的双重判定框架，配件字段路径留有 TODO（见 Q3）。

### 取回（Unequip）与邮件

取回的目标位置有两种：

| 场景 | 结果 | 客户端提示 |
|:-----|:-----|:-----------|
| 背包未满 | 退回背包 | 物品已退回背包 |
| 背包已满 | 服务端发邮件 | 背包已满，物品已发送至邮件 |

冷却期内允许取回，但**槽位冷却仍会继续**；入库确认文案需要明确这一点。

当前协议的缺口是：`SteamSlotUnequipRsp` 只回槽位快照，没有“物品去向”字段，客户端无法可靠区分“回背包”还是“发邮件”。建议服务端增加 `bool bSentByMail`，不要依赖客户端本地预判背包容量——背包变化与 Revoke 回执存在时序竞争（见 Q5）。

### 邮件链路

邮件系统客户端零改动即可复用：

- `MailManager` 负责登录拉取与 FunctionID 门禁；
- `MailModel` 负责全量缓存、红点计数、`UpdateNty` 推送；
- 服务端在以下场景发邮件：
  - 取回时背包已满；
  - Steam 市场购买到货；
  - 成交通知（是否发送待策划确认）。

客户端只需新增邮件模板配置与 toast 文案，不新建邮件消费链路。

### Steam 登录态同步

客户端目前只有两种能力：

1. `NET_ON_STEAM_AUTH_INFO` 事件：异步，登录流程使用；
2. `OpenSteamOverlayToWebPage()` 返回 `bool`：只能事后判断 Overlay 调用失败。

策划要求上架前校验“是否已登录 Steam”。同步接口 `IsSteamLoggedIn()` 是否已有、能否新增，文档未明确，需要 C++ 绑定层确认。在接口落地前，客户端用：

```lua
local steamInventoryManager = CreateSteamInventoryManager()
local bApproxLoggedIn = (steamInventoryManager ~= nil)
```

做近似判定，并在失败时提示“请先登录 Steam 账号”。这只是兜底，不等价于真实登录态。

### 功能门禁

现状与需求的冲突：

| 来源 | 要求 |
|:-----|:-----|
| 现行代码 | `TradeManager:GotoTrade()` 有 `FunctionID_Trade` 门禁，未解锁飘字“大熔炉3级解锁” |
| 新策划案 | 默认开启，主界面常驻入口，无等级/关卡门槛 |

客户端两种都支持，只需改一处；最终是否移除门禁、保留何种解锁条件待策划确认（Q4）。在结论明确前，不要同时维护两套入口逻辑。

### 金币上架（Stub）

`SteamSlotEquipReq` 只接受背包道具的 `InstanceID`，而金币是 `ScoreModel` 中的数值，没有 InstanceID，现有协议无法表达“上架金币”。

客户端已完成：

- `UI_TradeHouse_SellGold` 弹窗与数量校验；
- `SteamSlotManager:RequestEquipGold()` 接口占位。

协议方案二选一（待服务端评估）：

- 新增 `EquipGold { SlotIdx, Amount }` 子消息；
- 把金币包装成虚拟道具实例，复用 Equip。

数量单位、单次上限、税率均由服务端/策划确认（Q2、Q7）。

### 待对齐协议问题

| 编号 | 问题 | 影响 | 当前客户端状态 |
|:-----|:-----|:-----|:---------------|
| Q1 | 槽位 4 个还是 5 个 | 渲染数量与常量 | 已配置化 `SLOT_COUNT = 5`，服务端下发几个渲染几个 |
| Q2 | 金币上架无协议 | 金币交易不可用 | UI 与校验完成，发包为 stub |
| Q3 | tradeStatus 来源 | 配件物品置灰判定 | 双重判定框架完成，字段路径 TODO |
| Q4 | 功能门禁是否移除 | 入口是否常驻 | 两种都支持，待结论 |
| Q5 | 取回去向如何区分 | 背包/邮件提示 | 等 `bSentByMail` 或等价字段 |
| Q6 | 是否有同步登录态接口 | 上架前置校验 | 近似判定兜底 |
| Q7 | 税率、上限、文案 | 弹窗与校验 | 数值待策划 |

### 客户端不依赖结论即可完成的部分

- 槽位状态机、冷却倒计时、断线恢复；
- 上架 / 取回主链路（Equip / Unequip / UpdateNty）；
- 拖拽上架、右键快捷上架、上架模式置灰；
- 库存 / 市场 / 交易记录 Overlay 跳转；
- 未绑定 Steam 库存列表展示与拉回（BringBackUnbound，是否纳入本版 UI 待定）。

这些内容中的 UI 与数据层实现细节，见第 13 章 13-01。

## 踩坑排查

| 现象 | 原因 | 处理 |
|:-----|:-----|:-----|
| 上架后槽位一直 Equipping | 只处理了 Rsp，没处理 UpdateNty | 以 `UpdateNty` 为最终状态 |
| 双击导致重复上架 | 受理后未锁槽位 | Rsp 到达即锁，失败再解锁 |
| 冷却可用改本地时间绕过 | 用了客户端时间 | 用 `ServerTime` 偏移计算 |
| 取回提示与实际去向不符 | 协议无 `bSentByMail` | 等协议补字段，勿本地猜容量 |
| 未登录 Steam 也能点确认上架 | 只做事后 Overlay 判断 | 上架前近似校验并提示 |
| 背包满后物品“消失” | 未消费邮件 | 确认服务端已发邮件并刷新 MailModel |
| 交易行入口不可见 | 旧 `FunctionID_Trade` 门禁 | 按最终策划结论调整 |
| Steam 库存列表为空 | 物品不可交易或未绑定 | 检查 `IsItemTradable` 与 Unbound 列表 |

## 检查清单

- [ ] `steamslot.proto` 的 Query / Equip / Unequip / UpdateNty 均已接入。
- [ ] UI 区分「受理」与「最终状态」，受理后立即锁槽。
- [ ] 冷却统一使用服务器时间偏移。
- [ ] 登录回包的全量快照能恢复槽位。
- [ ] 上架前校验 Steam 可交易性、配件状态、槽位状态、登录态。
- [ ] 取回去向以协议字段为准，不本地预判。
- [ ] 背包满/购买到货/成交通知邮件链路已确认。
- [ ] Overlay 三个入口统一收拢，URL 与 AppID 正确。
- [ ] 金币上架在协议落地前保持 stub，不发送非法包。
- [ ] 功能门禁按最终策划结论只保留一套逻辑。

## 相关章节

- [12.1 Steam 游戏内覆盖与网页拉起](01-Steam游戏内覆盖与网页拉起.md)：Overlay 的 C++/Lua 实现。
- [12.3 Steam 断线重连与保活](03-Steam断线重连与保活.md)：交易过程中断线/Steam 掉线的会话策略。
- [7.1 网络架构总览](../07-网络与通信/01-网络架构总览.md)：心跳与服务端时间校准。
- [7.4 Protobuf 枚举在 Lua 中的表现](../07-网络与通信/04-Protobuf枚举在Lua中的表现.md)：`SteamSlotSubMsg` 的字符串判断。
- [7.7 错误码处理](../07-网络与通信/07-错误码处理.md)：`NET_ON_ERROR_STEAM_SLOT` 的消费方式。

## 来源

- `Projs/GoldenCity/doc/交易行开发计划.md`：一、现状盘点（协议层、邮件、旧 Steam 交互、拖拽、入口）；二、开发内容清单（P0~P3）；三、关键设计决策（槽位数、服务器时间、受理≠成功、上架模式、邮件、金币 stub）；四、排期。
- `Projs/GoldenCity/doc/交易行对齐纪要.md`：Q1 槽位数量；Q2 金币上架；Q3 可交易标记；Q4 功能门禁；Q5 取回去向；Q6 Steam 登录态；Q7 数值与文案；附：不依赖结论即可完成的部分。

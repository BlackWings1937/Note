# 7.2 WebSocket 封包与协议分发

> 一句话定位：所有业务消息统一封装为「3 字节包头 + Protobuf 包体」的 WebSocket 二进制帧，由 `ProtoPacket` 按 `MsgType → 消息类型 → 事件` 的映射表完成解码与分发。

## 背景

WebSocket 只提供字节流/消息帧，不定义业务消息类型。客户端需要回答三个问题：

1. 这一帧属于哪个业务模块？
2. 同一模块下的哪一种请求/推送？
3. 包体应该用哪个 Protobuf 消息解码？

项目没有为每个业务单独开连接，也没有使用 JSON 或 UE RPC，而是在每条二进制帧前加 3 字节自定义包头，再用 `common.proto` 中的 `MsgType` 枚举标识业务大类。这样一条连接可以承载全部协议，且新增模块只需扩展枚举与分发表。

## 核心原理

### 封包格式

```text
┌─────────────────┬─────────────────┬──────────────────┬─────────────────────┐
│  HeaderLength   │  ProtocolType   │  SubProtocolType │   Protobuf Payload  │
│    (1 byte)     │    (1 byte)     │     (1 byte)     │       (变长)         │
│     固定 = 3     │  MsgType 枚举值  │   子协议/方向     │  序列化后的消息体     │
└─────────────────┴─────────────────┴──────────────────┴─────────────────────┘
         ← 包头 3 字节固定 →                ← 包体 →
```

设计要点：

- **没有长度前缀**：WebSocket 的 `message` 事件自带帧边界，一帧即一个完整业务包，不需要再写 4 字节长度。
- **首字节是包头长度**：接收端用 `data[0]` 决定从哪个偏移开始取包体，而不是把 3 写死。当前固定为 3，但保留了将来扩展包头字段的空间。
- **ProtocolType 是业务大类**：取值来自 `common.proto` 的 `MsgType`。
- **SubProtocolType 是子协议字段**：当前收发示例中均传 `0`，具体子类型编号与语义文档未明确；真正的子操作分流更多依赖 Protobuf 消息内部的 `SubMsg` 字段。
- **包体是 Protobuf 序列化结果**：由 `lua-protobuf` 的 `pb.encode` / `pb.decode` 处理。

### 包头结构体

```cpp
struct FMessagePacketHeader
{
    uint8 HeaderLength;      // 包头长度，默认 3
    uint8 ProtocolType;      // MsgType
    uint8 SubProtocolType;   // 子协议

    FMessagePacketHeader()
        : HeaderLength(3)
        , ProtocolType(0)
        , SubProtocolType(0)
    {}
};
```

### 协议类型表

`ProtocolType` 的取值定义在 `common/common.proto` 的 `MsgType` 枚举中。CS 客户端文档另列 `0 = None` 作为空值；业务消息从 1 开始。

| 值 | MsgType | 响应消息 | Lua 事件 | 备注 |
|:--:|:--------|:---------|:---------|:-----|
| 1 | Profile | `BatchProfileRsp` | `NET_ON_PROFILE_RSP` | 批量玩家信息 |
| 2 | Login | `LoginRsp` | `NET_ON_LOGIN_RSP` | 登录/拉取详细信息 |
| 3 | Logout | `LogoutRsp` | `NET_ON_LOGOUT_RSP` | 登出 |
| 4 | Heartbeat | `HeartbeatRsp` | `NET_ON_HEARTBEAT_RSP` | 心跳与时间同步 |
| 5 | GM | `GMRsp` | `NET_ON_GM_RSP` | GM 调试指令 |
| 6 | Score | `ScoreRsp` | `NET_ON_SCORE_RSP` | 积分/资源 |
| 7 | Building | `BuildingRsp` | `NET_ON_BUILDING_RSP` | 建筑 |
| 8 | WorldEnergy | `WorldEnergyRsp` | `NET_ON_WORLD_ENERGY_RSP` | 世界能量 |
| 9 | Item | `ItemRsp` | `NET_ON_ITEM_RSP` | 物品 |
| 10 | EnergyPool | `EnergyPoolRsp` | `NET_ON_ENERGY_POOL_RSP` | 能量池 |
| 11 | Laborer | `LaborerRsp` | `NET_ON_LABORER_RSP` | 工人 |
| 12 | Hero | `HeroRsp` | `NET_ON_HERO_RSP` | 英雄 |
| 13 | ClientReport | `ClientReportRsp` | `NET_ON_CLIENT_REPORT_RSP` | 客户端上报 |
| 14 | WorldGold | `WorldGoldRsp` | `NET_ON_WORLD_GOLD_RSP` | 金币产出 |
| 15 | Counter | `CounterRsp` | `NET_ON_COUNTER_RSP` | 计数器 |
| 16 | Smelter | `SmelterRsp` | `NET_ON_SMELTER_RSP` | 熔炉 |
| 17 | FuncUnlock | `FuncUnlockNty` | `NET_ON_FUNC_UNLOCK_NTY` | 功能解锁通知，非 Rsp |
| 18 | WorldCount | `WorldCountRsp` | `NET_ON_WORLD_COUNT_RSP` | 世界计数 |
| 19 | Accessory | `AccessoryRsp` | `NET_ON_ACCESSORY_RSP` | 配件 |
| 20 | Quest | `QuestRsp` | `NET_ON_QUEST_RSP` | 任务 |
| 21 | Environment | `EnvironmentRsp` | `NET_ON_ENVIRONMENT_RSP` | 环境 |
| 22 | Incident | `IncidentRsp` | `NET_ON_INCIDENT_RSP` | 事件 |
| 23 | Chapter | `ChapterRsp` | `NET_ON_CHAPTER_RSP` | 章节 |
| 24 | Trade | `TradeRsp` | `NET_ON_TRADE_RSP` | 交易 |
| 25 | AssetValue | `AssetValueRsp` | `NET_ON_ASSET_VALUE_RSP` | 资产估值 |
| 26 | Rank | `RankRsp` | `NET_ON_RANK_RSP` | 排行 |
| 27 | TechTree | `TechTreeRsp` | `NET_ON_TECH_TREE_RSP` | 科技树 |
| 28 | UpgradeSlot | `UpgradeSlotRsp` | `NET_ON_UPGRADE_SLOT_RSP` | 升级槽 |
| 29 | Mail | `MailRsp` | `NET_ON_MAIL_RSP` | 邮件 |
| 99 | Err | `ErrorRsp` | `NET_ON_ERROR_RSP` | 统一错误 |

> 说明：上表合并了 `CS协议实现整理.txt` 的早期子集与 `background.md` 的完整枚举；早期文档只列到 7，完整表以服务端 `common.proto` 为准。

### 分发表

`ProtoPacket.RspDispatchTable` 是协议分发的唯一事实来源，每项包含消息全名与事件名：

```lua
RspDispatchTable = {
    [PT.Login]     = { msgName = "gc.goldencity.cs.LoginRsp",     eventName = _GDC.EventEnum.NET_ON_LOGIN_RSP },
    [PT.Logout]    = { msgName = "gc.goldencity.cs.LogoutRsp",    eventName = _GDC.EventEnum.NET_ON_LOGOUT_RSP },
    [PT.Heartbeat] = { msgName = "gc.goldencity.cs.HeartbeatRsp", eventName = _GDC.EventEnum.NET_ON_HEARTBEAT_RSP },
    [PT.GM]        = { msgName = "gc.goldencity.cs.GMRsp",        eventName = _GDC.EventEnum.NET_ON_GM_RSP },
    [PT.Score]     = { msgName = "gc.goldencity.cs.ScoreRsp",     eventName = _GDC.EventEnum.NET_ON_SCORE_RSP },
    [PT.Building]  = { msgName = "gc.goldencity.cs.BuildingRsp",  eventName = _GDC.EventEnum.NET_ON_BUILDING_RSP },
    -- ... 其余模块同构
    [PT.FuncUnlock] = { msgName = "gc.goldencity.cs.FuncUnlockNty", eventName = _GDC.EventEnum.NET_ON_FUNC_UNLOCK_NTY },
    [PT.Err]        = { msgName = "gc.goldencity.cs.ErrorRsp",      eventName = _GDC.EventEnum.NET_ON_ERROR_RSP },
}
```

这张表的三个作用：

1. **决定解码类型**：`protoType` 查表得到 Protobuf 全名，避免在业务代码里散落字符串。
2. **决定派发事件**：解码成功后统一派发 `NET_ON_*_RSP`，业务 Model/Manager 只订阅事件。
3. **统一异常边界**：解码失败、未注册协议都在这张表附近集中处理与打日志。

## 协议与实现

### 发包链路

以建筑升级为例：

```mermaid
sequenceDiagram
    participant Biz as Lua 业务层
    participant PP as ProtoPacket
    participant NM as NetworkManager
    participant LB as UWebSocketLuaBinding
    participant WM as UWebSocketManager
    participant WS as IWebSocket

    Biz->>PP: SendBuildingUpgradeReq(id, buildingType)
    PP->>PP: pb.encode("gc.goldencity.cs.BuildingReq", msg)
    PP->>NM: SendBinaryPacket(7, 0, payload)
    NM->>LB: lua_SendBinaryPacketRaw(manager, 7, 0, bytes)
    LB->>WM: SendBinaryPacket(7, 0, payload)
    WM->>WM: 组装 [03][07][00] + payload
    WM->>WS: Send(binaryData, true)
```

C++ 侧组装包头：

```cpp
void UWebSocketManager::SendBinaryPacket(uint8 ProtocolType, uint8 SubProtocolType,
                                         const TArray<uint8>& PayloadData)
{
    if (!WebSocket.IsValid() || !WebSocket->IsConnected())
    {
        UE_LOG(LogNetwork, Warning, TEXT("WebSocket is not connected, cannot send binary packet"));
        return;
    }

    FMessagePacketHeader Header;
    Header.ProtocolType = ProtocolType;
    Header.SubProtocolType = SubProtocolType;

    TArray<uint8> PacketData;
    PacketData.Reserve(Header.HeaderLength + PayloadData.Num());
    PacketData.Add(Header.HeaderLength);    // 3
    PacketData.Add(Header.ProtocolType);    // MsgType
    PacketData.Add(Header.SubProtocolType); // 子协议
    PacketData.Append(PayloadData);         // Protobuf 包体

    SendBinaryData(PacketData);
}
```

发包路径上有两个硬约束：

- **连接必须已建立**：未连接时直接返回并打 Warning，不排队。业务层若在断线期间调用，需要自行通过 `ConnectionService` 状态判断。
- **payload 必须是原始字节**：`pb.encode` 的结果直接透传到 C++，不能先转成普通字符串。

### 收包链路

```mermaid
sequenceDiagram
    participant WS as IWebSocket
    participant WM as UWebSocketManager
    participant LB as WebSocketLuaBinding
    participant NM as NetworkManager
    participant EM as EventManager
    participant PP as ProtoPacket
    participant Biz as 业务层

    WS->>WM: OnRawMessage（网络线程）
    WM->>WM: AsyncTask 切游戏线程
    WM->>LB: OnBinaryReceived.Broadcast(data, size)
    LB->>LB: 解析 headerLen/protoType/subProtoType
    LB->>NM: OnBinaryReceived(protoType, subProtoType, payload)
    NM->>EM: DispatchEvent(NET_ON_BINARY_RECEIVED)
    EM->>PP: OnBinaryReceived
    PP->>PP: RspDispatchTable 查 msgName
    PP->>PP: pb.decode(msgName, payload)
    PP->>EM: DispatchEvent(NET_ON_XXX_RSP, decoded)
    EM->>Biz: Model/Manager 处理
```

桥接层的包头解析：

```cpp
if (BinaryData.Num() < 1)
{
    return;
}
const int32 HeaderLen = BinaryData[0];
const uint8 ProtocolType = (BinaryData.Num() > 1) ? BinaryData[1] : 0;
const uint8 SubProtocolType = (BinaryData.Num() > 2) ? BinaryData[2] : 0;
// payload = BinaryData[HeaderLen:]
```

关键点：

- **必须切回游戏线程**：WebSocket 回调发生在网络线程，直接操作 UObject 或调用 Lua 都不安全；`AsyncTask(GameThread)` 是必要的边界。
- **短包必须提前返回**：至少要有 1 字节才能读包头长度；取 protocol/sub 时再做长度判断，避免越界。
- **用 HeaderLen 而不是常量 3 取包体**：当前值恒为 3，但解析逻辑保持对未来扩展的兼容。
- **Lua 调用走 `lua_pcall`**：桥接层进入 Lua 时要捕获错误，避免单个坏包导致整个 Lua VM 异常。

### 包体的进一步分流

`ProtocolType` 只决定业务大类，真正区分“查询/更新/购买”等操作的是 Protobuf 消息内部字段。例如 `BuildingReq` 使用 `oneof` 表达升级、更新、派驻劳工等子消息；`ScoreRsp`、`MailRsp` 也通过 `SubMsg` 字段区分推送类型。因此业务层通常有两级判断：

```lua
function SomeModel:OnSomeRsp(rsp)
    if rsp.SubMsg ~= "SomeSubMsg_Update" then
        return
    end
    -- 处理具体子消息
end
```

关于枚举为什么用字符串比较，见 [7.4](04-Protobuf枚举在Lua中的表现.md)。

### `ProtoPacket` 的职责边界

| 做 | 不做 |
|:---|:-----|
| 持有 `pb` 与协议常量 | 不负责建立连接 |
| 提供 `Send*Req()` 发包接口 | 不决定重连策略 |
| 维护 `RspDispatchTable` | 不直接刷新 UI |
| 解码后派发 `NET_ON_*` 事件 | 不处理具体业务数据回滚 |

这样拆分的收益是：新增一个协议时，只需在 proto、`MsgType`、`RspDispatchTable` 和事件枚举中各加一处，业务 Model 订阅事件即可，不触碰传输层。

## 踩坑排查

| 现象 | 可能原因 | 排查动作 |
|:-----|:---------|:---------|
| 服务端收到乱码/解包失败 | Lua 发包走了 `FString` 映射 | 检查是否调用原生 `lua_SendBinaryPacketRaw` |
| 收包解出空表或字段缺失 | 包头偏移取错 | 打印 `data[0..2]` 与前 16 字节，确认 `HeaderLen=3` |
| 部分协议无响应 | 分发表漏注册或事件名拼错 | 对照 `MsgType` 表逐项检查 |
| 偶发崩溃/卡死 | 在网络线程直接进 Lua 或操作 UObject | 确认 `AsyncTask(GameThread)` 生效 |
| `pb.decode 失败` | 客户端 `cs.pb` 与服务端 `.proto` 不一致 | 按 7.3 同步协议并重编 |
| 一帧被拆成多包 | 误以为 WebSocket 是字节流 | 以 `message` 帧为单位处理，不自行粘拆包 |
| 双进程下同一回包被处理两次 | UE 与 Godot 都收到原始帧 | 顶号等会话级错误需单独消费，见 7.6 |

## 检查清单

- [ ] 包头固定为 `[HeaderLength][ProtocolType][SubProtocolType]`，发送端与接收端一致。
- [ ] 发送 payload 为原始字节串，未经 UTF-8 转换。
- [ ] 接收端先判空、再按 `HeaderLen` 切分包体。
- [ ] 网络线程回调已切到游戏线程。
- [ ] `RspDispatchTable` 覆盖全部在用的 `MsgType`，事件枚举存在。
- [ ] 未注册 `MsgType` 有日志且不会崩溃。
- [ ] `pb.decode` 失败被捕获并打印协议名与包长。
- [ ] 新增协议时同步更新 proto、MsgType、分发表和事件枚举。

## 相关章节

- [7.1 网络架构总览](01-网络架构总览.md)：连接与生命周期。
- [7.3 Protobuf 编码与协议更新](03-Protobuf编码与协议更新.md)：解码失败与协议同步。
- [7.4 Protobuf 枚举在 Lua 中的表现](04-Protobuf枚举在Lua中的表现.md)：`SubMsg` 的字符串判断。
- [7.7 错误码处理](07-错误码处理.md)：`ErrorRsp` 的专门消费链路。
- [12.2 Steam 交易市场接入](../12-Steam与平台集成/02-Steam交易市场接入.md)：`Trade` / `SteamSlot` 协议在业务中的使用。

## 来源

- `Projs/GoldenCity/doc/CS协议实现整理.txt`：三、网络协议格式（二进制包结构、MsgType、Protobuf 消息定义）；五、数据流完整链路（发包/收包流程）。
- `Projs/GoldenCity/doc/background.md`：2.1 封包格式（3 字节包头、无长度前缀、UE 侧构建与解析）；2.2 MsgType 协议类型表。
- `Projs/GoldenCity/doc/note.md`：Key Facts 1/3/4（封包、MsgType、分发表）；调查总结（C++ 包头组装与桥接解析）；`RspDispatchTable` 原文。
- `Projs/GoldenCity/doc/UE-原始协议整理.md`：二、3 传输层与 3 业务层；五、数据流完整链路（与 `CS协议实现整理.txt` 合并）。

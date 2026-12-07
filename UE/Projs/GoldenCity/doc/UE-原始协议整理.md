## 项目网络通信架构分析

### 一、整体架构概览

该项目采用 **WebSocket + Protobuf** 的网络通信方案，结合 **Steam 在线子系统** 进行身份认证。整体架构分为 **C++ 底层传输层** 和 **Lua 业务逻辑层** 两部分，通过 UnLua 桥接。

```mermaid
graph TB
    subgraph "Lua 业务层"
        A[GameEntry / UI] --> B[ProtoPacket<br/>协议包封装]
        B --> C[NetworkManager<br/>网络管理器]
        B -->|pb.encode/decode| D[lua-protobuf<br/>Protobuf 编解码]
        D -->|加载 .pb 文件| E[ProtoLoader]
    end
    
    subgraph "C++ 桥接层"
        C -->|UnLua 绑定| F[WebSocketLuaBinding<br/>Lua 绑定工具类]
        F -->|原生 C 函数| G[lua_SendBinaryPacketRaw]
    end
    
    subgraph "C++ 传输层"
        F --> H[WebSocketManager<br/>连接管理]
        H --> I[UE IWebSocket<br/>底层 WebSocket]
        J[WebSocketSubsystem<br/>生命周期管理] -->|持有| H
        K[BackendWebSocketService<br/>后端服务封装] --> H
    end
    
    subgraph "外部服务"
        I -->|ws/wss| L[后端 Go 服务器<br/>ws://ip:port]
        M[Steam SDK] -->|认证票据| H
    end
    
    style A fill:#4CAF50,color:#fff
    style B fill:#2196F3,color:#fff
    style C fill:#2196F3,color:#fff
    style H fill:#FF9800,color:#fff
    style L fill:#9C27B0,color:#fff
```

---

### 二、网络通信分层详解

#### 1. 传输层（C++）

**核心类：`UWebSocketManager`**

```21:34:h:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Source/GoldenCity/WebSocket/WebSocketManager.h
struct FMessagePacketHeader
{
	uint8 HeaderLength; // 包头长度（字节数）
	uint8 ProtocolType; // 协议类型
	uint8 SubProtocolType; // 子协议类型
	// uint8 Reserved[0]; // 保留字段（可扩展）

	FMessagePacketHeader()
		: HeaderLength(3) // 默认包头长度：1+1+1+0=3字节
		  , ProtocolType(0)
		  , SubProtocolType(0)
	{
	}
};
```

- 底层使用 UE5 的 `IWebSocket` 接口（基于 `libwebsockets`/`LwsWebSocket` 模块）
- 支持 **文本消息**（测试用）和 **二进制消息**（生产用）两种模式
- 二进制数据包格式：**3字节固定包头 + Protobuf 包体**

**生命周期管理：`UWebSocketSubsystem`**
- 作为 `UGameInstanceSubsystem`，生命周期与 GameInstance 一致
- 通过 `UPROPERTY` 强引用持有所有 `UWebSocketManager` 实例，由 UE GC 托管
- Stop Play 时自动 `ForceCleanup()` 断开所有连接

#### 2. Lua 绑定层（C++ → Lua 桥接）

**`UWebSocketLuaBinding`** 是关键桥接类，提供两种调用方式：

- **UnLua 常规绑定**：通过 `UFUNCTION` 标记的静态函数，由 UnLua 自动映射参数
- **原生 Lua C 函数**（`lua_SendBinaryPacketRaw`）：直接操作 Lua 栈，绕过 UnLua 参数映射，专门用于发送二进制数据

这是因为 `pb.encode()` 返回的 Lua string 包含原始二进制字节，如果经过 UnLua 的 `FString` 映射会做 UTF-8 转换破坏数据：

```146:194:h:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Source/GoldenCity/WebSocket/WebSocketLuaBinding.cpp
static int lua_SendBinaryPacketRaw(lua_State* L)
{
	// 参数1：UWebSocketManager* （UnLua 对象指针）
	UWebSocketManager* WebSocketManager = Cast<UWebSocketManager>(UnLua::GetUObject(L, 1));
	// ...
	// 参数4：payloadBytes（Lua string，原始二进制字节串）
	// 使用 lua_tolstring 直接读取，保留所有字节（包括 \0 和高字节），不做任何编码转换
	size_t PayloadLen = 0;
	const char* PayloadPtr = nullptr;
	if (lua_isstring(L, 4))
	{
		PayloadPtr = lua_tolstring(L, 4, &PayloadLen);
	}
	// ...
}
```

#### 3. 业务层（Lua）

**`NetworkManager`** —— 网络连接管理单例：
- 管理 WebSocket 连接的生命周期（Connect / Disconnect）
- 从 `DefaultEngine.ini` 的 `[OnlineSubsystemSteam]` 段读取服务器地址
- 维护连接状态机（`Disconnected → Connecting → Connected`）
- 通过事件系统（`EventManager`）派发网络事件

**`ProtoPacket`** —— 协议包封装：
- 负责 Protobuf 编解码（使用 `lua-protobuf` 库）
- 定义协议类型常量，对应 `common.proto` 中的 `MsgType` 枚举
- 提供各种 `Send*Req()` 发包接口
- 通过 `RspDispatchTable` 分发表自动解码和派发收包事件

---

### 三、网络协议格式

#### 二进制数据包结构

```
┌─────────────────┬─────────────────┬──────────────────┬─────────────────────┐
│  HeaderLength   │  ProtocolType   │  SubProtocolType │   Protobuf Payload  │
│    (1 byte)     │    (1 byte)     │     (1 byte)     │    (变长)            │
│     = 3         │                 │                  │                     │
└─────────────────┴─────────────────┴──────────────────┴─────────────────────┘
         ← 包头 (3字节固定) →              ← 包体 (Protobuf序列化数据) →
```

#### 协议类型（`MsgType` 枚举）

| ProtoType | 名称 | 含义 |
|:---------:|:----:|:----:|
| 0 | None | 空 |
| 2 | Login | 登录/拉取详细信息 |
| 3 | Logout | 登出 |
| 4 | Heartbeat | 心跳 |
| 5 | GM | GM 调试指令 |
| 6 | Score | 积分 |
| 7 | Building | 建筑 |

#### Protobuf 消息定义

项目使用 **proto3** 语法，包结构为 `gc.goldencity.cs`，服务端是 **Golang**（从 `go_package` 路径可见）。主要消息包括：

- **登录**：`LoginReq` / `LoginRsp`（含 `RoleBase`、`Score`、`Building` 全量数据）
- **心跳**：`HeartbeatReq` / `HeartbeatRsp`（携带 `ClientTime` 和 `ServerTime` 做时间同步）
- **GM 指令**：`GMReq` / `GMRsp`
- **建筑系统**：`BuildingReq` / `BuildingRsp`（使用 `oneof` 支持升级、更新、派驻劳工等子消息）
- **积分系统**：`ScoreRsp`（服务端主推积分变化）

`.pb` 编译后的二进制文件加载路径：

```16:16:h:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Content/Script/pb/ProtoLoader.lua
    local success, err = pb.loadfile(self:GetPB_PATH() .. "cs/cs.pb")
```

---

### 四、Steam 认证集成

项目配置了完整的 Steam 在线子系统：

```385:400:h:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Config/DefaultEngine.ini
[OnlineSubsystem]
DefaultPlatformService=Steam

[OnlineSubsystemSteam]
bEnabled=true
SteamDevAppId=4220280
bUsesPresence=true
bUseLobbiesIfAvailable=true
bInitServerOnClient=true
bUseSteamNetworking=true
bAllowP2PPacketRelay=true
; 服务器的Steam Identity，用于GetAuthTicketForWebApi生成绑定目标服务器的票据
; 格式为 "steamid:服务器SteamID" 或服务器注册的Identity字符串，需与服务器端配置一致
DefaultRemoteServiceIdentity=toypet
; WebSocket服务器地址，格式：wss://ip:port 或 ws://ip:port
WebSocketServerURL="ws://21.200.250.13:8080"
```

认证流程：
1. 通过 `IOnlineIdentity::GetLinkedAccountAuthToken()` 异步获取 Steam WebAPI 票据
2. 将 `x-role-id`（Steam UserId）和 `x-steam-ticket`（Auth Token）作为 HTTP Header 传入 WebSocket 握手
3. 后端 Go 服务器在 WebSocket 握手阶段验证 Steam 票据

同时还配置了：
- `SteamSockets` 插件（用于 Steam P2P 网络传输）
- `OnlineSubsystemGoogle` / `OnlineSubsystemFacebook` / `OnlineSubsystemApple`（多平台登录支持预留）
- `SteamAuthComponentModuleInterface`（Steam 认证组件）

---

### 五、数据流完整链路

#### 发包流程（以建筑升级为例）

```
Lua 业务层调用:
  ProtoPacket:SendBuildingUpgradeReq(id, buildingType)
    → pb.encode("gc.goldencity.cs.BuildingReq", msgData)  -- Protobuf 序列化
    → NetworkManager:SendBinaryPacket(7, 0, payloadBytes)
    → UWebSocketLuaBinding_SendBinaryPacketRaw(wsManager, 7, 0, bytes)  -- 原生 C 函数
      → WebSocketManager::SendBinaryPacket(7, 0, data)
        → 组装 [03][07][00] + ProtobufPayload  -- 3字节包头 + 包体
        → IWebSocket::Send(binaryData, true)  -- WebSocket Binary Frame
```

#### 收包流程

```
IWebSocket::OnRawMessage (网络线程)
  → AsyncTask(GameThread)  -- 切到游戏线程
    → WebSocketManager::HandleBinaryMessageReceived
      → OnBinaryReceived.Broadcast(data, size)
        → WebSocketLuaBinding::HandleBinaryReceived
          → 解析包头: headerLen=data[0], protoType=data[1], subProtoType=data[2]
          → 提取 payload = data[headerLen:]
          → lua_pcall → NetworkManager:OnBinaryReceived(protoType, subProtoType, payloadBytes)
            → EventManager:DispatchEvent(NET_ON_BINARY_RECEIVED, ...)
              → ProtoPacket:OnBinaryReceived
                → RspDispatchTable 查表: protoType=7 → "gc.goldencity.cs.BuildingRsp"
                → pb.decode("gc.goldencity.cs.BuildingRsp", payloadBytes)
                → EventManager:DispatchEvent(NET_ON_BUILDING_RSP, decodedTable)
```

---

### 六、总结

| 维度 | 技术选型 |
|:-----|:---------|
| **传输协议** | WebSocket（ws/wss），基于 UE5 的 `IWebSocket`（libwebsockets） |
| **序列化协议** | Protocol Buffers 3（Lua 侧用 `lua-protobuf` 库） |
| **自定义包头** | 3字节固定包头：HeaderLength + ProtocolType + SubProtocolType |
| **身份认证** | Steam WebAPI Auth Ticket，通过 WebSocket 握手 HTTP Header 传递 |
| **脚本层** | UnLua（Lua 5.x），通过 `UWebSocketLuaBinding` 桥接 C++ |
| **事件分发** | Lua 侧 EventManager 事件系统 + C++ 侧 MulticastDelegate |
| **服务端** | Go 语言（从 `go_package` 路径和 `int64_as_string` 选项推断） |
| **网络驱动** | 配置了 `SteamSocketsNetDriver` 作为 UE 原生网络传输的替代驱动（P2P） |


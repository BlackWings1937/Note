### 零、配置CS连接

**配置：`ConnectionService` 连接服务器**
```
--[[
    DEBUG_STEAM_ID: 你的steamid 
    DEBUG_STEAM_NAME: 你的steam名字
    DEBUG_URL: 你要链接的服务器的URL(问你对接的后台同学拿)
]]--  
local DEBUG_STEAM_ID = ""
local DEBUG_STEAM_NAME = ""
local DEBUG_URL = "" -- 比如:ws://9.134.4.24:10001

function ConnectionService:OnInit()
```
在ConnectionService中配置你的Steam信息，并且指定需要连接的服务器地址。


### 一、方案设计

####  CS 连接管理

```mermaid
stateDiagram-v2
    [*] --> Idle : 游戏启动
    Idle --> RequestingSteamAuth : 进入游戏场景 / 触发登录流程
    RequestingSteamAuth --> Connecting : 获取到 Steam Auth
    Connecting --> Connected : OnConnected(true)
    Connecting --> WaitRetry : OnConnected(false) / OnError
    Connected --> LoggingIn : 发送 LoginReq
    LoggingIn --> LoggedIn : 收到 LoginRsp
    LoggedIn --> Connected : Heartbeat 运行中
    Connected --> WaitRetry : OnClosed / OnError
    LoggedIn --> WaitRetry : OnClosed / OnError
    WaitRetry --> Connecting : 重连定时器触发
    WaitRetry --> Idle : 超过最大重试次数
    LoggedIn --> Disconnecting : 主动登出
    Disconnecting --> Idle : SendLogoutReq + Disconnect
    
    style LoggedIn fill:#2e7d32,color:#fff
    style WaitRetry fill:#e65100,color:#fff
    style Idle fill:#37474f,color:#fff
```

**核心：新建 `ConnectionService`**

建议的目录结构：
```
Content/Script/
  Managers/
    NetworkManager/
      NetworkManager.lua         -- (已有) 底层 WS 传输管理，保持不变
      ProtoPacket.lua            -- (已有) 协议编解码 + 发包，保持不变
      ConnectionService.lua      -- (新增) 连接生命周期管理
```

**`ConnectionService` 的职责：**

| 职责 | 说明 |
|:-----|:-----|
| **Steam 认证获取** | 启动时异步获取 Steam Auth Token，成功后设置到 Header |
| **连接发起** | 调用 `NetworkManager:Connect()`，管理连接状态机 |
| **自动登录** | 连接成功后自动发送 `LoginReq` |
| **心跳维护** | `LoginRsp` 收到后启动心跳定时器 |
| **断线重连** | `OnClosed`/`OnError` 后启动重连定时器，支持退避策略 |
| **主动登出** | 提供 `Logout()` 接口，发送 `LogoutReq` 后断开 |
| **状态查询** | `IsLoggedIn()`、`GetConnectionState()` 等 |

**`ConnectionService` 继承 `BaseManager`**，在 `BaseManagerConfig` 中注册，随游戏启动自动初始化，生命周期跟随 `ManagerManager`。

**关键点：**

- **连接时机**：Manager初始化的时候开始连接
- **心跳定时器**：由 `ConnectionService` 持有，用 `_GDC.TimerManager` 管理
- **断线重连**：支持配置最大重试次数、重试间隔、指数退避

---

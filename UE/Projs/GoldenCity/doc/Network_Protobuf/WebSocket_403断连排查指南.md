# WebSocket 403 Forbidden 断连排查指南

## 适用场景

客户端连接 WebSocket 服务器时，收到 `"HS: ws upgrade response not 101"` 错误，底层原因通常是服务器返回了 **HTTP 403 Forbidden** 而非预期的 **101 Switching Protocols**。

## 背景知识

### 1. WebSocket 握手协议（RFC 6455）

WebSocket 连接的建立过程本质是一次 **HTTP 协议升级（Protocol Upgrade）**：

1. **客户端发起 HTTP 请求**：
   ```
   GET / HTTP/1.1
   Host: 21.200.250.13:8080
   Upgrade: websocket
   Connection: Upgrade
   Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==
   Sec-WebSocket-Version: 13
   x-role-id: 13975185002wmx@
   ```

2. **服务器必须返回 101 Switching Protocols**：
   ```
   HTTP/1.1 101 Switching Protocols
   Upgrade: websocket
   Connection: Upgrade
   Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=
   ```

3. **如果服务器不想/不能升级**，它会返回其他 HTTP 状态码（如 403、404、500 等），此时 WebSocket 客户端库（如 UE 的 `libwebsockets`）会报 `"ws upgrade response not 101"`。

### 2. HTTP 403 Forbidden 的含义

| 状态码 | 含义 | 说明 |
|--------|------|------|
| **403** | Forbidden | 服务器理解请求但**拒绝授权**。服务器已收到请求并知道你想做什么，但决定不给你响应。 |
| 401 | Unauthorized | 需要身份认证，客户端未提供或提供了无效凭证。 |
| 404 | Not Found | 请求的路径不存在。 |

**403 ≠ 401**：401 是"你是谁？我需要验证你的身份"，403 是"我知道你是谁，但你不被允许访问这个资源"。

### 3. UE5 WebSocket 架构

```
┌─────────────────────────────────────────┐
│  Lua 层 (ConnectionService)              │
│  ├── _DoConnect()                        │
│  └── _HandleDisconnect()                 │
└──────────────┬──────────────────────────┘
               │ _GDC.NetworkManager:Connect()
               ▼
┌─────────────────────────────────────────┐
│  C++ 层 (NetworkManager)                 │
│  ├── UWebSocketManager                   │
│  │   └── 管理 WebSocket 生命周期          │
│  ├── UWebSocketSubsystem                 │
│  │   └── 创建/销毁 WebSocketManager       │
│  └── libwebsockets (Lws)                 │
│      └── 底层 C WebSocket 库              │
└─────────────────────────────────────────┘
```

UE5 的 WebSocket 子系统基于 **libwebsockets (Lws)** 实现。libwebsockets 在进行 HTTP Upgrade 握手时，会检查服务器的 HTTP 响应码。如果服务器返回的不是 `101`，libwebsockets 会将该响应码作为错误报告：

- 日志中的 `lws_client_handshake: got bad HTTP response '403'` 是 libwebsockets 的原生警告。
- UE 封装层将其包装为 `"HS: ws upgrade response not 101"` 错误字符串，传递给 Lua 回调。

### 4. 本项目的连接流程

```
ConnectionService:_StartSession()
  → 设置 role-id 请求头 (x-role-id = Steam User ID)
  → _DoConnect()
    → WebSocket 发起连接到 ws://<server>:<port>
    → 握手时携带自定义 Header: x-role-id
    → 服务器校验 role-id
       ├── 通过 → 返回 101 → 进入登录流程 (LoginReq/LoginRsp)
       └── 不通过 → 返回 403 → "ws upgrade response not 101" 错误
```

## 根因分类

### 服务端侧（最常见）

| 原因 | 说明 | 排查方式 |
|------|------|----------|
| **Role ID 未注册/白名单** | 请求头 `x-role-id` 的值在服务端数据库中不存在或被封禁 | 查看服务端日志，确认该 Role ID 是否合法 |
| **Token/签名校验失败** | 服务端除了 role-id 外还校验其他认证字段（如 Steam Auth Ticket），但客户端未传或传错 | 查看服务端认证日志 |
| **服务器 IP 白名单** | 服务端配置了 IP 白名单，客户端 IP 不在允许列表中 | 询问后台是否有 IP 限制 |
| **服务端版本不匹配** | 服务端要求客户端携带特定版本号，版本不符则拒绝 | 检查 `_clientVersion` / `_steamVersion` 是否正确传递 |
| **服务端维护/停服** | 服务器主动拒绝所有新连接（灰度发布、停服维护等） | 确认目标服务器状态 |

### 客户端侧

| 原因 | 说明 | 排查方式 |
|------|------|----------|
| **连接了错误的服务器地址/端口** | `DEBUG_URL` 或运行时传入的 URL 指向了错误的地址，该地址的 HTTP 服务能响应但拒绝 WebSocket Upgrade | 确认 `ws://21.200.250.13:8080` 是否正确 |
| **Steam 认证信息为空** | 本项目可能存在绕过 Steam 认证的临时测试代码（`_OnSteamAuthInfo(steamID, "123")`），导致 authToken 无效 | 检查 `_StartSession` 中是否直接硬编码了假 token |
| **自定义 Header 未正确设置** | `SetCustomHeader("x-role-id", userId)` 未在 Connect 之前正确调用 | 观察 C++ 日志中 `WebSocket custom header set` 是否输出 |

## 日志特征速查

```
# 特征 1: libwebsockets 报告 403
LogWebSockets: Warning: Lws(Warning): lws_client_handshake: got bad HTTP response '403'

# 特征 2: UE 封装层报告握手失败
LogNetwork: Error: WebSocket connection error: HS: ws upgrade response not 101

# 特征 3: Lua 层收到 OnError 并触发重连
LogUnLua: 2 ConnectionService _OnNetError → HS: ws upgrade response not 101 当前状态: 2

# 特征 4: 重连后依然 403（每次重连都是同样错误，说明不是临时的网络波动）
LogUnLua: 5 ConnectionService _HandleDisconnect → 重连尝试次数: 2 / 5
```

**关键判断**：如果所有重连尝试都是同一个错误（403），且每次握手都立即返回（不是超时），则基本可以确认是**服务端主动拒绝**，继续重连没有意义。

## 排查 SOP

1. **确认服务器可达性**：`ping 21.200.250.13` / `telnet 21.200.250.13 8080` 确认网络通、端口开放。
2. **查看服务端日志**：让后台同学查 403 对应的具体拒绝原因（role-id 不合法？token 过期？IP 限制？）。
3. **确认 Role ID**：`13975185002wmx@` 是否已在服务端注册？是否有对应的游戏角色？
4. **检查认证链路**：Steam Auth Ticket 是否正确获取并传递？（本项目目前疑似绕过 Steam 认证，见 `ConnectionService.lua:190` 行 `_OnSteamAuthInfo(steamID,"123")` 硬编码假 token）
5. **确认目标服务器**：`ws://21.200.250.13:8080` 是否是当前开发阶段应该连接的服务器地址？
6. **如果是本地/内网开发服务器**：确认服务端进程是否正在运行，端口是否被防火墙阻止。

## 常见误区

| 误区 | 正确理解 |
|------|----------|
| 403 是客户端代码 Bug | 403 是 HTTP 标准响应码，由**服务器**返回，表示服务器做出了拒绝决定。客户端只能处理这个结果，无法"修复"它。 |
| 重连能解决 403 | 403 是服务端基于请求内容（role-id、IP、token 等）的决策，请求内容不变则每次都会被拒绝。指数退避重连对此无效。 |
| "ws upgrade response not 101" 意思是 WebSocket 协议不对 | 这个错误的意思是**HTTP 响应码不是 101**。真正需要排查的是服务器为什么返回了其他状态码（403、404、500 等）。 |

## 相关文件

- [ConnectionService.lua](../../GoldenCity/Content/Script/Managers/NetworkManager/ConnectionService.lua) — 连接生命周期管理，包含重连逻辑和状态机
- [NetworkManager.lua](../../GoldenCity/Content/Script/Managers/NetworkManager/NetworkManager.lua) — 网络管理器，封装 WebSocket 的 C++ 接口
- C++ 侧：`UWebSocketManager` / `UWebSocketSubsystem` — UE WebSocket 子系统封装（位于 `Source/` 目录）

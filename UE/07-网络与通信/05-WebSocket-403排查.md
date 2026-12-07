# 7.5 WebSocket 403 排查

> 一句话定位：`HS: ws upgrade response not 101` 的真实含义是 WebSocket 握手收到了非 101 的 HTTP 响应；本项目最常见的具体原因是服务端返回 403，主动拒绝了这次连接。

## 背景

客户端连接 WebSocket 服务器时出现：

```text
LogWebSockets: Warning: Lws(Warning): lws_client_handshake: got bad HTTP response '403'
LogNetwork: Error: WebSocket connection error: HS: ws upgrade response not 101
LogUnLua: 2 ConnectionService _OnNetError → HS: ws upgrade response not 101 当前状态: 2
```

随后 `ConnectionService` 进入重连流程，但每次重连都在握手阶段立即失败，错误完全相同。玩家侧表现为“一直连不上”，日志侧表现为“连接错误 + 重连次数递增”。

这类问题不能靠改客户端重连参数解决，必须先判断服务器为什么拒绝。

## 核心原理

### WebSocket 握手就是一次 HTTP Upgrade

RFC 6455 定义的连接建立过程：

1. 客户端发起普通 HTTP 请求，声明希望升级到 WebSocket；
2. 服务器同意时返回 `101 Switching Protocols`；
3. 此后同一 TCP 连接切换为 WebSocket 帧协议。

客户端请求示例：

```http
GET / HTTP/1.1
Host: 21.200.250.13:8080
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==
Sec-WebSocket-Version: 13
x-role-id: 13975185002wmx@
```

服务端成功响应：

```http
HTTP/1.1 101 Switching Protocols
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=
```

如果服务器不愿意或不能升级，它不会返回 101，而是返回普通 HTTP 状态码（403、404、500 等）。此时 WebSocket 客户端库只能报告“握手失败”。

### 403 的准确含义

| 状态码 | 含义 | 语义 |
|:------:|:-----|:-----|
| 403 | Forbidden | 服务器理解请求，但拒绝授权 |
| 401 | Unauthorized | 需要认证，客户端未提供或凭证无效 |
| 404 | Not Found | 请求路径不存在 |

403 与 401 的区别：

- 401 是“你是谁？先证明身份”；
- 403 是“我知道你是谁，但你不能访问这个资源”。

在本项目中，握手阶段携带了 `x-role-id`，服务端在 Upgrade 前完成校验。校验不通过时直接返回 403，连接根本不会进入 WebSocket 阶段。

### UE5 的 WebSocket 实现栈

```text
┌─────────────────────────────────────────┐
│ Lua 层（ConnectionService）              │
│  ├── _DoConnect()                        │
│  └── _HandleDisconnect()                 │
└──────────────┬──────────────────────────┘
               │ _GDC.NetworkManager:Connect()
               ▼
┌─────────────────────────────────────────┐
│ C++ 层（NetworkManager）                 │
│  ├── UWebSocketManager                   │
│  │   └── 管理 WebSocket 生命周期          │
│  ├── UWebSocketSubsystem                 │
│  │   └── 创建/销毁 WebSocketManager       │
│  └── libwebsockets (Lws)                 │
│      └── 底层 C WebSocket 库              │
└─────────────────────────────────────────┘
```

UE5 的 WebSocket 子系统基于 **libwebsockets**。握手阶段由 Lws 检查服务器 HTTP 响应码：

- Lws 原生日志：`lws_client_handshake: got bad HTTP response '403'`；
- UE 封装层把它包装成错误字符串：`HS: ws upgrade response not 101`；
- 该字符串通过 `OnError` 回调传到 Lua，最终触发 `ConnectionService` 的断线处理。

因此看到 `not 101` 时，不要去查 WebSocket 帧格式或 Protobuf，问题发生在更早的 HTTP 握手。

### 本项目的连接流程

```mermaid
sequenceDiagram
    participant CS as ConnectionService
    participant NM as NetworkManager
    participant WS as WebSocket / Lws
    participant Server as Go 服务器

    CS->>CS: _StartSession()
    CS->>CS: 设置 x-role-id（Steam UserId）
    CS->>NM: _DoConnect()
    NM->>WS: 连接 ws://host:port
    WS->>Server: HTTP Upgrade + x-role-id
    alt 校验通过
        Server-->>WS: 101 Switching Protocols
        WS-->>CS: OnConnected(true)
        CS->>Server: LoginReq
        Server-->>CS: LoginRsp
    else 校验失败
        Server-->>WS: 403 Forbidden
        WS-->>CS: OnError("HS: ws upgrade response not 101")
        CS->>CS: _HandleDisconnect / 重连
    end
```

## 根因分类

### 服务端侧（最常见）

| 原因 | 说明 | 排查方式 |
|:-----|:-----|:---------|
| Role ID 未注册/白名单 | `x-role-id` 在服务端不存在或被封禁 | 查服务端日志确认该 Role ID |
| Token/签名校验失败 | 除 role-id 外还校验 Steam 票据，客户端未传或传错 | 查服务端认证日志 |
| 服务器 IP 白名单 | 客户端出口 IP 不在允许列表 | 向后台确认是否有 IP 限制 |
| 服务端版本不匹配 | 要求特定客户端版本号，版本不符则拒绝 | 检查 `_clientVersion` / `_steamVersion` |
| 维护/停服 | 灰度发布或维护期间主动拒绝新连接 | 确认目标服务器状态 |

### 客户端侧

| 原因 | 说明 | 排查方式 |
|:-----|:-----|:---------|
| 连错地址/端口 | URL 指向了错误的 HTTP 服务，能响应但拒绝 Upgrade | 确认 `ws://21.200.250.13:8080` |
| Steam 认证信息为空 | 存在绕过认证的临时代码，票据无效 | 检查是否硬编码假 token |
| Header 未正确设置 | `SetCustomHeader("x-role-id", userId)` 未在 Connect 前调用 | 查 C++ 日志 `WebSocket custom header set` |
| 开发配置未填 | `DEBUG_STEAM_ID` / `DEBUG_URL` 为空 | 检查 `ConnectionService` 调试参数 |

项目文档记录了一个具体风险点：`ConnectionService.lua` 中曾出现 `_OnSteamAuthInfo(steamID, "123")` 这样的硬编码假 token，用于绕过 Steam 认证。若服务端已开启票据校验，这类测试代码会稳定得到 403。该类代码只能存在于明确的调试分支，不能进入联调或发布版本。

## 日志特征速查

```text
# 特征 1：libwebsockets 报告 403
LogWebSockets: Warning: Lws(Warning): lws_client_handshake: got bad HTTP response '403'

# 特征 2：UE 封装层报告握手失败
LogNetwork: Error: WebSocket connection error: HS: ws upgrade response not 101

# 特征 3：Lua 层 OnError 并触发重连
LogUnLua: 2 ConnectionService _OnNetError → HS: ws upgrade response not 101 当前状态: 2

# 特征 4：每次重连都是同样错误
LogUnLua: 5 ConnectionService _HandleDisconnect → 重连尝试次数: 2 / 5
```

**关键判断**：

- 所有重连尝试都是同一个错误；
- 每次握手都立即返回，不是超时；
- 服务端进程可达，端口开放。

满足以上三点，基本可以确认是**服务端主动拒绝**，继续重连没有意义。

## 排查 SOP

1. **确认网络可达**：`ping 21.200.250.13`、`telnet 21.200.250.13 8080`，排除网络与防火墙问题。
2. **查看服务端日志**：让后台确认 403 的具体拒绝原因（role-id、token、IP、版本、维护）。
3. **确认 Role ID**：日志中的 `x-role-id` 是否已在服务端注册、是否有对应角色。
4. **检查认证链路**：Steam 票据是否成功获取并传递；是否存在硬编码假 token。
5. **确认目标服务器**：当前 URL 是否是本阶段应连接的开发/测试服。
6. **确认服务端进程**：本地或内网服务器是否正在运行，端口是否被防火墙拦截。

补充原则：

- 如果错误从 403 变成超时，说明拒绝点前移到了网络层，排查方向应转为连通性；
- 如果 403 只发生在某台机器，优先查 IP 白名单与该机器的 role-id；
- 如果只有新版客户端 403，优先查版本号与 Header 字段变化。

## 常见误区

| 误区 | 正确理解 |
|:-----|:---------|
| 403 是客户端代码 Bug | 403 是服务器返回的 HTTP 状态码，表示服务器做出了拒绝决定；客户端只能处理结果，不能“修复”它 |
| 重连能解决 403 | 请求内容不变（role-id、IP、token 相同），每次都会被同样拒绝；指数退避无效 |
| `not 101` 说明 WebSocket 协议不对 | 它只说明 HTTP 响应码不是 101；真正要查的是服务器为何返回其他状态码 |
| 连接上了就说明认证通过 | WebSocket 建立只代表 Upgrade 成功，业务登录仍可能失败；认证校验可能发生在握手或 LoginReq 阶段 |
| 401 和 403 可以同样处理 | 401 应刷新/补充凭证，403 通常需要服务端放行或更换身份，处理策略不同 |

## 检查清单

- [ ] 错误日志中确认了具体 HTTP 状态码（403/404/500）。
- [ ] 已确认服务器地址与端口正确。
- [ ] 已确认 `x-role-id` 与目标环境匹配。
- [ ] Steam 票据获取链路正常，没有硬编码假 token。
- [ ] 自定义 Header 在 `Connect` 之前设置。
- [ ] 服务端日志已给出明确拒绝原因。
- [ ] 所有重连尝试错误一致时，已停止无效重试并转为人工排查。
- [ ] 修复后验证的不只是“连上”，还包括 `LoginRsp` 成功。

## 相关章节

- [7.1 网络架构总览](01-网络架构总览.md)：Steam 认证与连接状态机。
- [7.6 断线重连与顶号处理](06-断线重连与顶号处理.md)：哪些错误不应重连。
- [12.3 Steam 断线重连与保活](../12-Steam与平台集成/03-Steam断线重连与保活.md)：平台断线与服务器拒绝的区别。

## 来源

- `Projs/GoldenCity/doc/Network_Protobuf/WebSocket_403断连排查指南.md`：适用场景、RFC 6455 握手、403 含义、UE5 WebSocket 架构、本项目连接流程、根因分类、日志特征、排查 SOP、常见误区、相关文件。
- `Projs/GoldenCity/doc/CS协议实现整理.txt`：四、Steam 认证集成（Header 与握手校验流程）。

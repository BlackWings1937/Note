# 12.3 Steam 断线重连与保活

> 一句话定位：运行期 Steam 掉线不应结束游戏，游戏服务器断线应无限重连；同时必须改掉 UE 的 480 秒本地兜底，否则 Godot 改了、UE 仍会在 8 分钟后把玩家带向退出。

## 背景

双进程形态下同时存在两条链路：

| 链路 | 对端 | 断开后的影响 |
|:-----|:-----|:-------------|
| Steam 平台链路 | Steam 客户端 / SDK | Overlay、库存、平台身份能力失效 |
| 游戏业务链路 | Go 游戏服务器 | 无法收发包，需要重连并重新登录 |

玩家的直观预期是“游戏还在，就继续玩”。但改造前存在两条相互独立的退出/终止链：

1. **Steam 掉线直接退出**：Godot 的 `SteamConnectionMonitor` 超时进入 `EscalateGone`，触发 `OnSteamLinkFailed` → `GameRoot.OnSteamClientGone` → `GetTree().Quit()` → 3 秒后 `Environment.Exit(0)`。
2. **服务器断线有限重连**：`RemoteReconnectManager.ScheduleReconnect()` 在 `_attempt >= MaxAttempts` 后发送 `RemoteLinkFailed` 并停止调度。

此外，UE 侧还有一条容易被漏掉的本地兜底：

```lua
-- RemoteLinkGuard.lua
LOCAL_FALLBACK_TIMEOUT = 480
```

UE 收到 `RemoteLinkLost` 后开始 480 秒计时；如果期间没有 `Restored` 或 `Failed`，UE 会自行调用 `OnRemoteLinkFailed()`。玩家确认后发送 `QuitApp`，最终 Godot 也会退出。

这意味着：**只把 Godot 改成无限重连不够，UE 前台运行 8 分钟后仍会进入退出流程。**

## 核心原理

### 四条边界

1. **运行期 Steam 掉线不致命**：已经启动并进入挂机/游戏状态后，Steam 掉线不退出进程。
2. **冷启动仍保持原策略**：启动时 Steam 就没有运行，继续按现有逻辑提示并退出。
3. **服务器断线无限重连**：前 10 次正常退避，之后固定 30 秒一次，不再因次数耗尽而终止。
4. **成功标准是 `LoginRsp`**：TCP/WebSocket 连上不算成功；只有收到登录回包才清零计数并通知恢复。

### 两条链路的处理差异

```mermaid
flowchart TD
    A["运行期异常"] --> B{"哪条链路断开?"}
    B -->|Steam 平台| C["保留检测与日志<br/>不触发退出"]
    B -->|游戏服务器| D["RemoteReconnectManager<br/>无限重连"]
    D --> E{"收到 LoginRsp?"}
    E -->|否| D
    E -->|是| F["_attempt 清零<br/>发送 RemoteLinkRestored"]
    C --> G["UE 继续运行<br/>Steam 能力降级"]
    F --> H["UE 解除重连阻断"]
    A2["冷启动 Steam 不可用"] --> I["保持原有失败提示与退出"]
```

### 为什么 `_attempt` 不能无限递增

最简单的改法是“删掉最大次数判断，继续 `_attempt++`”。这会带来两个问题：

- 状态标签可能显示 `85324/10`，日志不可读；
- 极长期运行存在整数溢出隐患。

正确做法是把计数**饱和在 `MaxAttempts`**：

- 第 1～10 次：正常增长；
- 第 10 次之后：保持 10，日志显示 `10+`；
- 退避索引始终取最后一档 30 秒。

## 协议与实现

### Steam 断线不再退出（跨端背景）

Godot 侧的最小改动：

- 解除 `GameRoot.InitializeSteamMonitor()` 中 `OnSteamLinkFailed` 到 `OnSteamClientGone` 的绑定；
- 移除或停用 `OnSteamClientGone()` 的自动退出；
- 保留 Monitor 的断线检测与日志；
- 不修改 Shipping 启动阶段的 Steam 初始化校验。

边界：

- **已启动并进入挂机状态后 Steam 掉线**：不退出；
- **启动时 Steam 就没有运行**：仍提示并退出。

`SteamConnectionMonitor` 当前超时后进入不可逆的 `Gone`，且 `OnDegradedChanged` / `IsDegraded` / `IsGone` 暂无业务消费者。短期可以接受，但必须同步修改“执行退出编排”等日志和注释，避免日志显示要退出、实际却没有退出。完整的可逆 Online/Offline 状态机留到后续版本。

对 UE 侧的含义：Steam 能力可能降级（Overlay、库存接口不可用），但游戏进程与业务连接不受影响。涉及 Steam 的按钮应处理失败分支，参见 [12.1](01-Steam游戏内覆盖与网页拉起.md)。

### 无限重连（跨端背景）

`RemoteReconnectManager.ScheduleReconnect()` 的目标行为：

| 阶段 | 行为 |
|:-----|:-----|
| 第 1～10 次 | 沿用现有退避策略 |
| 第 10 次之后 | 不再增长退避，固定每 30 秒重连一次 |
| 达到 `MaxAttempts` 后 | 不再自动发送 `RemoteLinkFailed`，不停止调度 |
| 连接成功 | 仅在收到 `LoginRsp` 后清零 `_attempt` 并发送 `RemoteLinkRestored` |

还要取消 `HandleRemoteConnected()` 在 **TCP 刚连上时清零** 的逻辑。否则会出现：

1. TCP 连上；
2. 登录失败或服务器马上踢掉；
3. TCP 再断；
4. `_attempt` 又从 0 开始；
5. 永远停留在 3 秒重试档，进不了 30 秒封顶档。

重连状态机（简化）：

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Waiting : 连接断开
    Waiting --> Connecting : 退避时间到
    Connecting --> Waiting : 失败 / 断开
    Connecting --> AwaitingLogin : TCP 已连接
    AwaitingLogin --> Waiting : 登录失败 / 断开
    AwaitingLogin --> Restored : 收到 LoginRsp
    Restored --> Idle : _attempt = 0
```

注意 `AwaitingLogin` 是一个真实存在的中间态：TCP 已连、业务未就绪。把它当成成功是这次改造要修的核心问题之一。

### UE 的 480 秒本地兜底

UE 侧 `RemoteLinkGuard.lua` 的现有逻辑：

```mermaid
sequenceDiagram
    participant G as Godot
    participant U as UE RemoteLinkGuard
    participant P as 玩家

    G->>U: RemoteLinkLost
    U->>U: 启动 480 秒计时，显示“重连中”
    alt 480 秒内恢复
        G->>U: RemoteLinkRestored
        U->>U: 解除阻断
    else 480 秒内失败
        G->>U: RemoteLinkFailed
        U->>P: 弹窗
        P->>U: 确认
        U->>G: QuitApp
        G->>G: 退出
    else 480 秒无消息
        U->>U: OnRemoteLinkFailed()
        U->>P: 弹窗
        P->>U: 确认
        U->>G: QuitApp
    end
```

改造后：

- 480 秒到达时**只打印 Warning**；
- 保持“重连中”状态；
- 不调用 `OnRemoteLinkFailed()`；
- 之后任意时间收到 `RemoteLinkRestored`，照常解除阻断。

这样 UE 不再对“服务端长时间不可达”做不可逆判断，把恢复权留给持续重连的 Godot。

### 最小改动范围

| 端 | 文件 | 改动 |
|:---|:-----|:-----|
| Godot | `GameRoot.cs` | 解除 Steam 失败事件到退出流程的接线；停用自动退出 |
| Godot | `SteamConnectionMonitor.cs` | 修改退出相关日志/注释，暂不重构状态机 |
| Godot | `RemoteReconnectManager.cs` | 删除耗尽停止分支；30 秒无限重试；计数饱和；`LoginRsp` 才清零；不自动发 `RemoteLinkFailed` |
| UE | `RemoteLinkGuard.lua` | 480 秒只告警，不转 `Failed`、不退出 |

### 明确不做的事

- 不全面改造所有 Steam SDK 业务入口；
- 不实现 Steam 客户端重启后的 SDK 重新初始化；
- 不把 Monitor 重构为完整可逆状态机；
- 不修改冷启动阶段的 Steam/登录失败策略；
- 不删除 `RemoteLinkFailed` 协议与调试入口，保留手工测试能力。

这些不是“永远不做”，而是本次止血不扩大范围；后续若要支持 Steam 重启重绑，需要单独立项。

## 踩坑排查

| 现象 | 根因 | 处理 |
|:-----|:-----|:-----|
| Godot 不退了，UE 8 分钟后仍退出 | UE 480 秒兜底未改 | 同步修改 `RemoteLinkGuard.lua` |
| 第 11 次后仍每 3 秒重试 | TCP 连上就清零 `_attempt` | 改为收到 `LoginRsp` 才清零 |
| 日志显示 `85324/10` | 删除上限后仍无限自增 | 计数饱和在 `MaxAttempts` |
| 服务器恢复后不解除阻断 | 只重连未重登 | 成功标准必须包含 `LoginRsp` |
| 启动时无 Steam 也不退出 | 误删冷启动校验 | 运行期与冷启动策略分开 |
| 断线后仍提示“即将退出” | 注释/日志未同步 | 修改 Monitor 的退出相关文案 |
| 手工测试无法模拟失败 | 删除了 `RemoteLinkFailed` | 保留协议与调试入口 |
| 恢复通知与重连状态错位 | 迟到回调 | 仅在 `LoginRsp` 后发送 `RemoteLinkRestored` |

### 改造后的能力边界

**能解决**：

- 挂机期间 Steam 后端断线，不再杀 Godot；
- 挂机期间 Steam 客户端正常退出，不再杀 Godot；
- 游戏服务器断线超过 10 次，仍每 30 秒持续重连；
- 服务恢复后，通过 `LoginRsp → RemoteLinkRestored` 自动恢复；
- UE 前台断网超过 480 秒，不再进入“游戏即将退出”。

**暂时不能保证**：

- 冷启动时没有 Steam 仍能进入游戏；
- Steam 被强杀后，当前进程能重新绑定到重启的 Steam 客户端；
- TCP 已连接但服务器始终不返回 `LoginRsp` 时自动重建连接（当前缺少重登响应 watchdog）；
- Godot 独立挂机期间断线、随后才启动 UE 时，UE 能立即拿到完整的重连状态快照。

## 检查清单

- [ ] 运行期 Steam 掉线不再触发 `Quit` / `Environment.Exit`。
- [ ] 冷启动 Steam 不可用仍保持原有失败行为。
- [ ] `RemoteReconnectManager` 在 10 次后固定 30 秒重连，不再终止。
- [ ] `_attempt` 饱和在 `MaxAttempts`，日志可读。
- [ ] `_attempt` 只在收到 `LoginRsp` 后清零。
- [ ] 不再自动发送 `RemoteLinkFailed`，但保留协议与调试入口。
- [ ] UE 480 秒兜底只告警，不转失败、不退出。
- [ ] 迟到的 `RemoteLinkRestored` 仍能正常解除阻断。
- [ ] Monitor 的日志/注释与实际行为一致。
- [ ] 正常主动退出流程不受影响。

### 上线前最小验证

1. 模拟 `SteamServersDisconnected`，等待超过宽限时间，确认 Godot 与 UE 都不退出。
2. 正常关闭 Steam 客户端，确认挂机与服务器心跳继续。
3. 断开游戏服务器，确认第 11 次以后仍固定约 30 秒重试。
4. 第 11 次以后恢复服务器，确认收到 `LoginRsp` 并恢复正常。
5. UE 保持前台断网超过 480 秒，确认不进入“游戏即将退出”。
6. 玩家主动退出功能仍正常结束 Godot 与 UE。
7. 确认启动时 Steam 不可用仍保持原有失败行为。

## 相关章节

- [12.1 Steam 游戏内覆盖与网页拉起](01-Steam游戏内覆盖与网页拉起.md)：Steam 能力降级时的失败分支。
- [12.2 Steam 交易市场接入](02-Steam交易市场接入.md)：交易过程中的断线与登录态。
- [7.1 网络架构总览](../07-网络与通信/01-网络架构总览.md)：心跳、连接状态机与重连配置。
- [7.6 断线重连与顶号处理](../07-网络与通信/06-断线重连与顶号处理.md)：会话终止与普通断线的分流。

## 来源

- `Projs/GoldenCity/doc/TDD/Steam客户端掉线和无限断线重连.md`：结论；1. Steam 断线不再退出 Godot；2. `RemoteReconnectManager` 无限重连与 `_attempt` 问题；3. UE 的 480 秒本地兜底；最小改动范围；明确边界；上线前最小验证。
- `Projs/GoldenCity/doc/TDD/顶号操作TDD.md`：普通断网与顶号终止的策略边界（跨端上下文）。

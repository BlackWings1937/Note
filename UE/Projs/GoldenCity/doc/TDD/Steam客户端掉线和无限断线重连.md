## 结论

**可以，适合作为今天上线的 P0 止血方案。**  
它不要求今天完成 Steam 业务门禁和完整状态机重构，影响面相对可控。

不过我建议把它视为 **“两项核心改动 + 一项必须同步的小改动”**。否则 UE 存在时，仍可能在 480 秒后引导玩家退出。

---

## 1. Steam 断线不再退出 Godot：赞成

当前真实退出链是：

`SteamConnectionMonitor.EscalateGone`  
→ `OnSteamLinkFailed`  
→ `GameRoot.OnSteamClientGone`  
→ `GetTree().Quit()`  
→ 3 秒后 `Environment.Exit(0)`

今天最稳妥的止血方式是：

- 解除 `GameRoot.InitializeSteamMonitor()` 中 `OnSteamLinkFailed` 到 `OnSteamClientGone` 的绑定；
- 移除或停用 `OnSteamClientGone()` 的自动退出逻辑；
- 保留 Monitor 的断线检测和日志；
- 不改 Shipping 启动阶段的 Steam 初始化校验。

也就是说：

- **已经启动并进入挂机状态后 Steam 掉线：不退出。**
- **启动时 Steam 就没有运行：仍按现有逻辑提示并退出。**

这个边界适合今天快速上线。

### 一个代码一致性问题

当前 Monitor 超时后会进入不可逆的 `Gone`，并且不再恢复。短期可以接受，因为目前：

- `OnDegradedChanged`
- `IsDegraded`
- `IsGone`

都没有业务消费者。

但应同步修改“执行退出编排”等日志和注释，避免线上日志显示要退出，实际却没有退出。完整的可逆 Online/Offline 状态机可以放到后续版本。

---

## 2. `RemoteReconnectManager` 无限重连：赞成

当前终止点在 `ScheduleReconnect()`：

- `_attempt >= MaxAttempts`
- 发送 `RemoteLinkFailed`
- 停止调度后续重连

短期应改为：

- 前 10 次继续使用当前退避；
- 达到 10 次后不再增长退避阶段；
- 后续固定每 30 秒重连一次；
- 不再自动发送 `RemoteLinkFailed`；
- 连接并收到 `LoginRsp` 后，正常清零并发送 `RemoteLinkRestored`。

### 建议避免 `_attempt` 无限递增

不要只是删除最大次数判断后继续 `_attempt++`，建议把计数饱和在 `MaxAttempts`：

- 第 1～10 次：正常增长；
- 第 10 次之后：一直保持 10，日志可显示 `10+`；
- 退避索引始终取最后一档 30 秒。

这样不会出现状态标签显示 `85324/10`，也没有极长期整数溢出的隐患。

### 必须同时调整一个现有逻辑

当前 `HandleRemoteConnected()` 在 **TCP 刚连上时就把 `_attempt` 清零**。建议今天一起取消这个清零，只在真正收到 `LoginRsp` 后清零。

否则遇到以下情况：

1. TCP 连上；
2. 登录失败或服务器马上踢掉；
3. TCP 再断；
4. `_attempt` 又从 0 开始；

它会一直用 3 秒重试，永远进入不了 30 秒封顶档。

正确的成功标准应该仍然是当前已有的：

> 收到 `LoginRsp`，而不是仅 TCP Connected。

---

## 3. 必须处理 UE 的 480 秒本地兜底

这是当前方案最容易漏掉的地方。

`RemoteLinkGuard.lua` 中存在：

- `LOCAL_FALLBACK_TIMEOUT = 480`
- 收到 `RemoteLinkLost` 后启动计时；
- 480 秒内没有 `Restored/Failed`，UE 自己调用 `OnRemoteLinkFailed()`；
- 玩家确认后 UE 发送 `QuitApp`，最终 Godot 也会退出。

所以即便 Godot 已改成无限重连，**UE 前台存在时，8 分钟后仍会进入退出流程。**

今天建议把这个兜底改为：

- 480 秒到达时只打印 Warning；
- 保持“重连中”状态；
- 不调用 `OnRemoteLinkFailed()`；
- 之后任意时间收到 `RemoteLinkRestored`，照常解除阻断。

如果本次需求只保证“UE 未启动的 Godot 独立挂机”，这个问题不会触发；但如果对外宣称“运行期无限重连”，就必须一起改。

---

## 今天建议的最小改动范围

### 必改

1. `GameRoot.cs`
   - 解除 Steam 失败事件到退出流程的接线；
   - 移除或停用 `OnSteamClientGone()` 自动退出。

2. `SteamConnectionMonitor.cs`
   - 修改退出相关日志和注释；
   - 暂时保留现有状态机，不做全面重构。

3. `RemoteReconnectManager.cs`
   - 删除自动耗尽停止分支；
   - 达到 `MaxAttempts` 后以 30 秒无限重试；
   - `_attempt` 饱和而非无限增长；
   - TCP Connected 时不清零，收到 `LoginRsp` 才清零；
   - 不再自动发送 `RemoteLinkFailed`。

4. `RemoteLinkGuard.lua`
   - 480 秒兜底只告警，不再转入 `Failed` 和退出。

### 今天不建议扩大范围

- 不全面改造所有 Steam SDK 业务入口；
- 不实现 Steam 客户端重启后的 SDK 重新初始化；
- 不重构 Monitor 为完整可逆状态机；
- 不修改冷启动阶段的 Steam/登录失败策略；
- 不删除 `RemoteLinkFailed` 协议和调试入口，保留手工测试能力即可。

---

## 这次止血后的明确边界

### 能解决

- 挂机期间 Steam 后端断线，不再杀 Godot；
- 挂机期间 Steam 客户端正常退出，不再杀 Godot；
- 游戏服务器断线超过 10 次，仍每 30 秒持续重连；
- 服务恢复后，仍可通过 `LoginRsp → RemoteLinkRestored` 自动恢复。

### 暂时不能保证

- 冷启动时没有 Steam 仍能进入游戏；
- Steam 被强杀后当前进程能重新绑定到重启的 Steam 客户端；
- TCP 已连接但服务器始终不返回 `LoginRsp` 时自动重建连接——当前缺少重登响应 watchdog；
- Godot 独立挂机期间断线、随后才启动 UE 时，UE 能立即拿到完整的重连状态快照。

这些作为后续改造项是可以接受的，不建议今天扩散范围。

---

## 上线前最小验证

1. 模拟 `SteamServersDisconnected`，等待超过宽限时间，确认 Godot 和 UE 都不退出。
2. 正常关闭 Steam 客户端，确认挂机和服务器心跳继续。
3. 断开游戏服务器，确认第 11 次以后仍固定约 30 秒重试。
4. 第 11 次以后恢复服务器，确认收到 `LoginRsp` 并恢复正常。
5. UE 保持前台断网超过 480 秒，确认不进入“游戏即将退出”。
6. 玩家主动退出功能仍正常结束 Godot 和 UE。
7. 确认启动时 Steam 不可用仍保持原有失败行为。

**因此我的建议是：按这个 P0 方案做，但必须把 `RemoteLinkGuard` 的 480 秒自动失败一起纳入。**  
如果方案确认，请切换到 CRAFT 模式，我可以按这个最小范围落地。
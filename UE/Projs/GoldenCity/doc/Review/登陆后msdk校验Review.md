-
已按 TDD 逐步对照代码走了一遍（`MsdkAuthReporter` / `HeartbeatManager` / `ProtocolSender` / `NetworkGateway` / `GameInfrastructure` / `GameRoot` / `LoginGameMode` / `MsdkLoginClient` / Lua 侧 + 配表），结论如下。

## 一、总体符合度

| TDD Step | 落地情况 |
|---|---|
| Step 0 `cs.pb` 重导 | ✅ `Script/pb/cs/cs.pb` 已含 `MsdkOpenID` 字段名，UE 直连心跳不会 encode 报错 |
| Step 1 `NetworkGateway` | ✅ `ApplyBaseHeaders` 纯同步、无 await；`CurrentServerUsesMsdk` 已暴露；终止码数组已扩 |
| Step 2 `GameRoot` 去预热 | ✅ 启动期 `MsdkLoginClient.Start()` 已删，退出 `Shutdown()` 保留 |
| Step 3 `MsdkAuthReporter` | ⚠️ 已新增，但**存在 P0 调试短路**（见下） |
| Step 4 心跳链路 | ✅ 接通 |
| Step 5 `GameInfrastructure` 接线 | ✅ 顺序正确（reporter 先于 heartbeat） |
| Step 6 Lua 错误码 | ⚠️ 已同步，但码值与 TDD 不同（20001/20002/20005/20006） |
| Step 7 错误码配表 | ❌ **ErrorCodeCfg 没有 20001/20002/20005/20006 任何一行** |
| Step 8 注释订正 | ✅ 完成，无 `MsdkWaitMs` / `RefreshMsdkAuthHeaderAsync` 残留 |

---

## 二、P0：`TakeForHeartbeat` 里留了调试短路，当前链路是「必被踢」状态

```141:157:GoddotApp/scripts/Core/MsdkAuthReporter.cs
		openId = "12138";
		token = "12138";
		return true;

		lock (_lock)
		{
			openId = "";
			token = "";
			if (_state != State.Pending && _state != State.Carrying)
				return false;
			...
		}   /**/
```

后果（三条同时发生）：

1. **每一次心跳**都携带假凭证 `12138/12138` → `IsUseMsdk=1` 的服第一个心跳就 `verify_login` 失败 → `KickCause_MsdkAuthFailed`（20005）→ 直接进终止态、不可重连。连 180s 窗口都用不上，比"取不到凭证"更糟。
2. 整个真实状态机（`Pending/Carrying/Done`、`MaxCarryCount`、`Skipped` 门禁）全部变成不可达代码，`[MsdkAuth] 凭证就绪` 之后永远不会出现 `恰好 3 次` 的收敛行为，日志会每 5s 刷一条 `[Heartbeat] 本次携带 MSDK 补证`。
3. `Skipped`（`IsUseMsdk=0` / `msdk_login_enabled=false`）也会带假凭证，兼容路径一起破。

另外编译期只会给 CS0162 warning，不会报错，**极易漏掉**。建议直接恢复：

```csharp
	public bool TakeForHeartbeat(out string openId, out string token)
	{
		lock (_lock)
		{
			openId = "";
			token = "";
			if (_state != State.Pending && _state != State.Carrying)
				return false;

			openId = _openId;
			token = _token;
			_carried++;
			_state = _carried >= MaxCarryCount ? State.Done : State.Carrying;
			return true;
		}
	}
```

> 若确实需要保留"假凭证"用于验证服务端 20005 分支，请改成由 `AppConfig` 的调试开关控制、且只在 Debug 构建生效，不要用 `return` 短路把正式逻辑变成死代码。

---

## 三、线程安全专项

### 3.1 `FetchAsync` 无异常保护 → 状态机可能永久卡在 `Fetching`（高危）

```103:119:GoddotApp/scripts/Core/MsdkAuthReporter.cs
	private async Task FetchAsync()
	{
		var r = await MsdkLoginClient.GetValidAsync(FetchTimeoutMs);
		lock (_lock)
		{
			...
		}
```

- `GetValidAsync` 末尾是 `done == task ? task.Result : null`，task faulted 时 `.Result` 抛 `AggregateException`；`RunOnceAsync` 里 `WaitForExit` / `Dispose` / `ProjectSettings.GlobalizePath`（线程池调 Godot API）等都不在 try 内。
- 一旦抛出：`lock` 块不执行 → `_state` 永远停在 `Fetching` → `ArmAfterLogin` 的 `if (_state == State.Fetching) return` 把**后续所有重登的重试机会全部吃掉**，且 `_ = FetchAsync()` 是 fire-and-forget，异常被 `UnobservedTaskException` 吞掉，**日志里什么都看不到**。排查成本极高。

建议：

```csharp
	private async Task FetchAsync()
	{
		MsdkLoginClient.Result r = null;
		try
		{
			r = await MsdkLoginClient.GetValidAsync(FetchTimeoutMs);
		}
		catch (Exception e)
		{
			MainThreadDispatcher.LogErr($"[MsdkAuth] 取凭证异常: {e.GetType().Name} {e.Message}");
		}

		bool ok = r is { Ok: true };
		lock (_lock)
		{
			if (ok)
			{
				_openId = r.OpenId ?? "";
				_token = r.Token ?? "";
				_obtainedAtUtc = DateTime.UtcNow;   // 见 3.5
				_carried = 0;
				_state = State.Pending;
			}
			else
			{
				_state = State.Idle;   // 任何失败路径都必须退回 Idle，保住重试能力
			}
		}
		// 日志用局部量，不读字段（见 3.2）
	}
```

### 3.2 日志在锁外读共享字段

```121:126:GoddotApp/scripts/Core/MsdkAuthReporter.cs
		if (r is { Ok: true })
		{
			MainThreadDispatcher.Log(
				$"[MsdkAuth] 凭证就绪 channel={r.Channel} openIdLen={_openId.Length} tokenLen={_token.Length} ...");
```

`_openId/_token` 在锁外读。当前只有 `FetchAsync` 写、且同一时刻只有一个在跑，实际不会炸；但这是"靠不变量撑着"的写法，后面谁加一条 reset 路径就成 race。改成读局部 `r.OpenId.Length / r.Token.Length` 即可，零成本。

### 3.3 `ArmAfterLogin` 抛异常会掐断后面的 `OnLoginRsp` 订阅者（架构级隐患）

`OnLoginRsp` 是单播链串行 Invoke，整体包在 `ProtocolDispatcher.HandleServerFrame` 的 `try/catch` 里，异常只会被记成一句"解析 Login.Rsp 失败"。订阅顺序是：`ConfigCrypto` → **`MsdkAuthReporter`** → `RemoteReconnectManager` / `NetEventBridge` / `DebugManager`。也就是说 `ArmAfterLogin` 里任何一个意外 NRE，会导致**重连管理器和 UI 事件桥收不到 LoginRsp**，表现为"登录卡住但日志只有一行解析失败"。

建议把订阅做成硬隔离：

```csharp
		_eventHub.OnLoginRsp += _ =>
		{
			try { _msdkAuthReporter.ArmAfterLogin(); }
			catch (Exception e) { MainThreadDispatcher.LogErr($"[MsdkAuth] Arm 异常: {e}"); }
		};
```

（更彻底的做法是 `NetworkEventHub.DispatchRsp` 内对每个 handler 单独 try/catch，但那超出本次改动范围。）

### 3.4 `MsdkLoginClient` 静态状态的跨线程可见性与锁粒度

调用方从"启动期主线程"变成了"**网络接收线程**"（`OnLoginRsp` → `ArmAfterLogin` → `Start()`），下面几处的暴露面因此变大了：

- `_enabled` / `_last` / `LastFailKind` 全是无 `volatile`、无锁的静态字段，写在线程池、读在网络线程。x64 CLR 下实际安全（store-store 有序），但语义上不严谨，建议 `_last` 改 `Volatile.Read/Write`，`LastFailKind` 加 `volatile`。
- `EnsureInflight` 竞态：`Start()` 起一次 inflight，紧接着 `GetValidAsync` 又调一次 `EnsureInflight`，若第一次已 `IsCompleted`（例如 helper 缺失瞬间失败），会**再拉起一次子进程**。既然现在是 `Start()` + `GetValidAsync` 成对调用，`ArmAfterLogin` 里的 `MsdkLoginClient.Start()` 可以只负责置 `_enabled = true`，拉起交给 `GetValidAsync` 内部统一做。
- `Shutdown()` 在**静态锁内**执行 `Process.Kill(entireProcessTree: true)` + `Job.Dispose()`，同一把锁被 `EnsureInflight`（网络线程）争用 → 退出瞬间可能阻塞网络线程若干毫秒~百毫秒。不致命，但退出路径上建议把 Kill 挪到锁外（锁内只取引用置空）。

### 3.5 【逻辑 + 时效】内存凭证被无限期复用（真实可复现的被踢路径）

```81:85:GoddotApp/scripts/Core/MsdkAuthReporter.cs
			if (!string.IsNullOrEmpty(_openId) && !string.IsNullOrEmpty(_token))
			{
				_state = State.Pending;       // 凭证还在内存，直接重新排队上报
```

`MsdkLoginClient` 自己有 `CacheTtl = 20min`（因为子进程退出后 MSDK 不再按 `MSDK_REFRESH_INTERVAL=1800s` 刷新），但 `MsdkAuthReporter._openId/_token` **没有任何 TTL**。场景：玩家在线 3 小时 → 拔网线重连 → 重登 LoginRsp → 走这条短路，把 3 小时前的 token 再报一次 → 服务端 `verify_login` 失败 → **20005 终止态，不允许重连，必须重启客户端**。这比"取不到凭证"严重，因为它是必然失败而不是概率失败。

修法二选一（推荐后者，更简单）：

1. 给 reporter 加 `_obtainedAtUtc`，超过 `CredentialTtl`（取 ≤ `MsdkLoginClient.CacheTtl`，如 15min）就当没有凭证，走 `Fetching`；
2. **直接删掉"复用内存凭证"分支**，每次 Arm 都走 `FetchAsync` —— `MsdkLoginClient.GetValidAsync` 内部本来就有 20min 缓存命中，命中时是同步返回、零开销，正好把"是否新鲜"的判定收敛到唯一一处。

### 3.6 `HeartbeatManager` 的既有跨线程字段（本次未引入，但在检查范围内）

```141:153:GoddotApp/scripts/Protocol/HeartbeatManager.cs
	private void OnHeartbeatRsp(HeartbeatRsp rsp)
	{
		_lastServerTime = rsp.ServerTime;
		long sendTicks = _sendTicksMs;
		_sendTicksMs = 0;
```

`OnHeartbeatRsp` 在**网络线程**，`SendOnce` 在**主线程 Timer**，两者对 `_sendTicksMs`（读-改-写）和 `_lastServerTime` 无任何同步。后果是偶发丢一次 RTT 或算出假值（`RttMaxMs` 已挡掉大部分），不影响 MSDK 链路。若要清干净：`_sendTicksMs` 改 `Interlocked.Exchange` 取走、`Volatile.Write` 写入；`_lastServerTime` 改 `Volatile`。

另外 `MsdkAuthReporter.TakeForHeartbeat` 的注释写"在主线程心跳 Timer 中调用"是准确的，锁也只在内部短临界区、不回调外部代码，**无死锁风险**，这点设计是对的。

### 3.7 `NetworkGateway` 跨线程字段

- `_useMsdkForServer`、`_loginSteamId` 由 `LoginAsync`（主线程/UI 线程）写，`CurrentServerUsesMsdk` 被网络线程读，无 volatile。实际有 WS 建连/收包的 happens-before 兜着，且默认值 `true` 是保守侧（宁可多拉一次子进程），风险低，提一下备案。
- `_cachedHeaders` 在 `_remoteConnectLock` 内读写，OK。

---

## 四、错误码 / 配表（P1，联调会直接撞上）

实现用的是 `{20001, 20002, 20005, 20006}`，而 TDD 写的是 `{10000, 10001, 11304, 11305}`：

```198:198:GoddotApp/scripts/Core/NetworkGateway.cs
	private static readonly int[] SessionTerminalErrorCodes = { 20001, 20002, 20005, 20006 };
```

Godot 与 Lua 两端已一致（`SessionTerminationGuard.lua` 第 15 行同为 `{20001, 20002, 20005, 20006}`），这点没问题。但：

1. **`ErrorCodeCfg` 里一行都没有**。表里只有旧的 `10000 / 10001`（和一个 20009）。而终止弹窗文案走 `ErrorTextResolver.Resolve` → 查不到就 `GD.PrintErr` 并**原样显示服务端 ErrMsg**（很可能是英文/技术串），或 `#20005`。TDD Step 7 的配表任务等于没做，只是码值要改成 20001/20002/20005/20006 四行（ShowType 对齐原 10001 的 `2`），同时按 `LocalizeCols` 流程补 LOC key。
2. **`10000 / 10001` 被从终止列表里摘掉了**，需要确认这是服务端统一换号段（Kickoff→20001）的刻意行为。若服务端还会发 10000/10001，现在客户端对顶号就不再进终止态、而会走 `RemoteReconnectManager` 自动重连 → "重连→再被顶"死循环，正好踩中 TDD 红线 3。这一条建议和服务端书面确认后，把旧码保留一段过渡期（`{10000,10001,20001,20002,20005,20006}`）更稳。
3. 顺带：`NetworkGateway` 注释里仍称 `20002 = Banned`，但封禁和 MSDK 失败共用一套"会话终止"表现（弹窗 + 退出）是可以的，只是文案必须各自配表，否则封禁玩家会看到裸 ErrMsg。

---

## 五、其它逻辑隐患（P2，建议记 TODO）

1. **carry 计数与"发出去了"无关**：`ProtocolSender.Send` 是 `_ = _gateway.SendToRemoteAsync(frame)` 的 fire-and-forget，失败不回传。若 3 次 carry 恰好落在链路抖动期，计数烧完进 `Done`，本次会话再也不报 → 180s 被踢（要靠重连重登才恢复）。鉴于服务端幂等，把 `MaxCarryCount` 提到 5~6、或改成"收到 HeartbeatRsp 才算一次有效 carry"都能显著降低概率，后者更贴合语义。
2. **取凭证失败后没有窗口内重试**：`Idle` 只能等下一次 `LoginRsp`，而正常在线不会再有 LoginRsp，所以必定走到 20006。TDD 红线 4 允许"不自判失败"，但不代表不能重试——建议在 `Idle` 后用一个一次性 Timer（如 30s）在 180s 窗口内再 Fetch 一次（`MsdkLoginClient` 的失败不缓存，重试成本就是再拉一次 helper），对红线 4 没有违反。
3. `FetchTimeoutMs = 60000` 与 `GetValidAsync` 内 `Task.Delay(60s)` 不取消 → 每次超时留一个悬挂定时器（极轻微），顺手可用 `CancellationTokenSource` 收掉。
4. `IsReported` 目前无任何调用点，属死代码；可留作调试面板用，但建议加 `// 调试用` 标注避免后人误以为是业务开关。
5. `ArmAfterLogin` 不看 `LoginRsp` 内容，任何 LoginRsp（含服务端语义上失败的回包）都会拉起 helper 子进程；当前登录失败走 `ErrorRsp`，所以实际没问题，备案。
6. 日志口径检查通过：全链路（`MsdkLoginClient` / `MsdkAuthReporter` / `HeartbeatManager` / Lua `ProtoPacket`）**均只打长度，无 token 原文**。唯一残余风险是 `MsdkLoginClient` 把子进程 stderr 全量转打（`p.ErrorDataReceived`），若 MSDK SDK 自己往 stderr 吐 token 就会落盘——属既有行为，可留观察。

---

## 六、建议的修复顺序

```mermaid
flowchart TD
    A["P0 删除 TakeForHeartbeat 调试短路<br/>恢复真实状态机"] --> B["P0 FetchAsync 加 try/catch<br/>失败一律回落 Idle"]
    B --> C["P0 删掉'复用内存凭证'短路<br/>或加 15min TTL"]
    C --> D["P1 ErrorCodeCfg 补 20001/20002/20005/20006 + LOC"]
    D --> E["P1 与服务端确认 10000/10001 是否仍在用<br/>决定是否过渡期并存"]
    E --> F["P2 OnLoginRsp 订阅加 try/catch 隔离"]
    F --> G["P2 MaxCarryCount 改为按 HeartbeatRsp 计数<br/>+ Idle 后窗口内重试一次"]
    G --> H["P2 MsdkLoginClient volatile / Shutdown 锁外 Kill"]
```

自检清单也建议补三条：
- 断网 3 小时后重连重登，确认**不是**复用旧 token 被 20005 踢；
- 手动 kill helper 使 Fetch 抛异常，确认日志有 `[MsdkAuth] 取凭证异常` 且后续重登仍会重试（验证不卡 `Fetching`）；
- 构造 20005/20006，确认弹窗显示的是**配表本地化文案**而不是裸 ErrMsg / `#20005`。

---

当前是 **ask 模式**，我只做了只读分析、没有改动任何文件。上面的片段可以直接复制套用；如果你希望我把这些改动直接落到 `MsdkAuthReporter.cs` / `GameInfrastructure.cs` / `MsdkLoginClient.cs`（配表那两步仍需人工导表），切到 **craft 模式** 我就按 P0→P2 的顺序实施。
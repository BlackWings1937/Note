确认落地细节，我再精确核对几处改动点。
已核对完所有落点。以下是可直接交给其他 AI 执行的实施方案。

---

# MSDK 校验迁移实施方案（执行版）

> 面向执行者：本文档给出精确的文件、位置、代码与自检项。**不要擅自扩大改动范围**，每一步都标注了「禁止事项」。

---

## 0. 背景与已确认契约（不可更改的前提）

MSDK 校验由 **WS 握手头** 迁移到 **登录后心跳字段补证**。服务端已定型，客户端对齐即可。

| 契约项 | 确认结论 |
|---|---|
| 传输载体 | `HeartbeatReq.MsdkOpenID`(5) / `MsdkToken`(6)，**无新协议、无新 MsgType** |
| 上报次数 | 整个登录会话**只需一次**；服务端收到首个非空即 verify，通过后落 `role.status` 持久化，后续重报直接忽略（幂等） |
| 成功信号 | **无正向回执**。`HeartbeatRsp` 无校验字段 → "没被踢 = 通过" |
| 失败信号 | `11304 ErrMsdkAuthRejected`（ret!=0 / openid 与 roleid 绑定不匹配 / 签名错误）、`11305 ErrMsdkAuthTimeout` |
| 失败顺序 | **先发 `ErrorRsp` 再断连**，与 `10000/10001` 同机制 → 客户端零成本复用终止态 |
| 握手头 | gatews Upgrade 阶段**已不校验**，客户端**明确不再携带** `x-msdk-openid` / `x-msdk-token` |
| 超时兜底 | **心跳处理内判定**（非独立 Tick 定时器），窗口 `MsdkVerifyTimeoutSec` 默认 180s；客户端完全不发心跳时由 gatews 的 WS 心跳超时兜底 |
| 跳过场景 | `IsUseMsdk=0` 的服、UE 编辑器直连 → **完全跳过校验与超时踢人** |
| 灰度 | 无灰度，开发期直接切 |

**职责边界**：正式包（Shipping / 中继模式）服务器心跳由 Godot 独占发送，UE 只发本地 `LocalPing`。因此 **MSDK 补证 100% 在 Godot 侧实现，UE Lua 业务逻辑不需要任何改动**。

---

## 1. 四条红线

1. **建连路径禁止出现任何 `await` MSDK 相关调用**——这是本次改造的全部收益来源（省 4~6s）。
2. **`Token` 禁止落日志**，只允许打长度；`OpenID` 为口径一致也只打长度（对齐 UE 侧 `ProtoPacket` 已有做法）。
3. **`11304/11305` 必须进终止态**，绝不能走自动重连——否则变成"重连 → 180s 后再被踢"死循环。
4. **客户端不自行判定校验成败**。本地取不到凭证时只打 ERROR 日志，不主动终止会话；唯一事实源是服务端的 Kickoff。理由：避免"客户端认为失败、服务端其实通过"的状态分叉。

---

## 2. 执行步骤

### Step 0（P0 前置核查，必须最先做）

commit `c86a395` 已给 UE 侧 `ProtoPacket:SendHeartbeatReq` 加了 `MsdkOpenID/MsdkToken` 两个字段写入 `msgData`：

```1979:1987:GoldenCity/Content/Script/Managers/NetworkManager/ProtoPacket.lua
function ProtoPacket:SendHeartbeatReq(clientVersion, steamVersion, msdkOpenID, msdkToken)
    local msgData = {
        ClientTime    = os.time(),
        ServerTime    = ProtoPacket.LastServerTime,
        ClientVersion = clientVersion or "",
        SteamVersion  = steamVersion  or 0,
        MsdkOpenID    = msdkOpenID    or "",
        MsdkToken     = msdkToken     or "",
    }
```

**核查**：`GoldenCity/Content/Script/pb/cs/cs.pb` 是否已随 proto 重新导出。

验证方法：用 lua-protobuf 加载 `cs.pb` 后检查 `gc.goldencity.cs.HeartbeatReq` 是否含字段 5/6；或直接在编辑器直连模式跑一次，看心跳是否 encode 报错。

- **未更新** → `pb.encode` 会对未知字段 `MsdkOpenID` 直接 error，**编辑器直连模式心跳全挂**（与 MSDK 无关，是已引入的现存缺陷）。必须先用导表工具重新导出 `cs.pb` 再继续。
- 已更新 → 跳过。

同时对齐两份 proto 的注释（服务端实现以「**心跳处理内判定**」为准，**不是** `role.Tick`）：

```245:249:DesignConfig/protocol/cs/goldencity.proto
  //   · 超时兜底（心跳自身承担，不再独立起 Tick 定时器）：
  //       每次心跳到达时，若 role.status."校验通过时间戳"仍为 0 且 now > LoginAt + MsdkVerifyTimeoutSec
  //       → Kickoff(KickCause_MsdkAuthTimeout)；
  //       极端情况下客户端完全不发心跳：由 gatews 侧的 ws 心跳超时直接断连兜底（连接层面），
  //       goldencity 不再重复做定时器层的兜底。
```

以 `DesignConfig/protocol/cs/goldencity.proto` 的上述文本为准，跑一次 `conv_cs_pb.bat` 覆盖到 `GoldenCity/Content/Script/pb/cs/`。**仅改注释，不动字段。**

> **禁止**：不要修改 `HeartbeatReq` 的字段号、字段名、类型。不要重新生成 `Goldencity.cs`（已含 `MsdkOpenID/MsdkToken`，确认过）。

---

### Step 1：`NetworkGateway` 去掉建连阻塞

文件：`GoddotApp/scripts/Core/NetworkGateway.cs`

**1.1** 删除常量（第 63~64 行）：

```63:64:GoddotApp/scripts/Core/NetworkGateway.cs
	/// <summary>首次建连等待 MSDK 登录态的上限。</summary>
	private const int MsdkWaitMs = 10000;
```

**1.2** 修改 `LoginFailKind` 注释（第 54~58 行）。枚举值保留（避免牵连 UI 文案改动），但注释要说明已不再由建连路径置位：

```csharp
	/// <summary>登录失败原因（供 UI 选文案）；建连成功后清 None。</summary>
	/// MSDK 校验自 v5 起迁移到登录后心跳补证（见 MsdkAuthReporter），建连路径不再因 MSDK 失败，
	/// MsdkUnavailable 保留仅为兼容既有文案分支，当前无置位点。
	public enum LoginFailKind { None, MsdkUnavailable }
```

**1.3** 把 `RefreshMsdkAuthHeaderAsync`（第 644~693 行整个方法）替换为同步的 `ApplyBaseHeaders`：

```csharp
	/// <summary>
	/// 写入远程建连的基础鉴权头。
	/// 角色主键 x-role-id 用 SteamId（全格式），两端（UE / Godot）必须填同一个，否则会落到不同角色。
	///
	/// MSDK 校验自 v5 起由 WS 握手头迁移到「登录后心跳补证」（见 HeartbeatReq.MsdkOpenID / MsdkToken
	/// 与 MsdkAuthReporter）：gatews Upgrade 阶段已不再校验，这里明确不下发 msdk 头。
	/// 本方法为纯同步——建连路径不得再出现任何等待 MSDK 的 await（那是启动慢 4~6s 的根因）。
	/// </summary>
	private bool ApplyBaseHeaders()
	{
		// 无 SteamId 无法确定角色，宁可不连也不落到空角色
		if (string.IsNullOrEmpty(_loginSteamId))
		{
			MainThreadDispatcher.LogErr("[Gateway] 无 SteamId，无法确定角色，本次不建连");
			return false;
		}

		_cachedHeaders.Remove("x-msdk-openid");
		_cachedHeaders.Remove("x-msdk-token");
		_cachedHeaders["x-role-id"] = _loginSteamId;
		_cachedHeaders["client_os"] = ClientOsHeader;
		MainThreadDispatcher.Log(
			$"[Gateway] 建连头就绪 roleId={_loginSteamId}（MSDK 走登录后心跳补证，useMsdk={_useMsdkForServer}）");
		return true;
	}
```

**1.4** 修改建连调用点（第 749~754 行）：

```csharp
			// MSDK 已改为登录后心跳补证，建连不再等待子进程登录态（见 ApplyBaseHeaders）。
			if (!ApplyBaseHeaders())
			{
				return;
			}
```

**1.5** 暴露本服是否需要补证（紧跟第 52 行 `_useMsdkForServer` 声明后新增）：

```csharp
	/// <summary>本次登录目标服是否需要 MSDK 补证（ServerListCfg.IsUseMsdk）。供 MsdkAuthReporter 门禁判定。</summary>
	public bool CurrentServerUsesMsdk => _useMsdkForServer;
```

**1.6** 扩充终止错误码（第 184~199 行）。把"顶号"措辞泛化为"会话终止"：

```csharp
	/// <summary>
	/// 会话终止错误码列表：命中即视为会话不可恢复的终止事件，由 Godot 独占识别。
	///   10000 / 10001：顶号（会话被替换）
	///   11304        ：MSDK 校验被拒（token 过期 / openid 与 roleid 不匹配 / 签名错误）
	///   11305        ：MSDK 校验超时（登录后窗口内未经心跳上报，服务端在心跳处理内兜底判定）
	/// 这些错误码必须进终止态而非自动重连——否则会"重连 → 再被踢"死循环。
	/// 与 UE 侧 Utils/SessionTerminationGuard.lua 的 TerminationErrorCodes 保持一致，增删需双端同步。
	/// </summary>
	private static readonly int[] SessionTerminalErrorCodes = { 10000, 10001, 11304, 11305 };

	/// <summary>是否为会话终止类错误码。</summary>
	public static bool IsSessionReplacementError(int errCode)
	{
		for (int i = 0; i < SessionTerminalErrorCodes.Length; i++)
		{
			if (SessionTerminalErrorCodes[i] == errCode)
				return true;
		}
		return false;
	}
```

> 保留方法名 `IsSessionReplacementError` 不改，避免牵动 `RouteRemoteMessage`、`TryTerminateSession` 等多个调用点。只改数组名与注释。

**1.7** 修改 `TryTerminateSession` 内的日志（第 219 行），避免 11304/11305 被误报为"顶号"：

```csharp
		MainThreadDispatcher.Log($"[SessionTermination] 会话终止（errCode={error.ErrCode}），远端会话已永久阻断");
```

> **禁止**：不要改动 `TryTerminateSession` 的去重逻辑、`_sessionTerminated` 原子标记、`RouteRemoteMessage` 的 Err 分支结构。

---

### Step 2：`GameRoot` 移除启动期预热

文件：`GoddotApp/scripts/GameRoot.cs`

删除 `InitializeSteam()` 中的这段（第 572~575 行）：

```572:575:GoddotApp/scripts/GameRoot.cs
		// MSDK 登录在独立子进程完成（msdk/MsdkLoginHelper.exe），与本进程 Facepunch 互不干扰。
		// 这里只预热，NetworkGateway 建连前按需取结果。
		if (_config.MsdkLoginEnabled) MsdkLoginClient.Start();   // false=临时直登，不拉起 MSDK 子进程
```

替换为注释占位，便于后人理解迁移：

```csharp
		// MSDK 子进程不再在启动期预热：校验已迁移到登录后心跳补证，
		// helper 由 MsdkAuthReporter 在收到 LoginRsp 后拉起（见 ArmAfterLogin），
		// 避免 exe 冷启动 + DLL 加载 + 第二份 Steam 初始化与启动主流程抢占 IO/CPU。
```

> **禁止**：不要删除 `GameRoot` 退出路径里的 `MsdkLoginClient.Shutdown()` 调用，子进程清理仍然需要它。

---

### Step 3：新增 `MsdkAuthReporter`

新建文件：`GoddotApp/scripts/Core/MsdkAuthReporter.cs`

```csharp
using System;
using System.Threading.Tasks;

/// <summary>
/// MSDK 登录态补证器（v5+）。
///
/// 背景：MSDK 校验自 v5 起由 WS 握手头迁移到「登录后心跳补证」——gatews Upgrade 阶段不再校验，
/// 改为客户端在登录成功后的 MsdkVerifyTimeoutSec（服务端默认 180s）窗口内，
/// 通过任意一次心跳携带 MsdkOpenID / MsdkToken 完成补证。
///
/// 契约要点：
///   · 服务端收到首个非空 (OpenID, Token) 即调 verify_login，通过后把时间戳落 role.status 持久化，
///     后续重报直接忽略（幂等）——所以多带几次、重登重带都是安全的；
///   · 服务端【无正向回执】，HeartbeatRsp 不含校验结果字段，"没被 Kickoff"即视为通过；
///   · 失败由服务端先发 ErrorRsp(11304 被拒 / 11305 超时) 再断连，走 Godot 终止态（见 NetworkGateway）。
///
/// 本类职责单一：持有待上报凭证 + 上报状态机。不做校验结果判定（唯一事实源在服务端）。
///
/// 线程模型：ArmAfterLogin 在网络线程（eventHub.OnLoginRsp）触发，
/// TakeForHeartbeat 在主线程（心跳 Timer）调用，FetchAsync 在线程池 —— 全部状态访问必须持锁。
/// </summary>
public sealed class MsdkAuthReporter
{
	/// <summary>等待子进程凭证的上限。远小于服务端 180s 窗口，留足"取失败后下次重登再试"的余量。</summary>
	private const int FetchTimeoutMs = 60000;

	/// <summary>
	/// 同一登录会话最多携带凭证的心跳次数。
	/// 服务端无正向回执、且重复上报幂等，故不依赖"送达确认"，直接按固定次数冗余发送覆盖丢包；
	/// 3 次 × 5s 心跳间隔 ≈ 15s，远在 180s 窗口内。
	/// </summary>
	private const int MaxCarryCount = 3;

	private enum State
	{
		Idle,       // 未开始 / 上次取凭证失败，等下一次 LoginRsp 重试
		Fetching,   // 正在等子进程结果
		Pending,    // 凭证就绪，等心跳搭车
		Carrying,   // 已随心跳发出，继续冗余发送直到 MaxCarryCount
		Done,       // 本会话已完成上报
		Skipped,    // 本服 / 本配置无需补证
	}

	private readonly AppConfig _config;
	private readonly NetworkGateway _gateway;

	private readonly object _lock = new();
	private State _state = State.Idle;
	private string _openId = "";
	private string _token = "";
	private int _carried;

	public MsdkAuthReporter(AppConfig config, NetworkGateway gateway)
	{
		_config = config;
		_gateway = gateway;
	}

	/// <summary>
	/// 登录回包到达时调用（含断线重连后的重登）。
	/// 每次 LoginRsp 都重新 arm：服务端对重复上报幂等，重报换取"重连后窗口重新计时"场景下的确定性。
	/// 在网络线程触发。
	/// </summary>
	public void ArmAfterLogin()
	{
		// 门禁：全局总闸（MSDK 故障应急直登）或该服 ServerListCfg.IsUseMsdk!=1 → 服务端完全跳过校验
		if (!_config.MsdkLoginEnabled || !_gateway.CurrentServerUsesMsdk)
		{
			lock (_lock) { _state = State.Skipped; }
			MainThreadDispatcher.Log(
				$"[MsdkAuth] 跳过补证（global={_config.MsdkLoginEnabled}, server={_gateway.CurrentServerUsesMsdk}）");
			return;
		}

		bool needFetch;
		lock (_lock)
		{
			if (_state == State.Fetching)
				return;                       // 正在取，等结果即可

			_carried = 0;
			if (!string.IsNullOrEmpty(_openId) && !string.IsNullOrEmpty(_token))
			{
				_state = State.Pending;       // 凭证还在内存，直接重新排队上报
				needFetch = false;
			}
			else
			{
				_state = State.Fetching;
				needFetch = true;
			}
		}

		if (!needFetch)
		{
			MainThreadDispatcher.Log("[MsdkAuth] 复用已有凭证，等待心跳搭车上报");
			return;
		}

		MsdkLoginClient.Start();              // 子进程在此刻才拉起，不占用启动期
		_ = FetchAsync();
	}

	private async Task FetchAsync()
	{
		var r = await MsdkLoginClient.GetValidAsync(FetchTimeoutMs);
		lock (_lock)
		{
			if (r != null && r.Ok)
			{
				_openId = r.OpenId ?? "";
				_token = r.Token ?? "";
				_carried = 0;
				_state = State.Pending;
			}
			else
			{
				_state = State.Idle;          // 允许下一次 LoginRsp 再试
			}
		}

		if (r is { Ok: true })
		{
			// 敏感字段只打长度，禁止输出 token 原文
			MainThreadDispatcher.Log(
				$"[MsdkAuth] 凭证就绪 channel={r.Channel} openIdLen={_openId.Length} tokenLen={_token.Length} elapsedMs={r.ElapsedMs}");
		}
		else
		{
			// 这类玩家会在服务端窗口到期后被 11305 踢下线，本日志是唯一定位线索，必须打 ERROR
			MainThreadDispatcher.LogErr(
				$"[MsdkAuth] 取 MSDK 凭证失败，本会话将无法补证，预期稍后被 11305 踢下线 kind={MsdkLoginClient.LastFailKind}");
		}
	}

	/// <summary>
	/// 心跳发送前取凭证。返回 false 表示本次心跳两字段传空串（服务端按"无补证"静默跳过）。
	/// 在主线程心跳 Timer 中调用。
	/// </summary>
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

	/// <summary>当前是否已完成本会话的凭证上报（供日志 / 调试面板观测，不参与业务判定）。</summary>
	public bool IsReported
	{
		get { lock (_lock) { return _state == State.Done || _state == State.Skipped; } }
	}
}
```

> **禁止**：不要在本类里做"校验失败"判定或主动终止会话（违反红线 4）。不要把 token 写进任何 `Log` 的字符串内容。

---

### Step 4：心跳链路打通

**4.1** 文件：`GoddotApp/scripts/Protocol/ProtocolSender.cs`

替换 `SendHeartbeatReq`（第 33~36 行）：

```csharp
	/// <summary>心跳请求。msdkOpenId / msdkToken 为 MSDK 登录态补证（v5+），本次不携带时传空串。</summary>
	public void SendHeartbeatReq(int clientTime, int serverTime, string clientVersion = "", ulong steamVersion = 0,
		string msdkOpenId = "", string msdkToken = "")
		=> Send((byte)MsgType.Heartbeat, 0,
			new HeartbeatReq
			{
				ClientTime = clientTime,
				ServerTime = serverTime,
				ClientVersion = clientVersion,
				SteamVersion = steamVersion,
				MsdkOpenID = msdkOpenId ?? "",
				MsdkToken = msdkToken ?? "",
			});
```

**4.2** 文件：`GoddotApp/scripts/Protocol/HeartbeatManager.cs`

构造函数增参（第 41~47 行）：

```csharp
	private readonly MsdkAuthReporter _msdkReporter;

	public HeartbeatManager(ProtocolSender sender, NetworkEventHub hub, NetworkGateway gateway,
		MsdkAuthReporter msdkReporter)
	{
		_sender = sender;
		_hub = hub;
		_gateway = gateway;
		_msdkReporter = msdkReporter;
		_clientVersion = ProjectSettings.GetSetting("application/config/version", "").AsString();
	}
```

替换 `SendOnce`（第 111~121 行）：

```csharp
	private void SendOnce()
	{
		int clientTime = (int)Godot.Time.GetUnixTimeFromSystem();
		// 记录发送时刻用于测 RTT：必须在 SendHeartbeatReq 之前，且用本地单调时钟——
		// ClientTime/ServerTime 是秒级且两端时钟不同步，不能用来配对测时。
		_sendTicksMs = (long)Godot.Time.GetTicksMsec();
		string cv = _clientVersion ?? "";
		ulong sv = _gateway?.CurrentSteamVersion ?? 0;

		// MSDK 登录态补证（v5+）：凭证就绪时搭本次心跳上报，未就绪则两字段传空串，
		// 服务端按"本次心跳无补证"静默处理，不影响其 180s 窗口计时。
		bool carry = _msdkReporter != null && _msdkReporter.TakeForHeartbeat(out var openId, out var token);
		_sender.SendHeartbeatReq(clientTime, _lastServerTime, cv, sv,
			carry ? openId : "", carry ? token : "");

		if (carry)
		{
			// 敏感字段只打长度（对齐 UE 侧 ProtoPacket 口径），禁止输出 token 原文
			GD.Print($"[Heartbeat] 本次携带 MSDK 补证 openIdLen={openId.Length} tokenLen={token.Length}");
		}
	}
```

> **禁止**：不要改动 `_sendTicksMs` 的 RTT 配对逻辑、`RttMaxMs` 判定、`StartHeartbeat` 的幂等保护。

---

### Step 5：`GameInfrastructure` 接线

文件：`GoddotApp/scripts/Framework/GameInfrastructure.cs`

**5.1** 加字段与只读属性（第 29 行 `_heartbeat` 声明附近）：

```csharp
	private HeartbeatManager _heartbeat;
	private MsdkAuthReporter _msdkAuthReporter;
```

```csharp
	/// <summary>MSDK 登录态补证器：登录后取子进程凭证，搭心跳上报一次（见 MsdkAuthReporter）。</summary>
	public MsdkAuthReporter MsdkAuth => _msdkAuthReporter;
```

**5.2** 在 `Init` 中创建并接线。位置：第 113~117 行之间，**必须在 `_heartbeat` 创建之前**（构造依赖）：

```csharp
		_dispatcher = new ProtocolDispatcher(_eventHub);
		_sender = new ProtocolSender(_gateway);

		// 4.005 MSDK 登录态补证（v5+）：校验已从 WS 握手头迁移到登录后心跳字段。
		//       登录回包到达时拉起 MSDK 子进程取凭证，再由心跳搭车上报一次（服务端幂等）。
		//       放在 _heartbeat 之前创建：HeartbeatManager 构造依赖它。
		_msdkAuthReporter = new MsdkAuthReporter(_config, _gateway);
		_eventHub.OnLoginRsp += _ => _msdkAuthReporter.ArmAfterLogin();

		_heartbeat = new HeartbeatManager(_sender, _eventHub, _gateway, _msdkAuthReporter) { Name = "HeartbeatManager" };
		infraContainer.AddChild(_heartbeat);
```

> 复用既有的 `_eventHub.OnLoginRsp` 订阅模式（同文件第 106~111 行 `ConfigCrypto.UseServerKey` 已是同款写法）。该回调在**网络线程**触发，`ArmAfterLogin` 内部已持锁，安全。
>
> **禁止**：不要把 `MsdkAuthReporter` 做成 `ManagerBase` 走 `ManagerService` 注册——它是 infra 层组件（被 `HeartbeatManager` 直接依赖），注册时机也晚于首个 `LoginRsp` 的风险点。

---

### Step 6：UE 侧错误码同步

文件：`GoldenCity/Content/Script/Utils/SessionTerminationGuard.lua`

```8:10:GoldenCity/Content/Script/Utils/SessionTerminationGuard.lua
--- 顶号（会话被替换）错误码列表：命中即视为会话不可恢复的终止事件。
--- 与 Godot 侧 NetworkGateway.SessionReplacementErrorCodes 保持一致，增删需双端同步。
local TerminationErrorCodes = { 10000, 10001 }
```

改为：

```lua
--- 会话终止错误码列表：命中即视为会话不可恢复的终止事件。
---   10000 / 10001：顶号（会话被替换）
---   11304        ：MSDK 校验被拒（token 过期 / openid 与 roleid 不匹配 / 签名错误）
---   11305        ：MSDK 校验超时（登录后窗口内未经心跳上报，服务端在心跳处理内兜底判定）
--- 与 Godot 侧 NetworkGateway.SessionTerminalErrorCodes 保持一致，增删需双端同步。
--- 注：中继模式下这些错误包会被 Godot 拦截消费、不透传到 UE，本列表是代理模式/极端场景（pb 解析失败）的兜底。
local TerminationErrorCodes = { 10000, 10001, 11304, 11305 }
```

函数名 `IsTerminationError` 与函数体保持不变。

> **禁止**：不要改 `ConnectionService.lua` 的心跳分支。正式包心跳归 Godot，编辑器直连已由服务端完全跳过校验，UE 侧传 `nil`（→ 空串）即为正确行为。

---

### Step 7：错误码配表与文案

在错误码提示表（`ErrorCodeCfg` 来源 Excel）新增两行，并按配表本地化流程补 LOC key（走 `LocalizeCols`）：

| ID | ShowType | 文案方向（需策划终审） |
|---|---|---|
| 11304 | 与 10001 一致（`2`） | 账号校验失败，请重新启动游戏登录 |
| 11305 | 与 10001 一致（`2`） | 账号校验超时，请重新启动游戏登录 |

参考现有顶号两行的口径：

```13:23:DesignConfig/Table/result/ErrorCodeCfg.json
  {"ErrorCodeCfg": [
    {
      "ErrorMessage": "ErrorCodeCfg_ErrorMessage_d25e00b2",
      "ID": 10000,
      "ShowType": 1
    },
    {
      "ErrorMessage": "ErrorCodeCfg_ErrorMessage_a7100296",
      "ID": 10001,
      "ShowType": 2
    },
```

改完 Excel 后需执行导表（工具侧脚本由人工执行，AI 只负责提醒）。

---

### Step 8：清理与注释订正

**8.1** `GoddotApp/scripts/GameLevels/Login/LoginGameMode.cs`

看门狗常量注释已失效（MSDK 不再阻塞建连），改为：

```csharp
    private const double LoginWatchdogTimeout = 15.0; // 登录无响应判定超时（秒）
```

> 可选优化：MSDK 阻塞解除后此值可收紧到 8~10s 加快失败反馈。**本次改造先不动数值**，单独验证后再调。

`FailShippingLoginAndQuit` 中的 `msdkFail` 分支（第 321~343 行，走 5000251/5000252 文案）在新链路下永不触发（建连不再因 MSDK 失败）。**本次保留代码不删**，仅在分支上方加注释说明：

```csharp
		// 【已失效分支】MSDK 校验 v5 起迁移到登录后心跳补证，建连不再因 MSDK 失败，
		// LastLoginFail 已无 MsdkUnavailable 置位点。保留以防回滚，待链路稳定后随 LoginFailKind 一并清理。
```

**8.2** 全局搜索确认无残留引用：`MsdkWaitMs`、`RefreshMsdkAuthHeaderAsync`。若编译报错，按上面的替换方案修正，不要新建兼容壳。

---

## 3. 改动清单汇总

| # | 文件 | 性质 |
|---|---|---|
| 0 | `Script/pb/cs/cs.pb` | **核查/重导**（P0） |
| 0 | `DesignConfig/protocol/cs/goldencity.proto` | 仅改注释 |
| 1 | `GoddotApp/scripts/Core/NetworkGateway.cs` | 删阻塞、改同步头、扩错误码、暴露 `CurrentServerUsesMsdk` |
| 2 | `GoddotApp/scripts/GameRoot.cs` | 删启动期 `MsdkLoginClient.Start()` |
| 3 | `GoddotApp/scripts/Core/MsdkAuthReporter.cs` | **新增** |
| 4 | `GoddotApp/scripts/Protocol/ProtocolSender.cs` | `SendHeartbeatReq` 增两参 |
| 4 | `GoddotApp/scripts/Protocol/HeartbeatManager.cs` | 构造增参、`SendOnce` 搭载凭证 |
| 5 | `GoddotApp/scripts/Framework/GameInfrastructure.cs` | 创建 + 订阅 `OnLoginRsp` |
| 6 | `Script/Utils/SessionTerminationGuard.lua` | 错误码列表 |
| 7 | 错误码提示表 Excel + LOC | 新增 11304 / 11305 |
| 8 | `GameLevels/Login/LoginGameMode.cs` | 注释订正 |

---

## 4. 自检清单（执行完成后逐项确认）

**编译 / 静态**

- [ ] `GoddotApp` 编译通过，无 `MsdkWaitMs` / `RefreshMsdkAuthHeaderAsync` 残留引用
- [ ] 全局搜索 `x-msdk-openid`，仅在 `ApplyBaseHeaders` 的 `Remove` 调用与注释中出现
- [ ] 全局搜索确认无任何日志语句输出 `r.Token` / `_token` 原文
- [ ] Godot 与 Lua 两处终止错误码列表均为 `{10000, 10001, 11304, 11305}`

**运行（`IsUseMsdk=1` 的服，Shipping）**

- [ ] 启动日志中 `[Gateway] 建连头就绪` **先于** `[MsdkAuth] 凭证就绪` 出现
- [ ] `LoginRsp` 到达时间相比改造前**提前 4~6s**（对比改造前后日志时间戳）
- [ ] 日志出现 `[Heartbeat] 本次携带 MSDK 补证`，且**恰好 3 次**后不再出现
- [ ] 稳定在线超过 180s 不被踢

**异常路径**

- [ ] 手动把 `msdk/MsdkLoginHelper.exe` 改名 → 登录与进城不受影响；出现 `[MsdkAuth] 取 MSDK 凭证失败` ERROR；约 180s 后收到 11305 → 弹终止窗 → 退出；**全程无自动重连**
- [ ] 服务端构造 11304 → 同上终止表现
- [ ] 被踢后确认 `RemoteReconnectManager` 已停、心跳已停（日志 `[Heartbeat] 已停止`）

**兼容路径**

- [ ] `IsUseMsdk=0` 的服（如 `masterdev`）→ 日志 `[MsdkAuth] 跳过补证`，心跳不带字段，不被踢
- [ ] `config.json` 置 `msdk_login_enabled=false` → 同上跳过
- [ ] 断线重连（拔网线恢复）→ 重连重登全程不等 MSDK；重登后日志再次出现携带补证，服务端不报错
- [ ] UE 编辑器直连 → 心跳 `pb.encode` 不报错（验证 Step 0），不被踢

---

## 5. 与服务端的上线顺序（强约束）

```mermaid
flowchart LR
    A["① 服务端：gatews Upgrade 停止校验 MSDK 头<br/>心跳补证 + Kickoff 逻辑就绪"] --> B["② 客户端：本方案全量落地并出包"]
    B --> C["③ 联调验证 11304 / 11305 终止表现"]
    C --> D["④ 清理：LoginFailKind.MsdkUnavailable<br/>及 FailShippingLoginAndQuit 失效分支"]
```

- **①必须早于②**：客户端若先停发握手头而服务端仍在 Upgrade 强校验，会直接连不上；
- **②必须早于服务端开启 Kickoff**：老客户端心跳 MSDK 字段恒空，服务端一开踢人则 180s 后全员 `11305`。开发期无灰度，需与服务端同学约定**同一个联调窗口内一起切**。

---

需要我把 Step 0 的 `cs.pb` 核查方法再写细一点，或者整理一份给服务端同学的联调切换时间点确认单吗？
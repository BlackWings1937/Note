-
# DLC 服务器校验：实施方案 v2（交给实现方的执行文档）

这一版按你的决定改了：
- AppIDs 发配表全量。
- 白名单和配表同源，服务端已确认，不再作为风险项。
- 只有本人持有才算拥有，家庭共享不算。
- 没有宽限期，Steam 本地状态不参与归属判定。`ResultCode` 不为 0 一律算未解锁。
- 第 6~8 格等收益由服务器同步校验。

---

## 0. 硬性规则（实现时不得违反）

| # | 规则 |
|---|---|
| R1 | **DLC 归属只认服务器下发的校验结果。** 客户端从 Steam 本地查到的结果（`IsSubscribedToApp` / `IsDlcInstalled` / `DlcInstalled` / `LicensesUpdated`），只能用来决定"要不要再去问一次服务器"，不能写入归属状态，也不能影响 UI。 |
| R2 | 只要服务器没有给出"本人持有"的结论，就是**未拥有**。包括：还没收到回包、`ResultCode != 0`、`OwnsApp == false`、`UserCanceled == true`、`OwnerSteamID != 本人`、回包里缺少这一项、整批 `ErrorRsp`。 |
| R3 | 请求超时或网络未连接时**不改状态**，保留上一次服务器结论；本次会话从没收到过结论的，默认就是未拥有。理由：超时不是服务器的结论，客户端不能自己把状态改掉。 |
| R4 | 校验请求**只由 Godot 发起**。UE 不主动发，只消费 Godot 发起后透传过来的 `SteamAppRsp` / `ErrorRsp`。 |
| R5 | Godot 和 UE 必须使用**完全相同的判定函数**（见第 3 节），保证同一份回包在两端得到同一个结果。 |

---

## 1. 背景事实（实现前必读）

### 1.1 协议
文件是 `GoldenCity/Content/Script/pb/cs/steamapp.proto`，`DesignConfig/protocol/cs/steamapp.proto` 是同一份。
- `MsgType_SteamApp = 54`（`common.proto`），SubMsg 为 `SteamAppSubMsg_CheckAppOwnership = 1`。
- 请求：`SteamAppReq{ SubMsg, CheckAppOwnership: SteamCheckAppOwnershipReq{ repeated uint32 AppIDs } }`，每次 1~20 个，SteamID 由服务端从 roleID 取。
- 回包：`SteamAppRsp{ SubMsg, CheckAppOwnership: { repeated SteamAppOwnership Ownerships } }`。
- `SteamAppOwnership` 的字段：`AppID / ResultCode / OwnsApp / Permanent / Timestamp / TimedTrial / UserCanceled / SiteLicense / OwnerSteamID(uint64)`。
- 整批级错误走 `ErrorRsp{ MsgType = SteamApp }`。

### 1.2 网络链路
- `NetworkGateway.RouteRemoteMessage`：UE 附着时会把每一帧下行原样转给 UE，同时**总会**交给 Godot 业务层（`OnRemoteBinaryStandalone`）。所以 Godot 发的请求，回包两端都能收到，UE 不需要额外转发。
- 所有登录都由 Godot 发起，包括首次登录、断线重登，以及 UE 拉起后发 `RequestLogin` 控制帧时 Godot 代发的登录。每次 `LoginRsp` 都会在 Godot 侧触发 `GameEvent.NetLoginRsp`。
- 表密钥在 `GameInfrastructure` 里由 `_eventHub.OnLoginRsp` 第一个订阅者装好。业务层收到 `NetLoginRsp` 时，`DlcItemCfg` 已经可读。

### 1.3 现状
- **Godot**：协议层完全没接 54。`Common.cs` 里没有 `SteamApp`，也没有 `Steamapp.cs`。`DlcManager` / `DlcModel` 只按本地 Steam 判定，**整体要重写**。
- **UE**：`ProtoPacket.lua` 已注册 `PT.SteamApp → NET_ON_STEAM_APP_RSP`，也有 `SendSteamAppCheckAppOwnershipReq`。`DlcModel.lua` 现在按本地 Steam 判定，**要改成只认服务器**。
- **本人 SteamID**：
  - Godot：`LoginRsp.Base.RoleID`（ulong）。项目约定 SteamID64 = roleID。
  - UE：`_GDC.Models.PlayerModel:GetRoleID()`，是**字符串**（pb int64_as_string）。
- **UE 的枚举解码**：lua-protobuf 会把枚举解成字符串名，例如 `rsp.SubMsg == "SteamAppSubMsg_CheckAppOwnership"`、`ErrorRsp.MsgType == "MsgType_SteamApp"`。

---

## 2. 总体时序

```mermaid
sequenceDiagram
    participant ST as Steam SDK
    participant DM as Godot DlcManager
    participant GW as NetworkGateway
    participant SV as 服务器
    participant UE as UE DlcModel

    Note over DM: 触发A：NetLoginRsp（每次登录/重登/UE代登）延迟0.5s
    ST-->>DM: 触发B：LicensesUpdated / DlcInstalled（防抖1.5s）
    Note over DM: Steam回调只用来触发请求，不写状态
    DM->>GW: SteamAppReq(配表全量AppIDs, 每批≤20)
    GW->>SV: 透传
    alt 正常回包
        SV-->>GW: SteamAppRsp{Ownerships}
        GW-->>UE: 透传（UE附着时）
        GW-->>DM: Godot业务层
        DM->>DM: 逐项判定，写状态，变化则派发DlcOwnershipChanged
        UE->>UE: 同一判定函数，写状态，变化则派发OWNERSHIP_CHANGED
    else 整批错误
        SV-->>GW: ErrorRsp(MsgType=SteamApp)
        GW-->>UE: 透传
        GW-->>DM: Godot业务层
        DM->>DM: 配表全部DLC置为未拥有
        UE->>UE: 配表全部DLC置为未拥有
    else 10s超时
        DM->>DM: 不改状态，只打日志
    end
    opt 触发B后，服务器说未拥有但Steam本地显示已拥有（Web API滞后）
        DM->>GW: 按5s/15s/30s再请求，最多3次，只是重新询问
    end
```

---

## 3. 统一判定函数（两端逐字一致）

```
Owned(o, selfSteamId) =
       o.ResultCode == 0
   AND o.OwnsApp == true
   AND o.UserCanceled != true
   AND selfSteamId 非空/非0
   AND o.OwnerSteamID == selfSteamId        // 只有本人持有才算，家庭共享排除
```

- `Permanent`、`TimedTrial`、`SiteLicense` 不参与判定，只打日志。试用期结束后 Steam 会返回 `OwnsApp=false`，下次校验自然降级。如果策划要排除试用，只需在这个函数里加一行 `AND o.TimedTrial != true`，两端同时改。
- 每次判定都要打一行日志，写清不通过的原因：`ResultCode` / `NotOwns` / `Canceled` / `NotSelf` / `NoSelfId`。

---

## 4. Godot 侧实施

### G1. 生成协议代码
在 `DesignConfig/protocol` 目录执行：
```bat
protoc.exe -I. --csharp_out=..\..\GoddotApp\scripts\Protocol\Generated common/common.proto cs/steamapp.proto
```
- 预期 `Common.cs` 里出现 `[pbr::OriginalName("MsgType_SteamApp")] SteamApp = 54`。
- 预期新增 `Generated/Steamapp.cs`，包含 `SteamappReflection`、`SteamAppReq`、`SteamAppRsp`、`SteamAppSubMsg.CheckAppOwnership`、`SteamCheckAppOwnershipReq`、`SteamAppOwnership`。
- **只生成这两个文件**，不要跑 `gen_csharp.bat` 全量生成，以免带入其他还没对齐的 proto 改动。生成后用 git diff 确认 `Common.cs` 只多了 `SteamApp` 相关内容。

### G2. `scripts/Protocol/ProtocolRegistry.cs`
```csharp
// Definitions 数组，放在 (53, "Skin", ...) 之后
(54, "SteamApp",     "SteamAppReq",     "SteamAppRsp"),

// CollectDescriptors() 的 descriptors 数组，放在 SkinReflection 之后
Gc.Goldencity.Cs.SteamappReflection.Descriptor,
```

### G3. `scripts/Protocol/NetworkEventHub.cs`
```csharp
/// <summary>Steam 应用所有权校验回包（按 SubMsg 分流 CheckAppOwnership）。</summary>
public event Action<SteamAppRsp> OnSteamAppRsp;
// DispatchRsp 的 switch 内
case SteamAppRsp m: OnSteamAppRsp?.Invoke(m); break;
```

### G4. `scripts/Framework/Event/NetEventBridge.cs`
- `Wire()` 里加 `_hub.OnSteamAppRsp += _onSteamApp;`
- `Unwire()` 里加 `_hub.OnSteamAppRsp -= _onSteamApp;`
- 回调：
```csharp
private void _onSteamApp(Gc.Goldencity.Cs.SteamAppRsp m) => _events.InvokeEvent(GameEvent.NetSteamAppRsp, m);
```

### G5. `scripts/Framework/Event/GameEvent.cs`
```csharp
// 紧跟 NetSkinRsp 之后（在 AppStateChanged = 2000 之前的自增段）
/// <summary>Steam 应用所有权校验回包。参数：<c>SteamAppRsp rsp</c>。</summary>
NetSteamAppRsp,

// 修改已有项的注释（值保持 6780 不变）
/// <summary>某个 DLC 的服务器校验归属状态发生变化（获得或失去）。参数：<c>uint dlcAppId, bool owned</c>。
/// 仅由 DlcManager 依据服务器结果派发，Steam 本地回调不会触发本事件。</summary>
DlcOwnershipChanged = 6780,
```

### G6. `scripts/Protocol/ProtocolSender.cs`
在 SteamSlot 段之后新增：
```csharp
// ============================================================
// Steam 应用所有权（SteamApp，MsgType=54）
// ============================================================

/// <summary>批量校验 AppID 所有权（1 ≤ 数量 ≤ 20，由调用方分批）。对齐 UE ProtoPacket:SendSteamAppCheckAppOwnershipReq。</summary>
public void SendSteamAppCheckAppOwnershipReq(IReadOnlyList<uint> appIds)
{
    var body = new SteamCheckAppOwnershipReq();
    body.AppIDs.AddRange(appIds);
    Send((byte)MsgType.SteamApp, (byte)SteamAppSubMsg.CheckAppOwnership,
        new SteamAppReq { SubMsg = SteamAppSubMsg.CheckAppOwnership, CheckAppOwnership = body });
}
```

### G7. `scripts/Model/DlcModel.cs`（重写归属部分，配表部分保留）
```csharp
using System.Collections.Generic;
using Gc.Goldencity.Cs;
using Res;

/// <summary>
/// DLC 内容项目模型（纯数据）：DlcItemCfg 配表 + 各 DLC 的【服务器校验】归属状态。
/// 归属只来自服务器 SteamAppRsp/ErrorRsp（由 DlcManager 写入），Steam 本地查询结果不得写入本类。
/// 未收到服务器结论 = 未拥有。
/// </summary>
public sealed class DlcModel : ModelBase
{
    public const int ItemTypeTradeSlot = 4;

    // 服务器校验结论：appId → 是否本人持有。不在表里 = 没有结论 = 未拥有
    private readonly Dictionary<uint, bool> _serverOwned = new();
    private readonly Dictionary<int, DlcItemCfg> _items = new();
    private bool _loaded;

    public override void Init() => Clear();
    public override void Reset() => Clear();
    public override void Dispose() => Clear();

    public void Clear() { _serverOwned.Clear(); _items.Clear(); _loaded = false; }

    // —— 统一判定函数（与 UE DlcModel._Evaluate 逐字一致，改动需两端同步）——
    public static bool Evaluate(SteamAppOwnership o, ulong selfSteamId, out string reason)
    {
        if (o == null)                   { reason = "Null";       return false; }
        if (o.ResultCode != 0)           { reason = $"ResultCode={o.ResultCode}"; return false; }
        if (!o.OwnsApp)                  { reason = "NotOwns";    return false; }
        if (o.UserCanceled)              { reason = "Canceled";   return false; }
        if (selfSteamId == 0)            { reason = "NoSelfId";   return false; }
        if (o.OwnerSteamID != selfSteamId){ reason = $"NotSelf(owner={o.OwnerSteamID})"; return false; }
        reason = "OK";
        return true;
    }

    public bool IsDlcOwned(uint dlcAppId) => _serverOwned.TryGetValue(dlcAppId, out var v) && v;
    public bool HasServerResult(uint dlcAppId) => _serverOwned.ContainsKey(dlcAppId);

    /// <summary>写入服务器结论；返回有效归属是否发生变化。</summary>
    public bool SetServerOwned(uint dlcAppId, bool owned)
    {
        bool before = IsDlcOwned(dlcAppId);
        _serverOwned[dlcAppId] = owned;
        return before != owned;
    }

    /// <summary>切换账号时清空服务器结论（保留配表缓存）；返回此前为"已拥有"的 AppID，供派发降级事件。</summary>
    public List<uint> ClearOwnership()
    {
        var wasOwned = new List<uint>();
        foreach (var kv in _serverOwned) if (kv.Value) wasOwned.Add(kv.Key);
        _serverOwned.Clear();
        return wasOwned;
    }

    // IsUnlocked / GetItem / GetItemsByType / GetAllDlcAppIds / EnsureLoaded 保持原样
}
```
删除旧的 `_owned` 和 `SetOwned`。全工程只有旧 `DlcManager` 调用过 `SetOwned`，会随 G8 一起重写。

### G8. `scripts/GameLogic/DlcManager.cs`（整体重写）

**行为要求：**

| 项 | 要求 |
|---|---|
| 网络事件注册 | `NetLoginRsp` / `NetSteamAppRsp` / `NetErrorRsp` / `LoginAttemptStarted`。**和 Steam 是否初始化无关，一律注册**。旧代码在 Steam 未初始化时直接 return，这个必须改掉 |
| Steam 回调 | 只在 `SteamClient.IsValid` 时挂：`SteamApps.OnDlcInstalled`、`SteamUser.OnLicensesUpdated`（Facepunch 2.5.2 有这个事件；如果编译不过，以 dll 实际的事件名为准，并在日志里说明）。回调里**只打日志并安排一次校验** |
| 本人 ID | 在 `NetLoginRsp` 里取 `rsp.Base?.RoleID` 缓存为 `_selfSteamId`；`LoginAttemptStarted` 时清零 |
| 触发时机 | 登录：延迟 0.5s 后请求。Steam 信号：防抖 1.5s，多次信号合并成一次 |
| 请求内容 | `_model.GetAllDlcAppIds()` 配表全量，每批 ≤ 20。列表为空时打日志，1s 后再试一次，仍为空就放弃 |
| 远端未连接 | 不发、不改状态，打日志。下一次 `NetLoginRsp` 会自然补发 |
| 在途合并 | 有请求在等回包时再被触发，只置 `_dirty`；本轮结束（回包、错误或超时）后补发一次 |
| 回包处理 | 逐项走 `DlcModel.Evaluate`，结果写入 Model，变化就派发 `DlcOwnershipChanged(appId, owned)`。本轮请求过但回包里缺少的 AppID，置为未拥有 |
| 回包来源 | 不管是不是 Godot 自己发的请求（比如 UE 用 GM 发的），只要是服务器结论就照样处理。在途计数用 `Math.Max(0, n-1)` 做下限保护 |
| ErrorRsp | 只处理 `MsgType == MsgType.SteamApp`：**配表全部 DLC 置为未拥有**（和 UE 侧规则一致），结束本轮，不重试，不弹提示 |
| 超时 10s | 不改状态，打日志，结束本轮 |
| Steam 信号后的重试 | 只有本轮由 Steam 信号触发、且某个 AppID 服务器判定未拥有、同时 Steam 本地显示已拥有时，才在 5s / 15s / 30s 后再请求，最多 3 次。**这只是重新询问服务器，状态始终以每次回包为准** |
| 切换账号 | `LoginAttemptStarted` 时调用 `ClearOwnership()`，对原来已拥有的 AppID 派发 `DlcOwnershipChanged(id, false)`，并重置在途、重试、防抖状态 |
| Dispose | 注销事件，解绑 Steam 回调，递增令牌使所有定时器失效，`_model = null` |
| 线程 | Steam 回调由 `GameRoot._Process` 里的 `SteamClient.RunCallbacks()` 在主线程派发，可以直接操作 Model 和事件 |

**参考实现骨架：**
```csharp
using System;
using System.Collections.Generic;
using Godot;
using Steamworks;
using Common;
using Gc.Goldencity.Cs;

/// <summary>
/// DLC 归属管理（服务器权威）：
///   - 唯一归属来源：服务器 SteamAppRsp(CheckAppOwnership) / ErrorRsp(MsgType=SteamApp)。
///   - 触发校验：每次 NetLoginRsp；Steam LicensesUpdated / DlcInstalled（只触发请求，不写状态）。
///   - 回包会经网关透传给 UE，UE DlcModel 用同一判定函数独立消费。
/// </summary>
public sealed class DlcManager : ManagerBase
{
    private const int MaxAppIdsPerReq = 20;
    private const double LoginDelaySec = 0.5;
    private const double SteamSignalDebounceSec = 1.5;
    private const double EmptyCfgRetrySec = 1.0;
    private const double RspTimeoutSec = 10.0;
    private static readonly double[] SignalRetryDelaysSec = { 5, 15, 30 };

    private DlcModel _model;
    private bool _steamHooked;
    private ulong _selfSteamId;

    private int _scheduleToken;          // 防抖/延迟令牌
    private int _timeoutToken;           // 超时令牌
    private int _outstanding;            // 在途批次数
    private bool _dirty;                 // 在途期间又被触发
    private readonly HashSet<uint> _awaiting = new(); // 本轮已请求、尚未在回包中出现的 AppID
    private bool _signalRound;           // 本轮是否由 Steam 信号触发（允许重试）
    private bool _roundNeedsRetry;
    private int _signalRetryIdx;
    private bool _emptyCfgRetried;

    public DlcModel Model => _model;

    public override void Start()
    {
        _model = Root?.ModelService?.GetModel<DlcModel>();
        if (_model == null) return;

        Events?.RegisterEvent(GameEvent.NetLoginRsp, this, OnNetLoginRsp);
        Events?.RegisterEvent(GameEvent.NetSteamAppRsp, this, OnNetSteamAppRsp);
        Events?.RegisterEvent(GameEvent.NetErrorRsp, this, OnNetErrorRsp);
        Events?.RegisterEvent(GameEvent.LoginAttemptStarted, this, OnLoginAttemptStarted);

        if (SteamClient.IsValid)
        {
            SteamApps.OnDlcInstalled += OnSteamDlcInstalled;
            SteamUser.OnLicensesUpdated += OnSteamLicensesUpdated;
            _steamHooked = true;
        }
        else
        {
            GD.Print("[DlcManager] Steam 未初始化：不监听 Steam 回调；登录后仍照常向服务器校验");
        }
    }

    public override void Dispose()
    {
        Events?.UnRegisterEventsOfRef(this);
        if (_steamHooked)
        {
            SteamApps.OnDlcInstalled -= OnSteamDlcInstalled;
            SteamUser.OnLicensesUpdated -= OnSteamLicensesUpdated;
            _steamHooked = false;
        }
        _scheduleToken++; _timeoutToken++;
        _model = null;
    }

    /// <summary>手动触发一次服务器校验（测试按钮 / 外部调用）。</summary>
    public void RequestServerVerify(string reason) => Schedule(reason, 0.05, fromSignal: false);

    // —— 触发源 ——
    private void OnNetLoginRsp(object[] args)
    {
        if (args?.Length > 0 && args[0] is LoginRsp rsp) _selfSteamId = rsp.Base?.RoleID ?? 0;
        GD.Print($"[DlcManager] 登录回包，selfSteamId={_selfSteamId}，{LoginDelaySec}s 后校验");
        _signalRetryIdx = 0; _emptyCfgRetried = false;
        Schedule("login", LoginDelaySec, fromSignal: false);
    }

    private void OnSteamDlcInstalled(AppId appId)
    {
        GD.Print($"[DlcManager] Steam DlcInstalled AppId={(uint)appId}（仅触发服务器校验，不改归属）");
        _signalRetryIdx = 0;
        Schedule($"dlc_installed:{(uint)appId}", SteamSignalDebounceSec, fromSignal: true);
    }

    private void OnSteamLicensesUpdated()
    {
        GD.Print("[DlcManager] Steam LicensesUpdated（仅触发服务器校验，不改归属）");
        _signalRetryIdx = 0;
        Schedule("licenses_updated", SteamSignalDebounceSec, fromSignal: true);
    }

    private void OnLoginAttemptStarted(object[] args)
    {
        _selfSteamId = 0;
        _scheduleToken++; _timeoutToken++;
        _outstanding = 0; _dirty = false; _awaiting.Clear();
        _signalRound = false; _roundNeedsRetry = false; _signalRetryIdx = 0;
        if (_model == null) return;
        foreach (var id in _model.ClearOwnership())
            Events?.InvokeEvent(GameEvent.DlcOwnershipChanged, id, false);
        GD.Print("[DlcManager] 新登录开始：已清空服务器归属结论");
    }

    // —— 调度与发包 ——
    private void Schedule(string reason, double delaySec, bool fromSignal)
    {
        if (fromSignal) _signalRound = true;
        int token = ++_scheduleToken;
        var tree = Engine.GetMainLoop() as SceneTree;
        if (tree == null) { SendNow(reason); return; }
        tree.CreateTimer(delaySec).Timeout += () =>
        {
            if (token != _scheduleToken || _model == null) return;
            SendNow(reason);
        };
    }

    private void SendNow(string reason)
    {
        if (_outstanding > 0) { _dirty = true; GD.Print($"[DlcManager] 校验在途，合并触发 reason={reason}"); return; }
        if (Infra?.Gateway?.IsRemoteConnected != true) { GD.Print($"[DlcManager] 远端未连接，跳过 reason={reason}"); return; }

        var ids = _model.GetAllDlcAppIds();
        if (ids.Count == 0)
        {
            GD.PrintErr($"[DlcManager] DlcItemCfg 无 AppID（表未就绪？）reason={reason}");
            if (!_emptyCfgRetried) { _emptyCfgRetried = true; Schedule(reason + "#cfg_retry", EmptyCfgRetrySec, false); }
            return;
        }

        _awaiting.Clear(); _roundNeedsRetry = false;
        for (int i = 0; i < ids.Count; i += MaxAppIdsPerReq)
        {
            var batch = ids.GetRange(i, Math.Min(MaxAppIdsPerReq, ids.Count - i));
            foreach (var id in batch) _awaiting.Add(id);
            Infra.Sender.SendSteamAppCheckAppOwnershipReq(batch);
            _outstanding++;
            GD.Print($"[DlcManager] → CheckAppOwnership reason={reason} AppIDs=[{string.Join(",", batch)}]");
        }
        StartTimeout();
    }

    private void StartTimeout()
    {
        int token = ++_timeoutToken;
        var tree = Engine.GetMainLoop() as SceneTree;
        if (tree == null) return;
        tree.CreateTimer(RspTimeoutSec).Timeout += () =>
        {
            if (token != _timeoutToken || _model == null || _outstanding == 0) return;
            GD.PrintErr($"[DlcManager] 校验超时 {RspTimeoutSec}s：不改归属，保留上次服务器结论");
            _outstanding = 0; _awaiting.Clear();
            FinishRound(allowRetry: false);
        };
    }

    // —— 回包 ——
    private void OnNetSteamAppRsp(object[] args)
    {
        if (_model == null || args == null || args.Length == 0 || args[0] is not SteamAppRsp rsp) return;
        if (rsp.SubMsg != SteamAppSubMsg.CheckAppOwnership || rsp.CheckAppOwnership == null) return;

        foreach (var o in rsp.CheckAppOwnership.Ownerships)
        {
            bool owned = DlcModel.Evaluate(o, _selfSteamId, out var why);
            GD.Print($"[DlcManager] ← AppId={o.AppID} Owned={owned}({why}) Code={o.ResultCode} Owns={o.OwnsApp} " +
                     $"Canceled={o.UserCanceled} Permanent={o.Permanent} Trial={o.TimedTrial} Owner={o.OwnerSteamID} Self={_selfSteamId}");
            Apply(o.AppID, owned);
            _awaiting.Remove(o.AppID);
            if (!owned && _signalRound && SteamLocalHint(o.AppID)) _roundNeedsRetry = true;
        }

        _outstanding = Math.Max(0, _outstanding - 1);
        if (_outstanding == 0)
        {
            foreach (var id in _awaiting) { GD.PrintErr($"[DlcManager] 回包缺少 AppId={id}，按未拥有"); Apply(id, false); }
            _awaiting.Clear();
            FinishRound(allowRetry: true);
        }
    }

    private void OnNetErrorRsp(object[] args)
    {
        var rsp = (args != null && args.Length > 0) ? args[0] as ErrorRsp : null;
        if (rsp == null || rsp.MsgType != MsgType.SteamApp || _model == null) return;
        GD.PrintErr($"[DlcManager] 整批校验失败 ErrCode={rsp.ErrCode} Msg={rsp.ErrMsg}：配表全部 DLC 置为未拥有");
        foreach (var id in _model.GetAllDlcAppIds()) Apply(id, false);
        _outstanding = 0; _awaiting.Clear();
        FinishRound(allowRetry: false);
    }

    private void FinishRound(bool allowRetry)
    {
        _timeoutToken++;
        if (_dirty) { _dirty = false; Schedule("dirty", 0.05, false); return; }
        if (allowRetry && _roundNeedsRetry && _signalRetryIdx < SignalRetryDelaysSec.Length)
        {
            double d = SignalRetryDelaysSec[_signalRetryIdx++];
            GD.Print($"[DlcManager] Steam 本地已显示持有但服务器未确认，{d}s 后重新询问（第 {_signalRetryIdx} 次）");
            Schedule($"signal_retry#{_signalRetryIdx}", d, fromSignal: true);
            return;
        }
        _signalRound = false;
    }

    private void Apply(uint appId, bool owned)
    {
        if (_model.SetServerOwned(appId, owned))
            Events?.InvokeEvent(GameEvent.DlcOwnershipChanged, appId, owned);
    }

    /// <summary>仅用于"是否值得再问一次服务器"的判断，绝不写入归属。</summary>
    private static bool SteamLocalHint(uint appId)
    {
        if (!SteamClient.IsValid) return false;
        try { return SteamApps.IsSubscribedToApp(appId) || SteamApps.IsDlcInstalled(appId); }
        catch { return false; }
    }
}
```

### G9. 消费方检查
- `UI/Trade/TradeMainPanel.cs`：`CalcSlotCount` 走的是 `DlcModel.IsUnlocked`，`OnDlcOwnershipChanged` 是全量刷新、不读参数，**不用改**。只需确认降级时 8 格能切回 5 格，`ApplySlotLayout` 本身支持双向切换。
- 全局搜一遍 `DlcModel` / `DlcOwnershipChanged`，确认没有别的地方读 Steam 本地状态来判定 DLC。

### G10. 测试入口（可选）
在 `UI/Test/TestWindowLauncher.cs` 加一个「DLC校验」按钮，调用 `GetManager<DlcManager>()?.RequestServerVerify("manual")`。这个按钮受 `MainCityGameMode.EnableTestLauncher` 控制，按 F2 唤出。

---

## 5. UE 侧实施（只消费回包，不发请求）

### U1. `Core/Event/EventEnum.lua`
放在 `NET_ON_ERROR_GIFT_PACK` 附近：
```lua
NET_ON_ERROR_STEAM_APP = "NET_ON_ERROR_STEAM_APP", -- Steam 应用所有权校验整批失败，参数：errInfo(table)
```
`DLC_OWNERSHIP_CHANGED`（C++ DlcWatcher 派发）保留，但语义改为"只是 Steam 本地信号"，见 U3。

### U2. `Managers/ErrorManager.lua`
在 `MsgTypeToErrorEvent` 里加：
```lua
["MsgType_SteamApp"] = _GDC.EventEnum.NET_ON_ERROR_STEAM_APP,
```

### U3. `Model/DlcModel.lua`（重写归属部分）
```lua
---@class DlcModel : BaseModel
--- DLC 内容项目模型：DlcItemCfg 配表 + 各 DLC 的【服务器校验】归属
--- 归属唯一来源：Godot 发起的 SteamAppReq 的回包（经网关透传）NET_ON_STEAM_APP_RSP / NET_ON_ERROR_STEAM_APP
--- Steam 本地查询 / C++ DlcWatcher 回调只打日志，不写归属；UE 不主动发校验请求
--- 判定函数 _Evaluate 必须与 Godot DlcModel.Evaluate 逐字一致
local DlcModel = _GDC.Class("DlcModel", _GDC.BaseModel)
local TAG = "DlcModel"
local SUBMSG_CHECK = "SteamAppSubMsg_CheckAppOwnership"

DlcModel.ItemType = { Item = 1, Hero = 2, Resource = 3, TradeSlot = 4 }
DlcModel.Events = {
    OWNERSHIP_CHANGED = "DlcModel_OwnershipChanged",  -- 参数：dlcAppId(number), owned(boolean)
}

local function _GetCfg() return _GDC.Config and _GDC.Config.DlcItemCfg end

function DlcModel:OnInit()
    self.__scope = _GDC.EnumScope.OnlyClient
    self._ServerOwned = {}   -- appId(number) → boolean；nil 表示没有服务器结论，按未拥有处理
    self._Watcher = nil
    self:_EnsureWatcher()     -- 仅用于日志
end

function DlcModel:BindAllNotify()
    _GDC.EventManager:RegisterEvent(_GDC.EventEnum.DLC_OWNERSHIP_CHANGED, self, self._OnSteamDlcSignal)
    _GDC.EventManager:RegisterEvent(_GDC.EventEnum.NET_ON_STEAM_APP_RSP, self, self._OnSteamAppRsp)
    _GDC.EventManager:RegisterEvent(_GDC.EventEnum.NET_ON_ERROR_STEAM_APP, self, self._OnSteamAppError)
    -- 校验由 Godot 在后台发起，失败时 UE 不弹通用错误提示
    if _GDC.ErrorManager and _GDC.ErrorManager.SetTipSuppress then
        _GDC.ErrorManager:SetTipSuppress("MsgType_SteamApp", nil, true)
    end
end

function DlcModel:UnBindAllNotify()
    _GDC.EventManager:UnRegisterEvent(_GDC.EventEnum.DLC_OWNERSHIP_CHANGED, self)
    _GDC.EventManager:UnRegisterEvent(_GDC.EventEnum.NET_ON_STEAM_APP_RSP, self)
    _GDC.EventManager:UnRegisterEvent(_GDC.EventEnum.NET_ON_ERROR_STEAM_APP, self)
end

function DlcModel:OnClear() self._ServerOwned = {} end
function DlcModel:OnReset() self:OnClear() end

-- —— 查询（只认服务器结论）——
function DlcModel:IsDlcOwned(dlcAppId)
    local appId = tonumber(dlcAppId) or 0
    return appId > 0 and self._ServerOwned[appId] == true
end
-- IsUnlocked / GetItem / GetUnlockedContentSum 保持原样（它们内部调用 IsDlcOwned）

--- 兼容旧调用（SteamSlotModel._OnLoginRsp 会调用）：不再修改归属，只确保日志监听存在
function DlcModel:RefreshOwnership()
    self:_EnsureWatcher()
end

-- —— 统一判定函数（与 Godot DlcModel.Evaluate 逐字一致）——
function DlcModel:_Evaluate(o)
    if not o then return false, "Null" end
    local code = tonumber(o.ResultCode) or 0
    if code ~= 0 then return false, "ResultCode=" .. code end
    if o.OwnsApp ~= true then return false, "NotOwns" end
    if o.UserCanceled == true then return false, "Canceled" end
    local pm = _GDC.Models and _GDC.Models.PlayerModel
    local selfId = pm and pm:GetRoleID()
    if selfId == nil or tostring(selfId) == "" or tostring(selfId) == "0" then return false, "NoSelfId" end
    if tostring(o.OwnerSteamID) ~= tostring(selfId) then
        return false, "NotSelf(owner=" .. tostring(o.OwnerSteamID) .. ")"
    end
    return true, "OK"
end

function DlcModel:_SetOwned(appId, owned)
    local before = self:IsDlcOwned(appId)
    self._ServerOwned[appId] = owned and true or false
    if before ~= (owned and true or false) then
        self:DispatchEvent(self.Events.OWNERSHIP_CHANGED, appId, owned and true or false)
    end
end

-- —— 服务器回包 ——
function DlcModel:_OnSteamAppRsp(rsp)
    if not rsp then return end
    if rsp.SubMsg ~= SUBMSG_CHECK and tonumber(rsp.SubMsg) ~= 1 then return end
    local list = rsp.CheckAppOwnership and rsp.CheckAppOwnership.Ownerships
    for _, o in ipairs(list or {}) do
        local appId = tonumber(o.AppID) or 0
        if appId > 0 then
            local owned, why = self:_Evaluate(o)
            _GDC.Logger.Log(TAG, string.format("服务器校验 DLC %d → %s(%s) Code=%s Owns=%s Canceled=%s Owner=%s",
                appId, tostring(owned), why, tostring(o.ResultCode), tostring(o.OwnsApp),
                tostring(o.UserCanceled), tostring(o.OwnerSteamID)))
            self:_SetOwned(appId, owned)
        end
    end
end

--- 整批错误：配表全部 DLC 置为未拥有（与 Godot 规则一致）
function DlcModel:_OnSteamAppError(errInfo)
    _GDC.Logger.LogWarning(TAG, "DLC 整批校验失败，全部置为未拥有 ErrCode:", errInfo and errInfo.ErrCode)
    local cfg = _GetCfg()
    local allData = cfg and cfg:GetAllData()
    if not allData then return end
    for _, row in pairs(allData) do
        local appId = tonumber(row.DlcAppId) or 0
        if appId > 0 then self:_SetOwned(appId, false) end
    end
end

-- —— Steam 本地信号：只打日志 ——
function DlcModel:_OnSteamDlcSignal(dlcAppId)
    _GDC.Logger.Log(TAG, "Steam 本地 DlcInstalled:", dlcAppId, "（不改归属，等待 Godot 服务器校验结果）")
end

-- _EnsureWatcher 保留原实现（只为日志）；删除 _RefreshAll / _QuerySteam / _OnDlcInstalled 的归属写入逻辑
return DlcModel
```
注意：
- UE 没有"在途 / 超时 / 缺项"的概念，**只对回包和错误包做反应**。因为 Godot 每次都发配表全量，正常情况下两端结果一致。
- `IsDlcOwned` 不再按需补查 Steam。原来那段"未查过就调 `_QuerySteam`"的逻辑要删掉。

### U4. `Model/SteamSlotModel.lua`
- `_OnLoginRsp` 里调用 `dlcModel:RefreshOwnership()` 的地方保留即可，它已经不再改归属。
- 新增监听：DLC 归属变化后重新计算槽位数，保证交易行界面没打开时 `SLOT_COUNT` 也是对的。
```lua
-- BindAllNotify 内（用字面量，避免 DlcModel 加载顺序问题）
_GDC.EventManager:RegisterEvent("DlcModel_OwnershipChanged", self, self._OnDlcOwnershipChanged)
-- UnBindAllNotify 内
_GDC.EventManager:UnRegisterEvent("DlcModel_OwnershipChanged", self)

function SteamSlotModel:_OnDlcOwnershipChanged(appId, owned)
    local n = self:RefreshSlotCount()
    _GDC.Logger.Log(TAG, "DLC 归属变化 appId:", appId, "owned:", tostring(owned), "→ SLOT_COUNT:", n)
end
```
- `UI_TradeHouse_Main` 和 `UI_MaterialShop_MainView` 已经监听了 `OWNERSHIP_CHANGED` 并做全量刷新，**不用改**。需要确认 `_ApplySlotLayout` 支持从 8 格切回 5 格。

### U5. 其他
- `ProtoPacket:OnSteamAppRsp` 保持只打日志，业务处理在 DlcModel。
- `ProtoPacket:SendSteamAppCheckAppOwnershipReq` 不在业务代码里调用，只留给 GM 调试。
- 可选：`GM/UIGMCmd.lua` 的 `steam_dlc_check` 输出里追加一行"服务器结论 = `DlcModel:IsDlcOwned(id)`"，联调时方便对照本地和服务器的差异。

---

## 6. 禁止事项

1. 不能在任何地方用 `IsSubscribedToApp` / `IsDlcInstalled` / `BIsDlcInstalled` / `DlcInstalled` 回调的结果写入归属，或者让 UI 显示为已解锁。
2. 不能加任何宽限期或乐观解锁。
3. 不能在超时后自己把状态改为拥有或未拥有。
4. 不能在 `ResultCode != 0` 时保留之前的"已拥有"。
5. UE 业务代码不能主动发 `SteamAppReq`。
6. 不能全量重新生成 Godot 的 Protobuf 代码（见 G1）。
7. 不能修改 `DlcOwnershipChanged = 6780` 这个枚举值。

---

## 7. 边界场景

| 场景 | Godot | UE |
|---|---|---|
| 登录后还没收到回包 | 全部未拥有（5 格） | 同左 |
| 回包某项 `ResultCode != 0` | 该项未拥有 | 同左 |
| 回包缺少某个请求过的 AppID | 该项未拥有 | 不处理，维持原状（正常情况下不会出现） |
| `ErrorRsp(MsgType=SteamApp)` | 配表全部未拥有，不重试 | 配表全部未拥有，不弹提示 |
| 请求超时 | 不改状态 | 收不到任何包，不改状态 |
| 远端未连接 | 不发请求；重连重登后的 `NetLoginRsp` 会自动补发 | 不改状态 |
| 家庭共享（`OwnerSteamID` 不是本人） | 未拥有 | 同左 |
| 退款（`UserCanceled` 或 `OwnsApp=false`） | 降级，派发 `(id, false)` | 同左 |
| 运行中购买，Steam Web API 滞后 | 先按服务器结论显示未拥有，5/15/30s 后再问，服务器确认后才变为拥有 | 跟着每次透传过来的回包变化 |
| Debug 环境 Steam 未初始化 | 不挂 Steam 回调，登录后照常校验（服务端用 roleID 查） | 同左 |
| 切换账号 | `LoginAttemptStarted` 时清空并派发降级 | UE 进程绑定单一账号，`OnClear` 清空 |
| UE 冷启动或从热驻留恢复 | UE 代登产生 `LoginRsp`，Godot 再校验一次 | 先收到 `LoginRsp`（全部未拥有），随后收到回包后更新 |
| 配表 DLC 超过 20 个 | 分批请求，用在途计数汇总 | 逐包处理 |

---

## 8. 验收用例

| # | 操作 | 期望（日志可用 `[DlcManager]` / `DlcModel` 搜索） |
|---|---|---|
| 1 | 拥有 DLC 的账号冷启动 | Godot 日志依次出现 `登录回包 selfSteamId=...` → `→ CheckAppOwnership reason=login AppIDs=[...]` → `← AppId=... Owned=True(OK)`；交易行 8 格 |
| 2 | 没有 DLC 的账号 | 出现 `Owned=False(NotOwns)`；5 格；不重试 |
| 3 | 家庭共享借来的 DLC | 出现 `Owned=False(NotSelf(owner=...))`；5 格 |
| 4 | 服务端模拟某项 `ResultCode=1` | 该项未拥有；如果之前是拥有，会派发降级事件 |
| 5 | 服务端模拟 `ErrorRsp(MsgType=54)` | 两端全部未拥有；UE 不弹提示；Godot 不重试 |
| 6 | 运行中购买 DLC | 出现 `LicensesUpdated（仅触发…）`，防抖后发请求；如果服务器滞后，日志显示重试 1~3 次，**在服务器返回 `Owned=True` 之前 UI 一直是未解锁** |
| 7 | UE 在前台时购买 | UE 日志出现"Steam 本地 DlcInstalled…不改归属"，随后出现"服务器校验 DLC … → true"，交易行切到 8 格 |
| 8 | 伴生模式下购买，再回到世界 | UE 启动后先是 5 格，收到 Godot 代登后的校验回包再切到 8 格 |
| 9 | 退款 | 下一次校验（登录或 Steam 信号触发）后两端降级到 5 格 |
| 10 | 断网 10s 以上再恢复 | 超时日志显示"不改归属"；重连重登后自动再校验 |
| 11 | Debug 环境不启动 Steam 客户端登录 | 出现"Steam 未初始化…照常向服务器校验"，结论按服务器返回 |
| 12 | 短时间内连续触发 3 次 Steam 信号 | 只发出 1 次请求（防抖）；在途期间的触发只会补发 1 次 |

---

## 9. 实施顺序

1. G1 生成协议代码 → G2~G6 协议注册和发包接口 → 编译通过。
2. G7 DlcModel → G8 DlcManager → G9 检查消费方 → G10 测试按钮（可选）。
3. U1 EventEnum → U2 ErrorManager → U3 DlcModel → U4 SteamSlotModel → U5（可选）。
4. 按第 8 节逐条联调，重点看 1、5、6、7。
5. 建议在 `GoddotApp/doc/DLC服务器校验.md` 记录第 0、3、7 节，方便后续维护。
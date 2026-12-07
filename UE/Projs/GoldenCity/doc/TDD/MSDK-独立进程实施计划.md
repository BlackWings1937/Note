# MSDK 独立进程登录 — 实施方案

> 适用：GoddotApp（Godot 4.7 / C# / .NET 8 / NativeAOT / Facepunch.Steamworks 2.5.2）
> MSDK：V5 PC 5.47.101，Steam 渠道，appid 4220280，MSDK_GAME_ID=29018（hktest）
> 状态：方案已定稿，待实施。执行者请严格按"阶段"顺序推进，每阶段有验收标准。

---

## 0. 背景与结论（执行者必读）

### 0.1 为什么要拆进程
MSDK 和 Facepunch 都使用 `steam_api64.dll`。在**同一进程**里，Steam 的回调管道归先 Init 的一方：

| 同进程顺序 | Facepunch 异步（CallResult/Callback） | MSDK 登录 |
|---|---|---|
| MSDK 先 | **全部挂起**（EAT / CreateLobby / Lobby.Join / WaitForDefinitions） | Success |
| Facepunch 先 | 正常 | **失败 retCode=6**（GetAuthTicketForWebApi timeout） |

所以同进程内两者无法同时可用。详见 `doc/MSDK接入_Facepunch功能受损清单.md`。

### 0.2 双进程实测结论（2026-11-02，`_msdk_smoke`）
两个进程各自 Init，**互不干扰**，两种启动时序下都全部通过：

```
[MSDK] state=1 (3435ms) 0|Steam|15863649899097851426|<token>|Success
[probe] 06 SteamInventory.WaitForDefinitions(6s)            => completed=True Definitions=5371
[probe] 07 SteamInventory.GetAllItemsAsync                  => hasValue=True
[probe] 08 SteamUser.RequestEncryptedAppTicketAsync         => 143 bytes
[event] OnLobbyCreated result=OK lobby=109775243209040448
[probe] 09 SteamMatchmaking.CreateLobbyAsync(4)             => OK RoomId=109775243209040448
[probe] 10 Lobby.Join(伪造RoomId)                           => result=DoesntExist
```

另外证实：MSDK 进程**不需要泵消息**（主线程只 Sleep，回调由 MSDK 自己的线程投递），登录耗时约 3.5s。

### 0.3 目标架构

```mermaid
sequenceDiagram
    participant GR as GameRoot（主进程）
    participant FP as Facepunch（主进程）
    participant MC as MsdkLoginClient（主进程）
    participant H as MsdkLoginHelper.exe（子进程）
    participant GW as NetworkGateway

    GR->>FP: SteamClient.Init(appid)（恢复正常，第一个 Init）
    GR->>MC: Start()（Steam 有效后才启动）
    MC->>H: Process.Start（cwd=msdk/，加入 Job）
    H->>H: SetLoginObserver → Login("Steam")
    H-->>MC: stdout: MSDK_RESULT {"ret":0,"openid":..,"token":..}
    H->>H: UnInstall → 退出
    GW->>MC: GetValidAsync(10s)
    MC-->>GW: openid / token（缓存）
    GW->>GW: 写入 x-msdk-openid / x-msdk-token 握手头
```

**主进程完全不加载任何 MSDK DLL**，只通过子进程的 stdout 拿结果。

---

## 1. 改动总览

| 类型 | 路径 | 说明 |
|---|---|---|
| 新增 | `GoddotApp/native/MsdkLoginHelper/MsdkLoginHelper.cpp` | 子进程源码 |
| 新增 | `GoddotApp/native/MsdkLoginHelper/build.bat` | 编译脚本 |
| 新增 | `GoddotApp/native/.gdignore` | 空文件，防止 Godot 扫描源码目录 |
| 新增（产物） | `GoddotApp/msdk/MsdkLoginHelper.exe` | 编译产物，入库 |
| 新增 | `GoddotApp/msdk/steam_api64.dll` | 子进程专用（见 §3.3） |
| 新增 | `GoddotApp/scripts/Core/MsdkLoginClient.cs` | 主进程侧子进程管理 + 结果缓存 |
| 修改 | `GoddotApp/scripts/GameRoot.cs` | 删 MsdkBridge 调用，接 MsdkLoginClient |
| 修改 | `GoddotApp/scripts/Core/NetworkGateway.cs` | `RefreshMsdkAuthHeaderAsync` 改用新客户端 |
| 修改 | `BuildTools/build_godot.py` | MSDK 文件改拷到 `build_output/msdk/` |
| 删除 | `GoddotApp/scripts/Core/MsdkBridge.cs` | 同进程桥接废弃 |
| 删除 | `GoddotApp/msdk/msdk_bridge.dll` | 同上 |
| 修改 | `GoddotApp/doc/MSDK接入_Facepunch功能受损清单.md` | 追加"已通过双进程解决"章节 |

**禁止事项**
- 禁止主进程 `DllImport` 任何 MSDK DLL（包括 `msdk_bridge`）。
- 禁止把 `steam_appid.txt` 或 MSDK DLL 放进发布包**根目录**。
- 禁止日志输出完整 token，只打 `tokenLen`。
- 禁止用 `JsonSerializer.Deserialize<T>` 反射反序列化（NativeAOT 会裁剪），用 `JsonDocument`。
- 不要改 `AppLifecycleManager.cs`（UE 生命周期，Job 封装不要从那里抽取）。

---

## 2. 阶段 0：前置补充验证（必须先做）

### 2.1 目的
上次验证没有覆盖这个时段：**子进程登录完成、`UnInstall` 并退出之后，主进程的 Facepunch 回调是否仍然正常**。生产环境中子进程大约 4 秒就会退出，大厅、组队这些操作都发生在它退出之后。

### 2.2 做法
在 `_msdk_smoke/Smoke/Program.cs` 新增 `fp-long` 模式：
- `SteamClient.Init(4220280,false)`。
- 循环 60 秒，每 5 秒做一轮：`CreateLobbyAsync(4)`（成功后 `Leave()`）+ `RequestEncryptedAppTicketAsync()`，期间持续 `RunCallbacks`。
- 每轮打印 `[round N t=XXs] lobby=OK/TIMEOUT eat=N bytes/TIMEOUT`。

同时修改 `msdk` 模式：登录完成后调用 `MB_Uninstall()` 再退出（要导入 `MB_Uninstall`），与正式子进程行为一致。

执行：先启动 `Smoke.exe fp-long`，1 秒后启动 `Smoke.exe msdk`，两边都重定向到日志文件。

### 2.3 验收
- msdk 日志：`state=1 ... Success`，进程在 10 秒内退出。
- fp-long 日志：**全部 12 轮**的 lobby 和 eat 均成功，尤其是 msdk 进程退出之后的各轮。
- **不通过就停止实施**，带日志回报。

---

## 3. 阶段 1：子进程 MsdkLoginHelper.exe

### 3.1 协议（主进程与子进程之间的契约）

**启动参数**：`MsdkLoginHelper.exe --timeout-ms 50000`（不传时默认 50000）

**工作目录**：必须是 `msdk/`。`steam_appid.txt`、`MSDKConfig.ini`、`MSDKRetMsg.json`、`cacert.pem` 都按当前目录查找。

**stdout**：成功或失败都**只输出一行**带固定前缀的结果：
```
MSDK_RESULT {"ret":0,"openid":"15863649899097851426","token":"b1d3...","channel":"Steam","msg":"Success","thirdCode":0,"thirdMsg":"success","elapsedMs":3435}
```
- 必须带前缀 `MSDK_RESULT `：`MSDK_DEBUG=1` 时，MSDK 内部日志也可能写到 stdout，主进程只认带前缀的行。
- 输出后立即 `fflush(stdout)`。

**stderr**：所有诊断日志，前缀 `[MsdkLoginHelper]`。主进程会转发到 Godot 日志。

**退出码**

| 码 | 含义 |
|---|---|
| 0 | 登录成功（ret==0 且 token 非空） |
| 1 | MSDK 回调了失败（ret!=0） |
| 2 | 等待超时，没收到回调 |
| 3 | 异常或参数错误 |

超时（退出码 2）时也必须输出 `MSDK_RESULT`，内容为 `ret:-1, msg:"helper timeout"`。

### 3.2 源码骨架 `native/MsdkLoginHelper/MsdkLoginHelper.cpp`

以 `_msdk_smoke/bridge/msdk_bridge.cpp` 为基础改写，**头文件引入顺序不能改**（注释里写了原因）：

```cpp
// MSDK Steam 登录子进程：只负责一次登录，结果写 stdout 后退出。
// 标准库必须先于 MSDK 头引入：MSDKDefine.h / MSDKMacros.h 在 namespace GCloud 内部
// include <vector>/<algorithm>/<map>，若尚未被引入会把 STL 声明塞进 GCloud。
#include <string>
#include <vector>
#include <algorithm>
#include <map>
#include <functional>
#include <memory>
#include <mutex>
#include <condition_variable>
#include <chrono>
#include <cstdio>
#include <cstdarg>
#include <cstring>
#include <cstdlib>

#include "MSDKLogin.h"

using namespace GCloud::MSDK;

static std::mutex g_mtx;
static std::condition_variable g_cv;
static bool g_done = false;
static long g_ret = -1, g_thirdCode = 0;
static std::string g_openId, g_token, g_channel, g_msg, g_thirdMsg;

static void Log(const char *fmt, ...)
{
    char buf[2048];
    va_list ap; va_start(ap, fmt); vsnprintf(buf, sizeof(buf), fmt, ap); va_end(ap);
    fprintf(stderr, "[MsdkLoginHelper] %s\n", buf);
    fflush(stderr);
}

static std::string JsonEscape(const std::string &s)
{
    std::string o; o.reserve(s.size() + 8);
    for (unsigned char c : s)
    {
        switch (c)
        {
        case '"':  o += "\\\""; break;
        case '\\': o += "\\\\"; break;
        case '\n': o += "\\n";  break;
        case '\r': o += "\\r";  break;
        case '\t': o += "\\t";  break;
        default:
            if (c < 0x20) { char u[8]; snprintf(u, sizeof(u), "\\u%04x", c); o += u; }
            else o += (char)c;   // UTF-8 原样透传
        }
    }
    return o;
}

class HelperLoginObserver : public MSDKLoginObserver
{
public:
    void OnLoginRetNotify(const MSDKLoginRet &r) override
    {
        std::lock_guard<std::mutex> lk(g_mtx);
        g_ret = r.retCode; g_openId = r.openID; g_token = r.token; g_channel = r.channel;
        g_msg = r.retMsg; g_thirdCode = r.thirdCode; g_thirdMsg = r.thirdMsg;
        g_done = true;
        Log("OnLoginRetNotify retCode=%d channel=%s openId=%s tokenLen=%d msg=%s thirdCode=%d",
            r.retCode, r.channel.c_str(), r.openID.c_str(), (int)r.token.size(), r.retMsg.c_str(), r.thirdCode);
        g_cv.notify_all();
    }

    void OnBaseRetNotify(const MSDKBaseRet &b) override
    {
        Log("OnBaseRetNotify retCode=%d msg=%s", b.retCode, b.retMsg.c_str());
        if (b.retCode == 0) return;      // 非失败的基础通知忽略
        std::lock_guard<std::mutex> lk(g_mtx);
        if (g_done) return;
        g_ret = b.retCode; g_msg = b.retMsg; g_done = true;
        g_cv.notify_all();
    }

    void OnQrCodeNotify(const MSDKQrCodeRet &) override {}
};

static HelperLoginObserver g_observer;

int main(int argc, char **argv)
{
    int timeoutMs = 50000;
    for (int i = 1; i + 1 < argc; ++i)
        if (strcmp(argv[i], "--timeout-ms") == 0) timeoutMs = atoi(argv[i + 1]);
    if (timeoutMs <= 0) timeoutMs = 50000;

    auto t0 = std::chrono::steady_clock::now();
    Log("start timeoutMs=%d", timeoutMs);

    MSDKLogin::SetLoginObserver(&g_observer);
    MSDKLogin::Login(std::string("Steam"), std::string(""), std::string(""), std::string(""));

    bool got;
    {
        std::unique_lock<std::mutex> lk(g_mtx);
        got = g_cv.wait_for(lk, std::chrono::milliseconds(timeoutMs), [] { return g_done; });
    }
    long long elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now() - t0).count();

    int exitCode;
    std::string line;
    {
        std::lock_guard<std::mutex> lk(g_mtx);
        if (!got) { g_ret = -1; g_msg = "helper timeout"; exitCode = 2; }
        else exitCode = (g_ret == 0 && !g_token.empty()) ? 0 : 1;

        line = "{\"ret\":" + std::to_string(g_ret)
             + ",\"openid\":\"" + JsonEscape(g_openId) + "\""
             + ",\"token\":\"" + JsonEscape(g_token) + "\""
             + ",\"channel\":\"" + JsonEscape(g_channel) + "\""
             + ",\"msg\":\"" + JsonEscape(g_msg) + "\""
             + ",\"thirdCode\":" + std::to_string(g_thirdCode)
             + ",\"thirdMsg\":\"" + JsonEscape(g_thirdMsg) + "\""
             + ",\"elapsedMs\":" + std::to_string(elapsed) + "}";
    }

    // 先交结果，再卸载：UnInstall 若阻塞，主进程已拿到结果，会在宽限期后 Kill
    printf("MSDK_RESULT %s\n", line.c_str());
    fflush(stdout);

    Log("UnInstall exitCode=%d", exitCode);
    MSDKLogin::UnInstall();
    return exitCode;
}
```

### 3.3 编译 `native/MsdkLoginHelper/build.bat`

```bat
@echo off
setlocal
rem MSDK SDK 根目录：优先用环境变量 MSDK_ROOT，否则回退到本机解压目录
if "%MSDK_ROOT%"=="" set "MSDK_ROOT=C:\Users\blacksamxie\Desktop\MSDK-5.47.101-PC-ANO\Win"
call "C:\Program Files\Microsoft Visual Studio\2022\Professional\VC\Auxiliary\Build\vcvars64.bat" >nul
cd /d "%~dp0"
cl /nologo /EHsc /MD /O2 /std:c++17 /utf-8 /DGCLOUD_MSDK_WINDOWS /I"%MSDK_ROOT%\include" ^
   MsdkLoginHelper.cpp ^
   /link /SUBSYSTEM:CONSOLE "%MSDK_ROOT%\X86_64\MSDKCore.lib" /OUT:..\..\msdk\MsdkLoginHelper.exe
echo EXITCODE=%ERRORLEVEL%
del /q *.obj 2>nul
```

- **必须用 `/MD`**，不能用 `/MT`。MSDK 接口按值传递 `std::string` 和 `MSDKLoginRet`，跨 DLL 时两边必须是同一份 CRT 堆；`/MT` 会导致释放到错误的堆，程序崩溃。
- 后果是用户机器需要装 **VC++ 2015-2022 x64 运行库**，见 §8 风险 R5。
- 新建空文件 `GoddotApp/native/.gdignore`。

### 3.4 子进程专用的 `steam_api64.dll`
`GoddotApp/msdk/` 下目前**没有** `steam_api64.dll`；冒烟验证时 exe 同目录下有这份文件。Windows 加载 DLL 会优先找 exe 所在目录，所以必须把它放进 `msdk/`：
- 拷贝 `GoddotApp/steam_api64.dll`（主工程那份）到 `GoddotApp/msdk/steam_api64.dll`。
- 拷贝前比对它和 `_msdk_smoke/Smoke/bin/Release/net8.0/steam_api64.dll` 的 SHA256。**一致**就直接用；**不一致**就用冒烟那份（已经实测登录通过），并在提交说明里注明版本差异。

### 3.5 阶段 1 验收
在 `GoddotApp/msdk/` 目录下运行：
```powershell
cd F:\UEProj\GDC\GoldenCityDevelop\GoddotApp\msdk
.\MsdkLoginHelper.exe 2>helper.err; "exit=$LASTEXITCODE"; Get-Content helper.err
```
- stdout 只有一行 `MSDK_RESULT {...}`，`ret=0`，token 长度 40，退出码 0，总耗时少于 6 秒。
- **退出 Steam 客户端后重跑**：仍然输出 `MSDK_RESULT`，退出码为 1 或 2，并且进程在 55 秒内退出。
- 执行**阶段 0** 的 fp-long 测试，把 `Smoke.exe msdk` 换成 `MsdkLoginHelper.exe`，12 轮全部通过。

---

## 4. 阶段 2：主进程 `scripts/Core/MsdkLoginClient.cs`

### 4.1 职责
1. 定位 `msdk/` 目录：发布包和编辑器各有一条路径。
2. 启动子进程，读取 stdout 结果行，转发 stderr 日志，超时后 Kill。
3. 用 Job Object 绑定子进程，主进程崩溃时子进程跟着退出。
4. 缓存结果，提供"取有效结果"的接口；同一时刻只允许一个子进程在跑。

### 4.2 参考实现

```csharp
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Godot;
using Microsoft.Win32.SafeHandles;

/// <summary>
/// MSDK 登录子进程（msdk/MsdkLoginHelper.exe）的主进程侧管理。
/// 主进程不加载任何 MSDK DLL：MSDK 与 Facepunch 同进程会争抢 Steam 回调管道（见 doc/MSDK接入_Facepunch功能受损清单.md），
/// 拆进程后各自独立 Init，实测互不干扰。
/// </summary>
public static class MsdkLoginClient
{
	public sealed class Result
	{
		public bool Ok;
		public int RetCode;
		public string OpenId = "";
		public string Token = "";
		public string Channel = "";
		public string Msg = "";
		public long ElapsedMs;
		public DateTime ObtainedAtUtc;
	}

	private const string HelperExe = "MsdkLoginHelper.exe";
	private const int HelperTimeoutMs = 50000;      // 子进程内部等待上限（MSDK 自身 30+15=45s）
	private const int ReadTimeoutMs = 55000;        // 主进程等结果行的上限
	private const int ExitGraceMs = 5000;           // 拿到结果后等子进程自行退出的宽限
	/// <summary>缓存有效期。MSDK_REFRESH_INTERVAL=1800s，子进程退出后不再自动刷新，提前重取。</summary>
	private static readonly TimeSpan CacheTtl = TimeSpan.FromMinutes(20);

	private static readonly object _lock = new();
	private static Task<Result> _inflight;
	private static Result _last;
	private static Process _proc;
	private static KillOnCloseJob _job;
	private static bool _enabled;

	/// <summary>Steam 初始化成功后由 GameRoot 调用：启用并预热一次登录。</summary>
	public static void Start()
	{
		_enabled = true;
		_ = EnsureInflight();
	}

	/// <summary>
	/// 取一个有效的登录结果：缓存未过期直接返回；否则复用或发起子进程，最多等 waitTimeoutMs。
	/// 等待超时只是本次不带头，子进程继续跑，结果会进缓存供下次重连使用。
	/// </summary>
	public static async Task<Result> GetValidAsync(int waitTimeoutMs)
	{
		if (!_enabled) return null;

		var cached = _last;
		if (cached is { Ok: true } && DateTime.UtcNow - cached.ObtainedAtUtc < CacheTtl)
			return cached;

		var task = EnsureInflight();
		var done = await Task.WhenAny(task, Task.Delay(waitTimeoutMs));
		return done == task ? task.Result : null;
	}

	/// <summary>主进程退出时调用：结束仍在运行的子进程。</summary>
	public static void Shutdown()
	{
		_enabled = false;
		lock (_lock)
		{
			TryKill(_proc);
			_job?.Dispose();
			_job = null;
		}
	}

	private static Task<Result> EnsureInflight()
	{
		lock (_lock)
		{
			if (_inflight == null || _inflight.IsCompleted)
				_inflight = Task.Run(RunOnceAsync);
			return _inflight;
		}
	}

	private static async Task<Result> RunOnceAsync()
	{
		var fail = new Result { Ok = false, RetCode = -1, ObtainedAtUtc = DateTime.UtcNow };
		string dir = ResolveMsdkDir();
		if (dir == null)
		{
			MainThreadDispatcher.LogErr("[MsdkLogin] 未找到 msdk 目录或 " + HelperExe + "，跳过 MSDK 登录");
			fail.Msg = "helper missing";
			return fail;
		}

		var psi = new ProcessStartInfo
		{
			FileName = Path.Combine(dir, HelperExe),
			Arguments = "--timeout-ms " + HelperTimeoutMs,
			WorkingDirectory = dir,                 // steam_appid.txt / MSDKConfig.ini 按 cwd 查找
			UseShellExecute = false,
			CreateNoWindow = true,
			RedirectStandardOutput = true,
			RedirectStandardError = true,
			StandardOutputEncoding = Encoding.UTF8,
			StandardErrorEncoding = Encoding.UTF8,
		};

		var sw = Stopwatch.StartNew();
		Process p;
		try
		{
			p = new Process { StartInfo = psi, EnableRaisingEvents = true };
			p.ErrorDataReceived += (_, e) => { if (e.Data != null) MainThreadDispatcher.Log(e.Data); };
			if (!p.Start()) throw new InvalidOperationException("Process.Start 返回 false");
			p.BeginErrorReadLine();
			lock (_lock)
			{
				_proc = p;
				try { (_job ??= new KillOnCloseJob()).Assign(p); }
				catch (Exception je) { MainThreadDispatcher.LogErr("[MsdkLogin] 加入 Job 失败（不影响登录）: " + je.Message); }
			}
			MainThreadDispatcher.Log($"[MsdkLogin] 子进程已启动 pid={p.Id} dir={dir}");
		}
		catch (Exception e)
		{
			MainThreadDispatcher.LogErr($"[MsdkLogin] 启动子进程失败: {e.GetType().Name} {e.Message}");
			fail.Msg = "start failed";
			return fail;
		}

		Result result = null;
		using (var cts = new CancellationTokenSource(ReadTimeoutMs))
		{
			try
			{
				string line;
				while ((line = await p.StandardOutput.ReadLineAsync(cts.Token)) != null)
				{
					const string prefix = "MSDK_RESULT ";
					if (!line.StartsWith(prefix, StringComparison.Ordinal)) continue;   // 忽略 MSDK 内部写到 stdout 的噪音
					result = Parse(line.Substring(prefix.Length));
					break;
				}
			}
			catch (OperationCanceledException)
			{
				MainThreadDispatcher.LogErr($"[MsdkLogin] 等待结果超时 {ReadTimeoutMs}ms");
			}
			catch (Exception e)
			{
				MainThreadDispatcher.LogErr($"[MsdkLogin] 读取结果异常: {e.Message}");
			}
		}

		if (!p.WaitForExit(ExitGraceMs)) TryKill(p);
		int exitCode = p.HasExited ? p.ExitCode : -999;
		lock (_lock) { if (ReferenceEquals(_proc, p)) _proc = null; }
		p.Dispose();

		result ??= fail;
		result.ObtainedAtUtc = DateTime.UtcNow;
		if (result.Ok) _last = result;      // 只缓存成功结果；失败下次重试

		// 不打印完整 token
		MainThreadDispatcher.Log(
			$"[MsdkLogin] 结束 ok={result.Ok} ret={result.RetCode} channel={result.Channel} openId={result.OpenId} " +
			$"tokenLen={result.Token.Length} msg={result.Msg} exit={exitCode} 总耗时={sw.ElapsedMilliseconds}ms");
		return result;
	}

	/// <summary>NativeAOT 下禁止反射反序列化，用 JsonDocument 手取字段。</summary>
	private static Result Parse(string json)
	{
		try
		{
			using var doc = JsonDocument.Parse(json);
			var r = doc.RootElement;
			var res = new Result
			{
				RetCode = r.TryGetProperty("ret", out var v) ? v.GetInt32() : -1,
				OpenId = Str(r, "openid"),
				Token = Str(r, "token"),
				Channel = Str(r, "channel"),
				Msg = Str(r, "msg"),
				ElapsedMs = r.TryGetProperty("elapsedMs", out var e) ? e.GetInt64() : 0,
			};
			res.Ok = res.RetCode == 0 && res.Token.Length > 0 && res.OpenId.Length > 0;
			return res;
		}
		catch (Exception ex)
		{
			MainThreadDispatcher.LogErr("[MsdkLogin] 结果解析失败: " + ex.Message);
			return null;
		}

		static string Str(JsonElement r, string k) =>
			r.TryGetProperty(k, out var x) && x.ValueKind == JsonValueKind.String ? x.GetString() ?? "" : "";
	}

	/// <summary>发布包：exe 同级 msdk/；编辑器/Debug：工程 res://msdk。</summary>
	private static string ResolveMsdkDir()
	{
		foreach (string d in new[]
		{
			Path.Combine(AppContext.BaseDirectory, "msdk"),
			Path.Combine(ProjectSettings.GlobalizePath("res://"), "msdk"),
		})
		{
			if (File.Exists(Path.Combine(d, HelperExe))) return d;
		}
		return null;
	}

	private static void TryKill(Process p)
	{
		try { if (p != null && !p.HasExited) p.Kill(entireProcessTree: true); }
		catch { /* 已退出 */ }
	}

	/// <summary>
	/// 最小 Job Object：主进程句柄关闭（含崩溃/被杀）时系统终止子进程。
	/// 有意不复用 AppLifecycleManager 内部的 UE Job，避免两条生命周期互相干扰。
	/// </summary>
	private sealed class KillOnCloseJob : IDisposable
	{
		private readonly SafeFileHandle _h;

		public KillOnCloseJob()
		{
			_h = CreateJobObject(IntPtr.Zero, null);
			if (_h.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error(), "CreateJobObject 失败");
			var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
			info.BasicLimitInformation.LimitFlags = 0x00002000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
			if (!SetInformationJobObject(_h, 9, ref info, (uint)Marshal.SizeOf<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>()))
				throw new Win32Exception(Marshal.GetLastWin32Error(), "SetInformationJobObject 失败");
		}

		public void Assign(Process p)
		{
			if (!AssignProcessToJobObject(_h, p.Handle))
				throw new Win32Exception(Marshal.GetLastWin32Error(), "AssignProcessToJobObject 失败");
		}

		public void Dispose() => _h.Dispose();

		[DllImport("kernel32.dll", EntryPoint = "CreateJobObjectW", CharSet = CharSet.Unicode, SetLastError = true)]
		private static extern SafeFileHandle CreateJobObject(IntPtr a, string name);
		[DllImport("kernel32.dll", SetLastError = true)]
		private static extern bool SetInformationJobObject(SafeFileHandle h, int cls, ref JOBOBJECT_EXTENDED_LIMIT_INFORMATION info, uint len);
		[DllImport("kernel32.dll", SetLastError = true)]
		private static extern bool AssignProcessToJobObject(SafeFileHandle h, IntPtr proc);

		[StructLayout(LayoutKind.Sequential)]
		private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
		{
			public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
			public uint LimitFlags;
			public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
			public uint ActiveProcessLimit;
			public UIntPtr Affinity;
			public uint PriorityClass, SchedulingClass;
		}

		[StructLayout(LayoutKind.Sequential)]
		private struct IO_COUNTERS
		{
			public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount, ReadTransferCount, WriteTransferCount, OtherTransferCount;
		}

		[StructLayout(LayoutKind.Sequential)]
		private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
		{
			public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
			public IO_COUNTERS IoInfo;
			public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
		}
	}
}
```

**实现注意**
- 结构体布局请对照 `AppLifecycleManager.cs:1688-1730` 的已验证版本，**字段顺序必须与 Win32 定义一致**。
- `MainThreadDispatcher.Log` 会从线程池线程调用，实施前确认它线程安全（看 `MainThreadDispatcher.cs:61`）；如果不安全，改用 `Console.WriteLine` 或 `GD.Print`。
- `ReadLineAsync(CancellationToken)` 是 .NET 7+ 的 API，项目用 net8.0，可以用。

---

## 5. 阶段 3：接线 GameRoot / NetworkGateway，删除 MsdkBridge

### 5.1 `GameRoot.cs` — `InitializeSteam()`（当前约 534-560 行）
- **删除** 534-536 行（"顺序敏感"注释和 `MsdkBridge.Start();`）。
- **删除** 557-559 行（`MsdkBridge.WaitAsync()` 及其注释）。
- 在 `SubscribeMicroTxnAuthorizationLog();` 之后、`return true;` 之前**加入**：

```csharp
				// MSDK 登录在独立子进程完成（msdk/MsdkLoginHelper.exe），与本进程 Facepunch 互不干扰。
				// 这里只预热，NetworkGateway 建连前按需取结果。
				MsdkLoginClient.Start();
```

Steam 初始化失败时**不调用** `Start()`，此时 `GetValidAsync` 返回 null，网关不带 MSDK 头，与现在没有 Steam 环境时的行为一致。

### 5.2 `GameRoot.cs` — `_ExitTree`（当前约 464-487 行）
- **删除** 474-475 行（`MsdkBridge.Uninstall();` 及其注释）。
- 在 `if (SteamClient.IsValid)` **之前**加入（无论 Steam 是否有效都要清理子进程）：

```csharp
		// 结束仍在运行的 MSDK 登录子进程（正常情况下登录完成即自行退出）
		MsdkLoginClient.Shutdown();
```

### 5.3 `NetworkGateway.cs` — `RefreshMsdkAuthHeaderAsync`（当前 623-641 行）整体替换

```csharp
	/// <summary>
	/// 刷新 MSDK 登录态握手头。服务端鉴权（/v2/auth/verify_login）只需 openid + token。
	/// token 由独立子进程 MsdkLoginHelper 取得并缓存；缓存过期后重连时重新拉起子进程。
	/// 最多等 10s：超时本次不带头，子进程继续跑，结果供下次建连使用。
	/// </summary>
	private async Task RefreshMsdkAuthHeaderAsync()
	{
		var r = await MsdkLoginClient.GetValidAsync(10000);
		if (r == null || !r.Ok)
		{
			_cachedHeaders.Remove("x-msdk-openid");
			_cachedHeaders.Remove("x-msdk-token");
			MainThreadDispatcher.Log("[Gateway] 未取到 MSDK 登录态（无 Steam 环境 / 登录失败 / 等待超时），本次握手不携带 MSDK 头");
			return;
		}

		_cachedHeaders["x-msdk-openid"] = r.OpenId;
		_cachedHeaders["x-msdk-token"] = r.Token;
		MainThreadDispatcher.Log(
			$"[Gateway] MSDK 头已写入 channel={r.Channel} openId={r.OpenId} tokenLen={r.Token.Length}");
	}
```

调用点 `EnsureRemoteConnectedAsync` 第 698 行**不用改**。

### 5.4 删除
- `GoddotApp/scripts/Core/MsdkBridge.cs`
- `GoddotApp/msdk/msdk_bridge.dll`
- 删除后全局搜索 `MsdkBridge`，结果应为 0 处（文档除外）。

### 5.5 阶段 3 验收（编辑器运行）
日志依次出现：
```
✅ Steam 初始化成功！SteamId=...
[MsdkLogin] 子进程已启动 pid=... dir=...\GoddotApp\msdk
[MsdkLoginHelper] OnLoginRetNotify retCode=0 channel=Steam openId=... tokenLen=40 ...
[MsdkLogin] 结束 ok=True ret=0 channel=Steam openId=... tokenLen=40 ... exit=0
[Gateway] MSDK 头已写入 channel=Steam openId=... tokenLen=40
```
然后收到 LoginRsp，进入主城，心跳正常。任务管理器里**不应残留** `MsdkLoginHelper.exe`。

---

## 6. 阶段 4：打包脚本 `BuildTools/build_godot.py`

### 6.1 现状问题（第 524-532 行）
现在把 `msdk/` 下的所有文件（排除 steam_api64.dll）**平铺拷进发布包根目录**。问题有两个：
1. `steam_appid.txt` 落到主 exe 旁边，会影响主进程的 Steam 初始化（开发模式行为，绕过 Steam 启动校验）。
2. 主进程已不加载 MSDK，这些 DLL 放在根目录没有用，还容易造成误会。

### 6.2 替换为

```python
        # MSDK 登录子进程运行时：整体放到 build_output/msdk/，与主 exe 隔离。
        # 子进程独立 Init Steam，需要自己的 steam_api64.dll 与 steam_appid.txt（均只在 msdk/ 内）。
        msdk_src = builder.project_dir / "msdk"
        msdk_dst = builder.build_output / "msdk"
        msdk_exclude = {"msdk_bridge.dll"}   # 旧同进程桥，已废弃
        if msdk_src.is_dir():
            if msdk_dst.exists():
                shutil.rmtree(str(msdk_dst), ignore_errors=True)
            msdk_dst.mkdir(parents=True, exist_ok=True)
            count = 0
            for item in msdk_src.iterdir():
                if item.is_file() and item.name.lower() not in msdk_exclude:
                    shutil.copy2(str(item), str(msdk_dst / item.name))
                    count += 1
            if not (msdk_dst / "steam_api64.dll").exists():
                shutil.copy2(str(src_file), str(msdk_dst / "steam_api64.dll"))
                count += 1
            required = ["MsdkLoginHelper.exe", "MSDKCore.dll", "MSDKSteam.dll", "MSDKChannel.dll",
                        "MSDKConfig.ini", "MSDKRetMsg.json", "cacert.pem", "steam_api64.dll", "steam_appid.txt"]
            missing = [n for n in required if not (msdk_dst / n).exists()]
            if missing:
                Util.print_ex(f"构建日志 错误: MSDK 子进程运行时缺文件: {missing}")
                sys.exit(1)
            Util.print_ex(f"构建日志 已拷贝 MSDK 子进程运行时: {count} 个文件 --> {msdk_dst}")

        # 防御：清理历史版本平铺到根目录的 MSDK 文件（尤其 steam_appid.txt）
        for stale in ["steam_appid.txt", "msdk_bridge.dll", "MSDKCore.dll", "MSDKSteam.dll", "MSDKChannel.dll",
                      "MSDKQRCode.dll", "MSDKConfig.ini", "MSDKRetMsg.json"]:
            p = builder.build_output / stale
            if p.exists():
                p.unlink()
                Util.print_ex(f"构建日志 清理根目录遗留 MSDK 文件: {stale}")
```

> 注意：执行清理前先确认主工程**本来**没有在根目录放 `steam_appid.txt` 的需求。GameRoot 注释写明 AppID 统一取自 config.json，"不再依赖 steam_appid.txt"，所以可以清理。

### 6.3 发布包目录验收
```
GoldenCity.exe
steam_api64.dll              ← 主进程（Facepunch）
config.json ...
msdk/
  MsdkLoginHelper.exe
  steam_api64.dll            ← 子进程专用
  steam_appid.txt            ← 4220280
  MSDKConfig.ini / MSDKRetMsg.json / cacert.pem
  MSDKCore.dll / MSDKSteam.dll / MSDKChannel.dll / MSDKQRCode.dll
  libcurl.dll / libssl-1_1.dll / libcrypto-1_1.dll / libssh2.dll / zlibwapi.dll
  pthreadVC2.dll / pthreadGC2.dll / msvcr100.dll / sdkencryptedappticket64.dll
```
根目录**不应**出现 `steam_appid.txt` 或任何 `MSDK*.dll`。

---

## 7. 阶段 5：完整验收（Shipping 包）

| # | 用例 | 操作 | 通过标准 |
|---|---|---|---|
| A1 | 正常登录 | 从 Steam 启动 | 日志链路同 §5.5；进入主城 |
| A2 | 登录耗时 | 看 `[MsdkLogin] 结束 ... 总耗时` | 少于 6s；从网关建连到 LoginRsp 的延迟不比旧方案（约 3.7s）明显变差 |
| A3 | 子进程不残留 | 登录后 10s 看任务管理器 | 没有 `MsdkLoginHelper.exe` |
| B1 | **Facepunch 回归：大厅** | 登录后（子进程已退出）走 `SteamLobbyManager.CreateLobby` 建房，再让好友加入 | 建房成功；`OnLobbyCreated`/`OnLobbyEntered` 触发；`_busy` 复位 |
| B2 | **Facepunch 回归：库存定义** | 触发 `DebugManager` 中的 `WaitForDefinitions` 路径 | Definitions 非空 |
| B3 | **Facepunch 回归：好友邀请** | 好友通过 Steam 邀请加入 | `OnGameLobbyJoinRequested` / `OnGameRichPresenceJoinRequested` 触发 |
| B4 | **Facepunch 回归：微交易** | TestWindowLauncher「Steam购买」（需 `EnableTestLauncher=true`） | 弹出授权框，收到 `OnMicroTxnAuthorizationResponse` |
| B5 | Facepunch 回归：EAT | 临时调用一次 `RequestEncryptedAppTicketAsync` | 返回字节数大于 0 |
| C1 | 无 Steam | 退出 Steam 客户端后启动 | 主进程不崩溃；网关日志"不携带 MSDK 头"；没有残留子进程 |
| C2 | 主进程被强杀 | 启动后 1s 内在任务管理器结束 GoldenCity.exe | `MsdkLoginHelper.exe` 随之消失（Job） |
| C3 | 断线重连（缓存内） | 登录后断网再恢复 | 重连日志里**没有**新的"子进程已启动"，MSDK 头复用 |
| C4 | 断线重连（缓存过期） | 临时把 `CacheTtl` 改为 1 分钟，等 2 分钟后断线重连 | 重新拉起子进程，拿到新 token 后登录成功；**验完改回 20 分钟** |
| C5 | 缺文件 | 删掉 `msdk/MsdkLoginHelper.exe` | 日志"未找到 msdk 目录"；主流程正常 |

B 组是本方案的核心目的，**每项都要贴日志证据**。

---

## 8. 风险与对策

| # | 风险 | 对策 |
|---|---|---|
| R1 | 子进程 `UnInstall`/SteamAPI 关闭后影响主进程回调 | 阶段 0 专门验证；不通过就停止实施 |
| R2 | token 过期（MSDK 每 1800s 刷新，子进程退出后不再刷新） | 缓存 20 分钟后重连时重新拉起；如果服务端返回鉴权失败的错误码，另加"清缓存重取"（需和服务端确认错误码，本期不做） |
| R3 | Steam 显示游戏"运行中"状态抖动 | 子进程运行约 4s 就退出；同一 appid 多进程实测允许 |
| R4 | `SteamAppId`/`SteamGameId` 环境变量从 Steam 启动链继承给子进程 | 与 steam_appid.txt 的值一致（都是 4220280），无冲突；**prerelease.ini 覆盖 appid 的场景**需要确认子进程 appid 是否也要跟着改（见 §9 Q3） |
| R5 | 用户机器缺 VC++ 2015-2022 x64 运行库（`/MD`） | Steamworks 后台给 depot 配置 VC 2015-2022 x64 Common Redistributable；C1 用例在干净虚拟机上再跑一次 |
| R6 | MSDK 本地存储（`MSDK_ENCRYPT_STORAGE=1`）写入 cwd 失败（安装目录无写权限） | 实施时观察 `msdk/` 下是否生成新文件；如果有，在 Program Files 安装下补测一次 |
| R7 | 杀毒软件拦截隐藏子进程 | exe 签名，与主程序走同一套签名流程 |
| R8 | MSDK 内部日志写到 stdout 污染结果 | 用 `MSDK_RESULT ` 前缀过滤 |

---

## 9. 待确认问题（实施中如遇到请回报，不要自行决定）

1. 服务端是否已按 `x-msdk-openid` / `x-msdk-token` 读取？`client_os` 是否按 5 处理？
2. `x-role-id` 继续用 SteamId64，还是改为 MSDK openId？
3. prerelease.ini 覆盖 appid 时，子进程要不要通过 `--app-id` 参数同步？本期默认不做，`steam_appid.txt` 固定为 4220280。
4. 服务端是否会返回"token 失效"的专用错误码，以便触发重取？

---

## 10. 文档更新
在 `doc/MSDK接入_Facepunch功能受损清单.md` 末尾追加「七、最终处置：独立进程登录」：
- 写明 §0.2 的双进程实测结论和日志。
- 写明阶段 0 和 B 组的回归结果（附日志）。
- 把第四章"当前处置"标为"已废弃（同进程 MSDK 先 Init）"。

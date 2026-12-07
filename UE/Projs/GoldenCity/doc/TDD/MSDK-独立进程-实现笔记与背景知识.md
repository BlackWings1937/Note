# MSDK 独立进程登录：实现笔记与背景知识

> 关联文档：`MSDK-独立进程实施计划.md`（计划）、`MSDK-独立进程-实施结果.md`（验收证据）、GoddotApp `doc/MSDK接入_Facepunch功能受损清单.md`（问题来源）。
> 本文偏学习向：先讲做了什么，再把涉及的背景知识逐个拆开。

---

## 0. 一句话结论

MSDK 和 Facepunch.Steamworks 都依赖 `steam_api64.dll`，**放在同一个进程里会抢 Steam 的回调**，导致其中一方失效。解决办法是把 MSDK 登录放进一个独立的 C++ 小程序 `MsdkLoginHelper.exe`：主进程（Godot/C#）启动它，读它 stdout 输出的一行 JSON 拿到 `openid + token`，再写进 WebSocket 握手头。

> 措辞澄清：问题出在**同一进程 / 不同进程**，不是“同一线程 / 不同线程”。同一进程里开多少个线程，`steam_api64.dll` 也只有一份、全局状态也只有一份；只有拆成两个进程，才是两份完全独立的副本。第 7 节详细解释。

---

## 1. 总体架构

```
┌──────────────── GoddotApp.exe（主进程，C# / NativeAOT）────────────────┐
│  Facepunch.Steamworks ──P/Invoke──> steam_api64.dll（副本 A）           │
│                                                                         │
│  GameRoot.InitializeSteam() 成功 ──> MsdkLoginClient.Start()           │
│        │                                                                │
│        │ Process.Start(cwd = msdk/)                                     │
│        ▼                                                                │
│  ┌──────── msdk/MsdkLoginHelper.exe（子进程，C++）────────┐              │
│  │  MSDKCore.dll → MSDKSteam.dll → steam_api64.dll(副本 B)│              │
│  │  stdout: MSDK_RESULT {"ret":0,"openid":..,"token":..}  │──管道──┐     │
│  │  stderr: [MsdkLoginHelper] 日志                        │──管道──┤     │
│  │  exit code: 0 成功 / 1 失败 / 2 超时                    │        │     │
│  └────────────────────────────────────────────────────────┘        │     │
│                                                                     ▼     │
│  MsdkLoginClient 解析 → 缓存 20 分钟 → NetworkGateway 写握手头        │
│    x-msdk-openid / x-msdk-token / x-role-id(=openId) / client_os=5     │
└─────────────────────────────────────────────────────────────────────────┘
```

包内目录结构：

```
build_output/
├─ GoddotApp.exe
├─ steam_api64.dll          ← 主进程用（Facepunch）
├─ steam_appid.txt / config.json ...
└─ msdk/                    ← 子进程工作目录
   ├─ MsdkLoginHelper.exe
   ├─ MSDKCore.dll MSDKSteam.dll MSDKChannel.dll MSDKQRCode.dll
   ├─ steam_api64.dll       ← 子进程自己的一份（同一文件，SHA256 一致）
   ├─ sdkencryptedappticket64.dll libcurl.dll libssl-1_1.dll libcrypto-1_1.dll ...
   ├─ steam_appid.txt MSDKConfig.ini MSDKRetMsg.json cacert.pem
```

---

## 2. 实现步骤回顾

| 阶段 | 做了什么 | 关键产物 / 证据 |
|---|---|---|
| 0 | 证明“拆进程就互不干扰”：smoke 程序跑 MSDK 登录后再跑 Facepunch 长时回归（`fp-long`，12 轮 CreateLobby+Leave，再加 EncryptedAppTicket） | 12/12 lobby=OK，eat=143 bytes |
| 1 | 写 C++ 子进程 `MsdkLoginHelper.cpp` 和 `build.bat` | 4.0 秒拿到 ret=0、tokenLen=40、exit=0 |
| 2 | 写 C# 管理端 `MsdkLoginClient.cs`：启动、读结果、超时、Job Object、缓存 | — |
| 3 | 接入：`GameRoot` 在 Steam Init 成功后调用 `Start()`，`_ExitTree` 里调用 `Shutdown()`；`NetworkGateway.RefreshMsdkAuthHeaderAsync()` 改成取不到就不建连 | — |
| 4 | 打包：`build_godot.py` 把 `msdk/` 整体拷到包里并校验必需文件 | 缺文件时直接 `sys.exit(1)` |
| 5 | Shipping 实跑并抓服务端握手头 | 登录 5799ms，四个头都在；重连复用缓存 |

踩过的坑：子进程调用 `MSDKLogin::UnInstall()` 后**永远不退出**，父进程等待超时，导致登录连败。修复方法是子进程先把结果输出出去，再起一个 3 秒的看守线程 `TerminateProcess` 自杀；父进程这边也用 `WaitForExit(5000)` 加 `Kill` 兜底（见 4.6、5.4）。

---

## 3. 背景知识 A：动态链接库（DLL）怎么用、怎么接入

### 3.1 静态库、DLL、导入库

| 文件 | 是什么 | 什么时候用 |
|---|---|---|
| `.lib`（静态库） | 编好的机器码，链接时整个**拷进** exe | 编译期 |
| `.dll` | 运行时才加载的代码模块，多个 exe 可以共用 | 运行期 |
| `.lib`（**导入库** import library） | 文件名和静态库一样，但里面**没有实现**，只记着“函数 X 在 Y.dll 里” | 编译期，配合 DLL 使用 |
| `.h` | 函数和类的声明，告诉编译器“这个东西长什么样” | 编译期 |

所以一个 SDK 一般交付“三件套”：`include/*.h` + `*.lib`（导入库）+ `*.dll`。MSDK 的目录正是这样：

```
MSDK-5.47.101-PC-ANO/Win/
├─ include/MSDKLogin.h ...          ← 头文件
└─ X86_64/MSDKCore.lib + MSDKCore.dll ...   ← 导入库 + DLL
```

### 3.2 两种接入方式

**方式一：隐式链接（本次子进程采用）**——编译时链接导入库，exe 启动时由系统自动加载 DLL。

```bat
:: build.bat 核心一行
cl /EHsc /MD /O2 /std:c++17 /utf-8 /DGCLOUD_MSDK_WINDOWS /I"%MSDK_ROOT%\include" ^
   MsdkLoginHelper.cpp ^
   /link /SUBSYSTEM:CONSOLE "%MSDK_ROOT%\X86_64\MSDKCore.lib" /OUT:..\..\msdk\MsdkLoginHelper.exe
```

- `/I` 指定头文件目录；`/D` 定义宏（MSDK 头文件靠 `GCLOUD_MSDK_WINDOWS` 选择平台分支）
- `/link ... MSDKCore.lib` 链接导入库，生成的 exe 的“导入表”里会记下“需要 MSDKCore.dll”
- 运行时如果找不到 DLL，系统会弹“找不到 MSDKCore.dll”，程序根本起不来

代码里正常 include 头文件、正常调用即可：

```cpp
#include "MSDKLogin.h"
MSDKLogin::Login("Steam", "", "", "");   // 实际调用落到 MSDKCore.dll 里
```

**方式二：显式加载**——运行时自己 `LoadLibrary` + `GetProcAddress` 找函数地址。C# 的 `[DllImport]` 本质上就是这种方式（由运行时代劳）：

```csharp
// Facepunch 的写法：声明一个“外部函数”，首次调用时运行时 LoadLibrary("steam_api64") 并查找入口
[DllImport("steam_api64", EntryPoint = "SteamAPI_ManualDispatch_RunFrame", CallingConvention = CallingConvention.Cdecl)]
internal static extern void SteamAPI_ManualDispatch_RunFrame(HSteamPipe pipe);
```

```csharp
// 本次 Job Object 的写法：调用系统 DLL kernel32.dll
[DllImport("kernel32.dll", SetLastError = true)]
private static extern bool AssignProcessToJobObject(SafeFileHandle h, IntPtr proc);
```

> 为什么不用 C# 直接 `DllImport` MSDK？因为 MSDK 的接口是 **C++ 类和 `std::string`**（例如 `Login(const std::string&...)`、观察者虚函数），C# 只能调用 C 风格的导出函数（参数是基本类型、指针、结构体）。想从 C# 用 MSDK，就必须先写一层 C++ 包装：早期的 `msdk_bridge.dll` 是“包装成 DLL”，现在的 `MsdkLoginHelper.exe` 是“包装成 exe”。

### 3.3 DLL 搜索顺序：为什么 msdk/ 里要放一份 steam_api64.dll

Windows 加载 DLL 时大致按以下顺序查找（默认安全搜索模式）：

1. **exe 所在目录**
2. System32 等系统目录
3. Windows 目录
4. **当前工作目录**
5. PATH 环境变量

子进程 exe 在 `msdk/`，所以 `MSDKSteam.dll` 依赖的 `steam_api64.dll` 会先在 `msdk/` 里找。根目录那份对子进程来说**不在搜索路径上**（根目录既不是它的 exe 目录，也不是它的 cwd），所以必须在 `msdk/` 里放一份。

> 排查“找不到 DLL / 加载了错误版本的 DLL”的工具：`dumpbin /dependents xxx.exe` 查看依赖列表；Process Explorer / Process Monitor 查看实际加载路径。

### 3.4 CRT 与 `/MD`、`/MT`：为什么必须用 /MD

CRT（C Runtime）就是 `malloc/free/new/delete`、`printf`、`std::string` 底层这些东西。

| 编译选项 | CRT 位置 | 后果 |
|---|---|---|
| `/MT` | 静态链进每个模块，**每个 exe/dll 各有一个堆** | 不依赖运行库，但跨模块传递内存会出问题 |
| `/MD` | 共用 `vcruntime140.dll / ucrtbase.dll`，**所有模块共用一个堆** | 用户机需要安装 VC++ 2015-2022 x64 运行库 |

MSDK 的接口**按值传 `std::string`**：exe 里构造的字符串（在 exe 的堆上 `new`），可能在 MSDKCore.dll 里析构（在 dll 的堆上 `delete`）。如果用 `/MT`，两个堆不是同一个，就会出现“A 堆申请、B 堆释放”，堆损坏导致崩溃。MSDK 本身是 `/MD` 编译的，所以子进程也必须用 `/MD`。

> 通用规律：**C++ 接口跨 DLL 边界（STL 对象、new/delete 所有权转移）要求两边编译器版本兼容、CRT 一致**。这也是很多 SDK 宁愿只暴露纯 C 接口的原因。

---

## 4. 背景知识 B：子进程里用到的 C/C++ 知识

完整文件：`GoddotApp/native/MsdkLoginHelper/MsdkLoginHelper.cpp`（约 140 行）。

### 4.1 头文件顺序这个坑

```cpp
// 标准库必须先于 MSDK 头引入
#include <string>
#include <vector>
#include <algorithm>
#include <map>
...
#include <windows.h>
#include "MSDKLogin.h"
```

`#include` 本质就是**文本粘贴**。MSDKDefine.h 的写法类似：

```cpp
namespace GCloud {
    #include <vector>   // 糟糕：粘贴进来的 std 声明变成了 GCloud::std::vector
    ...
}
```

如果之前没有 include 过 `<vector>`，它的内容就被粘贴进 `namespace GCloud` 里，产生一堆奇怪的编译错误。如果事先 include 过，标准头有 include guard（`#pragma once` / `#ifndef`），第二次 include 不会再展开，也就没事。所以先 include 标准库。

### 4.2 观察者模式（回调）：MSDK 怎么把结果给你

MSDK 的 `Login()` 是**异步**的：调用后立即返回，结果之后在 MSDK 内部线程上通过虚函数回调通知你。

```cpp
class HelperLoginObserver : public MSDKLoginObserver      // 继承 SDK 提供的抽象基类
{
public:
    void OnLoginRetNotify(const MSDKLoginRet &r) override  // 重写虚函数，MSDK 登录完成时调用
    {
        std::lock_guard<std::mutex> lk(g_mtx);
        g_ret = r.retCode; g_openId = r.openID; g_token = r.token; ...
        g_done = true;
        g_cv.notify_all();                                 // 叫醒等待的主线程
    }
    void OnBaseRetNotify(const MSDKBaseRet &b) override { ... }   // 基础错误通知
    void OnQrCodeNotify(const MSDKQrCodeRet &) override {}        // 扫码登录，本次不用
};

static HelperLoginObserver g_observer;   // 全局对象，生命周期覆盖整个进程

MSDKLogin::SetLoginObserver(&g_observer);   // 把对象指针交给 SDK
MSDKLogin::Login("Steam", "", "", "");
```

- `virtual` / `override`：基类声明“这里有个函数，子类来实现”，SDK 持有基类指针，调用时会落到子类的实现上（虚函数表）。
- 观察者对象必须**活得比 SDK 回调久**，所以用 `static` 全局对象，不用局部变量。

### 4.3 mutex + condition_variable：主线程等回调线程

```cpp
static std::mutex g_mtx;
static std::condition_variable g_cv;
static bool g_done = false;

// 主线程：最多等 timeoutMs，期间睡眠不占 CPU
bool got;
{
    std::unique_lock<std::mutex> lk(g_mtx);
    got = g_cv.wait_for(lk, std::chrono::milliseconds(timeoutMs), [] { return g_done; });
}
```

- `mutex`：保证同一时刻只有一个线程读写 `g_ret/g_token...`（回调线程写，主线程读）。
- `condition_variable::wait_for(lock, 时长, 谓词)`：先释放锁并睡眠；被 `notify` 或超时后重新拿锁，再检查谓词。谓词可以防止“虚假唤醒”和“notify 早于 wait”时丢信号。返回值 false 表示超时。
- `lock_guard` / `unique_lock`：RAII，出作用域自动解锁（`unique_lock` 可以被 `wait` 临时解锁，所以 cv 必须配 `unique_lock`）。

和 C# 对照：相当于 `TaskCompletionSource` + `Task.Wait(timeout)`，或者 `ManualResetEventSlim.Wait(timeout)`。

### 4.4 进程间协议：stdout / stderr / 退出码

```cpp
// 日志 → stderr
fprintf(stderr, "[MsdkLoginHelper] %s\n", buf);
fflush(stderr);

// 结果 → stdout，仅一行，带固定前缀
printf("MSDK_RESULT %s\n", line.c_str());
fflush(stdout);

return exitCode;   // 0 成功 / 1 MSDK 返回失败 / 2 超时
```

- 每个进程天生有三个标准流：stdin(0)、stdout(1)、stderr(2)。父进程可以把它们重定向到**管道**来读取。
- 结果和日志分开走两个流，父进程解析结果时不会被日志干扰；再加上 `MSDK_RESULT ` 前缀，即使 MSDK 内部往 stdout 打印杂讯，也能过滤掉。
- **`fflush` 很关键**：stdout 接到管道时是“全缓冲”的，不 flush 的话数据可能一直留在缓冲区；如果进程随后被 `TerminateProcess` 强杀，缓冲区直接丢掉，父进程就收不到结果。
- JSON 是手工拼出来的，所以需要 `JsonEscape` 转义 `"`、`\`、控制字符。

### 4.5 命令行参数

```cpp
int main(int argc, char **argv)
{
    int timeoutMs = 50000;
    for (int i = 1; i + 1 < argc; ++i)
        if (strcmp(argv[i], "--timeout-ms") == 0) timeoutMs = atoi(argv[i + 1]);
```

`argv[0]` 是程序路径，`argv[1..]` 是参数。父进程传 `--timeout-ms 50000`。

### 4.6 看守线程强制退出

```cpp
std::thread([exitCode] {
    std::this_thread::sleep_for(std::chrono::seconds(3));
    TerminateProcess(GetCurrentProcess(), (UINT)exitCode);
}).detach();

MSDKLogin::UnInstall();   // 实测会卡住、永不返回
return exitCode;
```

- `std::thread(lambda).detach()`：开一个后台线程，不再管它。
- `[exitCode]` 是 lambda 的**按值捕获**，线程里拿到的是副本，不依赖 main 的栈。
- `TerminateProcess` 是系统级强杀：不执行析构、不跑 atexit，所以必须先 `fflush` 结果再调用它。
- 为什么不干脆不调 UnInstall？因为它负责正常释放 MSDK 资源（上报、连接），正常情况下应该尽量执行；只是它卡住时要有兜底。

---

## 5. 背景知识 C：C# 进程控制与异步多线程

完整文件：`GoddotApp/scripts/Core/MsdkLoginClient.cs`。

### 5.1 启动子进程并重定向输出

```csharp
var psi = new ProcessStartInfo
{
    FileName = Path.Combine(dir, "MsdkLoginHelper.exe"),
    Arguments = "--timeout-ms 50000",
    WorkingDirectory = dir,              // cwd = msdk/，MSDK 按当前目录找 steam_appid.txt/MSDKConfig.ini
    UseShellExecute = false,             // 必须为 false 才能重定向
    CreateNoWindow = true,               // 不弹黑框
    RedirectStandardOutput = true,
    RedirectStandardError = true,
    StandardOutputEncoding = Encoding.UTF8,
    StandardErrorEncoding = Encoding.UTF8,
};
var p = new Process { StartInfo = psi, EnableRaisingEvents = true };
p.ErrorDataReceived += (_, e) => { if (e.Data != null) MainThreadDispatcher.Log(e.Data); };
p.Start();
p.BeginErrorReadLine();   // stderr：事件模式，后台线程逐行回调
```

| 要点 | 说明 |
|---|---|
| `UseShellExecute=false` | true 时走 ShellExecute（类似双击打开），不能重定向；false 时直接 CreateProcess |
| stdout 和 stderr **都要读** | 管道缓冲区只有几 KB，子进程写满后会**阻塞**；如果父进程只读其中一个，另一个写满就会死锁 |
| `BeginErrorReadLine` | 异步事件模式，回调发生在**线程池线程**上，不是主线程 |
| `WorkingDirectory` | 决定子进程的“当前目录”，也影响 DLL 搜索顺序第 4 项 |

### 5.2 async/await + CancellationToken：带超时读一行

```csharp
using (var cts = new CancellationTokenSource(ReadTimeoutMs))   // 55 秒后自动 Cancel
{
    try
    {
        string line;
        while ((line = await p.StandardOutput.ReadLineAsync(cts.Token)) != null)
        {
            if (!line.StartsWith("MSDK_RESULT ", StringComparison.Ordinal)) continue;
            result = Parse(line.Substring("MSDK_RESULT ".Length));
            break;
        }
    }
    catch (OperationCanceledException) { /* 超时 */ }
}
```

- `async` 方法遇到 `await` 时，如果操作还没完成，就把“后续代码”注册为回调并**让出当前线程**；不阻塞线程，也不占 CPU。
- `CancellationTokenSource(ms)`：构造时就开始计时，时间到自动取消；`ReadLineAsync(token)` 被取消时抛 `OperationCanceledException`。
- `ReadLineAsync` 返回 null 表示 stdout 已关闭（子进程退出了）。
- `.NET 7+` 才有带 token 的 `ReadLineAsync` 重载；本项目是 .NET 8。

### 5.3 Task.Run、Task.WhenAny、单飞（single-flight）

```csharp
private static readonly object _lock = new();
private static Task<Result> _inflight;

private static Task<Result> EnsureInflight()
{
    lock (_lock)
    {
        if (_inflight == null || _inflight.IsCompleted)
            _inflight = Task.Run(RunOnceAsync);   // 丢到线程池执行
        return _inflight;                          // 正在跑就复用同一个 Task
    }
}

public static async Task<Result> GetValidAsync(int waitTimeoutMs)
{
    var cached = _last;
    if (cached is { Ok: true } && DateTime.UtcNow - cached.ObtainedAtUtc < CacheTtl)
        return cached;                             // 缓存命中

    var task = EnsureInflight();
    var done = await Task.WhenAny(task, Task.Delay(waitTimeoutMs));
    return done == task ? task.Result : null;      // 谁先完成算谁
}
```

| 概念 | 说明 |
|---|---|
| `Task` | “一个将来会完成的操作”，可以被多个调用方同时 `await` |
| `Task.Run` | 把委托丢到线程池执行，返回代表它的 Task |
| 单飞 | `Start()` 预热和 `GetValidAsync()` 可能同时来，用同一个 `_inflight` 保证**只启动一个子进程** |
| `lock` | 互斥锁，保护“检查 + 赋值”这一步是原子的，否则两个线程可能都看到 null、各启动一个子进程 |
| `Task.WhenAny` + `Task.Delay` | 经典超时写法：等待超时**不会取消**登录本身，子进程继续跑，结果进入缓存供下次使用 |
| `_ = EnsureInflight();` | 丢弃返回值，“发起但不等待”（fire-and-forget） |
| `task.Result` | 已完成的 Task 取结果不会阻塞；**未完成时调用会阻塞线程**，所以只能在确认完成后用 |

### 5.4 回收子进程

```csharp
if (!p.WaitForExit(ExitGraceMs)) TryKill(p);   // 等 5 秒，不退就强杀
int exitCode = p.HasExited ? p.ExitCode : -999;
p.Dispose();                                    // 释放进程句柄

static void TryKill(Process p)
{
    try { if (p != null && !p.HasExited) p.Kill(entireProcessTree: true); } catch { }
}
```

`WaitForExit(ms)` 是同步阻塞的，但它运行在 `Task.Run` 的线程池线程里，不会卡住游戏主线程。

### 5.5 Job Object：主进程崩溃时子进程也要死

问题：主进程正常退出时会调 `Shutdown()` 杀掉子进程；但如果主进程**崩溃或被任务管理器结束**，`Shutdown()` 根本不会执行，子进程就成了孤儿。

Windows 的 Job Object 可以把一组进程绑在一起：设置 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` 后，**Job 句柄关闭时系统会杀掉 Job 内所有进程**。进程不管怎么死，内核都会关闭它持有的句柄，所以这个机制对崩溃同样有效。

```csharp
_h = CreateJobObject(IntPtr.Zero, null);
var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
info.BasicLimitInformation.LimitFlags = 0x00002000;          // KILL_ON_JOB_CLOSE
SetInformationJobObject(_h, 9 /*ExtendedLimitInformation*/, ref info, (uint)Marshal.SizeOf<...>());
AssignProcessToJobObject(_h, p.Handle);
```

P/Invoke 结构体要点：`[StructLayout(LayoutKind.Sequential)]` 保证字段按声明顺序排布，和 C 结构体一一对应；指针大小的字段用 `UIntPtr`/`IntPtr`，x64 下是 8 字节。

### 5.6 主线程与跨线程日志

Godot 的大部分 API（包括 `GD.Print`）要求在主线程调用。`RunOnceAsync` 运行在线程池，`ErrorDataReceived` 回调也在线程池，所以日志一律走 `MainThreadDispatcher.Log(...)`：先放进队列，主线程 `_Process` 时再取出执行。

已知现象：`MainThreadDispatcher` 挂载得比 `InitializeSteam` 晚，所以最早的“子进程已启动”这一行偶尔会丢。不影响功能，没有修改。

### 5.7 NativeAOT 下的 JSON

NativeAOT 是提前编译成机器码、裁剪掉未用到的代码，`JsonSerializer.Deserialize<T>()` 依赖的反射元数据可能被裁掉。所以这里用 `JsonDocument` 手动取字段：

```csharp
using var doc = JsonDocument.Parse(json);
var r = doc.RootElement;
int ret = r.TryGetProperty("ret", out var v) ? v.GetInt32() : -1;
```

（另一种做法是 source generator：`[JsonSerializable(typeof(Result))]`，字段多的时候更合适。）

---

## 6. 背景知识 D：Steam SDK（Steamworks）的范畴

### 6.1 各层是什么

```
Steam 客户端（steam.exe，常驻）  ← 真正持有登录态、和 Steam 服务器通信
      ▲  IPC（进程间通信）
      │
steam_api64.dll（Steamworks SDK 运行库，Valve 提供）
      ▲  C 接口：SteamAPI_Init / SteamAPI_RunCallbacks / SteamAPI_ISteamUser_xxx ...
      │
 ┌────┴──────────────┬───────────────────────────┐
Facepunch.Steamworks  MSDKSteam.dll（MSDK 的 Steam 渠道插件）
（C# 封装，P/Invoke）  （C++，内部调用 ISteamUser 拿 ticket）
```

- **游戏进程并不直接连接 Steam 服务器**，而是通过 `steam_api64.dll` 和本机的 Steam 客户端进程通信。
- `SteamAPI_Init()` 时，dll 会在本机找到 Steam 客户端并建立连接，得到一个 **HSteamPipe**（管道句柄）和 **HSteamUser**（用户句柄）。
- **AppID** 决定“以哪个游戏的身份”连接。开发期从 cwd 下的 `steam_appid.txt` 读取；从 Steam 正式启动时由客户端注入。这也是子进程 cwd 必须是 `msdk/` 的原因之一。

### 6.2 本项目用到的 Steam 能力

| 能力 | 使用方 | 接口 |
|---|---|---|
| 当前用户 SteamID / 名字 | Facepunch（主进程） | `SteamClient.SteamId` |
| 大厅 Lobby | Facepunch | `SteamMatchmaking.CreateLobbyAsync` |
| 加密票据 | Facepunch | `SteamUser.RequestEncryptedAppTicketAsync` |
| 微交易授权回调 | Facepunch | `SteamUser.OnMicroTxnAuthorizationResponse` |
| WebAPI 票据（给 MSDK 后台验证身份） | MSDK（子进程） | `ISteamUser::GetAuthTicketForWebApi` → 回调 `GetTicketForWebApiResponse_t` |

MSDK 登录的本质：拿到 Steam WebAPI ticket → 发给 MSDK 后台 → 后台向 Steam 验证 → 返回 MSDK 自己的 `openid + token`。之后游戏服务器只认 MSDK 的 openid/token。

### 6.3 回调系统：Callback 与 CallResult

Steam 的异步结果不会直接从函数返回，而是事后通过“回调消息”送回来：

| 类型 | 触发方式 | 例子 |
|---|---|---|
| **Callback**（广播） | Steam 主动推送，所有订阅者都能收到 | `MicroTxnAuthorizationResponse_t`、`GetTicketForWebApiResponse_t` |
| **CallResult**（定向） | 某次调用返回一个 `SteamAPICall_t` 句柄，结果只回给这次调用 | `CreateLobby` → `LobbyCreated_t` |

这些消息都在 **HSteamPipe 的消息队列**里排队，**必须有人去“泵”（pump）这个队列**，回调才会被派发出来。泵的方式有两种：

**① 自动派发（Steamworks 默认 / C++ 常规用法）**

```cpp
SteamAPI_Init();
// 用 STEAM_CALLBACK 宏或 CCallResult 注册回调对象（注册进 dll 内部的全局表）
while (running) {
    SteamAPI_RunCallbacks();   // dll 内部取出队列消息，按全局表派发给已注册的 C++ 对象
}
```

**② 手动派发（Facepunch 用的）**

```csharp
// Facepunch Dispatch.cs（_msdk_smoke/fp252/.../Classes/Dispatch.cs）
SteamAPI_ManualDispatch_Init();                    // 告诉 dll：“消息我自己取，你别自动派发”

SteamAPI_ManualDispatch_RunFrame(pipe);            // 每帧
while (SteamAPI_ManualDispatch_GetNextCallback(pipe, ref msg))   // 逐条取消息
{
    try { ProcessCallback(msg, ...); }             // C# 侧自己按 msg.Type 分发
    finally { SteamAPI_ManualDispatch_FreeLastCallback(pipe); }
}
```

CallResult 在手动模式下的取法：收到 `SteamAPICallCompleted_t` 通知后，再调用 `ISteamUtils::GetAPICallResult(call, buffer, size, type, ref failed)` 把结果拷出来（Facepunch `CallResult.cs:59`）。

> 为什么 Facepunch 要用手动模式？因为自动模式的回调对象是 C++ 对象（带虚函数表），C# 很难安全地伪造；手动模式下只需要从队列里取出“类型号 + 数据指针”，纯 C 接口，P/Invoke 友好。

---

## 7. 背景知识 E：为什么同进程会冲突、跨进程就好了

### 7.1 先分清：线程 vs 进程

| | 线程 | 进程 |
|---|---|---|
| 内存 | **同一进程的线程共享全部内存** | 每个进程独立的虚拟地址空间 |
| 加载的 DLL | 共享：一个进程里同名 DLL **只加载一份** | 各自加载各自的一份 |
| DLL 的全局变量 | 只有一份，所有线程看到的是同一个 | 每个进程一份，互不可见 |

`steam_api64.dll` 内部有大量**进程级全局状态**：是否已 Init、HSteamPipe、派发模式（自动/手动）、已注册的回调表、消息队列……所以：

- MSDK 和 Facepunch 在同一进程里，**无论各自开了多少线程**，用的都是同一份 dll、同一份全局状态 → 会冲突。
- 拆成两个进程后，系统为子进程**重新加载一份** `steam_api64.dll`，全局状态从零开始；两个进程各自 Init、各自拿到自己的 pipe，就像本机同时开了两个 Steam 程序 → 互不干扰。

### 7.2 实测现象

| 顺序 | 现象 |
|---|---|
| MSDK 先 Init，Facepunch 后 Init | MSDK 登录正常；Facepunch 的 CreateLobby 等 CallResult / Callback **全部挂起，不返回** |
| Facepunch 先 Init，MSDK 后 Init | Facepunch 正常；MSDK 登录 **retCode=6（GetAuthTicketForWebApi timeout）** |
| 两个进程各自 Init（本方案） | 12/12 轮 Lobby 正常 + EncryptedAppTicket 正常 + MSDK ret=0 |

### 7.3 机制解释

> 说明：Facepunch 部分有源码依据；MSDK 是闭源的，其内部派发方式是**根据现象推断**。

1. **一个 pipe 的消息只能被取走一次。** 队列里的回调消息，谁先取走就归谁；取走后要么派发给自己的回调表，要么丢弃。两个消费者泵同一个队列，必然互相抢消息。
2. **派发模式是进程级全局开关。** `SteamAPI_ManualDispatch_Init()` 把整个进程切到手动模式。切换之后 `SteamAPI_RunCallbacks()` 那一套自动派发对 MSDK 注册的 C++ 回调对象就不起作用了（或者被 Facepunch 的 `GetNextCallback` 抢先取走，Facepunch 不认识这个类型号，直接丢掉）。
   → 对应“Facepunch 先 Init → MSDK 等不到 `GetTicketForWebApiResponse_t` → 超时 retCode=6”。
3. **反过来，MSDK 先 Init。** 推断 MSDK 用的是自动派发（在自己的线程里 `RunCallbacks`），消息被 MSDK 那一侧消费掉；Facepunch 再 Init 时，`SteamAPI_Init` 已经初始化过、全局状态被占用，Facepunch 手动泵的 pipe 上收不到属于它的结果（或者结果被对方先吞了）。
   → 对应“Facepunch 的 CallResult 永远不返回”。
4. **多线程本身不是根因，反而让情况更糟。** 即使两边在不同线程泵，操作的仍然是同一个全局队列；同时还多了竞态，结果时好时坏。Valve 文档也要求回调派发在同一时刻只能由一个调用方进行。

所以：**只要两套派发逻辑共用一份 `steam_api64.dll` 全局状态，就无解**。要么改其中一方的源码（MSDK 闭源，改不了；改 Facepunch 又得同时适配两种派发，风险高），要么物理隔离——拆进程，成本最低。

### 7.4 拆进程的代价

| 代价 | 本方案的处理 |
|---|---|
| 登录多花一次进程启动 + Init 的时间（实测总计约 4~6 秒） | Steam Init 成功后就预热；结果缓存 20 分钟，重连复用 |
| 子进程退出后 MSDK 不再自动刷新 token | 缓存 TTL（20 分钟）短于 `MSDK_REFRESH_INTERVAL`（1800 秒），过期就重新拉起子进程 |
| 进程间通信、生命周期管理 | stdout 一行协议 + 退出码 + Job Object |
| 包里多一份 `steam_api64.dll` 和一个 exe | `build_godot.py` 负责拷贝并校验 |

---

## 8. 打包与排错速查

**打包必需（`build_output/msdk/`）**：`MsdkLoginHelper.exe`、`MSDKCore.dll`、`MSDKSteam.dll`、`MSDKChannel.dll`、`steam_api64.dll`、`steam_appid.txt`、`MSDKConfig.ini`、`MSDKRetMsg.json`、`cacert.pem` 以及 curl/ssl 依赖。用户机需要 VC++ 2015-2022 x64 运行库（`/MD` 的代价）。

**git 注意**：`.gitignore` 的 `*.exe` 会忽略 helper，需要加 `!msdk/MsdkLoginHelper.exe` 或用 `git add -f`；修改源码后用 `native/MsdkLoginHelper/build.bat` 重新编译。

**手动验证子进程**：

```powershell
cd GoddotApp\msdk
.\MsdkLoginHelper.exe --timeout-ms 50000
# 期望：stderr 若干 [MsdkLoginHelper] 行，stdout 一行 MSDK_RESULT {"ret":0,...}
echo $LASTEXITCODE   # 0
```

| 现象 | 优先排查 |
|---|---|
| 弹窗“找不到 xxx.dll” | msdk/ 文件是否齐全；VC++ 运行库是否安装 |
| ret=6 超时 | Steam 客户端是否在线；`steam_appid.txt` 的 appid 是否正确；是否误把 MSDK 加载进了主进程 |
| `helper missing` | 包里有没有 `msdk/MsdkLoginHelper.exe`（`ResolveMsdkDir` 依次找 exe 同级 msdk/ 和 res://msdk） |
| 主进程 Facepunch 回调失效 | 主进程目录里是否残留 MSDK*.dll / msdk_bridge.dll 并被加载 |
| appid 不一致 | `config.json` 为 4981990，`msdk/steam_appid.txt`、`MSDKConfig.ini` 为 4220280，需与发行配置对齐 |

---

## 9. 已知缺口（见实施结果文档）

- 子进程登录失败**没有冷却**：下一次 `GetValidAsync` 会立刻重新拉起子进程。
- 没有“服务端鉴权失败 → 清缓存重新取 token”的逻辑，需要服务端提供明确的错误码。
- 登录阶段最多 3 次，用完即放弃；运行期断线重连按退避无限重试，每次复用缓存，或在缓存过期后重新拉起子进程。

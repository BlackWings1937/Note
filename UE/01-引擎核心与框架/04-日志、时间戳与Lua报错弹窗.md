# 1.4 日志、时间戳与Lua报错弹窗

> 本节从“可观测性”角度整理两条互补的排障通道：引擎与 Lua 日志的时间戳对齐，以及 Lua 运行期错误的红屏弹窗与堆栈收集。

## 背景

排查线上或编辑器内的问题，通常需要同时看两类信息：

- **日志**：引擎 Output Log、`Saved/Logs/*.log`、Lua 侧 `LuaTrace.log`，用于还原事件发生的时间顺序；
- **错误现场**：Lua 报错时的错误摘要、完整堆栈和可复制文本，用于定位具体脚本与调用链。

项目曾遇到一个典型问题：引擎日志行首时间比本机慢 8 小时，而 `LuaTrace.log` 的时间正确。两条日志通道无法直接按时间对齐，排查跨引擎/Lua 的时序问题时非常困难。与此同时，Lua 错误默认会自动弹出红屏面板，如果不知道它的触发条件和关闭方式，也容易在开发期造成干扰。

本节把这两部分放在“可观测性”下统一说明。

## 引擎日志时间戳

### 问题现象

引擎输出的日志，包括 Output Log 窗口和 `Saved/Logs/*.log` 文件，行首时间戳形如：

```text
[2026.08.31-07.00.00:123]
```

该时间比本机时间慢 8 小时，而 `Saved/LuaTrace.log` 的时间是正确的。

### 原因：两条通道取时口径不同

| 通道 | 实现 | 取时方式 |
|---|---|---|
| `LuaTrace.log` | `Content/Script/Core/Log/FileTrace.lua` 第 116 行使用 `os.date("[%H:%M:%S] ")` | 本机本地时间 |
| 引擎日志 | `FOutputDeviceHelper::AppendFormatLogLine()` 拼行首，受 CVar `log.Timestamp` 控制 | UE5 起默认值为 1，即 UTC |

所以不是系统时钟错误，而是引擎默认打印 UTC 时间。UTC 与本地时间相差一个时区，项目环境中表现为慢 8 小时。

### 修改方法

在 `Config/DefaultEngine.ini` 末尾添加：

```ini
; ============================================================
; 日志行首时间戳改回本地时间（引擎 UE5 默认 log.Timestamp=1 即 UTC，
; 与本地时间相差一个时区，导致和 LuaTrace.log 的 os.date 本地时间对不上）
; 取值：None / UTC / SinceStart / Local / Timecode
; ============================================================
[LogFiles]
LogTimes=Local
```

注意：

- 修改后必须重启编辑器或客户端才生效；
- 配置在启动时读取，不会热加载；
- 配置随 git 提交，全团队生效，不需要每个人单独设置。

### LogTimes 取值

| 取值 | 行首格式 | 说明 |
|---|---|---|
| `None` | 无时间戳 | 不打印时间 |
| `UTC` | `[2015.11.25-21.28.50:803][376]` | UTC 时间 + 帧号，UE5 默认 |
| `SinceStart` | `[0130.29][420]` | 距进程启动的秒数 |
| `Local` | `[2017.08.04-17.59.50:803][420]` | 本地时间 + 帧号，项目使用 |
| `Timecode` | `[17:59:50:18][420]` | 引擎 timecode |

### 临时覆盖方式

以下方式的优先级高于 ini，适合个人临时切换：

**命令行参数**：

- `-LOCALLOGTIMES`：本地时间；
- `-UTCLOGTIMES` 或 `-LOGTIMES`：UTC；
- `-NOLOGTIMES`：不打印时间；
- `-LOGTIMESINCESTART`：距启动秒数。

**运行时控制台**：

```text
log.Timestamp 3
```

该命令立即生效，不需要重启。取值与序号对应：

| 序号 | 取值 |
|---|---|
| 0 | None |
| 1 | UTC |
| 2 | SinceStart |
| 3 | Local |
| 4 | Timecode |

### 验证

重启后检查 `Saved/Logs/GoldenCity.log` 行首时间戳是否与本机时间一致；也可以在控制台执行 `log.Timestamp 3`，观察 Output Log 窗口中新日志的时间变化。

### 引擎源码位置

项目自带引擎源码位于 `UnrealEngine/Engine/Source/`：

| 位置 | 作用 |
|---|---|
| `Runtime/Core/Private/Misc/OutputDeviceHelper.cpp` → `FOutputDeviceHelper::AppendFormatLogLine()` | 拼接行首时间。UTC 分支取 `FDateTime::UtcNow()`，Local 分支取 `FDateTime::Now()` |
| `Runtime/Launch/Private/LaunchEngineLoop.cpp` → `log.Timestamp` | CVar 定义与默认值，默认 1=UTC |
| `Runtime/Launch/Private/LaunchEngineLoop.cpp` → `CheckForPrintTimesOverride()` | 解析 `GEngineIni` 的 `[LogFiles] LogTimes` 和命令行参数 |
| `Runtime/Core/Private/Misc/CoreGlobals.cpp` → `GPrintLogTimes` | 保存当前日志时间模式 |

## Lua 报错弹窗

### 面板结构

Lua 运行期发生错误时，系统会自动弹出红屏面板 `ErrorOverlayPanel`。面板从上到下分为：

| 区域 | 内容 | 行为 |
|---|---|---|
| 标题栏 | `Lua Error`、错误计数、关闭按钮 | 计数格式为 `当前选中序号 / 总错误数`，无错误时显示 `No Errors` |
| Tab 栏 | 每条报错一个 Tab，格式 `#序号 时间` | 选中项红色高亮；支持水平滚动；默认选中最新一条 |
| 错误摘要 | 当前错误的第一行描述 | 红色字体，自动换行 |
| 堆栈详情 | 完整 traceback | 灰白色字体，包含文件路径、行号、函数名；可上下滚动 |
| 可复制文本框 | `[时间] 错误摘要` + 完整堆栈 | 只读多行文本，可全选复制 |
| 底部操作栏 | `Clear All` | 清空所有已收集的错误记录 |

记录规则：

- 所有收集到的 Lua 报错以 Tab 形式排列；
- 最多保留 **50 条**；
- 超出上限后自动淘汰最早的记录；
- `Clear All` 会同时清空 Tab 栏和内容区；
- 清空后如果再次报错，面板会重新弹出。

### 报错触发流程

报错来源有两条：

1. Lua 侧 `xpcall` 捕获，交给 `_G.ErrorHandler`，再调用 `Logger.LogError`（带堆栈）；
2. C++ 侧 UnLua 捕获，调用 `ReportLuaCallError`。

两条路径最终都进入 `LuaErrorHandle:Push()`，由 `Logger._TryShowOverlay()` 决定是否弹窗。

```mermaid
flowchart TD
    E["Lua 运行期错误"] --> X["xpcall 捕获"]
    E --> C["C++ UnLua 捕获<br/>ReportLuaCallError"]
    X --> L["Logger.LogError<br/>带堆栈"]
    C --> L
    L --> P["LuaErrorHandle:Push()"]
    P --> T["Logger._TryShowOverlay()"]
    T --> Q{"EnableErrorOverlay == true ?"}
    Q -->|"是"| O["打开或刷新 ErrorOverlayPanel"]
    Q -->|"否"| N["仅记录日志，不弹窗"]
```

### 关闭自动弹窗

默认情况下，每次 `Logger.LogError` 都会自动打开或刷新 `ErrorOverlayPanel`。如果不希望开发期自动弹窗，可以在 `StartUp/Env/APPEnvParams.lua` 中修改环境参数：

```lua
EnvValue.Define("EnableErrorOverlay", true, tag, false)
```

改为：

```lua
EnvValue.Define("EnableErrorOverlay", false, tag, false)
```

关闭自动弹窗后：

- Lua 报错仍会正常打印到 Output Log；
- 错误仍会上报到 CrashSight；
- 错误仍会被 `LuaErrorHandle` 收集；
- 可以通过 `Logger.GetErrorHandle()` 获取收集到的错误；
- 需要查看时，可以手动调用 `_GDC.Logger.ShowErrorOverlay()` 打开面板；
- 只是不再自动弹出红屏面板。

### 报错信息的复制与流转

可复制文本框的内容格式为：

```text
[14:30:12] attempt to index a nil value 'xxx'
Script/System/Guide/BP_Guide.lua:42: in function 'OnClickBtn'
Script/Core/UI/UIManager.lua:128: in function 'OpenWindow'
...
```

排查时可以：

1. 在 Tab 栏切换到对应时间的错误；
2. 对照错误摘要和堆栈详情；
3. 用 `Ctrl+A` / `Ctrl+C` 复制完整文本；
4. 粘贴到聊天工具或 Issue 中，保留时间与完整调用链。

## 可观测性的配合方式

两条通道各自解决不同问题：

- 时间戳统一后，引擎日志、Lua 日志、报错时间可以放在同一条时间线上；
- 报错弹窗提供“错误发生时的现场”，日志提供“错误发生前后的上下文”；
- 例如场景切换崩溃，可以先用 `SCENE_WILL_CHANGE` 相关日志确认清理时序，再用报错堆栈定位具体 Lua 文件；
- 场景切换清理方法要求打印清理数量，这类日志也依赖统一时间戳才能与引擎日志对齐，参见 [1.5 场景切换与对象池清理](05-场景切换与对象池清理.md)。

## 踩坑排查

### 坑一：修改 ini 后没有重启

`[LogFiles] LogTimes` 只在启动时读取，改完必须重启编辑器或客户端。运行中修改 ini 不会改变当前进程的日志时间。

### 坑二：以为时钟或时区配置有问题

引擎日志慢 8 小时不一定是系统时钟错误。先确认 `log.Timestamp` 是否为默认的 1（UTC），再检查 `[LogFiles] LogTimes` 是否被其他配置覆盖。

### 坑三：命令行覆盖了 ini

命令行参数的优先级高于 ini。如果启动参数里带了 `-UTCLOGTIMES` 或 `-LOGTIMES`，即使 ini 写了 `Local`，日志仍会按 UTC 输出。排查时先检查启动命令。

### 坑四：控制台取值与 ini 取值混淆

ini 使用字符串（`None` / `UTC` / `SinceStart` / `Local` / `Timecode`），控制台使用数字 0 到 4。两者语义对应，但写法不同。

### 坑五：关闭弹窗后以为错误被忽略

`EnableErrorOverlay=false` 只关闭自动弹窗，不影响日志、CrashSight 上报和 `LuaErrorHandle` 收集。需要查看时仍可调用 `ShowErrorOverlay()`。

### 坑六：把普通信息打成 LogError

由于 `Logger.LogError` 会触发自动弹窗，非错误级别的信息不应使用 `LogError`。否则开发期会被大量无意义的红屏打断，也会污染错误收集列表。

### 坑七：Clear All 后以为错误记录永久消失

`Clear All` 清空的是当前面板中的记录；如果之后再次报错，面板会重新弹出并收集新错误。需要保留现场时，先复制文本再清空。

### 坑八：忽略 50 条上限

报错数量超过 50 条后，最早的记录会被淘汰。排查长时间运行的问题时，应及时导出或复制关键错误，避免被后续错误覆盖。

## 检查清单

- [ ] `Config/DefaultEngine.ini` 中配置了 `[LogFiles] LogTimes=Local`。
- [ ] 修改日志配置后已重启进程。
- [ ] 启动命令行没有覆盖 ini 的时间设置。
- [ ] 知道控制台 `log.Timestamp` 的 0 到 4 取值含义。
- [ ] 引擎日志与 `LuaTrace.log` 的时间可以对齐。
- [ ] 知道 `ErrorOverlayPanel` 的标题、Tab、摘要、堆栈、复制框和 `Clear All` 各自作用。
- [ ] 知道报错最多保留 50 条，且默认选中最新一条。
- [ ] 需要关闭自动弹窗时，修改 `EnableErrorOverlay`。
- [ ] 关闭弹窗后仍知道如何通过 `GetErrorHandle()` / `ShowErrorOverlay()` 查看错误。
- [ ] 非错误信息没有使用 `Logger.LogError`。

## 相关章节

- [1.5 场景切换与对象池清理](05-场景切换与对象池清理.md)：清理日志与场景切换时序的配合。
- [Widget 生命周期与切场景管理](../03-UMG与Slate基础/02-Widget生命周期与切场景管理.md)：错误弹窗作为 UMG 面板的创建与显示时机。

## 来源

- `UE-引擎日志中的时间戳.md`：问题现象、两条日志通道差异、`DefaultEngine.ini` 修改、`LogTimes` 取值表、命令行与控制台覆盖方式、验证方法、引擎源码位置。
- `lua爆红弹窗.txt`：ErrorOverlayPanel 面板结构、各区域说明、50 条记录上限、自动触发流程、`EnableErrorOverlay` 关闭方式、手动查看接口。

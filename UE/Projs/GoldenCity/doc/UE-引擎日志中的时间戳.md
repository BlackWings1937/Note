# 引擎日志时间戳改为本地时间

## 问题现象

引擎输出的日志（Output Log 窗口、`Saved/Logs/*.log` 文件）行首时间戳 `[2026.08.31-07.00.00:123]` 比本机时间慢 8 小时，而 `Saved/LuaTrace.log` 的时间是对的。

## 原因

两条日志通道取时间的口径不同：

- **LuaTrace.log**：`Content/Script/Core/Log/FileTrace.lua` 第 116 行用 `os.date("[%H:%M:%S] ")` 拼前缀，取**本机本地时间**。
- **引擎日志**：由引擎 `FOutputDeviceHelper::AppendFormatLogLine()` 拼行首，时间模式受 CVar `log.Timestamp` 控制。**UE5 起默认值 = 1（UTC）**，即取 `FDateTime::UtcNow()`，与本地时间相差一个时区。

所以不是时钟坏了，是引擎默认打 UTC 时间。

## 修改方法（已在本项目生效）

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

改完**重启编辑器/客户端**生效（配置在启动时读取，不会热加载）。全团队随 git 提交生效，无需各自配置。

## LogTimes 取值对照表

| 取值 | 行首格式 | 说明 |
|---|---|---|
| `None` | （无时间戳） | 不打印时间 |
| `UTC` | `[2015.11.25-21.28.50:803][376]` | UTC 时间 + 帧号（UE5 默认） |
| `SinceStart` | `[0130.29][420]` | 距进程启动的秒数 |
| `Local` | `[2017.08.04-17.59.50:803][420]` | 本地时间 + 帧号（本项目使用） |
| `Timecode` | `[17:59:50:18][420]` | 引擎 timecode |

## 其它覆盖方式（临时用）

优先级高于 ini，适合个人临时切换：

1. **命令行参数**（启动时加）：
   - `-LOCALLOGTIMES` → 本地时间
   - `-UTCLOGTIMES` / `-LOGTIMES` → UTC
   - `-NOLOGTIMES` → 不打印时间
   - `-LOGTIMESINCESTART` → 距启动秒数
2. **运行时控制台**（立即生效，不用重启）：
   ```
   log.Timestamp 3
   ```
   取值同上表对应序号：0=None 1=UTC 2=SinceStart 3=Local 4=Timecode

## 验证

重启后看 `Saved/Logs/GoldenCity.log` 行首时间戳是否与本机时间一致；或直接在控制台执行 `log.Timestamp 3` 观察 Output Log 窗口新日志的时间变化。

## 引擎原理（源码位置，备查）

项目自带引擎源码：`UnrealEngine/Engine/Source/`

- 时间字符串拼接：`Runtime/Core/Private/Misc/OutputDeviceHelper.cpp` → `FOutputDeviceHelper::AppendFormatLogLine()`（UTC 分支取 `FDateTime::UtcNow()`，Local 分支取 `FDateTime::Now()`）
- CVar 定义与默认值：`Runtime/Launch/Private/LaunchEngineLoop.cpp` → `log.Timestamp`（默认 1=UTC）
- ini / 命令行覆盖解析：同文件 `CheckForPrintTimesOverride()`（读 `GEngineIni` 的 `[LogFiles] LogTimes` 和各命令行参数）
- 全局变量：`Runtime/Core/Private/Misc/CoreGlobals.cpp` → `GPrintLogTimes`

理解。结合现有架构，“拉起 Godot”并不是启动一个新进程，而是把后台隐藏的 Godot 主窗口重新显示出来。

当前缺口在于：`AppLifecycleManager` 检测到 UE 退出后，无条件进入 `StandaloneMode`：

```331:355:f:/UEProj/GDC/GoldenCityDevelop/GoddotApp/scripts/Core/AppLifecycleManager.cs
private void OnUeProcessExited(object sender, EventArgs e)
{
    var exitedProcess = sender as Process;
    lock (_procLock)
    {
        if (exitedProcess == null || !ReferenceEquals(_ueProcess, exitedProcess))
        {
            return;
        }

        _ueProcess = null;
        exitedProcess.Exited -= OnUeProcessExited;
        exitedProcess.Dispose();
    }

    if (Volatile.Read(ref _isShuttingDown) != 0)
    {
        return;
    }

    MainThreadDispatcher.Log("[Lifecycle] 检测到 UE 进程退出 (Process.Exited)，切换独立保活模式");
    SetState(AppState.StandaloneMode);
}
```

但没有根据熔炉等级决定 Godot 是继续运行还是退出。

## 实施方案

### 1. 完善 `CompanionRule`

增加统一的等级重载：

- `CompanionRule.IsUnlocked(int smelterLevel)`
- 原有 `IsUnlocked(LoginRsp)` 转调该方法

这样登录、窗口显隐、UE 退出策略都不会各自重复写：

```csharp
level >= CompanionRule.UnlockLevel
```

### 2. 为托管 UE 增加“意外退出”事件

在 `AppLifecycleManager` 增加主线程事件，例如：

```csharp
public event Action ManagedUeProcessExited;
```

只在受 Godot 托管的 UE 被用户关闭、任务管理器结束或自身崩溃时触发。

以下情况不触发退出策略：

- Godot 自身正在关闭；
- Godot 主动调用 `KillUeProcess()`；
- 单纯 WebSocket 闪断；
- 旧进程的延迟 `Exited` 回调。

这可以避免网络波动误杀 Godot。

### 3. 在 `CompanionVisibilityManager` 执行业务判断

该 Manager 已经持续维护最新熔炉等级：

```30:34:f:/UEProj/GDC/GoldenCityDevelop/GoddotApp/scripts/GameLogic/CompanionVisibilityManager.cs
// 大熔炉当前等级（取所有大熔炉建筑中的最大值）。
private int _smelterLevel;

// 是否已至少决策过一次（用于首次强制下发一次显隐）。
private bool _applied;
```

它将订阅 UE 退出事件，并执行：

- `_smelterLevel >= CompanionRule.UnlockLevel`
  - 保持 Godot 运行；
  - 调用 `WindowManager.SetCompanionVisible(true)`，显示 Godot 和任务栏入口；
  - 保持 `StandaloneMode`，由 Godot 接管保活。
- `_smelterLevel < CompanionRule.UnlockLevel`
  - 记录退出原因；
  - 调用 `Root.GetTree().Quit()`；
  - Godot 正常执行 `_ExitTree()` 和基础设施清理。

`Dispose()` 中同步解除事件订阅，避免悬挂回调。

### 4. 处理回包与进程退出竞态

UE 被结束时，最后一条建筑升级回包可能还在主线程队列中。退出策略会延迟到主线程的 deferred 阶段执行，让已经收到的建筑等级更新先落地，再读取 `_smelterLevel`，降低“实际已达标但本地仍使用旧等级”的误判风险。

## 最终行为

```mermaid
flowchart TD
    A[检测到受托管 UE 进程退出] --> B[等待已到达的等级回包处理完成]
    B --> C{大熔炉等级 >= UnlockLevel?}
    C -->|是| D[显示 Godot 主窗口和任务栏入口]
    D --> E[进入 StandaloneMode 独立保活]
    C -->|否| F[退出 Godot 进程]
```

验证场景：

1. 熔炉等级 `< 3`，用户结束 UE：Godot 同步退出。
2. 熔炉等级 `>= 3`，用户结束 UE：Godot 显示并独立保活。
3. WebSocket 临时断开但 UE 仍运行：不会退出 Godot。
4. 用户正常退出 Godot：仍通过 Windows Job 结束 UE，不触发反向退出策略。
5. Debug 手动启动、未由 Godot 托管的 UE：仍只能通过 WebSocket 感知，不执行同步杀 Godot策略，避免编辑器断连误杀。

当前处于 Ask 模式，无法直接修改文件。方案如无调整，请切换到 Craft 模式，我再实施并进行诊断检查。
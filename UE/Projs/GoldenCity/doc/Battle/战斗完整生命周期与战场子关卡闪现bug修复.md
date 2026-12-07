# 战斗完整生命周期与战场子关卡闪现 Bug 修复

## 概述

本文档梳理了 GoldenCity 项目中战斗系统的完整生命周期流程（开始→准备→战斗→结算→恢复），并详细记录了「战场子关卡提前闪现」Bug 的根因分析与修复方案。

---

## 一、战斗状态机

战斗系统使用 **5 状态** 状态机管理整个生命周期，定义于 `BattleConst.lua`：

```lua
BattleConst.BattleState = {
    Idle         = 0,  -- 未开始
    LoadingLevel = 1,  -- 加载战斗子关卡中
    Preparing    = 2,  -- 准备中（生成单位、配置场景）
    Fighting     = 3,  -- 战斗中
    Ending       = 4,  -- 结算中（清理、恢复）
}
```

---

## 二、战斗完整生命周期流程

### 2.1 总览流程图

```mermaid
sequenceDiagram
    participant GM as GM/触发入口
    participant BM as BattleManager
    participant LS as LevelStreaming
    participant UI as UIManager
    participant W as World

    Note over BM: State: Idle

    GM->>BM: StartBattle(levelId, incidentId)
    activate BM
    BM->>BM: _SetState(LoadingLevel)
    BM->>BM: _LoadBattleLevel()
    Note over BM: Step A - 加载战场子关卡

    BM->>LS: SetShouldBeLoaded(true)
    BM->>LS: SetShouldBeVisible(false) 🔑
    Note over LS: 异步加载 Sub_Battle，但先不显示

    loop 每 0.05s 轮询
        BM->>LS: IsLevelLoaded()?
    end

    LS-->>BM: Level Loaded ✓
    BM->>BM: _OnBattleLevelLoaded()
    Note over BM: Step B - 关卡加载回调

    BM->>BM: _SetState(Preparing)
    BM->>UI: OpenWindow("BP_Map")
    Note over UI: 云雾UI覆盖全屏，遮挡场景

    BM->>BM: AddTimer(prepareDelay=1s)
    Note over BM: Step C - 等待1s确保UI遮住画面

    BM->>BM: _ExecuteBattlePrepare()
    Note over BM: Step D - 执行战斗准备

    rect rgb(255, 240, 240)
        Note over BM: === 🔴 Bug 发生位置 ===
        BM->>BM: _LockSkyTime()
        BM->>BM: _MakeBattleLevelVisible() 🔑 修复后加入
        Note over LS: 此时云雾UI已全屏遮挡
        Note over LS: SetShouldBeVisible(true) 安全！
        BM->>BM: _PreloadBattleAssets()
        BM->>BM: _LowerBattleShadow()
        BM->>BM: _HideManagementActors()
        BM->>BM: _SpawnLord() / _SpawnAllies() / 波次系统
        BM->>BM: _LockCamera() / _SwitchToBattleInput()
    end

    BM->>BM: _PlayBattleCinematicUI()
    Note over BM: Step E - 过场动画渲染

    BM->>BM: AddTimer(remaining=4s)
    Note over BM: 云雾持续显示 5s 总时长

    BM->>UI: CloseWindow("BP_Map")
    Note over UI: 云雾散去！战斗场景自然呈现 ✨

    BM->>BM: _SetState(Fighting)
    BM->>BM: BattleLODManager:Start()
    Note over BM: Step F - 战斗正式开始！

    deactivate BM

    Note over BM,GM: ═══ 战斗中：OnUpdate → TickCameraFollow → _CheckWinLose ═══

    rect rgb(240, 255, 240)
        Note over BM: === 胜负判定触发 ===
        BM->>BM: _CheckWinLose() → _EnterEnding(isWin)
        Note over BM: Step G - 结算阶段
        BM->>BM: _SetState(Ending)
        BM->>BM: _StopAllBattleAI()
        BM->>BM: _RemoveBattleInput()
        BM->>BM: _PlayCheerForActors()
        BM->>BM: AddTimer(endingDelay=5s)
    end

    BM->>BM: _FinishEnding()
    Note over BM: Step H - 清理恢复

    BM->>BM: _ForceCleanup()
    rect rgb(240, 240, 255)
        Note over BM: === 清理流程 ===
        BM->>BM: BattleLODManager:Stop()
        BM->>BM: 清理所有定时器
        BM->>BM: _DestroyAllBattleUnits()
        BM->>BM: _DestroyAllBattleBuildings()
        BM->>LS: _UnloadBattleLevel()
        Note over LS: SetShouldBeVisible(false) + SetShouldBeLoaded(false)
        BM->>BM: _ShowManagementActors()
        BM->>BM: _ShowMainPageUI()
        BM->>BM: _UnlockCamera()
        BM->>BM: _UnlockSkyTime()
        BM->>BM: _RestoreBattleShadow()
        BM->>BM: _RestoreNormalInput()
    end

    BM->>BM: _SetState(Idle)
    Note over BM: 回到经营模式 ✨
```

### 2.2 各阶段详细说明

| 阶段 | 状态 | 入口方法 | 主要工作 |
|------|------|----------|----------|
| **A. 加载战场** | `LoadingLevel` | `_LoadBattleLevel()` | 异步加载 `Sub_Battle` 子关卡，每 0.05s 轮询 `IsLevelLoaded()`，最多等 30s |
| **B. 关卡回调** | `LoadingLevel→Preparing` | `_OnBattleLevelLoaded()` | 打开 `BP_Map` 云雾 UI + 启动 1s 延迟定时器 |
| **C. 等待遮挡** | `Preparing` | (Timer) | 等待 `prepareDelay=1.0s`，确保云雾 UI 完全覆盖屏幕 |
| **D. 战斗准备** | `Preparing` | `_ExecuteBattlePrepare()` | 隐藏主城角色 → 设置战场可见 → 预加载资源 → 生成战斗单位 → 锁定镜头/输入 |
| **E. 过场动画** | `Preparing` | `_PlayBattleCinematicUI()` | 等待剩余 `4s`（总 `duration=5s` - `prepareDelay=1s`），云雾 UI 播放过场效果 |
| **F. 战斗开始** | `Preparing→Fighting` | (Timer 回调) | 关闭 `BP_Map` → `_SetState(Fighting)` → 启动 LOD |
| **G. 胜负结算** | `Fighting→Ending` | `_EnterEnding()` | 停 AI → 禁输入 → 播庆祝动画 → 延迟 5s |
| **H. 清理恢复** | `Ending→Idle` | `_FinishEnding()→_ForceCleanup()` | 销毁单位 → 卸载关卡 → 恢复角色/UI/镜头/输入 |

---

## 三、Bug：战场子关卡提前闪现

### 3.1 问题现象

战斗开始时，玩家会看到 **战场场景一帧闪现**，虽然很快被 `BP_Map` 云雾 UI 遮住，但仍造成了视觉跳变。

### 3.2 根因分析

#### 时序图（修复前 ❌）

```mermaid
sequenceDiagram
    participant BM as BattleManager
    participant LS as LevelStreaming (Sub_Battle)
    participant UI as BP_Map 云雾UI

    BM->>LS: _LoadBattleLevel()
    BM->>LS: SetShouldBeLoaded(true)
    BM->>LS: SetShouldBeVisible(true) ❌ 立即可见！
    
    Note over LS: 战场场景开始渲染到屏幕

    LS-->>BM: IsLevelLoaded() = true
    BM->>BM: _OnBattleLevelLoaded()
    
    Note over BM: "先打开云雾UI..."
    BM->>UI: OpenWindow("BP_Map")

    rect rgb(255, 200, 200)
        Note over LS,UI: ⚠️ 时间窗口：战场已可见但云雾还没遮住！
        Note over LS: 玩家看到了战场场景
        Note over UI: 云雾 UI 正打开（有延迟）
    end

    UI-->>BM: BP_Map 已完全覆盖
    Note over UI: 现在才遮住，但玩家已经看到了战场
```

**根因**：`_LoadBattleLevel()` 中在 `SetShouldBeLoaded(true)` 之后立即 `SetShouldBeVisible(true)`。战斗子关卡加载完成后会立刻渲染到画面，而此时 `BP_Map` 云雾 UI 尚未打开（打开动作在 `_OnBattleLevelLoaded` 回调中才执行）。

#### 关键证据代码（修复前）

```lua
-- 文件: BattleManager.lua, 第 ~817 行
-- 修复前代码
function BattleManager:_LoadBattleLevel()
    -- ...
    streamingLevel:SetShouldBeLoaded(true)
    streamingLevel:SetShouldBeVisible(true)  -- ❌ 过早设为可见！
    -- ...
    -- 轮询加载完成后回调 _OnBattleLevelLoaded()
    -- _OnBattleLevelLoaded 中才 OpenWindow("BP_Map")
end
```

### 3.3 修复方案

**核心理念**：将「设为可见」推迟到「云雾 UI 已完全覆盖屏幕后」。

#### 修改 1：`_LoadBattleLevel()` — 加载但不显示

```lua
-- 修复后代码
function BattleManager:_LoadBattleLevel()
    -- ...
    -- 先加载子关卡但暂不显示，等云雾UI覆盖屏幕后再设为可见
    streamingLevel:SetShouldBeLoaded(true)
    streamingLevel:SetShouldBeVisible(false)  -- ✅ 暂时隐藏！
    -- ...
end
```

#### 修改 2：新增 `_MakeBattleLevelVisible()` 方法

```lua
--- 使战斗子关卡可见（在云雾UI完全遮盖屏幕后调用）
function BattleManager:_MakeBattleLevelVisible()
    local levelName = BattleConst.LevelStreaming.BattleLevelName
    local streamingLevel = self:_GetStreamingLevel(levelName)
    if streamingLevel and streamingLevel:IsLevelLoaded() then
        streamingLevel:SetShouldBeVisible(true)
        _GDC.Logger.Log(TAG, "_MakeBattleLevelVisible → 战斗子关卡已设为可见:", levelName)
    else
        _GDC.Logger.LogWarning(TAG, "_MakeBattleLevelVisible → 战斗子关卡未加载或不存在:", levelName)
    end
end
```

#### 修改 3：`_ExecuteBattlePrepare()` — 在安全时机调用

```lua
function BattleManager:_ExecuteBattlePrepare()
    self:_HideMainPageUI()
    self:_LockSkyTime()

    -- ✅ 此时 BP_Map 云雾UI已完全覆盖屏幕（已等待 prepareDelay=1s）
    -- 战斗子关卡可以安全显示，不会引起视觉跳变
    self:_MakeBattleLevelVisible()

    self:_PreloadBattleAssets()
    self:_LowerBattleShadow()
    -- ... 后续准备流程
end
```

### 3.4 修复前后对比

```mermaid
sequenceDiagram
    participant BM as BattleManager
    participant LS as Sub_Battle
    participant UI as BP_Map 云雾UI

    Note over BM: === 修复后流程 ✅ ===

    BM->>LS: SetShouldBeLoaded(true)
    BM->>LS: SetShouldBeVisible(false) 🔑
    Note over LS: 加载中，但不可见

    LS-->>BM: IsLevelLoaded() = true
    BM->>UI: OpenWindow("BP_Map")
    Note over UI: 云雾UI覆盖全屏 ☁️

    BM->>BM: 等待 prepareDelay=1s
    Note over UI: 确认UI已完全遮挡

    BM->>BM: _ExecuteBattlePrepare()
    BM->>LS: _MakeBattleLevelVisible() 🔑
    Note over LS: 战斗场景设为可见
    Note over UI: 但被云雾遮着，玩家看不到 👀

    BM->>BM: 生成单位、锁定镜头...
    BM->>BM: _PlayBattleCinematicUI()

    BM->>UI: CloseWindow("BP_Map")
    Note over UI: 云雾散去
    Note over LS: 战斗场景自然呈现 ✨ 无闪现！
```

### 3.5 为什么 `prepareDelay=1s` 能保证安全？

`BattleConfig.Cinematic.prepareDelay = 1.0` 秒的延迟用于确保以下两点：
1. `BP_Map` 的 UMG 已构造完毕并完成首次渲染（UMG 从 `OpenWindow` 到实际绘制有约 1 帧的延迟）；
2. 任何 UI 过渡效果（如面板推入动画）有时间完成。

1 秒在现代 UE5 项目（60fps）中等于 **60 帧**，远超 UMG 所需的几帧，因此是安全的。

---

## 四、结束流程详解

### 4.1 胜负判定

位于 `_CheckWinLose()`，每帧 `OnUpdate` 中调用：

| 条件 | 结果 |
|------|------|
| 大熔炉 HP ≤ 0 | 失败 → `_EnterEnding(false)` |
| 所有敌方单位死亡 + 全部波次已触发 | 胜利 → `_EnterEnding(true)` |
| 调试空战场模式 | 永不结束 |

### 4.2 结算阶段

```
_EnterEnding(isWin)
  ├─ _StopAllBattleAI()       // 停止所有 AI 行为树
  ├─ _RemoveBattleInput()     // 移除增强输入映射
  ├─ _PlayCheerForActors()    // 获胜方播放 cheer 动画
  └─ AddTimer(5s) → _FinishEnding()
                          ├─ _ForceCleanup()    // 完整清理
                          └─ _SetState(Idle)    // 回到经营模式
```

### 4.3 强制结束

`StopBattle()` 用于 GM 命令强制停止战斗，直接调用 `_ForceCleanup()`，跳过结算动画。

---

## 五、关键配置速查

### BattleConfig.Cinematic（过场动画）

| 字段 | 值 | 说明 |
|------|-----|------|
| `duration` | `5.0` | 过场动画总时长（秒） |
| `prepareDelay` | `1.0` | 打开 UI 后等待再执行准备的时间 |

### BattleConfig.Ending（结算）

| 字段 | 值 | 说明 |
|------|-----|------|
| `delay` | `5.0` | 结算延迟（秒） |
| `cheerAnimKey` | `"cheer"` | 庆祝动画 key |

### LevelStreaming（子关卡）

| 常量 | 值 | 说明 |
|------|-----|------|
| `MainCityLevelName` | `"FunctionLev"` | 经营模式主城关卡 |
| `BattleLevelName` | `"Sub_Battle"` | 战斗子关卡 |

---

## 六、避坑总结

| 坑点 | 教训 |
|------|------|
| **Level Streaming 可见性时机** | `SetShouldBeVisible(true)` 后关卡立即渲染，必须确保此时有遮挡物（如全屏 UI） |
| **UI 打开 ≠ UI 已渲染** | `OpenWindow()` 后 UMG 需要至少 1 帧才能完成首次绘制，关键操作需加延迟 |
| **加载与显示的分离** | `SetShouldBeLoaded` 和 `SetShouldBeVisible` 是两个独立操作，应分开控制 |
| **轮询式加载** | UE Level Streaming 是异步的，UnLua 中无法绑定 `FLatentActionInfo` 回调，需用定时器轮询 `IsLevelLoaded()` |

---

## 七、相关文件索引

| 文件 | 说明 |
|------|------|
| `Script/Battle/BattleManager.lua` | 战斗管理器主文件，包含完整生命周期 |
| `Script/Battle/BattleConst.lua` | 状态枚举、阵营、Level Stream 名称常量 |
| `Script/Battle/BattleConfig.lua` | 过场动画、结算、性能等参数配置 |

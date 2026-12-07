先补查几处关键代码（关卡配置、领主/相机、友军生成、攻击 BTT、清理流程），再出修订版方案。
# Battle Arena 异步 PVP 战斗表演：实施方案 v2

这版按你的反馈改了：PVE 代码不动，PVP 新写一套 BTT，缺的协议字段先用假数据，结算以服务器结果为准，跳过时按是否大成功决定播不播熔炉爆炸。

---

## 0. 为什么要加"战斗模式"分支

`BattleManager` 的流程骨架（加载 → 准备 → 战斗 → 结算 → 清理）PVP 可以直接用，但骨架里有好几处写死了 PVE 的行为，PVP 走到这些地方必须换成别的做法：

| 位置 | 现在的 PVE 行为 | PVP 需要的行为 |
|---|---|---|
| `_ExecuteBattlePrepareInArena` Tier-2 预加载 | 预加载**本地** `LaborerModel`/`HeroModel` 的外观 | 预加载**进攻方**（服务器下发）的外观 |
| `_ExecuteBattlePrepare` | `_SpawnLord` → `_SpawnAllies` → `_InitWaveSystem` | 不生成领主、友军，也不开波次；改为生成进攻方、挂 Buff、相机对准熔炉 |
| `_SpawnLord` 里 | `SetFollowTarget(lord)`，开 `SetGlobalAutoCast` | 相机跟熔炉，屏蔽输入 |
| `_CheckWinLose` | 熔炉死了算败，敌人全死了算胜，同时派发 `BATTLE_WIN/BATTLE_LOSE(incidentId)` | 进攻方全灭、倒计时到、熔炉爆炸三种结束；**不能派发** PVE 事件，否则事件、任务那边会误收 |
| `BP_BattleGM:OnBattleEnded` → `BP_GM._CheckBattleResult` | 写 `BattleResultData.bWin`，回主城后派发 `BATTLE_SETTLEMENT`（PVE 结算） | 走 PVP 结算，结果取服务器下发的那份 |

不加分支只有两条路：

- 复制一份 BattleManager。这样会丢掉关卡加载、异步预加载、引用计数释放、过场衔接这一整套已经调稳的逻辑。
- 直接在 PVE 逻辑里改。这会把 PVE 改乱。

代码里其实已经有先例：`_DebugEmptyBattle` 就是这样在 `_ExecuteBattlePrepareInArena`、`_CheckWinLose` 里分出一条精简流程的。"战斗模式"只是把这个开关正式化：

- **`_Mode == Pve` 时，现有代码一行不走新逻辑。**
- 所有 PVP 逻辑都放在新的 `AsyncPvpDirector` 里，BattleManager 里只留 6 处很短的转发分支。

---

## 1. 需求逐项落地

| 需求项 | 方案 | 涉及 PVE 代码吗 |
|---|---|---|
| 主城 → 战斗 / 战斗 → 主城、迷雾过场 | 复用 `GameInstance:OpenBattleLevel` 和 `BP_BattleGM:_ReturnToManagement`，多传一个 `pvpCtx` | 只加了一个可选参数 |
| 单局倒计时 UI | 新增 `UI_PvpBattle_HUD`（倒计时 + 跳过按钮） | 不涉及 |
| 服务器下发开局数据 | `PvpBattleContext` = 服务器真实字段（Grade/Amount/ReportID）+ `PvpFakeDataBuilder` 补齐缺的字段 | 不涉及 |
| 建筑生成（防御塔、熔炉） | `BP_BattleBuildingBase` 在 PVP 下按 ctx 覆盖等级和数值，ctx 里没有的建筑一律隐藏 | 加了一个 guard，PVE 下不会进 |
| 角色生成（英雄、居民） | `PvpBattleSpawner`：`Camp.Enemy`，放进 `_EnemyActors`，跑新行为树 | 不涉及 |
| 战斗数值（血量、攻击、Buff） | 生成后用 ctx 覆盖 `_BattleData`；熔炉免伤 Buff 用 `BattleBuffManager` + `BuffScript` | 不涉及 |
| 进攻方 AI 只打熔炉 | 新建行为树 `BT_PvpAttacker`，配套新的 `BTS_PvpSeekSmelter` 和 `BTT_PvpAttack` | 不涉及 |
| 防御塔自动索敌 | `BP_BattleArrowTower` 本来就在 `GetEnemyActors()` 里找目标，原样复用 | 不涉及 |
| 结束条件、表现 | Director 判定；结果档位**只读服务器的 Grade** | 不涉及 |
| 跳过战斗 | `BattleManager:SkipBattle()`，大成功先播熔炉爆炸，再走标准清理 | 新增一个方法 |
| GM | `pvp_battle <grade>`，grade 取 3/2/1 | 不涉及 |
| 结算 | 回主城后调用 `PvpBattleModel:ShowSettlement(result)`，先留空方法 | `BP_GM` 加一个分支 |

---

## 2. 整体流程

### 2.1 一局的完整时序

```mermaid
sequenceDiagram
    participant Entry as GM / PvpAttackRsp
    participant Ctx as PvpBattleContext
    participant GI as GameInstance
    participant Bld as BP_BattleBuildingBase
    participant BGM as BP_BattleGM
    participant BM as BattleManager
    participant D as AsyncPvpDirector
    participant MGM as BP_GM(主城)

    Entry->>Ctx: Build(服务器字段 + 假数据补齐)
    Entry->>GI: OpenBattleLevel(9001, 0, false, ctx)
    GI->>GI: _PvpBattleCtx = ctx → TransitionIn(迷雾) → OpenLevel
    Bld->>Ctx: BeginPlay 读覆盖等级/数值（无则隐藏）
    BGM->>BM: StartBattleInArena(9001, 0, false, ctx)
    BM->>D: PreloadAsync(进攻方外观)
    BM->>D: Prepare(相机→熔炉 / 禁输入 / 生成进攻方 / 熔炉挂Buff / 开HUD)
    BM->>BM: Fighting
    loop OnUpdate → _CheckWinLose
        BM->>D: Tick(dt) + CheckEnd()
    end
    D->>D: PlayFinale(大成功→熔炉爆炸)
    D->>BM: _EnterEnding(防守方是否胜)
    BM->>BGM: OnBattleEnded(PVP 分支：写 _PendingPvpSettlement)
    BGM->>GI: TransitionIn → FinishCleanup → 回主城
    MGM->>MGM: _CheckBattleResult 发现 PVP 结算
    MGM->>Entry: PvpBattleModel:ShowSettlement(serverResult) 【空方法】
```

### 2.2 结束条件、跳过、三档表现

```mermaid
flowchart TD
    F[Fighting] --> C1{熔炉 HP=0?<br/>只有大成功能打到}
    F --> C2{进攻方全灭?}
    F --> C3{倒计时到 0?}
    F --> C4{点击跳过?}
    C1 -- 是 --> E[进入结束流程]
    C2 -- 是 --> E
    C3 -- 是 --> E
    C4 -- 是 --> S[SkipBattle: StopAllBattleAI]
    E --> P{服务器 Grade == 大成功<br/>且熔炉还没爆?}
    S --> P
    P -- 是 --> X[熔炉 OnBattleDeath<br/>播放摧毁特效]
    P -- 否 --> N[不播爆炸]
    X --> R
    N --> R[正常结束: 胜方欢呼 → _FinishEnding<br/>跳过: 直接 _FinishEnding]
    R --> T[BP_BattleGM 等 1s → 过场 → FinishCleanup → 回主城]
    T --> U[ShowSettlement 只读服务器结果]
```

关于 `PlayFinale`：三种自然结束和跳过都走这一个入口，所以无论战斗过程怎么演，大成功一定以熔炉爆炸收尾，中档和小档一定不会爆。表现结果因此和服务器结果保持一致。

---

## 3. 模块图

```mermaid
flowchart TB
    subgraph Entry[入口层]
        GMC[BattleGMCmd<br/>pvp_battle grade]
        PBM[PvpBattleModel<br/>P4 接 PvpAttackRsp<br/>ShowSettlement 空方法]
    end
    subgraph Data[数据层 新增 Battle/Pvp/]
        CFG[PvpBattleConfig<br/>levelId/出生点/时长/BuffID]
        FAKE[PvpFakeDataBuilder]
        CTX[PvpBattleContext<br/>Setup + ServerResult]
    end
    subgraph Scene[场景层 复用+小改]
        GI[GameInstance.OpenBattleLevel<br/>+pvpCtx]
        BGM[BP_BattleGM<br/>+PVP结束分支]
        MGM[BP_GM._CheckBattleResult<br/>+PVP分支]
    end
    subgraph Core[战斗核心]
        BM[BattleManager<br/>6 处 Mode 分支]
        DIR[AsyncPvpDirector 新增]
        SPN[PvpBattleSpawner 新增]
        DMG[PvpDamageResolver 新增]
        BUF[BuffScript_SmelterShield 新增]
        BBM[BattleBuffManager 复用]
        BLD[BP_BattleBuildingBase<br/>+PVP 覆盖 guard]
        TWR[BP_BattleArrowTower 复用不改]
    end
    subgraph AI[进攻方 AI 新增]
        BT[BT_PvpAttacker 资产]
        BTS[BTS_PvpSeekSmelter]
        MOV[BTT_BattleMoveToEnemy 复用不改]
        BTT[BTT_PvpAttack 继承 BTT_BattleAttack]
    end
    subgraph UI[表现层 新增]
        HUD[UI_PvpBattle_HUD<br/>倒计时 + 跳过]
    end

    GMC --> FAKE --> CTX
    PBM --> FAKE
    CFG --> FAKE
    CTX --> GI --> BGM --> BM
    BLD -.读.-> CTX
    BM --> DIR
    DIR --> SPN --> BT
    BT --> BTS
    BT --> MOV
    BT --> BTT --> DMG
    DMG --> BBM --> BUF
    DIR --> HUD
    HUD -- Skip --> BM
    TWR -.GetEnemyActors.-> BM
    BGM --> MGM --> PBM
```

---

## 4. 类关系图

```mermaid
classDiagram
    class BattleManager {
        -_Mode : BattleMode
        -_PvpDirector : AsyncPvpDirector
        +StartBattleInArena(levelId, incidentId, bDebugEmpty, pvpCtx)
        +SkipBattle()
        +GetPvpDirector()
        +GetEnemyActors()
        +GetSmelterActor()
        +GetBuffManager()
        -_EnterEnding(isWin)
        -_FinishEnding()
        -_ForceCleanup()
    }
    class AsyncPvpDirector {
        -_Ctx : PvpBattleContext
        -_RemainTime : number
        -_SmelterExploded : bool
        -_Ended : bool
        +PreloadAsync(bm, onDone)
        +Prepare(bm)
        +Tick(bm, dt)
        +CheckEnd(bm) bool
        +OnSmelterDestroyed(bm)
        +PlayFinale(bm)
        +IsDefenderWin() bool
        +Dispose(bm)
    }
    class PvpBattleContext {
        +LevelId
        +DurationSec
        +DefenderBuildings
        +AttackerHeroes
        +AttackerVillagers
        +Buffs
        +ServerResult
        +GetBuildingOverride(typeId)
        +IsBigSuccess() bool
        +GetActive()$
    }
    class PvpFakeDataBuilder {
        +Build(grade, serverPart)$
    }
    class PvpBattleSpawner {
        +SpawnAttackers(bm, ctx)
        -_SpawnOne(bm, unitData, unitType, slot)
        -_RunPvpAI(bm, actor)
    }
    class PvpDamageResolver {
        +ApplyAttackerHit(attacker, target)$
    }
    class BTT_BattleAttack {
        +ReceiveExecuteAI()
        +ReceiveTickAI()
        #_ApplyDamageToTarget()
    }
    class BTT_PvpAttack {
        #_ApplyDamageToTarget()
    }
    class BTS_PvpSeekSmelter {
        +ReceiveTickAI()
    }
    class BattleBuffManager {
        +AddBuff()
        +RemoveBuff()
        +OnBeforeDamaged()
    }
    class BuffScript_SmelterShield {
        +OnBeforeDamaged()$
    }
    class BP_BattleBuildingBase {
        +ReceiveBeginPlay()
        +OnBattleDeath()
        -_GetPvpOverride()
    }

    BattleManager o-- AsyncPvpDirector
    AsyncPvpDirector --> PvpBattleContext
    AsyncPvpDirector --> PvpBattleSpawner
    AsyncPvpDirector --> BattleBuffManager
    PvpFakeDataBuilder ..> PvpBattleContext : 创建
    BTT_BattleAttack <|-- BTT_PvpAttack
    BTT_PvpAttack ..> PvpDamageResolver
    PvpDamageResolver ..> BattleBuffManager
    PvpDamageResolver ..> AsyncPvpDirector : 熔炉 HP=0 时通知
    BattleBuffManager ..> BuffScript_SmelterShield
    BP_BattleBuildingBase ..> PvpBattleContext : GetActive()
```

---

## 5. 关键设计和代码示例

### 5.1 常量和配置

```lua
-- BattleConst.lua 追加
BattleConst.BattleMode = { Pve = 0, AsyncPvp = 1 }
BattleConst.PvpGrade   = { Small = 1, Medium = 2, Big = 3 }  -- 与 pvpmatch.proto Grade 对齐
```

```lua
-- Battle/Pvp/PvpBattleConfig.lua（先用 Lua 常量，后续可以迁到配表）
return {
    LevelId          = 9001,   -- BattleLevelCfg 加一行，WaveID 留空，保证 GetLevel 校验能过
    DefaultDuration  = 60,
    SmelterShieldBuffId = 900001,  -- Buff 表需要加一行，效果走脚本
    -- 三档的"熔炉最多可扣血比例"（假数据用，最终由服务器下发 MaxHpLoss）
    GradeMaxLossRate = { [1] = 0.2, [2] = 0.5, [3] = 1.0 },
    AttackerSpawnPoints = {
        UE.FVector(11302, 14295, 1663), UE.FVector(11302, 14695, 1663),
        UE.FVector(11602, 14495, 1663), UE.FVector(11002, 14495, 1663),
    },
    DefaultVillagerUnitId = 2001,      -- 居民先用默认外观
    DefaultHeroSkin       = nil,       -- nil 时走 VillagerAppearanceConfig.DefaultAppearance
    BTPath = "/Game/Blueprint/Battle/AI/BT_PvpAttacker.BT_PvpAttacker",
}
```

### 5.2 上下文和假数据（缺的字段在开局时补齐）

```lua
-- Battle/Pvp/PvpFakeDataBuilder.lua
local Cfg = require("Battle.Pvp.PvpBattleConfig")
local M = {}

--- @param grade number 1/2/3
--- @param serverPart table|nil 服务器真实字段 {Grade, Amount, ReportID, TowerLevels}
function M.Build(grade, serverPart)
    serverPart = serverPart or {}
    grade = serverPart.Grade or grade or 3
    local smelterHp = 10000
    local towers = {}
    local towerLv = serverPart.TowerLevels or { 1, 1, 1, 0, 0, 0, 0 }  -- 候选里有真实 TowerLevels 可以直接用
    for i, lv in ipairs(towerLv) do
        if lv > 0 then
            towers[#towers + 1] = { BuildingType = 20 + i, Level = lv, Hp = 3000, Atk = 80, Def = 20 }
        end
    end
    towers[#towers + 1] = { BuildingType = 1, Level = 1, Hp = smelterHp, Atk = 0, Def = 30 } -- 熔炉

    local ctx = {
        LevelId = Cfg.LevelId,
        DurationSec = Cfg.DefaultDuration,
        DefenderBuildings = towers,
        AttackerHeroes    = { { ConfigID = 1004, Level = 1, Slot = 1, Hp = 2000, Atk = 150, Def = 30 } },
        AttackerVillagers = {},
        Buffs = { { BuffID = Cfg.SmelterShieldBuffId, TargetBuildingType = 1,
                    MaxHpLoss = math.floor(smelterHp * Cfg.GradeMaxLossRate[grade]) } },
        ServerResult = { Grade = grade, Amount = serverPart.Amount or 0, ReportID = serverPart.ReportID or 0 },
    }
    for i = 1, 6 do
        ctx.AttackerVillagers[i] = { ConfigID = Cfg.DefaultVillagerUnitId, Slot = i, Hp = 600, Atk = 40, Def = 10 }
    end
    return require("Battle.Pvp.PvpBattleContext").New(ctx)
end
return M
```

```lua
-- Battle/Pvp/PvpBattleContext.lua（节选）
function PvpBattleContext:GetBuildingOverride(typeId)
    for _, b in ipairs(self.DefenderBuildings) do
        if b.BuildingType == typeId then return b end
    end
    return { BuildingType = typeId, Level = 0 }   -- PVP 下 ctx 里没有的建筑一律视为未建造，隐藏
end
function PvpBattleContext:IsBigSuccess()
    return self.ServerResult.Grade == BattleConst.PvpGrade.Big
end
--- ctx 挂在 GameInstance 上（和 _PendingDebugEmpty 一样，能跨场景）
function PvpBattleContext.GetActive()
    local gi = _GDC.OwningGameInstance
    return gi and gi._PvpBattleCtx
end
```

> 为什么把 ctx 挂在 GameInstance 上，而不是等 `StartBattleInArena` 时再交给 BattleManager：Sub_Battle 里的建筑在 `ReceiveBeginPlay` 时就要决定**隐不隐藏、注不注册**。如果本地等级是 0，建筑会直接 return，不会注册到 BattleManager。而这个时间点早于 `StartBattleInArena`（后者晚 0.5s）。所以建筑在 BeginPlay 时必须已经能读到 ctx。

### 5.3 场景入口

```lua
-- GameInstance.lua
function GameInstance:OpenBattleLevel(levelId, incidentId, bDebugEmpty, pvpCtx)
    self._PendingDebugEmpty = bDebugEmpty or false
    self._PvpBattleCtx = pvpCtx                       -- 新增；nil 就是 PVE
    self:SetBattleTransitionData(levelId or 1, incidentId or 200001)
    self:TransitionIn(function() self:_DoOpenBattleLevel() end)
end
```

```lua
-- BP_BattleGM.lua
function BP_BattleGM:_OnReadyToStartBattle()
    local ctx = require("Battle.Pvp.PvpBattleContext").GetActive()
    _GDC.BattleManager:StartBattleInArena(self._LevelId, self._IncidentId, self._bDebugEmpty, ctx)
end

function BP_BattleGM:OnBattleEnded(bWin, duration)
    local GameInstance = UE.UGameplayStatics.GetGameInstance(self)
    local director = _GDC.BattleManager:GetPvpDirector()
    if director then
        -- PVP：不写 BattleResultData（避免主城弹出 PVE 结算），只透传服务器结果
        GameInstance._PendingPvpSettlement = director:GetServerResult()
    else
        -- ... 原 PVE 逻辑不变
    end
    self._ReturnTimer = UE.UKismetSystemLibrary.K2_SetTimerDelegate(
        { self, self._ReturnToManagement }, 1.0, false, false, 0.0, 0.0)
end
```

```lua
-- BP_GM.lua：_CheckBattleResult 开头加
local pvpResult = GameInstance._PendingPvpSettlement
if pvpResult then
    GameInstance._PendingPvpSettlement = nil
    self._BattleSettlementTimer = UE.UKismetSystemLibrary.K2_SetTimerDelegate(
        { self, function() _GDC.Models.PvpBattleModel:ShowSettlement(pvpResult) end }, 3.0, false, false, 0.0, 0.0)
    return true
end
```

> 这里的 `K2_SetTimerDelegate` 传的是闭包。按项目里已经踩过的坑，闭包要缓存到 self 上，方便 EndPlay 时清理。实现时写成 `self:_ShowPvpSettlement` 方法的形式。

### 5.4 BattleManager 的 6 处分支（PVE 走不到）

```lua
-- ① StartBattleInArena：设置模式，创建 Director
function BattleManager:StartBattleInArena(levelId, incidentId, bDebugEmpty, pvpCtx)
    if self._State ~= BattleConst.BattleState.Idle then return false, "..." end
    if pvpCtx then
        self._Mode = BattleConst.BattleMode.AsyncPvp
        self._PvpDirector = require("Battle.Pvp.AsyncPvpDirector").New(pvpCtx)
        levelId = pvpCtx.LevelId
    else
        self._Mode = BattleConst.BattleMode.Pve
    end
    -- ... 后面原逻辑不变
end

-- ② _ExecuteBattlePrepareInArena：Tier-2 预加载换数据源
    self:_PreloadCoreSync()
    local session = self._BattleSession
    local preload = self._PvpDirector
        and function(cb) self._PvpDirector:PreloadAsync(self, cb) end
        or  function(cb) self:_PreloadFriendlyAndHeroAsync(cb) end
    preload(function() --[[ 原有 session/state 校验 ]] self:_ExecuteBattlePrepare() end)

-- ③ _ExecuteBattlePrepare：生成逻辑分流
    local ok, err = pcall(function()
        self:_ValidateAndSetupBattleBuildings()
        if self._PvpDirector then
            self._PvpDirector:Prepare(self)
        else
            self:_SpawnLord(); self:_SpawnAllies()
            if self._CurrentLevelCfg then self:_InitWaveSystem() else self:_SpawnEnemies() end
        end
    end)

-- ④ _CheckWinLose：PVP 整段交给 Director
function BattleManager:_CheckWinLose()
    if self._DebugEmptyBattle then return end
    if self._PvpDirector then
        self._PvpDirector:Tick(self, self._LastDt or 0)
        if self._PvpDirector:CheckEnd(self) then
            self._PvpDirector:PlayFinale(self)
            self:_EnterEnding(self._PvpDirector:IsDefenderWin())
        end
        return
    end
    -- ... 原 PVE 逻辑
end
-- （OnUpdate 里多记一行 self._LastDt = dt）

-- ⑤ 新增 SkipBattle
function BattleManager:SkipBattle()
    if not self._PvpDirector or self._State ~= BattleConst.BattleState.Fighting then return end
    self:_SetState(BattleConst.BattleState.Ending)
    self:_StopAllBattleAI()
    self._PvpDirector:PlayFinale(self)   -- 大成功：熔炉爆炸；其他档：什么都不做
    self:_FinishEnding()                 -- 跳过欢呼；BP_BattleGM 里的 1s 等待正好留给爆炸特效
end

-- ⑥ _ForceCleanup：在"1. 销毁所有战斗单位"之前插入
    if self._PvpDirector then
        self._PvpDirector:Dispose(self)   -- 关 HUD / 移除熔炉 Buff / 清 Director 计时器
        self._PvpDirector = nil
        local gi = _GDC.OwningGameInstance
        if gi then gi._PvpBattleCtx = nil end
    end
    self._Mode = BattleConst.BattleMode.Pve
```

`_EnterEnding(isWin)` 本身不用改：

- PVP 传入 `isWin = 防守方胜`。为 true 时会去让领主/友军/英雄欢呼，PVP 里这些都是空的，所以什么也不发生；为 false 时 `_EnemyActors`（进攻方）欢呼，语义刚好对。
- `_EnterEnding` 不派发 `BATTLE_WIN/LOSE`，PVE 的事件系统不会被打扰。

### 5.5 Director：准备、计时、判定、收尾

```lua
-- Battle/Pvp/AsyncPvpDirector.lua（节选）
function AsyncPvpDirector:Prepare(bm)
    local smelter = bm:GetSmelterActor()
    -- 1. 相机看熔炉
    local pc = UE.UGameplayStatics.GetPlayerController(bm._WorldContext, 0)
    local camMode = pc and pc.PlayerCameraManager and pc.PlayerCameraManager:GetBattleMode()
    if camMode and smelter then camMode:SetFollowTarget(smelter) end
    -- 2. 禁止输入：复用现有方法，FinishCleanup/_ForceCleanup 里已经有配对的恢复
    bm:_DisablePlayerInputForEnding()
    -- 3. 塔的技能自动释放（PVE 里在 _SpawnLord 中打开）
    if bm._SkillManager then bm._SkillManager:SetGlobalAutoCast(true) end
    -- 4. 生成进攻方
    self._Spawner:SpawnAttackers(bm, self._Ctx)
    -- 5. 给熔炉挂免伤 Buff
    for _, buff in ipairs(self._Ctx.Buffs) do
        if buff.TargetBuildingType == 1 and smelter then
            bm:GetBuffManager():AddBuff(smelter, buff.BuffID, nil, {
                duration = self._Ctx.DurationSec + 30,         -- 比单局时长长一点，不依赖"永久"语义
                effectParams = { maxHpLoss = buff.MaxHpLoss },
            })
            self._ShieldTarget, self._ShieldBuffId = smelter, buff.BuffID
        end
    end
    -- 6. HUD
    self._RemainTime = self._Ctx.DurationSec
    _GDC.UIManager:OpenWindow("UI_PvpBattle_HUD", self._RemainTime)
end

function AsyncPvpDirector:Tick(bm, dt)
    self._RemainTime = math.max(self._RemainTime - dt, 0)
    _GDC.EventManager:DispatchEvent(_GDC.EventEnum.PVP_BATTLE_TIME_TICK, self._RemainTime)
end

function AsyncPvpDirector:CheckEnd(bm)
    if self._SmelterExploded then return true end
    if self._RemainTime <= 0 then return true end
    for _, a in ipairs(bm:GetEnemyActors()) do
        if a:IsValid() and a._BattleData and a._BattleData.hp > 0 then return false end
    end
    return self._Spawner:GetSpawnedCount() > 0      -- 进攻方全灭
end

function AsyncPvpDirector:OnSmelterDestroyed(bm)   -- 由 PvpDamageResolver 调用
    self._SmelterExploded = true                    -- 下一帧 CheckEnd 返回 true
end

function AsyncPvpDirector:PlayFinale(bm)
    if self._Ctx:IsBigSuccess() and not self._SmelterExploded then
        local smelter = bm:GetSmelterActor()
        if smelter then smelter._BattleData.hp = 0; smelter:OnBattleDeath() end  -- 内部会播 _PlayDestroyVFX
        self._SmelterExploded = true
    end
end

function AsyncPvpDirector:IsDefenderWin()
    return not self._Ctx:IsBigSuccess()   -- 只决定谁欢呼；结算只认 ServerResult
end
```

### 5.6 进攻方生成（外观先用默认的）

```lua
-- Battle/Pvp/PvpBattleSpawner.lua（节选）
function PvpBattleSpawner:_SpawnOne(bm, data, unitType, loc)
    local world = bm:_GetWorld()
    local actor = world:SpawnActor(bm._UnitBPClass,
        UE.FTransform(UE.FRotator(0, 180, 0):ToQuat(), loc, UE.FVector(1, 1, 1)),
        UE.ESpawnActorCollisionHandlingMethod.AdjustIfPossibleButAlwaysSpawn)
    if not actor then return end

    actor._UnitConfigId = (unitType == BattleConst.UnitType.Hero) and Cfg.DefaultVillagerUnitId or data.ConfigID
    actor:InitBattleData(BattleConst.Camp.Enemy, unitType)
    -- 用服务器数值覆盖
    local d = actor._BattleData
    d.hp, d.maxHp, d.physAtk, d.physDef = data.Hp, data.Hp, data.Atk, data.Def
    actor._PvpAttacker = true

    if unitType == BattleConst.UnitType.Hero then
        bm:_SetHeroAppearance(actor, { Skin = data.Skin or Cfg.DefaultHeroSkin })  -- 只设外观，和阵营无关
    elseif actor.AttachWeapon then
        actor:AttachWeapon()
    end

    table.insert(bm._EnemyActors, actor)        -- 进 _EnemyActors：箭塔会打、会被统一清理、AI 会被统一停
    bm._TotalEnemySpawned = bm._TotalEnemySpawned + 1
    self:_RunPvpAI(bm, actor)                   -- 和 _StartBattleAI 流程一样，只是换成 BT_PvpAttacker
    _GDC.EventManager:DispatchEvent(_GDC.EventEnum.BATTLE_UNIT_SPAWNED, actor, BattleConst.Camp.Enemy, unitType)
end
```

> 英雄设成 `UnitType.Hero`，`BP_BattleUnit:OnBattleDeath` 会走英雄死亡动画分支。`BattleManager:OnUnitDead` 先判断 `camp == Enemy`，所以死亡后会正确地从 `_EnemyActors` 里移除。

### 5.7 新的行为树、Service、BTT

`BTT_BattleAttack` 里现有的 `_IsBattleShow` 短路是主城表演专用的，这里不碰它，另外建一套。

| 资产 / 脚本 | 做法 |
|---|---|
| `BT_PvpAttacker`（BT 资产） | 复制 `BT_Battle`，把 Service 换成 `BTS_PvpSeekSmelter`，攻击 Task 换成 `BTT_PvpAttack`，移动 Task 继续用 `BTT_BattleMoveToEnemy` |
| `BTS_PvpSeekSmelter` | 每次 Tick 都把 `TargetActor` 和 `_CurrentBattleTarget` 设成熔炉 |
| `BTT_PvpAttack`（BP 资产 + Lua） | Lua **继承** `BTT_BattleAttack`，动画、前摇、远程弹道、近战特效都复用，只重写 `_ApplyDamageToTarget` |

```lua
-- Service/BTS_PvpSeekSmelter.lua
local BTS_PvpSeekSmelter = UnLua.Class()
function BTS_PvpSeekSmelter:ReceiveTickAI(OwnerController, ControlledPawn, DeltaSeconds)
    local smelter = _GDC.BattleManager and _GDC.BattleManager:GetSmelterActor()
    ControlledPawn._CurrentBattleTarget = smelter
    local bb = UE.UBTFunctionLibrary.GetOwnersBlackboard(self)
    if bb then bb:SetValueAsObject("TargetActor", smelter) end
end
return BTS_PvpSeekSmelter
```

```lua
-- Task/BTT_PvpAttack.lua
local BTT_PvpAttack = UnLua.Class("Task.BTT_BattleAttack")   -- 继承：ReceiveExecuteAI/TickAI 原样复用
local PvpDamageResolver = require("Battle.Pvp.PvpDamageResolver")

--- 只重写伤害结算：BTT_BattleAttack 里近战（第 240 行）和远程延迟（第 224 行）都调用 self:_ApplyDamageToTarget
function BTT_PvpAttack:_ApplyDamageToTarget(attacker, target, targetData)
    PvpDamageResolver.ApplyAttackerHit(attacker, target)
end
return BTT_PvpAttack
```

```lua
-- Battle/Pvp/PvpDamageResolver.lua
local M = {}
function M.ApplyAttackerHit(attacker, target)
    if not target or not target:IsValid() then return end
    local td = target._BattleData
    if not td or td.hp <= 0 then return end
    local bm = _GDC.BattleManager
    local buffMgr = bm:GetBuffManager()

    local dmg, isCrit = BattleFormulaUtil.CalcDamage(attacker._BattleData, td)
    dmg = buffMgr:OnBeforeDamaged(target, dmg, attacker)    -- 熔炉免伤 Buff 在这里生效
    dmg = buffMgr:AbsorbDamage(target, dmg)
    td.hp = math.max(td.hp - dmg, 0)

    if target._PlayHurtVFX then target:_PlayHurtVFX() end
    _GDC.EventManager:DispatchEvent(_GDC.EventEnum.BATTLE_UNIT_DAMAGED, target, dmg, td.hp, isCrit)

    if td.hp <= 0 then
        target:OnBattleDeath()                              -- 播爆炸特效、隐藏建筑；不走 OnBuildingDestroyed，不派发 BATTLE_LOSE
        bm:GetPvpDirector():OnSmelterDestroyed(bm)
    end
end
return M
```

> 按需求，PVP 伤害链路只在这一个 Resolver 里调用 `OnBeforeDamaged`，所以 v1 方案里"四处伤害链路统一补钩子"的改动**取消**，PVE 的伤害代码不动。

### 5.8 熔炉免伤 Buff

```lua
-- Battle/BattleBuffScripts/BuffScript_900001.lua
local M = {}
--- 从满血掉到目标血量（maxHp - maxHpLoss）的过程中，免伤比例从 0% 线性升到 100%
function M.OnBeforeDamaged(target, damage, attacker, instance)
    local d = target._BattleData
    local maxLoss = (instance.cfg.effectParams and instance.cfg.effectParams.maxHpLoss) or d.maxHp
    local lost = d.maxHp - d.hp
    local reduce = math.min(lost / math.max(maxLoss, 1), 1)
    local newDmg = math.floor(damage * (1 - reduce))
    newDmg = math.min(newDmg, math.max(maxLoss - lost, 0))   -- 硬性上限：不会超过目标血量
    return true, newDmg
end
return M
```

- 大成功：`maxHpLoss = maxHp`，能打到 0，熔炉爆炸。
- 中成功 / 小成功：血量会停在目标值附近，熔炉不会爆。

### 5.9 建筑覆盖（BP_BattleBuildingBase，只加 guard）

```lua
function BP_BattleBuildingBase:ReceiveBeginPlay()
    local okType, buildingTypeID = pcall(function() return self:GetBuildingTypeID() end)
    buildingTypeID = (okType and buildingTypeID) or 0
    local ctx = require("Battle.Pvp.PvpBattleContext").GetActive()
    local override = ctx and ctx:GetBuildingOverride(buildingTypeID)   -- PVE 下是 nil

    local buildingLevel = override and override.Level or self:_GetBuildingLevel()
    if buildingLevel <= 0 then --[[ 原隐藏逻辑 ]] return end
    -- ...
    local stats = BattleBuildingCfgHelper.GetBattleStatsWithFallback(buildingType, buildingTypeID, buildingLevel)
    if override then
        stats.maxHp, stats.physAtk, stats.physDef = override.Hp, override.Atk, override.Def
    end
    self._PvpLevelOverride = override and override.Level   -- 给 _ApplyBattleModel 用，取代 BuildingModel 的等级
    -- ... 原逻辑
end
```

`_ApplyBattleModel` 里同样改成：`local level = self._PvpLevelOverride or (原 BuildingModel 查到的等级)`。

### 5.10 跳过战斗：清理顺序（资源配对释放）

```mermaid
flowchart LR
    A[HUD 跳过按钮] --> B[SkipBattle<br/>State=Ending]
    B --> C[_StopAllBattleAI]
    C --> D[PlayFinale<br/>大成功→熔炉爆炸]
    D --> E[_FinishEnding → BP_BattleGM.OnBattleEnded<br/>写 _PendingPvpSettlement]
    E --> F[1s 后 TransitionIn 遮罩]
    F --> G[SCENE_WILL_CHANGE]
    G --> H[FinishCleanup]
    H --> H1[_RestorePlayerInputAfterEnding<br/>和 Prepare 里的禁输入配对]
    H1 --> H2[_ForceCleanup]
    H2 --> I1[Director:Dispose<br/>关 HUD / RemoveBuff / 清计时器 / 清 ctx]
    I1 --> I2[_DestroyAllBattleUnits<br/>进攻方在 _EnemyActors 里]
    I2 --> I3[建筑引用 / UI / 天空 / 阴影 恢复]
    I3 --> I4[UnloadAppearId<br/>进攻方外观也登记在 _PreloadedAppearIds]
    I4 --> I5[Session++ 让异步回调失效<br/>_Mode=Pve]
    I5 --> J[OpenLevel 回主城 → ShowSettlement]
```

配对要求：

- `PreloadAsync` 里的外观预加载要走现有的 `bm:_PreloadAppearIdsAsync`，这样会自动登记到 `_PreloadedAppearIds`，由 `_ForceCleanup` 统一 Unload。
- Director 自己的计时器在 `Dispose` 里清掉。
- 熔炉 Buff 要在 `Dispose` 里主动 `RemoveBuff`。`BattleBuffManager` 只在 `OnClear` 时重建，不主动移除的话，会在 `_ActiveBuffs` 里留下指向已销毁 Actor 的条目。

### 5.11 GM 命令

```lua
BattleGMCmd.commands["pvp_battle"] = {
    desc = "伪造服务器数据进入异步PVP（3=大成功 2=中成功 1=小成功/失败）",
    formatName = "异步PVP", privileged = true,
    params = { { name = "grade", type = "number", desc = "1/2/3，默认3", optional = true } },
    handler = function(parts)
        local grade = math.max(1, math.min(3, tonumber(parts[2]) or 3))
        local ctx = require("Battle.Pvp.PvpFakeDataBuilder").Build(grade)
        _GDC.OwningGameInstance:OpenBattleLevel(ctx.LevelId, 0, false, ctx)
        return "异步PVP切换中, grade=" .. grade
    end,
}
```

---

## 6. 文件清单

**新增**

| 文件 | 说明 |
|---|---|
| `Battle/Pvp/PvpBattleConfig.lua` | levelId、出生点、时长、BuffID、默认外观 |
| `Battle/Pvp/PvpBattleContext.lua` | 开局数据、覆盖查询、`GetActive()` |
| `Battle/Pvp/PvpFakeDataBuilder.lua` | 假数据，缺的字段在这里补 |
| `Battle/Pvp/AsyncPvpDirector.lua` | PVP 局内逻辑 |
| `Battle/Pvp/PvpBattleSpawner.lua` | 进攻方生成、跑 AI |
| `Battle/Pvp/PvpDamageResolver.lua` | 进攻方打熔炉的伤害 |
| `Battle/BattleBuffScripts/BuffScript_900001.lua` | 熔炉免伤 |
| `Service/BTS_PvpSeekSmelter.lua` + BP 资产 | 只锁定熔炉 |
| `Task/BTT_PvpAttack.lua` + BP 资产 | 继承 BTT_BattleAttack |
| `BT_PvpAttacker` 行为树资产 | 复制 BT_Battle 后替换节点 |
| `System/UI/Game/Battle/UI_PvpBattle_HUD.lua` + WBP，`WindowName` 加一项 | 倒计时 + 跳过 |
| `Model/PvpBattleModel.lua` | P0 只有 `ShowSettlement` 空方法，P4 接协议 |
| 配表 | BattleLevelCfg 加一行 9001，Buff 表加一行 900001 |

**修改（都有 guard，PVE 下走不到新代码）**：`BattleConst`、`BattleManager`（6 处）、`BP_BattleBuildingBase`（覆盖 hook）、`GameInstance.OpenBattleLevel`、`BP_BattleGM`、`BP_GM._CheckBattleResult`、`BattleGMCmd`。

---

## 7. 分阶段计划

| 阶段 | 内容 | 验收 |
|---|---|---|
| P0 | 常量、配置、Context、FakeBuilder、GM 命令、ctx 跨场景传递、BattleManager 分支①③⑥ | `pvp_battle 3` 能进出 Battle_Arena，PVE 的 `start_battle` 表现不变 |
| P1 | 建筑覆盖、Spawner、BT_PvpAttacker / BTS / BTT、相机和禁输入 | 进攻方冲向熔炉，塔会打进攻方 |
| P2 | 免伤 Buff、Resolver、Director 的 Tick/CheckEnd/Finale，分支②④ | 3/2/1 三档：大成功熔炉爆炸；中/小血量停在目标附近 |
| P3 | HUD、SkipBattle⑤、结算分支、`ShowSettlement` 空方法 | 跳过后大成功有爆炸、其他档没有；回主城不弹 PVE 结算 |
| P4 | 和服务器对齐 `PvpBattleSetup`，`PvpBattleModel._OnAttackRsp` 改用真实字段，FakeBuilder 只做兜底 | 联调 |

---

## 8. 实现时要先验证的几点

1. **相机**：`PlayerCameraManager:GetBattleMode():SetFollowTarget(smelter)` 能不能跟一个非 Character 的建筑 Actor。不行的话，就在熔炉位置放一个空 Actor 当跟随目标。
2. **跳过按钮能不能点**：`pc:DisableInput` 一般不拦 UMG 的 Slate 点击（当前是 `SetInputMode_GameAndUIEx`），但需要实测。如果被拦了，改成只 `RemoveMappingContext(IMC_BattleMode)`（复用现有的 `_RemoveBattleInput`）。
3. **UnLua 继承**：`UnLua.Class("Task.BTT_BattleAttack")` 这种带父模块的写法，要对照项目里 `BP_BattleArrowTower` 继承 `BP_BattleBuildingBase` 的写法确认。不支持的话，`BTT_PvpAttack` 就整份复制再改。
4. **Buff 配置**：`BattleBuffConfig.GetBuff(900001)` 的数据从哪来（配表还是 Lua），决定第 6 节"Buff 表加一行"具体落在哪。

你确认方案后切到 craft 模式，我从 P0 开始实现。
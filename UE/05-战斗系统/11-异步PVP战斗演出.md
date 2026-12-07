# 5.11 异步PVP战斗演出

> 异步 PVP 不在客户端实时对抗，而是把服务器已定的胜负结果"演"出来：复用 PVE 的关卡加载与战斗骨架，只把生成、结束判定、结算三处换成 PVP 逻辑，全部收口在一个 `AsyncPvpDirector` 里，并以服务器下发的 Grade 决定三档表现。

## 5.11.1 背景

异步 PVP 的特点是：

- 服务器已经算好结果（大成功/中成功/小成功），客户端只负责播放；
- 仍然是"一局战斗"：需要加载战斗子关卡、镜头、建筑、进攻方、AI、HUD、结算；
- 不能把 PVE 的流程复制一份，否则关卡加载、异步预加载、引用计数释放、过场衔接这些已经稳定的逻辑会全部丢失；
- 也不能直接在 PVE 逻辑里改，否则会把 PVE 改乱。

因此引入"战斗模式"分支：

```lua
BattleConst.BattleMode = { Pve = 0, AsyncPvp = 1 }
BattleConst.PvpGrade   = { Small = 1, Medium = 2, Big = 3 }
```

PVE 下 `_Mode == Pve`，原有代码一行不走新逻辑；PVP 下所有局内逻辑由新的 `AsyncPvpDirector` 承担，`BattleManager` 只保留少量转发分支。项目里的 `_DebugEmptyBattle` 已经用过同样的思路：在准备与胜负判定处切出一条精简流程，这里只是把它正式化为模式枚举。

## 5.11.2 核心设计

### 三条约束

1. **PVE 不受影响**：所有新增分支都带 `self._PvpDirector` 或 `pvpCtx` 守卫，PVE 走不到；
2. **结果只读服务器**：`Grade` 决定大/中/小三档，不根据局内血量临时改判；
3. **缺少的协议字段用假数据补齐**：`PvpBattleContext` 先承载服务器真实字段，其余由 `PvpFakeDataBuilder` 填充，后续替换为真实协议。

### 为什么上下文挂在 GameInstance

`Sub_Battle` 中的建筑在 `ReceiveBeginPlay` 时就要决定"隐藏、使用什么等级、是否注册"，而这个时间点早于 `StartBattleInArena`（后者晚约 0.5 秒）。所以 `PvpBattleContext` 必须在 OpenLevel 前挂到 `GameInstance`：

```lua
function GameInstance:OpenBattleLevel(levelId, incidentId, bDebugEmpty, pvpCtx)
    self._PendingDebugEmpty = bDebugEmpty or false
    self._PvpBattleCtx = pvpCtx          -- nil 即 PVE
    self:SetBattleTransitionData(levelId or 1, incidentId or 200001)
    self:TransitionIn(function() self:_DoOpenBattleLevel() end)
end
```

建筑侧通过 `PvpBattleContext.GetActive()` 读取，不依赖 `BattleManager` 是否已启动。

### 六个改动点

| # | 位置 | PVE 行为 | PVP 行为 |
|---|---|---|---|
| ① | `StartBattleInArena` | 设 `_Mode = Pve` | 设 `_Mode = AsyncPvp`，创建 Director，改写 levelId |
| ② | `_ExecuteBattlePrepareInArena` | 预加载本地外观 | 预加载进攻方外观 |
| ③ | `_ExecuteBattlePrepare` | 生成领主/友军/波次 | Director 准备：相机、禁输入、生成进攻方、挂 Buff、开 HUD |
| ④ | `_CheckWinLose` | 熔炉死判负、敌人全灭判胜 | 交给 Director Tick/CheckEnd/PlayFinale |
| ⑤ | `SkipBattle`（新增） | 无 | 停 AI、播终局、直接收尾 |
| ⑥ | `_ForceCleanup` | 直接清理 | 先 `Director:Dispose`，再走原清理 |

## 5.11.3 完整流程

```mermaid
sequenceDiagram
    participant Entry as GM/PvpAttackRsp
    participant Ctx as PvpBattleContext
    participant GI as GameInstance
    participant Bld as BP_BattleBuildingBase
    participant BGM as BP_BattleGM
    participant BM as BattleManager
    participant D as AsyncPvpDirector
    participant MGM as BP_GM

    Entry->>Ctx: Build(服务器字段 + 假数据)
    Entry->>GI: OpenBattleLevel(9001, 0, false, ctx)
    GI->>GI: _PvpBattleCtx = ctx → 迷雾过场 → OpenLevel
    Bld->>Ctx: BeginPlay 读取覆盖等级/数值
    BGM->>BM: StartBattleInArena(9001, 0, false, ctx)
    BM->>D: PreloadAsync(进攻方外观)
    BM->>D: Prepare(相机→熔炉 / 禁输入 / 生成进攻方 / 熔炉Buff / HUD)
    BM->>BM: Fighting
    loop OnUpdate → _CheckWinLose
        BM->>D: Tick(dt) + CheckEnd()
    end
    D->>D: PlayFinale(大成功→熔炉爆炸)
    D->>BM: _EnterEnding(防守方是否胜)
    BM->>BGM: OnBattleEnded(PVP: 写 _PendingPvpSettlement)
    BGM->>GI: 1s 后过场 → FinishCleanup → 回主城
    MGM->>MGM: _CheckBattleResult 发现 PVP 结算
    MGM->>Entry: PvpBattleModel:ShowSettlement(serverResult)
```

### 结束条件与三档表现

三种自然结束加一种跳过：

- 熔炉 HP = 0（只有大成功档能打到）；
- 进攻方全灭；
- 倒计时归零；
- 玩家点击跳过。

```mermaid
flowchart TD
    F[Fighting] --> C1{熔炉HP=0?}
    F --> C2{进攻方全灭?}
    F --> C3{倒计时=0?}
    F --> C4{点击跳过?}
    C1 --> E[进入结束流程]
    C2 --> E
    C3 --> E
    C4 --> S[SkipBattle: StopAllBattleAI]
    E --> P{Grade==大成功<br/>且熔炉未爆?}
    S --> P
    P -- 是 --> X[熔炉 OnBattleDeath<br/>播放摧毁特效]
    P -- 否 --> N[不播爆炸]
    X --> R
    N --> R[胜方欢呼 → _FinishEnding<br/>跳过则直接 _FinishEnding]
    R --> T[BP_BattleGM 等1s → 过场 → FinishCleanup → 回主城]
    T --> U[ShowSettlement 只读服务器结果]
```

`PlayFinale` 是自然结束、倒计时、跳过共用的唯一终局入口，因此"大成功一定以熔炉爆炸收尾，中/小成功一定不爆"由结构保证，而不是靠各分支自觉：

```lua
function AsyncPvpDirector:PlayFinale(bm)
    if self._Ctx:IsBigSuccess() and not self._SmelterExploded then
        local smelter = bm:GetSmelterActor()
        if smelter then
            smelter._BattleData.hp = 0
            smelter:OnBattleDeath()   -- 内部播放摧毁特效
        end
        self._SmelterExploded = true
    end
end
```

`IsDefenderWin()` 只返回 `not IsBigSuccess()`，决定谁欢呼，不决定结算。`_EnterEnding` 本身不改：PVP 没有领主/友军，传 `true` 时无人欢呼；传 `false` 时 `_EnemyActors`（进攻方）欢呼，语义刚好成立。它也不派发 `BATTLE_WIN/BATTLE_LOSE`，PVE 的事件与任务系统不会误收。

## 5.11.4 模块与关键实现

### 模块划分

| 层 | 模块 | 职责 |
|---|---|---|
| 入口 | `BattleGMCmd.lua` 的 `pvp_battle` | 构造假数据并进入 PVP |
| 数据 | `Battle/Pvp/PvpBattleConfig.lua` | 关卡、出生点、时长、BuffID、默认外观 |
| 数据 | `Battle/Pvp/PvpBattleContext.lua` | 开局数据、建筑覆盖查询、`GetActive()` |
| 数据 | `Battle/Pvp/PvpFakeDataBuilder.lua` | 缺字段补齐 |
| 核心 | `Battle/Pvp/AsyncPvpDirector.lua` | 预加载、准备、计时、判定、终局、清理 |
| 核心 | `Battle/Pvp/PvpBattleSpawner.lua` | 进攻方生成与 AI 启动 |
| 核心 | `Battle/Pvp/PvpDamageResolver.lua` | 进攻方打熔炉的伤害链 |
| Buff | `Battle/BattleBuffScripts/BuffScript_900001.lua` | 熔炉免伤 |
| AI | `BT_PvpAttacker` / `BTS_PvpSeekSmelter` / `BTT_PvpAttack` | 只锁定并攻击熔炉 |
| 表现 | `UI_PvpBattle_HUD` | 倒计时 + 跳过 |
| 结算 | `Model/PvpBattleModel.lua` | `ShowSettlement(result)` |

### BattleManager 的分支写法

```lua
-- ① 入口：创建 Director
function BattleManager:StartBattleInArena(levelId, incidentId, bDebugEmpty, pvpCtx)
    if pvpCtx then
        self._Mode = BattleConst.BattleMode.AsyncPvp
        self._PvpDirector = require("Battle.Pvp.AsyncPvpDirector").New(pvpCtx)
        levelId = pvpCtx.LevelId
    else
        self._Mode = BattleConst.BattleMode.Pve
    end
    -- 原逻辑
end

-- ② 预加载：Director 走进攻方外观，否则走本地友军/英雄
-- ③ 生成：Director:Prepare(self)，否则 _SpawnLord + _SpawnAllies + 波次

-- ④ 胜负判定
function BattleManager:_CheckWinLose()
    if self._PvpDirector then
        self._PvpDirector:Tick(self, self._LastDt or 0)
        if self._PvpDirector:CheckEnd(self) then
            self._PvpDirector:PlayFinale(self)
            self:_EnterEnding(self._PvpDirector:IsDefenderWin())
        end
        return
    end
    -- 原 PVE 逻辑
end
```

`OnUpdate` 需要额外记录 `self._LastDt = dt`，供 Director 使用。

### Director 的准备、计时与判定

`Prepare` 的顺序：

1. 相机跟随熔炉，并禁止玩家输入（复用 `_DisablePlayerInputForEnding`）；
2. 打开技能全局自动施法（PVE 中这一步在 `_SpawnLord` 里）；
3. 生成进攻方；
4. 给熔炉挂免伤 Buff；
5. 打开 HUD，初始化剩余时间。

```lua
function AsyncPvpDirector:CheckEnd(bm)
    if self._SmelterExploded then return true end
    if self._RemainTime <= 0 then return true end
    for _, a in ipairs(bm:GetEnemyActors()) do
        if a:IsValid() and a._BattleData and a._BattleData.hp > 0 then
            return false
        end
    end
    return self._Spawner:GetSpawnedCount() > 0   -- 进攻方全灭
end
```

`Tick` 每帧递减 `_RemainTime` 并派发 `PVP_BATTLE_TIME_TICK`，HUD 只监听事件，不反向查询 Director。

### 进攻方生成

`PvpBattleSpawner:_SpawnOne` 的要点：

- 用统一的单位蓝图 `_UnitBPClass` 生成，朝向 180°；
- `InitBattleData(Camp.Enemy, unitType)`；
- 用服务器数值覆盖 `hp/maxHp/physAtk/physDef`；
- 标记 `_PvpAttacker = true`；
- 英雄使用 `UnitType.Hero` 以便死亡动画走英雄分支，但外观可用默认居民配置，通过 `_SetHeroAppearance` 设置；
- 插入 `_EnemyActors`，使箭塔能索敌、清理流程能统一销毁；
- 派发 `BATTLE_UNIT_SPAWNED`，血条等表现自动接入；
- 启动 `BT_PvpAttacker`。

### 只打熔炉的 AI

| 资产/脚本 | 做法 |
|---|---|
| `BT_PvpAttacker` | 复制 `BT_Battle`，替换 Service 与攻击 Task |
| `BTS_PvpSeekSmelter` | 每 Tick 把 `TargetActor` 与 `_CurrentBattleTarget` 设为熔炉 |
| `BTT_PvpAttack` | Lua 继承 `BTT_BattleAttack`，只重写 `_ApplyDamageToTarget` |
| `BTT_BattleMoveToEnemy` | 原样复用 |

Service 每 Tick 读取 `GetSmelterActor()`，同时写入 `ControlledPawn._CurrentBattleTarget` 和黑板 `TargetActor`。Task 只重写伤害结算：

```lua
local BTT_PvpAttack = UnLua.Class("Task.BTT_BattleAttack")
function BTT_PvpAttack:_ApplyDamageToTarget(attacker, target, targetData)
    PvpDamageResolver.ApplyAttackerHit(attacker, target)
end
```

动画、前摇、远程弹道、近战特效全部复用父类，避免维护两套攻击表现。

### 伤害与熔炉免伤

`PvpDamageResolver` 串起完整伤害链：`CalcDamage` → `OnBeforeDamaged`（免伤 Buff 在此生效）→ `AbsorbDamage` → `td.hp = math.max(td.hp - dmg, 0)`。随后播放受击特效、派发 `BATTLE_UNIT_DAMAGED`；HP 归零时调用 `target:OnBattleDeath()` 并通知 `Director:OnSmelterDestroyed(bm)`。

注意这里走的是 `OnBattleDeath`，不是 `OnBuildingDestroyed`，因此不会触发 `BATTLE_LOSE`。

免伤 Buff（900001）按"已损失血量 / 允许损失上限"线性提升减伤：`reduce = min(lost / max(maxLoss, 1), 1)`，最终伤害再被 `maxLoss - lost` 硬性钳制，保证不会超过目标血量。

- 大成功：`maxHpLoss = maxHp`，可打到 0，熔炉爆炸；
- 中/小成功：血量停在目标值附近，不会爆。

### 建筑覆盖

`BP_BattleBuildingBase:ReceiveBeginPlay` 只加一层 guard：

```lua
local ctx = require("Battle.Pvp.PvpBattleContext").GetActive()
local override = ctx and ctx:GetBuildingOverride(buildingTypeID)

local buildingLevel = override and override.Level or self:_GetBuildingLevel()
if buildingLevel <= 0 then return end

if override then
    stats.maxHp, stats.physAtk, stats.physDef = override.Hp, override.Atk, override.Def
end
self._PvpLevelOverride = override and override.Level
```

`GetBuildingOverride` 对 ctx 中不存在的建筑返回 `Level = 0`，因此 PVP 下未建造的建筑会直接隐藏且不注册。`_ApplyBattleModel` 用 `_PvpLevelOverride` 取代本地建筑等级，保证外观与数值一致。

### 跳过与清理顺序

1. HUD 跳过按钮 → `SkipBattle`，状态置 `Ending`；
2. `_StopAllBattleAI` 停掉所有 AI；
3. `PlayFinale`：大成功补播熔炉爆炸，其他档什么都不做；
4. `_FinishEnding` → `OnBattleEnded` 写 `_PendingPvpSettlement`；
5. 1 秒后过场遮罩，`SCENE_WILL_CHANGE` 触发 `FinishCleanup`；
6. `_RestorePlayerInputAfterEnding` 与准备阶段的禁输入配对；
7. `_ForceCleanup` 先 `Director:Dispose`：关 HUD、移除 Buff、清计时器、清 ctx；
8. 销毁战斗单位 → 恢复建筑引用/UI/天空/阴影 → `UnloadAppearId`；
9. `Session++` 让异步回调失效，`_Mode = Pve`，OpenLevel 回主城并结算。

配对要求：

- `PreloadAsync` 必须走 `_PreloadAppearIdsAsync`，外观才会登记到 `_PreloadedAppearIds` 并由 `_ForceCleanup` 统一卸载；
- Director 自己的计时器在 `Dispose` 中清理；
- 熔炉 Buff 必须在 `Dispose` 中主动 `RemoveBuff`，否则 `_ActiveBuffs` 会留下指向已销毁 Actor 的条目。

### 结算分支

`BP_BattleGM:OnBattleEnded` 在 PVP 下不写 `BattleResultData`，只把 `director:GetServerResult()` 暂存到 `GameInstance._PendingPvpSettlement`；回主城后 `BP_GM:_CheckBattleResult` 优先消费它，延迟调用 `PvpBattleModel:ShowSettlement(result)` 并直接 `return true`，避免再弹 PVE 结算。

### GM 入口

`pvp_battle` 命令接收 `grade`（1/2/3，默认 3），用 `PvpFakeDataBuilder.Build(grade)` 构造上下文，再调用 `OpenBattleLevel(ctx.LevelId, 0, false, ctx)`。输出为"异步PVP切换中, grade=N"。

## 5.11.5 踩坑排查与实施

| 风险 | 说明 | 处理 |
|---|---|---|
| 相机跟随建筑 | `PlayerCameraManager:GetBattleMode():SetFollowTarget()` 可能只接受 Character | 实测；不行则在熔炉位置放空 Actor 作为跟随点 |
| 跳过按钮点不到 | `DisableInput` 对 UMG/Slate 的影响需验证 | 被拦时只移除 `IMC_BattleMode` |
| UnLua 继承写法 | `UnLua.Class("Task.BTT_BattleAttack")` 需与项目现有继承方式一致 | 不支持则整份复制再改 |
| Buff 数据来源 | 900001 可能来自配表或 Lua | 先确认 `BattleBuffConfig` 的加载方式 |
| 闭包计时器 | `K2_SetTimerDelegate` 的闭包需缓存到 self | 封装成方法，便于 EndPlay 清理 |
| PVE 事件误发 | PVP 不应派发 `BATTLE_WIN/LOSE` | 走 `OnBattleDeath`，不派发事件 |
| 外观泄漏 | 进攻方外观未登记预加载表 | 统一走 `_PreloadAppearIdsAsync` |
| 直接开始 PVP | 建筑 BeginPlay 读不到 ctx | 先把 ctx 挂到 GameInstance 再 OpenLevel |

### 分阶段落地

| 阶段 | 内容 | 验收 |
|---|---|---|
| P0 | 常量、配置、Context、FakeBuilder、GM、ctx 跨场景、分支①③⑥ | 能进出 Battle_Arena，PVE 不变 |
| P1 | 建筑覆盖、Spawner、BT/Service/Task、相机与禁输入 | 进攻方冲熔炉，塔会攻击 |
| P2 | 免伤 Buff、Resolver、Director Tick/CheckEnd/Finale、分支②④ | 三档表现正确 |
| P3 | HUD、SkipBattle⑤、结算分支 | 跳过与大成功爆炸一致，回主城不弹 PVE 结算 |
| P4 | 对接真实 `PvpBattleSetup` | FakeBuilder 退化为兜底 |

## 5.11.6 检查清单

- [ ] `BattleConst` 增加 `BattleMode` 与 `PvpGrade`；
- [ ] `OpenBattleLevel` 透传并保存 `pvpCtx`；
- [ ] `StartBattleInArena` 正确创建/清空 Director；
- [ ] 六个分支都有 PVE 守卫；
- [ ] 建筑 BeginPlay 能读到 ctx 并正确隐藏/覆盖；
- [ ] 进攻方进入 `_EnemyActors`，死亡能被统一移除；
- [ ] PVP 不派发 PVE 胜负事件；
- [ ] 免伤 Buff 的 `maxHpLoss` 与 Grade 匹配；
- [ ] `Dispose` 关闭 HUD、移除 Buff、清理计时器与 ctx；
- [ ] 跳过流程中 `RestorePlayerInput` 与 Prepare 的禁输入配对；
- [ ] 结算只读服务器结果。

## 5.11.7 相关章节

- 战斗模式与生命周期骨架见 [5.2 战斗生命周期与关卡流送](02-战斗生命周期与关卡流送.md)；
- 建筑血条在 PVP 下的接入见 [5.8 建筑血条系统](08-建筑血条系统.md)；
- 行为树、Service、BTT 的通用写法见 [战斗AI行为树与决策](../08-寻路、AI与性能优化/02-战斗AI行为树与决策.md)；
- GM 命令框架见 [GM命令系统与扩展](../11-工具链与编辑器扩展/02-GM命令系统与扩展.md)；
- 用 GM 触发 PVP 见 [5.12 战斗测试GM与调试](12-战斗测试GM与调试.md)。

## 来源

- `TDD/异步PVP实现.md`：第 0 节模式分支动机、第 1 节需求落地、第 2 节完整时序与结束条件、第 3–4 节模块与类关系、第 5.1–5.11 节配置/上下文/六个分支/Director/生成/AI/伤害/免伤/建筑覆盖/跳过清理/GM、第 6 节文件清单、第 7 节分阶段计划、第 8 节待验证项。

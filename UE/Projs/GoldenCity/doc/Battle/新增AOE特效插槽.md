The user wants a detailed implementation plan. Let me think through all the changes needed carefully.

## Changes needed:

### 1. `BattleSkillConfig.lua`
- Add `aoePersistVFX` and `aoeVFXScale` fields to `_BuildSkillFromRow`
- Add them to the field documentation at the top of the Skills table definition
- Add them to the hardcoded Skills entries (optional, but good for consistency)

### 2. `BattleSkillManager.lua`
- In the skill instance structure (in `RegisterUnit`), add a field for tracking the aoePersistVFX component reference: `aoePersistVFXComp`
- In `_StartCast`, no change needed for VFX (VFX is spawned when hitting starts)
- In `_TickUnit`, when transitioning from PreDelay to Hitting (first hit), spawn the aoePersistVFX if configured
- In `_OnSkillFinished`, destroy the aoePersistVFX comp if it exists
- The spawning: use `SpawnVFXAutoRecycle` at `instance.aoeCenter` with `aoeVFXScale` and a long duration (hitting phase total duration)
  - But wait, `SpawnVFXAutoRecycle` is auto-recycle based on duration. We need explicit destroy control.
  - Let me look at how `SpawnVFXAutoRecycle` works...
  - Actually, looking at the code, `_SpawnAttachedVFX` uses `SpawnVFXAutoRecycle` with a `duration` parameter. This means the VFX auto-destroys after that duration.
  - For the persist VFX, we want it to last exactly the hitting phase duration, then be destroyed when hitting ends. We could:
    a. Spawn it with `duration = hitDuration` (auto-recycle) - simplest, no cleanup needed
    b. Spawn it with some long duration and manually destroy in `_OnSkillFinished`
  
  Option (a) is simplest and doesn't require storing a reference. We just need to calculate the hitting phase total duration: `(hitCount - 1) * hitInterval`. The first hit happens at t=0, so the total hitting duration is `(hitCount - 1) * hitInterval`.

  Wait, let me think again about when exactly to spawn it. The first hit happens at the transition from PreDelay to Hitting. So we should spawn the persist VFX at that same moment.

  Actually, looking at the code flow:

  ```lua
  -- PreDelay → Hitting transition
  if instance.preTimer >= instance.cfg.preDelay then
      instance.state = SkillState.Hitting
      instance.hitTimer = 0
      instance.hitsDone = 0
      self:_DoHit(actor, instance)
  end
  ```

  The persist VFX should be spawned when the first hit happens. But spawning it inside `_DoHit` means it would be spawned every hit (for hitCount > 1). We need to spawn it only once.
  
  Better approach: spawn it during the PreDelay → Hitting transition, before calling `_DoHit`. Or use a flag like `instance.aoePersistVFXDone`.

  Actually the cleanest is to add the spawn logic right at the transition point in `_TickUnit`:

  ```lua
  if instance.preTimer >= instance.cfg.preDelay then
      instance.state = SkillState.Hitting
      instance.hitTimer = 0
      instance.hitsDone = 0
      
      -- NEW: Spawn AoE persist VFX
      if cfg.aoePersistVFX and instance.aoeCenter then
          local vfxAsset = SafeLoadAsset(cfg.aoePersistVFX, actor)
          if vfxAsset then
              local hitDuration = (cfg.hitCount - 1) * cfg.hitInterval
              local scale = cfg.aoeVFXScale or 1.0
              local vfxScale = UE.FVector(scale, scale, scale)
              _GDC.BattleProjectileManager:SpawnVFXAutoRecycle(
                  actor, vfxAsset, instance.aoeCenter,
                  UE.FRotator(0, 0, 0), vfxScale, hitDuration
              )
          end
      end
      
      self:_DoHit(actor, instance)
  end
  ```

  Wait, but `SpawnVFXAutoRecycle` might not exist or might work differently. Let me check...

  It's used in `_SpawnAttachedVFX` line 891 and `_DoAOEHit` line 523. So it does exist. It takes: (attacker, vfxAsset, worldLocation, rotation, scale, lifetime).

  For the persist VFX lifetime: the hitting phase from first hit to last hit is `(hitCount - 1) * hitInterval`. But there might be a slight timing difference since the PostDelay starts after the last hit. The VFX should ideally last until the Hitting phase ends (when PostDelay starts). Let me think...

  Actually, the Hitting phase lasts exactly `(hitCount - 1) * hitInterval` seconds (from first hit to the moment PostDelay begins). The last hit happens at `(hitCount - 1) * hitInterval` seconds after the first hit, and then immediately PostDelay starts. So the VFX lifetime should be:
  
  `(hitCount - 1) * hitInterval` + some buffer? 
  
  No, the VFX should last exactly the hitting phase duration. If it auto-destroys right as PostDelay starts, that's fine. The duration is `(hitCount - 1) * hitInterval`.

  Actually wait - what if hitCount=1? Then `(1-1) * hitInterval = 0`. The VFX would have 0 lifetime. That's bad. For hitCount=1, we should give it some minimum duration. But for 弹幕雨, hitCount=7, so `(7-1)*0.5 = 3.0s`, which is fine.

  For safety, we could use: `math.max((cfg.hitCount - 1) * cfg.hitInterval, cfg.hitInterval or 1.0)`. Or simply pass a very long duration since `SpawnVFXAutoRecycle` will auto-recycle... but we want the VFX to end when the skill ends. Hmm.

  Actually, let me reconsider. `SpawnVFXAutoRecycle` probably adds the component to an auto-recycle pool. The VFX will be cleaned up after `lifetime` seconds. If we pass the exact hitting phase duration, the VFX will naturally disappear right as PostDelay starts. That's the desired behavior.

  For edge case hitCount=1 with hitInterval=0: we should default to something like 1.0s or just not spawn if the duration would be 0.

  Let me finalize: spawn at the PreDelay→Hitting transition, with lifetime = `(hitCount-1) * hitInterval`, minimum default ~1.0s.

### 3. `_OnSkillFinished` - no change needed

Since we're using auto-recycle with duration, we don't need to manually destroy. The VFX will auto-destroy when its lifetime expires.

But wait, there's a subtlety. If the unit is stunned during the hitting phase, the state machine might not complete properly. Let me check...

Looking at `_TickUnit`:
```lua
if actor._IsStunned then
    goto nextUnit
end
```

If stunned, the unit's tick is skipped entirely. The VFX would still be running (it's auto-managed), and when `_OnSkillFinished` eventually runs (if it ever does), there's nothing to clean up. The auto-recycle handles this - the VFX will destroy itself after its lifetime regardless.

Actually wait, what if the unit dies during Hitting? Let me check:
```lua
if not actor._BattleData or actor._BattleData.hp <= 0 then
    goto nextUnit
end
```

Same - tick is skipped. The VFX auto-recycles on its own. Good, no issue.

But what if the actor itself is destroyed? The VFX is spawned as a child component of the `BattleProjectileManager` system, not attached to the actor. So actor destruction shouldn't cause issues either.

OK so the plan is:

### File 1: `BattleSkillConfig.lua`

1. Add `aoePersistVFX` and `aoeVFXScale` to the field documentation (lines 38-61)
2. Add to `_BuildSkillFromRow` return table
3. Optionally add default values to hardcoded Skills entries

### File 2: `BattleSkillManager.lua`

1. In `_TickUnit`, at the PreDelay→Hitting transition (around line 313-318), add the persist VFX spawn logic
2. No changes to `_DoHit` or `_DoAOEHit` (hitVFX stays as-is)
3. No changes to `_OnSkillFinished`

### File 3: `策划配置指南_战斗技能与Buff.md`

1. Add field documentation for `aoePersistVFX` and `aoeVFXScale`

### File 4: Excel `F战斗技能表.xlsx` (技能配置 Sheet)

1. Add two new columns: `AoePersistVFX` and `AoeVFXScale`

### File 5: Proto / JSON

1. If there's a proto definition for UnitSkillCfg, add the fields
2. The `_BuildSkillFromRow` in Lua reads `row.AoePersistVFX` and `row.AoeVFXScale`, so the Excel→JSON/binary pipeline needs to include these

Let me also check if there's a proto file for this...

Let me look at the UnitSkillCfg.json to see what proto fields exist.

Actually, let me also look at the _BuildSkillFromRow function more carefully and the current UnitSkillCfg.json.

Let me write the plan now. I don't need to read additional files - the _BuildSkillFromRow is clear and I can infer the proto structure from the field names used.

Let me write a detailed implementation plan.
Interesting! There's already a skill "谢幕之雨" (SkillID=1020003) that has:
- AoeRadius: 200
- AoeShape: 1 (Circle)
- HitCount: 1 (only one hit!)
- HitInterval: 3
- ProjectileVFX path

But this current config has HitCount=1 and HitInterval=3, which doesn't make sense for a sustained barrage. Also, it has a ProjectileVFX but since it's AoE (aoeRadius=200>0), the ProjectileVFX will never be used (AoE skills skip _PlaySkillVFX).

So the user is now asking to enhance this system to properly support the 弹幕雨 type skill. 

Now let me also note that the JSON has certain fields. For the new fields:
- `AoePersistVFX` - new string field
- `AoeVFXScale` - new float field

These need to be added to the Excel→JSON pipeline and the Lua code.

Let me now write a thorough, detailed implementation plan.

Let me also reconsider: where exactly to spawn the persist VFX. I said at the PreDelay→Hitting transition in _TickUnit. But actually, looking at the code flow:

```lua
-- PreDelay → Hitting
if instance.preTimer >= instance.cfg.preDelay then
    instance.state = SkillState.Hitting
    instance.hitTimer = 0
    instance.hitsDone = 0
    self:_DoHit(actor, instance)  -- This triggers _DoAOEHit which spawns hitVFX
end
```

The persist VFX should be spawned right here, before or after `_DoHit`. I'll put it right after entering Hitting state but before `_DoHit` so the persist VFX appears at the same time as the first hit.

Actually, better to put it after `_DoHit` so the persist VFX doesn't block or interfere with anything. Or before... it doesn't really matter since it's async Niagara system spawn.

Let me put it right at the transition point:

```lua
if instance.preTimer >= instance.cfg.preDelay then
    instance.state = SkillState.Hitting
    instance.hitTimer = 0
    instance.hitsDone = 0
    
    -- Spawn AoE persist VFX (弹幕雨等持续范围特效)
    if cfg.aoePersistVFX and instance.aoeCenter and _GDC.BattleProjectileManager then
        local vfxAsset = SafeLoadAsset(cfg.aoePersistVFX, actor)
        if vfxAsset then
            local hitDuration = (cfg.hitCount - 1) * (cfg.hitInterval or 0)
            if hitDuration <= 0 then hitDuration = 1.0 end  -- 最少1秒保底
            local scaleVal = cfg.aoeVFXScale or 1.0
            _GDC.BattleProjectileManager:SpawnVFXAutoRecycle(
                actor, vfxAsset, instance.aoeCenter,
                UE.FRotator(0, 0, 0), UE.FVector(scaleVal, scaleVal, scaleVal), hitDuration
            )
        end
    end
    
    self:_DoHit(actor, instance)
end
```

This is clean. The VFX auto-recycles after the hitting phase duration. No need to track or destroy it manually.

Now let me write the full plan.
很好，我看到 JSON 里已经有一个 "谢幕之雨" (SkillID=1020003) 的雏形了，但 `HitCount=1, HitInterval=3` 且 `aoeRadius=200` 明显是占位数据。现在来写完整的实施计划。

---

## 实施计划：弹幕雨技能 — 新增 `aoePersistVFX` / `aoeVFXScale`

### 涉及文件一览

| 文件 | 改动类型 | 改动量 |
|------|---------|--------|
| `BattleSkillConfig.lua` | 新增字段解析 | +3 行 |
| `BattleSkillManager.lua` | 新增VFX生成逻辑 | +10 行 |
| `策划配置指南_战斗技能与Buff.md` | 文档补充 | +20 行 |
| `F战斗技能表.xlsx` (技能配置Sheet) | 新增2列 | — |
| `UnitSkillCfg.json` (导表产物) | 自动生成 | — |

---

### 文件 1：`BattleSkillConfig.lua`

#### 1.1 更新字段文档（第 38-61 行）

在现有字段说明末尾补充：

```lua
--   aoePersistVFX : AoE持续范围特效路径（命中阶段开始→结束循环播放，用于弹幕雨/火焰风暴等）nil=无
--   aoeVFXScale   : AoE范围特效缩放系数（默认1.0，用于匹配aoeRadius的视觉大小）
```

#### 1.2 更新 `_BuildSkillFromRow`（第 137-158 行）

在两处 `return` 中各加一行：

```lua
-- 硬编码 Skills 表（第 65-113 行的示例技能配置中）已有字段不变，新字段可选添加默认值
-- 实际只需改 _BuildSkillFromRow：

local function _BuildSkillFromRow(row, buffList)
    if not row then return nil end
    return {
        ...
        hitVFX        = _NilIfEmpty(row.HitVFX),
        -- ↓ 新增两行
        aoePersistVFX = _NilIfEmpty(row.AoePersistVFX),
        aoeVFXScale   = row.AoeVFXScale or 1.0,
    }
end
```

---

### 文件 2：`BattleSkillManager.lua`

#### 2.1 改动点：`_TickUnit` — PreDelay→Hitting 过渡（第 310-318 行）

当前代码：

```310:318:f:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\Battle\BattleSkillManager.lua
    elseif state == SkillState.PreDelay then
        -- 前摇计时
        instance.preTimer = instance.preTimer + dt
        if instance.preTimer >= instance.cfg.preDelay then
            -- 前摇结束，进入命中阶段，立即触发第一次命中
            instance.state = SkillState.Hitting
            instance.hitTimer = 0
            instance.hitsDone = 0
            self:_DoHit(actor, instance)
        end
```

改为：

```lua
    elseif state == SkillState.PreDelay then
        -- 前摇计时
        instance.preTimer = instance.preTimer + dt
        if instance.preTimer >= instance.cfg.preDelay then
            -- 前摇结束，进入命中阶段
            instance.state = SkillState.Hitting
            instance.hitTimer = 0
            instance.hitsDone = 0

            -- 生成AoE持续范围特效（弹幕雨等）
            if cfg.aoePersistVFX and instance.aoeCenter and _GDC.BattleProjectileManager then
                local persistAsset = SafeLoadAsset(cfg.aoePersistVFX, actor)
                if persistAsset then
                    -- 命中阶段总时长 = (HitCount-1) × HitInterval
                    local hitDuration = (cfg.hitCount - 1) * (cfg.hitInterval or 0)
                    if hitDuration <= 0 then hitDuration = 1.0 end
                    local s = cfg.aoeVFXScale or 1.0
                    _GDC.BattleProjectileManager:SpawnVFXAutoRecycle(
                        actor, persistAsset, instance.aoeCenter,
                        UE.FRotator(0, 0, 0), UE.FVector(s, s, s), hitDuration
                    )
                end
            end

            -- 立即触发第一次命中（hitVFX照常播放）
            self:_DoHit(actor, instance)
        end
```

**无需改动 `_OnSkillFinished`**：VFX 通过 `SpawnVFXAutoRecycle` 的 `lifetime` 参数自动回收，无需手动销毁。即使单位眩晕/死亡导致 tick 跳过，VFX 也会自行消失。

**无需改动 `_DoAOEHit`**：`hitVFX` 逻辑不变，每段命中照常播放。

---

### 文件 3：`策划配置指南_战斗技能与Buff.md`

在 「4. 技能配置表」的字段说明表中新增两行（第 184 行之后）：

```markdown
| 19 | AoE持续特效路径 | AoePersistVFX | 字符串 | AoE技能命中阶段**全程循环**播放的范围特效，空=无。用于弹幕雨、火焰风暴等持续范围技能 |
| 20 | AoE特效缩放 | AoeVFXScale | 小数 | AoePersistVFX 的缩放系数，默认 `1.0`。填 `2.0` 即放大两倍 |
```

> ⚠️ 后续序号顺延（原来的 15~18 不变，新增 19、20）

并在时间线图中补充说明：

```markdown
               ↑ 若配了 AoePersistVFX，在此时生成 → 在命中阶段结束时自动销毁
```

---

### 文件 4：Excel `F战斗技能表.xlsx` → 技能配置 Sheet

在第 2 行（proto字段名行）新增两列：

| 列 | 第1行（中文名） | 第2行（proto字段名） | 第3行起 |
|----|----------------|---------------------|---------|
| 新列 | AoE持续特效路径 | AoePersistVFX | 字符串路径或留空 |
| 新列 | AoE特效缩放 | AoeVFXScale | 小数，默认1.0 |

---

### 弹幕雨技能最终配置

#### UnitSkillCfg（技能配置）

```json
{
    "AnimKey": "attack",
    "AoePersistVFX": "/Game/VFX/Niagara_VFX/NiagaraCharacterskill/Lord/NS_Lord_RainBullets_AOE.NS_Lord_RainBullets_AOE",
    "AoeRadius": 200,
    "AoeShape": 1,
    "AoeVFXScale": 1.0,
    "CastRange": 1000,
    "CastVFX": "/Game/VFX/Niagara_VFX/NiagaraCharacterskill/Lord/NS_Lord_RainBulletsSkill02_001.NS_Lord_RainBulletsSkill02_001",
    "Cooldown": 12,
    "DamageRate": 0.8,
    "HitCount": 7,
    "HitInterval": 0.5,
    "HitVFX": "/Game/VFX/Niagara_VFX/NiagaraCharacterskill/Lord/NS_Lord_Hit_001.NS_Lord_Hit_001",
    "Name": "谢幕之雨",
    "PostDelay": 0.3,
    "PreDelay": 0.6,
    "SeekType": 1,
    "SkillID": 1020003,
    "TargetType": 2
}
```

| 字段 | 值 | 说明 |
|------|-----|------|
| PreDelay | 0.6 | 举枪动画0.4s + 子弹飞行0.2s 合并 |
| PostDelay | 0.3 | 收枪 |
| HitCount | 7 | 3s内7次伤害 |
| HitInterval | 0.5 | 每0.5s判定一次 |
| AoeRadius | 200 | 圆形范围200cm |
| AoeShape | 1 | Circle |
| DamageRate | 0.8 | 每次伤害系数（7次累计5.6倍攻击力） |
| ProjectileVFX | **留空** | AoE不走投射物，无需填 |
| AoePersistVFX | 弹幕雨持续粒子 | 命中阶段全程循环 |
| HitVFX | 受击特效 | 每0.5s播一次，不变 |
| Cooldown | 12 | 按需调整 |

---

### 时间线总结

```
0.0s ──────────── 0.6s ────────────────────────── 3.6s ──── 3.9s ──── ... ──── 15.9s
   PreDelay 0.6s    │   Hitting 3.0s               PostDelay  Cooldown 12s   下一发
   举枪+射击+飞行    │   HitCount=7, Interval=0.5    0.3s收枪
                    ├─ aoePersistVFX spawn (lifetime=3.0s) ──→ auto-destroy
                    ├─ hit 0: hitVFX + AoE伤害判定
                    ├─ hit 1 (0.5s): hitVFX + AoE伤害判定
                    ├─ hit 2 (1.0s): hitVFX + AoE伤害判定
                    ├─ hit 3 (1.5s): ...
                    ├─ hit 4 (2.0s): ...
                    ├─ hit 5 (2.5s): ...
                    └─ hit 6 (3.0s): hitVFX + AoE伤害判定 → 进入PostDelay
```

---

### 改动量总计

| 文件 | 新增 | 修改 | 
|------|------|------|
| `BattleSkillConfig.lua` | +2 行 | 文档注释 +2 行 |
| `BattleSkillManager.lua` | +10 行 | 0 |
| `策划配置指南.md` | +15 行 | 序号顺延 |
| Excel | +2 列 | 0 |

纯增量改动，不破坏任何现有技能。可以切换 Craft 模式开始实施了。
# 5.6 技能特效挂点与AOE插槽

> 特效能不能挂对位置，取决于三件事：Socket 是否存在于骨骼、配置是否指向正确的 Socket、生成时机是否与技能阶段对齐。

## 背景

战斗特效分两类放置方式：**挂载型**跟随角色或武器（施法光效、Buff 光环、护盾、武器发光），必须有 Socket；**世界型**固定在战场某点（AOE 范围、弹幕雨、脚下法阵），用世界坐标，不跟随角色。两者走不同的生成路径与配置字段。最常见的问题不是"特效没做出来"，而是"特效挂在脚底""武器偏出右手""AOE 范围与判定半径不一致"，都可以从 Socket、配置、生成时机三条线排查。

## 核心原理

### Socket 分类

项目的 Socket 按用途分三类，命名上可以区分：

```mermaid
graph TD
    R["角色 SkeletalMesh"] --> F["FireSocket<br/>特效发射/施法挂点"]
    R --> H["HitSocket<br/>受击点"]
    R --> W["WeaponSocket<br/>武器挂点"]
    R --> B["BodySocket<br/>身体中心（通用兜底）"]

    F --> F1["FX_Gun_RSocket<br/>右手枪口"]
    F --> F2["FX_Gun_LSocket<br/>左手枪口"]
    F --> F3["FX_GunSocket<br/>通用步枪枪口"]
    F --> F4["FX_Gun_Socket<br/>骷髅弓手武器枪口"]
    F --> B

    H --> H1["FX_BodySocket<br/>身体中心（默认）"]
    H --> H2["socket_back<br/>背部"]

    W --> W1["socket_hand_r<br/>右手（单手）"]
    W --> W2["socket_hand_l<br/>左手（双手）"]
    W --> W3["socket_hand_r_2h<br/>右手（双手武器）"]
```

### FireSocket 与 HitSocket

`BattleVFXConfig.lua` 中的定义：

```lua
BattleVFXConfig.FireSocket = {
    GUN_R     = "FX_Gun_RSocket",   -- 右手枪口发射点
    GUN_L     = "FX_Gun_LSocket",   -- 左手枪口发射点
    BODY      = "FX_BodySocket",    -- 身体中心发射点
    Default   = "FX_Gun_RSocket",   -- 默认发射点
    ShotGun   = "FX_GunSocket",     -- 通用步枪枪口
    Enemy_005 = "FX_Gun_Socket",    -- 骷髅弓手武器发射点
}

BattleVFXConfig.HitSocket = {
    BODY    = "FX_BodySocket",      -- 身体中心受击点
    BACK    = "socket_back",        -- 背部受击点
    Default = "FX_BodySocket",      -- 默认受击点
}
```

| 类别 | Socket | 位置 | 典型使用者 |
|------|--------|------|-----------|
| 发射 | `FX_Gun_RSocket` | 右手枪口 | 领主（`AppearID=1`） |
| 发射 | `FX_Gun_LSocket` | 左手枪口 | 代码中定义，备用 |
| 发射 | `FX_GunSocket` | 通用步枪枪口 | 居民远程（`AppearID=3`）、英雄 1（`AppearID=100001`） |
| 发射 | `FX_Gun_Socket` | 骷髅弓手武器枪口 | 普通远程怪（`AppearID=200002`） |
| 发射/通用 | `FX_BodySocket` | 身体中心 | 所有角色 |
| 受击 | `FX_BodySocket` | 身体中心 | 所有角色（默认） |
| 受击 | `socket_back` | 背部 | 备用 |

注意 `FX_GunSocket` 与 `FX_Gun_Socket` 只差一个下划线，是两个不同的 Socket，分别配在不同单位上。复制配置时最容易在这里出错。

### WeaponSocket

```lua
BattleConfig.WeaponSockets = {
    HAND_R    = "socket_hand_r",     -- 右手（单手武器：棍棒、剑等）
    HAND_L    = "socket_hand_l",     -- 左手（双手武器：火枪等）
    HAND_R_2H = "socket_hand_r_2h",  -- 右手（双手武器：斧头、长矛等）
}
```

三者不是"左右手"这么简单，而是按武器握持方式区分。散弹枪属于火枪类双手武器，注释明确把 `socket_hand_l` 标为"双手武器：火枪等"；如果配表仍用 `socket_hand_r`，武器可能出现在单手位置并产生偏移。

### Buff 粒子三阶段与挂点

Buff 的粒子统一挂到角色骨骼，由 `AttachSocket` 指定；留空时回退 `FX_BodySocket`：

```lua
local socketName = cfg.attachSocket or BattleVFXConfig.HitSocket.Default or "FX_BodySocket"
```

| 阶段 | 字段 | 生成时机 | 生命周期 |
|------|------|----------|----------|
| 添加 | `AddVFX` | `AddBuff` 成功时 | `AddVFXDuration`，0=资产默认 |
| 持续 | `AttachVFX` | 添加后延迟 `AttachVFXDelay` 秒 | 跟随 Buff `Duration`，移除时销毁 |
| 移除 | `RemoveVFX` | `RemoveBuff` 时 | `RemoveVFXDuration`，0=资产默认 |

持续特效的实现是"挂载一个 NiagaraComponent，记在 Buff 实例的 `_vfxComp` 上"，移除时 `Deactivate` + `K2_DestroyComponent`。因此：

- 重复添加且 `RefreshOnAdd=true` 时，不能重复挂载，否则会叠出多个光环；
- Buff 被驱散/目标死亡时也必须走移除路径，否则组件残留；
- `AttachVFXDelay` 的延迟生成必须可取消，Buff 提前结束时不能把特效补挂上去。

Buff 特效推荐挂点：

| 优先级 | Socket | 场景 |
|--------|--------|------|
| 推荐 | `FX_BodySocket` | 护盾、灼烧、减速光环等全身效果 |
| 备选 | `socket_back` | 翅膀、背包、背部光环 |
| 特殊 | `FX_Gun_RSocket` 等 | 只在该 Buff 需要从武器位置发出时使用 |

### AOE 持续特效插槽

AOE 技能的范围表现曾经只能靠 `HitVFX` 每次命中闪一下，无法表达"弹幕雨持续 3 秒"这类效果。为此新增两个字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `AoePersistVFX` | string | 命中阶段全程循环的范围特效路径 |
| `AoeVFXScale` | float | 范围特效缩放，默认 `1.0`，不影响 `HitVFX` |

生成时机不是 `_StartCast`，而是 `PreDelay → Hitting` 的过渡点：此时 AOE 中心已确定，第一次命中即将发生。生命周期用命中阶段跨度计算：

```text
hitDuration = (HitCount - 1) × HitInterval
```

首次命中在进入 `Hitting` 的当帧，最后一次命中后立即进入 `PostDelay`，所以持续特效正好覆盖命中阶段。`HitCount=1` 时公式结果为 0，必须保底（例如 1 秒），否则特效会生成后立刻消失。

### AOE 时间线

```text
0.0s ─── PreDelay 0.6s ─── 0.6s ─────────── Hitting 3.0s ─────────── 3.6s ── PostDelay 0.3s ── 3.9s
         起手/施法特效            │   HitCount=7, HitInterval=0.5      收招
                                  ├─ aoePersistVFX spawn，lifetime=3.0s
                                  ├─ hit 0：hitVFX + AOE 伤害
                                  ├─ hit 1（0.5s）
                                  ├─ ...
                                  └─ hit 6（3.0s）→ auto-destroy
```

### 挂载型特效的生成路径

```mermaid
flowchart TD
    A["技能/Buff 配置"] --> B{"特效类型"}
    B -->|施法| C["_SpawnAttachedVFX(actor, asset, 'fire', 1.0)"]
    B -->|命中| D["_SpawnAttachedVFX(target, asset, 'hit', 0.8)"]
    B -->|Buff| E["BattleBuffManager:_AttachBuffVFX()"]
    B -->|AOE| F["SpawnVFXAutoRecycle(actor, asset, aoeCenter, rot, scale, life)"]

    C --> G["取单位 fireSocket"]
    D --> H["取单位 hitSocket"]
    E --> I["取 cfg.attachSocket，兜底 FX_BodySocket"]
    G --> J{"Socket 存在?"}
    H --> J
    I --> J
    J -->|是| K["SpawnSystemAttached 到 Mesh"]
    J -->|否| L["回退：世界坐标或身体中心"]
    F --> M["世界坐标生成，自动回收"]
```

`_SpawnAttachedVFX` 当前只接受 `"fire"` / `"hit"` 两种语义，内部再去单位配置取对应 Socket。要支持任意 Socket，需要把参数改成显式 Socket 名。

## 实现与调用链

### 武器挂载数据流

```mermaid
graph TD
    A["UnitAppearCfg.json<br/>WeaponMesh / WeaponSocket"] --> B["BattleUnitConfig<br/>_BuildAppearanceFromCfg"]
    B --> C["_unitCache 单位配置"]
    C --> D["BP_BattleUnit:AttachWeapon()"]
    D --> E{"有 weaponMesh?"}
    E -->|否| F["跳过挂载"]
    E -->|是| G["加载武器资产，创建 MeshComponent"]
    G --> H["K2_AttachToComponent<br/>Mesh + socket_hand_r（默认）"]
    H --> I["self._WeaponComp"]

    J["BattleFireUtil.GetFireLocation()"] --> K{"fireFromWeapon?"}
    K -->|是| L["武器组件上的 FireSocket"]
    L -->|不存在| M["角色 SK 的 WeaponSocket"]
    M -->|不存在| N["Actor 位置 + Z+80"]
```

挂载代码的关键部分：

```lua
function BP_BattleUnit:AttachWeapon(weaponMeshPath, socketName)
    if not weaponMeshPath then
        if self._UnitConfigId then
            local unitCfg = BattleUnitConfig.GetUnit(self._UnitConfigId)
            if unitCfg then
                weaponMeshPath = unitCfg.weaponMesh
                socketName = socketName or unitCfg.weaponSocket
            end
        end
    end

    if not weaponMeshPath then
        return  -- 无武器配置，跳过
    end

    socketName = socketName or BattleConfig.WeaponSockets.HAND_R

    -- 加载武器资产并创建组件
    -- ...

    weaponComp:K2_AttachToComponent(
        mesh, socketName,
        UE.EAttachmentRule.SnapToTarget,
        UE.EAttachmentRule.SnapToTarget,
        UE.EAttachmentRule.SnapToTarget,
        true)
    self._WeaponComp = weaponComp
end
```

`SnapToTarget` 表示武器组件的 Transform 直接对齐 Socket，不做相对偏移。因此武器是否握在手里，完全取决于"Socket 的位置/旋转"与"武器模型 pivot"是否匹配，代码不做二次校正。

### 居民远程武器配置

`UnitAppearCfg` 中居民远程（`AppearID=3`）的配置：

```json
{
  "AppearID": 3,
  "Name": "居民远程",
  "MeshPath": "/Game/Characters/Meshes/CH_Hero_002/SK_CH_Hero_002.SK_CH_Hero_002",
  "WeaponMesh": "/Game/Characters/Meshes/Prop/SK_ShotGun.SK_ShotGun",
  "WeaponSocket": "socket_hand_r",
  "FireFromWeapon": true,
  "FireSocket": "FX_GunSocket"
}
```

链路：

1. `BattleManager:_SpawnAllies()` 生成远程居民后调用 `actor:AttachWeapon()`。
2. `AttachWeapon` 从单位配置读取 `weaponMesh` 与 `weaponSocket`。
3. 散弹枪挂到 `SK_CH_Hero_002` 的 `socket_hand_r`。
4. 发射时 `GetFireLocation` 优先找武器组件上的 `FX_GunSocket`，找不到则回退角色 SK 的 `socket_hand_r`。

### 武器偏移的排查

代码链路本身没有明显错误，偏移通常来自资源或配表。按优先级排查：

| 优先级 | 排查项 | 操作 |
|--------|--------|------|
| P0 | 角色骨骼 Socket 位置 | 打开 `SK_CH_Hero_002` 的 Skeleton Tree，检查 `socket_hand_r` 相对手部骨骼的 Transform |
| P0 | 武器模型 pivot | 打开 `SK_ShotGun`，确认原点在握柄而不是枪身中心/枪口 |
| P1 | Socket 选型 | 散弹枪是双手火枪，尝试 `socket_hand_l` 或 `socket_hand_r_2h` |
| P1 | AnimBP 影响 | 暂时禁用 AnimBP，确认 IK/手部动画是否改变了实际握持位置 |
| P1 | 缩放 | 角色缩放到 0.9 时，武器是否需要相对缩放 |
| P2 | 武器组件上的 FireSocket | 武器资产是否定义了 `FX_GunSocket`，没有则会回退到角色 Socket |

另一个已知缺陷是领主没有武器挂载：`BP_BattleLord` 没有 `AttachWeapon` 方法，`_SpawnLord()` 也没有调用，且领主的外观配置没有 `WeaponMesh`。如果领主需要持枪，必须补齐"配置 `WeaponMesh/WeaponSocket` + 生成后调用挂载"两条链路，不能只改其中一条。

### AOE 持续特效的生成代码

```lua
elseif state == SkillState.PreDelay then
    instance.preTimer = instance.preTimer + dt
    if instance.preTimer >= cfg.preDelay then
        instance.state = SkillState.Hitting
        instance.hitTimer = 0
        instance.hitsDone = 0

        if cfg.aoePersistVFX and instance.aoeCenter and _GDC.BattleProjectileManager then
            local persistAsset = SafeLoadAsset(cfg.aoePersistVFX, actor)
            if persistAsset then
                local hitDuration = (cfg.hitCount - 1) * (cfg.hitInterval or 0)
                if hitDuration <= 0 then hitDuration = 1.0 end
                local s = cfg.aoeVFXScale or 1.0
                _GDC.BattleProjectileManager:SpawnVFXAutoRecycle(
                    actor, persistAsset, instance.aoeCenter,
                    UE.FRotator(0, 0, 0), UE.FVector(s, s, s), hitDuration)
            end
        end

        self:_DoHit(actor, instance)
    end
```

设计要点：

- 只在 `PreDelay → Hitting` 生成一次，不能放进 `_DoHit`，否则多段技能会生成 N 个重叠特效。
- 用 `SpawnVFXAutoRecycle` 的 lifetime 自动回收，不需要在 `_OnSkillFinished` 手动销毁。即使单位眩晕、死亡导致状态机不再推进，特效也会自行消失。
- 缩放同时作用于 X/Y/Z，保持范围特效不变形；它不影响 `AoeRadius` 的伤害判定，视觉半径与逻辑半径需要美术/策划对齐。
- `AoeVFXScale` 只影响持续特效，不影响 `HitVFX`。

### 多插槽改造建议

`AoePersistVFX` 是单值，不是数组：一个 AOE 技能目前只能有一个持续范围特效。需要"火雨 + 地面灼烧 + 边缘光环"三层时，只能在 Niagara 内部组合，或者把字段扩展为数组。

统一把"一个技能一个特效"升级为"一个技能一组挂载项"：

```lua
castVFXs = {
    { path = "...", socket = "FX_Gun_LSocket", scale = 1.0, delay = 0.0, duration = 1.2 },
    { path = "...", socket = "FX_Gun_RSocket", scale = 1.0, delay = 0.0, duration = 1.2 },
    { path = "...", socket = "FX_BodySocket",  scale = 1.5, delay = 0.3, duration = 2.0 },
}
```

执行层需要：

1. `_SpawnAttachedVFX` 接受显式 `socketName`，并在生成前 `DoesSocketExist` 校验；
2. 每项独立计时，技能结束或单位死亡时统一回收；
3. 对不存在的 Socket 回退到 `FX_BodySocket`，而不是直接丢弃；
4. 限制单技能挂载数量，避免同屏粒子失控。

## 踩坑排查

| 现象 | 原因 | 处理 |
|------|------|------|
| 特效挂在脚底 | Socket 名拼错，回退到 Actor 位置 | 检查 `DoesSocketExist`，统一用常量而非手写字符串 |
| 武器偏移 | Socket 位置、武器 pivot、双手 Socket 选型不匹配 | 按 P0~P2 顺序排查资源与配表 |
| 武器不出现在领主手上 | 领主无 `AttachWeapon`、无 `WeaponMesh` | 补齐配置与生成调用 |
| Buff 光环叠多层 | 重复添加时重复挂载 | 刷新时复用已有 `_vfxComp` |
| Buff 结束后特效残留 | 移除路径未调用 `_DetachBuffVFX` | 死亡/驱散也走统一移除 |
| 延迟特效在 Buff 结束后才出现 | 延迟定时器未取消 | 移除时取消挂载计时 |
| AOE 特效只闪一下 | 用了 `HitVFX` 而不是 `AoePersistVFX` | 持续范围用 `AoePersistVFX` |
| AOE 特效重复生成 | 生成逻辑放在 `_DoHit` 里 | 只在进入 `Hitting` 时生成一次 |
| AOE 视觉大小与伤害范围不符 | `AoeVFXScale` 与 `AoeRadius` 未对齐 | 按半径比例配置缩放并实测 |
| 技能打断后特效不消失 | 特效未走自动回收 | 统一用 `SpawnVFXAutoRecycle` |

## 检查清单

- [ ] 特效使用的 Socket 是否真实存在于目标骨骼？
- [ ] 是否用常量而不是手写字符串引用 Socket？
- [ ] 武器 Socket 是否按单手/双手选型？
- [ ] 武器 pivot 与骨骼 Socket 是否对齐？
- [ ] Buff 三阶段特效是否在添加/移除/死亡路径都能正确挂载与清理？
- [ ] `AttachVFXDelay` 的定时器是否可取消？
- [ ] AOE 持续特效是否只在进入命中阶段时生成一次？
- [ ] `hitDuration` 是否对 `HitCount=1` 做了保底？
- [ ] `AoeVFXScale` 是否与 `AoeRadius` 的视觉半径匹配？
- [ ] 多槽位特效是否有数量上限与回收策略？

## 相关章节

- [技能系统实现](03-技能系统实现.md)
- [技能与 Buff 配置](04-技能与Buff配置.md)
- [技能动画与表现](05-技能动画与表现.md)
- [投射物系统](07-投射物系统.md)
- [Niagara 粒子控制](../09-特效与渲染/02-Niagara粒子控制.md)

## 来源

- `Projs/GoldenCity/doc/Battle/角色身体特效挂点.md` — 任务 1：BuffCfg 粒子字段与 Lua 修改点；任务 2：角色 Socket 总览
- `Projs/GoldenCity/doc/Battle/新增AOE特效插槽.md` — 字段设计、`_TickUnit` 生成逻辑、弹幕雨配置、时间线与改动量
- `Projs/GoldenCity/doc/Battle/敌兵武器挂载.txt` — 武器挂载数据流、居民远程配置、偏移原因与排查方案、领主缺武器
- `Projs/GoldenCity/doc/Battle/调查自定义技能动画&&技能挂载多槽位动画.md` — 多槽位特效现状与改造建议

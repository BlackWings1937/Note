# 6.3 SkeletalMesh 碰撞与点击检测

> StaticMesh 换成 SkeletalMesh 后，原本正确的通道配置突然点不中，原因不在通道，而在骨骼网格的射线检测依赖 PhysicsAsset；本节给出原理、最小修复方案与进一步精确碰撞的条件。

## 背景

`BP_Bio` 原本使用 StaticMeshComponent 表现可采集植物，通过 `Bio` 通道的 `SweepSingleByChannel`（30 cm 球形半径）实现鼠标点击命中。为了播放植物动画，组件改成 SkeletalMeshComponent 后，碰撞预设仍然是 Custom、Query Only、`Bio = Block`，但点击不再命中。

这类问题容易被误判为“通道配置失效”或“Sweep 参数问题”。实际上，`SweepSingleByChannel` 的查询流程、通道过滤和响应矩阵都没有变，变的是被查询的组件能否提供可碰撞的物理形体。

## 核心原理

### 两种网格的碰撞来源不同

| 组件 | 射线/Sweep 使用的碰撞 | 说明 |
|---|---|---|
| StaticMeshComponent | Simple Collision 或 Complex Collision | 静态网格资产自带凸包、盒体等简单碰撞；也可以按三角形做复杂碰撞 |
| SkeletalMeshComponent | **PhysicsAsset** | 骨骼网格默认不为每个三角形生成查询体，而是使用物理资产中的骨骼形体 |

SkeletalMesh 的复杂碰撞不是“天然可用”的。即使把碰撞复杂度设为 `Use Complex as Simple`，若没有开启 **Enable Per Poly Collision**，射线仍然不会按三角形命中；而 Per Poly Collision 因性能开销较大，通常不推荐作为常规方案。

因此，骨骼网格能否被 Sweep 命中，取决于：

1. 是否分配了 PhysicsAsset；
2. PhysicsAsset 中是否生成了有效的碰撞体；
3. 这些碰撞体是否对查询通道返回 `Block`；
4. 动画播放时碰撞体是否随之更新（若需要跟随形变）。

```mermaid
flowchart TD
    A["SweepSingleByChannel 查询 SkeletalMesh"] --> B{"是否分配 PhysicsAsset"}
    B -- "否" --> C["没有可查询的物理形体<br/>射线穿透"]
    B -- "是" --> D{"PhysicsAsset 形体对查询通道的响应"}
    D -- "Block" --> E["命中并返回 FHitResult<br/>BoneName 可指示骨骼"]
    D -- "Ignore / Overlap" --> F["不产生阻挡"]
    C --> G["即使 Bio 通道设为 Block 也无效<br/>因为没有形体参与查询"]
```

### 为什么 StaticMesh 的配置不能直接复用

植物蓝图上配置的 `Collision Presets`、`Object Type`、`Trace Responses` 都是“组件级”设置，它们决定“这个组件在碰撞矩阵里如何响应”。但 SkeletalMeshComponent 还需要“形体级”的 PhysicsAsset 才有东西可响应。组件级设置正确、形体级缺失时，查询会直接穿过，日志里也不会有命中。

这与 [6.1 碰撞通道与响应配置](01-碰撞通道与响应配置.md) 中的通道问题不同：通道错误会表现为“打到了别的物体”或“所有物体都不响应”，而 PhysicsAsset 缺失表现为“组件配置看起来完全正确，但这个网格就是没有碰撞”。

### 组件级设置与形体级设置

排查时需要区分两层配置：

| 层级 | 配置项 | 作用 |
|---|---|---|
| 组件级 | Collision Presets、Collision Enabled | 组件是否参与查询/物理 |
| 组件级 | Object Type、Trace Responses | 组件在响应矩阵中的身份与回答 |
| 形体级 | PhysicsAsset 是否分配 | SkeletalMesh 是否有可查询的物理形体 |
| 形体级 | PhysicsAsset 中每个 Body 的响应 | 具体形体对查询通道的回答 |
| 网格设置 | Per Poly Collision | 是否允许按三角形做复杂查询 |
| 动画设置 | 碰撞更新 | 形体是否随骨骼动画移动 |

组件级全部正确、形体级为空，是“配置看起来没问题却点不中”的典型组合。排查时应先确认形体是否存在，再检查形体响应，最后才回到组件级与通道编号。

### 三种碰撞方案对比

| 方案 | 精度 | 开销 | 适用 |
|---|---|---|---|
| 附加 Sphere / Box / Capsule | 近似，不随形变 | 低 | 大量植物、道具、只要求“点得到”的对象 |
| PhysicsAsset 简单形体 | 按骨骼分布，随动画 | 中 | 角色、Boss、需要按部位命中的对象 |
| Per Poly Collision | 按三角形，最精确 | 高 | 极少数需要逐面命中的特殊场景 |

对可采集植物而言，点击目标是“选中这株植物”，不是“命中某片叶子”，因此附加球体在精度与成本之间更合理。

## 用法

### 方案一：额外挂 SphereCollisionComponent（项目采用）

在 `BP_Bio` 中新增一个 `SphereCollisionComponent`，按原 StaticMesh 的碰撞设置配置：

```text
Collision Presets:  Custom
Collision Enabled:  Query Only (No Physics Collision)
Object Responses:
  Bio:              Block
其他通道:            Ignore
```

要点：

- 球体是基础几何碰撞体，自身带有明确的碰撞体积，不依赖骨骼或网格拓扑；
- 半径按植物的可点击范围设置，通常略大于视觉体积，避免边缘点不中；
- 组件位置放在植物主体中心，必要时随动画轻微调整；
- 不需要物理模拟，保持 `Query Only`；
- 不需要 Overlap 事件时关闭 `Generate Overlap Events`。

这个方案的优势是简单、性能好，不需要为每种植物制作精确的 PhysicsAsset。代价是点击范围是近似球体，不随骨骼动画形变。

### 方案二：为 SkeletalMesh 配置 PhysicsAsset

当点击必须贴合骨骼动画形变时，才值得使用：

1. 为 SkeletalMesh 生成或指定 PhysicsAsset；
2. 在 PhysicsAsset 中为需要点击的骨骼创建形体（胶囊、球、盒）；
3. 确认形体的 Collision Response 对 `Bio` 通道为 `Block`；
4. 动画播放时启用碰撞更新，使形体跟随骨骼运动；
5. 用 `show collision` 检查形体是否覆盖植物主体。

注意：PhysicsAsset 的形体数量与更新频率直接影响性能。植物这类大量存在的对象，优先使用方案一；只有主角、Boss 或需要精确打击部位的骨骼网格才适合方案二。

### 点击链路

```mermaid
sequenceDiagram
    participant PC as PlayerController
    participant Cam as CameraManager
    participant World as UWorld
    participant Bio as BP_Bio

    PC->>Cam: 鼠标点击
    Cam->>World: SweepSingleByChannel(Bio, 球半径 30)
    World->>Bio: 查询碰撞组件
    alt 有可查询形体且 Bio=Block
        Bio-->>World: 返回 FHitResult
        World-->>Cam: bHit=true, HitActor=BP_Bio
        Cam->>Cam: 执行采集/选中逻辑
    else 无 PhysicsAsset 或无响应
        Bio-->>World: 无命中
        World-->>Cam: bHit=false
    end
```

## 踩坑排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 换 SkeletalMesh 后点击失效 | 没有 PhysicsAsset 或形体未响应 `Bio` | 加 SphereCollision，或配置 PhysicsAsset |
| `show collision` 看不到骨骼网格碰撞 | 只有组件级设置，没有形体 | 同上 |
| PhysicsAsset 已配置但仍不中 | 形体响应不是 Block，或查询通道不匹配 | 检查形体级 Collision Response |
| 动画播放后碰撞位置偏移 | 形体未随动画更新 | 开启碰撞更新，或改用附加碰撞组件 |
| 复杂碰撞仍不生效 | 未开启 Per Poly Collision | 不建议为此开启；改用简单形体 |
| 点击范围过大/过小 | 球体半径或组件位置不合理 | 调整半径与相对位置，用调试球验证 |

### 验证顺序

1. `show collision` 确认植物上是否存在可查询形体；
2. 检查该形体的 `Bio` 响应；
3. 用 `DrawDebugSphere` 画出 Sweep 的查询球，确认查询范围覆盖植物；
4. 查看 `FHitResult` 的 `Component` 与 `BoneName`，确认命中的是预期组件；
5. 最后才检查通道编号与代码枚举，避免在错误方向上反复修改。

## 检查清单

- [ ] 明确点击精度要求：近似范围用附加碰撞体，精确形变才用 PhysicsAsset。
- [ ] SkeletalMesh 若有 PhysicsAsset，形体对 `Bio` 通道为 `Block`。
- [ ] 附加碰撞体为 `Query Only`，且不需要 Overlap 时关闭事件生成。
- [ ] 碰撞范围覆盖视觉主体，边缘点击可用。
- [ ] 动画播放不会让碰撞体明显偏离视觉位置。
- [ ] 已用 `show collision` 与调试球验证。

## 相关章节

- [6.1 碰撞通道与响应配置](01-碰撞通道与响应配置.md)：组件级通道与响应矩阵。
- [6.2 Sweep 检测与 K2 函数签名](02-Sweep检测与K2函数签名.md)：`SweepSingleByChannel` 的参数与返回结果。
- [8.2 战斗AI行为树与决策](../08-寻路、AI与性能优化/02-战斗AI行为树与决策.md)：骨骼网格单位的索敌与攻击判定同样受碰撞形体影响。

## 来源

- `Projs/GoldenCity/doc/Collision/Bio碰撞问题记录_SkeletalMesh点击不生效.md`：背景知识、问题描述、原因分析、解决方案、后续建议全部章节。

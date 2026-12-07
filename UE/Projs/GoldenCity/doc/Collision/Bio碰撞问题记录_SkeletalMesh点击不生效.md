# Bio碰撞问题记录：SkeletalMesh 射线检测不生效

## 背景知识

在 Unreal Engine 中，射线检测（Trace / Sweep，例如 `SweepSingleByChannel`）针对不同组件的碰撞处理机制不同：
- **StaticMeshComponent**：通常自带简单的凸包碰撞（Simple Collision），或者可以通过复杂碰撞（Complex Collision）直接使用网格的拓扑结构。当用通道进行检测时，通常能正确产生碰撞响应。
- **SkeletalMeshComponent**：默认情况下，射线检测或者 Sweep 是基于其分配的 **PhysicsAsset（物理资产）**，而不是直接基于骨骼网格体本身。如果 SkeletalMesh 没有创建或分配正确的 PhysicsAsset，或者 PhysicsAsset 里的碰撞体没有设置对应的 Collision Channel（如本文中的 `Bio` 通道）的 Block 响应，射线检测就会直接穿透而无法命中。即使选择了复杂碰撞，如果未开启 `Enable Per Poly Collision`（通常因为性能原因不推荐），也无法命中。

## 问题描述

在本项目中，`BP_Bio` 是可采集的植物蓝图。鼠标点击植物时，通过射线检测命中植物：
- 使用自定义碰撞通道 `Bio`（对应 `ECC_GameTraceChannel4`）
- `TraceBio()` 方法在 `GDCPlayerCameraManager.cpp` 中实现，通过 `SweepSingleByChannel` 配合 30cm 球形半径进行检测。

**发现的问题**：
在 `BP_Bio.lua` 中将植物组件从 `StaticMeshComponent` 改为 `SkeletalMeshComponent`（为了支持植物动画播放）后，同样的碰撞配置（Custom Collision Preset, Query Only, Bio 通道设为 Block），鼠标点击无法命中植物了。

## 原因分析

如背景知识所述，`SkeletalMeshComponent` 参与 Trace / Sweep 检测依赖于配置完善的 **PhysicsAsset**。
如果更换为 SkeletalMesh 后没有为它生成配套的物理碰撞体并配置 Bio 通道的 Block 响应，`SweepSingleByChannel` 就会因为找不到可碰撞的物理实体而失败。

## 解决方案

在 `BP_Bio` 蓝图中额外添加了一个基础的 **SphereCollisionComponent**（球体碰撞组件），并配置成与之前 StaticMesh 一样的碰撞设置：
- **Collision Presets**: Custom
- **Collision Enabled**: Query Only (No Physics Collision)
- **Object Responses**: `Bio` 通道设置为 `Block`

因为 SphereCollisionComponent 属于基础几何碰撞体，自身即带有明确的碰撞体积，添加并配置好以后，鼠标的射线检测就能成功击中该球体组件，从而恢复正常的植物点击命中功能。

## 后续建议

- 当前通过额外添加 `SphereCollisionComponent` 是一种简单高效的解决方案（性能较好，且不需要为每种植物精确制作 PhysicsAsset）。
- 如果未来需要根据骨骼动画的形变进行精确点击，则需要：
  1. 为 SkeletalMesh 正确生成并挂载 **PhysicsAsset**。
  2. 在 PhysicsAsset 中设置各个形体的碰撞响应，确保对 `Bio` 通道 Block。
  3. 注意在动画播放时启用更新碰撞选项。

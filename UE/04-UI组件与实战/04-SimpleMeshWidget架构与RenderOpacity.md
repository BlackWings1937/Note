# 4.4 SimpleMeshWidget 架构与 RenderOpacity

> 一个在 UMG 中以纯 CPU 管线渲染 3D 静态/骨骼网格的 Slate 控件：UMG 包装层负责属性与组件生命周期，Slate 渲染层在 `OnPaint` 中完成顶点变换、三角形排序和批次提交，工具层提供纯函数。

## 背景

在 UI 中展示 3D 模型，常见方案是 SceneCapture 渲染到 RenderTarget，再把纹理贴到 Image 上。`SimpleMeshWidget` 选择了另一条路径：不使用 SceneCapture / RenderTarget，而是在 CPU 上把网格顶点变换到屏幕空间，按画家算法排序后切成 Slate 批次直接绘制。

这种方案把模型渲染纳入 UMG 的绘制顺序和裁剪体系，控件本身是一个普通 Widget，可以和其它 UI 元素一起布局、遮挡、设置透明度。代价是顶点变换、三角形排序和批次组装都在 CPU 完成，性能与模型顶点数直接相关。

控件分为三层，职责严格分离：

- **UMG 包装层**：`USimpleMeshWidget`，继承 `UWidget`，在编辑器中暴露属性，管理内部骨骼组件和 Ticker。
- **Slate 渲染层**：`SSimpleMeshWidget`，继承 `SLeafWidget`，所有绘制在 `OnPaint` 中完成。
- **工具层**：`SimpleMeshUtils` 命名空间，提供顶点提取、蒙皮、矩阵、裁剪、排序、批次提交等纯函数。

## 核心原理

### 类关系

```mermaid
flowchart TD
    U[USimpleMeshWidget UWidget] -->|属性 / InternalSkComp| S[SSimpleMeshWidget SLeafWidget]
    S -->|Extract / Skin / Matrix / Sort / Emit| T[SimpleMeshUtils]
```

相关文件集中在 `Source/GoldenCity/UI/MeshWidget/`：`USimpleMeshWidget.*`、`SSimpleMeshWidget.*`、`SimpleMeshTypes.h`、`SimpleMeshUtils.*`。

### UMG 包装层

核心 `UPROPERTY`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `StaticMesh` | `TObjectPtr<UStaticMesh>` | 静态网格，与 SkeletalMesh 二选一 |
| `SkeletalMesh` | `TObjectPtr<USkeletalMesh>` | 骨骼网格，同时设置时优先 |
| `AnimInstanceClass` | `TSubclassOf<UAnimInstance>` | 动画蓝图类，为空走 RefPose |
| `Materials` | `TArray<TObjectPtr<UMaterialInterface>>` | 材质槽数组，必须为 `MD_UI` |
| `MeshTransform` | `FTransform` | 模型在虚拟 3D 空间中的 Transform |
| `bPerspective` / `FOVDeg` | `bool` / `float` | 透视或正交；FOV 范围 1°~170° |
| `CameraDistance` / `CameraTargetOffset` / `EyeRotation` | `float` / `FVector` / `FRotator` | 相机距离、注视点偏移、绕模型旋转 |
| `NearZ` / `FarZ` | `float` | 近/远裁剪面 |
| `TintColor` | `FLinearColor` | 顶点染色，最终乘以 RenderOpacity |
| `bCullBackface` / `bReverseWinding` | `bool` | 背面剔除；绕序反转 |
| `DesiredWidgetSize` | `FVector2D` | 控件期望尺寸 |

内部成员：

| 字段 | 类型 | 说明 |
|---|---|---|
| `MyMeshWidget` | `TSharedPtr<SSimpleMeshWidget>` | 持有的 Slate 控件 |
| `InternalSkComp` | `TObjectPtr<USkeletalMeshComponent>` | 不挂 Actor、不渲染，仅驱动蒙皮 |
| `TickerHandle` | `FTSTicker::FDelegateHandle` | 每帧驱动 `TickSkinned` |

`InternalSkComp` 的特殊配置：

```cpp
InternalSkComp->bAutoActivate = true;
InternalSkComp->SetVisibility(false);
InternalSkComp->SetHiddenInGame(true);
InternalSkComp->SetComponentTickEnabled(true);
InternalSkComp->VisibilityBasedAnimTickOption =
    EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;
InternalSkComp->bEnableUpdateRateOptimizations = false;
InternalSkComp->RegisterComponentWithWorld(World);
```

组件注册到 World 但不参与场景渲染，作用仅是驱动动画蓝图求值并刷新骨骼姿态。`AlwaysTickPoseAndRefreshBones` 保证无论是否可见都执行姿态计算。

### Slate 渲染层数据

`SSimpleMeshWidget` 继承 `SLeafWidget`，没有子控件。核心成员分为五组。

网格引用全部使用弱引用，避免 Slate 控件阻止 UObject 被 GC。静态缓存只在网格改变时重建，字段带 `mutable`，因为 `OnPaint` 是 const 函数。

| 组 | 字段 | 说明 |
|---|---|---|
| 网格 | `MeshKind` | None / Static / Skeletal |
| 网格 | `StaticMeshPtr` / `SkeletalMeshPtr` | `TWeakObjectPtr` 网格引用 |
| 网格 | `OwnedSkComp` | 用于蒙皮的 SK Comp |
| 网格 | `Materials` | 材质弱引用数组 |
| 静态缓存 | `bStaticCacheDirty` | 网格改变时置脏 |
| 静态缓存 | `CachedStaticPositions` / `CachedUVs` / `CachedIndices` | 顶点、UV、索引缓存 |
| 静态缓存 | `CachedTriMaterialIdx` | 每三角形材质槽索引 |
| 静态缓存 | `CachedNumMaterialSlots` / `CachedNumVertices` | 材质槽数与顶点数 |
| 蒙皮 | `SkinnedPositionsA` / `SkinnedPositionsB` | 双缓冲顶点 |
| 蒙皮 | `SkinnedReadBuffer` / `ScratchRefToLocals` | 读缓冲标记；RefToLocal 矩阵暂存 |
| 材质 | `bMaterialHandlesDirty` | 句柄脏标记 |
| 材质 | `MaterialBrushes` / `MaterialHandles` | Brush 数组与 Slate 资源句柄 |
| Scratch | `ScratchScreenLocal` / `ScratchClipW` / `ScratchViewZ` | 屏幕坐标、裁剪 W、视空间深度 |
| Scratch | `ScratchSorted` | 排序后三角形列表 |
| Scratch | `ScratchSlateVerts` / `ScratchSlateIdx` | 提交用顶点与索引 |

### 内部数据结构

`FSimpleMeshCameraSnapshot` 保存 `bPerspective`、`FOVDeg=45`、`Distance=200`、`NearZ=1`、`FarZ=10000`、`TargetOffset`、`EyeRotation`。相机位置：

```text
EyePos = TargetOffset + EyeRotation.RotateVector(FVector(-Distance, 0, 0))
```

`FSimpleSortedTri` 保存 `TriIndex`、`MaterialIdx`、`AvgZ`（视空间平均深度，越大越远）。排序策略是深度倒序（`AvgZ` 降序），同材质相邻以便合批，即画家算法。

网格数据视图 `FSimpleMeshSourceView` 以裸指针 + 数量描述顶点、UV、索引、每三角形材质槽和材质槽总数，供工具函数统一读取静态缓存或蒙皮缓冲。

### 数据流

```mermaid
flowchart TD
    A[UPROPERTY 变更] --> B[SynchronizeProperties]
    B --> C[PushPropertiesToSlate]
    C --> D[SetStaticMesh / SetSkeletalMesh<br/>bStaticCacheDirty = true]
    C --> E[SetMaterials<br/>bMaterialHandlesDirty = true]
    C --> F[SetMeshTransform / Camera / TintColor<br/>Culling / DesiredSize]
    D --> G[每帧 TickSkinned<br/>仅 Skeletal]
    E --> H[OnPaint]
    F --> H
    G --> H
    H --> I[六步 CPU 渲染与批次提交]
```

`SynchronizeProperties` 是 UMG 属性同步入口，所有编辑器里改动的字段最终通过 `PushPropertiesToSlate` 写入 Slate 层。网格与材质变更只置脏标记，真正的提取和句柄重建推迟到下一次 `OnPaint`。

### RenderOpacity 传递链

`FWidgetStyle` 是 Slate 在 `OnPaint` 递归中传递的样式上下文，定义在 `Styling/WidgetStyle.h`：

```cpp
struct FWidgetStyle
{
    FLinearColor ColorAndOpacityTint;  // 颜色 × 透明度累积
    FLinearColor ForegroundColor;
    FLinearColor SubduedForeground;
};
```

绘制系统递归计算子控件样式：

```text
子控件 ColorAndOpacityTint
    = 父控件 ColorAndOpacityTint
    × 当前控件 ColorAndOpacity
    × 当前控件 RenderOpacity
```

传递链路：

```text
UWidget::RenderOpacity（UMG 层，0.0~1.0）
    ↓ SWidget::RenderOpacity
父 FWidgetStyle::ColorAndOpacityTint × 当前 ColorAndOpacity × 当前 RenderOpacity
    ↓
子控件 OnPaint(InWidgetStyle, ...)
    ↓
InWidgetStyle.GetColorAndOpacityTint()
```

修复前，`OnPaint` 直接使用成员 `TintColor`，没有读取 `InWidgetStyle`：

```cpp
// 修复前：RenderOpacity 对 mesh 完全无效
const FColor Tint = TintColor.ToFColor(true);
```

根因是 Slate 已经把父级链路上的颜色与透明度累积进 `InWidgetStyle`，但控件没有使用它。

修复后，把累积样式乘进最终顶点色：

```cpp
const FLinearColor FinalColor = TintColor * InWidgetStyle.GetColorAndOpacityTint();
const FColor Tint = FinalColor.ToFColor(true);
```

语义：

- `TintColor`：业务设定的染色，例如偏红、偏蓝。
- `GetColorAndOpacityTint()`：父级链路累积的颜色 × 透明度，包含 `RenderOpacity`。
- 两者相乘后写入每个 `FSlateVertex::Color`。

修复后行为：

| RenderOpacity | 结果 |
|---|---|
| 0.0 | 顶点色 RGB 正确但 Alpha 为 0，mesh 完全透明 |
| 0.5 | 半透明 |
| 1.0 | 保持原 `TintColor` 效果 |

父级 Widget 的 RenderOpacity 也会正确累积传递。

### OnPaint 六步

```text
OnPaint(Args, AllottedGeometry, MyCullingRect, OutDrawElements,
        LayerId, InWidgetStyle, bParentEnabled)
```

**Step 1：视口剔除**

取 `AllottedGeometry.GetLayoutBoundingRect()`，与 `MyCullingRect` 不相交直接返回；`MeshKind == None` 也返回。

**Step 2：数据就绪检查**

- `EnsureStaticDataExtracted()`：若 `bStaticCacheDirty`，Static 模式调用 `ExtractStaticMeshLOD0`，Skeletal 模式调用 `ExtractSkeletalMeshLOD0Statics`，提取 Positions / UVs / Indices / TriMaterialIdx。
- 顶点数或索引数不足则返回。
- 若 `bMaterialHandlesDirty`，调用 `RebuildMaterialHandles()`：每个材质经 `ValidateUIMaterial` 校验，创建 `FSlateBrush`，`GetRenderingResource()` 得到 `FSlateResourceHandle`。
- 句柄数组为空则返回。
- 选择位置数据源：Static 用 `CachedStaticPositions`；Skeletal 读 `SkinnedReadBuffer` 指向的可读缓冲，未就绪时用 `ComputeRefPosePositions` 兜底。

**Step 3：构造矩阵**

```text
Model = MeshTransform.ToMatrixWithScale()
View  = BuildViewMatrix(Camera)
        EyePos = TargetOffset + EyeRotation.RotateVector(FVector(-Distance, 0, 0))
        FLookAtMatrix(EyePos, TargetOffset, FVector::UpVector)
Proj  = BuildProjMatrix(Camera, LocalSize)
```

- 透视：`FReversedZPerspectiveMatrix(FOV * 0.5 * PI/180, AspectRatio, 1.0, NearZ, FarZ)`。
- 正交：`FReversedZOrthoMatrix(HalfWidth, HalfHeight, NearZ, FarZ)`，`HalfHeight` 近似取 `Camera.Distance`，当前未暴露独立 OrthoHeight。

UE5 使用反向 Z 缓冲：近处 Z=1，远处 Z=0。

**Step 4：顶点变换**

```text
WorldPos = Model × LocalPos
ViewPos  = View  × WorldPos
ClipPos  = Proj  × ViewPos

if ClipPos.W <= NearEps → 标记为近裁剪面后方
NDC = ClipPos / ClipPos.W
ScreenLocal.X = (NDC.X * 0.5 + 0.5) * LocalSize.X
ScreenLocal.Y = (1 - (NDC.Y * 0.5 + 0.5)) * LocalSize.Y
ViewZ = ViewPos.Z
```

Y 轴需要翻转，因为 NDC 向上为正，而 Widget 局部坐标向下为正。

**Step 5：三角形构建与排序**

对每个三角形：

1. 读取三个顶点索引和屏幕坐标。
2. 任一顶点 `ClipW < NearEps` 则跳过。
3. 背面检测：

```text
Edge1 = V1 - V0
Edge2 = V2 - V0
CrossZ = Edge1.X * Edge2.Y - Edge1.Y * Edge2.X
if (bCullBackface && CrossZ * (bReverseWinding ? -1 : 1) <= 0) 跳过
```

4. 存活三角形记录 `TriIndex`、`MaterialIdx`、`AvgViewZ`。
5. 按 `(AvgZ 降序, MaterialIdx)` 排序，实现画家算法并让同材质相邻。

**Step 6：切批与提交**

```cpp
const FLinearColor FinalColor = TintColor * InWidgetStyle.GetColorAndOpacityTint();
const FColor Tint = FinalColor.ToFColor(true);
EmitDrawBatches(OutDrawElements, LayerId, AllottedGeometry,
    ScratchSorted, CachedIndices, ScratchScreenLocal, CachedUVs,
    MaterialHandles, Tint, ScratchSlateVerts, ScratchSlateIdx);
```

遍历排序结果，把相邻同材质三角形合成一批，生成 `FSlateVertex`（位置、UV、颜色）和局部 `SlateIndex`，通过 `OutDrawElements.AddItem(MakeCustomVerts(Handle, Verts, Indices))` 提交。`MakeCustomVerts` 内部会把顶点和索引拷贝到 Slate 命令缓冲。

### 蒙皮双缓冲

```mermaid
sequenceDiagram
    participant GT as GameThread
    participant S as SSimpleMeshWidget
    participant RT as Slate 绘制
    GT->>S: TickSkinned 每帧
    S->>S: 写入未激活的缓冲
    S->>S: SkinnedReadBuffer 翻转
    RT->>S: OnPaint
    S->>S: 读取翻转后可读的另一块
    Note over S: 写入与绘制永远不碰同一块缓冲
```

刷新骨骼姿态：

```cpp
SkComp->RefreshBoneTransforms(nullptr);  // 同步刷新，避免并行动画求值竞态
ComputeSkinnedPositions(SkComp, WriteBuf, ScratchRefToLocals);
```

`RefreshBoneTransforms(nullptr)` 强制同步刷新骨骼变换，防止动画系统在并行线程求值时产生竞态。当 SK Comp 尚未就绪或处于编辑器预览时，使用 RefPose 兜底：以单位矩阵作为 RefToLocal，读取 LOD0 顶点位置。

## 用法与配置要点

- `StaticMesh` 与 `SkeletalMesh` 二选一；同时设置时骨骼网格优先。
- 骨骼模式需要 `AnimInstanceClass` 才能播放动画；为空时显示 RefPose。
- `Materials` 中的材质必须是 `MD_UI` 域材质，`ValidateUIMaterial` 会校验。
- 模型朝向与位置由 `MeshTransform` 控制，相机由 `CameraDistance`、`EyeRotation`、`CameraTargetOffset` 控制。
- 相机默认从 `(-Distance, 0, 0)` 方向看向目标，绕模型旋转改 `EyeRotation`。
- `DesiredWidgetSize` 决定控件期望尺寸，实际布局尺寸仍由父容器分配。
- 整个模型被背面剔除时，切换 `bReverseWinding` 修正绕序。
- `TintColor` 是乘性染色，不是替换色；透明效果依赖顶点色 Alpha。

## 美术参数与材质规范

> 这一部分面向美术/TA：控件在 UMG 里怎么配、材质必须满足什么条件、模型要遵守哪些约束。程序侧的算法与 RenderOpacity 链路见前文。

### 编辑器参数速查

**Mesh 分组**

| 参数 | 说明 | 美术建议 |
|------|------|----------|
| `StaticMesh` / `SkeletalMesh` | 二选一；同时填时骨骼优先 | 静态展示用 StaticMesh，带动画用 SkeletalMesh |
| `AnimInstanceClass` | 骨骼动画逻辑 | 不填则显示 RefPose；由程序手动播动画时可留空 |
| `Materials` | 按模型 Material Slot 索引填材质 | 必须全部是 UI 域材质；留空槽位的三角形不绘制 |
| `MeshTransform` | 模型在虚拟 3D 空间的缩放/旋转/平移 | 先调姿态，再调相机 |

**Camera 分组**

| 参数 | 默认值 | 作用 |
|------|--------|------|
| `bPerspective` | `true` | `true` 透视（近大远小），`false` 正交（卡片感） |
| `FOVDeg` | `45` | 透视视场角；越小越像“产品照” |
| `CameraDistance` | `200` | 相机到模型距离；越小模型越大 |
| `CameraTargetOffset` | `(0,0,0)` | 相机注视点偏移，用于把模型推到画面中心 |
| `EyeRotation` | `(0,0,0)` | 相机绕模型的旋转，可逐帧修改做自动环视 |
| `NearZ` / `FarZ` | `1` / `10000` | 近/远裁剪面；模型被裁掉时优先检查这里 |

相机位置可近似理解为：`TargetOffset + EyeRotation 旋转向量 * (-Distance, 0, 0)`，即相机始终在模型 `-X` 方向，再绕注视点旋转。

**Render 分组**

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `TintColor` | 白色 | 乘性染色，RGBA 全通道；Alpha 可做整体淡入淡出 |
| `bCullBackface` | `true` | 背面剔除；半透明/需要 360° 观察时关闭 |
| `bReverseWinding` | `false` | 反转正面判定；模型内外翻转时切换 |
| `DesiredWidgetSize` | `(256,256)` | 控件期望尺寸，最终布局仍受父容器约束 |

### 材质铁律

> **SimpleMeshWidget 只接受 `Material Domain = User Interface` 的材质。**

填入非 UI 域材质时，控件会打印警告并把该材质替换成默认白色 UI 材质，表现为模型变纯白。UI 材质不参与场景光照，因此：

- 立体感来自手绘/烘焙贴图、边缘光（Fresnel/Rim）或顶点色，而不是 Lightmass；
- `Blend Mode` 按用途选择：Opaque（实心）、Translucent（玻璃/烟雾/渐隐）、Additive（光晕/能量）、Modulate（阴影/染色）、AlphaComposite（预乘 Alpha 合成）；
- Translucent 材质必须连接 `Opacity`，否则会被当作 Opaque；推荐 `Opacity = VertexColor.A × TextureAlpha`，这样程序可以用 `TintColor.A` 统一控制淡入淡出；
- 可用数据只有 **UV0、顶点色、TintColor**（通过 Vertex Color 节点读取）；UV1+ 不会传入 Slate；
- 不支持 World Position Offset、Tessellation、SSS、Lightmap 采样、Scene Texture/Scene Depth、几何法线、逐面 Masking；
- 需要凹凸细节时可用法线贴图配合 `FlSampleNormal` 做假光影，但不能依赖几何法线。

### 模型制作规范

| 项目 | 要求 |
|------|------|
| StaticMesh | 必须勾选 `Rendering → Allow CPU Access`，否则不显示（CPU 端读顶点） |
| LOD | 只读 LOD0，更高 LOD 被忽略 |
| UV | 至少一套 UV0 |
| 面数 | 建议单控件 < 5000 三角形（CPU 投影 + 排序） |
| 材质槽 | 建议 ≤ 4，每多一种材质就多一次批次切换 |
| 骨骼数 | 建议 < 60，CPU 蒙皮复杂度随顶点数 × 骨骼数增长 |
| 原点 | Pivot 放在视觉中心附近，便于默认相机居中 |
| 几何 | 避免非流形与严重穿插；开放面片在关闭背剔后会露出内壁 |
| 半透明排序 | 按三角形平均深度排序，穿插几何必然局部出错；尽量用凸包/单层壳，或拆成多个 Widget |

### 材质参数动画

控件的 `Mesh|AnimatableMaterials` 分组暴露了 `MaterialSlot0~4` 五个具名 `FSlateBrush`，用于在 UMG 动画轨道里对材质参数打关键帧：

1. 材质必须是带 `Scalar Parameter` / `Vector Parameter` 的 UI 域材质；
2. 材质放在 `Materials` 的前 5 个槽位，控件会自动回填到对应 `MaterialSlotN`；
3. 在 UserWidget 的 Animations 面板新建动画，添加 `Simple Mesh Widget → MaterialSlotN → Material` 轨道；
4. 在 Material 轨道下给材质参数拉曲线，预览确认；
5. 运行时用 `PlayAnimation(self.TestAnim, 0.0, 1)` 播放。

渲染取材质的优先级是 `MaterialSlotN > Materials[N]`；一旦具名槽被填充，它就是该槽的权威来源。只有前 5 个槽可动画，第 6 个及以后正常渲染但无法做参数动画。

### 常见问题

| 现象 | 排查顺序 |
|------|----------|
| 模型不显示 | 网格是否填 → StaticMesh 是否 Allow CPU Access → Materials 数量是否 ≥ Slot 数 → 材质是否 UI 域 → CameraDistance/NearZ 是否把模型裁掉 → 是否在模型内部被背剔 |
| 模型变纯白 | 材质 Domain 不是 User Interface，被替换为默认白材质 |
| 内外反转/穿模 | 切换 `bReverseWinding`，或关闭 `bCullBackface` 双面绘制 |
| 半透明旋转闪烁 | 画家算法局限；减少穿插、拆 Widget、调整几何 |
| 骨骼动画不播放 | 是否设置 `AnimInstanceClass`，或程序是否手动 `SetAnimation/Play` |
| 编辑器预览无蒙皮 | 编辑器 PreviewWorld 不注册内部 SkComp，回退 RefPose，需在 PIE/运行时验证 |

### 性能清单

- [ ] 单控件三角形数 < 5000。
- [ ] 同屏 SimpleMeshWidget 数量控制在约 8 个以内（每个占一个 Slate Layer）。
- [ ] 材质槽数 ≤ 4；能合批的材质尽量复用。
- [ ] SkeletalMesh 骨骼数 < 60。
- [ ] 不需要双面时保持 `bCullBackface = true`。
- [ ] 池化/复用时重置 `TintColor`、`EyeRotation`、材质参数等视觉状态。

## 踩坑与排查

| 现象 | 根因 | 处理 |
|---|---|---|
| 设置 RenderOpacity 无效 | `OnPaint` 未乘 `InWidgetStyle.GetColorAndOpacityTint()` | 使用修复后的最终顶点色计算 |
| RenderOpacity 改了但仍不透明 | 材质未读取顶点色 Alpha | 材质用 `VertexColor` 节点驱动不透明度 |
| 模型整体消失 | 背面剔除把正面也剔掉 | 切换 `bReverseWinding` 检查绕序 |
| 模型部分缺失 | 顶点在近裁剪面后方，三角形被跳过 | 调整 `NearZ`、`CameraDistance` 或模型位置 |
| 材质显示异常或回退 | 材质不是 `MD_UI` 域 | 用 UI 域材质 |
| 骨骼模型不动 | 未设置 `AnimInstanceClass`，或 SK Comp 未就绪 | 检查动画类；确认运行在游戏世界 |
| 编辑器预览没有蒙皮动画 | 编辑器 PreviewWorld 不注册内部 SK Comp，回退 RefPose | 在 PIE / 运行时验证 |
| 透明排序错误 | 画家算法按三角形平均深度排序，不按像素 | 接受近似，或拆分/调整模型 |
| 大模型卡顿 | CPU 顶点变换与三角形排序开销随顶点数增长 | 控制 UI 模型面数，复用 Scratch 缓冲 |

## 检查清单

- [ ] 只设置了 `StaticMesh` 或 `SkeletalMesh` 之一，或明确接受骨骼优先。
- [ ] 所有材质均为 `MD_UI` 域。
- [ ] 骨骼模式已配置 `AnimInstanceClass`。
- [ ] `MeshTransform`、相机距离、注视点、FOV 调整到目标构图。
- [ ] `NearZ` / `FarZ` 未把模型裁掉。
- [ ] 背面剔除与 `bReverseWinding` 组合正确。
- [ ] 需要透明度时，RenderOpacity 与材质顶点色读取都已验证。
- [ ] 父级 Widget 的 RenderOpacity 也能正确影响 mesh。
- [ ] 编辑器预览与 PIE 表现差异已确认。
- [ ] UI 模型面数在预算内。

## 相关章节

- [Slate 与 UMG 框架总览](../03-UMG与Slate基础/01-Slate与UMG框架总览.md)
- [Widget 生命周期与切场景管理](../03-UMG与Slate基础/02-Widget生命周期与切场景管理.md)
- [4.5 SimpleMeshWidget 编辑期崩溃修复](05-SimpleMeshWidget编辑期崩溃修复.md)
- [4.3 富文本 RichTextBlock](03-富文本RichTextBlock.md)

## 来源

- `Projs/GoldenCity/doc/UI_UMG/SimpleMeshWidget架构与RenderOpacity修复详解.md`
  - 一、架构总览（类关系图、数据流）
  - 二、关键对象与字段（UMG 包装层、Slate 渲染层、内部数据结构）
  - 三、`FWidgetStyle` 与 RenderOpacity 机制（传递链、修复前后）
  - 四、OnPaint 完整计算流程（六步、矩阵构建）
  - 五、蒙皮双缓冲机制（写读分离、`RefreshBoneTransforms`、RefPose）
  - 六、RenderOpacity 修复的影响范围与注意事项
  - 七、完整类关系总图；八、相关文件索引
- `Projs/GoldenCity/doc/UI/MeshWidget指南.md`（与 `SimpleMeshWidget美术使用指南.txt` 同文）
  - 二、编辑器参数详解（Mesh/Camera/Render）
  - 三、材质制作规范（UI 域、Blend Mode、UV/顶点色、不可用功能、法线贴图、材质参数动画）
  - 四、模型制作规范；五、常见问题排查；七、性能 Checklist

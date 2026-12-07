# SimpleMeshWidget 架构与 RenderOpacity 修复详解

> 本文记录 SimpleMeshWidget 的完整架构、关键对象/字段的背景知识、CPU 渲染流水线，以及 RenderOpacity 不生效问题的根因分析与修复。

---

## 一、架构总览

SimpleMeshWidget 是一个在 UMG 中以纯 CPU 管线渲染 3D 静态/骨骼网格的 Slate 控件，不使用 SceneCapture / RenderTarget。

### 1.1 类关系图

```
┌──────────────────────────────────────────────────────────────────────┐
│                         UMG 层 (UObject)                              │
│                                                                      │
│  UWidget                                                             │
│    └── USimpleMeshWidget (UMG 包装层)                                 │
│         ├── UPROPERTY: StaticMesh, SkeletalMesh, Materials...        │
│         ├── UPROPERTY: MeshTransform, Camera, TintColor, Render...   │
│         ├── InternalSkComp (USkeletalMeshComponent*)  // 蒙皮驱动    │
│         └── MyMeshWidget (TSharedPtr<SSimpleMeshWidget>)             │
│                                                                      │
├──────────────────────────────────────────────────────────────────────┤
│                         Slate 层 (SWidget)                            │
│                                                                      │
│  SLeafWidget                                                         │
│    └── SSimpleMeshWidget (Slate 渲染层)                              │
│         ├── 数据注入: SetStaticMesh / SetSkeletalMesh / SetMaterials │
│         ├── OnPaint(): 完整 CPU 渲染流水线                            │
│         ├── UpdateSkinnedPositions_GameThread(): 蒙皮双缓冲刷新       │
│         └── mutable scratch 缓冲 (避免每帧分配)                       │
│                                                                      │
├──────────────────────────────────────────────────────────────────────┤
│                         工具层 (namespace)                            │
│                                                                      │
│  SimpleMeshUtils                                                     │
│    ├── ExtractStaticMeshLOD0()    // 静态网格顶点提取                 │
│    ├── ExtractSkeletalMeshLOD0Statics() // 骨骼网格静态属性提取       │
│    ├── ComputeSkinnedPositions()  // 蒙皮顶点计算                     │
│    ├── ComputeRefPosePositions()  // RefPose 兜底                     │
│    ├── BuildViewMatrix()          // 构造 View 矩阵                  │
│    ├── BuildProjMatrix()          // 构造 Projection 矩阵            │
│    ├── TransformVerticesToScreen()// MVP 变换到屏幕空间               │
│    ├── BuildAndSortTriangles()    // 三角形收集+背面剔除+画家排序     │
│    ├── EmitDrawBatches()          // 切批 + MakeCustomVerts 提交      │
│    └── ValidateUIMaterial()       // 校验 MD_UI                      │
│                                                                      │
└──────────────────────────────────────────────────────────────────────┘
```

### 1.2 数据流概览

```
 [UPROPERTY 变更]
       │
       ▼
 USimpleMeshWidget::SynchronizeProperties()
       │
       ▼
 PushPropertiesToSlate()
       │
       ├── SetStaticMesh/SetSkeletalMesh  ──→  触发 bStaticCacheDirty
       ├── SetMaterials                   ──→  触发 bMaterialHandlesDirty
       ├── SetMeshTransform / SetCamera   ──→  直接写入成员
       └── SetTintColor / SetCulling / SetDesiredSize
              │
              ▼
       [每帧 Tick]
              │
    TickSkinned() ──→ UpdateSkinnedPositions_GameThread()
              │            (仅 Skeletal 模式)
              ▼
       [Slate 绘制]
              │
       OnPaint()
         ├── (1) 视口剔除 (MyCullingRect)
         ├── (2) EnsureStaticDataExtracted() + RebuildMaterialHandles()
         ├── (3) 构造 MVP 矩阵
         ├── (4) TransformVerticesToScreen
         ├── (5) BuildAndSortTriangles
         └── (6) EmitDrawBatches (FSlateVertex + MakeCustomVerts)
```

---

## 二、关键对象与字段详解

### 2.1 USimpleMeshWidget (UMG 包装层)

继承自 `UWidget`，负责在 UMG 编辑器中暴露属性、管理骨骼网格组件的生命周期。

#### 核心 UPROPERTY 字段

| 字段 | 类型 | 分类 | 说明 |
|------|------|------|------|
| `StaticMesh` | `TObjectPtr<UStaticMesh>` | Mesh | 静态网格资产，与 SkeletalMesh 二选一 |
| `SkeletalMesh` | `TObjectPtr<USkeletalMesh>` | Mesh | 骨骼网格资产，同时设置时优先 |
| `AnimInstanceClass` | `TSubclassOf<UAnimInstance>` | Mesh | 动画蓝图类，为空则走 RefPose |
| `Materials` | `TArray<TObjectPtr<UMaterialInterface>>`| Mesh | 材质槽数组，必须为 MD_UI |
| `MeshTransform` | `FTransform` | Mesh | 模型在虚拟 3D 空间中的 Transform |
| `bPerspective` | `bool` | Camera | 透视/正交投影 |
| `FOVDeg` | `float` | Camera | 透视 FOV（1°~170°） |
| `CameraDistance` | `float` | Camera | 相机到原点的距离 |
| `CameraTargetOffset` | `FVector` | Camera | 注视点偏移 |
| `EyeRotation` | `FRotator` | Camera | 相机绕模型旋转 |
| `NearZ` / `FarZ` | `float` | Camera | 近/远裁剪面 |
| `TintColor` | `FLinearColor` | Render | 染色（最终会乘以 RenderOpacity） |
| `bCullBackface` | `bool` | Render | 是否开启背面剔除 |
| `bReverseWinding` | `bool` | Render | 模型整体被剔时切换绕序 |
| `DesiredWidgetSize` | `FVector2D` | Render | 控件期望尺寸 |

#### 内部成员

| 字段 | 类型 | 说明 |
|------|------|------|
| `MyMeshWidget` | `TSharedPtr<SSimpleMeshWidget>` | 持有的 Slate 层控件引用 |
| `InternalSkComp` | `TObjectPtr<USkeletalMeshComponent>` | 内部骨骼组件，不挂载 Actor，不渲染场景，仅用于驱动蒙皮计算 |
| `TickerHandle` | `FTSTicker::FDelegateHandle` | CoreTicker 句柄，每帧驱动 `TickSkinned` |

#### InternalSkComp 的特殊配置

```cpp
// USimpleMeshWidget::EnsureInternalSkComp() 中：
InternalSkComp->bAutoActivate = true;
InternalSkComp->SetVisibility(false);
InternalSkComp->SetHiddenInGame(true);
InternalSkComp->SetComponentTickEnabled(true);
InternalSkComp->VisibilityBasedAnimTickOption =
    EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;
InternalSkComp->bEnableUpdateRateOptimizations = false;
InternalSkComp->RegisterComponentWithWorld(World);  // 注：没调 RegisterComponent
```

**关键设计**：此组件 `RegisterComponentWithWorld` 但不做场景渲染（`SetHiddenInGame(true)`），作用仅为驱动动画蓝图求值 + 骨骼姿态刷新。动画 Tick 策略设为 `AlwaysTickPoseAndRefreshBones`，无论是否可见都执行姿态计算。

---

### 2.2 SSimpleMeshWidget (Slate 渲染层)

继承自 `SLeafWidget`（无子控件的叶子节点），所有渲染都在 `OnPaint` 中完成。

#### SLATE_ARGUMENT (构造参数)

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `DesiredSize` | `FVector2D` | `(256, 256)` | 控件期望尺寸 |
| `TintColor` | `FLinearColor` | `White` | 染色颜色 |
| `bCullBackface` | `bool` | `true` | 背面剔除 |
| `bReverseWinding` | `bool` | `false` | 绕序反转 |

#### 核心数据成员

##### 网格资产引用

| 字段 | 类型 | 说明 |
|------|------|------|
| `MeshKind` | `EMeshKind` (enum: None/Static/Skeletal) | 当前网格模式 |
| `StaticMeshPtr` | `TWeakObjectPtr<UStaticMesh>` | 静态网格弱引用 |
| `SkeletalMeshPtr` | `TWeakObjectPtr<USkeletalMesh>` | 骨骼网格弱引用 |
| `OwnedSkComp` | `TWeakObjectPtr<USkeletalMeshComponent>` | 关联的 SK Comp（用于蒙皮） |
| `Materials` | `TArray<TWeakObjectPtr<UMaterialInterface>>` | 材质弱引用数组 |

##### 变换 & 渲染参数

| 字段 | 类型 | 说明 |
|------|------|------|
| `MeshTransform` | `FTransform` | 模型 Transform |
| `Camera` | `FSimpleMeshCameraSnapshot` | 相机参数快照 |
| `TintColor` | `FLinearColor` | 染色颜色（OnPaint 中乘以 RenderOpacity） |
| `bCullBackface` | `bool` | 背面剔除开关 |
| `bReverseWinding` | `bool` | 绕序反转开关 |
| `DesiredSize` | `FVector2D` | 期望尺寸 |

##### 静态缓存（Mesh 改变时重建，mutable）

| 字段 | 类型 | 说明 |
|------|------|------|
| `bStaticCacheDirty` | `bool` | 脏标记 |
| `CachedStaticPositions` | `TArray<FVector3f>` | 静态网格顶点缓存 |
| `CachedUVs` | `TArray<FVector2f>` | UV 缓存 |
| `CachedIndices` | `TArray<uint32>` | 索引缓存 |
| `CachedTriMaterialIdx` | `TArray<int32>` | 每三角形材质槽索引 |
| `CachedNumMaterialSlots` | `int32` | 材质槽数量 |
| `CachedNumVertices` | `int32` | 顶点数 |

##### 蒙皮双缓冲（避免 OnPaint 读到正在写入的蒙皮结果）

| 字段 | 类型 | 说明 |
|------|------|------|
| `SkinnedPositionsA` | `TArray<FVector3f>` | 缓冲 A |
| `SkinnedPositionsB` | `TArray<FVector3f>` | 缓冲 B |
| `SkinnedReadBuffer` | `int32` | 0=A 可读, 1=B 可读（写入另一块后翻转） |
| `ScratchRefToLocals` | `TArray<FMatrix44f>` | RefToLocal 矩阵暂存 |

##### 资源句柄（mutable，材质改变时重建）

| 字段 | 类型 | 说明 |
|------|------|------|
| `bMaterialHandlesDirty` | `bool` | 脏标记 |
| `MaterialBrushes` | `TArray<TSharedPtr<FSlateBrush>>` | 持有 FSlateBrush（生命周期管理） |
| `MaterialHandles` | `TArray<FSlateResourceHandle>` | Slate 渲染资源句柄（传给 MakeCustomVerts） |

##### OnPaint 复用 Scratch（mutable，避免每帧分配）

| 字段 | 类型 | 用途 |
|------|------|------|
| `ScratchScreenLocal` | `TArray<FVector2f>` | 屏幕局部坐标 |
| `ScratchClipW` | `TArray<float>` | 齐次裁剪 W 分量 |
| `ScratchViewZ` | `TArray<float>` | 视空间深度 Z |
| `ScratchSorted` | `TArray<FSimpleSortedTri>` | 排序后三角形列表 |
| `ScratchSlateVerts` | `TArray<FSlateVertex>` | 构造 Slate 顶点 |
| `ScratchSlateIdx` | `TArray<SlateIndex>` | 构造 Slate 索引 |

---

### 2.3 内部数据结构 (SimpleMeshTypes.h)

#### FSimpleMeshCameraSnapshot — 虚拟相机快照

```cpp
struct FSimpleMeshCameraSnapshot
{
    bool      bPerspective = true;   // true=透视, false=正交
    float     FOVDeg       = 45.f;   // 透视 FOV（度）
    float     Distance     = 200.f;  // 相机到原点距离
    float     NearZ        = 1.f;    // 近裁剪面
    float     FarZ         = 10000.f;// 远裁剪面
    FVector   TargetOffset = FVector::ZeroVector; // 注视点偏移
    FRotator  EyeRotation  = FRotator::ZeroRotator; // 绕模型旋转
};
```

相机位置计算：`EyePos = TargetOffset + EyeRotation.RotateVector(FVector(-Distance, 0, 0))`

#### FSimpleSortedTri — 排序用三角形

```cpp
struct FSimpleSortedTri
{
    int32 TriIndex    = 0;  // 原三角形索引（Indices 中的起始槽位）
    int32 MaterialIdx = 0;  // 所属材质槽
    float AvgZ        = 0.f;// 视空间平均深度（越大越远）
};
```

排序策略：**深度倒序（AvgZ desc），同材质相邻合批** → 画家算法。

#### FSimpleMeshSourceView — 网格数据视图

```cpp
struct FSimpleMeshSourceView
{
    const FVector3f*  Positions;       // 顶点（局部空间或 component-space）
    int32             NumVertices;
    const FVector2f*  UVs;
    const uint32*     Indices;         // 拷贝后的索引数组
    int32             NumIndices;
    const int32*      TriMaterialIdx;  // [NumIndices/3]
    int32             NumMaterialSlots;
};
```

---

## 三、FWidgetStyle 与 RenderOpacity 机制详解

> **这是本次 RenderOpacity 修复的核心背景知识。**

### 3.1 FWidgetStyle 是什么

`FWidgetStyle` 是 Slate 框架中随 `OnPaint` 递归传递的样式上下文，携带当前 Widget 及其祖先累积的颜色与透明度信息。定义在 `Styling/WidgetStyle.h`。

```cpp
struct FWidgetStyle
{
    FLinearColor ColorAndOpacityTint;  // 颜色 × 透明度累积
    FLinearColor ForegroundColor;      // 前景色
    FLinearColor SubduedForeground;    // 辅助前景色
};
```

### 3.2 关键方法：GetColorAndOpacityTint()

```cpp
const FLinearColor& GetColorAndOpacityTint() const
{
    return ColorAndOpacityTint;
}
```

这个值由 Slate 绘制系统在递归绘制时计算：**子控件的 ColorAndOpacityTint = 父控件的 ColorAndOpacityTint × 当前控件的 ColorAndOpacity × RenderOpacity**。

### 3.3 RenderOpacity 的传递链路

```
UWidget::RenderOpacity (0.0~1.0, UMG 层设置)
        │
        ▼ (SWidget 构造 / SynchronizeProperties 时)
SWidget::RenderOpacity
        │
        ▼ (Slate 绘制递归时)
父 FWidgetStyle::ColorAndOpacityTint
    × 当前控件 ColorAndOpacity
    × 当前控件 RenderOpacity
        │
        ▼
子控件 OnPaint(const FWidgetStyle& InWidgetStyle, ...)
    └── InWidgetStyle.GetColorAndOpacityTint()
```

#### 关键时序

```
1. UUserWidget::NativeTick (GameThread)
       │
2. Slate 绘制阶段 (Slate Tick / OnPaint)
       │
3. SWidget::PaintArrangedChildren() 递归调用
       ├── 子控件 A: 计算 ChildStyle = ParentStyle × A.ColorAndOpacity × A.RenderOpacity
       │   └── A->OnPaint(..., ChildStyle, ...)
       ├── 子控件 B: 计算 ChildStyle = ParentStyle × B.ColorAndOpacity × B.RenderOpacity
       │   └── B->OnPaint(..., ChildStyle, ...)
       └── ...
```

### 3.4 修复前的 Bug

**问题**：`OnPaint` 中直接使用了成员 `TintColor`，没有乘以 `InWidgetStyle.GetColorAndOpacityTint()`

```cpp
// 修复前 — Bug
const FColor Tint = TintColor.ToFColor(true);
```

**根因**：Slate 的 `InWidgetStyle` 已经携带了父级链路上所有 Widget 累积的 RenderOpacity，但代码没有使用它。在 UMG 蓝图或编辑器中设置 `RenderOpacity` 对 mesh 渲染完全无效。

### 3.5 修复后

```cpp
// 修复后 — 正确
const FLinearColor FinalColor = TintColor * InWidgetStyle.GetColorAndOpacityTint();
const FColor Tint = FinalColor.ToFColor(true);
```

**语义**：
- `TintColor`：用户设定的染色（如偏红/偏蓝）
- `InWidgetStyle.GetColorAndOpacityTint()`：父级链路上的累积颜色×透明度（包含 `RenderOpacity`）
- 两者相乘作为最终顶点色 Tint，写入每个 `FSlateVertex::Color`

这样 `UWidget::RenderOpacity`（0.0~1.0）以及父级 Widget 的透明度都会正确传递到 mesh 材质的顶点颜色，从而影响实际渲染的不透明度。

---

## 四、OnPaint 完整计算流程

### 4.1 流程图

```
OnPaint(Args, AllottedGeometry, MyCullingRect, OutDrawElements, LayerId,
        InWidgetStyle, bParentEnabled)
    │
    ├──[Step 1] 视口剔除
    │   WidgetRect = AllottedGeometry.GetLayoutBoundingRect()
    │   if (!DoRectanglesIntersect(MyCullingRect, WidgetRect)) → return LayerId
    │   if (MeshKind == None) → return LayerId
    │
    ├──[Step 2] 数据就绪检查
    │   EnsureStaticDataExtracted()
    │   │   ├── 若 bStaticCacheDirty:
    │   │   │   ├── Static 模式: ExtractStaticMeshLOD0 → Positions/UVs/Indices/TriMaterialIdx
    │   │   │   └── Skeletal 模式: ExtractSkeletalMeshLOD0Statics → NumVertices/UVs/Indices/TriMaterialIdx
    │   │   └── 清 bStaticCacheDirty
    │   │
    │   if (CachedNumVertices <= 0 || CachedIndices < 3) → return LayerId
    │   │
    │   if (bMaterialHandlesDirty) → RebuildMaterialHandles()
    │   │   └── 每个材质: ValidateUIMaterial → FSlateBrush → GetRenderingResource → FSlateResourceHandle
    │   │
    │   if (MaterialHandles.Num() == 0) → return LayerId
    │   │
    │   ├── 选择位置数据源:
    │   │   ├── Static: PositionsPtr = &CachedStaticPositions
    │   │   └── Skeletal: ReadBuf = SkinnedReadBuffer==0 ? A : B
    │   │       └── 若未就绪 → ComputeRefPosePositions 兜底
    │   │
    ├──[Step 3] 构造矩阵
    │   LocalSize = AllottedGeometry.GetLocalSize()
    │   Model = MeshTransform.ToMatrixWithScale()
    │   View  = BuildViewMatrix(Camera)
    │   │   └── EyePos = TargetOffset + EyeRotation.RotateVector(FVector(-Distance,0,0))
    │   │       使用 FLookAtMatrix(EyePos, TargetOffset, FVector::UpVector)
    │   Proj  = BuildProjMatrix(Camera, LocalSize)
    │   │   ├── 透视: 基于 FOVDeg + LocalSize 宽高比, FReversedZPerspectiveMatrix
    │   │   └── 正交: FReversedZOrthoMatrix, 半高 = Distance (近似)
    │   │
    ├──[Step 4] 顶点变换
    │   TransformVerticesToScreen(Model, View, Proj, LocalSize, *PositionsPtr,
    │       ScratchScreenLocal, ScratchClipW, ScratchViewZ)
    │   │
    │   └── 每个顶点:
    │       WorldPos = Model × LocalPos          // 模型→世界
    │       ViewPos  = View  × WorldPos           // 世界→视空间
    │       ClipPos  = Proj  × ViewPos            // 视空间→裁剪空间
    │       │
    │       if (ClipPos.W <= NearEps) → 标记为近裁剪面后方（后续剔除）
    │       │
    │       NDC = ClipPos / ClipPos.W             // 透视除法 → NDC [-1,1]
    │       ScreenLocal.X = (NDC.X*0.5+0.5) * LocalSize.X  // → widget 像素坐标
    │       ScreenLocal.Y = (1 - (NDC.Y*0.5+0.5)) * LocalSize.Y // Y轴翻转
    │       ViewZ = ViewPos.Z                     // 视空间深度（用于排序）
    │
    ├──[Step 5] 三角形构建 + 排序
    │   BuildAndSortTriangles(Indices, TriMaterialIdx,
    │       ScratchScreenLocal, ScratchClipW, ScratchViewZ,
    │       bCullBackface, bReverseWinding, ScratchSorted)
    │   │
    │   └── 每个三角形:
    │       1. 读取 3 个顶点索引 → 3 个屏幕坐标
    │       2. 若任意顶点 ClipW < NearEps → 跳过（在近裁剪面后方）
    │       3. 背面检测:
    │          Edge1 = V1 - V0, Edge2 = V2 - V0
    │          CrossZ = Edge1.X*Edge2.Y - Edge1.Y*Edge2.X
    │          if (bCullBackface && CrossZ * (bReverseWinding?-1:1) <= 0) → 跳过
    │       4. 存活三角形 → FSimpleSortedTri(TriIdx, MatIdx, AvgViewZ)
    │       5. 排序: (AvgZ desc, MaterialIdx) // 画家算法 + 同材质相邻合批
    │
    ├──[Step 6] 切批 & 提交
    │   FinalColor = TintColor * InWidgetStyle.GetColorAndOpacityTint()
    │   Tint = FinalColor.ToFColor(true)
    │   │
    │   EmitDrawBatches(OutDrawElements, LayerId, AllottedGeometry,
    │       ScratchSorted, CachedIndices,
    │       ScratchScreenLocal, CachedUVs,
    │       MaterialHandles, Tint,
    │       ScratchSlateVerts, ScratchSlateIdx)
    │   │
    │   └── 遍历 Sorted 相邻同材质三角形:
    │       1. 每组独立顶点索引 → FSlateVertex {Position(TexCoord), Color=Tint, UV}
    │       2. SlateIndex = 局部索引
    │       3. OutDrawElements.AddItem → MakeCustomVerts(Handle, Verts, Indices)
    │           // 注意：MakeCustomVerts 内部会拷贝 Verts/Indices 到 Slate 命令缓冲
    │
    └── return LayerId + 1
```

### 4.2 关键矩阵构建细节

#### BuildViewMatrix
```
EyePos = Camera.TargetOffset + Camera.EyeRotation.RotateVector(FVector(-Camera.Distance, 0, 0))
ViewMatrix = FLookAtMatrix(EyePos, Camera.TargetOffset, FVector::UpVector)
```
UE5 使用反向 Z 缓冲（Reversed-Z）：近处 Z=1，远处 Z=0。

#### BuildProjMatrix
- **透视**：`FReversedZPerspectiveMatrix(FOV * 0.5 * PI/180, AspectRatio, 1.0, NearZ, FarZ)`
- **正交**：`FReversedZOrthoMatrix(HalfWidth, HalfHeight, NearZ, FarZ)`
  - HalfHeight ≈ Camera.Distance（近似，当前未暴露独立的 OrthoHeight）

---

## 五、蒙皮双缓冲机制

### 5.1 为什么需要双缓冲

```
GameThread (每帧):
    TickSkinned() → UpdateSkinnedPositions_GameThread()
        │
        ├── 写入 SkinnedPositionsB (当 SkinnedReadBuffer==0)
        │   或 写入 SkinnedPositionsA (当 SkinnedReadBuffer==1)
        │
        └── SkinnedReadBuffer ^= 1  // 翻转

Slate 绘制线程:
    OnPaint()
        └── ReadBuf = SkinnedReadBuffer==0 ? SkinnedPositionsA : SkinnedPositionsB
        └── 始终读"另一块"
```

**核心保证**：写入只发生在未激活的读缓冲，避免 OnPaint 读到正在写入的脏数据。

### 5.2 刷新骨骼姿态

```cpp
// SSimpleMeshWidget::UpdateSkinnedPositions_GameThread()
SkComp->RefreshBoneTransforms(nullptr);  // 同步刷新，避免与并行动画求值竞态
ComputeSkinnedPositions(SkComp, WriteBuf, ScratchRefToLocals);
```

`RefreshBoneTransforms(nullptr)` 强制同步刷新骨骼变换，防止动画系统在并行线程求值时产生竞态。

### 5.3 Fallback: RefPose

当 SK Comp 尚未就绪或在编辑器预览时，使用 RefPose：

```cpp
ComputeRefPosePositions(SK, WriteBuf);
// 内部: 用单位矩阵作为 RefToLocal，读取 LOD0 的顶点位置
```

---

## 六、RenderOpacity 修复的影响范围

### 6.1 修复前行为

- `UWidget::RenderOpacity` 设置任何值均不影响 mesh 渲染
- `TintColor` 固定作为顶点色写入
- 父级 Widget 的透明度也不会传递

### 6.2 修复后行为

- `RenderOpacity = 0.0` → mesh 完全透明（顶点色 RGB 正确但 Alpha=0）
- `RenderOpacity = 0.5` → mesh 半透明
- `RenderOpacity = 1.0` → 保持原有 `TintColor` 效果
- 父级 Widget 的 RenderOpacity 也会正确累积传递

### 6.3 注意事项

1. **此修复仅影响顶点色的 Alpha 通道**。如果材质使用 `VertexColor` 节点做不透明度，效果直接生效。如果材质使用其他不透明度来源（如纹理 Alpha），需要材质配合读取顶点色。
2. `FColor::ToFColor(true)` 使用 `FMath::RoundToInt(Saturate(v) * 255)` 做量化，精度足够 UI 使用。
3. 当 `RenderOpacity` 的累积结果导致 `FinalColor.A` 接近 0 时，mesh 会看起来完全消失——这是预期行为。

---

## 七、完整类关系总图

```
┌─────────────────────────────────────────────────────────────────────┐
│  UObject                                                            │
│    └─ UVisual                                                       │
│        └─ UWidget                                                   │
│            └─ USimpleMeshWidget  ◄─── UMG 编辑器可见                 │
│                 │ Has-A: TSharedPtr<SSimpleMeshWidget>              │
│                 │ Has-A: USkeletalMeshComponent* (不渲染, 仅蒙皮)   │
│                 │ Uses: FTSTicker (CoreTicker, 每帧 TickSkinned)    │
│                 │                                                    │
│  SWidget  ◄─── Slate 原生控件基类                                    │
│    └─ SLeafWidget  (无子控件)                                       │
│        └─ SSimpleMeshWidget  ◄─── Slate 渲染层                      │
│             Uses: SimpleMeshUtils (namespace, 工具函数集)            │
│             Uses: FSimpleMeshCameraSnapshot (相机参数结构体)          │
│             Uses: FSimpleSortedTri (排序结构体)                      │
│             Uses: FSlateBrush / FSlateResourceHandle (材质句柄)      │
│                                                                      │
│  FSimpleMeshCameraSnapshot  (纯 POD, SimpleMeshTypes.h)             │
│  FSimpleSortedTri           (纯 POD, SimpleMeshTypes.h)             │
│  FSimpleMeshSourceView      (纯 POD, SimpleMeshTypes.h)             │
│                                                                      │
│  SimpleMeshUtils                                                     │
│    ├─ ExtractStaticMeshLOD0()                                       │
│    ├─ ExtractSkeletalMeshLOD0Statics()                              │
│    ├─ ComputeSkinnedPositions()                                     │
│    ├─ ComputeRefPosePositions()                                     │
│    ├─ BuildViewMatrix() / BuildProjMatrix()                         │
│    ├─ TransformVerticesToScreen()                                   │
│    ├─ BuildAndSortTriangles()                                       │
│    ├─ EmitDrawBatches()                                             │
│    └─ ValidateUIMaterial()                                          │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 八、相关文件索引

| 文件 | 路径 |
|------|------|
| UMG 包装层 | `Source/GoldenCity/UI/MeshWidget/USimpleMeshWidget.h` / `.cpp` |
| Slate 渲染层 | `Source/GoldenCity/UI/MeshWidget/SSimpleMeshWidget.h` / `.cpp` |
| 数据结构 | `Source/GoldenCity/UI/MeshWidget/SimpleMeshTypes.h` |
| 工具函数 | `Source/GoldenCity/UI/MeshWidget/SimpleMeshUtils.h` / `.cpp` |
| 使用说明 | `Source/GoldenCity/UI/MeshWidget/README.md` |
| 美术指南 | `Source/GoldenCity/UI/MeshWidget/ARTIST_GUIDE.md` |

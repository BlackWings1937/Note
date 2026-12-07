# SimpleMeshWidget 编辑期编辑材质导致崩溃的修复详解

> 面向"Unity 转 UE 小白"的科普向修复笔记。
>
> **场景**：在 UMG 编辑器里打开了使用 `SimpleMeshWidget` 的 Widget 蓝图，然后**同时**在材质编辑器里编辑/保存这个 widget 正在使用的材质 → UE 崩溃。
>
> **崩溃栈关键行**：`FMaterialRenderProxy::UpdateUniformExpressionCacheIfNeeded` 上的 vtable 调用为 `0x00000000`（空指针虚函数调用）。
>
> **修复目标**：让 Slate 端在材质被重编/释放期间不再持有"已经死掉的"`FMaterialRenderProxy` 引用。

---

## 一、Unity 视角的速读对照（先建立直觉）

| Unity 概念 | UE 大致对应 | 区别 |
|---|---|---|
| `MonoBehaviour` 在 GameObject 上 Tick | `AActor` / `UActorComponent` 在 `UWorld` 里 Tick | UE 多了 `FTSTicker`、`FTickableGameObject` 等更"轻量"的 Tick 形式 |
| `Material` (CPU C# 句柄) + `Shader` (GPU) | `UMaterialInterface` (CPU UObject) + `FMaterial` / `FMaterialRenderProxy` (RT 端 C++ 对象) | UE 严格区分 **GameThread 句柄** 与 **RenderThread 实际数据**，两者通过命令队列通信 |
| 主线程 + RenderThread 内部并行（多数情况下不暴露给业务） | **明确的两个线程**：GameThread / RenderThread，命令通过 `ENQUEUE_RENDER_COMMAND` 排队 | 写 UE 必须时刻意识到"我现在改的东西，RT 那边可能正在用" |
| UGUI / UI Toolkit | UMG（UWidget 树） + Slate（SWidget 渲染层） | UE 的 UMG 只是一层 UObject 包装，真正画东西的是 Slate |
| `Graphics.DrawMeshNow` 走 GPU | 本项目 `SimpleMeshWidget` 是**纯 CPU** 把三角形顶点变换到屏幕空间，再交 Slate 一批批绘制 | 所以才会持有材质句柄 → 引出本次崩溃 |

> 一句话：**UE 里"材质对象"是个只在主线程用的 UObject 句柄，真正参与 GPU 渲染的是它的 RenderProxy；这个 RenderProxy 在你"保存材质"时会被替换/释放，谁还拿着旧的就会炸。**

---

## 二、为什么会崩？关键背景知识

### 2.1 关键对象 / 类速查表

| 名称 | 在哪个线程 | 生命周期由谁管 | 我们这次修复涉及它的什么行为 |
|---|---|---|---|
| `UMaterialInterface` | GameThread | UObject GC | 编辑器里"保存材质" → 触发 `OnObjectPropertyChanged` 广播；若没人引用还可能被 GC |
| `UMaterial`（`UMaterialInterface` 的子类） | GameThread | UObject GC | `IsCompiling()` 表示后端着色器还在编 |
| `UMaterialInstance`（也是子类） | GameThread | UObject GC | 通过 `Parent` 指向另一个 `UMaterialInterface`（链式继承） |
| `FMaterial` | RenderThread | 由 `UMaterial` 控制 | 编辑/保存时会被销毁重建 |
| `FMaterialRenderProxy` | RenderThread | 由 `UMaterial` 控制 | 渲染端真正调用 `UpdateUniformExpressionCacheIfNeeded` 的那个对象，**这次崩溃就崩在它的 vtable 上** |
| `FSlateBrush` | GameThread 持有，RT 引用其 ResourceObject | 我们自己 `MakeShared` | `Brush->ResourceObject` 指向 `UMaterialInterface`，**不是 UPROPERTY，所以不会被 GC 标记为强引用！**（坑点之一） |
| `FSlateResourceHandle` | GameThread 创建，RT 用 | 调 `Brush->GetRenderingResource()` 得到 | 内部携带向 RT 端材质 proxy 的引用快照，**材质重编后会失效** |
| `SSimpleMeshWidget` | GameThread (Slate) | `TSharedPtr` | 持有 `Materials` / `MaterialBrushes` / `MaterialHandles` 三个数组 |
| `USimpleMeshWidget` | GameThread (UMG) | UObject GC | 是 UPROPERTY 持有材质的"上层 owner"；这次新增编辑器监听 |
| `FCoreUObjectDelegates::OnPreObjectPropertyChanged` / `OnObjectPropertyChanged` | GameThread | 引擎全局静态 | 任何 UObject 的属性被编辑前/后会广播 |
| `FlushRenderingCommands()` | GameThread 调用 | 引擎提供 | **阻塞主线程，等 RT 把队列里所有命令跑完**——本次修复的关键武器 |

### 2.2 关键流程：材质编辑保存时，UE 内部发生了什么？

```
[材质编辑器点保存]
    │
    ▼ (GameThread)
UMaterial::PostEditChangeProperty()
    │
    ├── 广播 FCoreUObjectDelegates::OnPreObjectPropertyChanged   ← 我们的钩子点 A
    │
    ├── 触发 ShaderMap 重编（IsCompiling() = true）
    │
    ├── ENQUEUE_RENDER_COMMAND: 销毁旧的 FMaterial / FMaterialRenderProxy
    │       ▼ (RenderThread 异步执行)
    │   delete OldRenderProxy;   ← 此刻 vtable = 0
    │   create NewRenderProxy;
    │
    └── 广播 FCoreUObjectDelegates::OnObjectPropertyChanged       ← 我们的钩子点 B
```

而**与此同时**，UMG 编辑器另一个 tick 里 `SSimpleMeshWidget::OnPaint` 还在跑，它已经把一个 batch 排进了 RT 队列：
> "亲爱的 RT，请用这个 `FMaterialRenderProxy*` 画 N 个三角形"

两条命令在 RT 队列里**交错执行**，绘制命令拿到的就是已经被 `delete` 掉的指针 → 进入 `UpdateUniformExpressionCacheIfNeeded` 时 vtable 指向 `0x00000000` → 崩溃。

### 2.3 关键时序图（崩溃路径）

```
GameThread                 RenderThread
─────────────────────      ─────────────────────
保存材质
  ENQUEUE: DeleteProxy ──▶  ┐
                             │ (排队中)
SimpleMesh OnPaint           │
  MakeCustomVerts(proxy*)──▶ ┐
  ENQUEUE: Draw(proxy*) ──▶  │
                             ▼
                            DeleteProxy   (proxy 已死)
                             ▼
                            Draw(proxy*)  ← vtable=0 → 💥
```

---

## 三、修复思路总览

只要保证下面三件事，崩溃就不会发生：

1. **改材质前**：让 Slate 端把所有引用旧 `proxy` 的批次都跑完。  
   → `FlushRenderingCommands()`
2. **改材质前/后**：让 `SSimpleMeshWidget` 丢掉旧的 `FSlateBrush` 和 `FSlateResourceHandle`，下一帧 `OnPaint` 从 `Materials` 重新拿。  
   → 新增 `InvalidateMaterialHandles()`
3. **极端情况兜底**：`OnPaint` 里如果发现材质还在编译（`IsCompiling()`）或 handle 无效，**这一帧干脆不画**。

修复后的时序：

```
GameThread                       RenderThread
─────────────────────            ─────────────────────
[材质 PreEdit 广播]
  USimpleMeshWidget::OnAnyObjectPreChange
    │ DoesObjectAffectOurMaterials? Yes
    │ FlushRenderingCommands() ─────▶ 等 RT 跑完所有 Draw
    │                                  ✓ 旧 proxy 不再被任何 batch 引用
    │ MyMeshWidget->InvalidateMaterialHandles()
    ▼
  Brush / Handle 数组清空，bMaterialHandlesDirty = true

[引擎销毁旧 proxy / 创建新 proxy]

[材质 PostEdit 广播]
  USimpleMeshWidget::OnAnyObjectPostChange
    │ FlushRenderingCommands() ─────▶ 等 RT 完成新 proxy 的初始化
    │ InvalidateMaterialHandles() (再清一次保险)
    ▼

[下一帧 OnPaint]
  bMaterialHandlesDirty = true → RebuildMaterialHandles()
    │ 重新拿到的 Handle 关联的是「新 proxy」
    │ IsCompiling()? 是的话 return; 跳过本帧
    ▼ 安全绘制
```

---

## 四、关键代码段（带逐行注释）

### 4.1 SSimpleMeshWidget.h —— 暴露失效接口

```cpp
/**
 * 立即丢弃所有 Slate 端的 brush / handle，下一次 OnPaint 会重建。
 * 由 USimpleMeshWidget 在监听到材质 PreEdit/PostEdit 时调用，避免持有
 * 即将被材质编辑器重新编译/释放的 FMaterialRenderProxy 引用。
 */
void InvalidateMaterialHandles();
```

> **要点**：`SSimpleMeshWidget` 不是 UObject，不能监听属性变更，所以由上层 `USimpleMeshWidget` 监听并主动调它。

### 4.2 SSimpleMeshWidget.cpp —— `SetMaterials` 立即清缓存

```cpp
void SSimpleMeshWidget::SetMaterials(const TArray<UMaterialInterface*>& InMats)
{
    Materials.Reset();
    Materials.Reserve(InMats.Num());
    for (UMaterialInterface* M : InMats)
    {
        Materials.Emplace(M);   // 用 TWeakObjectPtr，避免阻止 GC
    }

    // ★ 关键：FSlateBrush::ResourceObject 不在外层 UObject 的 UPROPERTY 引用图里，
    //   旧材质一旦失去其它强引用就可能被 GC 提前回收，导致 brush 里持有悬挂指针。
    //   所以 SetMaterials 里要立刻把旧 brush / handle 全部丢掉。
    MaterialBrushes.Reset();
    MaterialHandles.Reset();
    bMaterialHandlesDirty = true;
}

void SSimpleMeshWidget::InvalidateMaterialHandles()
{
    MaterialBrushes.Reset();
    MaterialHandles.Reset();
    bMaterialHandlesDirty = true;
}
```

### 4.3 SSimpleMeshWidget.cpp —— `RebuildMaterialHandles` null 材质防护

```cpp
void SSimpleMeshWidget::RebuildMaterialHandles() const
{
    MaterialBrushes.Reset();
    MaterialHandles.Reset();

    UMaterialInterface* Fallback = nullptr;
    for (const TWeakObjectPtr<UMaterialInterface>& MW : Materials)
    {
        UMaterialInterface* Mat = MW.Get();
        if (!SimpleMeshUtils::ValidateUIMaterial(Mat))
        {
            Mat = Fallback;   // 不是 MD_UI 域材质就回退
        }

        TSharedPtr<FSlateBrush> Brush = MakeShared<FSlateBrush>();
        Brush->DrawAs = ESlateBrushDrawType::Image;
        Brush->ImageSize = FVector2D(64.0, 64.0);

        FSlateResourceHandle Handle;
        if (Mat)
        {
            Brush->SetResourceObject(Mat);
            // ★ 仅在确实有有效 ResourceObject 时才取 handle，否则会让渲染端尝试解析 None
            //   资源，部分版本会触发 ensure / 崩溃。
            Handle = Brush->GetRenderingResource();
        }

        MaterialBrushes.Add(Brush);
        MaterialHandles.Add(Handle);   // 允许 invalid handle，下游已检查 IsValid()
    }
    bMaterialHandlesDirty = false;
}
```

### 4.4 SSimpleMeshWidget.cpp —— `OnPaint` 兜底跳帧

```cpp
if (bMaterialHandlesDirty)
{
    RebuildMaterialHandles();
}
if (MaterialHandles.Num() == 0) return LayerId;

#if WITH_EDITOR
// ★ 兜底 1：编辑器里材质正在编译时 RenderProxy 处于半构造状态，跳过本帧
for (const TWeakObjectPtr<UMaterialInterface>& MW : Materials)
{
    UMaterialInterface* M = MW.Get();
    if (!M) continue;
    if (UMaterial* Base = M->GetMaterial())
    {
        if (Base->IsCompiling())
        {
            return LayerId;
        }
    }
}
#endif

// ★ 兜底 2：任一 handle 无效（None 材质 / 非 UI 域材质）也跳过
for (const FSlateResourceHandle& H : MaterialHandles)
{
    if (!H.IsValid())
    {
        return LayerId;
    }
}
```

### 4.5 USimpleMeshWidget.h —— 新增编辑器监听成员

```cpp
protected:
    virtual void BeginDestroy() override;     // 取消订阅

#if WITH_EDITOR
private:
    /**
     * 监听任意 UObject 属性变更。命中"我的材质"则 Flush + Invalidate。
     */
    void OnAnyObjectPreChange (UObject* Obj, const class FEditPropertyChain& PropChain);
    void OnAnyObjectPostChange(UObject* Obj, struct FPropertyChangedEvent&  PropEvent);
    bool DoesObjectAffectOurMaterials(UObject* Obj) const;

    FDelegateHandle PreEditPropertyHandle;
    FDelegateHandle PostEditPropertyHandle;
#endif
```

### 4.6 USimpleMeshWidget.cpp —— 构造时订阅，BeginDestroy 取消

```cpp
USimpleMeshWidget::USimpleMeshWidget(const FObjectInitializer& ObjectInitializer)
    : Super(ObjectInitializer)
{
#if WITH_EDITOR
    // CDO / Archetype 不订阅（它们不会真正参与渲染）
    if (!HasAnyFlags(RF_ClassDefaultObject | RF_ArchetypeObject))
    {
        PreEditPropertyHandle = FCoreUObjectDelegates::OnPreObjectPropertyChanged.AddUObject(
            this, &USimpleMeshWidget::OnAnyObjectPreChange);
        PostEditPropertyHandle = FCoreUObjectDelegates::OnObjectPropertyChanged.AddUObject(
            this, &USimpleMeshWidget::OnAnyObjectPostChange);
    }
#endif
}

void USimpleMeshWidget::BeginDestroy()
{
#if WITH_EDITOR
    if (PreEditPropertyHandle.IsValid())
    {
        FCoreUObjectDelegates::OnPreObjectPropertyChanged.Remove(PreEditPropertyHandle);
        PreEditPropertyHandle.Reset();
    }
    if (PostEditPropertyHandle.IsValid())
    {
        FCoreUObjectDelegates::OnObjectPropertyChanged.Remove(PostEditPropertyHandle);
        PostEditPropertyHandle.Reset();
    }
#endif
    Super::BeginDestroy();
}
```

> **小白提问**：`BeginDestroy()` 是什么？  
> **答**：UObject 的析构准备阶段。比 C++ 析构函数更早调用，是引擎在 GC 标记完毕、即将真正释放对象之前调用的钩子。**取消订阅必须放这里**，否则可能在对象已经半死的状态下还被广播回调到，造成访问已释放内存。  
> 对应 Unity 大致是 `OnDestroy()` 阶段，但 UE 还有一个更靠后的 `FinishDestroy()`。

### 4.7 USimpleMeshWidget.cpp —— 命中判断（沿 Parent 链向上找）

```cpp
bool USimpleMeshWidget::DoesObjectAffectOurMaterials(UObject* Obj) const
{
    if (!Obj) return false;

    for (const TObjectPtr<UMaterialInterface>& M : Materials)
    {
        UMaterialInterface* Used = M.Get();
        if (!Used) continue;

        if (Used == Obj)              return true;   // 直接命中
        if (Used->GetMaterial() == Obj) return true; // 命中其底层 UMaterial（最常见）

        // 顺着 MaterialInstance 的 Parent 链向上找
        UMaterialInterface* P = Used;
        int32 Guard = 0;
        while (UMaterialInstance* MI = Cast<UMaterialInstance>(P))
        {
            if (++Guard > 16) break;            // 防御性，避免环
            P = MI->Parent;
            if (!P) break;
            if (P == Obj) return true;
        }
    }
    return false;
}
```

> **为什么要沿 Parent 链向上**？  
> 实际工程里挂在 widget 上的常常是 `MaterialInstance`（MI）。但你在材质编辑器里编辑/保存的，往往是它的 **父 `UMaterial`**（甚至是父 MI 的父 MI）。如果只比对"是不是同一个 UObject 指针"，会漏掉这种"被父级牵连"的情况。

### 4.8 USimpleMeshWidget.cpp —— 钩子回调

```cpp
#if WITH_EDITOR
void USimpleMeshWidget::OnAnyObjectPreChange(UObject* Obj, const FEditPropertyChain&)
{
    if (!DoesObjectAffectOurMaterials(Obj)) return;

    // 1) 阻塞等待 RT 把已经在路上的 draw 命令跑完，
    //    保证后续不再有命令引用即将被释放的旧 FMaterialRenderProxy。
    FlushRenderingCommands();

    // 2) 把 Slate 端 brush / handle 全部丢掉，下一帧 OnPaint 会重建。
    if (MyMeshWidget.IsValid())
    {
        MyMeshWidget->InvalidateMaterialHandles();
    }
}

void USimpleMeshWidget::OnAnyObjectPostChange(UObject* Obj, FPropertyChangedEvent&)
{
    if (!DoesObjectAffectOurMaterials(Obj)) return;

    // 等待新的 FMaterial / proxy 完成在 RT 上的初始化，再让下一帧重建 handle。
    FlushRenderingCommands();
    if (MyMeshWidget.IsValid())
    {
        MyMeshWidget->InvalidateMaterialHandles();
    }
}
#endif
```

### 4.9 USimpleMeshWidget.cpp —— 编辑器 PreviewWorld 不注册 SkComp

```cpp
void USimpleMeshWidget::EnsureInternalSkComp()
{
    if (InternalSkComp) return;
    UWorld* World = GetWorld();
    if (!World) return;

#if WITH_EDITOR
    // ★ UMG Designer / 资产预览的 PreviewWorld 不适合直接 RegisterComponentWithWorld，
    //   那里没有合适的 Actor Owner，且 RefreshBoneTransforms 在该上下文下容易踩到野路径。
    //   编辑器里 Skeletal 模式下统一回退到 RefPose，等到 PIE / 运行时再启用真正的蒙皮组件。
    if (!World->IsGameWorld())
    {
        return;
    }
#endif
    InternalSkComp = NewObject<USkeletalMeshComponent>(this, NAME_None, RF_Transient);
    // ... 设置参数 ...
    InternalSkComp->RegisterComponentWithWorld(World);
}
```

---

## 五、关键方法/API 速查（按"小白看到代码不知道是干嘛的"分组）

### 5.1 渲染线程同步

| API | 作用 | 何时用 |
|---|---|---|
| `FlushRenderingCommands()` | **阻塞当前线程**，等 RT 把队列里所有命令执行完 | 在销毁/替换"RT 还在用的资源"前；本次修复在 PreEdit/PostEdit 各调一次 |
| `ENQUEUE_RENDER_COMMAND(...)` | 把 lambda 排队到 RT 后续执行 | 引擎内部用得多，业务代码偶尔需要 |

### 5.2 编辑器属性变更广播

| API | 触发时机 |
|---|---|
| `FCoreUObjectDelegates::OnPreObjectPropertyChanged` | 任意 UObject 属性即将被编辑（值还是旧的） |
| `FCoreUObjectDelegates::OnObjectPropertyChanged` | 任意 UObject 属性已经被编辑（值是新的） |
| `UObject::PreEditChange` / `PostEditChangeProperty` | 单个对象自己的虚函数版本 |

> **小白注意**：上面是**全局广播**，所有 UObject 改任何属性都会调你的回调，所以**必须**在回调里加 `DoesObjectAffectOurMaterials` 这种过滤逻辑，不然性能会爆。

### 5.3 材质链相关

| API | 作用 |
|---|---|
| `UMaterialInterface::GetMaterial()` | 沿 MI Parent 链一直走到底层 `UMaterial` |
| `UMaterial::IsCompiling()` | 着色器编译尚未完成时为 true |
| `UMaterialInstance::Parent` | 直接父级（可能还是 MI） |

### 5.4 Slate Brush / Handle

| API | 作用 |
|---|---|
| `FSlateBrush::SetResourceObject(UObject*)` | 让 brush 指向一个 UObject（材质/纹理） |
| `FSlateBrush::GetRenderingResource()` | 拿到 RT 端解析后的句柄；如果 ResourceObject 是 None，**部分版本会 ensure 或解析失败** |
| `FSlateResourceHandle::IsValid()` | 检查句柄是否解析成功 |

### 5.5 UObject 生命周期

| 阶段 | 含义 | 本笔记用途 |
|---|---|---|
| 构造函数 | UObject 被 NewObject 创建 | 订阅 `OnPreObjectPropertyChanged` 等 |
| `BeginDestroy` | GC 标记完毕，准备释放前的最后机会 | 取消订阅 |
| `FinishDestroy` | 真正即将释放 | 不在本次修复涉及 |

> CDO（Class Default Object）= 类默认对象。UE 给每个 UClass 自动创建一个"模板对象"，反射、属性默认值都靠它。**CDO 不参与游戏运行，所以构造里要排除它**：`HasAnyFlags(RF_ClassDefaultObject | RF_ArchetypeObject)`。

---

## 六、整体修复时序图（合订版）

```mermaid
sequenceDiagram
    participant ME as 材质编辑器(GameThread)
    participant CB as FCoreUObjectDelegates
    participant U as USimpleMeshWidget
    participant S as SSimpleMeshWidget
    participant RT as RenderThread

    Note over ME: 用户保存材质
    ME->>CB: 广播 OnPreObjectPropertyChanged(MaterialA)
    CB->>U: OnAnyObjectPreChange(MaterialA)
    U->>U: DoesObjectAffectOurMaterials? YES
    U->>RT: FlushRenderingCommands() (阻塞)
    RT-->>U: 已跑完旧 batch，旧 proxy 不再被引用
    U->>S: InvalidateMaterialHandles()
    S->>S: MaterialBrushes/Handles 清空, dirty=true

    ME->>RT: ENQUEUE Delete OldRenderProxy
    ME->>RT: ENQUEUE Create NewRenderProxy
    ME->>CB: 广播 OnObjectPropertyChanged(MaterialA)
    CB->>U: OnAnyObjectPostChange(MaterialA)
    U->>RT: FlushRenderingCommands() (再次阻塞)
    RT-->>U: 新 proxy 已就绪
    U->>S: InvalidateMaterialHandles()

    Note over S: 下一帧
    S->>S: OnPaint: dirty=true → RebuildMaterialHandles
    S->>S: IsCompiling? 否 / Handle.IsValid? 是
    S->>RT: MakeCustomVerts (用新 proxy)
    RT-->>S: 安全绘制 ✓
```

---

## 七、移植到其他自定义 Slate 控件的检查清单

如果你也写了一个"在 Slate 里直接持有 `UMaterialInterface*` 并自己组帧绘制"的控件（包括 Niagara CPU 模式、自定义 SLeafWidget），请逐项核对：

- [ ] 持有材质用的是 `TWeakObjectPtr<UMaterialInterface>`（让 GC 可以回收）
- [ ] 创建 `FSlateBrush` 后**只在 ResourceObject 非空时**才 `GetRenderingResource()`
- [ ] `SetMaterials` 类接口里在替换数组之后**立即** `Reset()` brush / handle 数组
- [ ] 暴露一个 `InvalidateMaterialHandles()` 给上层 UObject
- [ ] 上层 UObject 监听 `FCoreUObjectDelegates::OnPreObjectPropertyChanged` / `OnObjectPropertyChanged`
- [ ] 命中判断要沿 `UMaterialInstance::Parent` 链向上找
- [ ] 命中后先 `FlushRenderingCommands()` 再 `InvalidateMaterialHandles()`
- [ ] `BeginDestroy` 里反订阅
- [ ] `OnPaint` 里加 `IsCompiling()` 与 `Handle.IsValid()` 兜底跳帧
- [ ] 编辑器 PreviewWorld（`!World->IsGameWorld()`）下不要乱 `RegisterComponentWithWorld`

---

## 八、文件索引

- `GoldenCity/Source/GoldenCity/UI/MeshWidget/SSimpleMeshWidget.h`
- `GoldenCity/Source/GoldenCity/UI/MeshWidget/SSimpleMeshWidget.cpp`
- `GoldenCity/Source/GoldenCity/UI/MeshWidget/USimpleMeshWidget.h`
- `GoldenCity/Source/GoldenCity/UI/MeshWidget/USimpleMeshWidget.cpp`

相关引擎源码（看一眼能加深理解）：

- `Engine/Source/Runtime/Engine/Private/Materials/MaterialRenderProxy.cpp`：`UpdateUniformExpressionCacheIfNeeded` 即崩溃发生的函数
- `Engine/Source/Runtime/RenderCore/Public/RenderingThread.h`：`FlushRenderingCommands` 声明
- `Engine/Source/Runtime/CoreUObject/Public/UObject/UObjectGlobals.h`：`FCoreUObjectDelegates` 声明
- `Engine/Source/Runtime/SlateCore/Public/Styling/SlateBrush.h`：`FSlateBrush::GetRenderingResource`

---

## 九、配套笔记

- 同目录《SimpleMeshWidget架构与RenderOpacity修复详解.md》：讲整个控件三层架构、CPU 渲染流水线、RenderOpacity 修复，**先看那篇了解架构，再看本篇看为什么编辑期会崩**。

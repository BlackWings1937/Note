# 4.5 SimpleMeshWidget 编辑期崩溃修复

> 保存被 `SimpleMeshWidget` 使用的材质时，RenderThread 销毁旧 `FMaterialRenderProxy` 与 Slate 已排队的绘制命令交错，导致 `vtable = 0x0`；修复以“刷新渲染命令、失效材质句柄、编译期跳帧”三条措施消除竞态。

## 背景

崩溃场景：UMG 编辑器中打开使用 `SimpleMeshWidget` 的 Widget 蓝图，同时在材质编辑器中编辑并保存该 Widget 正在使用的材质，UE 崩溃。

崩溃栈关键行位于 `FMaterialRenderProxy::UpdateUniformExpressionCacheIfNeeded`，vtable 调用地址为 `0x00000000`，即空指针虚函数调用。

修复目标不是绕开材质编辑，而是保证 Slate 端在材质被重编或释放期间不再持有“已经死掉的”`FMaterialRenderProxy` 引用：

1. 改材质前，让 Slate 端所有引用旧 proxy 的批次执行完。
2. 改材质前后，让 `SSimpleMeshWidget` 丢掉旧 `FSlateBrush` 与 `FSlateResourceHandle`，下一帧从 `Materials` 重建。
3. 极端情况下，如果材质仍在编译或 handle 无效，`OnPaint` 这一帧直接不画。

## 核心原理

### 关键对象与线程归属

| 对象 | 线程 | 生命周期 | 与本修复的关系 |
|---|---|---|---|
| `UMaterialInterface` | GameThread | UObject GC | 保存材质时触发属性变更广播；失去强引用可能被 GC |
| `UMaterial` / `UMaterialInstance` | GameThread | UObject GC | `IsCompiling()` 表示着色器仍在编译；MI 通过 `Parent` 形成链 |
| `FMaterial` / `FMaterialRenderProxy` | RenderThread | 由 `UMaterial` 控制 | 编辑/保存时销毁重建，proxy 是 vtable 崩溃点 |
| `FSlateBrush` | GameThread 持有，RT 引用 ResourceObject | 控件 `MakeShared` | `ResourceObject` 不是 UPROPERTY，不会被 GC 标记为强引用 |
| `FSlateResourceHandle` | GameThread 创建，RT 使用 | `GetRenderingResource()` 得到 | 携带 RT 端 proxy 引用快照，材质重编后失效 |
| `SSimpleMeshWidget` | GameThread（Slate） | `TSharedPtr` | 持有 `Materials` / `MaterialBrushes` / `MaterialHandles` |
| `USimpleMeshWidget` | GameThread（UMG） | UObject GC | 以 UPROPERTY 强引用材质，并负责编辑期监听 |
| `FCoreUObjectDelegates` | GameThread | 引擎全局静态 | 任意 UObject 属性编辑前后广播 |
| `FlushRenderingCommands()` | GameThread 调用 | 引擎提供 | 阻塞主线程，等 RT 执行完队列命令 |

两个容易忽略的事实：`FSlateBrush::ResourceObject` 不在外层 UObject 的 UPROPERTY 引用图里，旧材质可能在 brush 仍持有指针时被 GC；`FSlateResourceHandle` 是 RT 解析结果的快照，材质重编后不再对应有效 proxy。

### 材质保存时引擎做了什么

```text
[材质编辑器保存]
    ↓ GameThread
UMaterial::PostEditChangeProperty()
    ├── 广播 OnPreObjectPropertyChanged        ← 钩子 A
    ├── 触发 ShaderMap 重编（IsCompiling() = true）
    ├── ENQUEUE_RENDER_COMMAND：销毁旧 FMaterial / FMaterialRenderProxy
    │       ↓ RenderThread 异步
    │   delete OldRenderProxy;   ← 此时 vtable = 0
    │   create NewRenderProxy;
    └── 广播 OnObjectPropertyChanged            ← 钩子 B
```

与此同时，UMG 编辑器的另一个 Tick 中 `SSimpleMeshWidget::OnPaint` 仍在执行，它把一个 batch 排进 RT 队列，命令内容是“用这个 `FMaterialRenderProxy*` 画 N 个三角形”。两条命令在 RT 队列里交错，如果绘制命令排在销毁命令之后，就会拿到已 `delete` 的指针。

### 崩溃时序

```mermaid
sequenceDiagram
    participant GT as GameThread
    participant RT as RenderThread
    GT->>RT: ENQUEUE 销毁旧 FMaterialRenderProxy
    Note over GT: 同一时期 SSimpleMeshWidget.OnPaint
    GT->>RT: ENQUEUE Draw，携带旧 proxy 指针
    RT->>RT: delete 旧 proxy
    RT->>RT: 执行 Draw
    Note over RT: UpdateUniformExpressionCacheIfNeeded 中 vtable 为 0x0，崩溃
```

### 修复策略

```mermaid
flowchart TD
    A[材质 PreEdit 广播] --> B{命中本控件的材质}
    B -- 否 --> Z[忽略]
    B -- 是 --> C[FlushRenderingCommands<br/>等旧 batch 执行完]
    C --> D[InvalidateMaterialHandles<br/>清空 brush 与 handle]
    D --> E[引擎销毁旧 proxy / 创建新 proxy]
    E --> F[材质 PostEdit 广播]
    F --> G[再次 Flush + Invalidate]
    G --> H[下一帧 OnPaint 重建 handle]
    H --> I{IsCompiling 或 handle 无效}
    I -- 是 --> J[跳过本帧]
    I -- 否 --> K[安全绘制]
```

## 用法：修复实现

### 1. Slate 层暴露失效接口

`SSimpleMeshWidget` 不是 UObject，不能自己监听属性变更，因此由上层 `USimpleMeshWidget` 监听并主动调用它。头文件声明 `void InvalidateMaterialHandles();`，实现为：

```cpp
void SSimpleMeshWidget::InvalidateMaterialHandles()
{
    MaterialBrushes.Reset();
    MaterialHandles.Reset();
    bMaterialHandlesDirty = true;
}
```

### 2. SetMaterials 替换材质时立即清缓存

```cpp
void SSimpleMeshWidget::SetMaterials(const TArray<UMaterialInterface*>& InMats)
{
    Materials.Reset();
    for (UMaterialInterface* M : InMats) Materials.Emplace(M);  // 弱引用，允许 GC

    // ResourceObject 不在 UPROPERTY 引用图里，旧材质可能被 GC，
    // 必须立刻丢掉旧 brush / handle，不能只清 handle。
    MaterialBrushes.Reset();
    MaterialHandles.Reset();
    bMaterialHandlesDirty = true;
}
```

### 3. RebuildMaterialHandles 做空材质防护

```cpp
void SSimpleMeshWidget::RebuildMaterialHandles() const
{
    MaterialBrushes.Reset();
    MaterialHandles.Reset();

    UMaterialInterface* Fallback = nullptr;
    for (const TWeakObjectPtr<UMaterialInterface>& MW : Materials)
    {
        UMaterialInterface* Mat = MW.Get();
        if (!SimpleMeshUtils::ValidateUIMaterial(Mat)) Mat = Fallback;

        TSharedPtr<FSlateBrush> Brush = MakeShared<FSlateBrush>();
        Brush->DrawAs = ESlateBrushDrawType::Image;
        Brush->ImageSize = FVector2D(64.0, 64.0);

        FSlateResourceHandle Handle;
        if (Mat)
        {
            Brush->SetResourceObject(Mat);
            // 仅在确实有 ResourceObject 时取句柄，
            // 否则渲染端可能解析 None，部分版本会 ensure 或崩溃。
            Handle = Brush->GetRenderingResource();
        }
        MaterialBrushes.Add(Brush);
        MaterialHandles.Add(Handle);   // 允许 invalid，下游检查 IsValid()
    }
    bMaterialHandlesDirty = false;
}
```

### 4. OnPaint 兜底跳帧

```cpp
if (bMaterialHandlesDirty) RebuildMaterialHandles();
if (MaterialHandles.Num() == 0) return LayerId;

#if WITH_EDITOR
// 材质正在编译时 RenderProxy 处于半构造状态，跳过本帧
for (const TWeakObjectPtr<UMaterialInterface>& MW : Materials)
{
    UMaterialInterface* M = MW.Get();
    if (!M) continue;
    if (UMaterial* Base = M->GetMaterial())
        if (Base->IsCompiling()) return LayerId;
}
#endif

// 任一 handle 无效（None 材质 / 非 UI 域材质）也跳过
for (const FSlateResourceHandle& H : MaterialHandles)
    if (!H.IsValid()) return LayerId;
```

跳帧是编辑器期兜底，不是常规渲染路径；`IsCompiling()` 检查放在 `WITH_EDITOR` 中，运行时不承担查询成本。

### 5. 构造订阅，BeginDestroy 反订阅

```cpp
USimpleMeshWidget::USimpleMeshWidget(const FObjectInitializer& OI)
    : Super(OI)
{
#if WITH_EDITOR
    // CDO / Archetype 不参与实际渲染，不订阅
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

`BeginDestroy` 是 GC 标记完毕、对象即将释放前的钩子。取消订阅必须放在这里；放到更晚阶段，对象可能在半死状态仍被广播回调。

### 6. 命中判断沿 Parent 链向上

```cpp
bool USimpleMeshWidget::DoesObjectAffectOurMaterials(UObject* Obj) const
{
    if (!Obj) return false;

    for (const TObjectPtr<UMaterialInterface>& M : Materials)
    {
        UMaterialInterface* Used = M.Get();
        if (!Used) continue;
        if (Used == Obj) return true;                 // 直接命中
        if (Used->GetMaterial() == Obj) return true;  // 命中底层 UMaterial

        UMaterialInterface* P = Used;
        int32 Guard = 0;
        while (UMaterialInstance* MI = Cast<UMaterialInstance>(P))
        {
            if (++Guard > 16) break;   // 防御性上限，避免环
            P = MI->Parent;
            if (!P) break;
            if (P == Obj) return true;
        }
    }
    return false;
}
```

挂在 Widget 上的常常是 `MaterialInstance`，而材质编辑器里保存的往往是父 `UMaterial`，甚至父 MI 的父 MI。只比较指针会漏掉父级牵连。

### 7. PreEdit / PostEdit 回调

```cpp
void USimpleMeshWidget::OnAnyObjectPreChange(UObject* Obj, const FEditPropertyChain&)
{
    if (!DoesObjectAffectOurMaterials(Obj)) return;

    // 等 RT 把已经在路上的 draw 命令跑完
    FlushRenderingCommands();
    if (MyMeshWidget.IsValid()) MyMeshWidget->InvalidateMaterialHandles();
}

void USimpleMeshWidget::OnAnyObjectPostChange(UObject* Obj, FPropertyChangedEvent&)
{
    if (!DoesObjectAffectOurMaterials(Obj)) return;

    // 等新的 FMaterial / proxy 在 RT 上完成初始化
    FlushRenderingCommands();
    if (MyMeshWidget.IsValid()) MyMeshWidget->InvalidateMaterialHandles();
}
```

PreEdit 的 Flush 保证旧 proxy 不再被任何 batch 引用；PostEdit 的 Flush 保证新 proxy 已就绪，再让下一帧重建 handle。两次都只在命中本控件材质时执行。

### 8. 编辑器 PreviewWorld 保护

```cpp
void USimpleMeshWidget::EnsureInternalSkComp()
{
    if (InternalSkComp) return;
    UWorld* World = GetWorld();
    if (!World) return;

#if WITH_EDITOR
    // PreviewWorld 没有合适的 Actor Owner，RefreshBoneTransforms 易踩异常路径。
    // 编辑器 Skeletal 模式回退 RefPose，PIE / 运行时再启用蒙皮。
    if (!World->IsGameWorld()) return;
#endif
    InternalSkComp = NewObject<USkeletalMeshComponent>(this, NAME_None, RF_Transient);
    // ... 设置参数 ...
    InternalSkComp->RegisterComponentWithWorld(World);
}
```

## 关键 API 速查

| API | 作用 | 使用时机 |
|---|---|---|
| `FlushRenderingCommands()` | 阻塞当前线程，等 RT 执行完队列命令 | 销毁或替换 RT 仍在使用的资源前 |
| `ENQUEUE_RENDER_COMMAND(...)` | 把 lambda 排队到 RT 执行 | 引擎内部与底层渲染代码 |
| `FCoreUObjectDelegates::OnPreObjectPropertyChanged` | 任意 UObject 属性即将被编辑，值仍是旧的 | 失效旧句柄前 |
| `FCoreUObjectDelegates::OnObjectPropertyChanged` | 任意 UObject 属性已编辑完，值是新的 | 新 proxy 就绪后 |
| `UMaterialInterface::GetMaterial()` | 沿 MI Parent 链走到底层 `UMaterial` | 命中判断 |
| `UMaterial::IsCompiling()` | 着色器编译未完成时为 true | OnPaint 跳帧 |
| `FSlateBrush::SetResourceObject()` | 让 brush 指向材质或纹理 | 重建句柄 |
| `FSlateBrush::GetRenderingResource()` | 获取 RT 端解析后的句柄 | ResourceObject 非空时 |
| `FSlateResourceHandle::IsValid()` | 检查句柄是否解析成功 | OnPaint 跳帧 |

全局广播会对所有 UObject 的属性编辑触发回调，命中过滤 `DoesObjectAffectOurMaterials` 是必需项，否则性能会被拖垮。CDO 是引擎为每个 UClass 创建的模板对象，不参与游戏运行，构造中必须用 `HasAnyFlags(RF_ClassDefaultObject | RF_ArchetypeObject)` 排除。

## 踩坑与排查

| 现象 | 根因 | 处理 |
|---|---|---|
| 编辑材质时偶发崩溃，栈指向 `FMaterialRenderProxy` | 旧 proxy 被销毁后仍被绘制命令引用 | PreEdit/PostEdit 调 `FlushRenderingCommands()` 并失效 handle |
| 属性编辑卡顿 | 全局广播未做命中过滤 | 先执行 `DoesObjectAffectOurMaterials` |
| 编辑器启动或预览时崩溃 | CDO / Archetype 也订阅了委托 | 构造中用 `RF_ClassDefaultObject | RF_ArchetypeObject` 排除 |
| 控件销毁后仍收到回调 | 未在 `BeginDestroy` 反订阅 | Remove 并 Reset 委托句柄 |
| 材质被 GC 后 brush 悬挂 | `ResourceObject` 不是 UPROPERTY | 材质数组用弱引用；`SetMaterials` 立即清 brush/handle |
| `GetRenderingResource()` 触发 ensure | ResourceObject 为空仍取句柄 | 仅在 `Mat` 非空时调用 |
| 改完材质后一帧闪烁或消失 | handle 重建期间被跳过 | 预期行为，下一帧恢复 |
| 保存父材质时未命中 | 只比较了 MI 指针 | 沿 `Parent` 链向上，带深度上限 |
| 编辑器里骨骼模型只显示 RefPose | PreviewWorld 未注册内部 SK Comp | 在 PIE / 运行时验证蒙皮 |
| Flush 后仍崩溃 | 只清 handle 没清 brush，或只处理 PreEdit | 前后两次都失效，brush 与 handle 一起清 |
| 运行时也跳帧 | `IsCompiling` 检查未加编辑器条件 | 用 `WITH_EDITOR` 包裹 |

## 检查清单

移植到其它“Slate 直接持有 `UMaterialInterface*` 并自行组帧绘制”的控件时逐项核对：

- [ ] 持有材质使用 `TWeakObjectPtr<UMaterialInterface>`。
- [ ] `FSlateBrush` 仅在 `ResourceObject` 非空时调用 `GetRenderingResource()`。
- [ ] `SetMaterials` 替换数组后立即 `Reset()` brush 与 handle 数组。
- [ ] Slate 控件暴露 `InvalidateMaterialHandles()` 给上层 UObject。
- [ ] 上层监听 `OnPreObjectPropertyChanged` 与 `OnObjectPropertyChanged`。
- [ ] 构造时排除 CDO / Archetype。
- [ ] 命中判断沿 `UMaterialInstance::Parent` 链向上，并有深度保护。
- [ ] 命中后先 `FlushRenderingCommands()`，再 `InvalidateMaterialHandles()`。
- [ ] `BeginDestroy` 中反订阅并 Reset 委托句柄。
- [ ] `OnPaint` 加入 `IsCompiling()` 与 `Handle.IsValid()` 兜底跳帧。
- [ ] 编辑器 PreviewWorld 下不注册内部骨骼组件。
- [ ] `FlushRenderingCommands()` 只在命中本控件材质时执行。

## 相关章节

- [Slate 与 UMG 框架总览](../03-UMG与Slate基础/01-Slate与UMG框架总览.md)
- [Widget 生命周期与切场景管理](../03-UMG与Slate基础/02-Widget生命周期与切场景管理.md)
- [4.4 SimpleMeshWidget 架构与 RenderOpacity](04-SimpleMeshWidget架构与RenderOpacity.md)
- [4.3 富文本 RichTextBlock](03-富文本RichTextBlock.md)

## 来源

- `Projs/GoldenCity/doc/UI_UMG/SimpleMeshWidget材质编辑期崩溃修复详解.md`
  - 一至二：崩溃场景、关键对象/线程、材质保存流程与崩溃时序
  - 三：修复思路（Flush、Invalidate、跳帧）
  - 四：关键代码段（失效接口、SetMaterials、Rebuild、OnPaint、订阅/反订阅、Parent 链、PreEdit/PostEdit、PreviewWorld）
  - 五至七：API 速查、整体时序、移植检查清单

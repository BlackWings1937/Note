好问题，这正好是把"UE GC 到底认什么引用"讲透的点。核心原因一句话：**`mgr:LoadAsset()` 在 C++ 里最终把这个资源指针存进了带 `UPROPERTY` 声明的字段里，UE 的 GC 只认这种"声明过的引用"**。下面把代码链路和原理拆开讲。

## 1. `LoadAsset` 在 C++ 里实际做了什么

先看数据结构（`GDCGlobalAssetManager.h`）。持有资源的载体是 `FGDCGlobalLoadedAssetInfo`，里面的 `AssetObject` 是**带 `UPROPERTY` 的裸指针**：

```14:30:f:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Source\GoldenCity\Asset\GDCGlobalAssetManager.h
/** 已加载资源的信息（全局版） */
USTRUCT(BlueprintType)
struct GOLDENCITY_API FGDCGlobalLoadedAssetInfo
{
	GENERATED_BODY()

	/** 资源路径 */
	UPROPERTY(BlueprintReadOnly)
	FSoftObjectPath AssetPath;

	/** 已加载的资源对象（UPROPERTY 持有引用，防止 GC 回收） */
	UPROPERTY(BlueprintReadOnly)
	UObject* AssetObject = nullptr;

	/** 引用计数 */
	UPROPERTY(BlueprintReadOnly)
	int32 ReferenceCount = 0;
};
```

而这个结构体数组又存在管理器的 `UPROPERTY TMap` 成员里：

```120:123:f:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Source\GoldenCity\Asset\GDCGlobalAssetManager.h
	/** 已加载资源映射表（UPROPERTY 保证 GC 追踪） */
	UPROPERTY()
	TMap<FString, FGDCGlobalLoadedAssetInfo> LoadedAssetMap;
```

再看 `LoadAsset` 的实现，注意数据是怎么流进去的（`GDCGlobalAssetManager.cpp`）：

```44:64:f:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Source\GoldenCity\Asset\GDCGlobalAssetManager.cpp
	UObject* LoadedObject = nullptr;
	if (Handle.IsValid())
	{
		LoadedObject = Handle->GetLoadedAsset();
	}

	if (!IsValid(LoadedObject))
	{
		UE_LOG(LogGDCGlobalAsset, Warning, TEXT("同步加载资源失败: %s"), *AssetPath);
		return nullptr;
	}

	// 记录到管理器
	FGDCGlobalLoadedAssetInfo AssetInfo;
	AssetInfo.AssetPath = SoftPath;
	AssetInfo.AssetObject = LoadedObject;
	AssetInfo.ReferenceCount = 1;
	LoadedAssetMap.Emplace(AssetPath, AssetInfo);

	return LoadedObject;
```

所以 `mgr:LoadAsset(classPath)` 完成后，那个 UClass 对象在内存里的持有关系是：

```
LoadedObject (UClass*)
    └─ 被赋给 AssetInfo.AssetObject        ← UPROPERTY(BlueprintReadOnly) UObject*
    └─ AssetInfo 被 Emplace 进 LoadedAssetMap ← UPROPERTY() TMap<...>
    └─ LoadedAssetMap 是 UGDCGlobalAssetManager 的成员
    └─ UGDCGlobalAssetManager 是 GameInstanceSubsystem（引擎保证它跟随 GameInstance 存活）
```

## 2. 为什么"带 UPROPERTY"就等于"强持有"？

这是 UE GC 机制的关键，分两层：

### 第一层：GC 靠反射发现引用，裸指针对它不可见

UE 的 GC 是 mark-sweep：从根集合出发，**只能顺着"反射系统认识的引用"遍历**。一个普通 C++ 字段：

```cpp
UObject* AssetObject = nullptr;   // 没写 UPROPERTY
```

对 GC 来说等于不存在——它不知道这个对象被谁指着，标记阶段会把它当"不可达"直接回收。等下次代码再访问 `LoadedAssetMap`，就是访问一个已经被回收的悬垂指针（典型的 "UPROPERTY-less reference" bug，必崩/必错）。

而写成：

```cpp
UPROPERTY(BlueprintReadOnly)
UObject* AssetObject = nullptr;
```

UnrealHeaderTool（UHT）会在编译期给它生成反射元数据，GC 的引用扫描（`ReachabilityAnalysis`）走到这个字段时，会把指向的对象标记为 **reachable**。这就是"强引用"的含义：**对象因为被一个可达对象通过 UPROPERTY 引用着，而不会被回收**。

### 第二层：容器套结构体时，两层 UPROPERTY 缺一不可

`LoadedAssetMap` 是 `TMap<FString, FGDCGlobalLoadedAssetInfo>`，值是一个 USTRUCT，再往里才有 `UObject*`。这种情况下要两层都声明：

- **外层容器** `TMap` 必须 `UPROPERTY()`，GC 才知道要去遍历这个容器的元素（UE5 对 `UPROPERTY` 容器会生成专门的遍历逻辑）；
- **内层结构体成员** `AssetObject` 必须是 `UPROPERTY`，GC 遍历到每个 `FGDCGlobalLoadedAssetInfo` 元素时，才知道里面有 `UObject*` 要跟着走。

如果只标外层不标内层，或者结构体成员用裸 `UObject*`，引用照样丢。`FGDCGlobalLoadedAssetInfo` 三个字段全标了 UPROPERTY，就是为让这套嵌套容器能被完整追踪。

## 3. 完整可达链（一张图）

```mermaid
graph TD
    G["GC 根集合<br/>(引擎持有的 GameInstance 等)"] --> S["UGDCGlobalAssetManager<br/>(GameInstanceSubsystem)"]
    S -->|"UPROPERTY() TMap"| M["LoadedAssetMap<br/>TMap&lt;FString, FGDCGlobalLoadedAssetInfo&gt;"]
    M -->|"遍历容器元素"| I["AssetInfo.AssetObject<br/>UPROPERTY UObject*"]
    I -->|"强引用"| C["WBP_PickupGhost_C<br/>(UClass)"]
    C --> P["Package<br/>(LoadClass 额外 Load 的那份)"]
```

GC 每轮从根出发顺着这条链走，只要 `UGDCGlobalAssetManager` 活着（引擎保证它随 GameInstance 存活），这个 UClass 就永远是 reachable，永不被回收——**这就是"进入 `mgr:LoadAsset` 就是 UPROPERTY 强持有"的原因**。

## 4. 顺带澄清两个容易混淆的点

**`FStreamableHandle` 和 `UPROPERTY` 的分工。** `RequestSyncLoad` 返回的 `FStreamableHandle` 在加载期间也持有强引用，但它到点就释放了。`LoadAsset` 里真正让资源"永久续命"的是后面那句 `AssetInfo.AssetObject = LoadedObject`——把手里的 `UObject*` 交给了 UPROPERTY 字段。所以 handle 负责"加载期"，UPROPERTY 负责"持有期"。

**`UPROPERTY` vs `AddToRoot`。** 两者都能保命，语义不同：

| 方式 | 存活条件 | 特点 |
|---|---|---|
| `AddToRoot()` | 无条件存活，直到 `RemoveFromRoot` | 适合零散的个别对象，但得手动管理增删，对象死了引用还挂着就是泄漏 |
| `UPROPERTY` 引用 | 只要持有者（及持有者的持有者…）可达就存活 | 自动跟随生命周期，持有者死了引用自动断，适合管理器批量持有海量资源 |

`UGDCGlobalAssetManager` 选择 UPROPERTY TMap 而不是给每个资源 `AddToRoot`，正是因为要管理的是"一批可能很多"的资源——用容器 + 反射引用，生命周期随管理器走，干净且不会漏。

一句话总结：`mgr:LoadAsset(classPath)` 之所以是"UPROPERTY 强持有"，是因为它把加载到的对象塞进了 `AssetInfo.AssetObject`（`UPROPERTY UObject*`）→ `LoadedAssetMap`（`UPROPERTY TMap`）这条 GC 可见的引用链，从此该对象对 UE GC 而言"有人管着"，不会被回收。
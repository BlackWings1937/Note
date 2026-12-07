# 1.1 UObject、UClass与CDO

> 本节从 UE 的对象模型出发，厘清 UObject、UClass 与 CDO 三者的职责边界，并说明 UI 蓝图中“类、默认模板、运行实例”的转换过程。

## 背景

在 UE 里，“加载一个蓝图”“创建一个控件”“拿到默认值”经常被混为一谈，但它们操作的是三个不同层级的对象：

- **UObject**：运行时对象的基类，承载反射、序列化、垃圾回收、网络复制和编辑器集成能力。
- **UClass**：描述“这是什么类型”的类对象，本身也是 UObject。
- **CDO（Class Default Object）**：每个 UClass 持有的唯一默认实例，保存该类属性的默认值。

在 Lua/UnLua 侧，`UClass.Load(path)` 返回的是类对象，而不是控件实例；在 C++ 侧，`CreateWidget`、`NewObject` 才会依据类对象和 CDO 创建可操作的实例。把三者混淆，最直接的后果就是“对类调用实例方法”或“以为改了默认值就能影响已有实例”。

## 核心原理

### UObject：带反射信息的对象

UObject 不是普通的 C++ 类。只要一个类带有 `UCLASS()` 宏并继承 UObject，UnrealHeaderTool（UHT）就会在编译期为它生成反射代码：

```cpp
UCLASS()
class GOLDENCITY_API UMyWidget : public UUserWidget
{
    GENERATED_BODY()

public:
    UPROPERTY(BlueprintReadOnly)
    int32 Score = 0;

    UFUNCTION(BlueprintCallable)
    void AddScore(int32 Delta);
};
```

这些宏带来的能力包括：

- `UPROPERTY` 字段进入反射系统，可被编辑器展示、序列化、网络复制，也被 GC 扫描；
- `UFUNCTION` 进入反射系统，可被蓝图调用或绑定为委托；
- 类信息、父类链、对象标记、Outer 关系等由 UHT 生成的代码登记到 UClass；
- 对象的生命周期由 UE 的 GC 管理，而不是由 `new/delete` 管理。

因此，UObject 对象除了 C++ 数据之外，还携带一份“引擎看得懂”的元数据。UClass 和 CDO 都是建立在这套元数据之上的概念。

### UClass：类型描述对象

`UClass` 本身继承自 `UObject`，它的实例代表一个“类型”。UClass 中保存：

- 该类的 `UPROPERTY` 列表及其偏移、类型、标记；
- 该类的 `UFUNCTION` 列表及函数指针；
- 父类链和类标记（是否 Actor、是否可 Tick、是否蓝图生成类等）；
- 该类的 CDO 指针；
- 蓝图的生成类信息。UI 蓝图对应的生成类通常是 `UWidgetBlueprintGeneratedClass`。

一个常见的误解是“蓝图资源就是一个类”。更准确地说，蓝图资源经过编译后会生成一个类，运行时通过 `UClass` 引用它。UnLua 官方 API 对 `LoadClass` 的说明也是如此：

```lua
-- 加载的是 UClass，不是 CDO，也不是控件实例
local GhostBPClass = UClass.Load(GHOST_BP_PATH)
```

官方示例：

```lua
local Widget = UWidgetBlueprintLibrary.Create(
    self,
    UClass.Load("/Game/Core/UI/UMG_Main")
)
```

这里的返回值是类对象。类对象可以用于创建实例，但不能直接当作实例使用。

### CDO：默认模板实例

每个 UClass 在类注册阶段都会创建一个默认实例，即 CDO。它由该类的构造函数生成，之后作为“模板”保存默认值。获取方式：

```cpp
UObject* CDO = MyClass->GetDefaultObject();
```

CDO 的关键特征：

- `CDO->HasAnyFlags(RF_ClassDefaultObject)` 返回 `true`；
- `CDO->IsTemplate()` 返回 `true`；
- 每个 UClass 只有一个 CDO；
- `NewObject`、`CreateWidget` 创建实例时，以 CDO 为模板复制默认属性；
- CDO 不是游戏世界中的真实对象，没有经过 `BeginPlay`、`Init` 等实例初始化流程，不应执行游戏逻辑。

对于普通数据类，CDO 里主要保存标量、结构体、对象引用等默认值。对于 **UI 蓝图**，CDO 还保存了编辑器中设计的控件树：

- 在 UMG 编辑器里拖出的 Canvas、Button、Image、Text；
- 这些控件的默认文本、颜色、尺寸、锚点、绑定；
- 控件之间的层级关系。

这些内容以 `WidgetTree` 和 Instanced 子对象的形式挂在 CDO 上，而不是直接挂在 UClass 的元数据里。运行时创建控件实例时，引擎以 CDO 为模板复制出一套独立的控件树，所以每个实例都可以单独修改，不会互相影响。

### 三者的关系

```mermaid
flowchart TD
    U["UObject<br/>反射对象基类"] --> C["UClass<br/>类型描述"]
    C -->|"GetDefaultObject()"| D["CDO<br/>默认模板实例"]
    C -->|"类元数据"| M["UPROPERTY / UFUNCTION<br/>父类链 / 类标记"]
    D -->|"NewObject / CreateWidget<br/>复制默认值"| I["运行实例"]
    D -->|"UI 蓝图"| W["WidgetTree<br/>与 Instanced 子对象"]
    I -->|"拥有独立的"| W2["WidgetTree 副本"]
```

一句话概括：

- UClass 是“模具”；
- CDO 是“模具里已经浇好的一份标准件”；
- `NewObject` / `CreateWidget` 得到的是“照着标准件复制出来的新产品”。

### 从类到实例的创建路径

C++ 中常见的两种创建方式：

```cpp
// 通用 UObject 创建
UObject* Obj = NewObject<UMyObject>(Outer, MyClass);

// UI 控件创建
UUserWidget* Widget = CreateWidget<UUserWidget>(WorldContext, WidgetClass);
```

Lua/UnLua 中对应：

```lua
local GhostBPClass = UClass.Load(GHOST_BP_PATH)
local GhostWidget = UWidgetBlueprintLibrary.Create(self, GhostBPClass)
-- 或者：local GhostWidget = NewObject(GhostBPClass, self)

GhostWidget:AddToViewport()
```

关键顺序是：**先有 UClass，再创建实例，最后才操作实例**。

## 用法与实现

### 在 C++ 中读取 CDO

项目编辑器模块中有现成示例：

```cpp
UObject* CDO = Blueprint->GeneratedClass->GetDefaultObject();
if (CDO)
{
    // 读取或检查默认值
}
```

`GeneratedClass` 是蓝图编译后生成的 UClass，`GetDefaultObject()` 返回它的 CDO。对 UI 蓝图而言，CDO 上的 `WidgetTree` 可以用于读取设计期控件结构。

### 在 Lua 中加载类并创建控件

```lua
-- 1. 加载 UClass
local GhostBPClass = UClass.Load(GHOST_BP_PATH)  -- 返回 UClass，不是 CDO

-- 2. 创建实例（二选一）
local GhostWidget = UWidgetBlueprintLibrary.Create(self, GhostBPClass)
-- 或
local GhostWidget = NewObject(GhostBPClass, self)

-- 3. 这时才能操作实例
GhostWidget:AddToViewport()
```

### 默认值、实例值与编辑器设计数据

- 修改 UClass 的 CDO 默认值，只影响之后创建的实例，不会追溯修改已经存在的实例；
- 修改某个实例的属性，只影响该实例；
- UMG 编辑器里的控件树属于 CDO，运行时要通过实例的 `WidgetTree` 遍历，而不是从 UClass 上直接取；
- 如果想读取某个控件的设计期默认值，可以从 CDO 的控件树读取；如果想知道运行时实际值，必须读实例。

### CDO 与构造函数的副作用

CDO 是通过执行类构造函数创建的。这意味着构造函数里的任何副作用都会在 CDO 上执行一次。普通数据初始化通常没有影响，但如果构造函数中执行了“向全局系统注册自己”“启动 Tick”“访问 World”等操作，就会在 CDO 阶段提前发生。GameInstance 继承 `FTickableGameObject` 导致的崩溃就是典型案例，详见 [1.3 GameInstance与Tick机制](03-GameInstance与Tick机制.md)。

## 踩坑排查

### 坑一：把 UClass 当实例用

```lua
local Class = UClass.Load(GHOST_BP_PATH)
Class:AddToViewport()  -- 错误：Class 不是控件实例
```

`UClass.Load` 返回类对象，没有控件树，也没有实例状态。调用实例方法会报错或静默失败。正确做法是先 `CreateWidget` / `NewObject`。

### 坑二：以为 `UClass.Load` 返回 CDO

`UClass.Load` 返回的是类，CDO 是类内部的默认实例。二者都可以通过类对象找到，但语义不同：

- 判断类型、创建实例：使用 UClass；
- 读取默认值、查看设计期控件树：使用 CDO；
- 修改界面、调用实例方法：使用实例。

### 坑三：在 Lua 中直接读 UClass 上的控件

控件树保存在 CDO 上，而不是 UClass 的普通属性里。Lua 侧如果确实需要读取默认控件，应通过实例的 `WidgetTree` 遍历。源文档对“Lua 中直接读取 CDO 控件树”的可行性未给出完整示例，相关 API 需要以实际反射结果为准。

### 坑四：在构造函数里做运行期逻辑

CDO 会执行构造函数，但它没有 World、没有经过 `Init` / `BeginPlay`。构造函数中访问 World、创建 Actor、注册 Tick、启动定时器，都可能在 CDO 阶段触发异常。构造函数只应做不依赖运行环境的初始化。

### 坑五：认为修改 CDO 会刷新已有实例

CDO 只在创建实例时提供默认值。已经创建的实例已经复制了自己的属性，修改 CDO 不会同步到它们。需要批量刷新时，应显式遍历实例并重新赋值。

## 检查清单

- [ ] 能区分 UObject、UClass、CDO、运行实例四者的职责。
- [ ] 加载蓝图后，确认拿到的是 UClass，而不是实例或 CDO。
- [ ] 创建控件时，先创建实例，再调用 `AddToViewport` 等实例方法。
- [ ] 需要读取设计期控件树时，知道数据在 CDO 上，运行时应遍历实例的 `WidgetTree`。
- [ ] 不在构造函数中执行依赖 World 或运行环境的逻辑。
- [ ] 修改默认值时，确认目标是 CDO 还是某个具体实例。
- [ ] 对 UI 蓝图，知道控件树会随 CDO 复制到每个实例，实例之间互不影响。

## 相关章节

- [1.2 垃圾回收与对象持有](02-垃圾回收与对象持有.md)：UClass、CDO 和实例如何被 GC 追踪。
- [1.3 GameInstance与Tick机制](03-GameInstance与Tick机制.md)：CDO 构造副作用导致的 Tick 崩溃。
- [Widget 生命周期与切场景管理](../03-UMG与Slate基础/02-Widget生命周期与切场景管理.md)：控件实例从创建到销毁的完整生命周期。

## 来源

- `Assets/UEUI蓝图资源加载卸载管理/UClass和CDO关系.md`：直接结论、UClass 与 CDO 的关系、UI 蓝图中的控件树、UnLua 实际用法、常见坑。
- `Core/GameInstance_FTickableGameObject_CDO陷阱与FTSTicker修复指南.md`：CDO 的创建时机、`RF_ClassDefaultObject` 与 `IsTemplate` 标记、CDO 为何不能执行游戏逻辑。

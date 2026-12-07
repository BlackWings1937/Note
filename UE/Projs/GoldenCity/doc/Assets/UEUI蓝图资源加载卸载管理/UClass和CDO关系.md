项目源码里没搜到 `GHOST_BP_PATH`（应该在你 Lua 侧的脚本里，不在这个 C++ 工作区），不过这个问题本身是 UnLua / UE 的对象模型概念题。我先查一下 UnLua 的官方 API 描述，确保说法准确。
查到了 UnLua 官方文档，结合 UE 对象模型给你梳理清楚。

## 直接结论

`UClass.Load(GHOST_BP_PATH)` 加载的是 **UClass 对象（类对象）**，不是 CDO。

UnLua 官方 `API.md` 明确写着：

> `LoadClass` 加载一个 `UClass`，相当于：`UClass.Load("/Game/Core/Blueprints/AICharacter.AICharacter_C")`

所以它等价于全局函数 `LoadClass(...)`，返回值就是这个蓝图对应的**类**本身（UI 蓝图就是 `UWidgetBlueprintGeneratedClass`），而不是该类的默认实例 CDO。

## UClass 与 CDO 的关系

这是 UE 对象模型的基础概念：

- **UClass**：描述"类型"。它本身也是 `UObject`（`UClass : UObject`），保存类的元信息：UPROPERTY 列表、UFUNCTION 列表、父类链等。相当于"类本体"。
- **CDO（Class Default Object）**：每个 UClass 内部持有一个唯一的默认实例，作为"模板"，保存该类所有属性的**默认值**。`Class->GetDefaultObject()` 取到的就是它。它由类构造函数生成，之后不再改动。

一句话概括关系：

```
UClass（类型描述） ──持有──▶ CDO（默认模板实例） ──复制默认值──▶ 运行时 NewObject 出来的实例
```

打个比方：UClass 是"模具"，CDO 是"模具里已经浇好的一份标准件"，你每次 `NewObject`/`CreateWidget` 得到的都是"照着标准件复制出来的新产品"。

## UI 蓝图里这个关系尤其重要

对一个 UserWidget 蓝图：

1. **UClass** 描述这个控件类型：有哪些属性（变量）、事件、00000000000000000000000005数。
2. **CDO 里存着你 UMG 编辑器里设计的"控件树"**。你在编辑器里拖出来的 Canvas、Button、Image 以及它们的默认文本/颜色/尺寸、绑定，全部作为 CDO 的**嵌套子对象（WidgetTree + Instanced subobject）**保存。这是 UI 蓝图和普通蓝图最大的区别——**编辑器里的可视内容不是存在 UClass 上，而是存在 CDO 上**。
3. 运行时调用 `CreateWidget` / `NewObject(Class)` 创建实例时，引擎复制 CDO 的 WidgetTree，生成一套独立的新控件树——所以每个实例都是独立可操作的。

这也是为什么你**不能把 `UClass.Load` 出来的对象直接 AddToViewport**——它只是类，没有实例、没有 WidgetTree，需要先创建实例。

## UnLua 里的实际用法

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

官方示例也是这个套路：

```lua
local Widget = UWidgetBlueprintLibrary.Create(self, UClass.Load("/Game/Core/UI/UMG_Main"))
```

## 常见坑

- **把 UClass 当实例用**：调用实例方法（如 `AddToViewport`、改属性）会报错或静默失败，因为 `UClass.Load` 返回的是类对象，不是控件实例。
- **想在 Lua 里读 CDO 默认值**：一般不需要。若要拿 CDO，可尝试 `GhostBPClass:GetDefaultObject()`（UnLua 通过反射暴露，但 `API.md` 未单独列出，建议在 Lua 里 `print` 确认该方法是否存在）；你项目的 C++ 侧就有现成参考：

```135:136:GoldenCityEditor/GoldenCityEditorModule.cpp
UObject* CDO = Blueprint->GeneratedClass->GetDefaultObject();
if (CDO)
```

- **GUI 设计内容从哪读**：如果 Lua 想读取某个控件树里的默认控件，需要通过实例的 `WidgetTree` 遍历，而不是从 UClass 上直接拿。

简单总结：`UClass.Load` 拿的是"类"，控件树在"CDO"上，你要操作的是"实例"，三者别混。
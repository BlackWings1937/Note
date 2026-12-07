# Godot C# NativeAOT 导出后脚本无法实例化（native_name 为空）填坑笔记

> 适用于 GodotApp（C# / Godot 4.7，裁剪版自定义引擎）项目。
> 记录一次为「缩小导出包 dll 目录体积」而引入 NativeAOT 后，release 包启动即卡死的完整排查与修复过程。
> 关键词：`NativeAOT`、`Trimming`、`native_name == StringName()`、`instance_create`、`System.Text.Json 源生成`。

---

## 零、问题现象（TL;DR）

为了缩小导出包体积，在 `GoldenCity.csproj` 里加了 `<PublishAot>true</PublishAot>`。dll 目录体积确实大幅下降，但**导出的 release 包一运行就卡死**，日志里出现两条一模一样的错误：

```text
WARNING: Falling back to dummy PhysicsServer3D; 3D physics functionality will be disabled.
   at: initialize_physics (main\main.cpp:371)
ERROR: Condition "native_name == StringName()" is true. Returning: nullptr
   at: CSharpScript::instance_create (modules\mono\csharp_script.cpp:2465)
ERROR: Condition "native_name == StringName()" is true. Returning: nullptr
   at: CSharpScript::instance_create (modules\mono\csharp_script.cpp:2465)
```

**一句话根因**：NativeAOT 强制开启 trimming（裁剪），把游戏程序集里「只被反射用到」的脚本类型元数据裁掉了。Godot 运行时靠反射为每个脚本类建立「C# 类 → 原生基类名（`native_name`，如 `Node2D`）」的映射，元数据被裁后映射建不起来，`native_name` 为空，`instance_create` 返回 `nullptr`，所有挂脚本的节点全部实例化失败 → 卡死。

**一句话修复**：在 `.csproj` 里用 `TrimmerRootAssembly` 把 `GodotSharp` 和游戏程序集 `GoldenCity` 标记为 trimming 的「根」，禁止裁剪。

> 附注：日志第一条 `dummy PhysicsServer3D` 是自定义裁剪引擎去掉了 3D 物理引擎（Jolt）导致的**独立**警告，与本问题无关，可忽略。

---

## 一、背景知识

理解这个坑，需要先厘清四个概念：JIT/AOT、Trimming、反射、以及 Godot 的 C# 脚本注册机制。

### 1.1 JIT 与 NativeAOT

| | 传统 .NET（JIT） | NativeAOT |
|:--|:--|:--|
| 编译时机 | 运行时把 IL 即时编译成机器码 | **编译期**直接产出原生机器码 |
| 运行依赖 | 需要完整 CoreCLR 运行时（一堆 dll） | 单个原生库，**不带运行时 dll** |
| 动态代码 | 支持（可运行时 emit IL） | **不支持**（没有 JIT） |
| 反射 | 完整支持 | **受限**（依赖被保留的元数据） |
| 包体积 | 大（整个运行时） | 小（这正是我们引入它的动机） |

我们引入 AOT 的**唯一目的是缩体积**——去掉整个 CoreCLR 运行时那一大堆 dll。代价是失去 JIT 和完整反射能力。

### 1.2 Trimming（裁剪）是 AOT 的「捆绑项」

NativeAOT 必然伴随 **trimming**：链接器（ILC）做静态可达性分析，从入口出发，把「静态代码里没有被引用到」的类型和成员统统删掉，以此压缩体积。

问题在于：**trimming 只认「静态引用」**。如果某个类型**只**通过反射（运行时用字符串/类型名动态查找）被使用，静态分析看不到这条引用链，就会误判它「没用」而删掉。这正是本次 bug 的核心机制。

### 1.3 Godot 如何注册 C# 脚本类型

Godot 的 C# 集成里有一个 `ScriptManagerBridge`。当引擎加载一个挂了 C# 脚本的节点时，它需要知道这个 C# 类「继承自哪个 Godot 原生类」（如 `Node2D`、`Control`），这个原生基类名在引擎侧叫 `native_name`。

这套「C# 脚本类 → `native_name`」的映射，是靠**反射扫描游戏程序集**建立的。也就是说：

- 脚本类的元数据必须存在于最终程序集里；
- 运行时反射能读到它、能拿到它的基类信息。

一旦这两点被破坏，`native_name` 就会是空的 `StringName()`。

### 1.4 本项目里「两个错误」的对应关系

主场景 `MainScene.tscn` 里正好挂了**两个** C# 脚本节点：

```text
GameRoot (Node2D)  ── GameRoot.cs
  └─ Sprite2D      ── DesktopPet.cs
```

两个脚本节点 = 日志里两条 `native_name == StringName()`。两个脚本类声明本身都完全正确（`public partial class ... : Node2D`），编译也通过——纯粹是**运行时元数据被裁**导致的失败。

---

## 二、根因分析

### 2.1 因果链

```mermaid
flowchart TD
    A["为缩体积加 &lt;PublishAot&gt;true&lt;/PublishAot&gt;"] --> B[NativeAOT 强制开启 Trimming]
    B --> C{"链接器静态可达性分析<br/>脚本类只被反射用到"}
    C -->|静态分析看不到反射引用| D["裁掉 GoldenCity 程序集里<br/>脚本类型的元数据"]
    D --> E["运行时 ScriptManagerBridge<br/>反射建不起 类→native_name 映射"]
    E --> F["native_name == StringName() 为空"]
    F --> G["CSharpScript::instance_create 返回 nullptr"]
    G --> H["MainScene 里 GameRoot / DesktopPet<br/>两个脚本节点实例化失败"]
    H --> I[游戏卡死]

    FIX["TrimmerRootAssembly<br/>root 住 GodotSharp + GoldenCity"] -.阻断.-> D
```

### 2.2 脚本实例化时序：正常 vs AOT 被裁

```mermaid
sequenceDiagram
    participant Engine as Godot 引擎(C++)
    participant Bridge as ScriptManagerBridge(C#)
    participant Meta as 程序集元数据(反射)
    participant Node as 场景节点

    Note over Engine,Node: 正常情况（编辑器 / 未裁剪）
    Engine->>Bridge: 加载 MainScene，需实例化 GameRoot 脚本
    Bridge->>Meta: 反射查询 GameRoot 的原生基类
    Meta-->>Bridge: 找到 → 基类 Node2D
    Bridge-->>Engine: 返回 native_name = "Node2D"
    Engine->>Node: instance_create 成功，脚本挂载
    Note over Node: 游戏正常运行

    Note over Engine,Node: 故障情况（NativeAOT 已裁剪）
    Engine->>Bridge: 加载 MainScene，需实例化 GameRoot 脚本
    Bridge->>Meta: 反射查询 GameRoot 的原生基类
    Meta-->>Bridge: 元数据已被 trim 删除 → 查不到
    Bridge-->>Engine: 返回 native_name = StringName() (空)
    Engine->>Engine: 断言 native_name == StringName() 命中
    Engine-->>Node: instance_create 返回 nullptr
    Note over Node: 脚本无法挂载 → 卡死
```

### 2.3 为什么「编辑器能跑、只有 release AOT 包崩」

- 编辑器 / Debug 构建**不做 trimming**，脚本类型元数据完整保留，反射能查到 → 正常；
- AOT release 包**裁掉了元数据** → 崩溃。

这个「Debug 正常、Release 崩」的现象，是 trimming 类问题的典型特征。

---

## 三、为什么 AOT 下「不能用反射」与「JSON 反射序列化会挂」

这次修复不仅仅是加一行 `TrimmerRootAssembly`。在引入 AOT 的过程中，还必须把项目里所有「依赖运行时反射/动态代码」的写法改掉，否则即使脚本能实例化，运行时也会在别处报错。原因如下。

### 3.1 AOT 在 `runtimeconfig.json` 里写死的三个开关

带 `PublishAot=true` 后，SDK 会在运行时配置里写入这些标志（本项目实测）：

```json
"configProperties": {
  "System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeSupported": false,
  "System.Text.Json.JsonSerializer.IsReflectionEnabledByDefault": false,
  "System.Linq.Expressions.CanEmitObjectArrayDelegate": false
}
```

- `IsDynamicCodeSupported = false`：没有 JIT，**禁止运行时 emit 动态代码**。
- `IsReflectionEnabledByDefault = false`（System.Text.Json）：**默认禁用反射式 JSON 序列化**。
- `CanEmitObjectArrayDelegate = false`：表达式树等动态委托能力受限。

### 3.2 为什么不能用反射

两层原因叠加：

1. **元数据被 trim 裁掉**：反射要读的类型/成员信息，静态分析认为「没用」而删了，运行时 `Assembly.GetTypes()`、`Type.GetProperty(...)` 等会拿到残缺结果或抛异常。
2. **动态代码被禁**：很多反射高级用法（`MakeGenericType`、`Activator.CreateInstance` 泛型、表达式编译）底层需要运行时生成代码，`IsDynamicCodeSupported=false` 直接堵死。

因此，**AOT 下所有「运行时动态发现类型」的写法都必须改成「编译期显式引用」**。本项目相关的两处改造：

**① 协议注册（`ProtocolRegistry.cs`）**：原先靠 `Assembly.GetTypes()` 扫描所有 Protobuf 消息类型，改为**显式列出所有生成的 `FileDescriptor`**：

```csharp
// 显式引用所有生成的 FileDescriptor，替代 Assembly.GetTypes() 反射发现，兼容 NativeAOT
FileDescriptor[] descriptors =
{
    Gc.Goldencity.Cs.GoldencityReflection.Descriptor,
    Gc.Goldencity.Cs.ScoreReflection.Descriptor,
    // ... 其余 20+ 个 cs 协议
    Common.CommonReflection.Descriptor,
    Res.ResReflection.Descriptor,
    Res.ResCReflection.Descriptor,
    Org.Xresloader.XresloaderReflection.Descriptor,
    Org.Xresloader.Pb.PbHeaderV3Reflection.Descriptor,
};
```

**② 静态配置表（`StaticConfigManager.cs`）**：同样改为显式引用 `Res` 命名空间的 `FileDescriptor`；并且用 `List<object>` 承载记录，**刻意规避 `MakeGenericType`**（AOT 不友好）：

```csharp
// 显式引用 Res 命名空间下的 FileDescriptor
RegisterFromFileDescriptor(Res.ResReflection.Descriptor);
RegisterFromFileDescriptor(Res.ResCReflection.Descriptor);

// 使用 List<object> 避免 MakeGenericType（NativeAOT 不友好）
var list = new List<object>();
```

> 值得一提：Protobuf 消息的 `Parser`/`Descriptor` 是由 protoc **编译期源生成**的静态属性，本身就是 AOT 友好的——只要「显式引用到」它们，trimming 就不会裁，运行时也无需反射发现。

### 3.3 为什么 JSON 反射序列化会挂、必须改源生成

`System.Text.Json` 的默认用法（`JsonSerializer.Serialize(obj)` / `Deserialize<T>(json)`）是**运行时反射**读取类型的属性来做序列化。AOT 下 `IsReflectionEnabledByDefault=false` + 元数据被裁，这条路直接断了，运行时会抛 `NotSupportedException` 或拿到空对象。

正确做法是用 **`System.Text.Json` 源生成器（Source Generator）**：在编译期为指定类型预生成序列化代码，完全不走反射。本项目新增了 `AppJsonContext.cs`：

```csharp
using System.Text.Json;
using System.Text.Json.Serialization;

/// JSON 源生成上下文：为 NativeAOT 编译预生成序列化代码，避免运行时反射
[JsonSourceGenerationOptions(
    PropertyNameCaseInsensitive = true,
    ReadCommentHandling = JsonCommentHandling.Skip,
    AllowTrailingCommas = true)]
[JsonSerializable(typeof(AppConfig))]
[JsonSerializable(typeof(DebugLoginPrefs))]
internal partial class AppJsonContext : JsonSerializerContext
{
}
```

使用时把 `AppJsonContext.Default` 传给序列化器，走的就是编译期生成的代码，而非反射：

```csharp
// 反序列化
var cfg = JsonSerializer.Deserialize(json, AppJsonContext.Default.AppConfig);
// 序列化
string json = JsonSerializer.Serialize(cfg, AppJsonContext.Default.AppConfig);
```

> 每新增一个需要 JSON 序列化的类型，都要在 `AppJsonContext` 上补一行 `[JsonSerializable(typeof(XXX))]`，否则该类型在 AOT 包里依然会走反射失败。

---

## 四、修复方案

### 4.1 核心修复：`TrimmerRootAssembly`

在 `GoldenCity.csproj` 里，把 Godot 绑定程序集和游戏程序集标记为 trimming 的「根」，禁止裁剪：

```xml
<Project Sdk="Godot.NET.Sdk/4.7.0">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <TargetFramework Condition=" '$(GodotTargetPlatform)' == 'android' ">net9.0</TargetFramework>
    <EnableDynamicLoading>true</EnableDynamicLoading>
    <AllowUnsafeBlocks>true</AllowUnsafeBlocks>
    <PublishAot>true</PublishAot>
  </PropertyGroup>

  <!-- NativeAOT 必需：把 Godot 绑定与游戏程序集标记为 trimming 根，防止裁剪。 -->
  <ItemGroup>
    <TrimmerRootAssembly Include="GodotSharp" />
    <TrimmerRootAssembly Include="$(TargetName)" />
  </ItemGroup>

  <ItemGroup>
    <PackageReference Include="Facepunch.Steamworks" Version="2.3.3" />
    <PackageReference Include="Fleck" Version="1.2.0" />
    <PackageReference Include="Google.Protobuf" Version="3.25.3" />
  </ItemGroup>
</Project>
```

- `$(TargetName)` 会解析为程序集名 **`GoldenCity`**（`project.godot` 里 `assembly_name="GoldenCity"`），也就是所有脚本所在的程序集。
- 被标记为根后，`GodotSharp` 和 `GoldenCity` **完整保留、不再被裁**，脚本类型元数据得以留存，`native_name` 映射恢复正常。

### 4.2 配套改造（AOT 下缺一不可）

| 改造点 | 文件 | 解决的问题 |
|:--|:--|:--|
| `TrimmerRootAssembly` 根程序集 | `GoldenCity.csproj` | 脚本类型元数据被裁 → `native_name` 为空 |
| JSON 源生成上下文 | `AppJsonContext.cs`（新增） | AOT 禁用反射式 JSON 序列化 |
| 协议注册改显式引用 | `ProtocolRegistry.cs` | AOT 禁止 `Assembly.GetTypes()` 动态发现 |
| 配置表注册改显式引用 + `List<object>` | `StaticConfigManager.cs` | 同上，且规避 `MakeGenericType` |

三类改造互补，分别解决「**类型被裁**」「**反射被禁**」「**动态代码被禁**」三个层面的问题。

### 4.3 关于体积的权衡

`TrimmerRootAssembly` 会让 `GodotSharp` + `GoldenCity` 不再被裁，因此 AOT 原生库会比「脚本被误裁的残缺版」**略大一些**——但这是让游戏能跑起来的必要代价（此前的「小体积」是拿「跑不起来」换的，不算数）。

真正的体积收益仍然在：**去掉了整个 CoreCLR 运行时那一大堆 dll**。root 两个程序集相比之下影响可控。若日后要进一步压体积，可用更细粒度的 `rd.xml` / `[DynamicDependency]` 只保留必要类型，但建议先用此稳妥方案跑通，再谈精细化。

---

## 五、验证方式

1. 清一次旧的 AOT 产物，确保重新裁剪（避免用到旧缓存）：
   ```powershell
   Remove-Item -Recurse -Force "<项目>\.godot\mono\temp\bin\ExportRelease" -ErrorAction SilentlyContinue
   ```
2. Godot 编辑器 → **Project → Export → 选 release preset → Export Project**，重新打包。
3. 运行导出的 release 包，确认：
   - `native_name == StringName()` 报错**消失**；
   - 游戏不再卡死，脚本正常运行。

---

## 六、经验总结 / 检查清单

引入 NativeAOT 到 Godot C# 项目时，逐项确认：

- [ ] `.csproj` 里 `PublishAot=true`；
- [ ] `TrimmerRootAssembly` 已 root 住 `GodotSharp` 和游戏程序集 `$(TargetName)`；**（本次核心坑点）**
- [ ] 所有 `JsonSerializer` 调用都走 **源生成上下文**（`JsonSerializerContext`），新增类型记得补 `[JsonSerializable]`；
- [ ] 移除所有 `Assembly.GetTypes()` / 运行时类型扫描，改为**编译期显式引用**；
- [ ] 避免 `MakeGenericType` / `Activator.CreateInstance` 泛型等动态代码；
- [ ] Protobuf 用生成的 `FileDescriptor.Descriptor` 显式收集，别靠反射发现；
- [ ] 关注第三方库的 AOT 兼容性（本项目重点嫌疑：`Facepunch.Steamworks` 的 P/Invoke marshalling、`Google.Protobuf` 的部分反射解析），如脚本能实例化后仍崩，优先排查这里。

### 排错口诀

> **「Debug 正常、Release 崩」→ 先怀疑 trimming 裁掉了反射用到的东西。**
> **`native_name == StringName()` → 脚本程序集没被 root，加 `TrimmerRootAssembly`。**

---

## 参考

- Godot 官方文章：*Platform state in C# for Godot 4.2*（NativeAOT 实验性支持、trimming 与反射冲突、rooting assemblies）
- godot-docs issue #9239：NativeAOT 需要 trimming，与 Godot 库中部分反射 API 不兼容，需显式配置
- .NET 官方文档：*Trimming options*（`TrimmerRootAssembly`）、*System.Text.Json source generation*

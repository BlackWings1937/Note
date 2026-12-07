# UnLua 移植到其他 UE 5.8 项目

> 本文档基于本工程（PlayGround，UE 5.8.3）实际接入与验证结果整理。
> 当前 `Plugins/UnLua` 是基于官方 Tencent/UnLua `develop` 分支（commit `4a53450`，2026-04-02）打过 UE 5.8 兼容补丁的本地 fork。

---

## 一、拷贝内容

从本工程复制以下目录到目标工程的 `Plugins/` 下：

```
Plugins/UnLua/
├── UnLua.uplugin
├── Config/
├── Content/        # 插件运行时 Lua 脚本、IntelliSense 模板
├── Resources/
└── Source/         # 含 UnLuaDefaultParamCollectorUbtPlugin 和 ThirdParty/Lua
```

**不要拷贝：**

- `Plugins/UnLua/Binaries/`
- `Plugins/UnLua/Intermediate/`
- 任意 `*.pdb`

这些是引擎版本/机器相关的编译产物，目标工程首次编译会自动重新生成。

建议打包时排除以上目录（源码约 45MB，主要是 Lua 源码）。

---

## 二、目标工程前置条件

1. 工程必须是 **C++ 工程**（存在 `Source/` 与 `*.Target.cs`）。
   - 纯蓝图工程：先在编辑器中新建任意空 C++ 类，生成 `Source/` 和解决方案。
2. 引擎版本建议为 **UE 5.8**（本套补丁在该版本下验证）。
   - 5.5–5.7：补丁均带版本宏保护，理论上可用，但需重新编译确认。
   - ≤5.4：不涉及 5.8 的 API 变更，补丁会自动走旧路径。

---

## 三、启用插件

1. 将 `UnLua` 放到 `<新工程>/Plugins/UnLua`。
2. 编辑 `<新工程>/<Project>.uproject`，在 `Plugins` 数组中添加：

```json
{
    "Name": "UnLua",
    "Enabled": true
}
```

---

## 四、项目侧配置

### 1. 启动脚本配置

新建 `Config/DefaultUnLuaSettings.ini`：

```ini
[/Script/UnLua.UnLuaSettings]
StartupModuleName=Main
DeadLoopCheck=0
DanglingCheck=False
bPrintLuaStackOnSystemError=True
```

`StartupModuleName` 留空则不自动执行入口脚本，但仍会创建 Lua 虚拟机。

### 2. 入口脚本

新建 `Content/Script/Main.lua`：

```lua
print("[UnLua] Main.lua loaded.")
print("[UnLua] Script root: " .. UE.UUnLuaFunctionLibrary.GetScriptRootPath())
print("[UnLua] UE.UGameplayStatics = " .. tostring(UE.UGameplayStatics))
```

### 3. C++ 依赖（可选）

只有 C++ 类需要继承 `IUnLuaInterface` 时才需要，在 `<Project>.Build.cs` 的 `PrivateDependencyModuleNames` 中加入：

```csharp
PrivateDependencyModuleNames.AddRange(new string[] { "UnLua" });
```

纯蓝图绑定不需要修改 Build.cs。

---

## 五、首次编译

1. **关闭编辑器**（避免 DLL 被占用，也避免 Live Coding 破坏已放置 Actor）。
2. 右键 `.uproject` → Generate Visual Studio project files。
3. 命令行编译：

```bat
"C:\Program Files\Epic Games\UE_5.8\Engine\Build\BatchFiles\Build.bat" ^
  <Project>Editor Win64 Development -Project="<绝对路径>\<Project>.uproject" -WaitMutex
```

首次会编译：

- `UnrealEditor-UnLua.dll`
- `UnrealEditor-UnLuaEditor.dll`
- UBT 插件 `UnLuaDefaultParamCollectorUbtPlugin`（.NET，用于 C# UHT 导出默认参数）

`Lua.dll` 会由 UBT 的 `RuntimeDependencies` 自动拷贝到 `<Project>/Binaries/Win64/`，无需手动处理。

---

## 六、验证

启动编辑器（PIE）或 standalone 游戏，Output Log 中应出现：

```
LogModuleManager: InternalLoadLibrary: 'UnLua' (.../Plugins/UnLua/Binaries/Win64/UnrealEditor-UnLua.dll)
LogUnLua: [UnLua] Main.lua loaded.
LogUnLua: [UnLua] Script root: .../Content/Script/
```

如果出现 `LogUnLua: [UnLua] UE.UGameplayStatics = ...`，说明反射绑定正常。

---

## 七、业务侧绑定方式

### 蓝图类

1. Class Settings → Interfaces → 添加 `UnLuaInterface`。
2. `Get Module Name` 返回相对于 `Content/Script` 的模块名，例如 `BP_SnakePawn`。
3. 对应脚本：`Content/Script/BP_SnakePawn.lua`。

### C++ 类

```cpp
#include "UnLuaInterface.h"

UCLASS()
class AMyActor : public AActor, public IUnLuaInterface
{
    GENERATED_BODY()

    virtual FString GetModuleName_Implementation() const override
    {
        return TEXT("MyActor");
    }
};
```

并在 `Build.cs` 中加入 `UnLua` 依赖。

### Lua 覆写规则

模块表里的函数名与 `UFunction` 同名即可覆写，包括：

- `BlueprintImplementableEvent`
- `BlueprintNativeEvent`（本 fork 已修复 UE 5.5+ 的 C++ 直呼绕过问题）
- 蓝图类中定义的所有 Event / Function

---

## 八、本 fork 包含的 UE 5.8 兼容补丁

移植时请**保留**以下修改，不要用官方源码整目录覆盖。

| 文件 | 修改内容 | 原因 |
| --- | --- | --- |
| `Source/UnLuaDefaultParamCollectorUbtPlugin/UnLuaDefaultParamCollectorUbtPlugin.ubtplugin.csproj` | 移除写死的 `TargetFramework`（继承 `UnrealEngine.csproj.props`）；移除 `Microsoft.CSharp` 包引用 | UE 5.8 使用 .NET 10，UBT 会跳过 net8.0 项目并因找不到 DLL 崩溃；net10 下该包引用触发 NU1510 错误 |
| `Source/UnLua/Private/Registries/PropertyRegistry.cpp` | 按 5.8 新布局重写 `UECodeGen_Private::F*PropertyParams` 初始化（移除 `ObjectFlags`，新增 `SetterFunc/GetterFunc`）；替换已弃用的 `FTextProperty` / `FByteProperty` 构造函数 | UE 5.8 反射属性参数结构体发生变更 |
| `Source/UnLua/Private/LuaOverridesClass.cpp` | `UField::Next` 改为 `TObjectPtr` 后，直接遍历 `TObjectPtr` 链 | UE 5.8 `Next` 类型变更 |
| `Source/UnLua/Private/ReflectionUtils/FunctionDesc.cpp` | `ProcessMulticastDelegate` → `ProcessDelegate` | UE 5.8 重命名 |
| `Source/UnLua/Private/BaseLib/LuaLib_Object.cpp` | `LoadSynchronous` 改为包装函数绑定 | 消除 C4191 函数指针转换警告 |
| `Source/UnLuaEditor/Private/UnLuaEditorModule.cpp` | `FCoreDelegates::OnPostEngineInit` → `GetOnPostEngineInit()`；`ForEachObjectWithPackage` 改用 `EGetObjectsFlags` | UE 5.8 弃用 API |
| `Source/UnLua/Private/LuaFunction.cpp`、`Source/UnLua/Public/LuaFunction.h` | 新增 `NeedsFunctionMapReplacement` / `bReplaced`：对原生类上的非网络 `BlueprintNativeEvent`，激活覆写时把 `FuncMap` 条目替换为 `ULuaFunction`，停用时还原 | UE 5.5+ UHT 为 BNE 生成 `CLASS_Native` 快速路径，C++ 直呼会绕过 `ProcessEvent` 直接调 `_Implementation`，导致 Lua 覆写失效（官方 issue #751 仍未修） |
| `Source/UnLuaEditor/Private/UnLuaIntelliSense.cpp` | 用户自定义枚举使用 `GetDisplayNameTextByIndex`；用户自定义结构体字段使用 `GetAuthoredNameForField` | 避免 IntelliSense 导出 `NewEnumeratorN` / GUID 后缀，与运行时实际访问名保持一致 |

> 说明：以上补丁均使用 `UE_VERSION_*` 宏保护，理论上不影响低版本引擎编译；实际以目标引擎编译结果为准。

---

## 九、打包注意事项

1. 打包前确认 Project Settings → Packaging 中包含：
   - `Content/Script`
   - `../Plugins/UnLua/Content/Script`
   
   UnLua 的编辑器模块会在编辑器启动时自动写入这些脚本目录，但不同引擎小版本建议人工确认一次。

2. 仅 `Win64` 平台经过验证。Android / iOS / Mac / Linux 需要对应平台工具链重新编译 `ThirdParty/Lua`。

3. 服务端/DS：如只需逻辑脚本，确保 `Content/Script` 随包发布。

---

## 十、升级维护建议

1. 把这份打过补丁的 UnLua 放在**独立仓库**中统一维护，各项目通过拷贝、submodule 或 junction 引入。
2. 升级 UnLua 时，逐项对照第八节的补丁表合入，不要整目录覆盖。
3. 修改插件 C++ 后必须关闭编辑器，使用完整 `Build.bat` 编译，不要使用 Live Coding。
4. UE 5.8.3 下的验证结果：编辑器 Target 与 Game Target 均 0 error / 0 warning；Lua 虚拟机启动、脚本加载、`BlueprintNativeEvent` 覆写均已实测通过。

---

## 附：相关命令速查

```bat
:: 编译编辑器
"C:\Program Files\Epic Games\UE_5.8\Engine\Build\BatchFiles\Build.bat" ^
  <Project>Editor Win64 Development -Project="<Path>\<Project>.uproject" -WaitMutex

:: 编译独立游戏
"C:\Program Files\Epic Games\UE_5.8\Engine\Build\BatchFiles\Build.bat" ^
  <Project> Win64 Development -Project="<Path>\<Project>.uproject" -WaitMutex

:: 生成 IntelliSense（可选）
"C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe" ^
  "<Path>\<Project>.uproject" -run=UnLuaIntelliSense -unattended -NullRHI
```

---

## 相关文档

- [编译问题排查笔记](编译问题排查笔记.md)：UE 5.8 + UnLua 首次编译失败（CMake 4 兼容性、`TString` 冲突、系统 Path 引号）的完整排查命令、日志出处与修复方案。

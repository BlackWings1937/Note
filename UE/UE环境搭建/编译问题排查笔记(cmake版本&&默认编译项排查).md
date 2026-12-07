# 编译失败排查笔记（UE 5.8 + UnLua + CMake 4.2.3）

> 记录时间：2026-10-21
> 工程：`D:\UEProj\PlayGround\play-ground`（PlayGround，UE 5.8.3）
> 环境：Windows 11、CMake 4.2.3、Visual Studio 18 Insiders（MSVC 14.52）、.NET 10（UE 自带）
> 结论：三层问题叠加 —— CMake 4 不兼容旧声明、Lua 源码的 UE 5.8 兼容补丁无法按 C 编译、系统 Path 中暗藏引号导致 `cmake` 无法被 cmd 解析。

---

## 一、现象

1. 双击 `.uproject` 启动编辑器时，模块加载失败：

   ```
   LogInit: Warning: Incompatible or missing module: PlayGround
   LogInit: Warning: Incompatible or missing module: UnLua
   LogInit: Warning: Incompatible or missing module: UnLuaEditor
   ```

2. UnrealBuildTool 最终报：

   ```
   Result: Failed (RulesError)
   ```

---

## 二、日志位置与文件名

| 日志 | 路径 | 说明 |
| --- | --- | --- |
| 项目编辑器日志 | `<Project>/Saved/Logs/PlayGround.log` | 编辑器启动、模块加载、编译触发都在这里；会被下一次启动轮换为 `.backup` |
| UBT 日志 | `C:\Users\<用户名>\AppData\Local\UnrealBuildTool\Log.txt` | UnrealBuildTool 每次运行的完整输出 |
| UBA Trace | `C:\Users\<用户名>\AppData\Local\UnrealBuildTool\Trace.uba` | Unreal Build Accelerator 的执行轨迹，排查编译动作问题用 |
| CMake 构建目录 | `Plugins/UnLua/Source/ThirdParty/Lua/lua-5.4.3/build/` | UBT 调用 CMake 的临时目录；配置成功才会有 `Release/` |
| 编译产物 | `<Project>/Binaries/Win64/`、`<Project>/Plugins/UnLua/Binaries/Win64/` | 模块 DLL 与 `Lua.dll` |

> `Saved/`、`Binaries/`、`Intermediate/` 都被 `.gitignore` 忽略，日志不会进版本库。

---

## 三、定位过程（命令 + 含义 + 关键日志）

### 3.1 先找到错误日志

```bash
# 列出工程根目录和编译输出目录
ls -la /d/UEProj/PlayGround/play-ground
ls -d /d/UEProj/PlayGround/play-ground/{Saved,Intermediate,Binaries}

# 在编辑器日志里按关键字过滤错误行（-n 显示行号，-E 扩展正则）
grep -nE "error|Error|ERROR|LogCompile|Compil|fail|Fail" \
  Saved/Logs/PlayGround.log

# 打印关键区间的上下文
sed -n '380,470p' Saved/Logs/PlayGround.log
```

日志中的第一现场：

```text
Running ... Engine/Build/BatchFiles/Build.bat Development Win64 -Project=... -TargetType=Editor ...
Log file: C:\Users\77485\AppData\Local\UnrealBuildTool\Log.txt
Creating makefile for PlayGroundEditor (no existing makefile)
generating lua-5.4.3 library with cmake...
-- Building for: Visual Studio 18 2026
-- Configuring incomplete, errors occurred!
...
Unable to instantiate module 'Lua': System.Reflection.TargetInvocationException
 ---> System.IO.DirectoryNotFoundException:
      ...\Plugins\UnLua\Source\ThirdParty\Lua\lua-5.4.3\build\Release
   at Lua.CopyDirectory(String srcDir, String dstDir) in ...\Lua.Build.cs:line 364
   at Lua.BuildForWin64() in ...\Lua.Build.cs:line 81
(referenced via PlayGroundEditor -> PlayGround.Build.cs -> UnLua.Build.cs)
Result: Failed (RulesError)
Total execution time: 1.47 seconds
```

**解读**：`DirectoryNotFoundException` 只是表象。CMake 配置阶段已经失败（`Configuring incomplete`），所以 `build/Release` 根本没生成，[Lua.Build.cs:364](../../Plugins/UnLua/Source/ThirdParty/Lua/Lua.Build.cs#L364) 的 `CopyDirectory` 才抛异常。

UBT 实际执行的命令由 [Lua.Build.cs](../../Plugins/UnLua/Source/ThirdParty/Lua/Lua.Build.cs) 通过 `cmd.exe` 写入：

```bat
rmdir /s /q "lua-5.4.3/build" &mkdir "lua-5.4.3/build" &pushd "lua-5.4.3/build"
cmake ../..  -DLUA_VERSION="lua-5.4.3" -DLUA_COMPILE_AS_CPP="0"
popd
cmake --build lua-5.4.3/build --config Release
```

> 注意：`lib-c/Win64/Release/` 里只有 `Lua.exp`，没有 `Lua.dll` / `Lua.lib`。`.gitignore` 忽略了 `*.dll` 和 `*.lib`，所以每次全新克隆都必须现场用 CMake 生成 Lua 库。

### 3.2 复现 CMake 配置失败

```bash
# 查看 CMake 版本（本机为 4.2.3）
cmake --version

# 查看上次配置残留的缓存（能看到生成器、CMake 路径）
cat Plugins/UnLua/Source/ThirdParty/Lua/lua-5.4.3/build/CMakeCache.txt

# 用独立临时目录手动复现 UBT 的 CMake 调用
cmake -S "Plugins/UnLua/Source/ThirdParty/Lua" \
      -B "$TEMP/lua_build_verify" \
      -DLUA_VERSION="lua-5.4.3" \
      -DLUA_COMPILE_AS_CPP="0"
```

复现出的真实错误：

```text
-- Building for: Visual Studio 18 2026
CMake Error at CMakeLists.txt:15 (cmake_minimum_required):
  Compatibility with CMake < 3.5 has been removed from CMake.

  Update the VERSION argument <min> value.  Or, use the <min>...<max> syntax ...
  Or, add -DCMAKE_POLICY_VERSION_MINIMUM=3.5 to try configuring anyway.
```

**根因 1**：CMake 4.x 移除了对 `cmake_minimum_required` < 3.5 的兼容，而 UnLua 的
[CMakeLists.txt:15](../../Plugins/UnLua/Source/ThirdParty/Lua/CMakeLists.txt#L15) 写的是 `2.8`。
另一台开发机没有这个问题，是因为那台机器的 CMake 是 3.x（只会警告，不会报错）。
可在两台机器上分别执行 `cmake --version` 对比。

### 3.3 修完 CMake 后暴露的第二个错误：Lua 被按 C 编译

```bash
# 只编译 Lua 库并保留完整输出
cmake --build "$TEMP/lua_build_verify" --config Release --clean-first \
  > "$TEMP/lua_build_verify_out.txt" 2>&1

# 提取前 25 条错误
grep -nE "error|错误" "$TEMP/lua_build_verify_out.txt" | head -25
```

```text
lobject.h(370,11): error C2061: 语法错误: 标识符"lua"
lstate.h(350,18): error C2079: "GCUnion::ts"使用未定义的 struct"TString"
```

**根因 2**：本仓库的 `lua-5.4.3/src/lobject.h` 被手工加过如下补丁（上游 UnLua 没有）：

```c
namespace lua {
  typedef struct TString { ... } TString;
}
#ifndef TString
#define TString lua::TString
#endif
```

`namespace` 是 C++ 语法；而项目默认 `bLuaCompileAsCpp=false`，Lua 按 C 编译，所以语法错误。

### 3.4 为什么不能直接删掉这个补丁：UE 5.8 的 `TString` 冲突

先做了“还原成原版定义”的尝试，结果 UE 的 C++ 模块编译失败：

```bash
grep -n -B12 "lstate.h(350" "$TEMP/playground_build2.log"
```

```text
lstate.h(293,12): error C2955: "TString": 使用类模板需要模板参数列表
  TString *tmname[TM_N];
D:\Program Files\Epic Games\UE_5.8\Engine\Source\Runtime\Core\Public\Containers\ContainersFwd.h(66,1): note:
  using TString = typename UE::Core::Private::TCharTypeToStringType<CharType>::Type;
```

**根因 2（补充）**：UE 5.8 在 `ContainersFwd.h` 中新增了别名模板 `TString`，与 Lua 的
`struct TString` 同名冲突。因此这个 `namespace lua` 补丁是**有意为之**，不能删；
正确做法是让它只在 C++ 下生效。

辅助对比命令：

```bash
# 对比两个 Lua 版本的源码差异（确认 5.4.4 是原版、补丁只在 5.4.3）
diff -rq Plugins/UnLua/Source/ThirdParty/Lua/lua-5.4.3/src \
         Plugins/UnLua/Source/ThirdParty/Lua/lua-5.4.4/src

# 确认命名空间只出现在 lobject.h
grep -rn "namespace lua" Plugins/UnLua/Source/ThirdParty/Lua/lua-5.4.3/src/
```

### 3.5 第三个问题：系统 Path 中隐藏的引号导致 cmake 找不到

一开始用干净 PATH 编译能过，但用户自己的环境里失败。检查方式：

```bash
# 读注册表原始值（MSYS_NO_PATHCONV=1 防止 Git Bash 把 /v 参数改写成路径）
MSYS_NO_PATHCONV=1 reg query \
  "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path

# 用户变量
MSYS_NO_PATHCONV=1 reg query "HKCU\Environment" /v Path
```

系统 Path 原始值（节选）：

```text
...\System32\OpenSSH\;"%JAVA_HOME%\bin;%JAVA_HOME%\jre\bin";C:\MySoft\Git\Git\cmd;...
                    ^^                               ^^
```

**根因 3**：Java 安装器在系统 Path 中写入了一对包住两个分号分隔条目的引号。Windows 的
“环境变量”图形界面会把这对引号**隐藏起来**（看起来完全正常），但 `cmd.exe` 解析 PATH 时，
引号之后的条目全部失效。

复现与确认：

```bash
# 交互式 cmd + 从标准输入喂命令，等价于 UBT 的调用方式
printf '%s\r\n' 'cmake --version' 'where cmake' | cmd.exe
```

```text
D:\...>cmake --version
'cmake' 不是内部或外部命令，也不是可运行的程序或批处理文件。

D:\...>where cmake
C:\Program Files\CMake\bin\cmake.exe
```

**关键特征**：`where cmake` 能找到文件，但直接执行 `cmake` 却报“不是内部或外部命令”——
说明是 PATH 解析问题，不是 CMake 没装。

验证“去掉引号就好”：

```bash
# 在 cmd 里临时设置一个干净 PATH
printf '%s\r\n' \
  'set PATH=C:\Program Files\CMake\bin;%SystemRoot%\system32' \
  'cmake --version' | cmd.exe
# 输出：cmake version 4.2.3
```

排查期间使用的临时绕过命令（只影响当前进程，不修改系统）：

```bash
# 去掉当前 shell PATH 中的所有双引号后再调用编译脚本
export PATH="${PATH//\"/}"
"D:/Program Files/Epic Games/UE_5.8/Engine/Build/BatchFiles/Build.bat" ...
```

### 3.6 验证做法

```bash
# 1) 确认注册表里已无引号（输出 0）
MSYS_NO_PATHCONV=1 reg query \
  "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path \
  | grep -o '"' | wc -l

# 2) 用 “系统 Path + 用户 Path” 重新组装干净环境后编译（PowerShell）
powershell -NoProfile -ExecutionPolicy Bypass -File "$TEMP/build_pg.ps1"

# 3) 启动编辑器
"D:/Program Files/Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor.exe" \
  "D:/UEProj/PlayGround/play-ground/PlayGround.uproject"

# 4) 查看进程是否响应、窗口标题是否正确
powershell -NoProfile -Command \
  "Get-Process UnrealEditor | Select-Object Id,MainWindowTitle,Responding"
```

成功时的日志：

```text
LogModuleManager: InternalLoadLibrary: 'UnLua' (.../Plugins/UnLua/Binaries/Win64/UnrealEditor-UnLua.dll)
LogModuleManager: InternalLoadLibrary: 'UnLuaEditor' (.../Plugins/UnLua/Binaries/Win64/UnrealEditor-UnLuaEditor.dll)
LogModuleManager: InternalLoadLibrary: 'PlayGround' (.../Binaries/Win64/UnrealEditor-PlayGround.dll)
...
Result: Succeeded
```

启动后日志中 `Error:` / `[E]` / `Fatal` 数量为 0。

---

## 四、根因总结

| 层级 | 现象 | 根因 | 影响范围 |
| --- | --- | --- | --- |
| 1 | `DirectoryNotFoundException: ...\build\Release` | CMake 4.2.3 拒绝 `cmake_minimum_required(VERSION 2.8)` | 所有 CMake ≥ 4.0 的机器 |
| 2 | `error C2061` / `C2079`（Lua 库） | `namespace lua` 补丁在 C 编译模式下非法 | `bLuaCompileAsCpp=false`（默认） |
| 3 | `error C2955`（UE 模块） | UE 5.8 的 `TString` 别名模板与 Lua 的 `struct TString` 冲突 | 所有 UE 5.8 工程 |
| 4 | `'cmake' 不是内部或外部命令` | 系统 Path 中 Java 段的引号导致后续条目失效 | 本机；GUI 中不可见 |

---

## 五、修复方案

### 5.1 修复 CMake 最低版本

文件：[Plugins/UnLua/Source/ThirdParty/Lua/CMakeLists.txt](../../Plugins/UnLua/Source/ThirdParty/Lua/CMakeLists.txt)

```diff
-cmake_minimum_required(VERSION 2.8)
+cmake_minimum_required(VERSION 3.5)
```

选 3.5 而不是更高版本的原因：这是 CMake 4.x 允许的最低值，同时兼容所有 3.5+ 的 CMake，
两台机器无需统一版本。

如果不想改源码，也可以：

```bat
:: 方式 A：给本次配置传策略下限
cmake ../.. -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DLUA_VERSION="lua-5.4.3" -DLUA_COMPILE_AS_CPP="0"

:: 方式 B：设置环境变量（CMake 4.0+）
set CMAKE_POLICY_VERSION_MINIMUM=3.5
```

> 不推荐在机器上装旧版 CMake 并调 PATH 顺序：UBT 使用 PATH 中第一个 `cmake`，
> 容易出现“这台机器能编、那台不能编”的问题。

> `cmake_minimum_required` 为什么可以直接从 2.8 抬到 3.5、以及 CMake 的版本兼容规则，
> 详见文末「附录：为什么可以把最低版本从 2.8 改成 3.5」。

### 5.2 让 `namespace lua` 补丁同时兼容 C 与 C++

文件：[Plugins/UnLua/Source/ThirdParty/Lua/lua-5.4.3/src/lobject.h](../../Plugins/UnLua/Source/ThirdParty/Lua/lua-5.4.3/src/lobject.h)

```c
#ifdef __cplusplus
namespace lua {
#endif
  /*
  ** Header for a string value.
  */
  typedef struct TString {
    CommonHeader;
    lu_byte extra;  /* reserved words for short strings; "has hash" for longs */
    lu_byte shrlen;  /* length for short strings */
    unsigned int hash;
    union {
      size_t lnglen;  /* length for long strings */
      struct TString* hnext;  /* linked list for hash table */
    } u;
    char contents[1];
  } TString;
#ifdef __cplusplus
}  /* namespace lua */


#ifndef TString
#define TString lua::TString
#endif  /* !TString */
#endif  /* __cplusplus */
```

要点：

- C 编译（Lua 库）：走原版全局 `typedef struct TString`，合法；
- C++ 编译（UE 5.8 模块）：放进 `namespace lua`，并用 `#define TString lua::TString`
  让 Lua 自身代码里未限定的 `TString` 引用继续可用；
- 结构体布局两种模式下完全一致，C 编译出的 DLL 与 C++ 头文件 ABI 兼容（已验证链接、加载均正常）。

### 5.3 修复系统 Path（需管理员）

**图形界面**：

1. `Win + R` → `sysdm.cpl` → 高级 → 环境变量；
2. 在“系统变量”中选中 `Path` → 编辑；
3. 点右下角 **「编辑文本(T)...」**，找到：

   ```text
   ...\System32\OpenSSH\;"%JAVA_HOME%\bin;%JAVA_HOME%\jre\bin";C:\MySoft\Git\Git\cmd;...
   ```

   删掉这两个引号，变成：

   ```text
   ...\System32\OpenSSH\;%JAVA_HOME%\bin;%JAVA_HOME%\jre\bin;C:\MySoft\Git\Git\cmd;...
   ```

   > 普通列表视图会把引号隐藏成一行 `%JAVA_HOME%\bin;%JAVA_HOME%\jre\bin`，看不出问题，
   > 所以必须用“编辑文本”查看原始值。

**管理员 PowerShell**：

```powershell
$p = [Environment]::GetEnvironmentVariable('Path','Machine')
[Environment]::SetEnvironmentVariable('Path', ($p -replace '"',''), 'Machine')
```

改完后新开一个 `Win + R` → `cmd`，执行 `cmake --version` 确认。

> 不要用 `setx PATH`：Windows 10/11 的 `setx` 会把超过 1024 字符的值截断，你的 Path 很长，
> 会造成更大范围的环境损坏。

### 5.4 可选：让 Lua 按 C++ 编译

本仓库的 `namespace lua` 补丁最初就是为 C++ 模式写的。当前条件编译方案已经让 C 模式可用，
如果确实想切到 C++ 模式，新建 `Config/DefaultUnLuaEditor.ini`：

```ini
[/Script/UnLuaEditor.UnLuaEditorSettings]
bLuaCompileAsCpp=True
```

对应 [UnLuaEditorSettings.h:83](../../Plugins/UnLua/Source/UnLuaEditor/Private/UnLuaEditorSettings.h#L83)。
生效后：

- [Lua.Build.cs](../../Plugins/UnLua/Source/ThirdParty/Lua/Lua.Build.cs) 传 `LUA_COMPILE_AS_CPP=1`，产物目录变为 `lib-cpp/`；
- `UnLua` 模块拿到 `LUA_COMPILE_AS_CPP=1` 宏；
- 需要重新编译 Lua 库和 UnLua。

> 注意：`#define TString lua::TString` 会污染同一编译单元中后包含的 UE 头文件，
> C 模式已验证可用，非必要不建议切换。

---

## 六、复现与验证清单

```bash
# 环境检查
cmake --version                     # 期望 >= 3.5
reg query "HKLM\...\Environment" /v Path   # 确认无引号（Git Bash 下加 MSYS_NO_PATHCONV=1）

# 完整编译（关闭编辑器后执行）
"D:/Program Files/Epic Games/UE_5.8/Engine/Build/BatchFiles/Build.bat" \
  PlayGroundEditor Win64 Development \
  -Project="D:/UEProj/PlayGround/play-ground/PlayGround.uproject" \
  -WaitMutex
# 期望最后输出：Result: Succeeded

# 启动验证
"D:/Program Files/Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor.exe" \
  "D:/UEProj/PlayGround/play-ground/PlayGround.uproject"
# 日志中应出现三个 InternalLoadLibrary，且 Error 数为 0
```

本次验证结果：

- `Binaries/Win64/UnrealEditor-PlayGround.dll` 生成成功；
- `Plugins/UnLua/Binaries/Win64/UnrealEditor-UnLua.dll`、`UnrealEditor-UnLuaEditor.dll` 加载成功；
- 编辑器窗口标题 `PlayGround - Unreal Editor`，进程 `Responding=True`；
- Content Browser 中 `Script`、`Snake`、`NewGame` 资源正常显示。

### 日志中的无害告警（可忽略）

```text
LogWindows: Failed to load 'aqProf.dll' / 'VtuneApi.dll' / 'VtuneApi32e.dll' / 'WinPixGpuCapturer.dll' / 'Wintab32.dll'
LogTargetPlatformManager: Failed to SetupSDK for platform 'Android' / 'Linux'
LogShaderCompilers: Failed to delete old shader autogen file ...
```

这些是可选性能分析工具、未安装的平台 SDK、旧着色器缓存文件的提示，与项目本身无关。

---

## 七、经验教训

1. **表面异常不等于根因**：`DirectoryNotFoundException` 的真正原因是上游 CMake 配置失败，
   必须往日志更早的位置看。
2. **不要盲目还原插件的本地补丁**：`namespace lua` 是 UE 5.8 `TString` 冲突的修复，
   直接还原会把错误从“Lua 库编译失败”变成“UE 模块编译失败”。
3. **Windows 环境变量 GUI 会隐藏引号**：判断 PATH 是否损坏要看注册表原始值或“编辑文本”，
   不能只看列表。
4. **`where` 找得到 ≠ 能执行**：如果 `where xxx` 有输出但执行报“不是内部或外部命令”，
   优先检查 PATH 中的引号、空条目或非法字符。
5. **编译环境要跨机器对齐**：CMake 3.x 与 4.x 对旧 `cmake_minimum_required` 的处理不同；
   修复应让工程同时兼容两者，而不是依赖某台机器的工具版本。
6. **`.gitignore` 忽略了 `*.dll` / `*.lib`**：全新环境必须能现场用 CMake + VS 生成 Lua 库，
   因此 CMake、VS 工具链和 PATH 都是硬依赖。

---

## 附录：为什么可以把最低版本从 2.8 改成 3.5

> 常见疑问：UnLua 写 2.8 是不是因为它只能用 2.8 的 CMake？改成 3.5 会不会破坏兼容性？

### 1. `cmake_minimum_required` 的语义

它不是“本工程只能使用这个版本”，而是同时表达两件事：

1. **最低支持版本**：CMake 低于该版本时直接报错；
2. **Policy 行为基线**：把该版本及之前引入的所有 Policy 默认设为 NEW；
   更晚引入的 Policy 保持未设置/OLD，部分会给出警告。

也就是说，`VERSION 2.8` 是**下限和旧行为基线**，不是版本锁定。

### 2. 命令存在性 vs 行为语义

| 层面 | 是否向后兼容 | 说明 |
| --- | --- | --- |
| 命令 / 语法是否存在 | 基本单调增加 | 新版本保留旧命令，最多废弃（deprecate），例如 `target_compile_definitions` 自 2.8.11 引入后一直可用，CMake 4.x 同样支持 |
| 行为语义 | 由 Policy 控制 | 行为变更通过 `CMPxxxx` 引入，OLD/NEW 两套行为由 `cmake_minimum_required` 决定基线 |
| 兼容下限 | 定期抬升 | CMake 4.0 移除了对声明 `< 3.5` 工程的兼容，属于**故意的不兼容** |
| 生成器 / 工具链 / Find 模块 | 不保证 | 旧 VS 生成器可能被移除、默认生成器会变化、`FindBoost` 等模块行为会演进 |

结论：**“大版本一定完全兼容旧版本”不成立**。命令层面通常兼容，但行为层面需要 Policy 保护，
而兼容层本身也会被周期性移除。

### 3. Policy 如何让老工程在新 CMake 上保持旧行为

以 CMP0091（MSVC 运行库抽象，CMake 3.15 引入）为例：

- 工程声明 `cmake_minimum_required(VERSION 3.5)` 时，这条 Policy 不会自动变 NEW，
  而是保持 OLD/未设置，老工程行为不变；
- 只有把最低版本抬到 3.15 及以上，或显式 `cmake_policy(SET CMP0091 NEW)`，才会启用新行为。

这就是为什么“用新版 CMake 构建老工程”通常不会踩坑——但前提是工程声明的最低版本
仍在 CMake 支持的兼容范围内。

### 4. 本工程为什么改成 3.5 是安全的

1. **实际用到的命令下限都 ≤ 3.1**：`target_compile_definitions`（2.8.11）、
   `CMAKE_CXX_STANDARD`（3.1）、`target_include_directories`（2.8.11），3.5 全部支持；
2. **没有依赖 2.8 时代的 Policy 旧行为**：工程没有使用 `option()`、带引号的 `if()` 变量比较
   （CMP0054）等容易受抬升影响的写法；
3. **3.5 被目标版本范围完整覆盖**：CMake 3.5 ~ 3.31 接受 `VERSION 3.5`，
   CMake 4.x 只要求声明 ≥3.5，同样接受；
4. **已实测**：CMake 4.2.3 下 C 模式、C++ 模式均编译通过，DLL 加载正常。

> 注意：声明 2.8 本身其实已经与工程内容不符——`set(CMAKE_CXX_STANDARD 11)` 从 CMake 3.1
> 才生效，`target_compile_definitions` 从 2.8.11 才存在，所以真实下限本来就高于 2.8。

### 5. 如果坚持保留 2.8

在 CMake 4.x 上可以临时放宽兼容下限：

```bat
cmake ../.. -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DLUA_VERSION="lua-5.4.3" -DLUA_COMPILE_AS_CPP="0"
```

或设置环境变量 `CMAKE_POLICY_VERSION_MINIMUM=3.5`。但这只对 CMake 4 有效，属于绕过；
直接把声明改成真实下限 3.5，可在 CMake 3.x 和 4.x 上保持一致行为，更干净。

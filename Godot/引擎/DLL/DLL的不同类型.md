在深入解释 P/Invoke 依赖之前，我们需要理清它在 **C# .NET 环境** 与 **操作系统底层** 之间扮演的角色。

简单来说，**P/Invoke（Platform Invoke，平台调用）** 是一种**.NET 托管代码（Managed Code）与底层原生代码（Native/Unmanaged Code）进行跨界沟通的互操作技术**。

下面，我们将从**概念、运行机制、依赖类型对比、心智模型**四个维度，为你彻底剖析什么是 P/Invoke 依赖，以及它为什么在 NativeAOT 模式下成了“需要特殊照顾的孩子”。

---

### 一、 什么是 P/Invoke ？

在 .NET 世界中，你写的 C# 代码是**托管代码**。它们由 .NET 运行时管理，拥有自动垃圾回收（GC）、严格的内存安全和类型检查。

但是，世界上有大量优秀的库是用 **C 或 C++** 编写的原生二进制库（例如 Steam SDK、PhysX 物理引擎、FMOD 音效库、或者 Windows 系统的 `User32.dll`）。这些是**非托管代码**，它们不运行在 .NET 虚拟机里，而是直接运行在操作系统和 CPU 裸机上。

**P/Invoke (Platform Invoke)** 就是.NET 官方提供的一架“桥梁”。它允许你在 C# 中声明一个外部的原生函数，并在运行时调用它。

**C# 侧的声明示例（例如 Facepunch.Steamworks 内部）：**
```csharp
using System.Runtime.InteropServices;

public static class SteamNative
{
    // 告诉 .NET：当调用 SteamAPI_Init 时，请去加载 "steam_api64.dll" 并执行里面的同名 C 函数
    [DllImport("steam_api64", EntryPoint = "SteamAPI_Init", CallingConvention = CallingConvention.Cdecl)]
    public static extern bool SteamAPI_Init();
}
```

---

### 二、 该如何感性理解 P/Invoke ？（生动的比喻）

你可以把你的整个游戏程序想象成一个**规范经营的现代企业**。

1. **托管世界（C# / .NET）**：是**企业内部**。这里有严格的规章制度（垃圾回收 GC、类型安全、内存检查）。所有员工（C# 对象、变量）都在经理的看管下安全工作。
2. **原生非托管世界（C++ / C）**：是**外部的自由雇工市场**。这里的雇工（`steam_api64.dll` 等原生库）不受企业规章约束，他们工作极快、效率极高、能干很多脏活累活（比如直接调用显卡、访问硬件接口、或者由第三方厂商提供的高性能 SDK）。但由于没有规章，他们如果不小心指错了内存，就会导致整个公司直接破产（程序崩溃/闪退）。
3. **P/Invoke 则是“涉外办事处”或“官方翻译官”**：
   * 当企业内部需要外部雇工（比如 Steam 服务）协助时，企业派出一名专职翻译官（P/Invoke 机制）。
   * **数据封送（Marshalling）**：翻译官负责把托管世界的资料（比如 C# 的 `string`）翻译并打包成外部雇工看得懂的格式（C 语言的 `char*` 指针），传递给外部。
   * 外部雇工（`steam_api64.dll`）在外面吭哧吭哧执行完（比如向 Steam 服务器验证玩家信息），将结果（一个简单的状态码或者原生指针）交还给翻译官，翻译官再翻译回 C# 类型交还给企业经理。

---

### 三、 P/Invoke 依赖属于什么类型的依赖？

我们可以把游戏的程序集依赖，一分为二地看：

```
                    ┌────────────────────────┐
                    │       游戏程序依赖      │
                    └───────────┬────────────┘
                                │
         ┌──────────────────────┴──────────────────────┐
         ▼                                             ▼
  【托管依赖】(Managed)                          【原生 P/Invoke 依赖】(Native)
  - 格式：.NET IL 字节码 (DLL)                  - 格式：原生机器码 (.dll / .so / .dylib)
  - 编写语言：C#、F# 等                          - 编写语言：C、C++、Rust、Go 等
  - 举例：Facepunch.Steamworks.Win64.dll        - 举例：steam_api64.dll
          Google.Protobuf.dll                           openal32.dll
          Fleck.dll                                     sqlite3.dll
  - AOT 编译：全部代码被静态编译并合并          - AOT 编译：完全不参与合并，保持独立文件
```

#### 1. 为什么 AOT 无法合并原生 P/Invoke 依赖？
* **托管依赖**（如 `Facepunch.Steamworks.Win64.dll`）：它虽然名字里带 `.dll`，但它装的是 **C# 编译出来的 IL 字节码**。在 NativeAOT 编译时，.NET 编译器（ILCompiler）看得懂它，并且会把它里面的 C# 逻辑和你的游戏主程序**像揉面团一样揉在一起**，全部静态链接，编译成唯一的 `GoldenCity.dll`。这就是为什么你切 NativeAOT 后，原本 `data_` 下几百个托管 DLL 全都不见了的原因。
* **原生依赖**（如 `steam_api64.dll`）：它是由 **C/C++ 编译器直接生成的 CPU 指令机器码**，里面没有 .NET 认识的任何 IL 代码或元数据。.NET AOT 编译器**看不懂、也绝不会去尝试合并**这样一个完全独立于 .NET 生态的原生二进制文件。

因此，**原生 P/Invoke 依赖必须以“独立文件”的形式独立存在于包体中。**

---

### 四、 为什么切 NativeAOT 后，原生 DLL 必须放到 `.exe` 同级？

这是最核心的问题：**为什么 JIT 的时候它能跑，AOT 之后就不行了，必须手动摆放？**

这涉及到**操作系统的动态链接库加载机制（DLL Loader）**。

当 C# 代码通过 P/Invoke 触发 `SteamAPI_Init` 时，.NET 运行时并没有自己去写一套找 DLL 的代码，而是直接求助于**操作系统**（在 Windows 上就是调用系统的 `LoadLibrary("steam_api64")`）。

Windows 系统的动态链接库寻找路径有着极其严苛、无法更改的硬性顺序：
1. **当前运行的承载进程（`.exe`）所在的目录**（Application Directory） —— **最优先级**！
2. 系统目录（如 `C:\Windows\System32`）。
3. Windows 目录。
4. 当前工作目录（Current Working Directory，CWD）。
5. 环境变量 `PATH` 中列出的目录。

#### 1. JIT 时代的“宽容性”
在普通的 JIT 编译模式下，Godot 会带上一整个庞大的 .NET 运行时环境（也就是那 189 个 DLL 组成的 CoreCLR）。在这个环境下，由于加载了各种辅助组件，运行时的当前工作目录（CWD）、探测路径（Probing Paths）相对复杂和宽松。有时原生 DLL 即使混在一些托管 DLL 的子目录中，也会因为环境上下文被意外搜寻到。

#### 2. NativeAOT 时代的“严苛性”
当你切到 NativeAOT，所有的托管依赖、.NET 运行时全被“揉死”进了唯一的一个 `GoldenCity.dll`（并且被放在了 `data_GoldenCity_windows_x86_64` 目录下）。
* 站在 Windows 操作系统的视角看，**这个游戏的唯一主入口是根目录下的 `GoldenCity.exe`**。
* 当 `GoldenCity.dll` 触发 `DllImport("steam_api64")` 时，系统底层就会从 `GoldenCity.exe` 所在的根目录开始找 `steam_api64.dll`。
* Windows 压根不知道你有一个叫 `data_` 的文件夹，更不会主动钻进 `data_` 目录里面去帮你找 DLL。

所以，**如果原生 `steam_api64.dll` 没有被你手动放在 `GoldenCity.exe` 旁边，系统找不到它，就会直接抛出 `DllNotFoundException`（或者直接导致主程序闪退）。**

---

### 总结：你的心智模型

下次当你再遇到 `.dll` 文件时，可以用这套逻辑去快速分类：

1. **这个 dll 是 C# 写的还是 C/C++ 写的？**
   * *C# 写的（托管）*：比如 `Google.Protobuf.dll`。不用管它，在 NativeAOT 模式下它会被自动吞噬并合并。
   * *C/C++ 写的（原生）*：比如 `steam_api64.dll`。这就是 **P/Invoke 依赖**。它无法被合并，**必须像一件单独的行李一样，在发布游戏时手动拷贝并和游戏 `.exe` 贴贴（放在同级目录）。**

2. **为什么会有 `Facepunch.Steamworks.Win64.dll` 和 `steam_api64.dll` 两个名字很像的文件？**
   * `Facepunch.Steamworks.Win64.dll`：是 **托管翻译官**（C# 代码，负责提供好看、好用的 C# API，底层全是 `[DllImport]`）。
   * `steam_api64.dll`：是 **真正干活的原生雇工**（C++ 代码，真正实现 Steam 接口）。
   * 翻译官在 AOT 阶段被吞噬合并了，但原生雇工绝不能丢，必须在运行期站在 `.exe` 旁边等待召唤。
不用处理，每台 Windows 上都必然存在，**绝对不要**手动拷贝到 exe 同级目录。

## 原因

`user32.dll` 是 Windows 操作系统的**核心系统组件**，属于 Win32 API 的三大基础 DLL 之一：

| DLL | 作用 | 位置 |
|-----|------|------|
| `user32.dll` | 窗口、消息、菜单等 UI 相关 API | `C:\Windows\System32\` |
| `kernel32.dll` | 进程、内存、文件等内核 API | `C:\Windows\System32\` |
| `gdi32.dll` | 图形绘制 API | `C:\Windows\System32\` |

它从 Windows 95 时代就一直存在，是系统启动和图形界面运行的必备文件。任何一台能跑图形界面的 Windows（XP / 7 / 10 / 11 全部覆盖）都一定有它，且版本由系统自身维护。

## 关于 `[DllImport("user32.dll")]` 的加载机制

代码里的 P/Invoke 声明：

```csharp
[DllImport("user32.dll", SetLastError = true)]
private static extern int GetWindowLong(IntPtr hWnd, int nIndex);
```

运行时 CLR 会通过 Windows 的 DLL 搜索顺序去加载。对于 `user32.dll` 这类**已知系统 DLL（Known DLLs）**，Windows 有专门优化：直接从 `System32` 加载，**不会**去 exe 同级目录找，也不受当前工作目录影响。所以：

- ✅ **不需要**手动放 DLL
- ✅ **不需要**在 `export_presets.cfg` 或打包配置里包含它
- ✅ 玩家机器上开箱即用，不会出现"缺少 user32.dll"的报错

## 需要提醒的两个真实风险点（与 DLL 无关）

你这套代码真正的可移植性风险不在 `user32.dll` 本身，而在于：

1. **平台判断**：代码里已经用 `OS.GetName() != "Windows"` 做了退化分支，非 Windows 平台不会触发 P/Invoke，✅ 这点做对了。P/Invoke 声明即使在其他平台存在也不会报错，只要不实际调用就不会去找 `user32.dll`。

2. **NativeAOT 导出**：项目里有 `doc/Godot_C#_NativeAOT导出脚本实例化失败填坑笔记.md`，如果最终走 NativeAOT 发布，`DllImport` 的 P/Invoke 是**编译期静态绑定**的（AOT 对 P/Invoke 支持良好），比反射更安全，通常不会有问题。但仍建议在 AOT 导出包上实测一次显隐功能，确认 `DisplayServer.WindowGetNativeHandle` 在 AOT 下句柄返回正常。

**结论**：`user32.dll` 完全不用管，系统自带。真正要在真机验证的是"隐藏/恢复窗口和任务栏卡位"的实际效果，以及（若用）AOT 包下的窗口句柄获取。


这段代码是 Win32 窗口样式操作的经典组合。我分几个层次把背景知识讲透。

## 一、总体背景：Windows 窗口的"样式"体系

每个 Windows 窗口在系统内部都有一组属性，其中控制外观和行为的核心是两套样式位：

| 样式类别 | 名称 | 常量前缀 | 存放位置索引 |
|---------|------|---------|------------|
| 基本样式 | Window Style | `WS_` | `GWL_STYLE (-16)` |
| 扩展样式 | Extended Window Style | `WS_EX_` | `GWL_EXSTYLE (-20)` |

- **基本样式**（`WS_`）：控制窗口有没有标题栏、边框、最大化按钮、是否可见等最常见外观。
- **扩展样式**（`WS_EX_`）：控制更"高级"的行为，比如是否置顶、是否透明、是否在任务栏显示、是否接受拖放等。

你这段代码操作的是**扩展样式**（`GWL_EXSTYLE`），因为"是否在任务栏出现卡位"正是扩展样式管辖的范畴。

## 二、常量逐个拆解

### 1. `GWL_EXSTYLE = -20`

这是 `GetWindowLong` / `SetWindowLong` 的 `nIndex` 参数。这两个 API 是**通用的窗口数据读写函数**，通过一个整数索引来决定"读/写窗口的哪块数据"：

| 索引常量 | 值 | 含义 |
|---------|----|----|
| `GWL_WNDPROC` | -4 | 窗口过程函数指针（子类化用） |
| `GWL_HINSTANCE` | -6 | 实例句柄 |
| `GWL_STYLE` | -16 | 基本样式 |
| `GWL_EXSTYLE` | -20 | **扩展样式**（本代码用的） |
| `GWL_USERDATA` | -21 | 用户自定义数据 |

负数是设计约定：负索引表示"窗口的标准系统字段"，非负索引表示"窗口类分配的额外字节"。所以 `-20` 就是"我要读写这个窗口的扩展样式字段"。

### 2. `WS_EX_TOOLWINDOW = 0x00000080`

**工具窗口**扩展样式。它的核心效果：

- **不在任务栏显示按钮**（不占任务栏卡位）
- **不出现在 Alt+Tab 切换列表**里
- 标题栏会变短（如果有的话）

设计初衷是给"浮动工具面板"（如 PS 的工具箱）用的——这类窗口是主窗口的附属，不该在任务栏各占一个位置。你的伴生程序"隐藏时不占任务栏"正是借用了这个特性。

### 3. `WS_EX_APPWINDOW = 0x00040000`

**应用窗口**扩展样式，作用与上面相反：**强制在任务栏显示按钮**，即使某些情况下系统本不打算显示。

在你的代码里成对使用：
- 隐藏时：`加上 TOOLWINDOW` + `去掉 APPWINDOW` → 从任务栏消失
- 显示时：`去掉 TOOLWINDOW` + `加上 APPWINDOW` → 强制回到任务栏

两者一起改是为了**状态干净**，避免只改一个导致某些边界情况下任务栏卡位刷不出来。

### 4. 为什么值是 `0x00000080` 这种十六进制？——位标志（Bitflags）

扩展样式是一个 32 位整数，**每一位（bit）代表一个开关**。这些常量是"只点亮某一位"的掩码：

```
WS_EX_TOOLWINDOW = 0x00000080 = 二进制 ...0000 1000 0000  (第 7 位)
WS_EX_APPWINDOW  = 0x00040000 = 二进制 0100 0000 ...0000  (第 18 位)
```

所以代码里用的是**位运算**来增删某个开关，而不是直接赋值：

```csharp
exStyle |=  WS_EX_TOOLWINDOW;   // 打开第7位（置1）：加上工具窗口标志
exStyle &= ~WS_EX_TOOLWINDOW;   // 关闭第7位（清0）：去掉工具窗口标志
```

- `|=` 或运算：把某一位强制设为 1（加标志）
- `&= ~` 与"取反"：把某一位强制设为 0（去标志），且**不影响其它位**

这就是为什么必须先 `GetWindowLong` 把当前完整样式读出来，改动目标位后再 `SetWindowLong` 写回去——不能凭空写一个值，否则会把其它样式位全部冲掉。这是位标志操作的黄金法则：**读 → 改位 → 写回**。

### 5. `SW_HIDE = 0` / `SW_SHOW = 5`

这是 `ShowWindow` 的 `nCmdShow` 参数，控制窗口的显示状态。常见取值：

| 常量 | 值 | 含义 |
|------|----|----|
| `SW_HIDE` | 0 | 隐藏窗口 |
| `SW_SHOWNORMAL` | 1 | 正常显示（还原） |
| `SW_SHOWMINIMIZED` | 2 | 最小化显示 |
| `SW_SHOWMAXIMIZED` | 3 | 最大化显示 |
| `SW_SHOW` | 5 | 以当前尺寸/位置显示并激活 |
| `SW_MINIMIZE` | 6 | 最小化 |
| `SW_RESTORE` | 9 | 还原（从最小/最大恢复） |

代码里 `SW_HIDE → 改样式 → SW_SHOW` 的顺序是**关键技巧**：修改 `WS_EX_TOOLWINDOW` 后，任务栏按钮不会自动刷新，必须让窗口经历一次"隐藏再显示"，强制 Windows 的 Shell（explorer.exe）重建任务栏按钮，扩展样式的变化才会真正体现到任务栏上。

## 三、P/Invoke 声明逐行解析

P/Invoke（Platform Invoke）是 .NET 调用非托管 C 函数（这里是系统 DLL 里的 Win32 API）的机制。

### `GetWindowLong` / `SetWindowLong`

```csharp
[DllImport("user32.dll", SetLastError = true)]
private static extern int GetWindowLong(IntPtr hWnd, int nIndex);
```

逐部分解释：

- **`[DllImport("user32.dll")]`**：告诉 CLR "这个方法的实现不在 C# 里，而在 `user32.dll` 中，请去那里找同名导出函数"。
- **`SetLastError = true`**：Win32 API 失败时会通过 `SetLastError` 设置一个线程级错误码。加上这个后，CLR 会在调用返回后**立即保存**该错误码，你就能用 `Marshal.GetLastWin32Error()` 拿到真实失败原因。不加的话，托管运行时的其它操作可能覆盖掉这个错误码，导致拿到的是错的。
- **`static extern`**：`extern` 表示"方法体在外部（本地代码）"，所以没有 `{ }` 函数体；`static` 是 P/Invoke 的固定要求。
- **`IntPtr hWnd`**：窗口句柄。句柄在本质上是一个指针大小的整数，用 `IntPtr` 保证 32/64 位下宽度自动匹配（32位=4字节，64位=8字节）。
- **`int nIndex`**：就是前面说的 `GWL_EXSTYLE` 等索引。
- **返回 `int`**：读回/写前的样式值。

### 参数与返回值的"封送"（Marshaling）

P/Invoke 会自动把 C# 类型转换成 C 类型（叫封送 marshaling）：

| C# 类型 | 对应 C 类型 |
|---------|-----------|
| `IntPtr` | `HWND`（句柄，指针大小） |
| `int` | `LONG` / `int`（32位） |
| `bool` | `BOOL`（32位整数，非0为真） |

`ShowWindow` 返回 `bool`，对应 Win32 的 `BOOL`（其实是 int，0/非0），CLR 自动帮你转成 C# 的 `bool`。

## 四、一个必须知道的重要"坑"：32位 vs 64位

`GetWindowLong` / `SetWindowLong` 是 **Win16/Win32 时代的老 API**，它读写的是 32 位 `LONG`。到了 64 位系统，某些窗口数据（如窗口过程指针 `GWL_WNDPROC`、实例句柄）变成了 64 位指针，32 位的 `SetWindowLong` **装不下**，会截断出错。

微软为此提供了 64 位安全版本：

```csharp
// 64 位安全版本
GetWindowLongPtr(IntPtr hWnd, int nIndex);  // 返回 IntPtr
SetWindowLongPtr(IntPtr hWnd, int nIndex, IntPtr dwNewLong);
```

**对你当前代码的影响评估：**
- 你操作的是 `GWL_EXSTYLE`（扩展样式），它本身就是一个 **32 位的样式位掩码**，值不超过 32 位范围，所以用 `GetWindowLong`/`SetWindowLong` **在 64 位下也是安全的**，不会截断。
- 但如果哪天你要改 `GWL_WNDPROC`（子类化窗口）或存指针类数据，就**必须换成 `...Ptr` 版本**，否则 64 位下会崩。

一个更健壮的写法（可选优化）是封装成"32位调用 `...Long`、64位调用 `...LongPtr`"，或者直接统一用 `...LongPtr` 版本（它在 32 位系统上其实是宏映射回 `...Long`，但 P/Invoke 里需要注意 32 位系统可能没有单独的 `SetWindowLongPtrW` 导出符号）。对**样式操作**这种场景，你现在的写法已经足够正确，可以不改。

## 五、整段代码的完整逻辑串起来

```csharp
// 1. 先隐藏，让 Shell 准备重建任务栏按钮
ShowWindow(hwnd, SW_HIDE);

// 2. 读出当前完整扩展样式（不能盲写）
int exStyle = GetWindowLong(hwnd, GWL_EXSTYLE);

// 3. 只翻转目标位（保留其它样式位）
if (visible) { exStyle &= ~WS_EX_TOOLWINDOW; exStyle |= WS_EX_APPWINDOW; }
else         { exStyle |=  WS_EX_TOOLWINDOW; exStyle &= ~WS_EX_APPWINDOW; }

// 4. 写回
SetWindowLong(hwnd, GWL_EXSTYLE, exStyle);

// 5. 需要显示时再 show，触发任务栏按钮按新样式重建
if (visible) ShowWindow(hwnd, SW_SHOW);
```

核心思想一句话总结：**通过位运算修改窗口的扩展样式位，用 `TOOLWINDOW` 开关控制任务栏卡位的有无，再用"隐藏→改样式→显示"的循环强制 Shell 刷新任务栏按钮。**

---

如果你想进一步了解，我可以补充这几个方向：
- 用 `SetWindowPos` 配合 `SWP_FRAMECHANGED` 刷新样式的替代方案（不用 hide/show 闪一下）
- 官方文档里 `WS_EX_TOOLWINDOW` 与任务栏交互的完整规则
- 如何用 `Marshal.GetLastWin32Error()` 排查 `SetWindowLong` 失败

需要的话告诉我。
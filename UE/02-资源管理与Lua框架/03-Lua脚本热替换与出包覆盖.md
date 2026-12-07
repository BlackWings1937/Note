# 2.3 Lua脚本热替换与出包覆盖

> 不重新打包，也能验证 Lua 改动：把脚本放进包体的 `Saved/PersistentDownloadDir`，让 UnLua 在读取 pak 之前先命中覆盖文件。

## 背景

完整包体通常已经把 Lua 打进 pak。此时若直接把同名文件放到包体的普通 `Content/Script` 目录，**不一定能稳定覆盖 pak 内资源**，因为 pak 的挂载优先级与普通文件读取顺序并不保证普通目录优先。

项目使用 UnLua，当前加载顺序是：

1. 先查 `ProjectPersistentDownloadDir` 下的 Lua 文件；
2. 再查项目/包体内原始路径下的 Lua 文件。

因此，本地验证应把 Lua 放到 `Saved/PersistentDownloadDir`，而不是直接塞进 `Content/Script`。这也是“出包后覆盖 Lua”相对“重新打包”的成本优势：只复制文本文件，不触碰 pak，不改引擎配置。

## 核心原理

### 2.3.1 覆盖目录与路径映射

覆盖根目录是包体下的：

```text
<包体目录>\GoldenCity\Saved\PersistentDownloadDir\
```

覆盖文件必须保持 `Content\Script` 之后的相对目录完全一致：

```mermaid
flowchart LR
    A["源文件<br/>Content/Scene/A/B/C.lua"] --> B["目标文件<br/>Saved/PersistentDownloadDir/<br/>Content/Scene/A/B/C.lua"]
    B --> C["UnLua 优先命中覆盖文件"]
    C --> D["未命中时回退到 pak 内原文件"]
```

以覆盖 `UI_Login.lua` 为例：

| 项 | 路径 |
|---|---|
| 源文件 | `F:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\System\UI\Common\UI_Login.lua` |
| 包体目录 | `E:\bin\Win64_Development\UEPackage` |
| 目标文件 | `E:\bin\Win64_Development\UEPackage\GoldenCity\Saved\PersistentDownloadDir\Content\Script\System\UI\Common\UI_Login.lua` |

路径规则可以记成一句话：**源路径里 `Content\Script` 之后的相对部分，原样拼到 `PersistentDownloadDir\Content\Script` 之后**。

### 2.3.2 为什么不用 `Content\Script`

```mermaid
flowchart TD
    A["把 Lua 放进包体 Content/Script"] --> B{"pak 是否已挂载同名文件?"}
    B -->|"是"| C["读取顺序不确定<br/>可能仍读 pak 旧文件"]
    B -->|"否"| D["可能生效，但依赖挂载细节"]
    C --> E["验证结果不可靠"]
    E --> F["改用 PersistentDownloadDir"]
```

`Saved/PersistentDownloadDir` 是项目明确支持的优先覆盖目录，绕开了 pak 内同名资源的优先级问题。它的代价是只适合本地快速验证，不应作为正式发布流程的一部分。

### 2.3.3 覆盖的边界

- 覆盖的是 **Lua 文件**，不会替换蓝图、材质、配置表等非 Lua 资产；
- 覆盖目录中的文件不会自动同步回工程，验证完成后要手动把改动落回源工程；
- 覆盖只影响启动时读取到的脚本，文档中的流程要求**重启客户端**验证；
- 包体内原文件仍然存在，删除覆盖文件即可回滚。

## 操作步骤

### 2.3.4 方法一：直接复制文件

1. 在包体目录下创建完整层级：

   ```text
   GoldenCity\Saved\PersistentDownloadDir\Content\Script\System\UI\Common
   ```

2. 把目标 Lua 文件复制进去；
3. 重启客户端验证。

### 2.3.5 方法二：PowerShell 命令

```powershell
$pkg = "E:\bin\Win64_Development\UEPackage"
$src = "F:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\System\UI\Common\UI_Login.lua"
$dst = "$pkg\GoldenCity\Saved\PersistentDownloadDir\Content\Script\System\UI\Common\UI_Login.lua"

New-Item -ItemType Directory -Force (Split-Path $dst)
Copy-Item $src $dst -Force
```

`New-Item -Force` 会补齐中间目录，避免手工逐层建目录；`Copy-Item -Force` 覆盖已存在的旧覆盖文件。路径中若包含空格，PowerShell 变量方式比手工拼命令更稳妥。

### 2.3.6 启动验证

启动本地包：

```powershell
& "E:\bin\Win64_Development\UEPackage\GoldenCityClient.exe"
```

查看日志：

```text
E:\bin\Win64_Development\UEPackage\GoldenCity\Saved\Logs\GoldenCity.log
```

日志关键字取决于被覆盖的脚本。以登录流程为例，可搜索“自动登录触发”“触发登录”等业务日志；若覆盖的是其他模块，应搜索该模块自己的启动日志或 Lua 报错。也可以直接用 PowerShell 过滤：

```powershell
Select-String -Path "E:\bin\Win64_Development\UEPackage\GoldenCity\Saved\Logs\GoldenCity.log" `
  -Pattern "已开启 .* 自动登录流程|自动登录触发|触发登录"
```

### 2.3.7 回滚

删除覆盖文件即可恢复包内原版：

```text
E:\bin\Win64_Development\UEPackage\GoldenCity\Saved\PersistentDownloadDir\Content\Script\System\UI\Common\UI_Login.lua
```

如果目录是为本次验证新建的，也可以删除空的父目录，保持包体干净。

### 2.3.8 复用规则

以后覆盖任何 Lua，都按同一套规则：

```text
源：Content\Script\A\B\C.lua
目标：GoldenCity\Saved\PersistentDownloadDir\Content\Script\A\B\C.lua
```

不要按模块名、功能名重新组织目录；UnLua 是按脚本路径查找模块的，目录一旦不一致，覆盖文件不会被命中。

## 踩坑排查

| 现象 | 根因 | 处理 |
|---|---|---|
| 启动后仍是旧逻辑 | 覆盖文件路径与 `Content\Script` 相对结构不一致 | 逐段比对源/目标路径 |
| 文件放进 `Content\Script` 不生效 | 包体内 Lua 在 pak 中，普通目录优先级不稳定 | 改放 `Saved\PersistentDownloadDir` |
| 覆盖后客户端直接报 Lua 语法错误 | 覆盖文件本身有语法错误，优先加载后暴露 | 先修脚本，再重启验证 |
| 修改没生效 | 没有重启客户端 | 按文档流程重启 |
| 想覆盖蓝图或配置表 | 覆盖目录只解决 Lua | 走重新打包或其他资源更新流程 |
| 回滚后仍是修改版 | 删错了目录，或还有第二份同名覆盖 | 在包体内搜索同名文件并确认 |

## 检查清单

- [ ] 覆盖根目录是否为 `<包体>\GoldenCity\Saved\PersistentDownloadDir`？
- [ ] 目标路径是否完整保留了 `Content\Script` 之后的相对目录？
- [ ] 是否只覆盖 Lua，没有把它当作资源热更方案？
- [ ] 验证后是否重启客户端？
- [ ] 日志中是否出现了新脚本的预期行为，而不是旧逻辑？
- [ ] 验证结束后是否删除覆盖文件、恢复包体原状？
- [ ] 有效改动是否已回写到源工程，避免只存在于包体？

## 相关章节

- [2.2 GoldenCity的Lua开发框架](02-GoldenCity的Lua开发框架.md)：被覆盖的 UI/Manager/Model 脚本如何组织。
- [2.1 UI蓝图资源加载与卸载](01-UI蓝图资源加载与卸载.md)：若改动涉及蓝图加载逻辑，需同时检查资源持有与 World Context。
- 第12章 Steam与平台集成：完整包体的目录结构与平台侧启动流程。

## 来源

- `UE-Unlua-出包后覆盖lua文件.md`（适用场景、加载顺序、正确目录、两种操作步骤、启动验证、为什么不要放 `Content\Script`、回滚与复用规则）

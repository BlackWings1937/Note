# 完整包体覆盖 Lua 说明

## 适用场景

当本地已经有一份完整包体，不想重新打包，只想快速替换某个 Lua 文件做验证时，可以把 Lua 文件放到包体运行时优先读取的覆盖目录中。

本项目使用 UnLua，当前加载顺序是：

1. 先查 `ProjectPersistentDownloadDir` 下的 Lua 文件
2. 再查项目/包体内原始路径下的 Lua 文件

因此，**推荐把测试 Lua 放到 `Saved/PersistentDownloadDir` 下，而不是直接塞进 `Content/Script`**。

## 正确目录

假设完整包体目录为：

`E:\bin\Win64_Development\UEPackage`

那么要覆盖 `UI_Login.lua`，目标路径应为：

`E:\bin\Win64_Development\UEPackage\GoldenCity\Saved\PersistentDownloadDir\Content\Script\System\UI\Common\UI_Login.lua`

源文件通常来自工程目录，例如：

`F:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\System\UI\Common\UI_Login.lua`

## 操作步骤

### 方法一：直接复制文件

1. 在包体目录下创建完整层级：
   - `GoldenCity\Saved\PersistentDownloadDir\Content\Script\System\UI\Common`
2. 把目标 Lua 文件复制进去
3. 重启客户端验证

### 方法二：PowerShell 命令

```powershell
$pkg = "E:\bin\Win64_Development\UEPackage"
$src = "F:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\System\UI\Common\UI_Login.lua"
$dst = "$pkg\GoldenCity\Saved\PersistentDownloadDir\Content\Script\System\UI\Common\UI_Login.lua"

New-Item -ItemType Directory -Force (Split-Path $dst)
Copy-Item $src $dst -Force
```

## 启动验证

启动本地包：

```powershell
& "E:\bin\Win64_Development\UEPackage\GoldenCityClient.exe" -GodotLaunched
```

如果你改的是登录相关逻辑，可以查看日志：

`E:\bin\Win64_Development\UEPackage\GoldenCity\Saved\Logs\GoldenCity.log`

可搜索关键字：

- `检测到 -GodotLaunched 命令行参数`
- `Godot 自动登录触发`
- `触发登录`

例如：

```powershell
Select-String -Path "E:\bin\Win64_Development\UEPackage\GoldenCity\Saved\Logs\GoldenCity.log" `
  -Pattern "已开启 Godot 自动登录流程|Godot 自动登录触发|触发登录"
```

## 为什么不要直接放进 `Content\Script`

虽然包体里也存在 `Content\Script` 逻辑路径，但完整包通常已经把 Lua 打进 `pak`。如果你只是把同名文件直接放在包体普通目录下，**不一定能稳定覆盖掉 `pak` 内资源**。

而 `Saved\PersistentDownloadDir` 是当前项目明确支持的优先覆盖目录，适合本地快速热替换验证。

## 回滚方法

删除覆盖文件即可恢复到包内原版：

`E:\bin\Win64_Development\UEPackage\GoldenCity\Saved\PersistentDownloadDir\Content\Script\System\UI\Common\UI_Login.lua`

## 复用规则

如果以后要覆盖别的 Lua，原则一样：

- 源路径如果是 `Content\Script\A\B\C.lua`
- 那么目标路径就放到：
  - `GoldenCity\Saved\PersistentDownloadDir\Content\Script\A\B\C.lua`

也就是说，**保持 `Content\Script` 后面的相对目录完全一致** 即可。

# Codex 创建与安装技能笔记

本文记录如何在 Codex 中创建、注册、安装本地插件技能，以及本次创建“科技股估值与期权策略分析”插件时遇到的问题。

## 1. 基本概念

- `plugin`：可安装的插件包。
- `skill`：插件中的能力说明，通常位于 `skills/<skill-name>/SKILL.md`。
- `marketplace.json`：Codex 发现和展示本地插件的注册表。
- 仅把插件放在项目目录，不会自动出现在 Codex 插件列表。

默认个人 marketplace：

```text
C:\Users\<用户名>\.agents\plugins\marketplace.json
```

默认个人插件目录：

```text
C:\Users\<用户名>\plugins\<plugin-name>
```

## 2. 推荐目录结构

```text
<plugin-name>/
├─ .codex-plugin/
│  └─ plugin.json
├─ skills/
│  └─ <skill-name>/
│     └─ SKILL.md
└─ README.md
```

本次插件的项目副本：

```text
F:\UEProj\GDC\GoldenCityDevelop\GoddotApp\tech-growth-options-strategy
```

## 3. 创建插件

从 `plugin-creator` skill 目录执行 scaffold：

```powershell
py scripts/create_basic_plugin.py tech-growth-options-strategy `
  --path "$env:USERPROFILE\plugins" `
  --with-marketplace
```

`plugin.json` 必须位于 `.codex-plugin/plugin.json`。关键字段示例：

```json
{
  "name": "tech-growth-options-strategy",
  "version": "0.1.0",
  "description": "科技股成长估值、股东回报与期权策略分析插件。",
  "author": { "name": "Personal" },
  "skills": "./skills/",
  "interface": {
    "displayName": "Tech Growth & Options Strategy",
    "shortDescription": "科技股估值与备兑宽跨式策略分析",
    "longDescription": "基于 Forward PE、PEG、净回购收益率和历史估值锚点进行分析。",
    "developerName": "Personal",
    "category": "Finance"
  }
}
```

注意：`skills` 是路径字符串，不是数组；显示信息放在 `interface.displayName`，不是顶层 `display_name`。

每个 `SKILL.md` 必须以 YAML frontmatter 开头：

```markdown
---
name: asset-analysis
description: 分析美股科技股估值、股东回报与期权策略。
---

# 技能正文
```

## 4. 校验插件

```powershell
py "$env:USERPROFILE\.codex\skills\.system\plugin-creator\scripts\validate_plugin.py" `
  "$env:USERPROFILE\plugins\tech-growth-options-strategy"
```

应看到：

```text
Plugin validation passed
```

## 5. 注册和安装

读取 marketplace 名称：

```powershell
py "$env:USERPROFILE\.codex\skills\.system\plugin-creator\scripts\read_marketplace_name.py"
```

默认通常输出 `personal`。安装并检查：

```powershell
codex plugin add tech-growth-options-strategy@personal
codex plugin list
```

正确状态类似：

```text
tech-growth-options-strategy@personal  installed, enabled
```

安装或更新后，建议新建一个 Codex task/thread，使新技能重新加载。

## 6. 本次遇到的坑

### 坑 1：只放在项目目录，插件列表看不到

最初插件只创建在项目目录。Codex 不会自动扫描项目目录，必须复制到个人插件目录，并写入个人 marketplace：

```text
C:\Users\blacksamxie\plugins\tech-growth-options-strategy
C:\Users\blacksamxie\.agents\plugins\marketplace.json
```

### 坑 2：manifest 字段不兼容

错误写法：

```json
{
  "display_name": "...",
  "skills": ["skills/asset-analysis"]
}
```

正确写法：

```json
{
  "skills": "./skills/",
  "interface": { "displayName": "..." }
}
```

### 坑 3：SKILL.md 缺少 YAML frontmatter

校验器报错：

```text
skill `asset-analysis` must start with YAML frontmatter
```

需要在正文前加入 `---` 包围的 `name` 和 `description`。

### 坑 4：PowerShell 编码导致 JSON 校验异常

PowerShell 的 `Set-Content -Encoding utf8` 可能写入 UTF-8 BOM，某些 Python 校验流程会因此判定 JSON 无效。必要时使用无 BOM UTF-8 重写：

```powershell
$path = "C:\Users\<用户名>\plugins\<plugin-name>\.codex-plugin\plugin.json"
$text = Get-Content -Raw -Encoding utf8 $path
[System.IO.File]::WriteAllText($path, $text, [System.Text.UTF8Encoding]::new($false))
```

### 坑 5：PowerShell 找不到 `codex`

如果出现“无法将 codex 识别为 cmdlet”，不一定是 CLI 未安装，可能只是 PATH 没配置。可以查找：

```powershell
Get-Command codex -ErrorAction SilentlyContinue
```

本次找到的 CLI 路径是：

```text
C:\Users\blacksamxie\.codex\.sandbox-bin\codex.exe
```

可以使用完整路径：

```powershell
& "$env:USERPROFILE\.codex\.sandbox-bin\codex.exe" plugin add tech-growth-options-strategy@personal
& "$env:USERPROFILE\.codex\.sandbox-bin\codex.exe" plugin list
```

### 坑 6：Codex 内部终端无法启动 codex.exe

在 Codex 内部执行 CLI 可能出现 `codex.exe: Access is denied`。这是沙箱不允许再次启动 Codex 进程；改用外部 PowerShell 和完整路径即可。

### 坑 7：旧 task 不一定立即加载新技能

插件安装或更新后，旧 task 可能仍使用旧缓存。最稳妥的做法是新建 task/thread。

## 7. 更新已有插件

当 marketplace 已经指向插件源目录时，更新 skill 不要手动编辑 marketplace；使用 cachebuster：

```powershell
py "$env:USERPROFILE\.codex\skills\.system\plugin-creator\scripts\update_plugin_cachebuster.py" `
  "$env:USERPROFILE\plugins\tech-growth-options-strategy"
```

然后重新安装：

```powershell
& "$env:USERPROFILE\.codex\.sandbox-bin\codex.exe" plugin add tech-growth-options-strategy@personal
```

最后新建 task/thread 测试。

## 8. 最终检查清单

- [ ] 插件名为小写 kebab-case。
- [ ] `.codex-plugin/plugin.json` 存在。
- [ ] manifest 的 `name` 与目录名一致。
- [ ] `version` 是合法 semver。
- [ ] `author.name` 存在。
- [ ] `skills` 是 `"./skills/"` 这样的路径字符串。
- [ ] `interface` 元数据完整。
- [ ] 每个 `SKILL.md` 以 YAML frontmatter 开头。
- [ ] 个人 marketplace 中有插件条目。
- [ ] `validate_plugin.py` 通过。
- [ ] `codex plugin list` 显示 `installed, enabled`。
- [ ] 安装或更新后用新 task/thread 测试。

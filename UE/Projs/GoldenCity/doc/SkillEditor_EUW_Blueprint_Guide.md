# 技能时间轴编辑器 — 蓝图创建与配置指南

> **适用版本**: UE5.x + UnLua  
> **编辑器类型**: Editor Utility Widget (EUW)  
> **Lua 脚本路径**: `EditorUtils/EUW_SkillTimeline.lua`

---

## 目录

1. [系统架构概览](#1-系统架构概览)
2. [准备工作](#2-准备工作)
3. [创建主编辑器蓝图 EUW_SkillTimeline](#3-创建主编辑器蓝图-euw_skilltimeline)
4. [配置 UnLua 绑定](#4-配置-unlua-绑定)
5. [完整的 UMG 控件清单与命名](#5-完整的-umg-控件清单与命名)
6. [UMG 布局搭建步骤](#6-umg-布局搭建步骤)
7. [打开编辑器的方式](#7-打开编辑器的方式)
8. [测试验证流程](#8-测试验证流程)
9. [GM 命令参考](#9-gm-命令参考)
10. [常见问题排查](#10-常见问题排查)

---

## 1. 系统架构概览

```
┌─────────────────────────────────────────────────────┐
│  Editor Utility Widget (EUW_SkillTimeline)          │
│  - 在 UE Editor 中以独立标签页打开                    │
│  - 通过 UnLuaInterface 绑定 Lua 脚本                │
│  - 编辑完成后 [保存] 生成 JSON 文件                  │
│                                                     │
│  Lua层: EditorUtils/EUW_SkillTimeline.lua           │
│  - 左侧: 原子库（从 Battle/SkillAtoms/* 反射加载）    │
│  - 中间: 时间轴轨道列表 + 事件卡片                    │
│  - 右侧: 属性面板（基于 GetMeta() 动态生成）          │
└─────────────────────────────────────────────────────┘
                          │
                          │ JsonUtils.Encode / Save
                          ▼
┌─────────────────────────────────────────────────────┐
│  Content/Script/pb/res/SkillTimeline/*.json         │
│  （技能时间轴配置，JSON 格式）                         │
└─────────────────────────────────────────────────────┘
                          │
                          │ 运行时: SkillEditorBridge.LoadTimeline
                          ▼
┌─────────────────────────────────────────────────────┐
│  运行时 BattleSkillManager:CastSkillByJson()        │
│  → SkillTimelineRunner → 表现原子                    │
└─────────────────────────────────────────────────────┘
```

---

## 2. 准备工作

### 2.1 确认项目组成

确保以下 Lua 文件已存在：

| 文件 | 状态 | 说明 |
|:---|:---|:---|
| `Battle/SkillEditorBridge.lua` | ✅ 已创建 | JSON 读写 + 原子扫描桥接层 |
| `EditorUtils/EUW_SkillTimeline.lua` | ✅ 已创建 | 编辑器主脚本 |
| `Battle/BattleSkillManager.lua` | ✅ 已修改 | 新增 `CastSkillByJson` 方法 |
| `GM/BattleGMCmd.lua` | ✅ 已修改 | 新增 JSON 导出/导入 GM 命令 |
| `pb/res/SkillTimeline/Skill_1020001.json` | ✅ 已创建 | 示例技能 JSON |

### 2.2 确认 UnLua 插件已启用

在 UE Editor 菜单栏中应能看到 **UnLua** 下拉菜单（通常在"窗口"菜单旁边）。如果看不到，请在 `Plugins` 中确认 UnLua 已启用。

---

## 3. 创建主编辑器蓝图 EUW_SkillTimeline

### 3.1 创建蓝图资产

1. 在 **Content Browser** 中，导航到 `/Game/EditorUtils/` 目录（如果不存在则创建）
2. 右键 → **Editor Utilities** → **Editor Utility Widget**
3. 命名为：`EUW_SkillTimeline`
4. 双击打开蓝图编辑器

> **说明**: 不需要单独创建 `UIE_TimelineKeyframe` 子Widget。当前实现采用**列表视图**方案，事件卡片直接在 EUW_SkillTimeline 的 Lua 脚本中动态生成（通过 `UE.NewObject` 创建 UMG 控件），不需要独立的蓝图资产。

### 3.2 设置蓝图父类（可选，默认即可）

- 父类应为 `EditorUtilityWidget`（创建 EUW 时的默认父类）
- **不需要**修改父类，默认即可

---

## 4. 配置 UnLua 绑定

> **关键步骤：让蓝图能够加载 Lua 脚本**

### 4.1 实现 UnLuaInterface 接口

1. 在蓝图编辑器中，点击顶部菜单 **Class Settings**（类设置）
2. 在 **Details** 面板中找到 **Interfaces** → **Implemented Interfaces**
3. 点击 **Add** → 搜索并选择 `UnLuaInterface`
4. 添加后，在 **My Blueprint** 面板中会出现 **Interfaces** 分类

### 4.2 重写 GetModuleName 函数

1. 在 **My Blueprint** 面板的 **Interfaces** 分类下，右键 `GetModuleName` → **Implement Function**
2. 这会在 Event Graph 中创建一个 `GetModuleName` 事件节点
3. 在 **Return Value** 引脚输入：`EditorUtils.EUW_SkillTimeline`

   ```
   Event GetModuleName
       └─ Return Node
           Return Value: "EditorUtils.EUW_SkillTimeline"
   ```

### 4.3 验证绑定

1. 编译并保存蓝图
2. 在蓝图编辑器工具栏中，如果看到 UnLua 小图标变为蓝色（而不是灰色），表示绑定成功
3. 点击 UnLua 图标 → **Create Lua Template** 可以验证 Lua 文件路径是否正确

---

## 5. 完整的 UMG 控件清单与命名

### 5.1 控件命名表格

以下控件**必须**按指定名称命名，因为 Lua 脚本通过 `self.ControlName` 访问它们。

#### 顶部工具栏区域

| 控件类型 | 控件名称 | 用途 | 备注 |
|:---|:---|:---|:---|
| `Button` | `BtnNew` | 新建空白时间轴 | |
| `Button` | `BtnLoad` | 从JSON加载 | |
| `Button` | `BtnSave` | 保存为JSON | |
| `Button` | `BtnPreview` | 预览（调GM命令释放技能） | 需要运行中/PIE |
| `Button` | `BtnRefresh` | 刷新原子库 | 热更新后重新扫描 |
| `EditableTextBox` | `EditFileName` | JSON文件名输入 | 如 "Skill_1020001" |
| `EditableTextBox` | `EditSkillID` | 技能ID输入 | |
| `EditableTextBox` | `EditSkillName` | 技能名称输入 | |
| `TextBlock` | `TxtFileName` | 当前文件名显示（含未保存标记） | |
| `TextBlock` | `TxtStatus` | 状态栏信息 | 底部 |

#### 左侧面板 — 原子库

| 控件类型 | 控件名称 | 用途 |
|:---|:---|:---|
| `ScrollBox` | `ScrollAtomList` | 原子库列表容器（动态填充） |

#### 中间面板 — 时间轴

| 控件类型 | 控件名称 | 用途 |
|:---|:---|:---|
| `ScrollBox` | `ScrollTimeline` | 时间轴轨道容器（动态填充） |

#### 右侧面板 — 属性编辑

| 控件类型 | 控件名称 | 用途 |
|:---|:---|:---|
| `ScrollBox` | `ScrollDetail` | 属性编辑面板容器（动态填充） |

---

## 6. UMG 布局搭建步骤

### 6.1 打开 UMG 设计器

双击 `EUW_SkillTimeline` 蓝图 → 切换到 **Designer**（设计器）标签页。

### 6.2 根布局 (Root)

UMG 默认有一个 `CanvasPanel` 作为根控件。将其替换为 `VerticalBox`：

1. 删除默认的 `CanvasPanel`
2. 从 Palette 拖入 **VerticalBox** 作为根控件
3. 命名保持不变（或重命名为 `RootBox`）

### 6.3 顶部工具栏 (HorizontalBox)

根 VerticalBox → 添加一个 **HorizontalBox** 作为工具栏容器。按从左到右顺序：

```
[BtnNew] [BtnLoad] [BtnSave] [BtnPreview] [BtnRefresh] | SkillID: [EditSkillID] 名称: [EditSkillName] 文件: [EditFileName]
```

**操作步骤**：
1. 拖入 **HorizontalBox** → 命名 `ToolBarBox`
2. 依次添加 Button 控件：
   - Button → 命名 `BtnNew`，子TextBlock 文本设为 "新建"
   - Button → 命名 `BtnLoad`，子TextBlock 文本设为 "加载"
   - Button → 命名 `BtnSave`，子TextBlock 文本设为 "保存"
   - Button → 命名 `BtnPreview`，子TextBlock 文本设为 "预览"
   - Button → 命名 `BtnRefresh`，子TextBlock 文本设为 "刷新原子"
3. 添加输入框控件：
   - `EditSkillID`（EditableTextBox），Hint Text 设为 "SkillID"
   - `EditSkillName`（EditableTextBox），Hint Text 设为 "技能名称"
   - `EditFileName`（EditableTextBox），Hint Text 设为 "文件名.json"

### 6.4 主内容区 (三栏布局)

根 VerticalBox → 添加一个 **HorizontalBox** → 填充剩余空间。

```
┌──────────────────┬──────────────────────┬──────────────────┐
│ ScrollAtomList   │ ScrollTimeline       │ ScrollDetail     │
│ (左, 宽 200px)   │ (中, flex)            │ (右, 宽 280px)   │
└──────────────────┴──────────────────────┴──────────────────┘
```

**操作步骤**：
1. 拖入 **HorizontalBox** → 命名 `MainContentBox`
2. 添加左侧 **ScrollBox** → 命名 `ScrollAtomList`
   - 在 Details 面板设置 **Size X** = 200
3. 添加中间 **ScrollBox** → 命名 `ScrollTimeline`
   - 不设置固定宽度，让它自动填充剩余空间
4. 添加右侧 **ScrollBox** → 命名 `ScrollDetail`
   - 在 Details 面板设置 **Size X** = 280

### 6.5 底部状态栏

根 VerticalBox → 添加一个 **HorizontalBox**。按从左到右顺序：

```
[TxtFileName]                                [TxtStatus]
```

**操作步骤**：
1. 拖入 **HorizontalBox** → 命名 `StatusBarBox`
2. 添加 `TextBlock` → 命名 `TxtFileName`，文本设为 "(未保存)"
3. 添加 **Spacer** 填充中间空白
4. 添加 `TextBlock` → 命名 `TxtStatus`，文本设为 "就绪"

### 6.6 完成后的控件架构总览

```
EUW_SkillTimeline (EditorUtilityWidget → UnLuaInterface)
├── RootBox (VerticalBox)
│   ├── ToolBarBox (HorizontalBox)
│   │   ├── BtnNew (Button)         "新建"
│   │   ├── BtnLoad (Button)        "加载"
│   │   ├── BtnSave (Button)        "保存"
│   │   ├── BtnPreview (Button)     "预览"
│   │   ├── BtnRefresh (Button)     "刷新原子"
│   │   ├── EditSkillID (EditableTextBox)
│   │   ├── EditSkillName (EditableTextBox)
│   │   └── EditFileName (EditableTextBox)
│   ├── MainContentBox (HorizontalBox, Size To Content)
│   │   ├── ScrollAtomList (ScrollBox, Width=200)
│   │   ├── ScrollTimeline (ScrollBox, Fill)
│   │   └── ScrollDetail (ScrollBox, Width=280)
│   └── StatusBarBox (HorizontalBox)
│       ├── TxtFileName (TextBlock)
│       ├── Spacer
│       └── TxtStatus (TextBlock)
```

### 6.7 蓝图 UI 设置建议

- 将 `EUW_SkillTimeline` 设置为 **Auto Size** 以获得合适的默认窗口大小
- 建议最小窗口尺寸：Width 900, Height 550
- 背景色建议使用深灰色（`#2D2D2D`）

---

## 7. 打开编辑器的方式

### 方式1：通过 Content Browser 右键 (推荐)

在 Content Browser 中，右键 `EUW_SkillTimeline` → **Run Editor Utility Widget**

### 方式2：通过 UE 菜单栏

如果 UE 版本支持，可在顶部菜单 **Tools** → **Editor Utility Widgets** 中找到。

### 方式3：通过自动化脚本 (可选)

可在 Level Blueprint 或其他脚本中调用 `RunEditorUtilityWidget`。

---

## 8. 测试验证流程

### 8.1 打开编辑器

通过 Content Browser 右键 → **Run Editor Utility Widget** 打开技能编辑器。

### 8.2 加载示例配置

1. 在 `EditFileName` 输入框中键入 `Skill_1020001.json`
2. 点击 **[加载]**
3. 确认中间面板显示了 3 条轨道（动画、施法特效、判定检测）
4. 点击任一事件卡片，右侧应显示参数编辑面板

### 8.3 编辑测试

1. 点击左侧原子库中的原子（如 "播放动画"）
2. 点击轨道旁的 **[+添加事件]** 按钮
3. 确认新事件出现在轨道列表中
4. 在右侧属性面板中修改参数
5. 点击 **[保存]**

### 8.4 运行时测试

1. 启动游戏（或 PIE）
2. 进入战斗：GM 命令 `empty_battle`
3. 召唤测试单位：`spawn_battle_unit enemy 10001 3`
4. 释放 JSON 技能：`skill_import_json Skill_1020001.json`
5. 观察领主是否正确释放技能（动画 + 特效 + 伤害判定）

### 8.5 编辑器预览按钮

如果编辑器在 PIE 同时运行时打开（两个窗口），可以直接点击编辑器中的 **[预览]** 按钮来调用 GM 命令。

---

## 9. GM 命令参考

编辑器生成的 JSON 配置可通过以下 GM 命令管理：

### JSON 导出

```
skill_export_json pb.res.SkillTimeline.Test_1020001
```
将已有的 Lua Timeline 配置导出为 JSON 文件。

### JSON 导入（释放技能）

```
skill_import_json Skill_1020001.json
```
从 JSON 加载技能配置并让领主释放。

### 列出已导出文件

```
skill_list_json
```
列出 Content/Script/pb/res/SkillTimeline/ 下所有 JSON 文件。

### 删除 JSON 文件

```
skill_delete_json Skill_1020001.json
```

### 从 Lua 直接释放（开发期用）

```
cast_skill pb.res.SkillTimeline.Test_1020001
```

---

## 10. 常见问题排查

### Q1: 打开 EUW 后界面是空的/Lua 没有运行

**排查步骤**：
1. 确认蓝图已实现 `UnLuaInterface`
2. 确认 `GetModuleName` 返回值为 `EditorUtils.EUW_SkillTimeline`
3. 确认 `EditorUtils/EUW_SkillTimeline.lua` 文件存在且语法正确
4. 在 Lua 脚本开头添加 `print("EUW Loaded")` 测试是否被加载
5. 检查 UnLua 的 Output Log 是否有报错信息

### Q2: 点击按钮没有反应

**排查步骤**：
1. 确认按钮控件名称与 Lua 中的 `self.BtnNew` 等完全一致（大小写敏感）
2. 确认按钮在 UMG 层级中没有被其他控件遮挡
3. 检查按钮的 `Is Enabled` 是否为 true
4. 在 Lua 中 `self.BtnNew` 添加 nil 检查

### Q3: 原子库显示为空

**排查步骤**：
1. 点击 **[刷新原子]** 按钮
2. 确认 `Battle/SkillAtoms/` 目录下的原子类文件存在
3. 检查原子的 `GetMeta()` 函数是否正确返回数据
4. 查看 Output Log 中是否有 `SkillEditorBridge` 的扫描警告

### Q4: 属性面板参数类型不对

**排查步骤**：
1. 检查对应原子的 `GetMeta().Params` 中 `Type` 字段是否正确
2. 支持的 Type: `Float`, `Int`, `Bool`, `String`, `AssetPath`, `Vector3D`
3. 检查 `Default` 值与 Type 是否匹配

### Q5: 保存 JSON 失败/找不到文件

**排查步骤**：
1. 确认目录 `Content/Script/pb/res/SkillTimeline/` 存在
2. 确认 UnLua 有文件写入权限（在 Editor 中运行通常有权限）
3. 检查文件名是否包含非法字符
4. 尝试手动创建目标目录

### Q6: skill_import_json 报"文件不存在"

**排查步骤**：
1. 先用 `skill_list_json` 确认文件确实存在
2. 确认文件名拼写正确（包括 `.json` 后缀）
3. 确认文件路径：应该是相对于 `Content/Script/pb/res/SkillTimeline/` 的文件名

### Q7: EditorUtilityWidget 编辑器状态下 GetWorld 返回 nil

这是正常的。EUW 在编辑器中运行时没有 Game World 上下文。Lua 脚本中的 `_GDC.BattleManager` 等运行时对象在纯编辑状态下可能不可用。建议的测试方式是：

- 编辑器负责**编辑和保存 JSON**
- PIE/游戏中通过 **GM 命令** 测试技能释放
- 两者可以在不同窗口同时运行

---

## 附录 A: 添加新的表现原子类型

### A1. 创建原子类

在 `Battle/SkillAtoms/` 下创建新的 Lua 文件：

```lua
local BaseSkillAtom = require("Battle.SkillAtoms.BaseSkillAtom")
local MyAtom = _GDC.Class("MyAtom", BaseSkillAtom)

function MyAtom.GetMeta()
    return {
        ClassName   = "MyAtom",
        DisplayName = "我的表现原子",
        Category    = "VFX",  -- Animation / VFX / Gameplay / Audio
        Params      = {
            { Name = "MyParam", DisplayName = "我的参数", Type = "Float", Default = 1.0 },
        },
    }
end

function MyAtom:OnEnter()
    -- 原子进入时的逻辑
end

function MyAtom:OnExit()
    -- 清理逻辑
end

return MyAtom
```

### A2. 注册原子

在 `Battle/SkillEditorBridge.lua` 的 `knownAtoms` 列表中添加新原子的类名：

```lua
local knownAtoms = {
    "PlayAnimAtom",
    "SpawnAttachedVFXAtom",
    "SpawnProjectileAtom",
    "CollisionDetectAtom",
    "MyAtom",  -- ★ 新添加
}
```

### A3. 刷新编辑器

点击编辑器的 **[刷新原子]** 按钮，新的原子类型将出现在原子库中。

---

## 附录 B: 版本更新记录

| 日期 | 版本 | 变更内容 |
|:---|:---|:---|
| 2026-06-24 | v1.0 | 初始版本：EUW + JSON 导出/导入 + GM命令 + 列表视图编辑器 |

---

> **文档维护**: 本文档与 `EditorUtils/EUW_SkillTimeline.lua` 同步更新。如遇问题，请检查 Lua 脚本中的注释和本文档的版本是否一致。

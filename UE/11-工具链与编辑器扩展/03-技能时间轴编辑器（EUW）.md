# 11.3 技能时间轴编辑器（EUW）

> 用 Editor Utility Widget 在 UE 编辑器里搭一个三栏技能时间轴：左边原子库、中间轨道、右边参数面板，编辑结果保存为 JSON，供运行时 `CastSkillByJson` 播放。

## 背景

技能表现如果直接写死在 Lua 里，改一个特效时间点就要改代码、重启、进战斗验证，迭代成本高。项目选择 **JSON + Lua 表现原子** 的方案：

- 编辑器负责“摆时间轴、填参数、存 JSON”；
- 运行时负责“读 JSON、按秒触发原子”；
- 两边通过同一份 JSON 和同一套 `GetMeta()` 元数据协议解耦。

编辑器本身用 **Editor Utility Widget（EUW）** 实现。EUW 是能在 UE 编辑器里以独立标签页打开的 UMG 工具，不需要写 C++ Slate，布局可以用 UMG 设计器拖出来。Lua 侧通过 UnLua 绑定，脚本路径为 `EditorUtils/EUW_SkillTimeline.lua`。

整体链路：

```mermaid
flowchart TB
    A["EUW_SkillTimeline<br/>Editor Utility Widget"] -->|"UnLua 绑定"| B["EditorUtils/EUW_SkillTimeline.lua"]
    B -->|"扫描 GetMeta()"| C["Battle/SkillAtoms/*"]
    B -->|"JsonUtils.Encode / Save"| D["Content/Script/pb/res/SkillTimeline/*.json"]
    D -->|"SkillEditorBridge.LoadTimeline"| E["BattleSkillManager:CastSkillByJson()"]
    E --> F["SkillTimelineRunner"]
    F -->|"require + OnEnter/OnTick/OnExit"| C
```

设计细节（JSON 字段、原子协议、运行时播放器、分步计划）见 [11.4 技能编辑器设计方案](04-技能编辑器设计方案.md)；本节只讲 EUW 蓝图怎么创建、怎么绑定、控件怎么摆、怎么打开与验证。

## 准备工作

确认以下文件已存在：

| 文件 | 作用 |
|---|---|
| `Battle/SkillEditorBridge.lua` | JSON 读写 + 原子扫描桥接层 |
| `EditorUtils/EUW_SkillTimeline.lua` | 编辑器主脚本 |
| `Battle/BattleSkillManager.lua` | 新增 `CastSkillByJson` 方法 |
| `GM/BattleGMCmd.lua` | 新增 JSON 导出/导入 GM 命令 |
| `pb/res/SkillTimeline/Skill_1020001.json` | 示例技能 JSON |

同时确认 UnLua 插件已启用：UE 编辑器菜单栏应能看到 **UnLua** 下拉菜单；看不到时到 `Plugins` 中检查。

## 创建主编辑器蓝图

1. 在 Content Browser 导航到 `/Game/EditorUtils/`（不存在则创建）；
2. 右键 → **Editor Utilities** → **Editor Utility Widget**；
3. 命名为 `EUW_SkillTimeline`；
4. 双击打开蓝图编辑器。

父类保持默认的 `EditorUtilityWidget` 即可，不需要修改。

当前实现采用**列表视图**，事件卡片由 `EUW_SkillTimeline.lua` 通过 `UE.NewObject` 动态创建，**不需要**单独创建 `UIE_TimelineKeyframe` 子 Widget 蓝图。

## 配置 UnLua 绑定

这是让蓝图加载 Lua 的关键步骤。

### 实现 UnLuaInterface

1. 蓝图编辑器顶部 **Class Settings**；
2. **Details** 面板 → **Interfaces** → **Implemented Interfaces**；
3. **Add** → 搜索并选择 `UnLuaInterface`；
4. 添加后，**My Blueprint** 面板出现 **Interfaces** 分类。

### 重写 GetModuleName

1. 在 **My Blueprint** → **Interfaces** 下右键 `GetModuleName` → **Implement Function**；
2. Event Graph 中生成 `GetModuleName` 事件节点；
3. 在 **Return Value** 填入：

```text
EditorUtils.EUW_SkillTimeline
```

```text
Event GetModuleName
    └─ Return Node
        Return Value: "EditorUtils.EUW_SkillTimeline"
```

### 验证绑定

1. 编译并保存蓝图；
2. 蓝图编辑器工具栏的 UnLua 小图标变为蓝色（而非灰色）；
3. 点击 UnLua 图标 → **Create Lua Template**，可验证 Lua 文件路径是否正确。

## 控件清单与命名

Lua 通过 `self.ControlName` 访问控件，因此控件名**必须完全一致，大小写敏感**。

### 顶部工具栏

| 控件类型 | 名称 | 用途 |
|---|---|---|
| Button | `BtnNew` | 新建空白时间轴 |
| Button | `BtnLoad` | 从 JSON 加载 |
| Button | `BtnSave` | 保存为 JSON |
| Button | `BtnPreview` | 预览（调 GM 命令释放技能），需运行中/PIE |
| Button | `BtnRefresh` | 刷新原子库（热更新后重新扫描） |
| EditableTextBox | `EditFileName` | JSON 文件名，如 `Skill_1020001` |
| EditableTextBox | `EditSkillID` | 技能 ID |
| EditableTextBox | `EditSkillName` | 技能名称 |
| TextBlock | `TxtFileName` | 当前文件名（含未保存标记） |
| TextBlock | `TxtStatus` | 底部状态栏 |

### 左侧原子库

| 控件类型 | 名称 | 用途 |
|---|---|---|
| ScrollBox | `ScrollAtomList` | 原子库列表容器，动态填充 |

### 中间时间轴

| 控件类型 | 名称 | 用途 |
|---|---|---|
| ScrollBox | `ScrollTimeline` | 时间轴轨道容器，动态填充 |

### 右侧属性编辑

| 控件类型 | 名称 | 用途 |
|---|---|---|
| ScrollBox | `ScrollDetail` | 属性编辑面板容器，动态填充 |

## UMG 布局步骤

双击 `EUW_SkillTimeline` → 切换到 **Designer**。

### 根布局

1. 删除默认的 `CanvasPanel`；
2. 从 Palette 拖入 **VerticalBox** 作为根控件；
3. 名称可保持默认，或改为 `RootBox`。

### 顶部工具栏

根 VerticalBox 下添加一个 **HorizontalBox**，命名 `ToolBarBox`，从左到右：

```text
[BtnNew] [BtnLoad] [BtnSave] [BtnPreview] [BtnRefresh] | SkillID: [EditSkillID] 名称: [EditSkillName] 文件: [EditFileName]
```

操作要点：

1. 依次添加 Button，命名为 `BtnNew` / `BtnLoad` / `BtnSave` / `BtnPreview` / `BtnRefresh`，子 TextBlock 文本分别为“新建”“加载”“保存”“预览”“刷新原子”；
2. 添加 `EditSkillID`（EditableTextBox），Hint Text 设为 `SkillID`；
3. 添加 `EditSkillName`，Hint Text 设为“技能名称”；
4. 添加 `EditFileName`，Hint Text 设为“文件名.json”。

### 主内容区

根 VerticalBox 下再添加一个 **HorizontalBox**，命名 `MainContentBox`，填充剩余空间：

```text
┌──────────────────┬──────────────────────┬──────────────────┐
│ ScrollAtomList   │ ScrollTimeline       │ ScrollDetail     │
│ 左，宽 200px     │ 中，自动填充          │ 右，宽 280px     │
└──────────────────┴──────────────────────┴──────────────────┘
```

1. 添加左侧 **ScrollBox**，命名 `ScrollAtomList`，Details 面板设置 **Size X = 200**；
2. 添加中间 **ScrollBox**，命名 `ScrollTimeline`，不设固定宽度，自动填充；
3. 添加右侧 **ScrollBox**，命名 `ScrollDetail`，设置 **Size X = 280**。

### 底部状态栏

根 VerticalBox 下添加一个 **HorizontalBox**，命名 `StatusBarBox`：

```text
[TxtFileName]                                [TxtStatus]
```

1. 添加 TextBlock，命名 `TxtFileName`，文本设为 `(未保存)`；
2. 中间加 **Spacer** 填充空白；
3. 添加 TextBlock，命名 `TxtStatus`，文本设为“就绪”。

### 完成后的控件树

```text
EUW_SkillTimeline (EditorUtilityWidget → UnLuaInterface)
├── RootBox (VerticalBox)
│   ├── ToolBarBox (HorizontalBox)
│   │   ├── BtnNew / BtnLoad / BtnSave / BtnPreview / BtnRefresh
│   │   ├── EditSkillID / EditSkillName / EditFileName
│   ├── MainContentBox (HorizontalBox, Size To Content)
│   │   ├── ScrollAtomList (ScrollBox, Width=200)
│   │   ├── ScrollTimeline (ScrollBox, Fill)
│   │   └── ScrollDetail (ScrollBox, Width=280)
│   └── StatusBarBox (HorizontalBox)
│       ├── TxtFileName (TextBlock)
│       ├── Spacer
│       └── TxtStatus (TextBlock)
```

### 外观建议

- 将 `EUW_SkillTimeline` 设为 **Auto Size**，获得合适的默认窗口大小；
- 最小窗口建议 Width 900、Height 550；
- 背景色建议深灰 `#2D2D2D`，便于区分轨道颜色。

## 打开方式

| 方式 | 操作 |
|---|---|
| Content Browser 右键（推荐） | 右键 `EUW_SkillTimeline` → **Run Editor Utility Widget** |
| UE 菜单栏 | 顶部 **Tools** → **Editor Utility Widgets**（取决于 UE 版本） |
| 自动化脚本 | 在 Level Blueprint 或其他脚本中调用 `RunEditorUtilityWidget` |

## 测试验证流程

1. **打开编辑器**：Content Browser 右键 → Run Editor Utility Widget。
2. **加载示例配置**：在 `EditFileName` 输入 `Skill_1020001.json`，点 **[加载]**；确认中间面板出现 3 条轨道（动画、施法特效、判定检测），点击事件卡片后右侧出现参数面板。
3. **编辑测试**：点击左侧原子库中的原子（如“播放动画”）→ 点轨道旁 **[+添加事件]** → 在右侧修改参数 → 点 **[保存]**。
4. **运行时测试**：

   ```text
   empty_battle
   spawn_battle_unit enemy 10001 3
   skill_import_json Skill_1020001.json
   ```

   观察领主是否正确播放动画、特效与伤害判定。

5. **编辑器预览**：编辑器与 PIE 同时运行时，可直接点编辑器中的 **[预览]** 调用 GM 命令。

### 相关 GM 命令

| 命令 | 作用 |
|---|---|
| `skill_export_json pb.res.SkillTimeline.Test_1020001` | 把已有 Lua Timeline 配置导出为 JSON |
| `skill_import_json Skill_1020001.json` | 从 JSON 加载技能并让领主释放 |
| `skill_list_json` | 列出 `Content/Script/pb/res/SkillTimeline/` 下所有 JSON |
| `skill_delete_json Skill_1020001.json` | 删除 JSON |
| `cast_skill pb.res.SkillTimeline.Test_1020001` | 从 Lua 配置直接释放（开发期用） |

## 扩展新的表现原子

### 创建原子类

在 `Battle/SkillAtoms/` 下新建 Lua 文件：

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

function MyAtom:OnEnter() end
function MyAtom:OnExit() end

return MyAtom
```

### 注册原子

在 `Battle/SkillEditorBridge.lua` 的 `knownAtoms` 列表中加入类名：

```lua
local knownAtoms = {
    "PlayAnimAtom",
    "SpawnAttachedVFXAtom",
    "SpawnProjectileAtom",
    "CollisionDetectAtom",
    "MyAtom",  -- 新增
}
```

### 刷新编辑器

点击编辑器的 **[刷新原子]**，新原子出现在左侧原子库。

## 踩坑排查

| 现象 | 排查方向 |
|---|---|
| 打开 EUW 后界面空白 / Lua 没运行 | 确认实现了 `UnLuaInterface`；`GetModuleName` 返回 `EditorUtils.EUW_SkillTimeline`；Lua 文件存在且语法正确；在脚本开头加 `print("EUW Loaded")` 验证；查看 Output Log |
| 点按钮没反应 | 控件名与 `self.BtnNew` 等完全一致（大小写敏感）；按钮未被遮挡；`Is Enabled` 为 true；Lua 中加 nil 检查 |
| 原子库为空 | 点 **[刷新原子]**；确认 `Battle/SkillAtoms/` 文件存在；检查 `GetMeta()` 返回值；查看 `SkillEditorBridge` 扫描警告 |
| 属性面板参数类型不对 | 检查 `GetMeta().Params` 的 `Type`；支持 `Float` / `Int` / `Bool` / `String` / `AssetPath` / `Vector3D`；检查 `Default` 与类型匹配 |
| 保存 JSON 失败 | 确认 `Content/Script/pb/res/SkillTimeline/` 存在；确认编辑器有写权限；检查文件名非法字符；必要时手动建目录 |
| `skill_import_json` 报文件不存在 | 先用 `skill_list_json` 确认；检查 `.json` 后缀与拼写；路径相对 `Content/Script/pb/res/SkillTimeline/` |
| 编辑状态下 `GetWorld` 返回 nil | EUW 在编辑器中运行时没有 Game World 上下文，属正常现象；编辑器只负责编辑/保存，运行时用 PIE/游戏 + GM 命令验证 |

最后一条是 EUW 的固有限制：`_GDC.BattleManager` 等运行时对象在纯编辑状态下可能不可用。推荐“两个窗口同时开”：编辑器编辑保存，PIE/游戏中用 GM 命令释放技能。

## 检查清单

- [ ] `EUW_SkillTimeline` 是否创建在 `/Game/EditorUtils/`，父类为 `EditorUtilityWidget`？
- [ ] 是否实现 `UnLuaInterface`，`GetModuleName` 是否返回 `EditorUtils.EUW_SkillTimeline`？
- [ ] 所有控件是否按表命名，大小写完全一致？
- [ ] 三栏布局宽度是否为 200 / 自适应 / 280，底部是否有文件名与状态栏？
- [ ] UnLua 图标是否变蓝，`Create Lua Template` 是否能找到脚本？
- [ ] 原子类是否实现 `GetMeta()`，并加入 `SkillEditorBridge.knownAtoms`？
- [ ] 保存目录 `Content/Script/pb/res/SkillTimeline/` 是否存在？
- [ ] 是否用 PIE/游戏 + `skill_import_json` 验证过实际释放？

## 相关章节

- [11.4 技能编辑器设计方案](04-技能编辑器设计方案.md)：JSON 结构、原子协议、运行时播放器与分步计划。
- [11.2 GM命令系统与扩展](02-GM命令系统与扩展.md)：`skill_*` 命令如何注册与扩展。
- [战斗测试GM与调试](../05-战斗系统/12-战斗测试GM与调试.md)：`empty_battle`、`spawn_battle_unit` 等战斗测试命令。
- 第5章 战斗系统：技能释放、动画与命中判定的运行时上下文。

## 来源

- `SkillEditor_EUW_Blueprint_Guide.md`（1. 系统架构；2. 准备工作；3. 创建 EUW；4. UnLua 绑定；5. 控件清单；6. UMG 布局步骤；7. 打开方式；8. 测试验证；9. GM 命令；10. 常见问题；附录 A 添加原子）

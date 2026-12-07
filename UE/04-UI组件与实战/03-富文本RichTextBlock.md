# 4.3 富文本 RichTextBlock

> 用“标签名即样式表行名”的机制，在一段文本内混排颜色、字号、字重、描边和图标，统一由 `/Game/UI/Common/SubWindow/DT_RichTextStyle` 驱动。

## 背景

普通 `Text Block` 整段只能有一种样式。战斗播报、物品描述、系统提示、聊天等场景经常需要“同一段文字里局部变红、局部变绿、局部加粗”，甚至插入小图标。`Rich Text Block` 用标签标记局部样式：

```text
普通文字 <Red>红色文字</> 恢复普通 <Green>绿色</>
```

标签名不是写死在控件里的枚举，而是对应 `Data Table` 的行名。引擎解析文本时按行名查表，命中行则应用该行的 `Text Style`。这带来两个直接结果：

- 美术新增一种颜色只需要在数据表加一行，所有界面共享。
- 标签写错、表没指定、控件类型不对时，引擎不会报错，而是把整段原始文本连同标签一起显示。

## 核心原理

```mermaid
flowchart LR
    A[含标签的文本] --> B[Rich Text Block 解析]
    B -->|标签名| C[DT_RichTextStyle 按行名查找]
    C -->|命中| D[应用该行 Text Style]
    C -->|未命中| E[整段原文显示<br/>标签不解析]
    B -->|无标签文本| F[使用 Default 行]
    F --> D
```

三个前提缺一不可：

1. 控件必须是 `Rich Text Block`，普通 `Text Block` 不解析标签。
2. 控件的 **Text Style Set** 必须指定样式表。
3. 标签名必须与数据表行名完全一致，区分大小写。

### 项目资源

| 资源 | 路径 |
|---|---|
| 默认样式表 | `Content/UI/Common/SubWindow/DT_RichTextStyle.uasset` |
| 行结构 | **Rich Text Style Row** |
| 测试示例 | `Content/Script/System/UI/Common/SubWindow/UI_YourBusinessView.lua` |

样式表内置行：

| 行名（标签名） | 用途 |
|---|---|
| `Default` | 必须存在，所有未加标签文本的默认样式 |
| `Red` | 红色强调：警告、不足、下降 |
| `Green` | 绿色强调：增益、达标、上升 |

新增品质色、字号档时，先在本表追加，不要各界面自建样式表，避免同一颜色多处定义。

## 美术配置

### 新增或修改样式行

以新增品质紫 `Purple` 为例：

1. 在内容浏览器双击打开 `DT_RichTextStyle`。
2. 右键已有行（如 `Red`）→ **Duplicate**，复制一行，避免逐项手填。
3. 把 **Row Name** 改为 `Purple`。该名称区分大小写，就是文本里要写的标签名。
4. 展开 **Text Style**，只改需要差异的字段：
   - **Color and Opacity**：文字颜色与透明度。
   - **Font → Size**：字号。
   - **Font → Typeface Font Name**：字重，如 Regular / Bold。
   - **Shadow Color and Opacity / Shadow Offset**：投影。
   - **Outline Settings**：描边。
5. `Ctrl+S` 保存资产。

修改现有颜色时，直接调整对应行的 **Text Style → Color and Opacity**，所有使用该标签的界面即时全局生效，无需逐个界面改。

命名规范：

- 语义化，见名知意：`Red`、`Green`、`Gold`、`Quality_Epic`、`Title`。
- 首字母大写，不使用中文和空格。
- 改完色值后把行名同步给开发同学。

### 在 UMG 中配置控件

1. 打开 Widget Blueprint。
2. 在 Palette 搜索 `Rich Text Block` 并拖入画布。
3. 确认 Details 面板显示的是 **Rich Text Block (Self)**，不是 Text Block。
4. 找到 **Text Style Set** 属性，选择 `/Game/UI/Common/SubWindow/DT_RichTextStyle`。
5. 指定后，**Content → Text** 下方会多出控件，默认样式即时可见。
6. 在 **Content → Text** 输入验证文本：

```text
普通文字 <Red>红色</> <Green>绿色</> 嵌套<Red>红<Green>绿中红</>回红</>
```

7. 预览正常后替换为真实文案。

`Text Style Set` 留空时标签解析失效，`<Red>xxx</>` 会整段原样显示。这是美术配置时最容易踩的坑。

## 用法

### UMG 静态文本

静态文案直接写在 **Content → Text** 中，设计器实时预览。控件类型、样式表、行名、结束标签四项确认无误即可。

### Lua 动态设置

与 `TextBlock` 一样调用 `SetText`，标签直接写在字符串里：

```lua
-- 静态混排
self.RichTextBlock_Show:SetText("<Red>警告</>：热能不足")

-- 动态拼数值
local text = string.format(
    "热能 <Green>+%d</> / 负载 <Red>-%d%%</>",
    gain, lossPct
)
self.RichTextBlock_Show:SetText(text)

-- FText 来源直接透传，不要先 tostring
local ftext = self.EditableText:GetText()
self.RichTextBlock_Show:SetText(ftext)
```

项目中的测试示例 `UI_YourBusinessView.lua` 演示了完整链路：输入框输入带标签文本 → 点击按钮 → 更新 RichTextBlock。

### 标签语法

| 语法 | 说明 |
|---|---|
| `<Red>文本</>` | 应用 `Red` 行样式，`</>` 关闭最近打开的标签 |
| `<Green>绿<Red>绿中红</>回绿</>` | 支持嵌套，`</>` 逐个关闭 |
| `&lt;` `&gt;` `&amp;` `&quot;` | 转义序列，用于显示字面 `<` `>` `&` `"` |

注意：

- 标签名区分大小写，`<red>` 与 `<Red>` 是两个标签。
- 结束标签是 `</>`。写成 `<\>` 会被当成名为 `\` 的开始标签，导致解析错乱。
- 标签不能跨段交错。`<Red>a<Green>b</>c</>` 合法；不存在 `<Red></Green>` 这种写法。

### 内嵌图片

1. 新建 Data Table，Row Structure 选 **Rich Image Row**，每行配置一张图的 **Brush**。
2. 新建蓝图，父类选 **Rich Text Block Image Decorator**，将其 **Image Set** 设为该表。
3. 在 RichTextBlock 的 **Details → Decorators** 数组中添加该装饰器实例。
4. 文本中使用 `<img id="行名"/>`。

### 自定义装饰器

超链接、特殊排版等需求可由 C++ 继承 `URichTextBlockDecorator`，重写 `CreateTextRun`，再加入 RichTextBlock 的 **Decorator Classes**。项目当前没有此需求，需要时由客户端程序评估。

## 踩坑与排查

| 现象 | 根因 | 处理 |
|---|---|---|
| `<Red>hello</>` 原样显示，文字仍是默认色 | 控件是普通 Text Block | 换成 Rich Text Block |
| 同上 | 控件未指定 Text Style Set | 指定 `DT_RichTextStyle` |
| 同上 | 样式表没有 `Red` 行，或大小写不一致 | 补行或改正标签名 |
| 文字显示紫色/品红或方块乱码 | 样式表没配、行结构选错、字体资产丢失；方块为字体缺字形 | 检查 Text Style Set、Font，查看 Output Log warning |
| Output Log 报 Row Structure 相关 warning | 数据表结构选错 | 必须选 **Rich Text Style Row**，重建数据表 |
| 不加标签的文字没有样式 | 样式表缺 `Default` 行 | 补一行 `Default` |
| `</>` 之后颜色没恢复 | 写成了 `<\>`，或标签未成对关闭 | 改为 `</>`，检查嵌套 |
| 文本里要显示字面 `<` | 未转义 | 写 `&lt;` |
| Lua 拼的字符串没效果 | 传入的不是含标签原始字符串，或 FText 被 `tostring` | 直接传原始字符串；FText 用 `GetText()` 透传 |

排查顺序按概率：

1. 控件类型是否为 Rich Text Block。
2. Text Style Set 是否指定。
3. 样式表是否有对应行，拼写与大小写是否一致。
4. 结束标签是否写成 `</>`。
5. 字体资产是否包含所需字形。

## 检查清单

- [ ] 控件类型是 **Rich Text Block**，不是 Text Block。
- [ ] **Text Style Set** 已指定 `DT_RichTextStyle`。
- [ ] 数据表行结构为 **Rich Text Style Row**。
- [ ] 样式表存在 `Default` 行。
- [ ] 标签名与数据表行名完全一致，区分大小写。
- [ ] 所有开始标签都有 `</>` 关闭，嵌套没有交错。
- [ ] 需要显示字面 `<`、`>`、`&`、`"` 时已使用转义。
- [ ] Lua 传入的是含标签原始字符串，FText 未被 `tostring`。
- [ ] 新增样式统一加在 `DT_RichTextStyle`，没有各界面自建表。
- [ ] 设计器预览与运行结果一致。

## 相关章节

- [Slate 与 UMG 框架总览](../03-UMG与Slate基础/01-Slate与UMG框架总览.md)
- [Widget 生命周期与切场景管理](../03-UMG与Slate基础/02-Widget生命周期与切场景管理.md)
- [4.1 列表与滚动列框架](01-列表与滚动列框架.md)
- [4.2 滚动数字组件](02-滚动数字组件.md)
- [4.4 SimpleMeshWidget 架构与 RenderOpacity](04-SimpleMeshWidget架构与RenderOpacity.md)

## 来源

- `Projs/GoldenCity/doc/UI_UMG/富文本RichTextBlock配置与使用指南.md`
  - 1. 什么是富文本（标签名即行名、静默回退）
  - 2. 项目资源位置（样式表路径、行结构、内置行）
  - 3. 美术篇：新增/修改颜色样式（Duplicate、Row Name、Text Style 字段、命名规范）
  - 4. 美术篇：控件配置流程（Text Style Set、预览文本、自查清单）
  - 5. 开发篇：UMG 中使用
  - 6. 开发篇：UnLua 中使用（`SetText`、`string.format`、FText 透传）
  - 7. 标签语法参考（嵌套、转义、结束标签）
  - 8. 进阶：内嵌图片与自定义装饰器
  - 9. 常见问题 FAQ（Q1-Q7）

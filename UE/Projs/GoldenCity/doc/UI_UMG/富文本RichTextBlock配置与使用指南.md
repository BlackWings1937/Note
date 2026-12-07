# 富文本(RichTextBlock)配置与使用指南

> 适用于需要**一段文本内混排多种颜色/字号**的场景:战斗播报、物品描述、系统提示、聊天等。
> 项目统一样式表:`/Game/UI/Common/SubWindow/DT_RichTextStyle`

---

## 目录

1. [什么是富文本](#1-什么是富文本)
2. [项目资源位置](#2-项目资源位置)
3. [美术同学篇 — 新增/修改颜色样式](#3-美术同学篇--新增修改颜色样式)
4. [美术同学篇 — 用 DT_RichTextStyle 配置 Rich Text Block 控件](#4-美术同学篇--用-dt_richtextstyle-配置-rich-text-block-控件)
5. [开发同学篇 — UMG 中使用](#5-开发同学篇--umg-中使用)
6. [开发同学篇 — UnLua 中使用](#6-开发同学篇--unlua-中使用)
7. [标签语法参考](#7-标签语法参考)
8. [进阶:内嵌图片与自定义装饰器](#8-进阶内嵌图片与自定义装饰器)
9. [常见问题(FAQ)](#9-常见问题faq)

---

## 1. 什么是富文本

普通 `Text Block` 只能整段一种样式;`Rich Text Block` 支持用标签标记局部样式:

```
普通文字 <Red>红色文字</> 恢复普通 <Green>绿色</>
```

标签名对应**样式数据表(Data Table)里的行名**,引擎解析文本时按行名查表应用样式。

⚠️ 核心机制:**找不到样式名时,引擎不会报错,而是把整段原始文本(含标签)原样显示**。所以"标签变成乱码/原文输出"基本都意味着:控件类型不对、样式表没配、或行名不匹配。

---

## 2. 项目资源位置

| 资源 | 路径 |
|---|---|
| 默认样式表 | `Content/UI/Common/SubWindow/DT_RichTextStyle.uasset`(行结构 = **Rich Text Style Row**) |
| 测试示例 | `Content/Script/System/UI/Common/SubWindow/UI_YourBusinessView.lua` |

样式表当前内置行:

| 行名(标签名) | 用途 |
|---|---|
| `Default` | **必须存在**,所有未加标签文本的默认样式 |
| `Red` | 红色强调(警告、不足、下降等) |
| `Green` | 绿色强调(增益、达标、上升等) |

> 新增品质色、字号档等样式时,请先在本表追加,不要各界面自建样式表,避免同一颜色多处定义。

---

## 3. 美术同学篇 — 新增/修改颜色样式

在内容浏览器中双击打开 `DT_RichTextStyle`,以下操作均在数据表编辑器内完成(英文版编辑器):

### 新增一个样式(以品质紫 `Purple` 为例)

1. 右键已有行(如 `Red`)→ **Duplicate**,复制出一行(避免逐项手填)
2. 把新行的 **Row Name** 改为 `Purple`(**区分大小写**,这就是文本里要写的标签名)
3. 展开该行的 **Text Style**,只改需要差异的字段:
   - **Color and Opacity** — 文字颜色(带透明度)
   - **Font → Size** — 字号
   - **Font → Typeface Font Name** — 字重(如 Regular / Bold,取决于字体资产)
   - **Shadow Color and Opacity / Shadow Offset** — 投影
   - **Outline Settings** — 描边
4. **Ctrl+S** 保存资产

### 修改现有颜色

直接展开对应行的 **Text Style → Color and Opacity** 调整即可,所有使用该标签的界面**即时全局生效**,无需逐个界面修改。

### 命名规范

- 语义化命名,见名知意:`Red` / `Green` / `Gold` / `Quality_Epic` / `Title`
- 首字母大写,不使用中文、空格
- 改完色值后告知相关开发同学行名,或在群里同步新增的标签名

---

## 4. 美术同学篇 — 用 DT_RichTextStyle 配置 Rich Text Block 控件

美术通常在 UMG 里做界面、预览效果。这里讲完整链路:建一个 Rich Text Block 控件 → 指定样式表 → 写带标签文本验证效果。

### Step 1 — 拖入富文本控件

1. 打开你的 Widget Blueprint
2. 左侧 Palette 搜索 `Rich Text Block`,拖入画布
   - ⚠️ 注意别拖成 `Text Block`——只有 Rich Text Block 才解析 `<标签>` 语法,Text Block 会原样显示
3. 选中它,右侧 Details 面板确认它显示的是 **Rich Text Block (Self)** 而不是 Text Block

### Step 2 — 指定样式表(关键)

1. 在 Details 面板找到 **Text Style Set** 属性
2. 点下拉箭头,选 `/Game/UI/Common/SubWindow/DT_RichTextStyle`
3. 选好后 **Content → Text** 下方会多出控件,默认样式即时可见

> 如果 **Text Style Set** 留空,标签解析失效,`<Red>xxx</>` 会整段原样显示。这是美术配置时最容易踩的坑。

### Step 3 — 写带标签的文本预览

在 Details → **Content → Text** 里输入验证文本:

```
普通文字 <Red>红色</> <Green>绿色</> 嵌套<Red>红<Green>绿中红</>回红</>
```

- 标签名 = 数据表行名(见 [第 2 节](#2-项目资源位置)),**区分大小写**
- 结束标签是 `</>`(正斜杠),不是 `<\>`
- 预览正常后,把这段文本按界面需求替换为真实文案

### Step 4 — 配置自查清单

- [ ] 控件类型是 **Rich Text Block**(不是 Text Block)
- [ ] **Text Style Set** 已指定 `DT_RichTextStyle`
- [ ] 标签名与数据表行名完全一致(区分大小写)
- [ ] 结束标签是 `</>`(正斜杠)
- [ ] 设计器预览颜色正常(若无变化,见 [FAQ 第 9 节](#9-常见问题faq))

> 静态写死的富文本也可由开发在 Lua 里动态设置,美术只需要把控件和样式表配好,标签语法保持一致即可。

---

## 5. 开发同学篇 — UMG 中使用

1. 从 Palette 拖入 **Rich Text Block**(⚠️ 不是 Text Block)
2. 选中控件,Details 面板 → **Text Style Set** → 指定 `/Game/UI/Common/SubWindow/DT_RichTextStyle`
3. 静态文本直接写在 **Content → Text** 里即可,设计器会实时预览效果

检查清单:

- [ ] 控件类型是 Rich Text Block
- [ ] Text Style Set 已指定且行结构是 Rich Text Style Row
- [ ] 标签名与数据表行名**完全一致(区分大小写)**
- [ ] 结束标签是 `</>`(正斜杠)

---

## 6. 开发同学篇 — UnLua 中使用

与 TextBlock 一样调 `SetText`,标签直接写在字符串里:

```lua
-- 静态混排
self.RichTextBlock_Show:SetText("<Red>警告</>:热能不足")

-- 动态拼数值
local text = string.format("热能 <Green>+%d</> / 负载 <Red>-%d%%</>", gain, lossPct)
self.RichTextBlock_Show:SetText(text)

-- FText 来源(配置表/本地化/输入框)直接透传,不要先 tostring
local ftext = self.EditableText:GetText()
self.RichTextBlock_Show:SetText(ftext)
```

完整可运行的测试示例见 [UI_YourBusinessView.lua](GoldenCity/Content/Script/System/UI/Common/SubWindow/UI_YourBusinessView.lua):输入框输入带标签文本 → 点击按钮 → 更新 RichTextBlock。

---

## 7. 标签语法参考

| 语法 | 说明 |
|---|---|
| `<Red>文本</>` | 应用 `Red` 行样式,`</>` 关闭最近打开的标签 |
| `<Green>绿<Red>绿中红</>回绿</>` | 支持嵌套,`</>` 逐个关闭 |
| `&lt;` `&gt;` `&amp;` `&quot;` | 转义序列:需要显示字面 `<` `>` `&` `"` 时使用 |

注意:

- 标签名**区分大小写**,`<red>` 和 `<Red>` 是两个标签
- 结束标签是 `</>`,写成 `<\>`(反斜杠)会被当成一个名为 `\` 的开始标签,导致解析错乱
- 标签不能跨段交错(`<Red>a<Green>b</>c</>` 合法;不存在 `<Red></Green>` 这种写法)

---

## 8. 进阶:内嵌图片与自定义装饰器

### 内嵌图片(图标混排)

1. 新建 Data Table,Row Structure 选 **Rich Image Row**,每行配置一张图的 **Brush**
2. 新建蓝图,父类选 **Rich Text Block Image Decorator**,设置其 **Image Set** 为该表
3. RichTextBlock 的 **Details → Decorators** 数组中添加该装饰器实例
4. 文本中使用:`<img id="行名"/>`

### 自定义装饰器(超链接、特殊排版)

C++ 继承 `URichTextBlockDecorator` 重写 `CreateTextRun`,加进 RichTextBlock 的 **Decorator Classes**。目前项目暂无此需求,需要时联系客户端程序评估。

---

## 9. 常见问题(FAQ)

**Q1:输入 `<Red>hello</>` 后标签原样显示,文字还是默认色?**
三个排查方向,按概率排序:
1. 控件是普通 **Text Block**,不是 Rich Text Block
2. Rich Text Block 的 **Text Style Set** 没有指定样式表
3. 样式表里没有名为 `Red` 的行(拼写/大小写不一致也算)

**Q2:文字显示紫色/品红或方块乱码?**
紫色(品红)是 UE 缺资源/默认回退的标志性颜色:通常是样式表没配、行结构选错、或字体资产丢失;方块乱码是当前字体缺少对应字形(如中文字形缺失)。先确认 Text Style Set 和 Font 设置,再查 Output Log 里的 warning。

**Q3:Output Log 报 Row Structure 相关 warning?**
数据表建错了结构,必须选 **Rich Text Style Row**,重建数据表。

**Q4:不加标签的文字没有样式?**
样式表缺少名为 `Default` 的行,补一行 `Default` 作为默认样式。

**Q5:`</>` 之后的文字颜色没恢复?**
检查是否把 `</>` 写成了 `<\>`;或标签没有成对关闭。

**Q6:文本里需要显示字面 `<`?**
写 `&lt;`,例如 `a &lt; b`。

**Q7:Lua 里拼的字符串没效果?**
确认 `SetText` 传入的是包含标签的原始字符串;若来源是 FText,用 `GetText()` 直接透传,不要 `tostring` 转换。

---

*维护:客户端 UI 组 · 样式表变更请在组内同步*

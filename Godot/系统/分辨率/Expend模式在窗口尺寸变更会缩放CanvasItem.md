# 主窗口 ContentScale 导致拖拽后内容缩放 填坑笔记

## 现象

单窗口透明桌宠架构下，自适应面板布局系统（`GameLevelUIManager.RelayoutAndAdapt()`）
会根据内容包围盒动态修改主窗口 `Size`。运行时出现两类异常：

1. **拖拽宠物松手后，整体窗口（宠物 + 已有面板 + 测试按钮）突然缩小。**
   断点观察 `_mainWindow.ContentScaleFactor`（简称 `csf`）为 `1`。

2. **增加新面板后，窗口变大，但里面的宠物、已有面板、按钮也跟着被放大。**

排查发现：`csf == 1` 不代表“画布没有被缩放”。

---

## 根因

### 1. ContentScaleFactor ≠ 最终画布变换比例

`Window.ContentScaleFactor` 只是用户设置的**额外**内容缩放系数，并非 CanvasItem 到屏幕的最终变换比例。

最终显示比例由以下因素共同决定：

| 因素 | 说明 |
|------|------|
| `ContentScaleMode` | `Disabled` / `CanvasItems` / `Viewport` |
| `ContentScaleAspect` | `Ignore` / `Keep` / `KeepWidth` / `KeepHeight` / `Expand` |
| `ContentScaleSize` | 显式基准尺寸（未设置时用项目设计分辨率） |
| `ContentScaleFactor` | 额外缩放系数（断点看到的 `csf`） |
| **当前 OS 窗口实际尺寸** | 运行时动态变化 |
| **项目设计分辨率** | `window/size/viewport_width × viewport_height` |

本项目 `project.godot` 配置：

```ini
[display]
window/size/viewport_width=800
window/size/viewport_height=1000
window/stretch/mode="canvas_items"
window/stretch/aspect="expand"
```

即主窗口默认启用 `CanvasItems + Expand`，基准画布为 `800 × 1000`。

### 2. 布局系统动态修改窗口尺寸触发自动缩放

`RelayoutAndAdapt()` 在拖拽松手后调用，会直接改写：

```csharp
_mainWindow.Size = new Vector2I(winW, winH);
_mainWindow.Position = new Vector2I(winX, winY);
```

当没有面板时，走兜底分支，宠物矩形固定为 `400 × 320`，于是主窗口从
`800 × 1000` 缩到约 `400 × 320`。Godot 按 `expand` 模式自动缩放画布：

\[
s = \min(400/800,\ 320/1000) = 0.32
\]

→ 全部内容瞬间变成约 32%。

增加面板后 `totalBbox` 变大 → 窗口变大 → 缩放比例回升 → 所有内容跟着放大。

### 3. 为什么是“显示比例变化”而非“节点 Scale 变化”

布局代码全程没有修改任何节点的 `Scale`。变化的是**根视口的内容缩放比例**，
即 Godot 在渲染前对整个 CanvasItem 树施加的统一变换。

---

## 调用链

```
拖拽松手 (DesktopPet._Input)
  └─ TryFireDragEnded()  派发 GameEvent
       └─ MainCityGameMode.OnPetDragEnded
            └─ LevelUIManager.RelayoutAndAdapt()
                 ├─ GetAnchorScreenRect(csf)   // 兜底分支 → 400×320
                 ├─ ComputeLayout(...)         // 无面板时 totalBbox = petRect
                 └─ _mainWindow.Size = ...     // 窗口缩到 400×320
                      └─ Godot CanvasItems+Expand 自动缩放画布 → 内容变小
```

---

## 修复方案

### 核心思路

布局系统使用的是“屏幕像素坐标”，设计目标是：

- 窗口变大时，只增加透明画布面积；
- 宠物尺寸不变；
- 已有面板尺寸不变；
- 新面板按自身像素尺寸排列。

因此**主窗口不应使用 CanvasItems 自动缩放**。

### 实施

在 `GameLevelUIManager.InitLayout()` 中针对主窗口禁用内容缩放：

```csharp
public void InitLayout(Window mainWindow, Node2D anchor)
{
    _mainWindow = mainWindow;
    _anchor = anchor;
    _panelHost = anchor?.GetParent();

    // 关键：禁用主窗口的内容缩放（CanvasItems 自动缩放）。
    _mainWindow.ContentScaleMode = Window.ContentScaleModeEnum.Disabled;
    _mainWindow.ContentScaleFactor = 1.0f;
}
```

### 为什么不在 project.godot 全局改

全局修改 `window/stretch/mode` 会影响登录界面或其他可能依赖分辨率拉伸的场景。
只在 `InitLayout()` 中针对主窗口禁用更安全、范围可控。

### 修复后效果

- OS 窗口尺寸仍随布局动态变化（贴合内容包围盒）；
- 内部 CanvasItem 显示尺寸不再被缩放：
  - `400 × 320` 的宠物始终显示为 `400 × 320`；
  - `220 × 160` 的面板始终显示为 `220 × 160`；
- 增加面板只会扩大透明 OS 窗口范围，不会放大已有内容。

---

## 验证清单

修复后应逐项验证：

1. **无面板拖拽松手**：窗口范围变小，但宠物显示尺寸不变。
2. **增加面板**：OS 窗口范围变大，宠物和已有面板显示尺寸不变。
3. **关闭面板**：OS 窗口范围缩小，剩余内容显示尺寸不变。

---

## 相关概念速查

### Godot 三种 ContentScaleMode

| 模式 | 行为 |
|------|------|
| `Disabled` | 不做内容缩放，画布 1:1 映射到窗口像素 |
| `CanvasItems` | 缩放 CanvasItem 树（节点逻辑坐标不变，渲染缩放） |
| `Viewport` | 缩放整个视口缓冲（先渲染到基准分辨率再拉伸） |

### Expand aspect

`expand` 表示画布可以同时向宽、高两个方向扩展以填满窗口，
缩放比例取 `min(widthRatio, heightRatio)`，保证内容不被裁剪但会留白/缩放。

---

## 关联文件

- `scripts/Framework/Level/GameLevelUIManager.cs` — `InitLayout()` / `RelayoutAndAdapt()`
- `scripts/GameLevels/MainCity/MainCityGameMode.cs` — `OnPetDragEnded`
- `scripts/DesktopPet.cs` — `TryFireDragEnded()`
- `project.godot` — `[display]` 配置
- `doc/单窗口自适应面板布局系统使用指南.md`
- `doc/窗口分辨率.md`

---

## 后续待排查项（与本坑独立）

`GetAnchorScreenRect()` 中 `if (_anchor is Sprite2D sprite && sprite.Texture != null)`
当前走的是兜底分支（`400 × 320` 固定尺寸）。即使不是本缩放坑的根因，
后续也应单独排查：

1. `_anchor is Sprite2D` 是否为真；
2. `sprite.Texture != null` 是否为真；
3. `_anchor.GetPath()` 是否确实是 `/root/GameRoot/Sprite2D`；
4. `_anchor.GetClass()` 与 `_anchor.GetType().FullName` 分别是什么。

注意：即便成功进入 `Sprite2D` 分支，只要继续使用 `CanvasItems` 并动态修改
主窗口尺寸，内容仍会被缩放。所以必须先解决 `ContentScaleMode`。

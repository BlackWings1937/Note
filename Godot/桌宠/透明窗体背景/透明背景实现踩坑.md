# Godot 4 透明无边框窗口踩坑与修复笔记

本笔记详细记录了在 Godot 4.7 桌面应用（桌宠代理层）开发中，设置“无边框背景透明窗口”时遇到的黑色背景残留问题、诊断过程、修复方案以及相关的背景知识补充。

---

## 1. 问题现场与踩坑表现

### 1.1 期望效果
桌宠应用要求：
1. **无边框（Borderless）**：去除操作系统默认的窗口标题栏、最小化/最大化/关闭按钮以及边框。
2. **背景透明（Transparent）**：窗口背景完全透明，仅显示游戏场景中的角色或物体，不遮挡操作系统的桌面背景，支持鼠标穿透。

### 1.2 实际现象
在项目设置和代码中已经尝试开启了透明和无边框设置：
* 配置文件中已设置 `window/size/borderless=true` 和 `window/size/transparent=true`。
* `scripts/GameRoot.cs` 的 `_Ready()` 中写有动态初始化代码：
  ```csharp
  GetWindow().Transparent = true; 
  GetTree().Root.TransparentBg = true;
  ```
* 运行时，游戏窗口确实去除了边框，但依然呈现**大面积的黑色背景**，而非完全透明的桌面穿透。

---

## 2. 诊断过程与核心原因

通过对项目文件 `project.godot`、主场景 `scenes/MainScene.tscn` 以及入口代码 `scripts/GameRoot.cs` 的深度对比诊断，找出了导致黑色背景残留的**两个核心原因**：

### 原因一：项目配置（`project.godot`）缺失关键选项
在 Godot 4.x 中，仅设置 `window/size/transparent=true` 无法强制操作系统和渲染器渲染透明背景。缺失了以下两项底层支撑配置：
1. **未授权每像素透明（Per Pixel Transparency Allowed）**：
   * 缺少 `window/per_pixel_transparency/allowed=true`。
   * **影响**：如果操作系统不支持或不批准，窗口的 Alpha 通道在系统窗口管理器（如 Windows DWM）中会被直接丢弃，导致窗口底层被强制填充为实体黑色。
2. **未启用视口背景透明（Transparent Background Viewport）**：
   * 缺少 `rendering/viewport/transparent_background=true`（或简写为 `viewport/transparent_background=true`）。
   * **影响**：渲染器默认在绘制任何画面前，仍会使用默认的清屏颜色（Clear Color，通常为黑色/灰色）擦除画布。如果不开启此项，即便操作系统允许透明，Godot 渲染出来的底色依然是不透明的黑底。

### 原因二：主场景（`MainScene.tscn`）没有挂载脚本 `GameRoot.cs`
这是导致动态代码失效的“致命伤”：
* 在 `scenes/MainScene.tscn` 中，顶层节点 `GameRoot` 仅仅是一个裸的 `Node2D` 节点，没有绑定任何脚本：
  ```ini
  [node name="GameRoot" type="Node2D" unique_id=909355865]
  ```
* **影响**：由于场景未挂载脚本，导致 `GameRoot.cs` 里的 `_Ready()` 方法**在运行时根本没有被调用**，动态透明设置代码处于完全失效状态。

---

## 3. 修复方案

通过双管齐下的方式，同时从**静态配置**和**场景脚本绑定**两个维度修复了此问题：

### 步骤一：修正 `project.godot` 配置文件
打开 `project.godot`，在相应节中追加透明支持的底层授权：

1. 在 `[display]` 节下追加 `window/per_pixel_transparency/allowed=true`：
   ```ini
   [display]
   window/size/resizable=false
   window/size/borderless=true
   window/size/transparent=true
   window/per_pixel_transparency/allowed=true ; 开启每像素透明允许
   window/stretch/mode="viewport"
   window/stretch/aspect="expand"
   ```

2. 在 `[rendering]` 节下追加 `viewport/transparent_background=true`：
   ```ini
   [rendering]
   rendering_device/driver.windows="d3d12"
   renderer/rendering_method="gl_compatibility"
   renderer/rendering_method.mobile="gl_compatibility"
   viewport/transparent_background=true ; 开启视口背景透明
   ```

### 步骤二：为主场景挂载 `GameRoot.cs` 脚本
更新主场景文件 `scenes/MainScene.tscn`，添加脚本资源并将 `GameRoot` 节点与该脚本绑定：
```ini
[gd_scene load_steps=3 format=3 uid="uid://b4fop8ou76011"]

[ext_resource type="Script" path="res://scripts/GameRoot.cs" id="1_2ofre"]
[ext_resource type="Texture2D" uid="uid://dxx7hkgwaelqs" path="res://icon.svg" id="1_echbf"]

[node name="GameRoot" type="Node2D" unique_id=909355865]
script = ExtResource("1_2ofre") ; 正确挂载脚本

[node name="Sprite2D" type="Sprite2D" parent="." unique_id=723319360]
position = Vector2(101, 94)
texture = ExtResource("1_echbf")
```

### 步骤三：编写健壮的动态初始化代码
在 `scripts/GameRoot.cs` 中，通过以下代码进一步确保运行时双重生效：
```csharp
using Godot;

public partial class GameRoot : Node2D
{
    public override void _Ready()
    {
        // 动态强制窗口和视口背景透明
        GetWindow().Transparent = true;
        GetTree().Root.TransparentBg = true;
        
        GD.Print("GameRoot _Ready - Window transparency initialized!");
    }
}
```

---

## 4. 背景知识补充

为了在后续开发中彻底规避此类问题，我们需要深入理解 Godot 4.x 在窗口和画布渲染底层的设计逻辑。

### 4.1 窗口透明 vs 视口透明 (Window vs Viewport)
Godot 将透明划分为两个相互独立但又必须协同的层级：

1. **操作系统窗口透明 (OS Window Transparency)**：
   * **作用对象**：操作系统（Windows DWM / macOS Quartz / Linux X11/Wayland）管理的游戏窗口容器。
   * **配置项**：`window/size/transparent` 和 `window/per_pixel_transparency/allowed`。
   * **原理解析**：控制该窗口是否向操作系统申请 Alpha 通道缓冲区（如带透明的像素格式）。如果该项未被允许，操作系统窗口管理器就不会混合窗口下方的桌面画面，导致未绘制区域显示为强制的默认底色（通常为黑色）。

2. **视口/画布透明 (Viewport Background Transparency)**：
   * **作用对象**：Godot 渲染引擎内部的视口（Viewport）画布。
   * **配置项**：`rendering/viewport/transparent_background`。
   * **原理解析**：决定 Godot 在渲染每一帧画面前，如何处理“清屏（Clear）”动作。默认情况下，视口会用清屏颜色（Clear Color）填满整张画布；开启 `transparent_background` 后，视口背景会被清除为 Alpha=0 的完全透明色，从而暴露出操作系统底层的窗口。

> 💡 **总结公式**：`完美透明无边框窗口 = 操作系统底层通道开放 (Per Pixel Transparency) + Godot 内部画布底色清空 (Transparent Viewport) + 运行时脚本动态应用`。

### 4.2 Godot 3.x 与 Godot 4.x 的差异
如果你习惯了 Godot 3.x 的透明设置，在 Godot 4 中非常容易踩坑。
* **Godot 3.x**：通过 `display/window/size/transparent=true` 和 `display/window/per_pixel_transparency/allowed=true` 两个选项即可搞定大部分透明，视口背景透明通常不需要单独去 rendering 节配置，或者其默认行为更宽松。
* **Godot 4.x**：引入了全新的 Vulkan/D3D12/OpenGL 渲染管线，对渲染通道（Render Passes）的管理非常严格。视口（Viewport）的背景清除彻底归属于渲染器属性，因此**必须**显式在 `rendering` 配置节中开启 `viewport/transparent_background`，否则渲染管线首个 Pass 就会画出一个黑色的底色，覆盖掉原本透明的系统窗口。

### 4.3 平台与渲染驱动兼容性
* **Windows 平台**：在 Vulkan (Forward+/Mobile) 和 OpenGL (Compatibility) 下，每像素透明窗口支持度都很好，但强烈推荐在 Compatibility 模式下作为轻量桌宠的运行渲染器，可以大幅度减少 GPU 占用和内存开销。
* **无边框窗口的穿透与拖拽**：在实现透明无边框后，用户通常需要通过点击桌宠的实体部分来拖拽窗口。此时可以通过 C# 脚本重写 `_GuiInput` 捕获鼠标点击，并结合 `DisplayServer.WindowSetPosition` 动态移动窗口，即可实现完美的桌面挂件交互。

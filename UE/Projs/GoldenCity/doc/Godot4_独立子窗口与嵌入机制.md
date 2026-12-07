# Godot 4.x 独立子窗口与嵌入机制（桌宠多窗口开发笔记）

在桌面宠物、挂件或异形窗口工具开发中，经常需要从主程序中弹出一个大窗口（例如登录面板、设置面板、物品背包、聊天框等）。

然而，默认情况下在 Godot 4.x 中弹出的子 `Window` 节点常常会出现**无法显示、被截断或超出主窗口边界被直接裁剪**的问题。本篇笔记记录了该问题的成因、底层机制及完美的解决方案。

---

## 一、 现象与成因

### 1. 经典问题表现
主桌宠窗口大小为 `480x270`（通常贴在屏幕右下角）。当我们在代码中通过 `SubWinScene.Instantiate<Window>()` 实例化一个 `400x600` 的子窗口并调用 `Show()` 时：
* 子窗口的部分或全部画面消失。
* 一旦拖拽或定位超出主窗口的 `480x270` 区域，超出的部分直接被裁剪不见。
* 日志显示窗口已成功打开且坐标正确，但在物理屏幕上完全看不到它。

### 2. 底层机制：子窗口嵌入机制（Embed Subwindows）
在 Godot 4.x 中，出于跨平台和单视口兼容考虑，所有的 `Window` 节点默认都在主窗口（主 Viewport）内作为**虚拟伪窗口（Embedded Windows）**进行嵌入式渲染。

* **伪独立窗口**：嵌入模式下的子 `Window` 实质上只是主窗口内部的一个“UI 节点（类似 MDI 组件）”，它**不具备真实的操作系统任务栏图标和物理窗口句柄**。
* **物理边界剪裁**：因为其本质是由主 Viewport 负责绘制渲染的，所以它**绝对无法移出主窗口的物理大小边界**。一旦坐标偏离主窗口，超出的部分直接就会被 Viewport 的边界矩形裁剪掉（Clipping）。对于小尺寸的桌宠应用，这会导致子窗口瞬间“隐形”。

---

## 二、 解决方案

要解开这个限制，必须禁用 Godot 的子窗口嵌入，**迫使其向操作系统申请真正的、具备独立渲染通道的物理窗口**。

### 1. 静态禁用嵌入 (推荐)
在项目根目录的 `project.godot` 配置文件中的 `[display]` 节，追加以下配置：

```gdscript
[display]
window/subwindows/embed_subwindows=false
```

### 2. 动态代码双重保险
为了保证运行时 100% 生效，在主场景初始化的 `_Ready()` 方法中，将主窗口的 `GuiEmbedSubwindows` 属性强制设为 `false`：

```csharp
public override void _Ready()
{
    // 强制关闭子窗口嵌入，让子窗口成为真正的独立操作系统窗口
    GetWindow().GuiEmbedSubwindows = false;
}
```

---

## 三、 进阶背景知识

### 1. 独立窗口的联动机制 (`Transient`)
当禁用子窗口嵌入后，子窗口在操作系统中已经是一个完全独立的 `OS Window`（拥有独立的 Windows 窗口句柄和渲染通道）。但它们依然能通过 Godot 的 `Transient`（瞬态）机制与主窗口保持极佳的层级联动：
* **联动最小化**：只要在子窗口场景属性中启用了 `Transient`（瞬态），当主桌宠窗口最小化时，独立的子窗口也会**自动跟着最小化**。
* **层级遮罩**：子窗口会永远悬浮遮罩在主窗口的上方，不会不小心掉到桌宠屁股后面去。

### 2. 异形窗口防溢出与多显示器适配
真正的独立窗口可以在整个屏幕上任意定位，但由于桌宠通常贴在右下角，直接使用相对主窗口的固定右侧偏移（如 `Position = MainWindow.Position + Offset`）极易导致**窗口越界，飞到屏幕可视区域之外**。

在独立窗口中，需要利用 Godot 4.x 的 `DisplayServer` API 引入智能防溢出算法：

```csharp
public void OpenSubWin()
{
    Window newWin = SubWinScene.Instantiate<Window>();
    AddChild(newWin);

    // 1. 获取主窗口当前的屏幕物理坐标与尺寸
    Vector2I mainPos = this.GetWindow().Position;
    Vector2I mainSize = this.GetWindow().Size;
    Vector2I subSize = newWin.Size;

    // 2. 获取主窗口当前所在的屏幕 ID 及其可用工作区 (自动扣除了任务栏等系统栏)
    int currentScreen = DisplayServer.WindowGetCurrentScreen();
    Rect2I screenRect = DisplayServer.ScreenGetUsableRect(currentScreen);

    // 3. 计算默认弹出位置：主窗口右侧对齐，略向下方偏移 100px
    int targetX = mainPos.X + mainSize.X + 20;
    int targetY = mainPos.Y + 100;

    // 4. 【智能防溢出算法 1】：如果右侧空间不足以容纳子窗口，则将其放到主窗口的左侧
    if (targetX + subSize.X > screenRect.End.X)
    {
        targetX = mainPos.X - subSize.X - 20;
    }

    // 5. 【智能防溢出算法 2】：进行物理屏幕边界 Clamp 兜底，确保窗口任何部分都不会飞到屏幕外
    targetX = Math.Clamp(targetX, screenRect.Position.X, screenRect.End.X - subSize.X);
    targetY = Math.Clamp(targetY, screenRect.Position.Y, screenRect.End.Y - subSize.Y);

    // 6. 应用安全坐标并显示窗口
    newWin.Position = new Vector2I(targetX, targetY);
    newWin.Show();
}
```

#### 关键 API 解析：
* `DisplayServer.WindowGetCurrentScreen()`：获取当前主窗口被用户拖拽到了哪个物理显示器上，完美支持**多显示器/双屏幕**。
* `DisplayServer.ScreenGetUsableRect(screenId)`：返回指定显示器的**可用工作区矩形**（排除了底部的 Windows 任务栏或侧边的系统工具栏），使桌宠窗口不会钻进任务栏底下被挡住。

在 Godot 4.x 中，实现“无边框透明的主桌宠 + 弹出多个游戏窗口”的最佳方式是利用原生的 **`Window` 节点**。Godot 4 的 `Window` 节点在运行时，会直接向 Windows 操作系统申请一个**真正独立的真实窗口**。

以下是极其详细的落地指南，包含场景配置、C# 代码以及拖拽逻辑的复用方案：

---

### 一、 核心概念：子窗口的场景配置

为了方便管理，弹出的游戏内容（比如“挂机收益面板”或“装备栏”）应该被制作成一个**独立的 Scene (场景)**。

#### 1. 创建子窗口场景
1. 新建一个场景 (Scene)。
2. 将根节点 (Root Node) 更改为 **`Window`** 节点。
3. 命名为 `InventoryWindow` (或者你需要的名字)。

#### 2. 配置子窗口的 Inspector（属性面板）设置
选中根节点 `Window`，在右侧 Inspector 中进行以下关键设置：

*   **Size (尺寸)**：设置为你需要的 UI 大小，例如 `x: 400, y: 600`。
*   **Flags (标志)**：
    *   ✅ **`Borderless`**: 勾选 (无边框，去掉丑陋的Windows自带白边标题栏)。
    *   ✅ **`Transparent`**: 勾选 (允许背景透明，制作圆角或异形UI必需)。
    *   ✅ **`Transient`**: 勾选！**(极其重要)** 这个选项会让子窗口成为主窗口（桌宠）的“附属窗口”。当主窗口最小化时，它也会跟着最小化；并且它会永远保持在主窗口（桌宠）的层级之上，不会被盖住。
*   **Visible**: 取消勾选 (确保它在被代码呼出之前是隐藏的)。

#### 3. 添加 UI 视觉内容
因为窗口本身设置了透明，你需要在这个 `Window` 节点下添加 UI 节点作为背景：
*   添加一个 `Panel` 或 `TextureRect` 作为你的 UI 背景图片。
*   如果需要圆角，可以给 `Panel` 添加 `StyleBoxFlat` 并设置圆角大小 (Corner Radius)。

---

### 二、 必须每个窗口都写拖拽逻辑吗？

**答案是：需要，但你不用傻傻地写很多遍。**

因为我们勾选了 `Borderless` (无边框)，Windows 系统自带的标题栏拖拽功能就失效了，我们必须自己接管拖拽。

**最佳实践**是：写一个通用的 C# 脚本，只要挂载到任何 `Window` 节点上，这个窗口就能被拖拽。或者更好的是，做一个专门用来拖拽的“标题栏区域”。

#### 通用拖拽脚本 (`DraggableWindow.cs`)
你可以将下面这段 C# 代码挂载到刚才创建的 `InventoryWindow` (根节点 `Window`) 上。
*注意：Godot 4 的 `Window` 节点自带 `Position` 属性，修改它就等于修改真实的 Windows 窗口位置。*

```csharp
using Godot;

public partial class DraggableWindow : Window
{
    private bool _isDragging = false;
    private Vector2I _dragStartMousePos;
    private Vector2I _dragStartWindowPos;

    public override void _Input(InputEvent @event)
    {
        // 建议：如果你只想让窗口的“顶部区域”可以拖拽，可以加一个范围判断
        // 或者把这个脚本挂在内部的一个专门的 "TitleBar" Control 节点上
        
        if (@event is InputEventMouseButton mouseBtn && mouseBtn.ButtonIndex == MouseButton.Left)
        {
            if (mouseBtn.Pressed)
            {
                _isDragging = true;
                // 获取当前鼠标在全屏幕的绝对坐标
                _dragStartMousePos = DisplayServer.MouseGetPosition(); 
                // 获取当前子窗口的屏幕坐标
                _dragStartWindowPos = this.Position; 
            }
            else
            {
                _isDragging = false; // 鼠标松开，停止拖拽
            }
        }

        if (_isDragging && @event is InputEventMouseMotion)
        {
            Vector2I currentMousePos = DisplayServer.MouseGetPosition();
            Vector2I offset = currentMousePos - _dragStartMousePos;
            
            // 实时改变当前子窗口的位置
            this.Position = _dragStartWindowPos + offset;
        }
    }

    // 顺便加上一个关闭窗口的功能
    public void CloseWindow()
    {
        this.QueueFree(); // 关闭面板就是直接销毁这个 Window 节点
    }
}
```

---

### 三、 桌宠如何打开这个子窗口？

现在，回到你桌宠主程序（主窗口）的代码中。打开新窗口的本质就是：**实例化这个场景 -> 加入主树 -> 设定位置 -> 显示出来**。

在桌宠的主 C# 脚本中：

```csharp
using Godot;

public partial class DesktopPetMain : Node2D
{
    // 1. 在面板中将刚才做好的 InventoryWindow.tscn 拖进来赋值
    [Export]
    public PackedScene InventoryWindowScene { get; set; }

    // 假设玩家右键点击了桌宠，或者通过托盘菜单呼出
    public void OpenInventoryWindow()
    {
        // 2. 实例化这个窗口
        Window newWindow = InventoryWindowScene.Instantiate<Window>();

        // 3. 必须把它作为子节点加到当前树里，操作系统才会真正创建窗口
        AddChild(newWindow);

        // 4. 计算生成位置：我们希望它在桌宠的右边出现
        // 获取主窗口（桌宠）当前的屏幕坐标和大小
        Vector2I petPos = this.GetWindow().Position;
        Vector2I petSize = this.GetWindow().Size;

        // 设置新窗口出现在桌宠右侧 20 像素的位置
        newWindow.Position = new Vector2I(petPos.X + petSize.X + 20, petPos.Y);

        // 5. 显示窗口
        newWindow.Show();
        // newWindow.Popup(); // 也可以用 Popup()，它会自动把窗口置顶并获取焦点
    }
}
```

---

### 四、 总结与排雷补充

通过这套方案：
1. **主桌宠**：拥有自己的主窗口（`Window`），跑拖拽和托盘逻辑。
2. **多开面板**：随时可以通过 `Instantiate()` 无限开启子面板（如私聊窗口1、私聊窗口2），每个都是独立的真实 Windows 窗口。
3. **拖拽复用**：只需要把 `DraggableWindow.cs` 挂到每一个需要拖拽的子窗口根节点上即可，完全复用，不需要重复写逻辑。

**⚠️ 排雷补充（非常重要）**：
当你创建 `Window` 节点时，如果开启了 `Transparent`（透明），请务必确保你在 `Project Settings -> Window -> Per Pixel Transparency -> Allowed` 中开启了权限（正如我们上个问题中排查的那样）。主窗口和子窗口**共享这一个底层渲染设置**，只要引擎级别开启了，子窗口的无边框透明就会完美生效。
# 单窗口自适应面板布局系统使用指南

## 概述

本系统在**单窗口、透明、无边框**的桌宠架构下，实现多面板（背包、熔炉、仓库等）围绕桌宠主场景的自适应排列。

核心能力：
- **四向空间树**：以主场景为虚拟根节点，根节点和普通面板均支持四向逻辑连接
- **插入并外推**：槽位冲突时新窗口成为直接邻居，原连接被推到外侧
- **随象限镜像**：拖动主场景跨越屏幕中心后整棵布局树固定朝屏幕中心镜像
- **连接级对齐参数**：每条父子连接可独立选择屏幕外缘对齐或窗口中点对齐，横纵连接均支持
- **拓扑化关闭**：叶子单删、链式节点收缩连接、分叉节点级联删除所有远端后代
- **动态窗口尺寸**：运行时根据面板数量自动扩大/缩小 OS 窗口画布
- **鼠标穿透同步**：窗口尺寸变化后自动重算鼠标穿透多边形

---

## 核心概念

### 数据结构：四向空间树

布局系统以**游戏主场景为虚拟根节点**，每个面板是树中的一个节点：

```
主场景（虚拟根，View=null）
  ├─ 右 (1,0) ── 面板A
  │                ├─ 右 (1,0) ── 面板B
  │                └─ 下 (0,1) ── 面板C
  ├─ 左 (-1,0) ── 面板D
  ├─ 下 (0,1) ── 面板E
  └─ 上 (0,-1) ── 面板F
```

- **根节点与普通节点**均最多有四个连接方向：右 `(1,0)`、左 `(-1,0)`、下 `(0,1)`、上 `(0,-1)`
- `MainSceneSlot.Horizontal` 和 `MainSceneSlot.Vertical` 是兼容接口，分别映射到 `(1,0)` 和 `(0,1)`
- 每个节点只有一个父节点（根节点除外），不会产生循环
- 节点的父节点占据其反方向槽位

### 主场景连接槽 `MainSceneSlot`

```csharp
public enum MainSceneSlot
{
    Horizontal,  // 等价于逻辑方向 (1,0)
    Vertical,    // 等价于逻辑方向 (0,1)
}
```

此枚举保留两个常用兼容槽。需要从主场景直接连接左、上等其他方向时，使用 `OpenWindow(panel, Vector2I direction)`；所有根方向的实际屏幕朝向都由主场景所在象限决定。

### 逻辑方向

普通窗口通过 `Vector2I direction` 指定连接方向，仅允许四个正交向量：

| 向量 | 含义 |
|-----|------|
| `(1, 0)` | 右 |
| `(-1, 0)` | 左 |
| `(0, 1)` | 下 |
| `(0, -1)` | 上 |

`(0,0)` 和对角向量（如 `(1,1)`）会被拒绝。

### 随象限镜像

方向是**布局逻辑方向**，不等于固定屏幕方向。物理方向 = 逻辑方向 × 象限符号 `(hDir, vDir)`：

| 主场景位置 | hDir | vDir | 逻辑 (1,0) 实际朝向 | 逻辑 (0,1) 实际朝向 |
|-----------|------|------|-------------------|-------------------|
| 左上角 | +1 | +1 | 屏幕右侧 | 屏幕下方 |
| 右上角 | -1 | +1 | 屏幕左侧 | 屏幕下方 |
| 左下角 | +1 | -1 | 屏幕右侧 | 屏幕上方 |
| 右下角 | -1 | -1 | 屏幕左侧 | 屏幕上方 |

拖动主场景跨越屏幕中心后，整棵窗口树自动镜像。

### 插入并外推

当指定方向已有邻居时，新窗口成为直接邻居，原有连接被推到外侧。**靠近主场景的一侧保持不动，远离主场景的一侧整体外推。**

```
原来：  A ──旧对齐── B

在 A 朝 B 方向添加 C，并指定“新对齐”：

结果：  A ──新对齐── C ──旧对齐── B    （B 被外推）
```

三种情况统一处理：
1. **方向上是子节点**：`相对窗口 → 新窗口` 使用本次对齐参数，被外推子节点保留原连接对齐方式
2. **方向上是父节点**：`父节点 → 新窗口` 继承原连接对齐方式，`新窗口 → 相对窗口` 使用本次对齐参数
3. **方向上无邻居**：直接挂接并使用本次对齐参数

### 连接对齐 `RelativeAlignment`

每条父子连接独立保存一个对齐参数：

```csharp
public enum RelativeAlignment
{
    OuterEdge, // 默认：靠屏幕外缘对齐
    Center,    // 父子窗口中点对齐
}
```

| 排列方向 | `OuterEdge` | `Center` |
|---------|-------------|----------|
| 横向连接（左/右） | 上半屏顶部对齐，下半屏底部对齐 | 父子窗口的 Y 中点对齐 |
| 纵向连接（上/下） | 左半屏左边缘对齐，右半屏右边缘对齐 | 父子窗口的 X 中点对齐 |

横向中心对齐只改变子窗口的 `Y`：

\[
Y_{child}=Y_{parent}+\frac{Height_{parent}-Height_{child}}{2}
\]

```text
                   共同 Y 中心线
                         ↓
父窗口  ┌────────────────────────┐
        │------------------------│
        └────────────────────────┘
                                  ┌──────────┐  子窗口
                                  │----------│
                                  └──────────┘
```

纵向中心对齐只改变子窗口的 `X`：

\[
X_{child}=X_{parent}+\frac{Width_{parent}-Width_{child}}{2}
\]

```text
                 共同 X 中心线
                       │
        ┌────────────────────────┐
父窗口  │           │            │
        └────────────────────────┘
                       │
               ┌────────────┐
子窗口          │      │     │
               └────────────┘
```

省略对齐参数时默认使用 `OuterEdge`，因此旧调用行为不变。例如主场景位于右下角且使用 `OuterEdge` 时，整棵树仍以右下边缘为基准向左上镜像展开。

### 固定朝屏幕中心

象限方向一旦由主场景中心点确定，就不会因为内容包围盒触边而再次翻转。布局过大时允许部分内容超出屏幕，避免窗口树从朝屏幕中心意外反转为朝屏幕外侧。

布局读取 `DisplayServer.WindowGetPosition()` 的实际 OS 窗口位置，与桌宠拖拽使用同一坐标来源，避免位置同步延迟导致象限误判。

### 拓扑化关闭

窗口的总连接数包含一个靠近根节点的父连接，以及所有远离根节点方向的子连接：

1. **叶子节点（1 个连接）**：仅删除自身。
2. **链式节点（2 个连接，即父节点 + 唯一子节点）**：仅删除自身；唯一子节点继承被删节点在父节点上的方向槽位，并保留该子节点自身原有的对齐方式。
3. **分叉节点（3 个及以上连接）**：删除自身以及所有远离根节点方向的后代。

```
主场景 ── A ──OuterEdge── B ──Center── C

关闭 B → 主场景 ── A ──Center── C
```

```
主场景 ── A ── B ── C
              │
              D

关闭 B → B、C、D 全部关闭，A 保留
```

---

## API 使用

### 1. 初始化布局

在 `GameMode.OnLevelStart()` 中调用：

```csharp
public override void OnLevelStart()
{
    base.OnLevelStart();

    // mainWindow: 主 OS 窗口
    // anchor: 宠物 Node2D（面板围绕它排列）
    LevelUIManager.InitLayout(Root.GetWindow(), Root.MainUIRoot);
}
```

> `InitLayout` 会将面板挂载到锚点的父节点下（与宠物同坐标系）。

### 2. 打开面板

所有布局版 `OpenWindow` 的最后一个参数都是可选的 `RelativeAlignment alignment`，默认值为 `OuterEdge`。

#### 方式一：连接到主场景槽位

```csharp
var scene = GD.Load<PackedScene>("res://scenes/InventoryPanel.tscn");

// 省略参数：保持原有外缘对齐
var panel = LevelUIManager.OpenWindow<Control>(
    scene,
    GameLevelUIManager.MainSceneSlot.Horizontal);

// 纵向排列，并让面板 X 中点与主场景 X 中点对齐
var centeredPanel = new InventoryPanel();
LevelUIManager.OpenWindow(
    centeredPanel,
    GameLevelUIManager.MainSceneSlot.Vertical,
    GameLevelUIManager.RelativeAlignment.Center);
```

#### 方式二：按四向逻辑方向直接连接主场景

```csharp
// 横向排列，并让面板 Y 中点与主场景 Y 中点对齐
var leftPanel = LevelUIManager.OpenWindow<Control>(
    scene,
    new Vector2I(-1, 0),
    GameLevelUIManager.RelativeAlignment.Center);

// 显式使用外缘对齐
var topPanel = new InventoryPanel();
LevelUIManager.OpenWindow(
    topPanel,
    new Vector2I(0, -1),
    GameLevelUIManager.RelativeAlignment.OuterEdge);
```

#### 方式三：以相对窗口为参照

```csharp
// 在 panel 的逻辑右侧添加新面板，并让两个窗口的 Y 中点对齐
var subPanel = LevelUIManager.OpenWindow<Control>(
    scene,
    panel,
    new Vector2I(1, 0),
    GameLevelUIManager.RelativeAlignment.Center);

// 在 subPanel 的逻辑下方添加，并让两个窗口的 X 中点对齐
var third = LevelUIManager.OpenWindow<Control>(
    scene,
    subPanel,
    new Vector2I(0, 1),
    GameLevelUIManager.RelativeAlignment.Center);
```

> - `relativeWindow` 必须是已纳入布局管理的面板；为空或未受管理时**不会创建/挂载任何窗口**：`PackedScene` 重载返回 `null`，已实例化重载原样返回未挂载的 UI（仍归调用方处理）。
> - `direction` 仅允许 `(1,0)`、`(-1,0)`、`(0,1)`、`(0,-1)`。
> - `alignment` 属于父子连接，会在后续重排和象限镜像时持续生效。
> - 面板控件必须是 `Control` 子类，且需在传入前设置好 `Size`（或 `CustomMinimumSize`）。若 `Size` 为零，系统会回退到 `CustomMinimumSize`，再回退到 `200×150`。

### 3. 关闭面板

```csharp
// 按连接数关闭面板并自动重排
LevelUIManager.CloseWindow(panel);

// 面板被 QueueFree 时也会通过 TreeExiting 执行同一套拓扑规则
panel.QueueFree();
```

链式节点会自动收缩父子连接；唯一子节点保留自己的连接对齐方式。只有拥有两个及以上子分支的节点才会连同远端后代一起删除。

### 4. 手动触发重排

```csharp
// 拖拽宠物后、或任何需要重新排列的场景
LevelUIManager.RelayoutAndAdapt();
```

### 5. 额外穿透内容

如果某些 UI 控件不参与布局但需要可点击（如测试按钮栏），可注册为额外穿透内容：

```csharp
LevelUIManager.RegisterPassthroughContent(myButtonBar);
// 取消注册
LevelUIManager.UnregisterPassthroughContent(myButtonBar);
```

---

## 事件挂钩

### PetDragEnded 事件

宠物拖拽结束（鼠标松手）时，`DesktopPet` 通过 `EventManager` 派发 `GameEvent.PetDragEnded` 事件。

在 `GameMode` 中监听：

```csharp
public override void OnLevelStart()
{
    base.OnLevelStart();
    LevelUIManager.InitLayout(Root.GetWindow(), Root.MainUIRoot);

    // 监听拖拽结束 → 重排面板
    Events?.RegisterEvent(GameEvent.PetDragEnded, this, OnPetDragEnded);
}

private void OnPetDragEnded(object[] args)
{
    LevelUIManager?.RelayoutAndAdapt();
}

public override void OnLevelEnd()
{
    Events?.UnRegisterEvent(GameEvent.PetDragEnded, this);
    base.OnLevelEnd();
}
```

---

## 重排流程

```
AddWindow / 拖拽结束
        │
        ▼
 RelayoutAndAdapt()
        │
        ├─ 1. 从 DisplayServer 读取实际窗口位置，记录宠物屏幕矩形
        ├─ 2. 依据宠物屏幕象限确定朝中心的 hDir / vDir
        ├─ 3. ComputeLayout：递归应用物理方向和每条连接保存的对齐方式
        ├─ 4. 重叠检测（仅警告，不做触边翻转）
        ├─ 5. 设窗口 Size = 总包围盒尺寸
        ├─ 6. 设窗口 Position = 总包围盒左上角
        ├─ 7. 面板换算到窗口局部画布坐标
        ├─ 8. 宠物换算到窗口局部画布坐标（保持屏幕位置）
        └─ 9. UpdatePassthrough：重算鼠标穿透多边形
```

---

## 涉及文件

| 文件 | 职责 |
|------|------|
| `scripts/Framework/Level/GameLevelUIManager.cs` | 布局系统核心：四向空间树、插入外推、递归布局、拓扑化关闭、窗口调整、穿透重算 |
| `scripts/Framework/Event/GameEvent.cs` | `PetDragEnded` 事件枚举 |
| `scripts/DesktopPet.cs` | 拖拽结束时派发 `PetDragEnded` 事件 |
| `scripts/GameLevels/MainCity/MainCityGameMode.cs` | 初始化布局、注册事件、创建测试启动器 |
| `scripts/UI/Test/TestPanel.cs` | 测试面板（自绘彩色背景 + 标题 + 关闭按钮） |
| `scripts/UI/Test/TestWindowLauncher.cs` | 测试按钮栏，验证主场景槽位和四向连接 |

---

## 测试验证

### 启动测试

1. 运行项目进入主城关卡
2. 窗口左上角出现测试按钮栏（半透明背景）
3. 点击按钮打开测试面板

### 测试按钮

| 按钮 | 模式 | 说明 |
|------|------|------|
| 主横 | MainSceneSlot.Horizontal | 连接到主场景横向槽 |
| 主纵 | MainSceneSlot.Vertical | 连接到主场景纵向槽 |
| →右 | direction (1,0) | 在最近面板右侧添加 |
| ←左 | direction (-1,0) | 在最近面板左侧添加 |
| ↑上 | direction (0,-1) | 在最近面板上方添加 |
| ↓下 | direction (0,1) | 在最近面板下方添加 |
| 对齐: 外缘 / 中心 | RelativeAlignment | 切换后续新连接使用的对齐方式 |
| ✕ 全部关闭 | — | 关闭所有面板 |

> - "主横"和"主纵"按钮通过兼容槽连接到主场景根节点。
> - 有有效最近面板时，方向按钮以该面板为参照；标签实时显示当前相对面板名称。
> - 没有面板时，方向按钮按点击的真实逻辑方向直接连接主场景，不再统一回退到主横槽。
> - 对齐按钮只影响之后创建的新连接；现有连接保留各自的对齐方式。
> - 测试面板标题中的“缘”和“中”分别表示创建时选择的外缘和中心对齐。
> - 面板退出树时会自动从测试列表移除，并重新选择最近的有效面板。

### 验证场景

1. **首次四向根连接**：清空面板后分别点击上、下、左、右 → 四个逻辑方向必须不同
2. **基础排列**：点击"主横"打开面板 → 面板出现在主场景侧边
3. **四向连接**：连续点击方向按钮 → 面板按树形结构排列
4. **横向中心对齐**：切到“中心”后创建不同高度的横向窗口 → 父子窗口 Y 中点一致
5. **纵向中心对齐**：切到“中心”后创建不同宽度的纵向窗口 → 父子窗口 X 中点一致
6. **外缘兼容**：切回“外缘” → 上下半屏分别顶部/底部对齐，左右半屏分别左/右边缘对齐
7. **插入并外推**：混用两种对齐后在已有方向再次添加 → 新连接使用当前参数，被外推连接保留原参数
8. **朝父节点方向插入**：从子面板朝父节点添加 → 父侧连接继承旧参数，新窗口与相对窗口使用当前参数
9. **固定朝中心镜像**：拖到四个屏幕象限 → 逻辑正横/正纵方向始终朝屏幕中心，对齐参数持续生效
10. **链式关闭收缩**：关闭链路中间面板 → 唯一子节点补到父槽位，并保留自己的对齐方式
11. **分叉级联关闭**：关闭拥有两个及以上子节点的面板 → 该面板及所有远端后代关闭
12. **外部 QueueFree**：点击面板自身的关闭按钮 → 执行相同关闭规则并重排
13. **重叠检测**：构造交叉分支 → 控制台输出重叠警告
14. **鼠标穿透**：面板和宠物区域可点击，透明区域穿透到桌面
15. **窗口缩放**：打开/关闭面板时观察 OS 窗口尺寸动态变化

---

## 注意事项

1. **面板必须设置 Size**：面板控件在传入 `OpenWindow` 前应设置 `Size` 或 `CustomMinimumSize`，否则回退到 `200×150`。
2. **面板坐标系**：面板被挂载到锚点（宠物）的父节点下，与宠物同坐标系。布局系统会自动设置面板的 `Position`。
3. **ContentScaleFactor**：布局计算在屏幕物理像素空间进行，通过 `Window.ContentScaleFactor` 换算到画布坐标。默认 DPI 下 csf=1.0。
4. **穿透多边形**：`UpdatePassthrough` 将各内容矩形（宠物 + 面板 + 额外控件）精确描边，并用零宽桥接串联成单个自接触多边形。面板间隙等空白区域落在多边形外，点击会穿透到窗口背后的内容；`WindowSetMousePassthrough` 一次只接受一个多边形，桥接是表达不连通区域的必要手段。
5. **窗口最小尺寸**：Windows 有系统级最小窗口尺寸限制（约 64×64），系统已设置 `MinWindowSize = (64, 64)` 兜底。
6. **面板超出屏幕**：系统不会为触边而改变象限朝向；布局过大时面板可以超出屏幕边界。
7. **分支重叠**：四向树可能出现两个不同路径进入同一空间区域的情况。系统会检测并打印警告，但不自动修改拓扑。需要调用方调整相对窗口或方向来解决。

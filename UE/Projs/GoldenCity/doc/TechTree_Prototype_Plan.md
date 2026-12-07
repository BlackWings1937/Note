
# 科技树（TechTree）原型开发计划

> 状态：原型期 / 客户端先行 / 不接服务器 / 不接配置  
> 目标：用最低成本验证交互、布局和连线视觉，跑通最小闭环。  
> 后续若验证 OK，再演进到配置驱动 → 持久化 → 联网。

---

## 一、需求与边界

### 当前阶段要回答的问题
1. ListView「每层一个 Entry」的虚拟化方案能否跑顺？
2. 同层节点用 HorizontalBox 自动排版的视觉是否可接受？
3. 出线（连线）画在「上层 Entry 底部」的规则下，跨层连线是否对齐？
4. 节点三态（已解锁 / 可解锁 / 未锁定）的视觉反馈是否到位？
5. 上下滚动手感是否符合预期？

### 当前阶段不做的事
- ❌ 配置外置（不走配表，硬编码 mock 数据）
- ❌ SaveGame 持久化（解锁状态只存内存，关掉游戏丢失）
- ❌ 服务器协议（无网络请求）
- ❌ 资源消耗 / 等级 / 任务等复杂解锁条件（只看前置）
- ❌ 节点详情面板、动画特效、音效（先跑骨架）

---

## 二、整体架构

### BP 层级
```
BP_TechTreeView (UserWidget, 整个界面)
└── RootCanvas (Canvas Panel)
    ├── BG_Image            (背景图，可选)
    ├── ListView_Layers     (UListView ⭐ 核心)
    └── TopBarPanel         (Canvas Panel，顶部资源/关闭按钮)
        └── Btn_Close

BP_TechTree_LayerEntry (UserWidget + IUserObjectListEntry)
└── RootOverlay
    ├── ConnectionCanvas    (Canvas Panel，占满整个 Entry，画出线到下一层)
    └── ContentVerticalBox
        ├── NodesBox        (Horizontal Box，HAlign=Center，同层节点)
        └── ConnectionSpacer (Spacer，固定高度，给底部连线区让位)

BP_TechTree_Node (UserWidget)
├── BtnRoot                 (Button 或外层监听点击)
├── IconImage
├── NameText
└── LockMask                (锁定遮罩)
```

### 关键设计决策
| 项 | 决策 | 理由 |
|---|---|---|
| 滚动容器 | `UListView` | 虚拟化，便于扩展 |
| Entry 粒度 | 按「层」 | 同层节点天然 HBox 排版；连线归属清晰 |
| 连线绘制 | LayerEntry 内部用 Image 拼线段 | 简单、纯 UMG，先跑通 |
| 连线归属 | 「上层负责画出线」 | 第一层节点贴顶；不依赖下层 Entry 是否在视野内（按公式算坐标） |
| 数据来源 | Lua 内硬编码 mock | 原型期不引入配表 |
| 解锁状态 | 内存 table | 重启重置，调试方便 |

---

## 三、文件清单

### 新建蓝图（3 个）
| 路径 | 父类 | 备注 |
|---|---|---|
| `Content/UI/TechTree/BP_TechTreeView.uasset` | UserWidget | 主界面 |
| `Content/UI/TechTree/BP_TechTree_LayerEntry.uasset` | UserWidget + IUserObjectListEntry | 一层容器 |
| `Content/UI/TechTree/BP_TechTree_Node.uasset` | UserWidget | 单节点 |

> ⚠️ 蓝图建好后必须先跑生成脚本，把对应 Lua 文件生成出来再写逻辑。

### 新建 Lua（1 个）
| 路径 | 职责 |
|---|---|
| `Content/Script/Model/TechTreeModel.lua` | 数据 + 状态 + 解锁接口；含 mock 节点表 |

### 自动生成的 Lua（3 个，跑生成脚本后产生）
- `UI_TechTreeView.lua`
- `UI_TechTree_LayerEntry.lua`
- `UI_TechTree_Node.lua`

> 实际命名以项目生成脚本规则为准。

---

## 四、控件命名规范

为保证生成的 Lua 中 `WidgetVars` 注释清晰、便于对接，蓝图里控件统一用以下命名：

### BP_TechTreeView
- `ListView_Layers` (UListView)
- `Btn_Close` (Button)
- `TopBarPanel` (Canvas Panel)

### BP_TechTree_LayerEntry
- 根控件用 `Overlay`，下挂两层：
  - `ConnectionCanvas` (Canvas Panel，**占满整个 Entry**，用于绘制本层节点向下一层伸出的连线)
  - `ContentVerticalBox` (Vertical Box，承载节点和底部连线区占位)
    - `NodesBox` (Horizontal Box，HAlign=Center，**置于顶部**)
    - `ConnectionSpacer` (Spacer，固定高度，例如 80，**置于底部**给连线让位)
- `LayerLabel` (TextBlock，可选，调试期显示「第 X 层」)

#### LayerEntry 设计约束（节点摆放）
- 节点采用 **HBox 动态 AddChild** 方式填充，**不预置 SizeBox 占位**，蓝图里 `NodesBox` 是空的 HBox。
- 节点尺寸 / 间距 / 层高 等参数集中在 `UI_TechTree_LayerEntry.lua` 文件顶部以常量声明：
  - `NODE_SIZE`（节点宽高）
  - `NODE_SPACING`（同层节点间距）
  - `LAYER_HEIGHT`（本层总高度，连线区 + 节点区）
- 节点坐标查询统一通过 `GetNodeAnchorPos(nodeId)` 接口提供，**内部用公式推导**，不依赖 Slot 实际布局结果（避免 layout 未刷新坑）。
- 连线模块只调用 `GetNodeAnchorPos`，**禁止假设任何固定槽位规则**（例如不要硬编码「3 槽」「中/左右/三等分」之类的特殊分支）。
- 节点数从 1 开始任意扩展，公式天然支持，不需要为 N=1/2/3 写分支。

### BP_TechTree_Node
- `BtnRoot` (Button，覆盖整个节点点击区)
- `IconImage` (Image)
- `NameText` (TextBlock)
- `LockMask` (Image / Border)

---

## 四·补、实际蓝图差异记录

> 计划是参考，捏蓝图过程中视觉/手感优先于纸面规范。本节记录已发生的偏离，作为后续 Lua 代码对接的真实基准。

### 节点 BP（已捏完）
| 项目 | 计划 | 实际 |
|---|---|---|
| BP 名 | `BP_TechTree_Node` | `BP_BuildingDetail_TechTree_Node` |
| 路径 | `Content/UI/TechTree/` | `Content/Script/System/UI/Building/TechTree/`（蓝图位于工程对应目录） |
| 节点尺寸 | 120 × 120 | **120 × 150** |
| 图标控件 | `IconImage` | `Image_169` |
| 名称控件 | `NameText` | `TechName` |
| 等级控件 | 无 | `Level` (TextBlock，新增的等级文本) |
| 锁定遮罩 | `LockMask` | 暂未实现（三态视觉先用其他方式表达） |
| 点击按钮 | `BtnRoot` | 暂未实现（点击交互在后续阶段补） |

### 受影响的派生参数
- `NODE_SIZE_X = 120`、`NODE_SIZE_Y = 150`（不再是单一 `NODE_SIZE`，区分宽高）
- `LAYER_HEIGHT` 重新估算：节点区 150 + 底部连线区 80 + 上下 padding ≈ **240~260**，最终值实测为准
- 节点 Y 坐标公式：`centerY = NODE_SIZE_Y * 0.5`（注意是 Y 维度）

### LayerEntry BP（已捏完）
| 项目 | 实际值 |
|---|---|
| BP 名 | `BP_BuildingDetail_TechTree_Layer` |
| 父类 | `Core.UI.BaseListEntryClass`（ListView Entry） |
| Layer 尺寸 | **600 × 250**（外层 SizeBox 锁定） |
| 顶层结构 | `SizeBox → CanvasPanel → { NodeBox(HorizontalBox), HorizonLine(Image) }` |

控件变量（与 Lua 自动生成对齐）：
- `CanvasPanel`：自由摆放层，绝对坐标系
- `NodeBox`：HorizontalBox，节点容器
- `HorizonLine`：Image，横线模板（连线动态复用）

#### NodeBox 的 CanvasSlot 配置
- Anchor Min = (0.0, 0.0)，Anchor Max = (1.0, 0.0) → **横向拉伸 + 顶部锚定**
- Offset Left/Right = 0 → 横向贴满 Canvas（即等宽 600）
- Position Y = 0，Size Y = 150 → 顶部贴齐，框住节点区
- Alignment = (0.5, 0.0) → 自身枢轴：水平居中、垂直顶端

Layer 视觉分区（从上到下）：
- 0 ~ 150：节点区（NodeBox 占据）
- 150 ~ 250：连线区（HorizonLine + 动态生成的竖线占据）

#### HorizonLine 的 CanvasSlot 配置
- Anchor = (0.5, 1.0) → **下中**
- Alignment = (0.5, 0.5) → 自身中心为枢轴
- Lua 端在 OnRefresh 时通过 SetSize 调长度
- 蓝图里默认给个可见尺寸（如 400×2）方便编辑器预览

### 关于 600 锁宽的最终决定
- 已选 **方案 C：SizeBox 锁定 600 + Canvas 填充**
- 验证结论：ListView 预览中节点居中显示，**无偏移**，可以直接进入下一阶段
- 后续如需自适应可再改，原型期不再纠结

### 控件命名约定
控件命名不强求和计划一致，**按蓝图实际为准**；Lua 端代码以蓝图自动生成的 WidgetVars 注释块为准做映射。

---

## 五、Mock 数据（含压力点）

故意设计了 8 个节点，覆盖以下情况：
- 同层节点数变化（2 → 3 → 1 → 2）
- 多前置（202、301）
- 跨层连线（203 直连 402）
- 单链（101 → 201）

```lua
local MOCK_NODES = {
    -- Layer 1：2 个根节点
    { Id = 101, Layer = 1, PreIds = {},          Name = "木工坊" },
    { Id = 102, Layer = 1, PreIds = {},          Name = "采石场" },

    -- Layer 2：3 个节点（含多前置）
    { Id = 201, Layer = 2, PreIds = {101},       Name = "工坊升级" },
    { Id = 202, Layer = 2, PreIds = {101, 102},  Name = "复合建筑" },
    { Id = 203, Layer = 2, PreIds = {102},       Name = "采矿升级" },

    -- Layer 3：1 个节点（汇聚）
    { Id = 301, Layer = 3, PreIds = {201, 202},  Name = "高级工坊" },

    -- Layer 4：2 个节点（含跨层连线 203 → 402）
    { Id = 401, Layer = 4, PreIds = {301},       Name = "终极科技" },
    { Id = 402, Layer = 4, PreIds = {203},       Name = "矿业巅峰" },
}
```

---

## 六、Model 接口契约

`TechTreeModel.lua` 对外接口（**保持稳定，便于后续演进**）：

| 接口 | 说明 |
|---|---|
| `GetMaxLayer()` | 总层数 |
| `GetNodesByLayer(layer)` | 该层节点列表（喂给 LayerEntry） |
| `GetNode(id)` | 按 Id 获取节点 |
| `GetChildIds(id)` | 该节点的所有下游节点 Id 列表（出线方案需要的反向映射，加载时一次性扫表构建） |
| `GetNodeState(id)` | 返回 "Unlocked" / "Unlockable" / "Locked" |
| `IsUnlocked(id)` | 便捷查询 |
| `UnlockNode(id)` | 解锁；当前阶段直接改内存 + 派事件 |

事件（走 `_GDC.EventManager`）：
- `TECH_NODE_UNLOCKED` (id) — 节点解锁后派发，UI 据此刷新

> 后续阶段（配置外置、联网）只改内部实现，不改对外接口。

---

## 七、连线绘制规则

### 数据流（上层负责出线）
1. LayerEntry 在 `OnListItemObjectSet` 中拿到自己这一层的数据（layer 编号 + 节点列表）。
2. 同层节点用 HorizontalBox 摆好。
3. 延迟 1 帧，等待节点 widget 布局完成。
4. 遍历当前层每个节点，通过 `Model:GetChildIds(nodeId)` 取到下一层的子节点列表。
5. 计算两端坐标，在 `ConnectionCanvas` 里 add 一条 Image 线段。

### 关键算法
- **当前层节点底部锚点 / 下一层节点顶部锚点**：均通过 `LayerEntry:GetNodeAnchorPos(nodeId)` 公式推导，不查 Slot 实际位置。
- **公式（居中均分）**：
  ```
  totalWidth = count * NODE_SIZE + (count - 1) * NODE_SPACING
  startX     = (LayerWidth - totalWidth) * 0.5
  centerX    = startX + (i - 1) * (NODE_SIZE + NODE_SPACING) + NODE_SIZE * 0.5
  ```
- **跨 LayerEntry 时**：下一层 LayerEntry 不一定在内存（虚拟化），不依赖其 widget 实例，**用同一公式按 Model 数据直接算**。
- **节点 Y 坐标**：节点直接置于 LayerEntry 顶部，`centerY = NODE_SIZE * 0.5`，底部连线区由 `ConnectionSpacer` 占位。
- **线段 Image 的旋转 + 拉伸**：
  - 长度 = `(P2 - P1):Size()`
  - 角度 = `atan2(P2.Y - P1.Y, P2.X - P1.X)`
  - 锚点设左中（0, 0.5），便于绕起点旋转

### 兜底策略
- 最后一层（Layer == GetMaxLayer()）没有下游节点，跳过画线。
- 子节点找不到（数据异常）：跳过这条线，打 warning 日志。
- 节点尺寸为 0（CachedGeometry 还没好）：延迟到下一帧重画。

### 视觉收益
- 第一层节点贴顶显示，无顶部空白。
- 最后一层下方留 80px 连线区空白（不显眼，必要时可放「已到达终点」提示文本遮盖）。

---

## 八、分阶段任务

### Stage 0：建蓝图（手动，UE 编辑器）
- [ ] 在 `Content/UI/TechTree/` 下建 3 个 BP（路径见第三节）
- [ ] `BP_TechTree_LayerEntry` 实现 `IUserObjectListEntry` 接口
- [ ] 控件命名按第四节
- [ ] **跑生成脚本**生成对应 Lua 文件

### Stage 1：Model 跑通（独立可测）
- [ ] 编写 `TechTreeModel.lua`（约 100 行）
- [ ] 在 ModelManager 注册（参考其他 Model 的注册方式）
- [ ] 用 GM 命令测试：`UnlockNode(101)` → 检查 `GetNodeState(201)` 是否变成 `"Unlockable"`
- [ ] 验证事件派发：监听 `TECH_NODE_UNLOCKED` 能收到

### Stage 2：单节点 widget 跑通
- [ ] `UI_TechTree_Node.lua` 实现：`SetNodeData(node, state)` + `SetOnClicked(cb, owner)`
- [ ] 三态视觉切换（先用文字色 / Mask 的显隐区分，不做精美效果）
- [ ] 在测试场景丢一个 Node 上去看效果

### Stage 3：单层 LayerEntry 跑通（不画连线）
- [ ] `UI_TechTree_LayerEntry.lua` 实现 `OnListItemObjectSet`
- [ ] 根据 layer 数据动态在 `NodesBox` 里 add 节点 widget
- [ ] 节点点击回调到 LayerEntry → 派事件给主界面
- [ ] 在测试主界面用一个固定 layer 数据验证

### Stage 4：主界面 + ListView 跑通
- [ ] `UI_TechTreeView.lua` 实现 `OnOpen`
- [ ] 调 `Model:GetMaxLayer()` 构造 `[1, 2, 3, ...]` 层数据，喂给 `ListView_Layers:SetListItems`
- [ ] 监听 `TECH_NODE_UNLOCKED` 事件刷新（先粗暴 `RegenerateAllEntries`）
- [ ] 接 `Btn_Close` 关闭逻辑
- [ ] 用 GM 命令打开界面看整体效果

### Stage 5：连线绘制
- [ ] `LayerEntry:_DrawConnections()` 实现（延迟 1 帧）
- [ ] 提供 `_AddLineImage(from, to, state)` 辅助方法
- [ ] 验证：上下层数量变化时连线对齐
- [ ] 验证：跨层连线（203 → 402）能正确穿过中间层

### Stage 6：联调 & 微调
- [ ] 节点点击 → `Model:UnlockNode` → 视觉刷新 → 连线状态刷新
- [ ] 滚动手感、惯性体验
- [ ] 视觉间距、线宽、颜色微调
- [ ] 打开 / 关闭界面的内存释放检查

### Stage 7（可选）：交付前清理
- [ ] 调试日志降级 / 关闭
- [ ] LayerLabel 等调试控件隐藏
- [ ] 整理一份「下一步演进 TODO」清单（配置外置 / 持久化 / 联网）

---

## 九、风险点与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| ListView 数据类型要求 UObject 包装 | 阻塞 Stage 4 | 提前 grep 项目里 `SetListItems` 的现有用法，对齐 |
| 跨 LayerEntry 拿坐标时序问题 | 连线偏移 | 延迟 1 帧 + 按理论坐标兜底 |
| LayerEntry 高度变化导致虚拟化抖动 | 滚动卡顿 | 强制等高（连线区 + 节点区 = 固定值） |
| Lua 重写 OnPaint 不可行 | 影响后续升级到曲线 | 当前阶段用 Image 拼线段，绕过 OnPaint |
| 节点点击和 ScrollBox 滚动手势冲突 | 误触发滚动 | 在 BtnRoot 上拦截，优先按钮事件 |

---

## 十、未来演进路径（不在当前计划内，仅备忘）

```
当前：Mock 数据 + 内存状态           ← Stage 0~7
  ↓
阶段 A：配置文件（lua / csv）         ← 改 Model 数据源
  ↓
阶段 B：SaveGame 本地持久化           ← 改 Model 状态读写
  ↓
阶段 C：联网协议（Req/Rsp + 错误处理）← 改 Model UnlockNode 内部
  ↓
阶段 D：复杂解锁条件（资源/等级/任务）← 扩展 _CheckCanUnlock
```

每阶段切换都不应改动 UI 层，只改 Model 内部。

---

## 十一、需要确认的事项（Stage 0 前）

- [ ] BP 路径 `Content/UI/TechTree/` 是否符合项目目录约定？
- [ ] 项目里 `UListView` 用什么数据类型作为 `ListItemClass`（UObject 包装类型）？需 grep 现有用法。
- [ ] Model 注册是否走 `ModelManager`？参考已有 Model 的注册方式。
- [ ] 是否需要在 `WindowName` / `WindowClassPath` 中登记新界面？（按项目惯例，扫描工具会自动处理，无需手动）

---

> 文档版本：v1.0  
> 创建日期：2026-05-12  
> 维护：随阶段推进同步更新「分阶段任务」勾选状态

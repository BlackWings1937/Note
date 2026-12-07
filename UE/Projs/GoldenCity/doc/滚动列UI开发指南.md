# 滚动列 UI 开发指南（TileView / ListView）

> 基于 `ListViewHelper` + `BaseListEntryClass` + `UGDCListEntryBase` 架构，适用于背包列表、英雄选择、配件装配等所有需要"无线滚动（虚拟化列表）"的场景。

---

## 目录

1. [架构总览](#1-架构总览)
2. [完整步骤：新增一个滚动列](#2-完整步骤新增一个滚动列)
   - [Step 1 — 创建 Entry 蓝图](#step-1--创建-entry-蓝图)
   - [Step 2 — 创建 Entry Lua 脚本](#step-2--创建-entry-lua-脚本)
   - [Step 3 — 创建宿主 View 蓝图](#step-3--创建宿主-view-蓝图)
   - [Step 4 — 创建宿主 View Lua 脚本](#step-4--创建宿主-view-lua-脚本)
3. [数据更新 API](#3-数据更新-api)
4. [生命周期与内存管理](#4-生命周期与内存管理)
5. [常见问题与注意事项](#5-常见问题与注意事项)

---

## 1. 架构总览

整个列表系统分四层，数据流如下：

```
  ┌───────────────┐
  │  宿主 View    │  ← 你的主界面 Lua（如 UI_BagPanel.lua）
  │  (BaseView)   │     持有 ListViewHelper 实例
  └──────┬────────┘
         │  SetData({ data1, data2, ... })   ← 全量 Lua table 数组
         ▼
  ┌──────────────────┐
  │  ListViewHelper  │  ← 管理 Wrapper UObject 池，推送给原生 ListView
  │  (Core/UI/)      │     维护选中索引、点击/悬停回调
  └──────┬───────────┘
         │  ClearListItems() + AddItem(Wrapper)
         ▼
  ┌──────────────────────┐
  │  UListView /         │  ← UE 原生虚拟化列表（只创建可视区的 Entry Widget）
  │  UTileView           │     滚动时自动回收 + 复用 Entry
  └──────┬───────────────┘
         │  OnBindData(Wrapper, Index)
         ▼
  ┌──────────────────────┐
  │  BaseListEntryClass  │  ← Entry Lua 基类
  │  (Core/UI/)          │     解 Wrapper → 回查原始 Lua table → 调 OnRefresh(data, index)
  └──────┬───────────────┘
         │  OnRefresh(data, index)
         ▼
  ┌──────────────────────┐
  │  你的 Entry Lua     │  ← 只管刷新 UI 控件显示
  │  (UnLua.Class)      │     点击/悬停由基类工具方法处理
  └──────────────────────┘
```

**关键文件位置：**

| 层 | 文件路径 |
|----|----------|
| C++ Wrapper | `GoldenCity/Source/GoldenCity/UI/List/GDCListItemDataWrapper.h` |
| C++ Entry 基类 | `GoldenCity/Source/GoldenCity/UI/List/GDCListEntryBase.h` |
| Lua Entry 基类 | `GoldenCity/Content/Script/Core/UI/BaseListEntryClass.lua` |
| Lua Helper | `GoldenCity/Content/Script/Core/UI/ListViewHelper.lua` |
| Helper 注册 | `GoldenCity/Content/Script/Core/ModuleConfig/BaseUtilConfig.lua:17`（通过 `GlobalUtils:Declare` 注册到 `_GDC.Utils.ListViewHelper`） |

---

## 2. 完整步骤：新增一个滚动列

### Step 1 — 创建 Entry 蓝图

1. 在 UE Editor 中创建 **Widget Blueprint**（如 `WBP_HeroItem`）
2. 设置 **Parent Class** 为 `GDC List Entry Base`（对应 C++ 类 `UGDCListEntryBase`）
3. 设计你的 Item 控件布局（Icon、Name、等级、选中框等）
4. 为需要操作的控件设置 **变量名**（如 `Button_Click`、`NameText`、`Icon` 等），这些变量名会被 [WidgetVars] 注释记录，UnLua 会自动桥接

> ⚠ **必须**：Parent Class 必须是 `UGDCListEntryBase`，而不是普通 `UserWidget`，否则收不到 `OnBindData` 回调。

### Step 2 — 创建 Entry Lua 脚本

新建 `.lua` 文件（如 `UI_HeroItem.lua`），继承 `BaseListEntryClass`：

```lua
-- [WidgetVars:Begin]
-- 控件变量列表（从蓝图复制过来）
-- Button_Click : Button
-- NameText : TextBlock
-- Icon : Image
-- [WidgetVars:End]

local UI_HeroItem = UnLua.Class("Core.UI.BaseListEntryClass")

-- ============================================================
-- 生命周期钩子
-- ============================================================

--- OnCreated：Entry Widget 首次创建时调用，每个实例仅一次。
--- 适合在此绑定按钮点击、悬停等一次性委托。
function UI_HeroItem:OnCreated()
    -- 绑定点击事件（自带音效 UI_Click）
    self:AddClickEvent(self.Button_Click, self._OnItemClicked)
    -- 绑定悬停事件
    self:AddWidgetDelegate(self.Button_Click, "OnHovered", function()
        self:_SetHover(true)
    end)
    self:AddWidgetDelegate(self.Button_Click, "OnUnhovered", function()
        self:_SetHover(false)
    end)
end

--- OnRefresh：每次绑定或复用时调用，刷新 UI 显示。
--- @param data  table|nil  宿主 View 传入的原始 Lua 数据
--- @param index number     1-based 索引
function UI_HeroItem:OnRefresh(data, index)
    if not data then
        -- 数据无效时清空显示
        self.NameText:SetText("")
        return
    end
    self.NameText:SetText(data.Name or "")
    -- ... 刷新其他控件
end

--- OnSelected：选中态变化（ListViewHelper 的选择机制）。
--- @param bSelected boolean
function UI_HeroItem:OnSelected(bSelected)
    -- 处理选中高亮视觉
end

--- OnReleased：Entry 被回收（滚出可视区）时调用。
--- 在此反注册事件监听、取消定时器。
function UI_HeroItem:OnReleased()
    -- 事件监听必须在 OnReleased 中反注册，否则 Entry 复用时会重复触发
    -- _GDC.EventManager:UnRegisterEvent("SomeEvent", self)
    self.Data = nil
end

-- ============================================================
-- 交互
-- ============================================================

function UI_HeroItem:_OnItemClicked()
    local data = self:GetItemData()
    if not data then return end
    _GDC.Logger.Log("UI_HeroItem", "点击了 " .. tostring(data.Name))
    -- 方式 A：通知宿主 View（通过 NotifyItemClicked，走 Helper 的 SetOnItemClicked 回调）
    self:NotifyItemClicked()
    -- 方式 B：通过全局事件派发
    -- _GDC.EventManager:DispatchEvent("EVENT_HERO_SELECTED", data)
end

return UI_HeroItem
```

**基类 `BaseListEntryClass` 提供的便捷方法：**

| 方法 | 用途 |
|------|------|
| `self:GetItemData()` | 获取当前绑定的 Lua 数据 table |
| `self:GetItemIndex()` | 获取 1-based 索引 |
| `self:IsSelected()` | 当前是否选中 |
| `self:GetHelper()` | 获取所属的 ListViewHelper 实例 |
| `self:AddClickEvent(btn, func, sound)` | 绑定按钮点击（自动播放音效） |
| `self:AddWidgetDelegate(widget, name, func)` | 绑定任意控件委托（OnHovered 等） |
| `self:NotifyItemClicked()` | 通知宿主 View 自己被点击（走 Helper 的 OnItemClicked 回调） |
| `self:NotifyItemHovered(bHovered)` | 通知宿主 View 悬停态变化（走 Helper 的 OnItemHovered 回调） |

### Step 3 — 创建宿主 View 蓝图

1. 创建你的主界面 Widget Blueprint（如 `WBP_HeroSelectPanel`）
2. 在蓝图画布上添加一个 **TileView** 或 **ListView** 控件
3. 选中该 TileView，在细节面板中：
   - **Entry Widget Class**：选择 Step 1 创建的 Entry 蓝图（如 `WBP_HeroItem`）
   - 根据需要调整 `Tile Height` / `Tile Width` / `Row Height` 等布局参数
4. 为 TileView 设置变量名（如 `HeroTileView`）

### Step 4 — 创建宿主 View Lua 脚本

```lua
-- [WidgetVars:Begin]
-- HeroTileView : TileView
-- btn_close : Button
-- [WidgetVars:End]

local UI_HeroSelectPanel = UnLua.Class("Core.UI.BaseViewClass")

function UI_HeroSelectPanel:OnOpen(Data)
    UI_HeroSelectPanel.Super.OnOpen(self)
    self:InitUI()
    self:InitEvent()
    self:RefreshHeroList()
end

function UI_HeroSelectPanel:InitUI()
    -- 1. 创建 ListViewHelper，绑定 TileView
    if self.HeroTileView then
        self.m_Helper = _GDC.Utils.ListViewHelper.New(self, self.HeroTileView)
    end

    -- 2. （可选）监听 Entry 选中态变化
    if self.m_Helper then
        self.m_Helper:SetOnSelectionChanged(function(data, index, bSelected)
            if bSelected then
                _GDC.Logger.Log("选中了第 " .. index .. " 个英雄：" .. tostring(data.Name))
            end
        end)
    end

    -- 3. （可选）监听纯点击事件（与选中态解耦，适用于多选场景）
    if self.m_Helper then
        self.m_Helper:SetOnItemClicked(function(data, index)
            _GDC.Logger.Log("点击了第 " .. index .. " 个英雄：" .. tostring(data.Name))
        end)
    end

    -- 4. （可选）监听鼠标悬停事件
    if self.m_Helper then
        self.m_Helper:SetOnItemHovered(function(data, index, bHovered)
            _GDC.Logger.Log("悬停在第 " .. index .. " 个英雄：" .. tostring(bHovered))
        end)
    end

    -- 5. 关闭按钮
    self:AddClickEvent(self.btn_close, function()
        self:CloseSelfView()
    end)
end

function UI_HeroSelectPanel:InitEvent()
    -- 订阅外部数据变更事件（如服务器数据刷新后自动更新列表）
    -- _GDC.EventManager:RegisterEvent("EVENT_HERO_DATA_CHANGED", self, self.RefreshHeroList)
end

-- ============================================================
-- 数据刷新
-- ============================================================

function UI_HeroSelectPanel:RefreshHeroList()
    local heroList = {
        { Name = "剑圣",   Level = 10, IconID = 1 },
        { Name = "法师",   Level = 8,  IconID = 2 },
        { Name = "弓箭手", Level = 12, IconID = 3 },
        -- ... 可以从 Model 或配置表获取
    }

    if self.m_Helper then
        self.m_Helper:SetData(heroList)
    end
end

-- ============================================================
-- 选中控制
-- ============================================================

--- 选中第 index 个（1-based）
function UI_HeroSelectPanel:SelectHero(index)
    if self.m_Helper then
        self.m_Helper:SetSelectedIndex(index)
    end
end

function UI_HeroSelectPanel:OnClose()
    -- ⚠ 必须调用 Destroy！否则 Wrapper 注册表会泄漏
    if self.m_Helper then
        self.m_Helper:Destroy()
        self.m_Helper = nil
    end
    -- 反注册事件
    -- _GDC.EventManager:UnRegisterEvent("EVENT_HERO_DATA_CHANGED", self)
    UI_HeroSelectPanel.Super.OnClose(self)
end

return UI_HeroSelectPanel
```

---

## 3. 数据更新 API

`ListViewHelper` 提供了多种数据更新方式：

### 全量设置
```lua
-- 直接替换整个数据数组。如果数据量不变会复用 Wrapper 池（性能优先）。
self.m_Helper:SetData(newArray)
```

### 强制重建（全量+新 Wrapper 实例）
```lua
-- 先 SetData 再 RebuildAll：丢弃全部旧 Wrapper UObject，强制每个 Entry 重走 OnRefresh。
-- 适用：数据内容没变但字段原地修改了，需要每个 Entry 都重绑。
self.m_Helper:SetData(dataArray)
self.m_Helper:RebuildAll()
```

### 单条刷新
```lua
-- 刷新第 index 项（用新 Wrapper 替换旧 Wrapper，强制 TileView 重新绑定该条目）
self.m_Helper:RefreshAt(index)
```

### 追加 / 插入数据
```lua
-- 在末尾追加一条
self.m_Helper:AppendItem(newData)
```

### 移除数据
```lua
-- 移除第 index 项
self.m_Helper:RemoveAt(index)
```

### 清空
```lua
-- 清空列表数据（Wrapper 保留在池中，不清 UObject）
self.m_Helper:Clear()
```

### 滚动定位
```lua
-- 滚到第 index 项可见
self.m_Helper:ScrollToIndex(index)
```

### 选中
```lua
-- 选中第 index 项（1-based，传 0 或 nil 取消选中）
self.m_Helper:SetSelectedIndex(index)
-- 获取当前选中数据
local data, index = self.m_Helper:GetSelectedData()
```

---

## 4. 生命周期与内存管理

### Entry 的生命周期

```
NativeConstruct  ──────>  OnCreated()          ← 每个 Widget 实例仅一次
                              │
OnBindData(Wrapper, i) ──>  OnRefresh(data, i)  ← 每次绑定（含复用）
                              │
OnEntryReleased()  ──────>  OnReleased()         ← 滚出可视区、被回收
                              │
（某个时刻再次 OnBindData ──> OnRefresh）         ← 复用进入可视区
                              │
NativeDestruct      ──────>  Destruct()           ← Widget 真正销毁
```

### 宿主 View 的销毁顺序

```lua
function MyView:OnClose()
    -- 1. 先反注册事件
    _GDC.EventManager:UnRegisterEvent("EVENT_XXX", self)

    -- 2. 销毁 ListViewHelper（必须！）
    if self.m_Helper then
        self.m_Helper:Destroy()
        self.m_Helper = nil
    end

    -- 3. 调用父类
    MyView.Super.OnClose(self)
end
```

**为什么必须调用 `Destroy()`？** `ListViewHelper` 维护了一个全局 `_WrapperRegistry`（Wrapper UObject → Helper 的映射表）。如果不注销，Wrapper UObject 被 UE GC 后注册表仍残留引用，下次 `GetHelperByWrapper` 可能拿到悬空指针。

### Entry 的 OnReleased 必须做什么

由于 Entry Widget 会被 TileView 池化复用，**滚出可视区不等于销毁**。`OnReleased` 中必须：

1. **取消事件监听**
   ```lua
   function MyEntry:OnReleased()
       _GDC.EventManager:UnRegisterEvent("EVENT_SYNTHESIS_LIST_CHANGED", self)
       self._released = true
       self.Data = nil
   end
   ```

2. **清除定时器 / 延时任务句柄**

3. **不要做的事**：
   - ❌ 不要清控件委托（`AddClickEvent`/`AddWidgetDelegate` 绑的会在 `Destruct` 自动清）
   - ❌ 不要在 `OnReleased` 里把控件置 nil 或 RemoveFromParent（Entry 还要被复用）
   - ❌ 不要调 `self:Destroy()`（那会真的销毁 Widget）

---

## 5. 常见问题与注意事项

### 5.1 Wrapper 替换机制（关键！）

UE 的 `UListView`/`UTileView` 判断"是否重新绑定 Entry"的依据是 **UObject\* 引用是否改变**，而不是 UObject 内部的字段值。

- `SetData()`：复用旧的 Wrapper UObject，只更新 `.Index` → **不会强制每个 Entry 重绑**
- `RefreshAt(index)`：把第 index 个 Wrapper **替换为全新 UObject** → TileView 认为是新数据，强制重绑
- `RebuildAll()`：所有 Wrapper **整批换新** → 全部强制重绑

因此如果数据内容变了（例如选中标记字段被修改），但数据数组引用没变，需要调 `RebuildAll()` 或 `RefreshAt()` 让 TileView 感知变化。

### 5.2 ListView vs TileView

- **`ListView`**：垂直单列列表，每个条目占满整行
- **`TileView`**：网格布局，支持多列（设置 `Tile Width` / `Tile Height` 控制网格尺寸）

两者都支持虚拟化，使用方式完全一样，`ListViewHelper` 对二者兼容。

### 5.3 选中态的两套系统

项目中有 **两套独立的选中机制**，不要混淆：

| 维度 | 机制 | 用途 |
|------|------|------|
| **视觉选中** | `ListViewHelper:SetSelectedIndex()` | 单选高亮（UI 交互） |
| **业务选中** | 自己维护的 Lua 数据字段 | 多选、合成材料等业务逻辑 |

`BaseListEntryClass` 的 `OnSelected(bSelected)` 对应**视觉选中**。如果业务选中与视觉选中不同步（如合成列表的勾选态），建议完全忽略 `OnSelected` 回调，改为在 `OnRefresh` 里根据业务数据自行刷新勾选视觉。

### 5.4 Entry 的 UnLua 父类

**必须**是 `UnLua.Class("Core.UI.BaseListEntryClass")`，**不能** 是 `BaseViewClass`。

`BaseListEntryClass` 实现了 `OnBindData` → `OnRefresh(data, index)` 的解包逻辑，且生命周期与 ListView 的回收机制配套。如果继承 `BaseViewClass`，收不到 `OnBindData` 回调，列表无法工作。

### 5.5 数据数组的索引约定

所有索引为 **1-based**（Lua 风格），C++ 侧 `GDCListEntryBase::GetItemIndex()` 也做了 `0-based + 1 → 1-based` 的转换。

### 5.6 性能注意事项

- `SetData()` 内部会 `ClearListItems()` + 逐个 `AddItem()`，对于大量数据（>500）可能略有开销，但一般场景够用
- Wrapper UObject 池会随数据量自动扩缩容，不会在每次 `SetData` 时频繁 `NewObject`
- UE 的 ListView/TileView 自带虚拟化，只创建可视区域内的 Entry Widget，数据量再大也不会卡 UI
- 如果需要分批加载（触底加载更多），需要自行监听 ScrollBox 的滚动位置事件来实现（目前项目没有现成的分页加载逻辑）

### 5.7 调试技巧

如果列表没有按预期刷新，按以下顺序排查：

1. Entry 蓝图的 Parent Class 是否正确设为 `GDC List Entry Base`？
2. Entry Lua 首行是否为 `UnLua.Class("Core.UI.BaseListEntryClass")`？
3. 宿主 View 的 `OnClose` 是否调用了 `m_Helper:Destroy()`？
4. 数据变化但列表不刷新 → 试试 `RebuildAll()`（而不是只调 `SetData`）
5. Entry 回收后点击事件异常 → 检查 `OnReleased` 是否反注册了事件

---

## 附录：生产环境示例

以下代码位于项目中，可作为参考模板：

| 文件 | 角色 | 说明 |
|------|------|------|
| `UI_FurnaceEuqipUpSelector.lua` | 宿主 View | 使用 `ListViewHelper` 驱动 TileView，含排序/筛选/刷新 |
| `UI_FurnaceEquip_StorageItem1.lua` | Entry | 继承 `BaseListEntryClass`，含点击/悬停/选中态管理 |
| `UI_FurnaceManagement_AssemblyItem2.lua` | Entry | 同上的另一套 Entry |
| `ListViewHelper.lua` | 核心库 | 完整的内联文档和实现细节 |
| `BaseListEntryClass.lua` | 核心库 | 完整的生命周期钩子说明 |

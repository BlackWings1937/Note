我先补充调研一下 `BattleGlobalAssetUtil` 的依赖（`AssetLoadTracker`、预加载器）以及它在项目里的使用范围，确认是否战斗专属。
`BattleGlobalAssetUtil` 已经被 `Managers/PostProcessEffectManager.lua`（非战斗管理器）使用了，我确认一下它的用法，再顺便看看 World 级的 `GDCAssetManager` 做对比。
这些背景知识我需要严谨一点。先快速查一下 UnLua 官方对 Lua 侧引用与 UE GC 之间关系的说明，避免讲错。
调研完成。下面分两部分回答：先讲清"UE 的 UI 蓝图类型安全持有到底需要什么条件"这个背景知识，再给 `BattleGlobalAssetUtil` 能不能用于非战斗 UI 蓝图的调研结论。

---

## 一、背景知识：UE 里"持有"一个 UI 蓝图类，需要满足哪些条件

### 1.1 先厘清概念：WBP 蓝图 ≠ 一个对象，它是一组对象

一个 `WBP_PickupGhost` 在运行时实际上是**一簇 UE 对象**：

- `WBP_PickupGhost`（`UWidgetBlueprint` 资产，负责编辑器/序列化）
- `WBP_PickupGhost_C`（生成的 `UClass`，即 `UE.UClass.Load("..._C")` 返回的那个，是 `UUserWidget` 的子类）
- CDO（类默认对象）、以及你实例化出来的每个 `UserWidget`

你手里要"安全持有"的，至少是中间的 **UClass**。但 UClass 不是孤岛——它被它的 **Package（`.uasset` 所在的包）** 管理，Package 卸载时，里面所有对象（包括生成的 UClass）都会随之一并销毁。这就是为什么后面会说"双引用"。

### 1.2 UE 的 GC 只认它"看得见"的引用

UE 的垃圾回收以**根集合（Root Set）**为起点做可达性分析：

```mermaid
graph TD
    A["根集合 Root Set<br/>(GEngine/GWorld/AddToRoot/UPROPERTY...)"] --> B["可达 UObject"]
    B --> C["不可达 UObject<br/>→ 标记 Unreachable → PendingKill → 销毁"]
```

只有下面这几种才算"UE 看得见的强引用"，能让对象活下来：

| 持有方式 | 说明 |
|---|---|
| `UPROPERTY()` 字段 | 由某个**可达对象**持有，GC 会顺着追踪。**最推荐** |
| `AddToRoot()` | 对象直接进根集合。能防 GC，但见 1.3 的坑 |
| `FStreamableHandle` / `FSoftObjectPath` 加载句柄 | 流式加载期间持有 |
| `FGCObject` / `TStrongObjectPtr` | C++ 侧的 RAII 保护 |

**关键点：Lua 变量、Lua table、UnLua 的 userdata 绑定，全部不算。** 这正是 `_GetGhostClass` 里那句注释"Lua 侧引用不会阻止 UE GC"、以及 UnLua 官方文档专门给出 `AddToRoot` / `UnLua.Ref` 两个补丁手段的原因。

### 1.3 为什么"类 + AddToRoot"仍然会出问题（你质疑的那段逻辑）

`AddToRoot()` 有它的局限，在你这个报错场景里两个坑都踩中了：

1. **它只护得住 UE 对象本身，护不住 UnLua 的 Lua wrapper。** UnLua 在场景切换等时机有一套自己的"释放 Lua 绑定"逻辑（项目里叫"UnLua 跨场景释放"）。对象本体还活着，但 Lua 侧缓存的 wrapper 已经被标记失效了——下次再调用就是 nil/报错。`GameInstance.lua:145` 的注释就是对这个坑的官方记载：

```143:150:f:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\StartUp\GameInstance.lua
    -- 通过 UGDCGlobalAssetManager（GameInstanceSubsystem）持有强引用，跨场景持久缓存
    -- 注意：不在 Lua 端缓存 UClass wrapper，避免 UnLua 跨场景释放导致后续调用 nil
    local globalAssetMgr = self:_GetGlobalAssetManager()
```

2. **它只护 UClass 对象，不护 Package。** `AddToRoot` 挂住的是 `WBP_PickupGhost_C` 这个对象。如果它所在的 Package 因为没有任何资产引用而被卸载（切场景、GC、编辑器关资源等），生成类会进入 Unreachable/PendingKill，`CreateWidget` 拿一个垂死类就是静默返回 nil——这也解释了为什么"重载类再重试一次"依然失败：`LoadObject` 可能把那个垂死的对象原样返回。

### 1.4 还有一个容易漏的条件：创建时需要有效的 World Context

`UWidgetBlueprintLibrary.Create(WorldContext, WidgetClass, OwningPlayer)` 底层 `CreateWidget` 里，`WorldContext` 取不到有效 World 时**直接返回 nullptr，不抛异常**。所以就算类没问题，`_GDC.OwningGameInstance` 的 wrapper 挂了/没 world，pcall 也拦不住这种"静默返回 nil"，两轮都失败——正是你日志里的现象。

### 1.5 总结：安全持有 UI 蓝图类的完整条件清单

| # | 条件 | 不满足的后果 | 项目里的正确实现 |
|---|---|---|---|
| 1 | **强引用必须落在 UE GC 可见处**（UPROPERTY 字段） | GC 一到对象就没了 | `UGDCGlobalAssetManager::LoadedAssetMap` 的 `UPROPERTY UObject*` |
| 2 | **UClass 与 Package 双持有**（生成类 + 它所在的包都不能卸载） | 类变垂死，Load 回来也是坏的 | `BattleGlobalAssetUtil.LoadClass` 里 `mgr:LoadAsset(class)` + `mgr:LoadAsset(去掉_C的包)` |
| 3 | **Lua 侧每次现取"新鲜 wrapper"**，不做长期缓存 | UnLua 跨场景释放旧 wrapper | 每次 `GetAsset` / `UClass.Load`，而非模块级缓存 |
| 4 | **持有者的生命周期匹配需求** | 跨场景资源放 World 级、单场景资源放 GameInstance 级都会失效/泄漏 | 跨场景用 `UGDCGlobalAssetManager`（GameInstanceSubsystem）；单场景用 `UGDCAssetManager`（WorldSubsystem） |
| 5 | **创建时有有效 World Context** | `CreateWidget` 静默返回 nil | 校验并兜底 GameInstance/UIRoot |

---

## 二、调研结论：`BattleGlobalAssetUtil` 可以用于非战斗模式的 UI 蓝图

**结论：可以，而且它就是本项目事实上的"全局资源通道"，跟战斗没有任何耦合。** 证据如下：

### 2.1 底层完全跨模式

它只依赖三样东西，全部与战斗无关：

- `_GDC.OwningGameInstance`（拿 GameInstance 子系统）
- `UE.UGDCGlobalAssetManager`（GameInstanceSubsystem，**生命周期跟随 GameInstance，天然跨场景跨模式**）
- `AssetLoadTracker`（纯加载计数器，无战斗逻辑）

```25:45:f:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\Battle\BattleGlobalAssetUtil.lua
--- 获取 UGDCGlobalAssetManager 子系统
---@return UGDCGlobalAssetManager|nil
function BattleGlobalAssetUtil.GetManager()
    if _globalMgr then
        local ok, valid = pcall(function() return _globalMgr:IsValid() end)
        ...
```

### 2.2 项目里非战斗代码已经在用它

| 调用方 | 所属模块 | 用途 |
|---|---|---|
| `PostProcessEffectManager` | `Managers/`（经营模式管理器） | `BattleGlobalAssetUtil.LoadAsset(FROZEN_CFG.MaterialPath)` 加载后处理材质 |
| `PersistentAssetPreloader` | `StartUp/`（登录界面阶段启动） | `LoadAssetsBatchAsync` 批量预载所有跨场景资源 |
| `LevelTransitionLoader` | `StartUp/` | 过场加载进度追踪 |

其中 `PostProcessEffectManager` 是最直接的先例：**一个非战斗 Manager 直接 `require("Battle.BattleGlobalAssetUtil")`**，说明模块名里的 "Battle" 只是历史命名。

### 2.3 `LoadClass` 恰好满足上面清单里的 1、2、3 条

```71:88:f:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\Battle\BattleGlobalAssetUtil.lua
function BattleGlobalAssetUtil.LoadClass(classPath)
    if not classPath or classPath == "" then return nil end
    AssetLoadTracker.Register(1)
    local mgr = BattleGlobalAssetUtil.GetManager()
    if mgr then
        mgr:LoadAsset(classPath)                    -- ① 类本身进 UPROPERTY 强持有
        local packagePath = classPath:gsub("_C$", "")
        if packagePath ~= classPath then
            mgr:LoadAsset(packagePath)              -- ② 去掉 _C 的 Package 也强持有（双引用）
        end
    end
    local cls = UE.UClass.Load(classPath)           -- ③ 每次返回全新 wrapper
    AssetLoadTracker.Complete(1)
    return cls
end
```

### 2.4 "GetAsset 返回的 UObject 能直接喂给 CreateWidget"这条链路已被项目验证

`GameInstance:_GetOrCreateTransitionWidget` 就是现成的成功案例：

```225:229:f:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\StartUp\GameInstance.lua
    -- 每次现取 UClass：UE 端由 UGDCGlobalAssetManager 强引用，Lua 端每次拿到的都是新鲜 wrapper
    local globalAssetMgr = self:_GetGlobalAssetManager()
    local widgetClass = globalAssetMgr and globalAssetMgr:GetAsset(TRANSITION_WIDGET_ASSET_PATH, true) or nil
    if widgetClass then
        self._TransitionWidget = UE.UWidgetBlueprintLibrary.Create(self, widgetClass, nil)
```

### 2.5 使用时的注意点

1. **引用计数是"只加不减"**：`LoadClass` 每调用一次 `RefCount` +2（类 + 包）。对用户低频的拖拽 Pickup 没影响，但更规范的做法是**启动预载一次（加进 `PersistentAssets.Classes`），运行时用 `GetAsset` 现取**（不增计数）。这也是 `PersistentAssets.lua` 的设计意图。
2. **资源整局驻留**：它适合"小且热点"的 UI 类；不适合一次性、数量多的资源（那些应该用 World 级的 `UGDCAssetManager` 并配对 `Unload`）。
3. **依赖 `_GDC.OwningGameInstance` 有效**：如果 GameInstance 的 wrapper 也被释放，`GetManager` 会拿不到子系统。所以结合上一轮的方案，PickupManager 里仍建议保留"上下文兜底"（UIRoot 作为 WorldContext）这一层防御。

---

### 结合到 PickupManager 的最终推荐写法

```lua
--- 加载幽灵图标 Blueprint Class
--- 走 UGDCGlobalAssetManager（GameInstanceSubsystem）跨场景强引用持有：
---   - 优先取已驻留类（预载后 0 IO、不增引用计数）
---   - 未驻留则 LoadClass 兜底（同步加载 + Class/Package 双引用）
---   - Lua 侧每次现取新鲜 wrapper，规避 UnLua 跨场景释放
function PickupManager:_GetGhostClass()
    local BattleGlobalAssetUtil = require("Battle.BattleGlobalAssetUtil")
    local cls = nil
    local mgr = BattleGlobalAssetUtil.GetManager()
    if mgr then
        cls = mgr:GetAsset(GHOST_BP_PATH) -- 已预载则直接命中，不增加 RefCount
    end
    if not cls then
        cls = BattleGlobalAssetUtil.LoadClass(GHOST_BP_PATH) -- 兜底同步加载+持有
    end
    if not cls then
        _GDC.Logger.LogError("PickupManager", "[PickupTrace] 加载幽灵蓝图失败: " .. GHOST_BP_PATH)
        return nil
    end
    return cls
end
```

配合两点就齐了：
- **启动预载**：把 `/Game/UI/FXEffect/WBP_PickupGhost.WBP_PickupGhost_C` 加进 `PersistentAssets.Classes`，登录界面就由 `PersistentAssetPreloader` 异步驻留到 GlobalAssetManager；
- **创建上下文兜底**：`_CreateGhost` 里对 `_GDC.OwningGameInstance` 做有效性校验，失效时降级用 UIRoot 作为 `Create` 的 WorldContext（`UI_Hero_HoverTips.lua` 里 `Create(self, cls)` 已有先例）。

这样条件清单里的 1~5 全部覆盖：强引用在 C++、双引用防包卸载、Lua 每次现取、持有者生命周期匹配（GameInstanceSubsystem）、创建上下文有兜底。

需要我把这套改动落进工程文件的话，切到 craft 模式即可。
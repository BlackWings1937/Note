# 通用飘字模块设计文档

## 1. 概述

通用飘字模块为游戏提供统一的飘字功能，支持多种飘字类型（纯文本、图标+文本等），通过配置表驱动，业务方只需一行代码即可触发飘字。

**核心特点：**
- 世界坐标输入，模块内部自动转屏幕坐标 + 视口裁切
- 配置表驱动：飘字蓝图、曲线资源、随机散开等均可配置
- 对象池复用，按蓝图类型分池
- 集中 Tick 驱动动画，Widget 本身无 Tick 逻辑
- 同屏飘字数量上限控制

## 2. 文件结构

```text
Script/
├── Config/
│   └── FloatingTextConfig.lua    -- 飘字类型配置表
├── Managers/
│   └── FloatingTextManager.lua   -- 飘字管理器
└── Doc/
    └── 飘字模块.md               -- 本文档
```

**UE 侧资产（需在编辑器中创建）：**
```text
Content/UI/3DUI/FT/
├── FT_One.uasset                -- 纯文本飘字蓝图示例（含 TextBlock）
└── ...                           -- 其他飘字类型蓝图

Content/UI/3DUI/FT_Curve/
├── CV_FT_One.uasset             -- 飘字轨迹曲线示例 (CurveVector)
└── ...                           -- 其他曲线资源
```

## 3. 架构设计

### 3.1 数据流

```text
业务逻辑 → SpawnFloatingText(configId, worldPos, params)
                │
                ├── 查配置表 → FloatingTextConfig.Configs[configId]
                ├── 同屏数量上限检查 → 超过 MaxActiveCount 则丢弃
                ├── 快速裁切 → worldPos 不在屏幕内则不创建
                ├── 对象池获取 Widget → 按 WidgetBPPath 分池复用
                ├── Widget:OnSetup(params) → 蓝图初始化显示内容
                └── 加入 ActiveTexts 活跃列表
                        │
                        ↓ (每帧 OnUpdate)
                ├── 世界坐标 → 屏幕坐标
                ├── 视口裁切（不在屏幕内则 Collapsed）
                ├── 采样曲线（轨迹/缩放/透明度）
                ├── SetRenderTranslation / Scale / Opacity
                └── 生命周期结束 → 回收到对象池
```

### 3.2 为什么逻辑放 Lua 而非 C++ Subsystem

| 因素 | C++ Subsystem | Lua BaseManager |
|------|---------------|-----------------|
| Tick 调度 | 引擎原生 Tick | ManagerManager 集中调度，效果等价 |
| 性能 | 略优 | 几十个飘字的 Lua 循环开销极小 |
| 开发效率 | 需编译 C++ | 热更新，改 Lua 即时生效 |
| 项目一致性 | 与现有 Manager 体系脱节 | 完美融入 BaseManager 架构 |

### 3.3 性能优化策略

1. **对象池复用**：避免频繁创建/销毁 Widget（GC 压力）
2. **RenderTranslation 定位**：不改 Slot Position，避免触发 Layout Rebuild
3. **双重裁切**：Spawn 时快速裁切 + Tick 中持续裁切
4. **同屏上限**：超过 MaxActiveCount 直接丢弃新飘字
5. **曲线懒加载**：首次使用某类飘字时才加载对应曲线资源
6. **Widget Class 缓存**：蓝图 Class 只加载一次

## 4. 配置表说明

### 4.1 FloatingTextConfig.lua

```lua
FloatingTextConfig.MaxActiveCount = 50  -- 同屏飘字最大数量

FloatingTextConfig.Configs = {
    ["FT_One"] = {
        Duration            = 10.0,                   -- 持续时间（秒）
        WidgetBPPath        = "/Game/UI/3DUI/FT/FT_One.FT_One_C",  -- 表现蓝图路径
        TrajectoryCurvePath = "CurveVector'/Game/UI/3DUI/FT_Curve/CV_FT_One.CV_FT_One'", -- 轨迹曲线
        ScaleCurvePath      = nil,                    -- 缩放曲线（可选）
        AlphaCurvePath      = nil,                    -- 透明度曲线（可选）
        TrajectoryRate      = 100,                    -- 曲线1单位 = 100像素
        RandomSpreadX       = 0,                      -- 水平随机散开（像素）
        RandomSpreadY       = 0,                      -- 垂直随机散开（像素）
    },
}
```

### 4.2 配置项详解

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| Duration | number | ✅ | 飘字存活时间（秒） |
| WidgetBPPath | string | ✅ | 飘字表现蓝图路径（带 `_C` 后缀） |
| TrajectoryCurvePath | string\|nil | ❌ | 轨迹曲线（CurveVector），X/Y 为屏幕偏移（实际像素 = 曲线值 × TrajectoryRate） |
| ScaleCurvePath | string\|nil | ❌ | 缩放曲线（CurveFloat），nil 则保持 1.0 |
| AlphaCurvePath | string\|nil | ❌ | 透明度曲线（CurveFloat），nil 则保持 1.0 |
| TrajectoryRate | number | ❌ | 轨迹曲线纵轴映射倍率：曲线 1 单位 = Rate 个像素，默认 `1` |
| RandomSpreadX | number | ❌ | 同一点多个飘字的水平随机散开范围（像素），默认 0 |
| RandomSpreadY | number | ❌ | 同一点多个飘字的垂直随机散开范围（像素），默认 0 |

### 4.3 曲线资源约定

- **轨迹曲线（CurveVector）**：时间轴 `0.0 ~ 1.0`（归一化），X/Y 值为屏幕像素偏移，Z 未使用
- **缩放曲线（CurveFloat）**：时间轴 `0.0 ~ 1.0`，值为缩放倍数（1.0 = 原始大小）
- **透明度曲线（CurveFloat）**：时间轴 `0.0 ~ 1.0`，值为不透明度（1.0 = 完全不透明，0.0 = 完全透明）

## 5. 飘字蓝图制作规范

### 5.1 蓝图要求

每个飘字蓝图（UMG Widget Blueprint）需要：

1. 在 UMG 中布局好 UI 元素（TextBlock、Image 等）
2. **实现 `OnSetup(params)` 方法**：接收业务参数，设置显示内容

### 5.2 示例：纯文本飘字蓝图 UnLua 脚本

```lua
-- FT_One.lua
local FT_One = UnLua.Class()

--- 由 FloatingTextManager 在 Spawn 时调用
---@param params table { Text = string }
function FT_One:OnSetup(params)
    if self.Txt and params.Text then
        self.Txt:SetText(params.Text)
    end
end

return FT_One
```

## 6. 业务调用示例

```lua
-- 业务代码中直接调用 Manager 接口：
_GDC.FloatingTextManager:SpawnFloatingText(
    "FT_One", 
    worldPos, 
    { Text = "Hello" }
)
```

**GM 测试指令支持：**
在游戏中可以使用 GM 指令测试飘字：
`spawn_ft <x> <y> <z> [text]`
例如：`spawn_ft 100 200 300 暴击-999`

## 7. 注意事项

1. **Manager 注册时机**：`FloatingTextManager.New()` 在 require 时执行，自动注册到 `ManagerManager`。FX 层 Panel 采用懒加载，不依赖 UIManager 初始化顺序。

2. **ProjectWorldToScreen 返回值**：UnLua 中 `UGameplayStatics.ProjectWorldToScreen` 的签名是传入 `(PC, WorldPos, ScreenPos, bPlayerViewportRelative)`，其中 ScreenPos 是通过 out 参数 `FVector2D()` 接收的，并返回 bool 表示是否在屏幕内。

3. **同屏上限策略**：当前采用简单丢弃策略（超过上限不创建）。如需更精细的控制（如按优先级淘汰），可扩展配置表增加 Priority 字段。

4. **对象池上限**：当前对象池无上限。如果某种飘字一次性大量创建后再也不用，池中可能残留较多 Widget。后续如有需要可增加每个池的最大容量。


这是一份为你量身定制的**《UE5 + UnLua 高效场景飘字系统开发指导文档》**。你可以直接将这份文档发送给其他 AI（或开发人员），他们能根据这份文档零偏差地实现出符合你要求的高性能架构。

---

# UE5.x + UnLua 高效场景飘字系统开发指导文档

## 1. 模块概述与核心目标
本项目旨在开发一个适用于虚幻引擎 5 (结合 UnLua) 的场景飘字（Floating Combat Text, FCT）模块，用于显示伤害、治疗、金币获取等信息。
*   **极致性能**：支持同屏大量飘字（100+）而不引起掉帧。
*   **数据驱动**：策划/美术可通过引擎曲线（Curve）自由定制飘字轨迹、缩放、透明度，**完全无需修改代码**。
*   **易用性**：高层逻辑仅在 Lua 中维护一张配置表，并在需要时调用一次 `Spawn` 接口即可。

## 2. 背景知识与开发避坑指南（严格遵守）
为了保证性能，必须**严禁**以下常见的新手错误做法：
1.  **禁止使用 Actor + WidgetComponent**：`AActor` 开销极大，且场景树 Transform 更新极耗费 CPU。飘字必须是纯 2D UMG。
2.  **禁止修改 Canvas Slot Position**：直接修改 UMG 的 Slot 坐标会触发底层 Layout Rebuild（UI重排），导致严重卡顿。必须使用 **Render Transform** (`SetRenderTranslation`)。
3.  **禁止在 UMG 中开启 Tick**：成百上千的 UI Tick 是性能杀手。必须剥离 UMG 的 Tick，交由 C++ Manager 统一在一个循环中计算并更新。
4.  **禁止频繁 Create/Destruct Widget**：必须实现**对象池 (Object Pool)**，飘字消失后隐藏并回收，下次直接复用。

## 3. 架构设计图
```text
[Lua 业务逻辑] (如: 怪物受击、拾取金币)
       │
       ▼ (传递位置、文本、配置ID)
[C++ UFloatingTextSubsystem] (TickableWorldSubsystem)
       │
       ├─► 读取 [FFloatingTextConfig] (包含曲线资产的配置)
       │
       ├─► 从 [Widget Pool] 中获取空闲的 UFloatingTextWidget
       │
       └─► 将其加入 [ActiveTexts] 活跃数组
              │
              ▼ 每帧集中 Tick (C++)
       1. 将 3D 世界坐标投影到 2D 屏幕坐标
       2. 计算生命周期进度 (Normalized Time: 0.0 ~ 1.0)
       3. 采样 UCurveVector / UCurveFloat 获取当前帧的 偏移/缩放/透明度
       4. 调用 UMG 的 SetRenderTranslation/Scale/Opacity 渲染到屏幕
```

---

## 4. 关键代码示例与开发路径

### 步骤一：定义数据结构与表现配置 (C++)
创建一个配置结构体，用于承载设计师画好的曲线。时间的推进会被映射为 `0.0` 到 `1.0`，去采样这些曲线。

```cpp
// FloatingTextTypes.h
#pragma once
#include "CoreMinimal.h"
#include "Curves/CurveVector.h"
#include "Curves/CurveFloat.h"
#include "FloatingTextTypes.generated.h"

USTRUCT(BlueprintType)
struct FFloatingTextConfig
{
    GENERATED_BODY()

    UPROPERTY(EditAnywhere, BlueprintReadWrite) float Duration = 1.5f;
    UPROPERTY(EditAnywhere, BlueprintReadWrite) FLinearColor TextColor = FLinearColor::White;
    UPROPERTY(EditAnywhere, BlueprintReadWrite) int32 FontSize = 24;

    // 核心：数据驱动曲线
    // X, Y 用于屏幕坐标偏移
    UPROPERTY(EditAnywhere, BlueprintReadWrite) UCurveVector* TrajectoryCurve = nullptr;
    UPROPERTY(EditAnywhere, BlueprintReadWrite) UCurveFloat* ScaleCurve = nullptr;
    UPROPERTY(EditAnywhere, BlueprintReadWrite) UCurveFloat* AlphaCurve = nullptr;
};
```

### 步骤二：创建 Dumb Widget (C++)
创建一个纯粹的显示容器，没有任何逻辑和 Tick。

```cpp
// FloatingTextWidget.h
UCLASS()
class UFloatingTextWidget : public UUserWidget
{
    GENERATED_BODY()
public:
    UPROPERTY(meta = (BindWidget))
    class UTextBlock* MainText;

    void SetupDisplay(const FString& InText, const FFloatingTextConfig& InConfig);
};
```

### 步骤三：实现核心 Subsystem 管理器 (C++)
继承自 `UTickableWorldSubsystem`，负责对象池和集中式 Tick 渲染。

```cpp
// FloatingTextSubsystem.h
struct FActiveFloatingText
{
    UFloatingTextWidget* Widget;
    FVector WorldOriginLocation; // 产生飘字时的3D世界坐标
    FVector2D RandomOffset;      // 用于将同一点的多个飘字打散
    float ElapsedTime;
    FFloatingTextConfig Config;
};

UCLASS()
class UFloatingTextSubsystem : public UTickableWorldSubsystem
{
    GENERATED_BODY()
public:
    virtual void Tick(float DeltaTime) override;
    virtual TStatId GetStatId() const override { return TStatId(); }

    // 暴露给 Lua 的入口
    UFUNCTION(BlueprintCallable, Category = "UI|FloatingText")
    void SpawnFloatingText(FVector WorldLoc, const FString& Text, const FString& ConfigId);

private:
    TArray<FActiveFloatingText> ActiveTexts;
    TArray<UFloatingTextWidget*> WidgetPool;
    
    // 配置缓存 (可从 DataTable 或 Lua 注册过来)
    TMap<FString, FFloatingTextConfig> ConfigCache; 
    
    UFloatingTextWidget* GetOrCreateWidget();
};
```

**极其关键的集中式 Tick 实现逻辑：**

```cpp
// FloatingTextSubsystem.cpp
void UFloatingTextSubsystem::Tick(float DeltaTime)
{
    APlayerController* PC = GetWorld()->GetFirstPlayerController();
    if (!PC) return;

    for (int32 i = ActiveTexts.Num() - 1; i >= 0; --i)
    {
        FActiveFloatingText& Item = ActiveTexts[i];
        Item.ElapsedTime += DeltaTime; // 可在此处乘以全局更新频率

        // 1. 生命周期检查与对象池回收
        if (Item.ElapsedTime >= Item.Config.Duration)
        {
            Item.Widget->SetVisibility(ESlateVisibility::Collapsed);
            WidgetPool.Add(Item.Widget);
            ActiveTexts.RemoveAtSwap(i);
            continue;
        }

        // 2. 3D 到 2D 转换
        FVector2D ScreenPos;
        if (PC->ProjectWorldLocationToScreen(Item.WorldOriginLocation, ScreenPos))
        {
            // 3. 计算归一化时间 (0.0 ~ 1.0)
            float TimeRatio = Item.ElapsedTime / Item.Config.Duration;
            
            // 4. 采样设计师配置的曲线
            FVector Offset = Item.Config.TrajectoryCurve ? Item.Config.TrajectoryCurve->GetVectorValue(TimeRatio) : FVector::ZeroVector;
            float Scale = Item.Config.ScaleCurve ? Item.Config.ScaleCurve->GetFloatValue(TimeRatio) : 1.0f;
            float Alpha = Item.Config.AlphaCurve ? Item.Config.AlphaCurve->GetFloatValue(TimeRatio) : 1.0f;

            // 5. 应用到 UI (绝对禁止使用 Slot Position，必须使用 Render 接口)
            FVector2D FinalPos = ScreenPos + FVector2D(Offset.X, Offset.Y) + Item.RandomOffset;
            Item.Widget->SetRenderTranslation(FinalPos);
            Item.Widget->SetRenderScale(FVector2D(Scale, Scale));
            Item.Widget->SetRenderOpacity(Alpha);
            
            if (!Item.Widget->IsVisible())
                Item.Widget->SetVisibility(ESlateVisibility::HitTestInvisible);
        }
    }
}
```

### 步骤四：UnLua 高层接入与配置
使用 Lua 作为配置表与业务调用方。

**Lua 配置表 (`FloatingTextConfigs.lua`):**
```lua
return {
    ["DamageNormal"] = {
        Duration = 1.0,
        TrajectoryCurvePath = "CurveVector'/Game/UI/Curves/CV_DamageNormal.CV_DamageNormal'",
        ScaleCurvePath = "CurveFloat'/Game/UI/Curves/CF_PopScale.CF_PopScale'",
        AlphaCurvePath = "CurveFloat'/Game/UI/Curves/CF_FadeOut.CF_FadeOut'",
        TextColor = {R=1, G=1, B=1, A=1},
        FontSize = 24
    },
    ["Heal"] = {
        Duration = 1.5,
        TrajectoryCurvePath = "CurveVector'/Game/UI/Curves/CV_FloatUp.CV_FloatUp'",
        TextColor = {R=0, G=1, B=0, A=1},
        FontSize = 28
    }
}
```
*注：实际工程中，建议在 C++ 初始化时解析此表，通过 `LoadObject<UCurveBase>` 加载曲线资产并存入 `ConfigCache`，避免每次 Spawn 时的 IO 开销。*

**Lua 业务调用侧 (`Monster.lua`):**
```lua
require "UnLua"

function Monster:OnTakeDamage(Damage, HitLoc)
    local Subsystem = UE.UWorld.GetSubsystem(self:GetWorld(), UE.UFloatingTextSubsystem)
    if Subsystem then
        -- 仅需一行代码完成调用，无需关心UI细节
        Subsystem:SpawnFloatingText(HitLoc, "-" .. math.floor(Damage), "DamageNormal")
    end
end
```

## 5. 设计师工作流指导 (给策划/美术)
系统完成后，开发人员无需再介入新飘字的开发。设计师工作流如下：
1. 在 UE 中右键创建 `CurveVector` (轨迹) 或 `CurveFloat` (缩放/透明度)。
2. 确保曲线的 **X轴范围是 0.0 到 1.0**。
3. `CurveVector` 中，Y 负值代表屏幕向上偏移，X 负责左右偏移。
4. 将建好的曲线资产路径填入 Lua 配置表或对应的 UE 数据表中。
5. 运行游戏即可实时查看效果。
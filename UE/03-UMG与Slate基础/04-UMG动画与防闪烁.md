# 3.4 UMG 动画与防闪烁

> `PlayAnimation` 创建播放器后只把首帧评估排进 TickManager，属性真正写入发生在后续 PreTick；在“旧状态仍可见、首帧尚未生效”的窗口里，就会出现一帧闪烁。

## 背景

CommonUI 栈式管理下，主界面被 push 到栈后播放退场动画；子界面关闭、主界面 pop 回前台时播放入场动画。典型闪烁流程：

```text
1. 打开主界面，正常显示
2. 打开子界面，主界面播放退场动画，位置移出屏幕或透明度归零
3. 关闭子界面，主界面重新激活
4. 在入场动画首帧生效之前，主界面短暂显示上一段退场动画的末状态
5. 下一帧入场动画开始，视觉上出现“跳一下”
```

闪烁只持续一帧，但非常显眼。它不是因为动画资源本身有问题，而是因为动画首帧的属性写入晚于当前帧的 Paint。

## 核心原理

### PlayAnimation 的异步评估

UMG 的 Widget Animation 由 `UUMGSequenceTickManager` 统一驱动。在项目使用的引擎版本中，调用 `PlayAnimation` 时，引擎创建 `UUMGSequencePlayer` 并注册到活动播放器列表，但不会立刻把 frame 0 的属性写进子控件：

```cpp
// UUserWidget::PlayAnimation 简化示意
UUMGSequencePlayer* UUserWidget::PlayAnimation(
    UWidgetAnimation* InAnim, float StartAtTime, int32 NumLoopsToPlay,
    EUMGSequencePlayMode::Type PlayMode, float PlaybackSpeed,
    bool bRestoreState)
{
    UUMGSequencePlayer* Player = NewObject<UUMGSequencePlayer>(this);
    Player->Init(InAnim, StartAtTime, NumLoopsToPlay, PlayMode, PlaybackSpeed);

    if (UUMGSequenceTickManager::Get(this))
    {
        UUMGSequenceTickManager::Get(this)->AddPlayer(Player);
    }

    return Player;
}
```

播放器注册后，属性评估发生在 Slate 的 PreTick 阶段：

```mermaid
flowchart TD
    A["业务代码调用 PlayAnimation"] --> B["创建 UUMGSequencePlayer"]
    B --> C["注册到 UUMGSequenceTickManager"]
    C --> D["当前调用栈返回<br/>frame 0 尚未写入"]
    D --> E["Slate PreTick"]
    E --> F["TickManager 遍历 ActivePlayers"]
    F --> G["Player->Update(frame 0)"]
    G --> H["写入 RenderTransform / Opacity 等属性"]
    H --> I["Slate Paint"]
    I --> J["屏幕上出现首帧状态"]
```

在这个模型下，调用 `PlayAnimation` 当帧的 Paint 可能早于 TickManager 的评估，也可能读到上一段动画残留的属性。

### 闪烁为什么发生

以 `UI_MainPage` 的入场动画为例：

| 时间点 | 子控件状态 |
|---|---|
| 入场 frame 0 | `Translation = (-1920, 0)`，位于屏幕外 |
| 入场末帧 | `Translation = (0, 0)`，正常位置 |
| 退场动画结束后 | `Translation = (-1920, 0)` 或 `Opacity = 0` |

从子界面返回时，CommonUI 先把主界面恢复为可见，随后 `BP_OnActivated` 调用 `PlayAnimation(Start)`。此时：

- 主界面的旧状态仍可能是“退场末帧”或设计期默认态。
- 入场 frame 0 还没写入。
- 如果这一帧就执行 Paint，用户会看到错误状态。

```text
Frame N:
  CommonUI 恢复 Visible
  BP_OnActivated()
    PlayAnimation(Start)   ← 仅注册
  Slate Paint
    子控件仍是旧状态       ← 闪烁

Frame N+1:
  Slate PreTick
    TickManager Update(0)  ← frame 0 生效
  Slate Paint
    子控件位于屏幕外，入场开始
```

### RenderOpacity 的乘法合成

`RenderOpacity` 不是单个子控件的透明度，而是沿控件树逐层相乘：

```text
父节点 RenderOpacity = 0.5
  └─ 子节点 RenderOpacity = 1.0
       └─ 最终 opacity = 0.5 × 1.0 = 0.5

根节点 RenderOpacity = 0
  └─ 子树内部无论 opacity 是多少
       └─ 最终 opacity = 0
```

因此，在根节点设置 `SetRenderOpacity(0)` 可以让整棵子树在当前帧完全透明，而不需要逐个隐藏子控件。它只影响合成，不触发布局重排。

## 用法

### 防闪方案：SetRenderOpacity + AddFrame 双缓冲

核心步骤：

1. 非首次激活时，当前帧把根节点 `RenderOpacity` 设为 0。
2. 正常调用 `PlayAnimation(Start)`，让播放器注册到 TickManager。
3. 用 `AddFrame(1)` 预约下一帧回调。
4. 下一帧 TickManager 评估完 frame 0 后，回调把 `RenderOpacity` 恢复为 1。

```mermaid
sequenceDiagram
    participant U as 用户
    participant C as 子界面
    participant S as CommonUI
    participant M as 主界面
    participant T as TickManager
    participant R as Slate
    participant F as FrameTimer

    U->>C: 点击关闭
    C->>S: Pop
    S->>M: BP_OnDeactivated
    M->>M: 清理 _activateRestoreTimer
    M->>T: PlayAnimation(End) 注册

    U->>S: 返回主界面
    S->>M: BP_OnActivated
    M->>M: SetRenderOpacity(0)
    M->>T: PlayAnimation(Start) 注册
    M->>F: AddFrame(1, 恢复回调)
    M->>R: 当前帧 Paint
    Note over R: 根节点 opacity = 0，整棵树不可见

    T->>T: 下一帧 PreTick，Update(0)
    T-->>M: frame 0 写入子控件
    F->>M: 下一帧回调
    M->>M: SetRenderOpacity(1)
    M->>R: 下一帧 Paint
    Note over R: 子控件在屏外，透明度恢复，入场开始
```

### BP_OnDeactivated：清理恢复定时器

```lua
function UI_MainPage:BP_OnDeactivated()
    -- 取消上一次 Activate 残留的恢复定时器。
    -- 否则它可能在退场动画期间把 opacity 拉回 1，
    -- 破坏 End 动画期望的淡出状态。
    if self._activateRestoreTimer then
        self._activateRestoreTimer:Stop()
        self._activateRestoreTimer = nil
    end

    self:_PlayEndAnim()
end
```

如果不在 Deactivate 时清理，会出现如下时序：

```text
Frame N:   Activate → 注册“下一帧恢复 opacity = 1”
Frame N+5: 用户快速打开子界面 → Deactivate → 播放 End 淡出
Frame N+6: 残留定时器触发 → SetRenderOpacity(1)
           → End 动画的淡出被强行打断
```

### BP_OnActivated：防闪核心

```lua
function UI_MainPage:BP_OnActivated()
    if not self._bOpened then
        -- 首次打开时，OnOpen 尚未执行，子控件可能还未初始化。
        -- 动画由 OnOpen 末尾负责播放。
        return
    end

    -- 1. 当前帧整棵子树透明
    local bOpacityHidden = false
    if self.SetRenderOpacity then
        pcall(function()
            self:SetRenderOpacity(0)
            bOpacityHidden = true
        end)
    end

    -- 2. 正常播放入场动画，仅注册到 TickManager
    self:_PlayStartAnim("BP_OnActivated")
    self:RefreshIncident()

    -- 3. 清理旧定时器，预约下一帧恢复
    if self._activateRestoreTimer then
        self._activateRestoreTimer:Stop()
        self._activateRestoreTimer = nil
    end

    if bOpacityHidden and _GDC.TimerManager and _GDC.TimerManager.AddFrame then
        self._activateRestoreTimer = _GDC.TimerManager:AddFrame(1, self, function(selfRef)
            selfRef._activateRestoreTimer = nil
            if selfRef and selfRef.SetRenderOpacity then
                pcall(function() selfRef:SetRenderOpacity(1) end)
            end
        end)
    end

    -- 4. 兜底：定时器建立失败时当帧恢复，避免界面永久透明
    if bOpacityHidden and not self._activateRestoreTimer and self.SetRenderOpacity then
        pcall(function() self:SetRenderOpacity(1) end)
    end
end
```

几个细节：

- `_bOpened` 用于区分首次打开和从子页面返回。源文档未给出它的赋值位置，按“首次打开由 OnOpen 末尾播放动画”的约定，应在 OnOpen 完成时置为 `true`。
- `pcall` 防止 Widget 正在销毁时调用 `SetRenderOpacity` 抛错。
- `AddFrame(1)` 表示下一帧。若定时器系统不可用，必须当帧恢复透明度，不能留下永久透明的界面。
- 每次 Activate 先停旧定时器，避免快速切换时多个恢复回调叠加。

### _PlayStartAnim：动画播放

```lua
function UI_MainPage:_PlayStartAnim(caller)
    local anim = self.Anim_MainPage_Start
    if not anim then
        return
    end

    -- 同帧去重，避免多个事件同时触发播放
    local now = UE.UKismetSystemLibrary.GetGameTimeInSeconds(self)
    if self._lastStartAnimTime and (now - self._lastStartAnimTime) < 0.05 then
        return
    end
    self._lastStartAnimTime = now

    -- 停止可能仍在播放的反向动画和自身
    if self:IsAnimationPlaying(self.Anim_MainPage_End) then
        self:StopAnimation(self.Anim_MainPage_End)
    end
    if self:IsAnimationPlaying(anim) then
        self:StopAnimation(anim)
    end

    if now < 0.1 then
        -- 首次打开：Widget 尚未 Tick，直接跳到末帧，避免从屏幕外开始
        pcall(function()
            local endTime = anim:GetEndTime()
            if endTime and endTime > 0 then
                self:SetAnimationCurrentTime(anim, endTime)
            end
        end)
    else
        -- 非首次返回：正常播放，防闪由 BP_OnActivated 负责
        self:PlayAnimation(
            anim, 0.0, 1, UE.EUMGSequencePlayMode.Forward, 1.0, false)
    end
end
```

`now < 0.1` 是项目内的首次打开判定：游戏时间接近 0 时，Widget 可能还没有进入正常 Tick，直接跳到动画末帧可以避免首次打开时出现异常位移。该判定依赖具体启动流程，不是通用引擎规则。

## 踩坑排查

### 三种失败尝试

| 尝试 | 做法 | 失败原因 |
|---|---|---|
| 隐藏再恢复 | `SetVisibility(Hidden)`，下一帧恢复 `Visible` | CommonUI 在 `BP_OnActivated` 之前已经改过 Visibility，隐藏可能被同帧覆盖；`Hidden` 仍占布局，也不适合作为逐帧缓冲 |
| 手动同步动画时间 | `SetAnimationCurrentTime(anim, 0)` | 部分 UE5 版本内部仍走延迟评估，只标记待评估，不保证当帧写入属性 |
| 假设首帧立即生效 | 调用 `PlayAnimation` 后直接 Paint | frame 0 尚未由 TickManager 写入，Paint 读到旧状态 |

`SetAnimationCurrentTime` 的行为与引擎版本相关。源文档只确认“在本项目使用的版本中不可靠”，未明确所有 UE 版本的统一行为。

### 快速切换时的竞态

| 场景 | 风险 | 处理 |
|---|---|---|
| 入场定时器未触发就再次 Deactivate | 旧定时器把 opacity 拉回 1 | Deactivate 和重复 Activate 都先 Stop 旧定时器 |
| 连续快速开关同一界面 | 多个恢复回调叠加 | 保存单个 `_activateRestoreTimer` 句柄 |
| Widget 正在销毁时恢复 opacity | 访问已释放对象 | `pcall` + 有效性检查 |
| 首次打开就播放入场动画 | 子控件未初始化，动画被覆盖 | `_bOpened` 分支，由 OnOpen 末尾播放 |
| 定时器系统异常 | 界面永久透明 | 建 timer 失败时当帧恢复 opacity |

### 方案边界

- 只适用于**非首次激活**的动画切换。首次打开由 `OnOpen` 负责。
- 入场动画必须存在“不可见/屏幕外/透明”的起始态，才需要防闪。
- 如果动画只改变颜色或缩放，不会出现“旧状态短暂可见”的跳变，可以不使用该方案。
- `AddFrame(1)` 已满足“等待 TickManager 评估 frame 0”的需求；改成 2 帧只会延后显示，不会更正确。
- 该方案依赖“TickManager 先评估、帧回调后执行”的顺序，在项目运行环境中成立；引擎是否对所有版本保证该顺序，源文档未明确。
- 若项目替换了 TickManager 或动画驱动方式，需要重新确认 PreTick 与帧回调的相对顺序。

## 检查清单

- [ ] 能区分首次打开和从子页面返回，首次打开不执行防闪逻辑。
- [ ] 非首次激活时先 `SetRenderOpacity(0)`，再 `PlayAnimation`。
- [ ] 使用 `AddFrame(1)` 在下一帧恢复透明度。
- [ ] 恢复回调保存句柄，Deactivate 和重复 Activate 时清理。
- [ ] 定时器创建失败时有当帧恢复的兜底。
- [ ] `SetRenderOpacity` 调用有 `pcall` 或有效性保护。
- [ ] 播放入场动画前停止反向动画，避免状态叠加。
- [ ] 同帧重复触发有去重，避免重复注册播放器。
- [ ] 快速连续开关压力测试无残留透明或闪烁。
- [ ] 用足量动画时长和真实设备帧率验证，而不是只看编辑器单步。

## 相关章节

- [3.2 Widget 生命周期与切场景管理](02-Widget生命周期与切场景管理.md)：`BP_OnActivated` / `BP_OnDeactivated` 与 Widget 生命周期。
- [3.1 Slate 与 UMG 框架总览](01-Slate与UMG框架总览.md)：Slate PreTick 与 Paint 的帧内顺序。
- [3.7 绘制层级与 NativePaint](07-绘制层级与NativePaint.md)：`RenderOpacity` 与绘制顺序的关系。

## 来源

- `UI_UMG/UMG动画切换闪烁坑点与SetRenderOpacity防闪方案.md`：问题背景、根因剖析、失败尝试、最终修复方案、完整时序图、使用指南与 Checklist。

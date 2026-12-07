# Simple Mesh Widget — 美术使用指南


> **控件名称**：`Simple Mesh Widget`（UMG 面板中位于 `GoldenCity` 分类下）

---

## 一、SimpleMeshWidget是什么？

**SimpleMeshWidget 是一个可以在 UMG 界面里直接显示 3D 模型的 UI 控件。**

- 不需要 RenderTarget、不需要 SceneCapture，模型直接"画"在 UI 图层上
- 支持 **静态网格（StaticMesh）** 和 **骨骼网格（SkeletalMesh + 动画）**
- 只用 **Material Domain = User Interface** 的 UI 材质
- 渲染完全走 Slate 引擎的 2D 路径，和 Image/Text 同级

典型用途：UI 中展示道具 3D 预览、角色头像、卡片装饰、动画图标等。

---

## 二、编辑器参数详解（美术重点关注）

在 UMG Designer 中拖入 `Simple Mesh Widget` 后，Details 面板会出现以下分组：

### 1️⃣ Mesh 分组 —— 模型与材质

| 参数 | 类型 | 说明 | 美术建议 |
|------|------|------|----------|
| **StaticMesh** | 静态网格引用 | 填一个 `.uasset` 静态模型 | 与 SkeletalMesh 二选一，同时填时骨骼优先 |
| **SkeletalMesh** | 骨骼网格引用 | 填一个 `.uasset` 骨骼模型 | 填了后会自动创建内部 SkComp 来驱动蒙皮 |
| **AnimInstanceClass** | 动画蓝图类 | 可选，控制骨骼动画逻辑 | 不填就用 RefPose（T-pose / A-pose） |
| **Materials** | 材质数组 | 每个槽位对应模型的一个 Material Slot | **必须全部是 UI 材质**（见下方材质章节） |
| **MeshTransform** | Transform | 模型在虚拟 3D 空间中的 缩放 / 旋转 / 平移 | 用它调整模型姿态和大小 |

#### ⚠️ StaticMesh 必须勾选一项！

```
StaticMesh 资产详情面板 → Rendering → ☑ Allow CPU Access
```

**不勾选的话模型不会显示！** 控件会在输出日志打印警告：
> `[SimpleMeshWidget] StaticMesh 'xxx' 必须勾选 bAllowCPUAccess 才能在 UI 中渲染。`

这是因为控件的渲染管线是 CPU 端读取顶点数据 → 投影到屏幕 → 提交给 Slate，不是 GPU 渲染。

#### Materials 数组规则

- 数组的 **索引 = 模型的 Material Slot Index**
- 模型有 N 个 Material Slot，这里就要填 N 个材质（可以相同也可以不同）
- 某个槽位留空 / 填 null → 该部分三角形不会被绘制（透明空洞）
- **数量多于 Slot 也没关系**，多出的不会使用；**少了则后面 Slot 会找不到材质**

#### AnimatableMaterials 分组 —— 可在动画轨道里拉参数曲线的材质槽

Details 面板中还有一个 **`Mesh|AnimatableMaterials`** 分组，里面有 5 个具名材质槽：

| 参数 | 类型 | 对应 |
|------|------|------|
| **MaterialSlot0 ~ MaterialSlot4** | `FSlateBrush` | 分别对应 `Materials[0]` ~ `Materials[4]` |

- 它们的作用是**让 `Materials` 前 5 个槽位的材质可以在 UMG 动画轨道里做参数动画**（和 `Image` 控件的材质轨道体验一致）。
- **美术通常不用手动填**：照常配置 `Materials` 即可，控件会在加载/属性同步时自动把材质回填进这些空槽。
- 想动画的槽位**必须先有材质**（自动回填已满足），动画轨道才会枚举到它。
- 具体用法见下方 [材质参数动画](#材质参数动画在-umg-动画轨道里拉曲线) 章节。

> ⚠️ 引擎限制：只有**前 5 个**材质槽（Slot0~4）可被动画；第 6 个及以后正常渲染但无法做参数动画。

---

### 2️⃣ Camera 分组 —— 虚拟相机

这个控件自带一套完整的虚拟相机系统。相机不会真正存在于场景中，只是数学上的投影计算。

| 参数 | 默认值 | 范围 | 说明 |
|------|--------|------|------|
| **bPerspective** | `true` | bool | `true`=透视投影（有近大远小），`false`=正交投影 |
| **FOVDeg** | `45` | 1° ~ 170° | 透视模式下的视场角（Field of View）。值越大 = "广角"，模型变形越明显 |
| **CameraDistance** | `200` | > 0.01 | 相机到模型的距离。**越小模型越大**，反之亦然 |
| **CameraTargetOffset** | `(0,0,0)` | FVector | 相机注视点的偏移。用来把模型"推"到画面中心偏某个方向 |
| **EyeRotation** | `(0,0,0)` | FRotator(Pitch,Yaw,Roll) | 相机绕模型旋转的角度。**程序可每帧修改实现自动旋转展示** |
| **NearZ** | `1` | > 0.01 | 近裁剪面距离。模型比这个更靠近相机的部分会被裁掉 |
| **FarZ** | `10000` | > 1.0 | 远裁剪面距离 |

#### 相机工作方式速记

```
相机位置 = TargetOffset + EyeRotation 旋转向量 * (-Distance, 0, 0)

即：相机始终在模型的 -X 方向，距离为 Distance，
    然后绕 TargetOffset 做 EyeRotation 旋转。
```

**常用调节手段：**
- 模型太大 / 太小 → 调 `CameraDistance`
- 模型偏画面一侧 → 调 `CameraTargetOffset`
- 想看不同角度 → 改 `EyeRotation`（Yaw 绕竖轴转最常用）
- 想要等大无透视（类似 2D 卡片效果）→ 关掉 `bPerspective`

---

### 3️⃣ Render 分组 —— 渲染选项

| 参数 | 默认值 | 说明 | 美术建议 |
|------|--------|------|----------|
| **TintColor** | `White(1,1,1,1)` | 整体颜色叠加 | 可以做整体染色、淡入淡出（调 Alpha） |
| **bCullBackface** | `true` | 是否剔除背面 | **半透明模型建议关掉**，否则只能看到一面 |
| **bReverseWinding** | `false` | 反转正面判定 | 模型整体消失/内外翻转时尝试切换 |
| **DesiredWidgetSize** | `(256,256)` | 控件占用的屏幕像素尺寸 | 决定 UMG 布局中的大小 |

#### bCullBackface 详细说明

- **开启（默认）**：只绘制朝向相机的面（省一半三角形，性能好）
- **关闭**：双面绘制（正反面都可见）

> **半透明场景必关！** 否则旋转到背面时模型会突然消失，非常突兀。
>
> 如果关掉背剔后发现模型"内外反了"（本来该看到外面却看到了里面），把 `bReverseWinding` 打开即可修正。

#### TintColor 的妙用

TintColor 直接乘入每个顶点的颜色（RGBA 全通道）：
- **RGB**：整体变色（比如受伤闪红、品质染色）
- **Alpha**：全局透明度（`A=0` 完全透明，`A=1`完全不透）

程序侧可以通过 `SetEyeRotation()` 之外，也能通过蓝图/Lua 动态改 TintColor 做闪烁、渐隐等效果。

---

## 三、材质制作规范（⭐ 最重要章节）

### 核心铁律

> **SimpleMeshWidget 只支持 Material Domain == User Interface 的材质。**

如果填入了非 UI 材质（比如 Surface / Lighted 等）：
- 控件会打印警告日志
- **该材质会被替换成引擎默认的白色 UI 材质** → 模型变成纯白色

### 如何创建正确的 UI 材质

#### 步骤 1：新建材质

```
内容浏览器 → 右键 → Material → 命名（如 M_UI_PropIcon）
```

#### 步骤 2：设置材质属性

| 属性 | 必填值 | 在哪里设置 |
|------|--------|-----------|
| **Material Domain** | `User Interface` | Details → Material → Material Domain |
| **Blend Mode** | 按需选择 | Details → Material → Blend Mode（见下方说明）|
| **Shading Model** | 无所谓（UI 不算光照） | 保持默认 Unlit 即可 |

#### 步骤 3：Blend Mode 选择指南

| Blend Mode | 效果 | 适用场景 |
|------------|------|----------|
| **Opaque** | 不透明 | 实心道具、不需要透明的模型 |
| **Translucent** | 半透明（传统 alpha 混合） | 玻璃、烟雾、光效、带边缘渐隐的图标 |
| **Additive** | 叠加发光（越叠越亮） | 光晕、能量特效、高光层 |
| **Modulate** | 正片叠底（变暗） | 阴影、暗角、染色罩 |
| **AlphaComposite** | 预乘 alpha | 需要 premultiplied alpha 的后期合成场景 |

#### 步骤 4：基础节点连接示例

##### Opaque（不透明）材质 —— 最简单：

```
[TextureSample (BaseMap)] --> [Base Color]
                              --> Emissive Color   ← 可选：自发光让它在任何背景下都有色
```

> **提示**：UI 材质没有光照计算。如果你想让模型看起来有立体感：
> - 方案 A：直接用一张画好光影的贴图（手绘/烘焙 Lightmap）
> - 方案 B：在材质里用 `Normal` → 简单的 Fresel / Rim 做边缘光
> - 方案 C：用 `Vertex Colors`（如果模型带了顶点色）

##### Translucent（半透明）材质 —— 最常用：

```
[TextureSample (RGB Map)]     --> [Base Color]
                                     --> [Multiply] --> Base Color
[TextureSample (Alpha Map)]                ↑
       R channel  ------------------------┘

[Constant3 (0,0,0)]              --> Emissive Color   ← 或接微弱自发光

Opacity                          <-- [Alpha Map].R     ← 或者 VertexColor.A * Texture.A
```

**关键点：**
- **Output Opacity 节点必须连接**，否则材质会当作 Opaque 处理
- Opacity 可以来自：贴图 alpha 通道、顶点色 alpha、参数节点（程序动态控制）、或它们的组合
- **建议**：`Opacity = VertexColor.A × TextureAlpha`，这样程序可以通过 TintColor.A 做整体淡入淡出

##### Additive（叠加发光）材质：

```
[TextureSample (GlowMap)]        --> Emissive Color
                                         RGB
[Constant (强度, 如 0.5~3)]            ×  ↑
                                       ──┘

Blend Mode = Additive
// Additive 模式下的 Opacity 控制的是"叠加强度"
// 不连 Opacity 则默认全强度
```

### 可用的 UV 和顶点数据

| 数据源 | 说明 | 备注 |
|--------|------|------|
| **TexCoord** (UV0) | 模型自身的第一套 UV | 从 StaticMesh/SkeletalMesh LOD0 直接取 |
| **Vertex Color** | 顶点色 RGBA | 模型需要导出顶点色才有值，否则默认白 |
| **TintColor** | 来自控件的 Render.TintColor | 通过 `Vertex Color` 节点读取，**RGBA 四通道都可用** |

> **注意：只支持 UV0（第一套 UV）**。UV2 / UV3 / UV4 当前不会传入 Slate 顶点。

### 材质中不能用的功能

以下功能在 SimpleMeshWidget 中 **无效或不支持**：

| 功能 | 原因 |
|------|------|
| **World Position Offset** | 顶点已在 CPU 端变换完毕提交给 Slate，GPU 无法再位移 |
| **Tessellation** | Slate 不支持曲面细分 |
| **Subsurface Scattering / SSS** | UI 材质域不支持 |
| **Lightmass / 光照贴图采样** | UI 材质不走场景光照系统 |
| **Scene Texture / After PostProcess** | UI 渲染独立于场景后处理 |
| **Depth / Scene Depth** | Slate 没有深度缓冲 |
| **Normal / Pixel Normal（从几何体）** | 法线信息未传递到 Slate 顶点（**但可以用法线贴图做假光影**） |
| **Mesh Part Masking (Per-Face)** | Slate 按 Triangle 批次提交，不支持单面开关 |

### 法线贴图的使用技巧

虽然几何法线没传过去，但你依然可以用 **法线贴图（Normal Map）** 做细节凹凸感：

```
[TextureSample (NormalMap)]
      RGB --> [FlSampleNormal] --> [Normal]   ← 材质编辑器中创建 Normal 输入
                                            这会让引擎用 Normal Map 计算假光影
```

> 配合微弱的 Emissive 或 Base Color 变化，可以让扁平的 UI 模型看起来有立体浮雕感。

### 材质参数动画（在 UMG 动画轨道里拉曲线）

SimpleMeshWidget 现在支持像 `Image` 控件一样，**在 UMG 蓝图动画（WidgetAnimation）里对材质参数打关键帧**，做出颜色渐变、发光强度起伏、溶解进度等动画效果。

#### 前提条件

1. 要动画的材质必须是**带参数的 UI 材质**（`Material Domain = User Interface`，并暴露 `Scalar Parameter` / `Vector Parameter`）。
2. 材质要填在 `Materials` 的**前 5 个槽位**（对应 `MaterialSlot0~4`），控件会自动把它同步进可动画的具名槽。

#### 操作步骤（美术）

1. 在 UMG Designer 选中含本控件的 UserWidget，打开 **Animations** 面板，新建一个 WidgetAnimation（例如命名 `TestAnim`）。
2. 点 **+ Track** → 选中 `Simple Mesh Widget` 控件 → 会看到 **`MaterialSlot0` ~ `MaterialSlot4`** 这些可加 **Material** 轨道的项。
3. 给目标槽（如 `MaterialSlot0`）添加 **Material** 轨道。
4. 在 Material 轨道下添加该材质暴露的 **Scalar / Vector 参数**轨道，拉关键帧曲线。
5. 点预览即可在编辑器里看到 mesh 材质参数随动画变化；运行时用蓝图/Lua `PlayAnimation` 播放。

#### 工作原理（程序参考）

- UMG 材质轨道只能枚举 widget 上**顶层具名的 `FSlateBrush` 属性**（不进数组），所以控件额外暴露了 `MaterialSlot0~4` 五个 `FSlateBrush`。
- 运行/预览时，Sequencer 会把这些 brush 里的材质自动替换成一个 `MaterialInstanceDynamic(MID)`，并对 MID 的参数打动画。
- 控件每帧检测到"材质对象被换成 MID"后会重建一次 Slate 资源句柄；之后参数曲线变化由材质 render proxy 自动反映，无需重建。
- 渲染取材质的优先级：**`MaterialSlotN` 里的材质 > `Materials[N]`**。槽为空才回退 `Materials[N]`。

> 注意：一旦 `MaterialSlotN` 被填充（包括自动回填），它就是该槽的权威材质来源。若想在编辑器里临时换该槽材质，直接改 `MaterialSlotN`，或清空它以回退到 `Materials[N]`。

---

## 四、模型制作规范

### StaticMesh 要求

| 项目 | 要求 |
|------|------|
| **格式** | UE 静态网格（.uasset） |
| **CPU Access** | **☑ 必须勾选**（StaticMesh 详情 → Rendering → Allow CPU Access） |
| **LOD** | 只读 **LOD0**，更高 LOD 会被忽略 |
| **UV** | 至少有一套 UV（UV0） |
| **面数建议** | UI 场景建议 **< 5000 三角形**（CPU 投影 + 排序有开销） |
| **材质槽数量** | 建议 **≤ 4**（每多一种材质就多一次 Draw Call） |
| **Smooth Group** | 注意 Hard Edge / Soft Edge 会影响背面剔除效果 |

### SkeletalMesh 要求

| 项目 | 要求 |
|------|------|
| **格式** | UE 骨骼网格（.uasset） |
| **LOD** | 只读 **LOD0** |
| **骨骼数** | 无硬性限制，但越多 CPU 蒙皮越慢 |
| **动画驱动** | 通过控件的 `AnimInstanceClass` 或外部程序调用 `GetInternalSkeletalMeshComponent()` 后播放 |

### 通用建议

1. **模型原点（Pivot）放在视觉中心附近** → 方便 CameraTargetOffset 保持默认零就能居中
2. **模型单位保持一致** → 建议用厘米制（UE 默认 1 unit = 1cm），配合默认 CameraDistance=200 调整大小
3. **避免非流形几何（non-manifold）** → 重合的面会导致半透明排序异常
4. **封闭体积优先** → 开放网格（单片面片）在关闭背剔时会暴露内壁

---

## 五、常见问题排查

### ❌ 模型不显示

逐项检查：
1. [ ] StaticMesh/SkeletalMesh 有没有填？
2. [ ] StaticMesh 是否勾选了 **Allow CPU Access**？
3. [ ] Materials 数组有没有填？数量是否 ≥ 模型的 Material Slot 数？
4. [ ] 材质的 **Material Domain** 是不是 `User Interface`？
5. [ ] `CameraDistance` 是不是太小导致模型被 NearZ 裁掉了？（试试加大 Distance 或减小 NearZ）
6. [ ] `bCullBackface=true` 且相机在模型内部？

### ❌ 模型显示但颜色不对 / 变纯白色

- 材质 Domain 不是 User Interface → 被替换成了默认白色 UI 材质
- Materials 数组某槽位为空

### ❌ 模型内外反转 / 穿模

- 切换 **bReverseWinding**
- 或关掉 **bCullBackface**（双面绘制）

### ❌ 半透明模型旋转时有闪烁/排序错误

这是 **画家算法（Painter's Algorithm）的固有局限**：
- 控件内部按三角形平均 Z 远→近排序
- 如果模型自身有**互相穿插的几何**（如交叉的两片叶子），局部必然出错
- **解法**：尽量让模型是"凸包"或"单层壳"；穿插严重的考虑拆成两个 Widget 叠放

### ❌ 动画不播放（SkeletalMesh）

- 检查是否设置了 `AnimInstanceClass` 或程序端是否有播放逻辑
- 控件本身 **不自动播放动画**，需要通过 AnimInstance 或外部代码驱动
- 参考 TestMeshWidget.lua 中的做法：获取 InternalSkComp → SetAnimation → Play

---

## 六、实际使用案例（TestMeshWidget）

项目中 `TestMeshWidget` 是一个完整的参考实现，包含两个 SimpleMeshWidget：

### 案例 1：静态模型持续旋转（EyeRotation 自动旋转）

```lua
-- 每帧累加 Yaw 角度
self._EyeRotYaw = (self._EyeRotYaw + 10 * 0.016) % 360
self.SimpleMeshWidget_103:SetEyeRotation(UE.FRotator(0, self._EyeRotYaw, 0))
```

适用：道具展示、角色卡牌自动环视预览。

**美术配置要点**：
- `StaticMesh` = 你的模型
- `bPerspective` = true（透视才有 3D 感）
- `FOVDeg` = 30~45（小角度更像"产品照"）
- `bCullBackface` = false（360° 旋转要双面可见）

### 案例 2：骨骼动画周期播放（TreeFruit Spawn）

```lua
local skComp = self.SimpleMeshWidget_Anim:GetInternalSkeletalMeshComponent()
skComp:SetAnimationMode(AnimationSingleNode)
skComp:SetAnimation(AnimAsset)
skComp:Play(false)  -- 播一次
```

适用：动画图标、技能特效、待机动画循环展示。

**美术配置要点**：
- `SkeletalMesh` = 你的骨骼模型
- `AnimInstanceClass` = 留空（由程序手动 Play Animation，更可控）
- `Materials[0]` = 带 Alpha 的 Translucent UI 材质（如果动画有渐隐需求）
- `TintColor.A` = 程序可动态调整体透明度

### 案例 3：材质参数动画周期播放（WidgetAnimation TestAnim）

让 `SimpleMeshWidget_103` 每 5 秒重新播放一次蓝图动画 `TestAnim`（该动画在 `MaterialSlot0` 上对材质参数打了关键帧）：

```lua
-- TestAnim 是本 UserWidget 上的 WidgetAnimation，作为属性访问
self:PlayAnimation(self.TestAnim, 0.0, 1)  -- 从头播放一次

-- 周期触发（每 5 秒）
self._TestAnimTimer = _GDC.TimerManager:AddLoopTimer(5.0, self, function(selfRef)
    selfRef:PlayAnimation(selfRef.TestAnim, 0.0, 1)
end)
```

适用：道具高亮呼吸、品质流光、技能就绪闪烁等由材质参数驱动的循环效果。

**美术配置要点**：
- `Materials[0]` = 暴露了 Scalar/Vector 参数的 UI 材质
- 在 UMG 动画面板新建 `TestAnim` → 给 `MaterialSlot0` 加 Material 轨道 → 加参数轨道拉曲线
- 程序侧用 `PlayAnimation(self.TestAnim, ...)` 播放（见上 [材质参数动画](#材质参数动画在-umg-动画轨道里拉曲线) 章节）

---

## 七、性能 Checklist（交给 TA / 程序参考）

| 指标 | 建议值 | 说明 |
|------|--------|------|
| 单控件三角形数 | < 5000 | CPU 端逐顶点变换 + 排序 |
| 单屏 SimpleMeshWidget 数量 | ≤ ~8 | 每个 Widget 占一个 Slate Layer |
| 材质槽数 / 控件 | ≤ 4 | 每次 Switch Material 都是一次 Batch Break |
| SkeletalMesh 骨骼数 | < 60 | CPU 蒙皮复杂度 O(Vertices × Bones) |
| bCullBackface | 尽量开启 | 减少一半三角形提交（除非需要半透明） |

---

## 八、快速上手清单（Copy 给新同事）

拿到一个 SimpleMeshWidget 任务后：

- [ ] 1. 模型导入 UE，**勾选 Allow CPU Access**
- [ ] 2. 新建 Material，Domain 设为 **User Interface**，Blend Mode 按需求选
- [ ] 3. 连接贴图到 Base Color / Emissive / Opacity
- [ ] 4. UMG 中拖入 **Simple Mesh Widget**
- [ ] 5. 填入 StaticMesh / SkeletalMesh
- [ ] 6. Materials 数组填上刚做的材质（注意索引对应）
- [ ] 7. 调整 CameraDistance 让大小合适
- [ ] 8. 调整 EyeRotation 让角度好看
- [ ] 9. 如果半透明 → 关 bCullBackface
- [ ] 10. 如果程序要做动画 → 联系程序对接 GetInternalSkeletalMeshComponent()

---

*文档版本：v1.1 | 最后更新：2026-06-12*
*关联代码：`Source/GoldenCity/UI/MeshWidget/`*
*v1.1 更新：新增材质参数动画支持（AnimatableMaterials 槽 + UMG 动画 Material 轨道），见第三章「材质参数动画」与第六章案例 3。*
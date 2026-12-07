# UE Editor 新增 Bio 碰撞通道操作指南

## 一、为什么需要新建碰撞通道？

我们的 `TraceBio()` C++ 方法使用 `ECC_GameTraceChannel3` 通道进行射线检测。UE 项目默认只有预设的碰撞通道（Visibility、Camera、WorldStatic 等），我们需要手动新建一个名为 **"Bio"** 的自定义通道，使其映射到 `ECC_GameTraceChannel3`，这样射线检测只会命中植物蓝图的碰撞体，不会误命中建筑或其他物体。

---

## 二、新建碰撞通道（Object Channel / Trace Channel）

### 方式一：新建 Trace Channel（推荐）

Trace Channel 专用于射线检测（LineTrace / SweepTrace），适合我们的用途。

**操作步骤：**

1. 打开 UE Editor，进入菜单：**Edit → Project Settings**
2. 在左侧搜索栏输入 `Collision`，或展开 **Engine → Collision**
3. 找到 **Trace Channels** 区域
4. 点击 **New Trace Channel...**
5. 填写：
   - **Name**: `Bio`
   - **Default Response**: `Ignore`（默认所有物体都忽略此通道，只有我们手动配置的植物才响应）
6. 点击 **Accept**

> ⚠️ **注意**：UE 的自定义 Trace Channel 从 `ECC_GameTraceChannel1` 开始按顺序分配。如果你的项目已经有 2 个自定义 Trace Channel（例如 GameTraceChannel1 和 GameTraceChannel2 已被占用），那么新建的 "Bio" 就会自动映射到 `ECC_GameTraceChannel3`。
>
> 如果你不确定当前通道的编号映射，可以查看项目的 `Config/DefaultEngine.ini` 文件中的 `[/Script/Engine.CollisionProfile]` 段落。

### 方式二：新建 Object Channel

如果你需要植物作为一个独立的碰撞对象类型（不仅是射线检测，还涉及物理碰撞），则选择 Object Channel。

1. 同样在 **Engine → Collision** 设置页
2. 找到 **Object Channels** 区域
3. 点击 **New Object Channel...**
4. 填写：
   - **Name**: `Bio`
   - **Default Response**: `Ignore`
5. 点击 **Accept**

---

## 三、确认通道编号映射

新建完毕后，确认 "Bio" 对应的 Channel 编号。

### 方法 A：查看 DefaultEngine.ini

打开项目的 `Config/DefaultEngine.ini`，搜索 `Bio`，你应该能看到类似：

```ini
+DefaultChannelResponses=(Channel=ECC_GameTraceChannel3, DefaultResponse=ECR_Ignore, bTraceType=True, bStaticObject=False, Name="Bio")
```

这说明 "Bio" → `ECC_GameTraceChannel3`，与我们 C++ 代码中使用的一致。

### 方法 B：在 Collision 设置界面数编号

Trace Channels 从上到下排列，第一个自定义 Trace Channel 是 `GameTraceChannel1`，第二个是 `GameTraceChannel2`，以此类推。数一下 "Bio" 排在第几个即可。

> 如果 "Bio" 不是第三个通道，需要修改 C++ 代码中的 `ECC_GameTraceChannel3` 为实际的通道编号。

---

## 四、配置植物蓝图的碰撞

现在需要让植物蓝图（`BP_Bio`）的碰撞体响应我们新建的 "Bio" 通道。

### 步骤 1：打开 BP_Bio 蓝图

1. 在 Content Browser 中找到 `BP_Bio` 蓝图
2. 双击打开蓝图编辑器

### 步骤 2：选中碰撞组件

在蓝图的 Components 面板中，选中用于碰撞检测的组件。通常是：
- **StaticMeshComponent**（如果直接用植物模型本身的碰撞）
- 或者专门添加的 **BoxCollision / SphereCollision / CapsuleCollision** 组件

> 建议为植物添加一个独立的 **SphereCollision** 或 **BoxCollision** 组件作为射线检测用的碰撞体，这样可以精确控制碰撞范围而不受模型复杂度影响。

### 步骤 3：配置 Collision 属性

选中碰撞组件后，在右侧 Details 面板中找到 **Collision** 分类：

1. **Collision Presets** → 选择 `Custom...`（自定义碰撞配置）

2. **Collision Enabled** → 选择 `Query Only (No Physics Collision)`
   - 我们只需要射线查询功能，不需要物理碰撞

3. **Object Type** → 如果你新建的是 Object Channel，选择 `Bio`
   - 如果你新建的是 Trace Channel，Object Type 保持默认的 `WorldStatic` 或 `WorldDynamic` 均可

4. **Collision Responses**（碰撞响应表）：
   - 展开 **Trace Responses** 区域
   - 找到 **Bio** 通道
   - 将响应设置为 **Block** ✅
   - 其他通道可以保持 `Ignore`

### 步骤 4：设置效果示意

最终配置应该是这样的：

```text
Collision Enabled:     Query Only (No Physics Collision)
Object Type:           WorldStatic（或 Bio，如果新建的是 Object Channel）

Trace Responses:
  ├─ Visibility:       Ignore
  ├─ Camera:           Ignore
  ├─ Bio:              Block  ← 关键！只有这个设为 Block
  └─ 其他:             Ignore
```

### 步骤 5：确保 Generate Overlap Events 关闭

如果不需要 Overlap 事件，建议关闭 `Generate Overlap Events`，避免不必要的性能开销。

---

## 五、验证配置是否生效

### 方法 1：编辑器内射线调试

1. 在场景中放置一个 BP_Bio 实例
2. 运行游戏（PIE）
3. 点击植物，查看 Output Log 中是否有：
   ```text
   [TraceBio] 命中: Actor=BP_Bio_C_0
   ```
4. 如果有输出，说明碰撞通道配置正确

### 方法 2：使用 ShowDebug Collision

1. PIE 运行时按 `~` 打开控制台
2. 输入 `show collision` 回车
3. 场景中会显示所有碰撞体的线框
4. 确认植物蓝图上有碰撞体显示

### 方法 3：使用可视化射线

在 C++ 代码的 `TraceBio()` 中临时添加可视化调试（发布前删除）：

```cpp
// 在 SweepSingleByChannel 之后添加
DrawDebugLine(GetWorld(), WorldPos, LineEnd, bHit ? FColor::Green : FColor::Red, false, 2.0f);
if (bHit)
{
    DrawDebugSphere(GetWorld(), HitResult.ImpactPoint, SphereRadius, 12, FColor::Green, false, 2.0f);
}
```

---

## 六、常见问题排查

| 问题 | 原因 | 解决方案 |
|------|------|----------|
| 点击植物无响应 | 碰撞组件的 Bio 通道响应未设为 Block | 检查 Collision Responses |
| 点击其他物体也触发 | 其他蓝图的碰撞体也设了 Bio=Block | 只在 BP_Bio 蓝图上设置 |
| 通道编号不匹配 | 项目中已有其他自定义通道占用了前面的编号 | 检查 DefaultEngine.ini 确认映射 |
| Collision Enabled 为 No Collision | 碰撞完全关闭 | 改为 Query Only |

---

## 七、总结：完整通道映射关系

| 用途 | 碰撞通道 | C++ 枚举 | 使用场景 |
|------|----------|----------|----------|
| 建筑射线检测 | Building | `ECC_GameTraceChannel2` | `TraceBuilding()` |
| 植物射线检测 | Bio | `ECC_GameTraceChannel3` | `TraceBio()` |

两个通道互不干扰：点击时先检测建筑（Channel2），未命中再检测植物（Channel3），形成有优先级的射线检测链。

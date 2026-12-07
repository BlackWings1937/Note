# 从 Unity 到 UE：Actor/组件模型 与 大规模战斗模拟笔记

> 起因：读 SnakeBoard 这个 demo 时的疑问——为什么蛇、食物、围墙全塞在一个 Actor 里？
> 讨论从"一个 demo 的写法"一路延伸到"骑砍 2 千人战场怎么实现"。本文是完整脉络的整理。

---

## 一、Actor ≈ GameObject？这个映射只对了 80%

| Unity | UE |
|---|---|
| GameObject | Actor |
| Component（挂在 GameObject 上） | Component（挂在 Actor 上） |
| Scene（场景树） | World / Level |

区别在**粒度偏好**：

- Unity 习惯"一个逻辑物体 = 一个 GameObject"
- UE 习惯"一个**系统** = 一个 Actor，系统内部的实体只是数据"

SnakeBoard 不是"一条蛇"，它是"贪吃蛇这盘棋"——蛇、食物、墙、计分、移动逻辑都是这盘棋的内部状态。

### 关键：SnakeBoard 只有 5 个渲染组件，不是 n 个

见 `Source/PlayGround/Snake/SnakeBoard.h:46-76`：

- `SnakeHeadMesh` —— 蛇头
- `SnakeBodyMesh` —— **所有**蛇身节段
- `WallMesh` —— **所有**围墙方块
- `FoodMesh` / `FoodEatenFxMesh` —— 食物和吃食特效

前三个是 `UInstancedStaticMeshComponent`（**ISM**）：

> **ISM = 一个组件，一次 draw call，渲染同一个 mesh 的 N 份拷贝。**

蛇身几百节、墙一百多块，共享同一个 Cube mesh，整个棋盘 **3 次 draw call**。

**Unity 对应物：Tilemap**（不会给每个瓦片建 GameObject）；底层等价物是 `Graphics.DrawMeshInstanced` / GPU Instancing。

### 逻辑实体去哪了？在纯数据里

见 `SnakeBoard.h:105-113`：

```cpp
TArray<FIntPoint> SnakeCells;   // 蛇身的格子坐标
FIntPoint FoodCell;             // 食物的格子坐标
```

蛇的每一节只是数组里的一个整数坐标。逻辑层操作 `FIntPoint` 数组，`RebuildInstances()` 把数据"刷"进 ISM——**数据与表现分离**，逻辑层不关心渲染。

### 为什么食物反而用了独立组件？

食物**有动画**（idle 旋转、被吃跳起），需要 `USkeletalMeshComponent`，塞不进 ISM。

> 拆分原则：**按渲染/动画需求拆组件，而不是按逻辑身份拆。**

---

## 二、为什么不拆成 蛇Actor + 食物Actor + Manager？

这个分法在 UE 里完全可以做，demo 没拆是因为对耦合度做了判断。

### 拆开的代价：UE 跨 Actor 通信比 Unity"贵"

Unity 里 `FindObjectOfType<Snake>()` / `GetComponent` / 拖引用都很廉价。UE 里每个通信点都是**显式样板代码**：

- Manager 要持有蛇和食物的引用（SpawnActor 保存或编辑器手拖）
- 蛇吃到食物 → 通知 Manager → 通知食物换位置 → 通知蛇变长……每步都是委托/接口
- 生成顺序要保证
- 食物的格子占用判断需要蛇暴露 `SnakeCells`

对玩具 demo，**通信代码会超过游戏逻辑本身**。合体写法里吃食物就是一句成员函数调用。

### 拆不拆的判断标准：实体有没有"独立的故事线"

贪吃蛇里蛇、食物、墙的生命周期、tick 节奏、空间坐标系完全一致，全都离不开棋盘。拆开就是"一个对象劈成三瓣还互相持有引用"，白付通信成本。

**该拆的信号**（有独立行为/生命周期/碰撞/网络同步）：

- 双人贪吃蛇，两条蛇各自有输入 → 蛇拆成 Pawn
- 食物会逃跑、有 AI → 食物拆 Actor
- 联网对战 → 必须拆，replication 按 Actor 为单位

### UE 里"Manager"的对应物

| Unity 概念 | UE 对应 | 说明 |
|---|---|---|
| 场景里的 Manager GameObject | 普通 Actor 放 Level 里 | 完全合法 |
| GameManager 单例 | **GameMode**（仅服务器）/ **GameState**（同步到客户端） | 网络语义强，单机小游戏用它是找事 |
| 全局服务单例 | **GameInstanceSubsystem** / **WorldSubsystem** | UE 推荐做法 |
| 场景级脚本 | Level Blueprint | 只当胶水，不写逻辑 |

SnakeBoard 本质是"Manager + 棋盘"合体。

### 诚实的评价与演进路径

合体写法对教学项目合理：逻辑内聚、零通信开销。代价是文件会胖——食物动画、特效材质都塞在"棋盘"里有越界感（如 `SnakeBoard.cpp:95-117` 的材质代码）。

**演进路径：先拆组件，组件装不下了再拆 Actor。** 比如食物复杂化后先写 `USnakeFoodComponent : UActorComponent`，而不是直接拆 FoodActor。

---

## 三、"Actor/Component 是正经的架构工具"——和 Unity 到底差在哪

**先承认**：组合式写法 Unity 完全能做，能力上不缺。差别在于**引擎的摩擦力在哪边**。

### 差异 1（最关键）：Unity 里用户代码无法不经过 GameObject 就获得 Transform

Unity 的 Transform 焊死在 GameObject 上。任何东西需要自己的位置/旋转/缩放——哪怕炮塔上一根炮管——就必须 new GameObject，连带接受全套：进 Hierarchy、active 状态、参与 Find/消息广播……

UE 的变换层级在 **USceneComponent** 层，组件间用 `SetupAttachment` 互相挂接（见 `SnakeBoard.cpp:18-26`），任意深度的变换树**不新增任何 Actor**。

```
Unity:  BoardManager (GameObject)
        ├─ SnakeHead (GameObject + MeshRenderer)  ← 为了 transform 被迫建 GameObject
        └─ ...

UE:     SnakeBoard (Actor)
        ├─ Root          (USceneComponent)
        ├─ SnakeHeadMesh (UInstancedStaticMeshComponent)  ← 组件自带 transform
        └─ ...
```

> Unity 里"拆组件"拆到空间层面就**撞墙**：空间拆分必然产生 GameObject。

### 差异 2：UE 组件按角色分型，MonoBehaviour 只有一种角色

UE 组件继承树直接声明"我是什么"：

- `UActorComponent` —— 纯逻辑，无变换
- `USceneComponent` —— 有变换，可挂接
- `UPrimitiveComponent` —— 可渲染/可碰撞
- 具体类型：ISM / SkeletalMesh / Movement……

选基类直接决定引擎给你的服务：独立 Tick、碰撞通道、Activate/Deactivate 生命周期、属性级 replication。

Unity 内置组件也分型（Rigidbody/Collider/Renderer），但**用户代码只有 MonoBehaviour**——无变换、无角色的"逻辑团子"。于是 sibling 团子靠 GetComponent 互找，GameObject 容易变成集成总线。

> ⚠️ 注意：这条不意味着 UE 免疫——**Actor 同样会变成上帝对象、变成组件总线**。差别只在阻力最小的路径朝向，不在引擎拦不拦你。

### 差异 3：Actor 在 UE 里是"重"的，引擎故意让你少建

- Unity GameObject 很轻，随手建
- UE Actor 是一等公民单位：网络同步、输入路由、Tick 计费、生命周期全按 Actor 走

引擎刻意把 Actor 做贵、Component 做便宜，用成本结构引导"少建 Actor，多挂组件"。所以"它该是 Actor 还是 Component"在 UE 里是**有真实引擎后果的设计决策**；Unity 里对应决策几乎不存在，答案永远是 GameObject + MonoBehaviour。

---

## 四、大战场怎么实现？（骑砍 2 千人同屏）

**结论先行：没有任何引擎给一千个士兵每人发一个完整 Actor。** 全功能 `ACharacter` 的上限约 100~200 个（Fortnite 100 人贴着天花板）。

### 分层表示：士兵是数据，Actor 只是"最贵的视图"

| 层级 | 数量级 | 实现 | 能力 |
|---|---|---|---|
| 近处/玩家相关 | 几十个 | 完整 `ACharacter` | 全套碰撞、IK、精确挥刀判定 |
| 中距离 | 几百个 | 简化 Pawn：动画降频 + 胶囊体简化碰撞 | 有碰撞、有朝向、动画抽帧 |
| 远处 | 几千个 | 纯数据 + GPU 实例化渲染 | "看起来在打仗" |

关键技术：

1. **远处：GPU 顶点动画**（Vertex Animation Texture）——动画烘进纹理，shader 采样，一个士兵 = 一次纹理采样。UE5 City Sample 的行人车辆就是这个。
2. **中距离：动画降频 + 碰撞简化**——URO（Update Rate Optimization，按距离降频）、Animation Sharing（同兵种共享骨骼计算）、RVO/Detour Crowd 群体避让。
3. **玩家扮演任意士兵 = 表示升级**：士兵本体是数据，附身就是把那一个从"便宜档"升级成 ACharacter，Controller possess 上去。数据不动，视图重建。

### UE5 官方答案：Mass 框架

- `MassEntity`：内置 ECS，士兵 = entity + fragment（纯数据）
- `MassCrowd`：人群移动/避让/导航
- `MassLOD`：**自动**分层切换——近了升成 Actor，远了降成实例化渲染
- 行为用 StateTree，跑在 ECS 上

### SnakeBoard 就是大战场架构的微缩版

蛇节/墙/食物 = 纯数据；ISM = 批量视图；食物要播动画 = 给单个实体"升级"成 SkeletalMeshComponent。同一句话：**逻辑实体永远是数据，渲染对象只是数据的视图，视图的贵贱按需要分配。** 区别只在 SnakeBoard 手动做视图分配，Mass 引擎自动做。

---

## 五、远处战斗怎么保证和近处结果一致？

### 先分清两条独立的 LOD 轴

| | 近处士兵 | 远处士兵 |
|---|---|---|
| **渲染/动画保真度** | 全骨骼、高模、IK | 低模、降频、顶点动画 |
| **战斗模拟保真度** | 完整 | **同样完整** |

骑砍 2 远处砍掉的只有表现层。盾牌血量、举盾状态、格挡方向、挥刀轨迹——一千个士兵跑同一份代码。**决定战损的代码根本不知道相机在哪**，一致性天然成立，不存在"贴合"问题。

### 为什么全保真战斗跑得起？

近战命中**不用物理引擎**，是解析几何：

- 挥砍 = 按时间采样的扫掠轨迹（线段/扇形）
- 身体 = 胶囊体，盾牌 = 有朝向的盒
- 命中 = 线段与胶囊体求交 + 是否落在盾盒范围内

单次判定微秒级。真正的帧预算大户是骨骼动画求值、蒙皮渲染——而这些**只影响观感**。

```
战斗状态 = 几个枚举(攻击阶段/格挡方向) + 计时器 + 数值  ← 便宜，全员全保真
动画渲染 = 上百骨骼求值 + 蒙皮 + 高模                   ← 巨贵，按距离砍
```

> **LOD 切割线：凡影响结果的，全员全保真；凡只影响观感的，按距离砍。**

### 两个推论

- **同兵种两处交战结果会不同吗？** 会有差异（混沌系统，初始站位差一点战局就发散），但统计分布一致——镜头距离不是战斗模型的输入。
- **玩家走近远处战场怎么办？** 什么都不用办。模拟状态本来就是全量的，只是视图升级（顶点动画换真骨骼），没有需要"追平"的东西。
- 摇骰子只适用于**结果不可被近距离验证**的场合（体育游戏模拟不在场的比赛、全战自动战斗结算）。骑砍玩家随时能骑马冲到任何角落近观，所以它没有资格偷懒。

---

## 六、全战 vs 骑砍：两种战斗模拟范式

### 全战：逻辑层就是掷骰子，动画是判决书的宣读

1. 按攻击间隔（几秒一跳）进入攻击回合
2. 逻辑层掷骰：近战攻击 vs 防御 → 命中；伤害 vs 护甲 → 扣血
3. **结果已定**，动画系统挑动画来"演"——极端形态是成对处决动画（matched animation），谁死谁活在动画开始那一刻就是既定事实

逻辑时钟**离散**，渲染时钟连续，中间全靠动画填缝。出戏瞬间（挥空却倒地、没碰到就进处决）= 填缝穿帮。

### 骑砍：逻辑层就是几何，渲染和判定是同一个东西

武器骨骼的实时位置就是判定输入，挥到就是挥到。你看到的不是"既定事实的表演"，是**事实正在被创造的过程本身**。

### 全战为什么选掷骰子

1. **规模**：1~2 万实体，是骑砍十倍，连续几何扫掠吃不消；掷骰子是 O(交战对数) 的离散事件
2. **玩家角色**：全战玩家是将军，永远不挥剑，几何保真度零收益；骑砍玩家自己就是士兵，必须肉眼级公平
3. **可平衡性**：掷骰子可以直接调数值控制战损比；几何战斗的结果是涌现的，策划只能间接影响

### 一致性问题的终极回扣

- **全战**：近处本来也是掷骰子 → 远处 LOD 无需砍任何逻辑 → 一致性是**设计白捡的**
- **骑砍**：逻辑是几何，没法降级成骰子 → 只能给一千个士兵全量跑几何 → 一致性是**花钱买的**

> **全战把抽象做进了逻辑层，所以渲染可以自由表演；骑砍把真实做进了逻辑层，所以渲染必须如实呈现。**
> 玩家感受到的"逻辑时间与渲染时间差"，摸到的就是这条分界线。

---

## 核心结论速查

1. UE 组件是"渲染/功能单元"，不是"逻辑物体"；逻辑实体应尽量是纯数据
2. 拆 Actor 的信号：独立行为/生命周期/碰撞/网络同步；否则先拆组件
3. Unity 的 Transform 焊死在 GameObject 上，UE 的变换层级在 SceneComponent 层——这是两边生态长相不同的机械根源
4. Actor 贵（tick/replication/生命周期），Component 便宜；引擎用成本结构引导少建 Actor
5. 大规模模拟 = 数据层全保真 + 视图层分级；Mass 是 UE5 的官方实现
6. LOD 切割线：影响结果的全保真，只影响观感的随便砍

# StaticConfigManager 使用指南

> 适用于 GodotApp（C# / Godot 4）项目。本文面向需要读取配置表的业务开发同学。

## 1. 它是什么

`StaticConfigManager` 是项目的**静态配置表管理器**，负责解析 xresloader 导出的 `.bin` 配置表文件，并以**强类型**对象提供给业务层使用。

- **单例**：通过 `StaticConfigManager.Instance` 访问。
- **反射自动注册**：启动时扫描 `Res` 命名空间下所有 Protobuf 消息类型，构建消息映射。**新增配置表无需改动加载器代码**。
- **懒加载 + 缓存**：首次访问某张表时才从磁盘读取并反序列化，之后命中内存缓存。
- **表名自动推导**：调用时无需手写表名字符串，直接由泛型参数 `T` 的类型名推导（与 `.bin` 文件名一致）。

源码位置：`scripts/Config/StaticConfigManager.cs`

---

## 2. 对外接口（只有两个）

### 2.1 `GetAllData<T>()` —— 获取整张表

```csharp
public List<T> GetAllData<T>() where T : class, IMessage<T>
```

返回整张表的所有记录，类型为 `List<T>`。表名由 `typeof(T).Name` 自动推导。

### 2.2 `GetDataByID<T, TKey>(id, keySelector)` —— 按主键查单条

```csharp
public T GetDataByID<T, TKey>(TKey id, Func<T, TKey> keySelector)
    where T : class, IMessage<T>
```

按主键返回单条记录，未命中返回 `null`。`keySelector` 用于从记录中提取主键字段。

---

## 3. 快速上手

### 3.1 引入命名空间

配置表消息类型位于 `Res` 命名空间，使用前先 using：

```csharp
using Res;            // ItemCfg, HeroCfg, ScoreCfg, ...
using Google.Protobuf; // IMessage<T> 约束所需
```

### 3.2 读取整张表

```csharp
// 获取所有英雄配置
List<HeroCfg> heroes = StaticConfigManager.Instance.GetAllData<HeroCfg>();

foreach (var hero in heroes)
{
    GD.Print($"ID={hero.ID}, Name={hero.Name}");
}
```

### 3.3 按主键查单条

```csharp
// 按 ID 查询单个英雄（主键为 uint 类型）
HeroCfg hero = StaticConfigManager.Instance.GetDataByID<HeroCfg, uint>(1001, e => e.ID);

if (hero != null)
{
    GD.Print($"找到英雄: {hero.Name}");
}
else
{
    GD.Print("未找到该英雄");
}
```

### 3.4 进阶：按非主键条件查询

`GetDataByID` 只支持主键查询。如需按其它条件查询，先用 `GetAllData` 拿到列表，再自行 LINQ 过滤：

```csharp
using System.Linq;

// 查询所有品质为 5 的道具
var rareItems = StaticConfigManager.Instance
    .GetAllData<ItemCfg>()
    .Where(e => e.Quality == 5)
    .ToList();

// 查询第一个满足条件的记录
var first = StaticConfigManager.Instance
    .GetAllData<ItemCfg>()
    .FirstOrDefault(e => e.Type == 2);
```

---

## 4. 表名推导规则（重要）

调用 `GetAllData<T>()` / `GetDataByID<T, TKey>(...)` 时，**不需要传表名**。管理器会以 `typeof(T).Name` 作为表名，去 `res://assets/Config/{表名}.bin` 读取文件。

因此必须满足约定：

| 泛型类型 `T` | 对应文件 |
|---|---|
| `HeroCfg`  | `assets/Config/HeroCfg.bin` |
| `ItemCfg`  | `assets/Config/ItemCfg.bin` |
| `ScoreCfg` | `assets/Config/ScoreCfg.bin` |

> **约定**：Protobuf 生成的 C# 类名必须与 `.bin` 文件名（不含后缀）**完全一致**。导出工具已默认保证这一点。

---

## 5. 新增一张配置表（零代码改动）

1. 用 xresloader 导出新的 `.bin` 文件（如 `MailCfg.bin`）。
2. 将其放入 `assets/Config/` 目录。
3. 确保对应的 Protobuf C# 类（如 `MailCfg`）已生成并位于 `Res` 命名空间。
4. 直接调用即可，**无需修改 `StaticConfigManager`**：

```csharp
var mails = StaticConfigManager.Instance.GetAllData<MailCfg>();
```

> 反射注册在启动时自动完成（`GameRoot` 初始化阶段触发 `StaticConfigManager.Instance`）。

---

## 6. 内部机制简述

```
.bin 文件
  │  xresloader_datablocks 容器格式
  ▼
第一层解析: xresloader_datablocks.Parser.ParseFrom(bytes)
  │  读取 DataMessageType → 查找对应的消息 Parser
  ▼
第二层解析: 逐个 DataBlock → 具体配置对象 (T)
  │  装入 List<T> 并缓存
  ▼
业务层调用 GetAllData<T>() / GetDataByID<T,TKey>(...)
```

- **反射注册**（启动时）：扫描所有 `namespace == "Res"` 的程序集，通过 `IMessage<T>` 接口与 `Descriptor` 属性找到所有配置表消息类型，构建 `FullName → MessageParser` 映射。
- **懒加载**（首次访问时）：读取 `.bin` → 按 `xresloader_datablocks` 解析 → 逐条反序列化 → 缓存为 `List<T>`。
- **线程安全**：`LoadTable` 内部加锁，保证并发首次访问只加载一次。

---

## 7. 常见问题

**Q: 调用后返回空列表 / null？**
- 检查 `assets/Config/` 下是否存在 `{T 的类名}.bin` 文件。
- 查看控制台是否有 `[Config] 配置表文件不存在` 或 `未注册的消息类型` 报错。
- 确认消息类位于 `Res` 命名空间（反射注册只扫描该命名空间）。

**Q: 启动日志没看到 "已注册 N 个配置表消息类型"？**
- 确认 `GameRoot` 初始化阶段已触发 `StaticConfigManager.Instance`（单例构造会执行注册）。

**Q: 主键类型怎么选？**
- 取决于 Protobuf 定义中主键字段的类型。`uint` 用 `GetDataByID<T, uint>`，`int` 用 `GetDataByID<T, int>`，字符串用 `GetDataByID<T, string>`，以此类推。

**Q: 需要预加载某些表吗？**
- 通常不需要。懒加载会在首次访问时自动加载。如确需提前加载，可在启动后主动调用一次 `GetAllData<T>()` 触发加载。

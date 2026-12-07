# 背景知识笔记

> 记录项目关键技术栈、架构设计和数据流，方便后续开发参考。

---

## 1. 项目整体架构

### 1.1 三方关系

```
玩家(托盘) ←→ Godot(代理) ←→ UE(游戏引擎) ←→ 服务器(21.200.250.13:8080)
```

Godot 作为中间代理层，负责托管桌宠 UI，并在 UE 未运行时接管与服务器的连接，维持心跳和关键推送。

### 1.2 两种运行模式

| 模式 | 说明 | UE状态 | Godot 行为 |
|------|------|--------|-----------|
| **ProxyMode** | 代理模式 | 运行中 | 盲转发：UE ↔ 服务器之间原样透传 WebSocket 二进制帧 |
| **StandaloneMode** | 保活模式 | 已退出 | 接管：自行发送心跳、解析服务器下行包、驱动桌宠表现 |

模式切换由 `AppLifecycleManager` 状态机管理，根据 UE 本地 WebSocket 连接/断开自动转换。

### 1.3 关键文件速查

| 文件 | 位置 | 职责 |
|------|------|------|
| `NetworkGateway.cs` | [scripts/Core/](scripts/Core/) | WebSocket 连接管理（Fleck Server + 远程 Client），帧收发 |
| `AppLifecycleManager.cs` | [scripts/Core/](scripts/Core/) | 状态机，管理 Proxy/Standalone 模式切换 |
| `MainThreadDispatcher.cs` | [scripts/Core/](scripts/Core/) | 将回调编排到 Godot 主线程 |
| `GameRoot.cs` | [scripts/](scripts/) | 启动入口，初始化各子系统 |
| `ConfigTableLoader.cs` | [scripts/Config/](scripts/Config/) | 配置表加载器（见 §3） |

架构序列图详见 [plan.md](plan.md)。

---

## 2. 网络协议

### 2.1 封包格式（3字节包头）

所有 WebSocket 二进制帧统一采用以下格式：

```
| HeaderLength (1B) | ProtocolType (1B) | SubProtocolType (1B) | Protobuf Payload ... |
|       固定=3       |   MsgType 枚举值   |   子协议/消息方向     |   序列化后的消息体     |
```

关键点：
- **无长度前缀** — WebSocket `message` 事件自带帧边界，不需要单独的长度字段
- **HeaderLength 固定为 3** — UE 侧 `FMessagePacketHeader::HeaderLength = 3`
- UE 收包时通过 `BinaryData[0]`（HeaderLen）剥离包头，`BinaryData[1]` 取 ProtocolType，`BinaryData[2]` 取 SubProtocolType

UE 侧构建封包（[WebSocketManager.cpp]()）：
```cpp
PacketData.Add(Header.HeaderLength);   // 3
PacketData.Add(Header.ProtocolType);   // MsgType 枚举
PacketData.Add(Header.SubProtocolType); // 子协议
PacketData.Append(PayloadData);         // Protobuf 序列化
```

Godot 侧解析封包（[PacketHeader.cs]()）：
```csharp
byte headerLen = frame[0];        // 固定=3
byte protoType = frame[1];        // MsgType
byte subProtoType = frame[2];     // 子协议
byte[] payload = frame[3..];      // Protobuf 负载
```

### 2.2 MsgType 协议类型表

所有 `ProtocolType` 枚举值定义在 `common/common.proto` 的 `MsgType` 枚举中：

| 值 | 名称 | 响应类型 | 说明 |
|----|------|---------|------|
| 1 | Profile | BatchProfileRsp | 批量玩家信息 |
| 2 | Login | LoginRsp | 登录 |
| 3 | Logout | LogoutRsp | 登出 |
| 4 | Heartbeat | HeartbeatRsp | 心跳 |
| 5 | GM | GMRsp | GM 指令 |
| 6 | Score | ScoreRsp | 积分/资源 |
| 7 | Building | BuildingRsp | 建筑 |
| 8 | WorldEnergy | WorldEnergyRsp | 世界能量 |
| 9 | Item | ItemRsp | 物品 |
| 10 | EnergyPool | EnergyPoolRsp | 能量池 |
| 11 | Laborer | LaborerRsp | 工人 |
| 12 | Hero | HeroRsp | 英雄 |
| 13 | ClientReport | ClientReportRsp | 客户端上报 |
| 14 | WorldGold | WorldGoldRsp | 金币产出 |
| 15 | Counter | CounterRsp | 计数器 |
| 16 | Smelter | SmelterRsp | 熔炉 |
| 17 | FuncUnlock | FuncUnlockNty | 功能解锁（通知，非响应） |
| 18 | WorldCount | WorldCountRsp | 世界计数 |
| 19 | Accessory | AccessoryRsp | 配件 |
| 20 | Quest | QuestRsp | 任务 |
| 21 | Environment | EnvironmentRsp | 环境 |
| 22 | Incident | IncidentRsp | 事件 |
| 23 | Chapter | ChapterRsp | 章节 |
| 24 | Trade | TradeRsp | 交易 |
| 25 | AssetValue | AssetValueRsp | 资产估值 |
| 26 | Rank | RankRsp | 排行 |
| 27 | TechTree | TechTreeRsp | 科技树 |
| 28 | UpgradeSlot | UpgradeSlotRsp | 升级槽 |
| 29 | Mail | MailRsp | 邮件 |
| 99 | Err | ErrorRsp | 错误 |

Lua 侧完整的 `RspDispatchTable` 映射见 [note.md](note.md) 第 467-497 行。

### 2.3 Proto 文件组织

```
DesignConfig/protocol/
├── common/common.proto        ← 共享枚举（MsgType, ScoreType, MailType 等）
├── cs/*.proto (23个)          ← 客户端-服务器协议（Login, Score, Building 等）
├── res/res.proto              ← 配置表 Schema（运行时配置数据）
├── res/res_c.proto            ← 配置表公共枚举+消息
├── xresloader/xresloader.proto  ← xresloader 扩展选项（见 §3.1）
├── xresloader/xresloader_ue.proto ← xresloader UE 专用扩展
├── xresloader/pb_header_v3.proto ← xresloader_datablocks 容器定义
├── google/protobuf/           ← Google protobuf 标准定义
├── protoc.exe                 ← protobuf 编译器
├── conv_cs_pb.bat             ← 生成 cs.pb（Lua 侧动态加载用）
├── gen_csharp.bat             ← 生成 C# 代码（Godot 侧用）
└── copy_res_files.py          ← 复制配置表 .bin 文件到 Godot
```

---

## 3. xresloader 配置管线

### 3.1 什么是 xresloader？

[xresloader](https://github.com/xresloader/xresloader) 是一个开源的跨平台配置转换工具，用于将**策划填写的 Excel/CSV 配置表 → Protobuf 二进制数据**，供游戏运行时加载。

### 3.2 `xresloader.proto` 的作用

**位置**: [DesignConfig/protocol/xresloader/xresloader.proto](DesignConfig/protocol/xresloader/xresloader.proto)

该文件利用 Protobuf 的 **custom options（自定义扩展）** 机制，为 proto 消息/字段/枚举添加了丰富的配置标注能力：

| 扩展对象 | 关键字段 | 用途 |
|---|---|---|
| `FileOptions` | `file_description` | 配置文件描述 |
| `MessageOptions` | `msg_description`, `msg_separator`, `msg_require_mapping_all` | 配置表描述、分隔符、严格映射检查 |
| `FieldOptions` | `validator`, `field_alias`, `field_separator`, `field_unique_tag`, `field_list_strip_option` | **最核心**：字段验证器、Excel 列名中文别名、列表分隔符（如 `"/"`）、唯一性检测、空值裁剪策略 |
| `EnumOptions` | `enum_description` | 枚举描述 |
| `EnumValueOptions` | `enumv_description`, `enum_alias` | 枚举值中文别名（匹配 Excel 中填的中文值） |
| `OneofOptions` | `oneof_description`, `oneof_not_null` | Oneof 描述和空值处理 |

**实际使用示例**（来自 [res/res_c.proto](DesignConfig/protocol/res/res_c.proto)）：

```protobuf
// 枚举值中文别名 — 策划在 Excel 里填"地基"而不是"BuildingForm_Foundation"
BuildingForm_Foundation = 0 [(org.xresloader.enum_alias) = "地基"];

// 列表字段分隔符 — Excel 单元格里写 "1/2/3" 解析为 [1, 2, 3]
repeated uint32 WaveID = 4 [(org.xresloader.field_separator) = "/"];
```

### 3.3 `xresloader_datablocks` 容器格式

**定义位置**: [DesignConfig/protocol/xresloader/pb_header_v3.proto](DesignConfig/protocol/xresloader/pb_header_v3.proto)

```protobuf
message xresloader_datablocks {
    xresloader_header header            = 1;  // 版本、hash、源 Excel 文件信息
    repeated bytes    data_block        = 2;  // 每条配置记录 = 一个序列化 protobuf 消息
    string            data_message_type = 3;  // 记录类型全名，如 "Res.BuildingCfg"
}

message xresloader_header {
    string xres_ver    = 1;   // xresloader 版本
    string data_ver    = 2;   // 数据版本
    uint32 count       = 3;   // 记录数
    string hash_code   = 4;   // 数据哈希
    string description = 5;   // 描述
    repeated xresloader_data_source data_source = 11;  // 源 Excel 文件列表
}
```

**关系**：xresloader 是**构建工具**（打包机），`xresloader_datablocks` 是它产出的**数据容器格式**（快递箱）。

### 3.4 完整数据流

```
策划 Excel 表格（.xlsx）
      │
      │  ① 策划填写数据
      ▼
proto schema（res/*.proto）
  + xresloader 扩展标注
  （field_alias, field_separator, validator ...）
      │
      │  ② xresloader 读取 Excel + proto schema
      │     按扩展标注做列名匹配、类型转换、验证
      ▼
.bin 二进制文件（res://assets/Config/）
  = xresloader_datablocks 格式
      │
      │  ③ ConfigTableLoader 加载
      │     第一层解析: xresloader_datablocks.Parser.ParseFrom(bytes)
      │     读 DataMessageType → 查找对应的 Parser
      │     第二层解析: 逐个 DataBlock → 具体配置对象
      ▼
C# 强类型配置对象
  （BuildingCfg, ItemCfg, MailCfg, ...）
      │
      │  ④ 业务层调用
      │     ConfigTableLoader.Instance.GetTable<BuildingCfg>("building")
      ▼
游戏逻辑消费
```

### 3.5 `ConfigTableLoader` 如何工作

[ConfigTableLoader.cs](scripts/Config/ConfigTableLoader.cs) 采用**反射 + 懒加载**设计：

1. **反射注册**（启动时）：扫描所有 `namespace == "Res"` 的程序集，通过 `IMessage<T>` 接口和 `Descriptor` 属性找到所有配置表消息类型，构建 `FullName → MessageParser` 映射
2. **懒加载**（首次访问时）：`LoadTable("building")` 读取 `res://assets/Config/building.bin`，按 `xresloader_datablocks` 格式解析，逐条反序列化并缓存为 `List<T>`
3. **新增表零改动**：新增一张配置表只需把 `.bin` 文件放到 `assets/Config/` 目录，无需修改加载器代码

---

## 4. Protobuf C# 代码生成

### 4.1 生成方式

从 `DesignConfig/protocol/` 目录运行 `gen_csharp.bat`：

```batch
protoc.exe --csharp_out="..\..\GoddotApp\scripts\Protocol\Generated" ^
  -I. ^
  common/common.proto ^
  cs/goldencity.proto cs/score.proto cs/building.proto ...
```

生成的 C# 文件输出到 [scripts/Protocol/Generated/](scripts/Protocol/Generated/)，由 Godot.NET.Sdk 自动编译（无需修改 `.csproj`）。

### 4.2 xresloader 依赖处理

`common.proto` 导入了 `xresloader/xresloader.proto`，后者导入了 `google/protobuf/descriptor.proto`。使用 `-I.` 指向 protocol 目录即可自动解析所有导入。

xresloader 的自定义 option（如 `enum_alias`）仅作用于枚举值的**元数据**，不影响 C# 消息类的序列化和反序列化行为。生成 C# 代码时，这些选项会被编译为静态字段，但不会妨碍消息的正常使用。

### 4.3 C# 命名空间映射

| Proto Package | C# Namespace |
|---------------|-------------|
| `common` | `Common` |
| `gc.goldencity.cs` | `Gc.Goldencity.Cs` |
| `Res` (res/*.proto) | `Res` |

---

## 5. 关键依赖

| 依赖 | 版本/位置 | 用途 |
|------|----------|------|
| Google.Protobuf | 3.25.3 (NuGet) | Protobuf 运行时：序列化、反序列化、反射 |
| protoc.exe | `DesignConfig/protocol/protoc.exe` | Proto 编译器，生成 C# 代码 |
| Fleck | NuGet (Godot) | Godot 侧 WebSocket Server（UE 本地连接） |
| Godot.NET.Sdk | 4.x | Godot C# 项目 SDK |

---

## 6. 参考链接

- [xresloader GitHub](https://github.com/xresloader/xresloader) — 配置转换工具
- [Google.Protobuf C# 文档](https://developers.google.com/protocol-buffers/docs/csharptutorial) — protobuf C# 官方教程
- [protobuf Custom Options](https://protobuf.dev/programming-guides/proto3/#options) — 自定义选项机制

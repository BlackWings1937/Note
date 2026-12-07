# 7.3 Protobuf 编码与协议更新

> 一句话定位：`varint expected, got bytes` 不是 Lua 或 `lua-protobuf` 的随机故障，而是客户端预编译描述文件与服务端 `.proto` 不一致的直接表现；修复的核心是同步协议并重编 `cs.pb`。

## 背景

项目运行期间曾出现如下解码错误：

```text
ProtoPacket pb.decode 失败: gc.goldencity.cs.EnergyPoolRsp
type mismatch for field 'PoolCount' at offset 6,
varint expected for type int32, got bytes
```

错误发生在 `ProtoPacket.OnBinaryReceived` 调用 `pb.decode` 时。表现具有明显特征：

- 只在特定协议回包时出现，其他协议正常；
- 同一客户端版本稳定复现，不是偶发网络问题；
- 服务端日志显示发送成功，客户端本地解码失败。

这类问题的根因几乎总是指向同一个方向：**客户端与服务端的消息定义已经分叉**。

## 核心原理

### Wire Type：Protobuf 如何描述字段类型

Protobuf 序列化时，每个字段写成「键 + 值」。键由两部分组成：

```text
key = (field_number << 3) | wire_type
```

- `field_number`：字段编号，由 `.proto` 中的字段序号决定；
- `wire_type`：底层编码类型，决定值如何读取。

常见 Wire Type：

| Wire Type | 名称 | 对应类型 |
|:---------:|:-----|:---------|
| 0 | Varint | `int32`、`int64`、`uint32`、`uint64`、`bool`、`enum` |
| 1 | 64-bit | `fixed64`、`sfixed64`、`double` |
| 2 | Length-delimited | `string`、`bytes`、嵌套消息、`repeated` 打包字段 |
| 5 | 32-bit | `fixed32`、`sfixed32`、`float` |

解码器只认「字段编号 + Wire Type」。它并不会先问服务端“你这里放的是什么”，而是按本地 `.proto` 的定义去读。因此：

- 本地认为字段 1 是 `int32`，就期待 Wire Type 0；
- 服务端实际把字段 1 改成了 `repeated` 或嵌套消息，编码出来是 Wire Type 2；
- 解码器读到 `0x0A`（字段 1、Wire Type 2）却期待 varint，于是抛出 `varint expected for type int32, got bytes`。

### 一个具体例子

假设字段 1 为 `int32 PoolCount = 1`，值 100：

```text
key   = (1 << 3) | 0 = 0x08
value = 100          = 0x64
编码  = 08 64
```

如果服务端把字段 1 改成 `repeated int32 PoolCount = 1`（打包编码），则变成：

```text
key   = (1 << 3) | 2 = 0x0A
value = [长度][若干 varint]
编码  = 0A 02 64 65 ...
```

客户端旧定义看到 `0x0A`，仍期待 varint，就会报错。注意字段名 `PoolCount` 没变、字段号也没变，**只改了类型**，同样会炸。

### 为什么会出现定义分叉

| 场景 | 说明 |
|:-----|:-----|
| 服务端先发版 | 服务端更新 `.proto` 并部署，客户端仍是旧 `cs.pb` |
| 客户端漏同步 | 只拉了代码，没有覆盖 `Content/Script/pb/cs/*.proto` |
| 手改 proto 未重编 | 源文件已更新，但 `.pb` 还是旧的 |
| 分支不一致 | 客户端与服务端基于不同需求分支构建 |
| 字段号复用 | 删除旧字段后把同一编号分配给新类型，历史包无法兼容 |

## 协议与实现

### proto 文件组织

协议源文件位于设计配置仓库，全部使用 **proto3** 语法，包名为 `gc.goldencity.cs`（共享枚举在 `common` 包）：

```text
DesignConfig/protocol/
├── common/common.proto        # 共享枚举：MsgType、ScoreType、MailType 等
├── cs/*.proto                 # 客户端-服务器协议，约 23 个
├── res/res.proto              # 配置表 Schema
├── res/res_c.proto            # 配置表公共枚举与消息
├── xresloader/                # 配置表工具的扩展选项
├── google/protobuf/           # 标准描述文件
├── protoc.exe                 # 编译器
├── conv_cs_pb.bat             # 生成 cs.pb（Lua 动态加载）
└── gen_csharp.bat             # 生成 C#（另一客户端，本书不展开）
```

UE/Lua 侧只消费编译产物：

```lua
-- Content/Script/pb/ProtoLoader.lua
local success, err = pb.loadfile(self:GetPB_PATH() .. "cs/cs.pb")
```

因此运行时不读取 `.proto` 源文件，`cs.pb` 一旦落后，代码层面无法自行纠正。

### 更新流程

```mermaid
sequenceDiagram
    participant Design as DesignConfig（最新协议）
    participant ClientProto as 客户端 Script/pb（旧协议）
    participant Protoc as protoc 编译器
    participant Runtime as Lua pb.decode

    Note over ClientProto,Runtime: 旧 cs.pb 导致解码异常
    Design->>ClientProto: 1. 覆盖相关 .proto 文件
    ClientProto->>Protoc: 2. 执行编译脚本
    Protoc-->>ClientProto: 3. 生成新的 cs.pb
    ClientProto->>Runtime: 4. 重启客户端并加载
    Note over Runtime: 字段定义一致，解码恢复
```

### 操作 SOP

**第一步：确认错误对应的协议与字段**

从报错中提取三个信息：

- 消息全名：如 `gc.goldencity.cs.EnergyPoolRsp`；
- 字段名：如 `PoolCount`；
- 期望类型与实际 Wire Type：如 `int32` vs `bytes`。

**第二步：同步最新 `.proto`**

从 `DesignConfig/protocol/cs/` 取对应文件（例如 `energypool.proto`），覆盖到：

```text
GoldenCity/Content/Script/pb/cs/
```

如果改动涉及共享枚举（`common.proto`）或依赖关系，应整目录同步，而不是只拷一个文件。

**第三步：重新编译 `cs.pb`**

在客户端的 `Script/pb/` 目录执行编译。手册给出的命令为：

```bash
protoc --descriptor_set_out=cs/cs.pb --proto_path=. cs/*.proto common/*.proto
```

项目通常提供现成脚本（如 `conv_cs_pb.bat`），优先执行脚本，避免手写参数遗漏文件。编译时注意：

- `--descriptor_set_out` 产出的是 `FileDescriptorSet`，正是 `lua-protobuf` 的 `pb.loadfile` 需要的格式；
- 输入必须包含全部 `cs/*.proto` 与 `common/*.proto`；
- `-I` / `--proto_path` 必须能解析 `xresloader`、`google/protobuf` 等导入。

**第四步：重启客户端**

`cs.pb` 在 `ProtoLoader` 初始化时加载，运行中修改文件不会自动生效。必须重启进程或重新进入会重新执行加载逻辑的流程。

**第五步：回归验证**

- 复现原错误场景，确认 `pb.decode` 不再报错；
- 抽查同模块其他子消息，确认字段编号与类型没有连带变化；
- 双端联调时确认服务端部署的是同一版协议。

### 协议变更的兼容原则

| 变更 | 兼容性 | 建议 |
|:-----|:-------|:-----|
| 新增字段（新编号） | 向后兼容 | 旧客户端忽略未知字段 |
| 删除字段 | 通常兼容 | 保留编号，不要复用 |
| 修改字段类型 | 不兼容 | 必须双端同时更新 |
| 修改字段编号 | 不兼容 | 视同删除 + 新增 |
| 修改 `oneof` 成员 | 高风险 | 检查所有分支与默认值 |
| 修改枚举值 | 高风险 | Lua 侧按字符串判断，见 7.4 |

最危险的是「删除旧字段后复用编号」。旧客户端会用旧类型解释新数据，可能不报错却解出错误值，比直接抛异常更难排查。

## 踩坑排查

| 现象 | 判断 | 处理 |
|:-----|:-----|:-----|
| 只有某个 Rsp 解码失败 | 该消息定义分叉 | 同步对应 proto 并重编 |
| 报错字段类型从 varint 变 bytes | 服务端改成 `repeated`/嵌套消息 | 核对字段号与类型 |
| 改了 proto 仍报错 | 未重编 `cs.pb` 或未重启 | 检查文件时间戳与进程 |
| 报错 `offset` 很小 | 通常在前几个字段就发生类型冲突 | 优先核对前 3 个字段 |
| 重编后其他协议坏了 | 只同步了部分 proto | 整目录同步，检查共享枚举 |
| 新客户端正常、旧客户端异常 | 版本兼容问题 | 服务端做灰度或强制更新 |

补充说明：

- **不要用“改客户端字段类型去迎合服务端”**：应先确认设计仓库中的权威定义，再同步，否则会把错误固化到客户端。
- **不要手动编辑 `cs.pb`**：它是二进制描述文件，必须由 `protoc` 生成。
- **报错信息中的 `offset` 是包体内偏移**，不是文件偏移；它只能辅助定位，不能替代协议比对。

## 检查清单

- [ ] 报错消息名、字段名、期望 Wire Type 已记录。
- [ ] 客户端 `Content/Script/pb/cs/` 与服务端 `DesignConfig/protocol/cs/` 一致。
- [ ] `common.proto` 及依赖文件同步完整。
- [ ] 已执行项目编译脚本重新生成 `cs.pb`。
- [ ] 客户端已重启，`ProtoLoader` 重新加载。
- [ ] 原场景与同模块其他协议均回归通过。
- [ ] 本次变更没有复用已删除字段的编号。
- [ ] 双端使用同一分支/同一提交的协议定义。

## 相关章节

- [7.2 WebSocket 封包与协议分发](02-WebSocket封包与协议分发.md)：解码发生在收包链路的哪一步。
- [7.4 Protobuf 枚举在 Lua 中的表现](04-Protobuf枚举在Lua中的表现.md)：协议更新后枚举判断的连带影响。
- [7.7 错误码处理](07-错误码处理.md)：解码失败与业务错误码是两套机制，不要混淆。

## 来源

- `Projs/GoldenCity/doc/Network_Protobuf/Protobuf协议更新与解码报错指南.md`：问题现象、Wire Type 原理、`varint expected got bytes` 根因、操作流程图、具体操作指引。
- `Projs/GoldenCity/doc/background.md`：2.2 MsgType 协议类型表；2.3 Proto 文件组织（`common`、`cs`、`res`、`xresloader`、`conv_cs_pb.bat`）。
- `Projs/GoldenCity/doc/CS协议实现整理.txt`：三、Protobuf 消息定义与 `cs.pb` 加载路径。

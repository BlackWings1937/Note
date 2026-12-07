# Protobuf 协议反序列化报错：Type Mismatch (Varint vs Bytes)

## 问题现象

在游戏客户端运行过程中，网络包处理逻辑抛出了类似如下的报错：
```text
ProtoPacket pb.decode 失败: gc.goldencity.cs.EnergyPoolRsp type mismatch for field 'PoolCount' at offset 6, varint expected for type int32, got bytes
```
或在 `ProtoPacket.OnBinaryReceived` 发生 `pb.decode` 错误。

## 根本原因与背景知识

这个问题是由 **客户端与服务端的 Protobuf 协议定义（.proto）不一致** 以及客户端未更新预编译描述文件（`cs.pb`）引起的。

### Protobuf 的底层编码原理 (Wire Type)
Protobuf 序列化时，每个字段会被编码为一个键值对。键包含了 **字段编号 (Field Number)** 和 **数据类型 (Wire Type)**。常见的 Wire Type 有：
- **Varint (Wire Type 0)**: 用于 `int32`, `int64`, `uint32`, `bool`, `enum` 等。
- **Bytes/Length-delimited (Wire Type 2)**: 用于 `string`, `bytes`, 嵌套消息 (Message), `repeated` 等。

### 为什么会报 "varint expected, got bytes"？
1. **客户端（旧协议）**：期望 `EnergyPoolRsp` 里的字段 1（例如 `PoolCount`）是 `int32`，所以在解码时期望拿到 `Wire Type 0 (Varint)`。
2. **服务端（新协议）**：协议已经修改，可能在相同编号位置放置了 `repeated` 数组或者是嵌套的结构，序列化后这个字段的底层类型变为了 `Wire Type 2 (Bytes)`。
3. **冲突**：当客户端用旧的 `cs.pb` 解析服务端发来的新数据时，读到字段编号对应的值是 Bytes，但自己定义的结构说是 Varint，就抛出了 `varint expected for type int32, got bytes` 的异常。

## 解决方案与操作步骤

解决这个问题的核心就是 **对齐客户端与设计/服务端的 `.proto` 文件，并重新编译 `.pb` 二进制描述文件。**

### 操作流程图

```mermaid
sequenceDiagram
    participant Design as DesignConfig仓库 (新协议)
    participant ClientProto as 客户端 Script/pb 目录 (旧协议)
    participant Compiler as Protoc 编译器
    participant Lua as Lua pb.decode

    Note over ClientProto,Lua: 客户端由于使用旧cs.pb导致解码异常
    Design->>ClientProto: 1. 将最新的 .proto 文件覆盖到客户端
    ClientProto->>Compiler: 2. 执行编译命令
    Compiler-->>ClientProto: 3. 生成最新的 cs.pb 文件
    ClientProto->>Lua: 4. 运行时加载最新的 cs.pb
    Note over Lua: 数据结构一致，解码成功！
```

### 具体操作指引

1. **同步最新协议文件**：
   - 从 `DesignConfig/protocol/cs/`（或其他存储最新协议的仓库）获取报错相关的 `.proto` 文件（例如 `energypool.proto`）。
   - 将其拷贝到客户端工程目录：`F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Content/Script/pb/cs/`，覆盖旧文件。

2. **重新编译生成 `.pb` 文件**：
   - 在客户端的 `Script/pb/` 目录下，使用 `protoc` 工具重新将 `.proto` 文件打包成给 Lua 用的二进制 `cs.pb`。
   - 示例编译命令：
     ```bash
     protoc --descriptor_set_out=cs/cs.pb --proto_path=. cs/*.proto common/*.proto
     ```
   - *注：通常项目内会有现成的 `.bat` 或 `Python` 编译脚本，直接执行该脚本即可。*

3. **重启游戏客户端**，重新加载 `ProtoLoader.lua`，此时 Lua 就能按照新协议成功解码回包数据了。

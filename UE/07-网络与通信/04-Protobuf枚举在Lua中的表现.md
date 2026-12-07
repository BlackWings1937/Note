# 7.4 Protobuf 枚举在 Lua 中的表现

> 一句话定位：经 `lua-protobuf` 解码后，Protobuf 枚举字段在 Lua 表中是「枚举值名称字符串」而不是整数，所有条件判断必须按字符串比较。

## 背景

UE 项目通过 UnLua 使用 Lua 处理网络消息，序列化协议是 Protobuf。Lua 本身没有枚举类型，如果解码结果直接暴露底层整数，业务代码会充满 `if rsp.SubMsg == 1 then` 这类魔法数字：

- 可读性差，不知道 1 代表什么；
- 协议增删枚举值后容易错位；
- 调试打印不直观。

`lua-protobuf`（以及 `pbc` 等同类库）为此做了一层映射：反序列化时检测到字段是枚举类型，就把整数转换成 `.proto` 中定义的枚举名称字符串，再写入 Lua table。这是库的默认行为，也是本项目大量业务代码按字符串判断的前提。

## 核心原理

### 解码时的类型映射

```mermaid
sequenceDiagram
    participant Server as 服务端
    participant Net as UE 客户端网络层
    participant PB as lua-protobuf
    participant Lua as Lua 业务层

    Server->>Net: 二进制 Protobuf 数据包
    Net->>PB: payload + 消息全名
    Note over PB: 字段 SubMsg 为枚举<br/>线上值为 1
    PB->>Lua: 构造 table<br/>SubMsg = "TradeSubMsg_Query"
    Lua->>Lua: if rsp.SubMsg == "TradeSubMsg_Query" then
```

也就是说，同一个字段在三个视角下有三种表现：

| 视角 | `SubMsg` 的值 |
|:-----|:--------------|
| `.proto` 定义 | 枚举类型 `TradeSubMsg` |
| 二进制线上 | varint，例如 `1` |
| Lua 解码结果 | 字符串 `"TradeSubMsg_Query"` |

业务层只接触第三种。

### 协议定义示例

```protobuf
// trade.proto
enum TradeSubMsg {
    TradeSubMsg_None  = 0;
    TradeSubMsg_Query = 1;
    TradeSubMsg_Buy   = 2;
}

message TradeRsp {
    TradeSubMsg SubMsg = 1;
    // ...
}
```

### Lua 判断示例

```lua
-- @file: MarketManager.lua
function MarketManager:_OnTradeRsp(rsp)
    if not rsp then return end

    -- rsp.SubMsg 是字符串 "TradeSubMsg_Query"，不是数字 1
    if rsp.SubMsg ~= "TradeSubMsg_Query" then
        return
    end

    -- 执行交易查询成功后的逻辑
    print("Trade Query Success!")
end
```

## 协议与实现

### 正确的判断方式

| 写法 | 结果 | 说明 |
|:-----|:-----|:-----|
| `rsp.SubMsg == "TradeSubMsg_Query"` | 正确 | 与解码结果一致 |
| `rsp.SubMsg == 1` | 永远为假 | 字符串与数字比较不相等 |
| `tonumber(rsp.SubMsg) == 1` | 错误 | 枚举名称不是数字字符串，转换结果为 `nil` |
| `string.find(rsp.SubMsg, "Query")` | 不推荐 | 子串匹配易误命中，且依赖命名 |
| `rsp.SubMsg == "tradesubmsg_query"` | 永远为假 | Lua 字符串比较区分大小写 |

推荐模式是「先判空、再精确匹配、未命中直接返回」：

```lua
function SomeModel:_OnSomeRsp(rsp)
    if not rsp or not rsp.SubMsg then
        return
    end

    local sub = rsp.SubMsg
    if sub == "SomeSubMsg_Update" then
        self:_HandleUpdate(rsp.Update)
    elseif sub == "SomeSubMsg_Delete" then
        self:_HandleDelete(rsp.Delete)
    else
        -- 未知或不需要处理的子消息
    end
end
```

### 枚举名从哪来

字符串内容严格等于 `.proto` 中的枚举值标识符，包含：

- 枚举名前缀：`TradeSubMsg_`；
- 原始大小写与下划线；
- 不做本地化、不做驼峰转换。

因此 `.proto` 中重命名枚举值，等价于修改了 Lua 侧的协议常量。服务端与客户端必须同步，否则会出现“分支永远不命中”的静默故障。

### 与 `MsgType` 分发的关系

7.2 中的 `RspDispatchTable` 用数字 `MsgType` 作为 key，那是**客户端协议常量**，不是 Protobuf 枚举字段。两层不要混淆：

| 层级 | 表现形式 | 用途 |
|:-----|:---------|:-----|
| `ProtocolType` / `MsgType` | 包头中的 1 字节整数 | 决定用哪个消息类解码 |
| 消息内枚举（如 `SubMsg`） | Lua 字符串 | 决定消息内部的业务分支 |

包头在进入 Protobuf 解码前就被消费，所以它仍是数字；包体中的枚举则已经过 `lua-protobuf` 映射，变成字符串。

### 发送方向

业务层构造请求时是否可以直接给枚举字段赋字符串，文档未明确。稳妥做法是遵循项目现有 `Send*Req()` 的写法，不自行假设；如果必须手工构造，先确认当前 `lua-protobuf` 版本对枚举名称序列化的支持行为。

## 踩坑排查

| 现象 | 根因 | 处理 |
|:-----|:-----|:-----|
| 分支永远不执行 | 用整数与字符串比较 | 改为枚举名称字符串 |
| 某个子消息突然失效 | `.proto` 重命名了枚举值 | 同步客户端协议并更新判断 |
| 拼写错误导致漏处理 | 字符串比较无编译期检查 | 集中常量或代码审查 |
| 打印日志是数字 | 打印的是包头 `MsgType` 或原始字段 | 区分协议层级 |
| 新枚举值走到 else | 客户端未更新枚举定义 | 同步 `cs.pb`，见 7.3 |
| 空值判断缺失 | 字段可能为 `nil` | 先判空再比较 |

更隐蔽的一类问题是“默认值”：

- 枚举值为 0 时，解码结果通常是 `"Xxx_None"` 这类字符串；
- 如果业务代码只写了 `if rsp.SubMsg == "Xxx_Update"`，默认值会自然落入 else 分支，通常没问题；
- 但如果逻辑依赖“字段不存在”与“枚举为 None”的差异，需要单独确认库行为。该细节文档未明确，建议以实际打印结果为准。

### 工程化建议

项目现有代码大量直接使用字符串字面量，简单直接，但缺少拼写保护。若团队希望降低风险，可以：

1. 为常用枚举建立 Lua 常量表，例如 `TradeSubMsg.Query = "TradeSubMsg_Query"`；
2. 把常量表放在协议模块内，与 `MsgType` 常量同源维护；
3. 业务层只引用常量，不直接写字符串。

这属于团队约定，文档未规定必须如此；无论采用哪种方式，字符串内容必须与 `.proto` 完全一致。

## 检查清单

- [ ] 枚举字段使用字符串名称比较，没有使用数字。
- [ ] 比较前对 `rsp` 和枚举字段做了判空。
- [ ] 字符串大小写、下划线、前缀与 `.proto` 完全一致。
- [ ] 协议重命名枚举后，客户端判断逻辑同步更新。
- [ ] 没有把包头 `MsgType` 与消息内 `SubMsg` 混为一谈。
- [ ] 未知枚举值有安全的 else/兜底分支。
- [ ] 关键分支的日志打印实际枚举字符串，便于定位。

## 相关章节

- [7.2 WebSocket 封包与协议分发](02-WebSocket封包与协议分发.md)：`MsgType` 与包头分发。
- [7.3 Protobuf 编码与协议更新](03-Protobuf编码与协议更新.md)：枚举定义变更后的协议同步。
- [12.2 Steam 交易市场接入](../12-Steam与平台集成/02-Steam交易市场接入.md)：交易相关子消息的协议背景。

## 来源

- `Projs/GoldenCity/doc/Network_Protobuf/Protobuf_Enum_In_Lua.md`：背景知识、`.proto` 与 Lua 示例、转换流程、常见问题与避坑指南。

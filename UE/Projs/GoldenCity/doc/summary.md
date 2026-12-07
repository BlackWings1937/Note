# 黄金之城 (GoldenCity) 开发笔记摘要

本文档用于记录和追踪项目中涉及的各类开发经验、踩坑记录及系统设计文档。

## 目录结构与摘要

### 1. 客户端网络与协议 (Network_Protobuf)
- **[Protobuf 枚举类型在 Lua 中的转换机制](./Network_Protobuf/Protobuf_Enum_In_Lua.md)**
  - **摘要**: 记录了在 Lua (UnLua) 环境中接收服务端 Protobuf 数据时，`.proto` 中定义的枚举类型会被自动转换为对应的字符串类型（例如返回 `"TradeSubMsg_Query"` 而不是数字 `1`）。介绍了如何在 Lua 脚本中正确判断枚举消息以避免逻辑错误。

### 2. UI 系统与 UMG (UI_UMG)
- **[UMG Widget 鼠标事件与 Visibility 属性配置](./UI_UMG/UMG_Mouse_Event_Visibility.md)**
  - **摘要**: 详细说明了 UI 控件（如 K 线图 `WBP_KLineChart`）若要正确监听鼠标点击和缩放等输入事件，不仅需要将自身的 `Visibility` 设为 `Visible`，还必须保证其层级树上**所有母节点**没有被设为 `Hit Test Invisible`（俗称 nohit）。解释了 Slate 底层的命中测试穿透原理。

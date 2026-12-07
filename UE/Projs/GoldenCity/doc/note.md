The user wants me to continue the investigation. I need to understand the full protobuf setup. Let me read the remaining proto files and understand the packet structure better. I also need to look at the UE-side Lua code to understand how packets are sent/received, and how the sub-protocol types work.

Let me read more proto files and the xresloader proto to understand the dependency, then look at the UE Lua side for packet handling.
让我继续读取剩余的关键 proto 文件和 UE 侧 Lua 协议代码，以完全理解封包格式和子协议映射。
Now let me look at the UE-side Lua code to understand the packet protocol handling, specifically how messages are sent and received with the 3-byte header.
现在让我看 UE 侧 Lua 协议处理代码，了解封包收发的完整逻辑。
The UE source code might be in a different location. Let me search for it.
-
-
Now I have a very thorough understanding of the protocol structure. Let me also read the ConnectionService.lua to understand how the UE-side sends binary packets with the 3-byte header.
现在让我看 UE 侧的 NetworkManager 如何构建包头并发送二进制帧。
Now I have a very thorough understanding of the complete system. Let me also read the WebSocketLuaBinding.cpp to understand how the UE side parses incoming binary packets and dispatches them.
最后确认 UE 侧 Lua 绑定如何解析收到的二进制包并派发到 Lua。
-
Now I have a complete understanding of the entire system. Let me also check the remaining proto files to see if there's anything I missed. Let me also look at the config.json file in the Godot project.

Let me now read the remaining proto files and the Godot config.json to understand the complete picture before formulating my plan.
让我读取剩余的几个 proto 文件和 Godot 侧的 config.json，以获得完整全貌。
Now I have a complete and thorough understanding of the entire system. Let me now formulate a detailed plan for Phase 2. Here's what I know:

## Key Facts:

### 1. Packet Format (3-byte header):
- `HeaderLength (1B, always 3)` + `ProtocolType (1B, = common.MsgType enum)` + `SubProtocolType (1B)` + `Protobuf Payload`
- WebSocket frame boundaries handle message delimitation - no length prefix needed
- Header parsing on UE side: `BinaryData[0]` = HeaderLen (3), `BinaryData[1]` = ProtocolType, `BinaryData[2]` = SubProtocolType

### 2. Proto files:
- **common.proto**: Contains all shared enums (MsgType, ScoreType, MailType, BuildingType, etc.)
- **cs/*.proto**: 23 proto files covering all game protocols
- All cs protos use `package gc.goldencity.cs`
- `common.proto` imports `xresloader/xresloader.proto` for custom enum options

### 3. MsgType values:
- Heartbeat=4, Login=2, Logout=3, Score=6, Building=7, WorldEnergy=8, Item=9, EnergyPool=10, Laborer=11, Hero=12, ClientReport=13, WorldGold=14, Counter=15, Smelter=16, FuncUnlock=17, WorldCount=18, Accessory=19, Quest=20, Environment=21, Incident=22, Chapter=23, Trade=24, AssetValue=25, Rank=26, TechTree=27, UpgradeSlot=28, Mail=29, Err=99

### 4. Dispatch Table (from Lua ProtoPacket):
- Each ProtocolType maps to a specific Rsp message name:
  - Login → LoginRsp, Heartbeat → HeartbeatRsp, Score → ScoreRsp, Building → BuildingRsp, etc.
  - FuncUnlock → FuncUnlockNty (notification, not Rsp)
  - Err → ErrorRsp

### 5. Existing Godot C# code:
- `NetworkGateway.cs`: Already has `OnRemoteBinaryStandalone` event that fires in Standalone mode
- `AppLifecycleManager.cs`: State machine already working
- `MainThreadDispatcher.cs`: Thread marshaling ready
- `Google.Protobuf 3.25.3` already in csproj

### 6. xresloader dependency:
- `common.proto` imports `xresloader/xresloader.proto` which imports `google/protobuf/descriptor.proto`
- This uses custom options like `[(org.xresloader.enum_alias) = "..."]`
- For C# codegen, we need to handle this dependency

### 7. Approach for Phase 2:

The user wants:
1. **接入 Protobuf** - Ability to parse all UE↔server protocols
2. **将解析后的对象通过设计的网络事件发给 Godot 业务层做表现**

Now, the question is: should we use static C# protobuf codegen (protoc --csharp_out) or dynamic runtime loading (like UE's lua-protobuf using FileDescriptorSet)?

Let me analyze both approaches:

**Option A: Static C# Codegen (protoc --csharp_out)**
- Pros: Type-safe, IDE intellisense, no runtime overhead
- Cons: Need to handle xresloader option dependency during compilation, generates many files, need to regenerate when proto changes
- The xresloader issue: `common.proto` imports `xresloader/xresloader.proto` which imports `google/protobuf/descriptor.proto`. When running `protoc --csharp_out`, we need all these proto files available. But the xresloader extensions use `extend google.protobuf.EnumValueOptions` which means we need descriptor.proto. We can either:
  1. Include all proto paths in the protoc command
  2. Strip the xresloader import from common.proto before compiling

**Option B: Dynamic Runtime Loading (Google.Protobuf.Reflection)**
- Load the `cs.pb` FileDescriptorSet at runtime, build a TypeRegistry, use DynamicMessage to parse
- Pros: No codegen step, uses the same `cs.pb` file as UE's Lua side
- Cons: No type safety, harder to use in C#, reflection-based parsing is slower
- Google.Protobuf 3.25.x supports this via `FileDescriptorSet`

Wait, actually looking more carefully at the user's requirement: "有能力解析ue和服务器交互的所有协议" - they want the ability to parse ALL protocols, not just a few. And "将解析后的对象通过设计的网络事件发给godot业务层做表现" - they want to dispatch parsed objects as events to the Godot business layer.

Given this requirement, I think the best approach is:

**Recommended: Static C# Codegen for all cs/*.proto files**

This gives us:
1. Full type safety for all protocols
2. Strong IDE support
3. Can be easily regenerated when proto changes
4. The xresloader option can be handled by including the proto paths

For the xresloader dependency issue, we have a few options:
- Option 1: Pass all proto paths including xresloader and google/protobuf to protoc
- Option 2: Create a modified copy of common.proto that strips the xresloader import (since we only need the enum values, not the custom options)
- Option 3: Use the `--include_imports` flag and provide all source protos

Actually, let me think about this more carefully. The xresloader.proto extends `google.protobuf.EnumValueOptions` to add the `enum_alias` field. When we compile common.proto with `protoc --csharp_out`, it will try to resolve the xresloader import. If we include the xresloader proto path, protoc will compile it but it will generate C# code for the extension classes too. This might work but could add noise.

Actually, the simplest approach is to just include all proto paths when running protoc. Let me draft the plan.

Wait, but there's also a consideration: the user said "当前项目的协议，protobuf" and pointed to DesignConfig/protocol. The proto files are already there with a build script. We should be able to run protoc to generate C# code.

Let me think about the plan structure:

### Phase 2 Plan:

**Step 1: Protobuf C# 代码生成**
- Write a batch script to generate C# code from all proto files
- Handle the xresloader dependency
- Output to `scripts/Protocol/Generated/` directory
- The script should be rerunnable

**Step 2: ProtocolDispatcher (协议分发器)**
- A central class that:
  1. Receives raw binary frames from `NetworkGateway.OnRemoteBinaryStandalone`
  2. Parses the 3-byte header to get ProtocolType and SubProtocolType
  3. Looks up the corresponding Protobuf message type
  4. Deserializes the payload
  5. Dispatches typed events to subscribers

**Step 3: NetworkEventHub (网络事件总线)**
- A Godot Node-based event system that:
  - Exposes typed events for each protocol (e.g., `OnScoreUpdate`, `OnMailUpdate`, `OnHeartbeatRsp`)
  - Allows business layer to subscribe to specific protocol events
  - All events are dispatched on the main thread (via MainThreadDispatcher)

**Step 4: HeartbeatManager (心跳管理器)**
- Takes over heartbeat sending during StandaloneMode
- 5-second interval
- Constructs HeartbeatReq protobuf, wraps with 3-byte header, sends via NetworkGateway
- Tracks last ServerTime from HeartbeatRsp

Let me think about the codegen approach more carefully.

For protoc C# codegen, we need:
1. `protoc` binary (already exists in DesignConfig/protocol/protoc.exe)
2. All proto files and their dependencies accessible via -I paths
3. The xresloader.proto and descriptor.proto need to be available

The command would be something like:
```
protoc.exe --csharp_out=scripts/Protocol/Generated \
  -I. -Igoogle \
  common/common.proto \
  cs/*.proto
```

But wait, `common.proto` imports `xresloader/xresloader.proto`, and `xresloader.proto` imports `google/protobuf/descriptor.proto`. So we need to include the xresloader directory in the proto path.

Actually, the simplest solution: just provide all -I paths and include all needed protos:
```
protoc.exe --csharp_out=scripts/Protocol/Generated \
  -I. -Igoogle \
  common/common.proto \
  cs/goldencity.proto cs/score.proto cs/building.proto ... \
  xresloader/xresloader.proto
```

But actually, when you compile `common.proto` which imports `xresloader/xresloader.proto`, protoc will automatically resolve the import if the -I path includes the directory containing `xresloader/`. And since xresloader.proto imports `google/protobuf/descriptor.proto`, we need the google path too.

Let me check: the protocol directory has `google/protobuf/descriptor.proto` and `xresloader/xresloader.proto`. So running from the protocol directory with `-I.` should resolve both imports.

For C# output, we should also consider that Google.Protobuf 3.25.3 will work with protoc 3.x generated code. The xresloader custom options will generate some extension classes but they won't interfere with the actual message parsing.

Actually, let me reconsider. Maybe there's a simpler approach that avoids the xresloader issue entirely. We could:
1. Create a "stripped" version of common.proto that removes the `import "xresloader/xresloader.proto";` line and all `[(org.xresloader.enum_alias) = "..."]` annotations
2. Use this stripped version for C# codegen

But this creates maintenance overhead. Let me think...

Actually, the best approach is to just include everything. The xresloader extensions are just custom options on enum values - they don't affect the wire format at all. When we generate C# code, the extensions will be compiled as static fields but won't affect the actual message types we care about.

Let me also think about whether we need ALL proto files or just a subset. The user said "有能力解析ue和服务器交互的所有协议", so we need all of them.

OK, let me now formulate the detailed plan. Let me also consider the event design.

For the event dispatch system, I'll design it to mirror the Lua side's RspDispatchTable. Here's the mapping:

| MsgType | Value | C# Type | Event |
|---------|-------|---------|-------|
| Login | 2 | LoginRsp | OnLoginRsp |
| Logout | 3 | LogoutRsp | OnLogoutRsp |
| Heartbeat | 4 | HeartbeatRsp | OnHeartbeatRsp |
| Score | 6 | ScoreRsp | OnScoreRsp |
| Building | 7 | BuildingRsp | OnBuildingRsp |
| WorldEnergy | 8 | WorldEnergyRsp | OnWorldEnergyRsp |
| Item | 9 | ItemRsp | OnItemRsp |
| EnergyPool | 10 | EnergyPoolRsp | OnEnergyPoolRsp |
| Laborer | 11 | LaborerRsp | OnLaborerRsp |
| Hero | 12 | HeroRsp | OnHeroRsp |
| WorldGold | 14 | WorldGoldRsp | OnWorldGoldRsp |
| Counter | 15 | CounterRsp | OnCounterRsp |
| Smelter | 16 | SmelterRsp | OnSmelterRsp |
| FuncUnlock | 17 | FuncUnlockNty | OnFuncUnlockNty |
| WorldCount | 18 | WorldCountRsp | OnWorldCountRsp |
| Accessory | 19 | AccessoryRsp | OnAccessoryRsp |
| Quest | 20 | QuestRsp | OnQuestRsp |
| Environment | 21 | EnvironmentRsp | OnEnvironmentRsp |
| Incident | 22 | IncidentRsp | OnIncidentRsp |
| Chapter | 23 | ChapterRsp | OnChapterRsp |
| Trade | 24 | TradeRsp | OnTradeRsp |
| AssetValue | 25 | AssetValueRsp | OnAssetValueRsp |
| Rank | 26 | RankRsp | OnRankRsp |
| TechTree | 27 | TechTreeRsp | OnTechTreeRsp |
| UpgradeSlot | 28 | UpgradeSlotRsp | OnUpgradeSlotRsp |
| Mail | 29 | MailRsp | OnMailRsp |
| Err | 99 | ErrorRsp | OnErrorRsp |
| Profile | 1 | BatchProfileRsp | OnProfileRsp |

Now let me think about whether we should use static codegen or dynamic loading.

Actually, I just realized something important. The user's requirement says "有能力解析ue和服务器交互的所有协议" - this means they want to be able to parse ALL protocols. And then "将解析后的对象通过设计的网络事件发给godot业务层做表现" - they want to dispatch parsed objects as events to the business layer.

For the business layer to consume these events, they need typed objects. With static codegen, they get strongly typed C# classes (e.g., `ScoreRsp`, `MailRsp`). With dynamic loading, they'd get `Dictionary<string, object>` or `DynamicMessage` which is harder to work with.

So static codegen is the better choice. Let me finalize the plan.

Actually wait - let me reconsider the xresloader issue. Let me check if protoc can handle it.

When running:
```
protoc --csharp_out=output -I. common/common.proto cs/*.proto
```

The `common.proto` has `import "xresloader/xresloader.proto";`. With `-I.`, protoc will look for `xresloader/xresloader.proto` relative to the current directory, which should find `./xresloader/xresloader.proto`. Then `xresloader.proto` has `import "google/protobuf/descriptor.proto";`, which with `-I.` will look for `./google/protobuf/descriptor.proto`. Let me check if that file exists.

Yes, `google/protobuf/descriptor.proto` exists in the protocol directory (we saw it in the directory listing). So the command should work.

But we also need to include `-Igoogle` or just `-I.` since `google/protobuf/descriptor.proto` is at `./google/protobuf/descriptor.proto` relative to the protocol directory.

Wait, looking at the `conv_cs_pb.bat`:
```
protoc.exe -o cs/cs.pb -I. google/protobuf/descriptor.proto common/*.proto cs/*.proto
```

So it uses `-I.` and explicitly lists `google/protobuf/descriptor.proto` as a source file. For C# codegen, we don't want to generate C# code for `descriptor.proto` or `xresloader.proto` - we just need them as imports.

For `protoc --csharp_out`, only the files explicitly listed on the command line will have C# output generated. Imported files that are not listed won't have output generated, but they need to be resolvable via `-I` paths.

So the command would be:
```
protoc --csharp_out=output -I. common/common.proto cs/goldencity.proto cs/score.proto cs/building.proto ... (all cs/*.proto files)
```

This should work! The xresloader and descriptor protos will be resolved as imports but won't generate C# output.

But wait, there might be an issue. The xresloader.proto uses `extend google.protobuf.EnumValueOptions` which defines custom options. When protoc compiles common.proto, it needs to know about these extensions. If xresloader.proto is resolvable via -I, protoc will load it and the extensions will be available. The C# generated code for common.proto will include references to the extension classes from xresloader, but since we're not generating xresloader C# code, this could cause compilation errors.

Hmm, let me think about this. Actually, in C# protobuf, custom options are handled differently. The generated C# code for common.proto would reference the xresloader's extension classes if they're used as options. But since we're not generating C# code for xresloader.proto, those references would be missing.

However, looking at the proto files more carefully, the xresloader options are only on enum values:
```
MailType_System = 1[(org.xresloader.enum_alias) = "系统邮件"];
```

In C# protobuf, enum value options don't generate direct code references - they're stored in the descriptor. So the generated C# code for common.proto should compile fine without the xresloader C# code, because the options are only metadata.

Actually, I'm not 100% sure about this. Let me think of a safer approach.

The safest approach: strip the xresloader import and options before compiling. We can create a simple script that:
1. Copies common.proto to a temp file
2. Removes the `import "xresloader/xresloader.proto";` line
3. Removes all `[(org.xresloader.enum_alias) = "..."]` annotations using regex
4. Compiles the cleaned proto

Or, even simpler: just compile with xresloader included. If it works, great. If not, we strip.

Actually, looking at Google.Protobuf documentation, for proto3 with C#, enum value options are stored in the descriptor but don't generate direct code references. The generated C# code should compile fine. Let me proceed with the full compilation approach.

OK let me now write the detailed plan. I'll also need to think about the file structure.

### Proposed File Structure:

```
scripts/
├── Protocol/
│   ├── FrameProtocol.cs          (existing - IPC frame protocol)
│   ├── SimpleJson.cs             (existing)
│   ├── Generated/                (NEW - protoc generated C# files)
│   │   ├── Common.cs             (from common.proto)
│   │   ├── Goldencity.cs         (from goldencity.proto)
│   │   ├── Score.cs              (from score.proto)
│   │   ├── Building.cs           (from building.proto)
│   │   ├── ... etc
│   ├── PacketHeader.cs           (NEW - 3-byte header parse/build)
│   ├── ProtocolDispatcher.cs      (NEW - binary frame → typed event dispatch)
│   └── NetworkEventHub.cs        (NEW - typed event subscriptions for business layer)
├── Core/
│   ├── NetworkGateway.cs         (existing - modify to wire up dispatcher)
│   ├── AppLifecycleManager.cs    (existing - modify to start/stop heartbeat)
│   ├── AppState.cs               (existing)
│   └── MainThreadDispatcher.cs   (existing)
├── Protocol/
│   ├── HeartbeatManager.cs       (NEW - standalone mode heartbeat)
```

Actually, looking at the existing structure, `scripts/Protocol/` already exists. Let me put the generated files and new protocol handling code there.

Let me finalize the plan:

### Phase 2: Protobuf 接入与网络事件分发

#### 2.1 Protobuf C# 代码生成

**目标**: 从 `DesignConfig/protocol/` 下的所有 proto 文件生成 C# 类

**方法**: 
- 编写 `gen_csharp.bat` 脚本，调用 `protoc.exe --csharp_out`
- 输出到 `GoddotApp/scripts/Protocol/Generated/`
- 处理 xresloader 依赖（通过 -I 路径包含）

**涉及文件**:
- 新建 `DesignConfig/protocol/gen_csharp.bat`
- 生成约 23 个 C# 文件到 `scripts/Protocol/Generated/`
- 修改 `GoldenCity.csproj` 将 Generated 目录纳入编译

#### 2.2 封包协议处理 (PacketHeader + ProtocolDispatcher)

**PacketHeader.cs**:
- 解析 3 字节包头: `HeaderLen(1B) + ProtocolType(1B) + SubProtocolType(1B)`
- 构建包头: `[3, protocolType, subProtocolType]`
- 与 UE 侧 `FMessagePacketHeader` 完全对齐

**ProtocolDispatcher.cs**:
- 订阅 `NetworkGateway.OnRemoteBinaryStandalone`
- 解析包头 → 查找 MsgType → 反序列化 payload → 派发类型化事件
- 维护 `MsgType → IMessage` 的映射表（与 Lua 侧 RspDispatchTable 对齐）
- 所有事件通过 `MainThreadDispatcher` 编排到主线程

#### 2.3 网络事件总线 (NetworkEventHub)

**设计理念**: 类似 UE 侧的 EventManager + EventEnum

- 按协议类型暴露强类型 C# event:
  ```csharp
  event Action<HeartbeatRsp> OnHeartbeatRsp;
  event Action<ScoreRsp> OnScoreRsp;
  event Action<MailRsp> OnMailRsp;
  event Action<ErrorRsp> OnErrorRsp;
  // ... 所有协议
  ```

- 业务层订阅示例:
  ```csharp
  networkHub.OnScoreRsp += (rsp) => {
      if (rsp.SubMsg == ScoreSubMsg.Update) {
          foreach (var update in rsp.Update.Update) {
              GD.Print($"Score {update.Type} changed by {update.Delta}, now {update.Value}");
          }
      }
  };
  ```

#### 2.4 心跳管理器 (HeartbeatManager)

- `AppLifecycleManager` 在进入 `StandaloneMode` 时启动心跳
- 5 秒间隔构造 `HeartbeatReq{ClientTime, ServerTime}` 
- 序列化 + 包头 `[3, 4(Heartbeat), 0]` → 经 `NetworkGateway.SendToRemoteAsync` 发送
- 收到 `HeartbeatRsp` 时记录 `ServerTime` 供下次使用
- 切回 `ProxyMode` 时停止心跳

#### 2.5 接线整合

- 修改 `GameRoot.cs`: 创建 `ProtocolDispatcher`、`NetworkEventHub`、`HeartbeatManager`
- 修改 `NetworkGateway.cs`: 确保 `OnRemoteBinaryStandalone` 事件正确连接
- 修改 `AppLifecycleManager.cs`: 状态切换时启停心跳

Let me draw a mermaid diagram for the data flow.

Actually, I should also mention that since we're generating C# code for ALL proto files, we'll have full type safety for all 27+ protocol types. This is important because the user specifically asked for the ability to parse all protocols.

Let me also think about potential issues:

1. **xresloader dependency**: The common.proto imports xresloader.proto which extends google.protobuf.EnumValueOptions. When generating C# code, protoc will need to resolve this import. With `-I.` pointing to the protocol directory, this should work. The generated C# code for enum value options in proto3 should not cause compilation issues.

2. **proto3 vs proto2**: All proto files use `syntax = "proto3"`, which is compatible with Google.Protobuf 3.25.3.

3. **Namespace**: The C# namespace will be based on the proto package. `common` → namespace `common`, `gc.goldencity.cs` → namespace `gc.goldencity.cs`. We might want to adjust this using `option csharp_namespace`.

4. **Oneof handling**: Many Rsp messages use `oneof data`, which C# protobuf handles via `oneof` field with `Case` property. This is straightforward in C#.

Let me now write the complete plan.

Actually, I should also consider whether to add `option csharp_namespace = "GoldenCity.Protocol";` to the proto files or handle it via command-line options. The cleanest approach is to use the `--csharp_opt` flag:
```
protoc --csharp_out=output --csharp_opt=base_namespace=GoldenCity.Protocol common/common.proto cs/*.proto
```

But this might conflict with the proto files' existing `option go_package`. We should not modify the proto files. Instead, we can use the `file_extension` and `base_namespace` options.

Actually, for simplicity, let's just generate with the default namespace (based on proto package) and add `using` aliases in our code. Or we can use `--csharp_opt=file_extension=.g.cs` to distinguish generated files.

Hmm, let me keep it simple. The default namespace from proto3 package will be:
- `common` → `Common` (C# convention capitalizes first letter)
- `gc.goldencity.cs` → `Gc.Goldencity.Cs` or similar

Actually, Google.Protobuf's C# codegen converts proto package to C# namespace by:
- Converting to PascalCase per segment
- `common` → `Common`
- `gc.goldencity.cs` → `Gc.Goldencity.Cs`

This should be fine. We'll just add `using` statements in our code.

Let me now write the plan as a clear, actionable document.

One more thing to consider: the `cs.pb` file. This is a FileDescriptorSet binary that UE's Lua side uses for dynamic protobuf loading. We could potentially use the same approach in C# with `Google.Protobuf.Reflection.FileDescriptorSet`. But as I discussed, static codegen is better for type safety.

However, there's a consideration: if the proto files change frequently during development, regenerating C# code is an extra step. But the user's project already has a proto build pipeline (`conv_cs_pb.bat`), so adding a C# codegen step is natural.

OK, I'm ready to write the plan. Let me be comprehensive but focused.

Wait, I should also check if there are any issues with the `cs.pb` file format vs what Google.Protobuf C# expects. The `cs.pb` is a `FileDescriptorSet` compiled with protoc. For C# static codegen, we don't need `cs.pb` at all - we just need the `.proto` source files.

Let me finalize the plan now.
我现在对整个系统有了完整的理解。让我总结调查结果并给出阶段2的详细实施方案。

---

## 调查总结

通过完整阅读 UE C++ 侧（`WebSocketManager.h/cpp`、`WebSocketLuaBinding.cpp`）、Lua 侧（`ProtoPacket.lua`、`ConnectionService.lua`）以及全部 23 个 proto 文件，确认了以下关键技术事实：

### 封包格式（3 字节包头）

```186:209:F:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Source\GoldenCity\WebSocket\WebSocketManager.cpp
void UWebSocketManager::SendBinaryPacket(uint8 ProtocolType, uint8 SubProtocolType, const TArray<uint8>& PayloadData)
{
	if (!WebSocket.IsValid() || !WebSocket->IsConnected())
	{
		UE_LOG(LogNetwork, Warning, TEXT("WebSocket is not connected, cannot send binary packet"));
		return;
	}

	// 构建消息包头
	FMessagePacketHeader Header;
	Header.ProtocolType = ProtocolType;
	Header.SubProtocolType = SubProtocolType;

	// 组装完整数据包：包头 + 包体
	TArray<uint8> PacketData;
	PacketData.Reserve(Header.HeaderLength + PayloadData.Num());

	// 添加包头
	PacketData.Add(Header.HeaderLength);
	PacketData.Add(Header.ProtocolType);
	PacketData.Add(Header.SubProtocolType);

	// 添加包体（Protobuf序列化数据）
	PacketData.Append(PayloadData);

	// 发送二进制数据
	SendBinaryData(PacketData);
```

UE 收包时按第 0 字节 `HeaderLength` 剥离包头，取 `ProtocolType` 和 `SubProtocolType`：

```295:302:F:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Source\GoldenCity\WebSocket\WebSocketLuaBinding.cpp
	// 解析包头：第0字节为包头长度
	if (BinaryData.Num() < 1)
	{
		return;
	}
	const int32 HeaderLen = BinaryData[0];
	const uint8 ProtocolType = (BinaryData.Num() > 1) ? BinaryData[1] : 0;
	const uint8 SubProtocolType = (BinaryData.Num() > 2) ? BinaryData[2] : 0;
```

### 协议分发表（Lua 侧已有完整映射）

```112:141:F:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Content\Script\Managers\NetworkManager\ProtoPacket.lua
    RspDispatchTable = {
        [PT.Login]     = { msgName = "gc.goldencity.cs.LoginRsp",     eventName = _GDC.EventEnum.NET_ON_LOGIN_RSP },
        [PT.Logout]    = { msgName = "gc.goldencity.cs.LogoutRsp",    eventName = _GDC.EventEnum.NET_ON_LOGOUT_RSP },
        [PT.Heartbeat] = { msgName = "gc.goldencity.cs.HeartbeatRsp", eventName = _GDC.EventEnum.NET_ON_HEARTBEAT_RSP },
        [PT.GM]        = { msgName = "gc.goldencity.cs.GMRsp",        eventName = _GDC.EventEnum.NET_ON_GM_RSP },
        [PT.Score]     = { msgName = "gc.goldencity.cs.ScoreRsp",     eventName = _GDC.EventEnum.NET_ON_SCORE_RSP },
        [PT.Building]  = { msgName = "gc.goldencity.cs.BuildingRsp",  eventName = _GDC.EventEnum.NET_ON_BUILDING_RSP },
        [PT.Item]  = { msgName = "gc.goldencity.cs.ItemRsp",  eventName = _GDC.EventEnum.NET_ON_ITEM_RSP },
        [PT.WorldEnergy]  = { msgName = "gc.goldencity.cs.WorldEnergyRsp",  eventName = _GDC.EventEnum.NET_ON_WORLD_ENERGY_RSP },
        [PT.Hero]  = { msgName = "gc.goldencity.cs.HeroRsp",  eventName = _GDC.EventEnum.NET_ON_HERO_RSP },
        [PT.Laborer]  = { msgName = "gc.goldencity.cs.LaborerRsp",  eventName = _GDC.EventEnum.NET_ON_LABORER_RSP },
        [PT.ClientReport]  = { msgName = "gc.goldencity.cs.ClientReportRsp",  eventName = _GDC.EventEnum.NET_ON_CLIENT_REPORT_RSP },
        [PT.WorldGold] = { msgName = "gc.goldencity.cs.WorldGoldRsp", eventName = _GDC.EventEnum.NET_ON_WORLD_GOLD_RSP },
        [PT.Smelter] = { msgName = "gc.goldencity.cs.SmelterRsp", eventName = _GDC.EventEnum.NET_ON_SMELTER_RSP },
        [PT.Accessory] = { msgName = "gc.goldencity.cs.AccessoryRsp", eventName = _GDC.EventEnum.NET_ON_ACCESSORY_RSP },
        [PT.Quest] = { msgName = "gc.goldencity.cs.QuestRsp", eventName = _GDC.EventEnum.NET_ON_QUEST_RSP },
        [PT.Environment] = { msgName = "gc.goldencity.cs.EnvironmentRsp", eventName = _GDC.EventEnum.NET_ON_ENVIRONMENT_RSP },
        [PT.Incident] = { msgName = "gc.goldencity.cs.IncidentRsp", eventName = _GDC.EventEnum.NET_ON_INCIDENT_RSP },
        [PT.Chapter] = { msgName = "gc.goldencity.cs.ChapterRsp", eventName = _GDC.EventEnum.NET_ON_CHAPTER_RSP },
        [PT.FuncUnlock] = { msgName = "gc.goldencity.cs.FuncUnlockNty", eventName = _GDC.EventEnum.NET_ON_FUNC_UNLOCK_NTY },
        [PT.Err] = { msgName = "gc.goldencity.cs.ErrorRsp", eventName = _GDC.EventEnum.NET_ON_ERROR_RSP },
        [PT.EnergyPool] = { msgName = "gc.goldencity.cs.EnergyPoolRsp", eventName = _GDC.EventEnum.NET_ON_ENERGY_POOL_RSP },
        [PT.Trade]     = { msgName = "gc.goldencity.cs.TradeRsp",      eventName = _GDC.EventEnum.NET_ON_TRADE_RSP },
        [PT.AssetValue] = { msgName = "gc.goldencity.cs.AssetValueRsp", eventName = _GDC.EventEnum.NET_ON_ASSET_VALUE_RSP },
        [PT.TechTree]  = { msgName = "gc.goldencity.cs.TechTreeRsp",   eventName = _GDC.EventEnum.NET_ON_TECH_TREE_RSP },
        [PT.UpgradeSlot] = { msgName = "gc.goldencity.cs.UpgradeSlotRsp", eventName = _GDC.EventEnum.NET_ON_UPGRADE_SLOT_RSP },
        [PT.Mail]      = { msgName = "gc.goldencity.cs.MailRsp",        eventName = _GDC.EventEnum.NET_ON_MAIL_RSP },
        [PT.Rank]      = { msgName = "gc.goldencity.cs.RankRsp",        eventName = _GDC.EventEnum.NET_ON_RANK_RSP },
        [PT.Profile]   = { msgName = "gc.goldencity.cs.BatchProfileRsp",  eventName = _GDC.EventEnum.NET_ON_PROFILE_RSP },
    }
```

### 现有 Godot 侧已有的基础

`NetworkGateway.cs` 已经在 `StandaloneMode` 下将远程下行帧通过 `OnRemoteBinaryStandalone` 事件抛出：

```296:318:f:/UEProj/GDC/GoldenCityDevelop/GoddotApp/scripts/Core/NetworkGateway.cs
    private void RouteRemoteMessage(byte[] msg)
    {
        if (IsProxyMode())
        {
            // 代理模式：原样回传给 UE。
            IWebSocketConnection ue;
            lock (_ueLock)
            {
                ue = _ueSocket;
            }

            if (ue != null && ue.IsAvailable)
            {
                MainThreadDispatcher.Log($"[Remote] 转发服务器消息给客户端"+msg.Length);
                ue.Send(msg);
            }
        }
        else
        {
            // 保活模式：交给上层解析（阶段2 ProtobufHandler）。
            OnRemoteBinaryStandalone?.Invoke(msg);
        }
    }
```

`Google.Protobuf 3.25.3` 已在 `GoldenCity.csproj` 中引用。`protoc.exe` 已存在于 `DesignConfig/protocol/` 目录。

### xresloader 依赖分析

`common.proto` 导入了 `xresloader/xresloader.proto`，后者导入了 `google/protobuf/descriptor.proto`。这三个文件都在 `DesignConfig/protocol/` 目录下。用 `protoc --csharp_out` 生成 C# 代码时，只需用 `-I.` 指向 protocol 目录即可自动解析所有导入。xresloader 的自定义 option 仅作用于枚举值的元数据，不影响 C# 消息类的生成和序列化。

---

## 阶段2 详细实施方案

### 整体架构数据流

```mermaid
flowchart LR
    participant S 
    participant G 
    participant U 
    participant S 

    S[(服务器)] -->|WS Binary Frame| GW[NetworkGateway远程接收循环]
    GW -->|OnRemoteBinaryStandalonebyte[]| PD[ProtocolDispatcher]
    PD -->|1.解析3字节包头| Hdr[ProtocolTypeSubProtocolType]
    PD -->|2.查表确定Msg类型| Map[MsgType→C#Type映射表]
    PD -->|3.Protobuf反序列化| Msg[IMessage强类型对象]
    PD -->|4.主线程编排| MTD[MainThreadDispatcher]
    MTD -->|主线程回调| HUB[NetworkEventHub]
    HUB -->|OnScoreRsp| Biz1[业务层:资源展示]
    HUB -->|OnMailRsp| Biz2[业务层:邮件通知]
    HUB -->|OnHeartbeatRsp| HM[HeartbeatManager记录ServerTime]
    HUB -->|OnErrorRsp| Biz3[业务层:错误处理]

    HM -->|5秒间隔构造心跳| GW2[NetworkGatewaySendToRemoteAsync]
    GW2 -->|WS Binary Frame| S
```

### 2.1 Protobuf C# 代码生成

**新建文件**: `DesignConfig/protocol/gen_csharp.bat`

```batch
@echo off
cd /d "%~dp0"

set OUTPUT_DIR=..\..\GoddotApp\scripts\Protocol\Generated

if not exist "%OUTPUT_DIR%" mkdir "%OUTPUT_DIR%"

echo Generating C# protobuf code...

protoc.exe --csharp_out="%OUTPUT_DIR%" ^
  -I. ^
  common/common.proto ^
  cs/goldencity.proto ^
  cs/score.proto ^
  cs/building.proto ^
  cs/laborer.proto ^
  cs/environment.proto ^
  cs/incident.proto ^
  cs/chapter.proto ^
  cs/techtree.proto ^
  cs/upgradeslot.proto ^
  cs/item.proto ^
  cs/hero.proto ^
  cs/worldenergy.proto ^
  cs/worldgold.proto ^
  cs/worldcount.proto ^
  cs/counter.proto ^
  cs/mail.proto ^
  cs/energypool.proto ^
  cs/smelter.proto ^
  cs/accessory.proto ^
  cs/quest.proto ^
  cs/rank.proto ^
  cs/trade.proto ^
  cs/assetvalue.proto

if %errorlevel% neq 0 (
  echo protoc C# generation failed
  pause
  exit /b %errorlevel%
)

echo C# protobuf code generated to %OUTPUT_DIR%
pause
```

这会生成约 24 个 `.cs` 文件到 `scripts/Protocol/Generated/`，C# 命名空间为 `Common`（来自 `common.proto`）和 `Gc.Goldencity.Cs`（来自 `cs/*.proto`）。无需修改 `GoldenCity.csproj`——Godot.NET.Sdk 会自动编译 `scripts/` 下的所有 `.cs` 文件。

### 2.2 封包协议处理

**新建文件**: `scripts/Protocol/PacketHeader.cs`

```csharp
/// <summary>
/// 3字节包头解析/构建，与 UE 侧 FMessagePacketHeader 完全对齐。
/// 格式：HeaderLength(1B,固定3) + ProtocolType(1B) + SubProtocolType(1B) + Protobuf Payload
/// </summary>
public static class PacketHeader
{
    public const int HeaderLength = 3;

    /// <summary>从原始帧中解析包头，返回 (protocolType, subProtocolType, payload起始偏移)。</summary>
    public static (byte protocolType, byte subProtocolType, int payloadOffset) Parse(byte[] frame)
    {
        if (frame == null || frame.Length < 1)
            return (0, 0, 0);

        int headerLen = frame[0];
        byte protoType = frame.Length > 1 ? frame[1] : (byte)0;
        byte subProtoType = frame.Length > 2 ? frame[2] : (byte)0;
        return (protoType, subProtoType, headerLen);
    }

    /// <summary>构建完整数据包：包头 + Protobuf payload。</summary>
    public static byte[] Build(byte protocolType, byte subProtocolType, byte[] payload)
    {
        int totalLen = HeaderLength + (payload?.Length ?? 0);
        byte[] packet = new byte[totalLen];
        packet[0] = HeaderLength;       // 固定3
        packet[1] = protocolType;
        packet[2] = subProtocolType;
        if (payload != null && payload.Length > 0)
            Buffer.BlockCopy(payload, 0, packet, HeaderLength, payload.Length);
        return packet;
    }

    /// <summary>提取 payload（跳过包头）。</summary>
    public static byte[] ExtractPayload(byte[] frame, int payloadOffset)
    {
        if (frame == null || payloadOffset >= frame.Length)
            return System.Array.Empty<byte>();
        int len = frame.Length - payloadOffset;
        byte[] payload = new byte[len];
        Buffer.BlockCopy(frame, payloadOffset, payload, 0, len);
        return payload;
    }
}
```

### 2.3 协议分发器

**新建文件**: `scripts/Protocol/ProtocolDispatcher.cs`

核心设计：维护 `MsgType → parser` 的映射表（与 Lua 侧 `RspDispatchTable` 完全对齐），收到原始帧后解析包头、反序列化、通过 `NetworkEventHub` 派发强类型事件。

```csharp
using Google.Protobuf;
using System;
using System.Collections.Generic;

/// <summary>
/// 协议分发器：接收原始二进制帧，解析3字节包头，
/// 按MsgType反序列化为强类型Protobuf对象，通过NetworkEventHub派发到业务层。
/// 所有回调经MainThreadDispatcher编排到Godot主线程。
/// </summary>
public class ProtocolDispatcher
{
    private readonly NetworkEventHub _eventHub;

    // MsgType → 解析器 的映射表
    private readonly Dictionary<byte, Func<byte[], IMessage>> _parsers = new();

    public ProtocolDispatcher(NetworkEventHub eventHub)
    {
        _eventHub = eventHub;
        RegisterParsers();
    }

    /// <summary>注册所有协议解析器（与Lua侧 RspDispatchTable 完全对齐）。</summary>
    private void RegisterParsers()
    {
        // common.MsgType 枚举值：Login=2, Logout=3, Heartbeat=4, Score=6, ...

        // === goldencity.proto ===
        Register(2,  Gc.Goldencity.Cs.LoginRsp.Parser);         // Login
        Register(3,  Gc.Goldencity.Cs.LogoutRsp.Parser);        // Logout
        Register(4,  Gc.Goldencity.Cs.HeartbeatRsp.Parser);     // Heartbeat
        Register(5,  Gc.Goldencity.Cs.GMRsp.Parser);            // GM
        Register(1,  Gc.Goldencity.Cs.BatchProfileRsp.Parser);  // Profile
        Register(99, Gc.Goldencity.Cs.ErrorRsp.Parser);         // Err
        Register(17, Gc.Goldencity.Cs.FuncUnlockNty.Parser);    // FuncUnlock（通知，非Rsp）

        // === score.proto ===
        Register(6,  Gc.Goldencity.Cs.ScoreRsp.Parser);         // Score

        // === building.proto ===
        Register(7,  Gc.Goldencity.Cs.BuildingRsp.Parser);      // Building

        // === item.proto ===
        Register(9,  Gc.Goldencity.Cs.ItemRsp.Parser);           // Item

        // === laborer.proto ===
        Register(11, Gc.Goldencity.Cs.LaborerRsp.Parser);       // Laborer

        // === hero.proto ===
        Register(12, Gc.Goldencity.Cs.HeroRsp.Parser);          // Hero

        // === worldenergy.proto ===
        Register(8,  Gc.Goldencity.Cs.WorldEnergyRsp.Parser);  // WorldEnergy

        // === energypool.proto ===
        Register(10, Gc.Goldencity.Cs.EnergyPoolRsp.Parser);   // EnergyPool

        // === worldgold.proto ===
        Register(14, Gc.Goldencity.Cs.WorldGoldRsp.Parser);    // WorldGold

        // === worldcount.proto ===
        Register(18, Gc.Goldencity.Cs.WorldCountRsp.Parser);    // WorldCount

        // === counter.proto ===
        Register(15, Gc.Goldencity.Cs.CounterRsp.Parser);      // Counter

        // === smelter.proto ===
        Register(16, Gc.Goldencity.Cs.SmelterRsp.Parser);       // Smelter

        // === accessory.proto ===
        Register(19, Gc.Goldencity.Cs.AccessoryRsp.Parser);    // Accessory

        // === quest.proto ===
        Register(20, Gc.Goldencity.Cs.QuestRsp.Parser);         // Quest

        // === environment.proto ===
        Register(21, Gc.Goldencity.Cs.EnvironmentRsp.Parser);  // Environment

        // === incident.proto ===
        Register(22, Gc.Goldencity.Cs.IncidentRsp.Parser);      // Incident

        // === chapter.proto ===
        Register(23, Gc.Goldencity.Cs.ChapterRsp.Parser);      // Chapter

        // === trade.proto ===
        Register(24, Gc.Goldencity.Cs.TradeRsp.Parser);         // Trade

        // === assetvalue.proto ===
        Register(25, Gc.Goldencity.Cs.AssetValueRsp.Parser);   // AssetValue

        // === rank.proto ===
        Register(26, Gc.Goldencity.Cs.RankRsp.Parser);         // Rank

        // === techtree.proto ===
        Register(27, Gc.Goldencity.Cs.TechTreeRsp.Parser);     // TechTree

        // === upgradeslot.proto ===
        Register(28, Gc.Goldencity.Cs.UpgradeSlotRsp.Parser); // UpgradeSlot

        // === mail.proto ===
        Register(29, Gc.Goldencity.Cs.MailRsp.Parser);         // Mail

        // ClientReport=13 没有独立的Rsp在分发表中（Lua侧有但实际未注册解析器）
    }

    private void Register(byte msgType, MessageParser parser)
    {
        _parsers[msgType] = (payload) => parser.ParseFrom(payload);
    }

    /// <summary>处理远程下行二进制帧（由NetworkGateway.OnRemoteBinaryStandalone调用）。</summary>
    public void HandleBinaryFrame(byte[] frame)
    {
        if (frame == null || frame.Length < PacketHeader.HeaderLength)
        {
            MainThreadDispatcher.LogErr("[Protocol] 帧过短，无法解析包头");
            return;
        }

        var (protoType, subProtoType, payloadOffset) = PacketHeader.Parse(frame);
        byte[] payload = PacketHeader.ExtractPayload(frame, payloadOffset);

        if (!_parsers.TryGetValue(protoType, out var parser))
        {
            MainThreadDispatcher.Log($"[Protocol] 未注册的 MsgType={protoType}，跳过");
            return;
        }

        try
        {
            var msg = parser(payload);
            // 编排到主线程派发
            MainThreadDispatcher.Enqueue(() =>
            {
                _eventHub.Dispatch(protoType, subProtoType, msg);
            });
        }
        catch (Exception e)
        {
            MainThreadDispatcher.LogErr($"[Protocol] 反序列化失败 MsgType={protoType}: {e.Message}");
        }
    }
}
```

### 2.4 网络事件总线

**新建文件**: `scripts/Protocol/NetworkEventHub.cs`

设计理念：为每种协议暴露强类型 C# `event`，业务层直接订阅需要的协议类型，无需关心 Protobuf 解包细节。

```csharp
using Google.Protobuf;
using Godot;
using System;

/// <summary>
/// 网络事件总线：为每种协议暴露强类型事件，业务层直接订阅。
/// 所有事件在Godot主线程触发（由ProtocolDispatcher编排）。
/// </summary>
public class NetworkEventHub
{
    // —— 核心协议事件（goldencity.proto） ——
    public event Action<Gc.Goldencity.Cs.LoginRsp> OnLoginRsp;
    public event Action<Gc.Goldencity.Cs.LogoutRsp> OnLogoutRsp;
    public event Action<Gc.Goldencity.Cs.HeartbeatRsp> OnHeartbeatRsp;
    public event Action<Gc.Goldencity.Cs.GMRsp> OnGMRsp;
    public event Action<Gc.Goldencity.Cs.BatchProfileRsp> OnProfileRsp;
    public event Action<Gc.Goldencity.Cs.ErrorRsp> OnErrorRsp;
    public event Action<Gc.Goldencity.Cs.FuncUnlockNty> OnFuncUnlockNty;

    // —— 业务协议事件 ——
    public event Action<Gc.Goldencity.Cs.ScoreRsp> OnScoreRsp;
    public event Action<Gc.Goldencity.Cs.BuildingRsp> OnBuildingRsp;
    public event Action<Gc.Goldencity.Cs.ItemRsp> OnItemRsp;
    public event Action<Gc.Goldencity.Cs.LaborerRsp> OnLaborerRsp;
    public event Action<Gc.Goldencity.Cs.HeroRsp> OnHeroRsp;
    public event Action<Gc.Goldencity.Cs.WorldEnergyRsp> OnWorldEnergyRsp;
    public event Action<Gc.Goldencity.Cs.EnergyPoolRsp> OnEnergyPoolRsp;
    public event Action<Gc.Goldencity.Cs.WorldGoldRsp> OnWorldGoldRsp;
    public event Action<Gc.Goldencity.Cs.WorldCountRsp> OnWorldCountRsp;
    public event Action<Gc.Goldencity.Cs.CounterRsp> OnCounterRsp;
    public event Action<Gc.Goldencity.Cs.SmelterRsp> OnSmelterRsp;
    public event Action<Gc.Goldencity.Cs.AccessoryRsp> OnAccessoryRsp;
    public event Action<Gc.Goldencity.Cs.QuestRsp> OnQuestRsp;
    public event Action<Gc.Goldencity.Cs.EnvironmentRsp> OnEnvironmentRsp;
    public event Action<Gc.Goldencity.Cs.IncidentRsp> OnIncidentRsp;
    public event Action<Gc.Goldencity.Cs.ChapterRsp> OnChapterRsp;
    public event Action<Gc.Goldencity.Cs.TradeRsp> OnTradeRsp;
    public event Action<Gc.Goldencity.Cs.AssetValueRsp> OnAssetValueRsp;
    public event Action<Gc.Goldencity.Cs.RankRsp> OnRankRsp;
    public event Action<Gc.Goldencity.Cs.TechTreeRsp> OnTechTreeRsp;
    public event Action<Gc.Goldencity.Cs.UpgradeSlotRsp> OnUpgradeSlotRsp;
    public event Action<Gc.Goldencity.Cs.MailRsp> OnMailRsp;

    /// <summary>
    /// 由ProtocolDispatcher在主线程调用，按MsgType派发到对应的强类型事件。
    /// </summary>
    public void Dispatch(byte msgType, byte subMsgType, IMessage msg)
    {
        try
        {
            switch (msgType)
            {
                case 1:  OnProfileRsp?.Invoke((Gc.Goldencity.Cs.BatchProfileRsp)msg); break;
                case 2:  OnLoginRsp?.Invoke((Gc.Goldencity.Cs.LoginRsp)msg); break;
                case 3:  OnLogoutRsp?.Invoke((Gc.Goldencity.Cs.LogoutRsp)msg); break;
                case 4:  OnHeartbeatRsp?.Invoke((Gc.Goldencity.Cs.HeartbeatRsp)msg); break;
                case 5:  OnGMRsp?.Invoke((Gc.Goldencity.Cs.GMRsp)msg); break;
                case 6:  OnScoreRsp?.Invoke((Gc.Goldencity.Cs.ScoreRsp)msg); break;
                case 7:  OnBuildingRsp?.Invoke((Gc.Goldencity.Cs.BuildingRsp)msg); break;
                case 8:  OnWorldEnergyRsp?.Invoke((Gc.Goldencity.Cs.WorldEnergyRsp)msg); break;
                case 9:  OnItemRsp?.Invoke((Gc.Goldencity.Cs.ItemRsp)msg); break;
                case 10: OnEnergyPoolRsp?.Invoke((Gc.Goldencity.Cs.EnergyPoolRsp)msg); break;
                case 11: OnLaborerRsp?.Invoke((Gc.Goldencity.Cs.LaborerRsp)msg); break;
                case 12: OnHeroRsp?.Invoke((Gc.Goldencity.Cs.HeroRsp)msg); break;
                case 14: OnWorldGoldRsp?.Invoke((Gc.Goldencity.Cs.WorldGoldRsp)msg); break;
                case 15: OnCounterRsp?.Invoke((Gc.Goldencity.Cs.CounterRsp)msg); break;
                case 16: OnSmelterRsp?.Invoke((Gc.Goldencity.Cs.SmelterRsp)msg); break;
                case 17: OnFuncUnlockNty?.Invoke((Gc.Goldencity.Cs.FuncUnlockNty)msg); break;
                case 18: OnWorldCountRsp?.Invoke((Gc.Goldencity.Cs.WorldCountRsp)msg); break;
                case 19: OnAccessoryRsp?.Invoke((Gc.Goldencity.Cs.AccessoryRsp)msg); break;
                case 20: OnQuestRsp?.Invoke((Gc.Goldencity.Cs.QuestRsp)msg); break;
                case 21: OnEnvironmentRsp?.Invoke((Gc.Goldencity.Cs.EnvironmentRsp)msg); break;
                case 22: OnIncidentRsp?.Invoke((Gc.Goldencity.Cs.IncidentRsp)msg); break;
                case 23: OnChapterRsp?.Invoke((Gc.Goldencity.Cs.ChapterRsp)msg); break;
                case 24: OnTradeRsp?.Invoke((Gc.Goldencity.Cs.TradeRsp)msg); break;
                case 25: OnAssetValueRsp?.Invoke((Gc.Goldencity.Cs.AssetValueRsp)msg); break;
                case 26: OnRankRsp?.Invoke((Gc.Goldencity.Cs.RankRsp)msg); break;
                case 27: OnTechTreeRsp?.Invoke((Gc.Goldencity.Cs.TechTreeRsp)msg); break;
                case 28: OnUpgradeSlotRsp?.Invoke((Gc.Goldencity.Cs.UpgradeSlotRsp)msg); break;
                case 29: OnMailRsp?.Invoke((Gc.Goldencity.Cs.MailRsp)msg); break;
                case 99: OnErrorRsp?.Invoke((Gc.Goldencity.Cs.ErrorRsp)msg); break;
                default:
                    GD.Print($"[NetworkEventHub] 未处理的 MsgType={msgType}");
                    break;
            }
        }
        catch (Exception e)
        {
            GD.PrintErr($"[NetworkEventHub] 事件派发异常 MsgType={msgType}: {e}");
        }
    }
}
```

### 2.5 心跳管理器

**新建文件**: `scripts/Protocol/HeartbeatManager.cs`

```csharp
using Godot;
using System;

/// <summary>
/// 保活模式心跳管理器：UE退出后由Godot接管心跳，维持与服务器连接。
/// 5秒间隔，构造 HeartbeatReq{ClientTime, ServerTime}，序列化后加3字节包头发送。
/// 收到 HeartbeatRsp 时记录 ServerTime 供下次请求使用。
/// </summary>
public class HeartbeatManager
{
    private const int HeartbeatIntervalSec = 5;
    private const byte MsgTypeHeartbeat = 4;

    private readonly NetworkGateway _gateway;
    private readonly NetworkEventHub _eventHub;

    private Godot.Timer _timer;
    private int _lastServerTime;

    public HeartbeatManager(NetworkGateway gateway, NetworkEventHub eventHub)
    {
        _gateway = gateway;
        _eventHub = eventHub;
        _eventHub.OnHeartbeatRsp += OnHeartbeatRsp;
    }

    /// <summary>启动心跳（进入保活模式时调用）。</summary>
    public void Start()
    {
        if (_timer != null) return;

        _timer = new Godot.Timer
        {
            WaitTime = HeartbeatIntervalSec,
            Autostart = false,
            OneShot = false,
        };
        _timer.Timeout += SendHeartbeat;
        // 需要挂到场景树才能生效（由调用方 AddChild）
        // 立即发一次心跳，不用等5秒
        SendHeartbeat();
        GD.Print("[Heartbeat] 心跳已启动，间隔", HeartbeatIntervalSec, "秒");
    }

    /// <summary>停止心跳（切回代理模式时调用）。</summary>
    public void Stop()
    {
        if (_timer != null)
        {
            _timer.Timeout -= SendHeartbeat;
            if (_timer.GetParent() != null)
                _timer.GetParent().RemoveChild(_timer);
            _timer.QueueFree();
            _timer = null;
            GD.Print("[Heartbeat] 心跳已停止");
        }
    }

    private void SendHeartbeat()
    {
        if (!_gateway.IsRemoteConnected)
        {
            GD.PrintErr("[Heartbeat] 远程连接未建立，跳过心跳");
            return;
        }

        var req = new Gc.Goldencity.Cs.HeartbeatReq
        {
            ClientTime = (int)Time.GetUnixTimeFromSystem(),
            ServerTime = _lastServerTime,
        };

        byte[] payload = req.ToByteArray();
        byte[] packet = PacketHeader.Build(MsgTypeHeartbeat, 0, payload);

        _ = _gateway.SendToRemoteAsync(packet);
        GD.Print($"[Heartbeat] 发送心跳 ClientTime={req.ClientTime} ServerTime={req.ServerTime}");
    }

    private void OnHeartbeatRsp(Gc.Goldencity.Cs.HeartbeatRsp rsp)
    {
        _lastServerTime = rsp.ServerTime;
        GD.Print($"[Heartbeat] 收到心跳回复 ServerTime={rsp.ServerTime}");
    }
}
```

### 2.6 接线整合（修改现有文件）

**修改 `GameRoot.cs`**（新增 `InitializeProtocol` 方法）：

```csharp
// 新增字段
private NetworkEventHub _eventHub;
private ProtocolDispatcher _protocolDispatcher;
private HeartbeatManager _heartbeatManager;

// 在 InitializeCompanion() 末尾追加：
private void InitializeProtocol()
{
    // 1. 创建事件总线
    _eventHub = new NetworkEventHub();

    // 2. 创建协议分发器，订阅网关的保活模式下行帧
    _protocolDispatcher = new ProtocolDispatcher(_eventHub);
    _gateway.OnRemoteBinaryStandalone += _protocolDispatcher.HandleBinaryFrame;

    // 3. 创建心跳管理器
    _heartbeatManager = new HeartbeatManager(_gateway, _eventHub);

    // 4. 状态切换时启停心跳
    _lifecycle.OnStateChanged += (state) =>
    {
        if (state == AppState.StandaloneMode)
        {
            _heartbeatManager.Start();
            AddChild(_heartbeatManager.GetTimer()); // 挂到场景树
        }
        else if (state == AppState.ProxyMode)
        {
            _heartbeatManager.Stop();
        }
    };

    // 5. 【可选】注册测试事件监听，验证 Protobuf 解析是否正确
    _eventHub.OnScoreRsp += (rsp) =>
    {
        if (rsp.SubMsg == Gc.Goldencity.Cs.ScoreSubMsg.Update)
        {
            foreach (var u in rsp.Update.Update)
            {
                GD.Print($"[Test] 积分变更: Type={u.Type} Delta={u.Delta} Value={u.Value}");
            }
        }
    };

    GD.Print("✅ 协议层已启动（Protobuf解析 + 事件分发 + 心跳管理）");
}
```

**修改 `HeartbeatManager.cs`**（补充 GetTimer 方法）：

```csharp
/// <summary>暴露 Timer 供外部挂到场景树（Godot Timer 必须 in-tree 才能运行）。</summary>
public Godot.Timer GetTimer() => _timer;
```

### 新增文件清单

| 文件 | 位置 | 说明 |
|------|------|------|
| `gen_csharp.bat` | `DesignConfig/protocol/` | protoc C# 代码生成脚本 |
| `Generated/*.cs` (24个) | `scripts/Protocol/Generated/` | protoc 生成的 C# Protobuf 类 |
| `PacketHeader.cs` | `scripts/Protocol/` | 3字节包头解析/构建 |
| `ProtocolDispatcher.cs` | `scripts/Protocol/` | 二进制帧→强类型对象分发 |
| `NetworkEventHub.cs` | `scripts/Protocol/` | 强类型网络事件总线 |
| `HeartbeatManager.cs` | `scripts/Protocol/` | 保活模式心跳管理 |

### 修改文件清单

| 文件 | 改动 |
|------|------|
| `GameRoot.cs` | 新增 `InitializeProtocol()`，创建并连接协议层组件 |
| `AppLifecycleManager.cs` | `OnStateChanged` 事件已存在，无需改动（心跳启停在 GameRoot 订阅） |

### 业务层使用示例

业务层只需订阅 `NetworkEventHub` 的事件，完全不用关心 Protobuf 解包：

```csharp
// 订阅邮件通知
_eventHub.OnMailRsp += (rsp) =>
{
    if (rsp.SubMsg == Gc.Goldencity.Cs.MailSubMsg.UpdateNty)
    {
        foreach (var mail in rsp.Update.Updated)
        {
            GD.Print($"新邮件: {mail.Title} 来自 {mail.SenderName}");
            // → 触发桌宠气泡通知
        }
    }
};

// 订阅资源变化
_eventHub.OnScoreRsp += (rsp) =>
{
    if (rsp.SubMsg == Gc.Goldencity.Cs.ScoreSubMsg.Update)
    {
        foreach (var u in rsp.Update.Update)
        {
            if (u.Type == Common.ScoreType.ScoreTypeGold)
                GD.Print($"金币: {u.Value} (变化 {u.Delta})");
        }
    }
};

// 订阅金币产出通知
_eventHub.OnWorldGoldRsp += (rsp) =>
{
    if (rsp.SubMsg == Gc.Goldencity.Cs.WorldGoldSubMsg.GoldOutputNty)
    {
        var nty = rsp.GoldOutput;
        GD.Print($"金币产出: +{nty.WholeGoldDelta} 总量={nty.TotalGold}");
    }
};
```

---

### 实施顺序

1. **生成 Protobuf C# 代码** — 运行 `gen_csharp.bat`，确认 24 个 `.cs` 文件生成无错
2. **编译验证** — 在 Godot 中构建项目，确认 Generated 代码与 `Google.Protobuf 3.25.3` 兼容
3. **实现 `PacketHeader.cs` + `ProtocolDispatcher.cs` + `NetworkEventHub.cs`**
4. **实现 `HeartbeatManager.cs`**
5. **修改 `GameRoot.cs` 接线**
6. **联调验证** — Debug 模式下 UE 连入→正常游玩→关闭 UE→Godot 接管心跳→收到服务器推送并解析

---

方案是否 OK？如果确认，请切换到 **Craft 模式**，我按上述顺序开始实现。有以下几个问题想先确认：

1. **保活期需要关注哪些协议**？目前方案已支持解析全部 27 种协议，但心跳保活时最可能收到的是 `Score(6)`、`Mail(29)`、`WorldGold(14)`、`FuncUnlock(17)` 这几种推送，其余大多数协议只在 UE 在线时才有数据。白名单过滤是否需要现在做，还是先全部解析、由业务层自行决定关注哪些？

2. **`HeartbeatManager` 的 Timer 挂载方式**：当前方案需要将 `Godot.Timer` 通过 `AddChild` 挂到场景树。也可以改用 `_Process` 里的时间累计来替代 Timer，你觉得哪种更好？
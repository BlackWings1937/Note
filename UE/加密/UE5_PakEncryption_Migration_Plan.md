# GoldenCity（UE 5.7）Pak 加密迁移与服务端动态密钥实施方案

> 本文档面向刚接触 UE 客户端加密的同学：**先讲清底层原理，再对比元梦（UE4）实现与当前 GoldenCity（UE 5.7.4）工程差异，最后给出“核心业务 Lua 独立分包 + 服务端下发 Key + Pak 结构混淆”的完整迁移方案与示例代码。**

---

## 第一部分：背景知识扫盲（零基础入门）

### 1. UE 打包后本地文件到底长什么样？

开发期你在编辑器里看到的是一个个 `.uasset`、`.umap`、`.lua` 散文件；打包（Shipping/Development）后，引擎会把它们归档塞进容器文件里，主要有两套容器：

1. **`.pak` 容器（PakFile）**：
   - UE4 时代所有资源和脚本都在 `.pak` 里；
   - 在 UE5 中，当开启 `bUseIoStore=True`（GoldenCity 当前在 [DefaultGame.ini](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Config/DefaultGame.ini#L31) 已开启）时：
     - **Cooked UE 资产**（`.uasset`、`.umap`、`.ubulk`）会进入 **IoStore 容器（`.utoc` + `.ucas`）**；
     - **非 UE 资产**（`Content/Script/*.lua`、`.ini`、部分杂项）仍打包在 **`.pak`** 中。
2. **Chunk 分包（`pakchunk0`、`pakchunk1`、`pakchunk2`...）**：
   - 通过 `bGenerateChunks=True` 和 [DefaultPakFileRules.ini](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Config/DefaultPakFileRules.ini)，可以把不同内容分到不同编号的 pak/utoc 中，比如：
     - `pakchunk0`：默认基础包（引擎内容、启动关卡等）；
     - `pakchunk2`：脚本包（当前规则把 `Content/Script/...` 打入此包）。

### 2. 标准 `.pak` 文件内部长什么样？

理解 `.pak` 结构，才能明白“加密索引”、“改魔数”、“换字段顺序”都在改哪里：

```
+-------------------------------------------------------------------+
|  [文件数据区 Payload]                                               |
|   ├── File 1 Header (FPakEntry) + File 1 Data (可压缩 / 可加密)     |
|   ├── File 2 Header (FPakEntry) + File 2 Data (可压缩 / 可加密)     |
|   └── ...                                                         |
+-------------------------------------------------------------------+
|  [目录索引区 Index]  <-- 受 bEncryptPakIndex 控制（AES 加密）        |
|   ├── PrimaryIndex (MountPoint, NumEntries, PathHashSeed, Entries) |
|   ├── PathHashIndex (运行时快速按路径哈希查找)                       |
|   └── FullDirectoryIndex (完整文件路径目录，供工具遍历)              |
+-------------------------------------------------------------------+
|  [文件尾 Info Footer] (FPakInfo，固定在文件末尾，不加密)             |
|   ├── EncryptionKeyGuid (16B，全0表示用内置主密钥，非0表示查指定密钥) |
|   ├── bEncryptedIndex (1B，索引是否加密)                             |
|   ├── Magic (4B，标准UE固定为 0x5A6F12E1)                           |
|   ├── Version / IndexOffset / IndexSize / IndexHash (SHA1)        |
|   └── CompressionMethods                                          |
+-------------------------------------------------------------------+
```

> [!NOTE]
> 为什么要加密 `Index`？如果不加密 `Index`，就算文件内容加密了，别人不用 Key 也能直接列出包里所有文件名和目录结构。开启 `bEncryptPakIndex=True` 后，整个目录区必须先解密且 SHA1 校验通过才能挂载。

### 3. 为什么 UE 原生加密防不住逆向破解（RE / AES 破解）？

UE 官方提供了 `DefaultCrypto.ini` 中的主密钥 `EncryptionKey`，但有**两个致命弱点**：

1. **主密钥被编译进客户端二进制（`.exe` / `.so`）**：
   - 在 UE 的构建工具 UBT（[TargetRules.cs](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/UnrealBuildTool/Configuration/TargetRules.cs#L3262)）中，只要你在 `DefaultCrypto.ini` 配了主 `EncryptionKey`，UBT 就会自动生成一个宏 `IMPLEMENT_ENCRYPTION_KEY_REGISTRATION()=UE_REGISTER_ENCRYPTION_KEY(...)`，把这 32 字节密钥**硬编码到游戏可执行程序里**。
   - 破解者用开源工具（如 `UE4AESKeyFinder` / IDA / x64dbg）直接扫描内存或二进制就能提取出 AES Key，再用 `UnrealPak` / `FModel` 一键解包。
2. **标准文件格式完全公开**：
   - 魔数 `0x5A6F12E1`、`FPakInfo` / `FPakEntry` 布局都是公开源码，通用解包器开箱即用。

### 4. 我们的防御组合拳

结合元梦经验与 GoldenCity 需求，采用 **三层纵深防御**：

| 防御层级 | 手段 | 防什么攻击 |
| :--- | :--- | :--- |
| **第一层：格式与算法混淆（抄元梦）** | 修改 `PakFile_Magic`、打乱 `FPakInfo` / `FPakEntry` / `PrimaryIndex` 字段顺序、AES 前后叠加字节移位异或 | 直接废掉 `FModel`、原版 `UnrealPak`、`QuickBMS` 等一切通用解包工具 |
| **第二层：服务端下发动态 Key（超越元梦）** | 客户端二进制**不编译任何主密钥**；加密 Chunk 绑定非零 `FGuid`（`SecondaryEncryptionKeys`），真密钥登录鉴权后由服务器通过 `wss://` + Godot ECDH 下发 | 彻底杜绝逆向 `.exe` 静态提取 AES Key，未登录/离线玩家无法解密 |
| **第三层：分层聚焦核心机密** | 核心业务 Lua（`pakchunk2`）+ 配置表（`ConfigCrypto`）走服务端动态 Key；启动必需资源（`pakchunk0`）维持最小闭环不依赖登录 Key | 避开 UE5 IoStore / Shader / 预加载导致的启动死锁，最小代价保护核心玩法逻辑 |

---

## 二、整体架构与运行流程图

### 1. 打包与密钥流转总览

```mermaid
flowchart LR
    subgraph Build["打包流水线 (CI / 本地构建机)"]
        INI["DefaultCrypto.ini<br/>(主密钥留空, 只配 SecondaryEncryptionKeys GUID)"]
        CJ["Crypto.json<br/>(临时注入真实 32B Key, 打包后清理, 不进包体)"]
        RULES["DefaultPakFileRules.ini<br/>(业务 Lua -> pakchunk2 + EncryptionKeyGuid)"]
        UPAK["自定义 UnrealPak.exe<br/>(字节混淆 + AES + 乱序写入)"]
        INI --> CJ
        RULES --> UPAK
        CJ --> UPAK
        UPAK --> P0["pakchunk0 (引导壳, 未锁)"]
        UPAK --> P2["pakchunk2 (业务 Lua, 服务端 Key 加密)"]
    end

    subgraph Runtime["客户端运行期 (不落盘)"]
        EXE["GoldenCityClient.exe<br/>(二进制内 0 业务密钥)"]
        GODOT["GoddotApp (伴生网关)"]
        SVR["游戏服务器 (wss://)"]
        SVR -- "1. LoginRsp 下发 PakKey" --> GODOT
        GODOT -- "2. 本地 WS + X25519 ECDH 握手" --> EXE
        EXE -- "3. 内存中 Broadcast RegisterEncryptionKey" --> P2
    end
```

### 2. 客户端启动与延迟挂载时序图

```mermaid
sequenceDiagram
    autonumber
    participant Boot as "UE 启动阶段 (FPakPlatformFile)"
    participant LuaBoot as "引导壳 Lua (pakchunk0)"
    participant Net as "Godot / 服务器 (wss://)"
    participant Cpp as "UGDCPakCrypto (C++)"
    participant Biz as "业务 Lua (pakchunk2)"

    Boot->>Boot: "挂载 pakchunk0 + global.utoc (立即可读)"
    Boot->>Boot: "尝试挂载 pakchunk2, 发现需要未注册的 GUID"
    Note over Boot: "UE5 自动将其挂入 PendingEncryptedPakFiles 队列, 不阻塞启动!"
    Boot->>LuaBoot: "加载 GameEntry / LuaBoot / ConnectionService / KeyHandshakeClient"
    LuaBoot->>Net: "进入 Login_Level, 自动/手动发起连接与登录"
    Net-->>LuaBoot: "返回 LoginRsp / 完成本地 ECDH 握手, 拿到 32B PakKey"
    LuaBoot->>Cpp: "调用 RegisterPakEncryptionKey(Guid, KeyBytes)"
    Cpp->>Boot: "Broadcast(RegisterEncryptionKeyMulticastDelegate)"
    Note over Boot: "FPakPlatformFile::RegisterEncryptionKey 自动唤醒队列, 挂载 pakchunk2!"
    Cpp->>Cpp: "Memzero 清理临时密钥缓冲区"
    LuaBoot->>Biz: "触发 PostKeyReady 初始化业务 Manager/Model"
    LuaBoot->>Biz: "门控校验通过, OpenLevel 进入 Arctic-Golden-city"
```

---

## 三、元梦（UE4）与当前项目（UE 5.7.4）改动点对照

在元梦（`D:\SPProj\LetsGoDevelop\ue4_tracking_rdcsp`）中，`story=887540067` 的改造都在 UE4 的 Pak 模块中；迁移到 GoldenCity 的 UE 5.7.4 时，因引擎重构（`FPakFile` 从 `IPlatformFilePak.cpp` 拆出、`WritePakFooter` 重构、`FEncryptionKeyManager` 引入），对应文件路径如下：

| 职责 | 元梦 UE4 文件路径 | GoldenCity UE 5.7.4 对应文件路径 |
| :--- | :--- | :--- |
| Pak 魔数 / Info / Entry 结构 | [IPlatformFilePak.h](file:///D:/SPProj/LetsGoDevelop/ue4_tracking_rdcsp/Engine/Source/Runtime/PakFile/Public/IPlatformFilePak.h) | [IPlatformFilePak.h](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Public/IPlatformFilePak.h) |
| 运行时自定义解密委托 | [IPlatformFilePak.cpp](file:///D:/SPProj/LetsGoDevelop/ue4_tracking_rdcsp/Engine/Source/Runtime/PakFile/Private/IPlatformFilePak.cpp) | [IPlatformFilePak.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/IPlatformFilePak.cpp) |
| 运行时 PrimaryIndex 读取 | `IPlatformFilePak.cpp` (`LoadIndexInternal`) | [PakFile.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/PakFile.cpp#L404) (`LoadIndexInternal`) |
| 打包工具加密与写 Index | [PakFileUtilities.cpp](file:///D:/SPProj/LetsGoDevelop/ue4_tracking_rdcsp/Engine/Source/Developer/PakFileUtilities/Private/PakFileUtilities.cpp) | [PakFileUtilities.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/PakFileUtilities/Private/PakFileUtilities.cpp) (`WritePakFooter` 等) |
| 可视化看包工具解密 | [ExtractThreadWorker.cpp](file:///D:/SPProj/LetsGoDevelop/ue4_tracking_rdcsp/Engine/Source/Programs/UnrealPakViewer/PakAnalyzer/Private/ExtractThreadWorker.cpp) & [PakAnalyzer.cpp](file:///D:/SPProj/LetsGoDevelop/ue4_tracking_rdcsp/Engine/Source/Programs/UnrealPakViewer/PakAnalyzer/Private/PakAnalyzer.cpp) | [ExtractThreadWorker.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/UnrealPakViewer/PakAnalyzer/Private/ExtractThreadWorker.cpp) & [PakAnalyzer.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/UnrealPakViewer/PakAnalyzer/Private/PakAnalyzer.cpp) |
| UAT 分包规则加密透传 | 无需（元梦用全包主密钥） | [CopyBuildToStagingDirectory.Automation.cs](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/AutomationTool/Scripts/CopyBuildToStagingDirectory.Automation.cs#L5293) |
| （可选）IoStore 魔数防解包 | 无（元梦 `bUseIoStore=False`） | [IoStore.h](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Internal/IO/IoStore.h#L45) (`TocMagicImg`) |

---

## 四、逐模块实施方案与示例代码

### 模块 1：迁移元梦 Pak 格式混淆与字节加解密（引擎层）

> **核心原则**：**加密顺序与解密顺序严格相反**。
> - 打包写盘：`明文/压缩块` → **字节正向混淆** → `FAES::EncryptData` → 写磁盘
> - 运行读盘：读磁盘 → `FAES::DecryptData` → **字节逆向混淆** → `明文/压缩块`

#### 1.1 修改 `IPlatformFilePak.h`（魔数与序列化字段乱序）

在 [IPlatformFilePak.h](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Public/IPlatformFilePak.h#L137-L260) 中：

```cpp
// 1. 修改 FPakInfo::PakFile_Magic（替换标准 0x5A6F12E1，可用 GoldenCity 自定义魔数）
enum
{
    PakFile_Magic = 0x1B6A32F1, // 示例：可替换为 GoldenCity 专属 32 位魔数
    ...
};

// 2. FPakInfo::Serialize 中交换 IndexOffset 与 IndexSize 顺序
Ar << Version;
Ar << IndexSize;    // 原为先 Offset 后 Size，改为先 Size 后 Offset
Ar << IndexOffset;
Ar << IndexHash;

// 3. FPakEntry::Serialize 中交换 Offset 与 Size 顺序
Ar << Size;         // 原为先 Offset 后 Size，改为先 Size 后 Offset
Ar << Offset;
Ar << UncompressedSize;
```

#### 1.2 修改 `PakFile.cpp` 与 `PakFileUtilities.cpp`（PrimaryIndex 顺序）

在 [PakFile.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/PakFile.cpp#L453-L472) 的 `FPakFile::LoadIndexInternal` 与 [PakFileUtilities.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/PakFileUtilities/Private/PakFileUtilities.cpp#L3182-L3189) 的 `WritePakFooter` 中同步调整写入/读取顺序：

```cpp
// WritePakFooter (PakFileUtilities.cpp)
int32 NumEntries = Footer.Index.Num();
PrimaryIndexWriter << PathHashSeed;
PrimaryIndexWriter << NumEntries;
PrimaryIndexWriter << const_cast<FString&>(Footer.MountPoint);

// LoadIndexInternal (PakFile.cpp) — 同步调整读取顺序并保留安全校验
NumEntries = 0;
PrimaryIndexReader << PathHashSeed;
PrimaryIndexReader << NumEntries;
if (NumEntries < 0)
{
    UE_LOG(LogPakFile, Error, TEXT("Corrupt pak index data: Negative entries count in pak file."));
    return false;
}
PrimaryIndexReader << MountPoint;
if (MountPoint.Len() > 65535)
{
    UE_LOG(LogPakFile, Error, TEXT("Corrupt pak index data: MountPoint path is longer than 65k"));
    return false;
}
MakeDirectoryFromPath(MountPoint);
```

#### 1.3 字节混淆逻辑（建议抽取公共内联函数）

建议在 `IPlatformFilePak.h` 或公共头中定义一对内联函数，避免在多处复制粘贴位运算代码（元梦算法示例）：

```cpp
// 正向混淆：循环左移 3 位再异或 0x5f（加密前调用）
static FORCEINLINE void ObfuscatePakBuffer(uint8* Data, uint64 Size)
{
    for (uint64 i = 0; i < Size; ++i)
    {
        const uint8 V = Data[i];
        Data[i] = static_cast<uint8>(((V << 3) | (V >> 5)) ^ 0x5f);
    }
}

// 逆向还原：先异或 0x5f 再循环右移 3 位（解密后调用）
static FORCEINLINE void DeobfuscatePakBuffer(uint8* Data, uint64 Size)
{
    for (uint64 i = 0; i < Size; ++i)
    {
        const uint8 V = Data[i] ^ 0x5f;
        Data[i] = static_cast<uint8>((V >> 3) | (V << 5));
    }
}
```

> [!TIP]
> **进阶防 RE 建议**：如果担心攻击者逆向看到固定常数 `0x5f`，可以让 XOR 掩码不写死为 `0x5f`，而是取 `InEncryptionKeyGuid.A & 0xFF` 或服务端密钥派生的字节（例如 `Key.Key[i & 31] ^ 0x5f`），这样即使逆向了代码逻辑，没有服务端下发的 Key 依然连字节混淆都无法还原。

#### 1.4 接入加密侧（`PakFileUtilities.cpp`）

在 UE 5.7 的 [PakFileUtilities.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/PakFileUtilities/Private/PakFileUtilities.cpp) 中，所有 `FAES::EncryptData` 前加 `ObfuscatePakBuffer`，所有 `FAES::DecryptData` 后加 `DeobfuscatePakBuffer`：
- 加密点（3 处）：
  1. `PrepareCopyFileToPak`（行 `1071`：`FAES::EncryptData` 前）
  2. `PrepareCopyCompressedFileToPak`（行 `1123`：`FAES::EncryptData` 前）
  3. `WritePakFooter` 内 `FinalizeIndexBlock`（行 `3129`：`FAES::EncryptData` 前）
- 解密点（3 处，用于 `UnrealPak -Extract` / `-Test` / `-List`）：
  1. `BufferedCopyFile`（行 `1698`：`FAES::DecryptData` 后）
  2. `UncompressCopyFile`（行 `1748`：`FAES::DecryptData` 后）
  3. `ShowCompressionBlockCRCs`（行 `3947`：`FAES::DecryptData` 后）

#### 1.5 接入运行时解密侧（`IPlatformFilePak.cpp`）

在 [IPlatformFilePak.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/IPlatformFilePak.cpp) 中 `FPakPlatformFile::GetPakCustomEncryptionDelegate()`（与 `DecryptData` 配合）：

```cpp
FPakCustomEncryptionDelegate& FPakPlatformFile::GetPakCustomEncryptionDelegate()
{
    static FPakCustomEncryptionDelegate Delegate;
    static bool bInited = false;
    if (!bInited)
    {
        Delegate.BindLambda([](uint8* InData, uint32 InDataSize, FGuid InEncryptionKeyGuid)
        {
            SCOPE_SECONDS_ACCUMULATOR(STAT_PakCache_DecryptTime);
            FAES::FAESKey Key;
            FPakPlatformFile::GetPakEncryptionKey(Key, InEncryptionKeyGuid);
            check(Key.IsValid());
            FAES::DecryptData(InData, InDataSize, Key);
            DeobfuscatePakBuffer(InData, InDataSize);
        });
        bInited = true;
    }
    return Delegate;
}
```

#### 1.6 （可选极简增强）防 `FModel` 直接读取资产包 `.utoc`

虽然本次策略不对 UE 资产 `.utoc/.ucas` 走服务端 Key，但如果你顺手想挡住市面上的 `FModel` / `UnrealPakViewer` 直接预览未加密资产包，只需修改 [IoStore.h](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Internal/IO/IoStore.h#L45)：

```cpp
// 原为 "-==--==--==--==-" (必须严格保持 16 字节)
static constexpr inline char TocMagicImg[] = "GDC=--==--==--==";
```

这一行改动**不影响启动时序和分包**，只需要重编引擎与打包工具，即可挡住通用 UE5 解包器。

---

### 模块 2：零硬编码密钥（`SecondaryEncryptionKeys` 与 UAT 透传）

#### 2.1 `DefaultCrypto.ini` 配置原则

在 `GoldenCity/Config/DefaultCrypto.ini` 中（注意：**此文件仅放非正式测试占位或在 CI 构建前临时注入，且配置进排除清单防止进包**）：

```ini
[/Script/CryptoKeys.CryptoKeysSettings]
; 主密钥必须留空！否则 UBT 会将其编译进客户端 .exe 二进制
EncryptionKey=
bEncryptPakIniFiles=False
bEncryptPakIndex=True
bEncryptUAssetFiles=False
bEncryptAllAssetFiles=False
bEnablePakSigning=False

; 使用 SecondaryEncryptionKeys（非零 GUID），UBT 不会把它们编进 .exe
+SecondaryEncryptionKeys=(Guid=A1B2C3D4E5F647899876543210ABCDEF,Name="GDCLuaServerKey",Key="")
```

> [!IMPORTANT]
> 打包机器上由构建脚本把真实的 32 字节 Base64 `Key` 写入构建期生成的 `Crypto.json`（或临时注入 `DefaultCrypto.ini` 后在打包完成立刻还原），**客户端 `.exe` 编译期绝不接触真实 Key**。同时确认 [DefaultGame.ini](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Config/DefaultGame.ini#L123) 的 `IniKeyDenylist` 已包含 `EncryptionKey`、`SecondaryEncryptionKeys`。

#### 2.2 UAT 规则透传改造（[CopyBuildToStagingDirectory.Automation.cs](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/AutomationTool/Scripts/CopyBuildToStagingDirectory.Automation.cs#L5293-L5328)）

UE 5.7 原生 `CopyBuildToStagingDirectory.Automation.cs` 默认只在 `Rule.bOnDemand == true` 时读取 `PakFileRules` 里的 `EncryptionKeyGuid`。为了让我们本地随底包发布的 `pakchunk2`（非 OnDemand）也能使用 `SecondaryEncryptionKeys` 的 GUID，需放开该限制：

```csharp
// 原逻辑: if (Rule.bOnDemand) { ... 校验 Rule.EncryptionKeyGuid ... }
// 改为: 只要 Rule.EncryptionKeyGuid 非空，就校验并赋值给 Chunk.EncryptionKeyGuid
bool bIsEncryptionKeyValid = false;
if (!string.IsNullOrEmpty(Rule.EncryptionKeyGuid))
{
    if (Guid.TryParse(Rule.EncryptionKeyGuid, out Guid KeyGuid) &&
        PakCryptoSettings.ContainsEncryptionKey(Rule.EncryptionKeyGuid))
    {
        bIsEncryptionKeyValid = true;
    }
    else
    {
        Logger.LogWarning("Invalid or missing encryption key GUID '{Arg0}' for PAK rule '{Arg1}'", Rule.EncryptionKeyGuid, Rule.Name);
    }
}
```

---

### 模块 3：Lua 脚本分层与两阶段加载（引导壳 vs 业务脚本）

这是本方案最关键的业务侧设计：**启动连接与握手代码必须在 `pakchunk0` 中无密钥可读，业务代码在 `pakchunk2` 中用服务器 Key 锁住。**

#### 3.1 目录划分建议

| 分层 | 归属 Chunk | 包含内容 | 是否需服务端 Key |
| :--- | :--- | :--- | :--- |
| **引导壳 Lua** | `pakchunk0` | `Boot/`、`StartUp/`、`Core/`、`Managers/NetworkManager/`、`pb/`、`Managers/StaticConfigManager/ConfigCrypto.lua`、`KeyHandshakeClient.lua`、`AesGcm.lua`、`KeyExchange.lua`、`BP_LoginGM.lua`、`System/UI/Common/UI_Login*.lua` | **否**（登录前加载） |
| **核心业务 Lua** | `pakchunk2` | `Battle/`、`Buildings/`、`Heros/`、`Model/`、`Service/`、`Task/`、`Bio/`、`Config/`（除启动必需最小配置）、`Managers/`（业务 Manager）、`System/`（主城与玩法 UI）、`GM/` | **是**（绑定 GUID `A1B2C3D4-...`） |

#### 3.2 修改 [DefaultPakFileRules.ini](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Config/DefaultPakFileRules.ini)

```ini
; 1. 先命中规则先生效：引导壳 Lua 显式归入 pakchunk0（不传 EncryptionKeyGuid）
[GDCBootScripts]
bOnlyChunkedBuilds=true
bOverrideChunkManifest=true
OverridePaks="pakchunk0"
+Files=".../Content/Script/Boot/..."
+Files=".../Content/Script/StartUp/..."
+Files=".../Content/Script/Core/..."
+Files=".../Content/Script/Managers/NetworkManager/..."
+Files=".../Content/Script/Managers/StaticConfigManager/ConfigCrypto.lua"
+Files=".../Content/Script/Managers/StaticConfigManager/KeyHandshakeClient.lua"
+Files=".../Content/Script/Managers/StaticConfigManager/KeyExchange.lua"
+Files=".../Content/Script/Managers/StaticConfigManager/AesGcm.lua"
+Files=".../Content/Script/pb/..."
+Files=".../Content/Script/BP_LoginGM.lua"
+Files=".../Content/Script/System/UI/Common/UI_Login*"

; 2. 其余全部业务 Lua 归入 pakchunk2，并绑定服务端动态密钥 GUID
[GDCScripts]
bOnlyChunkedBuilds=true
bOverrideChunkManifest=true
OverridePaks="pakchunk2"
EncryptionKeyGuid="A1B2C3D4E5F647899876543210ABCDEF"
+Files=".../Content/Script/..."
```

> [!WARNING]
> **必须检查**：目前 [GameInstance.lua](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Content/Script/StartUp/GameInstance.lua#L164) 和 [BaseManagerConfig.lua](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Content/Script/Core/ModuleConfig/BaseManagerConfig.lua#L42-L100) 会在启动时就 `require` 大量业务模块（例如 `BuildingManager`、`PersistentAssetPreloader` -> `BattleGlobalAssetUtil`）。
> 必须把 `BaseAppV2` 的模块加载拆成两步：
> - **Boot 阶段**：只加载 `EventManager`、`TimerManager`、`NetworkManager`、`ConnectionService`、`ProtoPacket`、`UIManager` 等引导模块；
> - **PakKeyReady 阶段**（收到密钥并挂载 `pakchunk2` 后）：再执行业务 `LoadManager` / `LoadModel`、`Init()`、`PostInitialize()` 与 `PersistentAssetPreloader.Start()`。

---

### 模块 4：服务器协议下发 Key & Godot ECDH 安全流转

GoldenCity 已经有现成的表密钥下发通道（`LoginRsp.ConfigKey` + Godot `NetworkGateway.HandleKeyHandshake` + UE `KeyHandshakeClient.lua`），Pak 密钥完全复用同一套模型：

1. **Protobuf 协议扩展**：
   - 在 `LoginRsp` 中增加：
     - `bytes PakKey = ...;`（32 字节 AES-256 密钥）
     - `string PakKeyGuid = ...;`（或固定约定的 16 字节/字符串 GUID，方便服务端以后按版本轮换）
2. **Shipping 模式（Godot 中继）**：
   - Godot 收到 `LoginRsp` 后将 `PakKey` 缓存在内存（类似 [ConfigCrypto.cs](file:///F:/UEProj/GDC/GoldenCityDevelop/GoddotApp/scripts/Config/ConfigCrypto.cs#L42) 的 `UseServerKey`）；
   - 在 [ProtoPacket.lua](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Content/Script/Managers/NetworkManager/ProtoPacket.lua#L1941) 与 Godot `NetworkGateway.cs` 新增本地控制子帧（或把 `ConfigKey` 与 `PakKey` 合并在同一条 X25519 ECDH 握手回帧里一并包裹下发，这样连握手次数都不用增加！）。
3. **直连模式（Test/无 Godot 代理）**：
   - UE 侧 `ConnectionService` 在收到 `NET_ON_LOGIN_RSP` 时直接从 `rsp.PakKey` 取出，传入 C++ 注册函数。

---

### 模块 5：C++ 动态注册 Pak 密钥与内存安全（`UGDCPakCrypto`）

参照你们现有的 [GDCConfigCrypto.h](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Source/GoldenCity/Lua/GDCConfigCrypto.h) / [GDCConfigCrypto.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Source/GoldenCity/Lua/GDCConfigCrypto.cpp)，在 `GoldenCity/Source/GoldenCity/Lua/` 下新增 `UGDCPakCrypto`：

```cpp
// GDCPakCrypto.h
#pragma once
#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "GDCPakCrypto.generated.h"

UCLASS()
class GOLDENCITY_API UGDCPakCrypto : public UBlueprintFunctionLibrary
{
    GENERATED_BODY()
public:
    // 注册全局 Lua 原生函数 PakCrypto_RegisterKey(guidStr, keyBytes32) -> bool
    UFUNCTION(BlueprintCallable, Category = "GDC|Crypto")
    static void RegisterLuaNativeFunctions();

    // 查询指定 GUID 的密钥是否已注册
    UFUNCTION(BlueprintCallable, Category = "GDC|Crypto")
    static bool IsEncryptionKeyRegistered(const FString& GuidStr);
};
```

```cpp
// GDCPakCrypto.cpp
#include "Lua/GDCPakCrypto.h"
#include "UnLua.h"
#include "lua.hpp"
#include "Misc/AES.h"
#include "Misc/CoreDelegates.h"
#include "Misc/EncryptionKeyManager.h"

static int lua_PakCrypto_RegisterKey(lua_State* L)
{
    const char* GuidCStr = luaL_checkstring(L, 1);
    size_t KeyLen = 0;
    const char* KeyPtr = lua_isstring(L, 2) ? lua_tolstring(L, 2, &KeyLen) : nullptr;

    FGuid KeyGuid;
    if (!FGuid::Parse(UTF8_TO_TCHAR(GuidCStr), KeyGuid) || !KeyGuid.IsValid())
    {
        lua_pushboolean(L, 0);
        return 1;
    }
    if (!KeyPtr || KeyLen != static_cast<size_t>(FAES::FAESKey::KeySize))
    {
        lua_pushboolean(L, 0);
        return 1;
    }

    // 判重：断线重连或热驻留恢复时若已注册则直接返回 true
    if (UE::FEncryptionKeyManager::Get().ContainsKey(KeyGuid))
    {
        lua_pushboolean(L, 1);
        return 1;
    }

    FAES::FAESKey AesKey;
    FMemory::Memcpy(AesKey.Key, KeyPtr, FAES::FAESKey::KeySize);

    // 广播注册密钥：UE 会自动写入 FEncryptionKeyManager 并唤醒 PendingEncryptedPakFiles 完成挂载
    FCoreDelegates::GetRegisterEncryptionKeyMulticastDelegate().Broadcast(KeyGuid, AesKey);

    // 立刻擦除栈上临时密钥，降低内存 dump 风险
    FMemory::Memzero(AesKey.Key, sizeof(AesKey.Key));

    const bool bRegistered = UE::FEncryptionKeyManager::Get().ContainsKey(KeyGuid);
    lua_pushboolean(L, bRegistered ? 1 : 0);
    return 1;
}

bool UGDCPakCrypto::IsEncryptionKeyRegistered(const FString& GuidStr)
{
    FGuid KeyGuid;
    if (!FGuid::Parse(GuidStr, KeyGuid) || !KeyGuid.IsValid())
    {
        return false;
    }
    return UE::FEncryptionKeyManager::Get().ContainsKey(KeyGuid);
}

void UGDCPakCrypto::RegisterLuaNativeFunctions()
{
    if (lua_State* L = UnLua::GetState())
    {
        lua_pushcfunction(L, lua_PakCrypto_RegisterKey);
        lua_setglobal(L, "PakCrypto_RegisterKey");
    }
}
```

**Lua 侧调用与进主城门控（[BP_LoginGM.lua](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Content/Script/BP_LoginGM.lua#L101)）**：
1. 握手拿到 32 字节 `pakKey` 后，调用 `PakCrypto_RegisterKey("A1B2C3D4E5F647899876543210ABCDEF", pakKey)`。
2. 注册成功后立刻触发延迟加载业务 Lua Manager/Model，并派发 `PAK_KEY_READY` 事件。
3. 在 `BP_LoginGM:_OnLoginSuccess` 的 `beginLoad()` 前检查 `UGDCPakCrypto.IsEncryptionKeyRegistered(...)`，确认业务 Lua Chunk 已挂载就绪再执行 `OpenLevel("/Game/Levels/GoldenCity/Arctic-Golden-city")`。

---

### 模块 6：热更（HotPatcher）与开发期兼容

1. **HotPatcher 热更包加密（[publish_hotpatch.py](file:///F:/UEProj/GDC/GoldenCityDevelop/BuildTools/publish_hotpatch.py)）**：
   - 在生成的 HotPatcher JSON 配置中开启 `pakEncryptSettings`，指向包含同一个 `SecondaryEncryptionKeys` 的 `Crypto.json`，并在命令行/选项附加 `-EncryptionKeyOverrideGuid=A1B2C3D4E5F647899876543210ABCDEF -encryptindex`。
   - 检查 [FlibPakHelper.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Plugins/HotPatcher/Source/HotPatcherRuntime/Private/FlibPakHelper.cpp#L429-L437)：如果后续调用 `PreLoadPak`，需把里面直接调用 `FAES::DecryptData` 的 `ValidateEncryptionKey` 同步改为调用 `FPakPlatformFile::GetPakCustomEncryptionDelegate()`（走自定义还原）；若仅用 [HotUpdateManager.lua](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Content/Script/System/HotUpdate/HotUpdateManager.lua#L174) 的 `UFlibPakHelper.MountPak`，则引擎原生就会自动走自定义解密委托。
   - **挂载时序**：`HotUpdateManager.MountAppliedOnBoot()` / `CheckAndUpdate()` 需在 `PakKey` 注册完成后执行（或先调用 `MountPak` 进入 `PendingEncryptedPakFiles`，等 `PakKey` 注册后自动完成挂载）。
2. **编辑器与开发调试期兼容**：
   - 编辑器下不挂载 `.pak`，所有 Lua 直接从磁盘 `Content/Script/` 读取，完全零影响；
   - 若打本地测试包（无服务器下发环境），可参照 [ConfigCrypto.lua](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Content/Script/Managers/StaticConfigManager/ConfigCrypto.lua#L15) 在非 Shipping 包下支持读取外部 `DevKey/pak_dev.key` 自动注册，Shipping 包严格禁用本地兜底。

---

## 五、验证验收清单（实施后必测）

| 验证项 | 验证方法 | 预期结果 |
| :--- | :--- | :--- |
| **通用工具防破解** | 用开源 `FModel` 或原版 `UnrealPak.exe -List` 打开产出的 `pakchunk2` | 直接报错无法识别文件头或索引解密失败 |
| **二进制零密钥泄露** | 用十六进制工具或 `strings` / AES Key 扫描工具检查 `GoldenCityClient.exe` | 搜不到测试用的 `SecondaryEncryptionKey` 32 字节序列 |
| **未登录阻断验证** | 启动 Shipping 客户端并断网（不连接服务器/Godot） | 能打开登录页面，但本地 `pakchunk2` 处于 `PendingEncryptedPakFiles`，无法读出任何业务 `.lua` |
| **完整登录与切换** | 正常走 Godot / 直连登录 | 收到 Key 后自动挂载 `pakchunk2`，顺利初始化业务模块并进入主城与战斗 |
| **热更新包验证** | 用 `publish_hotpatch.py` 打一个修改了某个业务 `.lua` 的补丁包并挂载 | 补丁包同样加密且必须依赖服务端 Key 解密，热重载生效 |

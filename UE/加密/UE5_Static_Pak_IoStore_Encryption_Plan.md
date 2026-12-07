# GoldenCity（UE 5.7.4）元梦式静态全量加密实施方案

> **方案定位**：放弃服务器下发 Key，采用 **UE 静态主密钥（编译期写入客户端可执行程序）+ `bEncryptAllAssetFiles=True` 全量加密 + 元梦式 `.pak` 与 `IoStore (.utoc/.ucas)` 双管线魔数/结构/字节混淆**，同时保护 `.lua` 脚本与模型、贴图、蓝图资产，抵御 `FModel`、原版 `UnrealPak`、`QuickBMS` 等常见解包工具与常规 AES 密钥直接套用。

---

## 一、方案总览与保护范围

GoldenCity 当前在 [DefaultGame.ini](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Config/DefaultGame.ini#L30-L31) 开启了 `UsePakFile=True` 与 `bUseIoStore=True`，因此需要同时打通 **`.pak`** 与 **`.utoc/.ucas`** 两条独立管线：

| 容器管线 | 存放内容 | 保护手段 |
| :--- | :--- | :--- |
| **`.pak`** | Lua 脚本、`.ini` 配置、非 Cooked 文件 | 1. 修改 `PakFile_Magic`<br/>2. 对调 `FPakInfo` / `FPakEntry` / `PrimaryIndex` 序列化顺序<br/>3. AES-256-ECB + 字节循环移位异或（`0x5f`）<br/>4. Index 目录与全部文件正文均加密 |
| **`.utoc` / `.ucas`** (IoStore) | 所有 Cooked `.uasset` / `.umap` / `.ubulk`（模型、贴图、蓝图、关卡） | 1. 修改 16 字节 `TocMagicImg`<br/>2. `.utoc` 目录索引与 `.ucas` 数据块均启用 AES-256-ECB + 字节循环移位异或（`0x5f`） |
| **热更补丁包** (HotPatcher) | 增量 Lua 与资产 `.pak` | 复用同一套 `DefaultCrypto.ini` 与自定义 `UnrealPak` 引擎管线 |

---

## 二、整体流程图与运行时序图

### 1. 编译与打包加密流程图

```mermaid
flowchart TB
    CFG["1. 配置 GoldenCity/Config/DefaultCrypto.ini<br/>(填入 32B EncryptionKey, bEncryptPakIndex=True, bEncryptAllAssetFiles=True)"]

    subgraph Compile["2. 编译期 (UBT)"]
        UBT["UnrealBuildTool (TargetRules.cs)"]
        EXE["GoldenCityClient.exe / UnrealEditor<br/>(通过 UE_REGISTER_ENCRYPTION_KEY 嵌入 32B 密钥)"]
        TOOLS["编译自定义 UnrealPak.exe 与 UnrealPakViewer.exe"]
        CFG --> UBT
        UBT --> EXE
    end

    subgraph Package["3. 打包期 (build.py -> UAT -> UnrealPak / IoStore)"]
        UAT["CopyBuildToStagingDirectory.Automation.cs<br/>(生成 Crypto.json, 为全部文件加 -encrypt, 附加 -encryptindex)"]
        PAK_ENC["PakFileUtilities.cpp<br/>(ObfuscateBuffer -> FAES::EncryptData -> 写乱序 Index & PakInfo)"]
        IO_ENC["IoStoreWriter.cpp & IoDirectoryIndex.cpp<br/>(ObfuscateBuffer -> FAES::EncryptData -> 写自定义 TocMagic)"]
        OUT_PAK["产出加密 .pak (含 Lua / Ini)"]
        OUT_IO["产出加密 .utoc / .ucas (含模型 / 贴图 / 蓝图)"]

        CFG --> UAT
        UAT --> PAK_ENC --> OUT_PAK
        UAT --> IO_ENC --> OUT_IO
    end
```

### 2. 客户端运行期解密与挂载时序图

```mermaid
sequenceDiagram
    autonumber
    participant Boot as "客户端启动 (LaunchEngineLoop)"
    participant KeyMgr as "FEncryptionKeyManager"
    participant PakSys as "FPakPlatformFile & FPakFile"
    participant IoSys as "IoDispatcherFileBackend & IoStore"
    participant Game as "UnLua / 资产加载器"

    Boot->>KeyMgr: "执行 UE_REGISTER_ENCRYPTION_KEY 回调注册 32B 主密钥"
    Boot->>PakSys: "MountAllPakFiles() 扫描 Content/Paks/*.pak"
    PakSys->>PakSys: "读取文件尾 FPakInfo, 校验自定义 PakFile_Magic 与乱序字段"
    PakSys->>PakSys: "读取加密 Index -> CustomDelegate(FAES::Decrypt + Deobfuscate)"
    PakSys->>IoSys: "发现同名 .utoc -> 传入同一个 AES Key 调用 Mount()"
    IoSys->>IoSys: "校验自定义 TocMagicImg, 解密 DirectoryIndexBuffer"
    Note over PakSys,IoSys: "底包挂载完成, 耗时主要集中在 Index 解密 (通常毫秒级)"

    Game->>PakSys: "require Lua 脚本 (读 .pak 内文件)"
    PakSys->>PakSys: "CustomDelegate: FAES::DecryptData -> DeobfuscateBuffer"
    PakSys-->>Game: "返回解压后的明文 Lua 字节流"

    Game->>IoSys: "异步/同步加载 .uasset 资产 (读 .ucas 块)"
    IoSys->>IoSys: "FAES::DecryptData -> DeobfuscateBuffer -> Oodle 解压"
    IoSys-->>Game: "返回资产数据"
```

---

## 三、分模块详细改造清单与代码示例

### 模块 1：全局项目加密配置与热更脚本对接

#### 1.1 新建 `GoldenCity/Config/DefaultCrypto.ini`

在 `F:\UEProj\GDC\GoldenCityDevelop\GoldenCity\Config\DefaultCrypto.ini` 新建配置（密钥可用 UE 编辑器 `Project Settings -> Project -> Crypto -> Generate New Encryption Key` 生成，或用 Python 生成 32 字节随机 Base64）：

```ini
[/Script/CryptoKeys.CryptoKeysSettings]
; 32 字节 AES-256 密钥的 Base64 编码 (示例值，实施前请重新生成随机密钥！)
EncryptionKey=请替换为32字节随机密钥的Base64字符串=
bEncryptPakIniFiles=True
bEncryptPakIndex=True
bEncryptUAssetFiles=True
bEncryptAllAssetFiles=True
SigningPublicExponent=
SigningModulus=
SigningPrivateExponent=
bEnablePakSigning=False
```

> [!NOTE]
> 生成合法 32 字节 Base64 密钥的一行 Python 命令：
> `python -c "import os, base64; print(base64.b64encode(os.urandom(32)).decode())"`

#### 1.2 确认防密钥配置文件打进包体

[DefaultGame.ini](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Config/DefaultGame.ini#L119-L123) 已有：
```ini
+IniKeyDenylist=aes.key
+IniKeyDenylist=EncryptionKey
```
确保打包后 Staging 目录的打包配置里不会带入明文 `EncryptionKey`。

#### 1.3 热更脚本开启加密（[publish_hotpatch.py](file:///F:/UEProj/GDC/GoldenCityDevelop/BuildTools/publish_hotpatch.py#L172-L188)）

在 `build_config()` 返回的 `cfg` 字典中加上 `encryptSettings`，让 HotPatcher 自动读取 `DefaultCrypto.ini` 并调用自定义 `UnrealPak` 加密补丁包：

```python
    cfg = {
        "versionId": version_id,
        "bByBaseVersion": False,
        "bStorageNewRelease": False,
        "bStorageConfig": True,
        "addExternAssetsToPlatform": build_extern_platform(extern_files, extern_dirs),
        "bNoShaderCompile": True,
        "assetScanConfig": scan,
        "bCookPatchAssets": True,
        "pakTargetPlatforms": [PLATFORM],
        "savePath": {"path": "[PROJECTDIR]/Saved/HotPatcher/"},
        "hashCalculator": "MD5",
        "bStandaloneMode": False,
        "additionalCommandletArgs": [],
        # 新增：使 HotPatcher 热更包同步使用 DefaultCrypto.ini 加密
        "encryptSettings": {
            "bUseDefaultCryptoIni": True
        },
    }
```

同时确保 [FlibPakHelper.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Plugins/HotPatcher/Source/HotPatcherRuntime/Private/FlibPakHelper.cpp#L429-L437) 的 `ValidateEncryptionKey()`（如后续调用 `PreLoadPak`）也在 `FAES::DecryptData` 后同步调用逆混淆函数。

---

### 模块 2：抽出公共字节混淆函数（在 `Core/Public/Misc/AES.h` 中复用）

为避免在 `PakFile`、`PakFileUtilities`、`IoStore`、`IoStoreUtilities`、`UnrealPakViewer` 5 处重复复制相同的位运算代码，利用所有这些模块都已包含的 [AES.h](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Public/Misc/AES.h)，直接在 `FAES` 结构体中新增一对内联辅助函数（可自定义掩码与移位参数，下面沿用元梦的 `0x5f` 与 `3/5`）：

```cpp
// 在 UnrealEngine/Engine/Source/Runtime/Core/Public/Misc/AES.h 的 struct FAES 中添加：

	/** 自定义字节正向混淆（加密前调用） */
	static FORCEINLINE void ObfuscateDataCustom(uint8* Contents, uint64 NumBytes)
	{
		for (uint64 Index = 0; Index < NumBytes; ++Index)
		{
			const uint8 Value = Contents[Index];
			Contents[Index] = static_cast<uint8>(((Value << 3) | (Value >> 5)) ^ 0x5f);
		}
	}

	/** 自定义字节逆向还原（解密后调用） */
	static FORCEINLINE void DeobfuscateDataCustom(uint8* Contents, uint64 NumBytes)
	{
		for (uint64 Index = 0; Index < NumBytes; ++Index)
		{
			const uint8 Value = Contents[Index] ^ 0x5f;
			Contents[Index] = static_cast<uint8>((Value >> 3) | (Value << 5));
		}
	}
```

> [!TIP]
> 建议正式上线时把 `0x5f` 和移位数 `(3, 5)`（只要两者之和为 8，如 `(2, 6)`、`(5, 3)`）换成 GoldenCity 自己的常数，避免与公开或友商参数完全一致。

---

### 模块 3：`.pak` 管线改造（UE 5.7.4 适配）

#### 3.1 修改 [IPlatformFilePak.h](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Public/IPlatformFilePak.h)

1. 修改 `FPakInfo::PakFile_Magic`（行 `142`）：
```cpp
	enum
	{
		/** Magic number to use in header */
		PakFile_Magic = 0x1B6A32F1, // 原为 0x5A6F12E1（可换为任意自定义 32 位魔数）
```
2. 修改 `FPakInfo::Serialize`（行 `252-255`），交换 `IndexOffset` 与 `IndexSize`：
```cpp
		Ar << Version;
		Ar << IndexSize;    // 交换：先 Size 后 Offset
		Ar << IndexOffset;
		Ar << IndexHash;
```
3. 修改 `FPakEntry::Serialize`（行 `513-514`），交换 `Offset` 与 `Size`：
```cpp
		Ar << Size;         // 交换：先 Size 后 Offset
		Ar << Offset;
		Ar << UncompressedSize;
```

#### 3.2 修改 [PakFile.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/PakFile.cpp)

在 `FPakFile::LoadIndexInternal()`（行 `453-471`）中调整 `PrimaryIndex` 头部字段读取顺序（`PathHashSeed -> NumEntries -> MountPoint`）：

```cpp
	// Read the scalar data (mount point, numentries, etc) and all entries.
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

#### 3.3 修改 [IPlatformFilePak.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/IPlatformFilePak.cpp)

找到 `FPakPlatformFile::GetPakCustomEncryptionDelegate()`，在首次访问时绑定自定义解密 Lambda（注意线程安全：建议直接用 C++11 静态局部变量初始化，避免多线程竞态）：

```cpp
FPakCustomEncryptionDelegate& FPakPlatformFile::GetPakCustomEncryptionDelegate()
{
	static FPakCustomEncryptionDelegate Delegate = []()
	{
		FPakCustomEncryptionDelegate NewDelegate;
		NewDelegate.BindLambda([](uint8* InData, uint32 InDataSize, FGuid InEncryptionKeyGuid)
		{
			SCOPE_SECONDS_ACCUMULATOR(STAT_PakCache_DecryptTime);
			FAES::FAESKey Key;
			FPakPlatformFile::GetPakEncryptionKey(Key, InEncryptionKeyGuid);
			check(Key.IsValid());
			FAES::DecryptData(InData, InDataSize, Key);
			FAES::DeobfuscateDataCustom(InData, InDataSize);
		});
		return NewDelegate;
	}();
	return Delegate;
}
```
> 务必确保 `STAT_PakCache_DecryptTime` 的声明位于 `GetPakCustomEncryptionDelegate()` 定义之前（与元梦一致，当前 UE 5.7 行 `420` 原本在下面，需把 `DECLARE_FLOAT_ACCUMULATOR_STAT` 挪到前面或直接使用默认 stat）。

#### 3.4 修改 [PakFileUtilities.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/PakFileUtilities/Private/PakFileUtilities.cpp)

1. **`PrepareCopyFileToPak`（行 `1070-1071`，未压缩文件加密前）**：
```cpp
			check(InKeyChain.GetPrincipalEncryptionKey());
			FAES::ObfuscateDataCustom(UncompressedBuffer, PaddedEncryptedFileSize);
			FAES::EncryptData(UncompressedBuffer, PaddedEncryptedFileSize, InKeyChain.GetPrincipalEncryptionKey()->Key);
```
2. **`PrepareCopyCompressedFileToPak`（行 `1122-1123`，压缩文件加密前）**：
```cpp
		check(InKeyChain.GetPrincipalEncryptionKey());
		FAES::ObfuscateDataCustom(CompressedFile.CompressedBuffer.Get(), CompressedFile.TotalCompressedSize);
		FAES::EncryptData(CompressedFile.CompressedBuffer.Get(), CompressedFile.TotalCompressedSize, InKeyChain.GetPrincipalEncryptionKey()->Key);
```
3. **`WritePakFooter` 内 `FinalizeIndexBlock`（行 `3128-3129`，Index 加密前）**：
```cpp
			check(Footer.KeyChain && Footer.KeyChain->GetPrincipalEncryptionKey() && Footer.TotalEncryptedDataSize);
			FAES::ObfuscateDataCustom(IndexData.GetData(), IndexData.Num());
			FAES::EncryptData(IndexData.GetData(), IndexData.Num(), Footer.KeyChain->GetPrincipalEncryptionKey()->Key);
```
4. **`WritePakFooter` 写入 `PrimaryIndex` 顺序（行 `3185-3188`）**：
```cpp
		int32 NumEntries = Footer.Index.Num();
		PrimaryIndexWriter << PathHashSeed;
		PrimaryIndexWriter << NumEntries;
		PrimaryIndexWriter << const_cast<FString&>(Footer.MountPoint);
```
5. **工具解包/校验解密点（3 处 `FAES::DecryptData` 之后立即还原）**：
   - `BufferedCopyFile`（行 `1698`）：
     ```cpp
     FAES::DecryptData((uint8*)Buffer, SizeToRead, Key->Key);
     FAES::DeobfuscateDataCustom((uint8*)Buffer, SizeToRead);
     ```
   - `UncompressCopyFile`（行 `1748`）：
     ```cpp
     FAES::DecryptData(PersistentBuffer, SizeToRead, Key->Key);
     FAES::DeobfuscateDataCustom(PersistentBuffer, SizeToRead);
     ```
   - `ShowCompressionBlockCRCs`（行 `3947`）：
     ```cpp
     FAES::DecryptData(PersistentBuffer, SizeToRead, Key->Key);
     FAES::DeobfuscateDataCustom(PersistentBuffer, SizeToRead);
     ```

---

### 模块 4：IoStore（`.utoc` / `.ucas`）管线改造

因开启了 `bEncryptAllAssetFiles=True` 与 `bUseIoStore=True`，UE 资产打包时会进入 IoStore 管线，需同步完成以下改造：

#### 4.1 修改 `.utoc` 魔数（[IoStore.h](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Internal/IO/IoStore.h#L45)）

```cpp
struct FIoStoreTocHeader
{
	// 原值 "-==--==--==--==-"，修改为自定义 16 字节（务必保持正好 16 个字符不含结尾\0或长度一致）
	static constexpr inline char TocMagicImg[] = "GDC=--==--==--==";
```

#### 4.2 加密侧（2 处）

1. **`.ucas` 数据块加密（[IoStoreWriter.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/IoStoreUtilities/Private/IoStoreWriter.cpp#L1894-L1902)）**：
   注意必须在 `FSHA1::HashBuffer`（块签名）**之前**完成混淆 + AES 加密：
   ```cpp
   if (ContainerSettings.IsEncrypted())
   {
       FAES::ObfuscateDataCustom(Block.IoBuffer->Data(), Block.DiskSize);
       FAES::EncryptData(Block.IoBuffer->Data(), static_cast<uint32>(Block.DiskSize), ContainerSettings.EncryptionKey);
   }
   ```
2. **`.utoc` 目录索引加密（[IoDirectoryIndex.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Private/IO/IoDirectoryIndex.cpp#L251-L253)）**：
   ```cpp
   FAES::ObfuscateDataCustom(OutBuffer.GetData(), OutBuffer.Num());
   FAES::EncryptData(OutBuffer.GetData(), OutBuffer.Num(), EncryptionKey);
   ```

#### 4.3 解密侧（5 处）

1. **`IoDispatcherFileBackend.cpp` 容器头读取（行 `921-924`）**：
   ```cpp
   if (bEncrypted)
   {
       FAES::DecryptData(BlockData, uint32(BlockSize), ContainerFile.EncryptionKey);
       FAES::DeobfuscateDataCustom(BlockData, BlockSize);
   }
   ```
2. **`IoDispatcherFileBackend.cpp` 异步块解压前解密（行 `1597-1600`）**：
   ```cpp
   if (CompressedBlock->EncryptionKey.IsValid())
   {
       FAES::DecryptData(CompressedBuffer, CompressedBlock->RawSize, CompressedBlock->EncryptionKey);
       FAES::DeobfuscateDataCustom(CompressedBuffer, CompressedBlock->RawSize);
   }
   ```
3. **`IoStore.cpp` `FIoStoreReaderImpl::ReadCompressed`（行 `756-760`）**：
   ```cpp
   if (EnumHasAnyFlags(TocResource.Header.ContainerFlags, EIoContainerFlags::Encrypted))
   {
       TRACE_CPUPROFILER_EVENT_SCOPE(Decrypt);
       FAES::DecryptData(CompressedBuffers[OurBufferIndex].GetData(), RawSize, TocReader.GetDecryptionKey());
       FAES::DeobfuscateDataCustom(CompressedBuffers[OurBufferIndex].GetData(), RawSize);
   }
   ```
4. **`IoStore.cpp` `FIoStoreReaderImpl::ReadCompressed` 批量路径（行 `893-895`）**：
   ```cpp
   FAES::DecryptData(Buffer, OutputBlock.AlignedSize, TocReader.GetDecryptionKey());
   FAES::DeobfuscateDataCustom(Buffer, OutputBlock.AlignedSize);
   ```
5. **`IoDirectoryIndex.cpp` 目录索引解密（行 `332`）**：
   ```cpp
   FAES::DecryptData(Bytes.GetData(), Bytes.Num(), InDecryptionKey);
   FAES::DeobfuscateDataCustom(Bytes.GetData(), Bytes.Num());
   ```

---

### 模块 5：`UnrealPakViewer` 工具对齐（内部查包工具）

为了让团队内部自编译的 `UnrealPakViewer` 依然能打开加密后的 `.pak` 和 `.utoc/.ucas`：

1. [ExtractThreadWorker.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/UnrealPakViewer/PakAnalyzer/Private/ExtractThreadWorker.cpp#L224-L270)：
   - `BufferedCopyFile` 中 `FAES::DecryptData(...)` 后加 `FAES::DeobfuscateDataCustom((uint8*)Buffer, SizeToRead);`
   - `UncompressCopyFile` 中 `FAES::DecryptData(...)` 后加 `FAES::DeobfuscateDataCustom(PersistentBuffer, SizeToRead);`
2. [PakAnalyzer.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/UnrealPakViewer/PakAnalyzer/Private/PakAnalyzer.cpp#L463-L466)：
   - `ValidateEncryptionKey` 中 `FAES::DecryptData(...)` 后加 `FAES::DeobfuscateDataCustom(IndexData.GetData(), IndexData.Num());`
3. [IoStoreAnalyzer.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/UnrealPakViewer/PakAnalyzer/Private/IoStoreAnalyzer.cpp#L1187)：
   - `FAES::DecryptData(CompressedBuffer.GetData(), RawSize, AESKey);` 后加 `FAES::DeobfuscateDataCustom(CompressedBuffer.GetData(), RawSize);`

---

## 四、性能影响评估与实施步骤

### 1. 开启 `bEncryptAllAssetFiles=True` 的性能考量
- **AES-NI 硬件加速**：现代 x64 CPU 均支持 AES-NI 指令集，UE 底层针对对应平台有汇编/硬件加速路径，加解密吞吐量通常在 GB/s 级别。
- **字节混淆开销**：对每个加密块多一次顺序内存遍历（位操作 + XOR），L1 Cache 命中率极高，按常见流式读取速度（数十~数百 MB/s）推算，额外 CPU 耗时通常在毫秒甚至亚毫秒级，且发生在异步 IO / 后台加载线程中，**不阻塞主线程**。
- **建议实测**：在打包后使用 Unreal Insights 或比对 `Arctic-Golden-city` 首次进图耗时（加密前 vs 加密后），确认包加载耗时波动是否在可接受范围内；若某些大体积流式音视频文件不需要加密，可通过 UAT 的排除扩展名规则单独跳过。

### 2. 建议实施顺序

1. **改引擎代码**：按模块 2 → 模块 3 → 模块 4 → 模块 5 修改 UE 5.7 源码。
2. **重编引擎与工具**：编译 `UnrealPak`、`UnrealPakViewer`、`UnrealEditor`（Win64）以及 `GoldenCityClient`。
   > **注意**：改完 `PakFile_Magic` 和 `TocMagicImg` 后，**所有旧的未重新打包的 `.pak`/`.utoc` 将不能被新客户端挂载**，必须全量重新打包。
3. **配密钥与热更**：生成随机 32 字节密钥写入 `DefaultCrypto.ini`，并更新 `publish_hotpatch.py`。
4. **运行 `BuildShipping.bat` 全量打包测试**。

### 3. 验收验证清单

| 检查项 | 操作方法 | 预期通过标准 |
| :--- | :--- | :--- |
| **标准解包器拦截** | 用开源 `FModel` 或未修改版 `UnrealPak.exe` 打开生成的 `.pak` 和 `.utoc/.ucas` | 报错无法识别魔数或索引损坏，无法列出文件 |
| **密文校验（非明文）** | 用 `strings` 或 16 进制搜索生成的 `.pak` 内部是否含 Lua 关键字（如 `BattleManager`、`function`） | 搜不到明文 Lua 源码或路径名 |
| **客户端正常启动与进图** | 启动 Shipping 客户端，进入登录、主城、战斗、播放 `Logo_GoldenCity` | 一切资源与 Lua 正常加载，无崩溃、无黑屏 |
| **自研工具校验** | 用重编后的 `UnrealPak.exe -List -cryptokeys=...` 与 `UnrealPakViewer`（输入 Base64 密钥）打开 `.pak` 与 `.utoc` | 能正常解密并列出、提取内部文件 |
| **热更包兼容性** | 用 `publish_hotpatch.py` 打一个热更 `.pak` 并测试挂载与热重载 | 补丁包同样加密，客户端能正确挂载生效 |

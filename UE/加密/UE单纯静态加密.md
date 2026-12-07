Analyzed IPlatformFilePak.h:L400-475
Analyzed PakFile.cpp:L250-305
Ran check FPakEntry::Serialize usage in UE 5.7 PakFile.cpp
Ran verify UE5.7 UAT encryption flags mapping for ini, index, uasset, and all files

明白！放弃服务器下发 Key 后，方案会简单很多——完全沿用元梦的 **“静态密钥编译进客户端 + 自定义格式乱序 + 字节混淆叠加 AES”** 路线即可。

我先为你补齐理解 `.pak` 所需的**二进制背景知识**，再逐一回答你图里的 **3 个问题**，最后把**元梦整套加密的原理和流程**完整串起来。

---

## 一、背景知识：UE 里什么叫“二进制序列化”？

很多刚接触底层格式的同学打开未加密的 `.pak` 文件时，会看到文件末尾夹杂着 `Oodle`、路径名等字符，因此容易困惑“它是不是二进制拼字符串”。

实际上，**`.pak` 是 100% 纯二进制文件**，它之所以会出现字母，是因为 C++ 在把数据写入文件（**序列化 `FArchive << 变量`**）时，字符串也是按照二进制规则写进去的：

1. **数字（`int32` / `int64`）**：直接按固定字节数（4 字节或 8 字节，小端序）原样写入内存字节，例如 `100` 写入 4 字节就是 `64 00 00 00`。
2. **变长字符串（`FString`）**：UE 不会直接“拼文本”，而是**先写 4 字节长度，再写字符字节流，最后跟一个 `\0`**：
   - 比如 `"../../../"` 先写 `0A 00 00 00`（表示长度 10），再写字符字节。
3. **定长字符数组（如文件尾的压缩算法名）**：比如在 [IPlatformFilePak.h](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Public/IPlatformFilePak.h#L290-L310) 里，压缩算法名区固定占 `32 * 5 = 160` 字节，把 `"Oodle"` 写在前 5 个字节，后面全用 `0x00` 填满，所以用 16 进制编辑器看文件尾时，会看到 `Oodle` 几个字母夹在一堆 `00` 中间。

记住这个规律：**`.pak` 里没有任何文本分隔符（没有换行、逗号、JSON 括号），全靠代码严格按照“约定好的字节顺序和字节数”往下读。** 只要读错 1 个字节的偏移或顺序，后面的所有解析都会瞬间错位崩溃。

---

## 二、逐一解答图中的 3 个核心问题

### 问题 1：`.pak` 的文件格式实际上是二进制吗？还是部分二进制然后拼接字符串的？比如文件尾

**答：全部都是二进制结构体（包括文件尾 `FPakInfo`）。**

整个 `.pak` 从头到尾分成三大块，全部由紧凑的二进制结构体组成：

```text
[ 文件头到中间：Payload 数据区 ]
  ├── 文件 1 的头部 (FPakEntry，二进制) + 文件 1 的实际数据 (压缩/加密后的字节流)
  ├── 文件 2 的头部 (FPakEntry，二进制) + 文件 2 的实际数据
  └── ...
[ 倒数第二块：Index 目录索引区 ]  <-- 开启 bEncryptPakIndex=True 后，整块会变成加密乱码
  ├── PrimaryIndex（挂载点路径、文件总数、PathHashSeed、条目列表）
  ├── PathHashIndex（按路径哈希查找的加速索引表）
  └── FullDirectoryIndex（完整目录树）
[ 最末尾：FPakInfo 文件尾 ]（固定长度二进制结构体，UE 5.7 约 221 字节，不加密）
  └── 存着：EncryptionKeyGuid(16B) + bEncryptedIndex(1B) + Magic(4B) + Version(4B)
          + IndexOffset(8B) + IndexSize(8B) + IndexHash(20B) + 压缩方法数组(160B)
```

- 之所以 `FPakInfo` 放在**文件最末尾**，是因为打包器写入成千上万个文件时，事先不知道所有文件总共占多大；先把所有文件写完，就能确定目录写在哪里、占多大，最后把 `FPakInfo` 当“封底”贴在文件尾巴上。

---

### 问题 2：`IndexSize` / `IndexOffset`、`Size` / `Offset` 这些字段具体是什么意思？用在什么流程中？

这两对名字很像，但**管辖的范围完全不同**，它们全都是 `int64`（8 字节整数）：

#### ① `IndexOffset` 与 `IndexSize`（在文件尾 `FPakInfo` 里）—— 管的是“整本目录在哪”
- **`IndexOffset`**：从 `.pak` 文件第 0 字节开始算，**目录区（`PrimaryIndex`）是从第几个字节开始的**。
- **`IndexSize`**：**`PrimaryIndex` 一共有多少字节**（加密时是按 16 字节对齐后的加密总长度）。
- **用在什么流程**：**游戏刚启动、挂载 `.pak`（`Mount` → [FPakFile::Initialize](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/PakFile.cpp#L272-L304) → [LoadIndexInternal](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/PakFile.cpp#L415-L450)）阶段**。
  1. 引擎打开 `.pak`，直接跳到文件最末尾读取 `FPakInfo`；
  2. 拿到 `IndexOffset` 和 `IndexSize`；
  3. 执行 `Reader.Seek(Info.IndexOffset)` 跳回目录起始位置，一口气把 `IndexSize` 字节读入内存，解密后建出“文件名 → 文件位置”的目录索引。

#### ② `Offset` 与 `Size`（在每个文件的 `FPakEntry` 里）—— 管的是“某一个具体文件在哪”
- **`Offset`**：**这一个具体文件**（比如 `BattleManager.lua`）在 `.pak` 文件中从第 0 字节算起的起始偏移位置（指向该文件前面的 `FPakEntry` 头，跳过这个头就是文件正文）。
- **`Size`**：这一个文件**实际存在 `.pak` 里的字节大小**（如果压缩了，指压缩后的字节数；如果没压缩，就等于原文件大小 `UncompressedSize`）。
- **用在什么流程**：**运行时读取某个资源或 Lua 脚本（`OpenRead` / `LoadFile`）阶段**。
  1. 游戏调用 `require("Battle.BattleManager")`；
  2. 引擎查上面建好的内存目录，找到 `BattleManager.lua` 对应的 `FPakEntry`；
  3. 拿出它的 `Offset` 和 `Size`，`Seek` 到 `Offset`，跳过头部后读取 `Size` 字节，解密 + 解压后交给 UnLua 执行。

---

### 问题 3：“改接头暗号（魔数）与字段顺序”详细说一下这一步影响的解析流程是哪个环节？

破解者使用开源工具（如 `FModel`、`UnrealPak.exe`、`QuickBMS`）解包时，必须按 **“探测文件尾 → 定位目录 → 读目录树 → 提取单文件”** 4 步走。元梦的改造刚好在**每一步的必经之路**上设了路障：

1. **第 1 环节：文件尾身份探测（`FPakFile::Initialize`）← 受修改 `PakFile_Magic` 影响**
   - **正常流程**：解包工具不知道 `.pak` 是哪个 UE 版本打的，只能从最新版本编号往下挨个试，计算 `文件总大小 - 对应版本的 FPakInfo 大小`，读取文件尾后第一件事就是检查：
     `if (Info.Magic == 0x5A6F12E1)`
   - **元梦改完之后**：元梦把 `PakFile_Magic` 改成了 `0x1B6A32F1`（[IPlatformFilePak.h](file:///D:/SPProj/LetsGoDevelop/ue4_tracking_rdcsp/Engine/Source/Runtime/PakFile/Public/IPlatformFilePak.h#L60)）。所有标准解包工具全部判定“魔数不匹配，这不是合法的 `.pak` 文件”，**第 1 步直接报错退出**，连加密校验那一步都摸不到。

2. **第 2 环节：定位主目录（`FPakInfo::Serialize`）← 受交换 `IndexOffset` / `IndexSize` 影响**
   - **正常流程**：工具读完 `Version` 后，按顺序读 8 字节当 `IndexOffset`，再读 8 字节当 `IndexSize`。
   - **元梦改完之后**：文件里实际先写的是 `IndexSize`，后写的是 `IndexOffset`。如果工具不知道这点（即便绕过了魔数检查），就会**把大小当成文件偏移去 `Seek`，把偏移当成几十 GB 的内存大小去 `malloc`**，立刻报 `Corrupted index offset` 或内存崩溃。

3. **第 3 环节：解析目录树（`FPakFile::LoadIndexInternal`）← 受修改 `PrimaryIndex` 字段顺序影响**
   - **正常流程**：解密 `PrimaryIndex` 后，标准顺序是先读 `MountPoint`（记住前面说的：`FString` 前 4 字节是字符串长度！），再读 `NumEntries`（4 字节），再读 `PathHashSeed`（8 字节）。
   - **元梦改完之后**：元梦改成了先写 `PathHashSeed`（8 字节随机哈希种子），再写 `NumEntries`，最后写 `MountPoint`（[PakFileUtilities.cpp](file:///D:/SPProj/LetsGoDevelop/ue4_tracking_rdcsp/Engine/Source/Developer/PakFileUtilities/Private/PakFileUtilities.cpp#L2700-L2707)）。标准工具去读时，会把 `PathHashSeed` 的前 4 字节误当成 `MountPoint` 的字符串长度，读出一个几亿字节的假长度，直接被 `MountPoint.Len() > 65535` 校验拦死或爆内存。

4. **第 4 环节：提取/校验单个文件（`FPakEntry::Serialize`）← 受交换 `Offset` / `Size` 影响**
   - **正常流程**：在 Payload 区每个文件的数据前面（以及无法压缩编码的条目索引里），按先 `Offset` 后 `Size` 读取。
   - **元梦改完之后**：对调成先 `Size` 后 `Offset`，导致工具提取单个文件内容时定位出错、校验失败。

---

## 三、详细介绍元梦的加密方案（及补充背景）

既然确定暂时**不用服务器下发 Key**、直接复刻元梦这套静态方案，下面把元梦整套加密的**完整链条和背景知识**理一遍，方便后续落地：

### 1. 加密算法原理：字节混淆 + AES-256-ECB

元梦的加密是两层叠加的：

```mermaid
flowchart LR
    subgraph Pack["打包写入时 (UnrealPak / PakFileUtilities.cpp)"]
        A["原始数据 / 压缩后数据 / IndexData<br/>(对齐到 16 字节倍数)"] --> B["第一层: 字节正向混淆<br/>((Value << 3) | (Value >> 5)) ^ 0x5f"]
        B --> C["第二层: FAES::EncryptData<br/>(AES-256-ECB, 使用 32 字节密钥)"]
        C --> D["写入 .pak 磁盘文件"]
    end

    subgraph Runtime["客户端运行时 (IPlatformFilePak.cpp)"]
        D2["从 .pak 读出密文"] --> E["第一层: FAES::DecryptData<br/>(使用编入 .exe 的 32 字节密钥)"]
        E --> F["第二层: 字节逆向还原<br/>((Value ^ 0x5f) >> 3) | ((Value ^ 0x5f) << 5)"]
        F --> G["得到原始数据 / 压缩数据 / IndexData"]
    end
```

这里有 3 个关键背景点：
1. **为什么数据都要对齐到 16 字节（`Align(..., FAES::AESBlockSize)`）？**
   - UE 内置的 `FAES::EncryptData` 使用的是 **AES-256-ECB** 模式（见引擎 [AES.h](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Public/Misc/AES.h#L8-L21)）。AES 分组加密要求每次处理的块大小严格是 **16 字节**（128 bit），不够 16 字节的尾巴在打包时会自动循环填充补齐（读取时按原 `Size` 截断丢掉填充部分）。
2. **为什么字节混淆要先左移 3 位再异或 `0x5f`？**
   - 循环左移 3 位（`(V << 3) | (V >> 5)`）是把一个字节内部的 bit 打乱位置，再异或 `0x5f`（二进制 `01011111`）翻转部分 bit；这是**完全可逆的无损变换**（解密时只要按相反顺序：先异或 `0x5f`，再循环右移 3 位即可 100% 还原）。
   - **作用**：就算外挂作者逆向 `.exe` 找到了 32 字节 AES Key，如果直接拿 Key 去跑标准 AES 解密，解出来的仍然是被移位+异或打乱后的乱码（Index 的 SHA1 校验直接不通过），迫使对方必须连同逆向分析 Pak 模块的自定义解密回调才能还原。
3. **解密口子为什么放在 `GetPakCustomEncryptionDelegate()`？**
   - UE 引擎源码在 [IPlatformFilePak.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/IPlatformFilePak.cpp#L424-L438) 原生预留了一个钩子叫 `FPakPlatformFile::GetPakCustomEncryptionDelegate()`。只要绑定了这个代理，无论是解密 `Index` 还是同步/异步读取加密文件，引擎都会统一走你绑定的 Lambda，不用去改每一个异步 IO 类。

### 2. 密钥从哪来？（编译期自动硬编码进 `.exe`）

在放弃服务器下发后，密钥走 UE 标准配置链路：
1. 在项目的 `Config/DefaultCrypto.ini` 配置 32 字节 Base64 密钥 `EncryptionKey`（如元梦 [DefaultCrypto.ini](file:///D:/SPProj/LetsGoDevelop/LetsGo/Config/DefaultCrypto.ini)）。
2. 打包编译客户端时，UBT（[TargetRules.cs](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/UnrealBuildTool/Configuration/TargetRules.cs#L3262)）会读取配置，把那 32 字节密钥以 C++ 宏 `IMPLEMENT_ENCRYPTION_KEY_REGISTRATION()` 的形式**直接编译进客户端 `.exe`**；同时通过 `IniKeyDenylist=EncryptionKey`（GoldenCity 的 [DefaultGame.ini](file:///F:/UEProj/GDC/GoldenCityDevelop/GoldenCity/Config/DefaultGame.ini#L123) 已配置）确保明文密钥配置文件**不会被放进 `.pak` 里**。
3. 打包阶段，`UnrealPak.exe` 从临时生成的 `Crypto.json` 读入同一把密钥执行加密。

### 3. 【重要提醒】从元梦搬过来时，一定要注意两个配置细节！

1. **元梦 `DefaultCrypto.ini` 只加密了目录和 ini，没加密文件内容！**
   - 元梦配置是：`bEncryptPakIndex=True`、`bEncryptPakIniFiles=True`，但 `bEncryptUAssetFiles=False`、`bEncryptAllAssetFiles=False`。
   - 经查 UE 5.7 的 [CopyBuildToStagingDirectory.Automation.cs](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/AutomationTool/Scripts/CopyBuildToStagingDirectory.Automation.cs#L282-L288)，只有开启 **`bEncryptAllAssetFiles=True`**（或单独给目标文件加 `-encrypt`）时，才会对 `.lua` 等非 `.uasset`/`.ini` 文件正文执行加密；如果不加，`.lua` 正文在 `.pak` 里只是压缩态而没有走 AES 加密。
   - **建议**：若想保护 `.lua` 代码正文，GoldenCity 落地时应开启 `bEncryptAllAssetFiles=True`（或者只针对 `.lua`/特定 Chunk 加 `-encrypt`），而不要盲目照抄元梦的 `False`。
2. **GoldenCity 开启了 `bUseIoStore=True`**：
   - 元梦的 `bUseIoStore=False`（所有东西都在 `.pak` 里）；GoldenCity 的 `bUseIoStore=True`（UE 资产在 `.utoc/.ucas` 里，`.lua`/`.ini` 在 `.pak` 里）。
   - 如果需要连同 `.utoc/.ucas` 的模型、贴图、蓝图也一起防工具（如 `FModel`）解包，我们在迁移 `.pak` 时可以顺带把 IoStore 的 `TocMagicImg`（或连同 `IoStoreWriter`/`IoDispatcherFileBackend` 的 `FAES` 读写前后）一起加上这层混淆，这样 `.pak` 和 `.utoc/.ucas` 就都能防住了。

---

如果你对上面的背景原理都清楚了，下一步我可以帮你：
- **先更新一份去掉“服务器下发 Key”、纯元梦静态加密方案（含 UE5.7 `.pak` + 可选 `IoStore` + `bEncryptAllAssetFiles`/Lua加密策略 + `HotPatcher` 对接）的精简实施文档**，或者你直接指定范围后我们开始分步改代码。



Analyzed IoStore.h:L1-160
Analyzed IoDispatcherFileBackend.cpp:L1570-1630
Analyzed IoStoreUtilities.cpp:L9215-9280
Ran search IoStore Toc read/write and UAT IoStore encryption arguments
Ran check encryption and directory index in IoStore.cpp
Ran check FAES calls in IoDirectoryIndex.cpp and IoStore.cpp
Analyzed CopyBuildToStagingDirectory.Automation.cs:L400-470
Ran check when IoStore marks containers Encrypted
Analyzed IoStoreUtilities.cpp:L5405-5460
Analyzed IoStoreUtilities.cpp:L3065-3130

你的理解抓到了最关键的点。我按你的三个问题逐一拆解，直接对照 UE 5.7 的实际源码给你讲清楚：

---

### 1. `.utoc/.ucas` 的打包和解析路径，和 `.pak` 是同一套吗？

**不是，完全是两套独立的代码路径**（可以理解成两条平行管线）：

| 管线 | 打包 / 解包工具代码 | 客户端运行时读取代码 | 里面装什么（`bUseIoStore=True` 时） |
| :--- | :--- | :--- | :--- |
| **`.pak`** | [PakFileUtilities.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/PakFileUtilities/Private/PakFileUtilities.cpp) | [IPlatformFilePak.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/IPlatformFilePak.cpp) + [PakFile.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/PakFile.cpp) | Lua 脚本、`.ini`、非 Cooked 杂项文件 |
| **`.utoc`/`.ucas`** (IoStore) | [IoStoreUtilities.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/IoStoreUtilities/Private/IoStoreUtilities.cpp) + [IoStoreWriter.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/IoStoreUtilities/Private/IoStoreWriter.cpp) + [IoDirectoryIndex.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Private/IO/IoDirectoryIndex.cpp) | [IoDispatcherFileBackend.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/IoDispatcherFileBackend.cpp) + [IoStore.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Private/IO/IoStore.cpp) + [IoDirectoryIndex.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Private/IO/IoDirectoryIndex.cpp) | 所有 Cooked `.uasset` / `.umap` / `.ubulk`（模型、贴图、蓝图） |

> 两条管线唯一的交集是：客户端启动在 [FPakPlatformFile::Mount](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/IPlatformFilePak.cpp#L6033-L6048) 挂载 `.pak` 时，会顺便找同名的 `.utoc` 交给 `IoDispatcherFileBackend->Mount(...)`，并把同一个 `EncryptionKey` 传过去。

---

### 2. 我说的“顺便改”，是指字节混淆 + `.utoc/.ucas` 内部的 `IndexOffset/Size` 混淆吗？

**先说结论：分两档，我之前提的“极简防 `FModel`”只指改魔数；如果想和 `.pak` 同等强度，结构也和 `.pak` 不太一样。**

1. **`.utoc/.ucas` 的文件布局和 `.pak` 不同，没有 `FPakInfo` / `FPakEntry` 那套结构**：
   - `.pak` 把 `FPakInfo` 放**文件尾**，靠 `IndexOffset`/`IndexSize` 跳回目录，靠 `FPakEntry` 的 `Offset`/`Size` 找文件。
   - IoStore 拆成了两个文件：
     - **`.utoc`**（纯索引文件）：在**文件开头**放一个固定头 [FIoStoreTocHeader](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Internal/IO/IoStore.h#L43-L80)，紧接着按固定顺序平铺 `ChunkIds`、`ChunkOffsetLengths`、`CompressionBlocks`（位域紧凑打包的块偏移与大小）、`DirectoryIndexBuffer`（目录树）等数组。
     - **`.ucas`**（纯数据文件）：按顺序一块块存放压缩/加密后的资产数据块。
2. **所以如果要改 IoStore，有轻重两种做法**：
   - **轻量做法（改动最小，仅防通用工具直接打开）**：只把 `FIoStoreTocHeader` 开头的 16 字节魔数 [TocMagicImg](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Internal/IO/IoStore.h#L45)（原值 `"-==--==--==--==-"`）改成自定义 16 字节。就像改掉 `.pak` 的 `PakFile_Magic`，`FModel` / `UnrealPakViewer` 一校验魔数直接报错打不开。
   - **完整对齐元梦做法（魔数 + 字段/块顺序 + 字节混淆）**：
     - 改 `TocMagicImg`（16 字节魔数）；
     - （可选）调整 `FIoStoreTocHeader` 字段排列或各段表写入/读取顺序（在 [IoStore.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Private/IO/IoStore.cpp) 的 `FIoStoreTocResource::Write` 和 `FIoStoreTocResourceView::Read` 中同步修改）；
     - 在 IoStore 的 AES 加解密前后叠加同样的 `0x5f` 字节混淆——注意 **IoStore 没有类似 `.pak` 的 `GetPakCustomEncryptionDelegate()` 统一回调**，需要在加密点和解密点分别加上：
       - **加密侧（2 处）**：[IoStoreWriter.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/IoStoreUtilities/Private/IoStoreWriter.cpp#L1896)（块数据）、[IoDirectoryIndex.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Private/IO/IoDirectoryIndex.cpp#L252)（目录索引）。
       - **解密侧（5 处）**：[IoDispatcherFileBackend.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/PakFile/Private/IoDispatcherFileBackend.cpp#L923)（行 `923` 容器头、行 `1599` 异步块读取）、[IoStore.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Private/IO/IoStore.cpp#L759)（行 `759`、`894` 同步读取器）、[IoDirectoryIndex.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Private/IO/IoDirectoryIndex.cpp#L332)（目录索引）。

---

### 3. `.utoc/.ucas` 也和 `.pak` 类似，有 UE 官方的 AES 加密吗？

**有，而且用的是同一套 `DefaultCrypto.ini` 里的密钥和同一个 `FAES` 算法（AES-256-ECB，按 16 字节块对齐）！**

具体在 UE 5.7 里的工作机制如下：

1. **怎么触发加密**：
   - 在 [CopyBuildToStagingDirectory.Automation.cs](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Programs/AutomationTool/Scripts/CopyBuildToStagingDirectory.Automation.cs#L282-L288) 中，UAT 会根据 `DefaultCrypto.ini` 给资产列表打上 `-encrypt` 标记：
     - `bEncryptAllAssetFiles=True`：所有文件（包括 `.uasset`、`.lua`、`.ini` 等）都加 `-encrypt`；
     - `bEncryptUAssetFiles=True`：所有 `.uasset` 加 `-encrypt`；
     - `bEncryptPakIniFiles=True`：所有 `.ini` 加 `-encrypt`。
   - 到了 [IoStoreUtilities.cpp](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/IoStoreUtilities/Private/IoStoreUtilities.cpp#L3113-L3116)，只要该容器内**有任意一个文件**带了加密需求（`SourceFile.bNeedsEncryption`），整个 IoStore 容器就会被标记为 `EIoContainerFlags::Encrypted`。
2. **实际上加密了哪些部分**：
   - **`.ucas` 数据块**：[IoStoreWriter::EncryptAndSign](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Developer/IoStoreUtilities/Private/IoStoreWriter.cpp#L1875-L1897) 会把每个压缩块补齐到 16 字节倍数后，逐块调用 `FAES::EncryptData(...)` 加密。
   - **`.utoc` 目录索引**：`DirectoryIndexBuffer` 也会在 [IoDirectoryIndexWriter::Flush](file:///F:/UEProj/GDC/GoldenCityDevelop/UnrealEngine/Engine/Source/Runtime/Core/Private/IO/IoDirectoryIndex.cpp#L238-L252) 里按 16 字节对齐并调用 `FAES::EncryptData(...)` 加密（保证目录里的资产路径名也是密文）。
   - *注*：`.utoc` 最前面的 `FIoStoreTocHeader` 和 ChunkHash/Offset 映射表本身不走 AES（和 `.pak` 的文件尾 `FPakInfo` 不加密同理，否则挂载前连压缩块偏移都读不到）。

> **重点踩坑提醒**：
> 如果直接照抄元梦的 `DefaultCrypto.ini`（元梦设了 `bEncryptPakIndex=True`、`bEncryptPakIniFiles=True`，但 `bEncryptUAssetFiles=False`、`bEncryptAllAssetFiles=False`），那么在 GoldenCity 里：
> 1. **`.utoc/.ucas` 不会触发 AES 加密**（因为 `.uasset` 没被标记 `-encrypt`）；
> 2. **`.pak` 里的 `.lua` 文件正文也不会触发 AES 加密**（因为 `.lua` 既不是 `.uasset` 也不是 `.ini`，只有 Index 和 `.ini` 被加密了）。
>
> 所以在 GoldenCity 实施元梦静态加密时，建议按需要开启 `bEncryptAllAssetFiles=True`（`.pak` 里的 `.lua` 和 `.utoc/.ucas` 里的模型贴图蓝图**全量走 AES + 字节混淆**），或者在 `bEncryptUAssetFiles=True` 之外单独在 UAT 把 `.lua` 加入加密后缀列表。


Analyzed IoStore.cpp:L745-770
Analyzed IoStore.cpp:L880-905
Analyzed IoDirectoryIndex.cpp:L230-260
Analyzed IoDirectoryIndex.cpp:L315-345
Ran check UnrealPakViewer IoStore support and HotPatcher DefaultCrypto usage
Analyzed IoStoreAnalyzer.cpp:L40-160
Analyzed output.txt:L350-475
Ran check HotPatcher PakEncryptSettings usage
Ran search HotPatcher for EncryptSettings fields
Created UE5_Static_Pak_IoStore_Encryption_Plan.md

已生成面向当前方案（纯静态密钥 + `bEncryptAllAssetFiles=True` 全量加密 + `.pak` 与 `IoStore (.utoc/.ucas)` 双管线元梦式混淆）的完整实施方案文档，包含 Mermaid 流程图/时序图、全模块精确文件路径与代码示例、以及验收清单：

[UE5_Static_Pak_IoStore_Encryption_Plan.md](file:///C:/Users/blacksamxie/.gemini/antigravity/brain/3a5cf1ee-2517-47c4-83c1-1476cc552d93/UE5_Static_Pak_IoStore_Encryption_Plan.md)

实施前只需确认 2 个具体参数：
1. **魔数与字节混淆常数**：文档示例中沿用了元梦的 `PakFile_Magic = 0x1B6A32F1`、异或掩码 `0x5f` 与循环移位 `(3, 5)`，以及自定义的 16 字节 `TocMagicImg = "GDC=--==--==--=="`；正式合入前建议替换成 GoldenCity 自己的一组常数，避免与外部工程重合。
2. **AES 密钥生成**：实施时使用编辑器 `Project Settings -> Crypto` 或 Python 随机生成 32 字节 Base64 密钥填入 `GoldenCity/Config/DefaultCrypto.ini`（切勿直接复用元梦的密钥）。

确认参数后，如需直接开始在当前工作区改代码与编译验证，告诉我即可动手。
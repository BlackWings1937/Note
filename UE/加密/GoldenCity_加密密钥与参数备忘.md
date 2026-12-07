# GoldenCity 静态加密密钥与自定义参数备忘

> 生成时间：2026-11-18
> 对应方案：方案 B（静态主密钥 + Pak Index/Ini/Lua 定向加密 + 元梦式格式与字节混淆 + IoStore `.utoc` 仅改魔数）

---

## 一、生成的加密密钥与混淆参数（请妥善保管）

| 参数名称 | 值 | 说明 |
| :--- | :--- | :--- |
| **AES-256 `EncryptionKey`**（Base64） | `d159Yf6kIG7Ycv6qVXcRnY8Gg7WTDttulWOoR8/9K44=` | 32 字节随机密钥，配置在 `GoldenCity/Config/DefaultCrypto.ini`；使用自编译 `UnrealPakViewer` / `UnrealPak` 查包时填入此值 |
| **`FPakInfo::PakFile_Magic`** | `0x8223B048` | 替换 UE 原生 `.pak` 魔数 `0x5A6F12E1` |
| **`FIoStoreTocHeader::TocMagicImg`** | `GDC=9K2m#P7x!Q4L` | 16 字节，替换 UE 原生 `.utoc` 魔数 `"-==--==--==--==-"` |
| **字节异或掩码（`XOR_MASK`）** | `0xC0` | 在 `FAES::ObfuscateDataCustom` / `DeobfuscateDataCustom` 中使用 |
| **字节循环移位（`ROL / ROR`）** | 加密左移 `5` 位（右补 `3` 位）<br/>解密右移 `5` 位（左补 `3` 位） | 加密：`((Value << 5) \| (Value >> 3)) ^ 0xC0`<br/>解密：`((Value ^ 0xC0) >> 5) \| ((Value ^ 0xC0) << 3)` |

---

## 二、结构序列化顺序调整记录

1. **`FPakInfo::Serialize`**（`IPlatformFilePak.h`）：`IndexOffset` 与 `IndexSize` 交换 → **先 `IndexSize` 后 `IndexOffset`**。
2. **`FPakEntry::Serialize`**（`IPlatformFilePak.h`）：`Offset` 与 `Size` 交换 → **先 `Size` 后 `Offset`**。
3. **`PrimaryIndex`**（`PakFileUtilities.cpp` & `PakFile.cpp`）：`MountPoint -> NumEntries -> PathHashSeed` 调整为 **`PathHashSeed -> NumEntries -> MountPoint`**。

---

## 三、日常使用提示

- **用 `UnrealPakViewer` 打开包体时**：输入上面记录的 `EncryptionKey`（`d159Yf6kIG7Ycv6qVXcRnY8Gg7WTDttulWOoR8/9K44=`）即可解密查看 `.pak`；`.utoc/.ucas` 未开 AES 加密，直接用重编译后的 `UnrealPakViewer` 打开即可。
- **修改密钥或参数后**：必须重新编译 `GoldenCityClient`、`UnrealEditor`、`UnrealPak`、`UnrealPakViewer` 并全量重新打包（旧包体与新魔数/密钥不兼容）。

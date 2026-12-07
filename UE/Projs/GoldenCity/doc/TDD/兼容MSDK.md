-
## 一、版本对比：MSDK 比我们新 4 年，比 UE 旧一代

| 来源 | dll FileVersion | PE 编译时间 | 对应 Steamworks SDK |
|---|---|---|---|
| **MSDK** `X86_64\steam_api64.dll` | **08.97.99.70** | 2024-06-18 | **≈1.60** |
| UE `Steamv161\Win64` | 09.31.86.04 | 2024-11-06 | **1.61**（最新） |
| 我们 Godot（Facepunch 2.3.3 自带） | 05.69.73.98 | 2020-02-21 | **1.49**（最老） |

## 二、好消息：MSDK 是**动态加载**，不是导入表绑定

```
dumpbin /dependents MSDKSteam.dll  →  没有 steam_api64.dll   ← 关键
```
dll 内字符串证实它用 `LoadLibrary("steam_api64.dll")` + `GetProcAddress` 逐个取符号（失败会打日志 `Get SteamAPI_SteamUser_v023 func failed`）。

**理论上是可替换的。** 但它要的符号是硬清单：

`SteamAPI_Init / InitFlat / IsSteamRunning / RestartAppIfNecessary / Shutdown / RunCallbacks / RegisterCallback / UnregisterCallback` + **`SteamAPI_SteamUser_v021` 或 `v023`** + `ISteamUser_{BLoggedOn, GetSteamID, GetAuthSessionTicket, GetAuthTicketForWebApi, CancelAuthTicket}`

## 三、坏消息：**两边符号完全不交叉**，所以“直接双初始化”现在不可行

| 符号 | 我们 1.49 | MSDK 1.60 | UE 1.61 |
|---|---|---|---|
| `SteamAPI_SteamUser_v020` | ✅ | ❌ | ❌ |
| `SteamAPI_SteamUser_v021` | ❌ | ❌ | ❌ |
| `SteamAPI_SteamUser_v023` | ❌ | ✅ | ✅ |
| `SteamAPI_InitFlat` | ❌ | ✅ | ✅ |
| `SteamAPI_ISteamUser_GetAuthTicketForWebApi` | ❌ | ✅ | ✅ |

而且 **Facepunch 2.3.3 的代码里硬编码了 `SteamAPI_SteamUser_v020`**（我扫了它的 dll）。

→ **共用一份 dll，无论选哪份都会有一方挂**：
- 用 1.49 → MSDK 拿不到 v023，Steam 登录失败
- 用 1.60/1.61 → Facepunch 拿不到 v020，Init 直接崩

**这就是领导提“要么隔离”的真正原因——不是 DLL 文件名冲突，是符号表不交叉。**

## 四、正解：升级 Facepunch 2.3.3 → **2.4.0**，统一到 1.61

Facepunch 官方 **2.4.0（2024-12）已升级到 Steamworks SDK 1.61**（tag 信息：`Upgrade to Steamworks 1.61`）。升上去后它就用 v023 了，**和 MSDK、UE 完全对齐**，可以直接用 UE 那份 `Steamv161` 的 dll 作为全项目唯一一份。

**为什么“同时初始化两者”在统一版本后是安全的：**
1. 同一 dll 模块内，`SteamAPI_Init` 重复调用是幂等的（第二次返回 true，不会崩）
2. 两边各自 `RegisterCallback` / `RunCallbacks`，回调按注册分发，互不吞事件
3. 同一个模块 = 同一个 Steam user → **SteamID 天然一致**，不会出现身份错位

真正剩下的两个小坑（可控）：
- **Encrypted App Ticket 60 秒限频**：MSDK 包里带 `sdkencryptedappticket64.dll`，和 Facepunch 的 `RequestEncryptedAppTicketAsync` 走同一条路 → 两边都请求会撞限频。方案：**只让一方拿，另一方复用**
- **`RestartAppIfNecessary`**：MSDK 也会调，我们 Facepunch 那边已经 `if (false)` 关掉了 → 要确认 MSDK 的触发条件（联调期建议 `STEAM_CHECK_CLIENT = false`，ini 里已有该项）

## 五、落地步骤

**Step 0｜先验证一件小事（半天）**
把 Facepunch 升到 2.4.0，**不接 MSDK**，用 1.61 的 dll 跑一遍现有功能：Init / IsValid / SteamId / `RequestEncryptedAppTicketAsync` / Lobby / Inventory / MicroTxn。挂在哪就说明连带成本有多大。

**Step 1｜统一 dll**
- 用 `Steamv161\Win64\steam_api64.dll`（或 MSDK 那份 1.60，二选一，**推荐 1.61**）
- 删掉 `GoddotApp\steam_api64.dll` 和 `bin\steam_api64.dll` 的旧 1.49 副本
- ⚠️ `export_presets.cfg` 的 `include_filter` 只有 `*.bin` → dll 是**外部脚本拷进发布目录**的，改拷贝源即可，不用动导出配置

**Step 2｜接 MSDK（同进程）**
1. 把 MSDK 的 `X86_64` 内容拷到 exe 同目录（**先不要拷它自带的 steam_api64.dll**，用我们统一的那份）
2. `MSDKConfig.ini`：`STEAM_APP_ID = 4981990`（你的 Steam 库目录就叫 `GoldenCity 4981990`）、`DEFAULT_WEBVIEW_TYPE = 0`、`STEAM_CHECK_CLIENT = false`
3. 按 CEF 剥离表删掉 18 项（`libcef.dll` 就 **195MB**，只做 Steam 完全不需要）
4. 顺序：`Facepunch Init` → `MSDK Init` → `Login("Steam")`，抓 MSDK 日志确认**没有** `Get SteamAPI_SteamUser_v023 func failed`

**Step 3｜打包测试**
Shipping 导出 + 拷 MSDK 依赖 + 真实 Steam 库目录跑，重点验：登录、断线重连、微交易回调、退出（`UnInstall()`）。

## 六、备选：真要做隔离

只有 Step 0 证明 Facepunch 升不上去时才走：
- MSDK 宿主 exe 必须与 Godot **不同目录**（各带一份 dll）
- **`MSDKConfig.ini` 里有官方开关 `MSDK_MULTI_PROCESS`（默认 0，设 1 支持多进程）** ← 这个是意外收获，说明 MSDK 官方支持多进程，不用自己造
- 代价仍是那三条：Steam 在线状态归属、MicroTxn 回调只回一方、宿主进程生命周期

**我的判断：先花半天做 Step 0。Facepunch 升 2.4.0 成功 → 单进程方案成立，隔离就不用做了。** 要我现在直接在项目里把 Facepunch 升到 2.4.0 并跑一遍编译验证吗？
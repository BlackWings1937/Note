# MSDK 独立进程 — 实施结果（按实施计划对齐版）

> 实施日期：2026-11-02
> 依据：`MSDK-独立进程实施计划.md`（旧文档原样保留，本文件只记录落地结果与证据）
> 结论：**计划主体全部落地并验证通过**；3 处按你先前答复/实测结论做了调整，见 §5。

---

## 1. 落地清单（对齐计划 §1）

| 类型 | 路径 | 结果 |
|---|---|---|
| 新增 | `GoddotApp/native/MsdkLoginHelper/MsdkLoginHelper.cpp` | 直接链 `MSDKCore.lib`，stdout 单行 `MSDK_RESULT`，stderr 打 `[MsdkLoginHelper]` |
| 新增 | `GoddotApp/native/MsdkLoginHelper/build.bat` | `/MD`，产物直接输出 `..\..\msdk\MsdkLoginHelper.exe` |
| 新增 | `GoddotApp/native/.gdignore` | 空文件（目录级忽略，覆盖 helper 源码目录） |
| 新增（产物） | `GoddotApp/msdk/MsdkLoginHelper.exe` | 29 KB（直连 MSDK，不再经过 bridge） |
| 新增 | `GoddotApp/msdk/steam_api64.dll` | 与 `GoddotApp/steam_api64.dll` SHA256 一致（`670d654a…83e2d`），直接拷贝 |
| 新增 | `GoddotApp/scripts/Core/MsdkLoginClient.cs` | stdout 协议 + Job Object + 20 分钟缓存 TTL |
| 修改 | `GoddotApp/scripts/GameRoot.cs` | 删 `MsdkBridge` 调用；`MsdkLoginClient.Start()` 移到 Steam 初始化成功之后；`_ExitTree` 加 `Shutdown()` |
| 修改 | `GoddotApp/scripts/Core/NetworkGateway.cs` | `RefreshMsdkAuthHeaderAsync` 改用 `GetValidAsync(10000)` |
| 修改 | `BuildTools/build_godot.py` | MSDK 运行时改拷 `build_output/msdk/`，根目录残留清理 + 必需文件校验 |
| 删除 | `GoddotApp/scripts/Core/MsdkBridge.cs` | 已删，全局搜 `MsdkBridge` = 0 处 |
| 删除 | `GoddotApp/msdk/msdk_bridge.dll` | 已删（`_msdk_smoke` 里的旧副本未动，属冒烟工程） |

发布包根目录现在只有 `GoldenCity.exe / GoldenCity.pck / steam_api64.dll`，`steam_appid.txt` 与全部 MSDK DLL 只在 `msdk/` 内。

---

## 2. 阶段 0（fp-long 回归）— 通过

`_msdk_smoke/Smoke/Program.cs` 新增 `fp-long`：Facepunch 独占进程 60s，每 5s 一轮 `CreateLobbyAsync(4)`（成功即 `Leave()`）+ `RequestEncryptedAppTicketAsync`。同时启动真实 `MsdkLoginHelper.exe`（`--timeout-ms 50000`）。

```
[order] fp-long: Facepunch 初始化 IsValid=True
[event] OnLobbyCreated result=OK lobby=109775243212696627
[round 1 t=1s] lobby=OK eat=143 bytes
[round 2 t=5s] lobby=OK eat=143 bytes        ← 子进程已于 t≈4s 登录成功并退出
...
[round 12 t=55s] lobby=OK eat=143 bytes
[order] fp-long 结束

MSDK_RESULT {"ret":0,"openid":"15863649899097851426","token":"c9cac0e9…","channel":"Steam","msg":"Success","thirdCode":0,"thirdMsg":"success","elapsedMs":3895}
```

**12/12 轮 lobby 与 EAT 全成功**，包括子进程退出之后的每一轮 → 双进程互不干扰成立，`_busy` 不会被卡死。

---

## 3. 阶段 1（子进程）— 通过

`cd GoddotApp\msdk; .\MsdkLoginHelper.exe`：

```
stdout: MSDK_RESULT {"ret":0,"openid":"15863649899097851426","token":"30fd4b97…","channel":"Steam","msg":"Success","thirdCode":0,"thirdMsg":"success","elapsedMs":3872}
exit=0  总耗时=4008ms
stderr: [MsdkLoginHelper] start timeoutMs=50000
        [MsdkLoginHelper] OnLoginRetNotify retCode=0 channel=Steam openId=… tokenLen=40 msg=Success thirdCode=0
        [MsdkLoginHelper] UnInstall exitCode=0
```

- stdout 只有一行且带 `MSDK_RESULT ` 前缀；token 长度 40；总耗时 4.0s（< 6s）。
- 计划里"退出 Steam 客户端后重跑"未执行（需停本机 Steam，影响其它验证），列为未覆盖项。

---

## 4. 阶段 3/4/5（打包 + 真机链路）— 通过

`python build_godot.py -o build --config Shipping` → `Output/Win64_Shipping`（383 MB）；再 `-o copy_steam_api64` 生成 `msdk/`（20 个文件，含 helper 与专用 `steam_api64.dll`、`steam_appid.txt`）。

用 `prerelease.ini`（`url=ws://127.0.0.1:8899`、`steamAppID=4220280`）直连本地抓包网关，抓到的握手头：

```
GET / HTTP/1.1
Host: 127.0.0.1:8899
x-msdk-openid: 15863649899097851426
x-msdk-token: f0570e2b80e837e40b06e6489907114e0be80e6f
x-role-id: 15863649899097851426
client_os: 5
Connection: Upgrade
Upgrade: websocket
```

主进程日志（`%APPDATA%\Godot\app_userdata\GoldenCity\logs\godot.log`）：

```
✅ Steam 初始化成功！SteamId=76561198421712879, Name=BlackYu
[Lobby] SteamLobbyManager 就绪
[LoginGameMode] Shipping 直登（第 1 次）id=76561198421712879 name=BlackYu url=ws://127.0.0.1:8899
[MsdkLoginHelper] start timeoutMs=50000
[MsdkLoginHelper] OnLoginRetNotify retCode=0 channel=Steam openId=15863649899097851426 tokenLen=40 msg=Success thirdCode=0
[MsdkLoginHelper] UnInstall exitCode=0
[MsdkLogin] 结束 ok=True ret=0 channel=Steam openId=15863649899097851426 tokenLen=40 msg=Success exit=0 总耗时=5799ms
[Gateway] MSDK 头已写入 channel=Steam openId=15863649899097851426 tokenLen=40
[Remote] 服务器连接成功
[Remote] 已发送 LoginReq, Name=BlackYu, ClientVersion=0.100.0.0, SteamVersion=26320958, ...
[LoginGameMode] Shipping 直登（第 3 次）…          ← 头复用，未再拉起子进程
[Gateway] MSDK 头已写入 channel=Steam openId=15863649899097851426 tokenLen=40
[Remote] 已发送 LoginReq, ...
```

- 子进程 stderr 已按计划转发进 Godot 日志。
- 第 2/3 次建连只出现一次"子进程已启动"，token 相同 → **缓存复用成立（C3）**。
- 退出后无残留 `MsdkLoginHelper.exe`（**A3**）；本地假服务器不回 LoginRsp，3 次后停试属预期。

**C5（缺文件）**：临时改名 `msdk/MsdkLoginHelper.exe` 后启动 → 不崩溃、不建连：

```
[MsdkLogin] 未找到 msdk 目录或 MsdkLoginHelper.exe，跳过 MSDK 登录
[Gateway] 未取到 MSDK 登录态（10000ms 超时 / 登录失败），本次不建连
```

---

## 5. 与计划的偏差（3 处，均按你先前答复/实测）

| # | 计划原文 | 实际实现 | 原因 |
|---|---|---|---|
| 1 | §5.3 "超时本次不带头" | **取不到 MSDK 就完全不建连** | 你答复"服务端强制要求 MSDK 头 → 等不到就不连" |
| 2 | 未提角色主键/OS 头 | 追加 `x-role-id = openId`、`client_os = 5` | 你答复 `x-role-id` 改 openId、`client_os` 按 5 |
| 3 | §3.2 打印结果后 `UnInstall` 即 `return` | 打印后起 3s 看守线程 `TerminateProcess` 兜底 | 实测 `MSDKLogin::UnInstall()` 后进程卡在运行时退出流程永不终止（首批测试父进程因此 10s 超时）。现由看守线程 + 父进程 `ExitGraceMs=5000` 双保险 |

另有一处观测（非缺陷）：`[MsdkLogin] 子进程已启动 pid=…` 在少数启动时序下会丢——`MainThreadDispatcher` 由 `GameInfrastructure.Init` 挂载，晚于 `InitializeSteam`，该条日志恰好落在窗口里会被丢弃。链路日志（stderr 转发 / 结束 / 头写入）不受影响，C5 那轮就正常打印了。

---

## 6. 未覆盖（需真机/需要人操作）

| 用例 | 状态 |
|---|---|
| B1–B4（真实建房邀请 / 库存定义 / 好友邀请 / 微交易授权框） | 未做：需要第二个 Steam 账号与真实购买流程。B1/B5 已在阶段 0 的 API 层覆盖 |
| C1（退出 Steam 客户端启动） | 未做：会打断本机 Steam，影响其它验证 |
| C2（主进程被强杀 → 子进程随 Job 退出） | 未做：Job 已实现，未做杀进程实测 |
| C4（缓存 20 分钟过期后重取） | 未做：需等待 20 分钟或临时改 `CacheTtl` |
| 计划 §3.5 "退出 Steam 后重跑 helper" | 未做（同上） |

---

## 7. 复现方式

```powershell
# 1. 子进程
cd F:\UEProj\GDC\GoldenCityDevelop\GoddotApp\native\MsdkLoginHelper
.\build.bat
cd ..\..\msdk; .\MsdkLoginHelper.exe          # 期望 stdout 一行 MSDK_RESULT，exit=0

# 2. 阶段0 回归
cd F:\UEProj\GDC\GoldenCityDevelop\_msdk_smoke\Smoke
dotnet build -c Release
dotnet bin\Release\net8.0\Smoke.dll fp-long  # 另开窗口同时跑 MsdkLoginHelper.exe

# 3. 打包
cd F:\UEProj\GDC\GoldenCityDevelop\BuildTools
python build_godot.py -o build --config Shipping
python build_godot.py -o copy_steam_api64 --config Shipping
```

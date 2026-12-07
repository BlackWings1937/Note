# 12.1 Steam 游戏内覆盖与网页拉起

> 一句话定位：通过 `SteamFriends()->ActivateGameOverlayToWebPage()` 在游戏内覆盖层打开 Steam 库存、市场或交易记录页面，是交易行最轻量、复用度最高的平台交互。

## 背景

交易行需要让玩家完成三类 Steam 侧操作：

1. 查看并上架自己的 Steam 库存物品；
2. 查看 Steam 市场；
3. 查看交易记录。

如果让玩家切回桌面、打开浏览器，再手动进入 Steam 社区，体验会被打断且容易走错页面。Steam 提供的游戏内覆盖（Overlay）可以在游戏画面上直接浮出内置浏览器，因此项目选择用它承接这些跳转。

UE 侧只做一件事：把配置好的 URL 交给 Steam SDK。真正的网页内容、登录态、库存列表都由 Steam 客户端负责，游戏不需要嵌入 WebView，也不需要处理 Steam 账号密码。

## 核心原理

### 调用链

```mermaid
sequenceDiagram
    participant UI as Lua UI 按钮
    participant Binding as USteamMarketLuaBinding
    participant Friends as ISteamFriends
    participant Overlay as Steam Overlay

    UI->>Binding: OpenSteamOverlayToWebPage(url)
    Binding->>Binding: 检查 SteamFriends() 是否可用
    Binding->>Binding: 检查 URL 非空
    Binding->>Friends: ActivateGameOverlayToWebPage(UTF8(url))
    Friends->>Overlay: 在游戏内打开网页
    Binding-->>UI: true / false
```

### 关键点

- **接口归属**：拉起覆盖层使用 `SteamFriends()`，不是 `SteamUser()` 或 `SteamUtils()`。
- **编码要求**：Steam API 接收 `const char*`，UE 的 `FString` 必须先 `TCHAR_TO_UTF8`。
- **返回 `bool`**：Steam 接口本身没有返回值，封装层根据“接口是否可用 + URL 是否合法”返回成功与否，供 Lua 做降级提示。
- **强依赖运行环境**：Steam SDK 必须初始化成功，且 Steam 客户端进程存在。

## 协议与实现

### 页面 URL 配置

项目在 Lua 侧集中配置三个常用页面：

```lua
-- ============================================================
-- Steam 页面 URL 配置
-- （4220280 为当前测试游戏 AppID，正式项目需替换）
-- ============================================================
local SELL_INVENTORY_URL = "https://steamcommunity.com/my/inventory/#4220280"
local TRADE_HISTORY_URL  = "https://steamcommunity.com/my/tradehistory/#4220280"
local STEAM_MARKET_URL   = "https://steamcommunity.com/market/search?appid=4220280"
```

| 常量 | 页面 | 用途 |
|:-----|:-----|:-----|
| `SELL_INVENTORY_URL` | 我的库存 | 选择并上架库存物品 |
| `TRADE_HISTORY_URL` | 交易记录 | 查看历史交易 |
| `STEAM_MARKET_URL` | Steam 市场 | 浏览该 AppID 的市场商品 |

URL 中的 AppID 有两处不同写法：

- 库存与交易记录用锚点 `#4220280`；
- 市场搜索用查询参数 `?appid=4220280`。

迁移到其它项目时两处都要改，不能只替换其中一处。

### C++ 封装

```cpp
bool USteamMarketLuaBinding::OpenSteamOverlayToWebPage(const FString& Url)
{
    // 1. 获取 SteamFriends 接口
    ISteamFriends* SteamFriendsPtr = SteamFriends();
    if (!SteamFriendsPtr)
    {
        UE_LOG(LogNetwork, Warning,
            TEXT("OpenSteamOverlayToWebPage: SteamFriends() unavailable, Steam may not be initialized"));
        return false;
    }

    // 2. 校验 URL
    if (Url.IsEmpty())
    {
        UE_LOG(LogNetwork, Warning,
            TEXT("OpenSteamOverlayToWebPage: URL is empty"));
        return false;
    }

    // 3. 拉起覆盖层，Steam 需要 UTF-8 C 字符串
    UE_LOG(LogNetwork, Log,
        TEXT("OpenSteamOverlayToWebPage: Opening overlay -> %s"), *Url);
    SteamFriendsPtr->ActivateGameOverlayToWebPage(TCHAR_TO_UTF8(*Url));
    return true;
}
```

实现细节说明：

| 行 | 作用 | 为什么要这样做 |
|:---|:-----|:---------------|
| `SteamFriends()` | 取 Steam Friends 接口单例 | 未初始化时返回空，必须判空 |
| `Url.IsEmpty()` | 拒绝空串 | 避免把空地址传给 Steam |
| `TCHAR_TO_UTF8(*Url)` | FString → UTF-8 | Steam API 只接受 UTF-8 `const char*` |
| `return true` | 表示调用已发出 | 不代表网页一定成功显示，见“注意事项” |

该方法需要通过 `UFUNCTION(BlueprintCallable)` 暴露，UnLua 才能以 `UE.USteamMarketLuaBinding.OpenSteamOverlayToWebPage(url)` 的形式调用。

### Lua 调用

```lua
function M:OnBtnSellClicked()
    local bSuccess = UE.USteamMarketLuaBinding.OpenSteamOverlayToWebPage(SELL_INVENTORY_URL)

    if not bSuccess then
        _GDC.Logger.LogWarning("UI_Trade", "未能拉起Steam覆盖层，请检查Steam客户端是否运行")
        -- 可追加游戏内 FloatTip 提示
    end
end
```

调用侧的职责：

- 传递配置好的 URL，不在按钮回调里拼字符串；
- 处理 `false` 分支，给出可理解的提示；
- 不阻塞等待网页结果，Steam 覆盖层是异步的，游戏不会收到“玩家是否完成上架”的回调。

### 与交易行的关系

交易行主面板上的「库存 / 市场 / 交易记录」按钮都复用这一接口：

- 上架流程：游戏内发起 `Equip` 后，引导玩家前往 Steam 库存确认；
- 查看市场：直接打开 `STEAM_MARKET_URL`；
- 交易记录：打开 `TRADE_HISTORY_URL`。

Steam 市场的完整交易协议与待对齐项见 [12.2](02-Steam交易市场接入.md)。

## 踩坑排查

| 现象 | 原因 | 处理 |
|:-----|:-----|:-----|
| 编辑器里点击无反应 | 未在 Steam 环境启动，`SteamFriends()` 为空 | 用 Steam 客户端启动，或接受编辑器内返回 `false` |
| 返回 `true` 但没有网页 | 玩家在 Steam 设置中关闭了游戏内覆盖 | 提示玩家开启「在游戏中启用 Steam 界面」 |
| 打开的是错误游戏页面 | URL 中 AppID 未替换 | 同时检查 `#4220280` 与 `?appid=4220280` |
| 网页打不开/空白 | Steam 客户端未登录或网络异常 | 让玩家确认 Steam 登录状态 |
| 中文路径/参数异常 | 未做 UTF-8 转换 | 确认使用 `TCHAR_TO_UTF8` |
| 打包后失效 | 绑定类未导出或模块未加载 | 检查 `UFUNCTION` 暴露与模块依赖 |

### 两个常见误区

1. **“返回 true 就代表页面已展示”**：不对。`true` 只代表 Steam 接口被成功调用。覆盖层是否出现还取决于 Steam 客户端状态与玩家设置。
2. **“编辑器里能用就代表打包能用”**：不对。编辑器可能通过特定启动参数接入 Steam，打包环境仍需验证 Steam AppID、SDK 初始化与覆盖层设置。

## 检查清单

- [ ] `USteamMarketLuaBinding` 已通过 `UFUNCTION(BlueprintCallable)` 暴露。
- [ ] 调用前判空 `SteamFriends()`，URL 非空。
- [ ] URL 经 `TCHAR_TO_UTF8` 传给 Steam。
- [ ] 三个页面 URL 集中配置，AppID 与当前项目一致。
- [ ] Lua 侧处理 `false` 分支并给出提示。
- [ ] 打包环境验证过覆盖层可正常打开。
- [ ] 文档/提示中告知玩家需开启 Steam 游戏内界面。
- [ ] 不把“打开覆盖层”当作交易成功的判据，最终状态仍以服务端协议为准。

## 相关章节

- [12.2 Steam 交易市场接入](02-Steam交易市场接入.md)：库存、上架、取回与邮件链路。
- [12.3 Steam 断线重连与保活](03-Steam断线重连与保活.md)：Steam 客户端不可用时的会话策略。
- [7.1 网络架构总览](../07-网络与通信/01-网络架构总览.md)：Steam 票据如何进入 WebSocket 认证。

## 来源

- `Projs/GoldenCity/doc/Steam/Steam游戏内覆盖与网页拉起指南.md`：背景知识、常用 Steam 页面地址配置、C++ 实现与代码说明、Lua 调用示例、注意事项。

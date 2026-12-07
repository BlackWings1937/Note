在 Steam 上为你的游戏制作和售卖 DLC（Downloadable Content，可下载内容）是一个系统性的工程，不仅涉及技术对接，还包含商店配置、商业包装和营销策略。

为了让你的 DLC 顺利上线并获得良好的销量，你需要处理以下几个核心板块的内容：

### 一、 商业策划与内容定位
在动手做配置之前，先明确 DLC 的属性，这会影响你后续的所有技术决策：
1. **DLC 的类型**：
   * **实体内容扩展**（如新关卡、新剧情、高清材质包）：需要玩家额外下载文件。
   * **纯解锁凭证**（如新角色、额外模式、内购道具包）：相关资源已通过本体更新发给所有玩家，购买 DLC 仅仅是买一个“解锁钥匙”。
   * **非游戏内资产**（如电子艺术集、壁纸等）：直接存放在游戏目录的特定文件夹中。
   * *注意：Steam 目前已将“游戏原声带（Soundtrack）”独立为一种特殊的 AppID，不再强制作为 DLC 发售，这样玩家无需下载本体也能购买和收听原声音乐。*
2. **定价与发售时机**：
   * **避免引起反感的“首发日(Day 1) DLC”**：玩家通常会认为这是从完整游戏中恶意剥离的内容。最好在游戏发售一段时间后，作为游戏生命周期的延续来推出。
   * **合理定价**：DLC 定价应与本体价格和内容量成比例。

### 二、 Steamworks 后台与技术集成
这是最核心的实操环节。你需要在 Steamworks 后台完成以下配置并在代码中集成：
1. **创建 DLC AppID**：
   * 在基础游戏（Base Game）的 Steamworks 页面，进入“关联的程序与 DLC”选项，新建一个 DLC AppID。
2. **配置内容库（Depot）**：
   * **如果包含新文件**：在本体的 SteamPipe 设置中，为该 DLC 添加专属的 Depot。这样只有购买了 DLC 的玩家才会下载这部分庞大的文件。
   * **如果不包含新文件（仅作鉴权）**：无需创建专属 Depot，直接跳过此步。
3. **游戏内代码鉴权（Steamworks API 集成）**：
   * 在你的游戏代码中调用 Steam API。最常用的函数是 `SteamApps.BIsSubscribedApp(dlcAppID)` 或 `SteamApps.BIsDlcInstalled(dlcAppID)`，用来判断当前玩家是否拥有并安装了该 DLC。
   * **动态解锁**：建议监听 `DlcInstalled_t` 回调。这样如果玩家在游戏运行期间切出画面购买了 DLC，游戏内可以实时解锁内容，无需玩家重启游戏。

### 三、 商店页面与视觉资产准备
DLC 在 Steam 上拥有独立的商店页面，需要像准备一款新游戏一样准备它的展示面：
1. **商店素材清单**：
   * **宣传图（Capsules）**：包括主宣传图、小型宣传图、页眉等。设计上应与本体有关联，但有明显的“DLC”标识或副标题。
   * **游戏截图与预告片**：展示 DLC 的新增内容（至少 5 张截图）。
   * **详细描述**：明确告诉玩家这个 DLC 包含什么内容，需要本体进度推进到哪里才能体验。
2. **本地化支持**：DLC 商店页面的语言支持最好与本体保持一致，以照顾全球已购买本体的玩家。
3. **提交审核**：与本体一样，DLC 的商店页面和构建版本（Build）都需要提交给 Steam 官方审核。**务必预留 3-5 个工作日的审核时间**。

### 四、 销售与打包策略（最大化收益）
巧妙运用 Steam 的打包功能可以显著提升 DLC 的销量：
1. **创建捆绑包（Bundles）**：
   * **“补齐系列”（Complete The Set）捆绑包**：强烈建议将【本体 + DLC】做成这种捆绑包。对于老玩家，他们买 DLC 时可以享受额外的捆绑包折扣（比如额外 -10%）；对于新玩家，这可以直接促成豪华版的销售。
2. **配合本体打折（Visibility）**：
   * 发售 DLC 的首发周，建议**本体也同步开启折扣**。DLC 发布会为你带来一波额外的 Steam 商店曝光，打折的本体可以转化那些被 DLC 吸引来的新玩家。
3. **发布 Steam 社区公告**：通过 Steam 的“活动与通知”系统发布 DLC 上线新闻，所有关注游戏或将游戏加入愿望单的玩家都会收到推送。

### 五、 游戏内引导体验（UX）
1. **主菜单引流**：在游戏主菜单加入醒目的“额外内容”或“DLC”按钮。
2. **内嵌商店跳转**：如果玩家点击了未解锁的 DLC 内容，可以使用 API `SteamFriends.ActivateGameOverlayToStore(dlcAppID, ...)` 直接在游戏内呼出 Steam 商店的覆盖层（Overlay），让玩家实现“一键购买”而不需要退出游戏。

**总结开发流程清单：**
1. 规划内容与形式 -> 2. 申请 DLC AppID -> 3. 准备美术素材并建设 DLC 商店页面 -> 4. 编写代码接入 Steamworks 验证 -> 5. (如需) 上传 DLC Depot 文件 -> 6. 提交页面和包体审核 -> 7. 配置捆绑包(Bundle) -> 8. 定价并发布。


# 实际项目实践

## Steam客户端控制台

Steam 客户端控制台可以模拟用户在Steam 上购买和取消购买DLC相关操作

1. 如何打开Steam控制台

> 1. 按键盘上的 **Win + R** 组合键，打开 Windows 的“运行”对话框。
> 2. 在输入框中键入以下命令： **steam://open/console**

2. 如何模拟购买Steam DLC

> 购买DLC: **enable_license 1893961**
> 注销购买DLC: **disable_license 1893961**
> 检查用户是否拥有DLC: ** licenses_for_app 5489690 **

1893961: PackageID
5489690: DLCID

Package和dlc是什么关系呢？


## SteamSDK如何监听DLC购买

1. 判断DLC权限变更和DLC安装完成的回调

```C#
if (SteamClient.IsValid)
{
	SteamApps.OnDlcInstalled += OnSteamDlcInstalled;
	SteamUser.OnLicensesUpdated += OnSteamLicensesUpdated
}

private void OnSteamDlcInstalled(AppId appId)
private void OnSteamLicensesUpdated()
```

2. 本地通过steamSDK判断DLC是否安装完成是否购买

```C#
 SteamApps.IsSubscribedToApp(appId) || SteamApps.IsDlcInstalled(appId);
```
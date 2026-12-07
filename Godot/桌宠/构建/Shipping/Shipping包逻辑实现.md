这是关于 shipping 包判定链路的问题。我把相关的判定逻辑和配置源头都查清楚——包括 `custom_features`、`run_mode`、`AppRunMode` 门面之间的关系。
查清楚了。目前"是不是 shipping 包"由**两层机制**决定，权威源是导出 preset 的 feature，另有一个 config 覆盖层。下面把判定链和依赖的文件/值列全。

## 判定链（优先级）

```mermaid
flowchart TD
    A["用哪个 export preset 导出?"] -->|Win64Release| B["包内带 'shipping' feature<br/>OS.HasFeature('shipping')=true"]
    A -->|Win64Debug / 编辑器直接跑| C["无 shipping feature<br/>OS.HasFeature('shipping')=false"]
    B --> D{config.json run_mode 有值?}
    C --> D
    D -->|留空 ''| E["不覆盖 → 以 feature 为准"]
    D -->|'shipping'| F["强制 IsShipping=true"]
    D -->|'debug'| G["强制 IsShipping=false"]
    E --> H["AppRunMode.IsShipping 最终值"]
    F --> H
    G --> H
```

核心判定代码：

```25:35:scripts/Config/AppRunMode.cs
        // 1) 权威来源：shipping 导出包带 "shipping" feature
        bool featureShipping = OS.HasFeature("shipping");
        bool shipping = featureShipping;

        // 2) 本地联调覆盖：config.json run_mode = "shipping" / "debug"（留空=不覆盖）
        string mode = cfg?.RunMode?.Trim();
        if (!string.IsNullOrEmpty(mode))
        {
            shipping = mode.Equals("shipping", System.StringComparison.OrdinalIgnoreCase);
        }
        IsShipping = shipping;
```

## 依赖的文件 / 值

| 层级 | 文件 | 值 | 作用 |
|---|---|---|---|
| **权威源** | `export_presets.cfg` | `[preset.1] Win64Release` 的 `custom_features="shipping"` | 导出时把 `shipping` 编进包 → 运行时 `OS.HasFeature("shipping")=true` |
| （对照）| `export_presets.cfg` | `[preset.0] Win64Debug` 的 `custom_features=""` | 不带 feature → 非 shipping |
| （编辑器）| `project.godot` | `config/features=("4.7","C#")` | 不含 shipping，所以编辑器里跑一定是非 shipping |
| **覆盖层** | `config.json` | `run_mode`（`""` / `"shipping"` / `"debug"`） | 非空则覆盖 feature 判定；留空则不覆盖 |
| **合成/消费** | `AppRunMode.cs` | `AppRunMode.Init(cfg)` → `IsShipping` | 由 `GameInfrastructure` 在配置加载后调用 |

**所以最直接的答案：出的是不是 shipping 包，取决于你导出时选 `Win64Release`（带 `custom_features="shipping"`）还是 `Win64Debug`。** `config.json` 的 `run_mode` 只是给"不重新导出就想联调另一套流程"用的覆盖开关。

## 当前实际状态

```7:7:config.json
  "run_mode": ""
```

`run_mode` 留空 → 覆盖层不生效 → **完全由导出 preset 决定**：
- `Win64Release` 导出 → shipping 包
- `Win64Debug` 导出 / 编辑器里跑 → 非 shipping

## ⚠️ 一个必须知道的割裂点

判定 shipping 的代码其实有**两套读法，并不统一**：

1. **`AppRunMode.IsShipping`**（走 feature + config 覆盖）——被 `LoginGameMode`（直登/重连/拉 UE/Debug 面板）、`RemoteReconnectManager` 消费。
2. **裸 `OS.HasFeature("shipping")`**（只看 feature，**无视 config 覆盖**）——被 `GameRoot.cs` 的 Steam 逻辑消费：

```72:74:scripts/GameRoot.cs
		// Shipping 下 Steam 不可用属致命错误：无法取得真实账号直登，提示并退出。
		if (!steamOk && OS.HasFeature("shipping"))
		{
```

```236:238:scripts/GameRoot.cs
			// Shipping：非 Steam 启动则请求重启（需发布时移除 steam_appid.txt）。
			if (OS.HasFeature("shipping"))
			{
```

后果：如果你在编辑器里用 `config.json` 设 `run_mode="shipping"` 联调，`AppRunMode.IsShipping` 会变 true（登录走直登），但 `GameRoot` 里那两处 `OS.HasFeature("shipping")` 仍是 false（Steam 致命退出 / RestartAppIfNecessary 都不会按 shipping 走）。反之在真 shipping 包里把 `run_mode="debug"` 降级，`GameRoot` 的 Steam 逻辑仍按 shipping 执行。**登录流程和 Steam 流程会不一致。**

如果你希望 `config.json` 的覆盖对 Steam 逻辑同样生效，应把 `GameRoot` 里这几处 `OS.HasFeature("shipping")` 统一改成 `AppRunMode.IsShipping`（ask 模式我只能建议，切 craft 模式可改）。

---

补充避免混淆：`config.json` 里还有个 `debug_mode`（当前 `true`）是**另一个独立开关**——它只控制"是否主动拉起 UE"，和 shipping 判定无关，别混为一谈。

需要我帮你把 `GameRoot` 的 Steam 判定统一到 `AppRunMode.IsShipping` 吗？还是先保持现状？
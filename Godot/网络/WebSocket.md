## URL

**Uri** 是.Net标准库 **System** 命名空间下的普通类。

用来判断字符串是不是标准的格式合法ws://或者wss://连接  **(System.Uri 内置标准解析器 URI规范（RFC3986）)** 比强行硬解编码更合适

案例代码:

```C#

if(Uri.TryCreate(testUrl,UriKind.Absolute,out var resultUri)){
    string str = resultUri.Scheme
    var a = Uri.UriSchemeWs; // "ws"
    var b = Uri.UriSchemeWss; // "wss"
}

```

**Uri.TryCreate** 方法不会抛异常，用来解析字符串是否能创建合法uri对象。返回false则表示创建失败uri字符串有问题
其中:
* **new Uri**格式非法会抛出**UriFormatException**
* **UriKind.Absolute** 要求传入字符串一定是绝对字符串，有协议头和完整主机结构，比如:**wss://127.0.0.1:8080**

这个设计主要应对于**Prerelease.ini**中的手动配置，防御配置字符串异常


**uriInstance.Scheme** 子弟哦那个把协议转为小写的字段，比如配置 **WSS -这里返回-> wss**


**Uri静态字段**

*    var a = Uri.UriSchemeWs; //->"ws"
*    var b = Uri.UriSchemeWss; //-> "wss"

早期并没有这两个字段，他们来自于（.NET Core/.NET 5+） 炼金-godot项目目前是net8.0
还有一些如下

* UriSchemeHttp
* UriSchemeHttps
* UriSchemeFtp




## Original

Analyzed LaunchConfig.cs:L1-350
Ran search LaunchConfig.Uri usages · Exited with code 1
Analyzed LaunchConfig.cs:L350-358
Ran check csproj target framework

先做一个小澄清：你在 [LaunchConfig.cs](file:///e:/glodenPre/GoldenCityDevelop/GoddotApp/scripts/Config/LaunchConfig.cs#L233-L234) 中看到的 `Uri`，**并不是 `LaunchConfig` 内部定义的静态类**，而是 .NET 标准库 `System` 命名空间下的 **`System.Uri`**（由文件第 2 行的 `using System;` 引入）。

而且 `System.Uri` 本身是**普通类（可实例化）**，不是 `static class`；只是这里调用了它的静态方法 `TryCreate` 和静态只读字段 `UriSchemeWs` / `UriSchemeWss`，所以看起来像静态工具类。

---

### 1. 它在 `LaunchConfig` 中的作用

在 [ParseOptionalWsUrl](file:///e:/glodenPre/GoldenCityDevelop/GoddotApp/scripts/Config/LaunchConfig.cs#L228-L240) 方法中，`Uri` 用于校验 `prerelease.ini` 里 `[server]` 段的可选备用地址（`fallbackUrl1` 和 `fallbackUrl2`）：

- 判断配置的字符串是不是一个**格式合法的绝对 WebSocket 地址**（`ws://` 或 `wss://`）。
- 合法则保留该地址，供 [GetFallbackLoginUrls](file:///e:/glodenPre/GoldenCityDevelop/GoddotApp/scripts/Config/LaunchConfig.cs#L138-L145) 返回；
- 非法（格式错误、缺少协议头、或是 `http://` 等其他协议）则打印错误日志并静默跳过（返回 `""`）。

---

### 2. 使用到的方法和成员解析

```csharp
if (Uri.TryCreate(val, UriKind.Absolute, out var uri) &&
    (uri.Scheme == Uri.UriSchemeWs || uri.Scheme == Uri.UriSchemeWss))
```

1. **`Uri.TryCreate(string? uriString, UriKind uriKind, out Uri? result)`**
   - **作用**：尝试按指定规则解析字符串并生成 `Uri` 实例。解析成功返回 `true` 并通过 `out var uri` 输出对象；失败返回 `false`。
   - **为什么不用 `new Uri(val)`**：`new Uri(...)` 遇到非法格式会直接抛出 `UriFormatException`，而 `TryCreate` 是无异常的尝试解析，更适合做外部配置的输入校验。
   - **`UriKind.Absolute`**：强制要求输入必须是**绝对 URI**（必须带协议头和完整主机结构）。像 `"127.0.0.1:8080"` 或 `"/ws"` 这类没有 scheme 的字符串会直接判定为失败。

2. **`uri.Scheme`**
   - **作用**：获取解析后的协议名称（不带 `://`）。
   - **特性**：`System.Uri` 会自动将 `Scheme` 规范化为**小写**。也就是说即使配置文件不小心写了 `WSS://example.com`，`uri.Scheme` 依然是 `"wss"`，不会误判。

3. **`Uri.UriSchemeWs` 与 `Uri.UriSchemeWss`**
   - **作用**：`System.Uri` 提供的静态只读字符串常量，值分别是 `"ws"` 和 `"wss"`。
   - **目的**：避免代码里手写 `"ws"` / `"wss"` 魔术字符串，减少拼写错误。

---

### 3. 相关背景知识

- **为什么不直接用 `val.StartsWith("ws://")` 或手写正则？**
  `StartsWith` 只能检查前缀，无法验证后面的 host、端口号范围（0–65535）、IPv6 方括号语法或非法空白/控制字符；而 `System.Uri` 内置了符合 URI 规范（RFC 3986）的解析器，校验更严谨且零额外维护成本。
- **与本项目 .NET 版本的关系**
  早期 .NET Framework 中 `Uri` 只内置了 `UriSchemeHttp`、`UriSchemeHttps`、`UriSchemeFtp` 等常量，并没有 `UriSchemeWs` / `UriSchemeWss`；它们是在现代 .NET（.NET Core / .NET 5+）中补齐的。本项目使用的是 `net8.0`（Android 为 `net9.0`），因此可以直接使用。
- **设计策略差异（Fail-fast vs 静默跳过）**
  在 `LaunchConfig` 中，主服务器 `url`/`name` 和 `steamAppID` 采用 **fail-fast**（解析失败直接报错阻止启动，防止预发布包误连正式服）；而 `fallbackUrl1`/`fallbackUrl2` 是**可选备用直连地址**，因此这里用 `Uri.TryCreate` 做防御性校验，不合法时只打日志并忽略，不影响主流程启动。
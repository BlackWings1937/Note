# MCP

## 要求

1. UE 使用5.8以上引擎


## 配置插件

1. Unreal MCP
2. All Toolsets (mcp 依赖的工具插件包)


## mcp插件配置

编辑器配置MCP
>
编辑 -> 编辑器偏好设置 -> 通用 -> Model Context Protocol -> 自动开启服务器
>

UE中控制台常用的mcp命令
>
1. 在项目中生成claude mcp配置命令 
ModelContextProtocol.GenerateClientConfig ClaudeCode
2. 启动mcp服务器命令
ModelContextProtocol.StartServer
>

在claudecli 项目目录配置mcp 服务器
>
1. claude mcp add --scope project unreal-engine http://127.0.0.1:8000/mcp

2. claude 中移除已经装好的mcp命令
claude mcp remove unreal-engine

>


## 坑

1. 插件套依赖: GameFeatureData的资产条目
    > 如何添加和检查：
    编辑（Edit） -> 项目设置
    游戏（Game） -> 资产管理器（Asset Manager）
    要扫描的主要资产类型（Primary Asset Types to Scan）-> GameFeatureData
    >
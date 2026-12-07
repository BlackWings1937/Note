```mermaid
sequenceDiagram
    participant P as 玩家/托盘
    participant G as Godot 代理
    participant U as UE (编辑器或打包)
    participant S as 服务器(21.200.250.13:8080)

    Note over G: 启动即建本地 Fleck Server @127.0.0.1:8181
    alt 正常模式
        P->>G: 启动
        G->>G: Debug模式启动
        G->>G: 从Debug面板获取用户手填的:SteamName,SteamID,服务器URL,SteamID设置为连服务器的WebSocketHeader
        G->>S: 连接服务器
        G->>S: 登录服务器LoginReq
        G->>U: Process.Start(UE.exe)
    else Debug模式(开发)
        Note over U: 开发者从UE编辑器手动启动
    end
    U->>G: UE连接Godot本地WebSocket服务器
    U->>G: LoginReq(7月版本暂时保留LoginReq作为获取单局信息的请求后续拆到独立协议里)
    G->>S: [PROXY盲转发] 每帧原样透传
    S->>G: LoginRsp/各类包
    G->>U: [PROXY盲转发] 原样透传

    P->>G: 隐藏游戏
    G->>U: Process.Kill 或 等待编辑器关闭
    U--xG: 本地WS断开(双重判定:进程Exited+WS Close)
    G->>G: 切 STANDALONE_MODE, 保持与S的连接
    loop 保活
        G->>S: 心跳逻辑从UE挪到Godot 每5s发 HeartbeatReq [3,4,0]+payload
        S->>G: 各类下行包
        G->>G: 按ProtocolType过滤:白名单(Score/Mail等)解析,其余丢弃
        G->>P: 桌宠气泡
    end

    P->>G: 恢复游戏
    G->>U: (正常模式)Process.Start / (Debug)提示手动启动
    U->>G: 重新握手连本地端口
    G->>G: 切回 PROXY_MODE
    U->>G: LoginReq(全量登录)
    G->>S: [PROXY盲转发]
    S->>G: LoginRsp全量
    G->>U: 透传, UE重建场景
```

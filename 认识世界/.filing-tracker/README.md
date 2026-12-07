# Filing Tracker (港股 & 美股公告每日跟踪工具)

本地 Python 工具，每日定时检查或按历史区间回溯拉取目标上市公司公告（含财报），支持严格去重、按规则分类并生成 Markdown 摘要归档到笔记仓库。

## 配置文件
- 配置文件：[config.yaml](config.yaml)
- 摘要输出：`../公告摘要/`
- 原始报表归档：`../<公司目录>/原始报表/`
- 去重状态库：`state.db`（SQLite）

## 常用命令

在 `.filing-tracker` 目录下执行：

```powershell
# 1. 每日增量检查（上市公司 + 政府宏观/财政全部检查，默认回溯 3 天，无新增跳过）
.\.venv\Scripts\python.exe -m src.main daily

# 2. 仅检查政府端或仅检查上市公司
.\.venv\Scripts\python.exe -m src.main daily --scope gov
.\.venv\Scripts\python.exe -m src.main daily --scope companies

# 3. 演习模式（不写库、不下载、不生成摘要）
.\.venv\Scripts\python.exe -m src.main daily --dry-run

# 4. 历史区间回溯（支持 --scope all/companies/gov，自动与已拉取记录去重）
.\.venv\Scripts\python.exe -m src.main backfill --start-date 2026-10-01 --end-date 2026-11-29
.\.venv\Scripts\python.exe -m src.main backfill --scope gov --start-date 2026-09-01 --end-date 2026-11-29

# 5. 指定部分标的/部委栏目回溯
.\.venv\Scripts\python.exe -m src.main backfill --start-date 2026-01-01 --end-date 2026-11-29 --companies 00700,GOOGL
.\.venv\Scripts\python.exe -m src.main backfill --scope gov --start-date 2026-10-01 --end-date 2026-11-29 --targets STATS_ZXFB,MOF_GKS

# 6. 查看入库统计与最近执行记录
.\.venv\Scripts\python.exe -m src.main status
```

> 说明：人社部官网（`mohrss.gov.cn`）目前启用了前端反爬校验（`EO_Bot_Ssid`），本工具遵循规范不做反爬绕过，因此默认仅接入可直连的国家统计局、财政部与国家医保局。

## Windows 定时任务

- 注册每日 08:30 自动检查任务（支持错过开机时自动补跑）：
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_task.ps1
  ```
- 手工立即触发一次定时任务脚本：
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\run_daily.ps1
  ```

# Cron 任务中断问题反思与优化报告

## 问题描述

**时间**: 2026-11-12 08:35-08:44
**现象**: 当日定时任务未推送报告，所有任务状态显示：
```
error: Gateway shutdown (final-cleanup) killed the job's tool subprocess before the run finished.
```

## 根因分析

1. **直接原因**: Gateway 在 08:44:49 异常退出，systemd 自动重启
2. **退出原因**: 飞书 websocket 收到 `ConnectionClosedOK (1000)`，Gateway 将其视为异常并退出
3. **关键问题**: Hermes 内置 cron 任务作为 Gateway 的子进程运行，Gateway 退出时强制 kill 所有子进程
4. **结果**: 正在运行的报告生成任务被中断，报告未完成，自然无法推送

## 优化措施

### 1. 失败重试机制（方案D）

新增 `scripts/cron_retry_wrapper.py`:
- 最大重试 3 次
- 支持重试间隔、超时控制
- 任务锁防止重复运行
- 结果持久化到 `~/.hermes/cron/results/`

新增 wrapper 脚本:
- `~/.hermes/scripts/daily_evening_pipeline_with_retry.sh`
- `~/.hermes/scripts/morning_brief_with_retry.sh`
- `~/.hermes/scripts/etf_report_with_retry.sh`

### 2. 独立运行 cron 任务（方案A）

新增 systemd timer 服务，使 cron 任务独立于 Gateway 运行：
- `hermes-evening-pipeline.timer` - 工作日 15:30 盘后报告
- `hermes-morning-brief.timer` - 工作日 08:15 盘前简报
- `hermes-etf-daily.timer` - 工作日 08:00 ETF日报

### 3. 修复盘前简报推送

移除 `.gitignore` 中对 `docs/morning_briefs/*.html` 的忽略，使盘前简报能正常推送到 GitHub Pages。

## 验证结果

- ✅ systemd timer 可独立触发 morning-brief 服务
- ✅ 重试 wrapper 成功执行并保存结果
- ✅ 盘前简报 `2026-11-21.html` 成功推送到 Pages
- ✅ 验证 URL: https://ldw5821cn.github.io/daily_tracker_analytics/morning_briefs/2026-11-21.html

## 后续监控

1. 观察 11-23（周一）定时任务是否正常执行
2. 使用 `systemctl --user list-timers` 检查 timer 状态
3. 使用 `journalctl --user -u hermes-morning-brief.service` 查看执行日志
4. 原有 Hermes cron 任务可逐步迁移到 systemd timer，或保留作为备份

## 相关提交

- `d7a8abdd` feat: 新增 cron 任务失败重试 wrapper
- `5694aa5a` feat: 新增 systemd timer 独立运行关键 cron 任务
- `96fa1866` fix: 盘前简报改为可推送


---

## 2026-11-29 反思优化闭环（P0-P4）

### P0：推送通道精简 ✅

**问题**: cron 任务 deliver 同时配置 `origin,feishu`，`origin` 指向微信，微信限流/认证失败会拖垮任务。

**措施**:
- 将 20 个 active cron 任务全部改为 `deliver: feishu`
- 移除微信作为 cron 推送目标，改为 GitHub Pages 作为内容 fallback

**结果**: `hermes cron list` 全部任务 `Deliver: feishu`，无 `origin` 残留。

### P1：多数据源 fallback 链（股价数据） ✅

**问题**: `A_SHARE_FALLBACK` 已配置 `futu`，但 `futu_loader.py` 未注册到 `LOADER_REGISTRY`。

**根因**: `futu_loader.py` 使用 `from multi_agent.core.data_loader_registry import register_loader`，而 `auto_discover_data_sources()` 使用 `from core.data_loader_registry import ...`，Python 把二者视为不同模块，装饰器注册到错误的 registry 对象。

**措施**:
- 在 `data_loader_registry.py` 的 `_auto_discover_data_sources()` 中通过 `sys.modules.setdefault` 统一模块别名
- 优化 `FutuLoader.is_available()`，增加 OpenD 端口探测实现快速失败（~0.07s）

**结果**: `futu in registry = True`，A股股价 fallback 链为 `futu -> tickflow -> tencent -> mootdx -> akshare -> local`。

**提交**: `d7ced197`

### P2：持仓自动同步机制 ✅

**问题**: 持仓页面 `docs/portfolio.html` 依赖手动更新截图和 JSON。

**措施**:
- 新增 `scripts/sync_portfolio_from_local.py`
- 读取本地 `multi_agent/high_dividend_portfolio.json`
- 用腾讯实时行情刷新价格、市值、盈亏、权重
- 生成 `docs/portfolio.html` 并支持 `--push`
- 在盘前简报 wrapper 中先执行同步（失败不阻塞简报）

**结果**: 持仓页面可自动从本地配置同步，不再需要手动改 HTML。

**提交**: `78dfab58`

### P3：信号质量提升（数据驱动，无硬编码） ✅

**问题**: 系统预测准确率波动大（23%-92%，最新 12.57%），缺少模型集成和 reflection 闭环。

**措施**:
- 新增 `multi_agent/scripts/generate_advanced_features.py`
- 每日盘后自动生成：游资追踪、Bull-Bear 辩论、解禁监控三个新模块的特征输出
- 特征保存到 `multi_agent/data/features/advanced_features_YYYYMMDD.json`
- 集成到盘后 pipeline `daily_evening_pipeline.sh`

**设计原则**: 不直接修改核心预测逻辑，而是扩展特征维度 + 积累真实标签，让 `parameter_optimizer` 自动学习权重和阈值。避免硬编码门控。

**提交**: 待本次合并

### P4：完善监控告警体系 ✅

**问题**: 缺少统一的 cron/数据/准确率/Gateway 监控。

**措施**:
- 新增 `scripts/system_health_monitor.py`
  - 检查最近 N 天 cron 执行结果
  - 检查关键数据文件新鲜度
  - 检查预测准确率（<30% error，<45% warning）
  - 检查 Gateway 进程状态
  - 支持交易日判断，避免节假日误报
- 新增 `~/.hermes/scripts/system_health_monitor.sh` wrapper
- 注册 `hermes cron` 任务 `system_health_monitor`，每 2 小时运行一次，异常时飞书告警

**结果**: 系统健康监控自动运行，异常主动推送飞书。

### 新增发现：预测准确率过低

**当前状态**: `morning_validation.json` 显示整体准确率 **12.57%**（2026-11-26 预测，11-27 验证）。

**后续方向**（不硬编码）:
1. 继续扩展特征仓库：资金流向、板块轮动、宏观子因子、TickFlow
2. 增加真实收益标签积累，让 `parameter_optimizer_v4_warehouse` 自动学习
3. 引入多模型集成：Kronos + LLM + 传统技术面的投票/加权机制
4. 监控准确率趋势，跌破阈值时触发告警并启动参数重训练

### 相关提交

- `d7ced197` fix: Futu loader 注册到正确的 registry + 端口探测快速失败
- `78dfab58` sync portfolio 2026-11-29
- 本次新增：`scripts/sync_portfolio_from_local.py`, `multi_agent/scripts/generate_advanced_features.py`, `scripts/system_health_monitor.py`

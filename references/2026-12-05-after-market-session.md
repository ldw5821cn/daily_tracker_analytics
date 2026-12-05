# 2026-12-05 周六盘后补跑实录

## 背景

- 12-03（周四）、12-04（周五）为交易日，但 `daily_fast_predict.sh` 连续两日静默未触发
- 导致 `agentic_predictions` 缺失 12-03、12-04 批次（最新批次停留在 12-02）
- 17:00 evening job 正常写入 warehouse（12-03/12-04 各 167 tickers），但未跑反思链
- 12-05 为周六，A股/期货休市，无新收盘数据

## 发现的问题

### 1. morning_validation.py 的 pred_date 选择逻辑在预测断档时错位

**现象**：`MAX(pred_date) = 2026-12-02`（周三），周六运行时：
- `wd = 2`（周三）→ 走 `else` 分支：`pred_date = latest_dt - 1天 = 2026-12-01`
- 验证的是 **12-01 预测 vs 12-02 收盘**，而非期望的 **12-02 预测 vs 12-03 收盘**

**根因**：脚本设计假设「最新预测日期 = 今天」，验证「昨天」。但预测断档时，`MAX(pred_date)` 是几天前，减 1 天后得到的是「前天」，完全错位。

**修复方案**（临时）：写补丁脚本强制 `pred_date = '2026-12-02'`，`_next_trading_date_cn = lambda x: '2026-12-03'`。

**长期建议**：`morning_validation.py` 应增加 `--pred_date` 命令行参数，允许手动指定验证窗口。

### 2. daily_fast_predict.sh 连续两日静默未触发

- 12-03、12-04 的 `logs/cron_daily_agentic_*.log` 均不存在
- `ps -ef | grep daily_agentic_predictor` 无进程
- 三件套（无进程 + 无日志 + DB 无当日批次）确认静默未触发
- 但 17:00 evening job 正常跑（warehouse 有 12-03/12-04 数据）

**可能原因**：gateway cron 配置问题，或 `daily_fast_predict.sh` 的交易日判断逻辑在特定条件下失败。

### 3. 周六补跑的价值与局限

**可做**：
- 补验证 12-02 预测 vs 12-03 收盘（warehouse 有数据）
- 补跑期货模拟盘 `--daily`（取最新收盘价，snapshot_date 为运行日）
- 重新生成 Pages 并部署

**不可做**：
- 补跑 12-03/12-04 的「当日」预测（已过时，预测是对未来收盘的）
- 验证 12-03 预测 vs 12-04 收盘（12-03 预测不存在）

## 验证结果（12-02 vs 12-03）

| 维度 | 准确率 |
|------|--------|
| 总体 | 55.28% (136/246) |
| US | 58.18% |
| ETF | 65.22% |
| 个股 | 52.10% |
| 期货 | 55.10% |
| 看多 | 40.00% (16/40) |
| 看空 | 47.06% (24/51) |
| 中性 | 62.14% |
| 观望 | 61.54% |

## 关键教训

1. **预测断档时，morning_validation.py 的默认逻辑会错位**——必须检查 `pred_date` 和 `validate_date` 是否符合预期
2. **周六补跑只能验证已有预测，不能补缺失预测**——预测是对未来的，过时无法补
3. **daily_fast_predict.sh 静默未触发需三件套确认**——无进程 + 无日志 + DB 无批次
4. **warehouse 与 agentic_predictions 是独立的**——evening job 写 warehouse 但不写预测

## 文件变更

- `multi_agent/data/morning_validation.json` — 修正为 12-02 vs 12-03 验证结果
- `multi_agent/data/morning_validation_20261202_vs_20261203.json` — 备份
- `multi_agent/data/morning_validation.json.bak.20261205` — 原文件备份
- `multi_agent/data/futures_simulator.db` — 补 12-03/12-04 快照

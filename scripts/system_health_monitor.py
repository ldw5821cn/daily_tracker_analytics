#!/usr/bin/env python3
"""
系统健康监控：cron / 数据 / 预测准确率 / Gateway

用法:
  python3 scripts/system_health_monitor.py
  python3 scripts/system_health_monitor.py --alert-feishu
"""
import json
import os
import sys
import argparse
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CRON_RESULTS = Path.home() / ".hermes" / "cron" / "results"
ALERT_LOG = REPO / "logs" / "system_health_alerts.log"


def is_trading_day(date=None):
    """简单交易日判断：周一到周五，非节假日"""
    if date is None:
        date = datetime.now()
    # 周末
    if date.weekday() >= 5:
        return False
    # 简单节假日（可扩展）
    holidays = {
        "01-01", "05-01", "05-02", "05-03", "10-01", "10-02", "10-03",
        "10-04", "10-05", "10-06", "10-07",
    }
    if date.strftime("%m-%d") in holidays:
        return False
    return True


def run_cmd(cmd, timeout=30):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, r.stdout, r.stderr
    except Exception as e:
        return False, "", str(e)


def check_cron_results(days=2):
    """检查最近 N 天的 cron 执行结果"""
    alerts = []
    if not CRON_RESULTS.exists():
        return [{"level": "warning", "msg": "cron 结果目录不存在"}]

    now = datetime.now()
    cutoff = now - timedelta(days=days)

    # 按任务名分组找最新结果
    latest = {}
    for f in CRON_RESULTS.glob("*.json"):
        try:
            with open(f, "r", encoding="utf-8") as fp:
                data = json.load(fp)
            name = data.get("name", f.stem.split("_")[0])
            ts = data.get("timestamp") or data.get("start_time")
            if not ts:
                continue
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)
            if dt < cutoff:
                continue
            if name not in latest or dt > latest[name]["dt"]:
                latest[name] = {"dt": dt, "data": data, "file": f.name}
        except Exception:
            continue

    for name, info in latest.items():
        data = info["data"]
        status = data.get("status", "unknown")
        exit_code = data.get("exit_code", 0)
        if status != "success" or exit_code != 0:
            alerts.append({
                "level": "error",
                "msg": f"任务 {name} 最近执行失败 ({info['file']}): status={status}, exit_code={exit_code}",
            })
        else:
            # 超过 6 小时未执行告警
            hours = (now - info["dt"]).total_seconds() / 3600
            if hours > 6:
                alerts.append({
                    "level": "warning",
                    "msg": f"任务 {name} 超过 {hours:.1f} 小时未成功执行",
                })

    # 核心任务必须存在（仅交易日检查）
    core_tasks = ["morning_brief", "evening_pipeline", "etf_daily"]
    if is_trading_day():
        for task in core_tasks:
            if task not in latest:
                alerts.append({"level": "error", "msg": f"核心任务 {task} 最近 {days} 天无执行记录"})
    else:
        alerts.append({"level": "info", "msg": "非交易日，跳过核心任务调度检查"})

    return alerts


def check_data_freshness():
    """检查关键数据文件更新时间和完整性"""
    alerts = []
    now = datetime.now()

    checks = [
        (REPO / "multi_agent" / "data" / "warehouse.db", 24 if is_trading_day() else 72, "warehouse 数据库"),
        (REPO / "multi_agent" / "data" / "macro_report.json", 48, "宏观报告"),
        (REPO / "multi_agent" / "data" / "morning_validation.json", 24 if is_trading_day() else 72, "预测验证结果"),
        (REPO / "docs" / "portfolio.html", 24 if is_trading_day() else 72, "持仓页面"),
    ]

    for path, max_hours, name in checks:
        if not path.exists():
            alerts.append({"level": "error", "msg": f"{name} 不存在: {path}"})
            continue
        mtime = datetime.fromtimestamp(path.stat().st_mtime)
        hours = (now - mtime).total_seconds() / 3600
        if hours > max_hours:
            alerts.append({"level": "warning", "msg": f"{name} 超过 {max_hours}h 未更新 (已 {hours:.1f}h)"})

    return alerts


def check_prediction_accuracy():
    """检查最新预测准确率"""
    alerts = []
    val_path = REPO / "multi_agent" / "data" / "morning_validation.json"
    if not val_path.exists():
        return [{"level": "warning", "msg": "预测验证结果文件不存在"}]

    try:
        with open(val_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        acc = data.get("overall", {}).get("accuracy", 0)
        if acc < 30:
            alerts.append({"level": "error", "msg": f"整体预测准确率过低: {acc:.2f}%"})
        elif acc < 45:
            alerts.append({"level": "warning", "msg": f"整体预测准确率偏低: {acc:.2f}%"})
    except Exception as e:
        alerts.append({"level": "warning", "msg": f"读取预测验证失败: {e}"})

    return alerts


def check_gateway_status():
    """检查 Gateway 状态"""
    alerts = []
    ok, out, err = run_cmd(["pgrep", "-a", "-f", "hermes gateway"])
    if not out.strip():
        alerts.append({"level": "info", "msg": "Gateway 进程未运行（已切换 systemd timer，不影响核心报告）"})
    return alerts


def format_report(alerts):
    if not alerts:
        return "✅ 系统健康检查全部通过"

    lines = ["📊 系统健康检查报告", ""]
    for a in alerts:
        icon = "🔴" if a["level"] == "error" else "🟡"
        lines.append(f"{icon} [{a['level'].upper()}] {a['msg']}")
    return "\n".join(lines)


def send_feishu_alert(text):
    """通过 gateway 发送飞书告警"""
    # 尝试使用 hermes send 命令（如果配置了飞书）
    ok, out, err = run_cmd(["hermes", "send", "--platform", "feishu", "--message", text], timeout=60)
    if ok:
        return True
    # 失败则写入本地日志
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--alert-feishu", action="store_true", help="发现异常时发送飞书告警")
    parser.add_argument("--check-days", type=int, default=2, help="检查最近几天的 cron 结果")
    args = parser.parse_args()

    all_alerts = []
    all_alerts.extend(check_cron_results(days=args.check_days))
    all_alerts.extend(check_data_freshness())
    all_alerts.extend(check_prediction_accuracy())
    all_alerts.extend(check_gateway_status())

    report = format_report(all_alerts)
    print(report)

    # 记录到日志
    ALERT_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(ALERT_LOG, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now().isoformat()}]\n{report}\n{'='*50}\n")

    # 飞书告警
    if args.alert_feishu and any(a["level"] == "error" for a in all_alerts):
        if not send_feishu_alert(report):
            print("⚠️ 飞书告警发送失败，已记录到日志")

    # 有 error 则返回非 0
    return 1 if any(a["level"] == "error" for a in all_alerts) else 0


if __name__ == "__main__":
    sys.exit(main())

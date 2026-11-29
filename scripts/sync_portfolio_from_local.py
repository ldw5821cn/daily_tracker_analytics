#!/usr/bin/env python3
"""
本地实盘持仓自动同步 + 生成 portfolio.html

数据源：multi_agent/high_dividend_portfolio.json（手动维护的持仓）
行情源：腾讯实时接口 / fetch_market_data fallback
输出：docs/portfolio.html

用法：
  python3 scripts/sync_portfolio_from_local.py
  python3 scripts/sync_portfolio_from_local.py --push
"""
import json
import os
import sys
import argparse
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "multi_agent"))

from core.data_loader_registry import fetch_market_data
import requests

PORTFOLIO_PATH = REPO / "multi_agent" / "high_dividend_portfolio.json"
OUTPUT_PATH = REPO / "docs" / "portfolio.html"


def load_portfolio():
    with open(PORTFOLIO_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_portfolio(data):
    with open(PORTFOLIO_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def fetch_tencent_realtime(codes):
    """批量获取腾讯实时行情。codes: ['000001.SZ', '600011.SH']"""
    # 转换为腾讯格式
    tq_map = {}
    for code in codes:
        pure = code.split(".")[0]
        if code.endswith(".SZ"):
            tq = f"sz{pure}"
        elif code.endswith(".SH"):
            tq = f"sh{pure}"
        else:
            tq = f"sh{pure}" if pure.startswith(("6", "5", "11", "88")) else f"sz{pure}"
        tq_map[tq] = code

    url = "http://qt.gtimg.cn/q=" + ",".join(tq_map.keys())
    try:
        r = requests.get(url, timeout=10)
        r.encoding = "gbk"
    except Exception as e:
        print(f"腾讯行情请求失败: {e}")
        return {}

    results = {}
    for line in r.text.strip().split(";"):
        line = line.strip()
        if not line or "~" not in line:
            continue
        parts = line.split("~")
        if len(parts) < 45:
            continue
        tq = parts[2]
        orig_code = tq_map.get(tq)
        if not orig_code:
            continue
        try:
            price = float(parts[3]) if parts[3] else 0.0
            prev_close = float(parts[5]) if parts[5] else 0.0
            chg_pct = float(parts[32]) if parts[32] else 0.0
            name = parts[1]
            results[orig_code] = {
                "price": price,
                "prev_close": prev_close,
                "chg_pct": chg_pct,
                "name": name,
            }
        except Exception:
            continue
    return results


def update_portfolio(portfolio):
    """用实时行情更新持仓市值和盈亏"""
    positions = portfolio.get("positions", [])
    codes = [p["code"] + "." + ("SH" if p["code"].startswith("6") else "SZ") for p in positions if p.get("shares", 0) > 0]

    quotes = fetch_tencent_realtime(codes)

    total_value = portfolio.get("available_cash", 0)
    total_cost = 0
    total_profit = 0

    for p in positions:
        code = p["code"]
        suffix = "SH" if code.startswith("6") else "SZ"
        full_code = f"{code}.{suffix}"
        q = quotes.get(full_code, {})
        price = q.get("price", p.get("price", 0))
        name = q.get("name", p.get("name", ""))

        shares = p.get("shares", 0)
        cost = p.get("cost", 0)

        market_value = shares * price
        cost_value = shares * cost
        profit = market_value - cost_value
        profit_pct = (price / cost - 1) * 100 if cost > 0 else 0

        p["price"] = round(price, 3)
        p["name"] = name or p.get("name", "")
        p["market_value"] = round(market_value, 2)
        p["profit"] = round(profit, 2)
        p["profit_pct"] = round(profit_pct, 3)
        p["chg_pct"] = round(q.get("chg_pct", 0), 3)

        total_value += market_value
        total_cost += cost_value
        total_profit += profit

    portfolio["total_value"] = round(total_value, 2)
    portfolio["total_profit"] = round(total_profit, 2)
    portfolio["total_profit_pct"] = round((total_value / (total_value - total_profit) - 1) * 100, 3) if (total_value - total_profit) > 0 else 0
    portfolio["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")

    return portfolio


def generate_html(portfolio):
    """生成组合展示 HTML"""
    positions = [p for p in portfolio.get("positions", []) if p.get("shares", 0) > 0]
    positions = sorted(positions, key=lambda x: x.get("market_value", 0), reverse=True)

    total_value = portfolio.get("total_value", 0)
    cash = portfolio.get("available_cash", 0)
    total_profit = portfolio.get("total_profit", 0)
    profit_pct = portfolio.get("total_profit_pct", 0)

    # A股颜色：红涨绿跌
    def up_down_color(v):
        return "#ef4444" if v >= 0 else "#22c55e"

    rows = ""
    for i, p in enumerate(positions):
        weight = p.get("market_value", 0) / total_value * 100 if total_value > 0 else 0
        chg = p.get("chg_pct", 0)
        profit = p.get("profit_pct", 0)
        rows += f"""
        <tr>
            <td>{i+1}</td>
            <td><strong>{p.get("name", "")}</strong></td>
            <td><code>{p["code"]}</code></td>
            <td>{p.get("shares", 0)}</td>
            <td>{p.get("price", 0):.2f}</td>
            <td style="color:{up_down_color(chg)}">{chg:+.2f}%</td>
            <td style="color:{up_down_color(profit)}">{profit:+.2f}%</td>
            <td style="text-align:right">{p.get("market_value", 0):,.0f}</td>
            <td style="text-align:right">{weight:.1f}%</td>
        </tr>"""

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>💼 持仓组合 - {datetime.now().strftime("%Y-%m-%d")}</title>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Noto Sans SC', sans-serif; background: #0f172a; color: #e2e8f0; line-height: 1.6; }}
.container {{ max-width: 1200px; margin: 0 auto; padding: 20px; }}
.header {{ background: linear-gradient(135deg, #1e293b, #334155); padding: 30px; border-radius: 16px; margin-bottom: 24px; }}
.header h1 {{ font-size: 24px; margin-bottom: 8px; }}
.header .sub {{ color: #94a3b8; font-size: 14px; }}
.nav {{ display: flex; gap: 12px; margin-bottom: 20px; flex-wrap: wrap; }}
.nav a {{ color: #94a3b8; text-decoration: none; padding: 6px 16px; border-radius: 8px; background: #1e293b; font-size: 13px; }}
.nav a:hover {{ background: #334155; color: #e2e8f0; }}
.nav a.active {{ background: #6366f1; color: #fff; }}
.stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 16px; margin-bottom: 24px; }}
.stat-card {{ background: #1e293b; border-radius: 12px; padding: 20px; text-align: center; }}
.stat-card .num {{ font-size: 28px; font-weight: bold; }}
.stat-card .label {{ color: #94a3b8; font-size: 12px; margin-top: 4px; }}
table {{ width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 12px; overflow: hidden; margin-bottom: 24px; }}
th {{ background: #334155; padding: 12px 16px; text-align: left; font-size: 12px; color: #94a3b8; }}
td {{ padding: 10px 16px; border-bottom: 1px solid #0f172a; font-size: 14px; }}
tr:hover {{ background: #1e293b; }}
.section-title {{ font-size: 18px; font-weight: 600; margin: 24px 0 12px; padding-left: 12px; border-left: 4px solid #6366f1; }}
.footer {{ text-align: center; color: #475569; font-size: 12px; margin-top: 40px; padding: 20px; }}
.up {{ color: #ef4444; }}
.down {{ color: #22c55e; }}
</style>
</head>
<body>
<div class="container">
    <div class="nav">
        <a href="index.html">🏠 首页</a>
        <a href="stocks.html">📈 个股</a>
        <a href="etfs.html">📊 ETF</a>
        <a href="futures.html">📉 期货</a>
        <a href="prediction.html">🏛️ 预测</a>
        <a href="portfolio.html" class="active">💼 组合</a>
    </div>

    <div class="header">
        <h1>💼 {portfolio.get("name", "实盘组合")}</h1>
        <div class="sub">总市值 {total_value:,.0f} 元 · 现金 {cash:,.2f} 元 · 更新于 {portfolio.get("updated_at", "")}</div>
    </div>

    <div class="stats-grid">
        <div class="stat-card">
            <div class="num" style="color:{up_down_color(total_profit)}">{total_profit:+,.0f}</div>
            <div class="label">累计盈亏</div>
        </div>
        <div class="stat-card">
            <div class="num" style="color:{up_down_color(profit_pct)}">{profit_pct:+.2f}%</div>
            <div class="label">累计收益率</div>
        </div>
        <div class="stat-card">
            <div class="num">{len(positions)}</div>
            <div class="label">持仓数量</div>
        </div>
        <div class="stat-card">
            <div class="num">{sum(1 for p in positions if p.get("chg_pct", 0) >= 0)}</div>
            <div class="label">上涨/下跌</div>
            <div style="font-size:12px;color:#94a3b8">{sum(1 for p in positions if p.get("chg_pct", 0) < 0)} 只下跌</div>
        </div>
    </div>

    <div class="section-title">📋 持仓明细（按市值排序）</div>
    <table>
        <thead>
            <tr><th>#</th><th>名称</th><th>代码</th><th>股数</th><th>现价</th><th>日涨跌</th><th>持仓盈亏</th><th style="text-align:right">市值</th><th style="text-align:right">权重</th></tr>
        </thead>
        <tbody>
            {rows}
        </tbody>
    </table>

    <div class="footer">
        数据来源：本地持仓配置 · 腾讯实时行情 · 预测系统<br>
        更新时间：{portfolio.get("updated_at", "")} · 研究辅助，非投资建议
    </div>
</div>
</body>
</html>"""
    return html


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--push", action="store_true", help="生成后 push 到 GitHub Pages")
    args = parser.parse_args()

    print("📊 加载本地持仓...")
    portfolio = load_portfolio()

    print("🔄 同步实时行情...")
    portfolio = update_portfolio(portfolio)

    print("💾 更新持仓 JSON...")
    save_portfolio(portfolio)

    print("📝 生成 portfolio.html...")
    html = generate_html(portfolio)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"✅ 已生成: {OUTPUT_PATH}")

    if args.push:
        print("🚀 推送到 GitHub Pages...")
        os.system(f"cd {REPO} && git add {OUTPUT_PATH} {PORTFOLIO_PATH} && git commit -m 'sync portfolio {datetime.now().strftime('%Y-%m-%d %H:%M')}' && git push origin main")


if __name__ == "__main__":
    main()

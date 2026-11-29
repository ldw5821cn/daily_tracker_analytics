#!/usr/bin/env python3
"""
每日盘后特征生成：把游资追踪、Bull-Bear 辩论、解禁监控输出写入特征仓库。

用法:
  python3 multi_agent/scripts/generate_advanced_features.py --date 2026-11-28
"""
import json
import os
import sys
import argparse
from datetime import datetime
from pathlib import Path

PR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PR / "multi_agent"))

from analysts.hot_money_tracker import HotMoneyTracker
from core.bull_bear_debate import BullBearDebate
from core.lockup_monitor import LockupMonitor

FEATURE_DIR = PR / "multi_agent" / "data" / "features"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--watchlist", default=str(PR / "multi_agent" / "high_dividend_portfolio.json"))
    args = parser.parse_args()

    date = args.date
    FEATURE_DIR.mkdir(parents=True, exist_ok=True)

    # 读取关注列表
    with open(args.watchlist, "r", encoding="utf-8") as f:
        watchlist = json.load(f)
    tickers = [p["code"] for p in watchlist.get("positions", []) if p.get("shares", 0) > 0]

    print(f"🔄 生成 {date} 高级特征，标的数: {len(tickers)}")

    # 1. 游资追踪特征
    hot_money = HotMoneyTracker()
    hot_money_features = {}
    for ticker in tickers:
        try:
            result = hot_money.analyze_stock(ticker, date)
            hot_money_features[ticker] = {
                "net_inflow": result.get("net_inflow", 0),
                "lhb_count": result.get("lhb_count", 0),
                "hot_money_score": result.get("hot_money_score", 50),
                "signal": result.get("signal", "neutral"),
            }
        except Exception as e:
            print(f"  游资追踪 {ticker} 失败: {e}")
            hot_money_features[ticker] = {"error": str(e)}

    # 2. Bull-Bear 辩论特征
    debate = BullBearDebate()
    debate_features = {}
    for ticker in tickers:
        try:
            result = debate.run_debate(ticker, {"date": date, "ticker": ticker})
            debate_features[ticker] = {
                "bull_score": result.bull_score,
                "bear_score": result.bear_score,
                "net_score": result.bull_score - result.bear_score,
                "verdict": result.winner,
                "confidence": result.confidence,
            }
        except Exception as e:
            print(f"  辩论 {ticker} 失败: {e}")
            debate_features[ticker] = {"error": str(e)}

    # 3. 解禁监控特征
    lockup = LockupMonitor()
    lockup_features = {}
    for ticker in tickers:
        try:
            result = lockup.check_stock_lockup(ticker)
            lockup_features[ticker] = {
                "has_unlock": result.get("has_unlock", False),
                "unlock_shares": result.get("unlock_shares", 0),
                "unlock_pressure": result.get("unlock_pressure", 0),
                "block_trade_alert": result.get("block_trade_alert", False),
                "holder_change_alert": result.get("holder_change_alert", False),
                "risk_score": result.get("risk_score", 0),
            }
        except Exception as e:
            print(f"  解禁监控 {ticker} 失败: {e}")
            lockup_features[ticker] = {"error": str(e)}

    output = {
        "date": date,
        "generated_at": datetime.now().isoformat(),
        "hot_money": hot_money_features,
        "bull_bear_debate": debate_features,
        "lockup": lockup_features,
    }

    out_path = FEATURE_DIR / f"advanced_features_{date}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"✅ 特征已保存: {out_path}")


if __name__ == "__main__":
    main()

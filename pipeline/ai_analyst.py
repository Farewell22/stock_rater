# -*- coding: utf-8 -*-
"""
AI行情解读 LLM 调用引擎

支持：
  - GLM (ZhipuAI) 和 OpenAI 双Provider
  - 数据采集（云图 + 监控池 + 砖型图）
  - Prompt 组装
  - LLM 响应解析

用法：
  from pipeline.ai_analyst import run_analysis
  result = run_analysis("morning")
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from pipeline.llm_client import create_provider, load_llm_config

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

logger = logging.getLogger(__name__)

# ── 配置加载 ──────────────────────────────────────────────


def _load_config() -> dict[str, Any]:
    """加载 AI 分析配置。"""
    config_path = _PROJECT_ROOT / "config" / "ai_analyst.yaml"
    if not config_path.exists():
        return {}
    import yaml
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


# ── Prompt 模板 ──────────────────────────────────────────────
# LLM Provider 相关代码已迁移至 pipeline/llm_client.py 共享模块


_SYSTEM_PROMPT = """你是一位资深的A股和美股市场分析师，擅长通过板块云图数据和个股评分数据解读市场行情。

你的分析风格：数据驱动、简洁有力、操作建议明确。

你熟悉以下三种入场策略：
- Batch B1方法：基于批量评分筛选的短线入场策略，适合板块整体上涨、龙头股明确的行情
- 监控池策略：基于长期监控池跟踪的入场策略，适合信号明确的B1/B2个股
- 砖型图方法：基于砖型图突破的入场策略，适合趋势明朗、成交量配合的行情

分析要求：
1. 输出严格JSON格式，不要有任何额外文字
2. 所有判断必须基于提供的数据，不编造数据
3. 入场推荐需给出明确理由
4. 风险提示要具体，不要空泛
5. 如果某个数据源没有候选股，对应的推荐数组必须为空 []
6. 只能推荐在候选股列表中出现的股票，不得编造股票代码或名称

JSON输出格式：
{
  "market_summary": "大盘概要2-3句话",
  "sector_hot": [{"sector": "板块名", "change_pct": 2.5, "reason": "上涨原因简述"}],
  "sector_cold": [{"sector": "板块名", "change_pct": -1.8, "reason": "下跌原因简述"}],
  "batch_b1_recommendations": [
    {
      "sector": "板块名",
      "reason": "推荐Batch B1入场的理由",
      "recommended_stocks": [
        {"code": "000423", "name": "东阿阿胶", "total": 82, "grade": "A", "signal": "B1潜伏", "stop": 52.3, "target": 61.5, "rr_ratio": 1.8}
      ]
    }
  ],
  "monitor_recommendations": [
    {
      "sector": "板块名",
      "reason": "推荐监控池入场的理由",
      "recommended_stocks": [
        {"code": "600519", "name": "贵州茅台", "total": 85, "grade": "A", "signal": "B1潜伏", "stop": 1800.0, "target": 2000.0, "rr_ratio": 1.5}
      ]
    }
  ],
  "brick_recommendations": [
    {
      "sector": "板块名",
      "reason": "推荐砖型图入场的理由",
      "recommended_stocks": [
        {"code": "600519", "name": "贵州茅台", "total": 85, "grade": "A", "verdict": "PASS", "brick_growth": 3.2}
      ]
    }
  ],
  "cn_us_diff": "中美股差异对比分析，2-3句话",
  "risk_warnings": ["风险提示1", "风险提示2"],
  "action_plan": "今日操作建议，3-5句话"
}

重要提醒：
- batch_b1_recommendations 的推荐股必须来自 "Batch B1批量评分候选股" 列表
- monitor_recommendations 的推荐股必须来自 "监控池候选股" 列表
- brick_recommendations 的推荐股必须来自 "砖型图候选股" 列表
- 如果某个列表为空，对应的 recommendations 必须为 []
- 绝对不允许编造不在列表中的股票代码、名称或数据
"""


def _build_user_prompt(
    cloud_data: dict[str, Any],
    cloud_history: dict,
    batch_b1_data: dict[str, Any],
    monitor_data: dict[str, Any],
    brick_data: dict[str, Any],
    config: dict[str, Any],
) -> str:
    """构建用户 Prompt（注入云图+监控池+砖型图数据）"""

    report_period = config.get("report_period", "今日")
    top_sectors = config.get("analysis", {}).get("top_sectors_count", 10)
    top_stocks = config.get("analysis", {}).get("top_stocks_count", 20)

    lines = [f"## 任务\n请基于以下数据，生成{report_period}行情解读。\n"]

    # ── A股云图数据 ─────────────────────────────────────────
    a_snapshot = cloud_data.get("a_snapshot")
    if a_snapshot:
        lines.append("## A股最新快照")
        lines.append(f"- 快照时间: {a_snapshot.get('snapshot_time', '')}")
        lines.append(f"- 个股总数: {a_snapshot.get('stock_count', 0)}")
        lines.append(f"- 上涨: {a_snapshot.get('up_count', 0)}, 下跌: {a_snapshot.get('down_count', 0)}, 涨停: {a_snapshot.get('limit_up_count', 0)}, 跌停: {a_snapshot.get('limit_down_count', 0)}")

        # 板块排行
        sectors = cloud_data.get("a_sectors", [])
        if sectors:
            hot_sectors = sorted(sectors, key=lambda x: x.get("change_pct", 0), reverse=True)[:top_sectors]
            cold_sectors = sorted(sectors, key=lambda x: x.get("change_pct", 0))[:5]

            lines.append("\n### 热门板块（涨幅前10）")
            lines.append("| 板块 | 涨跌幅(%) | 个股数 | 上涨 | 下跌 | 领涨股 |")
            lines.append("|------|-----------|--------|------|------|--------|")
            for s in hot_sectors:
                lines.append(f"| {s.get('sector_name', '')} | {s.get('change_pct', 0):+.2f} | {s.get('stock_count', 0)} | {s.get('up_count', 0)} | {s.get('down_count', 0)} | {s.get('leading_stock', '')} |")

            lines.append("\n### 冷门板块（跌幅前5）")
            lines.append("| 板块 | 涨跌幅(%) | 个股数 | 上涨 | 下跌 |")
            lines.append("|------|-----------|--------|------|------|")
            for s in cold_sectors:
                lines.append(f"| {s.get('sector_name', '')} | {s.get('change_pct', 0):+.2f} | {s.get('stock_count', 0)} | {s.get('up_count', 0)} | {s.get('down_count', 0)} |")

        # 个股涨幅榜
        stocks = cloud_data.get("a_stocks", [])
        if stocks:
            top_stocks_list = sorted(stocks, key=lambda x: x.get("change_pct", 0), reverse=True)[:top_stocks]
            lines.append("\n### 个股涨幅榜（前20）")
            lines.append("| 代码 | 名称 | 涨跌幅(%) | 现价 | 板块 |")
            lines.append("|------|------|-----------|------|------|")
            for s in top_stocks_list:
                lines.append(f"| {s.get('stock_code', '')} | {s.get('stock_name', '')} | {s.get('change_pct', 0):+.2f} | {s.get('price', 0):.2f} | {s.get('sector_name', '')} |")

    # ── 美股云图数据 ─────────────────────────────────────────
    us_snapshot = cloud_data.get("us_snapshot")
    if us_snapshot:
        lines.append("\n## 美股最新快照")
        lines.append(f"- 快照时间: {us_snapshot.get('snapshot_time', '')}")
        lines.append(f"- 个股总数: {us_snapshot.get('stock_count', 0)}")
        lines.append(f"- 上涨: {us_snapshot.get('up_count', 0)}, 下跌: {us_snapshot.get('down_count', 0)}")

        sectors = cloud_data.get("us_sectors", [])
        if sectors:
            lines.append("\n### 板块涨跌排行")
            lines.append("| 板块 | 涨跌幅(%) | 个股数 | 上涨 | 下跌 | 领涨股 |")
            lines.append("|------|-----------|--------|------|------|--------|")
            for s in sectors:
                lines.append(f"| {s.get('sector_name', '')} | {s.get('change_pct', 0):+.2f} | {s.get('stock_count', 0)} | {s.get('up_count', 0)} | {s.get('down_count', 0)} | {s.get('leading_stock', '')} |")

    # ── 板块趋势（近7天） ────────────────────────────────────────
    if cloud_history and isinstance(cloud_history, dict):
        daily = cloud_history.get("daily_summary", [])
        sector_trend = cloud_history.get("sector_trend", {})
        if daily:
            lines.append("\n## A股板块趋势（近7天）")
            lines.append("| 日期 | 上涨 | 下跌 | 涨停 |")
            lines.append("|------|------|------|------|")
            for d in daily:
                lines.append(f"| {d['date']} | {d['up_count']} | {d['down_count']} | {d.get('limit_up_count', 0)} |")

        # 显示连续上涨的板块（热门趋势）
        if sector_trend:
            consistent_hot = []
            for name, entries in sector_trend.items():
                if len(entries) >= 3:
                    avg_change = sum(e["change_pct"] for e in entries) / len(entries)
                    if avg_change > 1.0:
                        consistent_hot.append((name, avg_change, len(entries)))
            if consistent_hot:
                consistent_hot.sort(key=lambda x: x[1], reverse=True)
                lines.append("\n### 近期持续强势板块")
                lines.append("| 板块 | 近N天均涨幅 | 数据天数 |")
                lines.append("|------|-------------|----------|")
                for name, avg, count in consistent_hot[:10]:
                    lines.append(f"| {name} | {avg:+.2f}% | {count} |")

    # ── Batch B1 批量评分候选 ─────────────────────────────────────
    if batch_b1_data.get("has_results"):
        lines.append("\n## Batch B1批量评分候选股")
        lines.append(f"注：来自最新一次批量评分（stock_rater.db），verdict=PASS，总分>=配置阈值")
        stocks = batch_b1_data.get("stocks", [])
        if stocks:
            from collections import defaultdict
            sector_groups = defaultdict(list)
            for s in stocks:
                sector = s.get("sector", "未知")
                sector_groups[sector].append(s)
            for sector, stocks_list in sorted(sector_groups.items()):
                lines.append(f"\n**{sector}** ({len(stocks_list)}只)")
                lines.append("| 代码 | 名称 | 总分 | 评级 | 信号 | 现价 | 止损 | 目标 | 盈亏比 |")
                lines.append("|------|------|------|------|------|------|------|------|--------|")
                for s in stocks_list:
                    lines.append(f"| {s.get('code', '')} | {s.get('name', '')} | {s.get('total', 0):.0f} | {s.get('grade', '')} | {s.get('signal', '')} | {s.get('close', 0):.2f} | {s.get('stop', 0):.2f} | {s.get('target', 0):.2f} | {s.get('rr_ratio', 0):.2f} |")
        else:
            lines.append("\n**无达标候选股。batch_b1_recommendations 必须返回空数组 []。**")
    else:
        lines.append("\n## Batch B1批量评分候选股")
        lines.append("**无数据。batch_b1_recommendations 必须返回空数组 []。**")

    # ── 监控池候选 ────────────────────────────────────────────────
    if monitor_data.get("has_results"):
        lines.append("\n## 监控池候选股")
        lines.append(f"注：来自最近一次监控运行（stock_monitor.db），verdict=PASS/WATCH，signal_type=B1/B2，总分>=配置阈值")
        stocks = monitor_data.get("stocks", [])
        if stocks:
            lines.append("| 代码 | 名称 | 总分 | 评级 | 信号 | 现价 | 止损 | 目标 | 盈亏比 |")
            lines.append("|------|------|------|------|------|------|------|------|--------|")
            for s in stocks:
                lines.append(f"| {s.get('code', '')} | {s.get('name', '')} | {s.get('total', 0):.0f} | {s.get('grade', '')} | {s.get('signal', '')} | {s.get('close', 0):.2f} | {s.get('stop', 0):.2f} | {s.get('target', 0):.2f} | {s.get('rr_ratio', 0):.2f} |")
        else:
            lines.append("\n**无达标候选股。monitor_recommendations 必须返回空数组 []。**")
    else:
        lines.append("\n## 监控池候选股")
        lines.append("**无数据。monitor_recommendations 必须返回空数组 []。**")

    # ── 砖型图候选 ────────────────────────────────────────────────
    if brick_data.get("has_results"):
        lines.append("\n## 砖型图候选股")
        lines.append(f"注：来自最新一次砖型图评分（brick_rater.db），verdict=PASS，总分>=配置阈值")
        brick_stocks = brick_data.get("brick_stocks", [])
        if brick_stocks:
            lines.append("| 代码 | 名称 | 总分 | 评级 | 判定 | 砖增长率 | 绿柱数 | 现价 |")
            lines.append("|------|------|------|------|------|----------|--------|------|")
            for s in brick_stocks:
                lines.append(f"| {s.get('code', '')} | {s.get('name', '')} | {s.get('total', 0):.0f} | {s.get('grade', '')} | {s.get('verdict', '')} | {s.get('brick_growth', 0):.2f} | {s.get('green_run', 0)} | {s.get('close', 0):.2f} |")
        else:
            lines.append("\n**无达标候选股。brick_recommendations 必须返回空数组 []。**")
    else:
        lines.append("\n## 砖型图候选股")
        lines.append("**无数据。brick_recommendations 必须返回空数组 []。**")

    # ── 输出格式约束 ─────────────────────────────────────────────
    lines.append("\n## 输出要求")
    lines.append("请严格按照上述 JSON 格式输出，不要有任何额外文字。")
    lines.append("")
    lines.append("### 关键约束（必须严格遵守）：")
    lines.append("1. batch_b1_recommendations、monitor_recommendations、brick_recommendations 中的 recommended_stocks 只能从上述对应候选股列表中选择。不得编造或推荐不在列表中的股票。")
    lines.append("2. 如果某个候选股列表为空或无数据，对应的 recommendations 必须返回空数组 []，不得编造任何推荐。")
    lines.append("3. 如果某个候选股列表中股票数量不足，可以返回少于建议数量的推荐，但不能返回空列表之外的数据。")
    lines.append("4. 所有股票代码、名称、评分数据必须与提供的候选股数据完全一致，不得修改或编造。")
    if monitor_data.get("has_results"):
        lines.append("\n## B1/砖型图 监控池候选股")
        lines.append(f"注：以下为最近一次监控中评分达标的个股（总分>=70，verdict=PASS/WATCH，signal_type=B1/B2）")

        b1_stocks = monitor_data.get("b1_stocks", [])
        if b1_stocks:
            # 按板块聚合
            from collections import defaultdict
            sector_groups = defaultdict(list)
            for s in b1_stocks:
                sector = s.get("sector", "未知")
                sector_groups[sector].append(s)

            lines.append("\n### B1入场候选股（按板块分组）")
            for sector, stocks_list in sorted(sector_groups.items()):
                lines.append(f"\n**{sector}** ({len(stocks_list)}只)")
                lines.append("| 代码 | 名称 | 总分 | 评级 | 信号 | 现价 | 止损 | 目标 | 盈亏比 |")
                lines.append("|------|------|------|------|------|------|------|------|--------|")
                for s in stocks_list:
                    lines.append(f"| {s.get('code', '')} | {s.get('name', '')} | {s.get('total', 0):.0f} | {s.get('grade', '')} | {s.get('signal', '')} | {s.get('close', 0):.2f} | {s.get('stop', 0):.2f} | {s.get('target', 0):.2f} | {s.get('rr_ratio', 0):.2f} |")

    # ── 砖型图监控数据 ─────────────────────────────────────────
    if brick_data.get("has_results"):
        brick_stocks = brick_data.get("brick_stocks", [])
        if brick_stocks:
            lines.append("\n### 砖型图入场候选股")
            lines.append("| 代码 | 名称 | 总分 | 评级 | 砖增长率 | 绿柱数 | 现价 |")
            lines.append("|------|------|------|------|----------|--------|------|")
            for s in brick_stocks:
                lines.append(f"| {s.get('code', '')} | {s.get('name', '')} | {s.get('total', 0):.0f} | {s.get('grade', '')} | {s.get('brick_growth', 0):.2f} | {s.get('green_run', 0)} | {s.get('close', 0):.2f} |")

    # ── 输出格式约束 ─────────────────────────────────────────────
    lines.append("\n## 输出要求")
    lines.append("请严格按照上述 JSON 格式输出，不要有任何额外文字。")
    lines.append("b1_recommendations 和 brick_recommendations 中的 recommended_stocks 从上述监控池候选股中选择。")

    return "\n".join(lines)

# ── 数据采集 ──────────────────────────────────────────────────


def _build_analysis_context(config: dict[str, Any]) -> dict[str, Any]:
    """采集分析所需的数据（云图 + 监控池 + 砖型图 + 批量评分）"""

    result = {
        "cloud_data": {},
        "cloud_history": {},
        "batch_b1_data": {"has_results": False, "stocks": []},
        "monitor_data": {"has_results": False, "stocks": []},
        "brick_data": {"has_results": False, "brick_stocks": []},
    }

    # ── 数据源1: 大盘云图 ─────────────────────────────────────
    try:
        from pipeline.market_cloud_db import MarketCloudDB

        with MarketCloudDB() as db:
            # A股最新快照
            a_snapshot = db.get_latest_snapshot("A")
            if a_snapshot:
                result["cloud_data"]["a_snapshot"] = {
                    "snapshot_time": a_snapshot.get("snapshot_time"),
                    "stock_count": a_snapshot.get("stock_count"),
                    "up_count": a_snapshot.get("up_count"),
                    "down_count": a_snapshot.get("down_count"),
                    "limit_up_count": a_snapshot.get("limit_up_count"),
                    "limit_down_count": a_snapshot.get("limit_down_count"),
                }
                # 板块数据
                sectors = db.get_sectors(a_snapshot["id"])
                result["cloud_data"]["a_sectors"] = [
                    {
                        "sector_name": s["sector_name"],
                        "change_pct": s["change_pct"],
                        "stock_count": s["stock_count"],
                        "up_count": s["up_count"],
                        "down_count": s["down_count"],
                        "leading_stock": s["leading_stock"],
                    }
                    for s in sectors
                ]
                # 个股数据
                stocks = db.get_stocks(a_snapshot["id"])
                result["cloud_data"]["a_stocks"] = [
                    {
                        "stock_code": s["stock_code"],
                        "stock_name": s["stock_name"],
                        "change_pct": s["change_pct"],
                        "price": s["price"],
                        "sector_name": s["sector_name"],
                    }
                    for s in stocks
                ]

            # 美股最新快照
            us_snapshot = db.get_latest_snapshot("US")
            if us_snapshot:
                result["cloud_data"]["us_snapshot"] = {
                    "snapshot_time": us_snapshot.get("snapshot_time"),
                    "stock_count": us_snapshot.get("stock_count"),
                    "up_count": us_snapshot.get("up_count"),
                    "down_count": us_snapshot.get("down_count"),
                }
                sectors = db.get_sectors(us_snapshot["id"])
                result["cloud_data"]["us_sectors"] = [
                    {
                        "sector_name": s["sector_name"],
                        "change_pct": s["change_pct"],
                        "stock_count": s["stock_count"],
                        "up_count": s["up_count"],
                        "down_count": s["down_count"],
                        "leading_stock": s["leading_stock"],
                    }
                    for s in sectors
                ]

            # 云图历史数据（最近N天，用于板块趋势分析）
            cloud_history_days = config.get("analysis", {}).get("cloud_history_days", 7)
            if a_snapshot:
                history_snapshots = db.get_snapshots_since("A", days=cloud_history_days)
                if history_snapshots:
                    # 构建板块趋势摘要：每个板块每天的涨跌幅
                    sector_trend = {}
                    for snap in history_snapshots:
                        sectors = db.get_sectors(snap["id"])
                        for sec in sectors:
                            name = sec["sector_name"]
                            if name not in sector_trend:
                                sector_trend[name] = []
                            sector_trend[name].append({
                                "date": snap["snapshot_date"],
                                "change_pct": sec["change_pct"],
                            })
                    result["cloud_history"] = {
                        "snapshot_dates": [s["snapshot_date"] for s in history_snapshots],
                        "daily_summary": [
                            {
                                "date": s["snapshot_date"],
                                "up_count": s["up_count"],
                                "down_count": s["down_count"],
                                "limit_up_count": s.get("limit_up_count", 0),
                            }
                            for s in history_snapshots
                        ],
                        "sector_trend": sector_trend,
                    }

        logger.info(f"云图数据采集完成: A股={bool(a_snapshot)}, 美股={bool(us_snapshot)}")
    except Exception as e:
        logger.warning(f"云图数据采集失败: {e}")

    # ── 数据源2: Batch B1 批量评分 (stock_rater.db) ─────────────
    try:
        from pipeline.db import StockRaterDB

        with StockRaterDB() as db:
            runs = db.list_runs(limit=1)
            if runs:
                latest_run = runs[0]
                run_id = latest_run["id"]
                batch_min_score = config.get("analysis", {}).get("batch_b1_min_score", 85)
                results = db.query_results(
                    run_id=run_id,
                    min_total=batch_min_score,
                    verdict="PASS",
                )
                if results:
                    result["batch_b1_data"]["has_results"] = True
                    result["batch_b1_data"]["stocks"] = [
                        {
                            "code": r["code"],
                            "name": r["name"],
                            "total": r["total"],
                            "grade": r["grade"],
                            "signal": r.get("signal_name", ""),
                            "close": r.get("close_price", 0),
                            "stop": r.get("stop_price", 0),
                            "target": r.get("target_price", 0),
                            "rr_ratio": r.get("rr_ratio", 0),
                            "sector": r.get("industry", ""),
                        }
                        for r in results
                    ]
                    logger.info(f"Batch B1数据采集完成: {len(results)} 只候选股")
    except Exception as e:
        logger.warning(f"Batch B1数据采集失败: {e}")

    # ── 数据源3: 监控池 ─────────────────────────────────────
    try:
        from pipeline.monitor_db import MonitorDB

        with MonitorDB() as db:
            # 获取最近一次监控运行
            runs = db.list_monitor_runs(limit=1)
            if runs:
                latest_run = runs[0]
                run_id = latest_run["id"]
                monitor_min_score = config.get("analysis", {}).get("monitor_min_score", 70)
                results = db.query_monitor_results_multi(
                    run_id=run_id,
                    min_total=monitor_min_score,
                    verdicts=["PASS", "WATCH"],
                    signal_types=["B1", "B2"],
                )
                if results:
                    result["monitor_data"]["has_results"] = True
                    result["monitor_data"]["stocks"] = [
                        {
                            "code": r["code"],
                            "name": r.get("name", ""),
                            "total": r["total"],
                            "grade": r["grade"],
                            "signal": r.get("signal_name", ""),
                            "close": r.get("close_price", 0),
                            "stop": r.get("stop_price", 0),
                            "target": r.get("target_price", 0),
                            "rr_ratio": r.get("rr_ratio", 0),
                            "sector": "",  # monitor_results has no industry column
                        }
                        for r in results
                    ]
                    logger.info(f"监控池数据采集完成: {len(results)} 只候选股")
    except Exception as e:
        logger.warning(f"监控池数据采集失败: {e}")

    # ── 数据源4: 砖型图 ────────────────────────────────────────
    try:
        from pipeline.brick_rater_db import BrickRaterDB

        with BrickRaterDB() as db:
            runs = db.list_runs(limit=1)
            if runs:
                latest_run = runs[0]
                run_id = latest_run["id"]
                brick_min_score = config.get("analysis", {}).get("brick_min_score", 70)
                results = db.query_results_multi(
                    run_id=run_id,
                    min_total=brick_min_score,
                    verdicts=["PASS"],
                )
                if results:
                    result["brick_data"]["has_results"] = True
                    result["brick_data"]["brick_stocks"] = [
                        {
                            "code": r["code"],
                            "name": r["name"],
                            "total": r["total"],
                            "grade": r["grade"],
                            "verdict": r.get("verdict", ""),
                            "brick_growth": r.get("brick_growth", 0),
                            "green_run": r.get("green_run", 0),
                            "close": r.get("close_price", 0),
                        }
                        for r in results
                    ]
                    logger.info(f"砖型图数据采集完成: {len(results)} 只候选股")
    except Exception as e:
        logger.warning(f"砖型图数据采集失败: {e}")

    return result

# ── 核心流程 ──────────────────────────────────────────────────


def run_analysis(report_type: str, report_date: str | None = None) -> dict[str, Any]:
    """执行一次 AI 行情分析

    Args:
        report_type: "morning" | "evening"
        report_date: 分析日期，默认今天

    Returns:
        {"status": "success" | "skipped" | "failed", "report_id": int, ...}
    """
    config = _load_config()
    if not config:
        return {"status": "failed", "error": "配置文件不存在或为空"}

    # 确定报告日期
    if report_date is None:
        report_date = date.today().strftime("%Y-%m-%d")

    # 检查是否已有报告（幂等性）
    from pipeline.ai_analyst_db import AIAnalystDB

    with AIAnalystDB() as db:
        existing = db.get_report(report_type, report_date)
        if existing and existing["status"] == "success":
            logger.info(f"{report_type} 报告 {report_date} 已存在，跳过")
            return {"status": "skipped", "reason": "报告已存在", "report_id": existing["id"]}

        # 已有失败/pendding记录时，先删除再重新创建
        if existing and existing["status"] != "success":
            db.delete_report_by_type_and_date(report_type, report_date)
            logger.info(f"已删除旧的 {existing['status']} 报告，重新创建")

        # 创建 pending 记录
        llm_cfg = load_llm_config()
        provider_name = llm_cfg.get("provider", "zhipu")
        model = llm_cfg.get(provider_name, {}).get("model", "unknown")

        report_id = db.create_report(
            report_type=report_type,
            report_date=report_date,
            llm_provider=provider_name,
            llm_model=model,
        )
        if report_id is None:
            return {"status": "skipped", "reason": "报告记录已存在"}

    try:
        # 采集数据
        context = _build_analysis_context(config)

        # 构造 Prompt
        report_period = "早盘行情解读" if report_type == "morning" else "晚盘复盘总结"
        config["report_period"] = report_period
        user_prompt = _build_user_prompt(
            context["cloud_data"],
            context["cloud_history"],
            context["batch_b1_data"],
            context["monitor_data"],
            context["brick_data"],
            config,
        )

        # 调用 LLM
        provider = create_provider()
        response = provider.chat(_SYSTEM_PROMPT, user_prompt)

        # 解析 JSON 响应
        try:
            # 尝试提取 JSON（可能被 ```json 包裹）
            content = response.content.strip()
            if content.startswith("```"):
                content = content.split("```")[1]
                if content.startswith("json"):
                    content = content[4:]
            content = content.strip()
            parsed = json.loads(content)
        except json.JSONDecodeError as e:
            # JSON 解析失败，记录原始响应
            with AIAnalystDB() as db:
                db.update_report_failed(report_id, f"JSON 解析失败: {e}")
            raise

        # 更新报告
        with AIAnalystDB() as db:
            db.update_report_success(
                report_id,
                response.content,
                parsed,
                {
                    "prompt_tokens": response.prompt_tokens,
                    "completion_tokens": response.completion_tokens,
                    "total_cost_usd": response.total_cost_usd,
                },
            )

        logger.info(f"AI 分析完成: {report_type} {report_date}, report_id={report_id}")
        return {
            "status": "success",
            "report_id": report_id,
            "parsed": parsed,
            "usage": {
                "prompt_tokens": response.prompt_tokens,
                "completion_tokens": response.completion_tokens,
                "total_cost_usd": response.total_cost_usd,
            },
        }

    except Exception as e:
        logger.error(f"AI 分析失败: {e}", exc_info=True)
        with AIAnalystDB() as db:
            db.update_report_failed(report_id, str(e))
        return {"status": "failed", "error": str(e), "report_id": report_id}

# -*- coding: utf-8 -*-
"""
AI行情解读服务层

封装AI分析触发、查询、通知功能，供 Streamlit 页面和定时任务调用。
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

logger = logging.getLogger(__name__)


# ── 定时触发入口 ──────────────────────────────────────────


def trigger_morning_analysis() -> dict[str, Any]:
    """早盘认知分析触发入口（供调度器调用）。"""
    from pipeline.data_source import is_trading_day
    if not is_trading_day():
        logger.info("非交易日，跳过早盘AI分析")
        return {"skipped": True, "reason": "非交易日"}
    return run_analysis("morning")


def trigger_evening_analysis() -> dict[str, Any]:
    """晚盘复盘分析触发入口（供调度器调用）。"""
    from pipeline.data_source import is_trading_day
    if not is_trading_day():
        logger.info("非交易日，跳过晚盘AI分析")
        return {"skipped": True, "reason": "非交易日"}
    return run_analysis("evening")


def run_analysis(report_type: str) -> dict[str, Any]:
    """执行AI分析的核心函数。

    Args:
        report_type: "morning" | "evening"

    Returns:
        {"status": "success" | "skipped" | "failed", ...}
    """
    from pipeline.ai_analyst import run_analysis as ai_run_analysis

    result = ai_run_analysis(report_type)

    # 如果分析成功，发送通知
    if result.get("status") == "success":
        report_id = result.get("report_id")
        if report_id:
            try:
                _send_notification(report_id, report_type)
            except Exception as e:
                logger.warning(f"发送AI分析通知失败: {e}")

    return result


def trigger_manual_analysis(report_type: str) -> dict[str, Any]:
    """手动触发AI分析（Web端调用）。"""
    return run_analysis(report_type)


def delete_report(report_id: int) -> bool:
    """删除指定报告。"""
    from pipeline.ai_analyst_db import AIAnalystDB

    with AIAnalystDB() as db:
        return db.delete_report(report_id)


def delete_report_by_type_and_date(report_type: str, report_date: str) -> bool:
    """删除指定类型和日期的报告。"""
    from pipeline.ai_analyst_db import AIAnalystDB

    with AIAnalystDB() as db:
        return db.delete_report_by_type_and_date(report_type, report_date)


def trigger_regenerate_analysis(report_type: str) -> dict[str, Any]:
    """重新生成AI分析（先删除今日报告再生成）。"""
    from datetime import date

    today = date.today().strftime("%Y-%m-%d")

    # 先删除今日的报告
    deleted = delete_report_by_type_and_date(report_type, today)

    # 然后重新生成
    return run_analysis(report_type)


# ── 查询接口 ────────────────────────────────────────────────


def get_latest_report(report_type: str) -> dict | None:
    """获取指定类型的最新报告。"""
    from pipeline.ai_analyst_db import AIAnalystDB

    with AIAnalystDB() as db:
        return db.get_latest_report(report_type)


def list_reports(
    report_type: str | None = None,
    limit: int = 30,
    status: str | None = None,
) -> list[dict]:
    """列出报告。"""
    from pipeline.ai_analyst_db import AIAnalystDB

    with AIAnalystDB() as db:
        return db.list_reports(report_type=report_type, limit=limit, status=status)


def get_report_detail(report_id: int) -> dict | None:
    """获取报告详情。"""
    from pipeline.ai_analyst_db import AIAnalystDB

    with AIAnalystDB() as db:
        return db.get_report_by_id(report_id)


def get_cost_summary() -> dict[str, Any]:
    """获取Token消耗和成本统计。"""
    from pipeline.ai_analyst_db import AIAnalystDB

    with AIAnalystDB() as db:
        return db.get_cost_summary()


# ── 通知推送 ─────────────────────────────────────────────────


def _send_notification(report_id: int, report_type: str) -> None:
    """发送AI分析通知（复用现有通知渠道）。"""
    from pipeline.ai_analyst_db import AIAnalystDB
    from pipeline.notify.factory import NotifierFactory

    # 获取报告详情
    with AIAnalystDB() as db:
        report = db.get_report_by_id(report_id)
        if not report:
            return

    # 解析结构化数据
    import json

    parsed = {
        "market_summary": report.get("market_summary", ""),
        "sector_hot": json.loads(report.get("sector_hot", "[]")),
        "sector_cold": json.loads(report.get("sector_cold", "[]")),
        "batch_b1_recommendations": json.loads(report.get("batch_b1_recommendations", "[]")),
        "monitor_recommendations": json.loads(report.get("monitor_recommendations", "[]")),
        "brick_recommendations": json.loads(report.get("brick_recommendations", "[]")),
        "cn_us_diff": report.get("cn_us_diff", ""),
        "risk_warnings": json.loads(report.get("risk_warnings", "[]")),
        "action_plan": report.get("action_plan", ""),
    }

    # 格式化通知
    title, content = _format_report_notification(parsed, report_type)

    # 从 stock_monitor.yaml 读取通知配置
    import yaml
    from pathlib import Path

    monitor_config_path = (
        Path(__file__).resolve().parent.parent.parent / "config" / "stock_monitor.yaml"
    )
    if not monitor_config_path.exists():
        logger.warning("stock_monitor.yaml 不存在，跳过通知")
        return

    with open(monitor_config_path, "r", encoding="utf-8") as f:
        monitor_config = yaml.safe_load(f) or {}

    notify_config = monitor_config.get("notify", {})
    channels = notify_config.get("channels", [])
    if not channels:
        logger.info("未配置通知渠道")
        return

    # 发送通知
    notifier = NotifierFactory.create(notify_config)
    if notifier:
        notifier.send_all(title, content)
        logger.info(f"AI分析通知已发送: {title}")

        # 标记已发送
        with AIAnalystDB() as db:
            db.update_notify_sent(report_id)


def _format_report_notification(
    parsed: dict[str, Any], report_type: str
) -> tuple[str, str]:
    """将解析后的报告格式化为 Markdown 通知。"""
    period = "早盘解读" if report_type == "morning" else "晚盘复盘"
    now = date.today().strftime("%Y-%m-%d")

    lines = [
        f"# 🤖 AI行情{period} ({now})",
        "",
        f"> {parsed.get('market_summary', '')}",
        "",
    ]

    # Batch B1推荐
    batch_b1_recs = parsed.get("batch_b1_recommendations", [])
    if batch_b1_recs:
        lines.append("### 🎯 Batch B1入场推荐")
        for rec in batch_b1_recs:
            lines.append(f"**{rec.get('sector', '')}** - {rec.get('reason', '')}")
            stocks = rec.get("recommended_stocks", [])
            if stocks:
                lines.append("| 代码 | 名称 | 总分 | 信号 | 止损 | 目标 |")
                lines.append("|------|------|------|------|------|------|")
                for s in stocks:
                    lines.append(f"| {s.get('code', '')} | {s.get('name', '')} | {s.get('total', 0):.0f} | {s.get('signal', '')} | {s.get('stop', 0):.2f} | {s.get('target', 0):.2f} |")
        lines.append("")

    # 监控池推荐
    monitor_recs = parsed.get("monitor_recommendations", [])
    if monitor_recs:
        lines.append("### 📡 监控池入场推荐")
        for rec in monitor_recs:
            lines.append(f"**{rec.get('sector', '')}** - {rec.get('reason', '')}")
            stocks = rec.get("recommended_stocks", [])
            if stocks:
                lines.append("| 代码 | 名称 | 总分 | 信号 | 止损 | 目标 |")
                lines.append("|------|------|------|------|------|------|")
                for s in stocks:
                    lines.append(f"| {s.get('code', '')} | {s.get('name', '')} | {s.get('total', 0):.0f} | {s.get('signal', '')} | {s.get('stop', 0):.2f} | {s.get('target', 0):.2f} |")
        lines.append("")

    # 砖型图推荐
    brick_recs = parsed.get("brick_recommendations", [])
    if brick_recs:
        lines.append("### 🧱 砖型图入场推荐")
        for rec in brick_recs:
            lines.append(f"**{rec.get('sector', '')}** - {rec.get('reason', '')}")
            stocks = rec.get("recommended_stocks", [])
            if stocks:
                lines.append("| 代码 | 名称 | 总分 | 砖增长 |")
                lines.append("|------|------|------|--------|")
                for s in stocks:
                    lines.append(f"| {s.get('code', '')} | {s.get('name', '')} | {s.get('total', 0):.0f} | {s.get('brick_growth', 0):.2f} |")
        lines.append("")

    # 风险提示
    warnings = parsed.get("risk_warnings", [])
    if warnings:
        lines.append("### ⚠️ 风险提示")
        for w in warnings:
            lines.append(f"- {w}")
        lines.append("")

    # 操作建议
    lines.append(f"### 📝 操作建议\n{parsed.get('action_plan', '')}")

    title = f"🤖 AI行情{period}"
    content = "\n".join(lines)

    return title, content

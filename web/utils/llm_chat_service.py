# -*- coding: utf-8 -*-
"""
LLM多轮对话服务层

封装会话管理、消息收发、数据引用注入功能，供 Streamlit 页面调用。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ── 数据引用服务 ────────────────────────────────────────────────


class DataReferenceService:
    """从各业务模块获取数据，格式化为 Markdown 文本供 LLM 参考。"""

    @staticmethod
    def fetch(source: str) -> str:
        """获取指定数据源的最新数据，返回 Markdown 格式字符串。

        Args:
            source: 数据源名称
                "rater"     -> 评分入口 (B1评分 + 砖型图评分)
                "monitor"   -> 监控池 (最新监控运行)
                "weekly"    -> 周线定投 (最新定投监控)
                "position"  -> 持仓助手 (最新持仓数据)
                "cloud"     -> 大盘云图 (A股快照 + 美股快照)

        Returns:
            Markdown 格式的数据摘要，空字符串表示无数据。
        """
        if source == "rater":
            return DataReferenceService._fetch_rater_data()
        elif source == "monitor":
            return DataReferenceService._fetch_monitor_data()
        elif source == "weekly":
            return DataReferenceService._fetch_weekly_data()
        elif source == "position":
            return DataReferenceService._fetch_position_data()
        elif source == "cloud":
            return DataReferenceService._fetch_cloud_data()
        else:
            return f"未知数据源: {source}"

    @staticmethod
    def _fetch_rater_data() -> str:
        """获取评分入口最新运行结果（包含B1评分和砖型图评分）。"""
        output_parts = []

        # ── B1评分（StockRaterDB）──
        try:
            from pipeline.db import StockRaterDB

            with StockRaterDB() as db:
                runs = db.list_runs(limit=1)
                if runs:
                    run = runs[0]
                    run_id = run["id"]

                    results = db.query_results(run_id=run_id, verdict="PASS")
                    if results:
                        results = results[:20]

                        lines = [
                            f"## 评分入口运行记录 #{run_id}",
                            f"运行时间: {run.get('run_date', '')} {run.get('run_time', '')}",
                            f"股票数量: {len(results)} (PASS评级)\n",
                            "| 代码 | 名称 | 总分 | 评级 | 判定 | 信号 | 现价 | 止损 | 目标 | 盈亏比 |",
                            "|------|------|------|------|------|------|------|------|------|--------|",
                        ]
                        for r in results:
                            lines.append(
                                f"| {r['code']} | {r['name']} | {r['total']:.0f} | {r['grade']} | "
                                f"{r['verdict']} | {r['signal_name']} | {r.get('close_price', 0):.2f} | "
                                f"{r.get('stop_price', 0):.2f} | {r.get('target_price', 0):.2f} | "
                                f"{r.get('rr_ratio', 0):.2f} |"
                            )
                        output_parts.append("\n".join(lines) + "\n")
        except Exception as e:
            logger.warning(f"获取B1评分数据失败: {e}")
            output_parts.append(f"## B1评分\n数据获取失败: {e}\n")

        # ── 砖型图评分（BrickRaterDB）──
        try:
            from pipeline.brick_rater_db import BrickRaterDB

            with BrickRaterDB() as db:
                runs = db.list_runs(limit=1)
                if runs:
                    run = runs[0]
                    run_id = run["id"]

                    results = db.query_results(run_id=run_id, verdict="PASS")
                    if results:
                        results = results[:20]

                        lines = [
                            f"## 砖型图评分运行记录 #{run_id}",
                            f"运行时间: {run.get('run_date', '')} {run.get('run_time', '')}",
                            f"模式: {run.get('mode', 'aggressive')}",
                            f"股票数量: {len(results)} (PASS评级)\n",
                            "| 代码 | 名称 | 总分 | 评级 | 判定 | 现价 | 涨跌幅 | 砖型增长 | 绿砖连 | 评论 |",
                            "|------|------|------|------|------|------|--------|----------|--------|------|",
                        ]
                        for r in results:
                            lines.append(
                                f"| {r['code']} | {r['name']} | {r['total']:.0f} | {r['grade']} | "
                                f"{r['verdict']} | {r.get('close_price', 0):.2f} | "
                                f"{r.get('change_pct', 0):.2f} | {r.get('brick_growth', 0):.2f} | "
                                f"{r.get('green_run', 0)} | {r.get('comment', '')} |"
                            )
                        output_parts.append("\n".join(lines) + "\n")
        except Exception as e:
            logger.warning(f"获取砖型图评分数据失败: {e}")
            output_parts.append(f"## 砖型图评分\n数据获取失败: {e}\n")

        return "\n".join(output_parts) if output_parts else ""

    @staticmethod
    def _fetch_monitor_data() -> str:
        """获取监控池最新监控结果。"""
        try:
            from pipeline.monitor_db import MonitorDB

            with MonitorDB() as db:
                runs = db.list_monitor_runs(limit=1)
                if not runs:
                    return ""
                run = runs[0]
                run_id = run["id"]

                # 获取监控结果
                results = db.get_monitor_results(run_id)
                if not results:
                    return "## 监控池\n暂无监控结果。\n"

                # 限制显示数量
                results = results[:20]

                lines = [
                    f"## 监控池运行记录 #{run_id}",
                    f"运行时间: {run.get('run_date', '')} {run.get('run_time', '')}",
                    f"股票数量: {len(results)}\n",
                    "| 代码 | 名称 | 总分 | 评级 | 判定 | 信号 | 现价 | 止损 | 目标 | 盈亏比 |",
                    "|------|------|------|------|------|------|------|------|------|--------|",
                ]
                for r in results:
                    lines.append(
                        f"| {r['code']} | {r['name']} | {r['total']:.0f} | {r['grade']} | "
                        f"{r['verdict']} | {r['signal_name']} | {r.get('close_price', 0):.2f} | "
                        f"{r.get('stop_price', 0):.2f} | {r.get('target_price', 0):.2f} | "
                        f"{r.get('rr_ratio', 0):.2f} |"
                    )
                return "\n".join(lines) + "\n"
        except Exception as e:
            logger.warning(f"获取监控池数据失败: {e}")
            return f"## 监控池\n数据获取失败: {e}\n"

    @staticmethod
    def _fetch_weekly_data() -> str:
        """获取周线定投最新监控结果。"""
        try:
            from pipeline.weekly_invest_db import WeeklyInvestDB

            with WeeklyInvestDB() as db:
                runs = db.list_wi_monitor_runs(limit=1)
                if not runs:
                    return ""
                run = runs[0]
                run_id = run["id"]

                # 获取定投监控结果
                results = db.get_wi_monitor_results(run_id)
                if not results:
                    return "## 周线定投\n暂无定投监控结果。\n"

                lines = [
                    f"## 周线定投监控记录 #{run_id}",
                    f"运行时间: {run.get('run_date', '')} {run.get('run_time', '')}",
                    f"标的数量: {len(results)}\n",
                    "| 代码 | 名称 | 现价 | 周线J | 日线J | 告警级别 | 触发 |",
                    "|------|------|------|-------|-------|----------|------|",
                ]
                for r in results:
                    alert_level = r.get("alert_level", "none")
                    alert_map = {
                        "orange": "🟠 橙色",
                        "yellow": "🟡 黄色",
                        "blue": "🔵 蓝色",
                        "purple": "🟣 紫色",
                    }
                    alert_display = alert_map.get(alert_level, "⚪ 无")
                    is_triggered = "✅" if r.get("is_triggered") else "❌"
                    lines.append(
                        f"| {r['code']} | {r['name']} | {r.get('close_price', 0):.2f} | "
                        f"{r.get('weekly_j', 0):.1f} | {r.get('daily_j', 0):.1f} | "
                        f"{alert_display} | {is_triggered} |"
                    )
                return "\n".join(lines) + "\n"
        except Exception as e:
            logger.warning(f"获取周线定投数据失败: {e}")
            return f"## 周线定投\n数据获取失败: {e}\n"

    @staticmethod
    def _fetch_position_data() -> str:
        """获取持仓助手当前持仓数据（包含最新分析结果）。"""
        try:
            from pipeline.position_helper_db import PositionHelperDB

            with PositionHelperDB() as db:
                positions = db.list_pool_stocks()
                if not positions:
                    return "## 持仓助手\n暂无持仓数据。\n"

                # 获取最新分析结果，合并数据
                latest_results = db.get_latest_results()
                latest_map = {r["code"]: r for r in latest_results}

                lines = [
                    f"## 持仓助手当前持仓",
                    f"持仓数量: {len(positions)}\n",
                    "| 代码 | 名称 | 数量 | 成本 | 持仓类型 | 现价 | 涨跌% | 告警 | 建议 |",
                    "|------|------|------|------|----------|------|-------|------|------|",
                ]

                for p in positions:
                    code = p["code"]
                    latest = latest_map.get(code)

                    hold_type_map = {
                        "heavy": "重仓",
                        "medium": "中仓",
                        "light": "轻仓",
                        "trial": "试仓",
                    }
                    hold_type = hold_type_map.get(p.get("hold_type", ""), p.get("hold_type", ""))

                    # 默认值
                    current_price = p.get("avg_cost", 0)
                    change_pct = 0.0
                    alert_level = "⚪ 无"
                    suggestion = "暂无分析"

                    if latest:
                        current_price = latest.get("current_price", current_price)
                        change_pct = latest.get("change_pct", 0.0)

                        # 告警级别
                        alert = latest.get("alert_level", "none")
                        alert_map = {
                            "urgent": "🔴 紧急",
                            "warning": "🟡 预警",
                            "info": "🔵 提示",
                            "none": "⚪ 无",
                        }
                        alert_level = alert_map.get(alert, "⚪ 无")

                        # 建议：优先使用行动建议，其次使用砖型图建议，其次使用图形建议
                        action_sugg = latest.get("action_suggestion", "").strip()
                        brick_sugg = latest.get("brick_suggestion", "").strip()
                        pattern_sugg = latest.get("pattern_suggestion", "").strip()
                        trend_status = latest.get("trend_status", "")

                        if action_sugg:
                            suggestion = action_sugg
                        elif brick_sugg:
                            suggestion = f"[砖型图] {brick_sugg}"
                        elif pattern_sugg:
                            suggestion = f"[图形] {pattern_sugg}"
                        elif trend_status:
                            suggestion = f"[趋势] {trend_status}"

                    # 计算涨跌幅（如果没有分析结果，基于成本价计算）
                    if not latest:
                        cost = p.get("avg_cost", 0)
                        if cost > 0:
                            change_pct = ((current_price - cost) / cost) * 100

                    change_display = f"{change_pct:+.2f}%"

                    lines.append(
                        f"| {code} | {p['name']} | {p['shares']}股 | "
                        f"{p['avg_cost']:.2f} | {hold_type} | "
                        f"{current_price:.2f} | {change_display} | "
                        f"{alert_level} | {suggestion} |"
                    )

                return "\n".join(lines) + "\n"
        except Exception as e:
            logger.warning(f"获取持仓数据失败: {e}")
            return f"## 持仓助手\n数据获取失败: {e}\n"

    @staticmethod
    def _fetch_cloud_data() -> str:
        """获取大盘云图最新A股和美股快照。"""
        output_parts = []

        # ── A股快照 ──
        try:
            from pipeline.market_cloud_db import MarketCloudDB

            with MarketCloudDB() as db:
                snapshot = db.get_latest_snapshot("A")
                if snapshot:
                    snapshot_id = snapshot["id"]
                    snapshot_time = snapshot.get("snapshot_time", "")

                    # 获取板块数据
                    sectors = db.get_sectors(snapshot_id)
                    # 获取个股数据
                    stocks = db.get_stocks(snapshot_id)

                    # 概览
                    lines = [
                        f"## 大盘云图 A股快照",
                        f"快照时间: {snapshot_time}",
                        f"个股总数: {snapshot.get('stock_count', 0)}",
                        f"上涨: {snapshot.get('up_count', 0)} | "
                        f"下跌: {snapshot.get('down_count', 0)} | "
                        f"涨停: {snapshot.get('limit_up_count', 0)}\n",
                    ]

                    # 热门板块（涨幅前10）
                    if sectors:
                        hot_sectors = sorted(sectors, key=lambda x: x.get("change_pct", 0), reverse=True)[:10]
                        lines.append("### 热门板块（涨幅前10）")
                        lines.append("| 板块 | 涨跌幅(%) | 个股数 | 上涨 | 下跌 | 领涨股 |")
                        lines.append("|------|-----------|--------|------|------|--------|")
                        for s in hot_sectors:
                            lines.append(
                                f"| {s.get('sector_name', '')} | {s.get('change_pct', 0):+.2f} | "
                                f"{s.get('stock_count', 0)} | {s.get('up_count', 0)} | "
                                f"{s.get('down_count', 0)} | {s.get('leading_stock', '')} |"
                            )
                        lines.append("")

                    # 个股涨幅榜（前20）
                    if stocks:
                        top_stocks = sorted(stocks, key=lambda x: x.get("change_pct", 0), reverse=True)[:20]
                        lines.append("### 个股涨幅榜（前20）")
                        lines.append("| 代码 | 名称 | 涨跌幅(%) | 现价 | 板块 |")
                        lines.append("|------|------|-----------|------|------|")
                        for s in top_stocks:
                            lines.append(
                                f"| {s.get('stock_code', '')} | {s.get('stock_name', '')} | "
                                f"{s.get('change_pct', 0):+.2f} | {s.get('price', 0):.2f} | "
                                f"{s.get('sector_name', '')} |"
                            )

                    output_parts.append("\n".join(lines) + "\n")
        except Exception as e:
            logger.warning(f"获取A股云图数据失败: {e}")
            output_parts.append(f"## A股云图\n数据获取失败: {e}\n")

        # ── 美股快照 ──
        try:
            from pipeline.market_cloud_db import MarketCloudDB

            with MarketCloudDB() as db:
                snapshot = db.get_latest_snapshot("US")
                if snapshot:
                    snapshot_id = snapshot["id"]
                    snapshot_time = snapshot.get("snapshot_time", "")

                    # 获取板块数据
                    sectors = db.get_sectors(snapshot_id)
                    # 获取个股数据
                    stocks = db.get_stocks(snapshot_id)

                    # 概览
                    lines = [
                        f"## 大盘云图 美股快照",
                        f"快照时间: {snapshot_time}",
                        f"个股总数: {snapshot.get('stock_count', 0)}",
                        f"上涨: {snapshot.get('up_count', 0)} | "
                        f"下跌: {snapshot.get('down_count', 0)}\n",
                    ]

                    # 热门板块（涨幅前10）
                    if sectors:
                        hot_sectors = sorted(sectors, key=lambda x: x.get("change_pct", 0), reverse=True)[:10]
                        lines.append("### 热门板块（涨幅前10）")
                        lines.append("| 板块 | 涨跌幅(%) | 个股数 | 上涨 | 下跌 | 领涨股 |")
                        lines.append("|------|-----------|--------|------|------|--------|")
                        for s in hot_sectors:
                            lines.append(
                                f"| {s.get('sector_name', '')} | {s.get('change_pct', 0):+.2f} | "
                                f"{s.get('stock_count', 0)} | {s.get('up_count', 0)} | "
                                f"{s.get('down_count', 0)} | {s.get('leading_stock', '')} |"
                            )
                        lines.append("")

                    # 个股涨幅榜（前20）
                    if stocks:
                        top_stocks = sorted(stocks, key=lambda x: x.get("change_pct", 0), reverse=True)[:20]
                        lines.append("### 个股涨幅榜（前20）")
                        lines.append("| 代码 | 涨跌幅(%) | 板块 |")
                        lines.append("|------|-----------|------|")
                        for s in top_stocks:
                            lines.append(
                                f"| {s.get('stock_code', '')} | "
                                f"{s.get('change_pct', 0):+.2f} | "
                                f"{s.get('sector_name', '')} |"
                            )

                    output_parts.append("\n".join(lines) + "\n")
        except Exception as e:
            logger.warning(f"获取美股云图数据失败: {e}")
            output_parts.append(f"## 美股云图\n数据获取失败: {e}\n")

        return "\n".join(output_parts)


# ── LLM对话服务 ────────────────────────────────────────────────


class LLMChatService:
    """多轮对话服务层 — 封装会话管理、消息收发、数据引用注入。"""

    # ── 会话管理 ──

    @staticmethod
    def create_session(title: str = "新对话", persona_key: str = "general") -> dict[str, Any]:
        """创建新会话。

        Returns:
            {"status": "success", "session_id": id} 或 {"status": "error", "error": "..."}
        """
        try:
            from pipeline.llm_chat_db import LLMChatDB

            with LLMChatDB() as db:
                session_id = db.create_session(title, persona_key)
                if session_id is None:
                    return {"status": "error", "error": "创建会话失败"}
                return {"status": "success", "session_id": session_id}
        except Exception as e:
            logger.error(f"创建会话失败: {e}")
            return {"status": "error", "error": str(e)}

    @staticmethod
    def list_sessions(include_archived: bool = False, limit: int = 50) -> list[dict]:
        """列出会话。"""
        try:
            from pipeline.llm_chat_db import LLMChatDB

            with LLMChatDB() as db:
                return db.list_sessions(include_archived=include_archived, limit=limit)
        except Exception as e:
            logger.error(f"列出会话失败: {e}")
            return []

    @staticmethod
    def get_session(session_id: int) -> dict | None:
        """获取会话详情。"""
        try:
            from pipeline.llm_chat_db import LLMChatDB

            with LLMChatDB() as db:
                return db.get_session(session_id)
        except Exception as e:
            logger.error(f"获取会话失败: {e}")
            return None

    @staticmethod
    def rename_session(session_id: int, title: str) -> dict[str, Any]:
        """重命名会话。

        Returns:
            {"status": "success"} 或 {"status": "error", "error": "..."}
        """
        try:
            from pipeline.llm_chat_db import LLMChatDB

            with LLMChatDB() as db:
                success = db.rename_session(session_id, title)
                if success:
                    return {"status": "success"}
                return {"status": "error", "error": "会话不存在"}
        except Exception as e:
            logger.error(f"重命名会话失败: {e}")
            return {"status": "error", "error": str(e)}

    @staticmethod
    def update_session_persona(session_id: int, persona_key: str) -> dict[str, Any]:
        """更新会话人设。

        Returns:
            {"status": "success"} 或 {"status": "error", "error": "..."}
        """
        try:
            from pipeline.llm_chat_db import LLMChatDB

            with LLMChatDB() as db:
                success = db.update_session_persona(session_id, persona_key)
                if success:
                    return {"status": "success"}
                return {"status": "error", "error": "会话不存在"}
        except Exception as e:
            logger.error(f"更新人设失败: {e}")
            return {"status": "error", "error": str(e)}

    @staticmethod
    def delete_session(session_id: int) -> dict[str, Any]:
        """删除会话。

        Returns:
            {"status": "success"} 或 {"status": "error", "error": "..."}
        """
        try:
            from pipeline.llm_chat_db import LLMChatDB

            with LLMChatDB() as db:
                success = db.delete_session(session_id)
                if success:
                    return {"status": "success"}
                return {"status": "error", "error": "会话不存在"}
        except Exception as e:
            logger.error(f"删除会话失败: {e}")
            return {"status": "error", "error": str(e)}

    # ── 角色配置 ──

    @staticmethod
    def list_personas() -> list[dict[str, Any]]:
        """返回所有人设列表。

        Returns:
            [{"key": ..., "name": ..., "description": ..., "system_prompt": ...}, ...]
        """
        try:
            from web.utils.config_manager import load_config

            cfg = load_config("personas")
            if not cfg:
                # 返回默认人设
                return [
                    {
                        "key": "general",
                        "name": "通用助手",
                        "description": "通用AI助手",
                        "system_prompt": "你是一个专业的AI投资助手。",
                    }
                ]
            personas = cfg.get("personas", [])
            return personas
        except Exception as e:
            logger.error(f"加载人设配置失败: {e}")
            return []

    @staticmethod
    def get_persona(persona_key: str) -> dict | None:
        """获取指定人设。

        Returns:
            {"key": ..., "name": ..., "system_prompt": ...} 或 None
        """
        personas = LLMChatService.list_personas()
        for p in personas:
            if p.get("key") == persona_key:
                return p
        return None

    # ── 消息发送 ──

    @staticmethod
    def send_message(
        session_id: int,
        user_content: str,
        data_sources: list[str] | None = None,
    ) -> dict[str, Any]:
        """发送用户消息并获取LLM回复。

        流程:
        1. 保存用户消息到 chat_messages
        2. 如有 data_sources，通过 DataReferenceService 获取数据，
           拼接到用户消息前面
        3. 构建完整 messages 列表（system_prompt + 历史消息 + 当前用户消息）
        4. 调用 provider.chat_messages(messages)
        5. 保存 assistant 消息到 chat_messages
        6. 返回 {"status": "success", "message": ..., "usage": ...}

        Args:
            session_id: 会话ID
            user_content: 用户输入内容
            data_sources: 数据源列表 ["rater", "monitor", ...]，可选

        Returns:
            {"status": "success", "message": assistant_msg_dict, "usage": {...}}
            或 {"status": "error", "error": "..."}
        """
        try:
            from pipeline.llm_chat_db import LLMChatDB
            from pipeline.llm_client import create_provider

            with LLMChatDB() as db:
                # 1. 获取会话信息
                session = db.get_session(session_id)
                if not session:
                    return {"status": "error", "error": "会话不存在"}

                persona_key = session.get("persona_key", "general")

                # 2. 获取人设的 system_prompt
                persona = LLMChatService.get_persona(persona_key)
                if not persona:
                    system_prompt = "你是一个专业的AI投资助手。"
                else:
                    system_prompt = persona.get("system_prompt", "")

                # 3. 获取历史消息（最近N轮，避免token溢出）
                max_messages = 40  # 20轮对话 = 40条消息
                history = db.get_messages(session_id)
                if len(history) > max_messages:
                    history = history[-max_messages:]

                # 4. 如果有数据源，获取引用数据
                ref_data_parts = []
                if data_sources:
                    for source in data_sources:
                        data_md = DataReferenceService.fetch(source)
                        if data_md:
                            ref_data_parts.append(data_md)

                # 5. 组合用户消息（引用数据 + 用户输入）
                combined_content = user_content
                if ref_data_parts:
                    ref_block = "\n".join(ref_data_parts)
                    combined_content = f"【参考数据】\n{ref_block}\n\n【用户问题】\n{user_content}"

                # 6. 保存用户消息
                db.add_message(session_id, "user", combined_content)

                # 7. 构建 messages 列表
                messages = [{"role": "system", "content": system_prompt}]

                # 添加历史消息（排除刚保存的用户消息，因为下面会一起发送）
                for msg in history:
                    messages.append({
                        "role": msg["role"],
                        "content": msg["content"],
                    })

                # 添加当前用户消息
                messages.append({
                    "role": "user",
                    "content": combined_content,
                })

                # 8. 调用 LLM
                provider = create_provider()
                response = provider.chat_messages(messages)

                # 9. 保存助手回复
                data_ref_json = json.dumps({"sources": data_sources or []}) if data_sources else ""
                usage = {
                    "prompt_tokens": response.prompt_tokens,
                    "completion_tokens": response.completion_tokens,
                    "total_cost_usd": response.total_cost_usd,
                }
                msg_id = db.add_message(
                    session_id,
                    "assistant",
                    response.content,
                    data_ref=data_ref_json,
                    usage=usage,
                    reasoning_content=response.reasoning_content,
                )

                # 10. 返回结果
                assistant_msg = {
                    "id": msg_id,
                    "role": "assistant",
                    "content": response.content,
                    "data_ref": data_ref_json,
                    "reasoning_content": response.reasoning_content,
                }

                return {
                    "status": "success",
                    "message": assistant_msg,
                    "usage": usage,
                }

        except Exception as e:
            logger.error(f"发送消息失败: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}

    @staticmethod
    def get_session_messages(session_id: int) -> list[dict]:
        """获取会话的所有消息。

        Returns:
            [{"id": ..., "role": ..., "content": ..., "data_ref": ..., ...}, ...]
        """
        try:
            from pipeline.llm_chat_db import LLMChatDB

            with LLMChatDB() as db:
                return db.get_messages(session_id)
        except Exception as e:
            logger.error(f"获取消息失败: {e}")
            return []

    @staticmethod
    def get_session_stats(session_id: int) -> dict:
        """获取会话统计信息。

        Returns:
            {"total_messages": ..., "total_tokens": ..., "total_cost_usd": ...}
        """
        try:
            from pipeline.llm_chat_db import LLMChatDB

            with LLMChatDB() as db:
                return db.get_session_cost(session_id)
        except Exception as e:
            logger.error(f"获取会话统计失败: {e}")
            return {}

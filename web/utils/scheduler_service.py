# -*- coding: utf-8 -*-
"""
Stock_rater Web 调度服务

使用 APScheduler BackgroundScheduler 在 Streamlit 应用中实现定时任务。
"""
from __future__ import annotations

import importlib
import logging
from datetime import datetime
from typing import Any

import streamlit as st
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

logger = logging.getLogger(__name__)

# 模块配置映射：(job_id, config_name, func_path)
_MODULE_CONFIGS = [
    ("monitor", "stock_monitor", "web.utils.monitor_service.trigger_monitor_run"),
    ("position_helper", "position_helper", "web.utils.position_helper_service.trigger_position_helper_run"),
    ("weekly_invest", "weekly_invest", "web.utils.weekly_invest_service.trigger_weekly_invest_run"),
    ("market_cloud_a_stock_midday", "market_cloud", "web.utils.market_cloud_service.trigger_a_stock_midday"),
    ("market_cloud_a_stock_close", "market_cloud", "web.utils.market_cloud_service.trigger_a_stock_close"),
    ("market_cloud_us_stock", "market_cloud", "web.utils.market_cloud_service.trigger_us_stock"),
    ("ai_analyst_morning_analysis", "ai_analyst", "web.utils.ai_analyst_service.trigger_morning_analysis"),
    ("ai_analyst_evening_analysis", "ai_analyst", "web.utils.ai_analyst_service.trigger_evening_analysis"),
]

# 支持间隔触发的模块列表（目前仅 position_helper）
_INTERVAL_ENABLED_MODULES = ["position_helper"]


def is_within_time_ranges(now: datetime, time_ranges: list) -> bool:
    """判断当前时间是否在配置的时间段内。

    Args:
        now: 当前时间
        time_ranges: 时间段列表，如 [["09:30", "11:30"], ["13:00", "15:00"]]

    Returns:
        当前时间在任意一个时间段内返回 True，time_ranges 为空时返回 True
    """
    if not time_ranges:
        return True
    now_time = now.time()
    for start_str, end_str in time_ranges:
        try:
            start = datetime.strptime(start_str, "%H:%M").time()
            end = datetime.strptime(end_str, "%H:%M").time()
            if start <= now_time <= end:
                return True
        except ValueError:
            logger.warning(f"时间格式无效: {start_str}-{end_str}")
            continue
    return False


@st.cache_resource
def get_scheduler() -> BackgroundScheduler:
    """全局调度器单例（使用 Streamlit cache_resource 跨 rerun 持久化）"""
    scheduler = BackgroundScheduler(daemon=False)
    scheduler.start()
    logger.info("调度器已启动 (daemon=False)")
    _register_all_jobs(scheduler)
    return scheduler


def _register_all_jobs(scheduler: BackgroundScheduler) -> None:
    """根据 YAML 配置注册所有定时任务（cron + interval）"""
    from web.utils.config_manager import load_config

    for job_id, config_name, func_path in _MODULE_CONFIGS:
        try:
            cfg = load_config(config_name)
            sched = cfg.get("schedule", {})

            # 支持嵌套 schedule：当 job_id 以 config_name_ 开头时，
            # 提取后缀作为 schedule 子键（如 market_cloud_a_midday → a_stock_midday）
            sub_key = None
            prefix = config_name + "_"
            if job_id.startswith(prefix):
                sub_key = job_id[len(prefix):]

            if sub_key and sub_key in sched:
                sched = sched[sub_key]

            if sched.get("enabled", True):
                hour = sched.get("hour", 14)
                minute = sched.get("minute", 30)
                day_of_week = sched.get("day_of_week", "mon-fri")
                _register_job(scheduler, job_id, func_path, hour, minute, day_of_week)
                logger.info(f"已注册任务 {job_id}: {hour:02d}:{minute:02d} ({day_of_week})")
            else:
                logger.info(f"任务 {job_id} 未启用，跳过注册")
        except Exception as e:
            logger.error(f"注册任务 {job_id} 失败: {e}")

    # 注册间隔触发任务
    _register_interval_jobs(scheduler)


def _run_job_func(job_id: str, func_path: str) -> None:
    """执行指定的任务函数（延迟导入避免循环依赖）"""
    logger.info(f"开始执行任务 {job_id}")
    module_path, func_name = func_path.rsplit(".", 1)
    mod = importlib.import_module(module_path)
    func = getattr(mod, func_name)
    try:
        result = func()
        logger.info(f"任务 {job_id} 执行完成, 结果: {result}")
    except Exception as e:
        logger.error(f"执行任务 {job_id} 失败: {e}", exc_info=True)


def _register_job(scheduler: BackgroundScheduler, job_id: str,
                  func_path: str, hour: int, minute: int, day_of_week: str) -> None:
    """注册单个 cron 定时任务"""
    scheduler.add_job(
        lambda: _run_job_func(job_id, func_path),
        trigger=CronTrigger(hour=hour, minute=minute, day_of_week=day_of_week),
        id=job_id,
        name=job_id,
        max_instances=1,
        replace_existing=True,
    )


def _register_interval_jobs(scheduler: BackgroundScheduler) -> None:
    """注册间隔触发任务（目前仅 position_helper 支持）。"""
    from web.utils.config_manager import load_config

    for job_id, config_name, func_path in _MODULE_CONFIGS:
        if config_name not in _INTERVAL_ENABLED_MODULES:
            continue

        try:
            cfg = load_config(config_name)
            interval_cfg = cfg.get("schedule", {}).get("interval", {})
            if not interval_cfg.get("enabled", False):
                continue

            minutes = max(interval_cfg.get("minutes", 5), 1)
            time_ranges = interval_cfg.get("time_ranges", [])

            def _interval_run(jid=job_id, fp=func_path, tr=time_ranges):
                if is_within_time_ranges(datetime.now(), tr):
                    _run_job_func(jid, fp)
                else:
                    logger.info(f"[{jid}] 跳过执行: 当前时间不在配置的时间段内")

            scheduler.add_job(
                _interval_run,
                trigger=IntervalTrigger(minutes=minutes),
                id=f"{job_id}_interval",
                name=f"{job_id}_interval",
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
            ranges_str = "; ".join(f"{s}-{e}" for s, e in time_ranges)
            logger.info(f"已注册间隔任务 {job_id}: 每{minutes}分钟 ({ranges_str})")
        except Exception as e:
            logger.error(f"注册间隔任务 {job_id} 失败: {e}")


def reload_scheduler() -> None:
    """重新加载所有调度任务（配置修改后调用）"""
    scheduler = get_scheduler()
    scheduler.remove_all_jobs()
    _register_all_jobs(scheduler)
    logger.info("调度器已重新加载")


def get_scheduler_status() -> list[dict[str, Any]]:
    """返回所有定时任务状态"""
    scheduler = get_scheduler()
    jobs = scheduler.get_jobs()
    return [
        {
            "id": j.id,
            "name": j.name,
            "next_run": str(j.next_run_time) if j.next_run_time else "未调度",
        }
        for j in jobs
    ]


def get_job_status(job_id: str) -> dict[str, Any] | None:
    """获取单个任务状态"""
    for job in get_scheduler_status():
        if job["id"] == job_id:
            return job
    return None

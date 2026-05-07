# -*- coding: utf-8 -*-
"""
Stock_rater 监控调度器

使用 APScheduler 实现每日定时触发股票池监控评分。
"""
from __future__ import annotations

import logging
import signal
import sys
import threading
from datetime import datetime
from typing import Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

logger = logging.getLogger(__name__)


class MonitorScheduler:
    """APScheduler-based scheduler for daily stock pool monitoring."""

    def __init__(self, config: dict, run_func: Callable[[dict], dict]):
        """
        Args:
            config: 监控配置字典
            run_func: 执行监控循环的函数，接收 config 返回 summary dict
        """
        self.config = config
        self.run_func = run_func
        self.scheduler = BackgroundScheduler()
        self._setup_jobs()
        self._setup_signals()

    def _setup_jobs(self) -> None:
        """注册定时任务（cron + interval）。"""
        schedule_cfg = self.config.get("schedule", {})
        if not schedule_cfg.get("enabled", True):
            logger.warning("调度已禁用 (schedule.enabled=false)")

        hour = schedule_cfg.get("hour", 14)
        minute = schedule_cfg.get("minute", 30)
        day_of_week = schedule_cfg.get("day_of_week", "mon-fri")

        self.scheduler.add_job(
            self._run_daily_monitor,
            trigger=CronTrigger(
                hour=hour,
                minute=minute,
                day_of_week=day_of_week,
            ),
            id="daily_monitor",
            name="每日股票池监控评分",
            max_instances=1,
        )

        logger.info(
            "已注册定时任务: 每日 %02d:%02d (%s)",
            hour, minute, day_of_week,
        )

        # 注册间隔触发任务
        self._setup_interval_jobs()

    def _is_within_time_ranges(self, now: datetime, time_ranges: list) -> bool:
        """判断当前时间是否在配置的时间段内。"""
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

    def _setup_interval_jobs(self) -> None:
        """注册间隔触发任务。"""
        schedule_cfg = self.config.get("schedule", {})
        interval_cfg = schedule_cfg.get("interval", {})
        if not interval_cfg.get("enabled", False):
            return

        minutes = max(interval_cfg.get("minutes", 5), 1)
        time_ranges = interval_cfg.get("time_ranges", [])

        def _interval_run():
            if self._is_within_time_ranges(datetime.now(), time_ranges):
                logger.info("开始执行间隔监控...")
                try:
                    summary = self.run_func(self.config)
                    logger.info("间隔监控完成: %s", summary)
                except Exception as e:
                    logger.error("间隔监控失败: %s", e, exc_info=True)
            else:
                logger.info("跳过执行: 当前时间不在配置的时间段内")

        self.scheduler.add_job(
            _interval_run,
            trigger=IntervalTrigger(minutes=minutes),
            id="interval_monitor",
            name="持仓助手间隔执行",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )

        ranges_str = "; ".join(f"{s}-{e}" for s, e in time_ranges)
        logger.info("已注册间隔任务: 每%d分钟 (%s)", minutes, ranges_str)

    def _setup_signals(self) -> None:
        """注册信号处理，优雅退出。"""
        signal.signal(signal.SIGINT, self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)

    def _handle_signal(self, signum, frame) -> None:
        logger.info("收到退出信号 (%s)，正在停止调度器...", signum)
        self.stop()
        sys.exit(0)

    def _run_daily_monitor(self) -> None:
        """执行每日监控循环。"""
        logger.info("开始执行每日监控...")
        try:
            summary = self.run_func(self.config)
            logger.info("每日监控完成: %s", summary)
        except Exception as e:
            logger.error("每日监控失败: %s", e, exc_info=True)

    def start(self) -> None:
        """启动非阻塞式调度器。"""
        self.scheduler.start()

    def start_blocking(self) -> None:
        """启动调度器并阻塞进程（用于 CLI 模式）。"""
        schedule_cfg = self.config.get("schedule", {})
        hour = schedule_cfg.get("hour", 14)
        minute = schedule_cfg.get("minute", 30)
        day_of_week = schedule_cfg.get("day_of_week", "mon-fri")

        print(f"调度器已启动: 每日 {hour:02d}:{minute:02d} ({day_of_week})")
        print("按 Ctrl+C 停止")

        self.start()

        # 阻塞保持进程存活
        stop_event = threading.Event()
        signal.signal(signal.SIGINT, lambda *_: stop_event.set())
        signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
        stop_event.wait()
        self.stop()

    def stop(self) -> None:
        """停止调度器。"""
        self.scheduler.shutdown(wait=False)
        print("调度器已停止")

    def add_job(self, job_id: str, func: Callable, hour: int, minute: int,
                day_of_week: str = "mon-fri") -> None:
        """动态添加定时任务。"""
        self.scheduler.add_job(
            func,
            trigger=CronTrigger(hour=hour, minute=minute, day_of_week=day_of_week),
            id=job_id,
            name=job_id,
            max_instances=1,
            replace_existing=True,
        )

    def remove_job(self, job_id: str) -> None:
        """移除定时任务。"""
        try:
            self.scheduler.remove_job(job_id)
        except Exception:
            pass

    def get_jobs_info(self) -> list[dict]:
        """获取所有任务状态。"""
        jobs = self.scheduler.get_jobs()
        return [{"id": j.id, "name": j.name, "next_run": str(j.next_run_time)} for j in jobs]

    def remove_all_jobs(self) -> None:
        """移除所有任务。"""
        self.scheduler.remove_all_jobs()
